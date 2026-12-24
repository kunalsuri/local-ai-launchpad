# Install and run an app: Open WebUI and MLflow

The launchpad can install Open WebUI, a chat app with conversation history and document upload, into the project folder,
start it, and point it at your local model through the Guard. It can install [MLflow](#mlflow-a-trace-server-for-your-agents)
the same way: a trace server that shows what your agents did. Back to the [documentation home](../README.md).

Open WebUI is not part of this project. Its code is downloaded on your computer from PyPI, and it keeps its own
licence. What the recipe says is in [launchpad/external-apps/open-webui/README.md](../../launchpad/external-apps/open-webui/README.md).

## What you need

- The launchpad working, with a model you can chat with ([Getting started](../getting-started.md)).
- A network connection for the install. The install is large (it includes a machine-learning stack); size not measured yet.

## Install

On the setup page, open **Settings**; under **Apps you can install** is the Open WebUI card. Press **Install**. The card shows the licence and a warning first;
pressing **Install** is your consent. Or in a terminal:

```bash
./launchpad.sh app install open-webui
```

On Windows: `launchpad.bat app install open-webui`. It shows the same text and asks y/N.

The install gets Python 3.12 (Open WebUI 0.14.3 needs 3.11 or 3.12; the launchpad itself runs on 3.14), builds an
environment in `.external-apps/open-webui/env` and installs `open-webui==0.14.3` and every package it needs from a lock
file in the recipe. The lock names each package's exact version and the hash of each file, and the install refuses a file
that does not match. It contacts `pypi.org`,
`files.pythonhosted.org` and `github.com` (uv's Python download; unchecked).

## Update

A new launchpad version can name a newer version of an app. The launchpad compares the installed version with the
recipe on your computer; it does not ask the internet. Home shows a short notice, the app's card shows **Installed
version** and **Update to X**, and `launchpad app list` and `launchpad app start` print one line.

1. Stop the app.
2. Copy its data folder, `.external-apps/<name>/data/` (under `LP_APPS_DIR` when that is set). A newer version may
   change the data, and the old version may not read it.
   MLflow 3.19.0 changes a 3.18.1 database in place at its first start and logs that older versions cannot use it
   afterwards (seen on Linux; the old traces were still there).
3. Press **Update to X** on the card, or run `launchpad app install <name>`.

While something listens on the app's port (3000 or 5055), for example the app started in another terminal, the install
of an app you already have is refused and says so.

Your chats, traces, key and sign-in password are kept. Packages that only the old version needed are removed. This works
the same for Open WebUI and MLflow.

## Start, open and stop

On the page: start a chat first, because Open WebUI reaches the model through the guarded address. Then press **Start**,
and **Open WebUI** (it opens `http://127.0.0.1:3000`). Press **Stop** to stop it.

From a terminal:

```bash
./launchpad.sh app start open-webui --port 8080
```

`--port` is the port of the guarded address. The default is 8080, where `serve`'s Guard answers (see
[Run a model from the terminal](serve.md)). Press Ctrl+C to stop it. There is no `launchpad app stop`: stopping a program
by its process id could hit another program that reused the id.

`launchpad app list` shows the apps and whether each is installed; `launchpad app list --check` fails when a recipe is broken.

## What is set for you

Open WebUI listens on `127.0.0.1:3000` only (its own default would be the whole network). Its login stays on, with one
account made at install and sign-up off: sign in as `you@launchpad.local` with the password that **Copy password** on its
card copies (or that `launchpad app start` says where to find). Without a login, any web page open in your browser could
use Open WebUI, because it answers every web origin by default. It uses your local model only, through the guarded address with a key of its own, so the Guard page counts its
requests as `open-webui` ([Watch what the local AI does](security.md#external-apps)). Its update check, community sharing,
Ollama connection and web search are off. The full list, with the reason for each, is in the
[recipe's README](../../launchpad/external-apps/open-webui/README.md#how-it-is-started).

**Changes you make in its admin panel are lost when it restarts.** Its settings are read from the environment on every
start, so a moved guarded address is picked up. Your chats are kept.

## What it may still connect to

- **huggingface.co**, on every start: it fetches the document-search model `sentence-transformers/all-MiniLM-L6-v2`
  the first time and checks it for updates later. This cannot be turned off without breaking document search.
- **Services you choose**: web search, image generation or speech, if you turn them on in its settings.
- **Not checked:** what Open WebUI's page loads from the internet in your browser (for example the code runner, fonts and icons).

## Licence

The Open WebUI License is BSD-3-Clause plus a branding clause: you may not remove or change the "Open WebUI" name and
logo unless your deployment has 50 or fewer users in any rolling 30 days, you have written permission, or you hold an
enterprise licence. The launchpad never changes its branding. [Read it](https://github.com/open-webui/open-webui/blob/v0.14.3/LICENSE).

## Where your data is, and remove it

Chats, settings and the document-search model are in `.external-apps/open-webui/data/` (it is Open WebUI's home
folder, and it gets only the basics of your environment, as MLflow does: no key or token from your shell). Stop
Open WebUI, then delete the folder `.external-apps/open-webui/` to remove it and its data. The folder is set by `LP_APPS_DIR`
([Configuration](../reference.md#configuration)).

## When it fails

| Problem | Fix |
| --- | --- |
| **It will not start from the page** | Start a chat on the setup page first: Open WebUI reaches the model through the guarded address. |
| **It cannot reach the model** | Give `app start` the port of the guarded address (`--port`), and check that a model is running there. |
| **Install failed** | Read the message; the install needs the hosts named under Install. Check your connection and try again. Other causes: unchecked. |

To run Open WebUI yourself instead, see [Use the model from other programs](other-programs.md#open-webui).

## MLflow: a trace server for your agents

MLflow keeps a record of each run of your agents (their steps, tool calls and model calls) and shows them in your
browser; experiments and a model registry are in the same pages. It does not call the model, so it starts without a
chat. MLflow is not part of this project: its code is downloaded on your computer from PyPI, and it keeps its own
licence, the Apache License 2.0. What the recipe says, and why, is in
[launchpad/external-apps/mlflow/README.md](../../launchpad/external-apps/mlflow/README.md).

**It has no login.** It listens on `127.0.0.1` only, so only programs on this computer can reach it, but every one of
them can read, write and delete its traces, and so can every other user account on this computer. It refuses changes
sent by web pages from other sites, and requests that do not name a local address
([how](../../launchpad/external-apps/mlflow/README.md#how-it-is-started)). Do not put secrets you would not show to every program
on this computer into a trace.

**Any web page served from this computer can change its settings.** MLflow counts a page from `localhost` or
`127.0.0.1` on any port as its own. Such a page (another local app, or a page a local program serves) can change
MLflow's settings, including its **Assistant** panel, and can ask the Assistant to work. The Assistant can run a
coding-agent program it finds on your PATH (`claude` or `codex`, which MLflow starts with their permission prompts
turned off), or call a model server that is set up in it, and it has a tool that runs commands on this computer. MLflow
3.19.0 has no setting that turns the Assistant off, and none that refuses local pages. What the launchpad does about it:

- MLflow gets only the basics of your environment (PATH, language, temp folders, proxy and certificate settings): no
  API key or token you set in your shell reaches it or the programs it starts.
- Its home folder is its own data folder, `.external-apps/mlflow/data/`. Its Assistant settings are saved there, never
  in your own home (checked on Linux: a settings change sent as a local page landed in
  `data/.mlflow/assistant/config.json`). `claude` or `codex` started by it get that folder as their home too, so a
  sign-in they keep in your home folder should not be found; that was not tried, and a sign-in kept elsewhere (for
  example in the macOS Keychain) is not covered.
- On macOS and Linux the data folder is readable by your user only. On Windows its rights were not checked.

What stays open: a local page can still change MLflow's settings and drive the Assistant, and if `claude` or `codex` is
on your PATH and can sign in without your home folder, it would run with its prompts off. Stop MLflow when you do not
use it.

### Install, start, open and stop

On the setup page, open **Settings**; under **Apps you can install** is the MLflow card. Press **Install** (the card
shows the licence and what it may connect to first; pressing **Install** is your consent). Then **Start**, and
**Open MLflow**: it opens `http://127.0.0.1:5055` in a new tab. **Stop** stops it. Or in a terminal:

```bash
./launchpad.sh app install mlflow
./launchpad.sh app start mlflow      # Ctrl+C stops it
```

On Windows: `launchpad.bat app install mlflow` and `launchpad.bat app start mlflow`.

The install uses the Python 3.14 the launchpad already runs on, builds `.external-apps/mlflow/env` and installs
`mlflow==3.19.0` and every package it needs from a lock file with a hash for every file. On a Linux test machine with a
fast connection the install command took about 4 seconds with uv's download cache empty and under 1 second with it full
(timed around the command, one run each); the environment is about 640 MB, and 700 MB after the first start (`du`). It contacts `pypi.org`,
`files.pythonhosted.org` and `github.com` (uv's Python download, only when Python 3.14 is missing; unchecked). Intel
Macs: the lock picks versions that have wheels for them, but an install there was not tried.

### Every chat through the Guard is traced

While MLflow runs, the Guard sends every exchange that goes through the guarded address to it as a trace, in the
experiment **launchpad** (made the first time). That covers chats from the setup page, from Open WebUI and from any
program you point at the guarded address, such as an agent. Each trace is named after the model (`chat <model>`) and
shows the time it took, the token counts, the status (an error when the reply had an HTTP error or the Guard blocked
it) and one step per tool call the model asked for, named after the tool. Nothing needs to be installed for this; the
terminal and the setup page print a `Traces:` line that says where they go.

- **What is not traced:** what an agent does on its own: running its tools, its own steps and its decisions. The model
  only asks for a tool; the agent runs it. To record those, the agent sends its own traces (next section). A program
  that talks to llama-server's own port instead is refused without the Guard's key (when the llama.cpp build has
  `--api-key`; see [the Guard](security.md#models-started-from-the-terminal)), so it is not traced either.
- **Text only when you ask for it.** A trace holds model, tokens, time, status, client and tool names. The start of the
  prompt and of the reply (2000 characters each) and the tool arguments are added only with `LP_TRACE_CONTENT=1`, a
  setting of its own: `LP_GUARD_LOG_CONTENT` is about the Guard's log only. MLflow has no login (above): anything on
  this computer can read them there. Without the text, the Traces list shows `-` under Input and Output; open a trace
  to see its model, tokens, time and tool steps.
- **When MLflow is not running**, chats work as before and their traces wait: up to 100 are kept while it does not
  answer (then the oldest are dropped), and the Guard tries again after a growing pause (1 second up to 1 minute).
  The Guard log says when traces stop reaching MLflow and when they reach it again, and when the Guard stops, the
  terminal and the log say how many were sent and dropped, how many tries failed, and how many were still waiting.
  (The Guard page lists these lines with its other events; that was not looked at in a browser.)
- **Where:** `LP_TRACE_URL` (default `http://127.0.0.1:5055`; `off` turns it off). Only an address on this computer
  is accepted, and the Guard sends nothing until the program there answers `/health`, `/version` and the experiment
  lookup as MLflow does. That catches a wrong port; it does not prove the program is MLflow. On a computer others
  share, another program on that port could receive the traces: set `LP_TRACE_URL=off`, or leave `LP_TRACE_CONTENT`
  unset so they hold no text ([Traces to MLflow](security.md#traces-to-mlflow)).

Checked on Linux with MLflow 3.18.1 and a stand-in for llama-server, through the real Guard: a streamed chat, a plain
chat and a chat whose reply asked for a tool each showed up as a trace with the model, token counts, time and the tool
step; seen in the Traces page in headless Chromium. A second run on Linux, after the text got its own setting: with
`LP_GUARD_LOG_CONTENT=1` alone no prompt, reply or tool argument was in the stored traces, and with `LP_TRACE_CONTENT=1`
they were. A stand-in that answered `/health` with `OK` but `/version` with a web page got only those two requests and
no trace. MLflow stopped while chats went on: the chats still worked, the failed tries were counted, and after it was
started again the three exchanges that had waited were sent too. The first trace after MLflow started took about 8
seconds to be accepted (once), so the Guard waits up to 15 seconds for one. A real llama-server, Windows and macOS
were not tried.

### Send a trace

Your agent needs only the small `mlflow-tracing` package (25 packages, about 40 to 55 MB), in its own environment:

```bash
pip install mlflow-tracing==3.19.0
export MLFLOW_TRACKING_URI=http://127.0.0.1:5055 MLFLOW_DISABLE_TELEMETRY=true
```

In its code, choose an experiment with `mlflow.set_experiment("my-agent")` and put `@mlflow.trace` on the functions to
record. [send_trace.py](../../launchpad/external-apps/mlflow/send_trace.py) is a complete example (an agent, a tool and a
model-call step). In MLflow, open the experiment and
choose **Traces**, then a trace to see its steps. (The Traces list and a trace's steps were seen once, in headless
Chromium on Linux; other browsers were not tried.)

### What is set for you, and what it may still connect to

MLflow keeps its data in a SQLite file and an `artifacts` folder in `.external-apps/mlflow/data/`. Its usage reports
(telemetry) are off, and only the basics of your environment are passed to it (no `MLFLOW_*` setting, key or token of
yours). It may still connect to:

- **Services you choose**: features you set up in its pages (the AI Gateway, LLM judges, the Playground, webhooks).
- **Whatever its Assistant panel uses**, if it is used: a coding-agent program it finds on your PATH (`claude` or
  `codex`, which make their own connections), or a model server set up in it (MLflow's AI Gateway, or Ollama).

When you press **Stop**, the launchpad ends MLflow and every process it started (its web server, a job runner and
about 8 worker processes), so port 5055 is free again. This was checked on Linux; on Windows and macOS only with test
doubles.

### Where your traces are, and remove them

Traces, runs and experiments are in `.external-apps/mlflow/data/` (`mlflow.db` and the `artifacts` folder). Stop MLflow, then
delete `.external-apps/mlflow/` to remove it and its data, or only `data/mlflow.db` and `data/artifacts/` to keep the
program and start with no traces. The folder is set by `LP_APPS_DIR` ([Configuration](../reference.md#configuration)).

### When MLflow fails

| Problem | Fix |
| --- | --- |
| **Port 5055 is already in use** | Another program holds it; stop that program. The port is fixed in the recipe. |
| **Chats do not appear as traces** | Start MLflow, then open the experiment **launchpad**. The Guard log says why traces did not arrive (`Traces are not reaching MLflow: ...`). Check that `LP_TRACE_URL` is not `off`. |
| **The agent's traces do not appear** | Check that MLflow is running and that the agent's `MLFLOW_TRACKING_URI` is `http://127.0.0.1:5055`; then open the experiment the agent named. |
| **Install failed** | Read the message; the install needs the hosts named above. Other causes: unchecked. |

Checked on Linux only, with Python 3.14: Windows and macOS are not checked yet.
