# docs/dev/: the project's memory between sessions

Entry point for agents: [AGENTS.md](../../AGENTS.md); the rule is rule 16 there, the procedure is this page. A new
session, human or AI, starts with no memory of the last one. This folder is what survives. It is a ledger, not an audit:
keep it short.

| File | What it holds |
| --- | --- |
| [backlog.md](backlog.md) | One row per thing found and not fixed: what, where, who found it and how, open or in progress. |
| [decisions.md](decisions.md) | What the owner decided and why. One append-only file. Binding. |
| [features.md](features.md) | What ships: one row per feature, with its code, its documentation and the PR that added it. Updated in the same ledger pass when a feature ships. |
| [architecture.md](architecture.md) | Component boundaries and constraints. |
| [roadmap.md](roadmap.md) | Future ideas. |
| [specs/README.md](specs/README.md) | Active feature plans. Only this subfolder changes during feature work. |
| [layout.md](layout.md) | The file-by-file map, which a test keeps true. |

## The procedure

1. **Read first.** Before non-trivial work read `decisions.md` (short). Read `backlog.md` only to pick work or to avoid
   duplicating a row.
2. **Write nothing in `docs/dev/` while you work.** This applies to ledger files only. A finding you do not fix, or a choice you make that someone might undo,
   goes under a "Findings" heading in your final report or the pull request body. That survives the session; a scratch
   file in the tree does not.
3. **Final pass, once, at the end.** After the tests pass and the work is clean, the last step of the
   [pre-push skill](../../.agents/skills/pre-push/SKILL.md) lists what you propose: new backlog rows, new decisions, rows
   to close. The owner answers **write**, **edit** or **skip**. Only on write do the entries go in, in one commit that
   touches `docs/dev/` and nothing else. On skip, nothing is written and the final report says so.
4. **IDs are assigned in that pass**: use the backlog counter or the next decision number (`B-01`, `D-01`), never reused. If a
   merge gives two rows one ID, renumber in `docs/dev/` only; nothing outside it cites an ID.
5. **Nothing outside `docs/dev/` cites an ID.** Code, docs and tests give the reason in words. The link runs one way, from the
   ledger to the code, by path plus a function or heading. `test_docs.TestDevLedger` fails on a cited ID elsewhere.
6. **A decision that changes behaviour gets a pinning test**, whose docstring states the reason in words. That is what
   keeps it binding; the file alone does not.
7. **Moves, renames of anything users type, and launcher changes** are recorded in the commit message: what moved, why,
   what was run, what was not.
8. **Closing.** Record the reason and PR in Git, remove the row and preserve the next unused ID. A decision is never edited away:
   mark it `superseded` and add the new entry.

## What counts

- **A backlog row:** a finding you are not fixing in this change.
- **A decision:** a choice, with its reason, that a later session might otherwise undo because it looks wrong.

## Formats

Backlog row: `| ID | Status | What | Where | Found by | Ref |`. Status is `open`, `doing`, `done` or `wontfix`. Where is a
path plus a function or heading, never a line number. Found by is the source and its date. A `done` or `wontfix` row
needs a Ref. Decision: `## D-nn: title` with `Status:` (`accepted` or `superseded`), `Decided:` (YYYY-MM-DD) and
`Why:` lines. Pick a row in ID order unless the owner names one; set it `doing` while you work and back to `open` if you
stop.

## What does not belong here

Raw agent reports, screenshots, transcripts and long write-ups: put one line here and link the PR or commit. How the
code works belongs in the docs; rules for contributors belong in `AGENTS.md`.
