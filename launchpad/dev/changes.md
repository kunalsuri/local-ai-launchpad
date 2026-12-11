# Changes that move things

One entry per change that moves files, renames something users type, or changes a launcher (AGENTS.md rule 16). Newest
last. Each entry says what changed, why, what was run to prove it, and what was not run. The pre-alpha rule: nothing here is
a promise to users; when the project is released, that version becomes the base and this file starts again.

Format: `## C-nn: title`, then `Date:`, `Decision:` (a `D-nn`, or none), `What:`, `Why:`, `Proof:`, `Not run:`.

## C-01: The project runs on its own Python (D-08)
Date: 2026-12-11
Decision: D-08
What: new `launchpad/scripts/lib/bootstrap.bat`, `bootstrap.sh`, `venv_check.py`. Every launcher (`model-setup`, `radar`,
`detect-tools`, `serve`, and `dev-setup.ps1`) calls it and runs `.venv`'s Python. `.python/` is git-ignored. CI installs
uv (`astral-sh/setup-uv`, pinned) for the jobs that run launchers.
Why: the owner wants the project self-contained and never on a system Python. `uv` is required, not downloaded.
Proof: ran the bootstrap for real on Windows from a missing `.venv`: first start 17 s, later start 0.6 s, a `.venv`
built from a system Python was rejected and rebuilt, no `uv` gave the install hint. `TestProjectOwnPython`,
`TestBootstrapBat` pass. `TestBootstrapSh` was exercised by hand in Git Bash with a fake uv.
Not run: `TestBootstrapSh` on a POSIX machine, the first CI run with setup-uv (B-77). My first test run repointed the
Windows registry entry `Astral/CPython3.14.4` at the project folder; it was restored by hand and `--no-bin --no-registry`
were added so a clean run leaves the system alone.

## C-02: The agent harness is cleaned up
Date: 2026-12-11
Decision: none (follows the 2026-12-11 recon of Anthropic's and Google's guidance on agent harnesses)
What: `AGENTS.md` goes from 230 to about 150 lines: the 100-line file tree moved to `launchpad/dev/layout.md` (the drift test
`test_docs.TestAgentGuide` reads it there, as strict as before) and section 2 is a short map. New rule 17 (never pass a
gate by weakening it). Path-scoped rules in `.claude/rules/` (`launchers.md`, `utils.md`, `ui-and-tests.md`). A
`PreToolUse` hook, `.claude/hooks/pre_push_gate.py`, blocks `git push` unless `launchpad/tests/run.py --fast --quiet` passes.
`.mypy_cache/` is git-ignored (it broke the layout test). The bootstrap tests were split into two classes, one for bash
and one for cmd.exe, each with one class-level skip, so the skip cap in `test_skips_are_few_and_explained` moves from 4 to
6 (two platform classes) instead of growing per method.
Why: the sources say the always-loaded file should stay short, hard rules belong in hooks and tests, and a failure should
patch the harness (a test, a rule line). Rule 17 closes the gap that nothing forbade deleting a failing test.
Proof: `launchpad/tests/run.py --fast --quiet` on Windows: 1394 tests, OK, 9 skipped (all platform or tool skips), 498 s. An earlier
run of the same suite had one failure (AGENTS.md named `launchpad/dev/changes.md` before it existed); fixed by creating it, not by
touching the test. The fast suite is too slow to be a casual gate (about 8 minutes): the push hook allows 15.
Not run: the hook was not run against a real `git push` (it would push).

