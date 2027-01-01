"""Tests for utils/ui_server.py (the `model-setup --ui` page). A real server on a random localhost port,
a fake Hugging Face, a fake downloader. No network, GPU or llama.cpp needed.
Run: python3 -m unittest discover -s tests -v
"""
import ast
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import compare  # noqa: E402
import downloads  # noqa: E402
import guard  # noqa: E402
import local_models  # noqa: E402
import hub  # noqa: E402
import model_setup as ms  # noqa: E402
import setup_common  # noqa: E402
import state  # noqa: E402
import test_guard_traces as tgt  # noqa: E402  (module import: its stand-in MLflow and test classes are not collected twice)
import test_hf_discover as thd  # noqa: E402  (module import: its test classes are not collected twice)
import test_model_setup as tms  # noqa: E402
import ui_server  # noqa: E402
from fakes import free_port, HOST_CASES, FakeProbe, PublishesAny, fake_fetch, make_sparse_file, running_comparison, wait_until, write_model_header  # noqa: E402
from test_gguf import F32, gguf_with_arch, gguf_with_tensors  # noqa: E402

REAL_PART = downloads.download_part                  # UiBase replaces it with a fake; the checksum tests need the real one
REAL_PUBLISHED = hub.published_hashes                 # likewise: UiBase stubs the Hub check the fake download skips


class PublishesCatalogOrAny(PublishesAny):
    """The Hub as UiBase's fake downloads see it: it lists the catalog's hash for a catalog file (a catalog download is
    refused when the Hub disagrees) and ANY_SHA for every other."""

    def get(self, key, default=None):
        return {m["file"]: m["sha256"] for m in ms.load_catalog()}.get(key) or super().get(key, default)


class UiBase(tms.Base):
    # True: a stand-in download starts with a readable GGUF header (a language model, no tensors), so Home shows it
    # ready to run. False keeps it all zeros, which the page calls "Incompatible format".
    readable_downloads = False

    def setUp(self):
        super().setUp()
        hw = ms.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=True)
        self.hw = hw
        # Rule 2: whether this machine has llama.cpp must not change the answers; tests say what is "found".
        self.found_server = ""
        for module, target, value in ((ms, "detect_hw", lambda: self.hw), (downloads, "download_part", self.fake_part),
                                      (hub, "published_hashes", lambda repo: PublishesCatalogOrAny()),     # the fake download skips the Hub too
                                      (ms, "check_model_speed", self.fake_speed),
                                      (ms, "find_llama_server", lambda: self.found_server)):
            p = unittest.mock.patch.object(module, target, value)
            p.start()
            self.addCleanup(p.stop)
        self.app = ui_server.App(ms)
        self.app.probe = FakeProbe("Linux")     # rule 2: commands and hints must not depend on the host
        self.app.router_preset = self.tmp / ".launchpad-models.ini"     # never the real project folder
        self.app.llama_version = lambda argv: (True, "version: 4242 (abc1234)")

        def no_network(url):
            raise OSError("no network in tests")
        self.app.installer = self.app.make_installer(fetch_json=no_network)     # GitHub is never really asked (rule 2)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ui_server.make_handler(self.app))
        self.port = self.server.server_address[1]
        self.app.follow.setup_port = self.port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def fake_http_get(self, url, timeout=25):
        if "/models?" in url:
            return json.dumps(thd.TestDiscoverCommand.LIST)
        repo = url.split("/api/models/", 1)[1].split("?", 1)[0]
        if repo in thd.TestDiscoverCommand.DETAIL:
            return json.dumps(thd.TestDiscoverCommand.DETAIL[repo])
        raise urllib.error.HTTPError(url, 404, "nf", None, None)

    def fake_download(self, repo, f, size, on_progress=None, prefix=0):
        path, _ = downloads.local_path(repo, f, size, prefix=prefix or None)     # prefix 0: the name run() would pick
        path.parent.mkdir(parents=True, exist_ok=True)
        # A fake transfer still has the advertised length and digest. Use a sparse file, not GB of test data.
        make_sparse_file(path, size)
        if self.readable_downloads:
            write_model_header(path, name=Path(f).stem)
        if pin := ms.catalog_pin(repo, [(f, size)]):
            self.enterContext(unittest.mock.patch.object(hub, "local_digest", return_value=pin[1][f]))
        downloads.claim_file(path, repo)
        if on_progress:
            on_progress(size)
        return path

    def fake_part(self, repo, f, size, expected, on_progress=None, revision="", *, prefix=0):
        """downloads.download_part's stand-in: one part, `expected` (the published SHA-256) is not looked at. Same
        parameters as the real one (TestDoublesMatchTheirOriginals): run() passes `prefix` when the plain name is taken."""
        return self.fake_download(repo, f, size, on_progress, prefix)

    def failing_part(self, code="network"):
        def part(repo, f, size, expected, on_progress=None, revision="", *, prefix=0):
            raise downloads.Failed(code)
        return part

    def fake_speed(self, path, size, hw):
        ms.state_update({"measured_tps": 42, "speed_notes": "[]"})
        return 0

    def call(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        if body is not None:
            h.setdefault("Content-Type", "application/json")
        conn.putrequest(method, path, skip_host=True)
        conn.putheader("Host", host or f"127.0.0.1:{self.port}")
        for k, v in h.items():
            conn.putheader(k, v)
        data = json.dumps(body).encode() if body is not None else None
        conn.putheader("Content-Length", str(len(data or b"")))
        conn.endheaders(data)
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, r, raw

    def get_json(self, path, token=True):
        status, _, raw = self.call("GET", path, headers={"X-LP-Token": self.app.token} if token else None)
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def post(self, path, body, token=True, **kw):
        headers = {"X-LP-Token": self.app.token} if token else {}
        headers.update(kw.pop("headers", {}))
        status, _, raw = self.call("POST", path, body, headers, **kw)
        return status, json.loads(raw)


class TestPageSession(UiBase):
    """Another account on the computer can read no token. A page gets it for a one-time code: the link the
    terminal prints, or a file only this user can read that the browser is started with."""
    LINK = re.compile(r"setup page: (http://127\.0\.0\.1:(\d+)/\?code=([^#\s]+)(#\S*)?)\s")
    FILE_CODE = re.compile(r"url=http://127\.0\.0\.1:\d+/\?code=([^#\"]+)")

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.enterContext(unittest.mock.patch.object(Path, "home", return_value=self.home))
        self.app.guard_tick = lambda: None              # serve()'s watch thread keeps calling it after the test
        self.opened = []
        self.enterContext(unittest.mock.patch.object(ui_server.webbrowser, "open", self.opened.append))

    @contextlib.contextmanager
    def running(self, port=8765, open_browser=True, initial_hash=""):
        """serve() on another thread, on a port of the system's choice. -> what it printed."""
        up, servers, out, codes = threading.Event(), [], io.StringIO(), []

        class Page(ui_server.Server):
            def __init__(page, address, handler):
                super().__init__((address[0], 0), handler)
                servers.append(page)

            def serve_forever(page):
                up.set()
                ThreadingHTTPServer.serve_forever(page)

        with unittest.mock.patch.object(ui_server, "App", return_value=self.app), \
                unittest.mock.patch.object(ui_server, "Server", Page), unittest.mock.patch("sys.stdout", out):
            worker = threading.Thread(target=lambda: codes.append(ui_server.serve(None, port, open_browser, initial_hash)))
            worker.start()
            try:
                self.assertTrue(up.wait(10), out.getvalue())
                self.port = servers[0].server_port
                yield out
            finally:
                if up.is_set():
                    servers[0].shutdown()
                worker.join(10)
        self.assertEqual(codes, [0])

    def printed_link(self, out):
        """(link, port, code, hash) of the last link printed."""
        found = self.LINK.findall(out.getvalue())
        self.assertTrue(found, out.getvalue())
        return found[-1]

    def session(self, code, path="/api/session", **kw):
        status, _, raw = self.call("GET", path, headers={} if code is None else {"X-LP-Code": code}, **kw)
        return status, json.loads(raw).get("token")

    def browser_file(self, count=1):
        """The file the browser was started with, once `count` starts have opened it: (path, its code)."""
        self.assertGreaterEqual(wait_until(lambda: len(self.opened), lambda n: n >= count, 10), count, "the browser was started")
        url = urllib.parse.urlparse(self.opened[count - 1])
        self.assertEqual(url.scheme, "file")
        path = Path(urllib.request.url2pathname(url.path))
        return path, self.FILE_CODE.search(path.read_text(encoding="utf-8")).group(1)

    def files(self):
        return sorted(p.name for p in self.home.glob("launchpad-open-*"))

    def test_state_gives_no_token(self):
        self.assertEqual(self.call("GET", "/api/state")[0], 403)
        status, _, raw = self.call("GET", "/api/state", headers={"X-LP-Token": self.app.token})
        self.assertEqual(status, 200)
        self.assertNotIn("token", json.loads(raw))
        self.assertNotIn(self.app.token.encode(), raw)
        for (method, path), route in ui_server.ROUTES.items():
            if method == "GET" and path.startswith("/api/"):
                with self.subTest(path):
                    open_to_all = path in ("/api/instance", "/api/session")
                    self.assertIs(route.token, not open_to_all)
                    if not open_to_all:
                        self.assertEqual(self.call("GET", path)[0], 403)

    def test_the_code_works_once_and_is_not_in_a_command_line(self):
        with self.running() as out:
            _, port, code, _ = self.printed_link(out)
            path, file_code = self.browser_file()
            self.assertNotEqual(code, file_code, "the printed link and the file have their own codes")
            for secret in (code, file_code, *code.split("."), *file_code.split("."), self.app.token):
                self.assertNotIn(secret, self.opened[0], "the browser's command line is public")
            self.assertNotIn(self.app.token, out.getvalue() + path.read_text(encoding="utf-8"))
            self.assertEqual(out.getvalue().count("?code="), 1, "the Guard line prints no code")

            nonce, mac = code.split(".")
            wrong_mac = nonce + "." + ("0" if mac[0] != "0" else "1") + mac[1:]
            other_port = ui_server.make_code(self.app.launch_secret, int(port) + 1)
            for bad in (None, "", "x", nonce, wrong_mac, other_port, code + "0", "é" + code[1:], "a" * 5000):
                with self.subTest(bad=(bad or "")[:20]):
                    self.assertEqual(self.session(bad), (403, None))
            self.assertEqual(self.session(None, f"/api/session?code={code}"), (403, None), "never read from the address")
            self.assertEqual(self.session(code, host="evil.example"), (403, None))

            answers = []
            threads = [threading.Thread(target=lambda: answers.append(self.session(code))) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
            self.assertEqual(sorted(a[0] for a in answers), [200] + [403] * 7)
            self.assertEqual([a[1] for a in answers if a[0] == 200], [self.app.token])
            self.assertTrue(path.exists(), "using the printed link leaves the file for the browser")
            self.assertEqual(self.session(file_code), (200, self.app.token))
            self.assertFalse(path.exists(), "deleted when its code is used")
            self.assertEqual(self.session(file_code), (403, None))

    def test_stop_deletes_the_unused_files_of_its_own_port_only(self):
        """Also the file a second start made; never one of another running Launchpad (another checkout or port)."""
        with self.running(open_browser=False) as out:
            other = self.home / f"launchpad-open-{self.port + 1}-{'c' * 32}.html"
            other.write_text("x")
            self.assertEqual(ui_server.serve(None, 8765, True), 0)
            path, _ = self.browser_file()
            self.assertTrue(path.exists())
            self.assertTrue(path.name.startswith(f"launchpad-open-{self.port}-"), path.name)
        self.assertEqual(self.files(), [other.name], out.getvalue())

    def test_the_record_with_the_launch_secret_is_private_from_its_creation(self):
        self.addCleanup(os.umask, os.umask(0o022))                  # rule 2: the mode must not come from the umask
        modes, replace = [], os.replace

        def watch(src, dst):
            if Path(dst).parent.name == ".local-ai-launchpad-instances":
                modes.append(Path(src).stat().st_mode & 0o777)
            replace(src, dst)

        with unittest.mock.patch.object(os, "replace", watch), self.running(open_browser=False):
            record = ui_server._instance_path(8765)
            if os.name != "nt":                                     # Windows has no such mode bits
                self.assertEqual(record.stat().st_mode & 0o777, 0o600)
                self.assertEqual(modes, [0o600], "the temporary file too")

    def test_every_way_in(self):
        old, young, other = (self.home / n for n in (f"launchpad-open-1-{'a' * 32}.html",
                                                     f"launchpad-open-1-{'b' * 32}.html", "launchpad-open-notes.html"))
        for f in (old, young, other):
            f.write_text("x")
        for f in (old, other):
            os.utime(f, (time.time() - 3700,) * 2)

        with self.subTest("--no-browser, then a second start"), self.running(open_browser=False) as out:
            self.assertEqual((old.exists(), young.exists(), other.exists()), (False, True, True))
            young.unlink()
            other.unlink()
            _, _, code, _ = self.printed_link(out)
            self.assertEqual((self.opened, self.files()), ([], []))
            self.assertEqual(self.session(code), (200, self.app.token))
            for _ in range(2):                                   # a reload: the page keeps the token
                self.assertEqual(self.call("GET", "/api/state", headers={"X-LP-Token": self.app.token})[0], 200)
            record = ui_server._instance_path(8765).read_text()
            self.assertNotIn(self.app.token, record)

            self.assertEqual(ui_server.serve(None, 8765, False), 0)
            _, port, second, _ = self.printed_link(out)
            self.assertEqual((int(port), self.opened, self.files()), (self.port, [], []))
            self.assertEqual(self.session(second), (200, self.app.token))

            self.assertEqual(ui_server.serve(None, 8765, True, "#radar"), 0)
            _, _, printed, fragment = self.printed_link(out)
            self.assertEqual(fragment, "#radar")
            path, file_code = self.browser_file()
            self.assertIn(f"?code={file_code}#radar", path.read_text(encoding="utf-8"), "the hash is kept")
            self.assertNotEqual(printed, file_code)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.session(file_code), (200, self.app.token))
            self.assertEqual(self.files(), [], "the server deletes a file a second start made")
            self.assertEqual(self.session(printed), (200, self.app.token))

        self.opened.clear()
        with self.subTest("an unused file goes when the server stops"):
            with self.running(initial_hash="#models") as out:
                path, _ = self.browser_file()
                self.assertEqual(self.printed_link(out)[3], "#models")
                self.assertIn("#models", path.read_text(encoding="utf-8"))
            self.assertEqual(self.files(), [])

        self.opened.clear()
        with self.subTest("port 0"), self.running(port=0) as out:
            self.assertEqual(self.session(self.printed_link(out)[2]), (200, self.app.token))
            self.assertEqual(self.session(self.browser_file()[1]), (200, self.app.token))

        self.opened.clear()
        with self.subTest("the file cannot be written"), \
                unittest.mock.patch.object(Path, "home", return_value=self.tmp / "no-such"), \
                self.running(port=0) as out:
            self.assertIn("Open the link above", out.getvalue())
            self.assertEqual(self.session(self.printed_link(out)[2]), (200, self.app.token))
            time.sleep(0.8)                                      # past the delay before a browser starts
            self.assertEqual(self.opened, [], "never started with the link: its command line is public")


class TestReliability(UiBase):
    def test_comparison_stops_when_setup_closes(self):
        self.app.compare = unittest.mock.Mock()
        self.app.close()
        self.app.compare.stop.assert_called_once_with()

    def test_catalog_pin_survives_a_second_offer(self):
        m = ms.recommend("chat", self.hw)[0]
        mid = self.app.card(m)["id"]
        expected = self.app.offered[mid]["pin"]
        self.app._offer_hub_model({"repo": m["repo"], "file": m["file"], "size": m["size"]})
        self.assertEqual(self.app.offered[mid].get("pin"), expected)
        self.app.card({k: v for k, v in m.items() if k not in ("revision", "sha256")})
        self.assertEqual(self.app.offered[mid].get("pin"), expected)

    def test_invalid_framing_never_dispatches_even_an_empty_action(self):
        import socket
        from contextlib import closing
        with unittest.mock.patch.object(self.app, "cleanup_models", return_value=(200, {})) as action:
            for headers, data, status in [({"Content-Length": "-1"}, b"", 400),
                                          ({"Content-Length": "abc"}, b"", 400),
                                          ({"Content-Length": "3"}, b"{}", 400),
                                          ({"Transfer-Encoding": "chunked"}, b"", 411),
                                          ({"Content-Length": "4097"}, b"x" * 4097, 413)]:
                with self.subTest(headers), closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
                    conn.request("POST", "/api/models/cleanup", data, dict(headers, **{"X-LP-Token": self.app.token}))
                    if data == b"{}":  # signal EOF for the deliberately short request
                        conn.sock.shutdown(socket.SHUT_WR)
                    self.assertEqual(conn.getresponse().status, status)
                    action.assert_not_called()

    def test_terminal_benchmark_and_result_follow_the_same_download(self):
        with state.download_lock() as acquired:
            self.assertTrue(acquired)
            state.update({"dl_job": "one", "dl_active": "1", "dl_state": "downloading", "dl_title": "Q"})
            self.assertEqual(self.app.snapshot()["source"], "terminal")
            state.update({"dl_state": "testing", "dl_active": "0"})
            self.assertEqual(self.app.snapshot()["state"], "testing")
            self.assertTrue(self.app._delete_busy())
            state.update({"dl_state": "done", "dl_bench": "ok", "measured_tps": 17})
        result = self.app.snapshot()
        self.assertEqual((result["state"], result["bench"], result["tps"]), ("done", "ok", 17))
        self.assertFalse(self.app._delete_busy())
        self.assertEqual(ui_server.App(ms).snapshot()["state"], "idle")

    def test_abandoned_transfer_recovers_without_touching_a_live_one(self):
        with state.download_lock():
            state.update({"dl_job": "old", "dl_active": "1", "dl_state": "downloading"})
            self.assertTrue(self.app._delete_busy())
            self.assertEqual(self.app.snapshot()["state"], "downloading")
        self.assertFalse(self.app._delete_busy())
        self.assertEqual(self.app.snapshot()["state"], "error")
        self.assertEqual(state.get("dl_active"), "0")


class TestExternalApps(UiBase):
    """GET /api/apps and its POST routes, backed by external_apps.Apps (here a fake recipe and a fake probe,
    so neither this machine's uv nor a real install is touched; rule 2)."""

    def setUp(self):
        super().setUp()
        import external_apps
        import test_external_apps as tea
        self.ea = external_apps
        recipes = self.tmp / "recipes"
        (recipes / "demo").mkdir(parents=True)
        (recipes / "demo" / "app.json").write_text(json.dumps(tea.GOOD), encoding="utf-8")
        self.apps_root = self.tmp / "apps"
        self.started = []

        def popen(argv, **kw):
            self.started.append((argv, kw))
            return tea.FakeProc(["ok"], code=None)
        self.app.apps = external_apps.Apps(recipes, self.apps_root, python="/p/python", popen=popen,
                                           probe=lambda: {"found": "/x/uv"},
                                           health=lambda port, path: (200, None, b"{}"))
        self.addCleanup(self.app.apps.close)

    def install_files(self):
        prog = self.ea.program_path({"name": "demo", "program": "demo-app"}, self.apps_root)
        prog.parent.mkdir(parents=True)
        prog.write_text("", encoding="utf-8")
        for name, text in (("key", "lp-app-k"), ("secret", "s3"), ("admin", "pw-1")):
            (self.apps_root / "demo" / name).write_text(text, encoding="utf-8")
        (self.apps_root / "demo" / "data").mkdir()

    def test_the_list_says_what_blocks_start(self):
        self.install_files()
        d = self.get_json("/api/apps")
        demo = d["apps"][0]
        self.assertEqual((demo["name"], demo["state"]), ("demo", "installed"))
        self.assertIn("Start a chat", demo["blocked"])

    def test_the_sign_in_password_needs_the_token_and_is_never_in_the_open_list(self):
        self.install_files()
        status, _ = self.post("/api/apps/credentials", {"name": "demo"}, token=False)
        self.assertEqual(status, 403)
        status, body = self.post("/api/apps/credentials", {"name": "demo"})
        self.assertEqual((status, body["password"]), (200, "pw-1"))
        self.assertNotIn("pw-1", json.dumps(self.get_json("/api/apps")))
        self.assertEqual(self.post("/api/apps/credentials", {"name": "nope"})[0], 404)

    def test_the_actions_need_the_token(self):
        for action in ("install", "start", "stop"):
            with self.subTest(action=action):
                status, _ = self.post(f"/api/apps/{action}", {"name": "demo"}, token=False)
                self.assertEqual(status, 403)
        self.assertEqual(self.started, [])

    def test_install_runs_the_installer(self):
        status, _ = self.post("/api/apps/install", {"name": "demo"})
        self.assertEqual(status, 202)
        self.assertEqual(self.started[0][0][1:3], [str(self.ea.INSTALLER), "demo"])

    def test_start_without_a_chat_is_refused_in_words(self):
        self.install_files()
        status, body = self.post("/api/apps/start", {"name": "demo"})
        self.assertEqual(status, 409)
        self.assertIn("Start a chat", body["error"])

    def test_start_points_the_app_at_the_guarded_address_and_the_guard_learns_its_key(self):
        self.install_files()
        proxy = unittest.mock.Mock(port=18081)
        with unittest.mock.patch.object(type(self.app), "guard_proxy", new_callable=unittest.mock.PropertyMock,
                                        return_value=proxy), \
                unittest.mock.patch.object(self.ea, "port_in_use", return_value=False):
            status, _ = self.post("/api/apps/start", {"name": "demo"})
            self.assertEqual(status, 202)
            self.assertEqual(self.started[-1][1]["env"]["OPENAI_API_BASE_URLS"], "http://127.0.0.1:18081/v1")
            self.assertEqual(self.app.guard.app_keys, {"lp-app-k": "demo"})
            status, body = self.post("/api/apps/stop", {"name": "demo"})
        self.assertEqual((status, body["state"]), (200, "installed"))

    def test_an_unknown_app_is_404(self):
        for action in ("install", "start", "stop"):
            with self.subTest(action=action):
                self.assertEqual(self.post(f"/api/apps/{action}", {"name": "nope"})[0], 404)

    def test_closing_the_page_stops_the_app_it_started(self):
        with unittest.mock.patch.object(self.app.apps, "close") as close:
            self.app.close()
        close.assert_called_once()


class TestPage(UiBase):
    def test_page_is_served_with_a_strict_policy(self):
        status, resp, raw = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"What will you use it for?", raw)
        csp = resp.getheader("Content-Security-Policy")
        self.assertIn("default-src 'none'", csp)
        self.assertNotIn("unsafe-inline", re.search(r"script-src[^;]*", csp).group(0))
        self.assertIn("connect-src 'self'", csp)
        self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")

    def test_page_loads_nothing_from_elsewhere(self):
        text = ui_server.PAGE.read_text(encoding="utf-8")
        self.assertNotRegex(text, r'(src|href)\s*=\s*"https?://')
        self.assertNotRegex(text, r"@import|url\(\s*[\"']?https?:")
        self.assertEqual([m for m in re.findall(r"fetch\(([^,)]*)", text) if m], ['"/api/session"', "path"])

    def test_subpages_load_nothing_from_elsewhere(self):
        for folder in ("tasks", "translation", "decisions"):
            text = (HERE.parent / "ui" / folder / "index.html").read_text(encoding="utf-8")
            self.assertNotRegex(text, r'(src|href)\s*=\s*"https?://', folder)
            self.assertNotRegex(text, r"@import|url\(\s*[\"']?https?:", folder)

    def test_page_has_the_tools_view(self):
        text = ui_server.PAGE.read_text(encoding="utf-8")
        for needle in ('id="v-tools"', 'id="tools-btn"', 'id="tools-list"', 'id="tools-recheck"', "/api/tools"):
            self.assertIn(needle, text)
        self.assertNotIn("innerHTML", text, "text from the server is only ever inserted as text")
        # Opening /#tools by link is a behaviour: tests/pages/page_harness.js checks it ("the /#tools link opens ...").

    def test_page_draws_its_symbols_instead_of_relying_on_emoji_fonts(self):
        """Tabs and badges use no emoji (🔥 ⚡ 💻 ...): Linux machines without a colour-emoji font show empty boxes,
        and Windows/macOS draw them in different styles. The page uses its own SVG icons."""
        text = ui_server.PAGE.read_text(encoding="utf-8")
        emoji = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")
        found = sorted({(text[:m.start()].count("\n") + 1, m.group()) for m in emoji.finditer(text)})
        self.assertEqual(found[:10], [], f"{len(found)} emoji in the page (line, char)")

    def test_every_view_has_a_heading_that_can_take_focus(self):
        """Moving focus to the heading tells screen readers that the view changed (checked in the page harness)."""
        text = ui_server.PAGE.read_text(encoding="utf-8")
        views = re.findall(r'<section class="view" id="v-([a-z]+)"', text)
        self.assertGreaterEqual(len(views), 8)
        for v in views:
            self.assertTrue(re.search(rf'<h1 id="{v}-title"[^>]*\btabindex="-1"', text), f"v-{v} has no focusable <h1 id={v}-title>")

    def test_guard_page_is_served_with_the_same_strict_policy(self):
        status, resp, raw = self.call("GET", "/guard")
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Guard", raw)
        self.assertIn("default-src 'none'", resp.getheader("Content-Security-Policy"))
        self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")

    def test_guard_page_loads_nothing_from_elsewhere_and_inserts_text_only_as_text(self):
        text = ui_server.GUARD_PAGE.read_text(encoding="utf-8")
        self.assertNotRegex(text, r'(src|href)\s*=\s*"https?://')
        self.assertNotRegex(text, r"@import|url\(\s*[\"']?https?:")
        self.assertNotIn("innerHTML", text, "what a model wrote is shown as text, never as HTML")
        self.assertEqual([m for m in re.findall(r"fetch\(([^,)]*)", text) if m], ['"/api/session"', "path"])

    def test_the_setup_page_links_to_the_guard(self):
        self.assertIn('href="/guard"', ui_server.PAGE.read_text(encoding="utf-8"))

    def test_guard_status_answers_before_any_chat_runs(self):
        g = self.get_json("/api/guard")
        self.assertIsNone(g["proxy"])
        self.assertEqual(g["verify"], [])
        self.assertEqual(g["chat"]["state"], "idle")
        self.assertGreaterEqual(len(g["guard"]["rules"]), 8)

    def test_guard_status_lists_what_other_processes_wrote_to_the_shared_log(self):
        """A model started from the terminal (guard_run.py) writes to the same log: the page shows it as 'elsewhere'."""
        # Its own log: the runner's log path outlives this test, so with --repeat the earlier runs' lines would be listed too.
        self.app.guard.log_file = self.tmp / "this-test-guard.log"
        guard_run_guard = guard.Guard(self.app.guard.log_file, writer="guard_run", system="Linux", mode="log")
        with unittest.mock.patch("guard.os.getpid", return_value=424242):
            guard_run_guard.record("info", "request", "from the terminal", prompt_text="a prompt", reply_text="a reply",
                                   **{"gen_ai.operation.name": "chat"})
        self.app.guard.record("info", "session", "this page's own line")
        g = self.get_json("/api/guard")
        self.assertEqual([(e["writer_pid"], e["kind"]) for e in g["elsewhere"]], [(424242, "request")])
        self.assertEqual(g["elsewhere"][0]["gen_ai.operation.name"], "chat")
        self.assertNotIn("a prompt", json.dumps(g), "the page does not show prompt or reply text: the server does not send it")

    def test_guard_status_checks_only_the_new_log_lines_each_time(self):
        """The page polls every 2 s: the second answer re-reads no old line, and is the same as a full check."""
        self.app.guard.log_file = self.tmp / "verifier-test-guard.log"
        for i in range(5):
            self.app.guard.record("info", "test", f"line {i}")
        first = self.app.guard_status()["log_check"]
        self.assertEqual((first["ok"], first["lines"]), (True, 5))
        second = self.app.guard_status()["log_check"]
        self.assertEqual(self.app.guard.verifier.parsed, 0)
        ok, lines, why = guard.verify_log(self.app.guard.log_file)
        self.assertEqual((second["ok"], second["lines"], second["why"]), (ok, lines, why))

    def rotated_log(self, name):
        self.app.guard.log_file = self.tmp / name
        self.app.guard.rot_lock_file = self.tmp / (name + ".lock")
        self.app.guard.max_bytes, self.app.guard.keep = 2500, 2
        for i in range(40):
            self.app.guard.record("info", "test", f"line {i} " + "pad " * 30)
        return self.app.guard.log_file

    def test_the_poll_checks_the_current_file_and_load_and_check_now_check_all_the_files(self):
        """The 2 s poll stays cheap (current file, incremental). Page load (GET /api/guard?full=1) and Check now
        (POST /api/guard/check) check every kept file against the next; the poll then goes on showing that answer."""
        log = self.rotated_log("chain-guard.log")
        self.assertIsNone(self.get_json("/api/guard")["log_check"]["chain"], "no full check yet")
        first = self.get_json("/api/guard?full=1")["log_check"]["chain"]
        self.assertEqual((first["ok"], first["why"]), (True, ""))
        self.assertIn("deleted", first["note"], "older files were deleted: said as information")
        older = log.with_name(log.name + ".1")
        older.write_bytes(older.read_bytes().replace(b"line", b"lXne", 1))
        poll = self.get_json("/api/guard")["log_check"]
        self.assertTrue(poll["ok"], "the poll reads the current file only")
        self.assertEqual(poll["chain"], first, "and shows the last full check unchanged")
        checked = self.post("/api/guard/check", {})[1]["log_check"]
        self.assertTrue(checked["ok"])
        self.assertFalse(checked["chain"]["ok"])
        self.assertIn(older.name, checked["chain"]["why"])
        self.assertEqual(self.get_json("/api/guard")["log_check"]["chain"], checked["chain"])

    def test_unknown_paths_are_404_and_there_is_no_file_serving(self):
        for path in ("/etc/passwd", "/../README.md", "/utils/model_setup.py", "/ui/setup/index.html"):
            self.assertEqual(self.call("GET", path)[0], 404, path)


