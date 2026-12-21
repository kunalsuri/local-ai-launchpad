"""Provider commands are doubles. No credentials, models or network are needed."""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from test_wiki import load

provider = load("agent_provider")
READY = dict(status="ready", revision="a" * 64, pr=1)


class TestAgentProvider(unittest.TestCase):
    def test_execution_modes(self):
        trial = provider.Provider({"simulation": ["fake"]}, ["review"])
        self.assertEqual(trial.mode("code"), "simulation")
        self.assertEqual(trial.mode("review"), "command")
        for error, reason in [(FileNotFoundError("secret"), "unavailable"),
                              (subprocess.TimeoutExpired(["secret"], 1), "timed out")]:
            self.command.side_effect = error
            with self.assertRaises(RuntimeError) as caught:
                trial("code", {})
            self.assertIn(reason, caught.exception.diagnostic)
            self.assertNotIn("secret", caught.exception.diagnostic)
        self.command.side_effect = None
        self.command.return_value.stdout = b"secret"
        with self.assertRaisesRegex(RuntimeError, "Invalid agent response"):
            trial("code", {})

    def test_review_home(self):
        root = Path(__file__).resolve().parent
        reviewer = dict(codex=str(root / "codex"), workspace=str(root / "review"))
        with patch.object(Path, "home", return_value=root / "operator"):
            call = provider.Provider(dict(reviewer, workspace=str(root / "review-home")), reviewer)
            with self.assertRaisesRegex(RuntimeError, "home"):
                call("review", dict(revision="a" * 64))
            self.command.assert_not_called()

    def test_codex(self):
        root = Path(__file__).resolve().parent
        coder = dict(codex=str(root / "codex"), workspace=str(root / "coder"))
        reviewer = dict(coder, workspace=str(root / "reviewer"))
        with self.assertRaises(ValueError):
            provider.Provider(coder, dict(coder, workspace=str(root / "coder" / "nested")))
        call = provider.Provider(coder, reviewer)
        self.assertEqual(call.mode("review"), "codex")
        revision = READY["revision"]
        approval = dict(status="approved", revision=revision, hidden_check="passed")
        events = [dict(type="thread.started", thread_id="uuid-1"),
                  dict(type="item.completed", item=dict(type="agent_message", text=json.dumps(approval))),
                  dict(type="turn.completed", usage=dict(input_tokens=10, output_tokens=7))]
        def result(data):
            return subprocess.CompletedProcess([], 0, data)
        clean = [result(revision.encode()), result(b"")]
        cli = result(b"\n".join(json.dumps(e).encode() for e in events))
        request = dict(revision=revision, issue={"title": "Task"}, pr=3, repo="a/b")
        self.command.side_effect = [*clean, cli, *clean]
        response = call("review", request)
        self.assertEqual(response, dict(approval, session_id="uuid-1", provider="codex",
                                        tokens=17, input_tokens=10, output_tokens=7))
        command = self.command.call_args_list[2]
        for call_args in self.command.call_args_list:
            self.assertIn("env", call_args.kwargs)
            self.assertNotIn("GH_TOKEN", call_args.kwargs["env"])
            self.assertNotIn("GIT_DIR", call_args.kwargs["env"])
        self.assertIn("read-only", command.args[0])
        self.assertIn("--ephemeral", command.args[0])
        self.assertEqual(Path(command.kwargs["cwd"]), root / "reviewer")
        self.assertIn(revision.encode(), command.kwargs["input"])
        for outputs in [[result(b"wrong")], [clean[0], result(b" M file")],
                        [*clean, cli, result(b"changed")], [*clean, result(b"{}"), *clean]]:
            self.command.side_effect = outputs
            with self.assertRaises(RuntimeError):
                call("review", request)
        events[1]["item"]["text"] = json.dumps(dict(status="blocked", feedback="publish required"))
        events[2].pop("usage")
        self.command.side_effect = [result(b"\n".join(json.dumps(e).encode() for e in events))]
        self.assertEqual(call("code", request), dict(status="blocked", feedback="publish required",
                                                    provider="codex", session_id="uuid-1"))
        self.assertIn("workspace-write", self.command.call_args.args[0])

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
            ("review", dict(status="approved", revision="0" * 40, hidden_check="passed")),
            ("review", dict(status="changes", revision="b" * 64, feedback="add tests", hidden_check="failed")),
            ("review", dict(status="blocked", feedback="no access")),
        ]:
            with self.subTest(result=result):
                self.command.return_value.stdout = json.dumps(result).encode()
                self.assertEqual(self.call(role, request), result)
                args, options = self.command.call_args
                self.assertEqual(args, (["agent", role],))
                if role == "review":
                    self.assertNotIn("GH_TOKEN", options["env"])
                    self.assertNotIn("HOME", options["env"])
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
            dict(READY, input_tokens=True), dict(READY, output_tokens=-1),
            dict(READY, session_id=""), dict(READY, provider="secret\n"),
            dict(READY, input_tokens=1, output_tokens=2, tokens=4),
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

    def test_review_needs_a_hidden_check(self):
        for reply in (dict(status="approved", revision="a" * 40),
                      dict(status="changes", revision="a" * 40, feedback="wrong total")):
            for check in ({}, dict(hidden_check=" "), dict(hidden_check=3)):
                with self.subTest(reply=reply, check=check), self.assertRaises(RuntimeError):
                    self.command.return_value.stdout = json.dumps(dict(reply, **check)).encode()
                    self.call("review", {})
        leak = dict(status="changes", revision="a" * 40, hidden_check="add(2, 3) gives 6",
                    feedback="My check says: Add(2, 3) gives 6")
        with self.assertRaises(RuntimeError, msg="feedback goes to the coder"):
            self.command.return_value.stdout = json.dumps(leak).encode()
            self.call("review", {})
        self.assertIn(b"hidden_check", provider._prompt("review", b"{}"))
        self.assertNotIn(b"hidden_check", provider._prompt("code", b"{}"))

    def test_command_failure(self):
        self.command.return_value.returncode = 1
        self.command.return_value.stdout = json.dumps(READY).encode()
        for error in (None, OSError("secret"), subprocess.TimeoutExpired(["secret"], 1)):
            self.command.side_effect = error
            with self.subTest(error=error), self.assertRaises(RuntimeError) as caught:
                self.call("code", {})
            self.assertNotIn("secret", str(caught.exception))
