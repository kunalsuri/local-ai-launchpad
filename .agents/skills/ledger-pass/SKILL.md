---
name: ledger-pass
description: The final pass over docs/dev/ at the end of a change - update the wiki pages whose sources changed and add a log line without asking, then propose backlog rows and decisions to the owner (write, edit or skip). Use once, as step 4 of the pre-push skill, after the tests pass and CI is green.
---

# Ledger pass (the wiki's "ingest")

Entry point: [AGENTS.md](../../../AGENTS.md). The rules: [docs/dev/README.md](../../../docs/dev/README.md), rule 16.
Do this once, at the end. Write nothing in `docs/dev/` before it, except your spec.

## 1. The wiki, without asking

1. List the files you changed: `git diff --name-only origin/main...HEAD`.
2. For each one, run `python launchpad/tools/wiki.py about <file>`. Note each wiki page it names.
3. For each such page, read the page and the code it names. Fix each sentence that is no longer true. Point at the code;
   do not copy a number or a list from it.
4. Set the page's `checked_at` to the commit you checked it against (`git rev-parse --short HEAD` after your last code
   commit).
5. A part you changed a lot that has no page: add a page only if the owner asked for it. Otherwise list it under
   "Findings" as a page to add.
6. Add one line to `docs/dev/log.md`: `- [YYYY-MM-DD] ingest | <what changed, which pages>`.
7. Run `python launchpad/tools/wiki.py lint`. It must print "The wiki has no problem."

## 2. The ledger, with the owner

1. List new backlog rows (findings you did not fix, with an Area), new decisions (with a row for the index table at the
   top of `decisions.md`), and rows to close with their PR or commit.
2. Ask the owner: **write**, **edit** or **skip**.
3. On write: add them, in one commit that touches `docs/dev/` only. On skip: write nothing, and say so in the report.

## 3. The spec

Run `python launchpad/tools/wiki.py spec docs/dev/specs/<spec>.md --write`. It ticks each criterion whose test passes.
Add one Progress line. When every criterion is ticked and the owner agrees, commit the spec, then remove it (Git keeps
it). If the work stops unfinished, keep the spec and add a `wip` line to `log.md` with the branch and the next step.
