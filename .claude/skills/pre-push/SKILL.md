---
name: pre-push
description: Run the full verification matrix before pushing or declaring work done in this repo - all machine personas, repeat runs, coverage - and report which platforms were not run. Use before git push, opening a PR, or saying a change is finished.
---

# Pre-push check

A passing local run is not enough (rule 11). Run these from the repo root and read the output:

```
python tests/run.py
python tests/run.py --as mac
python tests/run.py --as mac-intel
python tests/run.py --as linux
python tests/run.py --as linux-arm
python tests/run.py --cov --min 85        # needs: pip install coverage
```

Exit code 0 = passed, 1 = a test failed, 2 = nothing ran (never a pass).

Then:

0. If `git rev-parse --show-object-format` prints `sha256`, `actions/checkout` in `ci.yml` must be a release that supports it (rule 13; `TestRepoCanBeCheckedOutByCi` checks this).
1. Look at `git status` and `git diff`: no stray files (models, `.webui_secret_key`, `.launchpad-state`).
2. After pushing, read CI (`.github/workflows/ci.yml` runs {ubuntu, macos, windows} on 3.14, coverage and the
   personas). Real macOS and Linux are only covered by CI.
3. Update the ledger (rule 16): every finding you did not fix is a row in `dev/backlog.md`, every row you fixed is `done` with its PR or commit.
4. Report plainly: what passed, what failed, and which platforms were **not** run locally (usually everything except
   the host OS and the `--as` personas). Do not say "done" until CI is read.
