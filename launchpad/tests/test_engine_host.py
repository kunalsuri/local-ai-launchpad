"""Tests for utils/engine_host.py: what the setup server's two engines share. Each engine's own tests
(test_ocr_engine.py, test_transcribe_engine.py) start a fake engine; these check what a subclass may change."""
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import engine_host  # noqa: E402
import ocr_engine  # noqa: E402
import transcribe_engine  # noqa: E402


class TestMessagesAndTitles(unittest.TestCase):
    def test_each_engine_keeps_its_own_words(self):
        for cls, label, title in ((ocr_engine.OcrEngine, "OCR engine", "OCR engine"),
                                  (transcribe_engine.TranscribeEngine, "transcribe engine", "Transcribe engine")):
            with self.subTest(label):
                eng = cls(system="Linux", environ={})
                eng.manifest = lambda: (None, ["no manifest"])
                eng.job = {"state": "stopping"}
                code, body = eng.start()
                self.assertEqual((code, body["error"]),
                                 (409, f"The {label} is still stopping. Try again in a moment."))
                self.assertEqual(body["title"], title)


class TestWhileRunning(unittest.TestCase):
    def test_only_the_transcribe_engine_is_given_to_the_guard(self):
        ocr = ocr_engine.OcrEngine(system="Linux", environ={})
        self.assertEqual(ocr._while_running(unittest.mock.Mock(), 0.0), 0.0)
        seen = []
        eng = transcribe_engine.TranscribeEngine(system="Linux", environ={}, watch=seen.append, watch_every=3.0)
        proc = unittest.mock.Mock(pid=4321)
        with unittest.mock.patch("time.monotonic", lambda: 100.0):
            last = eng._while_running(proc, 0.0)
            self.assertEqual(eng._while_running(proc, last), last, "not again before watch_every has passed")
        self.assertEqual((seen, last), ([4321], 100.0))


class TestRunningPort(unittest.TestCase):
    def test_a_port_is_given_only_while_the_engine_runs(self):
        eng = engine_host.EngineHost("Linux", {}, None, None, None, None, 8000)
        for job, port in (({"state": "idle"}, None), ({"state": "starting", "port": 8000}, None),
                          ({"state": "running", "port": 8000}, 8000)):
            with self.subTest(job=job):
                eng.job = job
                self.assertEqual(eng._running_port(), port)


if __name__ == "__main__":
    unittest.main()
