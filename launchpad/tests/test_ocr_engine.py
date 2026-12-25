"""Tests for utils/ocr_engine.py: the setup server starts and stops the OCR engine and forwards a file to it.

The engine is tests/fake_ocr_engine.py, a real process on a free localhost port, started by the module's injectable
command; its own Python is a placeholder file in a temporary folder. Rule 2: the OS, the environment (no
LITEPARSE_MODEL_DIR from the host) and the folders are pinned in each test.
"""
import hashlib
import io
import os
import re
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
sys.path.insert(0, str(HERE.parent / "engines"))
import engine_server  # noqa: E402
from fakes import free_port, wait_until  # noqa: E402
import engine_host  # noqa: E402
import ocr_engine  # noqa: E402

FAKE = HERE / "fake_ocr_engine.py"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 800          # about 200 KB: more than one 64 KB piece


def pinned_environ(**extra) -> dict:
    """The real environment (a child process needs it, on Windows above all) minus the setting under test."""
    env = {k: v for k, v in os.environ.items() if k != "LITEPARSE_MODEL_DIR"}
    env.update(extra)
    return env


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lp-ocr-engine-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env_root = self.tmp / "engines-env"
        self.model_dir = self.tmp / "models-engines"

    def set_up_engine(self, system="Linux"):
        python = engines.env_python("ocria", self.env_root, windows=system == "Windows")
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_bytes(b"")                      # a placeholder: the fake command runs, never this file

    def make(self, *knobs, set_up=True, system="Linux", environ=None, base_port=None, command=None):
        if set_up:
            self.set_up_engine(system)
        eng = ocr_engine.OcrEngine(
            system=system, environ=pinned_environ() if environ is None else environ, env_root=self.env_root,
            model_dir=self.model_dir, base_port=base_port or free_port(),
            command=command or (lambda port: [sys.executable, str(FAKE), "--port", str(port), *knobs]))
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


