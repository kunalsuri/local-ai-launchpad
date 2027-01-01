# The setup page: full reference

Start it with `launchpad` ([how, for each OS](getting-started.md#1-open-the-setup-page)). It prints its address
(normally `http://127.0.0.1:8765/`) as a link that works once, and opens your browser.
Back to the [documentation home](README.md).

Reload and new tabs work in the same browser until Launchpad stops.
Start it again from the same account and project folder with the same requested port to reopen the running page.
The second launcher prints a new link, opens your browser and exits. With `--no-browser` it only prints the link.
Use this for another browser: open the new link there.
If another program uses the requested port, the first launcher tries the next 19 ports.
Use `--port 0` for a separate page on a port chosen by the computer.

## Design and theme

Two buttons at the right of the top bar change the look of every Launchpad page. The choice stays in this browser.

- **Console** or **Studio** is the design. Press it to change to the other one. On a narrow screen only its icon shows.
- **Auto**, **Dark** or **Light** is the theme. **Auto** follows your computer; in a link it is `theme=system`.

A link can set both, which helps in a demo: add `?design=studio&theme=dark` to the address of an open page, for example
`http://127.0.0.1:8765/?design=studio&theme=dark`. To change a colour or add a design, see
[the designs](../launchpad/ui/designs/README.md). llama.cpp's own chat page keeps its own look.

## Home (`/`)

The header links to **Home**, **My models**, **Discover**, **Labs**, **Settings** and **Guard**. Translate, Tasks and
Decisions keep those links when opened from Launchpad. A standalone `serve` session has no setup page to return to.

**Home** lists complete GGUF models in the configured folder and your library. The first model that is ready to run is
shown large, with its size, quantization and parameter count when the file says them. Right after a start fails it is labelled *Not running*, not ready. Use **Start the Model** to run it
with its saved or default settings, or **Configure** to review them first. The other models are listed below it, under *More Launchpad models*, each with
the same two buttons. While one runs, its actions and **Stop** appear above the list.

**This computer** on Home shows memory, graphics card and processor use, read from the same source as **This computer
now** on the Guard page, and reads them again every 5 seconds while Home is open. On macOS the processor
figure is the load per core, not a percentage (1 is every core busy). It leaves out any figure it could not
read, and shows the machine's memory, graphics card and thread count instead, followed by **GPU acceleration**
or **CPU mode** when the mode is known (the same wording as the Settings summary).

**Manage files** opens My models. With no models, Home opens the guided chooser. **Get a model** reopens it.

**Other local models** lists detected speech and OCR models, Ollama manifest names and GGUF files in common
LM Studio folders and the [Hugging Face cache shared by Lemonade](https://github.com/lemonade-sdk/lemonade/blob/main/docs/guide/faq.md).
Repeated cache revisions of the same repository and file appear once. **Where we looked** shows the locations and counts. These are local file checks.
A manifest can outlive a download. Use the owning app to manage its models. Custom folders outside those checks
may be missing.

## Get a model

- Choose what you will use the model for. The wizard recommends a model that fits and favours a suitable model on disk.
  The cards show file size, estimated memory at a 4K context, whether the model will use graphics or the processor,
  a speed estimate or an available local measurement, and the linked Hugging Face repository and licence. The wizard
  picks from a short built-in list (Qwen3 1.7B and 4B, and 14B for computers with a lot of memory), and **See other options** searches Hugging Face for more.
- **Get this model** downloads the files. For downloads started in the browser, **Stop download** keeps the partial
  file, **Resume download** continues it, and **Retry download** is available after a failure. **Use this model** uses
  a file already on disk after checking it. If the file does not match, Launchpad downloads a copy of the size shown.
  When available, `llama-bench` measures speed on this computer separately from the estimate.
- **The licence is shown before you download.** Each card says *Licence:* and the licence id its Hugging Face page
  states (`apache-2.0` for both built-in models). When that is not a common open licence (Apache-2.0, MIT, BSD, ISC), or
  the page has none on record for a model found by a search, the card asks you to read it before you use the model,
  with a link to the model's page. `model-setup` in a terminal prints the same line. Checking the licence is up to
  you: see the README's License section.
- Every download (page, `model-setup`, `radar --download`) is checked, and a file that does not match is not kept. A
  model from the built-in list is fetched from a fixed Hugging Face commit and checked against the hash in this app's
  catalog; if Hugging Face now lists another hash for it, nothing is downloaded. Any other model (from search or Discover)
  is checked against the hash Hugging Face publishes. A file with no published SHA-256 (every part of a split model needs
  its own) is not downloaded at all, and nothing is written to `models/`; the page says why.

## Discover (`/barometer`)

**Discover** in the top bar shows new releases from model makers, what is trending on Hugging Face and which models
can run on this computer. It opens the saved snapshot and shows its age. **Refresh now** updates the saved lists
with about 30 requests to Hugging Face, one at a time. `launchpad radar` prints the full lists in a terminal.

**Featured 10** starts with Google, Meta, Qwen (Alibaba), Microsoft, Mistral AI, Amazon, NVIDIA, DeepSeek, IBM Granite
and Hugging Face (SmolLM). This is a curated selection. A quantized copy counts by the original maker when known.
Choose **All makers** in the sidebar for the full saved lists, including added accounts and unattributed models.
Switching uses the existing snapshot. **Search Hugging Face** always searches the full Hub.

The lists only hold what the makers in `launchpad/utils/makers.json`, the three quantizers and the Hub's trending list
published, so a model from any other account (PrismML's Bonsai, for one) is not in them. **Search Hugging Face** asks
the whole Hub for GGUF repos whose name has your words (most downloaded first, about 12 requests, nothing saved) and
rates each one for this computer like a list row, with the same **Download** for a row whose files have a published
SHA-256. A word that is an account name also lists that account; `account/name` looks for that repository. When nothing
matches, it says where it looked. `launchpad radar --hub TEXT` does the same in a terminal. A row whose file is in a
format only a recent llama.cpp reads (the 1-bit `Q1_0`, from April 2026) says so: update llama.cpp first if it does not
load. Repos whose name matches `EXCLUDE_RE` (by default `abliterated`, `uncensored`, `nsfw`) are left out of the lists
and their sources, as in the new-model check, unless `INCLUDE_ALL=1`.

Speeds are estimates. `Q1_0`, `Q2_0` and `PTQ1_0` files have no fast processor code in llama.cpp, so the part of such a
model that runs on the processor gets a lowered estimate (measured on 4 cores: `PTQ1_0` ran at about a tenth of the
plain estimate). Other types were not measured and keep the plain estimate.

| View | Shows |
| --- | --- |
| Runs here (the first view) | Every model that runs here: those that run well, newest first (same day: the more downloaded), then those that run slowly |
| From the makers | Each maker's 5 newest models of any size; you can follow another Hugging Face account |
| Trending | Up to 20 models from the trending GGUF repos of all Hugging Face, then the trending lists of Unsloth, LM Studio community and ggml-org; copies of one model are one row with all their sources |
| Made in Europe | Models from the European makers in `launchpad/utils/makers.json` (each entry has its source), newest first |
| Ollama | For comparison only (a row links to the same model on Hugging Face when it is found); nothing is downloaded from Ollama |
| What changed | What entered, left or moved in each list since the refresh before |

The page has three parts, like My models: the views and filters on the left, the list in the middle, and a panel on
the right for the chosen model. On a narrow window the panel goes above the list, and on a phone the left side goes on
top and its groups scroll sideways. The filters narrow the four model lists all at once:

- **Search** (the bar above the list): every word must be in the model's name, its maker, its quantization or a source
  repository (any case).
- **Family** (Qwen, Llama, DeepSeek, Gemma, Mistral, Phi) and **Good for** (Coding, Reasoning, Agents, Creative, Chat,
  Mixture of experts), on the left, each with how many models of the open view it would leave. Family and Good for are
  read from the model's name, and Mixture of experts from its name, its architecture or its parameter counts (fewer
  active than total). They are not tested. A model counts for every family its name shows: *DeepSeek-R1-Distill-Qwen-7B* is DeepSeek and Qwen.
- **Sort**: the view's own order, most popular (downloads plus 20 per like), newest, fastest here (estimated), smallest
  file, or name. A model with nothing to compare (no file yet) goes last.
- **Clear filters** puts everything back. A filter stays as you move between views.

Choose a model's name (or press Enter on it) to show it in the panel: its labels, **Download & test** when it is
offered, its maker, parameters, uses, licence, release date, estimated speed here, best file, and the repositories it
comes from with their downloads. The first model of the list is shown when the page opens; a search shows its first
result.

Each row carries one label, an icon and words: a green tick "Runs well here", an amber "Tight fit" (it runs, but it
uses almost all the memory a model may use here, or its file is cut to about 2 bits; the row says which), an amber
triangle "Runs, but slowly", a
red cross "Too big here" (with what it needs and what this computer can give a model), an hourglass "No GGUF yet". A
padlock icon means Hugging Face publishes a SHA-256 for every file; only such a model that runs gets **Download &
test**, which starts the same download as the setup page. If a listing lacks exact sizes or checksums,
choose *Search for verified files* to fill in the model name, then *Search Hugging Face* to check current
file details. Some models may still have no verified download. Speeds are estimates until you run the speed test. If Hugging
Face does not answer, the saved snapshot stays and a banner says which lists are missing. Views have their own
addresses (`/barometer#trending`), so Back and Forward work; the old setup-page addresses `/#radar` and `/#history`
open this page.

## How will you use it? (presets)

**Start the Model** uses the saved or default settings. To change the preset, choose **Configure** on **Home** or
**Settings (change before you start)** on the launch screen.

| Preset | Flags |
| --- | --- |
| *Short chats* | `-c 4096` |
| *Long documents* | `-c 32768`, 8-bit key cache |
| *Fastest replies* | `-c 2048 -ngl 99`, only with a usable graphics card |
| *Let llama.cpp decide* | no flags; the default when your llama-server has `--fit` |

Each shows the memory it needs (the model's weights, context cache and overhead), and whether that fits your graphics
card or memory. The overhead is 600 MB, or 400 MB for a model with under 1 GB of weights (measured small models used
at most 215 MB more than weights and cache). Launchpad reads the model file's header to estimate the cache. **Startup command** shows the command
for the selected settings. A preset is offered only when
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

- **Why is it slow?** After a speed test under 15 tokens/s, the launch screen names the cause it can check on this
  computer: a graphics card your llama.cpp build cannot use, a model too big for the card, a model that takes most of
  your memory, or a run far below what this kind of computer usually manages.
- **What do these mean?** The recommended model's card explains its quantization (e.g. what 4-bit costs and saves),
  the memory it needs, and its speed in words per second against reading speed.
- **Image support:** for a vision model whose Hugging Face repository has a projector file (`mmproj`), the launch screen
  offers *Add image support*; the chat then starts with `--mmproj` (also from the serve scripts).

## Start the Model

On Linux, Launchpad asks the kernel to stop its model server if the launcher dies unexpectedly.
If the system blocks this protection, the model does not start and Launchpad shows an error.
Use the ordinary, unprivileged server executable. A program that changes privileges or starts a separate
background process can lose this protection. Linux closes the launcher's anonymous password file even if
the launcher dies during startup. Use **Stop** when possible. On Windows and macOS a forced exit can leave
the model server running or leave a temporary password file behind during startup.

llama.cpp answers only once a model is loaded into it, so this comes before any chat, translation or task:
**Start the Model** loads the model into `llama-server`, and the page says so above the button. Once the model runs,
you choose what to do with it (below). If you picked *Translation* on the first screen, **Translate** is offered first.

- Open **Startup command** to see how `llama-server` will start. **Command details** shows the command the server ran.
  The page uses `PORT` and `EXTRA_ARGS` from the environment, as the serve scripts do.
- It shows **Loading the model…**, **Model running**, **Model stopped** or **Model could not start**. On failure it
  shows llama-server's own output.
- When a chat model is running, three links open in a new tab and use that model:
  **Open the chat** (llama.cpp's own chat page), **Translate** ([the Translation page](guides/translation.md)) and
  **Tasks** ([summarize, explain code, rewrite](guides/tasks.md)). All three are on the guarded address, so each goes
  through the Guard. **Home** offers the same links while the chat runs.
- A native **decision model** (llama-server reports `decisions` and no `text` for it) is available too, but the page
  says "A decision model, not a chat": it answers typed questions at `/v1/systemone` and has no chat, so no
  **Open the chat**, **Translate** or **Tasks** link is offered. Instead it offers **Open Decisions**
  ([ask typed questions](guides/decision-models.md)), on the guarded address, and only while that address is up. A model that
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

The screen has three parts. On the left, **Show** picks the kind of file (All, Models, Image support, Unfinished), and
**Status**, **Family** and **Application** narrow the list further; each shows how many files it holds, and choosing
it again clears it. In the middle, one row per model gives its name, file, size, status and *Use this model*. Choose a
row to see everything about it in the panel on the right: its file, source, maker, parameters, quantization, family,
layers, trained context and estimated memory, with **Favourite**, **Pick to compare** and **Delete**. On a narrow
window the panel sits above the list.

Use **Add models** to find downloads, choose one file or scan an existing folder. In **Settings**, open
**Model locations** and choose **Add external drive** for removable storage. Paste a full path (including a mounted
network share) or choose **Browse**. Choose whether to include subfolders before scanning. To refresh after adding
files, choose **Scan folder**. Cancelling leaves the last completed scan of that folder intact.

Launchpad remembers paths and metadata in a local SQLite catalogue beside the setup state. It reads GGUF headers
and small file samples. A possible duplicate has the same size and matching samples. Verify both files before
deciding what to keep. Removing a location leaves every file in place. To rebuild the catalogue, quit Launchpad,
move the .library.sqlite3 file aside and add your locations again. This resets favourites and location preferences.

Choose **Use for downloads** on a personal folder to put future setup-page downloads in a dedicated subfolder.
The original models folder still works. Other applications keep control of their storage. Pick a detected store
in Settings to check its files. A manifest alone cannot run. A readable GGUF with a language model header may
still require a newer llama.cpp build. Hardware estimates use a 2,048-token context. Review your preset before starting.

**Stop the model before disconnecting a drive.** The server may read more data even after loading.
Reconnect the original drive to restore access. If the mount point changes and Launchpad cannot verify its
identity, remove the old location and add the new one. Only the original Launchpad folder offers file deletion,
comparison and router actions.

With llama-server available, choose *Use this model* on a complete model, then *Start the Model*.
If another model is running, choose *Stop* first. Once the selected model loads, open chat, Translate
or Tasks from this screen. Each uses the running model. Switching models requires no new download.

A file marked *Speed-up draft only* (a DFlash, EAGLE-3 or Gemma 4 assistant file) has no *Use this model* button.
It is not a model you can chat with: llama-server loads it only next to the model it was made for (`-md`), to make
that model reply faster. Started alone, llama-server stops with "requires ctx_other to be set".

A file marked *Needs another llama.cpp build* has no *Use this model* button either. Its header names a tensor type
that the official llama.cpp does not know (the list is the one of release b13368), for example the `PQ2_0` files of
Prism ML's Bonsai models. The official llama-server stops when it loads such a file. Get the same model in a common
type (such as `Q2_0` or `Q4_K_M`), or run it with the llama.cpp build its publisher names. The server refuses to start
such a file too, in a chat, a comparison or **Serve all my models**, with the same reason. If a start fails all the
same, the error names the first error line of llama-server's output.

A file marked *Shortcut: cannot start* is a symbolic link in the models folder. Launchpad does not start a model
through a shortcut: it can lead outside the folders you chose, and it can be changed to point at another file. Add
the folder of the original file in **Model locations** instead. **Delete** removes only the shortcut, and clearing
unfinished downloads leaves it alone.

- When you open **My models**, a `.gguf.part` file from the current Launchpad transfer shows *Downloading*.
  Other partial downloads show *Unfinished download*. A split model with missing parts still shows
  *Missing model components*. Reopen **My models** to refresh the list.

- A file that ends before its last tensor (an interrupted download copied in, a full disk) is shown as
  *Incomplete file: 1.6 GB of 23.4 GB*, read from the tensor table in its header. It cannot be compared or served;
  delete it or get the model again. `python launchpad/utils/gguf.py FILE` says the same and exits with 1.

- **Delete**, in the panel, asks first, then removes the model's files inside the models folder. **Models folder**
  shows the folder path.
- **Compare models** below the list explains how to compare models. Choose a model, choose **Pick to compare** in the
  panel, repeat for a second or third model, then choose **Compare these**. Two or three models answer the same prompts one after another, with one
  model in memory at a time. The page shows the answers side by side with llama-server's speed figures so you can
  judge the answers yourself. Stop the OCR and speech engines first. They cannot start while a comparison runs, because
  each holds a model in memory.
  Stop a model that [`serve`](guides/serve.md) runs in a terminal first.
  A comparison and a model download, started on the page or in a terminal, do not run at the same time: a download
  ends with a speed test that loads the model.
- **All my models at one address** below the list offers **Serve all my models**, which starts one llama-server for every
  model in llama.cpp's router mode (`--models-preset`,
  `--models-max 1`). A program asks for a model by name and llama.cpp loads it, one at a time. Needs a llama.cpp recent
  enough to have router mode; the page says so otherwise. When this llama.cpp lists `--sleep-idle-seconds` in its
  `--help`, the command also has `--sleep-idle-seconds 600`: after 10 minutes without a request llama-server goes to
  sleep, and the next request wakes it. The page says so only when the flag is in the command it shows; an older build
  keeps the model loaded until you stop the server, and the server log notes that the flag was not used.
  `--models-memory-margin` is not used: it would only unload models when memory runs short, with no way for this tool
  to know a safe margin, so one model at a time stays the rule.

## Settings (`/#settings`)

Older `/#tools` links still work. Launchpad checks the hardware when the setup server starts. **Sync hardware** repeats
the check and updates the saved profile used for new recommendations. It leaves a running model alone. Refresh Discover
to update saved ratings after a hardware change. **Check again** repeats the local software checks.

Under *This computer*, select **Export system JSON** to download `launchpad-system.json`.
Use **Sync hardware** first if you want a fresh reading. The file uses the last loaded profile.
It lists the operating system, CPU threads, memory and video memory in GB, and CPU or GPU mode.
The two GPU flags tell you whether the main and alternate graphics entries have names.
They do not count graphics cards. A `null` value means the page has no usable reading.
The page leaves out names, paths and credentials. It sends nothing when you export.
If the file does not appear, check your browser's download settings and try again.

The installed-tools list shows the version when available,
location and start or install instructions for Ollama, llama.cpp, LM Studio, Lemonade and Unsloth. The
llama.cpp card leads to its own view: **Install llama.cpp** when it is missing, **Check for an update** when it is
there ([Get llama.cpp](#get-llamacpp-llama)). Below the tools, **Apps you can install** (Open WebUI, and MLflow, the
trace server, which starts without a chat) can be installed, updated when the launchpad names a newer version,
started, opened in a new tab with **Open MLflow** or **Open WebUI**, and stopped
([Install and run an app](guides/external-apps.md)).

## Labs (`/#labs`)

Open **Speech lab**, **OCR** or **Blind Test** here. **Open Decisions** appears when the running model offers the native
[System-1 interface](guides/decision-models.md).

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
(a GGUF file, say) is listed with the reason. Start and stop `whisper-server` in **Speech lab**.

## OCR (`/ocr`)

Open **Labs** → **OCR** to extract text from a PDF or picture. See [OCR setup and troubleshooting](guides/ocr.md).

## Speech lab (`/speech`)

Open **Labs** → **Speech lab** to compare the same recording across running engines. See [engine setup, recording and results](guides/speech-lab.md).

## Blind Test (`/blind-test`)

Open **Labs** → **Blind Test** to let two of your models answer the same prompts and vote without their names. See
[how it works, the scoreboard and what is saved](guides/blind-test.md).

## Behaviour that applies everywhere

- **Every command shown is for your OS** and only uses programs that were found: the launcher for your OS
  ([which one](getting-started.md#1-open-the-setup-page)), `curl.exe` on Windows, `winget` / `brew` / `pip` only when they are installed.
- **Works on phones, tablets and desktops**, light and dark, keyboard and screen reader friendly; browser Back/Forward
  work, and each view has its own address you can bookmark.
- **Local & private:** listens only on `127.0.0.1`, loads nothing from the internet into the page, needs no npm or pip
  packages. Everything that changes something (download, install, start, stop) is a POST that needs the page's own
  token, and so is every read of its data. The token stops other web pages in your browser, and other user accounts
  that connect to its port; it is not a barrier against programs running as you, and a gap stays open on a shared computer
  ([the setup page's token](guides/security.md#the-setup-pages-token)).
