# Run a model from the terminal

`serve` starts llama.cpp's `llama-server` with a model from your `models/` folder and opens an interface in your
browser. Use it once you have a model (the [setup page](../getting-started.md) gets one), when you want the **Tasks**
or **Translation** interface, or to start a model from a script. Back to the [documentation home](../README.md).

> **Screenshots and video:** not recorded yet; see [How the pictures are made](../media/README.md).

## Start it

| OS | Double-click | Or, in a terminal in the project folder |
| --- | --- | --- |
| Windows | `scripts\win\serve.bat` | `scripts\win\serve.bat` |
| macOS | `scripts/mac/serve.command` | `./scripts/unix/serve.sh` |
| Linux | none (use a terminal) | `./scripts/unix/serve.sh` |

## What happens

1. **It finds `llama-server`**: `LLAMA_SERVER` if set, then your PATH, then `bin/` in the project, then
   `~/llama.cpp/build/bin` (Linux and macOS). If none is found, it says where it looked and how to install one.
2. **It stops any `llama-server` already running**, by name, so the port is free. This includes one you started
   yourself, outside this project. Set `KILL_EXISTING=0` to keep it.
3. **Every `CHECK_DAYS` days** (7 by default; `0` turns it off), once the setup page or `model-setup` has run on
   this computer, it asks whether to
   check Hugging Face for newer models that fit this computer: `y` checks now, `n` asks again in `CHECK_DAYS` days,
   `never` stops asking, and anything else asks again next time. Then it carries on.
4. **Choose a model.** The menu lists the `.gguf` files in `MODELS_DIR` with their size. Move with ↑/↓, choose with
   Enter, quit with `q`. A model split into parts (`name-00001-of-00003.gguf`, …) is listed once, by its first part,
   and only when every part is there. Vision projector files (`mmproj`) are not listed as models.
5. **Choose an interface**, unless `UI` is set:

   | Interface | `UI=` | What opens |
   | --- | --- | --- |
   | *llama.cpp Default* | `default` | llama.cpp's own chat page |
   | *Translation* | `translation` | [Translate text](translation.md) |
   | *Tasks* | `tasks` | [Summarize, explain code, rewrite](tasks.md) |

