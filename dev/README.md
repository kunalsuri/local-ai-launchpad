# dev/: the project's memory between sessions

A new session, human or AI, starts with no memory of the last one. This folder is what survives. It is a ledger, not
an audit: keep it short.

| File | What it holds |
| --- | --- |
| [backlog.md](backlog.md) | One row per thing found: what, where, who found it and how, and whether it is open or done. |
| [decisions.md](decisions.md) | What the owner decided and why. Binding: do not undo one because it looks wrong. |

## Rules (the same rule is AGENTS.md rule 16)

1. **Read both files before you start work** on something that is not a one-line fix.
2. **Found something and not fixing it now?** Add a row to `backlog.md` in the same change. A finding that exists only
   in a chat, a PR comment or a scratch file is lost when the session ends.
3. **Fixed a row?** Set it to `done` and put the PR, commit or decision in Ref, in the same change. Do not delete it.
4. **Owner decided something that would surprise a newcomer?** Add a `D-nn` entry with Status, Decided and Why.
5. **Where** is a path plus a function or heading. Never a line number: they rot. `tests/test_docs.py`
   (`TestDevLedger`) checks the columns, the statuses, that the named paths exist and that no line number is cited.
6. **Say what you did not verify.** "Unverified" is a valid thing to write; a guess written as fact is not.

## Row format

`| ID | Status | What | Where | Found by | Ref |`. Status is `open`, `doing`, `done` or `wontfix`. Found by is
the source and its date (a simulation, an audit, a user report). A `done` or `wontfix` row needs a Ref.

## What does not belong here

Raw agent reports, screenshots, transcripts and long write-ups. Put the one line here and link the PR or commit. Facts
about how the code works belong in the docs, and rules for contributors belong in `AGENTS.md`.
