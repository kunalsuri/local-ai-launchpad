# Tests

Entry point for agents: [AGENTS.md](../../AGENTS.md). What to run before you say "done": the
[pre-push skill](../../.agents/skills/pre-push/SKILL.md).

One command, same on Windows, macOS, Linux and in CI (standard library only):

```
python launchpad/tests/run.py                 # everything
python launchpad/tests/run.py --fast --quiet  # fast TDD loop (skips slow browser/launcher suites, buffers passing output)
python launchpad/tests/run.py -k ollama       # tests whose full id contains "ollama"
python launchpad/tests/run.py -k TestLinks    # a class: -k matches the full test id (module.Class.method)
python launchpad/tests/run.py --repeat 5      # run the suite 5 times: any random failure fails (only to hunt a flaky test)
python launchpad/tests/run.py --shuffle s1    # another order, always the same for the same seed: finds a test that needs another one
python launchpad/tests/run.py --as mac        # pretend to be another machine: mac, mac-intel, linux, linux-arm
python launchpad/tests/run.py --list          # what would run
python launchpad/tests/run.py --cov --min 90  # line + branch coverage of utils/ (needs the packages in Coverage, below)
python launchpad/tests/run.py --jobs auto     # test classes in parallel processes (two per CPU, at most 8); also --jobs N
```

`python` is the project's own Python (`.venv/bin/python`, on Windows `.venv\Scripts\python.exe`, built by the first
launcher start); the runner refuses one older than 3.14 before running anything. `--jobs` keeps each class in one
process and prints one line per finished part (a failing part prints its whole output); it cannot be combined with
`--cov`. A passing run of the whole suite or of `--fast` on a checkout with nothing uncommitted or untracked records
the git tree it tested in `.git/launchpad-tested.json` (never committed); the push hook in `.claude/hooks/` reads it
and does not test that exact tree again.

