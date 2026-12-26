"""Tests for utils/setup_speech.py: the refusals that need no engine."""
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
from setup_speech import SpeechTopic  # noqa: E402


class TestRefusals(unittest.TestCase):
    def test_an_unknown_whisper_build_is_refused(self):
        code, out = SpeechTopic().whisper_install({"variant": "vulkan"})
        self.assertEqual(code, 400)
        self.assertIn("auto, cpu, blas, cuda", out["error"])

    def test_a_path_is_not_a_whisper_model_name(self):
        for method in ("whisper_model", "whisper_start"):
            with self.subTest(method=method):
                body = {"name": "../x.bin", "model": "../x.bin"}
                self.assertEqual(getattr(SpeechTopic(), method)(body)[0], 400)

    def test_an_engine_does_not_start_while_the_memory_is_needed(self):
        topic, start = SpeechTopic(), unittest.mock.Mock()
        topic.run_lock = unittest.mock.MagicMock()
        topic.why_busy = lambda action: "busy"
        self.assertEqual(topic._engine_start(start), (409, {"error": "busy"}))
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