@unittest.skipUnless(shutil.which("node"), "node is needed to run the page script")
class TestPageScript(unittest.TestCase):
    """The real <script> of the setup page, run by Node against a fake DOM / fetch / timers (tests/pages/page_harness.js)."""

    def test_script_is_valid_javascript(self):
        text = ui_server.PAGE.read_text(encoding="utf-8")
        script = text[text.index("<script>") + 8:text.index("</script>")]
        done = subprocess.run(["node", "--check", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_scenarios(self):
        done = subprocess.run(["node", str(HERE / "pages" / "page_harness.js"), str(ui_server.PAGE)],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 100, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_tasks_and_translation_scripts_are_valid_javascript(self):
        for folder in ("tasks", "translation", "decisions"):
            text = (HERE.parent / "ui" / folder / "index.html").read_text(encoding="utf-8")
            script = text[text.index("<script>") + 8:text.index("</script>")]
            done = subprocess.run(["node", "--check", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(done.returncode, 0, f"{folder}: {done.stderr}")

    def test_guard_page_script_is_valid_javascript(self):
        text = ui_server.GUARD_PAGE.read_text(encoding="utf-8")
        script = text[text.index("<script>") + 8:text.index("</script>")]
        done = subprocess.run(["node", "--check", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_guard_page_scenarios(self):
        """The Guard page's real script (tests/pages/guard_harness.js): idle, clean, alerts shown as text never markup,
        the event filter, a check that could not run, the setup page gone, Check now with the token, the
        Traces to MLflow switch."""
        done = subprocess.run(["node", str(HERE / "pages" / "guard_harness.js"), str(ui_server.GUARD_PAGE)],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 38, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_barometer_page_script_is_valid_javascript(self):
        text = ui_server.BAROMETER_PAGE.read_text(encoding="utf-8")
        script = text[text.index("<script>") + 8:text.index("</script>")]
        done = subprocess.run(["node", "--check", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        # Nothing is loaded from elsewhere. (The SVG namespace name http://www.w3.org/2000/svg is a name, not a request.)
        self.assertNotRegex(text, r"(?i)(src|href)\s*=\s*[\"']https?://|@import|url\(\s*[\"']?https?:|\son\w+=|<script[^>]+src=")

    def test_barometer_page_scenarios(self):
        """The New models page's real script (tests/pages/barometer_harness.js) on a snapshot made by the real
        barometer.assemble() (tests/barometer_fixture.py): never refreshed, the refresh flow, each view, labels,
        too-big rows, the download button, offline and partial, untrusted text, views and history, no "null", and the
        filter bar. F9 sends what barometer.select (the same rules `launchpad radar` prints) gives for every view under
        each filter and sort, on the fixture and on a variant where every row is from the same day, and the page must
        show the same rows in the same order."""
        import barometer
        import barometer_fixture
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            view = barometer_fixture.make_view(Path(folder) / "radar")
            fixture = Path(folder) / "view.json"
            fixture.write_text(json.dumps(view), encoding="utf-8")
            same_day = json.loads(json.dumps(view["snapshot"]))
            for row in same_day["rows"].values():
                row["created"] = "2026-12-01"
            filters = ([{}] + [{"family": f} for f in barometer.FAMILIES] + [{"good_for": g} for g in barometer.GOOD_FOR]
                       + [{"moe": True}, {"search": "q4_k_m"}, {"search": "Unsloth mistral"}, {"search": "zzz"},
                          {"family": "qwen", "sort": "smallest"}, {"moe": True, "search": "qwen", "sort": "name"}]
                       + [{"sort": s} for s in barometer.SORTS if s != "list"])
            cases = [{"variant": name, "view": v, "filter": f, "keys": [r["key"] for r in barometer.select(snap, v, **f)]}
                     for name, snap in (("base", view["snapshot"]), ("same-day", same_day)) for v in barometer.VIEWS for f in filters]
            parity = Path(folder) / "parity.json"
            parity.write_text(json.dumps(cases), encoding="utf-8")
            done = subprocess.run(["node", str(HERE / "pages" / "barometer_harness.js"), str(ui_server.BAROMETER_PAGE), str(fixture), str(parity)],
                                  capture_output=True, text=True, encoding="utf-8", timeout=180)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 35, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_design_and_theme_switch_scenarios(self):
        """tests/pages/look_harness.js runs the real ui/_shared/core.js with the real top bar: the two buttons, the link
        (?design=, ?theme=), a reload, blocked storage, an unknown name, and the link to a page on another port."""
        done = subprocess.run(["node", str(HERE / "pages" / "look_harness.js"), str(HERE.parent / "ui" / "_shared")],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 10, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_ocr_page_scenarios(self):
        """The OCR page's real script (tests/pages/ocr_harness.js) against a fake setup server: the engine panel in every state
        (not set up, idle, starting, running, stopping, failed, model missing), Start and Stop with their refusals,
        the token on every POST, reading and every failure message, and no runaway polling. Its real-browser check is
        test_browser.TestOcrPage."""
        done = subprocess.run(["node", str(HERE / "pages" / "ocr_harness.js"), str(HERE.parent / "ui" / "ocr" / "index.html")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 38, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_speech_page_scenarios(self):
        """The Speech lab page's real script (tests/pages/speech_harness.js) against a fake setup server and the fake microphone
        (tests/pages/fake_media.js): each engine card in every state (not installed, no model, not set up, licence before the
        download, ready, running, failed), Start and Stop with the token, Record with both engines (parts of 16000 bytes,
        in order, one in flight; device rates 48000 and 44100; the worklet, the script-processor fallback and a worklet
        that cannot load), the three microphone refusals, results shown as text, busy and failed engines, Stop sending the
        rest and calling finish, the queue warning, Copy and polling that stops. Its real-browser check is
        test_browser.TestSpeechPage."""
        done = subprocess.run(["node", str(HERE / "pages" / "speech_harness.js"), str(HERE.parent / "ui" / "speech" / "index.html")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 39, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_fake_microphone_scenarios(self):
        """tests/pages/fake_media.js, the fake microphone the Speech lab page's scenarios will use, runs its own scenarios:
        permission outcomes, the context's sample rate, both frame paths (audio worklet and script processor), stop
        and close records, the sources and the PCM16 helpers. It checks the fake behaves like the browser parts."""
        done = subprocess.run(["node", str(HERE / "pages" / "fake_media.js")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 14, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_tasks_and_translation_scenarios(self):
        done = subprocess.run(["node", str(HERE / "pages" / "subpages_harness.js"), str(HERE.parent / "ui")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 8, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])


    def test_decisions_page_scenarios(self):
        """The Decisions page's real script (tests/pages/decisions_harness.js): building choice, score and noul questions, the
        exact body posted to /v1/systemone, the README's example response, 400, 501 and a network failure said in
        words, markup shown as text, Remove, Decide disabled without a state or a question, the licence line."""
        done = subprocess.run(["node", str(HERE / "pages" / "decisions_harness.js"), str(HERE.parent / "ui" / "decisions" / "index.html")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 15, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

class TestGuards(UiBase):
    def test_a_connection_that_stops_sending_is_closed_not_kept_forever(self):
        """A request whose headers or body never finish must not hold a server thread for good (300 idle connections
        could hold 301 threads). Each connection has a timeout (ui_server.IDLE_TIMEOUT)."""
        self.assertGreater(ui_server.IDLE_TIMEOUT, 30, "long enough for a slow upload, short enough to free threads")
        with unittest.mock.patch.object(ui_server, "IDLE_TIMEOUT", 1):
            server = ThreadingHTTPServer(("127.0.0.1", 0), ui_server.make_handler(self.app))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10)
        self.addCleanup(conn.close)
        conn.sendall(b"POST /api/chat/stop HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 100\r\n\r\n{")
        started = time.monotonic()
        while conn.recv(4096):          # an answer, if any, then the close (b"")
            pass
        self.assertLess(time.monotonic() - started, 8, "closed by the server's timeout, not by this test's")

    def test_get_routes_with_side_effects_need_the_token(self):
        """A web page can fire a GET with <img src>, so the GETs that ask the network or write caches need the token."""
        with unittest.mock.patch.object(self.app, "more") as more, unittest.mock.patch.object(self.app.installer, "update_info") as update:
            for path in ("/api/more?use=chat", "/api/more?use=chat&all=1", "/api/llama"):
                self.assertEqual(self.call("GET", path)[0], 403, path)
                self.assertEqual(self.call("GET", path, headers={"X-LP-Token": "wrong"})[0], 403, path)
            more.assert_not_called()
            update.assert_not_called()
            more.return_value = {"models": []}
            update.return_value = {}
            self.assertEqual(self.call("GET", "/api/more?use=chat", headers={"X-LP-Token": self.app.token})[0], 200)
            self.assertEqual(self.call("GET", "/api/llama", headers={"X-LP-Token": self.app.token})[0], 200)
            more.assert_called_once()
            update.assert_called_once()

    def test_the_full_guard_check_needs_the_token(self):
        """GET /api/guard?full=1 reads every kept log file (up to 64 MB): a page on another site must not be able to make
        the setup page do that over and over with <img src>. The plain poll needs the token too."""
        with unittest.mock.patch("guard.verify_chain", return_value=(True, 0, "", "")) as chain:
            for headers in ({}, {"X-LP-Token": "wrong"}):
                self.assertEqual(self.call("GET", "/api/guard?full=1", headers=headers)[0], 403, headers)
            chain.assert_not_called()
            self.assertEqual(self.call("GET", "/api/guard", headers={"X-LP-Token": self.app.token})[0], 200)
            chain.assert_not_called()
            self.assertEqual(self.call("GET", "/api/guard?full=1", headers={"X-LP-Token": self.app.token})[0], 200)
            chain.assert_called_once()

    def test_read_only_gets_need_the_token_too(self):
        for path in ("/api/state", "/api/progress", "/api/barometer"):
            self.assertEqual(self.call("GET", path)[0], 403, path)
            self.assertEqual(self.call("GET", path, headers={"X-LP-Token": self.app.token})[0], 200, path)

    def test_the_retired_radar_routes_are_gone(self):
        """The Model radar's own list and history were merged into New models (/barometer, GET /api/barometer)."""
        for path in ("/api/radar", "/api/radar?sync=1", "/api/radar/history"):
            self.assertEqual(self.call("GET", path, headers={"X-LP-Token": self.app.token})[0], 404, path)

    def test_speech_worklet_has_one_exact_script_source(self):
        path = "/speech/capture.js"
        nonces = set()
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            status, resp, raw = self.call("GET", "/speech", host=host)
            self.assertEqual(status, 200)
            scripts = re.search(r"script-src ([^;]+)", resp.getheader("Content-Security-Policy")).group(1).split()
            nonce = re.search(rb'<script nonce="([^"]+)"', raw).group(1).decode()
            nonces.add(nonce)
            self.assertEqual(scripts, [f"http://{host}{path}", f"'nonce-{nonce}'"])
            status, resp, module = self.call("GET", path, host=host, headers={"X-LP-Token": self.app.token})
            self.assertEqual(status, 200)
            self.assertEqual(resp.getheader("Content-Type").split(";")[0], "text/javascript")
            self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
            self.assertEqual(module, (ui_server.SPEECH_PAGE.parent / "capture.js").read_bytes())
        self.assertEqual(len(nonces), 2)
        for url in (path, "/speech"):
            self.assertEqual(self.call("GET", url, host=f"unrelated.example:{self.port}", headers={"X-LP-Token": self.app.token})[0], 403)
        self.assertEqual(self.call("GET", path + ".other")[0], 404)

    def test_pages_get_a_fresh_script_nonce_each_time(self):
        for path in ("/", "/guard"):
            nonces = []
            for _ in range(2):
                status, resp, raw = self.call("GET", path)
                self.assertEqual(status, 200)
                csp = resp.getheader("Content-Security-Policy")
                script_src = re.search(r"script-src([^;]*)", csp).group(1)
                self.assertNotIn("unsafe-inline", script_src)
                self.assertNotIn("unsafe-eval", script_src)
                nonce = re.fullmatch(r"\s*'nonce-([A-Za-z0-9_-]{20,})'\s*", script_src).group(1)
                tags = re.findall(rb"<script\b[^>]*>", raw)
                self.assertTrue(tags, path)
                for tag in tags:
                    self.assertIn(f'nonce="{nonce}"'.encode(), tag, path)
                nonces.append(nonce)
            self.assertNotEqual(nonces[0], nonces[1], path)

    def test_pages_have_no_inline_handlers_or_script_urls(self):
        """The CSP would block them; this makes sure nobody adds one without noticing (setup and guard pages)."""
        for page in (ui_server.PAGE, ui_server.GUARD_PAGE):
            text = page.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?i)<[a-z][^>]*\son[a-z]+\s*=", page.name)
            self.assertNotRegex(text, r"(?i)javascript:", page.name)
            self.assertNotRegex(text, r"\beval\s*\(|new\s+Function\b|set(Timeout|Interval)\(\s*[\"'`]", page.name)

    def test_wrong_host_is_refused(self):
        for host in ("evil.example", f"evil.example:{self.port}", f"127.0.0.1:{self.port + 1}", "127.0.0.1"):
            self.assertEqual(self.call("GET", "/api/state", host=host, headers={"X-LP-Token": self.app.token})[0], 403, host)
        self.assertEqual(self.call("GET", "/api/state", host=f"localhost:{self.port}", headers={"X-LP-Token": self.app.token})[0], 200)

    def test_host_header_table_shared_with_the_guard(self):
        """The same table of Host headers is run against the guard proxy (test_guard.py): both refuse the same ones."""
        for pattern, ok in HOST_CASES:
            host = pattern.format(port=self.port, other=self.port + 1)
            if not host:
                continue                    # http.client always sends a Host header; an empty one is covered in the guard test
            self.assertEqual(self.call("GET", "/api/state", host=host, headers={"X-LP-Token": self.app.token})[0], 200 if ok else 403, host)

    def test_post_needs_the_token(self):
        self.assertEqual(self.post("/api/install", {"id": "x"}, token=False)[0], 403)
        self.assertEqual(self.post("/api/install", {"id": "x"}, headers={"X-LP-Token": "wrong"})[0], 403)

    def test_a_non_ascii_token_header_is_refused_with_403_not_a_dropped_connection(self):
        """secrets.compare_digest raises TypeError on a str holding non-ASCII text; the token check must not let that
        kill the request thread and leave the client with no answer. http.client sends the str as latin-1 (0xE9 for 'é')."""
        status, _, raw = self.call("POST", "/api/install", {"id": "x"}, {"X-LP-Token": "café"})
        self.assertEqual(status, 403, raw)

    def test_refused_post_with_a_body_is_answered_cleanly(self):
        """The server reads the body before it answers 403. If it did not, the client would get a connection reset
        (WinError 10054) instead of the 403, which shows as a random failure of the suite (rule 8)."""
        body = {"id": "x" * 3000}
        for i in range(40):
            self.assertEqual(self.post("/api/install", body, token=False)[0], 403, i)
            self.assertEqual(self.post("/api/install", body, headers={"Origin": "https://evil.example"})[0], 403, i)
            self.assertEqual(self.call("POST", "/api/install", body, host="evil.example")[0], 403, i)

    def test_post_from_another_origin_is_refused(self):
        self.assertEqual(self.post("/api/install", {"id": "x"}, headers={"Origin": "https://evil.example"})[0], 403)

    def test_cannot_download_what_was_never_offered(self):
        status, out = self.post("/api/install", {"id": "evil/Repo|payload.gguf"})
        self.assertEqual(status, 404)
        self.assertEqual(self.app.snapshot()["state"], "idle")
        self.assertEqual(self.post("/api/install", {"repo": "a/b", "file": "c.gguf"})[0], 404)   # no raw names accepted

    def test_bad_bodies(self):
        status, _, _ = self.call("POST", "/api/install", None, {"X-LP-Token": self.app.token})
        self.assertEqual(status, 404)           # empty body: nothing to install


class TestToolsApi(UiBase):
    """/api/tools: the dashboard's view of utils/detect_tools.py (same code as the command line)."""

    def setUp(self):
        super().setUp()
        self.probe = FakeProbe("Linux", files=["/usr/local/bin/ollama"], path={"ollama": "/usr/local/bin/ollama"},
                               output={"/usr/local/bin/ollama": "ollama version is 0.5.1"},
                               pkgs={"unsloth": "2025.9.1"}, dirs=["/home/me/.lmstudio"])
        self.app.probe = self.probe

    def tools(self, query=""):
        data = self.get_json("/api/tools" + query)
        return data, {t["id"]: t for t in data["tools"]}

    def test_read_only_inventory(self):
        self.app.probe = FakeProbe("Darwin", env={"HF_HOME": str(self.tmp / "hf")})
        self.app.probe.home = str(self.tmp)
        self.app.ocr.model_installed = lambda: False
        self.app.transcribe.model_installed = lambda: True
        self.app.probe.env["OLLAMA_MODELS"] = str(self.tmp / "ollama")
        for file in ("ollama/manifests/registry.ollama.ai/library/qwen/latest",
                     ".lmstudio/models/org/model/text.gguf", ".lmstudio/models/org/model/mmproj-x.gguf",
                     "hf/hub/models--google--Gemma/snapshots/123/model.gguf",
                     "hf/hub/models--google--Gemma/snapshots/456/model.gguf",
                     ".lmstudio/models/org/model/bad.gguf.part"):
            path = self.tmp / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"test")
        url = "/api/models?inventory=1"
        self.assertEqual(self.call("GET", url)[0], 403)
        d = self.get_json(url)
        self.assertEqual(d["models"], [])
        self.assertCountEqual([(m["source"], m["name"]) for m in d["other"]],
                              [("Ollama", "qwen:latest"), ("LM Studio", "org/model/text.gguf"),
                               ("Hugging Face", "google/Gemma/model.gguf"), ("Labs", "Nemotron 3.5 ASR")])
        self.assertTrue(any(not check["count"] for check in d["searched"]))
        self.assertNotIn("other", self.get_json("/api/models"))

    def test_sync_machine(self):
        old = self.app.hw
        self.hw = ms.Hw(ram_mb=65536, cores=12, gpu_kind="none")
        self.assertEqual(self.post("/api/hardware/sync", {}, token=False)[0], 403)
        self.assertIs(self.app.hw, old)
        code, result = self.post("/api/hardware/sync", {})
        self.assertEqual((code, result["ram_gb"], self.app.hw), (200, 64, self.hw))
        self.hw = ms.Hw(ram_mb=0, cores=1)
        self.assertEqual(self.post("/api/hardware/sync", {})[0], 503)
        self.assertEqual(self.app.state()["ram_gb"], 64)

    def test_reports_every_tool_with_status_and_version(self):
        data, by_id = self.tools()
        self.assertEqual(data["schema"], 1)
        self.assertEqual(list(by_id), ["ollama", "llama-cpp", "lmstudio", "lemonade", "unsloth"])
        self.assertEqual((by_id["ollama"]["status"], by_id["ollama"]["version"]), ("installed", "0.5.1"))
        self.assertEqual(by_id["unsloth"]["status"], "installed")
        self.assertEqual(by_id["lmstudio"]["status"], "data-only")
        self.assertEqual(by_id["llama-cpp"]["status"], "not-found")

    def test_same_answer_as_the_command_line(self):
        import detect_tools
        cli = detect_tools.detect(FakeProbe("Linux", files=["/usr/local/bin/ollama"],
                                            path={"ollama": "/usr/local/bin/ollama"},
                                            output={"/usr/local/bin/ollama": "ollama version is 0.5.1"},
                                            pkgs={"unsloth": "2025.9.1"}, dirs=["/home/me/.lmstudio"]))
        _, by_id = self.tools()
        for t in cli["tools"]:
            for key in ("status", "version", "evidence"):
                self.assertEqual(by_id[t["id"]][key], t[key], (t["id"], key))

    def test_evidence_is_included_and_checked_locations_only_on_request(self):
        _, by_id = self.tools()
        self.assertEqual(by_id["ollama"]["evidence"][0]["kind"], "on-PATH")
        self.assertNotIn("searched", by_id["ollama"])
        _, verbose = self.tools("?verbose=1")
        self.assertIn({"check": "PATH", "target": "lms", "found": False}, verbose["lmstudio"]["searched"])

    def test_tool_filter(self):
        data, by_id = self.tools("?tool=unsloth&tool=ollama")
        self.assertEqual([t["id"] for t in data["tools"]], ["unsloth", "ollama"])
        self.assertEqual(self.call("GET", "/api/tools?tool=nope", headers={"X-LP-Token": self.app.token})[0], 400)

    def test_hints_tell_the_user_what_to_do_next(self):
        _, by_id = self.tools()
        for t in by_id.values():
            self.assertTrue(t["hint"]["install"], t["id"])
            self.assertNotRegex(t["hint"]["install"], r"https?://", "hints are plain text, never links")
        self.assertTrue(by_id["ollama"]["hint"]["start"], "installed: how to start it")
        self.assertNotIn("start", by_id["llama-cpp"]["hint"], "not installed: nothing to start")

    def hint_for(self, tool_id, probe):
        self.app.probe = probe
        data = self.get_json("/api/tools?tool=" + tool_id)
        return data["tools"][0]["status"], data["tools"][0]["hint"]

    def test_start_hint_needs_the_program_that_the_command_runs(self):
        """'Installed' via a Python package, an app bundle, or llama-cli alone shows no start command, because it
        could not work (the serve script needs llama-server; `lms` may not be on PATH)."""
        cases = [
            # (tool, fake machine, expect a start command?)
            ("llama-cpp", FakeProbe("Linux", pkgs={"llama-cpp-python": "0.3.1"}), False),
            ("llama-cpp", FakeProbe("Linux", files=["/usr/local/bin/llama-cli"],
                                    path={"llama-cli": "/usr/local/bin/llama-cli"}), False),
            ("llama-cpp", FakeProbe("Linux", files=["/usr/local/bin/llama-server"],
                                    path={"llama-server": "/usr/local/bin/llama-server"}), True),
            ("lmstudio", FakeProbe("Darwin", dirs=["/Applications/LM Studio.app"]), False),
            ("lmstudio", FakeProbe("Darwin", files=["/Users/me/.lmstudio/bin/lms"],
                                   path={"lms": "/Users/me/.lmstudio/bin/lms"}), True),
            ("ollama", FakeProbe("Darwin", dirs=["/Applications/Ollama.app"]), False),
            ("ollama", FakeProbe("Linux", files=["/usr/local/bin/ollama"],
                                 path={"ollama": "/usr/local/bin/ollama"}), True),
            ("ollama", FakeProbe("Windows", files=[r"C:\Users\me\AppData\Local\Programs\Ollama\ollama.exe"],
                                 path={"ollama": r"C:\Users\me\AppData\Local\Programs\Ollama\ollama.exe"}), True),
            # found, but not where the command will look: a bare command would fail
            ("ollama", FakeProbe("Windows", files=[r"C:\Users\me\AppData\Local\Programs\Ollama\ollama.exe"]), False),
            ("lmstudio", FakeProbe("Darwin", files=["/Users/me/.lmstudio/bin/lms"]), False),
            ("llama-cpp", FakeProbe("Linux", files=["/usr/local/bin/llama-server"]), False),
            ("llama-cpp", FakeProbe("Linux", files=["/home/me/.local/bin/llama-server"]), False),
            # the serve script itself looks in the project's bin folder and ~/llama.cpp/build/bin
            ("llama-cpp", FakeProbe("Linux", files=["/home/me/proj/bin/llama-server"]), True),
            ("llama-cpp", FakeProbe("Linux", files=["/home/me/llama.cpp/build/bin/llama-server"]), True),
            ("llama-cpp", FakeProbe("Windows", files=[r"C:\proj\bin\llama-server.exe"]), True),
            ("llama-cpp", FakeProbe("Linux", files=["/opt/x/llama-server"], env={"LLAMA_SERVER": "/opt/x/llama-server"}), True),
        ]
        for tool_id, probe, expect_start in cases:
            with self.subTest(tool=tool_id, machine=probe.system, expect_start=expect_start):
                status, hint = self.hint_for(tool_id, probe)
                self.assertEqual(status, "installed")
                self.assertEqual("start" in hint, expect_start, hint)
                self.assertEqual("setup" in hint, not expect_start, "no start command means: say what is missing")
                self.assertTrue(hint["install"])

    def test_setup_message_names_the_missing_piece(self):
        _, hint = self.hint_for("llama-cpp", FakeProbe("Linux", pkgs={"llama-cpp-python": "0.3.1"}))
        self.assertIn("llama-server", hint["setup"])
        _, hint = self.hint_for("lmstudio", FakeProbe("Darwin", dirs=["/Applications/LM Studio.app"]))
        self.assertIn("lms", hint["setup"])
        _, hint = self.hint_for("ollama", FakeProbe("Darwin", dirs=["/Applications/Ollama.app"]))
        self.assertIn("ollama", hint["setup"])

    def test_setup_hint_says_where_the_program_is_when_it_is_not_reachable(self):
        _, hint = self.hint_for("lmstudio", FakeProbe("Darwin", files=["/Users/me/.lmstudio/bin/lms"]))
        self.assertIn("/Users/me/.lmstudio/bin/lms", hint["setup"])
        self.assertIn("PATH", hint["setup"])
        _, hint = self.hint_for("llama-cpp", FakeProbe("Linux", files=["/usr/local/bin/llama-server"]))
        self.assertIn("/usr/local/bin/llama-server", hint["setup"])
        self.assertIn("LLAMA_SERVER", hint["setup"])

    def test_nothing_to_set_up_when_not_installed_or_when_there_is_nothing_to_start(self):
        _, hint = self.hint_for("ollama", FakeProbe("Linux"))
        self.assertEqual(sorted(hint), ["install"])
        status, hint = self.hint_for("unsloth", FakeProbe("Linux", pkgs={"unsloth": "1.0"}))
        self.assertEqual((status, sorted(hint)), ("installed", ["install"]), "unsloth has no start command")

    def test_checking_only_runs_version_flags(self):
        self.tools()
        self.assertEqual(self.probe.ran, [["/usr/local/bin/ollama", "--version"]])

    def test_it_is_read_only(self):
        self.assertEqual(self.post("/api/tools", {})[0], 404)
        self.assertEqual(self.probe.ran, [])

    def test_wrong_host_is_refused(self):
        self.assertEqual(self.call("GET", "/api/tools", host="evil.example", headers={"X-LP-Token": self.app.token})[0], 403)

    def test_a_crash_in_detection_is_a_clean_error_not_a_dead_page(self):
        def boom(name):
            raise RuntimeError("disk on fire")
        self.probe.which = boom
        status, _, raw = self.call("GET", "/api/tools", headers={"X-LP-Token": self.app.token})
        self.assertEqual(status, 500)
        self.assertIn("error", json.loads(raw))
        self.assertEqual(self.call("GET", "/api/state", headers={"X-LP-Token": self.app.token})[0], 200, "server still alive")


class TestSetupPageAddress(unittest.TestCase):
    def test_the_page_can_reopen_its_port_at_once_except_on_windows(self):
        """A port in TIME_WAIT after a quick restart must not push the page off its usual port. chat_server's probe
        reuses the address off Windows; on Windows reuse would let another program share (and read) the port, so it
        stays off there. The OS is pinned (rule 2): the socket layer the process really has (sys.platform) decides, not
        platform.system(), which a --as persona fakes on real sockets. So platform.system() lies here."""
        for real, told, reuse in (("linux", "Windows", True), ("darwin", "Windows", True), ("win32", "Darwin", False)):
            with self.subTest(sys_platform=real), unittest.mock.patch.object(sys, "platform", real), \
                    unittest.mock.patch("platform.system", return_value=told):
                server = ui_server.Server(("127.0.0.1", 0), BaseHTTPRequestHandler)
                self.addCleanup(server.server_close)
                self.assertEqual(bool(server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR)), reuse)


class TestToolHintsCoverEveryTool(unittest.TestCase):
    def test_every_detected_tool_has_an_install_hint(self):
        self.assertEqual(set(setup_common.INSTALL_HINTS), set(ui_server.detect_tools.SPECS))

    def test_every_tool_gets_a_text_install_hint_on_every_system(self):
        """The page shows hint.install as-is: a missing 'default' key or a non-text value would break /api/tools."""
        for system in ("Windows", "Darwin", "Linux"):
            app = ui_server.App.__new__(ui_server.App)
            app.probe = FakeProbe(system)
            for tool in app.tools()["tools"]:
                with self.subTest(system=system, tool=tool["id"]):
                    install = tool["hint"]["install"]
                    self.assertIsInstance(install, str)
                    self.assertTrue(install.strip())

    def test_a_failed_package_manager_check_names_where_builds_come_from_not_a_readme_step(self):
        """The README has no install steps (only a brew and a winget line), so no hint may send people to them."""
        class Broken(FakeProbe):
            def which(self, name):
                raise OSError("no PATH")
        for system in ("Windows", "Darwin", "Linux"):
            for tool in ("llama-cpp", "unsloth"):
                with self.subTest(system=system, tool=tool):
                    text = ui_server.install_hint(tool, Broken(system))["install"]
                    self.assertNotIn("README", text)
                    self.assertIn("Could not check this computer for a package manager.", text)
            llama = ui_server.install_hint("llama-cpp", Broken(system))["install"]
            self.assertIn("github.com/ggml-org/llama.cpp/releases", llama)
            self.assertIn("bin folder", llama)

    def test_every_install_text_is_free_of_readme_steps(self):
        for system in ("Windows", "Darwin", "Linux"):
            for tool in setup_common.INSTALL_HINTS:
                self.assertNotIn("README", ui_server.install_hint(tool, FakeProbe(system))["install"], (system, tool))
        self.assertNotIn("README", ui_server.PAGE.read_text(encoding="utf-8").split("<script>", 1)[1],
                         "the page's own script never sends anyone to README install steps")


class TestApi(UiBase):
    def test_now_gives_this_computer_now_and_the_last_reply_speed(self):
        """GET /api/now: the Guard page's "This computer now" card. The figures come from live_stats (faked here: rule
        2); the speed is the newest activity entry's tps, which llama-server measured itself (guard.parse_speed)."""
        class FakeSampler:
            def read(self):
                return {"memory": {"total_mb": 16384, "used_mb": 8192}, "cpu": {"percent": 12}, "gpus": [], "looked": ["x"]}
        self.app.now = FakeSampler()
        r = self.get_json("/api/now")
        self.assertEqual((r["memory"], r["cpu"], r["gpus"], r["looked"]), ({"total_mb": 16384, "used_mb": 8192}, {"percent": 12}, [], ["x"]))
        self.assertIsNone(r["speed"], "no reply yet: no speed, never a guess")
        self.app.guard.review("/v1/chat/completions", b"{}", json.dumps({"timings": {"predicted_per_second": 17.25}}).encode(), False)
        self.app.guard.review("/v1/chat/completions", b"{}", b"{}", False)       # a reply that does not say keeps the last figure
        self.assertEqual(self.get_json("/api/now")["speed"], {"tps": 17.2, "model": ""})

    def test_now_shares_one_reading_between_pages_that_poll_together(self):
        """Home and the Guard page both poll /api/now every 5 seconds, and a reading may run nvidia-smi: the server's
        sampler hands a reading under 2 seconds old to the next page instead of reading again (live_stats.Sampler)."""
        app = ui_server.App(ms, probe=FakeProbe("Linux"))
        self.assertGreaterEqual(app.now.fresh, 2.0)
        self.assertLess(app.now.fresh, 5.0, "a page polling every 5 s must still get a new reading each time")

    def test_state(self):
        s = self.get_json("/api/state")
        self.assertEqual((s["ram_gb"], s["vram_gb"], s["mode"]), (16, 8, "gpu"))
        self.assertNotIn("token", s)
        self.assertIn("serve", s["serve_cmd"])

    def test_recommend_comes_from_the_catalog(self):
        m = self.get_json("/api/recommend?use=coding")["models"]
        self.assertTrue(m)
        self.assertTrue(all(x["id"] in self.app.offered for x in m))
        self.assertTrue({"title", "size_h", "verdict", "where", "tps", "have"} <= set(m[0]))
        self.assertEqual((m[0]["ctx"], m[0]["tps_source"], m[0]["memory_from"]), (4096, "estimate", "estimate"))
        self.assertGreater(m[0]["need_mb"] * 1048576, m[0]["size"])
        self.assertNotIn("Q4_K_M", m[0]["title"])                       # the quantization is not part of the headline
        self.assertEqual(self.get_json("/api/recommend?use=nonsense")["models"], self.get_json("/api/recommend?use=chat")["models"])

    def test_a_card_carries_the_licence_and_where_to_read_it(self):
        """The licence is on the card before Get is pressed. A model with no stated licence, or one that is not
        a common open licence, is marked so the page asks the user to read it first."""
        top = self.get_json("/api/recommend?use=chat")["models"][0]
        self.assertEqual((top["licence"], top["licence_check"]), ("apache-2.0", False))
        self.assertEqual(top["licence_url"], f"https://huggingface.co/{top['repo']}")
        row = {"name": "G-Q4", "size": 5, "tps": 20, "mode": "gpu", "files": [("g.gguf", 5)], "repo": "o/G-GGUF"}
        for licence in ("gemma", ""):
            card = self.app.card({**row, "licence": licence})
            self.assertEqual((card["licence"], card["licence_check"]), (licence, True))

    def test_a_card_that_is_not_rated_ok_is_a_tight_fit_and_says_why(self):
        row = {"name": "G", "size": 5, "tps": 20, "mode": "gpu", "files": [("g-IQ2_M.gguf", 5)], "repo": "o/G-GGUF"}
        card = self.app.card({**row, "rating": "squeezed", "rating_note": "cut to about 2 bits"})
        self.assertEqual((card["verdict"], card["rating_note"]), ("tight", "cut to about 2 bits"))
        card = self.app.card({**row, "rating": "ok", "rating_note": ""})
        self.assertEqual((card["verdict"], card["rating_note"]), ("smooth", ""))

    def test_more_searches_the_hub(self):
        d = self.get_json("/api/more?use=chat")
        repos = [x["repo"] for x in d["models"]]
        self.assertIn("bartowski/Mid-8B-GGUF", repos)
        self.assertNotIn("random/Hyped-7B-GGUF", repos)
        self.assertIn("random/Hyped-7B-GGUF", [x["repo"] for x in self.get_json("/api/more?use=chat&all=1")["models"]])

    def test_more_reads_memory_from_each_shown_models_header(self):
        self.header_file = HERE / "fixtures" / "llama-shape.gguf"
        d = self.get_json("/api/more?use=chat")
        mid = next(x for x in d["models"] if x["repo"] == "bartowski/Mid-8B-GGUF")
        self.assertEqual(mid["memory_from"], "header")
        self.assertEqual(mid["need_mb"], mid["size"] // 1048576 + 512 + 600)
        self.header_file = None
        d = self.get_json("/api/more?use=chat")
        self.assertEqual({x["memory_from"] for x in d["models"]}, {"estimate"})

    def test_more_when_offline(self):
        self.fake_http_get = unittest.mock.Mock(side_effect=urllib.error.URLError("offline"))
        unittest.mock.patch.object(hub, "http_get", self.fake_http_get).start()
        self.addCleanup(unittest.mock.patch.stopall)
        error = self.get_json("/api/more?use=chat")["error"]
        self.assertIn("network, firewall or proxy: offline", error)
        self.assertNotIn("gated", error)

    def test_more_behind_a_proxy_that_refuses_the_connection_names_the_proxy(self):
        refused = urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))
        unittest.mock.patch.object(hub, "http_get", unittest.mock.Mock(side_effect=refused)).start()
        self.addCleanup(unittest.mock.patch.stopall)
        error = self.get_json("/api/more?use=chat")["error"]
        self.assertIn("network, firewall or proxy: Tunnel connection failed: 403 Forbidden", error)
        self.assertNotIn("gated", error)

    def test_more_when_the_site_answers_with_an_error_says_that_not_the_network(self):
        gone = urllib.error.HTTPError("https://huggingface.co/api/models", 503, "x", {}, io.BytesIO(b""))
        self.addCleanup(gone.close)
        unittest.mock.patch.object(hub, "http_get", unittest.mock.Mock(side_effect=gone)).start()
        self.addCleanup(unittest.mock.patch.stopall)
        error = self.get_json("/api/more?use=chat")["error"]
        self.assertIn("HTTP 503", error)
        self.assertNotIn("network, firewall or proxy", error)



class TestInstall(UiBase):
    def wait_for(self, *states):
        j = wait_until(self.app.snapshot, lambda j: j["state"] in states)
        if j["state"] not in states:
            self.fail(f"job stuck: {j}")
        return j

    def test_download_test_and_record(self):
        top = self.get_json("/api/recommend?use=chat")["models"][0]
        status, _ = self.post("/api/install", {"id": top["id"]})
        self.assertEqual(status, 202)
        j = self.wait_for("done", "error")
        self.assertEqual((j["state"], j["bench"], j["tps"]), ("done", "ok", 42))
        self.assertEqual([state.get(k) for k in ("dl_active", "dl_state", "dl_bench")], ["0", "done", "ok"],
                         "the state file says the same: a terminal and the next start read that")
        self.assertEqual(j["done"], j["total"])
        self.assertEqual(self.get_json("/api/progress")["state"], "done")
        self.assertTrue(any(ms.models_dir().glob("*.gguf")))
        self.assertEqual(ms.state_get("installed_repo"), top["repo"])
        self.assertTrue(self.get_json("/api/recommend?use=chat")["models"][0]["have"])
        self.assertEqual(j["speed_notes"], [], "a fast run has nothing to explain")

    def test_a_slow_speed_test_comes_back_with_its_reasons(self):
        note = {"code": "gpu_unused", "text": "cannot use your graphics card", "fix": "Get llama.cpp"}

        def slow(path, size, hw):
            ms.state_update({"measured_tps": 3, "speed_notes": json.dumps([note])})
            return 0
        unittest.mock.patch.object(ms, "check_model_speed", slow).start()
        self.addCleanup(unittest.mock.patch.stopall)
        top = self.get_json("/api/recommend?use=chat")["models"][0]
        self.post("/api/install", {"id": top["id"]})
        j = self.wait_for("done", "error")
        self.assertEqual(j["speed_notes"], [note])

    def test_same_filename_from_another_repo_is_downloaded_not_reused(self):
        row = {"name": "Same-Q4", "size": 5, "tps": 20, "mode": "gpu", "files": [("model.gguf", 5)]}
        a = self.app.card({**row, "repo": "o/A-GGUF"})
        b = self.app.card({**row, "repo": "o/B-GGUF"})
        self.post("/api/install", {"id": a["id"]})
        self.wait_for("done")
        self.assertTrue(self.app.card({**row, "repo": "o/A-GGUF"})["have"])
        self.assertFalse(self.app.card({**row, "repo": "o/B-GGUF"})["have"])
        parts = []
        unittest.mock.patch.object(downloads, "download_part", lambda repo, f, size, expected, on_progress=None, **kw: parts.append(repo) or self.fake_download(repo, f, size, on_progress)).start()
        self.addCleanup(unittest.mock.patch.stopall)
        self.post("/api/install", {"id": b["id"]})
        self.wait_for("done")
        self.assertEqual(parts, ["o/B-GGUF"])
        self.assertEqual(len(list(ms.models_dir().glob("*.gguf"))), 2)

    def test_a_download_that_meets_a_comparison_of_another_program_says_why(self):
        """compare.py in a terminal: the page cannot see it as busy, the lock does."""
        mid = self.get_json("/api/recommend?use=chat")["models"][0]["id"]
        with running_comparison():
            self.assertEqual(self.post("/api/install", {"id": mid})[0], 202)
            j = self.wait_for("done", "error")
        self.assertEqual(j["state"], "error", j)
        self.assertIn("A model comparison or a blind test is running.", j["error"])
        self.assertFalse(any(ms.models_dir().glob("*.gguf")))

    def test_one_download_at_a_time(self):
        gate = threading.Event()

        def slow(repo, f, size, expected, on_progress=None, revision="", *, prefix=0):
            gate.wait(5)
            return self.fake_download(repo, f, size, on_progress, prefix)
        unittest.mock.patch.object(downloads, "download_part", slow).start()
        self.addCleanup(unittest.mock.patch.stopall)
        ids = [m["id"] for m in self.get_json("/api/recommend?use=chat")["models"]]
        self.assertEqual(self.post("/api/install", {"id": ids[0]})[0], 202)
        self.assertEqual(self.post("/api/install", {"id": ids[1]})[0], 409)
        gate.set()
        self.wait_for("done")

    def test_failed_download_reports_an_error(self):
        unittest.mock.patch.object(downloads, "download_part", self.failing_part()).start()
        self.addCleanup(unittest.mock.patch.stopall)
        mid = self.get_json("/api/recommend?use=chat")["models"][0]["id"]
        self.post("/api/install", {"id": mid})
        j = self.wait_for("error")
        self.assertEqual(j["error"], setup_common.DOWNLOAD_ERRORS["network"])
        self.assertIn("resume", j["error"])
        self.assertEqual((ms.state_get("dl_active"), ms.state_get("dl_state")), ("0", "error"))

    def test_split_model_downloads_every_part(self):
        parts = []
        unittest.mock.patch.object(downloads, "download_part", lambda repo, f, size, expected, on_progress=None, revision="", *, prefix=0: parts.append(f) or self.fake_download(repo, f, size, on_progress, prefix)).start()
        self.addCleanup(unittest.mock.patch.stopall)
        card = self.app.card({"repo": "o/Big-GGUF", "name": "Big-Q4_K_M", "size": 9, "tps": 20, "mode": "gpu",
                              "files": [("Big-Q4_K_M-00001-of-00002.gguf", 5), ("Big-Q4_K_M-00002-of-00002.gguf", 4)]})
        self.assertEqual(card["title"], "Big")
        self.post("/api/install", {"id": card["id"]})
        self.wait_for("done")
        self.assertEqual(parts, ["Big-Q4_K_M-00001-of-00002.gguf", "Big-Q4_K_M-00002-of-00002.gguf"])

    def test_progress_reaches_the_state_file_rarely_but_exactly_at_part_ends(self):
        """Each write rewrites the whole state file, so per-chunk progress is throttled; the page's own job
        record still follows every chunk, and the file is exact after each part and at the end."""
        writes, seen_in_job, state_at_part_start = [], [], []
        real_update = state.update

        def update(mapping):
            if "dl_done" in mapping:
                writes.append(mapping["dl_done"])
            real_update(mapping)

        def many_chunks(repo, f, size, expected, on_progress=None):
            state_at_part_start.append(ms.state_get("dl_done"))
            for done in range(1, size + 1):
                on_progress(done)
                seen_in_job.append(self.app.job["done"])
            return self.fake_download(repo, f, size)
        unittest.mock.patch.object(downloads, "download_part", many_chunks).start()
        unittest.mock.patch.object(state, "update", update).start()     # the page's download writes through state.update
        log = unittest.mock.patch("sys.stderr", io.StringIO()).start()
        self.addCleanup(unittest.mock.patch.stopall)
        card = self.app.card({"repo": "o/Big-GGUF", "name": "Big-Q4_K_M", "size": 600, "tps": 20, "mode": "gpu",
                              "files": [("Big-Q4_K_M-00001-of-00002.gguf", 300), ("Big-Q4_K_M-00002-of-00002.gguf", 300)]})
        self.post("/api/install", {"id": card["id"]})
        self.wait_for("done")
        self.assertEqual(seen_in_job, list(range(1, 601)), "the page's own record follows every callback")
        self.assertTrue(writes, "the download's progress went through the patched state.update")
        chunk_writes = [w for w in writes if w not in (0, 300, 600)]
        self.assertLess(len(chunk_writes), 20, f"600 callbacks wrote {len(chunk_writes)} times")
        self.assertEqual(state_at_part_start, ["0", "300"], "the file is exact at the end of part 1")
        self.assertEqual(ms.state_get("dl_done"), "600")
        self.assertIn("Starting download", log.getvalue())
        self.assertIn("Download complete", log.getvalue())
        self.assertNotIn("\r", log.getvalue(), "redirected stderr must not log a progress bar for every chunk")

    def test_download_progress_bar_still_reaches_a_terminal(self):
        terminal = io.StringIO()
        terminal.isatty = lambda: True
        top = self.get_json("/api/recommend?use=chat")["models"][0]
        with unittest.mock.patch("sys.stderr", terminal):
            self.post("/api/install", {"id": top["id"]})
            self.assertEqual(self.wait_for("done", "error")["state"], "done")
        self.assertIn("\r[LAUNCHPAD] [", terminal.getvalue())
        self.assertIn("100%", terminal.getvalue())

    def test_a_checksum_mismatch_is_named_on_the_page_not_blamed_on_the_connection(self):
        fetched = []

        def write(url, part, size):
            fetched.append(url)
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"y" * size)
        wrong = {"siblings": [{"rfilename": "m.gguf", "size": 4, "lfs": {"sha256": "0" * 64, "size": 4}}]}
        for module, target, value in ((downloads, "download_part", REAL_PART), (hub, "published_hashes", REAL_PUBLISHED),
                                      (hub, "fetch_file", fake_fetch(write, digest=None)),
                                      (hub, "http_get", lambda url, timeout=25: json.dumps(wrong))):
            unittest.mock.patch.object(module, target, value).start()
        self.addCleanup(unittest.mock.patch.stopall)
        card = self.app.card({"repo": "o/M-GGUF", "name": "M-Q4", "size": 4, "tps": 20, "mode": "gpu", "files": [("m.gguf", 4)]})
        self.post("/api/install", {"id": card["id"]})
        j = self.wait_for("error")
        self.assertEqual(len(fetched), 1, "the file was fetched, and refused after it arrived")
        self.assertEqual(j["error"], setup_common.DOWNLOAD_ERRORS["checksum"])
        self.assertIn("checksum", j["error"])
        self.assertNotIn("connection", j["error"])

    def test_a_split_model_with_one_part_lacking_a_checksum_is_refused_before_any_part_is_written(self):      # S3, S5
        """The page has no hash to show at listing time, so Download stays and the refusal is shown after pressing it.
        Nothing is fetched: not even the part that has a published checksum."""
        first, second = "Big-Q4_K_M-00001-of-00002.gguf", "Big-Q4_K_M-00002-of-00002.gguf"
        answer = {"siblings": [{"rfilename": first, "size": 5, "lfs": {"sha256": "0" * 64, "size": 5}},
                            {"rfilename": second, "size": 4}]}
        fetched = []
        for module, target, value in ((downloads, "download_part", REAL_PART), (hub, "published_hashes", REAL_PUBLISHED),
                                      (hub, "fetch_file", lambda *a: fetched.append(a)),
                                      (hub, "http_get", lambda url, timeout=25: json.dumps(answer))):
            unittest.mock.patch.object(module, target, value).start()
        self.addCleanup(unittest.mock.patch.stopall)
        card = self.app.card({"repo": "o/Big-GGUF", "name": "Big-Q4_K_M", "size": 9, "tps": 20, "mode": "gpu",
                              "files": [(first, 5), (second, 4)]})
        self.post("/api/install", {"id": card["id"]})
        j = self.wait_for("error")
        self.assertIn("SHA-256", j["error"])
        self.assertEqual(fetched, [])
        folder = ms.models_dir()
        self.assertEqual(sorted(folder.iterdir()) if folder.exists() else [], [], "models/ stays empty")

    def install_with_hub_failing(self, exc):
        """POST /api/install while every Hub request raises `exc` -> the page's error job, and what was fetched."""
        def failing(url, timeout=25):
            raise exc
        fetched = []
        for module, target, value in ((downloads, "download_part", REAL_PART), (hub, "published_hashes", REAL_PUBLISHED),
                                      (hub, "fetch_file", lambda *a: fetched.append(a)), (hub, "http_get", failing)):
            unittest.mock.patch.object(module, target, value).start()
        self.addCleanup(unittest.mock.patch.stopall)
        card = self.app.card({"repo": "o/M-GGUF", "name": "M-Q4", "size": 4, "tps": 20, "mode": "gpu", "files": [("m.gguf", 4)]})
        self.post("/api/install", {"id": card["id"]})
        return self.wait_for("error"), fetched

    def test_an_unreachable_hub_says_so_instead_of_no_checksum(self):                    # review 11b
        j, fetched = self.install_with_hub_failing(OSError("offline"))
        self.assertIn("Could not fetch the checksum from Hugging Face. No answer from huggingface.co "
                      "(network, firewall or proxy: offline)", j["error"])
        self.assertNotIn("publishes no", j["error"])
        self.assertEqual(fetched, [])
        self.assertIn("publishes no SHA-256", setup_common.DOWNLOAD_ERRORS["no-checksum"])

    def test_a_proxy_that_refuses_the_connection_is_named_on_the_page_not_called_gated(self):
        """Get this model, behind a proxy that answers the CONNECT with 403: the page's error names the proxy."""
        j, fetched = self.install_with_hub_failing(urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden")))
        self.assertIn("network, firewall or proxy: Tunnel connection failed: 403 Forbidden", j["error"])
        self.assertNotIn("gated", j["error"])
        self.assertNotIn("try again later", j["error"])
        self.assertEqual(fetched, [])

    def test_missing_llama_bench_is_not_an_error(self):
        unittest.mock.patch.object(ms, "check_model_speed", lambda *a: 2).start()
        self.addCleanup(unittest.mock.patch.stopall)
        self.post("/api/install", {"id": self.get_json("/api/recommend?use=chat")["models"][0]["id"]})
        self.assertEqual(self.wait_for("done")["bench"], "skipped")

    def test_the_speed_test_is_skipped_while_a_model_is_served(self):
        ran = []
        unittest.mock.patch.object(ms, "check_model_speed", lambda *a: ran.append(a) or 0).start()
        self.addCleanup(unittest.mock.patch.stopall)
        with ui_server.state.serve_lock():
            self.post("/api/install", {"id": self.get_json("/api/recommend?use=chat")["models"][0]["id"]})
            job = self.wait_for("done")
        self.assertEqual((job["bench"], job["tps"], ran), ("busy", 0, []))
        self.assertEqual(ui_server.state.get("dl_bench"), "busy")


WIN_CURL = {"curl": r"C:\Windows\System32\curl.exe"}


class TestOsAwareHelp(UiBase):
    """Every command the page shows is built here, for the OS the server runs on, and only from programs that were
    found (rule 3). Linux is never told `brew install llama.cpp`; Windows never gets `python3 ...` (usually the
    Microsoft Store stub) or `curl` (an Invoke-WebRequest alias in Windows PowerShell 5, which rejects -L -C)."""

    def use(self, system, path=None):
        self.app.probe = FakeProbe(system, path=path or {})

    def install_hint(self, system, path=None):
        self.use(system, path)
        return self.get_json("/api/tools?tool=llama-cpp")["tools"][0]["hint"]

    def test_llama_cpp_install_hint_fits_the_os_and_needs_its_package_manager(self):
        cases = [
            ("Windows", {"winget": r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\winget.exe"}, "winget install ggml.llamacpp"),
            ("Darwin", {"brew": "/opt/homebrew/bin/brew"}, "brew install llama.cpp"),
            ("Linux", {"brew": "/home/linuxbrew/.linuxbrew/bin/brew"}, "brew install llama.cpp"),
        ]
        for system, path, cmd in cases:
            with self.subTest(system=system):
                hint = self.install_hint(system, path)
                self.assertEqual(hint["install_cmd"], cmd)
                self.assertIn(cmd, hint["install"])
        for system in ("Windows", "Darwin", "Linux"):
            with self.subTest(system=system, package_manager="missing"):
                hint = self.install_hint(system)
                self.assertNotIn("install_cmd", hint, "no command when its program is missing")
                self.assertNotRegex(hint["install"], r"^(brew|winget) ", hint["install"])
                self.assertNotRegex(hint["install"], r"https?://", "plain text, never links")
        self.assertIn("releases", self.install_hint("Linux")["install"])
        self.assertIn("Homebrew", self.install_hint("Darwin")["install"])

    def test_state_tells_the_page_the_os_and_how_to_get_llama_cpp(self):
        for system, name, serve in (("Windows", "windows", "launchpad.bat serve"),
                                    ("Darwin", "mac", "./launchpad.sh serve"), ("Linux", "linux", "./launchpad.sh serve")):
            with self.subTest(system=system):
                self.use(system, {"brew": "/usr/local/bin/brew"} if system == "Darwin" else {})
                s = self.get_json("/api/state")
                self.assertEqual((s["os"], s["serve_cmd"]), (name, serve))
                self.assertTrue(s["llama_install"]["install"])
        self.assertEqual(s["llama_install"].get("install_cmd"), None)                   # Linux without brew
        self.use("Darwin", {"brew": "/usr/local/bin/brew"})
        self.assertEqual(self.get_json("/api/state")["llama_install"]["install_cmd"], "brew install llama.cpp")

    def commands(self, system, path=None):
        self.use(system, path)
        return {c["kind"]: c for c in self.get_json("/api/recommend?use=chat")["models"][0]["commands"]}

    def test_download_commands_use_this_os_launcher_and_only_programs_that_were_found(self):
        win = self.commands("Windows", WIN_CURL)
        self.assertRegex(win["resume"]["cmd"], r'^launchpad\.bat radar --download "[^"]+/[^"]+" --file "[^"]+\.gguf"$')
        self.assertTrue(win["manual"]["cmd"].startswith("curl.exe -L -o "), win["manual"]["cmd"])
        lin = self.commands("Linux", {"curl": "/usr/bin/curl"})
        self.assertTrue(lin["resume"]["cmd"].startswith("./launchpad.sh radar --download "))
        self.assertTrue(lin["manual"]["cmd"].startswith("curl -L -o "))
        self.assertEqual(set(self.commands("Linux")), {"resume"}, "no curl on PATH: no curl command")
        for cmds in (win, lin):
            self.assertNotIn("python3", " ".join(c["cmd"] for c in cmds.values()))
            self.assertNotIn("-C -", cmds["manual"]["cmd"], "curl cannot resume the app's .part file: do not claim it")

    def test_no_terminal_command_is_built_from_a_name_a_shell_would_run(self):
        """Security: a hostile Hugging Face name like x$(cmd) must not become a command the user pastes."""
        self.use("Linux", {"curl": "/usr/bin/curl"})
        for repo, f in (("evil/x$(touch pwned)", "m.gguf"), ("o/r", 'm".gguf'), ("o/r", "m`id`.gguf")):
            offer = {"repo": repo, "files": [(f, 10)], "size": 10, "name": "m"}
            self.assertEqual(self.app.download_commands(offer), [], repo + " " + f)

    def test_manual_download_lands_exactly_where_the_app_looks_for_the_model(self):
        top = self.get_json("/api/recommend?use=chat")["models"][0]
        offer = self.app.offered[top["id"]]
        f, size = offer["files"][0]
        dest, _ = downloads.local_path(offer["repo"], f, size)
        self.use("Linux", {"curl": "/usr/bin/curl"})
        cmd = {c["kind"]: c for c in self.app.download_commands(offer)}["manual"]["cmd"]
        self.assertIn(f'-o "{dest}"', cmd)
        self.assertIn(f'/{offer["repo"]}/resolve/{offer["pin"][0]}/{f}"', cmd)     # a catalog model: its fixed commit

    def test_split_models_are_resumed_whole_not_by_their_first_part(self):
        self.use("Linux", {"curl": "/usr/bin/curl"})
        card = self.app.card({"repo": "o/Big-GGUF", "name": "Big-Q4_K_M", "size": 9, "tps": 20, "mode": "gpu",
                              "files": [("Big-00001-of-00002.gguf", 5), ("Big-00002-of-00002.gguf", 4)]})
        kinds = {c["kind"]: c["cmd"] for c in card["commands"]}
        self.assertEqual(kinds, {"resume": './launchpad.sh radar --download "o/Big-GGUF"'})

    def test_a_split_download_started_in_a_terminal_is_resumed_whole(self):
        """Review finding: the state file only names the first shard (with the whole model's size). Rebuilding a
        one-file offer from it gave `--file <first shard>` and a shard-only curl command, which checked that shard
        against the whole size and never fetched the other parts."""
        self.use("Linux", {"curl": "/usr/bin/curl"})
        values = {"dl_active": "1", "dl_state": "downloading", "dl_repo": "o/Big-GGUF",
                  "dl_file": "Big-Q4_K_M-00001-of-00003.gguf", "dl_done": "1", "dl_total": "30"}
        with unittest.mock.patch.object(state, "all", return_value=values):
            snap = self.app.snapshot()
        self.assertEqual([(c["kind"], c["cmd"]) for c in snap["commands"]],
                         [("resume", './launchpad.sh radar --download "o/Big-GGUF"')])

    def test_a_failed_download_offers_the_resume_that_really_resumes(self):
        self.use("Windows", WIN_CURL)
        unittest.mock.patch.object(downloads, "download_part", self.failing_part()).start()
        self.addCleanup(unittest.mock.patch.stopall)
        mid = self.get_json("/api/recommend?use=chat")["models"][0]["id"]
        self.post("/api/install", {"id": mid})
        j = wait_until(lambda: self.get_json("/api/progress"), lambda j: j["state"] == "error")
        self.assertEqual(j["state"], "error")
        self.assertEqual(j["commands"][0]["kind"], "resume")
        self.assertTrue(j["commands"][0]["cmd"].startswith("launchpad.bat radar --download"))
        self.assertNotIn("curl_cmd", j)

    def test_terminal_downloads_carry_commands_too(self):
        self.use("Linux")
        values = {"dl_active": "1", "dl_state": "downloading", "dl_repo": "t/m-GGUF", "dl_file": "m.gguf",
                  "dl_done": "1", "dl_total": "7"}
        with unittest.mock.patch.object(state, "all", return_value=values):
            snap = self.app.snapshot()
        self.assertEqual(snap["source"], "terminal")
        self.assertEqual(snap["commands"][0]["kind"], "resume")


FAKE_SERVER = [sys.executable, str(HERE / "fake_llama_server.py")]


class TestDoublesMatchTheirOriginals(UiBase):
    """A test double that drops a parameter of the real function breaks the day run() passes it (the plain file name
    taken by a .part left behind: run() then passes prefix=)."""

    def test_the_download_doubles_take_what_download_part_takes(self):
        import inspect
        real = inspect.signature(downloads.download_part).parameters
        for double in (self.fake_part, self.failing_part()):
            got = inspect.signature(double).parameters
            self.assertEqual([(n, p.kind, p.default) for n, p in got.items()],
                             [(n, p.kind, p.default) for n, p in real.items()], double)

    def test_the_double_writes_to_the_prefixed_name_it_is_told(self):
        plain, _ = downloads.local_path("o/R-GGUF", "m.gguf", 4)
        path = self.fake_part("o/R-GGUF", "m.gguf", 4, "", prefix=1)
        self.addCleanup(path.unlink, True)
        self.assertNotEqual(path, plain)
        self.assertEqual(path.name, "o--R-GGUF--m.gguf")      # downloads._candidate's name for prefix 1


class TestChatApi(UiBase):
    """Start the Model: /api/chat (status and what it would run), /api/chat/start and /api/chat/stop.
    llama-server is tests/fake_llama_server.py, a real process on a free localhost port."""

    def setUp(self):
        super().setUp()
        import test_chat_server as tcs
        self.tcs = tcs
        self.chat_port = tcs.free_port()
        p = unittest.mock.patch.dict("os.environ", {"PORT": str(self.chat_port), "EXTRA_ARGS": "-c 4096"})
        p.start()
        self.addCleanup(p.stop)
        self.app.chat.find_server = lambda: list(FAKE_SERVER)
        self.addCleanup(self.app.chat.stop)
        self.top = self.get_json("/api/recommend?use=chat")["models"][0]

    def download(self):
        self.assertEqual(self.post("/api/install", {"id": self.top["id"]})[0], 202)
        j = wait_until(self.app.snapshot, lambda j: j["state"] == "done")
        if j["state"] != "done":
            self.fail(j)
        return j

    def chat(self, path="/api/chat"):
        return self.get_json(path)

    def wait_chat(self, *states):
        for _ in range(400):
            s = self.chat()["chat"]
            if s["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(f"chat never reached {states}: {self.chat()}")

    def test_local_chat_choice(self):
        path = self.app.ms.models_dir() / "Other model.gguf"
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"model")
        mid = "local:" + path.name
        self.assertIn(str(path), self.app.chat_status(mid)["preview"]["cmd"])
        self.assertNotIn("preview", self.app.chat_status("local:../Other model.gguf"))
        self.assertEqual(self.app.vision(mid)[0], 200)
        self.assertEqual(self.app.vision_get({"id": mid})[0], 409)
        path.unlink()
        self.assertEqual(self.app.chat_start({"id": mid})[0], 404)

    def test_finished_download_names_the_model_to_chat_with(self):
        self.assertEqual(self.download()["id"], self.top["id"])

    def test_preview_shows_the_exact_command_with_port_and_extra_args_from_the_environment(self):
        self.download()
        offer = self.app.offered[self.top["id"]]
        model, _ = downloads.local_path(offer["repo"], *offer["files"][0])
        # Rule 2: the port was free when it was chosen, but a test that runs in parallel can take it before this line.
        with unittest.mock.patch("chat_server.port_in_use", return_value=False):
            p = self.chat("/api/chat?id=" + urllib.parse.quote(self.top["id"]))["preview"]
        self.assertTrue(p["cmd"].endswith(f"--port {self.chat_port} -c 4096"), p["cmd"])
        self.assertIn(str(model), p["cmd"])
        self.assertIsNone(p["busy"])

    def test_start_runs_and_stop_stops(self):
        self.download()
        status, body = self.post("/api/chat/start", {"id": self.top["id"]})
        self.assertEqual(status, 202, body)
        s = self.wait_chat("running")
        self.addCleanup(self.app.close)                 # the chat link opened the guarded address (audit item A)
        self.assertEqual(s["url"], f"http://127.0.0.1:{self.app.guard_proxy.port}/", "llama-server has a key")
        self.assertEqual(s["model"], self.top["title"])
        self.assertEqual(self.get_json("/api/state")["chat"]["state"], "running")
        status, body = self.post("/api/chat/stop", {})
        self.assertEqual((status, body["state"]), (200, "stopped"))

    def test_a_failed_start_is_reported_with_its_log(self):
        self.download()
        with unittest.mock.patch.dict("os.environ", {"FAKE_LLAMA_EXIT": "1"}):
            self.post("/api/chat/start", {"id": self.top["id"]})
            s = self.wait_chat("failed")
        self.assertIn("failed to load model", "\n".join(s["log"]))

    def test_busy_port_is_explained_and_the_next_free_port_can_be_used(self):
        self.download()
        occ = self.tcs.Occupied(self)
        with unittest.mock.patch.dict("os.environ", {"PORT": str(occ.port)}):
            preview = self.chat("/api/chat?id=" + urllib.parse.quote(self.top["id"]))["preview"]
            self.assertEqual(preview["busy"]["port"], occ.port)
            status, body = self.post("/api/chat/start", {"id": self.top["id"]})
            self.assertEqual(status, 409)
            free = body["port_busy"]["free_port"]
            self.assertIn("OtherApp/1.0", body["error"])
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"], "port": free})[0], 202)
            self.assertEqual(self.wait_chat("running")["port"], free)

    def test_only_downloaded_models_that_were_offered_can_be_started(self):
        self.assertEqual(self.post("/api/chat/start", {"id": "evil/Repo|x.gguf"})[0], 404)
        status, body = self.post("/api/chat/start", {"id": self.top["id"]})        # offered, not downloaded
        self.assertEqual(status, 409)
        self.assertIn("not downloaded", body["error"])
        self.assertEqual(self.post("/api/chat/start", {"model": "/etc/passwd"})[0], 404)   # no raw paths
        self.assertEqual(self.app.chat.status()["state"], "idle")

    def test_port_from_the_page_must_be_a_real_unprivileged_port(self):
        self.download()
        for bad in (0, 80, 65536, "8081", 8081.5, True):
            with self.subTest(port=bad):
                self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"], "port": bad})[0], 400)

    def test_start_and_stop_are_post_only_behind_the_token_host_and_origin_checks(self):
        self.download()
        for path, body in (("/api/chat/start", {"id": self.top["id"]}), ("/api/chat/stop", {})):
            with self.subTest(path=path):
                self.assertEqual(self.post(path, body, token=False)[0], 403)
                self.assertEqual(self.post(path, body, headers={"Origin": "https://evil.example"})[0], 403)
                self.assertEqual(self.call("POST", path, body, {"X-LP-Token": self.app.token}, host="evil.example")[0], 403)
                self.assertEqual(self.call("GET", path)[0], 404, "changing things is POST only")
        self.assertEqual(self.app.chat.status()["state"], "idle")

    def test_without_llama_server_there_is_no_command_and_no_start(self):
        """Rule 3: say what is missing instead of showing a command."""
        self.download()
        self.app.chat.find_server = lambda: []
        p = self.chat("/api/chat?id=" + urllib.parse.quote(self.top["id"]))["preview"]
        self.assertNotIn("cmd", p)
        self.assertIn("llama-server was not found", p["missing"])
        self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 409)

    def test_closing_the_page_server_stops_the_chat_it_started(self):
        self.download()
        self.post("/api/chat/start", {"id": self.top["id"]})
        self.wait_chat("running")
        self.app.close()
        self.assertEqual(self.app.chat.status()["state"], "stopped")

    # --- settings presets and the memory each one needs ---
    def preview(self, query=""):
        return self.chat("/api/chat?id=" + urllib.parse.quote(self.top["id"]) + query)["preview"]

    def model_path(self):
        offer = self.app.offered[self.top["id"]]
        return downloads.local_path(offer["repo"], *offer["files"][0])[0]

    def test_preview_offers_each_preset_with_its_exact_command(self):
        self.download()
        p = self.preview()
        self.assertEqual([x["id"] for x in p["presets"]], ["short", "long", "fast", "auto"])
        self.assertEqual(p["preset"], "auto", "this llama-server has --fit: let it size the context")
        by = {x["id"]: x for x in p["presets"]}
        self.assertTrue(by["long"]["cmd"].endswith(f"--port {self.chat_port} -c 32768 -ctk q8_0 -c 4096"),
                        by["long"]["cmd"])
        self.assertTrue(all(x["label"] and x["text"] for x in p["presets"]))
        self.assertTrue(by["fast"]["available"], "the test machine has a usable NVIDIA card")
        p = self.preview("&preset=long")
        self.assertEqual(p["preset"], "long")
        self.assertIn("-c 32768 -ctk q8_0", p["cmd"])

    def test_each_preset_says_how_much_memory_it_needs_and_where_it_fits(self):
        # The first recommendation can split across GPU and RAM. Use a known weight size for this fixture.
        models = self.get_json("/api/recommend?use=chat")["models"]
        self.top = next(m for m in models if self.app.offered[m["id"]]["repo"] == "ggml-org/Qwen3-4B-GGUF")
        self.download()
        path = self.model_path()
        with path.open("r+b") as stream:
            stream.write((HERE / "fixtures" / "llama-shape.gguf").read_bytes())    # an 8B-shaped header
        by = {x["id"]: x for x in self.preview()["presets"]}
        self.assertEqual(by["short"]["memory"]["kv_mb"], 512)
        self.assertEqual(by["short"]["memory"]["need_mb"], path.stat().st_size // 1048576 + 512 + 600)
        self.assertEqual(by["short"]["memory"]["where"], "gpu")
        import gguf
        s = gguf.shape(gguf.read_file(path))
        self.assertEqual(by["long"]["memory"]["kv_mb"], gguf.kv_cache_bytes(s, 32768, "q8_0", "f16") // 1048576)
        self.assertEqual(by["auto"]["memory"]["ctx"], 131072, "llama.cpp may use the whole trained context")
        self.assertEqual(by["auto"]["memory"]["where"], "no", "16 GB of cache at 128k tokens does not fit 16 GB")
        self.assertIn("--fit", by["auto"]["memory"]["note"])
        with unittest.mock.patch.object(self.app.hw, "vram_mb", 2048):
            short = next(x for x in self.preview()["presets"] if x["id"] == "short")
            self.assertEqual(short["memory"]["where"], "partial")

    def test_a_model_whose_header_cannot_be_read_says_so(self):
        self.download()                                       # the fake download is not a GGUF file
        by = {x["id"]: x for x in self.preview()["presets"]}
        self.assertIsNone(by["short"]["memory"])
        self.assertIn("not a GGUF file", by["short"]["memory_error"])

    def test_start_with_a_preset_and_a_typed_context(self):
        self.download()
        status, body = self.post("/api/chat/start", {"id": self.top["id"], "preset": "short", "ctx": 6000})
        self.assertEqual(status, 202, body)
        self.assertIn("-c 6000", body["cmd"])
        s = self.wait_chat("running")
        self.assertTrue(any('"-c", "6000"' in line for line in s["log"]), s["log"])

    def test_bad_settings_are_refused_before_anything_starts(self):
        self.download()
        for body, code in (({"preset": "rm -rf"}, 400), ({"preset": 3}, 400), ({"ctx": "8192"}, 400),
                           ({"ctx": 10 ** 9}, 400), ({"preset": "short", "args": ["--evil"]}, 202)):
            with self.subTest(body=body):
                status, out = self.post("/api/chat/start", dict(body, id=self.top["id"]))
                self.assertEqual(status, code, out)
                if code == 202:
                    self.assertNotIn("--evil", out["cmd"], "the page can only pick presets, never send flags")
                    self.post("/api/chat/stop", {})
                    self.wait_chat("stopped")
        self.assertNotEqual(self.app.chat.status()["state"], "running")

    def test_a_preset_this_llama_server_cannot_run_is_refused_with_the_reason(self):
        self.download()
        self.app.chat.help = lambda argv: "-m,    --model FNAME      model path\n"
        self.app.chat._flags.clear()
        by = {x["id"]: x for x in self.preview()["presets"]}
        self.assertFalse(by["long"]["available"])
        self.assertIn("--ctx-size", by["long"]["why"])
        self.assertTrue(by["auto"]["available"])
        status, body = self.post("/api/chat/start", {"id": self.top["id"], "preset": "long"})
        self.assertEqual(status, 409)
        self.assertIn("--ctx-size", body["error"])

    # --- extras: n-gram speculation and the thinking limit combine with every preset ---
    B12810 = (HERE / "fixtures" / "llama_server_help_b12810.txt").read_text(encoding="utf-8")

    def use_help(self, text):
        """Make this llama-server's --help say `text` (the page asks the program; so the page must follow it)."""
        self.app.chat.help = lambda argv: text
        self.app.chat._flags.clear()

    def test_the_extras_are_offered_with_their_wording_and_off_by_default(self):
        self.download()
        for build in (None, self.B12810):          # the older fixture the fake prints, and the real b12810 text
            with self.subTest(build="fake" if build is None else "b12810"):
                if build:
                    self.use_help(build)
                p = self.preview()
                self.assertEqual((p["spec"], p["think"]), (False, "default"))
                e = p["extras"]
                self.assertTrue(e["spec"]["available"], e["spec"])
                self.assertEqual(e["spec"]["why"], "")
                self.assertIn("Faster replies when the answer repeats the input", e["spec"]["label"])
                text = e["spec"]["text"]
                for honest in ("copies", "open conversation", "does not measure"):
                    self.assertIn(honest, text)
                self.assertNotRegex(text, r"\d+\s*(x|%|times)", "no speed-up figure is claimed")
                self.assertEqual([o["id"] for o in e["think"]["options"]], ["default", "short", "off"])
                self.assertIn("only for models that think", e["think"]["text"].lower())
                self.assertTrue(e["think"]["available"], e["think"])

    def test_every_preset_command_carries_the_extras_chosen(self):
        self.download()
        p = self.preview("&preset=long&spec=1&think=short")
        self.assertEqual((p["preset"], p["spec"], p["think"]), ("long", True, "short"))
        for row in p["presets"]:
            if row["available"]:
                self.assertIn("--spec-type ngram-mod", row["cmd"], row["id"])
                self.assertIn("--reasoning-budget 1024", row["cmd"], row["id"])
        self.assertIn("--spec-type ngram-mod --reasoning-budget 1024", p["cmd"])
        off = self.preview("&preset=long&spec=0&think=default")
        self.assertNotIn("--spec-type", off["cmd"])
        self.assertNotIn("--reasoning-budget", off["cmd"])
        self.assertNotIn("--spec-type", " ".join(x.get("cmd", "") for x in off["presets"]))

    def test_an_extra_this_build_lacks_is_unavailable_with_a_reason_and_never_in_the_command(self):
        self.download()
        no_ngram = self.B12810.replace("ngram-simple,ngram-map-k,ngram-map-k4v,ngram-mod,ngram-cache", "ngram-simple,ngram-cache")
        self.assertNotEqual(no_ngram, self.B12810)
        no_budget = "\n".join(line for line in self.B12810.splitlines() if "--reasoning-budget" not in line)
        for name, text, spec_why, think_why in (
                ("no ngram-mod", no_ngram, "ngram-mod", ""),
                ("no --reasoning-budget", no_budget, "", "--reasoning-budget"),
                ("neither flag", "-m, --model FNAME  model\n--ctx-size N  context\n--port PORT  port\n", "--spec-type", "--reasoning-budget")):
            with self.subTest(build=name):
                self.use_help(text)
                p = self.preview("&preset=short&spec=1&think=short")
                e = p["extras"]
                self.assertEqual((not e["spec"]["available"], not e["think"]["available"]), (bool(spec_why), bool(think_why)))
                self.assertIn(spec_why, e["spec"]["why"])
                self.assertIn(think_why, e["think"]["why"])
                self.assertNotIn("--spec-type", p["cmd"] if spec_why else "")
                self.assertNotIn("--reasoning-budget", p["cmd"] if think_why else "")
                self.assertTrue(all(not (spec_why and "--spec-type" in x.get("cmd", "")) for x in p["presets"]))
                self.assertEqual(p["spec"], not spec_why, "what is shown as on is what the command has")

    def test_start_with_the_extras_passes_them_and_remembers_them_for_that_model(self):
        self.download()
        status, body = self.post("/api/chat/start", {"id": self.top["id"], "preset": "short", "spec": True, "think": "off"})
        self.assertEqual(status, 202, body)
        self.assertIn("--spec-type ngram-mod --reasoning-budget 0", body["cmd"])
        s = self.wait_chat("running")
        self.assertTrue(any('"--spec-type", "ngram-mod", "--reasoning-budget", "0"' in line for line in s["log"]), s["log"])
        self.post("/api/chat/stop", {})
        self.assertEqual(ms.load_profile(self.model_path().name),
                         {"preset": "short", "ctx": None, "spec": True, "think": "off"})
        p = self.preview()
        self.assertEqual((p["preset"], p["spec"], p["think"]), ("short", True, "off"), "remembered for next time")
        self.assertEqual(self.preview("&preset=short&spec=0&think=default")["spec"], False, "a choice on the page still wins")

    def test_a_remembered_extra_the_build_no_longer_lists_is_shown_off_with_the_reason(self):
        self.download()
        ms.save_profile(self.model_path().name, "short", None, spec=True, think="short")
        self.use_help("-m, --model FNAME  model\n--ctx-size N  context\n--port PORT  port\n")
        p = self.preview()
        self.assertEqual((p["preset"], p["spec"], p["think"]), ("short", False, "default"))
        self.assertNotIn("--spec-type", p["cmd"])
        self.assertIn("--spec-type", p["extras"]["spec"]["why"])

    def test_extras_the_page_cannot_make_up_are_refused(self):
        self.download()
        for body, code in (({"spec": "yes"}, 400), ({"spec": 1}, 400), ({"think": "rm -rf"}, 400), ({"think": 3}, 400),
                           ({"think": "--reasoning-budget 5"}, 400), ({"spec": True, "think": "short"}, 202)):
            with self.subTest(body=body):
                status, out = self.post("/api/chat/start", dict(body, id=self.top["id"]))
                self.assertEqual(status, code, out)
                if code == 202:
                    self.post("/api/chat/stop", {})
                    self.wait_chat("stopped")
        self.assertEqual(self.preview("&preset=short&spec=7&think=%3B%20rm")["spec"], False,
                         "junk in the address is ignored, not passed on")
        self.assertEqual(self.preview("&preset=short&think=%3B%20rm")["think"], "default")

    def test_start_is_refused_with_the_reason_when_the_build_lacks_an_extra(self):
        self.download()
        self.use_help("-m, --model FNAME  model\n--ctx-size N  context\n--port PORT  port\n")
        status, body = self.post("/api/chat/start", {"id": self.top["id"], "preset": "short", "spec": True})
        self.assertEqual(status, 409)
        self.assertIn("--spec-type", body["error"])
        status, body = self.post("/api/chat/start", {"id": self.top["id"], "preset": "short", "think": "off"})
        self.assertEqual(status, 409)
        self.assertIn("--reasoning-budget", body["error"])
        self.assertEqual(self.app.chat.status()["state"], "idle")

    # --- remembered settings, and what to type into other programs ---
    def test_the_settings_a_chat_was_started_with_are_remembered_for_that_model(self):
        self.download()
        status, body = self.post("/api/chat/start", {"id": self.top["id"], "preset": "long", "ctx": 6000})
        self.assertEqual(status, 202, body)
        self.wait_chat("running")
        self.post("/api/chat/stop", {})
        p = self.preview()
        self.assertEqual((p["preset"], p["ctx"]), ("long", 6000))
        self.assertIn("-c 6000 -ctk q8_0", p["cmd"])
        self.assertEqual(ms.load_profile(self.model_path().name),
                         {"preset": "long", "ctx": 6000, "spec": False, "think": "default"})
        self.assertEqual(self.preview("&preset=short")["preset"], "short", "a choice on the page still wins")

    def test_other_programs_get_the_address_and_model_of_the_running_chat(self):
        self.download()
        self.assertIn("error", self.get_json("/api/clients"), "nothing to connect to before a chat runs")
        self.post("/api/chat/start", {"id": self.top["id"]})
        self.wait_chat("running")
        rows = {r["id"]: r for r in self.get_json("/api/clients")["clients"]}
        self.assertIn(f"http://127.0.0.1:{self.chat_port}/v1", rows["openai"]["text"])
        self.assertIn(self.model_path().stem, rows["openai"]["text"])
        self.assertEqual(rows["aider"]["kind"], "missing", "the fake computer has no aider")

    # --- the guard (guard.py): watching the running llama-server ---
    def start_and_guard(self):
        self.addCleanup(self.app.close)     # closes the guarded address too (serve()'s watch thread is not running)
        self.download()
        self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
        s = self.wait_chat("running")
        self.app.guard_tick()               # the page server runs this every few seconds; tests call it directly
        return s

    def test_with_a_server_key_only_the_guarded_address_answers_and_the_chat_link_uses_it(self):
        """Security (audit item A): llama-server gets a per-run --api-key. Programs and the "Open the chat" link go
        through the guarded address, which adds the key; the direct port refuses requests without it."""
        self.start_and_guard()
        self.assertTrue(self.app.chat.api_key, "the fake's --help lists --api-key, so a key is used")
        port = self.app.guard_proxy.port
        body = json.dumps({"model": "m", "messages": [{"role": "user", "content": "hi"}]}).encode()
        for target, want in ((port, 200), (self.chat_port, 401)):
            conn = http.client.HTTPConnection("127.0.0.1", target, timeout=10)
            conn.request("POST", "/v1/chat/completions", body=body, headers={
                "Content-Type": "application/json", "Authorization": "Bearer sk-local", "Host": f"127.0.0.1:{target}"})
            self.assertEqual(conn.getresponse().status, want, target)
            conn.close()
        self.assertEqual(self.get_json("/api/chat")["chat"]["url"], f"http://127.0.0.1:{port}/")
        self.assertNotIn(self.app.chat.api_key, json.dumps(self.get_json("/api/state")))

    def test_the_running_chat_offers_the_chat_translation_and_tasks_pages_on_the_guarded_address(self):
        """After "Start the Model" the page offers what to do with the model: llama.cpp's chat, Translation, Tasks.
        Each is on the guarded address, so it talks to this model through the guard; each link answers a page."""
        self.start_and_guard()
        port = self.app.guard_proxy.port
        c = self.get_json("/api/chat")["chat"]
        self.assertEqual([(p["id"], p["url"]) for p in c["pages"]],
                         [("chat", f"http://127.0.0.1:{port}/"), ("translation", f"http://127.0.0.1:{port}/translation/"),
                          ("tasks", f"http://127.0.0.1:{port}/tasks/")])
        for p in c["pages"][1:]:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", p["url"].split(str(port), 1)[1], headers={"Host": f"127.0.0.1:{port}"})
            r = conn.getresponse()
            self.assertEqual(r.status, 200, p)
            self.assertIn(b"<html", r.read().lower(), p)
            conn.close()

    def test_a_stopped_chat_offers_no_pages(self):
        self.assertEqual(self.get_json("/api/chat")["chat"].get("pages") or [], [])

    def test_the_guard_watches_the_running_chat_and_closes_when_it_stops(self):
        s = self.start_and_guard()
        g = self.get_json("/api/guard")
        self.assertEqual(g["chat"]["pid"], s["pid"])
        port = g["proxy"]["port"]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/health")
        self.assertEqual(conn.getresponse().status, 200, "the guarded address reaches llama-server")
        conn.close()
        self.assertIn("lsof: not found", " ".join(g["guard"]["network"]["looked"]),
                      "the fake computer has no lsof: said, not taken for 'no connections' (rule 5)")
        self.assertIn("could not be read", g["guard"]["model"]["error"], "the test's model file is not a real GGUF")
        self.assertEqual(g["verify"][0]["cmd"], f'ss -tunap | grep "pid={s["pid"]},"')
        self.assertTrue(g["log_check"]["ok"])
        self.assertIn("not proof", g["log_check"]["limit"], "what the check cannot show is said next to it")
        self.assertTrue(any("cannot see inside the model" in f["text"] for f in g["facts"]))
        self.post("/api/chat/stop", {})
        self.app.guard_tick()
        g = self.get_json("/api/guard")
        self.assertIsNone(g["proxy"])
        self.assertIn("stopped", g["guard"]["events"][-1]["text"])

    def test_opencode_is_pointed_at_the_guard_while_it_runs(self):
        self.start_and_guard()
        rows = {r["id"]: r for r in self.get_json("/api/clients")["clients"]}
        self.assertIn(f"http://127.0.0.1:{self.app.guard_proxy.port}/v1", rows["opencode"]["text"])

    def test_with_a_key_and_no_guarded_port_the_chat_has_no_usable_address_and_says_why(self):
        """The direct address needs llama-server's hidden key, so it must not be offered when the guarded address
        could not be opened: no url, a reason with the way out, and no client snippet pointing at the direct port."""
        self.addCleanup(self.app.close)
        self.download()
        with unittest.mock.patch.object(guard.AuditProxy, "start", return_value=False):
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
            self.wait_chat("running")
            c = self.get_json("/api/state")["chat"]
            self.assertTrue(self.app.chat.api_key)
            self.assertIsNone(c["url"])
            self.assertIsNone(c["api_url"])
            self.assertIn("start the chat again", c["guard_error"])
            self.assertIn("Stop other programs", c["guard_error"])
            self.assertIsNone(self.get_json("/api/chat")["chat"]["url"])
            d = self.get_json("/api/clients")
            self.assertNotIn("clients", d)
            self.assertIn("start the chat again", d["error"])
        self.post("/api/chat/stop", {})                      # the way out: stop, then start again
        self.app.guard_tick()
        self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
        self.wait_chat("running")
        c = self.get_json("/api/state")["chat"]
        self.assertEqual(c["url"], f"http://127.0.0.1:{self.app.guard_proxy.port}/")
        self.assertNotIn("guard_error", c)

    def test_a_decision_only_model_has_no_chat_link_and_the_page_is_told_why(self):
        """A native decision model (output_modalities ["decisions"] in GET /v1/models) is answered at /v1/systemone and
        cannot chat: rule 3, no chat url and no text page (chat, Translation, Tasks) is offered, and the reason is said in words.
        The Decisions page, which it can answer, is the only one that may be offered."""
        self.addCleanup(self.app.close)
        self.download()
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODALITIES": "decisions"}):
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
            self.wait_chat("running")
        self.app.guard_tick()           # the guard round runs on its own timer too: run it now, so the pages are certain
        c = self.get_json("/api/state")["chat"]
        self.assertTrue(c["decision_only"])
        self.assertIsNone(c["url"])
        self.assertEqual([p["id"] for p in c["pages"]], ["decisions"], "no chat, Translation or Tasks page")
        self.assertNotIn("guard_error", c)
        self.assertIn("decision model", c["decision_note"])
        self.assertIn("/v1/systemone", c["decision_note"])
        self.assertIn("no chat", c["decision_note"])

    def test_a_decision_only_model_with_a_guarded_address_is_offered_the_decisions_page_and_nothing_else(self):
        """With the guard up, a decision-only model gets one page, Decisions, on the guarded address (it posts to
        /v1/systemone there); still no chat url, no Translation and no Tasks (they need text)."""
        self.addCleanup(self.app.close)
        self.download()
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODALITIES": "decisions"}):
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
            self.wait_chat("running")
        self.app.guard_tick()
        port = self.app.guard_proxy.port
        c = self.get_json("/api/state")["chat"]
        self.assertIsNone(c["url"])
        self.assertEqual([(p["id"], p["url"]) for p in c["pages"]], [("decisions", f"http://127.0.0.1:{port}/decisions/")])
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/decisions/", headers={"Host": f"127.0.0.1:{port}"})
        r = conn.getresponse()
        self.assertEqual(r.status, 200)
        self.assertIn(b"/v1/systemone", r.read())
        conn.close()

    def test_a_model_that_only_makes_speech_has_no_chat_link_and_no_page(self):
        self.addCleanup(self.app.close)
        self.download()
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODALITIES": "audio"}):
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
            self.wait_chat("running")
        self.app.guard_tick()
        c = self.get_json("/api/state")["chat"]
        self.assertTrue(c["speech_only"])
        self.assertEqual((c["url"], c["pages"]), (None, []))
        self.assertNotIn("guard_error", c)
        self.assertIn("makes speech", c["speech_note"])
        self.assertIn("no chat", c["speech_note"])

    def test_a_model_that_does_text_and_decisions_is_offered_the_decisions_page_after_its_text_pages(self):
        self.addCleanup(self.app.close)
        self.download()
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODALITIES": "text,decisions"}):
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
            self.wait_chat("running")
        self.app.guard_tick()
        c = self.get_json("/api/state")["chat"]
        self.assertEqual([p["id"] for p in c["pages"]], ["chat", "translation", "tasks", "decisions"])

    def test_a_text_model_is_not_offered_the_decisions_page(self):
        self.addCleanup(self.app.close)
        self.download()
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODALITIES": "text"}):
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
            self.wait_chat("running")
        self.app.guard_tick()
        c = self.get_json("/api/state")["chat"]
        self.assertEqual([p["id"] for p in c["pages"]], ["chat", "translation", "tasks"])

    def test_a_model_that_does_text_and_decisions_keeps_its_chat_link(self):
        self.addCleanup(self.app.close)
        self.download()
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODALITIES": "text,decisions"}):
            self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
            self.wait_chat("running")
        c = self.get_json("/api/state")["chat"]
        self.assertNotIn("decision_only", c)
        self.assertTrue(c["url"])
        self.assertTrue(any(p["id"] == "chat" for p in c["pages"]))

    def test_opencode_settings_asked_for_before_the_next_guard_round_still_use_the_guard(self):
        """A small model can be running before the watch thread's next round: the page asks for the settings at
        once, so they must not point OpenCode straight at llama-server."""
        self.addCleanup(self.app.close)
        self.download()
        self.assertEqual(self.post("/api/chat/start", {"id": self.top["id"]})[0], 202)
        self.wait_chat("running")
        rows = {r["id"]: r for r in self.get_json("/api/clients")["clients"]}
        self.assertIsNotNone(self.app.guard_proxy)
        self.assertIn(f"http://127.0.0.1:{self.app.guard_proxy.port}/v1", rows["opencode"]["text"])

    def test_all_my_models_says_the_templates_were_not_checked_instead_of_an_older_result(self):
        self.addCleanup(self.app.close)
        self.app.guard.model = {"path": "/m/old.gguf", "name": "old.gguf", "findings": [], "templates": ["t"], "error": ""}
        router = {"state": "running", "pid": 999999, "port": 65535, "model": "All my models", "model_path": "",
                  "router": ["a", "b"]}
        with unittest.mock.patch.object(self.app.chat, "status", return_value=router):
            self.app.guard_tick()
            model = self.get_json("/api/guard")["guard"]["model"]
        self.assertEqual(model["path"], "")
        self.assertIn("not checked", model["note"])

    def test_check_now_needs_the_page_token(self):
        self.start_and_guard()
        self.assertEqual(self.post("/api/guard/check", {}, token=False)[0], 403)
        with unittest.mock.patch.object(self.app, "guard_tick", wraps=self.app.guard_tick) as tick:
            status, body = self.post("/api/guard/check", {})
        self.assertEqual(status, 200)
        self.assertEqual(tick.call_count, 1, "Check now checks; it does not show the last answer again")
        self.assertIn("network", body["guard"])

    def test_a_failed_checksum_lookup_says_why_and_another_failure_does_not_borrow_its_words(self):
        said = {(e, why): setup_common.download_error(unittest.mock.Mock(error=e, why=why))
                for e in ("hub-unreachable", "disk") for why in ("", "No answer from the proxy.")}
        self.assertIn("No answer from the proxy.", said["hub-unreachable", "No answer from the proxy."])
        self.assertEqual(said["disk", ""], said["disk", "No answer from the proxy."])
        self.assertNotIn("checksum", said["disk", ""])

    def test_unsafe_extra_args_are_explained_before_anything_starts(self):
        self.download()
        with unittest.mock.patch.dict("os.environ", {"EXTRA_ARGS": "--host 0.0.0.0"}):
            p = self.chat("/api/chat?id=" + urllib.parse.quote(self.top["id"]))["preview"]
            self.assertIn("LP_ALLOW_LAN=1", p["refused"])
            status, body = self.post("/api/chat/start", {"id": self.top["id"]})
        self.assertEqual(status, 409)
        self.assertIn("other computers", body["error"])

    # --- image support: the model's vision projector (mmproj) ---
    def hub_with_projector(self, projector=("mmproj-model-f16.gguf", 7)):
        sibs = [{"rfilename": f, "size": s} for f, s in self.app.offered[self.top["id"]]["files"]]
        if projector:
            sibs.append({"rfilename": projector[0], "size": projector[1]})
        seen = []

        def http_json(url):
            seen.append(url)
            return {"siblings": sibs} if "/api/models/" in url else None
        p = unittest.mock.patch.object(hub, "http_json", http_json)
        p.start()
        self.addCleanup(p.stop)
        return seen

    def vision(self):
        return self.get_json("/api/vision?id=" + urllib.parse.quote(self.top["id"]))

    def get_vision(self):
        status, body = self.post("/api/vision/get", {"id": self.top["id"]})
        self.assertEqual(status, 202, body)
        v = wait_until(self.vision, lambda v: v["job"].get("state") in ("done", "error"))
        if v["job"].get("state") not in ("done", "error"):
            self.fail(v)
        return v

    def test_image_support_is_offered_when_the_repo_has_a_projector(self):
        self.download()
        seen = self.hub_with_projector()
        v = self.vision()
        self.assertEqual((v["have"], v["flag"]), (False, True))
        self.assertEqual(v["available"], {"file": "mmproj-model-f16.gguf", "size": 7})
        self.vision()
        self.assertEqual(len(seen), 1, "the Hub is asked once per repo")

    def test_getting_image_support_downloads_it_and_the_chat_loads_it(self):
        self.download()
        self.hub_with_projector()
        v = self.get_vision()
        self.assertEqual((v["job"]["state"], v["have"]), ("done", True), v)
        proj = ms.models_dir() / v["file"]
        self.assertTrue(proj.is_file())
        self.assertEqual(downloads.source_file(proj).read_text(encoding="utf-8"), self.app.offered[self.top["id"]]["repo"])
        p = self.preview()
        shown = self.app.chat.shown(["--mmproj", str(proj)])      # quoted for the pinned OS, as the page shows it
        self.assertIn(shown, p["cmd"])
        self.assertTrue(all(shown in x["cmd"] for x in p["presets"] if x["available"]))

    def test_the_projector_lookup_needs_the_page_token_and_has_no_side_effect_without_it(self):
        """GET /api/vision can ask Hugging Face and write the discovery cache, so a web page's <img src> must not."""
        self.download()
        seen = self.hub_with_projector()
        path = "/api/vision?id=" + urllib.parse.quote(self.top["id"])
        self.assertEqual(self.call("GET", path)[0], 403)
        self.assertEqual(self.call("GET", path, headers={"X-LP-Token": "wrong"})[0], 403)
        self.assertEqual(seen, [], "the Hub was not asked")
        self.assertEqual(self.vision()["available"], {"file": "mmproj-model-f16.gguf", "size": 7})
        self.assertEqual(len(seen), 1)

    def test_a_projector_this_llama_server_cannot_load_is_not_passed(self):
        self.download()
        self.hub_with_projector()
        self.get_vision()
        self.app.chat.help = lambda argv: "-m,    --model FNAME      model path\n"
        self.app.chat._flags.clear()
        v = self.vision()
        self.assertEqual((v["have"], v["flag"]), (True, False))
        self.assertIn("--mmproj", v["why"])
        self.assertNotIn("--mmproj", self.preview()["cmd"])

    def test_a_model_without_a_projector_says_it_does_not_read_images(self):
        self.download()
        self.hub_with_projector(None)
        v = self.vision()
        self.assertIsNone(v["available"])
        self.assertIn("does not read images", v["why"])
        self.assertEqual(self.post("/api/vision/get", {"id": self.top["id"]})[0], 409)

    def test_a_proxy_that_refuses_the_connection_is_named_when_the_projector_lookup_fails(self):
        self.download()
        refused = urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))
        with unittest.mock.patch.object(hub, "http_get", side_effect=refused):
            v = self.vision()
            self.assertIsNone(v["available"])
            self.assertIn("network, firewall or proxy: Tunnel connection failed: 403 Forbidden", v["why"])
            self.assertNotIn("gated", v["why"])
            status, body = self.post("/api/vision/get", {"id": self.top["id"]})
            self.assertEqual(status, 409)
            self.assertIn("Tunnel connection failed: 403 Forbidden", body["error"])
        self.hub_with_projector()                     # the failure is not remembered: the next lookup asks again
        self.assertEqual(self.vision()["available"], {"file": "mmproj-model-f16.gguf", "size": 7})

    def test_a_model_and_its_image_support_never_download_at_once(self):
        """Review finding: both used one module-global failure reason, so each could report the other's failure (it is now the Result of each job)."""
        self.download()
        self.hub_with_projector()
        self.app.job = {"state": "downloading"}
        status, body = self.post("/api/vision/get", {"id": self.top["id"]})
        self.app.job = {"state": "idle"}
        self.assertEqual(status, 409)
        self.assertIn("download", body["error"])
        self.app.vision_job = {"state": "downloading"}
        self.addCleanup(setattr, self.app, "vision_job", {"state": "idle"})
        self.assertEqual(self.post("/api/install", {"id": self.top["id"]})[0], 409)

    def test_a_context_in_odd_digits_is_ignored_not_a_crash(self):
        self.download()
        self.assertIn("preview", self.chat("/api/chat?id=" + urllib.parse.quote(self.top["id"]) + "&ctx=%C2%B2"))

    def test_getting_image_support_needs_the_token_and_an_offered_model(self):
        self.download()
        self.hub_with_projector()
        self.assertEqual(self.post("/api/vision/get", {"id": self.top["id"]}, token=False)[0], 403)
        self.assertEqual(self.post("/api/vision/get", {"id": "evil/x|y.gguf"})[0], 404)

    def test_who_uses_the_port_is_asked_of_the_pinned_machine_not_the_host(self):
        """Rule 2: the lookup programs come from the (fake) probe, and the OS rules from its system."""
        self.download()
        occ = self.tcs.Occupied(self)
        self.app.probe = FakeProbe("Windows", path={"netstat": r"C:\Windows\System32\netstat.exe"},
                                   output={r"C:\Windows\System32\netstat.exe": ""})
        with unittest.mock.patch.dict("os.environ", {"PORT": str(occ.port)}):
            busy = self.chat("/api/chat?id=" + urllib.parse.quote(self.top["id"]))["preview"]["busy"]
        self.assertTrue(any(line.startswith("netstat:") for line in busy["looked"]), busy["looked"])
        self.assertEqual(self.app.probe.ran[0][0], r"C:\Windows\System32\netstat.exe")


class TestModelsApi(UiBase):
    """My models: what is in the models folder (/api/models) and deleting one (/api/models/delete)."""

    def setUp(self):
        super().setUp()
        self.dir = ms.models_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE / "fixtures" / "llama-shape.gguf", self.dir / "shape.gguf")
        (self.dir / "shape.gguf.source").write_text("o/Shape-GGUF", encoding="utf-8")
        (self.dir / "other.gguf").write_bytes(b"x" * 10)

    def test_lists_each_model_with_its_size_origin_and_shape(self):
        d = self.get_json("/api/models")
        by = {m["id"]: m for m in d["models"]}
        self.assertEqual(sorted(by), ["other.gguf", "shape.gguf"])
        self.assertEqual(by["shape.gguf"]["repo"], "o/Shape-GGUF")
        self.assertEqual((by["shape.gguf"]["arch"], by["shape.gguf"]["layers"], by["shape.gguf"]["train_ctx"]), ("llama", 32, 131072))
        self.assertIn("not a GGUF file", by["other.gguf"]["header_error"])
        self.assertEqual(d["dir"], str(self.dir))
        self.assertGreater(d["free"], 0)
        self.assertEqual(d["total"], sum(m["size"] for m in d["models"]))

    def test_one_listing_reads_each_header_once(self):
        """Measured 2026-12-19: the first listing read every header twice (the completeness check and the details),
        and a header with a 248,000-word vocabulary is the slow part. A folder of 100 models took 13 s, not 7."""
        for i in range(3):
            shutil.copy(HERE / "fixtures" / "llama-shape.gguf", self.dir / f"m{i}.gguf")
        real, calls = local_models.gguf.describe, []
        def counting(path):
            calls.append(Path(path).name)
            return real(path)
        with unittest.mock.patch.object(local_models.gguf, "describe", counting):
            self.get_json("/api/models")
        self.assertEqual(sorted(calls), sorted(set(calls)), calls)

    def test_a_draft_only_file_is_listed_with_why_and_is_refused_before_llama_server_starts(self):
        """Reported 2026-12-18: a DFlash draft was started alone and llama-server failed with "dflash requires
        ctx_other to be set". The page must say why, and the start is refused without running llama-server."""
        (self.dir / "dflash-Qwen4-35B-A3B-Q8_0.gguf").write_bytes(gguf_with_arch("dflash"))
        by = {m["id"]: m for m in self.get_json("/api/models")["models"]}
        self.assertIn("draft", by["dflash-Qwen4-35B-A3B-Q8_0.gguf"]["draft"])
        self.assertEqual(by["shape.gguf"]["draft"], "")
        status, body = self.app.chat_start({"id": "local:dflash-Qwen4-35B-A3B-Q8_0.gguf"})
        self.assertEqual(status, 409, body)
        self.assertIn("draft", body["error"])
        self.assertNotEqual(self.app.chat.status().get("state"), "starting")

    def test_split_refusal_follows_the_second_shard_through_replacement(self):
        first = "Pair-00001-of-00002.gguf"
        second = self.dir / "Pair-00002-of-00002.gguf"
        shutil.copy(self.dir / "shape.gguf", self.dir / first)
        bad = gguf_with_tensors([("x", [8], 142, 0)], 32, layers=True)
        second.write_bytes(bad)
        (self.dir / (first + ".part")).write_bytes(bad)
        (self.dir / (first + ".source")).write_text("o/Pair", encoding="utf-8")

        def row():
            return next(m for m in self.get_json("/api/models")["models"] if m["id"] == first)

        why = row()["unknown_why"]
        self.assertIn("type 142", why)
        self.app.offered["pair"] = {"repo": "o/Pair", "files": [(first, (self.dir / first).stat().st_size),
                                                               (second.name, second.stat().st_size)], "title": "Pair"}
        with unittest.mock.patch.object(self.app.chat, "start", return_value=(202, {})) as start:
            for mid in ("local:" + first, "pair"):
                self.assertEqual(self.app.chat_start({"id": mid}), (409, {"error": why}))
            start.assert_not_called()
            status, body = self.app.compare_start({"ids": ["shape.gguf", first]})
            self.assertEqual(status, 409)
            self.assertIn(why, body["error"])
            self.assertIsNone(self.app.compare)

            replacement = self.dir / "replacement"
            replacement.write_bytes(gguf_with_tensors([("x", [8], F32, 0)], 32, layers=True))
            self.assertEqual(replacement.stat().st_size, second.stat().st_size)
            shutil.copystat(second, replacement)
            replacement.replace(second)
            self.assertEqual(row()["unknown_why"], "")
            self.assertEqual(self.app.chat_start({"id": "local:" + first})[0], 202)
            start.assert_called_once()

    def test_split_refusal_for_draft_in_later_shard(self):
        first = "Pair-00001-of-00002.gguf"
        shutil.copy(self.dir / "shape.gguf", self.dir / first)
        (self.dir / "Pair-00002-of-00002.gguf").write_bytes(gguf_with_arch("dflash"))
        by = {m["id"]: m for m in self.get_json("/api/models")["models"]}
        self.assertIn("draft", by[first]["draft"])
        self.assertEqual(self.app.chat_start({"id": "local:" + first}), (409, {"error": by[first]["draft"]}))

    def test_a_file_with_an_unknown_tensor_type_cannot_be_compared_and_says_why(self):
        """The owner's decision: the official llama-server stops on a tensor type it does not know, so
        the comparison is refused before it starts, with the reason My models shows."""
        (self.dir / "Fork-PQ2_0.gguf").write_bytes(gguf_with_tensors([("x", [64], 142, 0)], 32, layers=True))
        shutil.copy(HERE / "fixtures" / "llama-shape.gguf", self.dir / "shape2.gguf")
        by = {m["id"]: m for m in self.get_json("/api/models")["models"]}
        self.assertIn("type 142", by["Fork-PQ2_0.gguf"]["unknown_why"])
        status, body = self.post("/api/compare/start", {"ids": ["shape.gguf", "Fork-PQ2_0.gguf"]})
        self.assertEqual(status, 409, body)
        self.assertIn("Fork-PQ2_0.gguf", body["error"])
        self.assertIn(by["Fork-PQ2_0.gguf"]["unknown_why"], body["error"])
        (self.dir / "dflash-draft.gguf").write_bytes(gguf_with_arch("dflash"))
        status, body = self.post("/api/compare/start", {"ids": ["shape.gguf", "dflash-draft.gguf"]})
        self.assertEqual(status, 409, body)
        self.assertIn("draft", body["error"])
        self.assertIsNone(self.app.compare, "nothing was started")

    def test_a_model_file_cut_short_is_listed_as_incomplete_and_cannot_be_compared(self):
        whole = gguf_with_tensors([("a", [8], F32, 0)], 32)
        (self.dir / "cut.gguf").write_bytes(whole[:-1])
        by = {m["id"]: m for m in self.get_json("/api/models")["models"]}
        self.assertEqual((by["cut.gguf"]["kind"], by["cut.gguf"]["size"], by["cut.gguf"]["need"]),
                         ("incomplete", len(whole) - 1, len(whole)))
        status, body = self.post("/api/compare/start", {"ids": ["shape.gguf", "cut.gguf"]})
        self.assertEqual(status, 400, body)

    def test_delete_removes_the_model_and_needs_the_token(self):
        self.assertEqual(self.post("/api/models/delete", {"id": "shape.gguf"}, token=False)[0], 403)
        self.assertTrue((self.dir / "shape.gguf").exists())
        status, body = self.post("/api/models/delete", {"id": "shape.gguf"})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body["removed"]), ["shape.gguf", "shape.gguf.source"])
        self.assertFalse((self.dir / "shape.gguf").exists())
        self.assertEqual([m["id"] for m in body["models"]], ["other.gguf"], "the answer is the new list")

    def test_delete_refuses_paths_and_unknown_names(self):
        outside = self.tmp / "keep.gguf"
        outside.write_bytes(b"x")
        for bad in ("../keep.gguf", str(outside), "missing.gguf", 5, None):
            with self.subTest(id=bad):
                self.assertEqual(self.post("/api/models/delete", {"id": bad})[0], 404)
        self.assertTrue(outside.exists())

    def test_the_model_a_chat_is_running_cannot_be_deleted(self):
        self.app.chat.job = {"state": "running", "model_path": str(self.dir / "shape.gguf")}
        self.addCleanup(setattr, self.app.chat, "job", {"state": "idle"})
        status, body = self.post("/api/models/delete", {"id": "shape.gguf"})
        self.assertEqual(status, 409)
        self.assertIn("Stop the chat", body["error"])
        self.assertTrue((self.dir / "shape.gguf").exists())
        self.assertEqual(self.post("/api/models/delete", {"id": "other.gguf"})[0], 200, "other models can go")

    def test_nothing_is_deleted_while_all_my_models_are_served(self):
        """Review finding: in router mode the chat has no single model_path, so any served model could be deleted."""
        self.app.chat.job = {"state": "running", "model_path": "", "router": ["shape", "other"]}
        self.addCleanup(setattr, self.app.chat, "job", {"state": "idle"})
        status, body = self.post("/api/models/delete", {"id": "other.gguf"})
        self.assertEqual(status, 409)
        self.assertIn("all your models", body["error"])

    def test_the_image_support_file_of_the_running_chat_cannot_be_deleted(self):
        (self.dir / "mmproj-s.gguf").write_bytes(b"p")
        (self.dir / "mmproj-s.gguf.source").write_text("o/Shape-GGUF", encoding="utf-8")
        self.app.chat.job = {"state": "running", "model_path": str(self.dir / "shape.gguf")}
        self.addCleanup(setattr, self.app.chat, "job", {"state": "idle"})
        self.assertEqual(self.post("/api/models/delete", {"id": "mmproj-s.gguf"})[0], 409)

    def test_nothing_is_deleted_while_image_support_or_a_terminal_download_runs(self):
        self.app.vision_job = {"state": "downloading"}
        self.assertEqual(self.post("/api/models/delete", {"id": "other.gguf"})[0], 409)
        self.app.vision_job = {"state": "idle"}
        ms.state_update({"dl_active": "1"})
        self.assertEqual(self.post("/api/models/delete", {"id": "other.gguf"})[0], 409)
        ms.state_update({"dl_active": "0"})
        self.assertEqual(self.post("/api/models/delete", {"id": "other.gguf"})[0], 200)

    def test_a_strange_header_does_not_break_the_list(self):
        """Review finding: a header with block_count stored as text raised out of /api/models."""
        import struct

        def s(t):
            b = t.encode()
            return struct.pack("<Q", len(b)) + b
        kvs = [(s("general.architecture"), struct.pack("<I", 8) + s("llama")),
               (s("llama.block_count"), struct.pack("<I", 8) + s("x")),
               (s("llama.embedding_length"), struct.pack("<I", 4) + struct.pack("<I", 64)),
               (s("llama.attention.head_count"), struct.pack("<I", 4) + struct.pack("<I", 4))]
        (self.dir / "odd.gguf").write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs)) + b"".join(k + v for k, v in kvs))
        d = self.get_json("/api/models")
        self.assertIn("odd.gguf", [m["id"] for m in d["models"]])

    def test_nothing_is_deleted_while_a_download_runs(self):
        self.app.job = {"state": "downloading", "title": "X"}
        self.addCleanup(setattr, self.app, "job", {"state": "idle"})
        status, body = self.post("/api/models/delete", {"id": "other.gguf"})
        self.assertEqual(status, 409)
        self.assertIn("download", body["error"])


class TestCompareApi(UiBase):
    """Compare models: two or three models from My models, the same prompts, one model in memory at a time."""

    def setUp(self):
        super().setUp()
        import test_chat_server as tcs
        self.tcs = tcs
        p = unittest.mock.patch.dict("os.environ", {"PORT": str(tcs.free_port()), "EXTRA_ARGS": ""})
        p.start()
        self.addCleanup(p.stop)
        self.app.chat.find_server = lambda: list(tcs.SERVER)
        self.addCleanup(self.app.chat.stop)
        d = ms.models_dir()
        d.mkdir(parents=True, exist_ok=True)
        for n in ("a.gguf", "b.gguf", "c.gguf"):
            (d / n).write_bytes(b"x")
        (d / "mmproj-x.gguf").write_bytes(b"x")
        self.addCleanup(lambda: self.app.compare and self.app.compare.stop())

    def wait(self, *states):
        for _ in range(600):
            s = self.get_json("/api/compare")
            if s["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(self.get_json("/api/compare"))

    def test_compares_the_chosen_models_and_reports_each_answer(self):
        self.assertEqual(self.get_json("/api/compare")["state"], "idle")
        status, body = self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})
        self.assertEqual(status, 202, body)
        s = self.wait("done")
        self.assertEqual([m["file"] for m in s["models"]], ["a.gguf", "b.gguf"])
        self.assertEqual(len(s["models"][0]["results"]), len(s["prompts"]))
        self.assertTrue(s["models"][1]["results"][0]["text"].startswith("[b.gguf] "))
        self.assertIn("-c 4096", s["models"][0]["cmd"], "every model gets the same short context")

    def test_only_models_from_the_folder_two_or_three_of_them(self):
        for ids in (["a.gguf"], ["a.gguf", "a.gguf"], ["a.gguf", "../x.gguf"], ["a.gguf", "mmproj-x.gguf"],
                    ["a.gguf", "b.gguf", "c.gguf", "a.gguf"], "a.gguf", None):
            with self.subTest(ids=ids):
                self.assertEqual(self.post("/api/compare/start", {"ids": ids})[0], 400)
        self.assertEqual(self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]}, token=False)[0], 403)

    def test_a_comparison_and_a_chat_never_run_at_once(self):
        self.app.chat.job = {"state": "running"}
        status, body = self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})
        self.app.chat.job = {"state": "idle"}
        self.assertEqual(status, 409)
        self.assertIn("Stop the chat", body["error"])
        with unittest.mock.patch.dict("os.environ", {"FAKE_LLAMA_REPLY_S": "3"}):
            self.assertEqual(self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})[0], 202)
            status, body = self.app.chat_start({"id": "whatever"})
        self.assertEqual(status, 409)
        self.assertIn("comparison", body["error"])

    def test_no_engine_starts_during_a_comparison(self):
        """Reproduced: the OCR and speech engines started beside a comparison, so two models were in memory."""
        model = ui_server.whisper_server.MODELS[0]["name"]
        engines = (("/api/ocr/start", {}, self.app.ocr), ("/api/transcribe/start", {}, self.app.transcribe),
                   ("/api/whisper/start", {"model": model}, self.app.whisper))
        with unittest.mock.patch.dict("os.environ", {"FAKE_LLAMA_REPLY_S": "3"}), \
                unittest.mock.patch.object(self.app, "whisper_local", lambda: ({model: Path("w.bin")}, [])):
            self.assertEqual(self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})[0], 202)
            for path, sent, engine in engines:
                with self.subTest(path=path), \
                        unittest.mock.patch.object(engine, "start", return_value=(202, {})) as start:
                    status, body = self.post(path, sent)
                    self.assertEqual(status, 409, body)
                    self.assertIn("comparison", body["error"])
                    start.assert_not_called()
            self.post("/api/compare/stop", {})
            with unittest.mock.patch.object(self.app.ocr, "start", return_value=(202, {})):
                self.assertEqual(self.post("/api/ocr/start", {})[0], 202, "free again when the comparison has ended")

    def test_no_comparison_starts_while_an_engine_holds_a_model(self):
        for engine, name in ((self.app.ocr, "OCR"), (self.app.whisper, "speech"), (self.app.transcribe, "speech")):
            with self.subTest(engine=type(engine).__module__), \
                    unittest.mock.patch.object(engine, "status", lambda: {"state": "running"}):
                status, body = self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})
                self.assertEqual(status, 409, body)
                self.assertIn(f"Stop the {name} engine first", body["error"])
                self.assertIsNone(self.app.compare, "nothing was started")

    def test_no_model_is_deleted_during_a_comparison(self):
        with unittest.mock.patch.dict("os.environ", {"FAKE_LLAMA_REPLY_S": "3"}):
            self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})
            status, body = self.post("/api/models/delete", {"id": "c.gguf"})
        self.assertEqual(status, 409)
        self.assertIn("comparison", body["error"])

    def test_llama_cpp_is_not_replaced_during_a_comparison(self):
        """Review finding: install refused during a chat, but not during a comparison running the same binary."""
        with unittest.mock.patch.dict("os.environ", {"FAKE_LLAMA_REPLY_S": "3"}):
            self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})
            status, body = self.app.llama_install({})
        self.assertEqual(status, 409)
        self.assertIn("comparison", body["error"])

    def test_stop(self):
        with unittest.mock.patch.dict("os.environ", {"FAKE_LLAMA_REPLY_S": "5"}):
            self.post("/api/compare/start", {"ids": ["a.gguf", "b.gguf"]})
            status, body = self.post("/api/compare/stop", {})
        self.assertEqual((status, body["state"]), (200, "stopped"))


