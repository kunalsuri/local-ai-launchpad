"""Tests for utils/openwebui.py: install, start, stop and connect Open WebUI (https://openwebui.com/) to the guarded
llama-server address, from the setup page.

Open WebUI here is tests/fake_open_webui.py, a real process on a real localhost port (rule 2: no network, no pip, no
Docker, nothing installed on the machine running the tests). Install steps are checked as the argument lists they would
run, through an injected `run`, never executed.
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import openwebui as ow  # noqa: E402

FAKE = [sys.executable, str(HERE / "fake_open_webui.py")]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def found(*names):
    return lambda n: ("/usr/bin/" + n) if n in names else ""


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / ".openwebui"
        self.addCleanup(shutil.rmtree, self.root.parent, True)

    def make(self, **kw):
        kw.setdefault("which", found())
        kw.setdefault("system", "Linux")
        return ow.OpenWebUI(root=self.root, **kw)

    def wait(self, o, *states, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if o.status()["state"] in states:
                return o.status()
            time.sleep(0.1)
        self.fail(f"never reached {states}: {o.status()}")


class TestMethods(Base):
    def test_uv_is_offered_only_when_uv_was_found_and_says_what_is_missing_otherwise(self):
        have = {m["id"]: m for m in self.make(which=found("uv")).methods(guarded=True)}
        self.assertTrue(have["uv"]["available"])
        none = {m["id"]: m for m in self.make().methods(guarded=True)}
        self.assertFalse(none["uv"]["available"])
        self.assertIn("uv was not found", none["uv"]["why"])
        self.assertEqual(none["uv"]["steps"], [], "rule 3: no command shown for a program that is missing")

    def test_pip_needs_python_3_11_or_3_12(self):
        ok = {m["id"]: m for m in self.make(which=found("python3.12")).methods(guarded=True)}
        self.assertTrue(ok["pip"]["available"])
        no = {m["id"]: m for m in self.make(which=found("python3")).methods(guarded=True)}
        self.assertFalse(no["pip"]["available"])
        self.assertIn("3.11", no["pip"]["why"])

    def test_docker_is_not_offered_while_the_guard_is_on_and_the_reason_is_plain(self):
        m = {x["id"]: x for x in self.make(which=found("docker")).methods(guarded=True)}["docker"]
        self.assertFalse(m["available"])
        self.assertIn("guard", m["why"].lower())

    def test_docker_without_the_guard_is_available_but_marked_unwatched(self):
        m = {x["id"]: x for x in self.make(which=found("docker")).methods(guarded=False)}["docker"]
        self.assertTrue(m["available"])
        self.assertIn("not watched", m["why"].lower())

    def test_every_step_is_an_argument_list_inside_the_project_folder(self):
        m = {x["id"]: x for x in self.make(which=found("uv")).methods(guarded=True)}["uv"]
        self.assertTrue(m["steps"])
        for step in m["steps"]:
            self.assertIsInstance(step, list)
            self.assertTrue(all(isinstance(a, str) for a in step))
        flat = " ".join(" ".join(s) for s in m["steps"])
        self.assertIn(str(self.root), flat, "the environment lives in .openwebui, not in the user's Python")
        self.assertIn("open-webui", flat)


class TestEnvironment(Base):
    def test_chats_go_through_the_guard_and_nothing_phones_home(self):
        env = self.make().env(guard_port=8091, key="sk-local")
        self.assertEqual(env["OPENAI_API_BASE_URL"], "http://127.0.0.1:8091/v1")
        self.assertEqual(env["OPENAI_API_KEY"], "sk-local")
        self.assertEqual(env["ENABLE_OLLAMA_API"], "false")
        self.assertEqual(env["ANONYMIZED_TELEMETRY"], "false")
        self.assertEqual(env["SCARF_NO_ANALYTICS"], "true")
        self.assertEqual(env["DO_NOT_TRACK"], "true")
        self.assertEqual(Path(env["DATA_DIR"]).parent.resolve(), self.root.resolve())
        self.assertNotIn("WEBUI_AUTH", env, "sign-in stays on: it is Open WebUI's default and launchpad does not switch it off")

    def test_no_guard_means_no_base_url_is_invented(self):
        self.assertNotIn("OPENAI_API_BASE_URL", self.make().env(guard_port=0, key="sk-local"))


class TestCommand(Base):
    def test_listens_on_this_computer_only_whatever_the_caller_asks(self):
        o = self.make(launcher=["open-webui"])
        argv = o.command(3000)
        self.assertEqual(argv, ["open-webui", "serve", "--host", "127.0.0.1", "--port", "3000"])
        with self.assertRaises(ValueError):
            o.command(3000, host="0.0.0.0")

    def test_a_port_outside_the_range_is_refused(self):
        for bad in (0, -1, 70000, "3000; rm -rf", None):
            with self.subTest(port=bad):
                with self.assertRaises(ValueError):
                    self.make(launcher=["open-webui"]).command(bad)


class TestLifecycle(Base):
    def make_fake(self):
        return self.make(launcher=FAKE)

    def test_not_installed_says_so_and_starts_nothing(self):
        o = self.make()                                  # no launcher, no open-webui in the project folder
        code, body = o.start(free_port(), guard_port=8091, key="k")
        self.assertEqual(code, 409)
        self.assertIn("not installed", body["error"].lower())
        self.assertEqual(o.status()["state"], "idle")

    def test_start_reaches_running_and_is_connected_to_the_guard(self):
        o = self.make_fake()
        self.addCleanup(o.stop)
        port = free_port()
        code, _ = o.start(port, guard_port=8091, key="sk-local")
        self.assertEqual(code, 202)
        st = self.wait(o, "running")
        self.assertEqual(st["url"], f"http://127.0.0.1:{port}")
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/api/config")
        cfg = json.loads(c.getresponse().read())
        self.assertEqual(cfg["openai_api_base_url"], "http://127.0.0.1:8091/v1")
        self.assertFalse(cfg["ollama"])

    def test_the_key_is_never_in_the_status_or_the_log(self):
        o = self.make_fake()
        self.addCleanup(o.stop)
        o.start(free_port(), guard_port=8091, key="sk-super-secret-value")
        st = self.wait(o, "running")
        self.assertNotIn("sk-super-secret-value", json.dumps(st))

    def test_a_second_start_while_running_is_refused(self):
        o = self.make_fake()
        self.addCleanup(o.stop)
        o.start(free_port(), guard_port=8091, key="k")
        self.wait(o, "starting", "running")
        code, body = o.start(free_port(), guard_port=8091, key="k")
        self.assertEqual(code, 409)
        self.assertIn("already", body["error"].lower())

    def test_stop_ends_only_the_process_it_started(self):
        o = self.make_fake()
        port = free_port()
        o.start(port, guard_port=8091, key="k")
        self.wait(o, "running")
        o.stop()
        self.assertEqual(o.status()["state"], "idle")
        import chat_server
        self.assertFalse(chat_server.port_in_use(port), "the process is gone and its port is free again")
        self.assertEqual(o.stop()["state"], "idle", "stopping twice is harmless")

    def test_a_busy_port_is_never_taken_over_and_names_the_next_free_one(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            port = s.getsockname()[1]
            code, body = self.make_fake().start(port, guard_port=8091, key="k")
        self.assertEqual(code, 409)
        self.assertIn(str(port), body["error"])
        self.assertIn("free_port", body)

    def test_a_program_that_exits_at_once_ends_in_error_with_its_last_lines(self):
        old = os.environ.get("FAKE_OWUI_EXIT")
        os.environ["FAKE_OWUI_EXIT"] = "3"
        self.addCleanup(lambda: os.environ.pop("FAKE_OWUI_EXIT", None) if old is None else os.environ.update(FAKE_OWUI_EXIT=old))
        o = self.make_fake()
        o.start(free_port(), guard_port=8091, key="k")
        st = self.wait(o, "error")
        self.assertIn("could not start", " ".join(st["log"]))

    def test_it_never_passes_a_host_but_loopback(self):
        o = self.make_fake()
        self.addCleanup(o.stop)
        o.start(free_port(), guard_port=8091, key="k")
        st = self.wait(o, "running")
        line = next(x for x in st["log"] if x.startswith("fake open-webui:"))
        argv = json.loads(line.split(": ", 1)[1])["argv"]
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")


class TestInstall(Base):
    def test_runs_each_step_in_order_and_stops_at_the_first_failure(self):
        ran = []

        def run(argv, timeout=0):
            ran.append(argv)
            return ("boom" if len(ran) == 2 else "ok"), (1 if len(ran) == 2 else 0)
        o = self.make(which=found("uv"), run=run)
        out = o.install("uv")
        self.assertEqual(len(ran), 2)
        self.assertFalse(out["ok"])
        self.assertIn("boom", out["error"])

    def test_an_unavailable_method_is_refused_without_running_anything(self):
        ran = []
        o = self.make(run=lambda argv, timeout=0: ran.append(argv) or ("", 0))
        out = o.install("uv")
        self.assertFalse(out["ok"])
        self.assertEqual(ran, [])

    def test_an_unknown_method_is_refused(self):
        self.assertFalse(self.make().install("curl | sh")["ok"])


if __name__ == "__main__":
    unittest.main()
