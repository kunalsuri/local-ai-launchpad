"""Read approved issues and pull request test results through an authenticated gh CLI."""
import json
import re
import subprocess
from datetime import datetime

LABEL = "ai-approved"
# unittest's own line for a failed test or class, after the time that GitHub adds: "FAIL: test_x (mod.Class.test_x)".
# A log is untrusted text, so only a name shaped like a test ID leaves it: a test_ module, or unittest's own class for
# a module that cannot be imported.
FAILED_TEST = re.compile(r"(?m)^(?:\S+Z )?(?:FAIL|ERROR): \w+ \(((?:test_\w+|unittest\.loader)(?:\.\w+)+)\)")
MAX_ID = 200
ISSUE = """
query($owner:String!, $name:String!, $number:Int!, $before:String) {
  repository(owner:$owner, name:$name) {
    nameWithOwner owner { id }
    issue: issueOrPullRequest(number:$number) { __typename ... on Issue {
      number state title body lastEditedAt labels(first:100) { nodes { name } }
      timelineItems(last:100, before:$before,
                    itemTypes:[LABELED_EVENT,UNLABELED_EVENT,RENAMED_TITLE_EVENT]) {
        pageInfo { hasPreviousPage startCursor }
        nodes {
          __typename
          ... on LabeledEvent { id createdAt actor { ... on User { id } } label { name } }
          ... on UnlabeledEvent { label { name } }
        }
      }
    } }
  }
}
"""


def _read(*args, pages=False):
    # One JSON line per page works with older gh releases without --slurp.
    command = ["gh", "api", "--hostname", "github.com", *args]
    if pages:
        command.extend(["--paginate", "--jq", "tojson"])
    try:
        output = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
        if pages and output.strip():
            return [json.loads(line) for line in output.split("\n") if line.strip()]
        result = json.loads(output)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise RuntimeError("Cannot read GitHub API response") from error
    if result.get("errors"):
        raise RuntimeError("GitHub returned GraphQL errors")
    return result


def _failed_tests(repo, job_id):
    """The IDs of the failed tests in one job's log. Empty when the log is gone or names no test."""
    try:
        log = subprocess.run(["gh", "api", "--hostname", "github.com", f"repos/{repo}/actions/jobs/{job_id}/logs"],
                             capture_output=True, encoding="utf-8", errors="replace", timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {test for test in FAILED_TEST.findall(log) if len(test) <= MAX_ID}


def _number(value):
    if type(value) is not int or value < 1:
        raise ValueError("Expected a positive issue or pull request number")
    return value


class GitHub:
    def __init__(self, repo):
        if not re.fullmatch(r"[a-zA-Z0-9-]+/(?!\.\.?$)[a-zA-Z0-9_.-]+", repo):
            raise ValueError("Expected owner/repository")
        self.repo = repo.lower()
        self.failure_steps = []

    def numbers(self):
        pages = _read(f"repos/{self.repo}/issues?state=open&labels={LABEL}&per_page=100", pages=True)
        return [_number(item["number"]) for page in pages for item in page if "pull_request" not in item]

    def approved(self, number):
        """Walk backwards to the most recent approval change. Comments do not edit the task."""
        owner, name = self.repo.split("/")
        args = ["graphql", "-f", f"query={ISSUE}", "-f", f"owner={owner}", "-f", f"name={name}",
                "-F", f"number={_number(number)}"]
        cursor = []
        while True:
            repo = _read(*args, *cursor)["data"]["repository"]
            if not cursor:
                newest = repo
            issue = repo["issue"]
            if repo["nameWithOwner"].lower() != self.repo or not issue or issue.get("number") != number:
                return None
            if issue["state"] != "OPEN" or not any(label["name"] == LABEL for label in issue["labels"]["nodes"]):
                return None
            timeline = issue["timelineItems"]
            for event in reversed(timeline["nodes"]):
                if event["__typename"] == "RenamedTitleEvent":
                    return None
                if event["label"]["name"] != LABEL:
                    continue
                actor = event.get("actor") or {}
                if event["__typename"] != "LabeledEvent" or not actor.get("id") or actor["id"] != repo["owner"]["id"]:
                    return None
                edited = issue["lastEditedAt"]
                if edited and datetime.fromisoformat(edited) >= datetime.fromisoformat(event["createdAt"]):
                    return None
                if not event["id"]:
                    return None
                # Do not combine a new title with an old approval across page boundaries.
                if cursor and _read(*args)["data"]["repository"] != newest:
                    return None
                original = newest["issue"]
                return dict(number=number, title=original["title"], body=original["body"], approval=event["id"])
            info = timeline["pageInfo"]
            if not info["hasPreviousPage"]:
                return None
            cursor = ["-f", f"before={info['startCursor']}"]

    def ci(self, pr, revision):
        """Only the latest tests run for this PR and exact head can pass."""
        self.failure_steps = []
        if not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", revision):
            raise ValueError("Expected a full commit ID")
        pull = _read(f"repos/{self.repo}/pulls/{_number(pr)}")
        base, head = pull["base"], pull["head"]
        if (pull["number"] != pr or pull["state"] != "open" or pull.get("draft") is not True
                or base["ref"] != "main" or head["sha"] != revision
                or any(not ref["repo"] or ref["repo"]["full_name"].lower() != self.repo for ref in (base, head))):
            return "stale"
        pages = _read(f"repos/{self.repo}/actions/workflows/ci.yml/runs"
                      f"?event=pull_request&head_sha={revision}&per_page=100", pages=True)
        matches = (run for page in pages for run in page["workflow_runs"]
                   if run["head_sha"] == revision and run["event"] == "pull_request"
                   and any(item["number"] == pr for item in run["pull_requests"]))
        latest = max(matches, key=lambda run: run["run_number"], default=None)
        if not latest or latest["status"] != "completed":
            return "pending"
        if latest["conclusion"] == "failure":
            try:
                self.failure_steps = self._failed_steps(latest)
            except (RuntimeError, ValueError, KeyError, TypeError):
                # Job details are optional. A failed workflow still cannot pass.
                pass
            return "failed"
        return "passed" if latest["conclusion"] == "success" else "stale"

    def _failed_steps(self, run):
        """Use stable names across commits: [job, step, test]. The step is empty for a job-level failure, the test
        when the log names none. ci.yml runs a whole suite in one step, so only the test tells two failures apart."""
        run_id, attempt = _number(run["id"]), _number(run["run_attempt"])
        pages = _read(f"repos/{self.repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", pages=True)
        failures = set()
        for page in pages:
            for job in page["jobs"]:
                if job["conclusion"] != "failure":
                    continue
                steps = [step["name"] for step in job.get("steps", []) if step["conclusion"] == "failure"]
                for step in steps or [""]:
                    if not isinstance(job["name"], str) or not isinstance(step, str):
                        raise ValueError("Invalid job or step name")
                tests = _failed_tests(self.repo, _number(job["id"]))
                failures.update((job["name"], step, test) for step in steps or [""] for test in tests or [""])
        return [list(names) for names in sorted(failures)]
