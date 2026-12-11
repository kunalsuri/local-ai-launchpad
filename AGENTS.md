# AGENTS.md — local-ai-launchpad AI Agent Guide

This file is the **single source of truth** for AI agents and contributors working in `local-ai-launchpad`.
(`CLAUDE.md` points here; see [tests/README.md](tests/README.md) for the full test harness guide.)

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
├── CLAUDE.md                  # Pointer to AGENTS.md
├── README.md                  # End-user documentation
├── LICENSE, NOTICE            # Apache License 2.0 and its copyright notice
├── CONTRIBUTING.md, SECURITY.md # Contributions are not accepted for now; how to report a vulnerability privately
├── pytest.ini                 # Pytest config (promotes SyntaxWarning/FutureWarning/invalid escape to errors)
├── requirements.txt           # Developer Python dependencies only (pytest, coverage)
├── package.json               # Developer Node dependencies only (Playwright, xterm for browser tests/docs-media)
├── .github/workflows/ci.yml   # Matrix CI: {ubuntu, macos, windows} on 3.14, coverage, personas, real browser
├── .github/dependabot.yml     # Weekly update PRs for the pinned GitHub Actions
├── .claude/                   # Claude Code permissions and the one skill: pre-push (the verification matrix)
├── .python-version            # 3.14, for uv and pyenv
├── utils/                     # Core runtime modules (Python standard library ONLY)
│   ├── model_setup.py         # Main CLI wizard (install flows call downloads.run), speed test, update checker, profile args; re-exports the hub and term names
│   ├── bench.py               # Domain: the speed test (llama-bench), speed estimates and hardware-change notes; model_setup re-exports them
│   ├── downloads.py           # The one place a model is downloaded: run(repo, files, progress/cancelled/track) -> Result(paths, error, file): name check, SHA-256 gate (one Hub lookup per job), parts loop (skips present parts), disk check, claim, fetch (digest taken while streaming), size and checksum check, rename, dl_* state (throttled, exact at part ends). Domain layer: hub, state, gguf, term only
│   ├── term.py                # Terminal output at the bottom of the stack: Style, init_style, say, err, human_size, launchpad_launcher, install_llama_line (the one missing-llama.cpp sentence; serve.sh and serve.ps1 hold a copy) (standard library only)
│   ├── hub.py                 # The one door to Hugging Face and Ollama: https-only opener, capped GET helpers, fetch_many, model-file download connection (resume, SHA-256 of the whole .part while streaming), published SHA-256 lookups (standard library + hf_discover only; llama_install keeps its own GitHub opener)
│   ├── state.py               # The state file (STATE_FILE, key=value lines): path, all, get, set, update, get_int; one lock, atomic writes
│   ├── hardware.py            # Hardware profiling (RAM, CPU, GPU, CUDA driver version, .hardware.env)
│   ├── hf_discover.py         # Pure-logic Hugging Face Hub model evaluation/ranking (zero I/O)
│   ├── hf_radar.py            # Live HF GGUF radar, cluster classification, and historical snapshots
│   ├── barometer.py           # Model barometer: what is new from the makers and quantizers, rated for this machine; refresh on click, snapshot under LP_RADAR_DIR/barometer/
│   ├── makers.json            # The makers the barometer follows: HF accounts, country, source URL for each claim
│   ├── ui_server.py           # Localhost HTTP setup server (127.0.0.1, X-LP-Token, Host/Origin checks, strict CSP)
│   ├── chat_server.py         # Lifecycle manager for llama-server (start, /health polling, logs, stop, busy-port lookup)
│   ├── guard.py               # Guard: llama-server socket watch, agent audit proxy, chat-template check, hash-chained log
│   ├── guard_run.py           # Runs llama-server behind the guard for serve.sh / serve.ps1: private port + hidden --api-key, audit address on PORT, network/model checks (guard.Follow), one log line per request
│   ├── guard_rules.json       # The guard's rules (regex + examples it must catch and must not)
│   ├── compare.py             # Side-by-side multi-model prompt benchmark runner via chat_server
│   ├── detect_tools.py        # Read-only detector for Ollama, llama.cpp, LM Studio, Unsloth (Probe abstraction)
│   ├── gguf.py                # Read-only GGUF binary header parser and KV cache memory estimator
│   ├── llama_install.py       # Official ggml-org/llama.cpp release installer/updater into bin/
│   ├── local_models.py        # Safe models/ scanner, projector pairing, and constrained model deletion
│   ├── router.py              # llama-server router mode preset INI writer (.launchpad-models.ini)
│   ├── clients.py             # Config snippets for OpenAI-API clients, Open WebUI, Continue, and aider
│   └── models.catalog         # Curated pipe-delimited catalog of public GGUF models
├── ui/                        # Single-file vanilla HTML/CSS/JS interfaces (no build step, no external CDNs)
│   ├── _shared/               # THE source of the common look and code: design.css, core.js, history.js (tasks, translation), header-app.html, header-solo.html. Pages hold marker-delimited copies; edit here, then run python tools/ui_sync.py
│   ├── barometer/index.html   # Barometer page (/barometer): tabs, labels, Refresh now, download via the setup flow
│   ├── setup/index.html       # Setup, model radar, installed tools, My models, Compare, Router, Chat launcher
│   ├── guard/index.html       # Guard page (/guard): verdict, clients, log/block mode, connections, agent activity, runs started elsewhere (terminal), events, log export
│   ├── tasks/index.html       # Summarize, Explain code, Rewrite UI with file drop and browser history
│   └── translation/index.html # Translation UI with vous/tu switch and browser history
├── scripts/                   # Platform launchers and dev scripts (must maintain cross-OS parity)
│   ├── win/                   # Windows .bat, serve.ps1, dev-setup.ps1
│   ├── unix/                  # Linux/macOS .sh launchers
│   └── mac/                   # Double-clickable macOS .command wrappers (mode 100755)
├── dev/                       # The ledger that survives sessions: backlog.md (what was found, open/done), decisions.md (owner decisions, binding), README.md
├── tools/ui_sync.py           # Copies ui/_shared/ into the five pages between LP-SHARED markers (--check fails on drift)
├── tools/docs-media/          # Real-program screenshot/GIF/video capture & manifest validation (capture.py)
├── data/hf_history/           # Radar historical snapshots (snapshots/, latest.json, previous.json, history.jsonl)
├── models/                    # Target directory for downloaded .gguf models (git-ignored)
└── tests/                     # Offline test suite, AST source audit, harness checks, fakes, and JS harnesses
    ├── run.py                 # Canonical test runner on every OS and CI (isolates state, models, radar, proxies)
    ├── conftest.py            # Pytest safety net reusing run.isolate_user_state()
    ├── fakes.py               # FakeProbe virtual machine for cross-OS testing without executing host tools
    ├── fake_llama_server.py   # Real localhost subprocess stand-in for llama-server
    ├── page_harness.js        # Node fake-DOM scenario harness for ui/setup/index.html
    ├── subpages_harness.js    # Node fake-DOM scenario harness for ui/tasks/index.html & ui/translation/index.html
    ├── guard_harness.js       # Node fake-DOM scenario harness for ui/guard/index.html
    ├── barometer_harness.js   # Node fake-DOM scenario harness for ui/barometer/index.html (snapshot from tests/barometer_fixture.py)
    ├── browser_check.js       # Playwright Chromium layout/flow check for setup page (run via test_browser.py)
    ├── shared_check.js        # Playwright check: the five pages share accent, font, .btn.primary height and header markup
    ├── tasks_check.js         # Playwright Chromium check for ui/tasks/index.html
    ├── translation_check.js   # Playwright Chromium check for ui/translation/index.html
    ├── test_source_audit.py   # Static AST security and sandbox audit over utils/*.py
    ├── test_harness.py        # Mechanical enforcement of repo/TDD/launcher/CI invariants
    └── test_*.py              # Module, docs, and browser test suites (one test_<name>.py per utils/<name>.py)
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