6. **It starts `llama-server` behind the Guard** and opens your browser at `http://localhost:8080` (or `PORT`) when the
   model has loaded (`OPEN_BROWSER=0` to skip that). **Ctrl+C** stops it. [The Guard on `PORT`](#the-guard-on-port)
   says what that means.

## What it passes to llama-server

With the Guard (the default), the arguments are these, in this order. The key file is a new private file that `serve`
removes when `llama-server` stops, and the private port is one `serve` picks that is not `PORT`. (`--host 127.0.0.1`
comes twice, once from the Guard and once from the arguments `serve` built; both are the same address.)

```text
llama-server --api-key-file KEYFILE --host 127.0.0.1 --port PRIVATE_PORT -m MODELS_DIR/MODEL --host 127.0.0.1 [--path ui/INTERFACE] [--mmproj PROJECTOR] [SAVED SETTINGS] [EXTRA_ARGS]
```

With `LP_GUARD=0` (or a network `--host` with `LP_ALLOW_LAN=1`), there is no Guard and `llama-server` listens on `PORT`
itself:

```text
llama-server -m MODELS_DIR/MODEL --host 127.0.0.1 --port PORT [--path ui/INTERFACE] [--mmproj PROJECTOR] [SAVED SETTINGS] [EXTRA_ARGS]
```

- `--path` serves the Translation or Tasks page instead of llama.cpp's own.
- `--mmproj`: when a vision projector downloaded from the same Hugging Face repository as the model is in the models
  folder, and your `llama-server` lists `--mmproj` in its `--help`. The script says which it did.
- *Saved settings*: the settings you started this model with on the setup page (the presets, and the optional extras
  `--spec-type ngram-mod` and `--reasoning-budget`). They come before `EXTRA_ARGS`, so a flag you set there wins. A
  saved extra your `llama-server` does not list in `--help` is left out, and the rest are kept.
- `--api-key-file KEYFILE` is used when your `llama-server` lists it in `--help`. A build that lists only `--api-key`
  gets `--api-key KEY` on its command line instead, and a build that lists neither gets no key (`serve` says so).

## The Guard on `PORT`

By default `serve` runs `utils/guard_run.py`, which starts `llama-server` on a private port of its own and answers on
`PORT` itself: that is the address you open and the one programs (Open WebUI, OpenCode) should use. The key that
`llama-server`'s private port asks for is made and added by the launcher, so you never type it. It is kept in a private
file (`--api-key-file`) when your `llama-server` lists that flag, and on its command line otherwise. A program running as
you can still read it; see
[Models started from the terminal](security.md#models-started-from-the-terminal) for what the Guard checks and logs, the
key and its limits.

In the terminal you see these lines before the model has loaded:

- `Guard on: http://127.0.0.1:PORT (...)`, the guarded address and the log file.
- `Guard mode: log` (or `block`), and where that setting came from.
- `llama-server runs on private port N ...`, with where the key is kept.
- `Guard alert: ...` or `Guard warning: ...`, each text printed once, when the Guard finds something (for example in
  the model's chat template).

If `PORT` is already in use, `serve` says what holds it and stops. `LP_GUARD=0` starts `llama-server` on `PORT` with
no Guard, and `serve` says `The guard is OFF`; `LP_ALLOW_LAN=1` with a `--host` that is not this computer does the same,
because the Guard listens on this computer only.

## Settings

All optional, as environment variables, on every OS.

| Variable | Default | Meaning |
| --- | --- | --- |
| `MODELS_DIR` | `models/` | Folder with your `.gguf` files |
| `LLAMA_SERVER` | found as above | Path to the `llama-server` program |
| `PORT` | `8080` | The port you open: the Guard's address (with `LP_GUARD=0`, `llama-server`'s own) |
| `LP_GUARD` | `1` | `0` starts `llama-server` without the Guard |
| `UI` | ask | `default`, `translation` or `tasks`: skip the interface menu |
| `OPEN_BROWSER` | `1` | Open the browser when the server is ready |
| `KILL_EXISTING` | `1` | Stop a running `llama-server` first |
| `EXTRA_ARGS` | empty | More `llama-server` flags, e.g. `"-t 8 -c 8192"` |
| `CHECK_DAYS` | `7` | Days between new-model offers (`0` = never) |

```bash
PORT=9000 UI=translation ./scripts/unix/serve.sh
```

```powershell
$env:PORT = "9000"; $env:UI = "translation"; scripts\win\serve.bat
```

## From a script (Linux and macOS)

When it is not run in a terminal, `serve.sh` shows no menus. It reads the model's number from its input, then the
interface's number (if `UI` is not set), each counted from 1 in the order the menus would show them:

```bash
printf '1\n3\n' | OPEN_BROWSER=0 ./scripts/unix/serve.sh    # first model, Tasks
```

It ends with `llama-server`'s own exit status, so a script can tell whether it failed.

## When it fails

| It says | What to do |
| --- | --- |
| *Could not find llama-server* | On the setup page, under **Get llama.cpp**, press **Install llama.cpp** (on a Mac, **Install with Homebrew**) where it is offered (it installs it where it can, or shows the steps), or set `LLAMA_SERVER`. On Windows, open a new terminal after `winget`. |
| *No .gguf models found* | Get one on the setup page, or put a `.gguf` file in `models/`. In a terminal it offers to run `model-setup`. |
| The browser shows *File Not Found* | Your llama.cpp build has no built-in chat page (some Homebrew builds). Choose *Translation*, or use a release build. |
| The port is in use | Set `PORT=9000` (any free port). |

More in the [Troubleshooting reference](../reference.md#troubleshooting).
