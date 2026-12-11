# dev/: the project's memory between sessions

Entry point for agents: [AGENTS.md](../../AGENTS.md). A new session, human or AI, starts with no memory of the last one.
This folder is what survives. It is a ledger, not an audit: keep it short.

| File | What it holds |
| --- | --- |
| [backlog.md](backlog.md) | One row per thing found: what, where, who found it and how, and whether it is open or done. |
| [decisions.md](decisions.md) | What the owner decided and why. Binding: do not undo one because it looks wrong. |
| [changes.md](changes.md), [layout.md](layout.md) | Every change that moves files or launchers (what, why, proof, not run); the file-by-file map, which a test keeps true. |

When to read, add and close a row is AGENTS.md rule 16. `TestDevLedger` checks the columns, statuses, paths and line numbers.

## Row format

`| ID | Status | What | Where | Found by | Ref |`. Status is `open`, `doing`, `done` or `wontfix`. Where is a path plus a
function or heading, never a line number. Found by is the source and its date (a simulation, an audit, a user report).
A `done` or `wontfix` row needs a Ref (the PR, commit or decision). A decision is `## D-nn: title` with `Status:`,
`Decided:` (a date) and `Why:` lines.

**Picking a row:** there is no priority column. Take rows in ID order unless the owner names one; set it to `doing` while you work on it and back to `open` if you stop. Rows citing a decision (`D-nn`) follow that decision.

**The next ID** continues after the highest one in that file, whichever section holds it (`B-nn` in the backlog, `D-nn` in
decisions). An ID is never reused, so a row you finish stays, set to `done`.

## What does not belong here

Raw agent reports, screenshots, transcripts and long write-ups. Put the one line here and link the PR or commit. Facts
about how the code works belong in the docs, and rules for contributors belong in `AGENTS.md`.