class TestStatus(Base):
    def test_not_set_up_on_windows_shows_the_powershell_steps_and_the_pull_command(self):
        s = self.make(set_up=False, system="Windows").status()
        self.assertFalse(s["set_up"])
        self.assertEqual(s["engine"], "ocria")
        self.assertEqual(s["state"], "idle")
        self.assertIsNone(s["port"])
        self.assertNotIn("error", s)
        self.assertEqual(s["log"], [])
        self.assertIn("uv venv --managed-python --python 3.14 .engines\\ocria", s["setup_steps"])
        self.assertIn(".engines\\ocria\\Scripts\\python.exe launchpad\\engines\\ocria\\server.py --pull", s["setup_steps"])
        self.assertFalse(any("/bin/python" in step for step in s["setup_steps"]))
        self.assertTrue(s["pull_command"].endswith("server.py --pull"), s["pull_command"])
        self.assertIn("Scripts", s["pull_command"])

    def test_not_set_up_on_linux_and_macos_shows_the_shell_steps(self):
        for system in ("Linux", "Darwin"):
            with self.subTest(system=system):
                s = self.make(set_up=False, system=system).status()
                self.assertFalse(s["set_up"])
                self.assertIn("uv venv --managed-python --python 3.14 .engines/ocria", s["setup_steps"])
                self.assertIn(".engines/ocria/bin/python launchpad/engines/ocria/server.py --pull", s["setup_steps"])
                self.assertFalse(any("Scripts" in step for step in s["setup_steps"]))
                self.assertIn("/bin/python", s["pull_command"])

    def test_the_licence_and_title_come_from_the_manifest(self):
        manifest, problems = engines.load(engines.ENGINES_DIR / "ocria")
        self.assertEqual(problems, [])
        s = self.make().status()
        self.assertEqual(s["title"], manifest["title"])
        self.assertEqual(s["licence"], {k: manifest["licence"][k] for k in ("name", "url", "summary")})

    def test_the_pull_command_is_shown_from_the_project_folder(self):
        root = engines.ROOT
        argv = [str(root / ".engines" / "ocria" / "bin" / "python"), str(root / "launchpad" / "engines" / "ocria" / "server.py"), "--pull"]
        self.assertEqual(engine_host.shown(argv, windows=False), ".engines/ocria/bin/python launchpad/engines/ocria/server.py --pull")
        argv = [str(root / ".engines" / "ocria" / "Scripts" / "python.exe"), str(root / "launchpad" / "engines" / "ocria" / "server.py"), "--pull"]
        self.assertEqual(engine_host.shown(argv, windows=True), ".engines\\ocria\\Scripts\\python.exe launchpad\\engines\\ocria\\server.py --pull")

    def test_set_up_but_model_missing_then_installed(self):
        eng = self.make()
        s = eng.status()
        self.assertTrue(s["set_up"])
        self.assertEqual(s["setup_steps"], [])
        self.assertIs(s["model_installed"], False)
        (self.model_dir / "ocria-nano").mkdir(parents=True)
        self.assertIs(eng.status()["model_installed"], True)

    def test_the_model_folder_follows_liteparse_model_dir(self):
        other = self.tmp / "elsewhere"
        eng = self.make(environ=pinned_environ(LITEPARSE_MODEL_DIR=str(other)))
        (self.model_dir / "ocria-nano").mkdir(parents=True)
        self.assertIs(eng.status()["model_installed"], False, "the default folder is not looked at when the setting is set")
        (other / "ocria-nano").mkdir(parents=True)
        self.assertIs(eng.status()["model_installed"], True)

    def test_by_default_the_engine_runs_with_its_own_python_and_no_shell(self):
        self.set_up_engine()
        eng = ocr_engine.OcrEngine(system="Linux", environ=pinned_environ(), env_root=self.env_root,
                                   model_dir=self.model_dir)
        manifest, _ = engines.load(engines.ENGINES_DIR / "ocria")
        self.assertEqual(eng.argv(8091), engines.serve_command(manifest, engines.ENGINES_DIR / "ocria", 8091,
                                                               self.env_root, windows=False))
        self.assertEqual(eng.argv(8091)[0], str(self.env_root / "ocria" / "bin" / "python"))
        self.assertEqual(ocr_engine.DEFAULT_PORT, 8091)

    def test_the_child_gets_no_python_settings_of_the_project(self):
        eng = self.make(environ=pinned_environ(PYTHONPATH="/x", PYTHONHOME="/y", VIRTUAL_ENV="/z", KEEP="1"))
        env = eng.child_env()
        for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            self.assertNotIn(name, env)
        self.assertEqual(env["KEEP"], "1")
        self.assertEqual(env["PYTHONUNBUFFERED"], "1")


def take(port: int, taken: list) -> None:
    """Another program tries to take the port, as politely and as greedily as it can; what it got goes into taken."""
    for reuse in (False, True):
        thief = socket.socket()
        if reuse:
            thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            thief.bind(("127.0.0.1", port))
            thief.listen(1)
        except OSError:
            thief.close()
        else:
            taken.append(thief)


