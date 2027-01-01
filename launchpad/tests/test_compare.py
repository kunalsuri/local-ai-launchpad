"""Tests for utils/compare.py: the same prompts on two or three downloaded models, one after another.

llama-server is tests/fake_llama_server.py, a real process on a real port: it answers /v1/chat/completions with
"[model file] prompt" and llama-server's own timings object, so the whole run is exercised, not a mock of it.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import compare  # noqa: E402
import state  # noqa: E402
import test_chat_server as tcs  # noqa: E402  (module import: its test classes are not collected twice)

PROMPTS = [("Say", "Say hello."), ("Count", "Count to three.")]


class Base(unittest.TestCase):
    def setUp(self):
        self.env = {"PORT": str(tcs.free_port()), "EXTRA_ARGS": ""}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pinned = unittest.mock.patch.dict(os.environ, {"STATE_FILE": str(Path(folder.name) / "state")})
        pinned.start()
        self.addCleanup(pinned.stop)

    def make(self, models, prompts=PROMPTS, **kw):
        c = compare.Comparison(models, find_server=lambda: list(tcs.SERVER), prompts=prompts, environ=self.env,
                               system="Linux", **kw)
        self.addCleanup(c.stop)
        return c

    def wait(self, c, *states, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            s = c.status()
            if s["state"] in states:
                return s
            time.sleep(0.05)
        self.fail(f"never reached {states}: {c.status()}")


class TestComparison(Base):
    def test_lifecycle_cleanup_failure_ends_run_before_next_model(self):
        c = self.make([("a.gguf", "A"), ("b.gguf", "B")])
        with unittest.mock.patch.object(compare.chat_server, "ChatServer") as make:
            server = make.return_value
            server.port.return_value = int(self.env["PORT"])
            server.start.return_value = (409, {"error": "failed"})
            server.stop.side_effect = [OSError("cleanup failed"), None]
            c.state["state"] = "running"
            c._run()
            self.assertEqual(c.status()["state"], "failed")
            self.assertEqual(make.call_count, 1)

    def test_lifecycle_exception_stops_each_server(self):
        c = self.make([("a.gguf", "A"), ("b.gguf", "B")])
        with unittest.mock.patch.object(compare.chat_server, "http_post_json", side_effect=ValueError("bad reply")):
            c.state["state"] = "running"
            c._run()
        self.assertEqual(c.status()["state"], "done")
        self.assertEqual([m["state"] for m in c.status()["models"]], ["failed", "failed"])
        self.assertIsNone(c.servers_running())

    def test_each_model_answers_every_prompt_with_its_speed(self):
        c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")])
        c.start()
        s = self.wait(c, "done")
        self.assertEqual([m["title"] for m in s["models"]], ["A", "B"])
        for m, name in zip(s["models"], ("a.gguf", "b.gguf")):
            self.assertEqual(m["state"], "done", m)
            self.assertEqual([r["prompt"] for r in m["results"]], ["Say", "Count"])
            self.assertEqual(m["results"][1]["text"], f"[{name}] Count to three.")
            self.assertEqual((m["results"][0]["tps"], m["results"][0]["first_ms"], m["results"][0]["tokens"]), (40.0, 12.5, 7))
            self.assertGreater(m["load_s"], 0)
            self.assertEqual(m["tps"], 40.0, "the model's speed is the mean over its prompts")
        self.assertIsNone(c.servers_running(), "every server it started is stopped again")

    def test_one_model_at_a_time_with_the_same_settings(self):
        c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")], settings=["-c", "4096"])
        c.start()
        s = self.wait(c, "done")
        for m in s["models"]:
            self.assertIn("-c 4096", m["cmd"])
        self.assertLess(s["models"][0]["finished"], s["models"][1]["started"], "the second starts after the first ends")

    def test_a_model_that_does_not_load_is_reported_and_the_next_one_still_runs(self):
        c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")])
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_EXIT": "1"}):
            c.start()
            self.wait(c, "done")
        s = c.status()
        self.assertEqual([m["state"] for m in s["models"]], ["failed", "failed"])
        self.assertIn("failed to load model", s["models"][0]["error"] + "\n".join(s["models"][0]["log"]))

    def test_a_strict_run_ends_at_the_first_model_that_fails(self):
        """Blind Test needs both models: loading the second one after the first failed only costs time."""
        c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")], strict=True)
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODELS": '{"a.gguf": {"exit": 1}}'}):
            c.start()
            s = self.wait(c, "failed", "done")
        self.assertEqual(s["state"], "failed")
        self.assertIn("failed to load model", s["error"])
        self.assertNotIn("started", s["models"][1], "the second model was never loaded")
        self.assertIsNone(c.servers_running())

    def test_a_strict_run_ends_when_a_model_stops_right_after_a_good_answer(self):
        """Review finding: the good answer has no error text, so the failure had none either and the run went on."""
        c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")], strict=True)
        real = compare.chat_server.http_post_json

        def answer_then_stop(*a, **kw):
            out = real(*a, **kw)
            c.server.proc.kill()
            end = time.monotonic() + 20
            while c.server.status()["state"] == "running" and time.monotonic() < end:
                time.sleep(0.02)
            return out
        with unittest.mock.patch.object(compare.chat_server, "http_post_json", answer_then_stop):
            c.start()
            s = self.wait(c, "failed", "done")
        self.assertEqual(s["state"], "failed")
        self.assertIn("stopped unexpectedly", s["error"])
        self.assertNotIn("started", s["models"][1])

    def test_a_run_is_busy_until_its_server_is_gone(self):
        """Review finding: "stopped" is said first, and llama-server can need seconds to end. Until then the memory is
        in use, and another job must not start."""
        c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")])
        self.assertFalse(c.busy())
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "5"}):
            c.start()
            while c.servers_running() is None:
                time.sleep(0.02)
        real, go = c.server.stop, threading.Event()
        c.server.stop = lambda: (go.wait(20), real())
        stopping = threading.Thread(target=c.stop)
        stopping.start()
        self.wait(c, "stopped")
        self.assertTrue(c.busy())
        go.set()
        stopping.join(20)
        self.assertFalse(c.busy())

    def test_an_error_keeps_the_servers_reason_and_a_null_answer_is_empty(self):
        for own, field, words in (({"status": 500}, "error", "the fake refuses"), ({"die": True}, "error", "out of memory"),
                                  ({"text": None}, "text", ""), ({"cut": True, "text": "x"}, "cut", True)):
            with self.subTest(own=own):
                c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")], prompts=PROMPTS[:1])
                with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODELS": json.dumps({"a.gguf": own})}):
                    c.start()
                    row = self.wait(c, "done")["models"][0]["results"][0]
                (self.assertIn if field == "error" else self.assertEqual)(words, row[field])

    def test_stop_ends_the_run_and_its_server(self):
        c = self.make([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")])
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "5"}):
            c.start()
            end = time.monotonic() + 30
            while c.status()["models"][0]["state"] != "asking" and time.monotonic() < end:
                time.sleep(0.05)
            s = c.stop()
        self.assertEqual(s["state"], "stopped")
        self.assertIsNone(c.servers_running())

    def test_two_or_three_models(self):
        for models in ([], [(Path("/m/a.gguf"), "A")], [(Path(f"/m/{i}.gguf"), str(i)) for i in range(4)]):
            with self.assertRaises(ValueError):
                compare.Comparison(models, find_server=lambda: list(tcs.SERVER))

    def test_without_llama_server_nothing_starts(self):
        c = compare.Comparison([(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")], find_server=lambda: [])
        self.assertIn("llama-server was not found", c.start()["error"])
        self.assertEqual(c.status()["state"], "idle")


class TestMemoryLock(Base):
    """A comparison and a model download (whose speed test loads the model) never share the memory."""

    TWO = [(Path("/m/a.gguf"), "A"), (Path("/m/b.gguf"), "B")]

    def download_refusal(self):
        with state.model_download_lock() as why:
            return why

    def test_no_comparison_starts_while_a_download_from_a_terminal_runs(self):
        c = self.make(self.TWO)
        code = ("import state, sys\nwith state.model_download_lock() as why:\n"
                "    print(why or 'held', flush=True)\n    sys.stdin.read()")
        other = subprocess.Popen([sys.executable, "-c", code], cwd=HERE.parent / "utils", stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(other.stdout.readline().strip(), "held")
            out = c.start()
            self.assertIn("model download", out.get("error", ""))
            self.assertEqual(c.status()["state"], "idle", "nothing is half started")
            self.assertFalse(c.busy())
        finally:
            other.communicate(timeout=20)
        c.start()
        self.wait(c, "done")

    def test_an_image_download_does_not_stop_a_comparison(self):
        c = self.make(self.TWO)
        with state.download_lock() as acquired:
            self.assertTrue(acquired)
            self.assertNotIn("error", c.start())
            self.wait(c, "done")

    def test_the_download_is_refused_until_the_comparison_is_done(self):
        c = self.make(self.TWO)
        real, during = compare.chat_server.http_post_json, []

        def post(*a, **kw):
            during.append(self.download_refusal())
            return real(*a, **kw)
        with unittest.mock.patch.object(compare.chat_server, "http_post_json", post):
            c.start()
            self.wait(c, "done")
        self.assertIn("A model comparison or a blind test is running.", during[0])
        self.assertEqual(self.download_refusal(), "")

    def test_a_stopped_comparison_gives_the_memory_back_when_its_server_has_ended(self):
        c = self.make(self.TWO)
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_LOAD_S": "30"}):
            c.start()
            end = time.monotonic() + 60
            while c.servers_running() is None and time.monotonic() < end:
                time.sleep(0.02)
            self.assertIn("comparison", self.download_refusal())
            c.stop()
        while c.busy() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(self.download_refusal(), "")

    def test_a_failed_comparison_leaves_no_lock(self):
        c = self.make(self.TWO, strict=True)
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_EXIT": "1"}):
            c.start()
            self.wait(c, "failed")
        end = time.monotonic() + 30
        while c.busy() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(self.download_refusal(), "")

    def test_a_run_that_cannot_start_leaves_no_lock(self):
        c = compare.Comparison(self.TWO, find_server=lambda: [], environ=self.env, system="Linux")
        self.assertIn("error", c.start())
        self.assertEqual(self.download_refusal(), "")
        c = self.make(self.TWO)
        with unittest.mock.patch.object(compare.threading.Thread, "start", side_effect=RuntimeError("no thread")):
            self.assertEqual(c.start()["state"], "failed")
        self.assertEqual(self.download_refusal(), "")


class TestCommandLine(Base):
    def test_prints_the_answers_side_by_side_and_a_speed_table(self):
        out = io.StringIO()
        with redirect_stdout(out), unittest.mock.patch.object(compare, "find_llama_server", return_value=""), \
                unittest.mock.patch.object(compare, "server_argv", return_value=list(tcs.SERVER)), \
                unittest.mock.patch.dict(os.environ, self.env):
            rc = compare.main(["/m/a.gguf", "/m/b.gguf", "--prompt", "Say hello."])
        text = out.getvalue()
        self.assertEqual(rc, 0, text)
        self.assertIn("[a.gguf] Say hello.", text)
        self.assertIn("[b.gguf] Say hello.", text)
        self.assertRegex(text, r"a\.gguf\s.*40\.0 tokens/s")


if __name__ == "__main__":
    unittest.main()
