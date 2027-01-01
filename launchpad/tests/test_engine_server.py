"""Tests for launchpad/engines/engine_server.py: what every engine server shares.

The protections are the setup page's: this computer only, its own Host, no other web page, the body read before a
refusal (rule 8), replies in small pieces (rule 9). Also checks that the template engine starts with them.
"""
import contextlib
import http.client
import importlib.util
import io
import json
import os
import socket
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINES = HERE.parent / "engines"
sys.path.insert(0, str(ENGINES))
import engine_server  # noqa: E402


def load_entry(folder: str, module: str):
    """An engine's server.py under its own module name, so two engines' server.py never collide."""
    spec = importlib.util.spec_from_file_location(module, ENGINES / folder / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Running:
    """A server on a free port in a thread, stopped by the test's cleanup."""

    def __init__(self, case: unittest.TestCase, server):
        self.server = server
        self.port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        case.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5)))

    def call(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            sent = {"Host": f"127.0.0.1:{self.port}"}
            sent.update(headers or {})
            conn.request(method, path, body=body, headers=sent)
            reply = conn.getresponse()
            return reply.status, json.loads(reply.read().decode("utf-8") or "null"), reply
        finally:
            conn.close()


def echo(body: bytes):
    return 200, {"size": len(body)}


class TestEngineServer(unittest.TestCase):
    def start(self, **kw):
        options = dict(name="demo", health=lambda: {"status": "ok"}, post_routes={"/echo": echo})
        options.update(kw)
        return Running(self, engine_server.make_server(0, **options))

    def test_a_route_that_asks_for_the_query_gets_it_parsed_and_others_do_not(self):
        def named(body, query):
            return 200, {"stream": query.get("stream", [""])[0], "size": len(body)}
        named.wants_query = True
        run = self.start(post_routes={"/echo": echo, "/named": named})
        self.assertEqual(run.call("POST", "/named?stream=abc&x=1", body=b"hi")[:2], (200, {"stream": "abc", "size": 2}))
        self.assertEqual(run.call("POST", "/named", body=b"")[1], {"stream": "", "size": 0})
        self.assertEqual(run.call("POST", "/echo?stream=abc", body=b"hi")[:2], (200, {"size": 2}))

    def test_listens_on_this_computer_only_and_does_not_share_a_port(self):
        run = self.start()
        self.assertEqual(run.server.server_address[0], "127.0.0.1")
        self.assertFalse(engine_server.LocalServer.allow_reuse_address)

    def test_health_and_a_post_route_answer_json(self):
        run = self.start()
        self.assertEqual(run.call("GET", "/health")[:2], (200, {"status": "ok"}))
        status, data, reply = run.call("POST", "/echo", body=b"abc")
        self.assertEqual((status, data), (200, {"size": 3}))
        self.assertEqual(reply.getheader("Content-Type"), "application/json; charset=utf-8")
        self.assertEqual(reply.getheader("X-Content-Type-Options"), "nosniff")

    def test_another_host_name_is_refused(self):
        run = self.start()
        for host in ("evil.example:80", f"evil.example:{run.port}", "127.0.0.1:1"):
            with self.subTest(host=host):
                status, data, _ = run.call("GET", "/health", headers={"Host": host})
                self.assertEqual(status, 403)
                self.assertIn("127.0.0.1", data["error"])

    def test_another_web_page_is_refused_and_its_body_read_first(self):
        run = self.start()
        status, data, _ = run.call("POST", "/echo", body=b"x" * 200_000, headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertIn("another web page", data["error"])
        own = f"http://localhost:{run.port}"
        self.assertEqual(run.call("POST", "/echo", body=b"x", headers={"Origin": own})[0], 200)

    def test_a_refused_body_is_read_and_dropped_not_kept_in_memory(self):
        """A web page's fetch(no-cors) with a big body, refused for its Origin or Host, must not be kept in memory
        (eight at once could hold 250 MB). It is read (rule 8), then dropped."""
        import tracemalloc
        run = self.start(max_body=64 * 1024 * 1024)
        body = b"x" * (30 * 1024 * 1024)
        tracemalloc.start()
        try:
            for headers in ({"Origin": "https://evil.example"}, {"Host": "evil.example:80"}):
                tracemalloc.reset_peak()
                self.assertEqual(run.call("POST", "/echo", body=body, headers=headers)[0], 403)
                peak = tracemalloc.get_traced_memory()[1]
                self.assertLess(peak, 8 * 1024 * 1024, f"a refused body was kept: peak {peak} bytes")
        finally:
            tracemalloc.stop()

    def test_a_body_over_the_cap_gets_413_not_a_reset(self):
        run = self.start(max_body=1000)
        status, data, _ = run.call("POST", "/echo", body=b"x" * 300_000)
        self.assertEqual(status, 413)
        self.assertIn("larger", data["error"])

    def test_unknown_paths_say_what_the_engine_answers(self):
        run = self.start()
        status, data, _ = run.call("GET", "/nothing")
        self.assertEqual(status, 404)
        self.assertIn("/echo", data["error"])
        self.assertEqual(run.call("POST", "/nothing", body=b"x")[0], 404)

    def test_a_failing_handler_is_a_500_in_words_and_the_server_keeps_going(self):
        def boom(body):
            raise ValueError("bad page")
        run = self.start(post_routes={"/echo": boom})
        status, data, _ = run.call("POST", "/echo", body=b"x")
        self.assertEqual(status, 500)
        self.assertIn("ValueError: bad page", data["error"])
        self.assertEqual(run.call("GET", "/health")[0], 200)

    def test_a_large_reply_arrives_whole(self):
        big = "y" * 500_000
        run = self.start(post_routes={"/echo": lambda body: (200, {"text": big})})
        self.assertEqual(run.call("POST", "/echo", body=b"x")[1]["text"], big)

    def test_binds_without_a_host_name_lookup(self):
        """HTTPServer.server_bind calls socket.getfqdn(), which took tens of seconds on the macOS CI runner (see
        fake_llama_server.py): an engine started from the setup page stayed "Starting" that long. It only needs to bind."""
        import socket
        with unittest.mock.patch.object(socket, "getfqdn", side_effect=AssertionError("getfqdn called")):
            server = engine_server.make_server(0, name="demo", health=lambda: {}, post_routes={})
        self.addCleanup(server.server_close)
        self.assertEqual(server.server_address[0], "127.0.0.1")


class TestTemplate(unittest.TestCase):
    def test_the_template_engine_starts_and_answers_with_a_fake(self):
        template = load_entry("_template", "engine_template")
        run = Running(self, template.make_server(0, work=lambda body: {"bytes": len(body)}))
        self.assertEqual(run.call("GET", "/health")[1]["engine"], "template")
        self.assertEqual(run.call("POST", "/v1/run", body=b"abcd")[1], {"bytes": 4})


class TestHandedOverSocket(unittest.TestCase):
    def test_serves_on_a_socket_that_was_bound_for_it(self):
        held = socket.socket()
        held.bind(("127.0.0.1", 0))
        port = held.getsockname()[1]
        server = engine_server.make_server(0, name="t", health=lambda: {"status": "ok"}, post_routes={}, sock=held)
        self.addCleanup(server.server_close)
        self.assertEqual((server.server_address[1], server.server_port), (port, port))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", "/health")
        self.assertEqual(conn.getresponse().status, 200)

    def test_fd_names_an_inherited_socket(self):
        held = socket.socket()
        held.bind(("127.0.0.1", 0))
        name = held.getsockname()
        got = engine_server.listen_socket(f"fd:{held.detach()}")
        self.addCleanup(got.close)
        self.assertEqual(got.getsockname(), name)
        self.assertIsNone(engine_server.listen_socket(None))

    def test_stdin_says_the_pid_then_takes_the_shared_socket(self):
        data = io.TextIOWrapper(io.BytesIO(b"shared"))
        out = io.StringIO()
        with unittest.mock.patch.object(sys, "stdin", data), contextlib.redirect_stdout(out), \
                unittest.mock.patch.object(socket, "fromshare", create=True, return_value="sock") as fromshare:
            self.assertEqual(engine_server.listen_socket("stdin"), "sock")
        fromshare.assert_called_once_with(b"shared")
        self.assertEqual(out.getvalue(), f"{engine_server.ASK}{os.getpid()}\n")

    def test_every_engine_takes_the_handed_over_socket(self):
        for folder in ("ocria", "transcribe", "_template"):
            with self.subTest(engine=folder):
                self.assertIn("--listen-socket", (ENGINES / folder / "server.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
