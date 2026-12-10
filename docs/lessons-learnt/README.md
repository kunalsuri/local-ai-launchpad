# Lessons learnt

This folder keeps knowledge that changes what a person or an AI agent does next time. Git history and the code do
not show this knowledge. The skill `.agents/skills/lessons-learnt` writes these files.

## File names

`YYYY-MM-DD_HHMM_<kind>_<topic>.md`, with the time in UTC.

| Kind | Content |
| --- | --- |
| `session` | Decisions and outcomes of a session, and the reason for each. |
| `failures` | What broke or was missed, the root cause, and the rules we now follow. |
| `recon` | Facts from outside the repo, each with its source and the date of the check. |

## Rules

- Write only important things. Do not write secrets.
- Append only. Do not edit or delete a dated file. To correct a file, write a new file that says "supersedes <file>".
- Edit only this README in place.

## Index (newest first)

| File | Summary |
| --- | --- |
| [2026-12-06_1637_failures_ai-agent-review-bugs.md](2026-12-06_1637_failures_ai-agent-review-bugs.md) | 24 bugs from PRs #13 and #14 that an AI agent wrote and Copilot found: 7 groups, root causes, why the harness missed them, 17 rules, and sourced practices. |
