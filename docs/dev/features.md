# Features

What the launchpad does today, one row per feature, so a new session can find a feature's code and its user
documentation without reading the code first. Format and procedure: [README.md](README.md). This lists
what ships on `main`; open work is in [backlog.md](backlog.md), proposals in the
[roadmap](roadmap.md).

## Start and set up

| Feature | Code | Documentation |
| --- | --- | --- |
| One command on each OS; the project's own Python 3.14 set up by `uv`, with a lock so two starts cannot collide | `launchpad.sh`, `launchpad.bat`, `launchpad.command`, `launchpad/scripts/lib/bootstrap.sh` | [Getting started](../getting-started.md) |
| Home: the local models, the first ready one shown large with **Start the Model** and **Configure**, the running model's actions and **Stop**, and the "This computer" panel (refreshed every 5 s) | `launchpad/ui/setup/src/home.js` | [Home](../setup-page.md#home-) |
| Get a model: a recommendation for this computer, a resumable download checked with SHA-256, a local speed test | `launchpad/utils/model_setup.py`, `launchpad/utils/downloads.py`, `launchpad/ui/setup/src/recommendations.js` | [Get a model](../setup-page.md#get-a-model) |
| Presets (short chats, long documents, fastest replies) with the memory each needs, from the model file's header | `launchpad/utils/gguf.py`, `launchpad/utils/chat_server.py` PRESETS | [Presets](../setup-page.md#how-will-you-use-it-presets) |
| Get and update llama.cpp: the latest stable release for the GPU, verified before it is kept | `launchpad/utils/llama_install.py` | [Get llama.cpp](../setup-page.md#get-llamacpp-llama) |
| Settings: hardware, **Sync hardware**, **Export system JSON**, the local AI programs found, local files and upgrades | `launchpad/ui/setup/src/tools.js`, `launchpad/utils/detect_tools.py`, `launchpad/utils/hardware.py` | [Settings](../setup-page.md#settings-settings), [Reference](../reference.md) |

## Models

| Feature | Code | Documentation |
| --- | --- | --- |
| Discover (`/barometer`): new and trending models from Hugging Face, rated for this computer; `launchpad radar` in a terminal | `launchpad/utils/hf_radar.py`, `launchpad/utils/hf_discover.py`, `launchpad/utils/barometer.py`, `launchpad/ui/barometer/index.html` | [Discover](../setup-page.md#discover-barometer) |
| My models: the files on disk, compare models on the same prompts, several models at one address (router) | `launchpad/utils/compare.py`, `launchpad/utils/router.py`, `launchpad/ui/setup/src/library.js` | [My models](../setup-page.md#my-models-models) |
| Unified Model Library: approved model locations catalogued, GGUF files run where they are | `launchpad/utils/library.py`, `launchpad/utils/local_models.py` | [My models](../setup-page.md#my-models-models) (Model locations) |
| Native decision models and the Decisions page (`/v1/systemone`) | `launchpad/utils/serve.py`, `launchpad/ui/decisions/index.html` | [Decisions guide](../guides/decision-models.md) |

## Using the model

| Feature | Code | Documentation |
| --- | --- | --- |
| `serve` from a terminal, with three chat interfaces (llama.cpp's own, Translation, Tasks) | `launchpad/utils/serve.py`, `launchpad/ui/tasks/index.html`, `launchpad/ui/translation/index.html` | [serve](../guides/serve.md), [Tasks](../guides/tasks.md), [Translation](../guides/translation.md) |
| The values to paste into other programs (OpenAI API clients, Continue, aider, OpenCode) | `launchpad/utils/clients.py` | [Other programs](../guides/other-programs.md) |
| External apps installed on demand: Open WebUI, MLflow, with an update when the recipe names a newer version | `launchpad/utils/external_apps.py`, `launchpad/external-apps/` | [External apps](../guides/external-apps.md) |

## Labs

| Feature | Code | Documentation |
| --- | --- | --- |
| OCR: a PDF or picture to Markdown and plain text, by an engine in its own environment | `launchpad/utils/ocr_engine.py`, `launchpad/utils/engines.py`, `launchpad/ui/ocr/index.html` | [OCR guide](../guides/ocr.md) |
| whisper.cpp as an optional component: found or installed into `bin/whisper/`, its models listed | `launchpad/utils/whisper_server.py`, `launchpad/utils/llama_install.py` WhisperInstaller | [Speech lab guide](../guides/speech-lab.md) |
| The transcribe engine (transcribe.cpp, Nemotron 3.5 ASR streaming) | `launchpad/utils/transcribe_engine.py`, `launchpad/engines/transcribe/` | [Speech lab guide](../guides/speech-lab.md) |
| Speech lab: one recording to every speech engine, text, time to first word and speed side by side | `launchpad/utils/speech_lab.py`, `launchpad/ui/speech/index.html` | [Speech lab guide](../guides/speech-lab.md) |
| Blind Test: two local models answer the same prompts, a vote without the names, a scoreboard | `launchpad/utils/blind_test.py`, `launchpad/ui/blind-test/index.html` | [Blind Test guide](../guides/blind-test.md) |
| Guide to dictation that keeps the voice on the computer (Windows, VS Code, web pages) | no code | [Dictation guide](../guides/dictation.md) |

## Safety

| Feature | Code | Documentation |
| --- | --- | --- |
| The Guard: network, model file and agent checks, log or block, an HMAC-chained log, the Guard page | `launchpad/utils/guard.py`, `launchpad/utils/guard_run.py`, `launchpad/ui/guard/index.html` | [Security guide](../guides/security.md) |
| "This computer now": memory, processor and graphics card in use, one reading shared by the pages that ask within 2 s | `launchpad/utils/live_stats.py`, `launchpad/utils/setup_guard.py` now_status | [Security guide](../guides/security.md) |
| Traces to a local MLflow, on by default, with an On/Off switch on the Guard page | `launchpad/utils/guard.py` start_traces | [External apps](../guides/external-apps.md) |
| The setup server: localhost only, a page token, Host and Origin checks, a strict CSP | `launchpad/utils/ui_server.py` | [Security guide](../guides/security.md) |

## How the project is built

| Feature | Code | Documentation |
| --- | --- | --- |
| Two designs (Console, Studio) for every page, each in light and dark, changed with a button or a link; a component sheet | `launchpad/ui/designs/`, `launchpad/ui/_shared/`, `launchpad/tools/ui_sync.py` | [DESIGN.md](../../DESIGN.md), [designs](../../launchpad/ui/designs/README.md) |
| The offline test suite, the page harnesses, the real-browser checks, CI on three OSes with four simulated machines and coverage | `launchpad/tests/`, `.github/workflows/ci.yml` | [Tests](../../launchpad/tests/README.md) |
| docs/dev as a wiki for agents: index, log, pages per part; `wiki.py` (about, lint, stale, graph, spec) and `orient.py`, run at Claude Code session start | `launchpad/tools/wiki.py`, `launchpad/tools/orient.py`, `docs/dev/wiki/` | [docs/dev/README.md](README.md) |
