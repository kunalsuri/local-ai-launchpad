"""Claude Code PreToolUse hook: no `git push` unless the fast test suite passes.

AGENTS.md says "run the tests before you push"; this makes it a gate the agent cannot talk its way past (rule 17).
It reads the tool call from stdin, does nothing unless the Bash command contains `git push`, and then runs
`launchpad/tests/run.py --fast --quiet` on the project's own Python (.venv, D-08). Exit 2 blocks the push and shows the reason.
Standard library only. The full suite and the platform checks are still the pre-push skill's job.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def project_python() -> Path:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        if (ROOT / rel).is_file():
            return ROOT / rel
    return Path()


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0
    command = str((call.get("tool_input") or {}).get("command", ""))
    if not re.search(r"\bgit\s+(?:-\S+\s+)*push\b", command):
        return 0
    py = project_python()
    if not py.name:
        print("Push blocked: the project's own Python (.venv) is not set up. Start launchpad.bat or "
              "./launchpad.sh once, then try again.", file=sys.stderr)
        return 2
    done = subprocess.run([str(py), str(ROOT / "launchpad" / "tests" / "run.py"), "--fast", "--quiet"], cwd=str(ROOT),
                          capture_output=True, text=True)
    if done.returncode != 0:
        tail = "\n".join((done.stdout + done.stderr).splitlines()[-40:])
        print("Push blocked: `python launchpad/tests/run.py --fast --quiet` failed. Fix the code (do not weaken a test, rule 17), "
              "then push again.\n" + tail, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
