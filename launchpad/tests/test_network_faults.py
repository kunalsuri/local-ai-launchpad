"""Every way an answer from the internet can break, against every function that reads one.

A stand-in server sends real bytes over a real socket, so urllib and http.client fail the way they do in life: a
patched function that raises OSError only shows what its author expected. http.client raises errors of its own
(IncompleteRead, BadStatusLine, LineTooLong) that are not OSErrors, so they passed every `except OSError` around a request:
a Hugging Face answer cut off half-way ended the program with a traceback.
"""
import contextlib
import http.client
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import chat_server  # noqa: E402
import downloads  # noqa: E402
import engine_host  # noqa: E402
import hub  # noqa: E402
import llama_install  # noqa: E402
import model_setup  # noqa: E402
import state  # noqa: E402
import whisper_server  # noqa: E402

OK = b"HTTP/1.1 200 OK\r\nConnection: close\r\n"
# name -> the bytes the server sends before it closes the connection. No one of them is a usable JSON answer.
FAULTS = {
    "closed without a word": b"",
    "not HTTP": b"SSH-2.0-OpenSSH_9.9\r\n\r\n",
    "a header line without end": OK + b"X-Long: " + b"a" * 70000 + b"\r\n\r\n",
    "chunked, cut off": OK + b"Transfer-Encoding: chunked\r\n\r\nff\r\n{\"id\": \"a/b\"",
    "chunked, no size": OK + b"Transfer-Encoding: chunked\r\n\r\nzz\r\n{}",
    "shorter than its length": OK + b"Content-Length: 500\r\n\r\n{\"id\": \"a/b\"",
    "not UTF-8": OK + b"\r\n{\"id\": \"\xff\xfe\"}",
    "JSON nested without end": OK + b"\r\n" + b"[" * 200000,
    "a login page": OK + b"\r\n<html>Sign in to the network</html>",
    "a server error": b"HTTP/1.1 503 Busy\r\nConnection: close\r\nContent-Length: 0\r\n\r\n",
}


class FaultCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.enterContext(mock.patch.dict(os.environ, {"LP_HTTP_TIMEOUT": "10", "MODELS_DIR": str(self.tmp / "models"),
                                                       "STATE_FILE": str(self.tmp / "state")}))

    def serve(self, answer: bytes) -> str:
        """A server that gives every request these bytes and closes. -> its address."""
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)

        def work():
            while True:
                try:
                    conn, _ = listener.accept()
                except OSError:
                    return                                  # the test is over
                with conn:
                    try:
                        with conn.makefile("rb") as asked:      # all of it: a body left unread resets the connection
                            length = 0
                            while (line := asked.readline()).strip():
                                if line.lower().startswith(b"content-length:"):
                                    length = int(line.split(b":")[1])
                            asked.read(length)
                        for at in range(0, len(answer), 65536):         # rule 9
                            conn.sendall(answer[at:at + 65536])
                    except OSError:
                        pass                                # the reader had seen enough
        threading.Thread(target=work, daemon=True).start()
        return f"http://127.0.0.1:{listener.getsockname()[1]}"

    def each(self, body):
        """body(name, address) for every fault, each as a subtest."""
        for name, answer in FAULTS.items():
            with self.subTest(name):
                body(name, self.serve(answer))


