---
name: pre-push
description: The one "before you say done" checklist for this repo - update the wiki, log and active spec, then one full run on the host OS, then git status, push, open a PR so CI runs every OS, the personas and coverage, read CI, update the docs/dev/ ledger, and report which platforms and checks were not run. Use before git push, opening a PR, or saying a change is finished.
---

# Pre-push check

Entry point for agents: [AGENTS.md](../../../AGENTS.md) (section 0 is the map). This file is the only "done" checklist;
a passing local run is not enough (rule 11). Test time is spent once (the owner's rule,
[Spend test time once](../../../AGENTS.md#spend-test-time-once-the-owners-rule)): targeted `-k` runs while
you work, then parts 1 and 3 of the [ledger-pass skill](../ledger-pass/SKILL.md) (the wiki pages, log line and active spec, so the
tests cover them), then commit, then this one full run on the host OS, from the repo root, in the background, and read its output:

```
python launchpad/tests/run.py --quiet --jobs auto
```

`python` is the project's own (`.venv/bin/python`, on Windows `.venv\Scripts\python.exe`); the runner refuses an older
one. Commit first: a passing run on a checkout with nothing uncommitted or untracked records the commit it tested
(`.git/launchpad-tested.json`), and the push hook then pushes exactly that commit without testing it again. A run on
uncommitted work records nothing, and the hook runs `--fast` itself.

The `--as` personas (`mac`, `mac-intel`, `linux`, `linux-arm`) and coverage (`--cov --min 90`) are each another full
run: do not run them locally unless the owner asks. CI runs them, with real macOS, Linux and Windows. Coverage needs the
developer packages: see [Coverage in launchpad/tests/README.md](../../../launchpad/tests/README.md#coverage). Exit code
0 = passed, 1 = a test failed, 2 = nothing ran (never a pass). All flags: [launchpad/tests/README.md](../../../launchpad/tests/README.md).

Then:

0. If `git rev-parse --show-object-format` prints `sha256`, `actions/checkout` in `ci.yml` must be a release that supports it (rule 13; `TestRepoCanBeCheckedOutByCi` checks this).
1. Look at `git status` and `git diff`: no stray files (models, `.webui_secret_key`, `.launchpad-state`).
2. Review by a fresh reader. An agent that writes a change rates it too well (Anthropic, "Harness design for
   long-running apps", 2026-03-24). Give a sub-agent that did not write the change only the diff
   (`git diff origin/main...HEAD`), the spec and AGENTS.md section 3, and ask for bugs and broken rules. First it reads
   only the spec or the request, writes one check of the main behaviour and runs it: tests by the author of a change can
   agree with its mistakes. Fix what it
   finds, or list it under "Findings". A tool with no sub-agents uses a new session; if neither is possible, report
   "review: not run".
3. Push (the hook in `.claude/hooks/` runs `--fast --jobs auto` unless the full run above recorded this commit; a
   failure, a timeout or a crash of the hook blocks the push), then read CI
   (`.github/workflows/ci.yml` runs {ubuntu, macos, windows} on 3.14, coverage, the personas and the real-browser
   check). CI starts only on a pull request or a push to `main`: a pushed branch needs a pull request (ask the owner
   before opening one). GitHub fills a new pull request's description from `.github/pull_request_template.md`: fill in
   every section. When the branch already has an open pull request, rewrite its title and description after the push so
   they cover every commit, not only the first. Real macOS and Linux are only covered by CI. Say which step of a failed job failed ([CI rules](../../../.agents/reference/ci.md)).
4. Part 2 of the ledger pass (rule 16, procedure in [docs/dev/README.md](../../../docs/dev/README.md), steps in the
   [ledger-pass skill](../ledger-pass/SKILL.md)), once, after the tests pass and CI is green. The wiki pages and the log
   are already done (part 1, before the full run). For the ledger, list what you propose: new backlog rows (findings you did not fix), new decisions, rows to close with their PR or commit. Ask the owner: **write**, **edit** or **skip**. Only on write, commit the `docs/dev/` entries alone; on skip, write nothing and say so in the report.
5. Report plainly, in these words: which runs passed, which failed, and which were **not run** locally (usually
   everything except the host OS: the `--as` personas and coverage are left to CI; the Playwright checks are skipped
   without Chromium, so say so). Write "not run" for anything you did not run, never "passed". Do not say "done" until CI is read.

## Merge and cleanup

Follow the [feature workflow](../../../AGENTS.md#feature-workflow). Recheck CI after any ledger commit.
Confirm the owner approved the final scope and the PR head is the tested commit. Never bypass failed checks.
After merging, verify the PR is merged into `main`. If GitHub kept the branch, delete it only if its tip still
matches the merged PR head. Preserve new commits. Check the CI run for the exact merge SHA and report failures.
