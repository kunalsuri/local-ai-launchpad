# Features

What the launchpad does today, one row per feature, so a new session can find a feature's code, its user documentation
and the change that made it without reading the history. Format and procedure: [README.md](README.md). This lists
what ships on `main`; open work is in [backlog.md](backlog.md), proposals in the
[roadmap](../../docs/dev/README.md). "First upload" is commit `967e3e3` (2026-12-12), which brought the project in
whole.

## Start and set up

| Feature | Code | Documentation | Added |
| --- | --- | --- | --- |
| One command on each OS; the project's own Python 3.14 set up by `uv`, with a lock so two starts cannot collide | `launchpad.sh`, `launchpad.bat`, `launchpad.command`, `launchpad/scripts/lib/bootstrap.sh` | [Getting started](../docs/getting-started.md) | First upload; PR #17 (lock) |
| Home: the local models, the first ready one shown large with **Start the Model** and **Configure**, the running model's actions and **Stop**, and the "This computer" panel (refreshed every 5 s) | `launchpad/ui/setup/src/home.js` | [Home](../docs/setup-page.md#home-) | PR #24; PR #29 (open: large model, panel) |
| Get a model: a recommendation for this computer, a resumable download checked with SHA-256, a local speed test | `launchpad/utils/model_setup.py`, `launchpad/utils/downloads.py`, `launchpad/ui/setup/src/recommendations.js` | [Get a model](../docs/setup-page.md#get-a-model) | First upload; PR #3 and PR #4 (pinned, protected downloads); PR #35 (a 14B model for computers with a lot of memory) |
| Presets (short chats, long documents, fastest replies) with the memory each needs, from the model file's header | `launchpad/utils/gguf.py`, `launchpad/utils/chat_server.py` PRESETS | [Presets](../docs/setup-page.md#how-will-you-use-it-presets) | First upload; PR #35 (smaller overhead under 1 GB of weights) |
| Get and update llama.cpp: the latest stable release for the GPU, verified before it is kept | `launchpad/utils/llama_install.py` | [Get llama.cpp](../docs/setup-page.md#get-llamacpp-llama) | First upload; PR #3 (refuse unchecked builds); PR #18 (stable only) |
| Settings: hardware, **Sync hardware**, the local AI programs found, local files and upgrades | `launchpad/utils/detect_tools.py`, `launchpad/utils/hardware.py`, `launchpad/tools/organize_local.py` | [Settings](../docs/setup-page.md#settings-settings), [Reference](../docs/reference.md) | First upload; PR #25 |

## Models

| Feature | Code | Documentation | Added |
| --- | --- | --- | --- |
| Discover (`/barometer`): new and trending models from Hugging Face, rated for this computer; `launchpad radar` in a terminal | `launchpad/utils/hf_radar.py`, `launchpad/utils/hf_discover.py`, `launchpad/utils/barometer.py`, `launchpad/ui/barometer/index.html` | [Discover](../docs/setup-page.md#discover-barometer) | First upload; PR #1 (all of Hugging Face); PR #35 (EXCLUDE_RE on lists and sources, lower CPU speed for PTQ1_0, Q2_0, Q1_0) |
| My models: the files on disk, compare models on the same prompts, several models at one address (router) | `launchpad/utils/compare.py`, `launchpad/utils/router.py`, `launchpad/ui/setup/src/library.js` | [My models](../docs/setup-page.md#my-models-models) | First upload; PR #25; PR #35 (unknown tensor types and drafts refused by the server, shortcuts labelled) |
| Unified Model Library: approved model locations catalogued, GGUF files run where they are | `launchpad/utils/library.py`, `launchpad/utils/local_models.py` | [My models](../docs/setup-page.md#my-models-models) (Model locations) | PR #26 |
| Native decision models and the Decisions page (`/v1/systemone`) | `launchpad/utils/serve.py`, `launchpad/ui/decisions/index.html` | [Decisions guide](../docs/guides/decisions.md) | PR #12 |

## Using the model

| Feature | Code | Documentation | Added |
| --- | --- | --- | --- |
| `serve` from a terminal, with three chat interfaces (llama.cpp's own, Translation, Tasks) | `launchpad/utils/serve.py`, `launchpad/ui/tasks/index.html`, `launchpad/ui/translation/index.html` | [serve](../docs/guides/serve.md), [Tasks](../docs/guides/tasks.md), [Translation](../docs/guides/translation.md) | First upload; PR #1 (after Start chatting) |
| The values to paste into other programs (OpenAI API clients, Continue, aider, OpenCode) | `launchpad/utils/clients.py` | [Other programs](../docs/guides/other-programs.md) | First upload |
| External apps installed on demand: Open WebUI, MLflow | `launchpad/utils/external_apps.py`, `launchpad/external-apps/` | [External apps](../docs/guides/external-apps.md) | First upload; PR #5 (MLflow) |

## Labs

| Feature | Code | Documentation | Added |
| --- | --- | --- | --- |
| OCR: a PDF or picture to Markdown and plain text, by an engine in its own environment | `launchpad/utils/ocr_engine.py`, `launchpad/utils/engines.py`, `launchpad/ui/ocr/index.html` | [OCR guide](../docs/guides/ocr.md) | First upload |
| whisper.cpp as an optional component: found or installed into `bin/whisper/`, its models listed | `launchpad/utils/whisper_server.py`, `launchpad/utils/llama_install.py` WhisperInstaller | [Speech lab guide](../docs/guides/speech-lab.md) | PR #9 |
| The transcribe engine (transcribe.cpp, Nemotron 3.5 ASR streaming) | `launchpad/utils/transcribe_engine.py`, `launchpad/engines/transcribe/` | [Speech lab guide](../docs/guides/speech-lab.md) | PR #10 |
| Speech lab: one recording to every speech engine, text, time to first word and speed side by side | `launchpad/utils/speech_lab.py`, `launchpad/ui/speech/index.html` | [Speech lab guide](../docs/guides/speech-lab.md) | PR #11 |
| Guide to dictation that keeps the voice on the computer (Windows, VS Code, web pages) | no code | [Dictation guide](../docs/guides/dictation.md) | PR #7 |

## Safety

| Feature | Code | Documentation | Added |
| --- | --- | --- | --- |
| The Guard: network, model file and agent checks, log or block, an HMAC-chained log, the Guard page | `launchpad/utils/guard.py`, `launchpad/utils/guard_run.py`, `launchpad/ui/guard/index.html` | [Security guide](../docs/guides/security.md) | First upload; PR #3; PR #18 (audit) |
| "This computer now": memory, processor and graphics card in use, one reading shared by the pages that ask within 2 s | `launchpad/utils/live_stats.py`, `launchpad/utils/ui_server.py` now_status | [Security guide](../docs/guides/security.md) | First upload; PR #29 (open: shared reading) |
| Traces to a local MLflow, on by default, with an On/Off switch on the Guard page | `launchpad/utils/guard.py` start_traces | [External apps](../docs/guides/external-apps.md) | PR #5; PR #16 (switch) |
| The setup server: localhost only, a page token, Host and Origin checks, a strict CSP | `launchpad/utils/ui_server.py` | [Security guide](../docs/guides/security.md) | First upload; PR #18 |

## How the project is built

| Feature | Code | Documentation | Added |
| --- | --- | --- | --- |
| One look for every page, copied from one source (light and dark, lime or olive accent) | `launchpad/ui/_shared/`, `launchpad/tools/ui_sync.py` | [DESIGN.md](../ui/DESIGN.md) | First upload; PR #29 (open: Technical Console look) |
| The offline test suite, the page harnesses, the real-browser checks, CI on three OSes with four simulated machines and coverage | `launchpad/tests/`, `.github/workflows/ci.yml` | [Tests](../tests/README.md) | First upload; PR #21 (weekly advisory audit) |
