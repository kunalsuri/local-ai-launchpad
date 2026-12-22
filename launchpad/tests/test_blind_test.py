"""Tests for utils/blind_test.py and its routes: two local models answer the same prompts and the user votes blind.

llama-server is tests/fake_llama_server.py, a real process on a real port. FAKE_LLAMA_MODELS gives each model its own
answer and speed, so a test knows who wrote what and can look for it where it must not be.
"""
import http.client
import json
import os
import subprocess
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import blind_test  # noqa: E402
import model_setup as ms  # noqa: E402
import state  # noqa: E402
import test_chat_server as tcs  # noqa: E402  (module import: its test classes are not collected twice)
import test_ui_server as tui  # noqa: E402

TWO = {"alpha.gguf": {"text": "ANSWER-ONE", "tps": 11.5}, "beta.gguf": {"text": "ANSWER-TWO", "tps": 22.5}}
IDS = ["alpha.gguf", "beta.gguf"]
WROTE = {"ANSWER-ONE": "alpha.gguf", "ANSWER-TWO": "beta.gguf"}


class FakeComparison:
    """compare.Comparison's status() with a fixed result."""

    def __init__(self, rows=None, state="done", models=None):
        rows = rows or [["one"] * 5, ["two"] * 5]
        self.state = state
        self.models = models or [
            {"title": t, "file": t, "state": "done", "cmd": "llama-server -m " + t, "tps": 9.0 + i,
             "results": [{"prompt": str(k), "text": text, "tps": 11.5 * (i + 1), "first_ms": 5.0, "tokens": 3,
                          "cut": False, "error": ""} for k, text in enumerate(rows[i])]}
            for i, t in enumerate(IDS)]

    def start(self):
        return self.status()

    def stop(self):
        return self.status()

    def busy(self):
        return self.state == "running"

    def status(self):
        return {"state": self.state, "models": self.models}


class TestBlindTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "votes.json"
        self.board = blind_test.Scoreboard(lambda: self.file)

    def make(self, prompts=5, draw=None, comparison=None, **kw):
        test = blind_test.BlindTest([(Path("/m") / i, i) for i in IDS], [f"prompt {n}" for n in range(prompts)],
                                    find_server=lambda: ["x"], board=self.board, **({"draw": draw} if draw else {}), **kw)
        test.comparison = comparison or FakeComparison()
        return test

    def test_the_order_is_drawn_again_for_each_prompt(self):
        flips = iter([True, False, False, True, False])
        s = self.make(draw=lambda: next(flips)).status()
        self.assertEqual([p["a"]["text"] for p in s["prompts"]], ["two", "one", "one", "two", "one"])
        self.assertEqual([p["b"]["text"] for p in s["prompts"]], ["one", "two", "two", "one", "two"])
        # The real draw: over 200 tests each place has both orders, and one test can hold both.
        # A fair draw fails this about once in 10^59.
        seen = [[p["a"]["text"] for p in self.make().status()["prompts"]] for _ in range(200)]
        for place in zip(*seen):
            self.assertEqual(set(place), {"one", "two"})
        self.assertTrue(any(len(set(order)) == 2 for order in seen), "not one draw for the whole test")

    def test_the_view_is_the_same_whatever_the_order_was(self):
        """Take the answers out, and what is left before the vote must not differ between the two orders."""
        def view(flip):
            test = self.make(draw=lambda: flip)
            test.id = "same"
            s = test.status()
            for p in s["prompts"]:
                p["a"].pop("text"), p["b"].pop("text")
            return json.dumps(s, sort_keys=True)
        self.assertEqual(view(True), view(False))

    def test_an_empty_answer_is_a_failure_with_its_reason(self):
        c = FakeComparison([["one", "  "], ["two", "two"]])
        c.models[0]["results"][1].update(cut=True, tokens=512)
        s = self.make(2, comparison=c).status()
        self.assertEqual([p["state"] for p in s["prompts"]], ["open", "failed"])
        self.assertIn("alpha.gguf", s["prompts"][1]["reason"])
        self.assertIn("512", s["prompts"][1]["reason"])
        self.assertNotIn("a", s["prompts"][1])

    def test_the_vote_is_saved_before_it_is_revealed(self):
        test = self.make(1)
        with unittest.mock.patch.object(blind_test.hardware, "write_atomic", side_effect=OSError("disk full")):
            code, body = test.vote({"id": test.id, "prompt": 0, "vote": "a"})
        self.assertEqual(code, 500)
        self.assertIn("disk full", body["error"])
        self.assertEqual(test.status()["prompts"][0]["state"], "open")
        self.assertNotIn("names", test.status()["prompts"][0])
        self.assertEqual(test.vote({"id": test.id, "prompt": 0, "vote": "a"})[0], 200, "it can be sent again")
        self.assertEqual(sum(m["votes"] for m in self.board.status()["models"]), 2)

    def test_many_votes_at_once_count_once(self):
        test, codes = self.make(1), []
        threads = [threading.Thread(target=lambda: codes.append(
            test.vote({"id": test.id, "prompt": 0, "vote": "tie"})[0])) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(codes), [200] + [409] * 7)
        self.assertEqual([m["ties"] for m in self.board.status()["models"]], [1, 1])

    def test_the_scoreboard_counts_sorts_and_says_when_votes_are_few(self):
        for _ in range(blind_test.FEW_VOTES):
            self.board.add("x", "y", "x")
        self.board.add("z", "y", "bad")
        self.board.add("z", "y", "tie")
        rows = self.board.status()["models"]
        self.assertEqual([(m["name"], m["wins"], m["losses"], m["ties"], m["bad"], m["votes"], m["few"]) for m in rows],
                         [("x", 30, 0, 0, 0, 30, False), ("z", 0, 0, 1, 1, 2, True), ("y", 0, 30, 1, 1, 32, False)])

    def test_a_damaged_scoreboard_is_reported_never_overwritten_by_a_vote(self):
        good = {"wins": 1, "losses": 0, "ties": 0, "bad": 0}
        for text in ("{", "[]", '{"version": 2, "models": {}}', '{"version": 1, "models": {"a": {"wins": 1}}}',
                     json.dumps({"version": 1, "models": {"a": dict(good, wins=-1)}}),
                     json.dumps({"version": 1, "models": {"a": dict(good, wins=True)}}), "[" * 100000):
            with self.subTest(text=text[:60]):
                self.file.write_text(text, encoding="utf-8")
                self.assertIn("cannot be read", self.board.status()["error"])
                test = self.make(1)
                self.assertEqual(test.vote({"id": test.id, "prompt": 0, "vote": "a"})[0], 500)
                self.assertEqual(self.file.read_text(encoding="utf-8"), text)
        self.board.clear()
        self.assertEqual(self.board.status()["models"], [])
        self.assertEqual(self.board.status()["error"], "")


