"""Tests for utils/speech_lab.py: one recording, in 0.5 s parts, given to every running speech engine.

The engines here are small fake objects with the two hosts' method names (WhisperServer.transcribe,
TranscribeEngine.stream_*), and the clock is a fake one the engines move forward while they work, so every number the
lab reports (first word, work, rtf) is exact and no test sleeps for it (rule 2). The same lab against the real fake
programs is in test_ui_server.TestSpeechApi.
"""
import sys
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import speech_audio  # noqa: E402
import speech_lab  # noqa: E402

PART = speech_audio.speech_like(0.5)            # one 0.5 s part: 16000 bytes
assert len(PART) == 16000


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class FakeWhisper:
    """status, and transcribe(wav): records each WAV, takes `cost` seconds of the fake clock, answers `answers` in turn."""

    def __init__(self, clock, cost=0.2, running=True):
        self.clock, self.cost, self.running = clock, cost, running
        self.calls = []
        self.answers = []                       # (status, body) to give next; empty: "words so far"
        self.gate = None                        # an Event the call waits for (a slow whisper)
        self.entered = threading.Event()

    def status(self):
        return {"state": "running" if self.running else "idle"}

    def transcribe(self, data, timeout=300.0):
        self.calls.append(data)
        self.entered.set()
        if self.gate is not None:
            self.gate.wait(10)
        self.clock.now += self.cost
        if self.answers:
            return self.answers.pop(0)
        return 200, {"text": f"win{len(self.calls)}", "ms": 1}