## C-03: `serve` is one Python program (D-09 step 1)
Date: 2026-12-11
Decision: D-09
What: new `launchpad/utils/serve.py` (stdlib only) replaces scripts/unix/serve.sh (287 lines of logic) and its PowerShell twin
(328 lines), which were the same program twice. It reuses the existing building blocks instead of copying them:
`chat_server.unsafe_extra` (EXTRA_ARGS), `hardware.find_llama_server`, `local_models.scan` and `projector_for` (split
models, projectors), `model_setup.profile_args` and `weekly_prompt`, `guard_run.main`. The arrow-key menu is `msvcrt` on
Windows and `termios` elsewhere; without a terminal it reads one number per line from stdin, as before. the old
serve.sh and serve.bat became 5-line wrappers around the bootstrap (and are folded into `launchpad` by C-04). The PowerShell twin is deleted.
Behaviour changes, on purpose: (1) `KILL_EXISTING` is gone. Stopping every `llama-server` by name needs `pkill` or
`taskkill`, which the source audit does not allow and `chat_server` deliberately never does; a busy port is named by the
guard and you decide. Removed from `launchpad/docs/reference.md` and `launchpad/docs/guides/serve.md`. (2) The model list now sorts by name
ignoring case and comes from `local_models.scan`, the same list the setup page shows. (3) `localhost` joins the audited
hosts (the address `serve` prints and opens; it connects to 127.0.0.1 only); `launchpad/docs/guides/security.md` names it.
Audit: `test_source_audit` allows `serve.py` exactly one process start, `[server] + args`, and its own test
(`test_serve_starts_only_the_llama_server_it_found_and_writes_nothing`) forbids files, kill programs and sockets.
Tests: `launchpad/tests/test_serve.py` (keys, menu, host rule, model list, numbered choice) is new. `TestServeMenuSplitModels` now
runs `launchpad/utils/serve.py` end to end with the same stand-in llama-server and every assertion it had (split models, mmproj,
EXTRA_ARGS refusals, guard on and off, saved settings, interfaces). Removed because their subject no longer exists:
the tests of the old serve.sh's no-Python exit and cursor-restoring trap (Python is now the bootstrap's job, covered by
`TestBootstrapBat` and `TestProjectOwnPython`), the text checks of the two old scripts, and the PowerShell
launcher test. Added: a wrapper-size check and a check that the PowerShell twin is gone. Rewritten, not loosened:
`test_a_missing_llama_server_points_at_the_setup_page` now runs on Windows too.
Mistake and repair: a bulk text replace I wrote in PowerShell collapsed a one-pair list and replaced single letters in six
files. Four were restored with `git checkout`; `launchpad/tests/test_docs.py` (which had uncommitted work) was repaired line by line
against `HEAD` and the eight changed lines re-applied, and `git diff` shows only the intended edits.
Proof: `launchpad/tests/run.py --fast --quiet`: 1404 tests, 475 s, 2 failures: the change log named the deleted script in
backticks (`TestClaims`) and `serve` was not placed in a layer (`TestImportLayers`; now in the app layer). Both fixed in
code and text, not in the tests; `-k TestImportLayers -k test_docs` then passed (103 tests).
Not run: the macOS and Linux arrow-key path (`termios`) and `--as` personas; the real Windows console menu (msvcrt) was
not driven by hand, only its key decoder is tested.

## C-04: One front door, `launchpad` (D-09 step 2)
Date: 2026-12-11
Decision: D-09
What: `launchpad.bat`, `launchpad.sh` and `launchpad.command` are the only launchers. With no word they open the setup
page as before; the words `serve`, `setup` (the terminal wizard), `radar` and `detect` run the other programs. Deleted
(12 files, no compatibility, pre-alpha): model-setup, radar, detect-tools and serve in `scripts/win` (.bat), `scripts/unix`
(.sh) and `scripts/mac` (.command). The launcher runs the bootstrap once and starts the Python module; cmd.exe cannot
shift `%*`, so on Windows the words after the first are passed as `%2` to `%9`. `ui_server.launcher(system, word)` and
`term.launchpad_launcher(system, word)` build the commands every message and the setup page show (for example
`./launchpad.sh radar --download "o/m"`). The setup page lost its "double-click serve.command" tip because
that file no longer exists (`launchpad/tests/page_harness.js` now asserts the tip is absent: its reason is this entry).
Why: a new user sees one thing to open; a command to add is a word in a table, not three files that must stay in sync.
Docs, README, `launchpad/tools/docs-media` and the ledger were updated to the new commands.
Tests changed because their subject changed: `TestLaunchers` (one stem), the mac exit-status test (now checks that
`launchpad.command` is a bare `exec` with `"$@"`), `test_launchers_really_pass_the_status_through` (now runs every word,
six commands), the README test, and the `test_ui_server` / `test_hf_radar` command strings.
Proof: `launchpad/tests/run.py --fast --quiet`: 1404 tests, 467 s, 1 failure: `test_full_wizard_then_rerun` still looked for the text
serve.sh in the wizard output. I fixed the needle (it now looks for the launcher word and `serve`) and the targeted rerun
passed. The next full fast run is the one that ends step 3.
Not run: `launchpad.sh` was only syntax-checked (`bash -n`); its dispatch (including the `set -- --ui` branch) has not been
executed on macOS or Linux, because on Windows the status test runs `launchpad.bat` only. Also not run:
`launchpad.bat` with more than eight arguments after the word.

