"""One real llama-server, started by utils/serve.py, answers a chat through the Guard and stops.

LP_REAL_LLAMA_SERVER and LP_REAL_MODEL name the program and a small model (launchpad/tools/real_llama.py fetches
both). Without them the real test is skipped, or fails when LP_REQUIRE_REAL_LLAMA=1 (CI, ubuntu). The other tests here
run everywhere: the same steps against fake_llama_server.py, and the fetch script against stand-in downloads.
"""
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE.parent / "tools"))
import llama_install  # noqa: E402
import real_llama  # noqa: E402
import serve  # noqa: E402
from fakes import free_port  # noqa: E402
from test_guard_run import FAKE, Reader  # noqa: E402

SERVE = str(HERE.parent / "utils" / "serve.py")
# Settings of this computer that would change what serve starts.
SETTINGS = ("EXTRA_ARGS", "UI", "LP_GUARD", "LP_GUARD_MODE", "LP_ALLOW_LAN", "LP_ALLOW_ANY_ARGS", "LP_TRACE_URL")


def temp_dir(case) -> Path:
    path = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, path, True)
    return path


def call(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        conn.request(method, path, body=None if body is None else json.dumps(body).encode(),
                     headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        return r.status, r.read()
    finally:
        conn.close()


class ServeRun:
    def serve_chat_and_stop(self, server: Path, model: Path) -> None:
        tmp = temp_dir(self)
        log, port = tmp / "guard.log", free_port()
        names = [name for name, _ in serve.list_models(model.parent)]
        self.assertIn(model.name, names)
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS and not k.startswith("LLAMA_ARG_")}
        env.update(LLAMA_SERVER=str(server), MODELS_DIR=str(model.parent), PORT=str(port), OPEN_BROWSER="0",
                   STATE_FILE=str(tmp / "state"), LP_GUARD_LOG=str(log))
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        proc = subprocess.Popen([sys.executable, SERVE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env,
                                creationflags=flags, start_new_session=sys.platform != "win32")
        self.addCleanup(proc.wait, 20)
        self.addCleanup(self.kill_group, proc)
        reader = Reader(proc)
        proc.stdin.write(f"{names.index(model.name) + 1}\n1\n")          # the model, then the default interface
        proc.stdin.close()
        private = int(re.search(r"private port (\d+)", reader.wait_for(r"private port \d+", 60)).group(1))
        self.wait_healthy(proc, reader, port)

        status, body = call(port, "POST", "/v1/chat/completions",
                            {"model": "m", "messages": [{"role": "user", "content": "Once"}], "max_tokens": 8})
        self.assertEqual(status, 200, body)
        self.assertGreater(json.loads(body)["usage"]["completion_tokens"], 0, body)
        status, body = call(private, "POST", "/v1/chat/completions",
                            {"model": "m", "messages": [{"role": "user", "content": "Once"}], "max_tokens": 8})
        self.assertEqual(status, 401, body)

        proc.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGTERM)
        self.assertEqual(proc.wait(60), 0, reader.text())
        lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len([x for x in lines if x.get("kind") == "request"]), 1, lines)
        for closed in (port, private):
            with self.assertRaises(OSError, msg=f"port {closed} is still open"):
                socket.create_connection(("127.0.0.1", closed), timeout=5).close()

    def wait_healthy(self, proc, reader, port, timeout=120):
        end = time.monotonic() + timeout
        while time.monotonic() < end and proc.poll() is None:
            with contextlib.suppress(OSError, http.client.HTTPException):
                if call(port, "GET", "/health")[0] == 200:
                    return
            time.sleep(0.2)
        self.fail("llama-server did not get ready:\n" + "\n".join(reader.lines[-30:]))

    @staticmethod
    def kill_group(proc):
        """serve and the llama-server it started, so a failed test leaves neither behind."""
        if sys.platform == "win32":
            proc.kill()
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)


class TestRealLlamaServer(ServeRun, unittest.TestCase):
    def test_a_real_llama_server_answers_one_chat_through_the_guard_and_stops(self):
        server, model = os.environ.get("LP_REAL_LLAMA_SERVER"), os.environ.get("LP_REAL_MODEL")
        if not server or not model:
            why = "LP_REAL_LLAMA_SERVER and LP_REAL_MODEL are not both set (launchpad/tools/real_llama.py fetches them)"
            if os.environ.get("LP_REQUIRE_REAL_LLAMA") == "1":
                self.fail(why)
            self.skipTest(why)
        self.serve_chat_and_stop(Path(server), Path(model))


