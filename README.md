<div align="center">

<img src=".github/assets/banner.svg" alt="A pixel llama runs along the ground and bumps a GGUF block" width="100%">

<br>

# local-ai-launchpad

**Run AI models on your own computer. One launcher finds a model that fits, downloads it, checks it and starts it.**

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Platforms](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-blue)
![Python 3.14](https://img.shields.io/badge/python-3.14-3776AB?logo=python&logoColor=white)
[![CI](https://github.com/kunalsuri/local-ai-launchpad/actions/workflows/ci.yml/badge.svg)](https://github.com/kunalsuri/local-ai-launchpad/actions/workflows/ci.yml)
<br>
[![llama.cpp](https://img.shields.io/badge/engine-llama.cpp-orange)](https://github.com/ggml-org/llama.cpp)
[![Models: GGUF](https://img.shields.io/badge/models-GGUF%20from%20Hugging%20Face-FFD21E?logo=huggingface&logoColor=black)](https://huggingface.co/models?library=gguf)
[![API: OpenAI-compatible](https://img.shields.io/badge/API-OpenAI--compatible-412991)](docs/guides/other-programs.md)
[![Listens on 127.0.0.1](https://img.shields.io/badge/listens%20on-127.0.0.1-2dd4bf)](docs/guides/security.md)
[![Coding agents: AGENTS.md](https://img.shields.io/badge/coding%20agents-AGENTS.md-4a6b00)](AGENTS.md)
[![Designs: Console and Studio](https://img.shields.io/badge/designs-Console%20%7C%20Studio-2440c4)](DESIGN.md)

[Getting started](docs/getting-started.md) &nbsp;|&nbsp; [Documentation](docs/README.md) &nbsp;|&nbsp;
[Security](docs/guides/security.md) &nbsp;|&nbsp; [Changelog](CHANGELOG.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/design-console-dark.png">
  <img src="docs/media/design-console-light.png" alt="The Home page: the model Qwen3 4B is ready, with the buttons Start the Model and Configure, and a panel with the memory and processor use of this computer" width="88%">
</picture>

</div>

<br>

## 🚀 About

This project runs open AI models on your own computer. A model is usually one file, in the GGUF format, and
[llama.cpp](https://github.com/ggml-org/llama.cpp)'s `llama-server` is the program that runs it. Launchpad reads your RAM,
CPU and GPU, helps you to find a model that fits, and downloads it from Hugging Face.
Then you load the model and use it to chat, to translate, or to write code with a coding agent.

> [!TIP]
> **New here?** [Getting started](docs/getting-started.md) goes from nothing to a first reply. Everything else is in the
> [documentation](docs/README.md).

<br>

## 😄 Start

1. **Install [uv](https://docs.astral.sh/uv/getting-started/installation/)**, then open a new terminal:
   `winget install --id astral-sh.uv` (Windows) or `brew install uv` (macOS). For Linux, use the link.
2. **Get the project** with Git, or download the
   [ZIP file](https://github.com/kunalsuri/local-ai-launchpad/archive/refs/heads/main.zip) and unpack it.

   ```bash
   git clone https://github.com/kunalsuri/local-ai-launchpad.git
   cd local-ai-launchpad
   ```

3. **Start it** from the project folder, as the table shows. The first start sets up Python inside the project. Then your
   browser opens the setup page. Keep the terminal window open: it runs the page.

| OS | Double-click | Or run |
| --- | --- | --- |
| Windows | `launchpad.bat` | `launchpad.bat` |
| macOS | `launchpad.command` | `./launchpad.sh` |
| Linux | none (use a terminal) | `./launchpad.sh` |

<br>

> [!TIP]
> It opens the setup page at `http://127.0.0.1:8765/`. Press **Install llama.cpp** if the page asks. Then choose a use on
> **Home** to get a model that fits, and press **Start the Model**.
>
> Agents and other programs use the guarded address that the page shows, normally `http://127.0.0.1:8081/v1`
> ([how to connect them](docs/guides/other-programs.md)). When you start the model from this page, port 8080 is
> llama-server itself. It needs a hidden key when your llama-server lists `--api-key`.

<br>

**From a terminal instead**, the same steps:

```bash
./launchpad.sh setup         # pick and download a model that fits (launchpad.bat setup on Windows)
./launchpad.sh serve         # pick a model and an interface; serves it behind the Guard (launchpad.bat serve)
```

<details>
<summary><b>Other ways to get llama.cpp or a model</b></summary>

llama.cpp is also in `brew install llama.cpp` (macOS) and `winget install ggml.llamacpp` (Windows). To download a model by
hand, put any `.gguf` in `models/` ([models/README.md](models/README.md)); files you add yourself are not
checksum-verified. `launchpad detect` lists Ollama, llama.cpp, LM Studio, Lemonade and Unsloth if you want
to see what is already installed.

</details>

<br>

## 🧩 How a run plays out

```text
  LEVEL 1   SCAN       read your RAM, VRAM and GPU
  LEVEL 2   PICK       a GGUF model that fits, rated "runs well" before you download
  LEVEL 3   FETCH      resumable download, SHA-256 checked, no checksum = no download
  LEVEL 4   BENCH      a real speed test on your hardware
  BOSS      GUARD      llama-server stays on 127.0.0.1, its sockets and agent calls watched
  CLEAR!    CHAT       in your browser, the model running on your machine
```

<br>

## 📚 Requirements

- **[uv](https://docs.astral.sh/uv/getting-started/installation/)**, the one tool the launcher needs from outside the project (`winget install --id astral-sh.uv`, `brew install uv`). On the first start it installs the project's own Python 3.14 into `.python/`, and builds `.venv` from it, which needs the network once; later starts only check them and work offline. A start installs no Python packages. The project never uses a Python from your system. The program itself is standard library only. CI tests Linux, macOS and Windows on 3.14.
- **llama.cpp's `llama-server`**: the setup page can get it for you.
- **Disk and memory for a model**: about 1–3 GB for the small models it suggests first. It checks what fits.

<br>

## 🎨 Two designs, one click

Press the design button in the top bar. Every Launchpad page changes, and the choice stays (llama.cpp's own
chat keeps its own look). Each design has a light and a dark theme.

| **Console**: for people who like a terminal | **Studio**: for a talk, a class, a first visit |
| --- | --- |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/media/design-console-dark.png"><img src="docs/media/design-console-light.png" alt="Home in the Console design: square corners, a lime or olive accent, labels in capitals"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/media/design-studio-dark.png"><img src="docs/media/design-studio-light.png" alt="Home in the Studio design: round corners, an ink blue accent, a serif title"></picture> |
| `http://127.0.0.1:8765/?design=console` | `http://127.0.0.1:8765/?design=studio` |

**For a demo:** start Launchpad first, then open one of these addresses in the same browser. Add `&theme=dark` or `&theme=light` to set the
theme. To see every part without starting anything, open [preview.html](launchpad/ui/designs/preview.html) from the
project folder in a browser.

**Want your own look?** A design is one file of values. [Change one or add one](launchpad/ui/designs/README.md), or ask a
coding agent: [DESIGN.md](DESIGN.md) tells it the rules.

<sub>Pictures: the real program on a Linux computer (4 CPU threads, 16 GB memory, no graphics card).
[How they are made](launchpad/tools/docs-media/README.md).</sub>

<br>

## 🤖 Use it with a coding agent

**Let your agent use your local model.** Start a model, then point the agent at the address the setup page shows. It has
ready settings for OpenCode, Continue and aider. Steps: [Use the model from other programs](docs/guides/other-programs.md).

**Let an agent set it up for you.** Open this folder in your agent (Claude Code, Codex, OpenCode or another) and paste:

```text
Read README.md and docs/getting-started.md. Run "./launchpad.sh setup --list --use coding" (launchpad.bat on Windows).
Tell me which model fits this computer, its size and its licence. Ask me before you download anything.
```

**Let an agent change it.** [AGENTS.md](AGENTS.md) gives it the map, the rules and the test command.

**Learn how agents build it.** This project is also a worked example of test-first development with coding agents.
[How this project is built](docs/how-it-is-built.md) explains the method in simple words, and how to use it in your own project.

<br>

## 💡 Why this project exists

| | The goal | What the code does about it | The honest limit |
| --- | --- | --- | --- |
| 🧠 | **Fresh models that fit *your* machine** | Discover checks Hugging Face for new GGUF models when you refresh and rates each against your RAM, VRAM and context size. | **Verified** means the bytes match the SHA-256 Hugging Face publishes (a built-in model: the hash in this app's catalog), and no checksum means no download. It does not mean the publisher is trusted or the model is safe. |
| ⚡ | **Fresh llama.cpp** | Installs the official `ggml-org/llama.cpp` release for your OS and GPU into `bin/`, checks it before keeping it, and tells you when a newer build exists. | Windows and Linux only; macOS uses Homebrew's version. The update prompt lives on the setup page, not in the terminal flow. There is no rollback yet. |
| 🛡️ | **Inference you can watch** | The Guard binds llama-server to this computer, refuses flags that download or open the network, watches its sockets, reads the chat template inside the model file, and checks every agent tool call that goes through its guarded address. | It **detects**; it does not contain. Nothing blocks an outbound connection, and a connection shorter than the 3-second poll can be missed. |

> [!NOTE]
> A model file is numbers: it cannot open a socket by itself. The risks are **llama-server** (native code that parses the
> file) and **agents** that act on the model's text. The Guard watches those two places. It cannot see inside the weights.

What the Guard checks, and everything it cannot do, is in [Watch what the local AI does](docs/guides/security.md).

<br>

## 🧰 What you can do

The setup page (normally `http://127.0.0.1:8765/`) does all of this; the [full reference](docs/setup-page.md) lists
every option.

- **Home** (`/`) lists local models and keeps the running model’s actions in reach. Choose
  **Get a model** for a recommendation, a resumable SHA-256-checked download and a local speed test.
- **Configure** beside a model shows presets for short chats, long documents or fastest replies, with the memory each needs worked out
  from the model file's own header. **Startup command** shows the command for your choices.
- **Get and update llama.cpp** (`/#llama`): official build for your GPU (CUDA, Vulkan or CPU), verified before it is kept.
- **Discover** (`/barometer`): what is new from the makers and trending on Hugging Face, rated for your computer
  with an icon and a word each (runs well, runs slowly, too big, no GGUF yet). Filters with counts on the left (family,
  good for, mixture of experts), search and sort above the list, and a panel with everything about the chosen model. The saved lists refresh only when you press **Refresh now**. `launchpad radar`
  prints the full lists in a terminal. The page starts with **Featured 10**. Choose **All makers** to widen the lists.
- **My models** (`/#models`) shows models on disk and lets you choose which one to run. Below the model list you can
  compare models on the same prompts or serve several at one address.
- **Labs** (`/#labs`) opens **Speech lab**, **OCR** and **Blind Test** (two models answer, you vote without the
  names), manages Whisper downloads and links to **Decisions** when supported.
- **Settings** (`/#settings`) shows your hardware, checks local AI programs and lets you install Open WebUI and MLflow.
  Use **Sync hardware** to check memory, CPU and graphics again. See [local files and upgrades](docs/reference.md#local-files-and-upgrades).
- **Guard** (`/guard`): the verdict, connections, agent activity and the log. See below.

Every command the page shows is for your OS and uses only programs it found.

<br>

## 💬 Interfaces

<details>
<summary><b>Three chat interfaces</b>: <code>serve</code> asks which one to open (or set <code>UI=</code>)</summary>

| Interface | What it is |
| --- | --- |
| **llama.cpp Default** | llama.cpp's own built-in web chat. |
| **Translation** | Language pairs, formal or informal register, and a history of your last 20 translations (kept in this browser only). |
| **Tasks** | *Summarize*, *Explain code*, *Rewrite*: open or drop a text or code file (up to 1 MB). |

</details>

<br>

## Use it from other programs

<details>
<summary><b>An OpenAI-compatible API on this computer only</b>: which address to use</summary>

`llama-server` serves an OpenAI-compatible API on this computer only. Which address to use depends on how the model
was started, and any API key works on the guarded one:

- **Started from the setup page:** the guarded address it shows, normally `http://127.0.0.1:8081/v1`. The chat itself
  (`8080`) needs a hidden key when your llama-server lists `--api-key`.
- **Started with `serve`:** `http://127.0.0.1:8080/v1` (or your `PORT`). The Guard answers there, unless
  you set `LP_GUARD=0`.

The setup page shows the address, key and model name, and ready settings for Open WebUI, AnythingLLM, Continue, aider and OpenCode
(which asks before every edit, command or web fetch). See
[Use the model from other programs](docs/guides/other-programs.md).

</details>

<br>

## Privacy and safety

<details>
<summary><b>Loopback only, watched by the Guard, logged in a signed log</b>: what is built, and what it does not do</summary>

What is built, in plain terms (details and limits: [Watch what the local AI does](docs/guides/security.md)):

- **Loopback only.** llama-server always gets `--host 127.0.0.1`. `EXTRA_ARGS` is checked against an allowlist; flags
  that would open it to the network or make it download a model are refused, with the reason.
- **The Guard watches** llama-server's sockets every 3 seconds (`lsof`, `ss` or `netstat`), the chat template stored in
  the model file (hidden instructions, web addresses, invisible characters), and every reply and tool call an agent
  gets through the guarded address. `serve` runs llama-server behind it on a private port with a fresh key, kept in a
  file other users cannot read when your llama-server takes `--api-key-file` (otherwise the key is on its command line,
  which other users can read; with neither flag there is no key). A program running as you can read the key and skip
  the Guard ([details](docs/guides/security.md#models-started-from-the-terminal)). `LP_GUARD_MODE=block` stops the worst tool calls.
- **A signed log** keeps one metadata line per POST that llama-server answers: which model, token counts, time. No prompt or reply text
  unless you set `LP_GUARD_LOG_CONTENT=1`. Each line is signed with a key kept in a file beside the log, so edits, forged lines and lines cut off the end show. A program running as you can read that key, so it is not proof against your own account.
- **The setup page** listens only on `127.0.0.1`, loads nothing from the internet, and needs its own token to read
  or change anything. The token stops other web pages in your browser, and other user accounts that connect to its port;
  it is not a barrier against programs running as you, and a gap stays open on a shared computer
  ([the setup page's token](docs/guides/security.md#the-setup-pages-token)).
  The guarded address asks for no key, so other accounts can use a running model through it.
- **Network and files.** The code connects only to the hosts
  [listed here](docs/guides/security.md#which-hosts-the-launchpad-contacts), over HTTPS, and a test fails if it
  connects anywhere else. The launchpad writes inside its own folder except for the Guard's temporary password
  file. That file is anonymous on Linux and in a private folder on Windows and macOS. The launchpad needs no
  admin rights. `winget` and `brew` install llama.cpp system-wide.
- **`utils/` is standard library only**, and a source audit in the tests enforces it, along with bans on `shell=True`
  and `eval`.

**What it does not do:** it does not sandbox llama-server, it cannot see inside a model's weights, and it can miss a
very short connection. Files you put in `models/` yourself are not checksum-verified (their chat template is still
read). The Guard is off with `LP_GUARD=0`, with `LP_ALLOW_LAN=1` and a network `--host`, and `serve` says so when it starts. Without Python 3.14
or newer, `serve` does not start at all (not even with `LP_GUARD=0`: Python also judges your `EXTRA_ARGS`). To test a model you do not trust, use an
isolated or offline machine and keep an outbound firewall such as Little Snitch, LuLu, OpenSnitch or Windows Firewall
as a second, independent view.

</details>

<br>

## 🤝 Contributions

**For fork authors and AI agents.** The project is **not accepting contributions at the moment** ([CONTRIBUTING.md](CONTRIBUTING.md)); the guides are for
working on your own fork. Security problems: [SECURITY.md](SECURITY.md).

[AGENTS.md](AGENTS.md) is the entry for AI agents and fork authors: the rules and the map of the
code. [launchpad/tests/README.md](launchpad/tests/README.md) is the test workflow (test first: red, green, refactor), and
[docs/dev/backlog.md](docs/dev/backlog.md) lists what is open and [docs/dev/decisions.md](docs/dev/decisions.md) what the owner decided.

```bash
.venv/bin/python launchpad/tests/run.py   # Windows: .venv\Scripts\python.exe; offline, no GPU or llama.cpp needed
```

<br>

## 📣 Shout-outs

🙏 This project stands on [**llama.cpp**](https://github.com/ggml-org/llama.cpp): every model the launchpad runs, it runs
through `llama-server`. Huge fan of the ggml-org team (now part of HuggingFace + NVIDIA) and everyone who contributes there!

💖 Also a big fan of the [**Lemonade**](https://github.com/lemonade-sdk/lemonade) Project, developed under the sponsorship of AMD, which serves local LLMs from your own GPUs and NPUs. The launchpad does not use or install Lemonade; it is simply a project worth knowing if
local AI is your thing.

<br>

## License

**This project's own code**, everything in this repository (the launchers, `launchpad/`, the docs and the tests), is
licensed under the [Apache License 2.0](LICENSE), © 2026 Kunal Suri. The exception is the icons on the pages that come from
Feather, Lucide and Akar Icons: [NOTICE](NOTICE) names them and holds their licences.

<details>
<summary><b>Licences of the models and programs it downloads, installs or finds</b>: you are responsible for checking them</summary>

**That licence covers this code and nothing else.** The launchpad does not include or redistribute other programs or models:
it downloads, installs or starts them when you ask, and each keeps the licence its authors chose, which they can change.
**You are responsible for checking and following the licence of every model and program you use with it**, before you
use it and again before any commercial use. A model's licence matters most: some forbid commercial use, set user or
revenue limits, or add a use policy. A GGUF file made by a quantizer (ggml-org, bartowski, unsloth...) carries the
licence of the model it was made from.

The table below is a starting point, read from each project's own page on 2026-12-11. It is not legal advice, and it
can go out of date: the licence at the link is the one that counts.

| Component | How the launchpad uses it | Licence (2026-12-11) | Read it at |
| --- | --- | --- | --- |
| **Programs it installs or starts** | | | |
| llama.cpp (`llama-server`, `llama-bench`) | Installs the official release into `bin/`, or uses yours; runs every GGUF model | MIT | [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE) |
| Python 3.14 (CPython) | Installed by uv into `.python/`; runs the launchpad | PSF License Version 2 (parts under Zero-Clause BSD) | [python/cpython](https://github.com/python/cpython/blob/main/LICENSE) |
| uv | You install it; the launchers use it to set up Python | Apache-2.0 or MIT, your choice | [astral-sh/uv](https://github.com/astral-sh/uv) |
| Open WebUI | Installed on demand into `.external-apps/open-webui/` from PyPI, started behind the Guard ([guide](docs/guides/external-apps.md)) | **Open WebUI License** (BSD-3-Clause plus a branding clause: do not remove its name or logo above 50 users in 30 days without permission) | [LICENSE at v0.14.3](https://github.com/open-webui/open-webui/blob/v0.14.3/LICENSE) |
| MLflow | Installed on demand into `.external-apps/mlflow/` from PyPI, as a local trace server for agents ([guide](docs/guides/external-apps.md#mlflow-a-trace-server-for-your-agents)) | Apache-2.0 | [LICENSE.txt at v3.19.0](https://github.com/mlflow/mlflow/blob/v3.19.0/LICENSE.txt) |
| LiteParse | Runs the OCRia engine, in `.engines/ocria/` | Apache-2.0 | [run-llama/liteparse](https://github.com/run-llama/liteparse/blob/main/LICENSE) |
| ONNX Runtime | Downloaded by the OCRia engine's setup | MIT | [microsoft/onnxruntime](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) |
| transcribe.cpp | Runs the transcribe engine, in `.engines/transcribe/` (the `transcribe-cpp` package from PyPI) | MIT | [handy-computer/transcribe.cpp](https://github.com/handy-computer/transcribe.cpp/blob/main/LICENSE) |
| **Models it offers** | | | |
| OCRia-nano (OCR engine) | Downloaded by the OCRia engine's setup | **OCRia-nano Model License** (based on Open RAIL-M): free below $2M revenue and $2M funding; a commercial licence is needed above that, or for a product that competes with LlamaParse | [llamaindex/OCRia-nano](https://huggingface.co/llamaindex/OCRia-nano) |
| Nemotron 3.5 ASR streaming 0.6B (transcribe engine) | Downloaded by the transcribe engine's setup, as a GGUF file made by handy-computer from Nvidia's weights | **OpenMDW-1.1** (permissive: use, change and share freely, keep the licence and notices; no warranty; ends if you sue its providers over patents or copyright) | [OpenMDW-1.1](https://openmdw.ai/license/1-1/) |
| Qwen3 1.7B, 4B, 14B | The built-in list the setup page recommends from (three models, shown with their licence before you download; 14B only for computers with a lot of memory) | Apache-2.0 | [1.7B](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF), [4B](https://huggingface.co/ggml-org/Qwen3-4B-GGUF), [14B](https://huggingface.co/ggml-org/Qwen3-14B-GGUF) |
| Any other model | Found in Discover or a Hugging Face search, or put in `models/` by you | Its own (Gemma, Llama, research-only and other licences are common): read its Hugging Face page, and the original model's if it is a quantized copy | The model's page |
| **Programs it only finds or writes settings for** (it does not install them) | | | |
| Ollama | Found by `launchpad detect` | MIT | [ollama/ollama](https://github.com/ollama/ollama) |
| LM Studio | Found by `launchpad detect` | Its own terms of use | [lmstudio.ai/app-terms](https://lmstudio.ai/app-terms) |
| Unsloth | Found by `launchpad detect` | Apache-2.0 | [unslothai/unsloth](https://github.com/unslothai/unsloth) |
| Continue, aider | Settings to connect them | Apache-2.0 | [continuedev/continue](https://github.com/continuedev/continue), [Aider-AI/aider](https://github.com/Aider-AI/aider) |
| OpenCode | Settings to connect it | MIT | [anomalyco/opencode](https://github.com/anomalyco/opencode) |
| AnythingLLM | Settings to connect it | MIT | [Mintplex-Labs/anything-llm](https://github.com/Mintplex-Labs/anything-llm) |
| **Developer tools** (tests only, not the program) | | | |
| pytest, xterm.js | Test runner; terminal pictures in the docs | MIT | [pytest](https://github.com/pytest-dev/pytest), [xterm.js](https://github.com/xtermjs/xterm.js) |
| coverage.py, Playwright | Coverage; the real-browser checks | Apache-2.0 | [coverage.py](https://github.com/coveragepy/coveragepy), [Playwright](https://github.com/microsoft/playwright) |

</details>
