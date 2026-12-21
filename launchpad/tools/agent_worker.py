"""One durable step per approved issue per poll. Only the provider can create a draft PR."""
import hashlib
import json
import sqlite3
import time

import agent_metrics

MAX_NAMES = 20      # failed tests named in the feedback; the comparison uses all of them


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def task(issue):
    now = time.time()
    return dict(number=issue["number"], approval=issue["approval"], fingerprint=digest(issue),
                started=now, stage="code", reason="owner label", attempts=0, reviews=0,
                interventions=1, failures=0, errors=[], feedback="", revision=None, pr=None,
                ci=None, review=None, tokens=None, token_reports=0, cost_usd=None, cost_reports=0)


def stop(job, reason):
    job.update(stage="blocked", reason=reason)


def retry(job, source, feedback, signature=None):
    key = digest([source, signature or feedback.strip()])
    job["feedback"] = feedback
    job["failures"] += 1
    if key in job["errors"]:
        stop(job, "repeated failure")
    elif job["attempts"] >= 3:
        stop(job, "attempt limit")
    else:
        job.update(stage="code", reason=source, feedback=feedback)
    job["errors"].append(key)


def failed_checks(steps):
    """Every failed job, then each failed test once with its jobs: the jobs run one suite, so a list by job repeats a
    test up to eight times and hides one that fails on a single system."""
    jobs, tests = {}, {}
    for name, step, *test in steps:
        jobs[f"{name} / {step}"] = True
        if any(test):
            tests.setdefault(test[0], []).append(name)
    text = json.dumps(list(jobs))
    if tests:
        text += f". Failed tests and their jobs: {json.dumps(dict(list(tests.items())[:MAX_NAMES]))}"
    if len(tests) > MAX_NAMES:
        text += f" and {len(tests) - MAX_NAMES} more"
    return text


def usage(job, response):
    for field, count in (("tokens", "token_reports"), ("cost_usd", "cost_reports")):
        if field in response:
            job[field] = (job[field] or 0) + response[field]
            job[count] += 1


