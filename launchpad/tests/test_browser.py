"""The setup page in a real browser (tests/browser/browser_check.js, Chromium via Playwright).

The fake-DOM harness (page_harness.js) tests behaviour; this tests what only a browser can show: layout at phone,
tablet and desktop widths in light and dark, script errors, words like "null" leaking onto the page, buttons without
a name, tap targets, the clipboard and real browser history.

The server is the real one, on a random localhost port, with a fake computer: pinned hardware and PATH, a seeded
New models snapshot, a fake downloader and no network. Needs Node and Playwright (`npm ci && npx playwright install chromium`);
skipped with that reason otherwise. CI runs it on Linux, macOS and Windows (the `browser` job).
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "utils"))
sys.path.insert(0, str(HERE))
import hub  # noqa: E402
import model_setup as ms  # noqa: E402
import test_ui_server as tui  # noqa: E402  (module import: its test classes are not collected twice)
from fakes import free_port, FakeProbe  # noqa: E402


def node_env() -> dict:
    """Find Playwright in this project's node_modules (npm ci) or, failing that, in the global npm folder."""
    env = dict(os.environ)
    npm = shutil.which("npm")
    if npm and not (ROOT / "node_modules" / "playwright").is_dir():
        try:
            root = subprocess.run([npm, "root", "-g"], capture_output=True, text=True, timeout=30).stdout.strip()
            env["NODE_PATH"] = os.pathsep.join(p for p in (root, env.get("NODE_PATH", "")) if p)
        except (OSError, subprocess.SubprocessError):
            pass
    return env


