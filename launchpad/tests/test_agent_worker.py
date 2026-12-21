"""Exercise the durable worker against a fake GitHub account and scripted agents."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_wiki import TOOLS, load

with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    worker = load("agent_worker")
SHA = "a" * 64
READY = dict(status="ready", revision=SHA, pr=8, session_id="coder")
APPROVED = dict(status="approved", revision=SHA, session_id="reviewer", hidden_check="add(2, 3) gives 5: passed")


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

    def test_assignment_safety(self):
        self.github.approved.return_value = None
        self.worker.poll()
        self.provider.assert_not_called()
        other = self.start()
        self.github.approved.return_value = self.issue
        self.provider.side_effect = lambda *_: other.poll() or READY
        self.step()
        self.assertIn("operation_id", self.provider.call_args.args[1])
        self.github.approved.return_value = dict(self.issue, title="edited")
        self.assertEqual(self.step()["stage"], "blocked")
        self.provider.assert_called_once()
        self.github.numbers.return_value = [5]
        self.github.approved.return_value = dict(self.issue, number=5, approval="next")
        self.assertEqual(self.step()["stage"], "ci")
        self.github.approved.return_value = None
        self.assertEqual(self.step()["stage"], "blocked")

    def test_dispatch_recovery(self):
        with patch.object(self.worker, "dispatch", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.step()
        self.provider.assert_not_called()
        self.worker = self.start()
        with patch.object(self.worker, "consume", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.step()
        self.assertEqual(self.worker.status()[0]["stage"], "received")
        self.worker = self.start()
        self.assertEqual(self.step()["pr"], 8)
        self.provider.assert_called_once()
        self.step()
        self.provider.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.step()
        self.github.approved.return_value = dict(self.issue, approval="new")
        self.worker = self.start()
        self.assertEqual(self.step()["stage"], "dispatching")
        self.assertEqual(self.provider.call_count, 2)

    def test_review_isolation(self):
        self.provider.return_value = dict(READY, session_id="coder")
        self.step()
        self.step()
        self.provider.return_value = dict(APPROVED, session_id="coder")
        self.assertEqual(self.step()["stage"], "blocked")
        self.assertNotIn("coder", str(self.provider.call_args.args[1]))
        self.assertNotIn("feedback", self.provider.call_args.args[1])

    def test_relabel_during_coding(self):
        def relabel(*args):
            self.github.approved.return_value = dict(self.issue, approval="next")
            return READY

        self.provider.side_effect = relabel
        self.assertEqual(self.step()["stage"], "blocked")
        self.step()
        self.provider.assert_called_once()
        self.assertEqual(self.worker.status()[0]["pr"], 8)

    def test_missing_identity(self):
        self.step()
        self.step()
        self.provider.return_value = dict(status="approved", revision=SHA, hidden_check="passed")
        self.assertEqual(self.step()["stage"], "blocked")

    def test_mixed_execution(self):
        self.step()
        self.step()
        with patch.object(type(self.provider), "mode", return_value="simulation", create=True):
            self.assertEqual(self.step()["stage"], "blocked")
        self.provider.assert_called_once()

    def test_missing_failed_session(self):
        self.provider.side_effect = [dict(status="failed", feedback="private"), READY, APPROVED]
        for _ in range(3):
            self.step()
        result = self.step()
        self.assertIsNone(result["sessions"])
        self.assertEqual(result["stage"], "blocked")

    def test_legacy_relabel(self):
        self.legacy_stop("approval changed during dispatch")

    def test_legacy_uncertainty(self):
        self.legacy_stop("uncertain dispatch result")

    def legacy_stop(self, reason):
        import json
        job = worker.task(self.issue)
        worker.stop(job, reason)
        with self.worker.db:
            self.worker.db.execute("INSERT INTO jobs VALUES (?,?,?,?)", ("owner/repo", 4, "42", json.dumps(job)))
        self.github.approved.return_value = dict(self.issue, approval="new")
        self.step()
        self.provider.assert_not_called()

    def test_recovered_revocation(self):
        self.step()
        self.step()
        self.provider.return_value = APPROVED
        with patch.object(self.worker, "consume", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.step()
        self.github.approved.side_effect = [self.issue, None]
        self.assertEqual(self.step()["stage"], "blocked")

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

    def test_measurements(self):
        self.provider.side_effect = [
            dict(READY, provider="fixture", session_id="private-1", input_tokens=8, output_tokens=2,
                 cost_usd=0.1),
            dict(APPROVED, provider="fixture", session_id="private-2", tokens=3),
        ]
        with patch.object(worker.time, "time", return_value=100) as clock:
            first = self.step()
            self.assertEqual(first["total_tokens"], 10)
            self.assertEqual(first["total_cost_usd"], 0.1)
            self.worker.close()
            self.worker = self.start()
            clock.return_value = 110
            self.github.ci.return_value = "pending"
            self.assertEqual(self.step()["ci_wait_seconds"], 10)
            clock.return_value = 115
            self.github.ci.return_value = "passed"
            self.step()
            clock.return_value = 120
            result = self.step()
        self.assertEqual(result["elapsed_seconds"], 20)
        self.assertEqual(result["ci_wait_seconds"], 15)
        self.assertEqual(result["agent_seconds"], 0)
        self.assertEqual(result["total_tokens"], 13)
        self.assertIsNone(result["total_cost_usd"])
        self.assertIsNone(result["total_input_tokens"])
        self.assertIsNone(result["approval_wait_seconds"])
        self.assertEqual(result["sessions"], 2)
        self.assertEqual(result["handoffs"], 1)
        self.assertNotIn("private", str(result))
        code, review = result["calls"]
        self.assertEqual((code["provider"], code["role"], code["output_tokens"]), ("fixture", "code", 2))
        self.assertIsNone(review["input_tokens"])

    def test_correction_measurements(self):
        self.provider.side_effect = [dict(status="failed", feedback="private", session_id="first"), READY, APPROVED]
        self.step()
        self.step()
        self.step()
        result = self.step()
        self.assertEqual(result["corrections_to_handoff"], 1)
        self.assertEqual(result["assignments"], 3)
        self.assertEqual(result["sessions"], 3)
        self.assertIsNone(result["total_tokens"])
        self.assertNotIn("private", str(result))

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

    def test_ci_signatures(self):
        self.github.ci.return_value = "failed"
        for approval, steps, reason in [
            ("repeat", ["lint", "lint"], "repeated failure"),
            ("limit", ["lint", "unit", "audit"], "attempt limit"),
        ]:
            number = 4 if approval == "repeat" else 5
            self.github.numbers.return_value = [number]
            self.github.approved.return_value = dict(self.issue, number=number, approval=approval)
            for index, name in enumerate(steps):
                self.provider.return_value = dict(READY, revision="abc"[index] * 64)
                self.assertEqual(self.step()["stage"], "ci")
                if index:
                    self.assertIn(steps[index - 1], self.provider.call_args.args[1]["feedback"])
                self.github.failure_steps = [["linux", name]]
                result = self.step()
                if index < len(steps) - 1:
                    self.assertEqual(result["stage"], "code")
            self.assertEqual((result["stage"], result["reason"]), ("blocked", reason))
            self.assertEqual(result["attempts"], len(steps))
            self.assertNotIn("feedback", result)
            self.assertIn(steps[-1], self.worker.status(details=True)[-1]["feedback"])

    def test_different_tests_in_one_step(self):
        """Every test job of ci.yml has one test step, so only the test's name tells two failures apart."""
        self.github.ci.return_value = "failed"
        for name, stage in (("test_a.TestA.test_one", "code"), ("test_b.TestB.test_two", "code"),
                            ("test_b.TestB.test_two", "blocked")):
            self.provider.return_value = dict(READY, revision=str(self.provider.call_count) * 64)
            self.step()
            self.github.failure_steps = [["macOS", "Run the tests", name]]
            result = self.step()
            self.assertEqual(result["stage"], stage)
            self.assertIn(name, self.worker.status(details=True)[0]["feedback"])
        self.assertEqual(result["reason"], "repeated failure")

    def test_many_failed_tests_give_short_feedback(self):
        self.github.ci.return_value = "failed"
        self.step()
        self.github.failure_steps = [["macOS", "Run the tests", f"test_a.TestA.test_{n:03}"] for n in range(300)]
        self.step()
        feedback = self.worker.status(details=True)[0]["feedback"]
        self.assertIn("test_019", feedback)
        self.assertNotIn("test_020", feedback)
        self.assertIn("280 more", feedback)

    def test_a_failure_in_one_job_is_not_cut_from_the_feedback(self):
        """Jobs run the same suite, so one broken test appears in each. That must not push out a Windows-only one."""
        self.github.ci.return_value = "failed"
        self.step()
        jobs = [f"job {n}" for n in range(7)] + ["windows"]
        self.github.failure_steps = [[job, "Run the tests", f"test_a.TestA.test_{n}"] for job in jobs for n in range(3)]
        self.github.failure_steps.append(["windows", "Run the tests", "test_b.TestB.test_only_here"])
        self.step()
        feedback = self.worker.status(details=True)[0]["feedback"]
        self.assertIn('"windows / Run the tests"', feedback)
        self.assertIn('"test_b.TestB.test_only_here": ["windows"]', feedback)

    def test_hidden_check_stays_hidden(self):
        """The coder writes its own tests, so they agree with its mistakes. The reviewer's check must not leak to it."""
        secret = "area(-1) must raise: failed"
        self.provider.side_effect = [READY, dict(status="changes", revision=SHA, session_id="r", hidden_check=secret,
                                                 feedback="A negative size is accepted")]
        for _ in range(3):
            result = self.step()
        self.assertEqual(result["stage"], "code")
        self.assertNotIn(secret, str(result), "the plain status does not show it")
        self.assertEqual(self.worker.status(details=True)[0]["hidden_checks"], [secret])
        self.provider.side_effect = [dict(READY, revision="b" * 64)]
        self.step()
        role, request = self.provider.call_args.args
        self.assertEqual((role, request["feedback"]), ("code", "A negative size is accepted"))
        self.assertNotIn("area(-1)", str(request))

    def test_ci_failure_and_review_changes(self):
        self.step()
        self.github.ci.return_value = "failed"
        self.assertEqual(self.step()["stage"], "code")
        self.provider.return_value = dict(READY, revision="b" * 64)
        self.step()
        self.assertEqual(self.provider.call_args.args[1]["pr"], 8)
        self.github.ci.return_value = "passed"
        self.step()
        self.provider.return_value = dict(status="changes", revision="b" * 64, feedback="missing test", session_id="r",
                                          hidden_check="failed")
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
