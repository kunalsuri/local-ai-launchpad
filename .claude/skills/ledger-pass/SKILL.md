---
name: ledger-pass
description: Before the full test run, update the wiki and log (part 1) and check any active spec (part 3). After CI passes, ask the owner about backlog and decision changes (part 2).
---

# Ledger pass (the wiki's "ingest")

Entry point: [AGENTS.md](../../../AGENTS.md). The rules: [docs/dev/README.md](../../../docs/dev/README.md), rule 16.
Do this once, at the end. Write nothing in `docs/dev/` before it, except your spec. Part 1 and part 3 come before the
one full test run of the pre-push skill, so the tests (`TestDevWiki`) cover them. Part 2 comes after CI is green; a
ledger commit is pushed, and CI is read again.

## 1. The wiki, without asking (before the full test run)

1. List committed changes with `git diff --name-only origin/main...HEAD`. Include staged and unstaged changes from `git diff --name-only HEAD` and new files from `git ls-files --others --exclude-standard`. Check each path once.
2. For each one, run `python launchpad/tools/wiki.py about <file>`. Note each wiki page it names.
3. For each such page, read the page and the code it names. Fix each sentence that is no longer true. Point at the code;
   do not copy a number or a list from it.
4. Commit your code first. Then set the page's `checked_at` to that commit (`git rev-parse --short HEAD`), and commit
   the wiki change on its own. A commit that changes code and its page together leaves the page stale.
5. A part you changed a lot that has no page: add a page only if the owner asked for it. Otherwise list it under
   "Findings" as a page to add.
6. Add one line to `docs/dev/log.md`: `- [YYYY-MM-DD] ingest | <what changed, which pages>`.
7. Run `python launchpad/tools/wiki.py lint`. It must print "The wiki has no problem."

## 2. The ledger, with the owner (after CI is green)

1. List new backlog rows (findings you did not fix, with an Area), new decisions (with a row for the index table at the
   top of `decisions.md`), and rows to close with their PR or commit.
2. Ask the owner: **write**, **edit** or **skip**.
3. On write: add them, in one commit that touches `docs/dev/` only, push it and read CI again. On skip: write
   nothing, and say so in the report.

## 3. The spec (before the full test run)

Run `python launchpad/tools/wiki.py spec docs/dev/specs/<spec>.md --write`. It ticks each criterion whose test passes.
Add one Progress line. When every criterion is ticked and the owner agrees, commit the spec, then remove it (Git keeps
it). If the work stops unfinished, keep the spec and add a `wip` line to `log.md` with the branch and the next step.
