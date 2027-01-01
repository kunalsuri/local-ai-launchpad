# The setup page: full reference

Start the page with `launchpad` ([how, for each OS](getting-started.md#1-open-the-setup-page)). Your browser opens.
The terminal also prints the address, normally `http://127.0.0.1:8765/`, as a link that works once.
Back to the [documentation home](README.md).

- **Reload and new tabs** work in the same browser until Launchpad stops.
- **To open the page again, or in another browser,** start Launchpad again from the same account, project folder and
  port. It prints a new link, opens your browser and exits. With `--no-browser` it only prints the link.
- **If another program uses the port,** the launcher tries the next 19 ports.
- **For a separate page,** use `--port 0`. The computer then chooses the port.

## Design and theme

Two buttons at the right of the top bar change the look of every Launchpad page. This browser remembers your choice.

- **Console** or **Studio** is the design. Press it to change to the other one. A narrow screen shows only its icon.
- **Auto**, **Dark** or **Light** is the theme. **Auto** follows your computer.

A link can set both. Add `?design=studio&theme=dark` to the address of an open page, for example
`http://127.0.0.1:8765/?design=studio&theme=dark`. In a link, **Auto** is `theme=system`. To change a colour or add a
design, see [the designs](../launchpad/ui/designs/README.md). llama.cpp's own chat page keeps its own look.

## Home (`/`)

The top bar links to **Home**, **My models**, **Discover**, **Labs**, **Settings** and **Guard**. Translate, Tasks and
Decisions show the same links when you open them from Launchpad. A page that `serve` starts has no setup page to go
back to.

**Your models.** Home lists the complete GGUF models in your models folder and your library.

- The first model that is ready is shown large. You see its size, quantization and parameter count when the file says
  them. After a failed start it says *Not running*.
- **Start the Model** runs it with its saved or default settings. **Configure** shows the settings first.
- The other models are below, under *More Launchpad models*, with the same two buttons.
- While a model runs, its actions and **Stop** are above the list.
- **Manage files** opens My models. **Get a model** opens the guided chooser. With no models, the chooser opens by
  itself.

**This computer.** Home shows the memory, graphics card and processor in use. It reads them every 5 seconds, from the
same source as **This computer now** on the Guard page.

- On macOS the processor figure is the load per core, not a percentage. 1 means that every core is busy.
- If Home cannot read a figure, it leaves it out. It then shows the machine's memory, graphics card and thread count,
  and **GPU acceleration** or **CPU mode** when it knows the mode.

**Other local models.** Home also lists models that other programs downloaded: speech and OCR models, Ollama models,
and GGUF files in the usual LM Studio folders and in the
[Hugging Face cache that Lemonade shares](https://github.com/lemonade-sdk/lemonade/blob/main/docs/guide/faq.md).

- **Where we looked** shows the places and the counts. Models in other folders can be missing.
- Home checks only local files. An Ollama name can stay in the list after its download is gone.
- Use the program that owns a model to manage it.

## Get a model

1. Choose what you will use the model for. Launchpad recommends a model that fits this computer. It prefers a suitable
   model that you already have.
2. Read the card. It shows:
   - the file size, and the estimated memory at a 4K context;
   - whether the model will use the graphics card or the processor;
   - an estimated speed, or a speed measured on this computer;
   - the Hugging Face repository and the licence.
3. Press **Get this model**. For a file that is already on your disk, press **Use this model**: Launchpad checks the
   file first. If it does not match, Launchpad downloads a copy of the size shown.

Launchpad recommends from a short built-in list: Qwen3 1.7B and 4B, and 14B for computers with a lot of memory.
**See other options** searches Hugging Face for more.

**During the download.** **Stop download** keeps the partial file, and **Resume download** continues it. After a
failure, press **Retry download**. When `llama-bench` is available, it then measures the speed on this computer.

**The licence.** Each card says *Licence:* and the licence id from Hugging Face (`apache-2.0` for the built-in models).
The common open licences are Apache-2.0, MIT, BSD and ISC. For any other licence, or when a model from a search has none
on record, the card asks you to read it first. `launchpad setup` in a terminal prints the same line. You must check the licence
yourself: see the License section of the README.

**The check of each file.** Launchpad checks every download, on the page and in a terminal. It does not keep a file
that does not match.

- **A built-in model** comes from a fixed Hugging Face commit. It must match the hash in this app's catalog. If Hugging
  Face now lists another hash, nothing is downloaded.
- **Any other model** must match the SHA-256 that Hugging Face publishes.
- **A file with no published SHA-256** is not downloaded, and the page says why. Every part of a split model needs its
  own SHA-256.

## Discover (`/barometer`)

**Discover** shows new models from their makers, what is trending on Hugging Face, and what can run on this computer.
It opens the saved lists and shows their age. **Refresh now** updates them with about 30 requests to Hugging Face, one
at a time. `launchpad radar` prints the full lists in a terminal.

**Whose models you see.** **Featured 10** is our own selection: Google, Meta, Qwen (Alibaba), Microsoft, Mistral AI,
Amazon, NVIDIA, DeepSeek, IBM Granite and Hugging Face (SmolLM). A quantized copy counts for its original maker when the
maker is known. Choose **All makers** for the full saved lists. This makes no new request.

| View | Shows |
| --- | --- |
| Runs here (the first view) | Every model that runs here. Models that run well come first, newest first. Slow ones follow |
| From the makers | The 5 newest models of each maker, of any size. You can follow another Hugging Face account |
| Trending | Up to 20 trending GGUF models from all of Hugging Face, then the trending lists of Unsloth, LM Studio community and ggml-org. Copies of one model are one row |
| Made in Europe | Models from the European makers in `launchpad/utils/makers.json`, newest first. Each maker there has its source |
| Ollama | Ollama's popular models, only to compare. A row links to the same model on Hugging Face when it is found. Nothing is downloaded from Ollama |
| What changed | What entered, left or moved in each list since the refresh before |

Each view has its own address (`/barometer#trending`), so Back and Forward work.

**Search all of Hugging Face.** The saved lists hold only the makers in `launchpad/utils/makers.json`, accounts that you
added, three quantizers and the trending list. **Search Hugging Face** finds the rest.

- It asks for GGUF repositories whose name has your words, most downloaded first. This takes about 12 requests, and
  nothing is saved.
- A word that is an account name also lists that account. `account/name` looks for that repository.
- It rates each result for this computer. When nothing matches, it says where it looked.
- `launchpad radar --hub TEXT` does the same in a terminal.

**Names that are left out.** Repositories whose name matches `EXCLUDE_RE` are not in the lists or their sources. The
default words are `abliterated`, `uncensored` and `nsfw`. `INCLUDE_ALL=1` shows them.

**Filter the list.** The filters are on the left, and work on the four model lists at once. A filter stays when you
change the view.

- **Search**, above the list: every word must be in the model's name, maker, quantization or source repository.
- **Family** (Qwen, Llama, DeepSeek, Gemma, Mistral, Phi) and **Good for** (Coding, Reasoning, Agents, Creative, Chat,
  Mixture of experts) come from the model's name. Mixture of experts also uses the architecture and the parameter
  counts. Nobody tested these uses. One model can be in two families: *DeepSeek-R1-Distill-Qwen-7B* is DeepSeek and
  Qwen.
- **Sort**: the view's own order, most popular (downloads plus 20 per like), newest, fastest here (estimated), smallest
  file, or name. A model without the figure goes last.
- **Clear filters** removes all filters.

**Look at one model.** Choose its name. The panel shows its labels, maker, parameters, uses, licence, release date,
estimated speed, best file and source repositories. On a narrow window the panel is above the list.

| Label in the list | Meaning |
| --- | --- |
| Green tick, *Runs well* | It fits, and it runs at a good speed |
| Amber, *Tight fit* | It runs, but it uses almost all the memory that a model may use here, or its file is cut to about 2 bits. The row says which |
| Amber triangle, *Slow* | It fits, but replies are slow |
| Red cross, *Too big* | The row says what it needs and what this computer can give |
| Hourglass, *No GGUF yet* | There is no file for llama.cpp yet |
| *Licence first* | Accept the licence on Hugging Face first |
| *Needs newer llama.cpp* | Your llama.cpp may not know this kind of model yet |
| *Size not listed* | Hugging Face gives no size, so there is no rating |
| Padlock | Hugging Face publishes a SHA-256 for every file |

**Download & test** starts the same download as the setup page. You see it only when the model runs here and has the
padlock. If a list has no exact sizes or checksums, choose *Search for verified files*, then *Search Hugging Face*. Some
models can still have no verified download.

**Speeds are estimates** until you run the speed test.

- `Q1_0`, `Q2_0` and `PTQ1_0` files have no fast processor code in llama.cpp. The part that runs on the processor gets a
  lower estimate, from a measurement on 4 cores. There, `PTQ1_0` ran at about a tenth of the plain estimate.
- Other types were not measured, and keep the plain estimate.
- A row says when its format needs a recent llama.cpp (the 1-bit `Q1_0`, from April 2026). If the model does not load,
  update llama.cpp first.

**If Hugging Face does not answer,** you keep the saved lists, and a banner says which ones are missing.

## How will you use it? (presets)

**Start the Model** uses the saved or default settings. To change them, choose **Configure** on **Home**, or
**Settings (change before you start)** on the launch screen.

| Preset | Flags |
| --- | --- |
| *Short chats* | `-c 4096` |
| *Long documents* | `-c 32768`, 8-bit key cache |
| *Fastest replies* | `-c 2048 -ngl 99`, only with a usable graphics card |
| *Let llama.cpp decide* | no flags; the default when your llama-server has `--fit` |

- **Memory.** Each preset shows the memory it needs, and whether that fits your graphics card or memory. The figure is
  the weights, the context cache and an overhead. Launchpad estimates the cache from the header of the model file. The
  overhead is 600 MB, or 400 MB for a model with under 1 GB of weights.
- **Startup command** shows the command for your choices.
- You see a preset only when your llama-server lists its flags in `--help`.
- Advanced users can type a context length.
- Launchpad remembers the settings for each model. `serve` uses them too. Your own `EXTRA_ARGS` still win.

### Extras (optional)

Two more choices are below the presets. You can use them with any preset. Launchpad remembers them for each model, and
every command on the page includes them.

| Extra | Flags | What it is for |
| --- | --- | --- |
| *Faster replies when the answer repeats the input* | `--spec-type ngram-mod` | The server guesses the next words from the same words earlier in the conversation. It needs no second model. It helps when the reply copies your text: a rewrite, a code edit, a summary that quotes. It does little for open conversation |
| *Thinking models: think less, answer sooner* | `--reasoning-budget 1024` (*Think briefly*), `--reasoning-budget 0` (*Skip thinking*); *Let the model decide* passes nothing | Only for models that think before they answer. Other models ignore it. The answer comes sooner, but it can be less careful on hard questions |

- **The page does not measure the first extra.** Try it on your own task. Turn it off if it does not help.
- You see an extra only when your `llama-server` lists what it needs in `--help`. Otherwise the page gives the reason.
- If a later `llama-server` no longer lists a saved extra, `serve` leaves it out and keeps your other settings.

## Explanations on the page

- **Why it is slow.** After a speed test under 15 tokens/s, the launch screen names the cause that it can check: a
  graphics card your llama.cpp build cannot use, a model too big for the card, a model that takes most of your memory,
  or a speed far below what this kind of computer usually reaches.
- **What do these mean?** The card of the recommended model explains its quantization, its memory and its speed in
  words per second.
- **Image support.** When the Hugging Face repository of a vision model has a projector file (`mmproj`), the launch
  screen offers *Add image support*. The chat, and `serve`, then start with `--mmproj`.

## Start the Model

llama.cpp answers only after it loads a model. So **Start the Model** comes before any chat, translation or task.

1. Press **Start the Model**. The page says **Loading the model…**, then **Model running**. Later it can say
   **Model stopped**. If it says **Model could not start**, it shows llama-server's own output.
2. Choose what to do. Each link opens a new tab and goes through the Guard:
   - **Open the chat**: llama.cpp's own chat page.
   - **Translate**: [the Translation page](guides/translation.md). It comes first if you chose *Translation* as the use.
   - **Tasks**: [summarize, explain code, rewrite](guides/tasks.md).
3. Press **Stop** when you finish. Ctrl+C in the setup page's terminal also stops the chat. Closing the browser tab does
   not. **Stop** stops only the chat that this page started.

**Good to know**

- **Startup command** shows how `llama-server` will start. **Command details** shows the command that ran. Both use
  `PORT` and `EXTRA_ARGS`, as `serve` does.
- If port 8080 is taken, the page names the program that holds it and offers the next free port.
- **Use it from other programs** shows the address, key and model name for any OpenAI-API program, and the settings for
  [Open WebUI, Continue, aider and others](guides/other-programs.md).
- **A decision model** answers typed questions and has no chat. The page says "A decision model, not a chat" and offers
  only **Open Decisions** ([guide](guides/decision-models.md)), while the guarded address is up. A model that does both
  gets all the links.

**If Launchpad ends unexpectedly**

- **Linux:** the system stops the model server too. If the system blocks this protection, the model does not start and
  the page shows an error. Use the ordinary, unprivileged `llama-server`. A program that changes privileges or starts a
  separate background process can lose this protection.
- **Windows and macOS:** a forced exit can leave the model server running. During startup, it can also leave a temporary
  password file behind. Use **Stop** when you can.

## Get llama.cpp (`/#llama`)

You see this when no working `llama-server` is found, or when the one found cannot use your graphics card. Launchpad
looks in `LLAMA_SERVER`, your PATH, `bin/` and `~/llama.cpp/build/bin`.

**macOS.** The page runs `brew install llama.cpp` when Homebrew is installed. Otherwise it shows the steps.

**Windows and Linux.** The page downloads the official build from
[github.com/ggml-org/llama.cpp/releases](https://github.com/ggml-org/llama.cpp/releases) into `bin/`. It needs no
administrator rights and changes nothing outside `bin/`.

| Your computer | Build |
| --- | --- |
| NVIDIA | CUDA, never newer than your driver runs. If the driver is too old for every CUDA build: Vulkan, with a note that a driver update gets CUDA |
| AMD graphics, Intel Arc (Windows), or a GPU you declared with `LP_VRAM_MB` | Vulkan |
| Anything else, also integrated Intel graphics | CPU. Integrated graphics are rarely faster than the processor |

- **Only the latest stable release** is installed, never a daily build. If that release has no build for this machine,
  nothing is installed, and the page says so.
- **Checks:** the size, the SHA-256, and that `llama-server --version` runs. Only then does the build go into `bin/`.
  Without a SHA-256 there is no install.
- The SHA-256 comes from GitHub, unless you added
  [the optional pin file](reference.md#the-llamacpp-pin-file-optional).
- If a GPU build does not start, the page offers the CPU build.
- If another `llama-server` comes first in `LLAMA_SERVER` or your PATH, the page says so. `serve` then uses that one,
  not the copy in `bin/`.

### Is there a newer llama.cpp?

The page compares the build number of your `llama-server` with the newest release, and says one of these:

- ***Update available: b5123 → b5200.*** What you can do depends on where your copy is:

  | Your copy | What the page offers |
  | --- | --- |
  | In `bin/` (Windows, Linux) | **Update llama.cpp**, with the same download and checks as above. It names only a build that it can install on this computer |
  | From Homebrew | `brew upgrade llama.cpp`, if `brew` was found |
  | From winget | `winget upgrade ggml.llamacpp`, if `winget` was found |
  | Any other copy | Only the two build numbers. Launchpad does not touch a program that it did not install |

  For the last three, the page labels the newer build "(newest release)".
- ***Up to date.*** A build that is newer than the newest release also counts as up to date.
- ***Could not check***, with the reason. The page never guesses.

The page asks GitHub only when you open this view, and waits at most 8 seconds. It remembers the answer for an hour, or
for five minutes after a failure.

## My models (`/#models`)

**Find a file.** On the left, **Show** picks the kind of file (All, Models, Image support, Unfinished). **Status**,
**Family** and **Application** make the list shorter. Choose one again to clear it.

**Look at a file.** Choose a row. The panel on the right shows its file, source, maker, parameters, quantization,
layers, trained context and estimated memory at a 2,048-token context. It also has **Favourite**, **Pick to compare**
and **Delete**. On a narrow window the panel is above the list.

**Use a file.** Choose *Use this model*, then *Start the Model*. If another model runs, choose *Stop* first. You need
no new download to change models.

**Delete a file.** **Delete** asks first. Then it removes the model's files from the models folder. **Models folder**
shows where that folder is.

### Add files from other folders

1. Choose **Add models**, or open **Model locations** in **Settings**. For removable storage, choose
   **Add external drive**.
2. Paste a full path, or choose **Browse**. A mounted network share works too. Choose whether to include subfolders.
3. Scan the folder. After you add files later, choose **Scan folder** again. If you cancel a scan, the last complete scan
   stays.

- **Files stay where they are.** Launchpad remembers paths and details in a local SQLite file beside its saved
  settings. If you remove a location, every file stays in place.
- **Use for downloads** puts future downloads from the setup page into a subfolder of that location.
- **Stop the model before you disconnect a drive.** The server can read more data after it loads. Connect the same drive
  again to get access back. If Launchpad cannot verify the drive, remove the old location and add the new one.
- You can start a model from any of these folders. But **Delete**, **Compare models** and **Serve all my models** work only
  with Launchpad's own models folder.
- **A possible duplicate** has the same size and matching samples. Check both files before you delete one.
- A file that Launchpad can read can still need a newer llama.cpp.
- **To build the list again,** quit Launchpad, move the .library.sqlite3 file away and add your locations again. You lose
  your favourites and location choices.

### Files that cannot start

These files have no *Use this model* button:

| The page says | Why, and what to do |
| --- | --- |
| *Downloading* | Launchpad is getting this file now. Open **My models** again to update the list |
| *Unfinished download* | A partial file from before. Get the model again to continue it, or delete it |
| *Missing model components* | A split model without all its parts |
| *Incomplete file: 1.6 GB of 23.4 GB* | The file ends too early. Delete it, or get the model again. `python launchpad/utils/gguf.py FILE` says the same and exits with 1 |
| *Speed-up draft only* | A DFlash, EAGLE-3 or Gemma 4 assistant file. It makes another model faster (`-md`) and cannot chat alone |
| *Needs another llama.cpp build* | The official llama.cpp does not know a tensor type in this file, for example `PQ2_0` from Prism ML's Bonsai models. Launchpad checks against release b13368. Get the model in a common type such as `Q4_K_M`, or use the build that its publisher names |
| *Insufficient hardware* | The model needs more memory than this computer can give it. Choose a smaller one |
| *Storage offline* | The drive or folder is not connected. Connect it again |
| *llama.cpp unavailable* | [Get llama.cpp](#get-llamacpp-llama) first |
| *Shortcut: cannot start* | A symbolic link. It can lead outside your folders, and it can change. Add the folder of the original file in **Model locations**. **Delete** removes only the shortcut |

The server also refuses a file that needs another build: in a chat, in a comparison and in **Serve all my models**.

### Compare models

1. Stop the OCR and speech engines, and any model that [`serve`](guides/serve.md) runs in a terminal.
2. Choose a model, then **Pick to compare** in the panel. Do this for two or three models.
3. Choose **Compare these**.

The models answer the same prompts one after another, with one model in memory at a time. The page shows the answers and
the speeds side by side. You judge the answers. The engines cannot start during a comparison. A comparison and a model
download cannot run at the same time, because a download ends with a speed test.

### All my models at one address

**Serve all my models** starts one llama-server for every model (llama.cpp's router mode). A program asks for a model by
name, and llama.cpp loads it, one at a time. This needs a recent llama.cpp; the page says so when yours is too old.

After 10 minutes without a request, llama-server sleeps (`--sleep-idle-seconds 600`). The next request wakes it. An older
build without this flag keeps the model loaded until you stop the server.

## Settings (`/#settings`)

**This computer.** Launchpad checks the hardware when it starts.

- **Sync hardware** checks it again and updates the profile for new recommendations. A running model continues. Then
  refresh Discover to update its saved ratings.
- **Export system JSON** saves `launchpad-system.json` in your browser's downloads. It uses the last profile, so press
  **Sync hardware** first for fresh figures. The file holds the operating system, CPU threads, memory and video memory
  in GB, and CPU or GPU mode. Its two GPU flags say whether the main and the other graphics entry have a name; they do
  not count cards. `null` means that there is no usable reading. The file has no names, paths or credentials, and nothing
  is sent.

**Local AI programs.** The list shows the version, the location, and how to start or install Ollama, llama.cpp,
LM Studio, Lemonade and Unsloth. **Check again** repeats the check. The llama.cpp card offers **Install llama.cpp** or
**Check for an update** ([Get llama.cpp](#get-llamacpp-llama)).

**Apps you can install.** Here you install, update, start, open and stop Open WebUI and MLflow
([guide](guides/external-apps.md)). MLflow starts without a chat.

## Labs (`/#labs`)

Open **Speech lab**, **OCR** or **Blind Test** here. **Open Decisions** is here too when the running model is a
[decision model](guides/decision-models.md).

The **whisper.cpp** card is optional. The Speech lab uses this program to turn speech into text on this computer.

- **Find it.** Launchpad looks in `WHISPER_SERVER`, your PATH and `bin/whisper/`. If it finds none, it lists where it
  looked. If another `whisper-server` comes first on your PATH, the card says so.
- **Install whisper.cpp** (Windows and Linux) gets the official release from github.com/ggml-org/whisper.cpp: the CUDA
  build for an NVIDIA card, otherwise the CPU build. Launchpad checks the size, the SHA-256 and the program's options
  first. Then it puts the files into `bin/whisper/`.
- **macOS** has no release build of `whisper-server`. The card says so and has no button.
- **Models.** **Download** gets one of six models (tiny, base and small; English only or many languages; 78 to 488 MB;
  MIT licence) from huggingface.co/ggerganov/whisper.cpp. Launchpad checks it against the SHA-256 that Hugging Face
  publishes. A file that is not a whisper.cpp model is listed with the reason.

Start and stop `whisper-server` in **Speech lab**.

## OCR (`/ocr`)

Open **Labs** → **OCR** to get the text of a PDF or picture. See [OCR setup and troubleshooting](guides/ocr.md).

## Speech lab (`/speech`)

Open **Labs** → **Speech lab** to compare speech engines on one recording. See
[engine setup, recording and results](guides/speech-lab.md).

## Blind Test (`/blind-test`)

Open **Labs** → **Blind Test** to let two models answer the same prompts, and vote without their names. See
[how it works, the scoreboard and what is saved](guides/blind-test.md).

## Behaviour that applies everywhere

- **Every command is for your OS.** It uses only programs that were found.
- **Any screen.** The pages work on phones, tablets and desktops, in light and dark, with a keyboard and with a screen
  reader. Each view has its own address, so Back, Forward and bookmarks work.
- **Local and private.** The page listens only on `127.0.0.1`. It loads nothing from the internet and needs no npm or
  pip packages.
- **The page's token.** Everything that changes something (download, install, start, stop) needs the token, and so does
  every read of your data. The token stops other web pages in your browser, and other user accounts that connect to its
  port. It is not a barrier against programs running as you, and a gap stays open on a shared computer
  ([the setup page's token](guides/security.md#the-setup-pages-token)).