class TestRouterApi(UiBase):
    """All my models at one address: llama-server's router mode over the models folder."""

    def setUp(self):
        super().setUp()
        import test_chat_server as tcs
        p = unittest.mock.patch.dict("os.environ", {"PORT": str(tcs.free_port()), "EXTRA_ARGS": ""})
        p.start()
        self.addCleanup(p.stop)
        self.app.chat.find_server = lambda: list(tcs.SERVER)
        self.addCleanup(self.app.chat.stop)
        self.dir = ms.models_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        for n, src in (("alpha.gguf", "o/A"), ("beta.gguf", "o/B"), ("mmproj-b.gguf", "o/B")):
            (self.dir / n).write_bytes(b"x" if n.startswith("mmproj") else gguf_with_arch("llama"))
            (self.dir / (n + ".source")).write_text(src, encoding="utf-8")

    def test_a_file_llama_server_cannot_load_alone_is_left_out_and_the_log_says_why(self):
        """Found 2026-12-19: the router offered Ternary-Bonsai-2-2B-PQ2_0.gguf; asking for it answered "failed to load"."""
        (self.dir / "Fork-PQ2_0.gguf").write_bytes(gguf_with_tensors([("x", [64], 142, 0)], 32, layers=True))
        r = self.get_json("/api/router")
        self.assertEqual(r["models"], ["alpha", "beta"])
        self.assertEqual([x["file"] for x in r["left_out"]], ["Fork-PQ2_0.gguf"])
        self.assertIn("type 142", r["left_out"][0]["why"])
        status, body = self.post("/api/router/start", {})
        self.assertEqual(status, 202, body)
        log = "\n".join(self.get_json("/api/chat")["chat"]["log"])
        self.assertIn("left out Fork-PQ2_0.gguf", log, "the miss is logged (rule 5)")

    def test_offers_every_model_behind_one_address(self):
        r = self.get_json("/api/router")
        self.assertTrue(r["available"], r)
        self.assertEqual(r["models"], ["alpha", "beta"])
        self.assertIn("--models-preset", r["cmd"])
        self.assertIn("--models-max 1", r["cmd"])
        self.assertNotIn(" -m ", r["cmd"])

    def test_idle_sleep_is_offered_and_described_only_when_this_llama_server_lists_it(self):
        r = self.get_json("/api/router")
        self.assertIn("--sleep-idle-seconds 600", r["cmd"])
        self.assertEqual(r["idle_seconds"], 600)
        self.assertEqual(r["idle_why"], "")
        b12810 = (HERE / "fixtures" / "llama_server_help_b12810.txt").read_text(encoding="utf-8")
        self.app.chat.help = lambda argv: b12810
        self.app.chat._flags.clear()
        self.assertEqual(self.get_json("/api/router")["idle_seconds"], 600)
        # a build with router mode but no --sleep-idle-seconds: works as before, says why, nothing is claimed
        self.app.chat.help = lambda argv: "".join(
            ln + "\n" for ln in b12810.splitlines() if "sleep-idle" not in ln and not ln.startswith(" " * 20 + "(default: -1; -1"))
        self.app.chat._flags.clear()
        r = self.get_json("/api/router")
        self.assertTrue(r["available"], r)
        self.assertNotIn("--sleep-idle-seconds", r["cmd"])
        self.assertIn("--models-max 1", r["cmd"])
        self.assertEqual(r["idle_seconds"], 0)
        self.assertIn("--sleep-idle-seconds", r["idle_why"])
        status, body = self.post("/api/router/start", {})
        self.assertEqual(status, 202, body)
        log = "\n".join(self.get_json("/api/chat")["chat"]["log"])
        self.assertIn("--sleep-idle-seconds", log, "the miss is logged (rule 5)")

    def test_the_hit_is_logged_too(self):
        status, body = self.post("/api/router/start", {})
        self.assertEqual(status, 202, body)
        log = "\n".join(self.get_json("/api/chat")["chat"]["log"])
        self.assertIn("--sleep-idle-seconds 600", log)

    def test_start_writes_the_preset_and_runs_the_router(self):
        status, body = self.post("/api/router/start", {})
        self.assertEqual(status, 202, body)
        for _ in range(200):
            s = self.get_json("/api/chat")["chat"]
            if s["state"] == "running":
                break
            time.sleep(0.05)
        self.assertEqual(s["state"], "running", s)
        self.assertEqual(s["router"], ["alpha", "beta"])
        self.assertEqual(s["api_url"], f"http://127.0.0.1:{self.app.guard_proxy.port}/v1")
        ini = self.app.router_preset.read_text(encoding="utf-8")
        self.assertIn(f"[beta]\nmodel = {self.dir / 'beta.gguf'}\nmmproj = {self.dir / 'mmproj-b.gguf'}\n", ini)
        self.assertIn("[*]\nc = 4096\n", ini, "each model gets a short context unless the user sets one")
        self.assertEqual(self.post("/api/router/start", {})[0], 409, "one server at a time")

    def test_an_old_llama_server_without_router_mode_is_told_so(self):
        self.app.chat.help = lambda argv: "-m,    --model FNAME      model path\n"
        self.app.chat._flags.clear()
        r = self.get_json("/api/router")
        self.assertFalse(r["available"])
        self.assertIn("--models-preset", r["why"])
        self.assertNotIn("cmd", r)
        self.assertEqual(self.post("/api/router/start", {})[0], 409)

    def test_needs_two_models_and_the_token(self):
        self.assertEqual(self.post("/api/router/start", {}, token=False)[0], 403)
        (self.dir / "beta.gguf").unlink()
        r = self.get_json("/api/router")
        self.assertFalse(r["available"])
        self.assertIn("two", r["why"])


