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

## D-10: Engines and the lab: models that llama.cpp does not run
Status: accepted. Step 1 (the registry, the folder contract, the OCRia-nano engine and the lab) was done on 2026-12-11 (C-06); step 3's page was done on 2026-12-11 (C-08, B-82) and moved to the setup page, which starts the OCR engine (D-12, C-09); step 2 and step 3's measure are open rows B-80, B-81, B-83
Decided: 2026-12-11
Why: the owner wants to try local models that do not run in llama.cpp (first OCRia-nano, an ONNX OCR pipeline run by
LiteParse) without breaking the standard-library promise. The line the project already draws for llama-server, a
program it starts but did not write, is kept: an **engine** is such a program. The rules:
(1) `launchpad/utils/` is unchanged: standard library only (D-03), the project's own Python (D-08). It never imports an engine's
packages; it reads an engine's `engine.json` and, from step 2, starts the engine as a program.
(2) Each engine is a folder `launchpad/engines/<name>/` with `engine.json` (what `launchpad/utils/engines.py` checks), a pinned
`requirements.txt`, a `server.py` and a README, and a test file `launchpad/tests/test_engine_<name>.py` that runs without the
engine's packages (a fake stands in). Its packages go into its own environment, `.engines/<name>/` (git-ignored), built
from the project's Python 3.14, never into `.venv`.
(3) An engine listens on 127.0.0.1 only, checks Host and Origin as the setup page does, caps what it accepts, and needs no
network to answer. Anything it downloads happens in a separate setup step, and `engine.json` names every host that step
contacts.
(4) `engine.json` states the model's licence and a summary in plain words; it is shown before setup. The owner judged
OCRia-nano's licence (custom, based on Open RAIL-M, with revenue and competing-product limits) acceptable for this
project's current use; a fork must make its own judgement.
(5) `launchpad/lab/` holds experiments: outside the `utils/` audit, never shipped, never started by the launchers. It still
passes the repository-wide checks (compile, no stray control characters); "loose" does not mean new skips. Moving an
experiment into `engines/` means meeting rule (2) to (4).
Steps: (1) registry, contract, OCRia engine, lab; (2) `launchpad engine setup|serve <name>` in the launchers with the
Guard in front; (3) a page that uses an engine (OCR), and a small set of pages with expected text to measure it.
Model kinds that llama.cpp runs (vision models with an mmproj file) are not engines: they stay on the llama-server path.

## D-11: The built-in model list is two models, each with its licence
Status: accepted
Decided: 2026-12-11
Why: the owner wants a short list while the project is young, and every model it offers to carry its licence (B-87).
`launchpad/utils/models.catalog` holds Qwen3 1.7B and Qwen3 4B (both Apache-2.0), which between them cover chat,
translation, coding and fast. Each line has a licence field, shown before a download; a licence that is not a common open
one is shown with a request to read it first. The 13 models it held before are kept as a test fixture
(`launchpad/tests/fixtures/catalog_13.catalog`) so the recommendation tests still cover every size and use. A model
added to the list also needs its row in the README's licence table (a test checks it). Hugging Face searches, the radar
and the barometer still offer any model.

## D-12: The setup page starts and stops the OCR engine
Status: accepted
Decided: 2026-12-11
Why: the owner asked for an OCR tab on the setup page where the user starts and stops the OCR model and reads files,
without starting the engine by hand. This moves "start an engine" from the launchers (D-10 step 2, B-80) to the setup
server for this one engine; setting it up (its environment, its model download) stays by hand until B-80. The rules:
(1) `launchpad/utils/ocr_engine.py` starts only the engine `launchpad/utils/engines.py` names, with the engine's own
Python (`engines.serve_command`), on 127.0.0.1, and stops only the process it started; `utils/` still never imports an
engine's packages (D-10 rule 1). (2) The page talks only to the setup server, with its token; the setup server passes
files to the engine with no Origin header, so the engine's Host and Origin checks stay as D-10 rule 3 has them and no
CORS is opened. (3) The OCR model runs beside the chat model; starting one does not stop the other. Closing the setup
page stops the engine. (4) Every refusal is said in words on the page (`launchpad/docs/guides/ocr.md`, "When it fails").

## D-13: External apps: programs that use the model, installed into the project (Open WebUI first)
Status: accepted. Step 1 (Open WebUI) was built on 2026-12-11 (C-10); AnythingLLM and Docker are open rows B-94 and B-95
Decided: 2026-12-11
Why: the owner wants the launchpad to install, start and open other local-AI apps that use the model, as opposed to
engines (D-10), which run one. Open WebUI is the first. The rules:
(1) The recipe is `launchpad/external-apps/<name>/` in git: `app.json` (what `launchpad/utils/external_apps.py` checks:
the pinned package, the Python it needs, its port, its licence in plain words, the hosts its install contacts and what
it may connect to while it runs) and a README. No app's code ships with the project: it is downloaded on the user's
machine from the app's own source. What gets installed lives in `.external-apps/<name>/` (git-ignored): `env` (its own
environment), `data` (its chats and settings), `key` (its Guard key), `secret` (its session secret) and `admin`
(the password of its one sign-in).
(2) Only `launchpad/scripts/lib/app_install.py`, beside the bootstrap, names `uv` (D-08). It installs the Python the app
needs into `.python/` (Open WebUI 0.14.0 requires Python 3.11 or 3.12, not 3.14), builds `env` from it and installs
the pinned package. `utils/` starts it as an argument list with the project's Python, never through a shell.
(3) The source audit's list of modules that may start a program gains `external_apps.py`, which may start only that
installer and the app's own program from its environment. This widens "the launchpad runs nothing but llama.cpp's own
binaries"; the owner approved it with this entry, and a separate audit rule pins what `external_apps.py` may start.
(4) Before install, the licence summary and "this app may connect to the internet for ..." are shown; Install is the
user's consent. Unlike an engine (D-10 rule 3), the app's network use is not blocked, only stated, from its source.
(5) Open WebUI listens on 127.0.0.1:3000 only, is pointed at the guarded address with its own key, and is always
started with a fixed environment (Ollama off, update check off, community sharing off, settings taken from the
environment on every start so a moved guarded address is picked up). Its login stays on, with one account made at
install and sign-up off, and only its own address allowed as a web origin: the owner chose this on 2026-12-11 after
a security review found that Open WebUI 0.14.0 answers every web origin (`CORS_ALLOW_ORIGIN` `*`) and does not check
Host, so with login off any web page could drive it, admin features that run Python included. The password is copied
from the card with the page token, never shown, and never in `GET /api/apps`. Changes made in its admin panel do not
survive a restart; its README says so.
(6) The Guard names a request `open-webui` when it carries that app's key. The key is a label, not a secret (D-01): any
other key is still accepted, as before.
Steps: (1) Open WebUI from the setup page and `launchpad app`; later rows: AnythingLLM (B-94), a Docker mode and an
outgoing-traffic monitor (B-95).