class FakeTranscribe:
    def __init__(self, clock, cost=0.05, running=True):
        self.clock, self.cost, self.running = clock, cost, running
        self.fed, self.started, self.finished = [], [], []
        self.start_answer = None
        self.feed_answer = None
        self.words = 0

    def status(self):
        return {"state": "running" if self.running else "idle"}

    def stream_start(self, body=None):
        self.started.append(body)
        return self.start_answer or (200, {"stream": "s1"})

    def stream_feed(self, stream, pcm):
        self.fed.append((stream, pcm))
        self.clock.now += self.cost
        if self.feed_answer is not None:
            return self.feed_answer
        self.words += len(pcm) // 16000
        return 200, {"display": " ".join(f"w{i}" for i in range(1, self.words + 1))}

    def stream_finish(self, stream):
        self.finished.append(stream)
        return 200, {"display": " ".join(f"w{i}" for i in range(1, self.words + 1)) + " done", "is_final": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.whisper = FakeWhisper(self.clock)
        self.transcribe = FakeTranscribe(self.clock)
        self.lab = speech_lab.Lab(self.whisper, self.transcribe, clock=self.clock, read_timeout=5.0, idle_seconds=120)
        self.lab.finish_timeout = 5.0

    def open(self, *engines):
        status, body = self.lab.start(list(engines or speech_lab.ENGINES))
        self.assertEqual(status, 200, body)
        return body["session"]

    def feed(self, sid, count=1, part=PART):
        out = None
        for _ in range(count):
            status, out = self.lab.feed(sid, part)
            self.assertEqual(status, 200, out)
        return out


class TestWav(unittest.TestCase):
    def test_the_header_is_the_one_the_test_helper_writes(self):
        self.assertEqual(speech_lab.wav(PART), speech_audio.wav(PART))
        self.assertEqual(len(speech_lab.wav(b"")), 44)


class TestStart(Base):
    def test_a_session_id_is_random_and_both_engines_are_in_the_report(self):
        a = self.open()
        self.lab.finish(a)
        b = self.open()
        self.assertNotEqual(a, b)
        self.assertRegex(a, r"^[0-9a-f]{32}$")
        report = self.lab.status()["session"]
        self.assertEqual(sorted(report["engines"]), ["transcribe.cpp", "whisper.cpp"])
        self.assertEqual(self.transcribe.started, [{}, {}], "transcribe's stream is opened at the start")

    def test_only_the_engines_asked_for_are_used(self):
        sid = self.open("whisper.cpp")
        self.assertEqual(self.transcribe.started, [])
        report = self.feed(sid)
        self.assertEqual(list(report["engines"]), ["whisper.cpp"])
        self.assertEqual(self.transcribe.fed, [])

    def test_a_bad_list_is_400_in_words(self):
        for bad in (None, [], "whisper.cpp", [3], ["nothing.cpp"]):
            with self.subTest(bad=bad):
                status, body = self.lab.start(bad)
                self.assertEqual(status, 400)
                self.assertIn("whisper.cpp", body["error"])

    def test_an_engine_that_is_not_running_is_refused_and_named(self):
        self.whisper.running = False
        status, body = self.lab.start(["whisper.cpp", "transcribe.cpp"])
        self.assertEqual(status, 409)
        self.assertIn("whisper.cpp is not running", body["error"])
        self.assertNotIn("transcribe.cpp is not running", body["error"])
        self.assertIn("Start it", body["error"])
        self.assertEqual(self.transcribe.started, [], "nothing was opened")
        self.assertIsNone(self.lab.status()["session"])

    def test_both_not_running_are_both_named(self):
        self.whisper.running = self.transcribe.running = False
        status, body = self.lab.start(["transcribe.cpp", "whisper.cpp"])
        self.assertEqual(status, 409)
        self.assertIn("whisper.cpp and transcribe.cpp are not running", body["error"])

    def test_a_second_start_while_one_is_open_is_409(self):
        self.open()
        status, body = self.lab.start(["whisper.cpp"])
        self.assertEqual(status, 409)
        self.assertIn("already open", body["error"])

    def test_a_second_start_cannot_take_over_while_the_stream_opens(self):
        entered, release = threading.Event(), threading.Event()
        start = self.transcribe.stream_start

        def delayed(body):
            entered.set()
            if not release.wait(10):
                return 503, {"error": "Test stream timed out."}
            return start(body)

        self.transcribe.stream_start = delayed
        first = []
        worker = threading.Thread(target=lambda: first.append(self.lab.start(["transcribe.cpp"])))
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            self.assertEqual(self.lab.start(["whisper.cpp"])[0], 409)
            self.assertIsNone(self.lab.status()["session"])
        finally:
            release.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        status, body = first[0]
        self.assertEqual(status, 200, body)
        self.feed(body["session"])
        self.assertEqual(self.lab.finish(body["session"])[0], 200)

    def test_stop_during_stream_start_cannot_replace_the_next_recording(self):
        entered, release = threading.Event(), threading.Event()

        def delayed(body):
            entered.set()
            release.wait(10)
            return 200, {"stream": "late"}

        self.transcribe.stream_start = delayed
        self.whisper.stop = lambda: {"state": "stopped"}
        first = []
        worker = threading.Thread(target=lambda: first.append(self.lab.start(list(speech_lab.ENGINES))))
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            self.lab.stop_engine(speech_lab.WHISPER)
            new = self.open("whisper.cpp")
        finally:
            release.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(first[0][0], 409)
        self.assertEqual(self.transcribe.finished, ["late"])
        self.feed(new)

    def test_an_idle_session_is_closed_by_the_next_start(self):
        old = self.open()
        self.feed(old)
        self.clock.now += 119
        self.assertEqual(self.lab.start(["whisper.cpp"])[0], 409)
        self.clock.now += 2
        new = self.open()
        self.assertNotEqual(old, new)
        self.assertEqual(self.transcribe.finished, ["s1"], "its engine stream was ended so a new one can open")
        self.assertEqual(self.lab.feed(old, PART)[0], 404)

    def test_the_engine_refusing_a_stream_ends_the_start_in_words(self):
        self.transcribe.start_answer = (503, {"error": "The model is not there yet."})
        status, body = self.lab.start(["whisper.cpp", "transcribe.cpp"])
        self.assertEqual(status, 503)
        self.assertIn("transcribe.cpp could not start a stream: The model is not there yet.", body["error"])
        self.assertIsNone(self.lab.status()["session"])
        self.transcribe.start_answer = None
        self.open()

    def test_status_says_which_engines_run(self):
        self.transcribe.running = False
        s = self.lab.status()
        self.assertEqual({e["name"]: e["running"] for e in s["engines"]}, {"whisper.cpp": True, "transcribe.cpp": False})
        self.assertEqual((s["step_ms"], s["window_ms"], s["session"]), (500, 5000, None))


class TestFeed(Base):
    def test_bad_parts_are_400_in_words(self):
        sid = self.open()
        for bad, word in ((b"", "even"), (b"\x01" * 15, "even"), (b"\0" * 32002, "at most 1 second")):
            with self.subTest(size=len(bad)):
                status, body = self.lab.feed(sid, bad)
                self.assertEqual(status, 400)
                self.assertIn(word, body["error"])
        self.assertEqual(self.lab.feed(sid, b"\0" * 32000)[0], 200, "exactly 1 s is fine")
        self.assertEqual(self.lab.feed("a b", PART)[0], 400)
        self.assertEqual(self.lab.feed("nosuchid", PART)[0], 404)

    def test_both_engines_get_the_same_audio(self):
        sid = self.open()
        parts = [speech_audio.speech_like(0.5, seed=i) for i in range(4)]
        for part in parts:
            self.feed(sid, part=part)
        heard_by_transcribe = b"".join(pcm for _, pcm in self.transcribe.fed)
        self.assertEqual(heard_by_transcribe, b"".join(parts))
        self.assertEqual(self.whisper.calls[-1][44:], b"".join(parts), "whisper's last window is all of it (under 5 s)")
        self.assertEqual({s for s, _ in self.transcribe.fed}, {"s1"})

    def test_whisper_is_called_once_per_step_with_a_window_never_over_5_seconds(self):
        sid = self.open("whisper.cpp")
        self.feed(sid, 14)                      # 7 s
        self.assertEqual(len(self.whisper.calls), 14)
        sizes = [len(c) - 44 for c in self.whisper.calls]
        self.assertEqual(sizes[:3], [16000, 32000, 48000])
        self.assertEqual(max(sizes), 5 * 16000 * 2)
        self.assertEqual(sizes[-1], 160000)
        for c in self.whisper.calls:
            self.assertEqual(c[:4], b"RIFF")
        # the window is the newest audio: its last bytes are the last part's
        self.assertEqual(self.whisper.calls[-1][-16000:], PART)

    def test_a_part_of_one_second_is_two_steps_but_one_call_at_the_newest_window(self):
        sid = self.open("whisper.cpp")
        self.assertEqual(self.lab.feed(sid, b"\x01\x00" * 16000)[0], 200)
        self.assertEqual(len(self.whisper.calls), 1)

    def test_the_text_grows_with_transcribe_and_is_the_windows_text_for_whisper(self):
        sid = self.open()
        texts = [self.feed(sid)["engines"] for _ in range(3)]
        self.assertEqual([t["transcribe.cpp"]["text"] for t in texts], ["w1", "w1 w2", "w1 w2 w3"])
        self.assertEqual([t["whisper.cpp"]["text"] for t in texts], ["win1", "win2", "win3"])

    def test_first_word_ms_is_set_once_and_never_changes(self):
        self.whisper.answers = [(200, {"text": ""}), (200, {"text": "  "}), (200, {"text": "hello"})]
        sid = self.open("whisper.cpp")
        seen = []
        for _ in range(5):
            seen.append(self.feed(sid)["engines"]["whisper.cpp"]["first_word_ms"])
        self.assertEqual(seen[:2], [None, None])
        # three calls of 0.2 s on the fake clock, the first part arrived at t=100.0: the word came at 100.6
        self.assertEqual(seen[2], 600)
        self.assertEqual(seen[2:], [600, 600, 600])

    def test_work_and_rtf_are_the_sum_of_the_engines_own_time(self):
        # One engine per recording: both engines share the fake clock, and two calls running together would each
        # see the other's time pass.
        sid = self.open("whisper.cpp")
        report = self.feed(sid, 4)["engines"]["whisper.cpp"]
        self.assertEqual(report["audio_ms"], 2000)
        self.assertEqual(report["work_ms"], 800)                        # 4 calls of 0.2 s
        self.assertEqual(report["rtf"], 0.4)
        self.lab.finish(sid)
        sid = self.open("transcribe.cpp")
        report = self.feed(sid, 4)["engines"]["transcribe.cpp"]
        self.assertEqual((report["work_ms"], report["rtf"], report["state"]), (200, 0.1, "ok"))   # 4 calls of 0.05 s

    def test_rtf_is_zero_before_any_audio(self):
        self.open()
        report = self.lab.status()["session"]["engines"]["whisper.cpp"]
        self.assertEqual((report["rtf"], report["audio_ms"], report["first_word_ms"], report["text"]), (0, 0, None, ""))

    def test_a_slow_whisper_is_busy_and_does_not_hold_up_transcribe(self):
        self.lab.read_timeout = 0.3
        self.whisper.gate = threading.Event()
        sid = self.open()
        first = time.monotonic()
        report = self.feed(sid)["engines"]
        self.assertLess(time.monotonic() - first, 3)
        self.assertEqual(report["whisper.cpp"]["state"], "busy")
        self.assertEqual(report["transcribe.cpp"]["state"], "ok")
        self.assertEqual(report["transcribe.cpp"]["text"], "w1")
        report = self.feed(sid)["engines"]
        self.assertEqual(report["transcribe.cpp"]["text"], "w1 w2", "transcribe goes on")
        self.assertEqual(report["whisper.cpp"]["state"], "busy")
        self.assertEqual(len(self.whisper.calls), 1, "a busy engine is not given a second call")
        self.whisper.gate.set()
        self.lab.session.tracks["whisper.cpp"].thread.join(5)
        report = self.feed(sid)["engines"]
        self.assertEqual(report["whisper.cpp"]["state"], "ok")
        self.assertEqual(len(self.whisper.calls), 2)
        self.assertEqual(len(self.whisper.calls[1]) - 44, 3 * 16000, "its next window is the newest audio, all 1.5 s")

    def test_a_failing_whisper_is_failed_in_words_and_transcribe_goes_on(self):
        self.whisper.answers = [(502, {"error": "whisper-server stopped unexpectedly."})]
        sid = self.open()
        report = self.feed(sid)["engines"]
        self.assertEqual(report["whisper.cpp"]["state"], "failed")
        self.assertIn("whisper-server stopped unexpectedly", report["whisper.cpp"]["error"])
        self.assertEqual(report["transcribe.cpp"]["text"], "w1")
        report = self.feed(sid)["engines"]
        self.assertEqual((report["whisper.cpp"]["state"], report["whisper.cpp"]["error"]), ("ok", ""), "tried again")

    def test_a_failing_transcribe_is_failed_and_whisper_goes_on(self):
        self.transcribe.feed_answer = (502, {"error": "The transcribe engine stopped."})
        sid = self.open()
        report = self.feed(sid, 2)["engines"]
        self.assertEqual(report["transcribe.cpp"]["state"], "failed")
        self.assertIn("The transcribe engine stopped.", report["transcribe.cpp"]["error"])
        self.assertEqual(len(self.transcribe.fed), 1, "a lost stream is not fed again")
        self.assertEqual(report["whisper.cpp"]["text"], "win2")
        self.assertEqual(report["whisper.cpp"]["state"], "ok")

    def test_an_engine_that_raises_is_failed_not_a_crash(self):
        def boom(data, timeout=0):
            raise OSError("socket closed")
        self.whisper.transcribe = boom
        sid = self.open()
        report = self.feed(sid)["engines"]
        self.assertEqual(report["whisper.cpp"]["state"], "failed")
        self.assertIn("socket closed", report["whisper.cpp"]["error"])


class TestFinish(Base):
    def block_stream_finish(self):
        entered, release = threading.Event(), threading.Event()

        def blocked(stream):
            self.transcribe.finished.append(stream)
            entered.set()
            release.wait(15)
            return 200, {"display": "done"}

        self.transcribe.stream_finish = blocked
        self.whisper.stop = lambda: {"state": "stopped"}
        return entered, release

    def test_stop_does_not_wait_forever_for_the_other_engine(self):
        entered, release = self.block_stream_finish()
        self.open()
        worker = threading.Thread(target=self.lab.stop_engine, args=(speech_lab.WHISPER,))
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertIsNone(self.lab.status()["session"])
        finally:
            release.set()
            worker.join(5)

    def test_stop_during_finish_ends_the_stream_once_and_preserves_the_next_recording(self):
        entered, release = self.block_stream_finish()
        old = self.open()
        result = []
        worker = threading.Thread(target=lambda: result.append(self.lab.finish(old)))
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            self.lab.stop_engine(speech_lab.WHISPER)
            new = self.open("whisper.cpp")
        finally:
            release.set()
            worker.join(10)
        self.assertEqual(self.transcribe.finished, ["s1"])
        self.assertEqual(result[0][0], 404)
        self.feed(new)

    def test_finish_gives_the_final_texts_and_closes_the_session(self):
        sid = self.open()
        self.feed(sid, 3)
        status, report = self.lab.finish(sid)
        self.assertEqual(status, 200)
        self.assertTrue(report["final"])
        self.assertEqual(report["engines"]["transcribe.cpp"]["text"], "w1 w2 w3 done")
        self.assertEqual(report["engines"]["whisper.cpp"]["text"], "win4", "one more pass on the window")
        self.assertEqual(len(self.whisper.calls), 4)
        self.assertEqual(self.transcribe.finished, ["s1"])
        self.assertIsNone(self.lab.status()["session"])
        self.assertEqual(self.lab.feed(sid, PART)[0], 404)
        self.assertEqual(self.lab.finish(sid)[0], 404)
        self.assertEqual(self.lab.start(["whisper.cpp"])[0], 200, "the next recording can start")

    def test_finish_with_no_audio_does_not_call_whisper(self):
        sid = self.open()
        status, report = self.lab.finish(sid)
        self.assertEqual(status, 200)
        self.assertEqual(self.whisper.calls, [])
        self.assertEqual(report["audio_ms"], 0)

    def test_finish_sends_the_audio_held_back_while_transcribe_was_busy(self):
        self.lab.read_timeout = 0.1
        sid = self.open("transcribe.cpp")
        gate = threading.Event()
        real = self.transcribe.stream_feed

        def slow(stream, pcm):
            gate.wait(10)
            return real(stream, pcm)
        self.transcribe.stream_feed = slow
        self.feed(sid)
        self.feed(sid)                          # held back: the first call is still running
        self.assertEqual(self.lab.status()["session"]["engines"]["transcribe.cpp"]["state"], "busy")
        gate.set()
        status, report = self.lab.finish(sid)
        self.assertEqual(status, 200)
        self.assertEqual(self.transcribe.words, 2, "both parts reached the engine, in order")
        self.assertEqual(report["engines"]["transcribe.cpp"]["text"], "w1 w2 done")

    def test_a_failed_engine_does_not_stop_the_other_finishing(self):
        sid = self.open()
        self.feed(sid)
        self.transcribe.feed_answer = (502, {"error": "gone"})
        self.feed(sid)
        status, report = self.lab.finish(sid)
        self.assertEqual(status, 200)
        self.assertEqual(report["engines"]["transcribe.cpp"]["state"], "failed")
        self.assertEqual(report["engines"]["whisper.cpp"]["state"], "ok")
        self.assertIsNone(self.lab.status()["session"])


if __name__ == "__main__":
    unittest.main()
