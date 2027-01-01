"""Tests for utils/setup_common.py: what the setup page's server and its topic modules share."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import downloads  # noqa: E402
import setup_common  # noqa: E402


class TestShared(unittest.TestCase):
    def test_each_system_gets_its_own_launcher(self):
        self.assertEqual(setup_common.launcher("Windows", "serve"), "launchpad.bat serve")
        self.assertEqual(setup_common.serve_cmd("Linux"), "./launchpad.sh serve")
        self.assertEqual(setup_common.launcher("Darwin", "launchpad"), "./launchpad.sh")

    def test_a_download_that_did_not_finish_says_why(self):
        got = downloads.Result([], "hub-unreachable", "x.gguf", "The proxy refused.")
        self.assertIn("The proxy refused. Nothing was downloaded.", setup_common.download_error(got))
        self.assertEqual(setup_common.download_error(downloads.Result([], "new reason", "x.gguf")),
                         setup_common.DOWNLOAD_ERRORS[""])

    def test_a_job_keeps_its_own_copy_of_the_state(self):
        job = setup_common.Job()
        job.set(state="downloading")
        job.snapshot()["state"] = "done"
        self.assertTrue(job.is_in(("downloading",)))
        self.assertFalse(job.running())


if __name__ == "__main__":
    unittest.main()
