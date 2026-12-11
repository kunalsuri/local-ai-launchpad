<div align="center">

# 🚀 local-ai-launchpad

**Local AI in one command.** Fresh models. Fresh llama.cpp. Inference you can watch.

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Platforms](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-blue)
![Powered by](https://img.shields.io/badge/powered%20by-llama.cpp-orange)
![Dependencies](https://img.shields.io/badge/runtime%20dependencies-none-brightgreen)

</div>

Run open LLMs on your own machine with [llama.cpp](https://github.com/ggml-org/llama.cpp)'s `llama-server`. It looks
at your RAM and GPU, finds a model that fits, downloads it, speed-tests it and opens a chat in your browser. Python
standard library only, no `pip install`. The model runs here. The launchpad's own code connects only to Hugging Face, GitHub, `127.0.0.1` and, to show a popularity list, `ollama.com`.

**New here?** [Getting started](docs/getting-started.md) goes from nothing to a first reply. Everything else is in the
[documentation](docs/README.md).

## ✨ Why this exists

| | The goal | What the code does about it | The honest limit |
| --- | --- | --- | --- |
| 🧠 | **Fresh models that fit *your* machine** | Asks Hugging Face live (radar, barometer, weekly check) for new GGUF models, rates each against your RAM, VRAM and context size, and hides what will not fit. | **Verified** means the bytes match the SHA-256 Hugging Face publishes, and no checksum means no download. It does not mean the publisher is trusted or the model is safe. |
| ⚡ | **Fresh llama.cpp** | Installs the official `ggml-org/llama.cpp` release for your OS and GPU into `bin/`, checks it before keeping it, and tells you when a newer build exists. | Windows and Linux only; macOS uses Homebrew's version. The update prompt lives on the setup page, not in the terminal flow. There is no rollback yet. |
| 🛡️ | **Inference you can watch** | The Guard binds llama-server to this computer, refuses flags that download or open the network, watches its sockets, reads the chat template inside the model file, and checks every agent tool call that goes through its guarded address. | It **detects**; it does not contain. Nothing blocks an outbound connection, and a connection shorter than the 3-second poll can be missed. |

A model file is numbers: it cannot open a socket by itself. The risks are **llama-server** (native code that parses the
file) and **agents** that act on the model's text. The Guard watches those two places. It cannot see inside the weights.

The full evidence, with every gap and what to build next, is in the [goals audit](docs/goals-audit.md).

## 📋 Contents

[Requirements](#-requirements) · [Start](#start) · [What you can do](#-what-you-can-do) ·
[Interfaces](#-interfaces) · [Use it from other programs](#-use-it-from-other-programs) ·
[Privacy and safety](#-privacy-and-safety) · [Develop](#-develop) · [License](#license)

## 🧰 Requirements

- **Python 3.14 or newer**, standard library only. CI tests Linux, macOS and Windows on 3.14.
- **llama.cpp's `llama-server`**: the setup page can get it for you.
- **Disk and memory for a model**: about 1–3 GB for the small models it suggests first. It checks what fits.

## Start

**Double-click `launchpad`** (or run it). It needs Python 3.14 or newer and nothing else.

| OS | Double-click | Or run |
| --- | --- | --- |
| Windows | `scripts\win\launchpad.bat` | `scripts\win\launchpad.bat` |
| macOS | `scripts/mac/launchpad.command` | `./scripts/unix/launchpad.sh` |
| Linux | | `./scripts/unix/launchpad.sh` |

It opens the setup page at `http://127.0.0.1:8765/`: get llama.cpp if it is missing (**Install llama.cpp**), get a model
that fits, press **Start chatting**. The chat it starts is llama-server itself on `localhost:8080`, which needs a hidden key when your
llama-server lists `--api-key` in its `--help`. In that case **Open the chat** goes to the guarded address instead
(the next port up, normally `http://127.0.0.1:8081`), and agents and other programs should use that one too.

**From a terminal instead**, the same steps:

```bash
./scripts/unix/model-setup.sh   # pick and download a model that fits (scripts\win\model-setup.bat on Windows)
./scripts/unix/serve.sh         # pick a model and an interface; serves it behind the Guard (scripts\win\serve.bat)
```

llama.cpp is also in `brew install llama.cpp` (macOS) and `winget install ggml.llamacpp` (Windows). To download a model by
hand, put any `.gguf` in `models/` ([models/README.md](models/README.md)); files you add yourself are not
checksum-verified. `detect-tools` (`.sh`, `.bat`, `.command`) lists Ollama, llama.cpp, LM Studio and Unsloth if you want
to see what is already installed.

## 🎛️ What you can do

The setup page (normally `http://127.0.0.1:8765/`) does all of this; the [full reference](docs/setup-page.md) lists
every option.

- **Get a model** for a stated use (chat, coding, translation…): resumable, SHA-256-checked download, then a real speed test.
- **See the cost before you choose**: presets for short chats, long documents or fastest replies, each with the exact
  command and the memory it needs, worked out from the model file's own header.
- **Get and update llama.cpp** (`/#llama`): official build for your GPU (CUDA, Vulkan or CPU), verified before it is kept.
- **Model radar and barometer** (`/#radar`, `/barometer`): what is new from the makers and the GGUF quantizers, rated
  for your computer with an icon and a word each (runs well, runs slowly, too big, no GGUF yet). It asks Hugging Face
  only when you press *Refresh now*.
- **My models** (`/#models`): sizes, free disk, delete, compare two or three models on the same prompts, serve several
  at one address.
- **Installed tools** (`/#tools`): Ollama, llama.cpp, LM Studio and Unsloth, found or not, and how to start each.
- **Guard** (`/guard`): the verdict, connections, agent activity and the log. See below.

Every command the page shows is for your OS and uses only programs it found.

## 💬 Interfaces

`serve` asks which one to open (or set `UI=`):

| Interface | What it is |
| --- | --- |
| **llama.cpp Default** | llama.cpp's own built-in web chat. |
| **Translation** | Language pairs, formal or informal register, and a history of your last 20 translations (kept in this browser only). |
| **Tasks** | *Summarize*, *Explain code*, *Rewrite*: open or drop a text or code file (up to 1 MB). |

## 🔌 Use it from other programs

`llama-server` serves an OpenAI-compatible API on this computer only. A model started with `serve` answers at
`http://localhost:8080/v1` through the Guard (any API key). The setup page shows the address, key and model name, and
ready settings for Open WebUI, Continue, aider and OpenCode (which asks before every edit, command or web fetch). See
[Use the model from other programs](docs/guides/other-programs.md).

## 🔒 Privacy and safety

What is built, in plain terms (details and limits: [Watch what the local AI does](docs/guides/security.md)):

- **Loopback only.** llama-server always gets `--host 127.0.0.1`. `EXTRA_ARGS` is checked against an allowlist; flags
  that would open it to the network or make it download a model are refused, with the reason.
- **The Guard watches** llama-server's sockets every 3 seconds (`lsof`, `ss` or `netstat`), the chat template stored in
  the model file (hidden instructions, web addresses, invisible characters), and every reply and tool call an agent
  gets through the guarded address. `serve` runs llama-server behind it on a private port with a fresh key, kept in a
  file other users cannot read when your llama-server takes `--api-key-file` (otherwise the key is on its command line,
  which other users can read; with neither flag there is no key). A program running as you can read the key and skip
  the Guard ([details](docs/guides/security.md#models-started-from-the-terminal)). `LP_GUARD_MODE=block` stops the worst tool calls.
- **A hash-chained log** keeps one metadata line per POST that llama-server answers: which model, token counts, time. No prompt or reply text
  unless you set `LP_GUARD_LOG_CONTENT=1`. The chain shows edits in the middle, not a rewrite of the whole file.
- **The setup page** listens only on `127.0.0.1`, loads nothing from the internet, and every action that changes
  something needs the page's own token. The token stops other web pages in your browser. It is not a barrier against
  programs on this computer: any program running as you can read it from `GET /api/state` and use the page's actions,
  including switching the Guard to log ([details](docs/guides/security.md)).
- **Network access is limited to** Hugging Face (models), GitHub releases (llama.cpp) and one read of `ollama.com`'s
  library page per barometer refresh (`LP_BAROMETER_OLLAMA=0` turns it off), over HTTPS; a test fails if the code
  connects anywhere else. The
  launchpad writes inside its own folder (the Guard's key file goes in a private temp folder), and needs no admin
  rights; `winget` and `brew` install llama.cpp system-wide.
- **`utils/` is standard library only**, and a source audit in the tests enforces it, along with bans on `shell=True`
  and `eval`.

**What it does not do:** it does not sandbox llama-server, it cannot see inside a model's weights, and it can miss a
very short connection. Files you put in `models/` yourself are not checksum-verified (their chat template is still
read). The Guard is off with `LP_GUARD=0`, with `LP_ALLOW_LAN=1` and a network `--host`, and `serve` says so when it starts. Without Python 3.14
or newer, `serve` does not start at all (not even with `LP_GUARD=0`: Python also judges your `EXTRA_ARGS`). To test a model you do not trust, use an
isolated or offline machine and keep an outbound firewall such as Little Snitch, LuLu, OpenSnitch or Windows Firewall
as a second, independent view.

## 🧪 Develop

Read [AGENTS.md](AGENTS.md) (the rules, each from a real bug) and [tests/README.md](tests/README.md) (test first: red,
green, refactor). The project is **not accepting contributions at the moment** ([CONTRIBUTING.md](CONTRIBUTING.md));
the guides are for working on your own fork. Security problems: [SECURITY.md](SECURITY.md).

```bash
python tests/run.py                    # same command on every OS and in CI (-k NAME, --repeat 5, --cov --min 85)
python tests/run.py --as mac           # pretend to be another machine: mac, mac-intel, linux, linux-arm
```

The tests run offline, without a GPU or llama.cpp. Commands, environment variables and fixes are in the
[reference](docs/reference.md).

```
models/      your .gguf files (git-ignored)          bin/     optional llama-server (git-ignored)
scripts/     launchers: win / mac / unix              ui/      setup page, translation, tasks (one HTML file each)
utils/       all Python, standard library only       tests/   tests, source audit, runner, fake machine
docs/        guides, setup page reference, media     tools/   docs-media: makes the docs' screenshots and videos
```

## License

[Apache License 2.0](LICENSE), © 2026 Kunal Suri. See [NOTICE](NOTICE).

llama.cpp, Open WebUI and the models you download are separate projects with their own licenses; this project does
not include them.
