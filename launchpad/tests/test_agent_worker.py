"""Exercise the durable worker against a fake GitHub account and scripted agents."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from test_wiki import load

worker = load("agent_worker")
SHA = "a" * 64
READY = dict(status="ready", revision=SHA, pr=8)
APPROVED = dict(status="approved", revision=SHA)


class TestWorker(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "worker.db"
        self.github = Mock()
        self.issue = dict(number=4, title="Task", body="private", approval="42")
        self.github.numbers.return_value = [4]
        self.github.approved.return_value = self.issue
        self.github.ci.return_value = "passed"
        self.provider = Mock(return_value=READY)
        self.worker = self.start()

    def start(self):
        instance = worker.Worker(self.path, "owner/repo", self.github, self.provider)
        self.addCleanup(instance.close)
        return instance

    def step(self):
        self.worker.poll()
        return self.worker.status()[-1]

    def test_assignment(self):
        self.github.approved.return_value = None
        self.worker.poll()
        self.provider.assert_not_called()
        self.github.approved.return_value = self.issue
        self.github.numbers.return_value = [4, 4]
        self.assertEqual(self.step()["stage"], "ci")
        self.assertEqual(self.provider.call_count, 1)
        self.assertEqual(self.provider.call_args.args[1]["issue"], self.issue)
        self.github.approved.return_value = dict(self.issue, body="edited")
        self.assertEqual(self.step()["stage"], "blocked")
        self.github.approved.return_value = self.issue
        self.step()
        self.provider.assert_called_once()

    def test_recovery(self):
        self.provider.return_value = dict(status="failed", feedback="test X")
        self.assertEqual(self.step()["stage"], "code")
        self.assertEqual(self.step()["stage"], "blocked")
        self.assertEqual(self.provider.call_args.args[1]["feedback"], "test X")
        self.step()
        self.assertEqual(self.provider.call_count, 2)
        self.github.approved.return_value = dict(self.issue, approval="43")
        self.provider.return_value = dict(status="blocked", feedback="needs approval")
        self.assertEqual(self.step()["stage"], "blocked")
        self.step()
        self.assertEqual(self.provider.call_count, 3)

    def test_review(self):
        self.step()
        self.github.ci.return_value = "pending"
        self.assertEqual(self.step()["stage"], "ci")
        self.github.ci.return_value = "passed"
        self.assertEqual(self.step()["stage"], "review")
        self.provider.return_value = dict(APPROVED, revision="b" * 64)
        self.assertEqual(self.step()["stage"], "blocked")
        role, request = self.provider.call_args.args
        self.assertEqual(role, "review")
        self.assertEqual(request["revision"], SHA)
        self.assertNotIn("feedback", request)

    def test_metrics(self):
        self.provider.side_effect = [dict(READY, tokens=50, cost_usd=0.1), dict(APPROVED, tokens=30)]
        self.step()
        self.step()
        result = self.step()
        self.assertEqual(result["stage"], "handoff")
        self.assertEqual(result["ci"], "passed")
        self.assertEqual(result["review"], "approved")
        self.assertEqual(result["tokens"], 80)
        self.assertEqual(result["cost_usd"], 0.1)
        self.assertEqual(result["cost_reports"], 1)
        self.assertGreaterEqual(result["elapsed_seconds"], 0)
        self.assertEqual((result["attempts"], result["failures"], result["interventions"]), (1, 0, 1))
        self.assertNotIn("private", str(result))
        self.step()
        self.assertEqual(self.provider.call_count, 2)

    def test_restart(self):
        self.step()
        self.worker.close()
        self.worker = self.start()
        self.assertEqual(self.step()["stage"], "review")
        self.provider.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.step()
        self.worker.close()
        self.worker = self.start()
        self.assertEqual(self.step()["stage"], "dispatching")
        self.assertEqual(self.provider.call_count, 2)

    def test_ci_failure_and_review_changes(self):
        self.step()
        self.github.ci.return_value = "failed"
        self.assertEqual(self.step()["stage"], "code")
        self.provider.return_value = dict(READY, revision="b" * 64)
        self.step()
        self.assertEqual(self.provider.call_args.args[1]["pr"], 8)
        self.github.ci.return_value = "passed"
        self.step()
        self.provider.return_value = dict(status="changes", revision="b" * 64, feedback="missing test")
        result = self.step()
        self.assertEqual(result["stage"], "code")
        self.assertEqual(result["failures"], 2)
        self.provider.return_value = dict(status="failed", feedback="other")
        self.assertEqual(self.step()["stage"], "blocked")

    def test_revocation_during_review(self):
        self.step()
        self.step()

        def revoke(*args):
            self.github.approved.return_value = None
            return APPROVED

        self.provider.side_effect = revoke
        self.assertEqual(self.step()["stage"], "blocked")

    def test_changed_pr_stops_correction(self):
        self.step()
        self.github.ci.return_value = "failed"
        self.assertEqual(self.step()["stage"], "code")
        self.github.ci.return_value = "stale"
        self.assertEqual(self.step()["reason"], "PR changed before correction")
        self.provider.assert_called_once()

    def test_recheck_before_handoff(self):
        self.step()
        self.step()
        self.github.ci.side_effect = ["passed", "stale"]
        self.provider.return_value = APPROVED
        self.assertEqual(self.step()["stage"], "blocked")

    def test_missing_usage_is_unknown(self):
        result = self.step()
        self.assertIsNone(result["tokens"])
        self.assertIsNone(result["cost_usd"])

    def test_ci_rerun_avoids_correction(self):
        self.step()
        self.github.ci.return_value = "failed"
        self.step()
        self.github.ci.return_value = "passed"
        self.assertEqual(self.step()["stage"], "review")
        self.provider.assert_called_once()

    def test_private_gate_feedback(self):
        self.provider.return_value = dict(status="blocked", feedback="private question")
        self.assertNotIn("private", str(self.step()))
        self.assertEqual(self.worker.status(details=True)[0]["feedback"], "private question")

    def test_two_workers_and_ambiguous_dispatch(self):
        other = self.start()

        def overlap(*args):
            other.poll()
            raise RuntimeError("private")

        self.provider.side_effect = overlap
        result = self.step()
        self.assertEqual(result["stage"], "blocked")
        self.assertNotIn("private", str(result))
        self.provider.assert_called_once()
