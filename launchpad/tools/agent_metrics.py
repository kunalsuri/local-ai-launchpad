"""Local queue measurements. Keep only allowlisted counters and call metadata."""
import hashlib
import json
import time


def dispatched(job, stage):
    """Include the assignment in the same transaction as the worker's claim."""
    job.setdefault("calls", []).append(dict(role=stage, started=time.time()))


def completed(job, response):
    """Record the result once, before the next GitHub read can interrupt the worker."""
    call = job["calls"][-1]
    call["seconds"] = max(0, time.time() - call["started"])
    for key in ("provider", "status", "input_tokens", "output_tokens", "tokens", "cost_usd"):
        call[key] = response.get(key)
    if call["tokens"] is None and None not in (call["input_tokens"], call["output_tokens"]):
        call["tokens"] = call["input_tokens"] + call["output_tokens"]
    if response.get("session_id"):
        call["session"] = hashlib.sha256(response["session_id"].encode()).hexdigest()


def transition(job, previous):
    """Time spent in the CI stage includes polling delay and survives a restart."""
    was_waiting = json.loads(previous)["stage"] == "ci"
    if job["stage"] == "ci" and not was_waiting:
        job["ci_since"] = time.time()
    elif was_waiting and job["stage"] != "ci" and "ci_since" in job:
        waited = max(0, time.time() - job.pop("ci_since"))
        job["ci_wait_seconds"] = job.get("ci_wait_seconds", 0) + waited


def report(job):
    """Preserve legacy reported subtotals. Require complete evidence for totals."""
    calls = job.get("calls", [])
    complete = len(calls) == job["attempts"] + job["reviews"]
    for key in ("input_tokens", "output_tokens", "tokens", "cost_usd", "seconds"):
        values = [call.get(key) for call in calls]
        name = "agent_seconds" if key == "seconds" else "total_" + key
        job[name] = sum(values) if complete and values and None not in values else None
    sessions = {call.pop("session", None) for call in calls}
    job["sessions"] = len(sessions) if complete and sessions and None not in sessions else None
    job["approval_wait_seconds"] = None  # The worker first sees the issue after approval.
    job["ci_wait_seconds"] = job.get("ci_wait_seconds", 0) if complete else None
    if "ci_since" in job and complete:
        job["ci_wait_seconds"] += max(0, time.time() - job.pop("ci_since"))
    job["assignments"] = len(calls) if complete else None
    job["handoffs"] = sum(a["role"] != b["role"] for a, b in zip(calls, calls[1:])) if complete else None
    job["review_change_requests"] = sum(c.get("status") == "changes" for c in calls) if complete else None
    job["repeated_failures"] = len(job["errors"]) - len(set(job["errors"]))
    # Count revised submissions in a successful workflow, not individual defects.
    job["corrections_to_handoff"] = None
    if complete and job["stage"] == "handoff":
        job["corrections_to_handoff"] = sum(c.get("status") == "ready" for c in calls[1:])
