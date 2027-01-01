"""Tests for utils/setup_guard.py: the Guard page's refusals and the guarded port."""
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
from setup_guard import GuardTopic  # noqa: E402


class TestGuardTopic(unittest.TestCase):
    def test_a_mode_or_trace_choice_that_is_no_choice_is_refused(self):
        self.assertEqual(GuardTopic().guard_set_mode({"mode": "off please"})[0], 400)
        self.assertEqual(GuardTopic().guard_set_traces({"on": "yes"})[0], 400)

    def test_an_external_app_gets_no_port_without_a_guarded_address(self):
        topic = GuardTopic()
        topic.follow = unittest.mock.Mock(proxy=None)
        self.assertEqual(topic._guarded_port(), 0)
        topic.guard_proxy = unittest.mock.Mock(port=8081)
        self.assertEqual(topic._guarded_port(), 8081)

    def test_other_programs_are_told_to_start_a_chat_first(self):
        topic = GuardTopic()
        topic.chat = unittest.mock.Mock()
        topic.chat.status.return_value = {"state": "idle"}
        self.assertIn("Start a chat", topic.clients()["error"])


if __name__ == "__main__":
    unittest.main()