class TestLlamaApi(UiBase):
    """Install llama.cpp from the page: /api/llama (what was found, why an install is offered, how) and
    /api/llama/install. The installer's own behaviour is in test_llama_install.py; this is the wiring and the rules."""

    def setUp(self):
        super().setUp()
        import test_llama_install as tli
        self.tli = tli
        self.bin = self.tmp / "proj" / "bin"
        self.release = json.loads(json.dumps(tli.RELEASE))
        data = tli.tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"})
        for a in self.release["assets"]:
            if a["name"] == "llama-b7777-bin-ubuntu-x64.tar.gz":
                a.update(size=len(data), digest="sha256:" + hashlib.sha256(data).hexdigest())
                self.archives = {a["browser_download_url"]: data}
        self.app.bin_dir = self.bin
        # as hardware.find_llama_server: a copy found earlier in the lookup order wins, else the one in bin/
        exe = self.bin / "llama-server"
        p = unittest.mock.patch.object(ms, "find_llama_server", lambda: self.found_server or (str(exe) if exe.is_file() else ""))
        p.start()
        self.addCleanup(p.stop)
        self.app.installer = self.app.make_installer(fetch_json=lambda url: self.release, fetch_file=self.fetch_file,
                                                     version=tli.fake_version)
        self.hw = ms.Hw(ram_mb=16384, cores=8)                  # no GPU unless a test says so
        self.app.hw = self.hw

    def fetch_file(self, url, dest, on_progress=None):
        Path(dest).write_bytes(self.archives[url])

    def llama(self):
        return self.get_json("/api/llama")

    def test_why_an_install_is_offered(self):
        self.assertEqual(self.llama()["need"], "missing")
        self.found_server = "/opt/llama/llama-server"
        self.app.llama_version = lambda argv: (False, "error while loading shared libraries")
        s = self.llama()
        self.assertEqual((s["need"], s["found"], s["works"]), ("broken", "/opt/llama/llama-server", False))
        self.assertFalse(self.get_json("/api/state")["llama_server"], "found but cannot run is not 'llama-server found'")
        self.app.llama_version = lambda argv: (True, "version: 4242 (abc1234)")
        self.app.hw = ms.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="G", vram_mb=8192, gpu_usable=False)
        self.assertEqual(self.llama()["need"], "no-gpu")
        self.app.hw.gpu_usable = True
        s = self.llama()
        self.assertEqual((s["need"], s["version"]), ("", "version: 4242 (abc1234)"))
        self.assertTrue(self.get_json("/api/state")["llama_server"])

    def test_offer_depends_on_the_os_and_on_brew_being_found(self):
        self.assertEqual(self.llama()["offer"]["how"], "download")
        self.app.probe = FakeProbe("Darwin")
        self.assertEqual(self.llama()["offer"]["how"], "manual")
        self.app.probe = FakeProbe("Darwin", path={"brew": "/opt/homebrew/bin/brew"})
        self.assertEqual(self.llama()["offer"], {"how": "brew", "cmd": "brew install llama.cpp"})

    def test_installs_into_bin_and_the_page_then_finds_it(self):
        status, body = self.post("/api/llama/install", {})
        self.assertEqual(status, 202, body)
        for _ in range(200):
            job = self.llama()["job"]
            if job["state"] in ("done", "failed"):
                break
            time.sleep(0.02)
        self.assertEqual(job["state"], "done", job)
        self.assertTrue((self.bin / "llama-server").is_file())
        self.found_server = str(self.bin / "llama-server")
        self.assertEqual(self.llama()["need"], "")

    # --- "Tell me when llama.cpp has a new version" ---------------------------------------------------
    def counting_releases(self):
        self.asked = []
        self.app.installer = self.app.make_installer(fetch_json=lambda url: self.asked.append(url) or self.release,
                                                     fetch_file=self.fetch_file, version=self.tli.fake_version)

    def put_in_bin(self):
        self.bin.mkdir(parents=True, exist_ok=True)
        (self.bin / "llama-server").write_bytes(b"x")

    def test_an_older_copy_in_bin_is_reported_with_both_builds_and_the_install_as_the_way_to_update(self):
        self.put_in_bin()
        self.counting_releases()
        u = self.llama()["update"]
        self.assertEqual((u["status"], u["installed"], u["latest"], u["latest_tag"], u["how"]),
                         ("update", 4242, 7777, "b7777", "download"), u)

    def test_a_current_copy_is_up_to_date(self):
        self.put_in_bin()
        self.app.llama_version = lambda argv: (True, "version: 7777 (abc1234)")
        self.assertEqual(self.llama()["update"]["status"], "up-to-date")

    def test_unknown_is_reported_with_the_reason_for_each_case(self):
        self.assertEqual((self.llama()["update"]["status"], "No llama-server" in self.llama()["update"]["reason"]), ("unknown", True))
        self.put_in_bin()
        self.app.llama_version = lambda argv: (False, "error while loading shared libraries")
        self.assertIn("--version", self.llama()["update"]["reason"])
        self.app.llama_version = lambda argv: (True, "version: 0.8.0")
        self.assertIn("build number", self.llama()["update"]["reason"])
        self.app.llama_version = lambda argv: (True, "version: 4242 (abc1234)")

        def offline(url):
            raise OSError("offline")
        self.app.installer = self.app.make_installer(fetch_json=offline, version=self.tli.fake_version)
        u = self.llama()["update"]
        self.assertEqual(u["status"], "unknown")
        self.assertIn("could not be reached", u["reason"])
        self.assertTrue(u["looked"], "the misses are logged")

    def test_a_copy_in_bin_is_told_the_installable_build_and_another_copy_the_newest_one(self):
        newest = {"tag_name": "b9000", "assets": []}                    # no archive for this machine yet
        self.app.installer = self.app.make_installer(
            fetch_json=lambda url: [newest, self.release] if url == ui_server.llama_install.RELEASES_LIST else newest,
            fetch_file=self.fetch_file, version=self.tli.fake_version)
        self.put_in_bin()
        u = self.llama()["update"]
        self.assertEqual((u["latest_tag"], u["latest_is"], u["how"]), ("b7777", "installable", "download"), u)
        self.found_server = "/usr/local/bin/llama-server"
        u = self.llama()["update"]
        self.assertEqual((u["latest_tag"], u["latest_is"], u["how"]), ("b9000", "newest", "other"), u)

    def test_a_slow_github_is_reported_as_timed_out_not_waited_for(self):
        self.put_in_bin()

        def hangs(url):
            raise TimeoutError("timed out")
        self.app.installer = self.app.make_installer(fetch_json=hangs, version=self.tli.fake_version)
        t0 = time.monotonic()
        u = self.llama()["update"]
        self.assertEqual(u["status"], "unknown")
        self.assertIn("timed out", u["reason"])
        self.assertLess(time.monotonic() - t0, 5)

    def test_the_release_lookup_is_cached_and_never_made_by_the_state_poll(self):
        self.put_in_bin()
        self.counting_releases()
        self.get_json("/api/state")
        self.assertEqual(self.asked, [], "/api/state must not contact GitHub")
        for _ in range(4):
            self.llama()
        self.assertEqual(len(self.asked), 1, self.asked)

    def test_homebrew_upgrade_command_only_when_brew_was_found(self):
        cellar = "/opt/homebrew/Cellar/llama.cpp/4242/bin/llama-server"
        self.found_server = cellar
        self.app.probe = FakeProbe("Darwin", path={"brew": "/opt/homebrew/bin/brew"})
        self.counting_releases()
        u = self.llama()["update"]
        self.assertEqual((u["status"], u["how"], u["cmd"]), ("update", "brew", "brew upgrade llama.cpp"))
        self.app.probe = FakeProbe("Darwin")
        u = self.llama()["update"]
        self.assertEqual((u["status"], u["how"], u["cmd"]), ("update", "other", ""))

    def test_winget_upgrade_command_only_when_winget_was_found(self):
        self.found_server = r"C:\Users\me\AppData\Local\Microsoft\WinGet\Packages\ggml.llamacpp_x\llama-server.exe"
        self.app.probe = FakeProbe("Windows", path={"winget": r"C:\WindowsApps\winget.exe"})
        self.counting_releases()
        u = self.llama()["update"]
        self.assertEqual((u["how"], u["cmd"]), ("winget", "winget upgrade ggml.llamacpp"))
        self.app.probe = FakeProbe("Windows")
        self.assertEqual(self.llama()["update"]["how"], "other")

    def test_a_copy_elsewhere_on_path_only_gets_the_versions(self):
        self.found_server = "/usr/local/bin/llama-server"
        self.counting_releases()
        u = self.llama()["update"]
        self.assertEqual((u["status"], u["how"], u["cmd"]), ("update", "other", ""))

    def test_an_update_can_be_installed_into_bin_but_only_when_bin_holds_the_copy_in_use(self):
        self.put_in_bin()
        self.counting_releases()
        status, body = self.post("/api/llama/install", {})
        self.assertEqual(status, 202, body)
        for _ in range(200):
            if self.llama()["job"]["state"] in ("done", "failed"):
                break
            time.sleep(0.02)
        self.assertEqual(self.llama()["job"]["state"], "done", self.llama()["job"])
        self.found_server = "/usr/local/bin/llama-server"       # another copy comes first: updating bin/ would not help
        self.app.installer = self.app.make_installer(fetch_json=lambda url: self.release, fetch_file=self.fetch_file,
                                                     version=self.tli.fake_version)
        self.assertEqual(self.post("/api/llama/install", {})[0], 409)

    def test_install_is_refused_when_a_working_llama_server_can_use_the_gpu(self):
        self.found_server = "/opt/llama/llama-server"
        status, body = self.post("/api/llama/install", {})
        self.assertEqual(status, 409)
        self.assertIn("already", body["error"])

    def test_install_is_refused_while_the_chat_is_running(self):
        """Windows cannot replace a running llama-server.exe; and a chat should not lose its server mid-answer."""
        self.app.chat.job = {"state": "running"}
        self.addCleanup(setattr, self.app.chat, "job", {"state": "idle"})
        status, body = self.post("/api/llama/install", {})
        self.assertEqual(status, 409)
        self.assertIn("Stop the chat", body["error"])

    def test_install_is_post_only_behind_the_token_host_and_origin_checks(self):
        self.assertEqual(self.post("/api/llama/install", {}, token=False)[0], 403)
        self.assertEqual(self.post("/api/llama/install", {}, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/llama/install", {}, {"X-LP-Token": self.app.token}, host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/api/llama/install")[0], 404)
        self.assertEqual(self.post("/api/llama/install", {"variant": "../../x"})[0], 400)
        self.assertEqual(self.app.installer.status()["state"], "idle")

    def test_an_amd_gpu_gets_the_vulkan_build_and_the_page_says_it_is_unused(self):
        """AMD / Intel Arc: the installer picks Vulkan, and the page says the current build cannot use the card.
        Recommendations stay CPU-based (gpu_kind is unchanged), as for existing users."""
        self.app.hw = ms.Hw(ram_mb=16384, cores=8)
        self.app.hw.other_gpu, self.app.hw.other_gpu_usable = "AMD Radeon RX 6800", False
        self.found_server = "/opt/llama/llama-server"
        offer = self.llama()["offer"]
        self.assertEqual((offer["how"], offer["kind"]), ("download", "vulkan"))
        self.assertEqual(self.llama()["need"], "no-gpu")
        s = self.get_json("/api/state")
        self.assertTrue(s["gpu_unused"])
        self.assertEqual(s["mode"], "cpu")

    def test_chat_and_install_exclude_each_other(self):
        """A chat must not start (from another tab) while an install replaces the files it runs, nor an install while
        a chat is still stopping. One lock covers both, every busy state counts."""
        self.found_server = ""
        for busy in ("checking", "downloading", "verifying", "installing"):
            with self.subTest(install=busy):
                self.app.installer.job = {"state": busy}
                code, body = self.app.chat_start({"id": "anything"})
                self.assertEqual(code, 409)
                self.assertIn("being installed", body["error"])
        self.app.installer.job = {"state": "idle"}
        for busy in ("reserved", "starting", "running", "stopping"):
            with self.subTest(chat=busy):
                self.app.chat.job = {"state": busy}
                self.assertEqual(self.post("/api/llama/install", {})[0], 409)
        self.app.chat.job = {"state": "idle"}

    def test_a_chat_start_and_an_install_at_the_same_moment_do_not_both_run(self):
        gate, entered = threading.Event(), threading.Event()

        def slow_start(model, title, port=None, settings=None, flags_asked=False):
            entered.set()
            gate.wait(5)
            self.app.chat.job = {"state": "starting"}
            return 202, {}
        self.app.chat.start = slow_start
        self.addCleanup(setattr, self.app.chat, "job", {"state": "idle"})
        offer = {"repo": "o/M-GGUF", "files": [("m.gguf", 4)], "size": 4, "title": "M"}
        self.app.offered["o/M-GGUF|m.gguf"] = offer
        unittest.mock.patch.object(self.app, "_chat_model", return_value=((Path("m.gguf"), "M", ["m.gguf"]), None)).start()
        self.addCleanup(unittest.mock.patch.stopall)
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("chat", self.app.chat_start({"id": "o/M-GGUF|m.gguf"})))
        t.start()
        entered.wait(5)
        u = threading.Thread(target=lambda: out.setdefault("install", self.app.llama_install({})))
        u.start()
        time.sleep(0.3)
        self.assertTrue(u.is_alive(), "the install did not wait for the chat start to finish")
        gate.set()
        t.join(10)
        u.join(10)
        self.assertEqual(out["chat"][0], 202)
        self.assertEqual(out["install"][0], 409)
        self.assertEqual(self.app.installer.status()["state"], "idle")

    def test_the_installer_is_told_the_drivers_cuda_version(self):
        self.app.hw = ms.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="G", vram_mb=8192, gpu_usable=False)
        self.app.hw.cuda_version = "12.4"
        self.assertEqual(self.app.installer.cuda_max(), "12.4")

    def test_hardware_is_detected_again_after_an_install(self):
        """A CUDA build makes the GPU usable: recommendations must follow."""
        calls = []
        unittest.mock.patch.object(ms, "detect_hw", lambda: calls.append(1) or self.hw).start()
        self.addCleanup(unittest.mock.patch.stopall)
        self.post("/api/llama/install", {})
        for _ in range(200):
            if self.llama()["job"]["state"] in ("done", "failed"):
                break
            time.sleep(0.02)
        self.llama()
        self.assertTrue(calls, "hardware was not detected again after the install")