class TestPortHandover(Base):
    """No gap between finding a port and using it: the launcher binds it and hands the socket to the engine."""

    def test_no_other_program_can_take_the_port_between_choice_and_use(self):
        taken = []
        self.addCleanup(lambda: [t.close() for t in taken])

        def command(port):                    # called after the port is chosen, before the engine exists
            take(port, taken)
            return [sys.executable, str(FAKE), "--port", str(port)]
        eng = self.make(command=command)
        code, body = eng.start()
        self.assertEqual(code, 202, body)
        take(body["port"], taken)             # and while the engine is still coming up
        self.assertEqual(taken, [], "another program took the port")
        s = self.wait(eng, "running", "failed")
        self.assertEqual((s["state"], s["port"]), ("running", eng.base_port), s)
        self.assertEqual(eng.read(PNG)[0], 200)

    def test_the_launchers_copy_of_the_socket_is_closed_on_every_path(self):
        """At once after start(), or, where the engine has to ask for the port (handover() says stdin), by the reader."""
        real, real_handover = chat_server.hold_port, chat_server.handover
        for knobs, command in (((), None), (("--exit", "7"), None), ((), lambda port: [str(self.tmp / "no-such")])):
            with self.subTest(knobs=knobs, command=command):
                held, ways = [], []
                eng = self.make(*knobs, command=command)
                with unittest.mock.patch.object(chat_server, "hold_port",
                                                lambda *a: held.append(real(*a)) or held[-1]), \
                        unittest.mock.patch.object(chat_server, "handover",
                                                   lambda s: ways.append(real_handover(s)) or ways[-1]):
                    started = eng.start()[0]
                sock = held[0][1]
                if ways[0][0] == "stdin" and started == 202:
                    self.wait(eng, "running", "failed")
                    wait_until(sock.fileno, lambda fd: fd == -1)
                self.assertEqual(sock.fileno(), -1, "the launcher still holds the engine's port")
                if started == 202:
                    self.wait(eng, "running", "failed")

    def test_a_reader_that_ends_without_being_asked_closes_the_held_socket(self):
        eng = ocr_engine.OcrEngine(system="Windows")
        for current in (True, False):          # False: a later start replaced this process
            with self.subTest(current=current):
                proc, held = unittest.mock.Mock(stdout=io.StringIO("error: told to fail\n")), unittest.mock.Mock()
                eng.proc = proc if current else None
                eng._read(proc, held)
                held.close.assert_called_once_with()
                proc.stdin.close.assert_called_once_with()
                held.share.assert_not_called()

    def test_the_socket_is_given_to_the_process_that_asks_for_it(self):
        """Windows: a venv's python.exe starts the interpreter as a child, so the pid Popen knows is not the engine's.
        The engine says its pid, and the socket is shared with that one, through stdin, which is then closed."""
        proc, sock = unittest.mock.Mock(), unittest.mock.Mock()
        sock.share.return_value = b"shared"
        self.assertEqual(chat_server.give_socket(proc, sock, engine_server.ASK + "4321\n"), "")
        sock.share.assert_called_once_with(4321)
        proc.stdin.buffer.write.assert_called_once_with(b"shared")
        proc.stdin.close.assert_called_once_with()
        sock.close.assert_called_once_with()
        self.assertEqual(chat_server.LISTEN_ASK, engine_server.ASK)

    def test_a_socket_that_cannot_be_shared_is_closed_and_said(self):
        proc, sock = unittest.mock.Mock(), unittest.mock.Mock()
        sock.share.side_effect = OSError("no such process")
        self.assertIn("no such process", chat_server.give_socket(proc, sock, engine_server.ASK + "1"))
        proc.stdin.close.assert_called_once_with()
        sock.close.assert_called_once_with()


