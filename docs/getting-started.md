# Getting started

Go from nothing to a first reply from a model on your own computer. You download two things: llama.cpp, unless you have
it, and one model (about 1–3 GB for the small ones). After that, you can chat without a connection. Back to the
[documentation home](README.md).

## What you need

- **uv.** Install it, then open a new terminal:
  - Windows: `winget install --id astral-sh.uv`
  - macOS: `brew install uv`
  - Linux, or any system: the [uv installer](https://docs.astral.sh/uv/getting-started/installation/)
- **An internet connection for the first run.** See [the hosts it contacts](guides/security.md#which-hosts-the-launchpad-contacts).
- **Disk and memory for one model.** The setup page checks what fits before it suggests a model.

You do not install Python yourself. At the first start, the launcher uses uv to put Python 3.14 into the project folder
(`.python/` and `.venv`). It never uses your system's Python.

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

Your browser opens the setup page, normally at `http://127.0.0.1:8765/`. If that port is taken, the next free one is
used, and the terminal prints the address. Only this computer can open the page.

- **Keep the terminal window open.** It runs the page. **Ctrl+C** in it stops the page.
- **The printed link works once.** Reload and new tabs work in the same browser until Launchpad stops. If a page says
  *This page is not signed in*, start Launchpad again: it prints a new link ([why](guides/security.md#the-setup-pages-token)).
- **If macOS does not open the `.command` file,** right-click it and choose **Open** once. Or run
  `xattr -dr com.apple.quarantine .` in the project folder. macOS quarantines ZIP downloads.

## 2. Get llama.cpp, if the page asks

llama.cpp is the program that runs the model. If you already have it, the page uses it. If not, or if your copy cannot use
your graphics card, go to **Get llama.cpp** on the page:

- **Windows and Linux**: it downloads the official build for this computer into `bin/` and checks it. You need no
  administrator rights, and nothing outside `bin/` changes.
- **macOS**: it runs `brew install llama.cpp` when Homebrew is installed. Otherwise it shows the steps.

[More about builds, checks and updates](setup-page.md#get-llamacpp-llama)

## 3. Say what you will use it for

On your first visit, **Home** asks *What will you use it for?* Choose *General chat*, *Writing code*, *Translation* or
*Fastest replies*. If **Home** shows a model that you already have, press **Get a model** to see these choices.

The page then recommends a model that fits. It shows the file size, the estimated memory, and the speed.

## 4. Get the model

Press **Get this model**. If the file is already in `models/`, the button is **Use this model**.

- You can stop with **Stop download** and continue with **Resume download**. After a failure, press **Retry download**.
- Launchpad checks the file against a known SHA-256, and does not keep a file that does not match. It does not download a
  model without a checksum.
- When `llama-bench` is available, a speed test follows. The next screen shows the result.

The model is now in the project's `models/` folder.

## 5. Start the model

When you see **Model downloaded** or **Model selected**, press **Start the Model**. The page says **Loading the model…**,
then **Model running**.

- To change a preset first, open **Settings (change before you start)**
  ([what each preset does](setup-page.md#how-will-you-use-it-presets)). Launchpad remembers your settings for this model.
- If the page says **Model could not start**, read llama-server's output. "Failed to load model" usually means that the
  model is too big for this computer's memory.

## 6. Chat

Press **Open the chat**. llama.cpp's own chat page opens. Type a message and press Enter.

To stop, press **Stop** on the setup page, or Ctrl+C in its terminal. Closing the browser tab does not stop the model.

## Next

- [Summarize, explain code, rewrite](guides/tasks.md) · [Translate text](guides/translation.md)
- [Use the model from other programs](guides/other-programs.md)
- [Run a model from the terminal](guides/serve.md), without the setup page
- [Full reference of the setup page](setup-page.md): Discover, My models, comparisons, Labs and Settings
- Something went wrong: [Troubleshooting](reference.md#troubleshooting)
