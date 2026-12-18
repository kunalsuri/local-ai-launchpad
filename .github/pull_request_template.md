<!--
Fill in every section; "None" is an answer. Delete these comments or leave them: GitHub does not show them.

Title: one line for the whole pull request, not for its first commit.
Each time you push more commits to an open pull request, rewrite the title and this description so they cover
every commit. A description of the first commit alone goes stale.

Name screens and buttons as the page names them. Give paths in backticks, not links: a relative link does not
resolve in a pull request's description. Give a reason in words, never a ledger ID from launchpad/dev/.
-->

## What changes

<!-- What a user, or an agent working on a fork, will see or get that is different. Group by area: a page, the server, the launchers, the tests, the docs. -->

## Why

<!-- The request, the bug or the finding this answers. For a bug: how it showed and what caused it. -->

## How it was checked

<!-- Each test you added, and whether you saw it fail before the fix and pass after it (AGENTS.md rule 1).
     Measurements: what, on which machine, and how often. -->

- Full local run (`launchpad/tests/run.py --quiet --jobs auto`) on <!-- OS -->: <!-- N of M passed; name each failure and whether it also fails on main -->
- CI on commit <!-- short SHA of the last push -->: <!-- N jobs passed, or which job failed and at which step -->
- Not run: <!-- for example the --as personas and coverage (left to CI), a real GPU, macOS by hand -->

## Ledger and documentation

<!-- The docs updated in the same change (AGENTS.md section 0, "If you change X, update Y").
     The launchpad/dev/ entries proposed in the ledger pass, and the owner's answer: write, edit or skip. -->

## Findings

<!-- What you found and did not fix, and choices you made that someone might undo. -->

## Before asking for review

- [ ] The title and this description cover every commit in the pull request, not only the first
- [ ] After the last push, the title and description were rewritten if the change grew
- [ ] Commits that move files, rename something users type, or change a launcher say what moved, why and what was run
- [ ] Nothing above says "passed" for a check that was not run
