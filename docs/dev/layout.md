# Repository layout

The map of every file and folder, one line each. It is read by the drift test test_docs.TestAgentGuide, which fails when
a file or folder exists that this tree does not name, or the tree names one that does not exist. Update it in the same
change as the file ([AGENTS.md](../../AGENTS.md) section 2 says where things are in short).

## Repository layout

```text
local-ai-launchpad/
├── AGENTS.md                  # The agents' entry point: a short map, the rules in one line each
├── launchpad.bat              # THE launcher on Windows: no word opens the setup page; serve, setup, radar, detect run the rest
├── launchpad.sh               # The same for macOS and Linux (mode 100755)
├── launchpad.command          # The same, double-clickable in macOS Finder (mode 100755)
├── CLAUDE.md                  # Imports AGENTS.md (and points at section 0)
├── README.md                  # End-user documentation (one page)
├── DESIGN.md                  # How the pages look: the rules, and the default design's values, for people and design agents
├── docs/                      # User documentation (start at README.md); checked by tests/test_docs.py
│   ├── README.md              # Documentation home, and the style rules for these pages
│   ├── getting-started.md     # From nothing to a first reply, on every OS
│   ├── setup-page.md          # What every screen of the setup page does and checks
│   ├── reference.md           # Commands, every setting (Configuration), fixes
│   ├── how-it-is-built.md     # The method in simple words: the map, the memory, the checks and the loop, for people and agents
│   ├── guides/                # One task each
│   │   ├── serve.md           # Run a model from the terminal
│   │   ├── decision-models.md # The Decisions page: ask a decision model typed questions
│   │   ├── tasks.md           # The Tasks interface
│   │   ├── translation.md     # The Translation interface
│   │   ├── ocr.md             # The OCR page: set up the engine, read a scan or a photo
│   │   ├── blind-test.md      # Blind Test: two models answer, vote without the names, the scoreboard
│   │   ├── speech-lab.md      # The Speech lab: start whisper.cpp and the transcribe engine, record once, compare their text and speed
│   │   ├── dictation.md       # Dictation already on Windows, Linux and VS Code: which keeps the voice local
│   │   ├── other-programs.md  # Use the model from OpenAI-API programs, Open WebUI, Continue, aider, OpenCode
│   │   ├── external-apps.md   # Install, start, open and remove Open WebUI and MLflow; sending a trace; what each may connect to
│   │   └── security.md        # The Guard page, how to check it yourself, what it cannot do
│   ├── dev/                       # The wiki and ledger that survive sessions (rule 16); tools/wiki.py reads and checks it
│   │   ├── README.md              # The procedure and the formats
│   │   ├── index.md               # The catalogue an agent reads first: how the parts fit, one line per page
│   │   ├── log.md                 # One line per event, newest last
│   │   ├── wiki/                  # One page per part of the program, with front matter (sources, tests, decisions, checked_at)
│   │   │   ├── guard.md           # The Guard
│   │   │   ├── chat-server.md     # "Start the Model": one llama-server
│   │   │   ├── ui-server.md       # The setup server: routes, the token, one class per topic, the engines' host
│   │   │   └── test-harness.md    # run.py, the tested record, the push hook, CI
│   │   ├── backlog.md             # Outstanding issues, by area
│   │   ├── features.md            # What ships: one row per feature, with its code, its documentation and the PR that added it
│   │   ├── layout.md              # This map
│   │   ├── roadmap.md             # Future ideas
│   │   ├── decisions.md           # Owner decisions, binding: an index table, then the entries
│   │   └── specs/README.md       # The template for work that spans sessions
│   └── media/                 # The documentation's pictures and videos
│       ├── design-*.png       # Home in each design, light and dark, shown in the README
│       └── manifest.json      # What each was made from (date, machine, llama-server, model)
├── LICENSE, NOTICE            # Apache License 2.0 and its copyright notice
├── CONTRIBUTING.md, SECURITY.md # Contributions are not accepted for now; how to report a vulnerability privately, and which versions get fixes
├── CHANGELOG.md               # What each release gives a user; the newest heading names term.VERSION
├── .gitattributes             # Line endings per file type (the launchers need LF or CRLF)
├── .github/workflows/ci.yml   # Matrix CI: {ubuntu, macos, windows} on 3.14, coverage, personas, real browser
├── .github/workflows/llama-latest.yml # Every week: the real llama-server test with the latest stable llama.cpp
├── .github/rulesets/main.json # The rule for main, for the owner to import on GitHub: pull request, passing CI
├── .github/dependabot.yml     # Weekly update PRs for the pinned GitHub Actions
├── .github/pull_request_template.md # What every pull request's description holds; GitHub fills new ones from it
├── .github/assets/banner.svg  # The README's animated pixel-art banner (drawn by hand, not a program capture)
├── .github/assets/illustrations.json # What each drawing there shows and how it was made (test_docs.TestIllustrations)
├── .agents/                   # Everything an agent needs, for any tool (Claude Code, Codex, Antigravity): the full text behind AGENTS.md
│   ├── README.md              # What is here and when to read it
│   ├── skills/pre-push/SKILL.md # The one "before you say done" checklist, as an Agent Skill
│   ├── skills/review/SKILL.md # How to review a change that you did not write
│   ├── skills/ledger-pass/SKILL.md # The final pass: wiki pages and the log without asking, backlog and decisions with the owner
│   ├── skills/wiki-lint/SKILL.md # Check the wiki: broken pages, pages older than their code
│   ├── rules/                 # Rules per area, read before editing it: utils.md, ui-and-tests.md, launchers.md
│   └── reference/             # The full text: method.md (two diagrams), golden-rules.md, project.md, testing.md, ci.md, release.md
├── .claude/                   # Claude Code's own settings: settings.json (permissions, the push hook, orient.py and, in a cloud session, the bootstrap at session start), hooks/pre_push_gate.py, agents/reviewer.md (the reviewer's tools), and skills/ (copies of .agents/skills/, made by tools/skills_sync.py)
├── .python-version            # 3.14, for uv and pyenv
├── .python/                   # Managed Python runtimes installed by uv; its contents are git-ignored
│   └── README.md              # What goes here
├── data/                      # Created at run time, git-ignored: New models snapshots (hf_history/barometer/)
├── .engines/                  # Created by hand for now: one environment per engine; its contents are git-ignored
│   └── README.md              # What goes here
├── .external-apps/            # Created at run time: one folder per installed external app (env/, data/, key); its contents are git-ignored
│   └── README.md              # What goes here
├── models/                    # Target directory for downloaded .gguf models (the .gguf files are git-ignored)
│   ├── README.md              # How to add a model by hand
│   └── engines/               # What an engine's setup step downloads; its contents are git-ignored
│       └── README.md          # What goes here
└── launchpad/                 # Application code, tests and tooling
    ├── pytest.ini                 # Pytest config (promotes SyntaxWarning/FutureWarning/invalid escape to errors)
    ├── requirements.in            # Developer Python dependencies only (pytest, coverage), the short file a person edits
    ├── requirements.txt           # Made from requirements.in by uv pip compile: every package pinned with its hashes; developers and CI install it with --require-hashes, a normal start does not
    ├── package.json, package-lock.json # Developer Node dependencies only (Playwright, xterm.js for the browser tests and tools/docs-media/)
    ├── utils/                     # Core runtime modules (Python standard library ONLY)
    │   ├── model_setup.py         # Main CLI wizard, speed test, update checker, profile args; re-exports the hub and term names
    │   ├── bench.py               # The speed test (llama-bench), speed estimates and hardware-change notes
    │   ├── downloads.py           # The one place a model is downloaded (SHA-256 gate, resume, disk check); imports hub, state, gguf, term only
    │   ├── term.py                # Terminal output at the bottom of the stack; MIN_PYTHON, require_python and VERSION live here
    │   ├── hub.py                 # The one door to Hugging Face and Ollama (https-only, capped reads, model-file download); llama_install has its own GitHub opener
    │   ├── state.py               # The state file (STATE_FILE, key=value lines): one lock, atomic writes
    │   ├── hardware.py            # Hardware profiling (RAM, CPU, GPU, CUDA driver version, .hardware.env)
    │   ├── live_stats.py          # This computer now for the Guard page: memory, processor, NVIDIA card; reads only
    │   ├── hf_discover.py         # Pure-logic Hugging Face Hub model evaluation/ranking (zero I/O)
    │   ├── hf_radar.py            # `launchpad radar`: the New models lists in a terminal (barometer.select), and checked downloads
    │   ├── barometer.py           # New models: what is new from the makers and trending on the Hub, rated for this machine; views, filters, sorts; refresh on click
    │   ├── makers.json            # The makers the barometer follows: HF accounts, country, source URL for each claim
    │   ├── ui_server.py           # Localhost HTTP setup server (127.0.0.1, X-LP-Token, Host/Origin checks, strict CSP)
    │   ├── setup_common.py        # What ui_server.py and its topics share: Job, the CONFLICTS table, install hints, launcher commands
    │   ├── setup_speech.py        # ui_server's App, topic OCR and Speech lab
    │   ├── setup_guard.py         # ui_server's App, topic Guard, other programs and external apps
    │   ├── setup_chat.py          # ui_server's App, topic chat, settings, image support, router, Compare, Blind Test
    │   ├── setup_models.py        # ui_server's App, topic My models, New models and downloads
    │   ├── chat_server.py         # Lifecycle manager for llama-server (start, /health polling, logs, stop, busy-port lookup)
    │   ├── guard.py               # Guard: llama-server socket watch, agent audit proxy, chat-template check, hash-chained log, traces to a local MLflow
    │   ├── guard_run.py           # Runs llama-server behind the guard for serve.py (private port, guarded address on PORT)
    │   ├── serve.py               # The one serve for every OS: arrow-key menus, command, guard
    │   ├── guard_rules.json       # The guard's rules (regex + examples it must catch and must not)
    │   ├── blind_test.py          # Blind Test: two models through compare.py, the view without names, votes, the scoreboard file
    │   ├── one_model.py           # One model in memory: may serve, a comparison or a speed test start now; an unguarded serve's left-behind server
    │   ├── compare.py             # Side-by-side multi-model prompt benchmark runner via chat_server
    │   ├── detect_tools.py        # Read-only detector for Ollama, llama.cpp, LM Studio, Unsloth (Probe abstraction)
    │   ├── gguf.py                # Read-only GGUF binary header parser and KV cache memory estimator
    │   ├── llama_install.py       # Official ggml-org/llama.cpp release installer/updater into bin/
    │   ├── library.py             # Persistent, read-only model locations and background scans
    │   ├── local_models.py        # Safe models/ scanner, projector pairing, and constrained model deletion
    │   ├── router.py              # llama-server router mode preset INI writer (.launchpad-models.ini)
    │   ├── engines.py             # Registry of engines: checks each engine.json, lists them, builds their command lines; reads only
    │   ├── engine_host.py         # What the two engines share: starts/stops one engine, keeps its output, sends requests to it on 127.0.0.1
    │   ├── ocr_engine.py          # The OCR page's engine on engine_host.py: forwards a file to it
    │   ├── whisper_server.py      # The Speech lab's whisper-server: starts/stops whisper.cpp's whisper-server on 127.0.0.1, sends it a WAV, lists and downloads its ggml models
    │   ├── transcribe_engine.py   # The Speech lab's engine: on engine_host.py, passes the stream calls to it, hands its pid to the Guard
    │   ├── speech_lab.py          # The Speech lab's comparison: one microphone recording in 0.5 s parts to every running speech engine, each one's text, time to first word and speed
    │   ├── external_apps.py       # Registry, install, start and stop of external apps: reads app.json, starts only the installer and the app's own program
    │   ├── clients.py             # Config snippets for OpenAI-API clients, Open WebUI, AnythingLLM, Continue, aider and OpenCode
    │   └── models.catalog         # Curated pipe-delimited catalog of public GGUF models
    ├── engines/                   # Programs that run a model llama.cpp does not, each in its own environment
    │   ├── README.md              # The contract every engine keeps, and how to add one
    │   ├── engine_server.py       # Shared server code: 127.0.0.1 only, Host and Origin checks, size cap, JSON (standard library)
    │   ├── _template/             # Copy to add an engine: engine.json, requirements.txt, server.py, README.md
    │   │   ├── engine.json        # The template's manifest
    │   │   ├── requirements.txt   # Pinned packages with hashes (none for the template)
    │   │   ├── server.py          # Answers POST /v1/run with the size of the body
    │   │   └── README.md          # What to replace, in order
    │   ├── ocria/                 # OCRia-nano through LiteParse: local OCR of PDFs and pictures to Markdown
    │   │   ├── engine.json        # Manifest: licence, hosts its setup contacts, routes
    │   │   ├── requirements.in    # liteparse, the one package a person names
    │   │   ├── requirements.txt   # liteparse pinned with its hashes (made from requirements.in)
    │   │   ├── server.py          # --pull, --port (POST /v1/ocr, GET /health), --file
    │   │   └── README.md          # Licence, setup by hand, use, what is unchecked
    │   └── transcribe/            # transcribe.cpp with Nvidia's Nemotron 3.5 ASR streaming 0.6B: true streaming speech to text
    │       ├── engine.json        # Manifest: licence, hosts, the pinned model files (size, SHA-256), routes
    │       ├── requirements.in    # transcribe-cpp, the one package a person names
    │       ├── requirements.txt   # transcribe-cpp and its native wheel pinned with their hashes
    │       ├── server.py          # --pull (checked download), --port (POST /v1/stream/start, feed, finish; GET /health)
    │       └── README.md          # Licence in plain words, setup by hand on Windows and Linux, use, what is unchecked
    ├── external-apps/             # Recipes of programs that use the model, installed on demand into .external-apps/
    │   ├── README.md              # What an external app is, the app.json fields, how to add one
    │   ├── mlflow/                # MLflow 3.19.0 from PyPI: a local trace server for agents (does not use the model)
    │   │   ├── app.json           # The recipe: package, lock, Python 3.14, port 5055, licence, hosts, telemetry off
    │   │   ├── constraints.txt    # Used only to make the lock: cryptography below 49, the last with an Intel Mac wheel
    │   │   ├── requirements.in    # The one package a person names (mlflow==3.19.0)
    │   │   ├── requirements.lock  # Made from requirements.in by uv pip compile: every package it needs, pinned with hashes
    │   │   ├── send_trace.py      # Example: sends one agent run (agent, tool and model-call steps) with mlflow-tracing
    │   │   └── README.md          # Licence in plain words, how it is started, sending a trace, what it may connect to, what is not checked
    │   └── open-webui/            # Open WebUI 0.14.3 from PyPI
    │       ├── app.json           # The recipe: package, lock, Python, port, licence, hosts, environment
    │       ├── requirements.in    # The one package a person names (open-webui==0.14.3)
    │       ├── requirements.lock  # Made from requirements.in by uv pip compile: every package it needs, pinned with hashes
    │       └── README.md          # Licence in plain words, install and start, environment, what it may connect to, what is not checked
    ├── lab/                       # Experiments: never shipped or started by the launchers
    │   └── README.md              # The lab's rules, and how an experiment becomes an engine
    ├── ui/                        # Single-file vanilla HTML/CSS/JS interfaces (no build step, no external CDNs)
    │   ├── _shared/               # THE source of the common look and code: design.css (components only), core.js, history.js (tasks, translation), header-app.html, header-solo.html. Pages hold marker-delimited copies; edit here, then run python tools/ui_sync.py
    │   ├── designs/               # The designs the pages can wear; ui_sync.py joins their values into every page
    │   │   ├── README.md          # How to show, change and add a design
    │   │   ├── preview.html       # The component sheet: every shared part, opened from disk
    │   │   ├── console/tokens.css # The default design's values, light and dark
    │   │   └── studio/            # The second design: tokens.css and its DESIGN.md
    │   ├── barometer/index.html   # New models page (/barometer): views, filter bar, labels, Refresh now, download via the setup flow
    │   ├── setup/index.html       # Setup: Get a model, My models (Compare, Router), Tools, Get llama.cpp, Chat launcher
    │   ├── guard/index.html       # Guard page (/guard): verdict, clients, log/block mode, connections, agent activity, runs started elsewhere (terminal), events, log export
    │   ├── decisions/index.html   # Decisions UI: typed questions to a decision model (POST /v1/systemone), answers with probabilities; no image input yet
    │   ├── tasks/index.html       # Summarize, Explain code, Rewrite UI with file drop and browser history
    │   ├── translation/index.html # Translation UI with vous/tu switch and browser history
    │   ├── ocr/index.html         # OCR page (/ocr): start/stop the OCR engine, then a PDF or a picture in, Markdown and plain text out
    │   ├── blind-test/index.html  # Blind Test page (/blind-test): two models, 1-5 prompts, blind answers, vote, reveal, scoreboard
    │   └── speech/index.html      # Speech lab page (/speech): start/stop whisper.cpp and the transcribe engine, record once, compare their text, first word and speed
    ├── scripts/                   # The bootstrap every launcher calls, and the Windows developer setup
    │   ├── lib/                   # The bootstrap every launcher calls (bootstrap.bat, bootstrap.sh) and venv_check.py: uv, .python/, .venv; no packages
    │   │   ├── app_install.py     # The external apps' installer: in scripts/, only this, the bootstrap and dev-setup.ps1 run uv
    │   │   └── dispatch.py        # launchpad.bat's dispatcher: gets every argument whole (%*), picks the tool from the first word
    │   └── dev-setup.ps1          # Windows developer setup: runs the bootstrap, installs requirements.txt, then checks llama.cpp, Ollama and LM Studio
    ├── tools/                     # Developer tools, not part of the app
    │   ├── ui_sync.py             # Copies ui/_shared/ into the nine pages between LP-SHARED markers (--check fails on drift)
    │   ├── skills_sync.py         # Copies .agents/skills/ to .claude/skills/ for Claude Code (--check fails on drift)
    │   ├── real_llama.py          # Fetches a real llama-server and a tiny model for test_real_llama_server.py (CI, Linux)
    │   ├── app_updates.py         # Says when an optional app has a newer version on PyPI (CI's audit job; a report, never a gate)
    │   ├── mutate.py              # Breaks one line at a time and lists the changes no test notices (a report, never a gate)
    │   ├── wiki.py                # The docs/dev wiki: about <file>, lint, stale, graph, spec (ticks criteria whose tests pass)
    │   ├── orient.py              # Session start: branch, commit, test record, next criterion, wiki pages for changed files (test_orient.py)
    │   └── docs-media/            # Real-program screenshot/GIF/video capture & manifest validation (capture.py); README.md: how the pictures are made
    └── tests/                     # Offline test suite, AST source audit, harness checks, fakes, and JS harnesses
        ├── README.md              # Test runner flags, doubles, harnesses, what each test file guards
        ├── run.py                 # Canonical test runner on every OS and CI (isolates state, models, radar, proxies; refuses Python < 3.14; --jobs runs classes in parallel; records the git tree a passing whole run tested, for the push hook)
        ├── props.py               # Property tests with the standard library: odd inputs from a fixed seed, a failing one made small
        ├── test_properties.py     # Rules that hold for any input: state file, GGUF, web answers, tool output, the Guard, setup requests
        ├── test_network_faults.py # Broken HTTP answers over a real local socket against every function that reads one
        ├── test_mutate.py         # tools/mutate.py: the changes it makes, the same pick every time, a tiny checkout measured
        ├── conftest.py            # Pytest safety net reusing run.isolate_user_state()
        ├── faults.py              # Notes faults that Python only prints (threads, finalizers, server handlers), for run.py and the stand-in servers
        ├── fakes.py               # FakeProbe virtual machine for cross-OS testing without executing host tools
        ├── fake_llama_server.py   # Real localhost subprocess stand-in for llama-server
        ├── fake_ocr_engine.py     # Real localhost subprocess stand-in for the OCR engine (health, /v1/ocr, failure knobs)
        ├── fake_transcribe_engine.py # Real localhost subprocess stand-in for the transcribe engine (health, /v1/stream/*, failure knobs)
        ├── fake_whisper_server.py # Real localhost subprocess stand-in for whisper.cpp's whisper-server (health, /inference, /load, failure knobs)
        ├── fake_transcribe_cpp.py # Stand-in for the transcribe.cpp Python streaming API (fake_module(): tentative and committed text)
        ├── fake_realtime_server.py # Real localhost subprocess stand-in for llama-server's WebSocket /v1/realtime, plus a test client
        ├── test_whisper_server.py # whisper_server.py against the fake whisper-server: start, stop, port, watch callback, transcribe, models
        ├── test_speech_lab.py     # speech_lab.py with fake engines and a fake clock: same audio to both, steps and window, busy and failed engines, finish
        ├── speech_audio.py        # Audio made in code: silence, tone, speech-like bursts, WAV, chunks, PCM16 to float32
        ├── test_speech_fakes.py   # Self-tests of the speech doubles and the whisper.cpp release fixture
        ├── barometer_fixture.py   # Builds the barometer snapshot the barometer harness reads
        ├── fixtures/              # Canned Hugging Face responses, llama.cpp and whisper.cpp release listings, llama.cpp output, GGUF headers, a /proc/meminfo
        ├── pages/                # Node: each page's real script under a fake browser (rule 4)
        │   ├── fake_dom.js            # The fake browser the Node harnesses share (DOM, fetch, timers, scenario runner)
        │   ├── fake_media.js          # Fake microphone for the Node harnesses (getUserMedia, AudioContext, worklet and script-processor frames)
        │   ├── look_harness.js        # The design and theme switch of ui/_shared/core.js: button, link, reload, blocked storage
        │   ├── page_harness.js        # Node fake-DOM scenario harness for ui/setup/index.html
        │   ├── decisions_harness.js   # Node fake-DOM scenario harness for ui/decisions/index.html
        │   ├── subpages_harness.js    # Node fake-DOM scenario harness for ui/tasks/index.html & ui/translation/index.html
        │   ├── guard_harness.js       # Node fake-DOM scenario harness for ui/guard/index.html
        │   ├── barometer_harness.js   # Node fake-DOM scenario harness for ui/barometer/index.html (snapshot from tests/barometer_fixture.py; filters checked against barometer.select)
        │   ├── ocr_harness.js         # Node fake-DOM scenario harness for ui/ocr/index.html against a stand-in for /api/state and /api/ocr*
        │   ├── blind_test_harness.js  # Node fake-DOM scenario harness for ui/blind-test/index.html against a stand-in for /api/blind*
        │   └── speech_harness.js      # Node fake-DOM scenario harness for ui/speech/index.html: engine cards, recording with the fake microphone, results, polling
        ├── browser/              # Playwright: the pages in real Chromium (run by test_browser.py)
        │   ├── decisions_check.js     # Playwright Chromium check for ui/decisions/index.html
        │   ├── browser_check.js       # Playwright Chromium layout/flow check for setup page (run via test_browser.py)
        │   ├── shared_check.js        # Playwright check: the nine pages share accent, font, .btn.primary height and header markup
        │   ├── tasks_check.js         # Playwright Chromium check for ui/tasks/index.html
        │   ├── translation_check.js   # Playwright Chromium check for ui/translation/index.html
        │   ├── blind_test_check.js    # Playwright: the whole Blind Test on the real setup server with two fake llama-server models
        │   ├── ocr_check.js           # Playwright Chromium check for ui/ocr/index.html against a stand-in for the setup server's /api
        │   ├── ocr_e2e_check.js       # Playwright: the OCR tab on the real setup server, Start (fake engine), read, Stop
        │   └── speech_check.js        # Playwright with a fake microphone: the Speech lab on the real setup server and the real fake engines; secure context, getUserMedia, layout
        ├── test_external_apps.py  # External apps: recipe checks, install, start, Guard key (fakes stand in for uv and the app)
        ├── test_app_updates.py    # tools/app_updates.py: version order, pre-releases, a failed lookup, with fake PyPI answers
        ├── test_real_llama_server.py # serve with a real llama-server: one chat through the Guard, then stop (skipped without one); the same steps with the fake
        ├── test_guard_traces.py   # The Guard's traces to MLflow (guard.py TraceExporter, build_otlp, LP_TRACE_URL) against a stand-in MLflow
        ├── test_source_audit.py   # Static AST security and sandbox audit over utils/*.py; its rules are its docstrings
        ├── test_designs.py        # The designs: same names, contrast, DESIGN.md; and that pages call only real routes
        ├── test_harness.py        # Mechanical enforcement of repo/TDD/launcher/CI invariants
        ├── test_docs.py           # The docs: links, named files, claims, and this layout tree
        ├── test_wiki.py           # tools/wiki.py: about, lint, stale, graph, spec, on a small repository in a temporary folder
        ├── test_orient.py         # tools/orient.py: the session summary, and that it never fails
        └── test_*.py              # Module and browser test suites (one test_<name>.py per utils/<name>.py)
```