## C-05: Internals move into `launchpad/` (D-09 step 3)
Date: 2026-12-11
Decision: D-09
What: `utils`, `ui`, `tests`, `tools`, `docs`, `dev`, `scripts/lib`, the Windows developer setup (now `launchpad/scripts/dev-setup.ps1`),
`requirements.txt`, `package.json`, `package-lock.json` and `pytest.ini` moved into `launchpad/` with `git mv`. The three launchers moved
to the repository root; `scripts/` is gone. The root keeps the launchers, README, AGENTS, CLAUDE, CONTRIBUTING, SECURITY, LICENSE,
NOTICE, `models/`, `.github/`, `.claude/` and the run-time folders. Rules that came out of it: in `utils/` the constant `ROOT`
is now the repository (`parents[2]`: models, bin and state live there), while code-relative files (UI pages, `models.catalog`)
use the module's own folder; in tests `ROOT` stays `launchpad/` and `REPO` is the repository; documents write paths from the
repository root (`launchpad/utils/serve.py`), so entries C-01 to C-04 now carry rewritten paths. The bootstrap finds the
repository three levels above `launchpad/scripts/lib`. The push hook is started through `$CLAUDE_PROJECT_DIR`, because a
relative hook path failed whenever a shell had moved into a sub-folder. A scripted rewrite (dry run first) did the
paths in the documents; link targets were re-aimed by a second script that computes them from the old and new location.
Hand-fixed afterwards: `ci.yml` (npm in `launchpad/`), `.gitignore`, `pytest.ini`, `dev-setup.ps1`, `capture.py`, `.claude/rules`.
Why: D-09, the restaurant front. A new user sees three launchers and a README.
Mistakes on the way, kept so nobody repeats them: a bulk replace with a one-element PowerShell array replaced every `p` in
`launchpad/package.json` (found by `test_release`, restored from HEAD byte for byte); an earlier one corrupted six files (C-03).
Use the Edit tool or single `.Replace` calls, never a list of pairs in PowerShell.
Tests changed because their subject moved: the paths in `test_docs`, `test_harness`, `test_release`, `test_guard` (a child process
imported `guard` from `ROOT / "utils"`), and `test_hf_radar` (it pins the platform for the command it prints, now also `platform.system`).
No test was deleted, skipped or loosened.
Proof: `launchpad/tests/run.py --fast --quiet`: 1404 tests, 489 s, all passed. `--as linux --fast`: 1404 tests, 1 failure from this
change (the hf_radar one above, fixed and rerun green) and 3 that fail the same way in a copy of the pre-move tree (B-79).
Not run: `--as mac`, `--as mac-intel`, `--as linux-arm`; the slow suites (browser, launcher subprocess ones beyond `--fast`);
CI on this layout (first run reads `setup-uv` and the `launchpad/` working directories); `launchpad.sh` and `launchpad.command`
on a real macOS or Linux; the POSIX bootstrap tests (they skip on Windows); the push hook against a real push.

## C-06: Engines and the lab (D-10 step 1)
Date: 2026-12-11
Decision: D-10
What: new folders `launchpad/engines/` (the contract in its README, `engine_server.py` shared by every engine, `_template/`, and
`ocria/`: OCRia-nano through LiteParse 2.23.3, `--pull`, `--port`, `--file`), `launchpad/lab/` (README only) and
`models/engines/` (README only; its contents are git-ignored). New module `launchpad/utils/engines.py` (reads manifests, lists
engines, builds their command lines; starts nothing). New tests `test_engines.py`, `test_engine_server.py`, `test_engine_ocria.py`
(LiteParse is never imported: a fake parser stands in). `.gitignore` ignores `.engines/` and the contents of `models/engines/`.
AGENTS.md section 2 lists the two folders and now links the three `.claude/rules` files, saying that other agents read them
by hand and that CI is their gate.
Why: D-10. The owner wants to try models llama.cpp does not run (OCR first) without changing `utils/`.
Tests changed, each made stricter, none loosened: `test_harness.TestSourcesCompileCleanly` now also compiles and scans
`launchpad/engines/` and `launchpad/lab/`; `test_source_audit` has a new rule that `engines.py` only reads; `test_docs.GUIDES`
now link-checks the engines and lab READMEs.
Proof: `launchpad/tests/run.py --quiet`: 1474 tests in about 9 minutes, all passed, 16 skipped (Playwright and the POSIX
bootstrap tests, as before). The first full run caught `engines` missing from `TestImportLayers.LAYERS` (placed in
"domain": it imports only `term`, and serve will use it) and a path in this entry. A second full run started at the same
time as another failed once in `test_the_model_starts_behind_the_guard_unless_it_is_turned_off` (two suites, one
port); alone it passes. Earlier: `run.py -k test_engine -k test_docs -k test_source_audit -k TestSourcesCompileCleanly -k TestEveryModuleHasTests -k TestPythonMinimum`:
192 tests passed; the same set without the last two under `--as mac`, `mac-intel`, `linux` and `linux-arm`: 178 passed each.
`engines.py --list` and `--check` on the real folders: exit 0; `launchpad/engines/ocria/server.py --file README.md`: refused in words, exit 1.
Real run (Windows x64): the engine was set up with the README's commands and read a rendered invoice from PNG, JPEG and
an image-only PDF, by `--file` and over HTTP; it found that LiteParse's Markdown drops the title (B-86), so each page now
carries its plain text too (test first: `test_each_page_keeps_its_plain_text_because_the_markdown_can_drop_lines`).
Not run: the full suite under the four personas (only the subset above); `--cov --min 85`; the engine on macOS and Linux
(B-83); CI.

