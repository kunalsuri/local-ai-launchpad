# Decisions the owner made

Binding for agents and contributors: do not undo one of these because it looks wrong. If you think one is wrong,
say so to the owner and add a new entry that supersedes it. Keep the current text only; git history is the changelog.

## D-01: The Guard does not defend against an agent running as the same user
Status: accepted
Decided: 2026-12-10
Why: a program running as you can read the Guard's key file and talk to llama-server's private port, and no honest fix
exists inside the launcher without a sandbox, which the project does not have. The README and `docs/guides/security.md`
("Where the key is kept", "What a program running as you can do") say so plainly. Do not promise otherwise, and do not
word the key as a secret.

## D-02: `GET /api/state` keeps answering without a token and includes the page token
Status: accepted
Decided: 2026-12-10
Why: the page needs the token to start, and the token protects against other web pages in the browser, not against
programs on the same computer. Documented in `docs/guides/security.md` ("The setup page's token"), where it is
explained in full; the README and `docs/setup-page.md` carry one sentence and a link. Do not describe the token as a barrier against local programs.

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

## D-06: `style-src 'unsafe-inline'` stays, and the Tasks and Translation pages' headers are not ours to set
Status: accepted
Decided: 2026-12-06 (as recorded in the 2026-12-06 security audit, which gave only that date)
Why: the pages `utils/ui_server.py` serves run scripts only with a nonce made for each response (`script-src 'nonce-...'`),
and every other answer gets `script-src 'none'`. `style-src 'unsafe-inline'` was kept on purpose: the pages use inline
`style=""` attributes, CSS cannot run code there, and removing them was judged not worth the cost (the comment above
`CSP_TEMPLATE` in `utils/ui_server.py` says the same). The Tasks and Translation pages are served by llama-server
(`serve --path`), not by `utils/ui_server.py`, so the launchpad sets no headers for them; what llama-server sends was not
checked. Do not add a nonce rule for styles or a header for those two pages without asking.

## D-07: A llama.cpp release with no published checksum installs with a warning, not a refusal
Status: accepted
Decided: 2026-12-06 (as recorded in the 2026-12-06 security audit, row H, "as chosen")
Why: when GitHub lists no SHA-256 for a release asset, `utils/llama_install.py` checks the size only, installs, shows
`NO_CHECKSUM_WARNING` on the setup page and says "checked its size only" in the install log (`tests/test_llama_install.py`
pins both). A refusal would leave a user with no llama.cpp when GitHub simply does not publish a digest. A
checksum that comes from the same listing as the file proves integrity, not authenticity, either way. Do not turn the
warning into a refusal without asking.
