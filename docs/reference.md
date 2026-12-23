# Reference: commands, settings and fixes

Command-line tools, environment variables and troubleshooting. Back to the [documentation home](README.md).

## Command-line tools

There is one launcher: `launchpad.bat` on Windows, `./launchpad.sh` on Linux and macOS (`launchpad.command` to double-click on macOS); a tool is a word after it.
`--help` lists every flag.

```bash
./launchpad.sh setup --list            # recommendations for this machine, no download
./launchpad.sh setup --test            # re-run the speed test
./launchpad.sh setup --check-updates   # newer models that fit (serve also asks every CHECK_DAYS)
./launchpad.sh setup --discover --search coder --list   # search all of Hugging Face
./launchpad.sh setup --discover --ctx 16384 --json      # plan for 16k context, JSON output

./launchpad.sh radar --list                  # Discover in the terminal: what runs here (--view trending, makers, europe)
./launchpad.sh radar --refresh               # ask Hugging Face again (about 30 requests), then print
./launchpad.sh radar --changes               # what changed since the refresh before
./launchpad.sh radar --hub bonsai            # search all of Hugging Face (not only the lists), rated for this computer
./launchpad.sh radar --download REPO         # download, resumable and checksum-verified

./launchpad.sh detect --verbose        # every location checked, found or not
./launchpad.sh detect --json --strict  # for scripts: exit 1 if anything is missing

python launchpad/utils/gguf.py models/MODEL.gguf --ctx 32768 --cache-type-k q8_0   # memory needed at that context
python launchpad/utils/compare.py models/A.gguf models/B.gguf                      # same prompts, answers side by side
```

`gguf.py` sizes the cache for every type llama-server lists for `--cache-type-k/-v` (f32, f16, bf16, f8_e4m3, q8_0,
q4_0, q4_1, iq4_nl, q5_0, q5_1) and refuses any other name. "Serve all my models" adds `--sleep-idle-seconds 600`
(llama-server sleeps after 10 idle minutes) only when your llama-server's `--help` lists it.

`--discover` talks only to `huggingface.co` and reads each shown model's header (the first megabytes, by HTTP Range) to
size its context cache exactly; when it cannot, the table marks the figure as a rough estimate. The header's expert
counts also show a mixture of experts whose name does not say so (gpt-oss-20b), and its speed then follows the
parameters a token reads. Up to 5 models the first guess turned away as too big or too slow, whose weights could fit,
also get their header read, and are listed when it shows they run.

### Memory for built-in models

The built-in recommendations use cache dimensions recorded from the pinned Qwen3 files. The first 32 KiB of each
GGUF header gave 8 key/value heads per layer, key and value lengths of 128 and a training context of 40,960 tokens.
At 4,096 tokens the calculated f16 cache sizes are:

| Pinned GGUF | Layers | Cache |
| --- | ---: | ---: |
| [Qwen3 1.7B](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/blob/daeb8e2d528a760970442092f6bf1e55c3b659eb/Qwen3-1.7B-Q4_K_M.gguf) | 28 | 448 MiB |
| [Qwen3 4B](https://huggingface.co/ggml-org/Qwen3-4B-GGUF/blob/2f3b082b1356a6123f7ed71e65aea340da25d53c/Qwen3-4B-Q4_K_M.gguf) | 36 | 576 MiB |
| [Qwen3 14B](https://huggingface.co/ggml-org/Qwen3-14B-GGUF/blob/af3732ec4e23a1dfff21a0479cd3545ace763e38/Qwen3-14B-Q4_K_M.gguf) | 40 | 640 MiB |

Launchpad looks up the dimensions offline by the file hash in the catalog. For an unknown hash it estimates cache
size from parameter count. Total memory still includes the weights and an estimate of runtime overhead.

## Local files and upgrades

New checkouts use `config/` for saved choices, the generated router preset and the `.hardware.env` and `.system.env`
reports. Guard logs, rotations, alerts, the signing key and the signed end marker share `logs/`. Both directories
are private to the checkout and ignored by Git. Keep the key private.

Existing root-level profiles and Guard logs stay in use until moved. To organize them, stop every Launchpad session
and download. From the project root, preview the moves with `.venv/bin/python launchpad/tools/organize_local.py`
(Windows PowerShell uses `.\.venv\Scripts\python.exe launchpad\tools\organize_local.py`). Run the same command with
`--apply` to move the files together. The tool refuses conflicts and custom `STATE_FILE` or `LP_GUARD_LOG` locations.
Never combine two sets of signed logs. Keep a backup before moving an existing installation.

## Configuration

Environment variables, on every platform:

| Variable | Default | Meaning |
| --- | --- | --- |
| `HF_HOME` | `~/.cache/huggingface` | Home checks its `hub` folder for cached GGUF files |
| `HF_HUB_CACHE` | `hub` inside `HF_HOME` | Overrides the Hugging Face model cache path used for the inventory |
| `OLLAMA_MODELS` | Ollama’s standard model folders | Additional local Ollama store to check for model manifests on Home |
| `MODELS_DIR` | `models/` | Folder with your `.gguf` files |
| `LLAMA_SERVER` | auto-detected | Path to the `llama-server` program |
| `WHISPER_SERVER` | auto-detected | Path to whisper.cpp's `whisper-server` program (optional, for the Speech lab). On macOS and Linux, when its `--help` offers it (whisper.cpp v1.9.6 or newer), the setup page starts it on a private Unix socket that no web page can reach. Otherwise (Windows, or an older build) it starts it on `127.0.0.1` only, at port 8093 or the next free one, and the Speech lab's log says that any web page in your browser can reach it there ([security guide](guides/security.md#the-speech-labs-whisper-server)) |
| `PORT` | `8080` | The chat's port. With `serve`, the address you open: the Guard answers there, and `llama-server` itself is there only with `LP_GUARD=0`. With the setup page, `llama-server`'s own port; the guarded address is the next port up |
| `UI` | ask | `default`, `translation` or `tasks` (skips the menu) |
| `OPEN_BROWSER` | `1` | Open the browser when the server starts |
| `EXTRA_ARGS` | empty | Extra `llama-server` flags, e.g. `"-t 8 -c 8192"` (override remembered settings). llama.cpp's own environment settings (`LLAMA_ARG_*`, `LLAMA_API_KEY`) are not passed to a llama-server the launcher starts, since they would skip these checks; the log names any it left out |
| `CHECK_DAYS` | `7` | Days between new-model prompts (`0` = never) |
| `INCLUDE_ALL` | off | `1` = also suggest community fine-tunes and unknown authors |
| `LP_RAM_MB`, `LP_VRAM_MB` | detected | Override detected RAM / graphics memory |
| `LP_ALLOW_LAN` | off | `1` = allow a network `--host` in `EXTRA_ARGS` (refused otherwise: anyone on your network could use the model) |
| `LP_ALLOW_ANY_ARGS` | off | `1` = turn off the allowlist of `EXTRA_ARGS` flags, so other llama-server flags are passed on too. Still refused: flags that make llama-server download a model, a network `--host` unless `LP_ALLOW_LAN=1` is also set, and `--api-key` / `--api-key-file` whenever the launcher gives llama-server its own key (the setup page, and `serve` with the guard on; `LP_GUARD=0` lets you keep your own) |
| `LP_GPU_USABLE` | detected | With an NVIDIA graphics card: `1` = treat your llama.cpp build as able to use it, any other value = as unable (unset: decided by whether `llama-server --list-devices` shows a GPU backend) |
| `LLAMA_BENCH` | auto-detected | Path to the `llama-bench` program the speed test uses (it is looked for next to `llama-server`, on PATH and in `bin/` otherwise; a path that is not an executable file is skipped) |
| `LP_BAROMETER_OLLAMA` | `1` | `0` = the barometer does not read ollama.com's library page (one read per refresh); its Ollama tab then says it is off |
| `LP_HTTP_TIMEOUT` | `25` | Seconds to wait for each Hugging Face or Ollama lookup, as a whole number. A model download keeps its own fixed 60-second wait |
| `STATE_FILE` | `config/.launchpad-state` | The file where setup remembers your choices and the date of the last model check (lines of `key=value`). Keep the same path for launchers sharing a models folder. The adjacent `.lock`, `.download.lock`, `.compare.lock` and `.serve.N.lock` files coordinate writes, downloads, model comparisons and `serve`. They can stay in place after exit. The [Blind Test](guides/blind-test.md#what-is-saved) scoreboard is in a separate file beside it. |
| `LP_RADAR_DIR` | `data/hf_history/` | Folder for Discover data. Snapshots go in `barometer/` inside it. Created when missing |
| `MIN_DL` | `100` | The fewest downloads a Hugging Face repo needs to be suggested by the new-model check and by `--discover` |
| `EXCLUDE_RE` | the words `abliterated`, `uncensored`, `nsfw` | A regular expression (case does not matter): repos whose name matches are not suggested by the new-model check or `--discover`, nor listed in Discover's lists and sources, unless `INCLUDE_ALL=1` (or `--all` / `--author` for `--discover`) |
| `LP_MAX_LOOKUPS` | `20` | Most repos the new-model check (`--check-updates`) looks into, one request each (`--discover` has its own `--max-lookups`, default 30) |
| `NO_COLOR` | unset | Set to anything (even empty) = no colour in terminal output (colour is used only when the output is a terminal) |
| `HF_BASE` | `https://huggingface.co` | For developers and mirrors: where model files are downloaded from (`<HF_BASE>/<repo>/resolve/<revision>/<file>`; `main` for a model that is not in the built-in list). A mirror does not change what is checked: a built-in model must still match the hash in the catalog. Read once when the program starts. A redirect that leaves `https` is refused |
| `HF_API` | `https://huggingface.co/api` | For developers and mirrors: the Hugging Face API address for setup's lookups, checksum lookups, Discover and `radar --download`. Read once when the program starts |
| `CATALOG` | `launchpad/utils/models.catalog` | For developers: another curated model list to recommend from, in the same line format as that file (each line needs a `revision` and a `sha256`) |
| `LP_GUARD` | `1` | `0` = `serve` starts `llama-server` without the guard (`serve` needs Python 3.14 or newer either way) |
| `LP_GUARD_LOG` | `logs/.launchpad-guard.log` | Where the guard keeps its log; its key (`.key`) and end marker (`.tip`) sit beside it |
| `LP_GUARD_LOG_CONTENT` | off | `1` = the log also keeps the first 2000 characters of each prompt and reply (otherwise only who, which model, how many tokens, how long). About the log only: text in traces is `LP_TRACE_CONTENT` |
| `LP_TRACE_URL` | `http://127.0.0.1:5055` | Where the guard sends each exchange as a trace: a local MLflow ([Traces to MLflow](guides/security.md#traces-to-mlflow)). Only `http://127.0.0.1:PORT` or `http://localhost:PORT`; any other value is refused and nothing is sent. `off` = no traces, whatever the **Traces to MLflow** switch on the Guard page says (that switch is on by default and is remembered; [details](guides/security.md#traces-to-mlflow)) |
| `LP_TRACE_CONTENT` | off | `1` = each trace also carries the first 2000 characters of the prompt and of the reply and the tool arguments (otherwise model, tokens, time, status and tool names only). Separate from `LP_GUARD_LOG_CONTENT` |
| `LP_APPS_DIR` | `.external-apps` in the project folder | Where external apps (Open WebUI, MLflow) are installed: each gets its own environment and data there, and Open WebUI its Guard key. See [Install and run an app](guides/external-apps.md) |
| `LITEPARSE_MODEL_DIR` | `models/engines/` | Where the OCR engine keeps its model (LiteParse's own setting; the model is the `ocria-nano` folder inside it). The setup page's OCR screen looks there to say whether the model is installed, and the engine it starts reads it too. Set it before `--pull` and before starting the engine |
| `LP_GUARD_MODE` | `log` | `block` = the guard does not pass on a tool call that breaks an alert-level rule (also switchable on the Guard page) |

### The llama.cpp pin file (optional)

The file launchpad/utils/llama_pin.json is not a setting, and it is not in the repository unless you add it. When it exists, **Install llama.cpp** and **Update
llama.cpp** install the release it names, not the newest one, and accept an archive only if its SHA-256 equals the value
in the file; an archive the file does not list is refused. The format is
`{"tag": "b1234", "checked": "2026-12-01", "assets": {"<archive name>": "<64 hex characters>"}}`. A file that is not
valid stops the install. Without the file the newest build is installed, and only when GitHub lists a SHA-256 for it:
that checksum comes from GitHub's own reply, so it shows the download is intact, not that the release is trustworthy.
No build is ever installed on its size alone.

```bash
PORT=9000 UI=translation ./launchpad.sh serve
# Windows PowerShell:  $env:PORT = "9000"; launchpad.bat serve
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| **PowerShell: running scripts is disabled** | Use the `.bat` scripts (`launchpad.bat`), which pass `-ExecutionPolicy Bypass` for you, or run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`. |
| **Could not find llama-server** | On the setup page, under **Get llama.cpp**, press **Install llama.cpp** (on a Mac, **Install with Homebrew**) where it is offered (it installs it where it can, or shows the steps), or set `LLAMA_SERVER`. On Windows, open a new terminal after `winget`. |
| **"Another llama-server comes first"** after installing | A copy on your PATH (or in `LLAMA_SERVER`) is found before `bin/`. Remove it from PATH, or set `LLAMA_SERVER` to the `bin/` copy the page names. |
| **The Vulkan or CUDA build "did not start"** | Press **Install the CPU build instead**, or install your GPU driver (Linux Vulkan needs the system's Vulkan loader, e.g. `libvulkan1`). |
| **Port in use** | The setup page names the program holding it and offers the next free port. For the scripts, set `PORT=9000`. |
| **Model could not start** | The page shows llama-server's output. "failed to load model" usually means the model is too big for this computer's memory. |
| **Browser shows `File Not Found`** | Your llama.cpp build lacks the web chat files (some Homebrew builds). Choose **Translation**, or use a release build. |
| **No `.gguf` models found** | Run `launchpad`, or put a `.gguf` file in `models/`. |
| **Very slow replies** | The setup page's speed test names the cause it can check. Otherwise pick a smaller model, or try `EXTRA_ARGS="-t 8"`. |
| **Out of memory** | Pick a smaller model; `Q4_K_M` suits most machines. |
| **"This llama.cpp build cannot use your graphics card"** | The build is CPU-only, or has no backend for your card. The setup page's **Get llama.cpp** offers **Get a build that uses it** where it can install one here, or shows the steps. Then run the speed test again. |
| **Download stopped** or **Download failed** | Press **Resume download** or **Retry download**, respectively. **Continue from a terminal** shows the command to continue from a partial file. |
| **Discover could not reach Hugging Face** | It shows your last saved scan. Check your connection or proxy, then press **Refresh now**. |
| **`uv is needed ...` and nothing starts** | Install uv (`winget install --id astral-sh.uv`, `brew install uv`, or the [uv installer](https://docs.astral.sh/uv/getting-started/installation/)) and open a new terminal. The launcher then installs the project's own Python 3.14 and `.venv` by itself; it never uses a Python from your system. |
| **Setup of the project's Python failed** | The lines above that message are uv's. The first start needs the network (Python is downloaded once). To start over, delete the `.venv` and `.python` folders in the project and start again. |
| **`Waiting for another start ... to finish setting up`** | Two starts in one project folder set up `.venv` one after the other, using the folder `.venv.lock` while one does. The second waits for the first and then goes on. A lock left by a crashed start is removed by the next start on macOS and Linux; if the message says it gave up after about ten minutes, make sure no other start is running, delete the `.venv.lock` folder and start again. |
| **`Permission denied` on a `.sh` script** | `bash ./launchpad.sh`, or once: `chmod +x launchpad.sh launchpad.command`. |
| **macOS won't open a `.command` file** | ZIP downloads are quarantined. Right-click → **Open** once, or run `xattr -dr com.apple.quarantine .` in the project folder. |
| **Open WebUI** problems | The launchpad's own install: [Install and run an app](guides/external-apps.md). One you installed yourself: see [Open WebUI](guides/other-programs.md#open-webui): run it outside Docker and point it at the guarded address. |

