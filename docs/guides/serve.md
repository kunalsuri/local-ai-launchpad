# Run a model from the terminal

`serve` starts a model from your `models/` folder and opens an interface in your browser. Use it to start the **Tasks** or
**Translation** interface directly, or to start a model from a script. You need a model first: the
[setup page](../getting-started.md) gets one. Back to the [documentation home](../README.md).

## Start it

In a terminal in the project folder:

| OS | Command |
| --- | --- |
| Windows | `launchpad.bat serve` |
| macOS, Linux | `./launchpad.sh serve` |

## What happens

1. **It finds `llama-server`** in `LLAMA_SERVER`, your PATH, `bin/`, or `~/llama.cpp/build/bin` (Linux and macOS). If
   there is none, it says where it looked and how to install one.
2. **It can ask about new models.** Every `CHECK_DAYS` days (7 by default; `0` = never), once you have used the setup page
   or `launchpad setup`, it offers to look on Hugging Face. `y` checks now, `n` asks again after that time, `never` stops
   the question, and anything else asks again next time.
3. **Choose a model.** Move with ↑/↓, choose with Enter, quit with `q`. The menu lists the `.gguf` files in `MODELS_DIR`.
   A model in several parts is listed once, and only when every part is there.
4. **Choose an interface**, unless `UI` is set:

   | Interface | `UI=` | What opens |
   | --- | --- | --- |
   | *llama.cpp Default* | `default` | llama.cpp's own chat page |
   | *Translation* | `translation` | [Translate text](translation.md) |
   | *Tasks* | `tasks` | [Summarize, explain code, rewrite](tasks.md) |

5. **The model starts behind the Guard.** When it has loaded, your browser opens `http://127.0.0.1:8080` (or your `PORT`).
   `OPEN_BROWSER=0` skips this. **Ctrl+C** stops the model.

**Only one model at a time.** `serve` does not start while another model is in memory: another `serve`, the setup page's
chat, a comparison, a blind test or a speed test. It says what to stop or wait for. It never stops another program itself.

## The Guard on `PORT`

By default the Guard answers on `PORT`. This is the address that you open, and the one that other programs use.
`llama-server` runs on a private port with its own key. Launchpad makes and adds this key, so you never type it.

You see these lines before the model has loaded:

| Line | Meaning |
| --- | --- |
| `Guard on: http://127.0.0.1:PORT (...)` | The guarded address and the log file |
| `Also on this address: ...` | The addresses of the Translation and Tasks pages. They use the same model |
| `Guard mode: log` (or `block`) | What the Guard does with a dangerous tool call, and where that setting came from |
| `llama-server runs on private port N ...` | The private port, and where the key is kept |
| `Guard alert: ...` or `Guard warning: ...` | The Guard found something. Each text is printed once |

- **If `PORT` is in use,** `serve` says what holds it and stops.
- **`LP_GUARD=0`** starts `llama-server` on `PORT` with no Guard. So does `LP_ALLOW_LAN=1` with a `--host` that is not this
  computer. `serve` then says `The guard is OFF`.
- **The key** is in a private file (`--api-key-file`) when your `llama-server` can use one. A program running as you can
  still read it. What the Guard checks, and its limits:
  [Models started from the terminal](security.md#models-started-from-the-terminal).

## What it passes to llama-server

With the Guard (the default):

```text
llama-server --api-key-file KEYFILE --host 127.0.0.1 --port PRIVATE_PORT -m MODELS_DIR/MODEL --host 127.0.0.1 [--path launchpad/ui/INTERFACE] [--mmproj PROJECTOR] [SAVED SETTINGS] [EXTRA_ARGS]
```

With no Guard:

```text
llama-server -m MODELS_DIR/MODEL --host 127.0.0.1 --port PORT [--path launchpad/ui/INTERFACE] [--mmproj PROJECTOR] [SAVED SETTINGS] [EXTRA_ARGS]
```

- **`--api-key-file`**: a private file, removed when `llama-server` is ready or the start fails. On Linux, `llama-server`
  must be able to read it through `/proc/PID/fd`. An older build gets `--api-key KEY` on its command line, or no key at
  all. `serve` says so.
- **`--path`**: the Translation or Tasks page, in place of llama.cpp's own.
- **`--mmproj`**: image support, when its file is in the models folder and comes from the same Hugging Face repository as
  the model.
- **Saved settings**: the preset and extras that you last used for this model on the setup page. `EXTRA_ARGS` come later,
  so they win. An extra that your `llama-server` does not know is left out.

## Settings

Settings are environment variables. All are optional. All settings: [reference](../reference.md#configuration). For
example:

```bash
PORT=9000 UI=translation ./launchpad.sh serve
```

```powershell
$env:PORT = "9000"; $env:UI = "translation"; launchpad.bat serve
```

## From a script (Linux and macOS)

Outside a terminal, `serve` shows no menus. It reads two numbers from its input: the model, then the interface (if `UI`
is not set). Each counts from 1, in the order of the menu:

```bash
printf '1\n3\n' | OPEN_BROWSER=0 ./launchpad.sh serve    # first model, Tasks
```

It ends with `llama-server`'s own exit status, so a script can see whether it failed.

## When it fails

| It says | What to do |
| --- | --- |
| *Could not find llama-server* | On the setup page, under **Get llama.cpp**, press **Install llama.cpp** (on a Mac, **Install with Homebrew**). If there is no button, follow the steps shown. Or set `LLAMA_SERVER`. On Windows, open a new terminal after `winget`. |
| *No .gguf models found* | Get a model on the setup page, or put a `.gguf` file in `models/`. In a terminal, `serve` offers to run `launchpad setup`. |
| The browser shows *File Not Found* | Your llama.cpp build has no chat page (some Homebrew builds). Choose *Translation*, or use a release build. |
| The port is in use | Set `PORT=9000`, or any other free port. |

More in the [Troubleshooting reference](../reference.md#troubleshooting).
