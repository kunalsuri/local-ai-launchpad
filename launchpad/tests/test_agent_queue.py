"""Exercise the agent queue entry point offline. Never use a real provider or GitHub account."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

TOOLS = str(Path(__file__).resolve().parents[1] / "tools")


class TestAgentQueue(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [TOOLS, *sys.path]))
        import agent_queue
        self.main = agent_queue.main
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = folder / "queue.sqlite"
        self.config = folder / "agents.json"
        self.settings = {"coder": ["agent", "write code"], "reviewer": ["agent", "review"]}
        self.config.write_text(json.dumps(self.settings), encoding="utf-8")
        self.base = ["--repo", "owner/project", "--state", str(self.state)]
        self.run_once = [*self.base, "--config", str(self.config)]
        self.out = self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        self.err = self.enterContext(patch("sys.stderr", new_callable=io.StringIO))
        self.github, self.provider, self.worker = Mock(), Mock(), Mock()
        self.modules = self.enterContext(patch.dict(sys.modules, {
            "agent_github": Mock(GitHub=self.github),
            "agent_provider": Mock(Provider=self.provider),
            "agent_worker": Mock(Worker=self.worker),
        }))
        self.queue = self.worker.return_value
        self.queue.status.return_value = [{"issue": 3, "step": "review"}]

    def test_once(self):
        self.assertEqual(self.main(self.run_once), 0)
        self.github.assert_called_once_with("owner/project")
        self.provider.assert_called_once_with(**self.settings)
        self.worker.assert_called_once_with(self.state, "owner/project", self.github.return_value,
                                            self.provider.return_value)
        self.queue.poll.assert_called_once_with()
        self.assertEqual(json.loads(self.out.getvalue()), self.queue.status.return_value)
        self.queue.close.assert_called_once_with()

    def test_status_is_local(self):
        self.config.unlink()
        self.assertEqual(self.main([*self.base, "--status"]), 0)
        self.github.assert_not_called()
        self.provider.assert_not_called()
        self.worker.assert_called_once_with(self.state, "owner/project", None, None)
        self.queue.poll.assert_not_called()
        self.assertEqual(json.loads(self.out.getvalue()), self.queue.status.return_value)

    def test_watch_interrupt(self):
        with patch("time.sleep", side_effect=[None, KeyboardInterrupt]) as sleep:
            self.assertEqual(self.main([*self.run_once, "--watch", "--interval", "12"]), 130)
        self.assertEqual(self.queue.poll.call_count, 2)
        sleep.assert_called_with(12)
        self.assertEqual(len(self.out.getvalue().splitlines()), 2)
        self.queue.close.assert_called_once_with()

    def test_explicit_local_details(self):
        self.assertEqual(self.main([*self.base, "--status", "--details"]), 0)
        self.queue.status.assert_called_once_with(details=True)
        self.queue.poll.assert_not_called()
        with self.assertRaises(SystemExit):
            self.main([*self.run_once, "--details"])

    def test_reject_bad_inputs_before_poll(self):
        for args in (self.base, [*self.base, "--status", "--watch"],
                     [*self.run_once, "--state", ":memory:"],
                     [*self.run_once, "--watch", "--interval", "0"]):
            with self.subTest(args=args):
                with self.assertRaises(SystemExit) as error:
                    self.main(args)
                self.assertEqual(error.exception.code, 2)
        for data in ("secret", "[]", '{"coder": ["secret"]}', '{"extra": "secret"}'):
            self.config.write_text(data, encoding="utf-8")
            with self.subTest(data=data):
                with self.assertRaises(SystemExit) as error:
                    self.main(self.run_once)
                self.assertEqual(error.exception.code, 2)
        self.assertNotIn("secret", self.err.getvalue())
        self.worker.assert_not_called()

    def test_poll_error_ends_watch_without_exposing_output(self):
        self.queue.poll.side_effect = RuntimeError("secret")
        self.assertEqual(self.main([*self.run_once, "--watch"]), 1)
        self.assertNotIn("secret", self.err.getvalue())
        self.assertIn("poll", self.err.getvalue())
        self.queue.close.assert_called_once_with()

    def test_assignment_through_review_across_invocations(self):
        # Use the real queue database and command protocol. Fake only the external boundaries.
        del self.modules["agent_worker"], self.modules["agent_provider"]
        api = self.github.return_value
        api.numbers.return_value = [4]
        api.approved.return_value = dict(number=4, title="Task", body="private", approval="42")
        api.ci.return_value = "passed"
        revision = "a" * 64
        replies = [dict(status="ready", revision=revision, pr=8), dict(status="approved", revision=revision)]
        self.config.write_text(json.dumps(dict(self.settings, timeout=31)), encoding="utf-8")
        with patch("subprocess.run") as run:
            run.side_effect = [subprocess.CompletedProcess([], 0, json.dumps(r).encode()) for r in replies]
            for args in (self.run_once, self.run_once, self.run_once, [*self.base, "--status"]):
                self.assertEqual(self.main(args), 0)
        self.assertEqual([call.args[0] for call in run.call_args_list], list(self.settings.values()))
        self.assertEqual([json.loads(call.kwargs["input"])["role"] for call in run.call_args_list], ["code", "review"])
        self.assertEqual(run.call_args.kwargs["timeout"], 31)
        self.assertNotIn("private", self.out.getvalue())
        stages = [json.loads(line)[0]["stage"] for line in self.out.getvalue().splitlines()]
        self.assertEqual(stages, ["ci", "review", "handoff", "handoff"])

    def test_real_child_processes_on_retry(self):
        del self.modules["agent_worker"], self.modules["agent_provider"]
        api = self.github.return_value
        api.numbers.return_value = [4]
        api.approved.return_value = dict(number=4, title="Task", body="line\n$(data)", approval="42")
        api.ci.return_value = "passed"
        # Two independent Python processes stand in for the installed provider commands.
        script = """
import json, sys
job = json.load(sys.stdin)
assert job["role"] == sys.argv[1]
assert job["issue"]["body"] == "line\\n$(data)"
if job["role"] == "review":
    assert job["pr"] == 8
    result = dict(status="approved", revision=job["revision"])
elif job["attempt"] == 1:
    result = dict(status="failed", feedback="test failed")
else:
    assert job["feedback"] == "test failed"
    result = dict(status="ready", revision="a" * 64, pr=8)
print(json.dumps(dict(result, tokens=10)))
"""
        command = [sys.executable, "-I", "-c", script]
        self.config.write_text(json.dumps({"coder": command + ["code"], "reviewer": command + ["review"]}),
                               encoding="utf-8")
        for _ in range(4):
            self.assertEqual(self.main(self.run_once), 0)
        final = json.loads(self.out.getvalue().splitlines()[-1])[0]
        self.assertEqual((final["stage"], final["tokens"], final["failures"]), ("handoff", 30, 1))
