"""Tests for the guard's trace export (guard.py: trace_target, build_otlp, TraceExporter, Guard.start_traces).

Every exchange the Guard reviews can become one OpenTelemetry trace that is POSTed (OTLP/HTTP JSON) to a local MLflow
server. These tests never need a real MLflow: a small http.server on a free port (port 0) plays it and writes down
what it was sent (rule 2). Failures (nothing listening, HTTP 500, a slow server, a full queue) must never raise, never
change what the client receives or what the log holds, and are counted (rule 5).
"""
import http.client
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import chat_server  # noqa: E402
import guard  # noqa: E402

HEX32, HEX16 = re.compile(r"[0-9a-f]{32}"), re.compile(r"[0-9a-f]{16}")
CHAT = {"choices": [{"message": {"role": "assistant", "content": "the reply text"}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7}}
TOOL_CHAT = {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
    {"id": "1", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": "a.txt"})}},
    {"id": "2", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": "ls " + "x" * 900})}}]}}],
    "usage": {"prompt_tokens": 20, "completion_tokens": 5}}
REQUEST = b'{"model": "coder", "messages": [{"role": "user", "content": "the prompt text"}]}'


def exchange(**over):
    """An exchange as Guard.review hands it on (the log line's fields plus time, path and tools)."""
    base = {"gen_ai.operation.name": "chat", "gen_ai.provider.name": "llama.cpp", "gen_ai.request.model": "coder",
            "gen_ai.usage.input_tokens": 11, "gen_ai.usage.output_tokens": 7, "http.response.status_code": 200,
            "duration_ms": 1500, "client": "other", "findings": 0, "blocked": False,
            "time": 1_800_000_000.25, "path": "/v1/chat/completions", "tools": []}
    base.update(over)
    return base


def attrs(span):
    """OTLP attribute list -> {key: python value}."""
    out = {}
    for a in span["attributes"]:
        (kind, value), = a["value"].items()
        out[a["key"]] = int(value) if kind == "intValue" else value
    return out


def spans_of(body):
    (rs,) = body["resourceSpans"]
    (ss,) = rs["scopeSpans"]
    return ss["spans"]


class QuickServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class FakeMlflow(BaseHTTPRequestHandler):
    """Plays MLflow 3.18.1's routes the exporter uses. server.cfg changes how it answers; server.seen lists
    (method, path, headers, body) of every request."""

    def log_message(self, *_a):
        pass

    def reply(self, code, body: bytes, ctype="application/json"):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            for i in range(0, len(body), 65536):                 # rule 9: small writes
                self.wfile.write(body[i:i + 65536])
        except OSError:
            self.server.cut = True                               # the client stopped reading (slow or huge case)

    def note(self, body=b""):
        self.server.seen.append((self.command, self.path, dict(self.headers.items()), body))

    def do_GET(self):
        self.note()
        cfg = self.server.cfg
        if self.path == "/health":
            if cfg.get("health_fail", 0) > 0:                   # answers 503 this many times, then OK
                cfg["health_fail"] -= 1
                return self.reply(503, b"starting", "text/plain")
            return self.reply(cfg.get("health_code", 200), cfg.get("health", b"OK"), "text/plain")
        if self.path == "/version":                              # MLflow answers its version as plain text
            return self.reply(200, cfg.get("version", b"3.18.1"), "text/html; charset=utf-8")
        if self.path.startswith("/api/2.0/mlflow/experiments/get-by-name?experiment_name=launchpad"):
            if "lookup" in cfg:
                return self.reply(200, cfg["lookup"])
            if self.server.experiment:
                stage = cfg.get("stage", "active")
                return self.reply(200, json.dumps({"experiment": {"experiment_id": self.server.experiment,
                                                                  "name": "launchpad", "lifecycle_stage": stage}}).encode())
            return self.reply(404, b'{"error_code": "RESOURCE_DOES_NOT_EXIST"}')
        self.reply(404, b"{}")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))       # rule 8: read before answering
        self.note(body)
        cfg = self.server.cfg
        if self.path == "/api/2.0/mlflow/experiments/create":
            self.server.experiment = "7"
            return self.reply(200, b'{"experiment_id": "7"}')
        if self.path == "/v1/traces":
            if cfg.get("delay"):
                time.sleep(cfg["delay"])
            if cfg.get("huge"):                                  # a reply far larger than anyone should read
                return self.reply(200, b"x" * cfg["huge"])
            return self.reply(cfg.get("traces_code", 200), b"{}")
        self.reply(404, b"{}")


class MlflowBase(unittest.TestCase):
    def setUp(self):
        self.ml = QuickServer(("127.0.0.1", 0), FakeMlflow)
        self.ml.cfg, self.ml.seen, self.ml.experiment, self.ml.cut = {}, [], "", False
        threading.Thread(target=self.ml.serve_forever, daemon=True).start()
        self.addCleanup(self.ml.server_close)
        self.addCleanup(self.ml.shutdown)
        self.port = self.ml.server_address[1]
        self.notes = []

    def exporter(self, port=None, **kw):
        kw.setdefault("backoff", (0.05,))
        ex = guard.TraceExporter(self.port if port is None else port, chat_server.http_get, chat_server.http_post_json,
                                 note=self.notes.append, **kw)
        self.addCleanup(ex.stop, 0)
        return ex

    def wait(self, cond, limit=10.0):
        end = time.monotonic() + limit
        while not cond() and time.monotonic() < end:
            time.sleep(0.02)
        return cond()

    def traces(self):
        return [s for s in self.ml.seen if s[1] == "/v1/traces"]


class TestTarget(unittest.TestCase):
    """LP_TRACE_URL: where traces go. This computer only; `off` turns it off."""

    def test_the_default_is_mlflows_port_on_this_computer(self):
        self.assertEqual(guard.trace_target({}), (5055, ""))
        self.assertEqual(guard.trace_target({"LP_TRACE_URL": ""}), (5055, ""))

    def test_loopback_addresses_are_accepted(self):
        for value, port in (("http://127.0.0.1:6000", 6000), ("http://localhost:6001/", 6001),
                            (" http://LOCALHOST:6002 ", 6002), ("http://127.0.0.1", 80)):
            with self.subTest(value=value):
                self.assertEqual(guard.trace_target({"LP_TRACE_URL": value}), (port, ""))

    def test_off_turns_it_off_without_a_message(self):
        for value in ("off", "OFF", " off "):
            self.assertEqual(guard.trace_target({"LP_TRACE_URL": value}), (0, ""))

    def test_any_other_host_is_refused_with_a_plain_message(self):
        for value in ("http://192.168.1.5:5055", "http://example.com:5055", "https://127.0.0.1:5055",
                      "http://127.0.0.1.example.com:5055", "http://127.0.0.1:5055/prefix", "http://[::1]:5055",
                      "http://127.0.0.1:99999", "127.0.0.1:5055", "http://user@127.0.0.1:5055"):
            with self.subTest(value=value):
                port, why = guard.trace_target({"LP_TRACE_URL": value})
                self.assertEqual(port, 0)
                self.assertIn("LP_TRACE_URL", why)
                self.assertIn("this computer", why)

    def test_a_refused_value_is_shown_without_a_password_or_query(self):
        """The message goes into the log and onto the Guard page: a user:password@ or ?token= in the value must not."""
        for value in ("http://user:hunter2@10.0.0.2:5055/x?token=abc#frag", "https://hunter2@example.com/?token=abc",
                      "http://u:hunter2@127.0.0.1:5055"):
            with self.subTest(value=value):
                port, why = guard.trace_target({"LP_TRACE_URL": value})
                self.assertEqual(port, 0)
                for secret in ("hunter2", "token=abc", "frag", "user:"):
                    self.assertNotIn(secret, why)
        _, why = guard.trace_target({"LP_TRACE_URL": "http://10.0.0.2:5055/x"})
        self.assertIn("http://10.0.0.2:5055/x", why, "a value with nothing secret in it is shown as it was")


class TestContentSetting(unittest.TestCase):
    """LP_TRACE_CONTENT: text in traces has its own switch, separate from what the Guard keeps in its own log."""

    def test_exactly_one_turns_it_on(self):
        for value, on in (("1", True), ("0", False), ("true", False), ("", False), (None, False)):
            with self.subTest(value=value):
                self.assertEqual(guard.trace_content({} if value is None else {"LP_TRACE_CONTENT": value}), on)

    def test_the_guard_log_switch_does_not_turn_it_on(self):
        self.assertFalse(guard.trace_content({"LP_GUARD_LOG_CONTENT": "1"}))


class TestBuildOtlp(unittest.TestCase):
    def test_one_trace_with_a_root_client_span_and_genai_attributes(self):
        body = guard.build_otlp(exchange())
        (root,) = spans_of(body)
        self.assertRegex(root["traceId"], HEX32)
        self.assertRegex(root["spanId"], HEX16)
        self.assertNotIn("parentSpanId", root)
        self.assertEqual(root["name"], "chat coder")
        self.assertEqual(root["kind"], 3, "SPAN_KIND_CLIENT")
        end = 1_800_000_000_250_000_000
        self.assertEqual((root["startTimeUnixNano"], root["endTimeUnixNano"]), (str(end - 1_500_000_000), str(end)))
        a = attrs(root)
        self.assertEqual((a["gen_ai.operation.name"], a["gen_ai.provider.name"], a["gen_ai.request.model"]),
                         ("chat", "llama.cpp", "coder"))
        self.assertEqual((a["gen_ai.usage.input_tokens"], a["gen_ai.usage.output_tokens"]), (11, 7))
        self.assertEqual(a["http.response.status_code"], 200)
        self.assertEqual(a["url.path"], "/v1/chat/completions")
        self.assertEqual((a["launchpad.client"], a["launchpad.findings"], a["launchpad.blocked"]), ("other", 0, False))
        self.assertEqual(root["status"], {"code": 1})
        (rs,) = body["resourceSpans"]
        self.assertIn({"key": "service.name", "value": {"stringValue": "local-ai-launchpad"}}, rs["resource"]["attributes"])
        json.dumps(body)                                    # plain JSON all the way down

    def test_fresh_ids_for_every_trace(self):
        a, b = (spans_of(guard.build_otlp(exchange()))[0] for _ in range(2))
        self.assertNotEqual(a["traceId"], b["traceId"])

    def test_error_status_for_an_http_error_or_a_blocked_reply(self):
        for ex, words in ((exchange(**{"http.response.status_code": 500}), "500"),
                          (exchange(blocked=True), "blocked")):
            with self.subTest(words=words):
                (root,) = spans_of(guard.build_otlp(ex))
                self.assertEqual(root["status"]["code"], 2)
                self.assertIn(words, root["status"]["message"])

    def test_missing_fields_are_left_out_not_guessed(self):
        ex = exchange()
        for k in ("gen_ai.operation.name", "gen_ai.request.model", "gen_ai.usage.input_tokens",
                  "gen_ai.usage.output_tokens", "http.response.status_code", "duration_ms"):
            ex.pop(k)
        ex["path"] = "/tokenize"
        (root,) = spans_of(guard.build_otlp(ex))
        a = attrs(root)
        self.assertNotIn("gen_ai.operation.name", a)
        self.assertNotIn("gen_ai.usage.input_tokens", a)
        self.assertEqual(root["name"], "POST /tokenize")
        self.assertEqual(root["startTimeUnixNano"], root["endTimeUnixNano"], "no duration: a span of no length")
        self.assertEqual(root["status"], {"code": 1})

    def test_one_child_span_per_tool_call_the_model_asked_for(self):
        tools = [{"name": "read_file", "args": '{"path": "a.txt"}'}, {"name": "bash", "args": "y" * 500}]
        root, *kids = spans_of(guard.build_otlp(exchange(tools=tools)))
        self.assertEqual([k["name"] for k in kids], ["read_file", "bash"])
        for k in kids:
            self.assertEqual((k["traceId"], k["parentSpanId"]), (root["traceId"], root["spanId"]))
            self.assertRegex(k["spanId"], HEX16)
            self.assertNotEqual(k["spanId"], root["spanId"])
            self.assertEqual(attrs(k)["mlflow.spanType"], "TOOL")
            self.assertEqual(attrs(k)["gen_ai.tool.name"], k["name"])
            self.assertEqual(k["startTimeUnixNano"], root["endTimeUnixNano"], "asked for at the end of the reply")
        self.assertEqual(len({k["spanId"] for k in kids}), 2)

    def test_tool_calls_are_capped_and_the_rest_counted(self):
        tools = [{"name": f"t{i}", "args": ""} for i in range(guard.TRACE_TOOLS + 5)]
        root, *kids = spans_of(guard.build_otlp(exchange(tools=tools)))
        self.assertEqual(len(kids), guard.TRACE_TOOLS)
        self.assertEqual(attrs(root)["launchpad.tool_calls_not_traced"], 5)

    def test_free_text_attributes_are_capped(self):
        long = "m" * 5000
        ex = exchange(**{"gen_ai.request.model": long, "client": "c" * 5000, "path": "/" + "p" * 5000},
                      tools=[{"name": "t" * 5000, "args": ""}])
        root, kid = spans_of(guard.build_otlp(ex))
        for span in (root, kid):
            self.assertLessEqual(len(span["name"]), guard.TRACE_NAME + 10)
            for value in attrs(span).values():
                self.assertLessEqual(len(str(value)), guard.TRACE_NAME, value)

    def test_a_reply_only_partly_checked_says_so(self):
        (root,) = spans_of(guard.build_otlp(exchange(truncated=True)))
        self.assertIs(attrs(root)["launchpad.truncated"], True)
        (root,) = spans_of(guard.build_otlp(exchange()))
        self.assertNotIn("launchpad.truncated", attrs(root))

    def test_no_text_is_sent_unless_asked_for(self):
        """Without content=True (LP_TRACE_CONTENT=1) the trace carries no prompt, reply or tool arguments."""
        tools = [{"name": "bash", "args": '{"command": "secret"}'}]
        body = json.dumps(guard.build_otlp(exchange(tools=tools)))
        self.assertNotIn("mlflow.spanInputs", body)
        self.assertNotIn("mlflow.spanOutputs", body)
        self.assertNotIn("secret", body)

    def test_text_goes_into_inputs_and_outputs_when_asked_for(self):
        tools = [{"name": "bash", "args": '{"command": "ls"}'}]
        ex = exchange(prompt_text="the prompt text", reply_text="the reply text", tools=tools)
        root, kid = spans_of(guard.build_otlp(ex, content=True))
        self.assertEqual((attrs(root)["mlflow.spanInputs"], attrs(root)["mlflow.spanOutputs"]),
                         ("the prompt text", "the reply text"))
        self.assertEqual(attrs(kid)["mlflow.spanInputs"], '{"command": "ls"}')

    def test_content_needs_the_flag_even_when_the_exchange_has_text(self):
        ex = exchange(prompt_text="p", reply_text="r", tools=[{"name": "bash", "args": "a"}])
        body = json.dumps(guard.build_otlp(ex, content=False))
        self.assertNotIn("mlflow.spanInputs", body)
        self.assertNotIn("mlflow.spanOutputs", body)


class TestExporter(MlflowBase):
    def test_health_first_then_the_experiment_is_made_then_the_trace_is_posted(self):
        ex = self.exporter()
        self.assertTrue(ex.submit(exchange()))
        self.assertTrue(self.wait(lambda: ex.status()["sent"] == 1))
        steps = [(m, p.split("?")[0]) for m, p, _h, _b in self.ml.seen]
        self.assertEqual(steps, [("GET", "/health"), ("GET", "/version"),
                                 ("GET", "/api/2.0/mlflow/experiments/get-by-name"),
                                 ("POST", "/api/2.0/mlflow/experiments/create"), ("POST", "/v1/traces")])
        create = json.loads(self.ml.seen[3][3])
        self.assertEqual(create, {"name": "launchpad"})
        _m, _p, headers, body = self.traces()[0]
        self.assertEqual(headers["x-mlflow-experiment-id"], "7")
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(headers["Host"], f"127.0.0.1:{self.port}")
        (root,) = spans_of(json.loads(body))
        self.assertEqual(root["name"], "chat coder")
        st = ex.status()
        self.assertEqual((st["missed"], st["dropped"], st["last_error"]), (0, 0, ""))

    def test_an_existing_experiment_is_used_and_looked_up_once(self):
        self.ml.experiment = "3"
        ex = self.exporter()
        for _ in range(3):
            ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["sent"] == 3))
        paths = [p.split("?")[0] for _m, p, _h, _b in self.ml.seen]
        self.assertEqual(paths.count("/health"), 1)
        self.assertEqual(paths.count("/api/2.0/mlflow/experiments/get-by-name"), 1)
        self.assertNotIn("/api/2.0/mlflow/experiments/create", paths)
        self.assertEqual({h["x-mlflow-experiment-id"] for _m, _p, h, _b in self.traces()}, {"3"})

    def test_a_program_that_is_not_mlflow_gets_no_trace(self):
        """A sanity check, not proof: a program that imitates every answer below would pass it."""
        cases = (({"health": b"<html>hello</html>"}, "/health", "health"),
                 ({"health_code": 404}, "/health", "health"),
                 ({"version": b"<html>a web server</html>"}, "/version", "version"),
                 ({"version": b"OK"}, "/version", "version"),
                 ({"lookup": b'{"experiment": {"experiment_id": "3"}}'}, "/api/2.0/mlflow/experiments/get-by-name", "MLflow"),
                 ({"lookup": b'{"experiment": {"experiment_id": "x", "name": "launchpad", "lifecycle_stage": "active"}}'},
                  "/api/2.0/mlflow/experiments/get-by-name", "MLflow"),
                 ({"lookup": b"[1, 2]"}, "/api/2.0/mlflow/experiments/get-by-name", "MLflow"))
        for cfg, last, words in cases:
            with self.subTest(cfg=cfg):
                self.ml.cfg, self.ml.seen = dict(cfg), []
                ex = self.exporter(backoff=(30,))
                ex.submit(exchange())
                self.assertTrue(self.wait(lambda: ex.status()["missed"] == 1))
                self.assertEqual(self.traces(), [])
                self.assertEqual([p.split("?")[0] for _m, p, _h, _b in self.ml.seen][-1], last)
                self.assertIn(words, ex.status()["last_error"])
                ex.stop(0)

    def test_a_deleted_experiment_is_said_not_written_to(self):
        self.ml.experiment, self.ml.cfg = "3", {"stage": "deleted"}
        ex = self.exporter()
        ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["missed"] >= 1))
        self.assertEqual(self.traces(), [])
        self.assertIn("deleted", ex.status()["last_error"])

    def test_no_launchpad_key_is_sent_to_the_trace_target(self):
        """chat_server adds llama-server's key for a port it started; the trace target must never get it."""
        self.ml.experiment = "3"
        with mock.patch.dict(chat_server.KEYS, {self.port: "the-llama-key"}):
            ex = self.exporter()
            ex.submit(exchange())
            self.assertTrue(self.wait(lambda: ex.status()["sent"] == 1))
        self.assertTrue(self.ml.seen)
        for _m, path, headers, _b in self.ml.seen:
            self.assertNotIn("Authorization", headers, path)
        self.assertEqual(chat_server.auth_headers(self.port), {}, "the patch is gone again")

    def test_a_huge_answer_is_not_read_whole(self):
        self.ml.experiment, self.ml.cfg = "3", {"huge": 64 * 1024 * 1024}
        ex = self.exporter()
        before = time.monotonic()
        ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["sent"] == 1, 20))
        self.assertLess(time.monotonic() - before, 10)
        self.assertTrue(self.wait(lambda: self.ml.cut), "the exporter stopped reading long before the end")

    def test_the_post_helper_reads_at_most_its_limit(self):
        self.ml.experiment, self.ml.cfg = "3", {"huge": 8 * 1024 * 1024}
        got = chat_server.http_post_json(self.port, "/v1/traces", {}, timeout=5, limit=1000)
        self.assertEqual(got, (200, None), "cut at the limit: not JSON, and not read on")
        self.ml.cfg = {}
        self.assertEqual(chat_server.http_post_json(self.port, "/v1/traces", {}, timeout=5), (200, {}),
                         "without a limit the reply is read as before")

    def test_nothing_listening_is_a_counted_miss_and_never_raises(self):
        self.ml.shutdown()
        self.ml.server_close()                              # the port is closed: connections are refused
        ex = self.exporter(backoff=(0.3,))
        before = time.monotonic()
        self.assertTrue(ex.submit(exchange()))
        self.assertLess(time.monotonic() - before, 0.5, "submit never waits for the network")
        self.assertTrue(self.wait(lambda: ex.status()["missed"] >= 1))
        st = ex.status()
        self.assertIn(f"127.0.0.1:{self.port}", st["last_error"])
        self.assertIsInstance(st["last_error_at"], float)
        self.assertTrue(self.wait(lambda: ex.status()["missed"] >= 2))
        self.assertEqual(len(self.notes), 1, "one note when traces stop reaching MLflow, not one per try")
        self.assertEqual((ex.status()["queued"], ex.status()["dropped"]), (1, 0), "the exchange still waits")

    def test_a_failed_try_keeps_the_exchange_and_it_is_sent_later(self):
        self.ml.experiment, self.ml.cfg = "3", {"health_fail": 3}
        ex = self.exporter()
        ex.submit(exchange(path="/first"))
        self.assertTrue(self.wait(lambda: ex.status()["sent"] == 1))
        st = ex.status()
        self.assertEqual((st["missed"], st["dropped"], st["queued"]), (3, 0, 0))
        (root,) = spans_of(json.loads(self.traces()[0][3]))
        self.assertEqual(attrs(root)["url.path"], "/first", "the very exchange that waited")

    def test_an_http_error_is_a_failed_try_and_it_recovers(self):
        self.ml.experiment, self.ml.cfg = "3", {"traces_code": 500}
        ex = self.exporter(backoff=(0.2,))
        ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["missed"] >= 1))
        self.assertIn("500", ex.status()["last_error"])
        self.ml.cfg = {}
        self.assertTrue(self.wait(lambda: ex.status()["sent"] == 1))
        self.assertEqual(ex.status()["dropped"], 0)
        self.assertEqual(len(self.notes), 2)
        self.assertIn("again", self.notes[-1])

    def test_a_trace_mlflow_refuses_as_bad_is_dropped_not_tried_forever(self):
        self.ml.experiment, self.ml.cfg = "3", {"traces_code": 400}
        ex = self.exporter()
        ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["dropped"] == 1))
        self.assertEqual((ex.status()["queued"], len(self.traces())), (0, 1))
        self.assertIn("400", ex.status()["last_error"])

    def test_a_slow_server_times_out_as_a_failed_try(self):
        self.ml.experiment, self.ml.cfg = "3", {"delay": 1.0}
        ex = self.exporter(send_timeout=0.2, backoff=(30,))
        ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["missed"] == 1))
        self.assertIn("0.2", ex.status()["last_error"])

    def test_retries_back_off_and_do_not_spin(self):
        self.ml.shutdown()
        self.ml.server_close()
        calls = []
        get = lambda port, path, timeout=1.0, **_kw: calls.append(path)       # noqa: E731 - nothing answers
        ex = guard.TraceExporter(self.port, get, chat_server.http_post_json, backoff=(0.3,), queue_max=50)
        self.addCleanup(ex.stop, 0)
        for _ in range(20):
            ex.submit(exchange())
        time.sleep(0.5)
        self.assertLessEqual(len(calls), 3, "one try, then a wait, then one more: no hot loop")
        st = ex.status()
        self.assertEqual((st["queued"], st["dropped"]), (20, 0), "every exchange still waits, none thrown away")

    def test_a_full_queue_drops_the_oldest_and_counts_it(self):
        gate = threading.Event()

        def get(port, path, timeout=1.0, **_kw):
            gate.wait(5)
            return None
        ex = guard.TraceExporter(self.port, get, chat_server.http_post_json, queue_max=3, backoff=(0.05,))
        self.addCleanup(gate.set)
        self.addCleanup(ex.stop, 0)
        for i in range(10):
            self.assertTrue(ex.submit(exchange(path=f"/p{i}")))
        st = ex.status()
        self.assertLessEqual(st["queued"], 3)
        self.assertGreaterEqual(st["dropped"], 6)

    def test_submit_never_raises_and_a_bad_item_does_not_end_the_worker(self):
        self.ml.experiment = "3"
        ex = self.exporter()
        with mock.patch.object(ex, "_cond", None):
            self.assertFalse(ex.submit(exchange()))
        ex.submit({"not": "an exchange", "time": "soon"})
        ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["sent"] == 1))
        self.assertEqual((ex.status()["dropped"], ex.status()["missed"]), (1, 0), "a bad exchange is dropped, not retried")

    def test_stop_flushes_what_is_waiting_then_ends_the_thread(self):
        self.ml.experiment = "3"
        ex = self.exporter()
        for _ in range(5):
            ex.submit(exchange())
        st = ex.stop(5)
        self.assertEqual(st["sent"], 5)
        self.assertFalse(ex.alive())
        self.assertFalse(ex.submit(exchange()), "a stopped exporter takes nothing")

    def test_stop_does_not_wait_out_a_back_off(self):
        self.ml.shutdown()
        self.ml.server_close()
        ex = self.exporter(backoff=(30,))
        ex.submit(exchange())
        self.assertTrue(self.wait(lambda: ex.status()["missed"] == 1))
        ex.submit(exchange())
        before = time.monotonic()
        st = ex.stop(1)
        self.assertLess(time.monotonic() - before, 3)
        self.assertFalse(ex.alive())
        self.assertEqual(st["dropped"], 2, "both exchanges left unsent when it stopped are counted")

    def test_stop_counts_what_a_hung_send_left_behind(self):
        self.ml.experiment, self.ml.cfg = "3", {"delay": 3.0}
        ex = self.exporter(send_timeout=10)
        for _ in range(3):
            ex.submit(exchange())
        self.assertTrue(self.wait(lambda: len(self.traces()) == 1))          # the first one is being sent
        st = ex.stop(0.1)
        self.assertEqual(st["sent"] + st["dropped"] + st["queued"] + st["sending"], 3, st)
        self.assertEqual(st["queued"] + st["sending"], 3)
        self.assertIn("3 not sent when the guard stopped", guard.trace_summary(st))

    def test_no_thread_until_the_first_trace(self):
        ex = self.exporter()
        self.assertFalse(ex.alive())
        ex.submit(exchange())
        self.assertTrue(ex.alive())

    def test_summary_says_what_happened(self):
        self.ml.experiment = "3"
        ex = self.exporter()
        ex.submit(exchange())
        self.wait(lambda: ex.status()["sent"] == 1)
        text = guard.trace_summary(ex.stop(1))
        self.assertIn("1 sent", text)
        self.assertIn("0 dropped", text)
        self.assertIn("0 failed tries", text)
        self.assertNotIn("not sent when", text)