### Testing & Verification
```bash
# Fast TDD inner loop (skips slow Playwright/launcher subprocess suites, buffers passing stdout)
python tests/run.py --fast --quiet

# Targeted test filter
python tests/run.py -k <pattern>

# Full suite (same runner CI uses)
python tests/run.py --quiet

# Only when you suspect a flaky test (not part of the normal flow)
python tests/run.py --repeat 5 --quiet

# Cross-OS persona simulation (mac, mac-intel, linux, linux-arm)
python tests/run.py --as mac --quiet

# Line + branch coverage of utils/ (requires coverage in .venv / Python)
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

### Environment Variable Overrides
- `LP_RAM_MB`, `LP_VRAM_MB`, `LP_GPU_USABLE`: Override detected RAM, VRAM, or GPU usability (`1`/`0`).
- `MODELS_DIR`, `STATE_FILE`, `LP_RADAR_DIR`: Override storage locations (pinned to temp dirs during tests).
- `LLAMA_SERVER`, `LLAMA_BENCH`, `PORT`, `EXTRA_ARGS`: Explicit binary paths, server port, and extra flags.
- `LP_ALLOW_LAN`: `1` allows a non-loopback `--host` in `EXTRA_ARGS` (refused otherwise, as are llama-server's own download flags).
- `LP_GUARD_LOG`: The guard's log file (pinned to a temp dir during tests).
- `LP_ALLOW_ANY_ARGS`: `1` turns off the `EXTRA_ARGS` allowlist (download flags and the `--host` rule still apply).
- `LP_GUARD_MODE`: `log` (default) or `block`: block tool calls that match an alert-level guard rule.
- `LP_GUARD`: `0` makes `serve.sh` / `serve.ps1` start llama-server without `utils/guard_run.py` (default: guarded; the tests set `0` for the tests that read the plain command).
- `LP_BAROMETER_OLLAMA`: `0` stops the barometer's one read of ollama.com per refresh (the Ollama tab then says it is off).
- `LP_GUARD_LOG_CONTENT`: `1` keeps the first 2000 characters of each prompt and reply in the guard log's request lines (default: metadata only).

---

## 4b. CI and Dependency Hygiene

- **Read the failing step, not only the job name.** A job that died at `checkout`, `setup-*` or install says nothing about the tests (rule 13). Say which step failed and what that does and does not tell us.
- **Action pins are full commit SHAs with a version comment** (enforced for every action), **and all `actions/checkout` steps share one pin** (both enforced by `test_harness.TestRepoCanBeCheckedOutByCi`). Pins go stale: when CI logs a deprecation warning (for example a Node runtime), update the pin in the same change and read CI. `.github/dependabot.yml` opens weekly update PRs for the actions (guarded by `test_harness`); a Dependabot bump of `actions/checkout` will fail the allowlist guard until its sha256 support has been read from source.
- **Reproduce CI failures locally first** (`tests/run.py --as <persona>`, or the failing step's command against a scratch repo with the same git object format) and show the failure, then the fix passing (rule 1).
- **A green CI run proves only what was run.** Report it as "N jobs passed on commit X", name what was not run, and do not claim the suite catches every bug: for a new guard, show it red against the broken state and green against the fixed one.
- **A hardcoded allowlist in a guard test (such as `SHA256_CAPABLE_CHECKOUTS`) is a maintained fact.** When the pin moves, read the new release's source, then add its commit with a comment on what you verified.

## 5. Where the rest lives

- Test harness, doubles and isolation: [tests/README.md](tests/README.md). The security audit's rules are the docstrings
  of `tests/test_source_audit.py`.
- What is open and what the owner decided: [dev/backlog.md](dev/backlog.md) and [dev/decisions.md](dev/decisions.md) (rule 16).
- Before saying "done": the `pre-push` skill (`.claude/skills/pre-push`).