## C-07: The built-in model list is two models with their licences (D-11, B-87)
Date: 2026-12-11
Decision: D-11
What: `launchpad/utils/models.catalog` has a new field, `licence` (between tags and note), and holds Qwen3 1.7B and 4B
only. A catalog in the old six-field format (also one given with `CATALOG`) is refused with the line and the format. The
13 models it held are now `launchpad/tests/fixtures/catalog_13.catalog`, with their licences. The setup page's cards, its
"Also good" list and `model-setup` show the licence; the README's licence table lists the two models.
Tests changed, with the reason: `TestRecommend` and `test_catalog_verdicts_for_dense_models_do_not_move` test the ranking,
not the shipped list, so they read the 13-model fixture through `CATALOG` (same rows, same expectations, nothing
loosened). `test_catalog_is_well_formed` became `test_the_fixture_catalog_is_well_formed` (13 rows, each with a licence)
plus `TestShippedCatalog`, which pins the owner's two models and checks every use still has one. New:
`TestLicence`, `test_a_card_carries_the_licence_and_where_to_read_it`, a page-harness scenario for the card, and
`test_the_license_section_separates_this_code_from_what_it_fetches_and_lists_each` for the README.
Why: the owner asked for a short list and for every offered model to show its licence; one of the 13 (Qwen2.5-Coder-3B)
is research-only.
Proof: each new test failed first for the missing field or text. `launchpad/tests/run.py --quiet`: 1482 tests, all passed,
16 skipped (Playwright and the POSIX bootstrap tests, as before). `-k test_model_setup -k test_ui_server -k test_docs -k
test_engine` under `--as mac`, `mac-intel`, `linux`, `linux-arm`: 485 passed each. `model_setup.py --list` printed
`Licence: apache-2.0` under both models.
Not run: the full suite under the personas; `--cov --min 85`; the page in a real browser (only the Node harness); CI.

## C-08: The OCR page, served by the OCR engine (D-10 step 3, B-82)
Date: 2026-12-11
Decision: D-10
What: new page `launchpad/ui/ocr/index.html` (drop a PDF or a picture, get Markdown and plain text, Copy, Save). The OCR
engine serves it at `GET /`: `engine_server.make_server` takes an optional `page`, sent with a fresh script nonce and
the setup page's policy (`connect-src 'self'`, `frame-ancestors 'none'`); `engine.json` gains `api.page`. `ui_sync.py`
knows the sixth page (header-solo). New tests: `TestEnginePage` and `TestRun` (engine_server), the page and manifest
tests in `test_engine_ocria.py`, `test_harness.TestSharedUiIsInSync.test_every_page_folder_is_synced`,
`ocr_harness.js` (15 scenarios, `TestPageScript.test_ocr_page_scenarios`) and `ocr_check.js` (`test_browser.TestOcrPage`,
real Chromium against the real engine server with a fake parser). New guide `launchpad/docs/guides/ocr.md`.
Tests changed, with the reason: `shared_check.js` now measures six pages, and its test was renamed from
`test_the_five_pages_share_...` to `test_the_six_pages_share_...` (same checks, one more page); the marker list in
`test_every_page_carries_the_shared_markers` gained `ocr`. Nothing was loosened.
Why: the owner asked for an OCR interface. Serving the page from the engine keeps the engine's refusal of every other
web page as it is (B-82 asked how a llama-server page would reach the engine; this avoids the question rather than
opening CORS).
Proof: the new engine tests failed first (`make_server() got an unexpected keyword argument 'page'`, no `PAGE`, no
`api.page`). The harness was run against a copy of the page with three faults put in (the file not sent as the body, no
"model ready" check, the text view showing Markdown) and failed five scenarios. Results of the full runs: see the PR.
Not run: the page with LiteParse and the real model (B-89); Firefox and Safari; Windows and macOS locally (CI only).