class TestLlamaVersionCache(UiBase):
    """/api/state and /api/llama ask llama_info every poll. The version of the file found is cached while the file
    (and the way it is asked) stays the same, so a poll does not start a new llama-server process each time."""

    def setUp(self):
        super().setUp()
        self.exe = self.tmp / "llama-server"
        self.exe.write_bytes(b"FAKE-BUILD-ONE")
        self.found_server = str(self.exe)
        self.calls = 0
        self.app.llama_version = self.counting("version: 4242 (abc1234)")

    def counting(self, text):
        def fake(argv):
            self.calls += 1
            return True, text
        return fake

    def test_the_same_file_is_asked_once_however_often_it_is_polled(self):
        results = [self.app.llama_info()["version"] for _ in range(3)]
        self.assertEqual(self.calls, 1)
        self.assertEqual(results, ["version: 4242 (abc1234)"] * 3)

    def test_a_file_whose_size_changed_is_asked_again(self):
        self.app.llama_info()
        self.exe.write_bytes(b"FAKE-BUILD-TWO-IS-LONGER")
        self.app.llama_info()
        self.assertEqual(self.calls, 2)

    def test_a_different_version_function_is_asked_without_any_file_change(self):
        self.app.llama_info()
        self.app.llama_version = lambda argv: (True, "version: 7777 (abc1234)")
        self.assertEqual(self.app.llama_info()["version"], "version: 7777 (abc1234)")

    def test_an_install_always_asks_again_even_if_the_file_looks_the_same(self):
        self.app.llama_info()
        self.app._after_install()
        self.app.llama_info()
        self.assertEqual(self.calls, 2)

    def test_after_an_install_the_new_builds_flags_are_used(self):
        """A build that could not run listed no flags. After the install the presets and the password need the new ones."""
        chat = self.app.chat
        chat.find_server, chat.help = lambda: [str(self.exe)], lambda argv: ""
        self.assertFalse(chat.key_wanted())
        chat.help = lambda argv: "--api-key KEY   the password\n"
        self.app._after_install()
        self.assertTrue(chat.key_wanted())

    def test_the_installer_waits_for_a_help_that_runs(self):
        inst = self.app.make_installer()
        self.app.chat.find_server = lambda: [str(self.exe)]
        seen = []
        self.app.chat.help = lambda argv: seen.append(inst.replacing.locked()) or ""
        self.app.chat.help_flags()
        self.assertEqual((seen, inst.replacing.locked()), ([True], False))

    def test_a_path_that_cannot_be_statted_is_never_cached(self):
        self.found_server = str(self.tmp / "missing" / "llama-server")
        self.app.llama_info()
        self.app.llama_info()
        self.assertEqual(self.calls, 2)

    def test_a_failed_answer_is_asked_again(self):
        # A failure (missing library, a timeout) must show up as fixed on the next poll, without a restart.
        state = {"ok": False}

        def fake(argv):
            self.calls += 1
            if state["ok"]:
                return True, "version: 4242 (abc1234)"
            return False, "error while loading shared libraries"
        self.app.llama_version = fake
        self.assertFalse(self.app.llama_info()["works"])
        self.assertFalse(self.app.llama_info()["works"])
        self.assertEqual(self.calls, 2)
        state["ok"] = True
        info = self.app.llama_info()
        self.assertTrue(info["works"])
        self.assertEqual(info["version"], "version: 4242 (abc1234)")
        self.assertEqual(self.calls, 3)

    def test_a_cache_cleared_by_an_install_between_the_two_reads_is_not_a_crash(self):
        """_server_version reads self._version_cache once. An install on another thread can set the cache to None
        at any moment, so two reads ([0], then [1]) could raise TypeError. Simulated deterministically: the entry clears the cache the moment its key is read."""
        app = self.app
        key = (app.llama_version, self.found_server) + tuple(
            getattr(os.stat(self.found_server), name) for name in ("st_dev", "st_ino", "st_size", "st_mtime_ns"))

        class ClearedOnKeyRead(tuple):
            def __getitem__(self, index):
                if index == 0:
                    app._version_cache = None     # what _after_install does on another thread
                return tuple.__getitem__(self, index)

        app._version_cache = ClearedOnKeyRead((key, (True, "version: 4242 (abc1234)")))
        self.assertEqual(app._server_version(self.found_server), (True, "version: 4242 (abc1234)"))
        self.assertEqual(self.calls, 0, "the cached answer is used, not asked again")


class TestHardwareNoteOnThePage(UiBase):
    """A machine that changed while the page was closed: the page notices it when it starts, and the next New models
    refresh (which would find the hardware already saved) says so, once."""

    def setUp(self):
        super().setUp()
        p = unittest.mock.patch.dict("os.environ", {"LP_RADAR_DIR": str(self.tmp / "radar")})
        p.start()
        self.addCleanup(p.stop)
        # What the last run saved: half the memory. The App of UiBase has already saved the real values, so save again.
        ms.save_hw(ms.Hw(ram_mb=8192, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=True))
        self.restarted = ui_server.App(ms)

    NOTE = "Memory 8 GB -> 16 GB"

    def test_the_start_keeps_what_changed_instead_of_saving_it_away(self):
        self.assertEqual(self.restarted.hw_note, self.NOTE)
        self.assertEqual(ms.state_get("hw_sig"), self.hw.sig(), "the new hardware is saved all the same")

    def test_the_next_barometer_refresh_carries_it_and_only_once(self):
        import barometer
        calls = []

        def fake(hw, **kw):
            calls.append(kw)
            return {"state": "done", "message": ""}
        with unittest.mock.patch.object(barometer, "refresh", fake):
            self.restarted.barometer_refresh()
            end = time.monotonic() + 10
            while self.restarted.hw_note and time.monotonic() < end:
                time.sleep(0.02)
            self.restarted.barometer_refresh()
            end = time.monotonic() + 10
            while len(calls) < 2 and time.monotonic() < end:
                time.sleep(0.02)
        self.assertEqual(calls[0].get("hw_note"), self.NOTE)
        self.assertFalse(calls[1].get("hw_note"))

    def test_a_refresh_that_got_no_answer_keeps_the_note_for_the_next_one(self):
        import barometer
        done = threading.Event()

        def fake(hw, **kw):
            done.set()
            return {"state": "offline", "message": "No answer"}
        with unittest.mock.patch.object(barometer, "refresh", fake):
            self.restarted.barometer_refresh()
            self.assertTrue(done.wait(10))
            time.sleep(0.2)
        self.assertEqual(self.restarted.hw_note, self.NOTE)

    def test_memory_read_a_few_megabytes_differently_does_not_mark_the_list_stale(self):
        import barometer_fixture
        barometer_fixture.make_view(self.tmp / "radar")
        path = self.tmp / "radar" / "barometer" / "latest.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["hw_sig"] = f"{self.hw.ram_mb - 90}-{self.hw.vram_mb}-nvidia-1-{self.hw.cores}"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertFalse(self.restarted.barometer_view()["stale_hw"])
        data["hw_sig"] = f"{self.hw.ram_mb * 2}-{self.hw.vram_mb}-nvidia-1-{self.hw.cores}"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertTrue(self.restarted.barometer_view()["stale_hw"])


class TestBarometerApi(UiBase):
    """/barometer and /api/barometer*: the page opens with no network; a refresh needs the token (barometer.py)."""

    def setUp(self):
        super().setUp()
        import barometer
        self.barometer = barometer
        p = unittest.mock.patch.dict("os.environ", {"LP_RADAR_DIR": str(self.tmp / "radar")})
        p.start()
        self.addCleanup(p.stop)

    def test_barometer_status_route(self):                                                       # R1
        def boom(*a, **k):
            raise AssertionError("the network was touched")
        with unittest.mock.patch.object(hub, "http_json", boom), unittest.mock.patch.object(hub, "http_get", boom), \
                unittest.mock.patch("hub.http_json", boom):
            d = self.get_json("/api/barometer")
        self.assertIsNone(d["snapshot"])
        self.assertEqual(d["refresh"]["state"], "idle")
        self.assertEqual(d["extra_accounts"], [])
        self.assertIn("Mistral AI", [m["name"] for m in d["makers"]])
        self.assertEqual(self.call("GET", "/api/barometer", host="evil.example:80", headers={"X-LP-Token": self.app.token})[0], 403)

    def test_barometer_refresh_needs_the_page_token(self):                                      # R2
        started = []
        with unittest.mock.patch.object(self.barometer, "refresh", lambda *a, **k: started.append(a)):
            big = {"pad": "x" * 3000}                       # read first, then refused: 403, not a connection reset (rule 8)
            self.assertEqual(self.post("/api/barometer/refresh", big, token=False)[0], 403)
            self.assertEqual(self.post("/api/barometer/refresh", {}, headers={"X-LP-Token": "wrong"})[0], 403)
            self.assertEqual(self.post("/api/barometer/makers", {"add": "acme"}, token=False)[0], 403)
            self.assertEqual(self.call("GET", "/api/barometer/refresh")[0], 404, "a refresh is a POST")
            time.sleep(0.1)
            self.assertEqual(started, [], "nothing was fetched")
            status, out = self.post("/api/barometer/refresh", {})
            self.assertEqual((status, out), (202, {"ok": True}))
            for _ in range(50):
                if started:
                    break
                time.sleep(0.05)
            self.assertEqual(started, [(self.app.hw,)], "the refresh runs for this machine")
            self.assertEqual(self.post("/api/barometer/refresh", [1])[0], 400)

    def test_a_search_needs_the_page_token_and_offers_rows_like_the_lists(self):
        """Search all of Hugging Face from the page: a POST with the token (it asks the network), for this machine; a row
        that may be downloaded gets an offer id the page sends to POST /api/install, like a row of the lists."""
        row = {"key": "prism-ml/bonsai-8b", "name": "prism-ml/Bonsai-8B", "label": "ok", "downloadable": True,
               "best": {"repo": "prism-ml/Bonsai-8B-gguf", "file": "Bonsai-8B-Q1_0.gguf",
                        "files": [["Bonsai-8B-Q1_0.gguf", 1160000000]], "size": 1160000000}}
        calls = []

        def fake(query, hw, **k):
            calls.append((query, hw))
            return {"state": "done", "query": query, "rows": [dict(row), dict(row, key="b", downloadable=False)],
                    "looked": [], "message": "", "requests": 2}
        with unittest.mock.patch.object(self.barometer, "search", fake):
            self.assertEqual(self.post("/api/barometer/search", {"q": "bonsai"}, token=False)[0], 403)
            self.assertEqual(self.post("/api/barometer/search", {"q": "bonsai"}, host="evil.example:80")[0], 403)
            self.assertEqual(self.call("GET", "/api/barometer/search")[0], 404, "a search is a POST")
            self.assertEqual(calls, [], "nothing was asked")
            status, out = self.post("/api/barometer/search", {"q": "bonsai"})
        self.assertEqual(status, 200)
        self.assertEqual(calls, [("bonsai", self.app.hw)])
        offer = out["rows"][0]["offer"]
        self.assertEqual(offer, "prism-ml/Bonsai-8B-gguf|Bonsai-8B-Q1_0.gguf")
        self.assertIn(offer, self.app.offered, "POST /api/install accepts it")
        self.assertNotIn("offer", out["rows"][1], "no offer for a row that may not be downloaded")

    def test_a_search_with_a_bad_query_is_a_400(self):
        status, out = self.post("/api/barometer/search", {"q": "a&b"})
        self.assertEqual(status, 400)
        self.assertIn("letters", out["error"])
        self.assertEqual(self.post("/api/barometer/search", {"q": 5})[0], 400)

    def test_a_second_refresh_click_while_one_runs_is_refused(self):
        with unittest.mock.patch.object(self.barometer, "status", return_value={"state": "running", "message": ""}), \
                unittest.mock.patch.object(self.barometer, "refresh") as refresh:
            status, out = self.post("/api/barometer/refresh", {})
        self.assertEqual(status, 409)
        refresh.assert_not_called()

    def test_barometer_refresh_refuses_other_hosts_and_origins(self):                          # R3
        with unittest.mock.patch.object(self.barometer, "refresh") as refresh:
            for route, body in (("/api/barometer/refresh", {}), ("/api/barometer/makers", {"add": "acme"})):
                self.assertEqual(self.post(route, body, host="evil.example:80")[0], 403, route)
                self.assertEqual(self.post(route, body, headers={"Origin": "http://evil.example"})[0], 403, route)
            time.sleep(0.1)
            refresh.assert_not_called()
        self.assertEqual(self.call("GET", "/barometer", host="evil.example:80")[0], 403)

    def test_barometer_page_is_served_with_the_strict_csp(self):                               # R4
        status, resp, raw = self.call("GET", "/barometer")
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Discover</h1>", raw)
        self.assertIn(b'aria-current="page" href="/barometer"', raw)
        csp = resp.getheader("Content-Security-Policy")
        self.assertIn("default-src 'none'", csp)
        self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")
        nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
        self.assertIn(f'<script nonce="{nonce}"'.encode(), raw, "every script carries this response's nonce")
        self.assertNotIn("unsafe-inline", re.search(r"script-src[^;]*", csp).group(0))
        self.assertNotRegex(raw.decode("utf-8"), r"(?i)https?://(?!www\.w3\.org/2000/svg)|\son\w+=")
        other = self.call("GET", "/barometer")[1].getheader("Content-Security-Policy")
        self.assertNotEqual(other, csp, "a new nonce each time")

    def test_a_downloadable_row_is_offered_to_the_existing_download_flow(self):                # P6 (server side)
        import barometer_fixture
        barometer_fixture.make_view(self.tmp / "radar")
        rows = self.get_json("/api/barometer")["snapshot"]["rows"]
        ready = [r for r in rows.values() if r["downloadable"]]
        self.assertTrue(ready, "the fixture has downloadable rows")
        for r in rows.values():
            if r["downloadable"]:
                self.assertIn(r["offer"], self.app.offered, "the id the page posts to /api/install")
                self.assertEqual(self.app.offered[r["offer"]]["repo"], r["best"]["repo"])
            else:
                self.assertNotIn("offer", r, "no download id for a row that may not be downloaded")

    def test_add_maker_validates_the_account_name(self):                                       # R5
        status, out = self.post("/api/barometer/makers", {"add": "acme-labs"})
        self.assertEqual((status, out), (200, {"ok": True, "extra_accounts": ["acme-labs"]}))
        self.assertEqual(self.get_json("/api/barometer")["extra_accounts"], ["acme-labs"])
        for bad in ("a/b", "../x", "a b", "a;rm -rf", "", 5, None, "acme-labs", "MistralAI"):
            status, out = self.post("/api/barometer/makers", {"add": bad})
            self.assertEqual(status, 400, bad)
            self.assertTrue(out["error"], "a refusal says why")
        self.assertEqual(self.post("/api/barometer/makers", {})[0], 400)
        self.assertEqual(self.get_json("/api/barometer")["extra_accounts"], ["acme-labs"], "nothing bad was saved")
        self.assertEqual(self.post("/api/barometer/makers", {"remove": "nobody"})[0], 404)
        self.assertEqual(self.post("/api/barometer/makers", {"remove": "ACME-labs"})[1]["extra_accounts"], [])