class TestStartStop(Base):
    def test_inherited_pipe_limits_the_wait_for_last_words(self):
        eng = ocr_engine.OcrEngine(system="Linux")
        eng.proc = unittest.mock.Mock()
        eng.proc.poll.return_value = 3
        eng.job = {"state": "starting"}
        reader = unittest.mock.Mock()  # a descendant still holds the pipe open
        eng._watch(eng.proc, 8091, reader)
        reader.join.assert_called_once_with(2.0)
        self.assertEqual(eng.job["state"], "failed")
        self.assertEqual(eng.job["exit_code"], 3)

    def test_lifecycle_exit_after_stop_does_not_replace_state(self):
        server = self.make()
        proc = server.proc = unittest.mock.Mock()
        proc.poll.return_value = 1
        server.job = {"state": "starting"}
        reader = unittest.mock.Mock()
        reader.join.side_effect = lambda timeout: server.job.update(state="stopped")
        server._watch(proc, 80, reader)
        self.assertEqual(server.job["state"], "stopped")

    def test_start_is_starting_then_running_and_stop_stops_the_process(self):
        eng = self.make()
        code, body = eng.start()
        self.assertEqual(code, 202, body)
        self.assertEqual(body["state"], "starting")
        self.assertEqual(body["port"], eng.base_port)
        s = self.wait(eng, "running", "failed")
        self.assertEqual(s["state"], "running", s)
        self.assertEqual(s["port"], eng.base_port)
        self.assertIs(s["model_installed"], True, "from the engine's own /health")
        self.assertTrue(any("fake ocr engine args" in line for line in s["log"]), s["log"])
        proc = eng.proc
        s = eng.stop()
        self.assertEqual(s["state"], "stopped")
        self.assertIsNone(s["port"])
        self.assertIsNotNone(proc.poll(), "the process is gone")
        self.assertNotIn("error", s)
        self.assertEqual(eng.stop()["state"], "stopped", "stopping again changes nothing")

    def test_a_running_engine_without_its_model_says_so(self):
        eng = self.make("--no-model")
        (self.model_dir / "ocria-nano").mkdir(parents=True)      # the engine's answer wins over the folder check
        eng.start()
        self.assertIs(self.wait(eng, "running")["model_installed"], False)

    def test_start_twice_is_409(self):
        eng = self.make()
        self.assertEqual(eng.start()[0], 202)
        code, body = eng.start()
        self.assertEqual(code, 409)
        self.assertEqual(body["error"], "The OCR engine is already running.")
        self.assertIn(body["state"], ("starting", "running"))
        self.wait(eng, "running")
        self.assertEqual(eng.start()[0], 409)

    def test_stop_with_nothing_running_returns_the_status(self):
        eng = self.make()
        s = eng.stop()
        self.assertEqual(s["state"], "idle")

    def test_exit_before_ready_is_failed_with_the_output(self):
        eng = self.make("--exit", "7")
        self.assertEqual(eng.start()[0], 202)
        s = self.wait(eng, "failed")
        self.assertEqual(s["error"], "The OCR engine stopped before it was ready (exit code 7). Its output is below.")
        self.assertTrue(any("told to fail" in line for line in s["log"]), s["log"])
        self.assertIsNone(s["port"])
        self.assertEqual(eng.start()[0], 202, "a failed engine can be started again")

    def test_exit_while_running_is_failed(self):
        eng = self.make()
        eng.start()
        self.wait(eng, "running")
        eng.proc.kill()
        s = self.wait(eng, "failed")
        self.assertRegex(s["error"], r"^The OCR engine stopped unexpectedly \(exit code -?\d+\)\. Its output is below\.$")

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

    def test_a_port_in_time_wait_is_not_chosen(self):
        """The engine binds without SO_REUSEADDR (engine_server.LocalServer), so a port with a closed connection still
        in TIME_WAIT is busy for it, though chat_server's probe (which binds as llama-server does) calls it free. On the
        macOS CI runner the port above the test's held one was in that state and the engine failed with "Address
        already in use". Stop then Start again soon after a read can leave the engine's own port in it the same way.
        The listener sets SO_REUSEADDR so that Linux, like macOS, lets the reuse probe through over the TIME_WAIT."""
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port))
        accepted, _ = listener.accept()
        accepted.close()                # the listening side closes first, so the TIME_WAIT is on `port`
        time.sleep(0.1)
        client.close()
        listener.close()
        strict = socket.socket()
        try:
            strict.bind(("127.0.0.1", port))
            in_time_wait = False        # Windows has no such state for a strict bind: the engine may take the port
        except OSError:
            in_time_wait = True
        finally:
            strict.close()
        eng = self.make(base_port=port)
        code, body = eng.start()
        self.assertEqual(code, 202, body)
        if in_time_wait:
            self.assertNotEqual(body["port"], port)
        self.assertEqual(self.wait(eng, "running", "failed")["state"], "running", eng.status())

    def test_no_free_port_is_409_and_nothing_starts(self):
        eng = self.make()
        with unittest.mock.patch.object(chat_server, "port_in_use", lambda port: True):
            code, body = eng.start()
        self.assertEqual(code, 409)
        self.assertIn("No free port", body["error"])
        self.assertIsNone(eng.proc)
        self.assertEqual(eng.status()["state"], "idle")

    def test_not_set_up_is_409_says_what_is_missing_and_starts_nothing(self):
        started = []
        eng = self.make(set_up=False, command=lambda port: started.append(port) or [sys.executable, str(FAKE)])
        code, body = eng.start()
        self.assertEqual(code, 409)
        self.assertIn("not set up", body["error"])
        self.assertIn(str(engines.env_python("ocria", self.env_root, windows=False)), body["error"])
        self.assertTrue(body["setup_steps"], "the steps come with the refusal")
        self.assertEqual(started, [])
        self.assertIsNone(eng.proc)
        self.assertEqual(eng.status()["state"], "idle")

    def test_a_program_that_cannot_be_started_is_500_in_words(self):
        eng = self.make(command=lambda port: [str(self.tmp / "no-such-python")])
        code, body = eng.start()
        self.assertEqual(code, 500)
        self.assertTrue(body["error"].startswith("The OCR engine could not be started: "), body)
        self.assertEqual(eng.status()["state"], "failed")


