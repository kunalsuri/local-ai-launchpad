# The setup page: full reference

Start it with `launchpad` ([how, for each OS](getting-started.md#1-open-the-setup-page)). It prints its address
(normally `http://127.0.0.1:8765/`) and opens your browser. Back to the [documentation home](README.md).

## Get a model

- Answers *"What will you use it for?"*, picks the model that fits your CPU/GPU/RAM, downloads it (resumable) and runs
  a speed test. It picks from a short built-in list (Qwen3 1.7B and 4B), and **See other options** searches Hugging Face
  for more.
- **The licence is shown before you download.** Each card says *Licence:* and the licence id its Hugging Face page
  states (`apache-2.0` for both built-in models). When that is not a common open licence (Apache-2.0, MIT, BSD, ISC), or
  the page has none on record for a model found by a search, the card asks you to read it before you use the model,
  with a link to the model's page. `model-setup` in a terminal prints the same line. Checking the licence is up to
  you: see the README's License section.
- Every download (page, `model-setup`, `radar --download`) is checked, and a file that does not match is not kept. A
  model from the built-in list is fetched from a fixed Hugging Face commit and checked against the hash in this app's
  catalog; if Hugging Face now lists another hash for it, nothing is downloaded. Any other model (a search, New models)
  is checked against the hash Hugging Face publishes. A file with no published SHA-256 (every part of a split model needs
  its own) is not downloaded at all, and nothing is written to `models/`; the page says why.

## New models (`/barometer`)

**New models** in the top bar shows what is new from the model makers and what is trending on Hugging Face, and
whether **this computer** can run each one. Opening it asks Hugging Face for nothing: it shows the last snapshot saved
on this computer, and how old it is. **Refresh now** is the only thing that asks (about 30 requests per click, one at a
time) and it never runs by itself. `launchpad radar` prints the same lists in a terminal.

The lists only hold what the makers in `launchpad/utils/makers.json`, the three quantizers and the Hub's trending list
published, so a model from any other account (PrismML's Bonsai, for one) is not in them. **Search Hugging Face** asks
the whole Hub for GGUF repos whose name has your words (most downloaded first, about 12 requests, nothing saved) and
rates each one for this computer like a list row, with the same **Download** for a row whose files have a published
SHA-256. A word that is an account name also lists that account; `account/name` looks for that repository. When nothing
matches, it says where it looked. `launchpad radar --hub TEXT` does the same in a terminal. A row whose file is in a
format only a recent llama.cpp reads (the 1-bit `Q1_0`, from April 2026) says so: update llama.cpp first if it does not
load.

| View | Shows |
| --- | --- |
| Runs here (the first view) | Every model that runs here: those that run well, newest first (same day: the more downloaded), then those that run slowly |
| From the makers | Each maker's 5 newest models of any size; you can follow another Hugging Face account |
| Trending | Up to 20 models from the trending GGUF repos of all Hugging Face, then the trending lists of Unsloth, LM Studio community and ggml-org; copies of one model are one row with all their sources |
| Made in Europe | Models from the European makers in `launchpad/utils/makers.json` (each entry has its source), newest first |
| Ollama | For comparison only (a row links to the same model on Hugging Face when it is found); nothing is downloaded from Ollama |
| What changed | What entered, left or moved in each list since the refresh before |

The filter bar above the four model lists narrows them all at once:

- **Search**: every word must be in the model's name, its maker, its quantization or a source repository (any case).
- **Family** (Qwen, Llama, DeepSeek, Gemma, Mistral, Phi) and **Good for** (Coding, Reasoning, Agents, Creative, Chat)
  are read from the model's name, and **Mixture of experts** from its name, its architecture or its parameter counts
  (fewer active than total). They are not tested. A model counts for every family its name shows: *DeepSeek-R1-Distill-Qwen-7B* is DeepSeek and Qwen.
- **Sort**: the view's own order, most popular (downloads plus 20 per like), newest, fastest here (estimated), smallest
  file, or name. A model with nothing to compare (no file yet) goes last.
- **Clear filters** puts everything back. A filter stays as you move between views.

Each row carries one label, an icon and words: a green tick "Runs well here", an amber triangle "Runs, but slowly", a
red cross "Too big here" (with what it needs and what this computer can give a model), an hourglass "No GGUF yet". A
padlock icon means Hugging Face publishes a SHA-256 for every file; only such a model that runs gets **Download &
test**, which starts the same download as the setup page. If a listing lacks exact sizes or checksums,
choose *Search for verified files* to fill in the model name, then *Search Hugging Face* to check current
file details. Some models may still have no verified download. Speeds are estimates until you run the speed test. If Hugging
Face does not answer, the saved snapshot stays and a banner says which lists are missing. Views have their own
addresses (`/barometer#trending`), so Back and Forward work; the old setup-page addresses `/#radar` and `/#history`
open this page.

## How will you use it? (presets)

Before starting, pick a preset:

| Preset | Flags |
| --- | --- |
| *Short chats* | `-c 4096` |
| *Long documents* | `-c 32768`, 8-bit key cache |
| *Fastest replies* | `-c 2048 -ngl 99`, only with a usable graphics card |
| *Let llama.cpp decide* | no flags; the default when your llama-server has `--fit` |

Each shows its exact command and the memory it needs (the model's weights + its context cache, worked out from the
model file's own header, + overhead), and whether that fits your graphics card or memory. A preset is offered only when
your llama-server lists its flags in `--help`. Advanced users can type a context length. The settings you start with are
remembered for that model, and the serve scripts use them too (before `EXTRA_ARGS`, so your own flags still win).

### Extras (optional)

Two choices sit under the presets and combine with any of them. Every command on the page includes what you chose, built
by the server, so what you see is what runs. They are remembered per model like the preset.

| Extra | Flags | What it is for |
| --- | --- | --- |
| *Faster replies when the answer repeats the input* | `--spec-type ngram-mod` | The server guesses the next words by finding the same words earlier in the conversation, so no second model is needed. It helps when the reply copies from what you gave the model: rewriting a text, explaining or editing code, summaries that quote. It does little for open conversation. |
| *Thinking models: think less, answer sooner* | `--reasoning-budget 1024` (*Think briefly*), `--reasoning-budget 0` (*Skip thinking*); *Let the model decide* passes nothing | Only for models that think before they answer; other models ignore it. A limit makes the answer come sooner but it can be less careful on hard questions. |

How much the first one helps depends on what you ask. **The page does not measure it** (the speed test runs
`llama-bench` on a made-up prompt and passes no `llama-server` flags), so try it on your own task and leave it off if it
does not help you.

Each is offered only when your `llama-server` lists what it needs in `--help`: `--spec-type` with `ngram-mod` among its
values, and `--reasoning-budget`. A build that does not shows the reason on the page instead (an older build may list
`--spec-type` without `ngram-mod`), and the command never contains the flag. A remembered extra that your current
`llama-server` no longer lists is left out when you start from the serve scripts; the rest of the saved settings are
still used.

## Explanations on the page

- **Why is it slow?** After a speed test under 15 tokens/s, the done screen names the cause it can check on this
  computer: a graphics card your llama.cpp build cannot use, a model too big for the card, a model that takes most of
  your memory, or a run far below what this kind of computer usually manages.
- **What do these mean?** The recommended model's card explains its quantization (e.g. what 4-bit costs and saves),
  the memory it needs, and its speed in words per second against reading speed.
- **Image support:** for a vision model whose Hugging Face repository has a projector file (`mmproj`), the done screen
  offers *Add image support*; the chat then starts with `--mmproj` (also from the serve scripts).

## Start the Model

llama.cpp answers only once a model is loaded into it, so this comes before any chat, translation or task:
**Start the Model** loads the model into `llama-server`, and the page says so above the button. Once the model runs,
you choose what to do with it (below). If you picked *Translation* on the first screen, **Translate** is offered first.

- The done screen starts `llama-server` with that model and shows the exact command first
  (`llama-server -m MODEL --port PORT`, plus `EXTRA_ARGS`, as the serve scripts do; `PORT` and `EXTRA_ARGS` come from
  the environment the page was started in).
- It shows *starting*, *running*, *stopped*, or *failed* with llama-server's own output.
- *Running* asks **What would you like to do?** with three links, each opening in a new tab and using that model:
  **Open the chat** (llama.cpp's own chat page), **Translate** ([the Translation page](guides/translation.md)) and
  **Tasks** ([summarize, explain code, rewrite](guides/tasks.md)). All three are on the guarded address, so each goes
  through the Guard. The banner at the top of the first screen offers the same links while the chat runs.
- A native **decision model** (llama-server reports `decisions` and no `text` for it) is *running* too, but the page
  says "A decision model, not a chat": it answers typed questions at `/v1/systemone` and has no chat, so no
  **Open the chat**, **Translate** or **Tasks** link is offered. Instead it offers **Open Decisions**
  ([ask typed questions](guides/decisions.md)), on the guarded address, and only while that address is up. A model that
  does both text and decisions keeps the links and gets **Open Decisions** too; a model that only writes text has none.
- **Stop** on the setup page stops only the chat this page started; so does stopping the setup page itself (Ctrl+C in its terminal). Closing
  the browser tab does not.
- If port 8080 is taken, the page says which program holds it and offers the next free port.
- **Use it from other programs:** while a chat runs, the page shows the address, key and model name for any
  OpenAI-API program, Open WebUI's connection settings, a Continue `config.yaml`, and the aider command (only when
  aider is installed).

## Get llama.cpp (`/#llama`)

Offered when no working `llama-server` is found (looked for in `LLAMA_SERVER`, your PATH, `bin/`,
`~/llama.cpp/build/bin`), or when the one found cannot use your graphics card.

- *Windows, Linux:* downloads the official build for this machine from
  [github.com/ggml-org/llama.cpp/releases](https://github.com/ggml-org/llama.cpp/releases) over HTTPS into `bin/`.
  It is always the build of the latest **stable** release (the one llama.cpp marks stable, which Homebrew ships too),
  never a daily build marked prerelease; when the stable release has no build for this machine, nothing is installed
  and the page says so:
  - CUDA for NVIDIA, with its CUDA runtime archive, and never newer than the CUDA your driver runs (`nvidia-smi` shows
    it); if the driver is too old for every CUDA build, Vulkan, with a note that a driver update gets CUDA;
  - Vulkan for AMD graphics (Windows and Linux), Intel Arc (Windows, found by name) or a GPU you declared with
    `LP_VRAM_MB`. Integrated Intel graphics keep the CPU build: they rarely run models faster than the processor;
  - otherwise CPU.

  No admin rights; nothing outside `bin/` changes. It checks the size, the SHA-256 and that `llama-server --version`
  runs before anything is moved into `bin/`. Without a SHA-256 there is no install: a build GitHub lists no checksum
  for is refused, and the page says nothing was installed. The checksum is the one GitHub lists for the file, unless
  the optional launchpad/utils/llama_pin.json exists: then that release is installed and only the checksums written
  in that file count ([Configuration](reference.md#configuration)). If a GPU build
  does not start, it offers the CPU build.
- *macOS:* runs `brew install llama.cpp` if Homebrew is installed; otherwise it shows the steps.
- If another `llama-server` comes first in the lookup order (`LLAMA_SERVER` or your PATH), the page says so: the serve
  scripts would use that one, not the copy in `bin/`.

### Is there a newer llama.cpp?

When a working `llama-server` is found, the page compares its build number (`llama-server --version` prints
`version: 5123 (abc1234)`) with the newest llama.cpp release tag (`b5200`), and says one of:

- *Update available: b5123 → b5200.* What comes with it depends on where the copy in use is:
  - in `bin/` (Windows, Linux): an **Update llama.cpp** button, which is the same download and checks as above. The
    newer build named is the one that download would install for this computer (its OS, chip and graphics card), so a
    brand-new release that has no archive for you yet is not announced;
  - installed by Homebrew: `brew upgrade llama.cpp`, only if `brew` was found;
  - installed by winget: `winget upgrade ggml.llamacpp`, only if `winget` was found;
  - any other copy: just the two builds. The page does not touch a program it did not install.

  For the last three the newer build is the newest release, and the page labels it "(newest release)".
- *Up to date.* A local build newer than the newest release (built from source) counts as up to date.
- *Could not check*, with the reason: no `llama-server` found, `--version` failed or printed no build number, or the
  release list on api.github.com could not be reached (including "timed out"). The page never guesses.

The release lookup is made when this view opens (not by the other screens), waits at most 8 seconds (one timeout
ends the lookup), is remembered for an hour (five minutes after a failure), and is not repeated while you watch an
install. `GET /api/llama` returns it as `update`, with the
places it looked.

## My models (`/#models`)

What is in the models folder, with size, origin, architecture and free disk space.

With llama-server available, choose *Use this model* on a complete model, then *Start the Model*.
If another model is running, choose *Stop* first. Once the selected model loads, open chat, Translate
or Tasks from this screen. Each uses the running model. Switching models requires no new download.

- A file that ends before its last tensor (an interrupted download copied in, a full disk) is shown as
  *Incomplete file: 1.6 GB of 23.4 GB*, read from the tensor table in its header. It cannot be compared or served;
  delete it or get the model again. `python launchpad/utils/gguf.py FILE` says the same and exits with 1.

- *Delete* asks first, then removes the model's files (only files inside the models folder).
- *Compare*: pick two or three models; they answer the same prompts one after another (only one is in memory at a
  time), and the answers are shown side by side with llama-server's own speed figures. There is no quality score: a
  few prompts cannot rank models, so you judge the answers.
- *Serve all my models*: one llama-server for every model, in llama.cpp's router mode (`--models-preset`,
  `--models-max 1`). A program asks for a model by name and llama.cpp loads it, one at a time. Needs a llama.cpp recent
  enough to have router mode; the page says so otherwise. When this llama.cpp lists `--sleep-idle-seconds` in its
  `--help`, the command also has `--sleep-idle-seconds 600`: after 10 minutes without a request llama-server goes to
  sleep, and the next request wakes it. The page says so only when the flag is in the command it shows; an older build
  keeps the model loaded until you stop the server, and the server log notes that the flag was not used.
  `--models-memory-margin` is not used: it would only unload models when memory runs short, with no way for this tool
  to know a safe margin, so one model at a time stays the rule.

## Tools (`/#tools`)

Ollama, llama.cpp, LM Studio and Unsloth: found or not, version, location, and how to start or install each one. The
llama.cpp card leads to its own view: **Install llama.cpp** when it is missing, **Check for an update** when it is
there ([Get llama.cpp](#get-llamacpp-llama)). Below the tools, **Apps you can install** (Open WebUI, and MLflow, the
trace server, which starts without a chat) can be installed, started, opened in a new tab with **Open MLflow** or **Open WebUI**, and stopped
([Install and run an app](guides/external-apps.md)).

The **whisper.cpp** card is optional: it is the program the Speech lab uses to turn speech into text, on this computer.
It looks for `whisper-server` in the `WHISPER_SERVER` setting, on your PATH, then in `bin/whisper/`, and lists every
place it looked when it finds none. **Install whisper.cpp** downloads the official release for Windows or Linux from
github.com/ggml-org/whisper.cpp (the CUDA build for an NVIDIA card, else the CPU build) into `bin/whisper/`, its own
folder because its libraries would clash with llama.cpp's in `bin/`. It checks the size and the SHA-256 of every file,
and checks that `whisper-server --help` lists the options the launchpad uses before anything is moved; if another
`whisper-server` comes first on your PATH, the card says so. macOS has no release build of `whisper-server`, so the card
gives the reason and no button there. Below it are the six models (tiny, base and small, each English only or many
languages, 78 to 488 MB, MIT licence): **Download** takes one from huggingface.co/ggerganov/whisper.cpp, one at a time,
and checks it against the SHA-256 Hugging Face publishes. A file in the models folder that is not a whisper.cpp model
(a GGUF file, say) is listed with the reason. Starting and stopping `whisper-server` is done on the Speech tab.

## OCR (`/ocr`)

The **OCR** tab in the header. **Start OCR model** starts the OCR engine on 127.0.0.1 (beside the chat model, not
instead of it), **Stop OCR model** stops it, and closing the setup page stops it too. While it runs, drop a PDF or a
picture to get its text as Markdown and plain text. Until the engine is set up, the page shows the commands to run once.
Everything it can say, and what to do: [Read the text of a scan or a photo](guides/ocr.md).

## Speech (`/speech`)

The **Speech** tab in the header. A lab, not a dictation tool: **Start whisper.cpp** and **Start transcribe.cpp**
start the two speech engines on this computer (each card offers its Start button only when that engine can run, and
otherwise says what is missing), **Record** sends the same microphone audio to every running engine, and the result
cards show each engine's text, the time to its first word and its speed. **Stop whisper.cpp**, **Stop transcribe.cpp**
and closing the setup page stop the engines. Everything it can say, and what to do:
[Compare speech-to-text engines](guides/speech-lab.md).

## Behaviour that applies everywhere

- **Every command shown is for your OS** and only uses programs that were found: the launcher for your OS
  ([which one](getting-started.md#1-open-the-setup-page)), `curl.exe` on Windows, `winget` / `brew` / `pip` only when they are installed.
- **Works on phones, tablets and desktops**, light and dark, keyboard and screen reader friendly; browser Back/Forward
  work, and each view has its own address you can bookmark.
- **Local & private:** listens only on `127.0.0.1`, loads nothing from the internet into the page, needs no npm or pip
  packages. Everything that changes something (download, install, start, stop) is a POST that needs the page's own
  token. The token stops other web pages in your browser; it is not a barrier against programs on this computer
  ([the setup page's token](guides/security.md#the-setup-pages-token)).