## C-09: The OCR page moves to the setup page, which starts and stops the engine (D-12, B-90)
Date: 2026-12-11
Decision: D-12
What: the setup server serves `/ocr` (nonce policy, no token in the page) and `GET /api/ocr`, `POST /api/ocr/start`,
`/api/ocr/stop`, `/api/ocr/read` (token, Host and Origin checked, raw body read before any refusal, 32 MB cap). New
`launchpad/utils/ocr_engine.py` (OcrEngine) runs the engine. Every app page's header gains an OCR tab
(`launchpad/ui/_shared/header-app.html`; the OCR page moves from header-solo to header-app in `ui_sync.py`). The OCR page
gains an engine panel: state, Start OCR model, Stop OCR model, Check again, the setup commands, the licence, the engine's
output. The engine no longer serves a page: `launchpad/engines/engine_server.py`, `launchpad/engines/ocria/server.py`, `launchpad/engines/ocria/engine.json`
and their tests are back to their state before C-08. New tests: `test_ocr_engine.py` with `launchpad/tests/fake_ocr_engine.py`,
`test_ui_server.TestOcrApi`, `ocr_e2e_check.js` (`test_browser.TestOcrEndToEnd`), and the audit test
`test_ocr_engine_runs_only_the_engine_with_its_own_python_and_talks_only_to_it`; `ocr_harness.js` grows to 38 scenarios and
`ocr_check.js` uses stand-in answers.
Tests changed, with the reason: removed `test_engine_server.TestEnginePage`, `TestRun.test_an_engine_with_a_page_says_which_address_to_open`,
and `test_engine_ocria`'s two page tests, all added by C-08 for the engine-served page, which no longer exists; against the
branch C-08 started from, no test is removed. `test_browser.TestOcrPage`'s test was renamed (`test_ocr_page_in_a_real_browser`) because it now runs the page against
stand-ins instead of the engine server. The source audit's allowlists gain `ocr_engine` (it imports `engines`, uses `http.client`
for 127.0.0.1 only, and starts one program: the engine's Python); a new test pins each of those. Nothing was loosened.
Why: the owner asked for an OCR tab on the main page with its own start and stop (D-12).
Proof: as reported by the agents that wrote them, not re-run afterwards: the new server tests failed first, and all 38
harness scenarios failed against the C-08 page. Checked directly: `ocr_e2e_check.js` failed with a wrong token put in and passed with it restored. Results of the
full runs: see the PR.
Found by CI on the first push and fixed: (1) on Windows, `ocr_engine.shown` kept backslashes when asked for the macOS and
Linux steps (three `TestStatus` tests red on `windows-latest`); paths are now written with `/` first. (2) On macOS, the
fake engine and `launchpad/engines/engine_server.py` called `socket.getfqdn()` in `HTTPServer.server_bind`, so the fake
never listened within a test's 15 s (nine tests red on `macos-latest`); both now only bind, as `ui_server.Server`,
`chat_server` and `fake_llama_server.py` already did. New tests `TestEngineServer.test_binds_without_a_host_name_lookup`
and `TestFakeEngine.test_the_fake_binds_without_a_host_name_lookup` failed first with "getfqdn called". (3) Then on macOS
the engine was given a port that `chat_server.port_in_use` calls free (it binds with SO_REUSEADDR, as llama-server does)
but the engine, binding without it, could not take: a port in TIME_WAIT. `ocr_engine` now also asks
`chat_server.held_for_a_strict_bind`. `TestStartStop.test_a_port_in_time_wait_is_not_chosen` failed first on Linux
(the engine got the TIME_WAIT port) with a listener set up so Linux behaves as macOS does; `test_chat_server.TestStrictBind`
pins the new check. The same gap would have met a user who stops and starts the OCR model again soon after a read.
Not run: LiteParse and the real model through the tab (B-89); Windows and macOS locally (CI only); Firefox and Safari;
stopping a real engine on Windows (B-92).