`-k` matches the full test id (`module.Class.method`, for example `test_docs.TestLinks.test_slug_matches_github`), so a
module, a class or a method name each work. `pytest tests -q` also works with the packages in [Coverage](#coverage) (IDEs, `-x`). Exit code 0 = all passed,
1 = a test failed, 2 = nothing ran (zero tests is never a pass).

## A real llama-server

`test_real_llama_server.py` starts `serve` with a real llama-server, sends one chat through the Guard and stops it. To
run it (Linux), fetch llama.cpp and a tiny model into a folder outside the repository, then name both:

```
python launchpad/tools/real_llama.py /tmp/llama            # add --latest for the latest stable release
LP_REAL_LLAMA_SERVER=/tmp/llama/bin/llama-server LP_REAL_MODEL=/tmp/llama/models/stories260K-f32.gguf \
  python launchpad/tests/run.py -k test_real_llama_server
```

Without the two settings that test is skipped; with `LP_REQUIRE_REAL_LLAMA=1` it fails instead. CI runs it on ubuntu
with the build pinned in `launchpad/tests/fixtures/llama_pin.json`, and `.github/workflows/llama-latest.yml` runs it
every week with the latest stable release.

## What fails a test although its assertions pass

A test can be green while the program fails out of its sight. `run.py` (`WatchedResult`) makes these an error of the test
that ran, in every run on every OS (not under pytest):

- an exception in a background thread, in a finalizer, or in the handler of a local server (a client that went away is
  no fault);
- a TCP connection or a name lookup that leaves this computer. It is also refused, and it counts when the code swallows
  the error: use a stand-in on 127.0.0.1;
- an environment variable or a working folder left changed for the next test;
- a test that runs longer than `HANG_SECONDS`: the process ends and prints where every thread is.

The stand-in servers (`fake_*.py`) are programs of their own. Each one writes the same faults, and an exception that ends
it, to a file that `run.py` reads after each test (`faults.py`, `LP_TEST_FAULTS`). A new stand-in server calls
`faults.watch_program()` when it starts; a test fails if it does not. No other program is watched: not Node, not the
browser, not the project's own scripts when a test starts them.

A thread or a finalizer can be late, so a fault can be
put on the next test: the message says so. What a `setUpClass` leaves in the environment is reported at the end of the run. `test_harness.TestRunnerNoticesSilentFaults` shows
each one failing.

`--shuffle SEED` changes the order of the classes and of the tests in each. CI's persona jobs use the persona's name as the
seed, so four other orders run on every pull request, always the same four. With `--repeat`, each run has its own order.

## Inputs nobody thought of

An example test checks the case its author had in mind. Two files check rules for many made-up inputs, the same ones in
every run:

- `test_properties.py` states what holds for any input: a damaged model file is described with an error, a changed Hugging
  Face or GitHub answer is read or skipped, a tool call is found however the reply is cut up, any request to the setup page
  gets an answer. `props.py` makes the inputs from a fixed seed and makes a failing one small. It prints the seed, the
  case and the input.
- `test_network_faults.py` sends broken HTTP answers (cut off, not HTTP, no end) over a real local socket to every function
  that reads one. A patched function that raises `OSError` only shows what its author expected.

To look further than the fixed inputs, by hand:

```
LP_TEST_SEED=7 LP_TEST_CASES=20 python launchpad/tests/run.py -k test_properties
```

A failure found that way gets an example test in the module's own test file. Add a property where the program reads
something it did not write, and only a rule that is true for any input.

## Would a test notice?

Coverage says that a line ran, not that a test would fail if it were wrong. `launchpad/tools/mutate.py` breaks one line at
a time in a copy of the checkout, runs the tests that execute it and lists the changes no test noticed:

```
python launchpad/tools/mutate.py                    # the lines of launchpad/utils/ this branch changed
python launchpad/tools/mutate.py guard --sample 60  # 60 lines of one module, the same ones every time
```

Use it after a change in a module that guards something (`guard.py`, `hub.py`, `downloads.py`, `llama_install.py`). A change
that survives is a question: a missing test, a line nobody needs, or a change that means the same. So it is a report, not a
gate, and CI does not run it.

## Linter

CI's `audit` job runs ruff with only the F rules (unused or undefined names); no style rules, and nothing is reformatted.
The same command from the repository root, with uv (it fetches the pinned version):

```
uvx ruff==0.16.9 check --isolated --no-cache --target-version py314 --select F .
```

Keep `--no-cache`: a `.ruff_cache` folder in the root fails the layout test. To silence one finding, name its rule and
give the reason: `# noqa: F401  why`. When you change the version or the options, change them here and in `ci.yml`:
`test_harness.py` compares the two.

## Coverage

`--cov` needs the developer packages (pytest and coverage). A normal start does not install them. Run this once from the
repository root, after the first start has built `.venv`, and again if `.venv` is rebuilt or `requirements.txt` changes:

```
uv pip install --python .venv --require-hashes -r launchpad/requirements.txt
```

On Windows, `launchpad\scripts\dev-setup.ps1` runs it for you. `requirements.txt` is made from `launchpad/requirements.in`
with `uv pip compile --universal --python-version 3.14 --generate-hashes`: it pins every package with its hashes, and
`--require-hashes` refuses a file that does not match. Change `requirements.in`, then make `requirements.txt` again.

`--cov` also counts the Python processes that tests start (coverage's `patch = subprocess`), so it needs coverage 7.10 or
newer, as `requirements.txt` pins. Each process writes its own data file in a temporary folder; the combined result is
`launchpad/.coverage` (git-ignored). Not counted: a process started with an environment that lacks
`COVERAGE_PROCESS_CONFIG`, with `-S`, or with a Python that has no coverage; one that is killed (`SIGKILL`, or any
forced stop on Windows) or leaves through `os._exit`; and a copy of `utils/` run from another folder.

## How we work: test first

Every change, new feature or fix, goes through the same loop:

1. **Red.** Write the test that describes the behaviour. Run it. Watch it fail *for the right reason*.
   A test you never saw fail proves nothing.
2. **Green.** Write the least code that makes it pass.
3. **Refactor.** Clean up with the tests green.

A bug fix starts with a test that reproduces the bug (see `test_refused_post_with_a_body_is_answered_cleanly`).

`test_harness.py` enforces the rules mechanically: every `launchpad/utils/*.py` has a `launchpad/tests/test_<name>.py`, every `/api/...`
route is exercised by a test, every launcher exists for all three OSes, no source triggers a SyntaxWarning, skips need a
reason, CI runs on all three OSes, and, because the repo uses git's sha256 object format, CI's `actions/checkout` is a release that can fetch it (v4 cannot, so CI would fail before running any test). `test_source_audit.py` guards what the code may do (imports, programs, hosts, writes). `test_docs.py` checks the documentation:
links and anchors, every file named in backticks, the settings table, the layout tree in AGENTS.md and the claims
that were once wrong.

## The page scripts and the browser checks

Every script below is run by a Python test; none runs by itself. The `*_harness.js` scripts are in `launchpad/tests/pages/`
and need only Node. The `*_check.js` scripts are in `launchpad/tests/browser/` and need Playwright with Chromium (`npm ci && npx playwright install chromium`).

| Script | What it checks | Run by | Needs |
| --- | --- | --- | --- |
| `fake_dom.js` | Not a check: the fake browser the Node harnesses share (DOM built from the page's markup, fetch, virtual timers, script extraction, the scenario runner) | the Node harnesses below | Node |
| `fake_media.js` | Not a check: the fake microphone for the Node harnesses (`getUserMedia` with granted, denied, no-device and insecure outcomes, `AudioContext` with a device sample rate, worklet and script-processor frames, synthetic sources, PCM16 helpers). It runs its own scenarios when started | `test_ui_server.py`, `TestPageScript.test_fake_microphone_scenarios` | Node |
| `look_harness.js` | `launchpad/ui/_shared/core.js` with the real top bar: the design button, the theme button, `?design=` and `?theme=`, a reload, blocked storage, unknown names | `test_ui_server.py`, `TestPageScript.test_the_design_and_theme_switch_scenarios` | Node |
| `page_harness.js` | The setup page's real script under a fake DOM, fetch, timers, clipboard and URL history: screens, polling, Back/Forward, focus. The fake DOM follows the real one where it matters (`append(null)` shows "null") | `test_ui_server.py`, `TestPageScript.test_scenarios` | Node |
| `decisions_harness.js` | The script of `launchpad/ui/decisions/` with a fake DOM and a fake `/v1/systemone` that answers llama.cpp's README example | `test_ui_server.py`, `TestPageScript.test_decisions_page_scenarios` | Node |
| `decisions_check.js` | `launchpad/ui/decisions/` in Chromium: the README answers drawn with bars, an error in words, layout at 390, 768 and 1280 px in light and dark | `test_browser.py`, `TestDecisionsPage` | Playwright |
| `subpages_harness.js` | The scripts of `launchpad/ui/tasks/` and `launchpad/ui/translation/` with a fake DOM, fetch and `localStorage` | `test_ui_server.py`, `TestPageScript.test_tasks_and_translation_scenarios` | Node |
| `guard_harness.js` | The Guard page's script: idle, clean, alerts (model text shown as text, never markup), the event filter, a check that could not run, the setup page gone, Check now with the page token, the one-line verdict, activity grouped by client, the log/block switch and the log export link | `test_ui_server.py`, `TestPageScript.test_guard_page_scenarios` | Node |
| `barometer_harness.js` | The New models page's script on a snapshot made by the real barometer (`barometer_fixture.py`), and its filters and sorts against `barometer.select` case by case | `test_ui_server.py`, `TestPageScript.test_barometer_page_scenarios` | Node |
| `ocr_harness.js` | The OCR page's script against a stand-in for `/api/state` and `/api/ocr*`: every engine state (not set up, idle, starting, running, stopping, stopped, failed with its log as text), Start and Stop with the token, model not installed, the setup page not answering, every read error in the server's words, pre-checks that send nothing, Stop waiting, views, Copy, Save, and no runaway polling | `test_ui_server.py`, `TestPageScript.test_ocr_page_scenarios` | Node |
| `blind_test_harness.js` | The Blind Test page's script against a stand-in for `/api/blind*`: the choice of models, the prompt limits, progress, stop, failures, no name before the vote, the four votes, the scoreboard and its clear question | `test_blind_test.py`, `TestPage.test_page_scenarios` | Node |
| `speech_harness.js` | The Speech lab page's script against a stand-in for `/api/whisper`, `/api/transcribe` and `/api/speech/*` and the fake microphone: each engine's card in every state, Start and Stop with the token, Record with both engines (parts of 16000 bytes in order, one in flight, device rates 48000 and 44100, worklet, script-processor fallback), the three microphone refusals, results as text, busy and failed engines, Stop sending the rest then finish, the queue warning, Copy, polling that stops | `test_ui_server.py`, `TestPageScript.test_speech_page_scenarios` | Node |
| `browser_check.js` | The real setup page and real server in Chromium at 360 / 768 / 1280 px, light and dark: no sideways scrolling, no script errors, no "null"/"undefined" on screen, no unnamed buttons, tap targets of at least 32 px on phones; choose, download, copy, browser history; Start the Model against the fake llama-server | `test_browser.py`, `TestBrowser.test_layout_rendering_and_flows_in_a_real_browser` and `test_start_chatting_in_a_real_browser` | Playwright |
| `tasks_check.js` | The Tasks page (Summarize, Explain code, Rewrite, History, Open file) in Chromium, against a stand-in for llama-server's `/v1` API | `test_browser.py`, `TestBrowser.test_tasks_page_in_a_real_browser` and `TestPageHistoryAndFiles` (history, open file) | Playwright |
| `translation_check.js` | The Translation page's History list in Chromium, against the same kind of stand-in | `test_browser.py`, `TestPageHistoryAndFiles.test_translation_history_in_a_real_browser` | Playwright |
| `ocr_check.js` | The OCR page in Chromium against a stand-in for the setup server: start, read, views, Save download, stop; no script errors, no "null"/"undefined", named buttons, the OCR tab current, no sideways scrolling at 390, 768 and 1280 px in light and dark | `test_browser.py`, `TestOcrPage` | Playwright |
| `ocr_e2e_check.js` | Nothing stood in for the page: the setup page's OCR tab, `/ocr` under the real server's policy, Start (a real process, `fake_ocr_engine.py`), a read through `/api/ocr/read`, the engine's refusal, Stop | `test_browser.py`, `TestOcrEndToEnd` | Playwright |
| `blind_test_check.js` | Nothing stood in for the page: Labs, Blind Test, three prompts to two real processes (`fake_llama_server.py`), blind answers on the page and in every server answer, votes, reveal, reload, stop, clear | `test_browser.py`, `TestBlindTestEndToEnd` | Playwright |
| `speech_check.js` | The Speech lab in Chromium with a fake microphone (`--use-fake-device-for-media-stream`) on the real setup server with `fake_whisper_server.py` and `fake_transcribe_engine.py` as real processes: whether `/speech` is a secure context and `getUserMedia` works (the rows named FACT), which audio path the server's policy allows, Start, a 2 s recording with text from both engines, Stop, the Speech tab current, no sideways scrolling at 390, 768 and 1280 px in light and dark | `test_browser.py`, `TestSpeechPage` | Playwright |
| `shared_check.js` | In each design, the nine pages share one look, the top bar holds at 360, 768 and 1280 px, and the design button and link work: computed `--accent`, body font, the height of a `.btn.primary` (40 px) and the header markup, in light and dark | `test_browser.py`, `TestSharedLook` | Playwright |

The Node harnesses are skipped, with a reason, when Node is not installed. The Playwright checks are skipped when
Playwright or Chromium is absent, so a green run without them does not prove the browser checks. CI runs them on all
three OSes with `LP_REQUIRE_BROWSER=1`, where a missing browser fails instead of skipping
(`test_browser.TestBrowserRequired`).

`test_harness.TestSharedUiIsInSync`: the nine pages carry copies of `launchpad/ui/_shared/` (the values in `launchpad/ui/designs/`, design.css, core.js, history.js, the
two headers) between `LP-SHARED` markers; `launchpad/tools/ui_sync.py` writes them (`--check` only reports). The test fails with
"run python launchpad/tools/ui_sync.py" when a page or a master was edited alone.

## Test doubles and fixtures

- `fakes.py`: `FakeProbe`, a whole fake computer (virtual files, PATH, program output, record of programs run) so
  Windows, macOS and Linux paths are tested on any host and nothing real is executed. `make_fake_program(folder, name,
  script, *args)` writes a shim (`.cmd` on Windows) that runs a fake on the project's Python, so a program is "found on PATH".
- `faults.py`: watches a process for faults that Python only prints, for `run.py` and for the stand-in servers below.
- `fake_llama_server.py`: a stand-in llama-server, run as a real process: `--version`, `--list-devices`, and
  `-m FILE --port N` with a `/health` that answers 503 while "loading", then 200. Start the Model is tested against it
  on every OS (real ports, real start and stop). Failure knobs: `FAKE_LLAMA_EXIT`, `FAKE_LLAMA_VERSION_FAIL`.
  `FAKE_LLAMA_MODELS` (JSON) gives each model file its own answer, speed or failure.
- `fake_ocr_engine.py`: a stand-in OCR engine, run as a real process with `--port N`: `/health` (503 while loading,
  then 200), `POST /v1/ocr` with a fixed reply, the real engine's Host and Origin refusals. Failure knobs: `--exit`,
  `--die-on-read`, `--not-json`, `--no-model`. The setup page's OCR start, stop and read are tested against it.
- `fake_whisper_server.py`: a stand-in for whisper.cpp's `whisper-server`, run as a real process with `--port N`:
  `/health` (503 while loading, then 200), `POST /inference` (a multipart WAV in; json, text or verbose_json out; one
  word per half second of audio, nothing for silence), `POST /load`. `--help` lists the real flags and `--version` is
  an unknown argument, as in the real program. Knobs: `--load`, `--text`, `--delay`, `--fail-inference`, `--exit`,
  `--die-on-inference`, `--inference-path`, `--record PATH` (one JSON line per request).
- `fake_transcribe_cpp.py`: `fake_module()` builds a stand-in for the `transcribe_cpp` streaming API (same names and
  `StreamUpdate` fields). Text grows by a word per half second; the newest word is tentative, then committed.
  Knobs: `words`, `fail_after`, `streaming=False`. It records what was fed. Install it with
  `sys.modules["transcribe_cpp"] = fake_module()`.
- `fake_realtime_server.py`: a stand-in for llama-server's WebSocket `/v1/realtime` transcription, run as a real
  process (RFC 6455 server side by hand, plus a small test client: `connect`, `send_text`, `recv_event`). One word
  delta per half second of audio. Knobs: `--no-realtime` (404, an old llama.cpp), `--drop-after N`, `--record PATH`.
- `speech_audio.py`: audio made in code (`silence`, `tone`, `speech_like`, `wav`, `chunks`, `pcm16_to_float32`), so no
  audio file is committed.
- `fixtures/`: canned Hugging Face responses, a `/proc/meminfo`, benchmark output, and
  `launchpad/tests/fixtures/llama_release_reconstructed.json`, a llama.cpp release listing for the installer's asset matching.
  Asset names follow llama.cpp's `release-publish.yml`; sizes and digests are made up (see its `_provenance`).
  `whisper_release_reconstructed.json` is the same for whisper.cpp (names from its release workflow, one asset without a digest).
- `test_release.py`: the project's name and licence: the old name is gone outside the history docs, and the package
  manifests, README and NOTICE all say Apache-2.0.
- `run.py` (and `conftest.py` for pytest) point `STATE_FILE`, `MODELS_DIR` and `LP_RADAR_DIR` at a temp dir for the
  whole run, so no test can overwrite your own setup in the checkout.
- Tests that start the real server use a random localhost port; none needs network, GPU or llama.cpp, and the runner
  stops one that tries to leave this computer.

CI (`.github/workflows/ci.yml`) runs the suite once on {ubuntu, macos, windows} with Python 3.14, plus coverage,
the four `--as` personas, and the real-browser check on all three OSes.