NEW_POSTS =("/api/models/delete", "/api/models/cleanup", "/api/install/cancel",
             "/api/guard/mode")
NEW_GETS = ("/api/models/plan?ids=a.gguf", "/api/guard/export")


class TestNewRouteGuards(UiBase):
    """Every new POST needs the token, the Host and the Origin checks, and reads its body before it
    refuses (rule 8: a refused request must answer 403, not reset the connection)."""

    def test_every_new_post_needs_the_token_host_and_origin(self):
        big = {"pad": "x" * 3000}                           # a real body, under MAX_BODY: read first, then refused
        for route in NEW_POSTS:
            with self.subTest(route=route):
                self.assertEqual(self.post(route, {"id": "a.gguf"}, token=False)[0], 403)
                self.assertEqual(self.post(route, big, token=False)[0], 403)
                self.assertEqual(self.post(route, {}, headers={"X-LP-Token": "wrong"})[0], 403)
                self.assertEqual(self.post(route, {}, host="evil.example:80")[0], 403)
                self.assertEqual(self.post(route, {}, headers={"Origin": "http://evil.example"})[0], 403)

    def test_a_body_that_is_not_an_object_is_a_bad_request_on_every_new_post(self):
        for route in NEW_POSTS:
            with self.subTest(route=route):
                self.assertEqual(self.post(route, [1, 2])[0], 400)

    def test_every_new_get_refuses_a_foreign_host(self):
        for route in NEW_GETS:
            with self.subTest(route=route):
                self.assertEqual(self.call("GET", route, host="evil.example:80", headers={"X-LP-Token": self.app.token})[0], 403)

    def test_new_routes_are_not_answered_for_the_wrong_method(self):
        self.assertEqual(self.post("/api/guard/export", {})[0], 404)
        self.assertEqual(self.call("GET", "/api/guard/mode")[0], 404)
        self.assertEqual(self.call("GET", "/api/models/cleanup")[0], 404)
        self.assertEqual(self.call("GET", "/api/install/cancel")[0], 404)


class TestRouteTable(UiBase):
    """A4: every route answers by the rule its table entry declares. App is mocked, so no network or disk is touched."""

    def stub_app(self):
        for name in dir(self.app):
            if not name.startswith("_") and name != "token" and callable(getattr(self.app, name)):
                p = unittest.mock.patch.object(self.app, name, return_value=(200, {}))
                p.start()
                self.addCleanup(p.stop)
        p = unittest.mock.patch.object(self.app.chat, "stop", return_value={})
        p.start()
        self.addCleanup(p.stop)

    def test_the_table_is_what_the_handler_serves(self):
        self.assertIn(("GET", "/api/state"), ui_server.ROUTES)
        self.assertIn(("POST", "/api/install"), ui_server.ROUTES)
        self.assertGreaterEqual(len(ui_server.ROUTES), 36)

    def test_every_route_in_the_table_obeys_its_token_rule(self):
        self.stub_app()
        good = {"X-LP-Token": self.app.token}
        for (method, path), route in sorted(ui_server.ROUTES.items()):
            with self.subTest(route=f"{method} {path}"):
                if method == "POST":
                    self.assertIs(route.token, True)
                    body = {"id": "x"}
                    self.assertEqual(self.call(method, path, body)[0], 403)
                    self.assertEqual(self.call(method, path, body, {"X-LP-Token": "wrong"})[0], 403)
                    self.assertNotEqual(self.call(method, path, body, good)[0], 403)
                elif route.token:
                    self.assertEqual(self.call(method, path)[0], 403)
                    self.assertEqual(self.call(method, path, headers={"X-LP-Token": "wrong"})[0], 403)
                    self.assertNotEqual(self.call(method, path, headers=good)[0], 403)
                else:
                    self.assertNotEqual(self.call(method, path)[0], 403)

    def test_only_designated_get_routes_require_a_token(self):
        """Every GET under /api/ but the two open ones. The page files are open: they hold no data."""
        gets = {p: r for (m, p), r in ui_server.ROUTES.items() if m == "GET"}
        self.assertEqual({p for p, r in gets.items() if p.startswith("/api/") and not r.token},
                         {"/api/instance", "/api/session"})
        self.assertFalse([p for p, r in gets.items() if not p.startswith("/api/") and r.token])

    def test_an_unknown_path_is_404_and_a_wrong_method_is_404(self):
        self.assertEqual(self.call("GET", "/api/nope")[0], 404)
        self.assertEqual(self.post("/api/nope", {})[0], 404)
        self.assertEqual(self.post("/api/install", {"id": 5})[0], 404)      # as before: the id must be a string
        self.assertEqual(self.post("/api/nope", {}, token=False)[0], 403)   # the token is checked before the route is known


