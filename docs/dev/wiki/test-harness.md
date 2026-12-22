---
sources: [launchpad/tests/run.py, launchpad/tests/fakes.py, .claude/hooks/pre_push_gate.py, .github/workflows/ci.yml]
tests: [launchpad/tests/test_harness.py]
decisions: []
checked_at: ee04eda
---
# The test harness

How the tests run, locally and in CI. Full text: [the tests README](../../../launchpad/tests/README.md) and the
docstring of `launchpad/tests/run.py`. Rules: [testing reference](../../../.agents/reference/testing.md).

## What it does
- `launchpad/tests/run.py` is the one way to run tests. `-k` matches the full test id (`module.Class.method`).
- Exit codes: 0 passed, 1 a test failed, 2 nothing ran. Zero tests is never a pass.
- `--fast` skips the slow browser and launcher classes (`SLOW_CLASSES`). `--jobs auto` runs classes in parallel.
- A passing full or `--fast` run on a clean checkout writes `.git/launchpad-tested.json`. The push hook
  (`.claude/hooks/pre_push_gate.py`) then pushes that exact tree without a second run.
- `--as mac` (and `mac-intel`, `linux`, `linux-arm`) pretends to be another machine. `fakes.py` pins the platform, PATH
  and programs (rule 2).
- CI runs every OS, the personas and coverage (`.github/workflows/ci.yml`). The OS and persona jobs use `--jobs auto`;
  coverage runs in one process, because `run.py` refuses `--cov` with `--jobs`. The `audit` job also runs ruff, F rules
  only (command: the tests README, "Linter"). `.github/rulesets/main.json` makes them
  required for `main` once the owner imports it ([CI rules](../../../.agents/reference/ci.md)).

## What must stay true
- While you work: only `-k` runs. At the end: commit, then one full run with `--quiet --jobs auto` (the owner's rule).
- The runner refuses a Python older than 3.14.
- A normal start installs no packages, so `--cov` needs the developer packages first (command: the tests README, "Coverage").
- Page state machines get scenario tests in the Node harnesses, not string checks (rule 4).

## Traps
- A run on uncommitted work records nothing, so the hook runs `--fast` itself.
- Timing-sensitive tests can fail on slow CI runners: see the backlog row that names `launchpad/tests/browser_check.js`.
  Compare two timings from the same run, never a time with a fixed limit.
- The push hook reads only the text of the command. `bash -c "git push"` passes it.
