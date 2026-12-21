"""Run trusted commands that supply their own workspace isolation and credentials.

stdin is one JSON request with role set to code or review. stdout is one UTF-8 JSON
object with status and the fields below, plus optional tokens (nonnegative integer)
and cost_usd (finite nonnegative number). Keep secrets out of feedback.

  code:   ready (revision, pr), failed (feedback), blocked (feedback)
  review: approved (revision), changes (revision, feedback), blocked (feedback)

revision is a full lowercase Git ID. pr is a positive draft PR number. feedback
is nonblank text. Command and protocol failures raise RuntimeError so the worker
can stop when the outcome is unknown.
"""
import json
import math
import re
import subprocess


_FIELDS = {
    "code": {"ready": {"revision", "pr"}, "failed": {"feedback"}, "blocked": {"feedback"}},
    "review": {"approved": {"revision"}, "changes": {"revision", "feedback"}, "blocked": {"feedback"}},
}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _valid(role, reply):
    if not isinstance(reply, dict) or not isinstance(reply.get("status"), str):
        return False
    fields = _FIELDS[role].get(reply["status"])
    if fields is None or reply.keys() - {"status", "tokens", "cost_usd"} != fields:
        return False
    if "revision" in fields:
        revision = reply["revision"]
        if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", revision):
            return False
    if "feedback" in fields:
        if not isinstance(reply["feedback"], str) or not reply["feedback"].strip():
            return False
        reply["feedback"].encode("utf-8")  # Reject unpaired surrogates.
    pr = reply.get("pr", 1)
    tokens = reply.get("tokens", 0)
    cost = reply.get("cost_usd", 0)
    return (type(pr) is int and pr > 0 and type(tokens) is int and tokens >= 0
            and type(cost) in (float, int) and math.isfinite(cost) and cost >= 0)


class Provider:
    def __init__(self, coder: list[str], reviewer: list[str], timeout: int = 1800):
        for command in (coder, reviewer):
            if not isinstance(command, list) or not command or any(
                not isinstance(arg, str) or not arg.strip() or "\0" in arg for arg in command
            ):
                raise ValueError("Expected a nonempty argument list for each agent")
        if coder == reviewer:
            raise ValueError("Use separate coding and review commands")
        if type(timeout) is not int or timeout <= 0:
            raise ValueError("Expected a positive timeout in seconds")
        self.commands = {"code": coder.copy(), "review": reviewer.copy()}
        self.timeout = timeout

    def __call__(self, role: str, request: dict) -> dict:
        if role not in ("code", "review") or not isinstance(request, dict):
            raise ValueError("Invalid agent request")
        payload = json.dumps(dict(request, role=role), allow_nan=False).encode()
        try:
            result = subprocess.run(self.commands[role], input=payload, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Agent command timed out") from None
        except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
            raise RuntimeError("Could not run agent command") from None
        if result.returncode:
            raise RuntimeError(f"Agent command exited with status {result.returncode}")
        try:
            reply = json.loads(result.stdout.decode("utf-8"), object_pairs_hook=_unique)
            if _valid(role, reply):
                return reply
        except (ValueError, RecursionError, OverflowError):
            pass
        raise RuntimeError("Invalid agent response")
