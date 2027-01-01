# Getting started

From nothing to a first reply from a model running on your computer. It takes two downloads, llama.cpp (unless you
already have it) and one model (about 1–3 GB for the small models suggested first); chatting after that needs no
connection. Back to the [documentation home](README.md).

## What you need

- **uv**, nothing else. The launcher uses it to install the project's own Python 3.14 (into `.python/`) and build `.venv`
  from it, so you do not install Python or run `pip` yourself, and your system Python is never used. A start installs no Python packages.
  Install it with `winget install --id astral-sh.uv` (Windows), `brew install uv` (macOS) or the
  [uv installer](https://docs.astral.sh/uv/getting-started/installation/), then open a new terminal. The first start
  downloads Python, so it needs the network; every start after that only checks it, and fixes only what is missing.
- **An internet connection for the first run**, to download llama.cpp (unless you have it) and a model. The
  [hosts it contacts](guides/security.md#which-hosts-the-launchpad-contacts) are listed in one place.
- **Disk and memory for one model.** The setup page checks what fits before it suggests anything.

## Get the project

Use one of these:

- **With Git:** `git clone https://github.com/kunalsuri/local-ai-launchpad.git`
- **Without Git:** download the [ZIP file](https://github.com/kunalsuri/local-ai-launchpad/archive/refs/heads/main.zip)
  and unpack it.

Then open a terminal in the new folder: `local-ai-launchpad` (Git) or `local-ai-launchpad-main` (ZIP). If an old Git
cannot clone the project, update Git or use the ZIP.

## 1. Open the setup page

| OS | Double-click | Or, in a terminal in the project folder |
| --- | --- | --- |
| Windows | `launchpad.bat` | `launchpad.bat` |
| macOS | `launchpad.command` | `./launchpad.sh` |
| Linux | none (use a terminal) | `./launchpad.sh` |

Your browser opens the setup page, normally at `http://127.0.0.1:8765/` (if that port is taken, the next free one is
used, and the terminal prints the address). The page is served only to this computer. The terminal window that opened
keeps the page running: **Ctrl+C** in it stops the page.

The printed link works once. Reload and new tabs work in the same browser until Launchpad stops. If a page says *This
page is not signed in*, open the link from the terminal, or start Launchpad again: it prints a new link
([why](guides/security.md#the-setup-pages-token)).

*macOS: if the `.command` file will not open*, the ZIP download was quarantined. Right-click it, choose **Open** once,
or run `xattr -dr com.apple.quarantine .` in the project folder.

## 2. Get llama.cpp, if the page asks

The page looks for a working `llama-server` in `LLAMA_SERVER`, your PATH, the project's `bin/` folder and
`~/llama.cpp/build/bin`. When it finds none, or finds one that cannot use your graphics card, the **Get llama.cpp**
section of the page installs one where it can, or shows the steps:

- **Windows and Linux**: it downloads the official build for this computer (CUDA for NVIDIA, Vulkan for AMD and
  Intel Arc, otherwise CPU) into `bin/`, checks it, and keeps it only if `llama-server --version` runs. No
  administrator rights are needed, and nothing outside `bin/` changes.
- **macOS**: it runs `brew install llama.cpp` when Homebrew is installed, and shows the steps otherwise.

Already have llama.cpp? Check with `llama-server --version`; the page uses it.

## 3. Say what you will use it for

On your first visit, **Home** asks *What will you use it for?* Choose *General chat*, *Writing code*, *Translation*
or *Fastest replies*. If **Home** shows a model you already have, choose **Get a model** to see those choices again.
The recommendation favours a suitable model you already downloaded. It shows the file size, estimated memory at a 4K
context, where the model will run, and its estimated speed or a previous local measurement when available.

## 4. Get the model

Press **Get this model** (it reads **Use this model** when the file is already in `models/`). The download:

- can be interrupted with **Stop download** and continued with **Resume download**. If it fails, choose **Retry download**;
- is checked against the hash in this app's catalog (a model found by search or in Discover: the SHA-256 Hugging
  Face publishes for the file), and a file that does not match is not kept (a model with no checksum to check against
  is not downloaded, and the page says so);
- runs a local speed test when `llama-bench` is available. The next screen labels the result as a measurement.

The model is saved in the project's `models/` folder.

## 5. Start the model

When you see **Model downloaded** or **Model selected**, press **Start the Model** to use the model's saved or default
settings. To change a preset, open **Settings (change before you start)**. **Startup command** shows the command for
your choices. Launchpad saves the settings you start with for this model and uses them in the `serve` scripts too.
The [preset reference](setup-page.md#how-will-you-use-it-presets) explains each option.

The page says **Loading the model…**, then **Model running** and offers **Open the chat** for a chat model. If the page
says **Model could not start**, read llama-server's output. "Failed to load model" usually means the model is too big
for this computer's memory.

## 6. Chat

**Open the chat** opens llama.cpp's built-in chat page, served by `llama-server` on this computer. Type a message and
press Enter. While the chat runs, the setup page also shows the address and settings for other programs
([guide](guides/other-programs.md)).

**Stop** on the setup page stops the chat; so does stopping the setup page itself (Ctrl+C in its terminal). Closing
the browser tab does not.

## Next

- Run a model without the setup page, and choose the **Tasks** or **Translation** interface:
  [Run a model from the terminal](guides/serve.md).
- [Summarize, explain code, rewrite](guides/tasks.md) · [Translate text](guides/translation.md)
- Discover, My models, comparisons, Labs and Settings are covered in the [full reference](setup-page.md).
- Something went wrong: [Troubleshooting](reference.md#troubleshooting).