class GuardWithTraces(MlflowBase):
    def setUp(self):
        super().setUp()
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        self.log = tmp / "guard.log"
        self.g = guard.Guard(self.log, rules=[], system="Linux", mode="log")

    def request_lines(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines() if '"kind": "request"' in x]


class TestGuardHook(GuardWithTraces):
    def test_start_traces_reads_the_setting(self):
        get, post = chat_server.http_get, chat_server.http_post_json
        with mock.patch.dict(os.environ, {"LP_TRACE_URL": f"http://127.0.0.1:{self.port}"}):
            text = self.g.start_traces(get, post)
        self.addCleanup(self.g.stop_traces)
        self.assertIsNotNone(self.g.exporter)
        self.assertIn(f"http://127.0.0.1:{self.port}", text)
        self.assertIn("launchpad", text)
        with mock.patch.dict(os.environ, {"LP_TRACE_URL": "off"}):
            g2 = guard.Guard(self.log, rules=[], system="Linux")
            self.assertIn("off", g2.start_traces(get, post))
            self.assertIsNone(g2.exporter)
        with mock.patch.dict(os.environ, {"LP_TRACE_URL": "http://10.0.0.2:5055"}):
            g3 = guard.Guard(self.log, rules=[], system="Linux")
            self.assertIn("this computer", g3.start_traces(get, post))
            self.assertIsNone(g3.exporter)

    def test_a_saved_off_starts_nothing_and_the_environment_still_wins(self):
        get, post = chat_server.http_get, chat_server.http_post_json
        env = {"LP_TRACE_URL": f"http://127.0.0.1:{self.port}"}
        self.assertIn("Guard page", self.g.start_traces(get, post, env, saved="off"))
        self.assertIsNone(self.g.exporter)
        self.assertIn("off", self.g.start_traces(get, post, {"LP_TRACE_URL": "off"}, saved="on"))
        self.assertIsNone(self.g.exporter)
        self.start()                                      # nothing saved: on
        self.assertIsNotNone(self.g.exporter)

    def test_the_view_for_the_guard_page(self):
        url = f"http://127.0.0.1:{self.port}"
        self.assertEqual(guard.traces_view("", {"LP_TRACE_URL": url}), {"on": True, "url": url, "why_off": "", "content": False})
        self.assertEqual(guard.traces_view("on", {"LP_TRACE_URL": url, "LP_TRACE_CONTENT": "1"})["content"], True)
        off = guard.traces_view("off", {"LP_TRACE_URL": url})
        self.assertEqual((off["on"], off["url"], off["why_off"]), (False, url, ""))
        env_off = guard.traces_view("on", {"LP_TRACE_URL": "off"})
        self.assertEqual((env_off["on"], env_off["url"]), (False, None))
        self.assertIn("LP_TRACE_URL", env_off["why_off"])
        refused = guard.traces_view("on", {"LP_TRACE_URL": "http://10.0.0.2:5055"})
        self.assertFalse(refused["on"])
        self.assertIn("this computer", refused["why_off"])

    def test_a_reviewed_exchange_becomes_a_trace(self):
        self.ml.experiment = "3"
        with mock.patch.dict(os.environ, {"LP_TRACE_URL": f"http://127.0.0.1:{self.port}"}):
            self.g.start_traces(chat_server.http_get, chat_server.http_post_json)
        self.addCleanup(self.g.stop_traces)
        self.g.review("/v1/chat/completions", REQUEST, json.dumps(TOOL_CHAT).encode(), False, status=200,
                      started=time.monotonic() - 0.3)
        self.assertTrue(self.wait(lambda: len(self.traces()) == 1))
        root, *kids = spans_of(json.loads(self.traces()[0][3]))
        a = attrs(root)
        self.assertEqual((a["gen_ai.request.model"], a["gen_ai.usage.input_tokens"], a["gen_ai.usage.output_tokens"]),
                         ("coder", 20, 5))
        self.assertGreaterEqual(int(root["endTimeUnixNano"]) - int(root["startTimeUnixNano"]), 300_000_000)
        self.assertEqual([k["name"] for k in kids], ["read_file", "bash"])
        raw = self.traces()[0][3].decode()
        self.assertNotIn("the prompt text", raw)
        self.assertNotIn("a.txt", raw)

    def start(self, **env):
        text = self.g.start_traces(chat_server.http_get, chat_server.http_post_json,
                                   {"LP_TRACE_URL": f"http://127.0.0.1:{self.port}", **env})
        self.addCleanup(self.g.stop_traces)
        return text

    def test_the_guard_logs_own_text_switch_does_not_put_text_in_traces(self):
        """LP_GUARD_LOG_CONTENT=1 is about the Guard's own log only: the trace stays metadata."""
        self.ml.experiment = "3"
        self.g.log_content = True
        self.assertIn("LP_TRACE_CONTENT=1", self.start())
        self.g.review("/v1/chat/completions", REQUEST, json.dumps(TOOL_CHAT).encode(), False, status=200)
        self.assertTrue(self.wait(lambda: len(self.traces()) == 1))
        raw = self.traces()[0][3].decode()
        for text in ("the prompt text", "a.txt", "mlflow.spanInputs", "mlflow.spanOutputs"):
            self.assertNotIn(text, raw)
        self.assertIn("the prompt text", self.request_lines()[0]["prompt_text"], "the log still keeps it")

    def test_trace_content_puts_the_text_in_the_trace_and_not_in_the_log(self):
        self.ml.experiment = "3"
        self.assertIn("with the start of each prompt", self.start(LP_TRACE_CONTENT="1"))
        self.g.review("/v1/chat/completions", REQUEST, json.dumps(CHAT).encode(), False, status=200)
        self.g.review("/v1/chat/completions", b"p" * 5000, json.dumps(TOOL_CHAT).encode(), False, status=200)
        self.assertTrue(self.wait(lambda: len(self.traces()) == 2))
        (root,) = spans_of(json.loads(self.traces()[0][3]))
        self.assertEqual(attrs(root)["mlflow.spanInputs"], REQUEST.decode())
        self.assertEqual(attrs(root)["mlflow.spanOutputs"], "the reply text")
        root, kid, _ = spans_of(json.loads(self.traces()[1][3]))
        self.assertEqual(len(attrs(root)["mlflow.spanInputs"]), guard.CONTENT_CHARS)
        self.assertEqual(attrs(kid)["mlflow.spanInputs"], json.dumps({"path": "a.txt"}))
        self.assertNotIn("the prompt text", self.log.read_text(encoding="utf-8"))

    def test_a_partly_checked_reply_is_marked_in_its_trace(self):
        self.ml.experiment = "3"
        self.start()
        self.g.review("/v1/chat/completions", REQUEST, json.dumps(CHAT).encode(), False, truncated=True, status=200)
        self.assertTrue(self.wait(lambda: len(self.traces()) == 1))
        (root,) = spans_of(json.loads(self.traces()[0][3]))
        self.assertIs(attrs(root)["launchpad.truncated"], True)

    def test_misses_are_noted_in_the_log(self):
        self.ml.shutdown()
        self.ml.server_close()
        self.start()
        self.g.review("/v1/chat/completions", REQUEST, json.dumps(CHAT).encode(), False, status=200)
        self.assertTrue(self.wait(lambda: self.g.exporter.status()["missed"] >= 1))
        texts = [e["text"] for e in self.g.status()["events"] if e["kind"] == "traces"]
        self.assertEqual(len(texts), 1)
        self.assertIn("MLflow", texts[0])
        self.assertIn("1 dropped", self.g.stop_traces(), "the exchange that waited is counted when the guard stops")
        self.assertIsNone(self.g.exporter)
        self.assertEqual(guard.verify_log(self.log)[0], True)

    def test_a_raising_exporter_changes_nothing(self):
        class Boom:
            def submit(self, _ex):
                raise RuntimeError("boom")
        self.g.exporter = Boom()
        act = self.g.review("/v1/chat/completions", REQUEST, json.dumps(CHAT).encode(), False, status=200)
        self.assertEqual(act["model"], "coder")
        self.assertEqual(len(self.request_lines()), 1)
        self.assertEqual(len(self.g.status()["activity"]), 1)


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *_a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps(CHAT).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestThroughTheProxy(GuardWithTraces):
    """The client's reply and the log line do not depend on the exporter: a hanging or raising one changes neither."""

    def setUp(self):
        super().setUp()
        self.up = QuickServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=self.up.serve_forever, daemon=True).start()
        self.addCleanup(self.up.server_close)
        self.addCleanup(self.up.shutdown)
        self.proxy = guard.AuditProxy(self.g, self.up.server_address[1])
        self.pport = self.proxy.start(0)
        self.addCleanup(self.proxy.stop)

    def chat(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.pport, timeout=5)
        try:
            conn.request("POST", "/v1/chat/completions", body=REQUEST, headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            return r.status, r.read()
        finally:
            conn.close()

    def test_a_hanging_exporter_does_not_hold_up_the_reply_or_the_log(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        class Hang:
            def submit(self, _ex):
                gate.wait(10)
        self.g.exporter = Hang()
        before = time.monotonic()
        self.assertEqual(self.chat(), (200, json.dumps(CHAT).encode()))
        self.assertLess(time.monotonic() - before, 3)
        self.assertTrue(self.wait(lambda: self.log.exists() and len(self.request_lines()) == 1))
        self.assertTrue(self.wait(lambda: len(self.g.status()["activity"]) == 1))

    def test_a_raising_exporter_does_not_change_the_reply(self):
        class Boom:
            def submit(self, _ex):
                raise OSError("boom")
        self.g.exporter = Boom()
        self.assertEqual(self.chat(), (200, json.dumps(CHAT).encode()))
        self.assertTrue(self.wait(lambda: self.log.exists() and len(self.request_lines()) == 1))

    def test_the_real_exporter_with_mlflow_down_does_not_change_the_reply(self):
        self.ml.shutdown()
        self.ml.server_close()
        with mock.patch.dict(os.environ, {"LP_TRACE_URL": f"http://127.0.0.1:{self.port}"}):
            self.g.start_traces(chat_server.http_get, chat_server.http_post_json)
        self.addCleanup(self.g.stop_traces)
        for _ in range(3):
            self.assertEqual(self.chat(), (200, json.dumps(CHAT).encode()))
        self.assertTrue(self.wait(lambda: self.log.exists() and len(self.request_lines()) == 3))

    def test_a_chat_through_the_proxy_reaches_mlflow(self):
        with mock.patch.dict(os.environ, {"LP_TRACE_URL": f"http://localhost:{self.port}"}):
            self.g.start_traces(chat_server.http_get, chat_server.http_post_json)
        self.addCleanup(self.g.stop_traces)
        self.assertEqual(self.chat()[0], 200)
        self.assertTrue(self.wait(lambda: len(self.traces()) == 1))


if __name__ == "__main__":
    unittest.main()
