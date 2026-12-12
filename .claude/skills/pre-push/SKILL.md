---
name: pre-push
description: The one "before you say done" checklist for this repo - the full suite, all four machine personas and coverage, then git status, push, read CI, update the dev/ ledger, and report which platforms and checks were not run. Use before git push, opening a PR, or saying a change is finished.
---

# Pre-push check

Entry point for agents: [AGENTS.md](../../../AGENTS.md) (section 0 is the map). This file is the only "done" checklist;
a passing local run is not enough (rule 11). Run these from the repo root and read the output:

```
python launchpad/tests/run.py
python launchpad/tests/run.py --as mac
python launchpad/tests/run.py --as mac-intel
python launchpad/tests/run.py --as linux
python launchpad/tests/run.py --as linux-arm
python launchpad/tests/run.py --cov --min 85
```

Coverage needs the developer packages: see [Coverage in launchpad/tests/README.md](../../../launchpad/tests/README.md#coverage). Exit code
0 = passed, 1 = a test failed, 2 = nothing ran (never a pass). All flags: [launchpad/tests/README.md](../../../launchpad/tests/README.md).

Then:

0. If `git rev-parse --show-object-format` prints `sha256`, `actions/checkout` in `ci.yml` must be a release that supports it (rule 13; `TestRepoCanBeCheckedOutByCi` checks this).
1. Look at `git status` and `git diff`: no stray files (models, `.webui_secret_key`, `.launchpad-state`).
2. Push, then read CI (`.github/workflows/ci.yml` runs {ubuntu, macos, windows} on 3.14, coverage, the personas and the
   real-browser check). Real macOS and Linux are only covered by CI. Say which step of a failed job failed (section 4b).
3. The ledger pass (rule 16, procedure in [launchpad/dev/README.md](../../../launchpad/dev/README.md)), once, after the tests pass and CI is green. List what you propose: new backlog rows (findings you did not fix), new decisions, rows to close with their PR or commit. Ask the owner: **write**, **edit** or **skip**. Only on write, commit the `launchpad/dev/` entries alone; on skip, write nothing and say so in the report. Nothing in `launchpad/dev/` is written before this step.
4. Report plainly, in these words: which runs passed, which failed, and which were **not run** locally (usually
   everything except the host OS and the `--as` personas; the Playwright checks are skipped without Chromium, so say
   so). Write "not run" for anything you did not run, never "passed". Do not say "done" until CI is read.
