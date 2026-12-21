# docs/dev/: the project's memory between sessions

Entry point for agents: [AGENTS.md](../../AGENTS.md); the rule is rule 16 there, the procedure is this page. A new
session, human or AI, starts with no memory of the last one. This folder is what survives. It is a small wiki and a
ledger, not an audit: keep it short. Start at [index.md](index.md), the catalogue.

| File | What it holds |
| --- | --- |
| [index.md](index.md) | The catalogue: how the parts fit, and one line per page. Read it first. |
| [wiki/](index.md#wiki-one-page-per-part) | One page per part of the program: what it does, what must stay true, traps, where the code is. |
| [log.md](log.md) | One line per event, newest last. |
| [backlog.md](backlog.md) | One row per thing found and not fixed: area, what, where, who found it, status. |
| [decisions.md](decisions.md) | What the owner decided and why. An index table, then append-only entries. Binding. |
| [features.md](features.md) | What ships: one row per feature, with its code, its documentation and the PR that added it. |
| [specs/README.md](specs/README.md) | Plans of work that spans sessions. Only this subfolder changes while you work. |
| [layout.md](layout.md), [roadmap.md](roadmap.md) | The file-by-file map (a test keeps it true); future ideas. |

## The procedure

1. **Read first.** Run `python launchpad/tools/orient.py`. Read `index.md`. Before you edit a file, run
   `python launchpad/tools/wiki.py about <file>`: it gives the wiki page, decisions, open backlog rows and tests.
2. **Write nothing in `docs/dev/` while you work**, except your spec in `specs/`. A finding you do not fix, or a choice
   someone might undo, goes under a "Findings" heading in your final report or the pull request body.
3. **Final pass, once, at the end** (the [ledger-pass skill](../../.agents/skills/ledger-pass/SKILL.md)):
   - **Wiki and log, without asking, before the full test run:** update each wiki page whose sources you changed, set
     its `checked_at` in a commit of its own, and add one line to `log.md`. They describe the code; the tests check them.
   - **Backlog and decisions, with the owner, after CI is green:** list new rows, new decisions and rows to close. The
     owner answers **write**, **edit** or **skip**. Only on write do they go in (then push and read CI again). On skip,
     nothing is written and the report says so.
4. **IDs are assigned in that pass**: the backlog counter or the next decision number (`B-01`, `D-01`), never reused. If
   a merge gives two rows one ID, renumber in `docs/dev/` only.
5. **Nothing outside `docs/dev/` cites an ID.** Code, docs and tests give the reason in words. The link runs one way,
   from the ledger to the code, by path plus a function or heading. `test_docs.TestDevLedger` checks this.
6. **A decision that changes behaviour gets a pinning test**, whose docstring states the reason in words.
7. **Moves, renames of anything users type, and launcher changes** are recorded in the commit message.
8. **Closing.** Record the reason and PR in Git, remove the row and keep the next unused ID. A decision is never edited
   away: mark it `superseded` and add the new entry (and its row in the index table).
9. **Work that stops unfinished** keeps its state in its spec (Progress, next step) and one `wip` line in `log.md`.

## What counts

- **A backlog row:** a finding you are not fixing in this change.
- **A decision:** a choice, with its reason, that a later session might otherwise undo because it looks wrong.
- **A wiki page:** a part of the program that agents work on often. Add one only when it saves reading; the owner's
  choice (2026-12-21) is to start with three and measure.

## Formats

Backlog row: `| ID | Status | Area | What | Where | Found by | Ref |`. Status is `open`, `doing`, `done` or `wontfix`.
Area is one of `guard`, `speech`, `ui`, `models`, `launchers`, `tests`, `security`, `docs`, `apps`, `ci`, `chat`. Where
is a path plus a function or heading, never a line number. Found by is the source and its date. A `done` or `wontfix`
row needs a Ref. Decision: `## D-nn: title` with `Status:` (`accepted` or `superseded`), `Decided:` (YYYY-MM-DD) and
`Why:` lines, plus a row in the index table. Wiki page: front matter `sources`, `tests`, `decisions`, `checked_at`
(see the docstring of `launchpad/tools/wiki.py`). Log line: `- [YYYY-MM-DD] kind | what happened`. Pick a backlog row
in ID order unless the owner names one; set it `doing` while you work and back to `open` if you stop.

## What does not belong here

Raw agent reports, screenshots, transcripts and long write-ups: put one line here and link the PR or commit. A copy of
a number or a list from the code: link the code instead, because a copy drifts. How the program is used belongs in the
user docs; rules for agents belong in `AGENTS.md` and `.agents/`.
