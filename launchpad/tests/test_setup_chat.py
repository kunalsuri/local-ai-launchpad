"""Tests for utils/setup_chat.py: what is answered before llama-server is asked anything."""
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
from setup_chat import ChatTopic  # noqa: E402


class TestChatTopic(unittest.TestCase):
    def test_a_bad_port_setting_or_context_is_refused(self):
        for body in ({"port": 80}, {"preset": "none such"}, {"ctx": 1.5}, {"spec": "yes"}):
            with self.subTest(body=body):
                self.assertEqual(ChatTopic().chat_start(body)[0], 400)

    def test_before_any_comparison_or_test_there_is_nothing_to_stop_or_vote_on(self):
        topic = ChatTopic()
        topic.compare = topic.blind = None
        self.assertEqual(topic.compare_stop(), {"state": "idle", "models": [], "prompts": []})
        self.assertEqual(topic.blind_vote({})[0], 409)

    def test_a_decision_model_has_no_page_without_a_guarded_address(self):
        topic = ChatTopic()
        topic.guard_proxy = None
        self.assertEqual(topic._decision_pages({"state": "running"}), [])
        topic.guard_proxy = unittest.mock.Mock(port=8081, pages=["decisions"])
        self.assertEqual(topic._decision_pages({"state": "running"}),
                         [{"id": "decisions", "url": "http://127.0.0.1:8081/decisions/"}])


if __name__ == "__main__":
    unittest.main()