class TestHubFaults(FaultCase):
    def test_a_broken_json_answer_is_no_answer_with_a_reason(self):
        def body(_, url):
            self.assertIsNone(hub.http_json(url + "/api/models"))
            self.assertIn("127.0.0.1", hub.last_failure())
            self.assertNotIn("No usable answer", hub.last_failure(), "a cause was seen, so it is named")
        self.each(body)

    def test_a_broken_web_page_never_raises(self):
        self.each(lambda _, url: self.assertIsInstance(hub.http_text(url + "/library") or "", str))

    def test_a_broken_model_header_is_said_in_the_row(self):
        def body(_, url):
            with mock.patch.object(hub, "HF_BASE", url):
                meta, why = model_setup.remote_header("a/b", "m.gguf")
            self.assertIsNone(meta)
            self.assertIn("m.gguf", why)
        self.each(body)

    def test_a_broken_download_is_a_result_and_can_be_tried_again(self):
        """The state file must not say "downloading" for a transfer that is over, and no unchecked file may appear."""
        def body(_, url):
            state.update({"dl_state": "", "dl_active": ""})
            with mock.patch.object(hub, "HF_BASE", url), mock.patch.object(hub, "published_hashes", lambda repo: {"m.gguf": "0" * 64}), \
                    mock.patch.object(downloads, "err", lambda text: None):
                got = downloads.run("a/b", [("m.gguf", 500)], track=state.track("M"))
            self.assertIn(got.error, ("network", "size", "checksum"))
            self.assertEqual((state.get("dl_active"), state.get("dl_state")), ("0", "error"))
            self.assertEqual(list((self.tmp / "models").glob("*.gguf")), [])
        self.each(body)


class TestGitHubFaults(FaultCase):
    """llama_install reads GitHub with its own opener. Its callers catch (OSError, ValueError), so that is the contract."""

    def test_a_broken_answer_raises_only_what_the_callers_catch(self):
        def body(_, url):
            with self.assertRaises((OSError, ValueError)):
                llama_install.http_json(url, timeout=10)
            for read in (lambda: llama_install.http_text(url, timeout=10), lambda: llama_install.fetch_file(url, self.tmp / "a.zip")):
                with contextlib.suppress(OSError, ValueError):      # some faults still give text or a file: its hash is checked later
                    read()
        with mock.patch.object(llama_install, "download_url_ok", lambda url, prefix="": True):
            self.each(body)

    def test_the_faults_do_include_errors_that_are_not_oserrors(self):
        """Without this the tests above could pass because the stand-in server became too polite."""
        seen = set()

        def body(_, url):
            conn = http.client.HTTPConnection(url.removeprefix("http://"), timeout=10)
            self.addCleanup(conn.close)
            try:
                conn.request("GET", "/")
                conn.getresponse().read()
            except Exception as e:                          # noqa: BLE001 - which ones is the question
                seen.add(type(e).__name__)
        self.each(body)
        self.assertLessEqual({"IncompleteRead", "BadStatusLine", "LineTooLong"}, seen)


class TestLocalFaults(FaultCase):
    """A program on a port of this computer: llama-server, an engine, MLflow, or something else that took the port. Its
    callers expect an answer without JSON, never an exception."""

    def test_a_broken_answer_is_never_an_exception(self):
        engine = engine_host.EngineHost("Linux", {}, None, None, None, None, 8000)
        engine.LABEL = "engine"
        reads = {
            "chat_server.http_post_json": (lambda port: chat_server.http_post_json(port, "/x", {}, 10), (None, (200, None), (503, None))),
            "chat_server.http_probe": (lambda port: chat_server.http_probe(port)[0].partition(" (model")[0] == "another llama-server", (False,)),
            "chat_server.ChatServer._modalities": (lambda port: chat_server.ChatServer._modalities(None, port), ({},)),
            "engine_host.health": (lambda port: engine_host.health(port, 10), (None, (200, None), (503, None))),
            "engine_host.EngineHost._forward": (lambda port: engine._forward(port, "POST", "/x", b"", 10)[0], (502,)),
            "whisper_server.health": (lambda port: whisper_server.health(port, 10), (None, (200, None), (503, None))),
            "whisper_server.forward": (lambda port: whisper_server.forward(port, b"RIFF", 10)[0], (502,)),
        }

        def body(_, url):
            for name, (read, allowed) in reads.items():
                with self.subTest(name):
                    self.assertIn(read(int(url.rpartition(":")[2])), allowed)
        self.each(body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