class TestTheStepsWithTheFake(ServeRun, unittest.TestCase):
    def test_the_same_steps_pass_with_the_fake_llama_server(self):
        if sys.platform == "win32":
            self.skipTest("serve needs one program file as LLAMA_SERVER: the wrapper around the fake is a shell script")
        tmp = temp_dir(self)
        server = tmp / "llama-server"
        server.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(FAKE)} "$@"\n', encoding="utf-8")
        server.chmod(0o755)
        model = tmp / "models" / "tiny-Q4_K_M.gguf"
        model.parent.mkdir()
        model.write_bytes(b"not really a model")
        self.serve_chat_and_stop(server, model)

    def test_a_required_run_without_the_program_fails_and_an_optional_one_is_skipped(self):
        name = "test_a_real_llama_server_answers_one_chat_through_the_guard_and_stops"
        for required, failures, skipped in (("1", 1, 0), ("", 0, 1)):
            with self.subTest(required=required), mock.patch.dict(os.environ, {"LP_REQUIRE_REAL_LLAMA": required,
                                                                              "LP_REAL_LLAMA_SERVER": ""}):
                result = unittest.TestResult()
                TestRealLlamaServer(name).run(result)
                self.assertEqual((len(result.failures), len(result.skipped)), (failures, skipped), result.errors)


class TestFetchScript(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir(self)
        self.name = "llama-b13368-bin-ubuntu-x64.tar.gz"
        self.archive = self.tmp / self.name
        with tarfile.open(self.archive, "w:gz") as tar:
            info = tarfile.TarInfo("llama-b13368/llama-server")
            info.size, info.mode = 4, 0o755
            tar.addfile(info, io.BytesIO(b"fake"))
        self.pin = self.tmp / "pin.json"
        self.pin.write_text(json.dumps({"tag": "b13368", "assets": {
            self.name: hashlib.sha256(self.archive.read_bytes()).hexdigest()}}), encoding="utf-8")
        self.model = b"a stand-in model"
        for attr, value in (("MODEL_SIZE", len(self.model)), ("MODEL_SHA256", hashlib.sha256(self.model).hexdigest())):
            patch = mock.patch.object(real_llama, attr, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.asked = []

    def release(self, tag):
        url = f"{llama_install.DOWNLOAD_PREFIX}{tag}/{self.name}"
        return {"tag_name": tag, "assets": [{
            "name": self.name, "browser_download_url": url, "size": self.archive.stat().st_size,
            "digest": "sha256:" + hashlib.sha256(self.archive.read_bytes()).hexdigest()}]}

    def run_script(self, *args, model=None):
        def fetch_json(url):
            self.asked.append(url)
            return self.release("b13368")

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = real_llama.main([str(self.tmp / "out"), *args], pin=self.pin, system="Linux", machine="x86_64",
                                   fetch=lambda url, limit: (self.model if model is None else model)[:limit],
                                   fetch_json=fetch_json, version=lambda argv: (True, "version: 13368"),
                                   fetch_file=lambda url, dest, progress=None: shutil.copyfile(self.archive, dest))
        self.err = err.getvalue()
        return code

    def test_the_pinned_build_and_the_model_are_put_in_the_folder(self):
        self.assertEqual(self.run_script(), 0, self.err)
        self.assertEqual(self.asked, [llama_install.RELEASE_BY_TAG.format(tag="b13368")])
        self.assertEqual((self.tmp / "out" / "bin" / "llama-server").read_bytes(), b"fake")
        self.assertEqual((self.tmp / "out" / "models" / real_llama.MODEL_NAME).read_bytes(), self.model)

    def test_latest_asks_for_the_latest_release_and_ignores_the_pin(self):
        self.pin.unlink()
        self.assertEqual(self.run_script("--latest"), 0, self.err)
        self.assertEqual(self.asked, [llama_install.LATEST_RELEASE])

    def test_a_missing_pin_file_fails_instead_of_taking_the_latest(self):
        self.pin.unlink()
        self.assertEqual(self.run_script(), 1)
        self.assertEqual(self.asked, [])

    def test_an_archive_that_does_not_match_the_pin_fails(self):
        self.pin.write_text(json.dumps({"tag": "b13368", "assets": {self.name: "0" * 64}}), encoding="utf-8")
        self.assertEqual(self.run_script(), 1)
        self.assertFalse((self.tmp / "out" / "bin" / "llama-server").exists())

    def test_a_model_with_another_size_or_hash_is_refused(self):
        for wrong in (self.model + b"x", b"b" + self.model[1:], b""):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.run_script(model=wrong), 1)
                self.assertFalse((self.tmp / "out" / "models").exists())

    def test_bad_arguments_exit_1(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(real_llama.main([]), 1)

    def test_the_token_goes_to_api_github_com_only_and_is_not_redirected(self):
        environ = {"GITHUB_TOKEN": "secret"}
        sent = real_llama.github_request("https://api.github.com/repos/x", environ)
        self.assertEqual(sent.unredirected_hdrs, {"Authorization": "Bearer secret"})
        self.assertNotIn("Authorization", sent.headers)
        for url in ("http://api.github.com/x", "https://github.com/x", "https://api.github.com.example.org/x",
                    "https://api.github.com@example.org/x"):
            with self.subTest(url=url):
                self.assertFalse(real_llama.github_request(url, environ).has_header("Authorization"))

    def test_the_pin_file_is_one_the_installer_accepts(self):
        pin, bad = llama_install.load_pin(real_llama.PIN)
        self.assertEqual(bad, "")
        self.assertEqual(list(pin["assets"]), [f"llama-{pin['tag']}-bin-ubuntu-x64.tar.gz"])


if __name__ == "__main__":
    unittest.main()