## C-10: External apps, Open WebUI first (D-13)
Date: 2026-12-11
Decision: D-13
What: new folder `launchpad/external-apps/` (README with the `app.json` fields, and `open-webui/` with its `app.json` and README),
new module `launchpad/utils/external_apps.py` (registry, install, start and stop), new installer
`launchpad/scripts/lib/app_install.py` (the only code besides the bootstrap that names `uv`), `launchpad app install|start|list`,
an Open WebUI card on the setup page, a Guard key per app (requests named `open-webui`), the setting `LP_APPS_DIR`, and
`.external-apps/` (git-ignored). New user guide `launchpad/docs/guides/external-apps.md`; `other-programs.md`, `security.md`,
`reference.md`, AGENTS.md and `launchpad/dev/layout.md` updated.
Why: D-13. The owner wants the launchpad to install, start and open apps that use the model, starting with Open WebUI.
Tests changed, each with its reason (nothing deleted or skipped):
- New: `test_external_apps.py` (the recipe contract, the start environment, install, start and stop, the CLI, and the
  installer against a fake `uv`), `TestExternalApps` in `test_ui_server.py`, Guard naming tests in `test_guard.py` and
  `test_guard_run.py`, Open WebUI scenarios in `page_harness.js` and `guard_harness.js`, and the `app` word in the
  launcher tests.
- `test_source_audit`, approved by the owner as D-13 rule 3:
  - `external_apps.py` joins the modules that may start a program (2 `subprocess.run` calls), and the docstring now names
    the installer and the app.
  - A new rule pins exactly what it starts: the installer, its `--probe`, and the app from its environment. It writes no
    file, and names no address but 127.0.0.1.
  - `engines` and `external_apps` were added to the allowed local imports.
- `TestImportLayers`: `external_apps` is placed in "domain".
- `TestSuiteLeavesTheProjectAlone` and `run.py`: `LP_APPS_DIR` is isolated like the other storage settings (stricter).
- `TestPythonMinimum`, approved by the owner on 2026-12-11: a line naming Open WebUI may name the older Python that app
  needs, but only when it also states the project's own 3.14.
- `test_every_activity_entry_names_its_client`: `open-webui` is now a known client (D-13 rule 6). A made-up name is
  still kept as "other".
Proof:
- Each new test failed first: the missing module, the missing launcher word, `client_of`'s missing argument, the
  unnamed client on the Guard page, the missing routes, and `LP_APPS_DIR` not isolated.
- `launchpad/tests/run.py --quiet` (Windows host): 1538 tests passed, 16 skipped (Playwright and the POSIX bootstrap
  tests, as before).
- The page harness passed 90 of 90 scenarios.
- The new audit rule fails four broken copies of `external_apps.py`: one with a shell, one starting a third program,
  one with a remote URL, one writing a file.
- `external_apps.py list --check` on the shipped recipe: exit 0.
- The Open WebUI facts in the recipe and README were read in its v0.14.0 source (env.py, config.py,
  models/config.py, main.py, routers/retrieval.py, retrieval/utils.py, and the package's serve command).

Security fix before the PR: an automated review of the first push found that the recipe ran Open WebUI with its login
off (`WEBUI_AUTH=False`). Its v0.14.0 source answers every web origin (`CORS_ALLOW_ORIGIN` defaults to `*`, config.py)
and has no Host check, so any web page could have driven it, admin features that run Python included. The owner chose
to keep login on:
- `start_env` sets `WEBUI_AUTH=True`, `ENABLE_SIGNUP=False`, its own address as the only CORS origin, and the one
  account (`WEBUI_ADMIN_EMAIL` and `_PASSWORD`, env.py and main.py). These are set after the recipe, so no recipe can
  loosen them.
- The installer writes `admin`, a random password.
- `POST /api/apps/credentials` (needs the token) lets the card's **Copy password** copy it. It is never shown and never
  in `GET /api/apps`.
- Test first: `test_login_is_always_on_whatever_the_recipe_says`, the credentials tests, and a page-harness scenario.
- The audit rule now also allows `http://localhost:<port>`, the CORS origin.

Not run:
- The real install of Open WebUI (the owner chose not to; B-96).
- macOS and Linux for real (CI only).
- The card in a real browser (Node harness only).
- The four personas and coverage were still running when this entry was written (see the PR).