def playwright_ready() -> bool:
    if not shutil.which("node"):
        return False
    probe = "const {chromium}=require('playwright');chromium.launch().then(b=>b.close()).then(()=>process.exit(0),()=>process.exit(1))"
    try:
        return subprocess.run(["node", "-e", probe], cwd=str(ROOT), env=node_env(), capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def signed_env(app, env: "dict | None" = None) -> dict:
    """node_env() with what a check needs to get past the page token: the token itself and a fresh one-time code."""
    return dict(env or node_env(), LP_PAGE_TOKEN=app.token,
                LP_PAGE_CODE=tui.ui_server.make_code(app.launch_secret, app.follow.setup_port))


READY = playwright_ready()
# One skip for every real-browser class, so test_harness counts it once (the "no playwright" reason).
NEEDS_BROWSER = unittest.skipUnless(READY, "needs node + playwright with chromium: npm ci && npx playwright install chromium")


@NEEDS_BROWSER
class TestBrowser(tui.UiBase):
    def setUp(self):
        super().setUp()
        radar = self.tmp / "radar"
        import barometer_fixture
        barometer_fixture.make_view(radar, ollama=True)            # a saved snapshot for the New models page (no refresh is clicked)
        # A long models folder with no place to wrap, as Windows gives (C:\Users\RUNNER~1\AppData\Local\Temp\...):
        # My models once scrolled sideways on phones there, and only there, because the Linux temp path is short.
        models = self.tmp / ("models" + "x" * 70)
        for p in (unittest.mock.patch.dict(os.environ, {"LP_RADAR_DIR": str(radar), "MODELS_DIR": str(models)}),
                  unittest.mock.patch.object(hub, "http_json", return_value=None),   # offline: every Hub read fails the way it does with no network
                  unittest.mock.patch.object(ms, "find_llama_server", return_value="")):
            p.start()
            self.addCleanup(p.stop)
        # A Linux machine with curl and Homebrew; Ollama installed and on PATH; llama.cpp missing.
        self.app.probe = FakeProbe("Linux", files=["/usr/bin/ollama"], path={
            "curl": "/usr/bin/curl", "brew": "/home/linuxbrew/.linuxbrew/bin/brew", "ollama": "/usr/bin/ollama"},
            output={"/usr/bin/ollama": "ollama version is 0.5.1"})

    def test_details_visibility_in_a_real_browser(self):
        done = subprocess.run(["node", str(HERE / "browser" / "browser_check.js"), str(self.port), "details"], cwd=str(ROOT),
                              env=signed_env(self.app), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_layout_rendering_and_flows_in_a_real_browser(self):
        done = subprocess.run(["node", str(HERE / "browser" / "browser_check.js"), str(self.port)], cwd=str(ROOT), env=signed_env(self.app),
                              capture_output=True, text=True, timeout=600)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(rows), 64, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_library_in_a_real_browser(self):
        import test_chat_server as tcs
        drive = self.tmp.resolve() / "Travel SSD 日本"
        drive.mkdir()
        model = drive / "Llama-3B-Q4_K_M.gguf"
        shutil.copy(HERE / "fixtures" / "llama-shape.gguf", model)
        self.app.chat.find_server = lambda: list(tcs.SERVER)
        self.addCleanup(self.app.chat.stop)
        with unittest.mock.patch.dict(os.environ, {"PORT": str(tcs.free_port()), "EXTRA_ARGS": ""}), \
                unittest.mock.patch.object(ms, "find_llama_server", return_value=tcs.FAKE):
            done = subprocess.run(["node", str(HERE / "browser" / "browser_check.js"), str(self.port), "library", str(drive)],
                                  cwd=str(ROOT), env=signed_env(self.app), capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(model.exists())

    def test_start_chatting_in_a_real_browser(self):
        """With llama-server found (the fake one, on a free port): Start the Model, open the chat link, Stop, then Home
        shows the stopped model ready to run (the download carries a readable header for that)."""
        self.readable_downloads = True
        import test_chat_server as tcs
        env = unittest.mock.patch.dict(os.environ, {"PORT": str(tcs.free_port()), "EXTRA_ARGS": ""})
        found = unittest.mock.patch.object(ms, "find_llama_server", return_value=tcs.FAKE)
        for p in (env, found):
            p.start()
            self.addCleanup(p.stop)
        self.app.chat.find_server = lambda: list(tcs.SERVER)
        self.addCleanup(self.app.chat.stop)
        done = subprocess.run(["node", str(HERE / "browser" / "browser_check.js"), str(self.port), "chat"], cwd=str(ROOT), env=signed_env(self.app),
                              capture_output=True, text=True, timeout=600)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertEqual(len(rows), 2, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))

    def test_tasks_page_in_a_real_browser(self):
        """ui/tasks/index.html (Summarize, Explain code, Rewrite) against a stand-in for llama-server's /v1 API."""
        done = subprocess.run(["node", str(HERE / "browser" / "tasks_check.js"), str(ROOT / "ui" / "tasks" / "index.html")],
                              cwd=str(ROOT), env=node_env(), capture_output=True, text=True, timeout=300)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(rows), 11, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)


@NEEDS_BROWSER
class TestSharedLook(unittest.TestCase):
    def test_the_nine_pages_share_accent_font_button_height_and_header(self):
        """tests/browser/shared_check.js: one source (ui/_shared/) means one look, in light and in dark."""
        done = subprocess.run(["node", str(HERE / "browser" / "shared_check.js"), str(ROOT / "ui")],
                              cwd=str(ROOT), env=node_env(), capture_output=True, text=True, timeout=300)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(rows), 16, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)


def run_page_check(script: str, page: str, *mode: str) -> "tuple[list, subprocess.CompletedProcess]":
    done = subprocess.run(["node", str(HERE / "browser" / script), str(ROOT / "ui" / page / "index.html"), *mode],
                          cwd=str(ROOT), env=node_env(), capture_output=True, text=True, timeout=300)
    rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
    return rows, done


