# Backlog

One row per thing found. Open rows are work nobody has done; done rows stay as one line so the next session can see
the history without reading a PR. Format and rules: [README.md](README.md). Decisions: [decisions.md](decisions.md).

Status: `open`, `doing`, `done`, `wontfix`. Where: a path, plus a function or heading, never a line number.
Seeded 2026-12-11 from the UX simulation (four simulated users on the tree before PR #3) and two audits of the result
(a finding-by-finding re-check and a cold review of the whole diff). "Unverified" means nobody ran it on the real thing.

## Open

| ID | Status | What | Where | Found by | Ref |
| --- | --- | --- | --- | --- | --- |
| B-01 | open | Quotes in `EXTRA_ARGS` are not honoured: `serve.sh` splits the Python output on whitespace. | `scripts/unix/serve.sh` (EXTRA_ARGS handling) | UX simulation 2026-12-10, advanced user | |
| B-02 | open | `--host 127.0.0.2` (any loopback alias other than `127.0.0.1`) is refused as "lets other computers on your network use the model". | `utils/guard_run.py` (host_refusal), `utils/chat_server.py` (LOOPBACK_HOSTS) | UX simulation, advanced user | |
| B-03 | open | A `.gguf` dropped into `models/` cannot be started from the setup page: "Unknown model. Reload the page." | `utils/ui_server.py` (chat start route) | UX simulation, advanced user | |
| B-04 | open | "My models" mixes serve-all, compare and delete and has no "chat with this model" button. | `ui/setup/index.html` (My models section) | UX simulation, browser user | |
| B-05 | open | Tasks and Translation are not linked from the web UI and have no way back (served only by `serve --path`). The setup page names them only in the collapsed "Prefer the terminal?" block. | `ui/tasks/index.html`, `ui/translation/index.html`, `ui/_shared/header-solo.html` | UX simulation, browser user | |
| B-06 | open | Jargon is unexplained on screen (GGUF, quant, Guard, router and so on) for a new user. | `ui/setup/index.html` | UX simulation, new user and browser user | |
| B-07 | open | Muted text (`--text-3`) is 4.48:1 on the page background, just under 4.5:1. Recompute in both themes before changing. | `ui/_shared/design.css` (colour tokens) | UX simulation, browser user | |
| B-08 | open | About 12 terms and files to learn before a first reply, and `serve` now prints more Guard lines (mode, alerts), not fewer. | `docs/getting-started.md`, `utils/guard_run.py` | UX simulation, new user | |
| B-09 | open | The setup page does not stop its chat when its terminal closes or SIGTERM arrives (only Ctrl+C does). Whether llama-server and its key folder survive is unchecked. | `utils/ui_server.py` (serve, close) | UX simulation, docs check; deferred in D-05 | D-05 |
| B-10 | open | `serve` has no `MODEL=` variable and `UI=bogus` is silently ignored; neither is stated as a limit in the docs. | `scripts/unix/serve.sh`, `docs/guides/serve.md` | UX simulation, advanced user; deferred in D-05 | D-05 |
| B-11 | open | The guard log keeps a line only for a POST that llama-server answers; a GET or a refused request leaves none (the docs now say so). Decide whether refusals should be logged. | `utils/guard.py` (forward) | Traceability audit 2026-12-11 | |
| B-12 | open | Suspected, macOS only: address reuse may let the setup page or its guarded address bind over another program of the same user that listens on all interfaces. Not reproduced; needs a Mac. | `utils/guard.py` (AuditProxy.start), `utils/ui_server.py` (server_bind) | Diff review 2026-12-11 | |
| B-13 | open | The address-reuse tests read the socket option back; none exercises a real restart or a refused second listener. | `tests/test_guard.py`, `tests/test_ui_server.py` | Diff review 2026-12-11 | |
| B-14 | open | Two winget IDs in the repo: `ggml.llamacpp` (launcher, setup page) and `winget install llama.cpp` (dev setup). Which one winget accepts is unchecked. | `scripts/win/dev-setup.ps1`, `scripts/win/serve.ps1`, `utils/llama_install.py` | Traceability audit 2026-12-11 | |
| B-15 | open | The lsof warning says "Install lsof" although lsof is installed (the call failed for another reason). | `utils/guard.py` (connection check warning) | UX simulation, new user | |
| B-16 | open | "What changed" says "Every model in the latest sync was already in the one it is compared with" when there was no sync. | `ui/setup/index.html` (radar, "No new models") | UX simulation, browser user | |
| B-17 | open | Ready screen says the speed test was skipped because llama.cpp is not installed while llama-server is found (a build without `llama-bench`). | `ui/setup/index.html` (Ready screen), `utils/bench.py` | UX simulation, browser user | |
| B-18 | open | Red "too big for this computer" on the pre-selected "Let llama.cpp decide". Seen with fixture numbers only; unverified on a real machine. | `ui/setup/index.html` (model picker) | UX simulation, browser user | |
| B-19 | open | llama-server's command line carries `--host 127.0.0.1` twice (harmless). | `utils/chat_server.py` (command) | UX simulation, new user | |
| B-20 | open | Unverified against a real llama-server: the 503 body while a model loads, and the 401 on the private port. The "still loading" text relies on the first. | `ui/_shared/history.js` (describeChatError) | PR #3 review | |
| B-21 | open | Unverified on real systems: Windows console and `serve.ps1` (only text parity and CI), macOS focus rendering, Firefox and WebKit, real Windows High Contrast (Chromium emulation only). | `scripts/win/serve.ps1`, `ui/_shared/design.css` | PR #3 | |
| B-22 | open | Hugging Face answers 401 for a missing repo when no login is sent (read in huggingface_hub 2.7.0, `utils/_http.py`); live behaviour was not reproduced because the site is blocked in the sandbox. | `utils/hub.py` (failure_text) | Traceability audit 2026-12-11 | |
| B-23 | open | Small raw-report items, each unchecked on its own: `--list` writes `use=` to the state file; `hardware.py --print` shows a Windows comment; the Linux "Double-click" cell is empty; the hash canonical form is undocumented; `prompt_text` in the log is raw request JSON. Check each before fixing. | `utils/model_setup.py`, `utils/hardware.py`, `utils/guard.py` | UX simulation raw reports | |
| B-24 | open | `docs/goals-audit.md` cites `file:line` places taken on `b32982b`; many moved. It says so now. Replace the citations by function or heading names. | `docs/goals-audit.md` | Traceability audit 2026-12-11 | |
| B-25 | open | `AGENTS.md` says "browser tests/docs-media"; the folder is `tools/docs-media/`. The wording is ambiguous. | `AGENTS.md` | UX simulation, docs check | |
| B-26 | open | The security gaps rated High and Medium (no sandbox, a 3-second poll, one PID watched, no isolation advice, Windows console close) are tracked in the goals audit, rows 3.1 to 3.12. Work from there. | `docs/goals-audit.md` (Gaps table) | Goals audit 2026-12-10 | |
| B-71 | open | The "ask before running" mode (`LP_GUARD_MODE=ask`) is not built (today `ask` reads as `log`). It needs: a way for the Guard page to answer the setup page (Allow and Block buttons, sent with the page token); a time limit after which the call is blocked, never passed on; a way to keep a streaming client waiting, or to answer with a blocked message and offer a retry; and a log record of each decision with who answered and when. | `utils/guard.py` (MODES, AuditProxy), `ui/guard/index.html` | Security audit 2026-12-06 (second pass, row B) |  |

## Done in PR #3

| ID | Status | What | Where | Found by | Ref |
| --- | --- | --- | --- | --- | --- |
| B-30 | done | Docs say a program running as you can read the Guard's key and skip the Guard; the guarded address is the chat port + 1; `serve` no longer says "only the guard holds its key". | `docs/guides/security.md`, `README.md`, `utils/guard_run.py` | UX simulation, advanced user | PR #3, D-01 |
| B-31 | done | Quick restart: a port in TIME_WAIT no longer fails with "Port already in use" (address reuse off only on Windows, decided at bind time). Linux only was run. | `utils/guard.py` (server_bind), `utils/ui_server.py` (server_bind) | UX simulation, advanced user | PR #3 |
| B-32 | done | A missing llama.cpp points at the setup page's Install button with the right launcher; the dead "README step 1" is gone, and so is "See the README for install steps". | `utils/term.py` (install_llama_line), `scripts/unix/serve.sh`, `ui/setup/index.html` | UX simulation, new user | PR #3 |
| B-33 | done | Network failures are named: a proxy refusal reads as network, not "private or gated"; 401 reads like 404; the reason reaches the wizard, setup page, radar and barometer; exception text is printable ASCII and capped. | `utils/hub.py` (failure_text, last_failure), `utils/downloads.py` | UX simulation, new user; audits | PR #3 |
| B-34 | done | `serve` and the setup page print `Guard mode: <mode> (<source>)`; `serve` prints `Guard alert:` and `Guard warning:` lines once per text, with a final flush and a bounded memory. | `utils/guard_run.py` (Announcer), `utils/guard.py` (mode_choice) | UX simulation, advanced user | PR #3, D-04 |
| B-35 | done | Ready screen: Start chatting comes first and says how the chat stops. | `ui/setup/index.html` (Ready screen) | UX simulation, browser user | PR #3 |
| B-36 | done | Offline radar and barometer no longer contradict themselves ("Synced", "saved results" and "no saved scan" at once; the error shown twice). | `utils/hf_radar.py`, `ui/barometer/index.html`, `ui/setup/index.html` | UX simulation, browser user | PR #3 |
| B-37 | done | Tasks and Translation show readable chat errors ("still loading") instead of raw 503 JSON. | `ui/_shared/history.js` (describeChatError) | UX simulation, browser user | PR #3 |
| B-38 | done | Translation composer: no clipping at 1280, 700, 390 and 660 px, a labelled Settings button on small screens, the swap button keeps its width. | `ui/translation/index.html` | UX simulation, browser user | PR #3 |
| B-39 | done | Keyboard focus ring on every interactive element, not clipped in the nav, and an outline for fields in forced-colours mode. | `ui/_shared/design.css` | UX simulation, browser user; diff review | PR #3 |
| B-40 | done | `docs/reference.md` lists every setting `utils/` reads (14 added) and a test fails when one is missing; `LP_ALLOW_ANY_ARGS` says it still refuses `--api-key`. | `docs/reference.md`, `tests/test_docs.py` | UX simulation, docs check | PR #3 |
| B-41 | done | The page token is documented as protecting against other web pages, not local programs; the serve guide explains the Guard on `PORT`; the log claim is "a line per answered POST". | `docs/guides/security.md`, `docs/guides/serve.md`, `docs/setup-page.md` | Traceability audit 2026-12-11 | PR #3, D-02 |
