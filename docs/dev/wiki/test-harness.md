---
sources: [launchpad/tests/run.py, launchpad/tests/fakes.py, launchpad/tests/faults.py, launchpad/tests/props.py, launchpad/tools/mutate.py, .claude/hooks/pre_push_gate.py, .github/workflows/ci.yml, .github/workflows/llama-latest.yml, launchpad/tools/real_llama.py]
tests: [launchpad/tests/test_harness.py, launchpad/tests/test_properties.py, launchpad/tests/test_network_faults.py, launchpad/tests/test_mutate.py, launchpad/tests/test_real_llama_server.py]
decisions: []
checked_at: 444b522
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
- `WatchedResult` in `run.py` fails a test for what it did not see: an exception in a background thread or in a server's
  handler, a way out to the internet, a changed environment. A test that hangs ends the run and shows every thread.
- `--shuffle SEED` runs another order, the same for the same seed. The persona jobs use it.
- `test_properties.py` and `test_network_faults.py` try made-up inputs from a fixed seed on every edge where the program
  reads something it did not write. `launchpad/tools/mutate.py` lists changed lines that no test notices; it is a report.
- `--as mac` (and `mac-intel`, `linux`, `linux-arm`) pretends to be another machine. `fakes.py` pins the platform, PATH
  and programs (rule 2).
- CI runs every OS, the personas and coverage (`.github/workflows/ci.yml`). The OS and persona jobs use `--jobs auto`;
  coverage runs the tests in one process, because `run.py` refuses `--cov` with `--jobs`, and also counts the Python
  programs that tests start. The `audit` job also runs ruff, F rules
  only (command: the tests README, "Linter"), and names optional apps with a newer version (`launchpad/tools/app_updates.py`,
  a report only). `.github/rulesets/main.json` makes them
  required for `main` once the owner imports it ([CI rules](../../../.agents/reference/ci.md)).
- The ubuntu test job also starts a real llama-server: `launchpad/tools/real_llama.py` fetches the build pinned in
  `launchpad/tests/fixtures/llama_pin.json`, and `test_real_llama_server.py` sends one chat through the Guard.
  `.github/workflows/llama-latest.yml` does this every week with the latest stable release. Everywhere else it is skipped.

## What must stay true
- While you work: only `-k` runs. At the end: commit, then one full run with `--quiet --jobs auto` (the owner's rule).
- Every run is the same: made-up inputs and orders come from a fixed seed, never from the time or the machine.
- The coverage floor in CI is just under what the suite reaches. Raise it when coverage grows; never lower it.
- The runner refuses a Python older than 3.14.
- A normal start installs no packages, so `--cov` needs the developer packages first (command: the tests README, "Coverage").
- Page state machines get scenario tests in the Node harnesses (`launchpad/tests/pages/`), not string checks (rule 4). The checks in a
  real browser are in `launchpad/tests/browser/`.

## Traps
- A run on uncommitted work records nothing, so the hook runs `--fast` itself.
- Timing-sensitive tests can fail on slow CI runners: see the backlog row that names `launchpad/tests/browser/browser_check.js`.
  Compare two timings from the same run, never a time with a fixed limit. Compare the same kind of work: the ratio
  between different kinds (a plain search and a walk through bounded spans) depends on the CPU.
  Time both sides in small slices, in turns: a CI machine changes its speed while a test runs, and one long timing of each
  side meets that change on one side only (`test_guard.TestRules.span_work`). A check that must find a bad pattern needs a
  text so long that the extra cost is much larger than the normal one on each processor (`test_guard.TestRules.growth`).
- Get a port for a test server from `fakes.free_port()`. Port 0, asked for and let go, can go to a parallel test process.
- `WatchedResult` watches the test process and the stand-in servers (`launchpad/tests/faults.py`), not the other programs
  that a test starts. A test that gives a stand-in a new, empty environment drops `LP_TEST_FAULTS`, and its faults are not seen.
- A stand-in can get SIGTERM while it ends after Ctrl-C. `faults.watch_program()` ignores it from then on, because coverage
  saves on both, and a second save inside the first breaks the data file.
- A failing made-up input is a bug report: fix the code and add an example test. Do not take the input out of `props.py`.
- The push hook reads only the text of the command. `bash -c "git push"` passes it.
