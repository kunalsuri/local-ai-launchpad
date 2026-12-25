"""Tests for utils/transcribe_engine.py: the setup server starts and stops the transcribe engine and passes the
stream calls (start, feed, finish) through to it.

The engine is tests/fake_transcribe_engine.py, a real process on a free localhost port, started by the module's
injectable command; its own Python is a placeholder file in a temporary folder. Rule 2: the OS, the environment and
the folders are pinned in each test.
"""
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import chat_server  # noqa: E402
import engines  # noqa: E402
import transcribe_engine  # noqa: E402
from fakes import free_port  # noqa: E402
from test_ocr_engine import take  # noqa: E402

FAKE = HERE / "fake_transcribe_engine.py"
HALF_SECOND = b"\x01\x00" * 8000          # 16000 bytes: one word of the fake's text


def pinned_environ(**extra) -> dict:
    env = dict(os.environ)
    env.update(extra)
    return env


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lp-transcribe-engine-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env_root = self.tmp / "engines-env"
        self.model_dir = self.tmp / "models-engines"

    def set_up_engine(self, system="Linux"):
        python = engines.env_python("transcribe", self.env_root, windows=system == "Windows")
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_bytes(b"")

    def make(self, *knobs, set_up=True, system="Linux", base_port=None, command=None, watch=None, watch_every=None):
        if set_up:
            self.set_up_engine(system)
        extra = {} if watch_every is None else {"watch_every": watch_every}
        eng = transcribe_engine.TranscribeEngine(
            system=system, environ=pinned_environ(), env_root=self.env_root, model_dir=self.model_dir,
            base_port=base_port or free_port(), watch=watch,
            command=command or (lambda port: [sys.executable, str(FAKE), "--port", str(port), *knobs]), **extra)
        self.addCleanup(eng.stop)
        return eng

    def wait(self, eng, *states, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            s = eng.status()
            if s["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(f"the engine never reached {states}: {eng.status()}")

    def running(self, *knobs, **kw):
        eng = self.make(*knobs, **kw)
        self.assertEqual(eng.start()[0], 202)
        self.wait(eng, "running")
        return eng


class TestStatus(Base):
    def test_not_set_up_shows_the_steps_for_the_os_and_the_pull_command(self):
        s = self.make(set_up=False, system="Windows").status()
        self.assertFalse(s["set_up"])
        self.assertEqual((s["engine"], s["state"], s["port"]), ("transcribe", "idle", None))
        self.assertIn("uv venv --managed-python --python 3.14 .engines\\transcribe", s["setup_steps"])
        self.assertTrue(s["pull_command"].endswith("server.py --pull"), s["pull_command"])
        s = self.make(set_up=False, system="Linux").status()
        self.assertIn("uv venv --managed-python --python 3.14 .engines/transcribe", s["setup_steps"])

    def test_the_licence_and_title_come_from_the_manifest(self):
        manifest, problems = engines.load(engines.ENGINES_DIR / "transcribe")
        self.assertEqual(problems, [])
        s = self.make().status()
        self.assertEqual(s["title"], manifest["title"])
        self.assertEqual(s["licence"], {k: manifest["licence"][k] for k in ("name", "url", "summary")})
        self.assertIn("OpenMDW", s["licence"]["name"])

    def test_the_model_is_installed_when_a_file_of_the_manifest_is_in_the_models_folder(self):
        eng = self.make()
        self.assertIs(eng.status()["model_installed"], False)
        folder = self.model_dir / "transcribe"
        folder.mkdir(parents=True)
        (folder / "something-else.gguf").write_bytes(b"x")
        self.assertIs(eng.status()["model_installed"], False, "only the pinned files count")
        manifest, _ = engines.load(engines.ENGINES_DIR / "transcribe")
        (folder / manifest["model"]["files"][1]["name"]).write_bytes(b"x")
        self.assertIs(eng.status()["model_installed"], True)

    def test_by_default_the_engine_runs_with_its_own_python_and_no_shell(self):
        self.set_up_engine()
        eng = transcribe_engine.TranscribeEngine(system="Linux", environ=pinned_environ(), env_root=self.env_root,
                                                 model_dir=self.model_dir)
        manifest, _ = engines.load(engines.ENGINES_DIR / "transcribe")
        self.assertEqual(eng.argv(8092), engines.serve_command(manifest, engines.ENGINES_DIR / "transcribe", 8092,
                                                               self.env_root, windows=False))
        self.assertEqual(eng.argv(8092)[0], str(self.env_root / "transcribe" / "bin" / "python"))
        self.assertEqual(transcribe_engine.DEFAULT_PORT, 8092)

    def test_the_child_gets_no_python_settings_of_the_project(self):
        eng = transcribe_engine.TranscribeEngine(
            environ=pinned_environ(PYTHONPATH="/x", PYTHONHOME="/y", VIRTUAL_ENV="/z", KEEP="1"))
        env = eng.child_env()
        for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            self.assertNotIn(name, env)
        self.assertEqual((env["KEEP"], env["PYTHONUNBUFFERED"]), ("1", "1"))


class TestStartStop(Base):
    def test_inherited_pipe_limits_the_wait_for_last_words(self):
        eng = transcribe_engine.TranscribeEngine(system="Linux")
        eng.proc = unittest.mock.Mock()
        eng.proc.poll.return_value = 3
        eng.job = {"state": "starting"}
        reader = unittest.mock.Mock()  # a descendant still holds the pipe open
        eng._watch(eng.proc, 8091, reader)
        reader.join.assert_called_once_with(2.0)
        self.assertEqual(eng.job["state"], "failed")
        self.assertEqual(eng.job["exit_code"], 3)

    def test_start_running_and_stop_stops_only_its_process(self):
        eng = self.make()
        code, body = eng.start()
        self.assertEqual((code, body["state"], body["port"]), (202, "starting", eng.base_port))
        s = self.wait(eng, "running", "failed")
        self.assertEqual(s["state"], "running", s)
        self.assertIs(s["model_installed"], True, "from the engine's own /health")
        self.assertTrue(any("fake transcribe engine args" in line for line in s["log"]), s["log"])
        proc = eng.proc
        s = eng.stop()
        self.assertEqual((s["state"], s["port"]), ("stopped", None))
        self.assertIsNotNone(proc.poll())
        self.assertEqual(eng.stop()["state"], "stopped")

    def test_no_other_program_can_take_the_port_between_choice_and_use(self):
        taken = []
        self.addCleanup(lambda: [t.close() for t in taken])

        def command(port):
            take(port, taken)
            return [sys.executable, str(FAKE), "--port", str(port)]
        eng = self.make(command=command)
        self.assertEqual(eng.start()[0], 202)
        self.assertEqual(taken, [], "another program took the port")
        self.assertEqual(self.wait(eng, "running", "failed")["port"], eng.base_port)

    def test_start_twice_is_409(self):
        eng = self.make()
        self.assertEqual(eng.start()[0], 202)
        code, body = eng.start()
        self.assertEqual(code, 409)
        self.assertEqual(body["error"], "The transcribe engine is already running.")

    def test_a_busy_port_takes_the_next_free_one(self):
        holder = socket.socket()
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        self.addCleanup(holder.close)
        busy = holder.getsockname()[1]
        eng = self.make(base_port=busy)
        code, body = eng.start()
        self.assertEqual(code, 202, body)
        self.assertGreater(body["port"], busy)
        self.assertEqual(self.wait(eng, "running")["port"], body["port"])

    def test_not_set_up_is_409_in_words_with_the_steps_and_starts_nothing(self):
        started = []
        eng = self.make(set_up=False, command=lambda port: started.append(port) or [sys.executable, str(FAKE)])
        code, body = eng.start()
        self.assertEqual(code, 409)
        self.assertIn("not set up", body["error"])
        self.assertIn(str(engines.env_python("transcribe", self.env_root, windows=False)), body["error"])
        self.assertTrue(body["setup_steps"])
        self.assertEqual(started, [])
        self.assertEqual(eng.status()["state"], "idle")

    def test_exit_before_ready_is_failed_with_the_output(self):
        eng = self.make("--exit", "7")
        self.assertEqual(eng.start()[0], 202)
        s = self.wait(eng, "failed")
        self.assertEqual(s["error"], "The transcribe engine stopped before it was ready (exit code 7). Its output is below.")
        self.assertTrue(any("told to fail" in line for line in s["log"]), s["log"])

    def test_the_engine_dying_while_running_is_failed_with_the_log(self):
        eng = self.running()
        eng.proc.kill()
        s = self.wait(eng, "failed")
        self.assertRegex(s["error"], r"^The transcribe engine stopped unexpectedly \(exit code -?\d+\)\. Its output is below\.$")
        self.assertTrue(s["log"])

    def test_a_program_that_cannot_be_started_is_500_in_words(self):
        eng = self.make(command=lambda port: [str(self.tmp / "no-such-python")])
        code, body = eng.start()
        self.assertEqual(code, 500)
        self.assertTrue(body["error"].startswith("The transcribe engine could not be started: "), body)

    def test_the_watch_callback_gets_the_engines_pid_while_it_runs(self):
        pids = []
        eng = self.make(watch=pids.append, watch_every=0.1)
        eng.start()
        self.wait(eng, "running")
        end = time.monotonic() + 10
        while len(pids) < 2 and time.monotonic() < end:
            time.sleep(0.05)
        self.assertGreaterEqual(len(pids), 2)
        self.assertEqual(set(pids), {eng.proc.pid})
        eng.stop()
        seen = len(pids)
        time.sleep(0.5)
        self.assertLessEqual(len(pids), seen + 1, "not called once it stopped")

    def test_a_watch_that_raises_is_logged_and_does_not_stop_the_engine(self):
        def boom(pid):
            raise RuntimeError("lsof exploded")
        eng = self.make(watch=boom, watch_every=0.1)
        eng.start()
        self.wait(eng, "running")
        end = time.monotonic() + 10
        while time.monotonic() < end and not any("lsof exploded" in line for line in eng.status()["log"]):
            time.sleep(0.05)
        s = eng.status()
        self.assertEqual(s["state"], "running")
        self.assertTrue(any("lsof exploded" in line for line in s["log"]), s["log"])


class TestStreams(Base):
    def test_start_feed_and_finish_pass_through_and_the_text_grows(self):
        eng = self.running()
        code, data = eng.stream_start({"language": "en"})
        self.assertEqual((code, data), (200, {"stream": "fake1"}))
        shown = []
        for _ in range(4):
            code, data = eng.stream_feed("fake1", HALF_SECOND)
            self.assertEqual(code, 200, data)
            shown.append(data["display"])
        self.assertEqual(shown, ["w1", "w1 w2", "w1 w2 w3", "w1 w2 w3 w4"])
        self.assertEqual(data["committed"], "w1 w2 ")
        self.assertEqual(data["tentative"], "w3 w4")
        code, data = eng.stream_finish("fake1")
        self.assertEqual(code, 200, data)
        self.assertEqual((data["display"], data["tentative"], data["is_final"]), ("w1 w2 w3 w4", "", True))
        self.assertEqual(eng.stream_feed("fake1", HALF_SECOND)[0], 404, "the engine's word for a closed stream")

    def test_no_model_is_the_engines_503_in_words(self):
        eng = self.running("--no-model")
        code, data = eng.stream_start({})
        self.assertEqual(code, 503)
        self.assertIn("--pull", data["error"])

    def test_a_second_stream_is_the_engines_409(self):
        eng = self.running()
        self.assertEqual(eng.stream_start({})[0], 200)
        self.assertEqual(eng.stream_start({})[0], 409)

    def test_not_running_is_409_in_words(self):
        eng = self.make()
        self.assertEqual(eng.stream_start({}), (409, {"error": "The transcribe engine is not running. Press Start first."}))
        self.assertEqual(eng.stream_feed("a", HALF_SECOND)[0], 409)
        self.assertEqual(eng.stream_finish("a")[0], 409)

    def test_an_odd_length_empty_or_over_cap_body_is_refused_before_the_engine(self):
        eng = self.running()
        eng.stream_start({})
        self.assertEqual(eng.stream_feed("fake1", b"\x00" * 3)[0], 400)
        self.assertEqual(eng.stream_feed("fake1", b"")[0], 400)
        self.assertEqual(transcribe_engine.MAX_FEED, 4 * 1024 * 1024)
        code, data = eng.stream_feed("fake1", b"\0" * (transcribe_engine.MAX_FEED + 2))
        self.assertEqual((code, data), (413, {"error": "The audio is larger than 4 MB in one piece."}))
        self.assertEqual(eng.stream_feed("fake1", HALF_SECOND)[1]["display"], "w1", "nothing of the refused ones arrived")

    def test_a_bad_stream_id_is_400_in_words_and_never_reaches_the_engine(self):
        eng = self.running()
        for bad in ("", "a b", "../x", "x?y=1", "a" * 65, "id\n", "é"):
            with self.subTest(bad=bad):
                for call in (lambda: eng.stream_feed(bad, HALF_SECOND), lambda: eng.stream_finish(bad)):
                    code, data = call()
                    self.assertEqual(code, 400)
                    self.assertIn("stream id", data["error"])

    def test_the_engine_dying_mid_stream_is_502_then_failed(self):
        eng = self.running("--die-on-feed")
        eng.stream_start({})
        code, data = eng.stream_feed("fake1", HALF_SECOND)
        self.assertEqual(code, 502)
        self.assertTrue(data["error"].startswith("The transcribe engine did not answer: "), data)
        self.assertRegex(self.wait(eng, "failed")["error"], r"stopped unexpectedly \(exit code 3\)")

    def test_no_origin_header_reaches_the_engine(self):
        """The fake refuses (403) any request with an Origin header, as the real engine does."""
        eng = self.running()
        self.assertEqual(eng.stream_start({})[0], 200)
        self.assertEqual(eng.stream_feed("fake1", HALF_SECOND)[0], 200)

    def test_forward_sends_the_audio_whole_in_small_writes(self):
        eng = self.running()
        eng.stream_start({})
        big = b"\x01\x00" * 300000          # 600 KB: several 64 KB writes
        code, data = eng.stream_feed("fake1", big)
        self.assertEqual(code, 200, data)
        self.assertEqual(len(data["display"].split()), len(big) // 16000)


class TestFakeEngine(unittest.TestCase):
    def test_the_fake_binds_without_a_host_name_lookup(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("fake_transcribe_engine", FAKE)
        fake = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fake)
        with unittest.mock.patch.object(socket, "getfqdn", side_effect=AssertionError("getfqdn called")):
            server = fake.Server(("127.0.0.1", 0), fake.BaseHTTPRequestHandler)
        self.addCleanup(server.server_close)
        self.assertEqual(server.server_address[0], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