@NEEDS_BROWSER
class TestPageHistoryAndFiles(unittest.TestCase):
    """History (Translation and Tasks) and Open file (Tasks), in real Chromium against a stand-in llama-server."""

    def check_rows(self, rows, done, minimum):
        self.assertGreaterEqual(len(rows), minimum, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_tasks_history_in_a_real_browser(self):
        rows, done = run_page_check("tasks_check.js", "tasks", "history")
        self.check_rows(rows, done, 19)

    def test_tasks_open_file_in_a_real_browser(self):
        rows, done = run_page_check("tasks_check.js", "tasks", "file")
        self.check_rows(rows, done, 17)

    def test_translation_history_in_a_real_browser(self):
        rows, done = run_page_check("translation_check.js", "translation")
        self.check_rows(rows, done, 27)


@NEEDS_BROWSER
class TestDecisionsPage(unittest.TestCase):
    """ui/decisions/index.html in real Chromium (tests/browser/decisions_check.js), against a stand-in for POST /v1/systemone that
    answers with the example of llama.cpp's README: the answers drawn with bars, an error in words, the layout at phone,
    tablet and desktop widths in light and dark, no script errors."""

    def test_decisions_page_in_a_real_browser(self):
        rows, done = run_page_check("decisions_check.js", "decisions")
        self.assertGreaterEqual(len(rows), 10, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)


@NEEDS_BROWSER
class TestOcrPage(unittest.TestCase):
    """ui/ocr/index.html in real Chromium (tests/browser/ocr_check.js). Every request is answered by the script, like the tasks page:
    the page at /ocr and a stand-in for the setup server's /api/state and /api/ocr*. No engine or server is started."""

    def test_ocr_page_in_a_real_browser(self):
        done = subprocess.run(["node", str(HERE / "browser" / "ocr_check.js"), str(ROOT / "ui" / "ocr" / "index.html")], cwd=str(ROOT), env=node_env(),
                              capture_output=True, text=True, timeout=300)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(rows), 60, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)


@NEEDS_BROWSER
class TestOcrEndToEnd(tui.UiBase):
    """tests/browser/ocr_e2e_check.js: the setup page's OCR tab, the real /ocr page under the real server's policy, Start (a real
    process: tests/fake_ocr_engine.py in place of the engine), a read through /api/ocr/read, Stop. Nothing stood in."""

    def setUp(self):
        super().setUp()
        import engines
        import ocr_engine
        import test_ocr_engine as toe
        env_root = self.tmp / "engines-env"
        python = engines.env_python("ocria", env_root, windows=False)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")                                         # "set up": the engine's own Python is there
        models = self.tmp / "models-engines"
        (models / ocr_engine.MODEL_FOLDER).mkdir(parents=True)          # and its model
        self.app.ocr = ocr_engine.OcrEngine(
            system="Linux", environ=toe.pinned_environ(), env_root=env_root, model_dir=models,
            base_port=free_port(),
            command=lambda port: [sys.executable, str(toe.FAKE), "--port", str(port)])
        self.addCleanup(self.app.ocr.stop)

    def test_ocr_tab_start_read_stop_against_the_real_server(self):
        done = subprocess.run(["node", str(HERE / "browser" / "ocr_e2e_check.js"), str(self.port)], cwd=str(ROOT), env=signed_env(self.app),
                              capture_output=True, text=True, timeout=300)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertEqual(len(rows), 7, done.stdout + done.stderr)
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.app.ocr.status()["state"], "stopped")


@NEEDS_BROWSER
class TestBlindTestEndToEnd(tui.UiBase):
    """tests/browser/blind_test_check.js: Labs, the real /blind-test page under the real server's policy, two models as real
    processes (tests/fake_llama_server.py), the votes, the reveal, the scoreboard and its clear question."""

    def setUp(self):
        super().setUp()
        import test_chat_server as tcs
        from test_gguf import gguf_with_arch
        answers = {"alpha.gguf": {"text": "ANSWER-ONE", "tps": 11.5}, "beta.gguf": {"text": "ANSWER-TWO", "tps": 22.5}}
        env = {"PORT": str(tcs.free_port()), "EXTRA_ARGS": "", "FAKE_LLAMA_MODELS": json.dumps(answers), "FAKE_LLAMA_REPLY_S": "0.5"}
        patcher = unittest.mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app.chat.find_server = lambda: list(tcs.SERVER)
        folder = tui.ms.models_dir()
        folder.mkdir(parents=True, exist_ok=True)
        for name in answers:
            (folder / name).write_bytes(gguf_with_arch("llama"))        # a header the page accepts as a model
        self.addCleanup(self.app.blind_stop)

    def test_the_whole_blind_test_in_a_real_browser(self):
        done = subprocess.run(["node", str(HERE / "browser" / "blind_test_check.js"), str(self.port)], cwd=str(ROOT), env=signed_env(self.app),
                              capture_output=True, text=True, encoding="utf-8", timeout=300)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertEqual(len(rows), 12, done.stdout + done.stderr)
        self.assertEqual([f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]], [])
        self.assertEqual(done.returncode, 0, done.stderr)