class BlindBase(tui.UiBase):
    models = TWO

    def setUp(self):
        super().setUp()
        env = {"PORT": str(tcs.free_port()), "EXTRA_ARGS": "", "FAKE_LLAMA_MODELS": json.dumps(self.models)}
        self.env = unittest.mock.patch.dict("os.environ", env)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app.chat.find_server = lambda: list(tcs.SERVER)
        self.addCleanup(self.app.chat.stop)
        d = self.dir = ms.models_dir()
        d.mkdir(parents=True, exist_ok=True)
        for n in ("alpha.gguf", "beta.gguf", "gamma.gguf", "mmproj-x.gguf"):
            (d / n).write_bytes(b"x")
        self.addCleanup(lambda: self.app.blind and self.app.blind.stop())

    def begin(self, prompts=("hello",), ids=IDS):
        status, body = self.post("/api/blind/start", {"ids": list(ids), "prompts": list(prompts)})
        self.assertEqual(status, 202, body)
        return body

    def until(self, test, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            s = self.get_json("/api/blind")
            if test(s):
                return s
            time.sleep(0.03)
        self.fail(s)

    def finish(self, prompts=("hello",)):
        self.begin(prompts)
        return self.until(lambda s: s["state"] != "running")

    def vote(self, s, prompt, choice):
        return self.post("/api/blind/vote", {"id": s["id"], "prompt": prompt, "vote": choice})


class TestApi(BlindBase):
    def test_start_takes_two_models_and_one_to_five_prompts_in_any_language(self):
        self.assertEqual(self.get_json("/api/blind")["state"], "idle")
        ok = ["hi"]
        for ids, prompts, words in ((["alpha.gguf"], ok, "two different"), (["alpha.gguf"] * 2, ok, "two different"),
                                    (IDS + ["gamma.gguf"], ok, "two different"), (["alpha.gguf", "../x.gguf"], ok, "two different"),
                                    (["alpha.gguf", "mmproj-x.gguf"], ok, "two different"), (None, ok, "two different"),
                                    ([["alpha.gguf"], {}], ok, "two different"),
                                    (IDS, [], "1 to 5"), (IDS, ["x"] * 6, "1 to 5"), (IDS, "x", "1 to 5"), (IDS, None, "1 to 5"),
                                    (IDS, [1], "1 to 5"), (IDS, ["x", "  "], "empty"), (IDS, ["a\nb"], "one line"),
                                    (IDS, ["ok", "x" * 501], "Prompt 2 has 501 characters")):
            with self.subTest(ids=ids, prompts=str(prompts)[:40]):
                status, body = self.post("/api/blind/start", {"ids": ids, "prompts": prompts})
                self.assertEqual(status, 400, body)
                self.assertIn(words, body["error"])
        self.assertEqual(self.post("/api/blind/start", {"ids": IDS, "prompts": ok}, token=False)[0], 403)
        self.assertEqual(self.post("/api/blind/start", {"ids": IDS, "prompts": ["x" * 70000]})[0], 413)
        self.assertEqual(self.get_json("/api/blind")["state"], "idle", "nothing started")
        # 500 characters are 500 for the user in every script: an emoji is one, although JSON sends 12 letters for it.
        prompts = ["\U0001f680" * 500, "\u6f22" * 500, "\u0645\u0631\u062d\u0628\u0627 " * 83, "\u0928\u092e\u0938\u094d\u0924\u0947", "x" * 500]
        self.begin(prompts)
        s = self.until(lambda s: s["state"] != "running")
        self.assertEqual([p["text"] for p in s["prompts"]], [p.strip() for p in prompts])
        self.assertEqual({p["state"] for p in s["prompts"]}, {"open"}, s)

    def test_one_model_at_a_time_with_progress_and_stop(self):
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "0.3"}):
            self.begin(["p1", "p2"])
            seen, most = [], 0
            alive = set()
            while True:
                cs = self.app.blind.comparison.server
                if cs is not None and cs.proc is not None:
                    alive.add(cs.proc)
                most = max(most, sum(p.poll() is None for p in alive))
                s = self.get_json("/api/blind")
                if s["state"] != "running":
                    break
                pr = s["progress"]
                seen.append((pr["model"], pr["name"], pr["step"], pr["answered"]))
                time.sleep(0.02)
        self.assertEqual((s["state"], most, len(alive)), ("done", 1, 2))
        for step in ((1, "alpha.gguf", "loading", 0), (1, "alpha.gguf", "asking", 1), (2, "beta.gguf", "loading", 0),
                     (2, "beta.gguf", "asking", 1)):
            self.assertIn(step, seen)
        self.assertEqual(seen, sorted(seen, key=lambda x: (x[0], x[2] == "asking", x[3])), "progress only goes forward")
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "5"}):
            self.begin(["p1"])
            self.until(lambda s: s["progress"]["step"] == "asking")
            server = self.app.blind.comparison.server.proc
            status, body = self.post("/api/blind/stop", {})
        self.assertEqual((status, body["state"]), (200, "stopped"))
        self.assertIsNotNone(server.poll(), "its llama-server is gone")
        self.assertEqual(self.vote(body, 0, "a")[0], 409)
        self.assertEqual(self.get_json("/api/blind")["board"]["models"], [])

    def test_no_response_links_a_model_to_an_answer_before_the_vote(self):
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "0.2"}):
            seen = [self.begin(["p1", "p2"])]
            while seen[-1]["state"] == "running":
                self.assertEqual(seen[-1]["prompts"], [{"text": "p1", "state": "waiting"}, {"text": "p2", "state": "waiting"}],
                                 "an answer shown while its model runs would name its writer")
                seen.append(self.get_json("/api/blind"))
        s = seen[-1]
        seen += [self.vote(s, 0, "nope")[1], self.vote(s, 7, "a")[1], self.vote({"id": "old"}, 0, "a")[1]]
        for p in s["prompts"]:
            self.assertEqual({p["a"]["text"], p["b"]["text"]}, set(WROTE))
            self.assertEqual((set(p), set(p["a"]), set(p["b"])), ({"text", "state", "a", "b"}, {"text", "cut"}, {"text", "cut"}))
        self.assertEqual(s["models"], IDS, "in the order the user chose, which says nothing about A and B")
        everything = json.dumps(seen)
        for leak in ("11.5", "22.5", "tps", "llama-server", "-m "):
            self.assertNotIn(leak, everything)
        for path in ("/api/state", "/api/progress", "/api/chat", "/api/compare", "/api/models", "/api/guard"):
            text = json.dumps(self.get_json(path))
            self.assertFalse([w for w in WROTE if w in text], path)
        first = self.vote(s, 0, "a")[1]
        self.assertEqual(set(first["prompts"][1]), {"text", "state", "a", "b"}, "the next prompt stays blind")

    def test_a_vote_reveals_that_prompt_only_and_counts_once(self):
        s = self.finish(["p1", "p2", "p3", "p4"])
        for bad in ({"vote": "c"}, {"vote": ["a"]}, {"prompt": 4}, {"prompt": -1}, {"prompt": True}, {"prompt": "0"}):
            with self.subTest(bad=bad):
                status, body = self.post("/api/blind/vote", {"id": s["id"], "prompt": 0, "vote": "a", **bad})
                self.assertEqual(status, 400, body)
        self.assertEqual(self.vote({"id": "another"}, 0, "a")[0], 409)
        want = {i: {"wins": 0, "losses": 0, "ties": 0, "bad": 0} for i in IDS}
        for k, choice in enumerate(("a", "b", "tie", "bad")):
            status, body = self.vote(s, k, choice)
            self.assertEqual(status, 200, body)
            p = body["prompts"][k]
            for side in "ab":
                name = WROTE[p[side]["text"]]
                self.assertEqual(p["names"][side], name)
                self.assertEqual(p["speeds"][side], TWO[name]["tps"])
                want[name]["ties" if choice == "tie" else "bad" if choice == "bad" else
                           "wins" if choice == side else "losses"] += 1
            self.assertEqual((p["state"], p["vote"]), ("voted", choice))
            self.assertEqual([q["state"] for q in body["prompts"][k + 1:]], ["open"] * (3 - k))
            self.assertEqual(self.vote(s, k, "a")[0], 409, "only once")
        board = {m["name"]: {k: m[k] for k in want["alpha.gguf"]} for m in body["board"]["models"]}
        self.assertEqual(board, want)
        self.assertEqual({m["votes"] for m in body["board"]["models"]}, {4})
        self.assertTrue(all(m["few"] for m in body["board"]["models"]))

    def test_the_scoreboard_survives_a_restart_and_can_be_cleared(self):
        s = self.finish()
        board = self.vote(s, 0, "a")[1]["board"]
        self.app.blind_stop()
        again = tui.ui_server.App(ms)
        self.addCleanup(again.close)
        self.assertEqual(again.blind_status()["board"], board)
        self.assertEqual(again.blind_status()["state"], "idle")
        self.assertEqual(self.post("/api/blind/clear", {}, token=False)[0], 403)
        self.assertEqual(len(self.get_json("/api/blind")["board"]["models"]), 2)
        status, body = self.post("/api/blind/clear", {})
        self.assertEqual((status, body["board"]["models"]), (200, []))
        self.assertEqual(again.blind_status()["board"]["models"], [])

    def test_prompts_and_answers_are_never_written_to_disk(self):
        start = time.time() - 2
        s = self.finish(["SECRET-PROMPT one", "SECRET-PROMPT two"])
        self.assertEqual(self.vote(s, 0, "a")[0], 200)
        root = HERE.parents[1]
        folders = [self.tmp, root / "config", root / "logs"]
        files = [p for d in folders if d.is_dir() for p in d.rglob("*") if p.is_file()] + [p for p in root.iterdir() if p.is_file()]
        fresh = [p for p in files if not p.name.startswith(".env") and p.stat().st_mtime >= start]
        votes = blind_test.board_path()
        self.assertIn(votes, fresh, "the search does see what a vote writes")
        for p in fresh:
            data = p.read_bytes()
            self.assertFalse([w for w in (b"SECRET-PROMPT", b"ANSWER-ONE", b"ANSWER-TWO") if w in data], p)
        saved = json.loads(votes.read_text(encoding="utf-8"))
        self.assertEqual((set(saved), set(saved["models"])), ({"version", "models"}, set(IDS)))
        for row in saved["models"].values():
            self.assertEqual(set(row), {"wins", "losses", "ties", "bad"})

    def test_a_failed_model_gives_the_reason_and_no_vote(self):
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODELS": '{"alpha.gguf": {"exit": 1}}'}):
            s = self.finish()
        self.assertEqual(s["state"], "failed")
        self.assertIn("alpha.gguf", s["error"])
        self.assertIn("failed to load model", s["error"])
        self.assertTrue(s["log"])
        self.assertEqual(self.vote(s, 0, "a")[0], 409)
        # The second model fails: the first one's answers stay hidden, there is nothing to compare them with.
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODELS": json.dumps(dict(TWO, **{"beta.gguf": {"die": True}}))}):
            s = self.finish(["p1", "p2"])
        self.assertEqual(s["state"], "failed")
        self.assertIn("beta.gguf", s["error"])
        self.assertIn("out of memory", s["error"])
        self.assertNotIn("ANSWER-ONE", json.dumps(s))
        # One prompt without an answer: the others can still be judged.
        own = dict(TWO, **{"beta.gguf": dict(TWO["beta.gguf"])})
        own["beta.gguf"].update(status=500, on="p2")
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_MODELS": json.dumps(own)}):
            s = self.finish(["p1", "p2"])
        self.assertEqual([p["state"] for p in s["prompts"]], ["open", "failed"], s)
        self.assertIn("beta.gguf: llama-server answered 500: the fake refuses", s["prompts"][1]["reason"])
        self.assertEqual(self.vote(s, 1, "a")[0], 409)
        self.assertEqual(self.get_json("/api/blind")["board"]["models"], [])

    def test_no_start_while_another_job_needs_the_memory(self):
        engines = {"ocr": self.app.ocr, "whisper": self.app.whisper, "transcribe": self.app.transcribe}
        body = {"ids": IDS, "prompts": ["hi"]}
        for name, engine in engines.items():
            for engine_state in ("starting", "running"):
                with self.subTest(name=name, state=engine_state), \
                        unittest.mock.patch.object(engine, "status", lambda: {"state": engine_state}):
                    status, out = self.post("/api/blind/start", body)
                    self.assertEqual(status, 409)
                    self.assertRegex(out["error"], "Stop the (OCR|speech) engine")
        self.app.chat.job = {"state": "running"}
        status, out = self.post("/api/blind/start", body)
        self.app.chat.job = {"state": "idle"}
        self.assertEqual(status, 409)
        self.assertIn("Stop the chat", out["error"])
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "5"}):
            self.begin()
            self.assertIn("already running", self.post("/api/blind/start", body)[1]["error"])
            status, out = self.post("/api/compare/start", {"ids": IDS})
            self.assertEqual(status, 409)
            self.assertIn("blind test", out["error"])
            self.app.blind_stop()

    def test_no_engine_and_no_second_test_starts_until_the_memory_is_free(self):
        """Review findings: the OCR and speech engines could start during a test, and a second test could start while
        the first one's llama-server was still ending."""
        starts = {"ocr": self.app.ocr, "transcribe": self.app.transcribe, "whisper": self.app.whisper}
        for engine in starts.values():
            p = unittest.mock.patch.object(engine, "start", side_effect=lambda *a: (202, {"state": "starting"}))
            p.start()
            self.addCleanup(p.stop)
        p = unittest.mock.patch.object(self.app, "whisper_local", lambda: ({"ggml-tiny.bin": "/x"}, {}))
        p.start()
        self.addCleanup(p.stop)

        def tries():
            return [self.post(f"/api/{name}/start", {"model": "ggml-tiny.bin"}) for name in starts]
        self.assertEqual([code for code, _ in tries()], [202] * 3)
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "5"}):
            self.begin()
            self.until(lambda s: s["progress"]["step"] == "asking")
        server, go = self.app.blind.comparison.server, threading.Event()
        real = server.stop
        server.stop = lambda: (go.wait(20), real())
        stopping = threading.Thread(target=self.app.blind_stop)
        for step in ("running", "stopping"):
            with self.subTest(step=step):
                for code, body in tries():
                    self.assertEqual(code, 409)
                    self.assertIn("blind test", body["error"])
                code, body = self.post("/api/blind/start", {"ids": IDS, "prompts": ["again"]})
                self.assertEqual(code, 409, body)
            if step == "running":
                stopping.start()
                self.until(lambda s: s["state"] == "stopped")
        go.set()
        stopping.join(20)
        self.assertEqual([code for code, _ in tries()], [202] * 3)

    def test_a_missing_answer_is_a_failed_prompt_not_a_broken_page(self):
        test = blind_test.BlindTest([(Path("/m") / i, i) for i in IDS], ["p1", "p2"], find_server=lambda: ["x"], board=None)
        test.comparison = FakeComparison([["one", "one"], ["two"]])
        self.assertEqual([p["state"] for p in test.status()["prompts"]], ["open", "failed"])

    def test_closing_the_setup_page_stops_the_test(self):
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "5"}):
            self.begin()
            self.until(lambda s: s["progress"]["step"] == "asking")
            proc = self.app.blind.comparison.server.proc
            self.app.close()
        self.assertIsNotNone(proc.poll())

    def test_closing_the_setup_page_during_a_start_stops_the_new_test(self):
        """Review finding: the page server can close after the test has started llama-server and before the start
        request has returned. close() must then know the new test, or its llama-server stays behind."""
        started, tests = blind_test.BlindTest.start, []

        def start_then_close(test):
            out = started(test)
            tests.append(test)
            end = time.monotonic() + 20
            while test.comparison.servers_running() is None and time.monotonic() < end:
                time.sleep(0.02)
            self.assertIsNotNone(test.comparison.servers_running(), "llama-server never started")
            self.app.close()
            return out
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_REPLY_S": "20"}), \
                unittest.mock.patch.object(blind_test.BlindTest, "start", start_then_close):
            self.app.blind_start({"ids": IDS, "prompts": ["p1"]})
        self.addCleanup(tests[0].stop)
        self.assertIsNone(tests[0].comparison.servers_running(), "llama-server is still running")
        self.assertEqual(tests[0].status()["state"], "stopped")

    def test_thinking_is_off_when_llama_server_can_do_that(self):
        for flags, want in (({"--ctx-size", "--reasoning-budget"}, ["-c", "4096", "--reasoning-budget", "0"]),
                            ({"--ctx-size"}, ["-c", "4096"]), (set(), [])):
            with self.subTest(flags=flags), unittest.mock.patch.object(self.app.chat, "help_flags", lambda patient=False: flags), \
                    unittest.mock.patch.object(blind_test.compare, "Comparison") as made:
                made.return_value = FakeComparison()
                self.begin()
                self.assertEqual(made.call_args.kwargs["settings"], want)
                self.assertTrue(made.call_args.kwargs["strict"])

    def test_only_the_start_route_takes_a_large_body(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("POST", "/api/blind/vote", b" " * 5000, {"X-LP-Token": self.app.token})
        self.assertEqual(conn.getresponse().status, 413)


class TestPage(unittest.TestCase):
    def test_page_scenarios(self):
        """The page's real script (tests/blind_test_harness.js) against a fake setup server."""
        done = subprocess.run(["node", str(HERE / "blind_test_harness.js"),
                               str(HERE.parent / "ui" / "blind-test" / "index.html")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        results = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(results), 20, done.stdout + done.stderr)
        for r in results:
            with self.subTest(r["name"]):
                self.assertTrue(r["ok"], r["detail"])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