class TestRead(Base):
    def running(self, *knobs):
        eng = self.make(*knobs)
        self.assertEqual(eng.start()[0], 202)
        self.wait(eng, "running")
        return eng

    def test_the_file_reaches_the_engine_whole_and_its_json_comes_back(self):
        eng = self.running()
        code, data = eng.read(PNG)
        self.assertEqual(code, 200, data)
        self.assertEqual(data["bytes"], len(PNG))
        self.assertEqual(data["sha256"], hashlib.sha256(PNG).hexdigest())
        self.assertEqual(data["pages"][0]["text"], f"fake text of {len(PNG)} bytes")

    def test_the_engines_refusal_is_passed_on_unchanged(self):
        eng = self.running()
        self.assertEqual(eng.read(b"just text"), (415, {"error": "Send a PDF, PNG, JPEG or TIFF file."}))

    def test_not_running_is_409(self):
        eng = self.make()
        self.assertEqual(eng.read(PNG), (409, {"error": "The OCR engine is not running. Press Start first."}))

    def test_a_file_over_the_cap_is_413(self):
        eng = self.make()
        self.assertEqual(ocr_engine.MAX_BODY, 32 * 1024 * 1024)
        self.assertEqual(eng.read(b"\0" * (ocr_engine.MAX_BODY + 1)), (413, {"error": "The file is larger than 32 MB."}))

    def test_an_engine_that_dies_mid_read_is_502_and_then_failed(self):
        eng = self.running("--die-on-read")
        code, data = eng.read(PNG)
        self.assertEqual(code, 502)
        self.assertTrue(data["error"].startswith("The OCR engine did not answer: "), data)
        self.assertRegex(self.wait(eng, "failed")["error"], r"stopped unexpectedly \(exit code 3\)")

    def test_an_answer_that_is_not_json_is_502(self):
        eng = self.running("--not-json")
        code, data = eng.read(PNG)
        self.assertEqual(code, 502)
        self.assertTrue(data["error"].startswith("The OCR engine did not answer: "), data)
        self.assertIn("not JSON", data["error"])


class TestFakeEngine(unittest.TestCase):
    def test_the_fake_binds_without_a_host_name_lookup(self):
        """On the macOS CI runner the fake printed its arguments and then sat in HTTPServer.server_bind's
        socket.getfqdn() past every test's 15-second wait. Like fake_llama_server.py, it only binds."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("fake_ocr_engine", FAKE)
        fake = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fake)
        with unittest.mock.patch.object(socket, "getfqdn", side_effect=AssertionError("getfqdn called")):
            server = fake.Server(("127.0.0.1", 0), fake.BaseHTTPRequestHandler)
        self.addCleanup(server.server_close)
        self.assertEqual(server.server_address[0], "127.0.0.1")


class TestSetupSteps(unittest.TestCase):
    def test_a_readme_without_the_section_gives_no_steps_and_says_where_it_looked(self):
        folder = Path(tempfile.mkdtemp(prefix="lp-ocr-readme-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "README.md").write_text("# Nothing here\n", encoding="utf-8")
        steps, looked = engine_host.setup_steps(folder, windows=False)
        self.assertEqual(steps, [])
        self.assertIn("README.md", looked)
        self.assertTrue(re.search(r"(?i)set it up", looked), looked)


if __name__ == "__main__":
    unittest.main()
