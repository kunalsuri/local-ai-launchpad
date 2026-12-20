# External apps: programs that use the model

An **external app** is a program the launchpad did not write that uses your local model, such as a chat app with
conversation history. The launchpad can install it into this project folder, start it, point it at the Guard and open it.
The entry point for agents is [AGENTS.md](../../AGENTS.md). The guide
for users is [Install and run an app](../../docs/guides/external-apps.md).

An external app is not an [engine](../engines/README.md). An engine runs a model llama.cpp cannot run, and the launchpad
blocks its network use. An external app runs on top of the model llama.cpp already serves, and its network use is
stated, not blocked.

## Each app keeps its own licence

**The launchpad ships no app's code.** A folder here holds a recipe: a few lines of settings and a README. The app itself
is downloaded on the user's computer from the app's own source (PyPI for Open WebUI), and keeps its own licence. The
recipe shows that licence in plain words before anything is installed.

## What is here

| Path | What it is |
| --- | --- |
| [open-webui/](open-webui/README.md) | Open WebUI: a chat app in your browser, with conversation history and document upload |
| [mlflow/](mlflow/README.md) | MLflow: a local trace server; your agents send it a record of each run, and you read the runs in your browser. It does not use the model (`"uses_model": false`) |

`launchpad app list` lists the recipes and whether each is installed; `launchpad app list --check` fails when a recipe
breaks the rules below.

## Recipe and installed app

| Where | In git? | What it holds |
| --- | --- | --- |
| `launchpad/external-apps/<name>/` | yes | `app.json` and a README: the recipe |
| `.external-apps/<name>/` | no (git-ignored) | `env` (the app's own Python environment), `data` (its chats, traces and settings; the folder it is started in), and for an app that uses the model `key` (the label the Guard uses to name it), `secret` (its session secret) and `admin` (the password of its one sign-in) |

`LP_APPS_DIR` moves `.external-apps/` ([Configuration](../../docs/reference.md#configuration)). To remove an app and its data,
delete its folder there.

## `app.json`

| Field | What it is |
| --- | --- |
| `name` | The folder's name (lower-case letters, digits, dashes) |
| `title` | The name shown to people |
| `summary` | What it is, in a sentence or two |
| `version` | The version installed |
| `package` | What is installed, pinned to one version (`name==version`) |
| `lock` | Optional. A file next to `app.json` that lists every package the app needs, each pinned to one version with its sha256 hashes. When it is set, the installer installs from it with `--require-hashes` and nothing else is fetched. It must pin `package` itself |
| `uses_model` | Optional, `true` when left out. `false` for an app that does not call the model (MLflow): it starts without a chat, and gets no guarded address, Guard key, session secret or sign-in (the settings the launchpad adds for Open WebUI's login are not given to it). Every app gets only an allow-list of the user's environment (`KEEP_NAMES` in `launchpad/utils/external_apps.py`: PATH, language, temp folders, Windows basics, proxy and certificates), its recipe's `env`, and its data folder as `HOME` and `USERPROFILE`; on macOS and Linux the installer makes its `data` readable by the user only |
| `python` | The Python the app needs. The installer puts it into `.python/` and builds `env` from it, so it can differ from the project's own (3.14) |
| `port` | The port the app listens on, always on 127.0.0.1, and different from every other recipe's (two recipes on one port are both refused) |
| `program` | The program started from `env` |
| `args` | Its arguments; `{port}` is replaced by `port`. An address, however it is spelled (`--host X`, `-h X`, `--host=X`), must be `127.0.0.1`, and options for the web server underneath (`--uvicorn-opts`, `--gunicorn-opts`, `--waitress-opts`) are refused |
| `health` | The path that answers when the app is up |
| `install_hosts` | Every host the install contacts |
| `network` | A list of `{what, host}`: what the app may connect to while it runs, from its own source |
| `licence` | `name`, an `https://` `url`, a plain-words `summary`, and `branding` (what the launchpad does about any branding rule) |
| `env` | The environment the launchpad always sets when it starts the app |

## Lock the packages

`package` pins the app, but not what the app needs. A `lock` file pins those too, with a hash for every file, so the
install fetches nothing that was not checked. Write the package in `requirements.in` and make the lock for the recipe's
Python (from the app's folder):

```bash
uv pip compile --universal --python-version 3.12 --generate-hashes requirements.in -o requirements.lock
```

Name it in `app.json` as `"lock": "requirements.lock"`. `launchpad app list --check` fails when the file is missing, when
a line is not pinned or has no hash, or when it does not pin `package`. Make the lock again whenever `package` changes.
Without a `lock`, the installer still installs `package` alone, and its dependencies are not pinned.

## Add one

1. Read the app's own source for what it contacts, how it stores data and which Python it needs. Write only what you
   checked; say "not checked" for the rest (rule 14).
2. Copy `open-webui/` to `<name>/` and fill in `app.json` and the README. Lock the packages as above.
3. Add the tests in `launchpad/tests/test_external_apps.py` first (rule 1).
4. Run `launchpad app list --check` and `python launchpad/tests/run.py -k external_apps`.
5. Add the folder to [engineering/layout.md](../../engineering/layout.md), a row for its licence and a row for its licence to the README's licence table.

## Not built yet

A Docker mode, an outgoing-traffic monitor for apps and AnythingLLM are not built.