class TestModelsBulk(UiBase):
    """GET /api/models/plan, POST /api/models/delete with {ids}, POST /api/models/cleanup. The plan, the delete and
    the cleanup share one set of busy checks, so what the plan says is blocked is what the delete refuses."""

    def setUp(self):
        super().setUp()
        self.dir = ms.models_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE / "fixtures" / "llama-shape.gguf", self.dir / "shape.gguf")
        (self.dir / "shape.gguf.source").write_text("o/Shape-GGUF", encoding="utf-8")
        (self.dir / "other.gguf").write_bytes(b"x" * 10)
        (self.dir / "junk.gguf.part").write_bytes(b"p" * 7)
        (self.dir / "half-Q4-00001-of-00003.gguf").write_bytes(b"h" * 5)

    def busy(self, name):
        """A context manager that puts the app in one of the states that block deleting."""
        d = self.dir
        return {
            "download": unittest.mock.patch.object(self.app.model_dl, "state", {"state": "downloading", "title": "X"}),
            "compare": unittest.mock.patch.object(self.app, "_comparing", return_value=True),
            "router": unittest.mock.patch.object(self.app.chat, "job",
                                                 {"state": "running", "model_path": "", "router": ["shape", "other"]}),
            "chat": unittest.mock.patch.object(self.app.chat, "job",
                                               {"state": "running", "model_path": str(d / "shape.gguf")}),
        }[name]

    # --- plan ---
    def test_plan_lists_what_would_go_and_touches_nothing(self):
        d = self.get_json("/api/models/plan?ids=shape.gguf,other.gguf,nope.gguf")
        self.assertEqual(sorted(i["id"] for i in d["items"]), ["other.gguf", "shape.gguf"])
        shape = next(i for i in d["items"] if i["id"] == "shape.gguf")
        self.assertEqual(sorted(shape["files"]), ["shape.gguf", "shape.gguf.source"])
        self.assertEqual(d["total"], sum(i["size"] for i in d["items"]))
        self.assertEqual(d["missing"], ["nope.gguf"])
        self.assertEqual(d["blocked"], {})
        self.assertTrue((self.dir / "shape.gguf").exists() and (self.dir / "other.gguf").exists())

    def test_plan_needs_ids(self):
        for path in ("/api/models/plan", "/api/models/plan?ids=", "/api/models/plan?ids=,,"):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path, headers={"X-LP-Token": self.app.token})[0], 400)

    def test_plan_never_walks_out_of_the_folder(self):
        outside = self.tmp / "keep.gguf"
        outside.write_bytes(b"x")
        d = self.get_json("/api/models/plan?ids=" + urllib.parse.quote("../keep.gguf") + "," + urllib.parse.quote(str(outside)))
        self.assertEqual((d["items"], len(d["missing"])), ([], 2))
        self.assertTrue(outside.exists())

    def test_plan_says_what_is_blocked_in_the_words_delete_uses(self):
        for name in ("download", "compare", "router", "chat"):
            with self.subTest(name), self.busy(name):
                plan = self.get_json("/api/models/plan?ids=shape.gguf,other.gguf")
                status, body = self.post("/api/models/delete", {"id": "shape.gguf"})
                self.assertEqual(status, 409, body)
                self.assertEqual(plan["blocked"]["shape.gguf"], body["error"])
                if name == "chat":
                    self.assertNotIn("other.gguf", plan["blocked"], "only the file the chat loaded is in use")
                    self.assertEqual(self.post("/api/models/delete", {"id": "other.gguf"})[0], 200)
                else:
                    self.assertEqual(plan["blocked"]["other.gguf"], body["error"])
                    self.assertTrue((self.dir / "other.gguf").exists())
                (self.dir / "other.gguf").write_bytes(b"x" * 10)

    def test_plan_counts_a_terminal_download_and_image_support_download_as_blocking(self):
        ms.state_update({"dl_active": "1"})
        self.assertIn("A download is running", self.get_json("/api/models/plan?ids=other.gguf")["blocked"]["other.gguf"])
        ms.state_update({"dl_active": "0"})
        self.app.vision_job = {"state": "downloading"}
        self.assertIn("other.gguf", self.get_json("/api/models/plan?ids=other.gguf")["blocked"])
        self.app.vision_job = {"state": "idle"}
        self.assertEqual(self.get_json("/api/models/plan?ids=other.gguf")["blocked"], {})

    # --- delete {ids} ---
    def test_delete_several_answers_with_the_new_list_removed_freed_and_errors(self):
        want = sum(local_models.file_size(self.dir / n) for n in ("shape.gguf", "shape.gguf.source", "other.gguf"))
        status, body = self.post("/api/models/delete", {"ids": ["shape.gguf", "other.gguf"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body["removed"]), ["other.gguf", "shape.gguf", "shape.gguf.source"])
        self.assertEqual((body["freed"], body["errors"]), (want, {}))
        self.assertEqual(sorted(m["id"] for m in body["models"]), ["half-Q4-00001-of-00003.gguf", "junk.gguf.part"])
        self.assertIn("free", body)
        self.assertFalse((self.dir / "shape.gguf").exists())

    def test_delete_several_keeps_what_is_blocked_and_deletes_the_rest(self):
        with self.busy("chat"):
            status, body = self.post("/api/models/delete", {"ids": ["shape.gguf", "other.gguf"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["removed"], ["other.gguf"])
        self.assertIn("Stop the chat", body["errors"]["shape.gguf"])
        self.assertTrue((self.dir / "shape.gguf").exists())

    def test_delete_several_is_a_conflict_only_when_nothing_could_go(self):
        for name in ("download", "compare", "router"):
            with self.subTest(name), self.busy(name):
                status, body = self.post("/api/models/delete", {"ids": ["shape.gguf", "other.gguf"]})
                self.assertEqual(status, 409, body)
                self.assertEqual(sorted(body["errors"]), ["other.gguf", "shape.gguf"])
                self.assertEqual(body["error"], body["errors"]["shape.gguf"])
                self.assertEqual(body["removed"], [])
                status, body = self.post("/api/models/delete", {"ids": ["gone.gguf", "shape.gguf"]})
                self.assertEqual(status, 409, "something here is blocked: not the 'not here' answer")
                self.assertEqual(body["error"], body["errors"]["shape.gguf"], "the busy reason comes first")
        self.assertTrue((self.dir / "shape.gguf").exists() and (self.dir / "other.gguf").exists())

    def test_delete_several_reports_unknown_ids_and_never_deletes_outside(self):
        outside = self.tmp / "keep.gguf"
        outside.write_bytes(b"x")
        status, body = self.post("/api/models/delete", {"ids": ["other.gguf", "../keep.gguf", "missing.gguf"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["removed"], ["other.gguf"])
        self.assertEqual(body["errors"], {"../keep.gguf": local_models.NOT_HERE, "missing.gguf": local_models.NOT_HERE})
        self.assertTrue(outside.exists())
        status, body = self.post("/api/models/delete", {"ids": ["missing.gguf"]})
        self.assertEqual(status, 404, "nothing here at all is the same answer as for one unknown id")

    def test_delete_several_refuses_bad_bodies(self):
        for bad in ([], "other.gguf", {"a": 1}, None, 5, [5], ["other.gguf", None], [["other.gguf"]], ["a"] * 201):
            with self.subTest(ids=bad):
                self.assertEqual(self.post("/api/models/delete", {"ids": bad})[0], 400)
        self.assertEqual(self.post("/api/models/delete", {})[0], 404, "no id at all: the same answer as before")
        self.assertTrue((self.dir / "other.gguf").exists())

    def test_delete_one_keeps_its_answer_and_reports_what_it_freed(self):
        status, body = self.post("/api/models/delete", {"id": "other.gguf"})
        self.assertEqual((status, body["removed"], body["error"], body["freed"]), (200, ["other.gguf"], "", 10))

    # --- cleanup ---
    def test_cleanup_removes_the_unfinished_things_and_nothing_else(self):
        status, body = self.post("/api/models/cleanup", {})
        self.assertEqual(status, 200, body)
        self.assertIn("junk.gguf.part", body["removed"])
        self.assertIn("half-Q4-00001-of-00003.gguf", body["removed"])
        self.assertEqual(body["freed"], 12)
        self.assertEqual(body["errors"], {})
        self.assertEqual(sorted(m["id"] for m in body["models"]), ["other.gguf", "shape.gguf"])
        self.assertTrue((self.dir / "shape.gguf").exists() and (self.dir / "other.gguf").exists())
        status, body = self.post("/api/models/cleanup", {})
        self.assertEqual((status, body["removed"], body["freed"]), (200, [], 0), "a second time is a clean no-op")

    def test_cleanup_is_refused_while_a_download_a_comparison_or_all_my_models_run(self):
        for name in ("download", "compare", "router"):
            with self.subTest(name), self.busy(name):
                status, body = self.post("/api/models/cleanup", {})
                self.assertEqual(status, 409, body)
                self.assertTrue(body["error"])
                self.assertTrue((self.dir / "junk.gguf.part").exists(), "it is the file a download is writing")
        ms.state_update({"dl_active": "1"})                         # a download started in a terminal
        self.assertEqual(self.post("/api/models/cleanup", {})[0], 409)
        ms.state_update({"dl_active": "0"})
        self.app.vision_job = {"state": "downloading"}
        self.assertEqual(self.post("/api/models/cleanup", {})[0], 409)
        self.assertTrue((self.dir / "junk.gguf.part").exists())

    def test_cleanup_may_run_beside_a_single_model_chat(self):
        with self.busy("chat"):
            status, body = self.post("/api/models/cleanup", {})
        self.assertEqual(status, 200, body)
        self.assertFalse((self.dir / "junk.gguf.part").exists())
        self.assertTrue((self.dir / "shape.gguf").exists())


class TestInstallCancel(UiBase):
    """POST /api/install/cancel: stops the running download, keeps the .part file so it resumes."""

    def wait_for(self, *states):
        for _ in range(200):
            j = self.app.snapshot()
            if j["state"] in states:
                return j
            time.sleep(0.05)
        self.fail(f"job stuck: {self.app.snapshot()}")

    def slow_download(self, started):
        """A downloader that writes a .part file and reports progress until it is cancelled (the real one does too)."""
        def slow(repo, f, size, expected, on_progress=None, revision="", *, prefix=0):
            path, _ = downloads.local_path(repo, f, size, prefix=prefix or None)
            part = path.with_name(path.name + ".part")
            part.parent.mkdir(parents=True, exist_ok=True)
            downloads.claim_file(path, repo)
            with open(part, "wb") as out:
                for i in range(1, 400):
                    out.write(b"x" * 1024)
                    out.flush()
                    on_progress(i * 1024)
                    started.set()
                    time.sleep(0.02)
            return self.fake_download(repo, f, size)
        return slow

    def test_cancel_with_nothing_downloading_is_a_harmless_no(self):
        self.assertEqual(self.post("/api/install/cancel", {}), (200, {"ok": False}))
        self.assertEqual(self.app.snapshot()["state"], "idle")
        ms.state_update({"dl_active": "1", "dl_repo": "o/T-GGUF", "dl_file": "t.gguf", "dl_total": 9})
        self.assertEqual(self.post("/api/install/cancel", {}), (200, {"ok": False}), "a terminal's download is not ours")
        self.assertEqual(ms.state_get("dl_active"), "1")

    def test_cancel_stops_the_download_keeps_the_part_file_and_says_cancelled_not_error(self):
        started = threading.Event()
        unittest.mock.patch.object(downloads, "download_part", self.slow_download(started)).start()
        self.addCleanup(unittest.mock.patch.stopall)
        top = self.get_json("/api/recommend?use=chat")["models"][0]
        self.assertEqual(self.post("/api/install", {"id": top["id"]})[0], 202)
        self.assertTrue(started.wait(10))
        self.assertEqual(self.post("/api/install/cancel", {}), (200, {"ok": True}))
        j = self.wait_for("cancelled", "error", "done")
        self.assertEqual(j["state"], "cancelled", j)
        self.assertNotIn("error", j)
        self.assertEqual(ms.state_get("dl_active"), "0")
        self.assertEqual(self.get_json("/api/progress")["state"], "cancelled")
        parts = list(ms.models_dir().glob("*.part"))
        self.assertEqual(len(parts), 1, "the .part file is kept so the download resumes")
        self.assertGreater(parts[0].stat().st_size, 0)
        self.assertEqual(self.post("/api/install/cancel", {}), (200, {"ok": False}), "nothing is downloading any more")

    def test_a_cancelled_download_can_be_started_again(self):
        started = threading.Event()
        patch = unittest.mock.patch.object(downloads, "download_part", self.slow_download(started))
        patch.start()
        self.addCleanup(unittest.mock.patch.stopall)
        top = self.get_json("/api/recommend?use=chat")["models"][0]
        self.post("/api/install", {"id": top["id"]})
        self.assertTrue(started.wait(10))
        self.post("/api/install/cancel", {})
        self.wait_for("cancelled")
        patch.stop()
        unittest.mock.patch.object(downloads, "download_part", self.fake_part).start()
        self.assertEqual(self.post("/api/install", {"id": top["id"]})[0], 202)
        self.assertEqual(self.wait_for("done", "error")["state"], "done", "a stale cancel must not stop the next download")

    def test_the_real_download_lets_the_stop_through_and_closes_its_file(self):
        """downloads.download_part only catches network errors, so the stop passes straight through fetch_file's `with`
        blocks: the file handle is closed (a leaked handle would stop us deleting the .part on Windows) and the
        partial file stays."""
        proceed = threading.Event()
        size = 3 << 20

        class Resp:
            status = 200

            def __init__(self):
                self.reads = 0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                self.reads += 1
                if self.reads == 2:
                    proceed.wait(10)
                return b"x" * (1 << 20) if self.reads <= 3 else b""

        answer = {"siblings": [{"rfilename": "c.gguf", "size": size, "lfs": {"sha256": "0" * 64, "size": size}}]}
        for module, target, value in ((downloads, "download_part", REAL_PART), (hub, "published_hashes", REAL_PUBLISHED),
                                      (hub, "urlopen", lambda req, timeout: Resp()),
                                      (hub, "http_get", lambda url, timeout=25: json.dumps(answer))):     # a published hash is required
            unittest.mock.patch.object(module, target, value).start()
        self.addCleanup(unittest.mock.patch.stopall)
        card = self.app.card({"repo": "o/Cancel-GGUF", "name": "Cancel-Q4", "size": size, "tps": 20, "mode": "gpu",
                              "files": [("c.gguf", size)]})
        self.assertEqual(self.post("/api/install", {"id": card["id"]})[0], 202)
        for _ in range(200):                                  # first megabyte written, second read is waiting
            if self.app.snapshot().get("done"):
                break
            time.sleep(0.02)
        self.assertEqual(self.post("/api/install/cancel", {}), (200, {"ok": True}))
        proceed.set()
        j = self.wait_for("cancelled", "error", "done")
        self.assertEqual(j["state"], "cancelled", j)
        self.assertNotIn("error", j, "a stop is not a network failure")
        part = ms.models_dir() / "c.gguf.part"
        self.assertTrue(part.exists())
        self.assertGreaterEqual(part.stat().st_size, 1 << 20)
        self.assertFalse((ms.models_dir() / "c.gguf").exists())
        part.unlink()                                          # fails on Windows if the handle was leaked


class TestGuardTracesSwitch(UiBase):
    """POST /api/guard/traces: the Guard page's On/Off switch for the export to MLflow. Kept like the mode (state key
    guard_traces), on when nothing is saved, and LP_TRACE_URL=off or a refused address wins over it."""

    def setUp(self):
        super().setUp()
        self.ml = tgt.QuickServer(("127.0.0.1", 0), tgt.FakeMlflow)
        self.ml.cfg, self.ml.seen, self.ml.experiment, self.ml.cut = {}, [], "", False
        threading.Thread(target=self.ml.serve_forever, daemon=True).start()
        self.addCleanup(self.ml.server_close)
        self.addCleanup(self.ml.shutdown)
        self.url = f"http://127.0.0.1:{self.ml.server_address[1]}"
        env = unittest.mock.patch.dict(os.environ, {"LP_TRACE_URL": self.url})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.app.guard.stop_traces)

    def traces(self):
        return [s for s in self.ml.seen if s[1] == "/v1/traces"]

    def exchange(self):
        self.app.guard.review("/v1/chat/completions", tgt.REQUEST, json.dumps(tgt.CHAT).encode(), False, status=200,
                              started=time.monotonic() - 0.1)

    def wait(self, cond, limit=10.0):
        end = time.monotonic() + limit
        while not cond() and time.monotonic() < end:
            time.sleep(0.02)
        return cond()

    def test_it_is_on_by_default_and_the_status_says_where_traces_go(self):
        t = self.get_json("/api/guard")["traces"]
        self.assertEqual(t, {"on": True, "url": self.url, "why_off": "", "content": False})
        with unittest.mock.patch.dict(os.environ, {"LP_TRACE_CONTENT": "1"}):
            self.assertTrue(self.get_json("/api/guard")["traces"]["content"])

    def test_off_then_on_is_saved_and_survives_a_restart(self):
        status, body = self.post("/api/guard/traces", {"on": False})
        self.assertEqual(status, 200, body)
        self.assertFalse(body["traces"]["on"])
        self.assertEqual(body["traces"]["why_off"], "", "a choice made on the page needs no reason from the environment")
        self.assertEqual(ms.state_get("guard_traces"), "off")
        self.assertFalse(self.get_json("/api/guard")["traces"]["on"])
        app2 = ui_server.App(ms)                              # a restart reads the same store
        self.addCleanup(app2.guard.stop_traces)
        self.assertFalse(app2.guard_status()["traces"]["on"])
        self.assertIsNone(app2.guard.exporter, "no exporter starts when the saved choice is off")
        self.assertIn("off", app2.trace_text)
        status, body = self.post("/api/guard/traces", {"on": True})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["traces"]["on"])
        self.assertEqual(ms.state_get("guard_traces"), "on")
        app3 = ui_server.App(ms)
        self.addCleanup(app3.guard.stop_traces)
        self.assertTrue(app3.guard_status()["traces"]["on"])
        self.assertIsNotNone(app3.guard.exporter)

    def test_the_token_is_required(self):
        status, body = self.post("/api/guard/traces", {"on": False}, token=False)
        self.assertEqual(status, 403, body)
        self.assertEqual(ms.state_get("guard_traces"), "")

    def test_a_bad_body_is_refused_in_words_and_nothing_changes(self):
        for bad in ({}, {"on": "yes"}, {"on": 1}, {"on": None}, {"on": "off"}, {"on": [True]}, {"off": True}):
            with self.subTest(body=bad):
                status, body = self.post("/api/guard/traces", bad)
                self.assertEqual(status, 400, body)
                self.assertIn("true or false", body["error"])
        self.assertEqual(ms.state_get("guard_traces"), "")
        self.assertTrue(self.get_json("/api/guard")["traces"]["on"])

    def test_with_traces_turned_off_by_the_environment_the_status_says_why_and_on_is_refused(self):
        with unittest.mock.patch.dict(os.environ, {"LP_TRACE_URL": "off"}):
            t = self.get_json("/api/guard")["traces"]
            self.assertFalse(t["on"])
            self.assertIsNone(t["url"])
            self.assertIn("LP_TRACE_URL", t["why_off"])
            status, body = self.post("/api/guard/traces", {"on": True})
            self.assertEqual(status, 409, body)
            self.assertIn("LP_TRACE_URL", body["error"])
            self.assertEqual(ms.state_get("guard_traces"), "", "a refused request saves nothing")
        with unittest.mock.patch.dict(os.environ, {"LP_TRACE_URL": "http://10.0.0.2:5055"}):
            t = self.get_json("/api/guard")["traces"]
            self.assertFalse(t["on"])
            self.assertIn("this computer", t["why_off"])
            self.assertEqual(self.post("/api/guard/traces", {"on": True})[0], 409)

    def test_off_stops_the_export_and_on_starts_it_again(self):
        self.assertEqual(self.post("/api/guard/traces", {"on": True})[0], 200)
        self.exchange()
        self.assertTrue(self.wait(lambda: len(self.traces()) == 1), self.ml.seen)
        self.assertEqual(self.post("/api/guard/traces", {"on": False})[0], 200)
        self.assertIsNone(self.app.guard.exporter)
        self.exchange()
        time.sleep(0.5)
        self.assertEqual(len(self.traces()), 1, "nothing is sent after Off")
        self.assertEqual(self.post("/api/guard/traces", {"on": True})[0], 200)
        self.exchange()
        self.assertTrue(self.wait(lambda: len(self.traces()) == 2), self.ml.seen)

    def test_a_saved_off_with_the_environment_off_too_still_shows_the_environments_reason(self):
        self.post("/api/guard/traces", {"on": False})
        with unittest.mock.patch.dict(os.environ, {"LP_TRACE_URL": "off"}):
            self.assertIn("LP_TRACE_URL", self.get_json("/api/guard")["traces"]["why_off"])


class TestGuardModeAndExport(UiBase):
    """POST /api/guard/mode (saved, so it survives a restart), GET /api/guard/export, and who made each call."""

    def test_the_mode_is_switched_saved_and_shown(self):
        self.assertEqual(self.get_json("/api/guard")["guard"]["mode"], "log")
        status, body = self.post("/api/guard/mode", {"mode": "block"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["guard"]["mode"], "block")
        self.assertIn("proxy", body, "the answer is the guard status")
        self.assertEqual(ms.state_get("guard_mode"), "block")
        self.assertEqual(self.app.guard.mode, "block")
        self.assertEqual(self.get_json("/api/guard")["guard"]["mode"], "block")
        self.assertEqual(self.post("/api/guard/mode", {"mode": "log"})[1]["guard"]["mode"], "log")
        self.assertEqual(ms.state_get("guard_mode"), "log")

    def test_a_bad_mode_is_refused_and_nothing_changes(self):
        self.post("/api/guard/mode", {"mode": "block"})
        for bad in ("off", "BLOCK", "", None, 5, ["block"], {"a": 1}):
            with self.subTest(mode=bad):
                self.assertEqual(self.post("/api/guard/mode", {"mode": bad})[0], 400)
        self.assertEqual(self.post("/api/guard/mode", {})[0], 400)
        self.assertEqual((self.app.guard.mode, ms.state_get("guard_mode")), ("block", "block"))

    def test_the_saved_mode_wins_over_the_environment_after_a_restart(self):
        self.post("/api/guard/mode", {"mode": "block"})
        with unittest.mock.patch.dict("os.environ", {"LP_GUARD_MODE": "log"}):
            self.assertEqual(ui_server.App(ms).guard.mode, "block")
        self.post("/api/guard/mode", {"mode": "log"})
        with unittest.mock.patch.dict("os.environ", {"LP_GUARD_MODE": "block"}):
            self.assertEqual(ui_server.App(ms).guard.mode, "log")

    def test_with_nothing_saved_the_environment_decides_and_junk_is_ignored(self):
        with unittest.mock.patch.dict("os.environ", {"LP_GUARD_MODE": "block"}):
            self.assertEqual(ui_server.App(ms).guard.mode, "block")
            ms.state_set("guard_mode", "whatever")
            self.assertEqual(ui_server.App(ms).guard.mode, "block")
        with unittest.mock.patch.dict("os.environ", {"LP_GUARD_MODE": "nonsense"}):
            self.assertEqual(ui_server.App(ms).guard.mode, "log")

    def test_the_log_is_downloaded_with_the_token_like_the_events_it_holds(self):
        self.app.guard.record("info", "test", "a line for the export")
        status, resp, raw = self.call("GET", "/api/guard/export", headers={"X-LP-Token": self.app.token})
        self.assertEqual(status, 200)
        self.assertEqual(resp.getheader("Content-Type"), "text/plain; charset=utf-8")
        self.assertIn("attachment", resp.getheader("Content-Disposition"))
        self.assertIn(".txt", resp.getheader("Content-Disposition"))
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
        self.assertIn("default-src 'none'", resp.getheader("Content-Security-Policy"))
        self.assertEqual(raw.decode("utf-8"), self.app.guard.export_text())
        self.assertIn("a line for the export", raw.decode("utf-8"))
        self.assertEqual(self.call("GET", "/api/guard", headers={"X-LP-Token": self.app.token})[0], 200, "GET /api/guard shows the same events")

    def test_the_export_says_when_there_is_no_log_yet(self):
        self.app.guard.log_file = self.tmp / "no-such" / "guard.log"
        status, _, raw = self.call("GET", "/api/guard/export", headers={"X-LP-Token": self.app.token})
        self.assertEqual(status, 200)
        self.assertIn("no guard log yet", raw.decode("utf-8"))

    def test_every_activity_entry_names_its_client(self):
        # "open-webui" became a known client (named by the key the launchpad gave it); "Open WebUI" and
        # "made-up" are still not names the guard uses, so they are kept as "other".
        for client in ("opencode", "other", "made-up", "open-webui", "Open WebUI"):
            self.app.guard.review("/v1/chat/completions", b'{"model": "m"}', b'{"choices": []}', False, client=client)
        seen = [a["client"] for a in self.get_json("/api/guard")["guard"]["activity"]]
        self.assertEqual(seen, ["opencode", "other", "other", "open-webui", "other"])


class TestServerBind(unittest.TestCase):
    def test_the_page_server_binds_without_a_host_name_lookup(self):
        """HTTPServer.server_bind calls socket.getfqdn(), which can take seconds on macOS (seen on the macOS CI
        runner), and serve() may try 20 ports. The page server only needs to bind."""
        import socket
        with unittest.mock.patch.object(socket, "getfqdn", side_effect=AssertionError("getfqdn called")):
            s = ui_server.Server(("127.0.0.1", 0), ui_server.BaseHTTPRequestHandler)
        self.addCleanup(s.server_close)
        self.assertEqual(s.server_address[0], "127.0.0.1")


class TestServe(unittest.TestCase):
    """serve() takes the first free port from `port` upward.

    Rule 2: the ports are simulated. A real OS-assigned port P with one of P+1..P+19 assumed free fails by machine,
    not by code: on Windows that whole range can be unavailable (Windows reserves blocks of ports around 49xxx, and
    other test servers use ephemeral ports)."""

    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(unittest.mock.patch.object(Path, "home", return_value=Path(home)))

    def test_concurrent_launch_reopens_only_the_verified_page(self):
        # Simulate a busy requested port without assuming any adjacent ports are available.
        class Page(ui_server.Server):
            def __init__(self, address, handler):
                if address[1] == 8765:
                    raise OSError("busy")
                super().__init__((address[0], 0), handler)

        with unittest.mock.patch.object(ui_server, "App", return_value=unittest.mock.Mock(trace_text="")) as app, \
                unittest.mock.patch.object(ui_server, "Server", Page), \
                unittest.mock.patch.object(ui_server.webbrowser, "open") as browser:
            def running(server):
                worker = threading.Thread(target=ThreadingHTTPServer.serve_forever, args=(server,))
                worker.start()
                try:
                    actual = server.server_port
                    self.assertEqual(ui_server.chat_server.http_get(actual, "/api/instance", auth=False)[0], 400)
                    with unittest.mock.patch.object(ui_server, "App", side_effect=AssertionError("duplicate App")):
                        self.assertEqual(ui_server.serve(None, 8765, False), 0)
                        browser.assert_not_called()
                        self.assertEqual(ui_server.serve(None, 8765, True, "#radar"), 0)
                        browser.assert_called_once()
                        url = urllib.parse.urlparse(browser.call_args[0][0])
                        self.assertEqual(url.scheme, "file")
                        text = Path(urllib.request.url2pathname(url.path)).read_text(encoding="utf-8")
                        self.assertRegex(text, rf'url=http://127\.0\.0\.1:{actual}/\?code=[^"#]+#radar"')
                finally:
                    server.shutdown()
                    worker.join()

            with unittest.mock.patch.object(Page, "serve_forever", running):
                self.assertEqual(ui_server.serve(None, 8765, False), 0)
            app.assert_called_once()
            self.assertFalse(ui_server._instance_path(8765).exists())

    def test_stale_record_cannot_redirect_a_new_start(self):
        record = ui_server._instance_path(8765)
        record.write_text("8766 " + "a" * 64)
        with unittest.mock.patch.object(ui_server.chat_server, "http_get") as probe:
            self.assertEqual(self.run_serve(set())[:3], (0, [8765], [8765]))
            probe.assert_not_called()

    def test_wrong_instance_proof_never_opens_a_browser_or_starts_a_second_page(self):
        record = ui_server._instance_path(8765)
        record.write_text("8766 " + "a" * 64)
        with state._file_lock(record, transfer=True) as owner, \
                unittest.mock.patch.object(ui_server.chat_server, "http_get", return_value=(200, {}, b'"wrong"')), \
                unittest.mock.patch.object(ui_server, "time") as clock, \
                unittest.mock.patch.object(ui_server, "App") as app, \
                unittest.mock.patch.object(ui_server.webbrowser, "open") as browser:
            self.assertTrue(owner)
            clock.monotonic.side_effect = [0, 1, 16]
            self.assertEqual(ui_server.serve(None), 1)
            browser.assert_not_called()
            app.assert_not_called()

    def test_lock_open_error_is_reported(self):
        record = ui_server._instance_path(8765)
        record.with_name(record.name + ".download.lock").mkdir()
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            self.assertEqual(ui_server.serve(None), 1)
        self.assertIn("Check your home folder permissions", out.getvalue())

    def test_zero_requests_a_fresh_port(self):
        with unittest.mock.patch.object(ui_server, "_instance_path", side_effect=AssertionError("unexpected lock")):
            self.assertEqual(self.run_serve(set(), 0)[:3], (0, [0], [0]))

    def run_serve(self, busy, port=8765):
        tried, started = [], []

        class FakeServer:
            def __init__(self, addr, handler):
                tried.append(addr[1])
                if addr[1] in busy:
                    raise OSError(98, "Address already in use")
                self.server_address = addr

            def serve_forever(self):
                started.append(self.server_address[1])
                raise KeyboardInterrupt

            def server_close(self):
                pass

        out = io.StringIO()
        with unittest.mock.patch.object(ui_server, "App", lambda ms_: unittest.mock.Mock(trace_text="")), \
                unittest.mock.patch.object(ui_server, "make_handler", lambda app: None), \
                unittest.mock.patch.object(ui_server, "Server", FakeServer), \
                unittest.mock.patch("sys.stdout", out):
            rc = ui_server.serve(None, port, open_browser=False)
        return rc, tried, started, out.getvalue()

    def test_busy_port_falls_forward(self):
        rc, tried, started, _ = self.run_serve(busy={8765, 8766})
        self.assertEqual(rc, 0)
        self.assertEqual(tried, [8765, 8766, 8767])
        self.assertEqual(started, [8767])

    def banner_with(self, env_mode, saved):
        """The text serve() prints with LP_GUARD_MODE=env_mode ("" = unset) and `saved` on the Guard page ("" = none)."""
        env = dict(os.environ)
        env.pop("LP_GUARD_MODE", None)
        if env_mode:
            env["LP_GUARD_MODE"] = env_mode
        with unittest.mock.patch.dict(os.environ, env, clear=True), \
                unittest.mock.patch.object(ui_server.state, "get", lambda key: saved if key == "guard_mode" else ""):
            return self.run_serve(busy=set())[3]

    def test_the_banner_says_which_guard_mode_is_in_effect_and_where_it_came_from(self):
        text = self.banner_with("block", "log")
        self.assertIn("Guard mode: log (saved on the Guard page; LP_GUARD_MODE=block is not used)", text)
        self.assertIn("Guard mode: block (LP_GUARD_MODE=block)", self.banner_with("block", ""))
        self.assertIn("Guard mode: log (default", self.banner_with("", ""))
        line = next(x for x in self.banner_with("blok", "").splitlines() if "Guard mode:" in x)
        self.assertIn("Guard mode: log", line)
        self.assertIn("blok", line)

    def test_a_stop_signal_stops_the_model_as_ctrl_c_does(self):
        """Measured 2026-12-19: `kill` (SIGTERM) or a closed terminal (SIGHUP) ended the page but left its
        llama-server running, holding port 8080 and the model's memory, and left its key folder in the temp folder.
        The restarted page could not stop it. `serve` already stops on these signals (guard_run.stop_on_signals)."""
        import signal
        name = "SIGTERM"
        before = signal.getsignal(getattr(signal, name))
        app = unittest.mock.Mock(trace_text="")

        class SignalledServer:
            def __init__(self, addr, handler):
                self.server_address = addr

            def serve_forever(self):
                signal.raise_signal(getattr(signal, name))
                raise AssertionError("the signal did not stop the page")

            def server_close(self):
                pass

        with unittest.mock.patch.object(ui_server, "App", lambda ms_: app), \
                unittest.mock.patch.object(ui_server, "make_handler", lambda app_: None), \
                unittest.mock.patch.object(ui_server, "Server", SignalledServer), \
                unittest.mock.patch("sys.stdout", io.StringIO()):
            rc = ui_server.serve(None, 8765, open_browser=False)
        self.assertEqual(rc, 0)
        app.close.assert_called_once_with()
        self.assertEqual(signal.getsignal(getattr(signal, name)), before, "the caller's handler is put back")

    def test_a_signal_set_to_be_ignored_stays_ignored(self):
        """Review 2026-12-19: under `nohup` SIGHUP is ignored, so closing the terminal must not stop the page."""
        import signal
        if not hasattr(signal, "SIGHUP"):
            self.skipTest("this OS has no SIGHUP")
        old = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGHUP, old)
        restore = ui_server.stop_on_signals()
        try:
            self.assertIs(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        finally:
            for sig, handler in restore:
                signal.signal(sig, handler)

    def test_no_free_port_in_range_is_a_clear_error(self):
        rc, tried, started, text = self.run_serve(busy=set(range(8765, 8785)))
        self.assertEqual(rc, 1)
        self.assertEqual(tried, list(range(8765, 8785)))
        self.assertEqual(started, [])
        self.assertIn("Could not open a port between 8765 and 8784", text)


class TestConflictMatrix(UiBase):
    """Which action is refused while which other job is busy, and with which message. It enumerates EVERY combination
    of busy jobs against every action and compares the answer with the rules as they were written by hand in
    chat_start, router_start, compare_start, llama_install, vision_get, start_install and _delete_busy (the first
    conflicting job in each list wins). It pins the behaviour, so one conflict table can replace those checks."""

    # action -> [(busy job, the 409 message)] in the order the checks run. "chat" is any busy chat, "serving_all" a chat
    # that serves all models (router mode), "install" the llama.cpp installer, "download" a model download (also
    # while testing its speed), "terminal" a download started in a terminal (state file dl_active).
    RULES = {
        "chat": [("install", "llama.cpp is being installed. Start the chat when the install has finished."),
                 ("compare", "A model comparison is running (My models). Start the chat when it has finished."),
                 ("blind", "A blind test is running (Labs). Start the chat when it has finished.")],
        "router": [("install", "llama.cpp is being installed. Start when the install has finished."),
                   ("compare", "A model comparison is running (My models). Start when it has finished."),
                   ("blind", "A blind test is running (Labs). Start when it has finished."),
                   ("chat", "A chat server is already running. Stop it first.")],
        "compare": [("chat", "Stop the chat first: a comparison loads each model in turn and needs the memory."),
                    ("serve", "A model is running in a terminal (serve). Stop it there (Ctrl+C) first: a comparison "
                              "loads each model in turn and needs the memory."),
                    ("install", "llama.cpp is being installed. Compare when the install has finished."),
                    ("compare", "A comparison is already running."),
                    ("blind", "A blind test is running (Labs). Compare when it has finished."),
                    ("download", "A model download is running, and its speed test needs the memory. Compare when it has "
                                 "finished."),
                    ("terminal", "A model download is running in a terminal, and its speed test needs the memory. "
                                 "Compare when it has finished."),
                    ("ocr", "Stop the OCR engine first (Labs, OCR): it holds a model in memory."),
                    ("speech", "Stop the speech engine first (Labs, Speech lab): it holds a model in memory.")],
        "blind": [("chat", "Stop the chat first: a blind test loads each model in turn and needs the memory."),
                  ("serve", "A model is running in a terminal (serve). Stop it there (Ctrl+C) first: a blind test "
                            "loads each model in turn and needs the memory."),
                  ("install", "llama.cpp is being installed. Start the blind test when the install has finished."),
                  ("compare", "A model comparison is running (My models). Start the blind test when it has finished."),
                  ("blind", "A blind test is already running, or is still stopping."),
                  ("download", "A model download is running, and its speed test needs the memory. Start the blind test "
                               "when it has finished."),
                  ("terminal", "A model download is running in a terminal, and its speed test needs the memory. Start "
                               "the blind test when it has finished."),
                  ("ocr", "Stop the OCR engine first (Labs, OCR): it holds a model in memory."),
                  ("speech", "Stop the speech engine first (Labs, Speech lab): it holds a model in memory.")],
        "engine": [("compare", "A model comparison is running (My models) and needs the memory. Start when it has "
                               "finished."),
                   ("blind", "A blind test is running (Labs) and needs the memory. Start when it has finished.")],
        "llama_install": [("chat", "Stop the chat first, and wait until it has stopped: llama-server cannot be "
                                   "replaced while it is running."),
                          ("compare", "A model comparison is running llama-server. Install when it has finished."),
                          ("blind", "A blind test is running llama-server. Install when it has finished.")],
        "vision": [("vision", "Image support is already downloading."),
                   ("download", "A model download is running. Add image support when it has finished.")],
        "download": [("download", "Another download is running."), ("vision", "Another download is running."),
                     ("compare", "A model comparison is running (My models). Download when it has finished: a download "
                                 "ends with a speed test, which needs the memory."),
                     ("blind", "A blind test is running (Labs). Download when it has finished: a download ends with a "
                               "speed test, which needs the memory.")],
        "delete": [("download", "A download is running. Delete models when it has finished."),
                   ("vision", "A download is running. Delete models when it has finished."),
                   ("terminal", "A download is running. Delete models when it has finished."),
                   ("compare", "A model comparison is running. Delete models when it has finished."),
                   ("blind", "A blind test is running (Labs). Delete models when it has finished."),
                   ("serving_all", "llama-server is serving all your models. Stop it first, then delete.")],
    }

    def setUp(self):
        super().setUp()
        import test_chat_server as tcs
        d = self.dir = ms.models_dir()
        d.mkdir(parents=True, exist_ok=True)
        for n in ("a.gguf", "b.gguf"):
            (d / n).write_bytes(gguf_with_arch("llama"))  # real headers: the router leaves out files it cannot load
        self.app.chat.find_server = lambda: list(tcs.SERVER)
        self.app.chat.help_flags = lambda patient=False: {"--models-preset", "--models-max", "--ctx-size"}
        self.app.chat.start = lambda *a, **kw: (202, {"state": "starting"})
        self.app.installer.start = lambda variant="auto": (202, {"state": "checking"})
        self.app._projector_offer = lambda repo: (("mmproj-x.gguf", 7), "")
        self.app._offer_hub_model({"repo": "o/m", "file": "m.gguf", "files": [("m.gguf", 5)], "size": 5, "name": "m",
                                   "title": "M"})
        self.mid = "o/m|m.gguf"
        self.app._chat_model = lambda mid: ((self.dir / "m.gguf", "M", ["m.gguf"]), None) if mid == self.mid else (
            None, (404, {"error": "Unknown model. Reload the page."}))
        p = unittest.mock.patch.object(downloads, "run", lambda *a, **kw: downloads.Result([], "cancelled", ""))
        p.start()
        self.addCleanup(p.stop)

    def busy(self, kinds):
        """Make these jobs busy: a context manager, so each case starts from a quiet page."""
        import contextlib
        es = contextlib.ExitStack()
        chat = {"state": "running", "router": ["a", "b"]} if "serving_all" in kinds else \
            {"state": "running"} if "chat" in kinds else {"state": "idle"}
        es.enter_context(unittest.mock.patch.object(self.app.chat, "status", lambda: dict(chat)))
        es.enter_context(unittest.mock.patch.object(
            self.app.installer, "status", lambda: {"state": "installing" if "install" in kinds else "idle"}))
        self.app.compare = (type("C", (), {"busy": lambda s: True, "stop": lambda s: {}})()
                            if "compare" in kinds else None)
        for name, engines in (("ocr", (self.app.ocr,)), ("speech", (self.app.whisper, self.app.transcribe))):
            for engine in engines:
                es.enter_context(unittest.mock.patch.object(
                    engine, "status", lambda on=name in kinds: {"state": "running" if on else "idle"}))
        self.app.blind = (type("B", (), {"running": lambda s: True, "stop": lambda s: {}, "status": lambda s: {}})()
                          if "blind" in kinds else None)
        self.app.job = {"state": "testing" if "testing" in kinds else "downloading" if "download" in kinds
                        else "idle"}
        self.app.vision_job = {"state": "downloading" if "vision" in kinds else "idle"}
        ms.state_update({"dl_active": "1" if "terminal" in kinds else "0"})
        es.enter_context(unittest.mock.patch.object(ui_server.state, "serving", lambda: "serve" in kinds))
        return es

    def settle(self):
        for _ in range(200):
            # The state changes before the job's thread lets go of the download lock, which stops a delete.
            if (self.app.job["state"] != "downloading" and self.app.vision_job["state"] != "downloading"
                    and not self.app.model_dl.running() and not self.app.vision_dl.running()):
                return
            time.sleep(0.02)
        self.fail((self.app.job, self.app.vision_job))

    def attempt(self, action):
        """Do the action once; -> the 409 message when it is refused, None when it was not refused."""
        if action == "chat":
            code, body = self.app.chat_start({"id": "nope"})
            expect_free = 404
        elif action == "router":
            code, body = self.app.router_start()
            expect_free = 202
        elif action == "compare":
            fake = type("Cmp", (), {"start": lambda s: {"state": "running"}, "status": lambda s: {"state": "idle"},
                                    "stop": lambda s: {}})()
            with unittest.mock.patch.object(compare, "Comparison", lambda *a, **kw: fake):
                code, body = self.app.compare_start({"ids": ["a.gguf", "b.gguf"]})
            expect_free = 202
        elif action == "blind":
            fake = type("Blind", (), {"start": lambda s: {"state": "running"}, "status": lambda s: {"state": "idle"},
                                      "running": lambda s: False, "stop": lambda s: {}})()
            with unittest.mock.patch.object(ui_server.blind_test, "BlindTest", lambda *a, **kw: fake):
                code, body = self.app.blind_start({"ids": ["a.gguf", "b.gguf"], "prompts": ["hi"]})
            expect_free = 202
        elif action == "engine":
            with unittest.mock.patch.object(self.app.ocr, "start", lambda: (202, {})):
                code, body = self.app.ocr_start()
            expect_free = 202
        elif action == "llama_install":
            code, body = self.app.llama_install({})
            expect_free = 202
        elif action == "vision":
            code, body = self.app.vision_get({"id": self.mid})
            expect_free = 202
        elif action == "download":
            code, body = self.app.start_install(self.mid)
            expect_free = 202
        else:
            (self.dir / "gone.gguf").write_bytes(b"x")
            code, body = self.app.delete_model({"id": "gone.gguf"})
            expect_free = 200
        if code == 409:
            return body["error"]
        self.assertEqual(code, expect_free, (action, body))
        return None

    def expected(self, action, kinds):
        kinds = set(kinds)
        if "testing" in kinds:
            kinds.add("download")
        if "serving_all" in kinds:
            kinds.add("chat")
        for kind, message in self.RULES[action]:
            if kind in kinds:
                return message
        return None

    def test_every_action_against_every_combination_of_busy_jobs(self):
        import itertools
        names = ("chat", "serving_all", "install", "compare", "blind", "download", "testing", "vision", "terminal")
        checked = 0
        # An engine or `serve` only stops a comparison and the blind test: every pair with another job is enough, not every
        # combination.
        few = ("ocr", "speech", "serve")
        engines = [(e,) for e in few] + list(itertools.combinations(few, 2)) + [(n, e) for n in names for e in few]
        for n in range(len(names) + 1):
            for kinds in [*itertools.combinations(names, n), *(engines if n == 0 else ())]:
                if "chat" in kinds and "serving_all" in kinds:
                    continue                # one chat server: it either serves one model or all of them
                if "download" in kinds and "testing" in kinds:
                    continue                # one state at a time
                for action in self.RULES:
                    with self.busy(kinds):
                        got = self.attempt(action)
                        if got is None and action in ("vision", "download"):
                            self.settle()       # its thread must end before the next case sets its own state
                    self.assertEqual(got, self.expected(action, kinds), (action, kinds))
                    checked += 1
        self.assertGreater(checked, 700)

    def test_a_refused_comparison_keeps_the_last_result(self):
        refusing = type("Cmp", (), {"start": lambda s: {"error": "busy elsewhere"}, "stop": lambda s: {}})()
        with self.busy(()):
            last = self.app.compare = type("Old", (), {"busy": lambda s: False, "stop": lambda s: {}})()
            with unittest.mock.patch.object(compare, "Comparison", lambda *a, **kw: refusing):
                code, body = self.app.compare_start({"ids": ["a.gguf", "b.gguf"]})
            self.assertEqual((code, body), (409, {"error": "busy elsewhere"}))
            self.assertIs(self.app.compare, last)

    def test_only_a_serve_of_this_project_counts_not_a_program_on_a_port(self):
        """Another program may listen where llama-server would, and even answer like it. It holds no lock."""
        import contextlib
        import socket
        import subprocess
        import test_chat_server as tcs
        fake = type("Cmp", (), {"start": lambda s: {"state": "running"}, "stop": lambda s: {}})
        code = "import state, sys\nwith state.serve_lock():\n    print('held', flush=True)\n    sys.stdin.read()"
        with contextlib.ExitStack() as es:
            listener = es.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            es.enter_context(unittest.mock.patch.dict("os.environ", {"PORT": str(listener.getsockname()[1])}))
            es.enter_context(unittest.mock.patch.object(self.app.chat, "status", lambda: {"state": "idle"}))
            es.enter_context(unittest.mock.patch.object(compare, "Comparison", lambda *a, **kw: fake()))
            self.assertEqual(self.app.compare_start({"ids": ["a.gguf", "b.gguf"]})[0], 202)
            self.app.compare = None
            other = subprocess.Popen([sys.executable, "-c", code], cwd=Path(tcs.__file__).parent.parent / "utils",
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(other.stdout.readline().strip(), "held")
                status, body = self.app.compare_start({"ids": ["a.gguf", "b.gguf"]})
                self.assertEqual(status, 409, body)
                self.assertIn("running in a terminal (serve)", body["error"])
                status, body = self.app.blind_start({"ids": ["a.gguf", "b.gguf"], "prompts": ["hi"]})
                self.assertEqual(status, 409, body)
                self.assertIn("running in a terminal (serve)", body["error"])
            finally:
                other.communicate(timeout=20)
            self.assertEqual(self.app.compare_start({"ids": ["a.gguf", "b.gguf"]})[0], 202)

    def second_during_the_check_of(self, action, first, second) -> list:
        """Run `first`; when it has just asked why_busy(action) and was told "not busy", run `second` on another thread
        and give it a moment. -> the two status codes. Both 202 means that both started."""
        real, codes, threads = self.app.why_busy, [], []

        def why_busy(asked, *a, **kw):
            why = real(asked, *a, **kw)
            if asked == action and not threads:
                threads.append(threading.Thread(target=lambda: codes.append(second()[0]), daemon=True))
                threads[0].start()
                threads[0].join(0.5)            # it ends here only when nothing holds it back
            return why
        with unittest.mock.patch.object(self.app, "why_busy", why_busy):
            code = first()[0]
            threads[0].join(10)
        self.assertFalse(threads[0].is_alive(), "the second one never got its turn")
        return [code, *codes]

    def test_a_download_and_a_blind_test_asked_for_at_once_do_not_both_start(self):
        """Each is refused while the other runs. The check and the start must be one step for both, under one lock."""
        class Blind:
            on = False

            def start(self):
                self.on = True
                return {"state": "running"}

            def running(self):
                return self.on

            def status(self):
                return {"state": "running"}

            def stop(self):
                return {}

        def blind():
            return self.app.blind_start({"ids": ["a.gguf", "b.gguf"], "prompts": ["hi"]})

        def download():
            return self.app.start_install(self.mid)
        for action, first, second in (("blind", blind, download), ("download", download, blind)):
            with self.subTest(first=action), self.busy(()), \
                    unittest.mock.patch.object(ui_server.blind_test, "BlindTest", lambda *a, **kw: Blind()), \
                    unittest.mock.patch.object(self.app.model_dl, "start"):         # it stays "downloading"
                self.assertEqual(self.second_during_the_check_of(action, first, second), [202, 409])
        self.app.job = {"state": "idle"}
        self.app.blind = None

    def test_the_slow_questions_are_asked_before_the_shared_lock(self):
        """The release lookup asks GitHub, and a first --help can take 20 seconds. Asked under run_lock, they would
        hold up a download that has nothing to do with them."""
        held, flags = [], self.app.chat.help_flags

        def info(check_update=False):
            held.append(self.app.run_lock.locked())
            return {"need": "", "update": {"status": "update", "how": "download"}}
        with self.busy(()), unittest.mock.patch.object(self.app, "llama_info", info):
            self.assertEqual(self.app.llama_install({})[0], 202)
        self.assertEqual(held, [False] * len(held))
        self.assertTrue(held)
        for action in ("chat", "router", "compare", "blind"):
            asked = []

            def help_flags(patient=False):
                asked.append(self.app.run_lock.locked())
                return flags()
            with self.subTest(action=action), self.busy(()), \
                    unittest.mock.patch.object(self.app, "_cannot_start", lambda *a: ""), \
                    unittest.mock.patch.object(self.app.chat, "help_flags", help_flags):
                self.attempt(action)
                self.assertTrue(asked)
                self.assertFalse(asked[0], "the first one is asked before the lock; later ones are remembered")

    def test_the_chat_is_told_that_the_flags_were_asked_for(self):
        """Else a --help that always fails would run a second time, under the shared lock."""
        for action in ("chat", "router"):
            with self.subTest(action=action), self.busy(()), \
                    unittest.mock.patch.object(self.app, "_cannot_start", lambda *a: ""), \
                    unittest.mock.patch.object(self.app.chat, "start", return_value=(409, {"error": "x"})) as start:
                self.app.chat_start({"id": self.mid}) if action == "chat" else self.app.router_start()
                self.assertIs(start.call_args.kwargs.get("flags_asked"), True)
                # An install that ends between the two checks: nobody asked the new build, so the start must.
                states = iter(["installing"])
                with unittest.mock.patch.object(self.app.installer, "status", lambda: {"state": next(states, "idle")}):
                    self.app.chat_start({"id": self.mid}) if action == "chat" else self.app.router_start()
                self.assertEqual(start.call_count, 2)
                self.assertIs(start.call_args.kwargs.get("flags_asked"), False)

    def test_a_start_waits_for_the_whole_help(self):
        for action in ("chat", "router", "compare", "blind"):
            asked = []

            def help_flags(patient=False):
                asked.append(patient)
                return {"--models-preset", "--models-max", "--ctx-size"}
            with self.subTest(action=action), self.busy(()), \
                    unittest.mock.patch.object(self.app, "_cannot_start", lambda *a: ""), \
                    unittest.mock.patch.object(self.app.chat, "help_flags", help_flags):
                self.attempt(action)
                self.assertTrue(asked and asked[0])

    def test_llama_server_is_not_run_for_its_flags_while_an_install_replaces_it(self):
        with self.busy(("install",)), unittest.mock.patch.object(
                self.app.chat, "help_flags", lambda patient=False: self.fail("run during an install")):
            self.assertEqual(self.attempt("chat"), self.RULES["chat"][0][1])

    def test_image_support_does_not_start_to_download_during_a_delete(self):
        """A delete may remove files of the same model, so the download waits until the delete has ended."""
        (self.dir / "gone.gguf").write_bytes(b"x")
        seen, real = [], self.app._remove_files

        def remove(*a):
            seen.append(self.app.vision_job.get("state"))
            return real(*a)
        with self.busy(()), unittest.mock.patch.object(self.app, "_remove_files", remove), \
                unittest.mock.patch.object(self.app.vision_dl, "start"):
            codes = self.second_during_the_check_of("delete", lambda: self.app.delete_model({"id": "gone.gguf"}),
                                                    lambda: self.app.vision_get({"id": self.mid}))
        self.assertEqual((codes, seen), ([200, 202], ["idle"]))
        self.app.vision_job = {"state": "idle"}

    def test_whisper_server_does_not_start_while_its_install_is_being_started(self):
        """An install replaces the folder whisper-server runs from, so the two exclude each other the same way."""
        name = ui_server.whisper_server.MODELS[0]["name"]
        states = {"install": "idle", "server": "idle"}

        def go(what, state):
            states[what] = state
            return 202, {}
        with self.busy(()), \
                unittest.mock.patch.object(self.app, "whisper_local", lambda: ({name: self.dir / "m.bin"}, {})), \
                unittest.mock.patch.object(self.app, "_whisper_runs_from_install", lambda: states["server"] == "running"), \
                unittest.mock.patch.object(self.app.whisper, "start", lambda path: go("server", "running")), \
                unittest.mock.patch.object(self.app.whisper_installer, "status", lambda: {"state": states["install"]}), \
                unittest.mock.patch.object(self.app.whisper_installer, "start", lambda v: go("install", "checking")):
            install, start = (lambda: self.app.whisper_install({})), (lambda: self.app.whisper_start({"model": name}))
            self.assertEqual(self.second_during_the_check_of("whisper_install", install, start), [202, 409])
            states.update(install="idle", server="idle")
            self.assertEqual(self.second_during_the_check_of("engine", start, install), [202, 409])

    def test_router_says_why_it_is_unavailable_before_it_says_a_chat_is_running(self):
        """The plan (is there a llama-server, two models?) is asked between the install/compare checks and the chat
        check, so with no llama-server found a running chat is not what the page is told."""
        self.app.chat.find_server = lambda: []
        with self.busy(("chat",)):
            code, body = self.app.router_start()
        self.assertEqual(code, 409)
        self.assertEqual(body["error"], ui_server.chat_server.NOT_FOUND)
        with self.busy(("install", "chat")):
            self.assertEqual(self.app.router_start()[1]["error"], self.RULES["router"][0][1])

    def test_a_running_chat_blocks_only_the_files_it_loaded(self):
        (self.dir / "gone.gguf").write_bytes(b"x")
        chat = {"state": "running", "model_path": str(self.dir / "a.gguf")}
        with unittest.mock.patch.object(self.app.chat, "status", lambda: dict(chat)):
            self.assertEqual(self.app.delete_model({"id": "a.gguf"})[0], 409)
            self.assertEqual(self.app.delete_model({"id": "gone.gguf"})[0], 200)


class TestOcrApi(UiBase):
    """The OCR page (GET /ocr) and its API: /api/ocr (status), /api/ocr/start, /api/ocr/stop and /api/ocr/read
    (the file's bytes as the body, forwarded to the engine). The engine is tests/fake_ocr_engine.py, a real process;
    its own Python is a placeholder in a temporary folder, and the OS and LITEPARSE_MODEL_DIR are pinned (rule 2)."""

    PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 800          # about 200 KB

    def setUp(self):
        super().setUp()
        import engines
        import ocr_engine
        import test_ocr_engine as toe
        self.ocr_engine = ocr_engine
        env_root = self.tmp / "engines-env"
        python = engines.env_python("ocria", env_root, windows=False)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")
        self.app.ocr = ocr_engine.OcrEngine(
            system="Linux", environ=toe.pinned_environ(), env_root=env_root, model_dir=self.tmp / "models-engines",
            base_port=free_port(),
            command=lambda port: [sys.executable, str(toe.FAKE), "--port", str(port)])
        self.addCleanup(self.app.ocr.stop)

    def raw_post(self, path, data: bytes, token=True, headers=None, host=None):
        """POST raw bytes -> (status, parsed JSON). A reset connection raises, which fails the test (rule 8)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            conn.putrequest("POST", path, skip_host=True)
            conn.putheader("Host", host or f"127.0.0.1:{self.port}")
            conn.putheader("Content-Type", "application/octet-stream")
            if token:
                conn.putheader("X-LP-Token", self.app.token)
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            if "Transfer-Encoding" not in (headers or {}):
                conn.putheader("Content-Length", str(len(data)))
            conn.endheaders()
            for start in range(0, len(data), 64 * 1024):
                conn.send(data[start:start + 64 * 1024])
            reply = conn.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            conn.close()

    def wait_ocr(self, *states):
        for _ in range(300):
            s = self.get_json("/api/ocr")
            if s["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(f"the OCR engine never reached {states}: {self.app.ocr.status()}")

    def test_the_page_is_served_with_a_nonce_policy_and_no_token(self):
        status, reply, body = self.call("GET", "/ocr")
        self.assertEqual(status, 200)
        self.assertEqual(reply.getheader("Content-Type"), "text/html; charset=utf-8")
        csp = reply.getheader("Content-Security-Policy")
        nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
        self.assertIn(f'<script nonce="{nonce}"'.encode(), body)
        self.assertIn("connect-src 'self'", csp)
        self.assertEqual(reply.getheader("X-Frame-Options"), "DENY")
        self.assertEqual(self.call("GET", "/ocr", host="evil.example:80")[0], 403)

    def test_the_status_needs_no_token_and_says_everything_the_page_shows(self):
        s = self.get_json("/api/ocr")
        for key in ("engine", "title", "licence", "set_up", "setup_steps", "model_installed", "pull_command",
                    "state", "port", "log"):
            self.assertIn(key, s)
        self.assertEqual((s["engine"], s["state"], s["set_up"], s["model_installed"]), ("ocria", "idle", True, False))
        self.assertEqual(self.call("GET", "/api/ocr", host="evil.example:80", headers={"X-LP-Token": self.app.token})[0], 403)

    def test_every_ocr_post_needs_the_token_host_and_origin_and_reads_the_body_first(self):
        """Each route gets the body it takes: a file for read (200 KB, several pieces), a small JSON body under
        MAX_BODY for start and stop (the JSON routes' rule, as in TestNewRouteGuards). Refused with 403, never a reset."""
        small = json.dumps({"pad": "x" * 3000}).encode()
        for path, data in (("/api/ocr/start", small), ("/api/ocr/stop", small), ("/api/ocr/read", self.PNG)):
            with self.subTest(path=path):
                self.assertEqual(self.raw_post(path, data, token=False)[0], 403)
                self.assertEqual(self.raw_post(path, data, token=False, headers={"X-LP-Token": "wrong"})[0], 403)
                self.assertEqual(self.raw_post(path, data, host="evil.example:80")[0], 403)
                self.assertEqual(self.raw_post(path, data, headers={"Origin": "http://evil.example"})[0], 403)
                self.assertEqual(self.post(path, {}, token=False)[0], 403)
        self.assertIsNone(self.app.ocr.proc, "nothing was started")

    def test_a_file_over_32_mb_is_413_not_a_reset(self):
        big = b"\0" * (32 * 1024 * 1024 + 1)
        self.assertEqual(self.raw_post("/api/ocr/read", big), (413, {"error": "The file is larger than 32 MB."}))
        self.assertEqual(self.raw_post("/api/ocr/read", big, token=False)[0], 403, "refused, still not a reset")

    def test_a_refused_file_is_read_and_dropped_not_kept_in_memory(self):
        """Any web page can send `fetch(..., {mode: "no-cors", body: big})` to this port, and the
        Host header is right. The body (up to 32 MB here, 64 MB for whisper) must not be kept in memory before the Origin
        and token check refuses it: ten such requests at once could hold over 600 MB. It is read (rule 8), then dropped."""
        import tracemalloc
        body = b"\0" * (30 * 1024 * 1024)                  # under the cap, so only the refusal can drop it
        tracemalloc.start()
        try:
            for headers, token in (({"Origin": "http://evil.example"}, True), ({}, False)):
                tracemalloc.reset_peak()
                self.assertEqual(self.raw_post("/api/ocr/read", body, token=token, headers=headers)[0], 403)
                peak = tracemalloc.get_traced_memory()[1]
                self.assertLess(peak, 8 * 1024 * 1024, f"a refused body was kept: peak {peak} bytes")
        finally:
            tracemalloc.stop()

    def test_a_body_without_a_length_is_refused_in_words(self):
        status, data = self.raw_post("/api/ocr/read", b"", headers={"Transfer-Encoding": "chunked"})
        self.assertEqual(status, 411)
        self.assertIn("Content-Length", data["error"])

    def test_reading_with_no_engine_running_is_409(self):
        self.assertEqual(self.raw_post("/api/ocr/read", self.PNG),
                         (409, {"error": "The OCR engine is not running. Press Start first."}))

    def test_start_read_and_stop_through_the_setup_server(self):
        status, body = self.post("/api/ocr/start", {})
        self.assertEqual(status, 202, body)
        self.assertEqual(body["state"], "starting")
        s = self.wait_ocr("running", "failed")
        self.assertEqual(s["state"], "running", s)
        self.assertEqual(self.post("/api/ocr/start", {})[0], 409)
        status, data = self.raw_post("/api/ocr/read", self.PNG)
        self.assertEqual(status, 200, data)
        self.assertEqual((data["bytes"], data["sha256"]), (len(self.PNG), hashlib.sha256(self.PNG).hexdigest()))
        self.assertEqual(self.raw_post("/api/ocr/read", b"plain text")[0], 415, "the engine's own answer")
        proc = self.app.ocr.proc
        status, body = self.post("/api/ocr/stop", {})
        self.assertEqual((status, body["state"]), (200, "stopped"))
        self.assertIsNotNone(proc.poll())

    def test_closing_the_setup_server_stops_the_engine(self):
        self.assertEqual(self.post("/api/ocr/start", {})[0], 202)
        self.wait_ocr("running")
        proc = self.app.ocr.proc
        self.app.close()
        self.assertIsNotNone(proc.poll())
        self.assertEqual(self.app.ocr.status()["state"], "stopped")


class TestWhisperApi(UiBase):
    """whisper.cpp through the setup server: GET /api/whisper and the POSTs /api/whisper/install, /model, /start, /stop
    and /transcribe (a WAV as the body). whisper-server is tests/fake_whisper_server.py behind a shim that WHISPER_SERVER
    names; GitHub and Hugging Face are never asked (fake fetchers, downloads.run replaced); PATH and the OS are pinned
    (rule 2)."""

    def setUp(self):
        super().setUp()
        import speech_audio
        import test_llama_install as tli
        import whisper_server
        from fakes import make_fake_program
        self.ws, self.tli, self.speech_audio, self.make_fake_program = whisper_server, tli, speech_audio, make_fake_program
        self.bin = self.tmp / "proj" / "bin"
        self.bin.mkdir(parents=True)
        self.app.bin_dir = self.bin
        self.shim_dir = self.bin / "whisper"
        self.environ = {k: v for k, v in os.environ.items() if k not in ("WHISPER_SERVER", "PATH")}
        self.environ["PATH"] = str(self.tmp / "nothing-here")
        # The project's bin/whisper is the third place looked: make it this test's bin, so a whisper-server installed
        # in the checkout running the tests is never found (rule 2).
        import hardware
        for patcher in (unittest.mock.patch.dict(os.environ, self.environ, clear=True),
                        unittest.mock.patch.object(hardware, "ROOT", self.bin.parent)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app.whisper.base_port = free_port()
        self.app.whisper.watch_every = 0.05
        self.addCleanup(self.app.whisper.stop)
        self.models = ms.models_dir()
        self.models.mkdir(parents=True, exist_ok=True)

    def install_shim(self, *knobs):
        self.shim_dir.mkdir(parents=True, exist_ok=True)
        shim = self.make_fake_program(self.shim_dir, "whisper-server", HERE / "fake_whisper_server.py", *knobs)
        os.environ["WHISPER_SERVER"] = str(shim)
        return shim

    def put_model(self, name="ggml-tiny.en.bin", head=b"lmgg"):
        path = self.models / name
        path.write_bytes(head + bytes(range(256)) * 4)
        return path

    def raw_post(self, path, data: bytes, token=True, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            conn.putrequest("POST", path, skip_host=True)
            conn.putheader("Host", f"127.0.0.1:{self.port}")
            conn.putheader("Content-Type", "audio/wav")
            if token:
                conn.putheader("X-LP-Token", self.app.token)
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            conn.putheader("Content-Length", str(len(data)))
            conn.endheaders()
            for start in range(0, len(data), 64 * 1024):
                conn.send(data[start:start + 64 * 1024])
            reply = conn.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            conn.close()

    def wait_state(self, *states):
        for _ in range(400):
            s = self.get_json("/api/whisper")
            if s["server"]["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(f"whisper-server never reached {states}: {self.app.whisper.status()}")

    def start_running(self):
        self.install_shim()
        self.put_model()
        status, body = self.post("/api/whisper/start", {"model": "ggml-tiny.en.bin"})
        self.assertEqual(status, 202, body)
        return self.wait_state("running", "failed")

    # --- GET ---
    def test_the_status_with_nothing_found_lists_every_place_looked_and_the_offer(self):
        self.app.probe = FakeProbe("Linux")
        s = self.get_json("/api/whisper")
        self.assertEqual(s["found"], "")
        self.assertEqual([p["where"] for p in s["looked"]],
                         ["the WHISPER_SERVER setting", "the PATH", "the project's bin/whisper folder"])
        self.assertTrue(all(not p["found"] for p in s["looked"]))
        self.assertEqual(s["offer"]["how"], "download")
        self.assertEqual(s["install"]["state"], "idle")
        self.assertEqual(s["server"]["state"], "idle")
        self.assertEqual(s["download"]["state"], "idle")
        self.assertEqual([m["name"] for m in s["models"]], [m["name"] for m in self.ws.MODELS])
        for m in s["models"]:
            for key in ("name", "label", "size", "licence", "local"):
                self.assertIn(key, m)
            self.assertFalse(m["local"])
        self.assertEqual(s["refused"], [])
        self.assertEqual(self.call("GET", "/api/whisper", host="evil.example:80", headers={"X-LP-Token": self.app.token})[0], 403)

    def test_the_offer_follows_the_pinned_computer(self):
        self.app.probe = FakeProbe("Darwin")
        self.assertEqual(self.get_json("/api/whisper")["offer"]["how"], "manual")

    def test_a_model_on_disk_is_local_and_a_gguf_named_bin_is_refused_with_its_reason(self):
        self.put_model("ggml-tiny.en.bin")
        self.put_model("ggml-base.bin", head=b"GGUF")
        s = self.get_json("/api/whisper")
        local = {m["name"]: m["local"] for m in s["models"]}
        self.assertTrue(local["ggml-tiny.en.bin"])
        self.assertFalse(local["ggml-base.bin"])
        self.assertEqual([r["name"] for r in s["refused"]], ["ggml-base.bin"])
        self.assertIn("GGUF", s["refused"][0]["reason"])

    def test_a_download_that_ends_after_the_folder_was_read_is_not_done_without_its_model(self):
        self.app.whisper_dl.replace({"state": "downloading", "name": "ggml-tiny.en.bin", "done": 1, "total": 2})
        read = self.app.whisper_local

        def read_then_finish():
            seen = read()
            self.put_model()
            self.app.whisper_dl.set(state="done", done=2)
            return seen
        with unittest.mock.patch.object(self.app, "whisper_local", read_then_finish):
            s = self.get_json("/api/whisper")
        local = next(m for m in s["models"] if m["name"] == "ggml-tiny.en.bin")["local"]
        self.assertNotEqual((s["download"]["state"], local), ("done", False), s["download"])

    def test_an_install_that_ends_after_the_program_was_looked_for_is_not_done_without_it(self):
        self.app.whisper_installer._set(state="installing")
        look = self.app.whisper.status

        def look_then_finish():
            seen = look()
            self.install_shim()
            self.app.whisper_installer._set(state="done")
            return seen
        with unittest.mock.patch.object(self.app.whisper, "status", look_then_finish):
            s = self.get_json("/api/whisper")
        self.assertNotEqual((s["install"]["state"], bool(s["found"])), ("done", False), s["install"])

    # --- the token ---
    def test_every_whisper_post_needs_the_token_host_and_origin_and_reads_the_body_first(self):
        small = json.dumps({"model": "ggml-tiny.en.bin", "pad": "x" * 3000}).encode()
        wav = self.speech_audio.wav(self.speech_audio.speech_like(1.0))
        for path, data in (("/api/whisper/install", small), ("/api/whisper/model", small),
                           ("/api/whisper/start", small), ("/api/whisper/stop", small),
                           ("/api/whisper/transcribe", wav)):
            with self.subTest(path=path):
                self.assertEqual(self.raw_post(path, data, token=False)[0], 403)
                self.assertEqual(self.raw_post(path, data, token=False, headers={"X-LP-Token": "wrong"})[0], 403)
                self.assertEqual(self.raw_post(path, data, headers={"Origin": "http://evil.example"})[0], 403)
                self.assertEqual(self.post(path, {}, token=False)[0], 403)
        self.assertIsNone(self.app.whisper.proc, "nothing was started")

    # --- install ---
    def test_install_runs_as_a_job_and_ends_done(self):
        tli = self.tli
        listing = json.loads(json.dumps(tli.WHISPER_LISTING))
        archives = {}
        data = tli.tar_bytes("whisper-bin-ubuntu-x64", {"whisper-server": b"FAKE-OK", "libggml-cpu.so": b"ggml"})
        for a in listing[0]["assets"]:
            if a["name"] == "whisper-bin-ubuntu-x64.tar.gz":
                a["size"] = len(data)
                a["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
                archives[a["browser_download_url"]] = data

        def fetch_file(url, dest, on_progress=None):
            Path(dest).write_bytes(archives[url])
        self.app.whisper_installer = self.app.make_whisper_installer(
            fetch_json=lambda url: listing, fetch_file=fetch_file, probe=tli.fake_whisper_probe,
            find=lambda: str(self.bin / "whisper" / "whisper-server") if (self.bin / "whisper" / "whisper-server").is_file() else "")
        status, body = self.post("/api/whisper/install", {"variant": "cpu"})
        self.assertEqual(status, 202, body)
        for _ in range(400):
            s = self.get_json("/api/whisper")["install"]
            if s["state"] in ("done", "failed"):
                break
            time.sleep(0.02)
        self.assertEqual(s["state"], "done", s)
        self.assertTrue((self.bin / "whisper" / "whisper-server").is_file())

    def test_install_refuses_an_unknown_variant(self):
        for variant in ("gpu", 5, None, "../x"):
            with self.subTest(variant=variant):
                self.assertEqual(self.post("/api/whisper/install", {"variant": variant})[0], 400)
        self.assertEqual(self.app.whisper_installer.status()["state"], "idle")

    def test_install_is_refused_in_words_while_whisper_server_runs_from_bin_whisper(self):
        s = self.start_running()
        self.assertEqual(s["server"]["state"], "running", s)
        status, body = self.post("/api/whisper/install", {})
        self.assertEqual(status, 409)
        self.assertIn("Stop whisper-server", body["error"])
        self.assertEqual(self.app.whisper_installer.status()["state"], "idle")

    def test_install_is_not_refused_for_a_whisper_server_that_runs_from_elsewhere(self):
        other = self.tmp / "elsewhere"
        other.mkdir()
        shim = self.make_fake_program(other, "whisper-server", HERE / "fake_whisper_server.py")
        os.environ["WHISPER_SERVER"] = str(shim)
        self.put_model()
        self.assertEqual(self.post("/api/whisper/start", {"model": "ggml-tiny.en.bin"})[0], 202)
        self.wait_state("running")
        self.assertEqual(self.app.why_busy("whisper_install"), "")

    def test_install_is_refused_while_a_whisper_model_downloads(self):
        self.app.whisper_dl.replace({"state": "downloading", "name": "ggml-tiny.en.bin", "done": 1, "total": 2})
        status, body = self.post("/api/whisper/install", {})
        self.assertEqual(status, 409)
        self.assertIn("downloading", body["error"])

    # --- the model download ---
    def fake_run(self, release, fail=""):
        def run(repo, files, *, progress=None, cancelled=None, track=None, **kw):
            name, size = files[0]
            self.assertEqual(repo, "ggerganov/whisper.cpp")
            if progress:
                progress(size // 2, name)
            release.wait(10)
            if fail:
                return downloads.Result([], fail, name)
            self.put_model(name)
            return downloads.Result([self.models / name], "", "")
        return run

    def wait_download(self, *states):
        for _ in range(400):
            s = self.get_json("/api/whisper")
            if s["download"]["state"] in states:
                return s
            time.sleep(0.02)
        self.fail(self.app.whisper_dl.snapshot())

    def test_a_model_download_runs_as_a_job_with_progress_then_the_model_is_local(self):
        release = threading.Event()
        with unittest.mock.patch.object(downloads, "run", self.fake_run(release)):
            status, body = self.post("/api/whisper/model", {"name": "ggml-tiny.en.bin"})
            self.assertEqual(status, 202, body)
            s = self.wait_download("downloading")
            self.assertEqual(s["download"]["name"], "ggml-tiny.en.bin")
            for _ in range(200):
                s = self.get_json("/api/whisper")
                if s["download"].get("done"):
                    break
                time.sleep(0.02)
            self.assertEqual((s["download"]["done"], s["download"]["total"]), (77704715 // 2, 77704715))
            self.assertEqual(self.post("/api/whisper/model", {"name": "ggml-base.bin"})[0], 409, "one at a time")
            release.set()
            s = self.wait_download("done", "error")
        self.assertEqual(s["download"]["state"], "done", s["download"])
        self.assertTrue(next(m for m in s["models"] if m["name"] == "ggml-tiny.en.bin")["local"])

    def test_a_failed_model_download_says_why_in_words(self):
        release = threading.Event()
        release.set()
        with unittest.mock.patch.object(downloads, "run", self.fake_run(release, fail="network")):
            self.assertEqual(self.post("/api/whisper/model", {"name": "ggml-tiny.en.bin"})[0], 202)
            s = self.wait_download("error")
        self.assertIn("connection", s["download"]["error"])

    def test_a_model_download_is_refused_while_another_download_runs(self):
        self.app.job = {"state": "downloading"}
        status, body = self.post("/api/whisper/model", {"name": "ggml-tiny.en.bin"})
        self.assertEqual((status, body["error"]), (409, "Another download is running."))

    def test_a_model_download_with_an_unknown_name_or_a_path_is_400_and_fetches_nothing(self):
        with unittest.mock.patch.object(downloads, "run") as run:
            for name in ("ggml-huge.bin", "../ggml-tiny.en.bin", "/etc/passwd", 7, None, ""):
                with self.subTest(name=name):
                    status, body = self.post("/api/whisper/model", {"name": name})
                    self.assertEqual(status, 400)
                    self.assertIn("ggml-tiny.en.bin", body["error"], "the words name the models it offers")
            self.assertEqual(self.post("/api/whisper/model", {})[0], 400)
        run.assert_not_called()

    # --- start, transcribe, stop ---
    def test_start_with_a_local_model_runs_whisper_server_and_transcribes_a_wav(self):
        s = self.start_running()
        self.assertEqual(s["server"]["state"], "running", s)
        self.assertEqual(s["server"]["model"], str(self.models / "ggml-tiny.en.bin"))
        wav = self.speech_audio.wav(self.speech_audio.speech_like(1.0))
        status, body = self.raw_post("/api/whisper/transcribe", wav)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["text"], "one two")
        self.assertIn("ms", body)

    def test_start_refuses_a_path_an_unknown_name_and_a_model_that_is_not_on_disk(self):
        self.install_shim()
        self.put_model()
        for model in (str(self.models / "ggml-tiny.en.bin"), "../models/ggml-tiny.en.bin", "ggml-huge.bin", 3, None):
            with self.subTest(model=model):
                status, body = self.post("/api/whisper/start", {"model": model})
                self.assertEqual(status, 400, body)
                self.assertIn("error", body)
        status, body = self.post("/api/whisper/start", {"model": "ggml-small.bin"})
        self.assertEqual(status, 400, "a name that is offered but not downloaded")
        self.assertIn("not downloaded", body["error"])
        self.assertIsNone(self.app.whisper.proc)

    def test_start_without_a_program_is_409_and_lists_the_places_looked(self):
        self.put_model()
        status, body = self.post("/api/whisper/start", {"model": "ggml-tiny.en.bin"})
        self.assertEqual(status, 409)
        self.assertIn("the PATH", body["error"])

    def test_transcribe_while_stopped_is_409(self):
        wav = self.speech_audio.wav(self.speech_audio.speech_like(1.0))
        status, body = self.raw_post("/api/whisper/transcribe", wav)
        self.assertEqual((status, body), (409, {"error": self.ws.NOT_RUNNING}))

    def test_a_recording_over_the_cap_is_413_after_its_body_was_read_not_a_reset(self):
        big = b"\0" * (self.ws.MAX_BODY + 1)
        status, body = self.raw_post("/api/whisper/transcribe", big)
        self.assertEqual(status, 413)
        self.assertIn("64 MB", body["error"])
        self.assertEqual(self.raw_post("/api/whisper/transcribe", big, token=False)[0], 403, "refused, still not a reset")

    def test_a_recording_without_a_length_is_refused_in_words(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.putrequest("POST", "/api/whisper/transcribe", skip_host=True)
        conn.putheader("Host", f"127.0.0.1:{self.port}")
        conn.putheader("X-LP-Token", self.app.token)
        conn.putheader("Transfer-Encoding", "chunked")
        conn.endheaders()
        reply = conn.getresponse()
        self.assertEqual(reply.status, 411)
        conn.close()

    def test_the_ocr_route_keeps_its_own_32_mb_cap(self):
        self.assertEqual(ui_server.ROUTES[("POST", "/api/ocr/read")].limit, None)
        self.assertEqual(ui_server.ROUTES[("POST", "/api/whisper/transcribe")].limit[0], self.ws.MAX_BODY)

    def test_stop_stops_the_child_and_a_second_stop_is_harmless(self):
        self.start_running()
        proc = self.app.whisper.proc
        status, body = self.post("/api/whisper/stop", {})
        self.assertEqual((status, body["state"]), (200, "idle"))
        self.assertIsNotNone(proc.poll())
        self.assertEqual(self.post("/api/whisper/stop", {})[0], 200)

    def test_closing_the_setup_server_stops_whisper_server(self):
        self.start_running()
        proc = self.app.whisper.proc
        self.app.close()
        self.assertIsNotNone(proc.poll())
        self.assertEqual(self.app.whisper.status()["state"], "idle")

    def test_start_is_refused_while_whisper_cpp_is_being_installed(self):
        self.install_shim()
        self.put_model()
        with unittest.mock.patch.object(self.app.whisper_installer, "status", lambda: {"state": "installing"}):
            status, body = self.post("/api/whisper/start", {"model": "ggml-tiny.en.bin"})
        self.assertEqual(status, 409)
        self.assertIn("installed", body["error"])

    # --- the Guard ---
    def test_the_network_check_of_the_running_program_reaches_the_guard_with_its_name(self):
        seen = []
        with unittest.mock.patch.object(self.app.guard, "check_network",
                                        lambda pid, program="llama-server": seen.append((pid, program)) or {}):
            self.start_running()
            pid = self.app.whisper.proc.pid
            for _ in range(200):
                if seen:
                    break
                time.sleep(0.02)
        self.assertTrue(seen, "the watch callback never reached the Guard")
        self.assertEqual(seen[0], (pid, "whisper-server"))

    def test_the_guards_facts_say_it_also_watches_whisper_server(self):
        text = next(f["text"] for f in guard.FACTS if f["id"] == "network")
        self.assertIn("llama-server", text)
        self.assertIn("whisper-server", text)

class TestTranscribeApi(UiBase):
    """The speech engine's API: GET /api/transcribe (status) and the POSTs /api/transcribe/start, /stop,
    /stream/start, /stream/feed?stream=ID (raw PCM16) and /stream/finish?stream=ID. The engine is
    tests/fake_transcribe_engine.py, a real process; the setup server's own TranscribeEngine is pointed at it
    (its own Python is a placeholder in a temporary folder, the OS and environment are pinned: rule 2)."""

    HALF_SECOND = b"\x01\x00" * 8000

    raw_post = TestOcrApi.raw_post

    def setUp(self):
        super().setUp()
        import engines
        import test_transcribe_engine as tte
        env_root = self.tmp / "engines-env"
        python = engines.env_python("transcribe", env_root, windows=False)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")
        eng = self.app.transcribe
        eng._system, eng.environ, eng.env_root = "Linux", tte.pinned_environ(), env_root
        eng.model_dir, eng.base_port = self.tmp / "models-engines", free_port()
        eng.command = lambda port: [sys.executable, str(tte.FAKE), "--port", str(port)]
        self.addCleanup(eng.stop)

    def wait_engine(self, *states):
        for _ in range(300):
            s = self.get_json("/api/transcribe")
            if s["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(f"the transcribe engine never reached {states}: {self.app.transcribe.status()}")

    def start_engine(self):
        self.assertEqual(self.post("/api/transcribe/start", {})[0], 202)
        self.assertEqual(self.wait_engine("running", "failed")["state"], "running")

    POSTS = ("/api/transcribe/start", "/api/transcribe/stop", "/api/transcribe/stream/start",
             "/api/transcribe/stream/feed?stream=fake1", "/api/transcribe/stream/finish?stream=fake1")

    def test_the_status_needs_no_token_and_says_what_the_page_shows(self):
        s = self.get_json("/api/transcribe")
        for key in ("engine", "title", "licence", "set_up", "setup_steps", "model_installed", "pull_command",
                    "state", "port", "log"):
            self.assertIn(key, s)
        self.assertEqual((s["engine"], s["state"], s["set_up"]), ("transcribe", "idle", True))
        self.assertTrue(s["licence"]["url"].startswith("https://"))
        self.assertEqual(self.call("GET", "/api/transcribe", host="evil.example:80", headers={"X-LP-Token": self.app.token})[0], 403)

    def test_every_transcribe_post_needs_the_token_host_and_origin_and_reads_the_body_first(self):
        small = json.dumps({"pad": "x" * 3000}).encode()          # under MAX_BODY, as for the JSON routes of TestOcrApi
        for path in self.POSTS:
            data = self.HALF_SECOND * 20 if "/feed" in path else small
            with self.subTest(path=path):
                self.assertEqual(self.raw_post(path, data, token=False)[0], 403)
                self.assertEqual(self.raw_post(path, data, token=False, headers={"X-LP-Token": "wrong"})[0], 403)
                self.assertEqual(self.raw_post(path, data, host="evil.example:80")[0], 403)
                self.assertEqual(self.raw_post(path, data, headers={"Origin": "http://evil.example"})[0], 403)
                self.assertEqual(self.post(path, {}, token=False)[0], 403)
        self.assertIsNone(self.app.transcribe.proc, "nothing was started")

    def test_every_transcribe_post_is_a_token_route(self):
        for path in self.POSTS:
            route = ui_server.ROUTES[("POST", path.split("?")[0])]
            self.assertIs(route.token, True, path)
        self.assertIs(ui_server.ROUTES[("GET", "/api/transcribe")].token, True)
        self.assertTrue(ui_server.ROUTES[("POST", "/api/transcribe/stream/feed")].raw)

    def test_the_stream_goes_through_the_setup_server_end_to_end(self):
        self.start_engine()
        self.assertEqual(self.post("/api/transcribe/start", {})[0], 409)
        status, data = self.post("/api/transcribe/stream/start", {"language": "en"})
        self.assertEqual((status, data), (200, {"stream": "fake1"}))
        shown = []
        for _ in range(3):
            status, data = self.raw_post("/api/transcribe/stream/feed?stream=fake1", self.HALF_SECOND)
            self.assertEqual(status, 200, data)
            shown.append(data["display"])
        self.assertEqual(shown, ["w1", "w1 w2", "w1 w2 w3"])
        status, data = self.post("/api/transcribe/stream/finish?stream=fake1", {})
        self.assertEqual((status, data["display"], data["is_final"]), (200, "w1 w2 w3", True))
        proc = self.app.transcribe.proc
        status, body = self.post("/api/transcribe/stop", {})
        self.assertEqual((status, body["state"]), (200, "stopped"))
        self.assertIsNotNone(proc.poll())

    def test_no_model_is_the_engines_503_in_words(self):
        import test_transcribe_engine as tte
        self.app.transcribe.command = lambda port: [sys.executable, str(tte.FAKE), "--port", str(port), "--no-model"]
        self.start_engine()
        status, data = self.post("/api/transcribe/stream/start", {})
        self.assertEqual(status, 503)
        self.assertIn("--pull", data["error"])

    def test_a_bad_stream_id_is_400_and_nothing_is_forwarded(self):
        self.start_engine()
        for path in ("/api/transcribe/stream/feed?stream=a%20b", "/api/transcribe/stream/feed?stream=..%2Fx",
                     "/api/transcribe/stream/feed", "/api/transcribe/stream/feed?stream=" + "a" * 65):
            with self.subTest(path=path):
                status, data = self.raw_post(path, self.HALF_SECOND)
                self.assertEqual(status, 400)
                self.assertIn("stream id", data["error"])
        self.assertEqual(self.post("/api/transcribe/stream/finish?stream=a%20b", {})[0], 400)

    def test_audio_over_4_mb_is_413_not_a_reset_and_the_body_is_read_first(self):
        big = b"\0" * (4 * 1024 * 1024 + 2)
        status, data = self.raw_post("/api/transcribe/stream/feed?stream=fake1", big)
        self.assertEqual((status, data), (413, {"error": "The audio is larger than 4 MB in one piece."}))
        self.assertEqual(self.raw_post("/api/transcribe/stream/feed?stream=fake1", big, token=False)[0], 403)

    def test_the_ocr_route_keeps_its_own_cap_and_wording(self):
        status, data = self.raw_post("/api/ocr/read", b"\0" * (4 * 1024 * 1024 + 2))
        self.assertEqual(status, 409, "4 MB is fine for a file: only the engine not running refuses it")
        self.assertEqual(data, {"error": "The OCR engine is not running. Press Start first."})

    def test_feeding_with_no_engine_running_is_409(self):
        self.assertEqual(self.raw_post("/api/transcribe/stream/feed?stream=fake1", self.HALF_SECOND),
                         (409, {"error": "The transcribe engine is not running. Press Start first."}))

    def test_closing_the_setup_server_stops_the_engine(self):
        self.start_engine()
        proc = self.app.transcribe.proc
        self.app.close()
        self.assertIsNotNone(proc.poll())
        self.assertEqual(self.app.transcribe.status()["state"], "stopped")

    def test_the_guard_watches_the_engines_network_under_its_own_name(self):
        calls = []
        self.app.transcribe.watch_every = 0.1
        with unittest.mock.patch.object(self.app.guard, "check_network",
                                        lambda pid, program="llama-server": calls.append((pid, program))):
            self.start_engine()
            for _ in range(200):
                if calls:
                    break
                time.sleep(0.05)
            pid = self.app.transcribe.proc.pid
        self.assertTrue(calls, "the Guard was never asked")
        self.assertEqual(set(calls), {(pid, "transcribe engine")})


class TestSpeechApi(UiBase):
    """The Speech lab's comparison: GET /api/speech and the POSTs /api/speech/start, /feed?session=ID (raw PCM16) and
    /finish?session=ID, over both real fake programs: tests/fake_whisper_server.py (behind a shim that WHISPER_SERVER
    names, recording every request) and tests/fake_transcribe_engine.py (the engine's command hook). PATH, OS and
    environment are pinned (rule 2)."""

    PART = b"\x01\x00" * 8000           # 0.5 s of PCM16 mono 16 kHz
    raw_post = TestOcrApi.raw_post
    POSTS = ("/api/speech/start", "/api/speech/feed?session=abc", "/api/speech/finish?session=abc")

    def setUp(self):
        super().setUp()
        import engines
        import test_transcribe_engine as tte
        from fakes import make_fake_program
        self.make_fake_program = make_fake_program
        self.bin = self.tmp / "proj" / "bin"
        self.bin.mkdir(parents=True)
        self.app.bin_dir = self.bin
        environ = {k: v for k, v in os.environ.items() if k not in ("WHISPER_SERVER", "PATH")}
        environ["PATH"] = str(self.tmp / "nothing-here")
        # As in TestWhisperApi: the project's bin/whisper is this test's bin, never the checkout's (rule 2).
        import hardware
        for patcher in (unittest.mock.patch.dict(os.environ, environ, clear=True),
                        unittest.mock.patch.object(hardware, "ROOT", self.bin.parent)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app.whisper.base_port = free_port()
        self.app.whisper.watch_every = 0.05
        self.addCleanup(self.app.whisper.stop)
        self.models = ms.models_dir()
        self.models.mkdir(parents=True, exist_ok=True)
        self.record = self.tmp / "whisper-record.jsonl"
        env_root = self.tmp / "engines-env"
        python = engines.env_python("transcribe", env_root, windows=False)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")
        eng = self.app.transcribe
        eng._system, eng.environ, eng.env_root = "Linux", tte.pinned_environ(), env_root
        eng.model_dir, eng.base_port = self.tmp / "models-engines", free_port()
        eng.command = lambda port: [sys.executable, str(tte.FAKE), "--port", str(port)]
        self.addCleanup(eng.stop)

    def start_whisper(self, *knobs):
        shim_dir = self.bin / "whisper"
        shim_dir.mkdir(parents=True, exist_ok=True)
        shim = self.make_fake_program(shim_dir, "whisper-server", HERE / "fake_whisper_server.py",
                                      "--record", str(self.record), *knobs)
        os.environ["WHISPER_SERVER"] = str(shim)
        (self.models / "ggml-tiny.en.bin").write_bytes(b"lmgg" + bytes(range(256)) * 4)
        self.assertEqual(self.post("/api/whisper/start", {"model": "ggml-tiny.en.bin"})[0], 202)
        for _ in range(400):
            if self.get_json("/api/whisper")["server"]["state"] in ("running", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(self.app.whisper.status()["state"], "running", self.app.whisper.status())

    def start_transcribe(self):
        self.assertEqual(self.post("/api/transcribe/start", {})[0], 202)
        for _ in range(300):
            if self.get_json("/api/transcribe")["state"] in ("running", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(self.app.transcribe.status()["state"], "running", self.app.transcribe.status())

    def start_both(self, *whisper_knobs):
        self.start_whisper(*whisper_knobs)
        self.start_transcribe()

    def begin(self, engines=("whisper.cpp", "transcribe.cpp")):
        status, body = self.post("/api/speech/start", {"engines": list(engines)})
        self.assertEqual(status, 200, body)
        return body["session"]

    def feed(self, sid, part=None):
        status, body = self.raw_post(f"/api/speech/feed?session={sid}", part or self.PART)
        self.assertEqual(status, 200, body)
        return body

    def whisper_windows(self):
        rows = [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]
        return [r["file_bytes"] for r in rows if r["method"] == "POST" and r["path"] == "/inference"]

    # --- the routes ---
    def test_the_status_needs_no_token_and_lists_the_engines(self):
        s = self.get_json("/api/speech")
        self.assertEqual({e["name"]: e["running"] for e in s["engines"]}, {"whisper.cpp": False, "transcribe.cpp": False})
        self.assertIsNone(s["session"])
        self.assertEqual(self.call("GET", "/api/speech", host="evil.example:80", headers={"X-LP-Token": self.app.token})[0], 403)

    def test_every_speech_post_is_a_token_route_and_the_feed_is_raw_with_its_own_limit(self):
        for path in self.POSTS:
            self.assertIs(ui_server.ROUTES[("POST", path.split("?")[0])].token, True, path)
        self.assertIs(ui_server.ROUTES[("GET", "/api/speech")].token, True)
        route = ui_server.ROUTES[("POST", "/api/speech/feed")]
        self.assertTrue(route.raw)
        self.assertGreaterEqual(route.limit[0], 32000)
        self.assertLess(route.limit[0], 64 * 1024)

    def test_every_speech_post_needs_the_token_host_and_origin_and_reads_the_body_first(self):
        small = json.dumps({"pad": "x" * 3000}).encode()
        for path in self.POSTS:
            data = self.PART * 3 if "/feed" in path else small
            with self.subTest(path=path):
                self.assertEqual(self.raw_post(path, data, token=False)[0], 403)
                self.assertEqual(self.raw_post(path, data, token=False, headers={"X-LP-Token": "wrong"})[0], 403)
                self.assertEqual(self.raw_post(path, data, host="evil.example:80")[0], 403)
                self.assertEqual(self.raw_post(path, data, headers={"Origin": "http://evil.example"})[0], 403)
                self.assertEqual(self.post(path, {}, token=False)[0], 403)
        self.assertIsNone(self.app.speech.session)

    def test_a_part_over_the_limit_is_413_in_words_and_the_body_is_read_first(self):
        big = b"\0" * (40 * 1024)
        status, data = self.raw_post("/api/speech/feed?session=abc", big)
        self.assertEqual(status, 413)
        self.assertIn("1 second", data["error"])
        self.assertEqual(self.raw_post("/api/speech/feed?session=abc", big, token=False)[0], 403)

    def test_a_bad_or_unknown_session_and_bad_parts_are_words(self):
        for path in ("/api/speech/feed?session=a%20b", "/api/speech/feed", "/api/speech/feed?session=" + "a" * 65):
            with self.subTest(path=path):
                status, data = self.raw_post(path, self.PART)
                self.assertEqual(status, 400)
                self.assertIn("session id", data["error"])
        self.assertEqual(self.raw_post("/api/speech/feed?session=nosuch", self.PART)[0], 404)
        self.assertEqual(self.post("/api/speech/finish?session=nosuch", {})[0], 404)
        self.assertEqual(self.post("/api/speech/finish?session=a%20b", {})[0], 400)

    def test_an_engine_that_is_not_running_is_refused_in_words(self):
        self.start_transcribe()
        status, data = self.post("/api/speech/start", {"engines": ["whisper.cpp", "transcribe.cpp"]})
        self.assertEqual(status, 409)
        self.assertIn("whisper.cpp is not running", data["error"])
        self.assertIn("Start it", data["error"])
        self.assertEqual(self.post("/api/speech/start", {"engines": "whisper.cpp"})[0], 400)
        self.assertEqual(self.post("/api/speech/start", {})[0], 400)

    # --- end to end ---
    def test_both_engines_hear_the_same_audio_and_the_text_grows(self):
        import speech_audio
        self.start_both()
        sid = self.begin()
        parts = [speech_audio.speech_like(0.5, seed=i) for i in range(14)]          # 7 s
        reports = [self.feed(sid, p) for p in parts]
        first, last = reports[0]["engines"], reports[-1]["engines"]
        self.assertEqual(first["transcribe.cpp"]["text"], "w1")
        self.assertEqual(last["transcribe.cpp"]["text"], "w1 w2 w3 w4 w5 w6 w7 w8 w9 w10 w11 w12 w13 w14")
        self.assertEqual(first["whisper.cpp"]["text"], "one")
        self.assertEqual(last["whisper.cpp"]["text"], "one two three four five six seven eight nine ten",
                         "a window of 5 s is 10 words")
        sizes = self.whisper_windows()
        self.assertEqual(len(sizes), 14, "once per 0.5 s part")
        self.assertEqual(sizes[:3], [44 + 16000 * k for k in (1, 2, 3)])
        self.assertEqual(max(sizes), 44 + 5 * 32000, "never a window over 5 s")
        for engine in last.values():
            self.assertEqual((engine["state"], engine["audio_ms"]), ("ok", 7000))
            self.assertGreaterEqual(engine["work_ms"], 0)
        for name in ("whisper.cpp", "transcribe.cpp"):
            self.assertIsNotNone(first[name]["first_word_ms"])
            self.assertEqual({r["engines"][name]["first_word_ms"] for r in reports}, {first[name]["first_word_ms"]},
                             "first_word_ms is set once and never changes")
        status, final = self.post(f"/api/speech/finish?session={sid}", {})
        self.assertEqual(status, 200)
        self.assertTrue(final["final"])
        self.assertEqual(final["engines"]["transcribe.cpp"]["text"], last["transcribe.cpp"]["text"])
        self.assertEqual(len(self.whisper_windows()), 15, "one last pass")
        self.assertIsNone(self.get_json("/api/speech")["session"])
        self.assertEqual(self.raw_post(f"/api/speech/feed?session={sid}", self.PART)[0], 404)

    def test_a_second_start_while_one_is_open_is_409(self):
        self.start_both()
        sid = self.begin()
        status, data = self.post("/api/speech/start", {"engines": ["whisper.cpp"]})
        self.assertEqual(status, 409)
        self.assertIn("already open", data["error"])
        self.assertEqual(self.get_json("/api/speech")["session"]["session"], sid)

    def test_a_slow_whisper_is_busy_and_transcribe_text_still_comes(self):
        self.start_both("--delay", "1.5")
        self.app.speech.read_timeout = 0.3
        sid = self.begin()
        report = self.feed(sid)["engines"]
        self.assertEqual(report["whisper.cpp"]["state"], "busy")
        self.assertEqual((report["transcribe.cpp"]["state"], report["transcribe.cpp"]["text"]), ("ok", "w1"))
        self.assertEqual(self.feed(sid)["engines"]["transcribe.cpp"]["text"], "w1 w2")
        self.app.speech.finish_timeout = 10
        self.assertEqual(self.post(f"/api/speech/finish?session={sid}", {})[0], 200)

    def test_a_failing_whisper_is_failed_in_words_while_transcribe_goes_on(self):
        self.start_both("--fail-inference")
        sid = self.begin()
        report = self.feed(sid)["engines"]
        self.assertEqual(report["whisper.cpp"]["state"], "failed")
        self.assertIn("whisper.cpp:", report["whisper.cpp"]["error"])
        self.assertIn("500", report["whisper.cpp"]["error"])
        self.assertEqual(report["transcribe.cpp"]["state"], "ok")
        self.assertEqual(self.feed(sid)["engines"]["transcribe.cpp"]["text"], "w1 w2")
        self.assertEqual(self.post(f"/api/speech/finish?session={sid}", {})[0], 200)

    def test_a_part_of_the_wrong_size_is_400_in_words(self):
        self.start_both()
        sid = self.begin()
        for bad in (b"\x01" * 15, b"\x00\x00" * 16001):
            status, data = self.raw_post(f"/api/speech/feed?session={sid}", bad)
            self.assertEqual(status, 400)
            self.assertIn("error", data)
        self.assertEqual(self.get_json("/api/speech")["session"]["audio_ms"], 0)

    def test_stopping_whisper_ends_a_joint_recording_and_releases_transcribe(self):
        self.start_both()
        old = self.begin()
        self.assertEqual(self.post("/api/whisper/stop", {})[0], 200)
        self.assertIsNone(self.app.speech.status()["session"])
        new = self.begin(["transcribe.cpp"])
        self.assertEqual(self.raw_post(f"/api/speech/feed?session={old}", self.PART)[0], 404)
        self.assertEqual(self.post(f"/api/speech/finish?session={old}", {})[0], 404)
        self.assertEqual(self.feed(new)["audio_ms"], 500)

    def test_stopping_transcribe_spares_whisper_only_recordings(self):
        self.start_both()
        self.begin()
        self.assertEqual(self.post("/api/transcribe/stop", {})[0], 200)
        self.assertIsNone(self.app.speech.status()["session"])
        new = self.begin(["whisper.cpp"])
        self.assertEqual(self.post("/api/transcribe/stop", {})[0], 200)
        self.assertEqual(self.feed(new)["audio_ms"], 500)

    def test_closing_the_setup_server_leaves_no_session_to_resume(self):
        self.start_both()
        old = self.begin()
        self.app.close()
        self.assertEqual(self.app.transcribe.status()["state"], "stopped")
        self.assertIsNone(self.app.speech.status()["session"])
        self.assertEqual(self.app.speech.feed(old, self.PART)[0], 404)


class TestTopicModules(unittest.TestCase):
    """App is split into one mixin per topic (utils/setup_*.py), so no file grows without limit."""

    UTILS = HERE.parent / "utils"
    TOPICS = ("setup_chat", "setup_common", "setup_guard", "setup_models", "setup_speech")

    def tree(self, name):
        return ast.parse((self.UTILS / f"{name}.py").read_text(encoding="utf-8"))

    def lines(self, name):
        return len((self.UTILS / f"{name}.py").read_text(encoding="utf-8").splitlines())

    def test_the_topic_modules_and_the_server_stay_small(self):
        self.assertEqual(sorted(p.stem for p in self.UTILS.glob("setup_*.py")), list(self.TOPICS))
        for name in self.TOPICS:
            with self.subTest(module=name):
                self.assertLessEqual(self.lines(name), 600)
        self.assertLessEqual(self.lines("ui_server"), 1100)

    def test_no_method_is_defined_in_two_of_apps_classes(self):
        owners = {}
        for cls in ui_server.App.__mro__[:-1]:
            tree = self.tree(cls.__module__)
            body = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls.__name__).body
            for name in {n.name for n in body if isinstance(n, ast.FunctionDef)}:
                owners.setdefault(name, []).append(cls.__name__)
        self.assertEqual({k: v for k, v in owners.items() if len(v) > 1}, {})
        self.assertEqual(len(ui_server.App.__mro__), 6, "App, its four topics and object")

    def test_no_topic_imports_the_server(self):
        for name in self.TOPICS:
            with self.subTest(module=name):
                imported = set()
                for node in ast.walk(self.tree(name)):
                    if isinstance(node, ast.Import):
                        imported.update(a.name for a in node.names)
                    elif isinstance(node, ast.ImportFrom):
                        imported.add(node.module)
                self.assertNotIn("ui_server", imported)


if __name__ == "__main__":
    unittest.main()
