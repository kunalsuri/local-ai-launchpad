"""Tests for utils/whisper_server.py: the setup server starts and stops whisper.cpp's whisper-server and sends it audio.

The program is tests/fake_whisper_server.py, a real process on a free localhost port, started through a shim named
`whisper-server` that WHISPER_SERVER points at (the same path a real install takes: hardware.find_whisper_server).
Rule 2: the environment, PATH included, is pinned in each test, so a whisper-server on the machine running the tests is
never found. The fake's own knobs are in its docstring. Rule 3: Start is refused, in words, when no program is found.
"""
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import chat_server  # noqa: E402
import downloads  # noqa: E402
import hardware  # noqa: E402
import speech_audio  # noqa: E402
import whisper_server  # noqa: E402
from fakes import free_port, make_fake_program  # noqa: E402

FAKE = HERE / "fake_whisper_server.py"
GOOD_MODEL = b"lmgg" + bytes(range(256)) * 4       # whisper.cpp's file magic, then anything
GGUF_MODEL = b"GGUF" + bytes(range(256)) * 4


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lp-whisper-server-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.models = self.tmp / "models"
        self.models.mkdir()
        self.model = self.models / "ggml-tiny.en.bin"
        self.model.write_bytes(GOOD_MODEL)
        self.record = self.tmp / "record.jsonl"

    def environ(self, shim=None, **extra) -> dict:
        """The real environment minus every setting under test, with PATH pointing at an empty folder (rule 2)."""
        env = {k: v for k, v in os.environ.items() if k not in ("WHISPER_SERVER", "PATH")}
        env["PATH"] = str(self.tmp / "nothing-here")
        if shim:
            env["WHISPER_SERVER"] = str(shim)
        env.update(extra)
        return env

    def make(self, *knobs, found=True, record=False, base_port=None, **kw):
        shim = make_fake_program(self.bin, "whisper-server", FAKE, *knobs, *(("--record", self.record) if record else ()))
        # The project's bin/whisper is the third place looked: point it at this test's own folder, so a whisper-server
        # installed in the checkout running the tests is never found (rule 2).
        for patcher in (unittest.mock.patch.dict(os.environ, self.environ(shim if found else None), clear=True),
                        unittest.mock.patch.object(hardware, "ROOT", self.tmp)):
            patcher.start()
            self.addCleanup(patcher.stop)
        kw.setdefault("start_timeout", 20.0)
        srv = whisper_server.WhisperServer(base_port=base_port or free_port(), **kw)
        self.addCleanup(srv.stop)
        return srv

    def wait(self, srv, *states, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            s = srv.status()
            if s["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(f"the server never reached {states}: {srv.status()}")

    def running(self, *knobs, **kw):
        srv = self.make(*knobs, **kw)
        code, body = srv.start(self.model)
        self.assertEqual(code, 202, body)
        self.wait(srv, "running")
        return srv

    def recorded(self) -> list:
        if not self.record.is_file():
            return []
        return [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]


def speech(seconds=1.0) -> bytes:
    return speech_audio.wav(speech_audio.speech_like(seconds))


class TestModels(Base):
    def test_the_six_models_are_whisper_cpps_own_files_with_their_sizes(self):
        self.assertEqual({m["file"]: m["size"] for m in whisper_server.MODELS},
                         {"ggml-tiny.en.bin": 77704715, "ggml-tiny.bin": 77691713, "ggml-base.en.bin": 147964211,
                          "ggml-base.bin": 147951465, "ggml-small.en.bin": 487614201, "ggml-small.bin": 487601967})
        for m in whisper_server.MODELS:
            with self.subTest(file=m["file"]):
                self.assertEqual(m["repo"], "ggerganov/whisper.cpp")
                self.assertEqual(m["licence"], "MIT")
                self.assertTrue(m["label"])

    def test_a_file_is_a_whisper_model_only_if_it_starts_with_the_ggml_magic(self):
        self.assertEqual(whisper_server.refusal(self.model), "")
        gguf = self.models / "ggml-x.bin"
        gguf.write_bytes(GGUF_MODEL)
        self.assertTrue(whisper_server.refusal(gguf))
        short = self.models / "short.bin"
        short.write_bytes(b"lm")
        self.assertTrue(whisper_server.refusal(short))
        self.assertTrue(whisper_server.refusal(self.models / "missing.bin"))
        self.assertTrue(whisper_server.refusal(self.models), "a folder is not a model")

    def test_local_models_lists_the_good_file_and_names_the_refused_one(self):
        (self.models / "ggml-base.bin").write_bytes(GGUF_MODEL)
        (self.models / "notes.txt").write_text("x")
        (self.models / "other.bin").write_bytes(b"lmgg")         # not named ggml-*: not looked at
        found = whisper_server.local_models(self.models)
        self.assertEqual([m["name"] for m in found["models"]], ["ggml-tiny.en.bin"])
        self.assertEqual(found["models"][0]["path"], str(self.model))
        self.assertEqual(found["models"][0]["size"], len(GOOD_MODEL))
        self.assertEqual([r["name"] for r in found["refused"]], ["ggml-base.bin"])
        self.assertIn("GGUF", found["refused"][0]["reason"])
        self.assertIn(str(self.models), found["looked"])

    def test_local_models_says_where_it_looked_when_the_folder_is_missing(self):
        found = whisper_server.local_models(self.tmp / "nope")
        self.assertEqual((found["models"], found["refused"]), ([], []))
        self.assertIn("nope", found["looked"])
        self.assertIn("does not exist", found["looked"])

    def test_local_models_finds_a_file_downloads_gave_the_repository_prefix(self):
        prefixed = self.models / "ggerganov--whisper.cpp--ggml-small.bin"
        prefixed.write_bytes(GOOD_MODEL)
        names = [m["name"] for m in whisper_server.local_models(self.models)["models"]]
        self.assertEqual(names, ["ggerganov--whisper.cpp--ggml-small.bin", "ggml-tiny.en.bin"])


class TestDownload(Base):
    def test_a_known_name_goes_to_downloads_run_with_exactly_its_repo_file_and_size(self):
        with unittest.mock.patch.object(downloads, "run", return_value="RESULT") as run:
            got = whisper_server.download("ggml-base.en.bin", progress=print)
        self.assertEqual(got, "RESULT")
        self.assertEqual(run.call_args.args, ("ggerganov/whisper.cpp", [("ggml-base.en.bin", 147964211)]))
        self.assertEqual(run.call_args.kwargs["progress"], print)

    def test_an_unknown_name_is_refused_without_calling_downloads(self):
        for name in ("ggml-large.bin", "../ggml-tiny.bin", "", "ggml-tiny.en.bin "):
            with self.subTest(name=name), unittest.mock.patch.object(downloads, "run") as run:
                result = whisper_server.download(name)
                run.assert_not_called()
                self.assertFalse(result.ok)
                self.assertEqual(result.error, "name")
                self.assertIn("not one of", result.why)


class TestNotFound(Base):
    def test_start_is_refused_in_words_with_every_place_looked(self):
        srv = self.make(found=False)
        status = srv.status()
        self.assertEqual((status["found"], status["state"]), ("", "idle"))
        self.assertEqual([p["where"] for p in status["looked"]],
                         ["the WHISPER_SERVER setting", "the PATH", "the project's bin/whisper folder"])
        self.assertTrue(all(p["found"] is False for p in status["looked"]))
        code, body = srv.start(self.model)
        self.assertEqual(code, 409)
        for place in ("WHISPER_SERVER", "PATH", "bin/whisper"):
            self.assertIn(place, body["error"])
        self.assertIn("setup page", body["error"])
        self.assertEqual(srv.status()["state"], "idle", "a refusal leaves nothing started")

    def test_a_found_program_shows_where_and_which_place_found_it(self):
        status = self.make().status()
        self.assertTrue(status["found"].endswith(("whisper-server", "whisper-server.cmd")), status["found"])
        self.assertTrue(status["looked"][0]["found"])

    def test_a_gguf_file_is_refused_as_a_model_before_anything_is_started(self):
        srv = self.make()
        gguf = self.models / "ggml-gguf.bin"
        gguf.write_bytes(GGUF_MODEL)
        code, body = srv.start(gguf)
        self.assertEqual(code, 409)
        self.assertIn("GGUF", body["error"])
        self.assertEqual(srv.status()["state"], "idle")
        code, body = srv.start(self.models / "missing.bin")
        self.assertEqual(code, 409)
        self.assertIn("missing.bin", body["error"])


class TestStartAndStop(Base):
    def test_start_goes_through_starting_to_running_with_exactly_the_documented_arguments(self):
        srv = self.make("--load", "0.6")
        code, body = srv.start(self.model)
        self.assertEqual(code, 202, body)
        self.assertEqual(body["state"], "starting")
        self.assertEqual(body["model"], str(self.model))
        status = self.wait(srv, "running")
        port = status["port"]
        argv = self.argv_of(status)          # the shim bakes its own knobs (--load) in front of the arguments it is given
        self.assertEqual(
            argv[argv.index("--host"):], ["--host", "127.0.0.1", "--port", str(port), "-m", str(self.model),
                                   "--inference-path", "/inference"])
        self.assertEqual(sorted(a for a in argv[argv.index("--host"):] if a.startswith("-")),
                         sorted(["--host", "--port", "-m", "--inference-path"]), "no --convert, no other flag")

    def argv_of(self, status) -> list:
        for line in status["log"]:
            if line.startswith("fake whisper-server args: "):
                return json.loads(line.split(": ", 1)[1])
        self.fail(f"the fake never printed its arguments: {status['log']}")

    def test_the_first_free_port_from_the_base_port_up_is_used_and_a_busy_one_skipped(self):
        base = free_port()
        busy = socket.create_server(("127.0.0.1", base))
        self.addCleanup(busy.close)
        srv = self.make(base_port=base)
        srv.start(self.model)
        status = self.wait(srv, "running")
        self.assertGreater(status["port"], base)
        self.assertNotEqual(status["port"], base)

    def test_a_port_taken_before_whisper_server_bound_it_is_replaced_and_said(self):
        """whisper-server cannot be handed a socket: when it ends before it was ready and another program holds its
        port, it is started again on another one."""
        held = []
        self.addCleanup(lambda: [h.close() for h in held])
        real = subprocess.Popen

        def popen(argv, **kw):
            if "--port" in argv and not held:           # the gap: chosen, not yet bound
                thief = socket.socket()
                thief.bind(("127.0.0.1", int(argv[argv.index("--port") + 1])))
                held.append(thief)
            return real(argv, **kw)
        srv = self.make()
        with unittest.mock.patch("subprocess.Popen", popen):
            code, body = srv.start(self.model)
            self.assertEqual(code, 202, body)
            status = self.wait(srv, "running", "failed")
        self.assertEqual(status["state"], "running", status)
        self.assertNotEqual(status["port"], body["port"])
        self.assertTrue(any(f"holds port {body['port']}" in line for line in status["log"]), status["log"])
        self.assertIn(str(status["port"]), status["open_to_pages"])

    def test_it_is_started_again_at_most_three_times(self):
        held, ports = [], []
        self.addCleanup(lambda: [h.close() for h in held])
        real = subprocess.Popen

        def popen(argv, **kw):
            if "--port" in argv:
                ports.append(int(argv[argv.index("--port") + 1]))
                thief = socket.socket()
                thief.bind(("127.0.0.1", ports[-1]))
                held.append(thief)
            return real(argv, **kw)
        srv = self.make()
        with unittest.mock.patch("subprocess.Popen", popen):
            srv.start(self.model)
            status = self.wait(srv, "failed")
        self.assertEqual(len(ports), 4, status)
        self.assertEqual(len(set(ports)), 4)
        self.assertIn("stopped before it was ready", status["error"])

    def test_the_default_first_port_is_8093(self):
        self.assertEqual(whisper_server.DEFAULT_PORT, 8093)

    def test_the_child_gets_its_own_folder_for_shared_libraries(self):
        srv = self.make()
        os.environ["LD_LIBRARY_PATH"] = "/elsewhere"          # os.environ is patched (and restored) by make()
        os.environ.pop("DYLD_LIBRARY_PATH", None)
        folder = str(Path(srv.status()["found"]).parent)
        with unittest.mock.patch("subprocess.Popen", side_effect=OSError("no")) as popen:
            srv.start(self.model)
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["LD_LIBRARY_PATH"], folder + os.pathsep + "/elsewhere")
        self.assertEqual(env["DYLD_LIBRARY_PATH"], folder)
        argv = popen.call_args.args[0]
        self.assertIsInstance(argv, list)
        self.assertNotIn("shell", popen.call_args.kwargs)

    def test_a_program_that_cannot_be_started_fails_in_words(self):
        srv = self.make()
        with unittest.mock.patch("subprocess.Popen", side_effect=OSError("exec format error")):
            code, body = srv.start(self.model)
        self.assertEqual(code, 500)
        self.assertIn("exec format error", body["error"])
        self.assertEqual(srv.status()["state"], "failed")

    def test_a_second_start_while_running_or_starting_is_refused(self):
        srv = self.make("--load", "0.6")
        self.assertEqual(srv.start(self.model)[0], 202)
        code, body = srv.start(self.model)
        self.assertEqual(code, 409)
        self.assertIn("already", body["error"])
        self.wait(srv, "running")
        self.assertEqual(srv.start(self.model)[0], 409)

    def test_a_program_that_exits_at_once_fails_with_its_output(self):
        srv = self.make("--exit", "7")
        self.assertEqual(srv.start(self.model)[0], 202)
        status = self.wait(srv, "failed")
        self.assertIn("exit code 7", status["error"])
        self.assertTrue(any("told to fail" in line for line in status["log"]), status["log"])
        self.assertEqual(self.recorded(), [])

    def test_a_model_that_never_finishes_loading_is_stopped_and_fails_after_the_timeout(self):
        srv = self.make("--load", "60", start_timeout=1.0)
        srv.start(self.model)
        status = self.wait(srv, "failed", seconds=10)
        self.assertIn("1 second", status["error"])
        self.assertTrue(status["log"], "its output so far is shown")
        self.assertIsNotNone(srv.proc.poll(), "the child was stopped, not left running")

    def test_a_grandchild_that_keeps_the_output_open_does_not_delay_the_failure(self):
        """Through a shim (cmd.exe on Windows) the program is a grandchild: after the timeout kills the child, the
        grandchild still holds the output pipe, so the reader never sees the end. The failure must not wait for it."""
        holder = self.tmp / "holder.py"
        holder.write_text(
            "import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])    # inherits stdout\n"
            "print('loading the model', flush=True)\n"
            "time.sleep(60)\n", encoding="utf-8")
        shim = make_fake_program(self.bin, "whisper-server", holder)
        patcher = unittest.mock.patch.dict(os.environ, self.environ(shim), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Windows, where the shim is cmd.exe: no --help probe there (TestPrivateSocket covers the probe), and this
        # holder would make it wait its whole HELP_TIMEOUT.
        srv = whisper_server.WhisperServer(base_port=free_port(), start_timeout=1.0, system="Windows")
        self.addCleanup(srv.stop)
        began = time.monotonic()
        srv.start(self.model)
        status = self.wait(srv, "failed", seconds=whisper_server.LAST_WORDS_WAIT + 6)
        self.assertLess(time.monotonic() - began, whisper_server.LAST_WORDS_WAIT + 5)
        self.assertIn("1 second", status["error"])
        self.assertTrue(any("loading the model" in line for line in status["log"]), status["log"])

    def test_stop_stops_only_its_own_child(self):
        bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(bystander.kill)
        srv = self.running()
        child = srv.proc
        self.assertEqual(srv.stop()["state"], "idle")
        self.assertIsNotNone(child.poll())
        self.assertIsNone(bystander.poll())
        self.assertEqual(srv.stop()["state"], "idle", "stopping twice is harmless")
        self.assertIsNone(bystander.poll())

    def test_it_can_be_started_again_after_a_stop(self):
        srv = self.running()
        srv.stop()
        self.assertEqual(srv.start(self.model)[0], 202)
        self.wait(srv, "running")

    def test_the_log_is_kept_in_memory_only_and_is_capped(self):
        srv = self.running()
        self.assertLessEqual(len(srv.status()["log"]), whisper_server.LOG_LINES)
        self.assertEqual(list(self.models.iterdir()), [self.model], "nothing was written beside the model")


UNIX_HOST = hasattr(socket, "AF_UNIX") and os.name != "nt"     # the real socket layer: a Unix socket can be made here


class TestPrivateSocket(Base):
    """whisper-server has no key, no Host check and answers every web origin
    (Access-Control-Allow-Origin: *), and its POST /load takes a file path and exits when the file is not a model. On
    127.0.0.1:8093 any web page open in the browser could stop it, use it, and learn which files exist on the computer.
    A build that offers a Unix socket (whisper.cpp v1.9.6) is started on one, in a folder only this user can open,
    which no web page can reach. Any other build, and Windows (no Unix socket there), still gets a port, and the
    page and the log say plainly what that leaves open (rule 3: the program's own --help decides).
    A test that needs a real Unix socket checks, on a host that cannot make one (Windows), what Windows gets instead:
    nothing is skipped."""

    def argv_of(self, status) -> list:
        return TestStartAndStop.argv_of(self, status)

    def windows_instead(self):
        self.assert_on_a_port_and_said(self.make("--sockets"), "Windows")

    def test_a_build_that_offers_a_socket_listens_on_one_in_a_private_folder_and_on_no_port(self):
        if not UNIX_HOST:
            return self.windows_instead()
        srv = self.make("--sockets", system="Linux")
        code, body = srv.start(self.model)
        self.assertEqual(code, 202, body)
        status = self.wait(srv, "running")
        sock = status["socket"]
        self.assertTrue(sock and sock.endswith(".sock"), status)
        self.assertIsNone(status["port"], "no TCP port at all")
        self.assertEqual(status["open_to_pages"], "")
        argv = self.argv_of(status)
        self.assertEqual(argv[argv.index("--host"):], ["--host", sock, "-m", str(self.model),
                                                         "--inference-path", "/inference"])
        self.assertEqual(os.stat(os.path.dirname(sock)).st_mode & 0o777, 0o700, "only this user can open the folder")
        code, answer = srv.transcribe(speech(1.0))
        self.assertEqual((code, answer["text"]), (200, "one two"), answer)
        srv.stop()
        self.assertFalse(os.path.exists(os.path.dirname(sock)), "the folder goes when the program stops")

    def test_the_folder_goes_when_the_program_dies_too(self):
        if not UNIX_HOST:
            return self.windows_instead()
        srv = self.make("--sockets", "--die-on-inference", system="Linux")
        srv.start(self.model)
        sock = self.wait(srv, "running")["socket"]
        self.assertEqual(srv.transcribe(speech(0.5))[0], 502)
        self.wait(srv, "failed")
        end = time.monotonic() + 5
        while os.path.exists(os.path.dirname(sock)) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertFalse(os.path.exists(os.path.dirname(sock)))

    def assert_on_a_port_and_said(self, srv, *words):
        srv.start(self.model)
        status = self.wait(srv, "running")
        self.assertIsNone(status["socket"])
        argv = self.argv_of(status)
        self.assertEqual(argv[argv.index("--host"):argv.index("--host") + 4],
                         ["--host", "127.0.0.1", "--port", str(status["port"])])
        said = status["open_to_pages"]
        self.assertIn("any web page open in your browser can reach it", said)
        for word in words:
            self.assertIn(word, said)
        self.assertIn("[launchpad] " + said, status["log"], "the log says it too")

    def test_a_build_without_the_socket_option_gets_a_port_and_the_page_says_what_that_leaves_open(self):
        if not UNIX_HOST:
            return self.windows_instead()
        self.assert_on_a_port_and_said(self.make(system="Linux"), "v1.9.6")

    def test_windows_gets_a_port_and_says_why(self):
        self.assert_on_a_port_and_said(self.make("--sockets", system="Windows"), "Windows")

    def test_a_program_whose_help_does_not_answer_gets_a_port_after_the_help_timeout(self):
        hangs = self.tmp / "hangs.py"
        hangs.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        shim = make_fake_program(self.bin, "whisper-server", hangs)
        patcher = unittest.mock.patch.dict(os.environ, self.environ(shim), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        srv = whisper_server.WhisperServer(base_port=free_port(), start_timeout=20.0, system="Linux")
        self.addCleanup(srv.stop)
        began = time.monotonic()
        with unittest.mock.patch.object(whisper_server, "HELP_TIMEOUT", 1.0):
            code, body = srv.start(self.model)
        self.assertEqual(code, 202, body)
        self.assertLess(time.monotonic() - began, 5.0, "Start waits for --help no longer than HELP_TIMEOUT")
        self.assertIsNone(body["socket"])
        self.assertIn("any web page open in your browser can reach it", body["open_to_pages"])

    def test_a_socket_path_too_long_for_the_system_gets_a_port_and_says_why(self):
        if not UNIX_HOST:
            return self.windows_instead()
        with unittest.mock.patch.object(whisper_server, "SOCKET_PATH_MAX", 5):
            self.assert_on_a_port_and_said(self.make("--sockets", system="Linux"), "too long")


class TestWatch(Base):
    def test_the_watch_callback_gets_the_childs_pid_again_and_again_while_it_runs(self):
        seen = []
        srv = self.make(watch=seen.append, watch_every=0.05)
        srv.start(self.model)
        self.wait(srv, "running")
        end = time.monotonic() + 10
        while len(seen) < 3 and time.monotonic() < end:
            time.sleep(0.05)
        pid = srv.proc.pid
        self.assertGreaterEqual(len(seen), 3, seen)
        self.assertEqual(set(seen), {pid})
        srv.stop()
        time.sleep(0.2)
        count = len(seen)
        time.sleep(0.3)
        self.assertEqual(len(seen), count, "nothing is watched once it has stopped")

    def test_a_watch_that_raises_does_not_stop_the_watching(self):
        calls = []

        def broken(pid):
            calls.append(pid)
            raise RuntimeError("lsof exploded")
        srv = self.make(watch=broken, watch_every=0.05)
        srv.start(self.model)
        self.wait(srv, "running")
        end = time.monotonic() + 10
        while len(calls) < 2 and time.monotonic() < end:
            time.sleep(0.05)
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(srv.status()["state"], "running")
        self.assertTrue(any("lsof exploded" in line for line in srv.status()["log"]))

    def test_with_no_watch_nothing_is_called(self):
        srv = self.running()
        self.assertIsNone(srv.watch)

    def test_the_default_interval_is_five_seconds(self):
        self.assertEqual(whisper_server.WATCH_EVERY, 5)


class TestTranscribe(Base):
    def test_speech_comes_back_as_text(self):
        srv = self.running(record=True)
        code, body = srv.transcribe(speech(1.0))
        self.assertEqual(code, 200, body)
        self.assertEqual(body["text"], "one two")
        self.assertIsInstance(body["ms"], int)
        posts = [r for r in self.recorded() if r["method"] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["path"], "/inference")
        self.assertEqual(posts[0]["fields"], ["file", "response_format", "temperature"])
        self.assertEqual(posts[0]["values"]["response_format"], "json")
        self.assertEqual(posts[0]["values"]["temperature"], "0")
        self.assertEqual(posts[0]["file_bytes"], len(speech(1.0)))

    def test_silence_comes_back_as_an_empty_text(self):
        srv = self.running()
        code, body = srv.transcribe(speech_audio.wav(speech_audio.silence(1.0)))
        self.assertEqual((code, body["text"]), (200, ""))

    def test_a_big_recording_is_sent_in_pieces_and_arrives_whole(self):
        srv = self.running(record=True)
        wav = speech_audio.wav(speech_audio.silence(10.0))          # 320 KB: more than five 64 KB pieces
        self.assertEqual(srv.transcribe(wav)[0], 200)
        self.assertEqual([r["file_bytes"] for r in self.recorded() if r["method"] == "POST"], [len(wav)])

    def test_nothing_is_sent_unless_it_is_running(self):
        srv = self.make()
        code, body = srv.transcribe(speech())
        self.assertEqual(code, 409)
        self.assertIn("not running", body["error"])
        srv.start(self.model)                                        # starting is not running either
        self.assertEqual(srv.transcribe(speech())[0], 409)

    def test_a_recording_over_the_cap_is_refused_before_it_is_sent(self):
        srv = self.running()
        with unittest.mock.patch.object(whisper_server, "MAX_BODY", 1000):
            code, body = srv.transcribe(speech())
        self.assertEqual(code, 413)
        self.assertIn("larger", body["error"])

    def test_a_server_that_fails_is_a_502_in_words(self):
        srv = self.running("--fail-inference")
        code, body = srv.transcribe(speech())
        self.assertEqual(code, 502)
        self.assertIn("whisper-server", body["error"])
        self.assertIn("HTTP 500", body["error"])
        self.assertEqual(srv.status()["state"], "running", "one failed request does not stop the server")

    def test_audio_the_server_cannot_read_is_a_400_with_its_words(self):
        srv = self.running()
        code, body = srv.transcribe(b"this is not a wav file")
        self.assertEqual(code, 400)
        self.assertIn("failed to read audio data", body["error"])

    def test_a_server_that_dies_while_transcribing_is_a_502_and_the_state_is_failed(self):
        srv = self.running("--die-on-inference")
        code, body = srv.transcribe(speech())
        self.assertEqual(code, 502)
        self.assertIn("did not answer", body["error"])
        status = self.wait(srv, "failed")
        self.assertIn("exit code 3", status["error"])
        self.assertTrue(any("dying while transcribing" in line for line in status["log"]), status["log"])

    def test_the_failure_of_a_server_that_died_while_transcribing_waits_for_its_last_words(self):
        """The reader is held back until transcribe() waits for it: a "failed" state published before that has none
        of the program's last output."""
        srv = whisper_server.WhisperServer()
        srv.proc = unittest.mock.Mock(returncode=3, **{"poll.return_value": 3, "wait.return_value": 3})
        srv.job = {"state": "running", "port": 1}
        srv.reader = unittest.mock.Mock()
        srv.reader.join.side_effect = lambda timeout: srv.log.append("its last words")
        with unittest.mock.patch.object(whisper_server, "forward", return_value=(502, {"error": "did not answer"})):
            self.assertEqual(srv.transcribe(b"x")[0], 502)
        srv.reader.join.assert_called_once_with(whisper_server.LAST_WORDS_WAIT)
        self.assertEqual(srv.job["state"], "failed")
        self.assertIn("its last words", srv.job["error"])

    def test_a_read_that_takes_longer_than_the_timeout_is_a_502(self):
        srv = self.running("--delay", "3")
        code, body = srv.transcribe(speech(), timeout=0.3)
        self.assertEqual(code, 502)
        self.assertIn("did not answer", body["error"])

    def test_a_200_without_text_is_a_502_not_an_empty_transcript(self):
        srv = self.running()
        with unittest.mock.patch.object(whisper_server, "forward", return_value=(200, {"nothing": 1})):
            code, body = srv.transcribe(speech())
        self.assertEqual(code, 502)
        self.assertIn("no text", body["error"])


class Capture(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        Capture.seen.append((self.path, dict(self.headers.items()), body))
        payload = b'{"text": " hello"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *a):
        pass


class TestForward(unittest.TestCase):
    def test_the_request_has_this_hosts_address_no_origin_and_a_multipart_body(self):
        Capture.seen = []
        httpd = http.server.HTTPServer(("127.0.0.1", 0), Capture)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]
        status, answer = whisper_server.forward(port, speech(0.5), 5.0)
        self.assertEqual((status, answer), (200, {"text": " hello"}))
        path, headers, body = Capture.seen[0]
        lowered = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(path, "/inference")
        self.assertEqual(lowered["host"], f"127.0.0.1:{port}")
        self.assertNotIn("origin", lowered)
        self.assertNotIn("referer", lowered)
        self.assertTrue(lowered["content-type"].startswith("multipart/form-data; boundary="), lowered)
        self.assertEqual(int(lowered["content-length"]), len(body))
        self.assertIn(b'name="file"; filename="audio.wav"', body)
        self.assertIn(b'name="response_format"\r\n\r\njson', body)
        self.assertIn(b'name="temperature"\r\n\r\n0', body)
        self.assertNotIn(b"convert", body)

    def test_nothing_listening_is_a_502_in_words(self):
        port = free_port()
        status, answer = whisper_server.forward(port, speech(0.2), 2.0)
        self.assertEqual(status, 502)
        self.assertIn("did not answer", answer["error"])


if __name__ == "__main__":
    unittest.main()
