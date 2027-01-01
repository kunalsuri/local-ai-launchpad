"""Claude Code PreToolUse hook: no `git push` unless the fast test suite passed on the code being pushed.

AGENTS.md says "run the tests before you push"; this makes it a gate (rule 17). It catches a forgotten test run, not
an agent that hides the push (`bash -c "git push"`): only the GitHub ruleset for main stops that (.agents/reference/ci.md).
It reads the tool call from stdin and does nothing unless the Bash command runs `git push` (a command that only
quotes the words, such as a commit message, is not a push). Then:

  * if launchpad/tests/run.py recorded a passing full or --fast run of exactly the commit checked out, with nothing
    uncommitted or untracked (run.tested()), the push goes ahead without a second run;
  * otherwise it runs `launchpad/tests/run.py --fast --quiet --jobs auto` on the project's own Python (.venv).

Exit 2 blocks the push and shows the reason. .claude/settings.json sets onFailure "block", so a hook that times out
or crashes blocks too (a PreToolUse hook that fails lets the call through otherwise). Standard library only. The full
suite and the platform checks are still the pre-push skill's job, and CI's.
"""
import importlib.util
import json
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "launchpad" / "tests" / "run.py"
OPERATORS = {"&&", "||", ";", "|", "&", ";;", "(", ")", "\n"}
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}


def project_python() -> Path:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        if (ROOT / rel).is_file():
            return ROOT / rel
    return Path()


def is_push(command: str) -> bool:
    """True when one of the commands in a shell line is `git [options] push`. Quoted text stays one word, so
    `git commit -m "... git push ..."` is not a push. A line the shell parser cannot read counts as a push: the gate
    fails closed."""
    try:
        lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return "push" in command and "git" in command
    commands, current = [], []
    for word in words:
        if word in OPERATORS:
            commands.append(current)
            current = []
        else:
            current.append(word)
    commands.append(current)
    for argv in commands:
        while argv and "=" in argv[0] and not argv[0].startswith("-"):   # VAR=value git push
            argv = argv[1:]
        if not argv or Path(argv[0]).name not in ("git", "git.exe"):
            continue
        i = 1
        while i < len(argv) and argv[i].startswith("-"):
            i += 2 if argv[i] in GIT_OPTIONS_WITH_VALUE else 1
        if i < len(argv) and argv[i] == "push":
            return True
    return False


def load_runner():
    """launchpad/tests/run.py as a module, for its tested() record; None when it cannot be loaded."""
    try:
        spec = importlib.util.spec_from_file_location("lp_tests_run", RUNNER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:   # noqa: BLE001 - no record means the tests run, which is the safe side
        return None


def main() -> int:
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0
    command = str((call.get("tool_input") or {}).get("command", ""))
    if not is_push(command):
        return 0
    py = project_python()
    if not py.name:
        print("Push blocked: the project's own Python (.venv) is not set up. Start launchpad.bat or "
              "./launchpad.sh once, then try again.", file=sys.stderr)
        return 2
    runner = load_runner()
    record = runner.tested(ROOT) if runner else None
    if record:
        print(f"Push allowed: a {record['mode']} run of exactly this commit already passed "
              f"(tree {str(record['tree'])[:12]}, Python {record.get('python', '?')}).", file=sys.stderr)
        return 0
    done = subprocess.run([str(py), str(RUNNER), "--fast", "--quiet", "--jobs", "auto"], cwd=str(ROOT),
                          capture_output=True, text=True)
    if done.returncode != 0:
        tail = "\n".join((done.stdout + done.stderr).splitlines()[-40:])
        print("Push blocked: `python launchpad/tests/run.py --fast --quiet --jobs auto` failed. Fix the code (do not "
              "weaken a test, rule 17), then push again.\n" + tail, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
