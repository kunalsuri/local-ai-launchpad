# Test time and diagnostics

Entry point: [AGENTS.md](../../AGENTS.md). This page is the full text; AGENTS.md has the short form.

## Spend test time once (the owner's rule)

A full run had about 1,600 tests when these times were measured (about 2,400 on 2026-12-21). On one process it took 12 to 13 minutes on the owner's machine and about 6 on a 4-core
Linux container; `--jobs auto` ran it in about 100 seconds on that container (measured three times in a row, all
passing). On 2026-12-24 about 2,600 tests took 203 seconds there with four processes and 102 with eight, so `auto` now
starts two per CPU, at most eight. The `--as` personas and `--cov` are each another full run. One session that ran them all, several times,
spent about two hours on tests. So:

- **While you work:** only targeted runs (`-k`), for the code you changed and the tests that cover it. Not `--fast`
  and not the full suite after every edit.
- **Once, when the work is finished:** commit, then one full run on the host OS, `--quiet --jobs auto`, in the
  background; read it when it ends and never start a second copy while one runs.
- **The push costs no second run.** A passing run on a checkout with nothing uncommitted or untracked records the tree
  it tested in `.git/launchpad-tested.json`; the push hook (`.claude/hooks/`) sees that record and lets exactly that
  commit through. With no record it runs `--fast --jobs auto` itself. A failure, a timeout or a crash of the hook blocks
  the push (`onFailure: "block"` in `.claude/settings.json`).
- **Not locally:** the `--as` personas and `--cov`, unless the owner asks. CI runs every OS, the personas and coverage
  in parallel. CI starts only on a pull request or a push to `main` (`ci.yml`), so a pushed branch alone is not tested;
  a new push to a pull request cancels the run before it.
- **Is a changed line really tested?** `python launchpad/tools/mutate.py` breaks each line of `launchpad/utils/` that the branch
  changed and lists what no test noticed ([how to read it](../../launchpad/tests/README.md#would-a-test-notice)). Use it for
  the modules that guard something. It is optional and never a gate.
- **Know the known failures** before you run: a failure the branch did not cause is checked against `main` once (with
  `-k`, not a full run) and reported as a finding.

## Hardware and command-line diagnostics

```bash
python launchpad/utils/hardware.py --print
python launchpad/utils/model_setup.py --list
python launchpad/utils/model_setup.py --ui --no-browser --port 8765
python launchpad/utils/detect_tools.py --json
python launchpad/utils/hf_radar.py --changes
```
