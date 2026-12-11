"""Tests for launchpad/engines/engine_server.py: what every engine server shares (D-10 rule 3).

The protections are the setup page's: this computer only, its own Host, no other web page, the body read before a
refusal (rule 8), replies in small pieces (rule 9). Also checks that the template engine starts with them.
"""
import http.client
import importlib.util
import json
import sys
import threading
import unittest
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


def get_raw(port: int, path: str, host: str | None = None):
    """-> (status, headers, body bytes) for a GET, without reading the body as JSON."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path, headers={"Host": host or f"127.0.0.1:{port}"})
        reply = conn.getresponse()
        return reply.status, reply, reply.read()
    finally:
        conn.close()


class TestEnginePage(unittest.TestCase):
    """An engine may serve one page of its own at GET /. The page then talks to the engine from the engine's own
    origin, so the rule that refuses every other web page (Origin) stays as it is (backlog B-82)."""

    def start_with_page(self, html: bytes):
        import tempfile
        folder = Path(tempfile.mkdtemp(prefix="lp-engine-page-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        page = folder / "index.html"
        page.write_bytes(html)
        server = engine_server.make_server(0, name="demo", health=lambda: {"status": "ok"},
                                           post_routes={"/echo": echo}, page=page)
        return Running(self, server), page

    def test_the_page_is_served_at_the_root_with_a_policy_that_runs_only_its_own_script(self):
        run, _ = self.start_with_page(b"<!doctype html><p>hi</p><script>go()</script>")
        for path in ("/", "/index.html"):
            with self.subTest(path=path):
                status, reply, body = get_raw(run.port, path)
                self.assertEqual(status, 200)
                self.assertEqual(reply.getheader("Content-Type"), "text/html; charset=utf-8")
                csp = reply.getheader("Content-Security-Policy")
                nonce = csp.split("'nonce-")[1].split("'")[0]
                self.assertIn(f'<script nonce="{nonce}">go()</script>'.encode(), body)
                for rule in ("default-src 'none'", "connect-src 'self'", "frame-ancestors 'none'", "form-action 'none'"):
                    self.assertIn(rule, csp)
                self.assertNotIn("unsafe-eval", csp)
                self.assertEqual(reply.getheader("X-Frame-Options"), "DENY")
                self.assertEqual(reply.getheader("Cache-Control"), "no-store")
                self.assertEqual(reply.getheader("Referrer-Policy"), "no-referrer")
                self.assertEqual(reply.getheader("X-Content-Type-Options"), "nosniff")

    def test_each_answer_gets_a_new_nonce(self):
        run, _ = self.start_with_page(b"<script>go()</script>")
        first = get_raw(run.port, "/")[1].getheader("Content-Security-Policy")
        second = get_raw(run.port, "/")[1].getheader("Content-Security-Policy")
        self.assertNotEqual(first, second)

    def test_the_page_is_refused_under_another_host_name(self):
        """DNS rebinding: a site that points its own name at 127.0.0.1 must not get the page (and so its script)."""
        run, _ = self.start_with_page(b"<p>hi</p>")
        status, _, body = get_raw(run.port, "/", host=f"evil.example:{run.port}")
        self.assertEqual(status, 403)
        self.assertIn(b"127.0.0.1", body)

    def test_a_large_page_arrives_whole(self):
        big = b"<p>" + b"z" * 300_000 + b"</p>"
        run, _ = self.start_with_page(big)
        self.assertEqual(get_raw(run.port, "/")[2], big)

    def test_a_page_that_is_gone_is_said_in_words(self):
        run, page = self.start_with_page(b"<p>hi</p>")
        page.unlink()
        status, _, body = get_raw(run.port, "/")
        self.assertEqual(status, 404)
        self.assertIn(b"index.html", body)
        self.assertEqual(run.call("GET", "/health")[0], 200)

    def test_without_a_page_the_root_is_a_404_that_says_what_the_engine_answers(self):
        run = Running(self, engine_server.make_server(0, name="demo", health=lambda: {}, post_routes={"/echo": echo}))
        status, data, _ = run.call("GET", "/")
        self.assertEqual(status, 404)
        self.assertIn("GET /health", data["error"])

    def test_with_a_page_the_404_names_it(self):
        run, _ = self.start_with_page(b"<p>hi</p>")
        status, data, _ = run.call("GET", "/nothing")
        self.assertEqual(status, 404)
        self.assertIn("GET /", data["error"])
        self.assertIn("/echo", data["error"])


class TestRun(unittest.TestCase):
    def ready_line(self, **kw) -> str:
        import contextlib
        import io

        class Stops:
            server_address = ("127.0.0.1", 8091)
            serve_forever = staticmethod(lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
            server_close = staticmethod(lambda: None)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            engine_server.run(Stops(), "Demo", **kw)
        return out.getvalue()

    def test_an_engine_with_a_page_says_which_address_to_open(self):
        self.assertIn("Open http://127.0.0.1:8091/ in your browser", self.ready_line(has_page=True))
        self.assertIn("GET /health", self.ready_line())


class TestTemplate(unittest.TestCase):
    def test_the_template_engine_starts_and_answers_with_a_fake(self):
        template = load_entry("_template", "engine_template")
        run = Running(self, template.make_server(0, work=lambda body: {"bytes": len(body)}))
        self.assertEqual(run.call("GET", "/health")[1]["engine"], "template")
        self.assertEqual(run.call("POST", "/v1/run", body=b"abcd")[1], {"bytes": 4})


if __name__ == "__main__":
    unittest.main()
