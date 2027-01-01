# Run a model from the terminal

`serve` starts llama.cpp's `llama-server` with a model from your `models/` folder and opens an interface in your
browser. Use it once you have a model (the [setup page](../getting-started.md) gets one), when you want the **Tasks**
or **Translation** interface, or to start a model from a script. Back to the [documentation home](../README.md).

## Start it

In a terminal in the project folder. `launchpad` is the one launcher; the word `serve` makes it serve a model instead of
opening the setup page.

| OS | Command |
| --- | --- |
| Windows | `launchpad.bat serve` |
| macOS, Linux | `./launchpad.sh serve` |

## What happens

1. **It finds `llama-server`**: `LLAMA_SERVER` if set, then your PATH, then `bin/` in the project, then
   `~/llama.cpp/build/bin` (Linux and macOS). If none is found, it says where it looked and how to install one.
2. **It does not stop other `llama-server` processes.** If the port is taken, the Guard says which program holds it,
   and you decide what to stop (an older version stopped every `llama-server` by name; that setting, `KILL_EXISTING`,
   is gone).
3. **Every `CHECK_DAYS` days** (7 by default; `0` turns it off), once the setup page or `launchpad setup` has run on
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

6. **It starts `llama-server` behind the Guard** and opens your browser at `http://127.0.0.1:8080` (or `PORT`) when the
   model has loaded (`OPEN_BROWSER=0` to skip that). **Ctrl+C** stops it. [The Guard on `PORT`](#the-guard-on-port)
   says what that means. While it runs, the setup page does not start a model comparison or a blind test.

## What it passes to llama-server

With the Guard (the default), the arguments are these, in this order. The key file is a new private file that `serve`
removes when `llama-server` is ready or startup fails. On Linux, `llama-server` must be able to read it through
`/proc/PID/fd` during startup. The private port is one `serve` picks that is not `PORT`. (`--host 127.0.0.1`
comes twice, once from the Guard and once from the arguments `serve` built; both are the same address.)

```text
llama-server --api-key-file KEYFILE --host 127.0.0.1 --port PRIVATE_PORT -m MODELS_DIR/MODEL --host 127.0.0.1 [--path launchpad/ui/INTERFACE] [--mmproj PROJECTOR] [SAVED SETTINGS] [EXTRA_ARGS]
```

With `LP_GUARD=0` (or a network `--host` with `LP_ALLOW_LAN=1`), there is no Guard and `llama-server` listens on `PORT`
itself:

```text
llama-server -m MODELS_DIR/MODEL --host 127.0.0.1 --port PORT [--path launchpad/ui/INTERFACE] [--mmproj PROJECTOR] [SAVED SETTINGS] [EXTRA_ARGS]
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

Some builds of llama-server serve the chat page only as gzip. The Guard passes the browser's
`Accept-Encoding` header through on GET requests so those pages can load.

By default `serve` runs `launchpad/utils/guard_run.py`, which starts `llama-server` on a private port of its own and answers on
`PORT` itself: that is the address you open and the one programs (Open WebUI, OpenCode) should use. The key that
`llama-server`'s private port asks for is made and added by the launcher, so you never type it. It is kept in a private
file (`--api-key-file`) when your `llama-server` lists that flag, and on its command line otherwise. A program running as
you can still read it; see
[Models started from the terminal](security.md#models-started-from-the-terminal) for what the Guard checks and logs, the
key and its limits.

In the terminal you see these lines before the model has loaded:

- `Guard on: http://127.0.0.1:PORT (...)`, the guarded address and the log file.
- `Also on this address: Translation http://127.0.0.1:PORT/translation/, Tasks http://127.0.0.1:PORT/tasks/`: this
  project's two pages, served by the Guard and using the same model, whichever interface you chose.
- `Guard mode: log` (or `block`), and where that setting came from.
- `llama-server runs on private port N ...`, with where the key is kept.
- `Guard alert: ...` or `Guard warning: ...`, each text printed once, when the Guard finds something (for example in
  the model's chat template).

`serve` refuses to start while another model is in memory (another `serve`, the setup page's chat, a model comparison, a
blind test or a speed test), and says what to stop or wait for.

If `PORT` is already in use, `serve` says what holds it and stops. `LP_GUARD=0` starts `llama-server` on `PORT` with
no Guard, and `serve` says `The guard is OFF`; `LP_ALLOW_LAN=1` with a `--host` that is not this computer does the same,
because the Guard listens on this computer only.

## Settings

All optional, as environment variables, on every OS. All settings: [reference](../reference.md#configuration). For
example:

```bash
PORT=9000 UI=translation ./launchpad.sh serve
```

```powershell
$env:PORT = "9000"; $env:UI = "translation"; launchpad.bat serve
```

## From a script (Linux and macOS)

When it is not run in a terminal, `serve` shows no menus. It reads the model's number from its input, then the
interface's number (if `UI` is not set), each counted from 1 in the order the menus would show them:

```bash
printf '1\n3\n' | OPEN_BROWSER=0 ./launchpad.sh serve    # first model, Tasks
```

It ends with `llama-server`'s own exit status, so a script can tell whether it failed.

## When it fails

| It says | What to do |
| --- | --- |
| *Could not find llama-server* | On the setup page, under **Get llama.cpp**, press **Install llama.cpp** (on a Mac, **Install with Homebrew**) where it is offered (it installs it where it can, or shows the steps), or set `LLAMA_SERVER`. On Windows, open a new terminal after `winget`. |
| *No .gguf models found* | Get one on the setup page, or put a `.gguf` file in `models/`. In a terminal it offers to run `launchpad setup`. |
| The browser shows *File Not Found* | Your llama.cpp build has no built-in chat page (some Homebrew builds). Choose *Translation*, or use a release build. |
| The port is in use | Set `PORT=9000` (any free port). |

More in the [Troubleshooting reference](../reference.md#troubleshooting).
