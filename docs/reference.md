# Reference: commands, settings and fixes

Command-line tools, environment variables and troubleshooting. Back to the [documentation home](README.md).

## Command-line tools

There is one launcher: `launchpad.bat` on Windows, and `./launchpad.sh` on Linux and macOS. On macOS you can also
double-click `launchpad.command`. A tool is a word after the launcher. `--help` lists every flag.

```bash
./launchpad.sh --version               # which version this is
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

- `gguf.py` accepts every cache type that llama-server lists for `--cache-type-k/-v`: f32, f16, bf16, f8_e4m3, q8_0,
  q4_0, q4_1, iq4_nl, q5_0 and q5_1. It refuses any other name.
- `--discover` contacts only `huggingface.co`. It reads the header of each model that it shows, to calculate the context
  cache exactly. When it cannot, the table marks the figure as a rough estimate.

### Memory for built-in models

Launchpad knows the cache size of its built-in models without a network. The figures come from the headers of the exact
files in the catalog. At 4,096 tokens, with an f16 cache:

| Pinned GGUF | Layers | Cache |
| --- | ---: | ---: |
| [Qwen3 1.7B](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/blob/daeb8e2d528a760970442092f6bf1e55c3b659eb/Qwen3-1.7B-Q4_K_M.gguf) | 28 | 448 MiB |
| [Qwen3 4B](https://huggingface.co/ggml-org/Qwen3-4B-GGUF/blob/2f3b082b1356a6123f7ed71e65aea340da25d53c/Qwen3-4B-Q4_K_M.gguf) | 36 | 576 MiB |
| [Qwen3 14B](https://huggingface.co/ggml-org/Qwen3-14B-GGUF/blob/af3732ec4e23a1dfff21a0479cd3545ace763e38/Qwen3-14B-Q4_K_M.gguf) | 40 | 640 MiB |

For any other file, Launchpad estimates the cache from the parameter count until it can read the header. The total memory
also includes the weights and an estimated overhead.

## Local files and upgrades

Two folders in the project hold your local files. Git ignores both.

- `config/`: your saved choices, the router preset, and the `.hardware.env` and `.system.env` reports.
- `logs/`: the Guard log, its older files, the alerts, the signing key and the end marker. Keep the key private.

Older checkouts have these files in the project folder itself. They stay in use. Never combine two sets of signed logs.

## Configuration

Environment variables, on every platform:

| Variable | Default | Meaning |
| --- | --- | --- |
| `MODELS_DIR` | `models/` | Folder with your `.gguf` files |
| `LLAMA_SERVER` | auto-detected | Path to the `llama-server` program |
| `LLAMA_BENCH` | auto-detected | Path to the `llama-bench` program for the speed test. Otherwise Launchpad looks next to `llama-server`, on PATH and in `bin/`. A path that is not an executable file is skipped |
| `WHISPER_SERVER` | auto-detected | Path to whisper.cpp's `whisper-server` (optional, for the Speech lab). How it is started, and who can reach it: [security guide](guides/security.md#the-speech-labs-whisper-server) |
| `PORT` | `8080` | The chat's port. With `serve`, the Guard answers on `PORT`; `llama-server` itself is there only with `LP_GUARD=0`. With the setup page, `llama-server` is on `PORT`, and the guarded address is the next port up |
| `UI` | ask | `default`, `translation` or `tasks` (skips the menu) |
| `OPEN_BROWSER` | `1` | Open the browser when the server starts |
| `EXTRA_ARGS` | empty | Extra `llama-server` flags, e.g. `"-t 8 -c 8192"`. They win over remembered settings. llama.cpp's own settings (`LLAMA_ARG_*`, `LLAMA_API_KEY`) are not passed on, because they would skip these checks; the log names any that were left out |
| `CHECK_DAYS` | `7` | Days between new-model prompts (`0` = never) |
| `INCLUDE_ALL` | off | `1` = also suggest community fine-tunes and unknown authors, and show names that `EXCLUDE_RE` matches |
| `MIN_DL` | `100` | The fewest downloads that a repository needs to be suggested by the new-model check or `--discover` |
| `EXCLUDE_RE` | the words `abliterated`, `uncensored`, `nsfw` | A regular expression; upper and lower case are the same. Repositories whose name matches are not suggested and not in Discover's lists, unless `INCLUDE_ALL=1` (or `--all` / `--author` for `--discover`) |
| `LP_MAX_LOOKUPS` | `20` | The most repositories that the new-model check (`--check-updates`) looks into, one request each. `--discover` has its own `--max-lookups`, default 30 |
| `LP_RAM_MB`, `LP_VRAM_MB` | detected | Use these figures for memory and graphics memory |
| `LP_GPU_USABLE` | detected | With an NVIDIA card: `1` = your llama.cpp build can use it, any other value = it cannot. Unset: Launchpad asks `llama-server --list-devices` |
| `LP_ALLOW_LAN` | off | `1` = allow a network `--host` in `EXTRA_ARGS`. Anyone on your network can then use the model |
| `LP_ALLOW_ANY_ARGS` | off | `1` = turn off the allowlist of `EXTRA_ARGS` flags. Still refused: flags that make llama-server download a model, a network `--host` unless `LP_ALLOW_LAN=1` is also set, and `--api-key` / `--api-key-file` when the launcher gives llama-server its own key (the setup page, and `serve` with the guard on) |
| `LP_GUARD` | `1` | `0` = `serve` starts `llama-server` without the guard |
| `LP_GUARD_MODE` | `log` | `block` = the guard does not pass on a tool call that breaks an alert-level rule. You can also change this on the Guard page |
| `LP_GUARD_LOG` | `logs/.launchpad-guard.log` | Where the guard keeps its log. Its key (`.key`) and end marker (`.tip`) are beside it |
| `LP_GUARD_LOG_CONTENT` | off | `1` = the log also keeps the first 2000 characters of each prompt and reply. Without it: only who, which model, how many tokens, how long |
| `LP_TRACE_URL` | `http://127.0.0.1:5055` | Where the guard sends traces: a local MLflow. Only `http://127.0.0.1:PORT` or `http://localhost:PORT`; any other value is refused. `off` = no traces, whatever the switch on the Guard page says ([Traces to MLflow](guides/security.md#traces-to-mlflow)) |
| `LP_TRACE_CONTENT` | off | `1` = each trace also holds the first 2000 characters of the prompt and of the reply, and the tool arguments. Separate from `LP_GUARD_LOG_CONTENT` |
| `LP_APPS_DIR` | `.external-apps` in the project folder | Where external apps (Open WebUI, MLflow) and their data are installed. See [Install and run an app](guides/external-apps.md) |
| `LITEPARSE_MODEL_DIR` | `models/engines/` | Where the OCR engine keeps its model, in the folder `ocria-nano`. Set it before `--pull` and before you start the engine |
| `LP_RADAR_DIR` | `data/hf_history/` | Folder for Discover data. Snapshots go into `barometer/` in it. Created when missing |
| `LP_BAROMETER_OLLAMA` | `1` | `0` = Discover does not read ollama.com's library page (one read per refresh). Its Ollama tab then says that it is off |
| `LP_HTTP_TIMEOUT` | `25` | Seconds to wait for each Hugging Face or Ollama lookup, as a whole number. A model download has its own fixed timeout of 60 seconds |
| `HF_HOME` | `~/.cache/huggingface` | Home looks in its `hub` folder for cached GGUF files |
| `HF_HUB_CACHE` | `hub` inside `HF_HOME` | Another path for that Hugging Face cache |
| `OLLAMA_MODELS` | Ollama’s standard model folders | One more Ollama folder in which Home looks for models |
| `STATE_FILE` | `config/.launchpad-state` | The file with your choices and the date of the last model check (lines of `key=value`). Use the same path for launchers that share a models folder. The `.lock` files beside it coordinate programs and can stay. The [Blind Test](guides/blind-test.md#what-is-saved) scoreboard is a separate file beside it |
| `NO_COLOR` | unset | Any value, even empty = no colour in the terminal |
| `HF_BASE` | `https://huggingface.co` | For developers and mirrors: where model files come from (`<HF_BASE>/<repo>/resolve/<revision>/<file>`). The checks stay the same: a built-in model must match the hash in the catalog. A redirect that leaves `https` is refused. Read once at the start |
| `HF_API` | `https://huggingface.co/api` | For developers and mirrors: the Hugging Face API address for lookups, checksums, Discover and `radar --download`. Read once at the start |
| `CATALOG` | `launchpad/utils/models.catalog` | For developers: another list of models to recommend, in the same format. Each line needs a `revision` and a `sha256` |

To set one:

```bash
PORT=9000 UI=translation ./launchpad.sh serve
# Windows PowerShell:  $env:PORT = "9000"; launchpad.bat serve
```

### The llama.cpp pin file (optional)

You can fix the llama.cpp release that Launchpad installs. Add the file launchpad/utils/llama_pin.json. It is not in the
repository.

```json
{"tag": "b1234", "checked": "2026-12-01", "assets": {"<archive name>": "<64 hex characters>"}}
```

- **With the file,** **Install llama.cpp** and **Update llama.cpp** install the release it names. The archive must be in
  the file, and its SHA-256 must match. A file that is not valid stops the install.
- **Without the file,** Launchpad installs the latest stable release, and only when GitHub lists a SHA-256 for it. That
  shows that the download is intact. It does not show that the release is trustworthy.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| **PowerShell: running scripts is disabled** | Use `launchpad.bat`. Or run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`. |
| **Could not find llama-server** | On the setup page, under **Get llama.cpp**, press **Install llama.cpp** (on a Mac, **Install with Homebrew**). If there is no button, follow the steps shown. Or set `LLAMA_SERVER`. On Windows, open a new terminal after `winget`. |
| **"Another llama-server comes first"** after installing | A copy on your PATH (or in `LLAMA_SERVER`) is found before `bin/`. Remove it from PATH, or set `LLAMA_SERVER` to the `bin/` copy that the page names. |
| **The Vulkan or CUDA build "did not start"** | Press **Install the CPU build instead**, or install your GPU driver. Linux Vulkan needs the system's Vulkan loader, e.g. `libvulkan1`. |
| **"This llama.cpp build cannot use your graphics card"** | The build is CPU-only, or has no support for your card. Under **Get llama.cpp**, press **Get a build that uses it**, or follow the steps shown. Then run the speed test again. |
| **Port in use** | The setup page names the program that holds the port and offers the next free one. For `serve`, set `PORT=9000`. |
| **Model could not start** | The page shows llama-server's output. "failed to load model" usually means that the model is too big for this computer's memory. |
| **Out of memory** | Choose a smaller model. `Q4_K_M` suits most machines. |
| **Very slow replies** | Run the speed test on the setup page: it names the cause that it can check. Or choose a smaller model, or try `EXTRA_ARGS="-t 8"`. |
| **Browser shows `File Not Found`** | Your llama.cpp build lacks the web chat files (some Homebrew builds). Choose **Translation**, or use a release build. |
| **No `.gguf` models found** | Run `launchpad`, or put a `.gguf` file in `models/`. |
| **Download stopped** or **Download failed** | Press **Resume download** or **Retry download**. **Continue from a terminal** shows the command for a partial file. |
| **Discover could not reach Hugging Face** | It shows your last saved scan. Check your connection or proxy, then press **Refresh now**. |
| **`uv is needed ...` and nothing starts** | Install uv (`winget install --id astral-sh.uv`, `brew install uv`, or the [uv installer](https://docs.astral.sh/uv/getting-started/installation/)) and open a new terminal. |
| **Setup of the project's Python failed** | The lines above that message are uv's. The first start needs the network. To start over, delete the `.venv` and `.python` folders in the project and start again. |
| **`Waiting for another start ... to finish setting up`** | Another start in this folder sets up `.venv` now. Wait for it. If the message says that it gave up (after about ten minutes), make sure that no other start runs, delete the `.venv.lock` folder and start again. |
| **`Permission denied` on a `.sh` script** | `bash ./launchpad.sh`, or once: `chmod +x launchpad.sh launchpad.command`. |
| **macOS won't open a `.command` file** | macOS quarantines ZIP downloads. Right-click → **Open** once, or run `xattr -dr com.apple.quarantine .` in the project folder. |
| **Open WebUI** problems | Installed by Launchpad: [Install and run an app](guides/external-apps.md#when-it-fails). Installed by you: run it outside Docker and point it at the guarded address ([Open WebUI](guides/other-programs.md#open-webui)). |
