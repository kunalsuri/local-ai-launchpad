"""Provider commands are doubles. No credentials, models or network are needed."""
import json
import subprocess
import unittest
from unittest.mock import patch

from test_wiki import load

provider = load("agent_provider")
READY = dict(status="ready", revision="a" * 64, pr=1)


class TestAgentProvider(unittest.TestCase):
    def setUp(self):
        self.command = self.enterContext(patch.object(provider.subprocess, "run"))
        self.command.return_value.returncode = 0
        self.call = provider.Provider(["agent", "code"], ["agent", "review"])

    def test_commands(self):
        for invalid in ("agent", [], [""], [1], ["agent", "x\0"], ["agent", "review"]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                provider.Provider(invalid, ["agent", "review"])
        with self.assertRaises(ValueError):
            provider.Provider(["coder"], ["reviewer"], timeout=0)
        with self.assertRaises(ValueError):
            self.call("merge", {})
        self.command.assert_not_called()

    def test_protocol(self):
        request = {"issue": "£ $(echo secret)\n\"review\"", "role": "wrong"}
        for role, result in [
            ("code", dict(READY, tokens=0, cost_usd=0.25)),
            ("code", dict(status="failed", feedback="tests failed")),
            ("code", dict(status="blocked", feedback="need scope")),
            ("review", dict(status="approved", revision="0" * 40)),
            ("review", dict(status="changes", revision="b" * 64, feedback="add tests")),
            ("review", dict(status="blocked", feedback="no access")),
        ]:
            with self.subTest(result=result):
                self.command.return_value.stdout = json.dumps(result).encode()
                self.assertEqual(self.call(role, request), result)
                args, options = self.command.call_args
                self.assertEqual(args, (["agent", role],))
                self.assertFalse(options.get("shell"))
                self.assertEqual(json.loads(options["input"]), dict(request, role=role))
                self.assertEqual(options["timeout"], 1800)
                self.assertEqual(options["stdout"], subprocess.PIPE)
                self.assertEqual(options["stderr"], subprocess.DEVNULL)

    def test_reject_ambiguous_results(self):
        for result in [
            [], {}, dict(status=[]), dict(status="approved", revision="a" * 40),
            dict(READY, revision="a" * 41), dict(READY, revision="A" * 64),
            dict(READY, pr=True), dict(READY, pr=0), dict(READY, log="secret"),
            dict(READY, tokens=True), dict(READY, tokens=-1), dict(READY, cost_usd=False),
            dict(READY, cost_usd=float("nan")), dict(READY, cost_usd=-1),
            dict(status="failed", feedback=" "), dict(status="blocked", feedback=3),
        ]:
            with self.subTest(result=result), self.assertRaises(RuntimeError):
                self.command.return_value.stdout = json.dumps(result).encode()
                self.call("code", {})
        for output in [
            b"secret", b"\xff", b'{"status":"blocked","feedback":"a","feedback":"b"}',
            b'{"status":"approved"}', b'{"status":"changes","revision":"' + b"a" * 40 + b'"}',
            json.dumps(READY).encode(),
        ]:
            with self.subTest(output=output), self.assertRaises(RuntimeError):
                self.command.return_value.stdout = output
                self.call("review", {})

    def test_command_failure(self):
        self.command.return_value.returncode = 1
        self.command.return_value.stdout = json.dumps(READY).encode()
        for error in (None, OSError("secret"), subprocess.TimeoutExpired(["secret"], 1)):
            self.command.side_effect = error
            with self.subTest(error=error), self.assertRaises(RuntimeError) as caught:
                self.call("code", {})
            self.assertNotIn("secret", str(caught.exception))