@NEEDS_BROWSER
class TestSpeechPage(tui.UiBase):
    """tests/browser/speech_check.js: the Speech lab in real Chromium with a fake microphone (--use-fake-device-for-media-stream),
    against the real setup server and real processes: tests/fake_whisper_server.py behind a whisper-server shim (WHISPER_SERVER
    names it) and tests/fake_transcribe_engine.py as the engine. It also reports whether /speech on 127.0.0.1 is a secure
    context and whether getUserMedia works there. PATH, OS and environment are pinned (rule 2)."""

    def setUp(self):
        super().setUp()
        import engines
        import test_transcribe_engine as tte
        from fakes import make_fake_program
        self.node, self.node_env = shutil.which("node"), node_env()          # found before PATH is pinned below
        bin_dir = self.tmp / "proj" / "bin"
        (bin_dir / "whisper").mkdir(parents=True)
        self.app.bin_dir = bin_dir
        shim = make_fake_program(bin_dir / "whisper", "whisper-server", HERE / "fake_whisper_server.py")
        environ = {k: v for k, v in os.environ.items() if k not in ("WHISPER_SERVER", "PATH")}
        environ.update({"PATH": str(self.tmp / "nothing-here"), "WHISPER_SERVER": str(shim)})
        patcher = unittest.mock.patch.dict(os.environ, environ, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app.whisper.base_port = free_port()
        self.app.whisper.watch_every = 0.05
        self.addCleanup(self.app.whisper.stop)
        models = ms.models_dir()
        models.mkdir(parents=True, exist_ok=True)
        (models / "ggml-tiny.en.bin").write_bytes(b"lmgg" + bytes(range(256)) * 4)       # a file that passes whisper's magic check
        env_root = self.tmp / "engines-env"
        python = engines.env_python("transcribe", env_root, windows=False)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")                                                          # "set up": the engine's own Python is there
        eng = self.app.transcribe
        eng._system, eng.environ, eng.env_root = "Linux", tte.pinned_environ(), env_root
        eng.model_dir, eng.base_port = self.tmp / "models-engines", free_port()
        eng.command = lambda port: [sys.executable, str(tte.FAKE), "--port", str(port)]
        self.addCleanup(eng.stop)
        manifest, _ = eng.manifest()
        (eng.model_dir / "transcribe").mkdir(parents=True)                               # and its model, so Start is offered
        (eng.model_dir / "transcribe" / manifest["model"]["files"][0]["name"]).write_bytes(b"gguf")

    def test_speech_lab_records_through_both_real_engines_in_a_real_browser(self):
        done = subprocess.run([self.node, str(HERE / "browser" / "speech_check.js"), str(self.port)], cwd=str(ROOT), env=signed_env(self.app, self.node_env),
                              capture_output=True, text=True, timeout=600)
        rows = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(rows), 30, done.stdout + done.stderr)
        for row in rows:
            if row["name"].startswith("FACT"):
                print(row["name"])                                  # the secure-context and getUserMedia answer, in the run's output
        failed = [f"{r['name']}: {r['detail']}" for r in rows if not r["ok"]]
        self.assertEqual(failed, [], "\n".join(failed))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(self.app.whisper.status()["state"], ("idle", "stopped"))
        self.assertEqual(self.app.transcribe.status()["state"], "stopped")


class TestBrowserRequired(unittest.TestCase):
    def test_ci_browser_job_cannot_pass_by_skipping(self):
        """The CI `browser` job sets LP_REQUIRE_BROWSER=1: there, a missing browser is a failure, not a skip."""
        if os.environ.get("LP_REQUIRE_BROWSER") == "1":
            self.assertTrue(READY, "LP_REQUIRE_BROWSER=1 but node/playwright/chromium is not usable")
