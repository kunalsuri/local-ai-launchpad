# AGENTS.md — local-ai-launchpad AI Agent Guide

This file is the **single source of truth** for AI agents and people working on a fork of `local-ai-launchpad`.

---

## 0. Start here

You are in the right file. It is for AI agents and people working on a fork: contributions to this repository are
not accepted at the moment ([CONTRIBUTING.md](CONTRIBUTING.md)). `CLAUDE.md` only imports this file.

| You want to | Go to |
| --- | --- |
| Know what the project is | Section 1 below. The user's view is [README.md](README.md); the documentation home is [docs/README.md](docs/README.md) |
| Run it | `./scripts/unix/launchpad.sh` (macOS: `scripts/mac/launchpad.command`, Windows: `scripts\win\launchpad.bat`) opens the setup page, normally at `http://127.0.0.1:8765/`. From a terminal: [docs/guides/serve.md](docs/guides/serve.md) |
| Find the code for X | Section 2, one line per file. What each screen does: [docs/setup-page.md](docs/setup-page.md). Where llama-server is looked for: `find_llama_server` in `utils/hardware.py` (`serve.sh` has its own copy of the list; `utils/detect_tools.py` is the separate installed-tools probe). What `serve` prints about the Guard: `Announcer` in `utils/guard_run.py`; the Guard's checks: `utils/guard.py`; their tests: `python tests/run.py -k test_guard` |
| Follow the rules | Section 3: binding, and each exists because of a real bug |
| Run tests | `python tests/run.py --fast --quiet`. Flags, test doubles and the browser checks: [tests/README.md](tests/README.md) |
| Say "done" | The [pre-push skill](.claude/skills/pre-push/SKILL.md): the only checklist |
| See what is open or decided | [dev/backlog.md](dev/backlog.md) (open work) and [dev/decisions.md](dev/decisions.md) (the owner's decisions, binding) |
| Record a finding you are not fixing | A row in [dev/backlog.md](dev/backlog.md), in the same change (rule 16) |
| Check a claim about settings, ports or the Guard | [docs/reference.md](docs/reference.md) (every setting: [Configuration](docs/reference.md#configuration)) and [docs/guides/security.md](docs/guides/security.md) |

**If you change X, update Y in the same change:**

| Change | Update | Test that catches drift |
| --- | --- | --- |
| A setting that `utils/` reads | [Configuration in docs/reference.md](docs/reference.md#configuration) | `test_docs.TestClaims` |
| A port, an address or what the Guard does | [docs/guides/security.md](docs/guides/security.md), [docs/guides/serve.md](docs/guides/serve.md), README "Start" | partly `TestClaims` |
| A button or a screen label | Every place that quotes it: `grep -rn "Old label" . --exclude-dir=.git --exclude-dir=node_modules` (guides, `tests/*.js`, `tools/docs-media/scenes.js`, messages in `utils/`) | `test_docs.TestUserDocsSayWhatTheProgramDoes.test_every_button_the_guides_name_is_on_a_page` (a fixed list of labels, guides only); the page harnesses for the rest |
| `ui/_shared/` | Run `python tools/ui_sync.py` (rule 15) | `test_harness.TestSharedUiIsInSync` |
| A file or folder named in section 2 | The section 2 tree. A new `utils/` module also needs `tests/test_<name>.py` | `test_docs.TestAgentGuide`, `test_harness.TestEveryModuleHasTests` |
| A launcher | All three of `scripts/win`, `scripts/unix`, `scripts/mac` | `test_harness.TestLaunchers` |
| A CI action pin | Rule 13 and section 4b | `test_harness.TestRepoCanBeCheckedOutByCi` |
| A documentation page | Link it from [docs/README.md](docs/README.md), list it in the section 2 tree, follow [Writing these pages](docs/README.md#writing-these-pages) | `test_docs.TestLinks`, `test_docs.TestAgentGuide` |

---

## 1. Project Mission & Runtime Constraint

**`local-ai-launchpad`** is a zero-friction, cross-platform launcher, recommender, and runner for local LLMs powered by `llama.cpp`'s `llama-server`.

- **Core Mantra**: *"Local AI in one command."*
- **Target Platforms**: Windows (PowerShell 5.1+ / 7 & `.bat`), macOS (Bash & `.command`), and Linux (Bash).
- **Zero Third-Party Runtime Dependencies**: Everything inside `utils/` runs strictly on the **Python standard library**. **Python 3.14 is the minimum and the only version CI tests**: `term.MIN_PYTHON` is its single source, `term.require_python()` is called by every program with a command line, the launchers prefer `python3.14`, and `serve` does not start without it (it judges `EXTRA_ARGS` and runs the guard; `LP_GUARD=0` turns only the guard off). No `pip` packages are permitted for the runtime application; `requirements.txt` and `package.json` are for developer/test tooling only.

---

## 2. Repository Layout

```text
local-ai-launchpad/
├── AGENTS.md                  # Canonical agent guide and numbered rules (this file)
├── CLAUDE.md                  # Imports AGENTS.md (and points at section 0)
├── README.md                  # End-user documentation (one page)
├── LICENSE, NOTICE            # Apache License 2.0 and its copyright notice
├── CONTRIBUTING.md, SECURITY.md # Contributions are not accepted for now; how to report a vulnerability privately
├── pytest.ini                 # Pytest config (promotes SyntaxWarning/FutureWarning/invalid escape to errors)
├── requirements.txt           # Developer Python dependencies only (pytest, coverage)
├── package.json, package-lock.json # Developer Node dependencies only (Playwright, xterm.js for the browser tests and tools/docs-media/)
├── .gitattributes             # Line endings per file type (the launchers need LF or CRLF)
├── .github/workflows/ci.yml   # Matrix CI: {ubuntu, macos, windows} on 3.14, coverage, personas, real browser
├── .github/dependabot.yml     # Weekly update PRs for the pinned GitHub Actions
├── .claude/                   # Claude Code permissions (settings.json) and the one skill: pre-push
│   └── skills/pre-push/SKILL.md # The one "before you say done" checklist
├── .python-version            # 3.14, for uv and pyenv
├── utils/                     # Core runtime modules (Python standard library ONLY)
│   ├── model_setup.py         # Main CLI wizard, speed test, update checker, profile args; re-exports the hub and term names
│   ├── bench.py               # The speed test (llama-bench), speed estimates and hardware-change notes
│   ├── downloads.py           # The one place a model is downloaded (SHA-256 gate, resume, disk check); imports hub, state, gguf, term only
│   ├── term.py                # Terminal output at the bottom of the stack; MIN_PYTHON and require_python live here
│   ├── hub.py                 # The one door to Hugging Face and Ollama (https-only, capped reads, model-file download); llama_install has its own GitHub opener
│   ├── state.py               # The state file (STATE_FILE, key=value lines): one lock, atomic writes
│   ├── hardware.py            # Hardware profiling (RAM, CPU, GPU, CUDA driver version, .hardware.env)
│   ├── hf_discover.py         # Pure-logic Hugging Face Hub model evaluation/ranking (zero I/O)
│   ├── hf_radar.py            # Live HF GGUF radar, cluster classification, and historical snapshots
│   ├── barometer.py           # Model barometer: what is new from the makers and quantizers, rated for this machine; refresh on click
│   ├── makers.json            # The makers the barometer follows: HF accounts, country, source URL for each claim
│   ├── ui_server.py           # Localhost HTTP setup server (127.0.0.1, X-LP-Token, Host/Origin checks, strict CSP)
│   ├── chat_server.py         # Lifecycle manager for llama-server (start, /health polling, logs, stop, busy-port lookup)
│   ├── guard.py               # Guard: llama-server socket watch, agent audit proxy, chat-template check, hash-chained log
│   ├── guard_run.py           # Runs llama-server behind the guard for serve.sh / serve.ps1 (private port, guarded address on PORT)
│   ├── guard_rules.json       # The guard's rules (regex + examples it must catch and must not)
│   ├── compare.py             # Side-by-side multi-model prompt benchmark runner via chat_server
│   ├── detect_tools.py        # Read-only detector for Ollama, llama.cpp, LM Studio, Unsloth (Probe abstraction)
│   ├── gguf.py                # Read-only GGUF binary header parser and KV cache memory estimator
│   ├── llama_install.py       # Official ggml-org/llama.cpp release installer/updater into bin/
│   ├── local_models.py        # Safe models/ scanner, projector pairing, and constrained model deletion
│   ├── router.py              # llama-server router mode preset INI writer (.launchpad-models.ini)
│   ├── clients.py             # Config snippets for OpenAI-API clients, Open WebUI, Continue, aider and OpenCode
│   └── models.catalog         # Curated pipe-delimited catalog of public GGUF models
├── ui/                        # Single-file vanilla HTML/CSS/JS interfaces (no build step, no external CDNs)
│   ├── _shared/               # THE source of the common look and code: design.css, core.js, history.js (tasks, translation), header-app.html, header-solo.html. Pages hold marker-delimited copies; edit here, then run python tools/ui_sync.py
│   ├── barometer/index.html   # Barometer page (/barometer): tabs, labels, Refresh now, download via the setup flow
│   ├── setup/index.html       # Setup, model radar, installed tools, My models, Compare, Router, Chat launcher
│   ├── guard/index.html       # Guard page (/guard): verdict, clients, log/block mode, connections, agent activity, runs started elsewhere (terminal), events, log export
│   ├── tasks/index.html       # Summarize, Explain code, Rewrite UI with file drop and browser history
│   └── translation/index.html # Translation UI with vous/tu switch and browser history
├── docs/                      # User documentation (start at README.md); checked by tests/test_docs.py
│   ├── README.md              # Documentation home, and the style rules for these pages
│   ├── getting-started.md     # From nothing to a first reply, on every OS
│   ├── setup-page.md          # What every screen of the setup page does and checks
│   ├── reference.md           # Commands, every setting (Configuration), fixes
│   ├── guides/                # One task each
│   │   ├── serve.md           # Run a model from the terminal
│   │   ├── tasks.md           # The Tasks interface
│   │   ├── translation.md     # The Translation interface
│   │   ├── other-programs.md  # Use the model from OpenAI-API programs, Open WebUI, Continue, aider, OpenCode
│   │   └── security.md        # The Guard page, how to check it yourself, what it cannot do
│   └── media/                 # The documentation's pictures and videos
│       └── manifest.json      # What each was made from (date, machine, llama-server, model)
├── dev/                       # The ledger that survives sessions (rule 16)
│   ├── README.md              # The row format
│   ├── backlog.md             # What was found, open or done
│   └── decisions.md           # Owner decisions, binding
├── scripts/                   # Platform launchers and dev scripts (must maintain cross-OS parity)
│   ├── win/                   # Windows .bat, serve.ps1, dev-setup.ps1
│   ├── unix/                  # Linux/macOS .sh launchers
│   └── mac/                   # Double-clickable macOS .command wrappers (mode 100755)
├── tools/                     # Developer tools, not part of the app
│   ├── ui_sync.py             # Copies ui/_shared/ into the five pages between LP-SHARED markers (--check fails on drift)
│   └── docs-media/            # Real-program screenshot/GIF/video capture & manifest validation (capture.py); README.md: how the pictures are made
├── data/                      # Created at run time, git-ignored: radar snapshots (hf_history/)
├── models/                    # Target directory for downloaded .gguf models (the .gguf files are git-ignored)
│   └── README.md              # How to add a model by hand
└── tests/                     # Offline test suite, AST source audit, harness checks, fakes, and JS harnesses
    ├── README.md              # Test runner flags, doubles, harnesses, what each test file guards
    ├── run.py                 # Canonical test runner on every OS and CI (isolates state, models, radar, proxies)
    ├── conftest.py            # Pytest safety net reusing run.isolate_user_state()
    ├── fakes.py               # FakeProbe virtual machine for cross-OS testing without executing host tools
    ├── fake_llama_server.py   # Real localhost subprocess stand-in for llama-server
    ├── barometer_fixture.py   # Builds the barometer snapshot the barometer harness reads
    ├── fixtures/              # Canned Hugging Face responses, llama.cpp output, GGUF headers, a /proc/meminfo
    ├── fake_dom.js            # The fake browser the four Node harnesses share (DOM, fetch, timers, scenario runner)
    ├── page_harness.js        # Node fake-DOM scenario harness for ui/setup/index.html
    ├── subpages_harness.js    # Node fake-DOM scenario harness for ui/tasks/index.html & ui/translation/index.html
    ├── guard_harness.js       # Node fake-DOM scenario harness for ui/guard/index.html
    ├── barometer_harness.js   # Node fake-DOM scenario harness for ui/barometer/index.html (snapshot from tests/barometer_fixture.py)
    ├── browser_check.js       # Playwright Chromium layout/flow check for setup page (run via test_browser.py)
    ├── shared_check.js        # Playwright check: the five pages share accent, font, .btn.primary height and header markup
    ├── tasks_check.js         # Playwright Chromium check for ui/tasks/index.html
    ├── translation_check.js   # Playwright Chromium check for ui/translation/index.html
    ├── test_source_audit.py   # Static AST security and sandbox audit over utils/*.py; its rules are its docstrings
    ├── test_harness.py        # Mechanical enforcement of repo/TDD/launcher/CI invariants
    ├── test_docs.py           # The docs: links, named files, claims, and this layout tree
    └── test_*.py              # Module and browser test suites (one test_<name>.py per utils/<name>.py)
```

---

## 3. Golden Rules (Each Exists Because It Caused a Real Bug)

1. **Test first.** Write the test, watch it fail for the right reason, then fix. Bug fix = a test that reproduces the bug.
2. **Tests must not depend on the machine running them.** Pin platform, chip, env vars, proxy vars, and PATH (`tests/fakes.py`, `mock.patch`, `tests/run.py` isolation). Never rely on host OS or hardware. Verify with `python tests/run.py --as mac|mac-intel|linux|linux-arm`.
3. **"Installed" is not "can run".** Never show a command, button, or claim unless the exact program it needs was found. Say what is missing instead.
4. **State machines need scenario tests, not string checks.** Test UI scripts with `tests/page_harness.js`, `tests/subpages_harness.js` and `tests/guard_harness.js`, `tests/barometer_harness.js` (and `tests/browser_check.js` in CI), not by grepping HTML.
5. **Log misses as well as hits.** Any search or discovery check must record where it looked and found nothing.
6. **Never rebuild arguments by guessing how the user typed them.** Use parsed values (`--min 85` and `--min=85`).
7. **Launchers keep the tool's exit status.** Save `$?` / `%errorlevel%` before any pause or cleanup, then return it (enforced by `test_harness.TestLauncherExitStatus`).
8. **Read request bodies before refusing a request**, or clients get a connection reset instead of the HTTP error.
9. **Test servers write in small chunks (64 KB).** One huge write stalls and resets on Windows loopback.
10. **Do not write Python or code through shell heredocs.** Escapes (`\n`, `\w`, `\x1b`) get eaten. Use file Edit/Write tools. `tests/run.py` and `pytest.ini` promote `SyntaxWarning` / invalid escapes to errors.
11. **A passing local run is not enough.** Windows/Linux passing does not cover macOS or real browsers. Push and inspect CI (`.github/workflows/ci.yml`) before saying "done"; report plainly which platforms or checks were not run locally.
12. **Keep `utils/` standard library only and within module audit boundaries** (`tests/test_source_audit.py` and `tests/test_harness.py`).
13. **CI must be able to check the repo out.** This repo uses git's sha256 object format, which `actions/checkout` v4 cannot fetch (every job died at checkout and no test ran). Keep `actions/checkout` on a release whose source handles sha256 (currently v7.0.1) or recreate the repo as sha1. Enforced by `test_harness.TestRepoCanBeCheckedOutByCi`. A CI run whose failed step is `checkout` says nothing about the tests: fix the setup, not the tests.
14. **Verify before you say "unsupported", and never put an unverified claim in the repo.** "Tool X can't do Y" is a claim about the *current* version: read its source, release notes or docs (cite what you read), or reproduce it, before stating it or recommending a fix built on it. If you cannot check, say "unchecked" and do not build a destructive recommendation on it. Order of attempts: the cheapest reversible fix first (bump or pin a newer version, change a flag), and history rewrites, repo recreation or dropping a tool last. Docs, test docstrings and comments need the same evidence as a chat answer. (Origin: CI failed at `actions/checkout` on this sha256 repo; "GitHub can't check out sha256" was recalled, not verified, and wrong: only the pinned v4 could not, and v7.0.1 can. Three tool calls on its source would have shown this.)
15. **One source for the look.** Colours, buttons, tabs, pills, the header and the common JS (`api`, `h`, `icon`, theme, copy) live in `ui/_shared/` and nowhere else. Never edit between `LP-SHARED` markers in a page: change the master and run `python tools/ui_sync.py`. Pages stay single-file (no static route), so the copy is the delivery; `test_harness.TestSharedUiIsInSync` fails on drift and `tests/shared_check.js` fails when the look diverges. Use icons plus words, never emoji, for state.
16. **Leave a trace.** `dev/` is the memory that survives the session. Before non-trivial work read `dev/backlog.md` and `dev/decisions.md`; a decision in `decisions.md` is binding, so do not undo it because it looks wrong (propose a superseding entry to the owner instead). Anything you found and are not fixing in this change gets a row in `dev/backlog.md` in the same change, with a path plus function or heading (never a line number); a row you fix is set to `done` with its PR or commit. A finding that lives only in chat, a PR comment or a scratch file is lost. `test_docs.TestDevLedger` checks the format. (Origin: a UX-simulation fix series left its backlog, its audits and the owner's decisions in a session scratchpad.)

---

## 4. Canonical Commands

> **Important:** Always run tests with **`python tests/run.py`** (or `pytest`). Do **not** run bare `python -m unittest`: it skips `tests/run.py` / `conftest.py` temp isolation, fails `TestSuiteLeavesTheProjectAlone`, and writes `.launchpad-state` to the checkout.

All runner flags and the test doubles are in [tests/README.md](tests/README.md). What to run before you say "done" is the
[pre-push skill](.claude/skills/pre-push/SKILL.md).

### Testing & Verification
```bash
# Fast TDD inner loop (skips slow Playwright/launcher subprocess suites, buffers passing stdout)
python tests/run.py --fast --quiet

# Targeted test filter (matches the full test id: a module, class or method name works)
python tests/run.py -k <pattern>

# Full suite (same runner CI uses)
python tests/run.py --quiet

# Cross-OS persona simulation (mac, mac-intel, linux, linux-arm)
python tests/run.py --as mac --quiet

# Only when you suspect a flaky test (not part of the normal flow)
python tests/run.py --repeat 5 --quiet

# Line + branch coverage of utils/ (needs the developer packages: see Coverage in tests/README.md)
python tests/run.py --cov --min 85

# Static AST security audit
python tests/run.py -k test_source_audit

# Pytest (also isolates state/models/radar/proxies via tests/conftest.py)
pytest tests -q
```

### Hardware & CLI Diagnostics
```bash
python utils/hardware.py --print
python utils/model_setup.py --list
python utils/model_setup.py --ui --no-browser --port 8765
python utils/detect_tools.py --json
python utils/hf_radar.py --history --cli
```

### Settings
Every environment variable (`LP_*`, `PORT`, `EXTRA_ARGS`, `MODELS_DIR`, ...) is listed once, in
[docs/reference.md#configuration](docs/reference.md#configuration), and a test ties that table to what `utils/` reads.
The test runner pins the storage ones (`STATE_FILE`, `MODELS_DIR`, `LP_RADAR_DIR`, `LP_GUARD_LOG`) to a temp dir.

---

## 4b. CI and Dependency Hygiene

- **Read the failing step, not only the job name.** A job that died at `checkout`, `setup-*` or install says nothing about the tests (rule 13). Say which step failed and what that does and does not tell us.
- **Action pins are full commit SHAs with a version comment** (enforced for every action), **and all `actions/checkout` steps share one pin** (both enforced by `test_harness.TestRepoCanBeCheckedOutByCi`). Pins go stale: when CI logs a deprecation warning (for example a Node runtime), update the pin in the same change and read CI. `.github/dependabot.yml` opens weekly update PRs for the actions (guarded by `test_harness`); a Dependabot bump of `actions/checkout` will fail the allowlist guard until its sha256 support has been read from source.
- **Reproduce CI failures locally first** (`tests/run.py --as <persona>`, or the failing step's command against a scratch repo with the same git object format) and show the failure, then the fix passing (rule 1).
- **A green CI run proves only what was run.** Report it as "N jobs passed on commit X", name what was not run, and do not claim the suite catches every bug: for a new guard, show it red against the broken state and green against the fixed one.
- **A hardcoded allowlist in a guard test (such as `SHA256_CAPABLE_CHECKOUTS`) is a maintained fact.** When the pin moves, read the new release's source, then add its commit with a comment on what you verified.
