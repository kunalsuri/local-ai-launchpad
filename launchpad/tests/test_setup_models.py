"""Tests for utils/setup_models.py: refusals, terminal commands and stopping a download."""
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import setup_common  # noqa: E402
from setup_models import ModelsTopic  # noqa: E402


class TestModelsTopic(unittest.TestCase):
    def test_a_delete_request_that_names_nothing_usable_is_refused(self):
        for ids in (None, [], "a.gguf", [1], ["a.gguf"] * 201):
            with self.subTest(ids=str(ids)[:30]):
                self.assertEqual(ModelsTopic().delete_models(ids), (400, {"error": "bad request"}))

    def test_a_name_that_could_reach_a_shell_gets_no_command(self):
        topic = ModelsTopic()
        topic.probe = unittest.mock.Mock(system="Linux")
        self.assertEqual(topic.download_commands({"repo": "a/b", "files": [("x$(id).gguf", 1)]}), [])

    def test_only_a_download_of_this_page_can_be_stopped(self):
        topic = ModelsTopic()
        topic.model_dl = setup_common.Job()
        topic.lock, topic.cancel = topic.model_dl.lock, topic.model_dl.cancel
        self.assertEqual(topic.cancel_install(), {"ok": False})
        self.assertFalse(topic.cancel.is_set())
        topic._set(state="downloading")
        self.assertEqual(topic.cancel_install(), {"ok": True})
        self.assertTrue(topic.cancel.is_set())


if __name__ == "__main__":
    unittest.main()
