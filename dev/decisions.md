# Decisions the owner made

Binding for agents and contributors: do not undo one of these because it looks wrong. If you think one is wrong,
say so to the owner and add a new entry that supersedes it. Keep the current text only; git history is the changelog.

## D-01: The Guard does not defend against an agent running as the same user
Status: accepted
Decided: 2026-12-10
Why: a program running as you can read the Guard's key file and talk to llama-server's private port, and no honest fix
exists inside the launcher without a sandbox, which the project does not have. The README, `docs/guides/security.md`
and `docs/goals-audit.md` (row 3.11) say so plainly. Do not promise otherwise, and do not word the key as a secret.

## D-02: `GET /api/state` keeps answering without a token and includes the page token
Status: accepted
Decided: 2026-12-10
Why: the page needs the token to start, and the token protects against other web pages in the browser, not against
programs on the same computer. Documented in `docs/guides/security.md` ("The setup page's token") and
`docs/goals-audit.md` (row 3.12). Do not describe the token as a barrier against local programs.

## D-03: Python 3.14 stays the minimum and the only version CI tests
Status: accepted
Decided: 2026-12-10
Why: one supported version keeps the zero-dependency standard-library promise testable. Only the wording was fixed
("3.14 or newer"); every launcher and `serve` still refuse an older Python, even with `LP_GUARD=0`.

## D-04: The mode saved on the Guard page wins over `LP_GUARD_MODE`, and the terminal says so
Status: accepted
Decided: 2026-12-10
Why: the page's choice is the user's latest explicit action. The surprise was silence, so `serve` and the setup
page now print `Guard mode: <mode> (<source>)` and say when the environment variable is overridden or misspelled.

## D-05: Two optional packages are deferred, not rejected
Status: accepted
Decided: 2026-12-10
Why: the setup page stopping its chat when its terminal closes or SIGTERM arrives, and `UI=` / `MODEL=` options for
`serve`, were priority 2 and were left out to keep the fix series reviewable. They are open rows in `backlog.md`
(B-09, B-10); the docs state today's behaviour (Stop or Ctrl+C on the setup page; closing the tab does not stop it).