class Worker:
    """Compare and swap the complete record. Never hold a transaction during an external call."""

    def __init__(self, path, repo, github, provider):
        self.repo = repo.lower()
        self.github = github
        self.provider = provider
        self.db = sqlite3.connect(path)
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS jobs (repo TEXT, issue INTEGER, "
                            "approval TEXT, data TEXT, PRIMARY KEY(repo, issue, approval))")

    def close(self):
        self.db.close()

    def records(self):
        return self.db.execute("SELECT data FROM jobs WHERE repo=? ORDER BY rowid", (self.repo,)).fetchall()

    def status(self, details=False):
        results = []
        for raw, in self.records():
            job = json.loads(raw)
            agent_metrics.report(job)
            job.pop("receipt", None)
            if not details:
                del job["feedback"]
                job.pop("hidden_checks", None)
            for key in ("errors", "fingerprint"):
                del job[key]
            job["elapsed_seconds"] = max(0, job.get("ended", time.time()) - job["started"])
            results.append(job)
        return results

    def save(self, job, previous):
        agent_metrics.transition(job, previous)
        if job["stage"] in ("blocked", "handoff"):
            job["ended"] = time.time()
        data = json.dumps(job)
        with self.db:
            result = self.db.execute("UPDATE jobs SET data=? WHERE repo=? AND issue=? "
                                     "AND approval=? AND data=?",
                                     (data, self.repo, job["number"], job["approval"], previous))
        return data if result.rowcount else None

    def poll(self):
        numbers = set(self.github.numbers())
        for raw, in self.records():
            job = json.loads(raw)
            if job["stage"] in ("ci", "code", "review", "received"):
                numbers.add(job["number"])
        for number in sorted(numbers):
            issue = self.github.approved(number)
            if issue:
                with self.db:
                    # Serialize approval changes with claims, including across worker processes.
                    self.db.execute("BEGIN IMMEDIATE")
                    prior = self.db.execute("SELECT data FROM jobs WHERE repo=? AND issue=?",
                                            (self.repo, number)).fetchall()
                    # Do not start a second approval over live, uncertain or published work.
                    conflict = any(j["approval"] != issue["approval"] and
                                   (j["stage"] != "blocked" or j.get("uncertain") or j["pr"]
                                    or j["reason"] in ("uncertain dispatch result", "approval changed during dispatch"))
                                   for j in (json.loads(row[0]) for row in prior))
                    if not conflict:
                        self.db.execute("INSERT OR IGNORE INTO jobs VALUES (?,?,?,?)",
                                        (self.repo, number, issue["approval"], json.dumps(task(issue))))
            rows = self.db.execute("SELECT data FROM jobs WHERE repo=? AND issue=?",
                                   (self.repo, number)).fetchall()
            for raw, in rows:
                job = json.loads(raw)
                if job["stage"] == "received":
                    job["recovered_receipts"] = job.get("recovered_receipts", 0) + 1
                    self.finish(job, raw, self.github.approved(number))
                    continue
                if job["stage"] not in ("ci", "code", "review"):
                    continue
                if digest(issue) != job["fingerprint"]:
                    stop(job, "approval changed")
                    self.save(job, raw)
                else:
                    self.advance(job, raw, issue)

    def advance(self, job, raw, issue):
        stage = job["stage"]
        if stage == "ci":
            job["ci"] = self.github.ci(job["pr"], job["revision"])
            if job["ci"] == "passed":
                job.update(stage="review", reason="CI passed")
            elif job["ci"] == "failed":
                steps = getattr(self.github, "failure_steps", None)
                if isinstance(steps, list) and steps:
                    retry(job, "ci", f"Reproduce failed checks at {job['revision']}: {failed_checks(steps)}", steps)
                else:
                    retry(job, "ci", "Inspect failed CI steps on this PR and fix the cause.")
            elif job["ci"] != "pending":
                stop(job, "PR changed")
            self.save(job, raw)
            return

        if job["pr"]:
            job["ci"] = self.github.ci(job["pr"], job["revision"])
            if stage == "review" and job["ci"] != "passed":
                stop(job, "PR or CI changed before review")
            elif stage == "code" and job["ci"] == "stale":
                stop(job, "PR changed before correction")
            elif job["reason"] == "ci" and job["ci"] != "failed":
                job.update(stage="review" if job["ci"] == "passed" else "ci", reason="CI rerun", feedback="")
            if job["stage"] != stage:
                self.save(job, raw)
                return
        self.dispatch(job, raw, issue)

    def dispatch(self, job, raw, issue):
        stage = job["stage"]
        mode = self.provider.mode(stage) if hasattr(type(self.provider), "mode") else "command"
        simulated = mode == "simulation"
        if simulated != job.setdefault("simulation", simulated if not job["attempts"] else False):
            stop(job, "cannot mix simulated and real commands")
            self.save(job, raw)
            return
        operation = digest([self.repo, job["fingerprint"], stage, job["attempts"], job["reviews"]])
        request = dict(repo=self.repo, issue=issue, revision=job["revision"], pr=job["pr"], operation_id=operation)
        if stage == "code":
            job["attempts"] += 1
            request.update(attempt=job["attempts"], feedback=job["feedback"])
        else:
            job["reviews"] += 1
        agent_metrics.dispatched(job, stage)
        job["calls"][-1]["mode"] = mode
        job.update(stage="dispatching", reason=stage, operation_id=operation)
        claimed = self.save(job, raw)
        if not claimed:
            return
        # A crash here leaves an uncertain claim. Never infer failure from its age.
        try:
            response = self.provider(stage, request)
        except (RuntimeError, ValueError, OSError) as exc:
            job["uncertain"] = not getattr(exc, "not_started", False)
            stop(job, getattr(exc, "diagnostic", "uncertain dispatch result"))
            self.save(job, claimed)
            return
        usage(job, response)
        agent_metrics.completed(job, response)
        job.update(stage="received", receipt=response)
        received = self.save(job, claimed)
        if received:
            self.finish(job, received, self.github.approved(job["number"]))

    def finish(self, job, received, issue):
        response = job.pop("receipt")
        role = job["reason"]
        session = job["calls"][-1].get("session")
        if digest(issue) != job["fingerprint"]:
            if role == "code" and response["status"] == "ready" and not job["pr"]:
                job.update(pr=response["pr"], revision=response["revision"])
            stop(job, "approval changed during dispatch")
        elif role == "review" and not job.get("simulation") and (
                not session or len(job["calls"]) != job["attempts"] + job["reviews"]
                or any(not c.get("session") for c in job["calls"])):
            stop(job, "missing independent session evidence")
        elif role == "review" and session and any(c.get("session") == session for c in job["calls"][:-1]):
            stop(job, "review requires a fresh session")
        else:
            self.consume(job, role, response)
        self.save(job, received)

    def consume(self, job, role, response):
        status = response["status"]
        if "hidden_check" in response:          # for the owner (--details); never part of a request to the coder
            job.setdefault("hidden_checks", []).append(response["hidden_check"])
        if status == "blocked":
            job["feedback"] = response["feedback"]
            stop(job, "agent requests owner intervention")
        elif role == "code":
            if status == "failed":
                retry(job, role, response["feedback"])
            elif status != "ready" or job["pr"] not in (None, response["pr"]):
                stop(job, "unexpected PR")
            elif response["revision"] == job["revision"]:
                stop(job, "unchanged revision")
            else:
                job.update(stage="ci", reason="waiting for CI", pr=response["pr"],
                           revision=response["revision"], feedback="", ci="pending", review=None)
        elif response["revision"] != job["revision"]:
            stop(job, "review of wrong revision")
        elif status == "changes":
            job["review"] = status
            retry(job, role, response["feedback"])
        elif status == "approved":
            job["review"] = status
            job["ci"] = self.github.ci(job["pr"], job["revision"])
            if job["ci"] == "passed":
                job.update(stage="handoff", reason="ready for owner review")
            else:
                stop(job, "PR or CI changed during review")
        else:
            stop(job, "unrecognized review")
