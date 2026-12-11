# Decisions the owner made

Binding for agents and contributors: do not undo one of these because it looks wrong. If you think one is wrong,
say so to the owner and add a new entry that supersedes it. Keep the current text only; git history is the changelog.

## D-01: The Guard does not defend against an agent running as the same user
Status: accepted
Decided: 2026-12-10
Why: a program running as you can read the Guard's key file and talk to llama-server's private port, and no honest fix
exists inside the launcher without a sandbox, which the project does not have. The README and `launchpad/docs/guides/security.md`
("Where the key is kept", "What a program running as you can do") say so plainly. Do not promise otherwise, and do not
word the key as a secret.

## D-02: `GET /api/state` keeps answering without a token and includes the page token
Status: accepted
Decided: 2026-12-10
Why: the page needs the token to start, and the token protects against other web pages in the browser, not against
programs on the same computer. Documented in `launchpad/docs/guides/security.md` ("The setup page's token"), where it is
explained in full; the README and `launchpad/docs/setup-page.md` carry one sentence and a link. Do not describe the token as a barrier against local programs.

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
Why: the pages `launchpad/utils/ui_server.py` serves run scripts only with a nonce made for each response (`script-src 'nonce-...'`),
and every other answer gets `script-src 'none'`. `style-src 'unsafe-inline'` was kept on purpose: the pages use inline
`style=""` attributes, CSS cannot run code there, and removing them was judged not worth the cost (the comment above
`CSP_TEMPLATE` in `launchpad/utils/ui_server.py` says the same). The Tasks and Translation pages are served by llama-server
(`serve --path`), not by `launchpad/utils/ui_server.py`, so the launchpad sets no headers for them; what llama-server sends was not
checked. Do not add a nonce rule for styles or a header for those two pages without asking.

## D-07: A llama.cpp release with no published checksum installs with a warning, not a refusal
Status: accepted
Decided: 2026-12-06 (as recorded in the 2026-12-06 security audit, row H, "as chosen")
Why: when GitHub lists no SHA-256 for a release asset, `launchpad/utils/llama_install.py` checks the size only, installs, shows
`NO_CHECKSUM_WARNING` on the setup page and says "checked its size only" in the install log (`launchpad/tests/test_llama_install.py`
pins both). A refusal would leave a user with no llama.cpp when GitHub simply does not publish a digest. A
checksum that comes from the same listing as the file proves integrity, not authenticity, either way. Do not turn the
warning into a refusal without asking.

## D-08: The project runs on its own Python 3.14, never the system's
Status: accepted
Decided: 2026-12-11
Why: this is a tool for advanced users who want everything in the project folder: models, llama.cpp, the Python and
the packages. Every launcher calls `launchpad/scripts/lib/bootstrap.bat` or `launchpad/scripts/lib/bootstrap.sh`, which checks on each
start that `uv` is on the PATH, that `.venv` was built from the Python 3.14 uv installed under `.python/`, and that
`launchpad/requirements.txt` is installed, and sets up only what is missing. `uv` itself is required, not downloaded (the owner
chose to be told how to install it over the launcher fetching an executable). The first start needs the network;
later starts do not. There is no setting that falls back to a system Python. D-03 stands: 3.14 is the minimum and the
only tested version, and `term.require_python()` stays as the backstop for anyone who runs a `utils/` program by hand.

## D-09: One front door, one program for serve, internals in one folder
Status: accepted. Steps 1 to 3 were done on 2026-12-11 (changes C-03, C-04, C-05); the hidden state folder that was part of step 3 is deferred (B-78)
Decided: 2026-12-11
Why: the owner wants a new user to see one launcher per OS and nothing else, like a restaurant's front of house with the
kitchen out of sight, and the code base to be maintained by AI coding agents. Three steps, in this order, each with the
tests run after it and an entry in `launchpad/dev/changes.md`: (1) `serve` becomes one Python program (a new module, serve.py in utils) instead of
the Unix and PowerShell serve scripts, which duplicated about 600 lines; (2) `launchpad` is the only launcher a user opens and takes a
subcommand (`serve`, `radar`, `detect`, `setup`), replacing the other wrappers; (3) everything except the launchers, the
README, the licence files and `models/` moves into one folder named launchpad. The project is pre-alpha: no compatibility with
old launcher names is kept, and the release version will be taken as the base. D-08 and D-03 stand.
