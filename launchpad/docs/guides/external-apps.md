# Install and run an app: Open WebUI

The launchpad can install Open WebUI, a chat app with conversation history and document upload, into the project folder,
start it, and point it at your local model through the Guard. Back to the [documentation home](../README.md).

Open WebUI is not part of this project. Its code is downloaded on your computer from PyPI, and it keeps its own
licence. What the recipe says is in [launchpad/external-apps/open-webui/README.md](../../external-apps/open-webui/README.md).

## What you need

- The launchpad working, with a model you can chat with ([Getting started](../getting-started.md)).
- A network connection for the install. The install is large (it includes a machine-learning stack); size not measured yet.

## Install

On the setup page, open **Tools**; under **Apps that use the model** is the Open WebUI card. Press **Install**. The card shows the licence and a warning first;
pressing **Install** is your consent. Or in a terminal:

```bash
./launchpad.sh app install open-webui
```

On Windows: `launchpad.bat app install open-webui`. It shows the same text and asks y/N.

The install gets Python 3.12 (Open WebUI 0.14.0 needs 3.11 or 3.12; the launchpad itself runs on 3.14), builds an
environment in `.external-apps/open-webui/env` and installs `open-webui==0.14.0` and every package it needs from a lock
file in the recipe. The lock names each package's exact version and the hash of each file, and the install refuses a file
that does not match. It contacts `pypi.org`,
`files.pythonhosted.org` and `github.com` (uv's Python download; unchecked).

## Start, open and stop

On the page: start a chat first, because Open WebUI reaches the model through the guarded address. Then press **Start**,
and **Open** (it opens `http://127.0.0.1:3000`). Press **Stop** to stop it.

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
[recipe's README](../../external-apps/open-webui/README.md#how-it-is-started).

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
enterprise licence. The launchpad never changes its branding. [Read it](https://github.com/open-webui/open-webui/blob/v0.14.0/LICENSE).

## Where your data is, and remove it

Chats and settings are in `.external-apps/open-webui/data/`. Stop Open WebUI, then delete the folder
`.external-apps/open-webui/` to remove it and its data. The folder is set by `LP_APPS_DIR`
([Configuration](../reference.md#configuration)).

## When it fails

| Problem | Fix |
| --- | --- |
| **It will not start from the page** | Start a chat on the setup page first: Open WebUI reaches the model through the guarded address. |
| **It cannot reach the model** | Give `app start` the port of the guarded address (`--port`), and check that a model is running there. |
| **Install failed** | Read the message; the install needs the hosts named under Install. Check your connection and try again. Other causes: unchecked. |

To run Open WebUI yourself instead, see [Use the model from other programs](other-programs.md#open-webui).

## MLflow (optional)

MLflow is a tracking server with a web page. The Guard can send it one trace for each model request it reviewed, so you
can look at times, token counts and verdicts. It does not use the model, so it needs no chat running, and it has no
sign-in. The Guard works without it. What the recipe reads from MLflow's source is in
[its README](../../external-apps/mlflow/README.md).

```bash
./launchpad.sh app install mlflow      # shows the licence (Apache-2.0) and asks y/N
./launchpad.sh app start mlflow        # http://127.0.0.1:5050, Ctrl+C stops it
```

Then start the setup page or `serve` with `LP_MLFLOW_URL=http://127.0.0.1:5050` (and `LP_MLFLOW_EXPERIMENT`, default `0`).
What is sent and what is never sent: [Send the Guard's traces to MLflow](security.md#send-the-guards-traces-to-mlflow-optional).
MLflow listens on `127.0.0.1:5050` only, keeps its data in `.external-apps/mlflow/data/` (delete `.external-apps/mlflow/`
to remove it) and has its usage telemetry turned off. The install is large (92 locked packages); size not measured.
