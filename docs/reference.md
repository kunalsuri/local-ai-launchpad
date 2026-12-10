# Reference: commands, settings and fixes

Command-line tools, environment variables and troubleshooting. Back to the [documentation home](README.md).

## Command-line tools

Each tool has a launcher in `scripts/win` (`.bat`), `scripts/unix` (`.sh`) and `scripts/mac` (`.command`, double-click).
`--help` lists every flag.

```bash
./scripts/unix/model-setup.sh --list            # recommendations for this machine, no download
./scripts/unix/model-setup.sh --test            # re-run the speed test
./scripts/unix/model-setup.sh --check-updates   # newer models that fit (serve also asks every CHECK_DAYS)
./scripts/unix/model-setup.sh --discover --search coder --list   # search all of Hugging Face
./scripts/unix/model-setup.sh --discover --ctx 16384 --json      # plan for 16k context, JSON output

./scripts/unix/radar.sh --dashboard             # trending models in the terminal
./scripts/unix/radar.sh --download REPO         # download, resumable and checksum-verified

./scripts/unix/detect-tools.sh --verbose        # every location checked, found or not
./scripts/unix/detect-tools.sh --json --strict  # for scripts: exit 1 if anything is missing

python utils/gguf.py models/MODEL.gguf --ctx 32768 --cache-type-k q8_0   # memory needed at that context
python utils/compare.py models/A.gguf models/B.gguf                      # same prompts, answers side by side
```

`gguf.py` sizes the cache for every type llama-server lists for `--cache-type-k/-v` (f32, f16, bf16, f8_e4m3, q8_0,
q4_0, q4_1, iq4_nl, q5_0, q5_1) and refuses any other name. "Serve all my models" adds `--sleep-idle-seconds 600`
(llama-server sleeps after 10 idle minutes) only when your llama-server's `--help` lists it.

`--discover` talks only to `huggingface.co` and reads each model's header (the first megabytes, by HTTP Range) to size
its context cache exactly; when it cannot, the table marks the figure as a rough estimate.

## Configuration

Environment variables, on every platform:

| Variable | Default | Meaning |
| --- | --- | --- |
| `MODELS_DIR` | `models/` | Folder with your `.gguf` files |
| `LLAMA_SERVER` | auto-detected | Path to the `llama-server` program |
| `PORT` | `8080` | Port for `llama-server` |
| `UI` | ask | `default`, `translation` or `tasks` (skips the menu) |
| `OPEN_BROWSER` | `1` | Open the browser when the server starts |
| `KILL_EXISTING` | `1` | Stop a running `llama-server` before starting |
| `EXTRA_ARGS` | empty | Extra `llama-server` flags, e.g. `"-t 8 -c 8192"` (override remembered settings) |
| `CHECK_DAYS` | `7` | Days between new-model prompts (`0` = never) |
| `INCLUDE_ALL` | off | `1` = also suggest community fine-tunes and unknown authors |
| `LP_RAM_MB`, `LP_VRAM_MB` | detected | Override detected RAM / graphics memory |
| `LP_ALLOW_LAN` | off | `1` = allow a network `--host` in `EXTRA_ARGS` (refused otherwise: anyone on your network could use the model) |
| `LP_GUARD` | on | `0` = `serve` starts `llama-server` without the guard (`serve` needs Python 3.14 or newer either way) |
| `LP_GUARD_LOG` | `.launchpad-guard.log` | Where the guard keeps its log |
| `LP_GUARD_LOG_CONTENT` | off | `1` = the log also keeps the first 2000 characters of each prompt and reply (otherwise only who, which model, how many tokens, how long) |
| `LP_GUARD_MODE` | `log` | `block` = the guard does not pass on a tool call that breaks an alert-level rule (also switchable on the Guard page) |

```bash
PORT=9000 UI=translation ./scripts/unix/serve.sh
# Windows PowerShell:  $env:PORT = "9000"; scripts\win\serve.bat
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| **PowerShell: running scripts is disabled** | Use the `.bat` scripts (`serve.bat`, `launchpad.bat`, `model-setup.bat`), which pass `-ExecutionPolicy Bypass` for you, or run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`. |
| **Could not find llama-server** | On the setup page, under **Get llama.cpp**, press **Install llama.cpp** (on a Mac, **Install with Homebrew**) where it is offered (it installs it where it can, or shows the steps), or set `LLAMA_SERVER`. On Windows, open a new terminal after `winget`. |
| **"Another llama-server comes first"** after installing | A copy on your PATH (or in `LLAMA_SERVER`) is found before `bin/`. Remove it from PATH, or set `LLAMA_SERVER` to the `bin/` copy the page names. |
| **The Vulkan or CUDA build "did not start"** | Press **Install the CPU build instead**, or install your GPU driver (Linux Vulkan needs the system's Vulkan loader, e.g. `libvulkan1`). |
| **Port in use** | The setup page names the program holding it and offers the next free port. For the scripts, set `PORT=9000`. |
| **Start chatting failed** | The page shows llama-server's output. "failed to load model" usually means the model is too big for this computer's memory. |
| **Browser shows `File Not Found`** | Your llama.cpp build lacks the web chat files (some Homebrew builds). Choose **Translation**, or use a release build. |
| **No `.gguf` models found** | Run `ui` or `model-setup`, or put a `.gguf` file in `models/`. |
| **Very slow replies** | The setup page's speed test names the cause it can check. Otherwise pick a smaller model, or try `EXTRA_ARGS="-t 8"`. |
| **Out of memory** | Pick a smaller model; `Q4_K_M` suits most machines. |
| **"GPU not used"** | Your llama.cpp build is CPU-only. Get a CUDA, Vulkan or Metal build: the setup page's **Get llama.cpp** offers one (**Get a build that uses it**) where it can install one here, or shows the steps. Then run the speed test again. |
| **Download stopped** | Press **Try again**, or run the command the page shows (`radar --download ...`): it continues the partial file. |
| **Radar could not reach Hugging Face** | It shows your last saved scan. Check your connection or proxy, then press **Sync now**. |
| **Python is missing, or older than 3.14** | Install Python 3.14 or newer from [python.org](https://www.python.org/downloads/), then check with `python3 --version` (`python --version` on Windows). |
| **`Permission denied` on a `.sh` script** | `bash scripts/unix/launchpad.sh`, or once: `chmod +x scripts/unix/*.sh scripts/mac/*.command`. |
| **macOS won't open a `.command` file** | ZIP downloads are quarantined. Right-click → **Open** once, or run `xattr -dr com.apple.quarantine .` in the project folder. |
| **Open WebUI** problems | See [Open WebUI](guides/other-programs.md#open-webui): run it outside Docker and point it at the guarded address. |

