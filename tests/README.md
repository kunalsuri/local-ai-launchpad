# Tests

One command, same on Windows, macOS, Linux and in CI (standard library only):

```
python tests/run.py                 # everything
python tests/run.py --fast --quiet  # fast TDD loop (skips slow browser/launcher suites, buffers passing output)
python tests/run.py -k ollama       # tests whose name contains "ollama"
python tests/run.py --repeat 5      # run the suite 5 times: any random failure fails (flaky-test hunt)
python tests/run.py --as mac        # pretend to be another machine: mac, mac-intel, linux, linux-arm
python tests/run.py --list          # what would run
python tests/run.py --cov --min 85  # line + branch coverage of utils/ (pip install coverage)
```

`pytest tests -q` also works (IDEs, `-x`). Exit code 0 = all passed,
1 = a test failed, 2 = nothing ran (zero tests is never a pass).

## How we work: test first

Every change, new feature or fix, goes through the same loop:

1. **Red.** Write the test that describes the behaviour. Run it. Watch it fail *for the right reason*.
   A test you never saw fail proves nothing.
2. **Green.** Write the least code that makes it pass.
3. **Refactor.** Clean up with the tests green. Run `python tests/run.py --repeat 3` before you commit.

A bug fix starts with a test that reproduces the bug (see `test_refused_post_with_a_body_is_answered_cleanly`).

`test_harness.py` enforces the rules mechanically: every `utils/*.py` has a `tests/test_<name>.py`, every `/api/...`
route is exercised by a test, every launcher exists for all three OSes, no source triggers a SyntaxWarning, skips need a
reason, CI runs on all three OSes, and, because the repo uses git's sha256 object format, CI's `actions/checkout` is a release that can fetch it (v4 cannot, so CI would fail before running any test). `test_source_audit.py` guards what the code may do (imports, programs, hosts, writes).

## Tools

- `fakes.py`: `FakeProbe`, a whole fake computer (virtual files, PATH, program output, record of programs run) so
  Windows, macOS and Linux paths are tested on any host and nothing real is executed.
- `fake_llama_server.py`: a stand-in llama-server, run as a real process: `--version`, `--list-devices`, and
  `-m FILE --port N` with a `/health` that answers 503 while "loading", then 200. Start chatting is tested against it
  on every OS (real ports, real start and stop). Failure knobs: `FAKE_LLAMA_EXIT`, `FAKE_LLAMA_VERSION_FAIL`.
- `fixtures/llama_release_reconstructed.json`: a llama.cpp release listing for the installer's asset matching.
  Asset names follow llama.cpp's `release-publish.yml`; sizes and digests are made up (see its `_provenance`).
- `fake_dom.js`: the fake browser the four Node harnesses share (DOM built from the page's markup, fetch, virtual timers,
  script extraction, the scenario runner). Each harness keeps its own page-specific stubs and scenarios.
- `page_harness.js`: runs the setup page's real script under Node with a fake DOM, fetch, timers, clipboard and URL
  history, so page behaviour (screens, polling, Back/Forward, focus) is tested without a browser. The fake DOM follows
  the real one where it matters (`append(null)` shows "null"). Skipped, with a reason, if Node is not installed.
- `subpages_harness.js`: runs the `ui/tasks/` and `ui/translation/` scripts under Node with a fake DOM, fetch, and
  `localStorage`, so subpage logic is also verified locally without Playwright.
- `guard_harness.js`: runs the Guard page's script (`ui/guard/index.html`) under Node with a fake DOM, fetch and timers:
  idle, clean, alerts (model text shown as text, never markup), the event filter, a check that could not run, the setup
  page gone, Check now with the page token, the one-line verdict, activity grouped by client, the log/block mode switch
  and the log export link.
- `test_release.py`: the project's name and licence: the old name is gone outside the history docs, and the package
  manifests, README, skills and NOTICE all say Apache-2.0.
- `browser_check.js` (driven by `test_browser.py`): the real page and real server in Chromium via Playwright, at
  360 / 768 / 1280 px in light and dark. Fails on sideways scrolling, script errors, "null"/"undefined" on screen,
  buttons without a name, tap targets under 32 px on phones; walks choose -> download -> copy, and browser history.
  Needs `npm ci && npx playwright install chromium`; skipped with that reason otherwise. CI runs it on all three OSes
  with `LP_REQUIRE_BROWSER=1`, where a missing browser fails instead of skipping.
- `test_harness.TestSharedUiIsInSync`: the five pages carry copies of `ui/_shared/` (design.css, core.js, history.js, the
  two headers) between `LP-SHARED` markers; `tools/ui_sync.py` writes them (`--check` only reports). The test fails with
  "run python tools/ui_sync.py" when a page or a master was edited alone.
- `shared_check.js` (driven by `test_browser.py`, `TestSharedLook`): opens all five pages in Chromium, light and dark,
  and compares the computed `--accent`, the body font, the height of a `.btn.primary` (42 px) and the header markup.
- `run.py` (and `conftest.py` for pytest) point `STATE_FILE`, `MODELS_DIR` and `LP_RADAR_DIR` at a temp dir for the
  whole run, so no test can overwrite your own setup in the checkout.
- `fixtures/`: canned Hugging Face responses, a `/proc/meminfo`, benchmark output.
- Tests that start the real server use a random localhost port; none needs network, GPU or llama.cpp.

CI (`.github/workflows/ci.yml`) runs the suite once on {ubuntu, macos, windows} with Python 3.14 (3x in a weekly run, and
on demand with **Run workflow**), plus coverage,
the four `--as` personas, and the real-browser check on all three OSes.
