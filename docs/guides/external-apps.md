# Install and run an app: Open WebUI and MLflow

Launchpad can install two apps into the project folder, and start and stop them:

- **Open WebUI**: a chat app with conversation history and document upload. It uses your local model through the Guard.
- **[MLflow](#mlflow-a-trace-server-for-your-agents)**: a trace server. It shows what your agents did.

These apps are not part of this project. Their code comes from PyPI, and they keep their own licences. Back to the
[documentation home](../README.md).

## What you need

- A network connection for the install. The Open WebUI install is large, because it includes machine-learning packages.
  Its size was not measured.
- For Open WebUI: a model you can chat with ([Getting started](../getting-started.md)).

## Install

1. On the setup page, open **Settings**. Find the app under **Apps you can install**.
2. Read the licence and the warning on the card.
3. Press **Install**. This is your consent.

Or use a terminal. It shows the same text and asks y/N:

```bash
./launchpad.sh app install open-webui
```

On Windows: `launchpad.bat app install open-webui`.

The install puts `open-webui==0.14.3` into `.external-apps/open-webui/env`. A lock file names the exact version and the
hash of every package. A file that does not match is refused.
Open WebUI gets its own Python 3.12, beside Launchpad's 3.14.
The install contacts `pypi.org`, `files.pythonhosted.org` and `github.com` (for Python; unchecked).

## Update

A new Launchpad version can name a newer version of an app. Launchpad compares it with your installed version. It does
not ask the internet. You then see a notice on Home, **Update to X** on the card, and a line from `launchpad app list`
and `launchpad app start`.

1. Stop the app. While something uses its port (3000 or 5055), the update is refused.
2. Copy its data folder, `.external-apps/<name>/data/`. A newer version can change the data so that the old version
   cannot read it. MLflow 3.19.0 does this with a 3.18.1 database at its first start.
3. Press **Update to X**, or run `launchpad app install <name>`.

You keep your chats, traces, key and password. Packages that only the old version needed are removed.

## Start, open and stop

1. Start a chat on the setup page. Open WebUI reaches the model through the guarded address of that chat.
2. Press **Start** on the card.
3. Press **Open WebUI**. It opens `http://127.0.0.1:3000`.
4. Sign in as `you@launchpad.local`. **Copy password** on the card copies the password.
5. Press **Stop** when you finish.

From a terminal:

```bash
./launchpad.sh app start open-webui --port 8080
```

- `--port` is the port of the guarded address. The default, 8080, is where [`serve`](serve.md) answers.
- This command also says where to find the password. Ctrl+C stops the app.
- There is no `launchpad app stop`. Another program could have the same process id later.
- `launchpad app list` shows the apps and whether each is installed. With `--check` it fails when a recipe is broken.

## What is set for you

- **Only this computer.** Open WebUI listens on `127.0.0.1:3000`. Its own default is the whole network.
- **The login stays on.** There is one account, and nobody can sign up. Without a login, any web page open in your
  browser could use Open WebUI.
- **Only your local model,** through the guarded address. The Guard page counts its requests as `open-webui`
  ([details](security.md#external-apps)).
- **Off:** its update check, community sharing, Ollama connection and web search.

The full list, with reasons, is in the
[recipe's README](../../launchpad/external-apps/open-webui/README.md#how-it-is-started).

**Changes that you make in its admin panel are lost when it restarts.** Launchpad sets its settings again at every start.
Your chats are kept.

## What it may still connect to

- **huggingface.co**, at every start: for the document-search model `sentence-transformers/all-MiniLM-L6-v2` and its
  updates. You cannot turn this off without breaking document search.
- **Services you choose**: web search, image generation or speech, if you turn them on in its settings.
- **Not checked:** what its page loads from the internet in your browser, for example the code runner, fonts and icons.

## Licence

The Open WebUI License is BSD-3-Clause plus a branding clause. You may not remove or change the "Open WebUI" name and
logo, unless one of these is true:

- your deployment has 50 or fewer users in any rolling 30 days;
- you have written permission;
- you hold an enterprise licence.

Launchpad never changes its branding. [Read the licence](https://github.com/open-webui/open-webui/blob/v0.14.3/LICENSE).

## Where your data is, and remove it

Chats, settings and the document-search model are in `.external-apps/open-webui/data/`. To remove the app and its data,
stop it, then delete `.external-apps/open-webui/`. `LP_APPS_DIR` can move this folder
([Configuration](../reference.md#configuration)).

The app gets only the basics of your environment: no key or token from your shell reaches it.

## When it fails

| Problem | Fix |
| --- | --- |
| **It will not start from the page** | Start a chat on the setup page first. |
| **It cannot reach the model** | Check that a model runs. In a terminal, give `app start` the port of the guarded address (`--port`). |
| **Install failed** | Read the message. Check that you can reach the hosts named under Install, then try again. Other causes: unchecked. |

To run your own Open WebUI, see [Use the model from other programs](other-programs.md#open-webui).

## MLflow: a trace server for your agents

MLflow records each run of your agents: the steps, the tool calls and the model calls. You read them in your browser.
It also has experiments and a model registry. It does not use the model, so it starts without a chat. Its licence is the
Apache License 2.0. Every setting and its reason is in the
[recipe's README](../../launchpad/external-apps/mlflow/README.md).

**Know the risks before you start it:**

- **MLflow has no login.** It listens on `127.0.0.1` only. But every program and every user account on this computer can
  read, write and delete its traces. Do not put a secret into a trace.
- **Any web page served from this computer can change its settings,** including its **Assistant** panel. The Assistant
  can run `claude` or `codex` from your PATH with their permission prompts off, and it can run commands. MLflow 3.19.0
  has no setting that turns this off.
- **What Launchpad does:** MLflow gets no key or token from your shell, and its home folder is its own data folder. So a
  sign-in in your own home folder should not be found (not tried). A sign-in kept elsewhere, for example in the macOS
  Keychain, is not covered.
- **What you do: stop MLflow when you do not use it.**

More about these risks: [the Guard guide](security.md#external-apps).

### Install, start, open and stop

On the setup page, open **Settings** and find the MLflow card under **Apps you can install**.

1. Read the licence and what it may connect to. Press **Install**. This is your consent.
2. Press **Start**, then **Open MLflow**. It opens `http://127.0.0.1:5055`.
3. Press **Stop** when you finish. This ends MLflow and every process it started (checked on Linux; on Windows and macOS
   only with test doubles).

Or in a terminal:

```bash
./launchpad.sh app install mlflow
./launchpad.sh app start mlflow      # Ctrl+C stops it
```

On Windows: `launchpad.bat app install mlflow` and `launchpad.bat app start mlflow`.

The install uses Launchpad's own Python 3.14 and a lock file with a hash for every file of `mlflow==3.19.0`. It takes
about 640 MB on Linux, and 700 MB after the first start. It contacts `pypi.org`, `files.pythonhosted.org` and, when
Python 3.14 is missing, `github.com` (unchecked).

### Every chat through the Guard is traced

While MLflow runs, the Guard sends it every exchange that goes through the guarded address. This covers the setup page's
chats, Open WebUI and any program that you point at that address. You install nothing for this. The terminal and the
setup page print a `Traces:` line that says where the traces go.

Open the experiment **launchpad** in MLflow. Each trace has the name `chat <model>`. It shows the time, the token counts,
the status, and one step for each tool that the model asked for. The status is an error when the reply had an HTTP error
or the Guard blocked it.

- **To turn traces off,** use **Traces to MLflow** on the Guard page, or set `LP_TRACE_URL=off`.
- **Text is not sent,** unless you set `LP_TRACE_CONTENT=1`. Then a trace also holds the first 2000 characters of the
  prompt and of the reply, and the tool arguments. Without it, MLflow shows `-` under Input and Output.
- **What is not traced:** what an agent does by itself. The model asks for a tool, but the agent runs it. To record
  that, the agent sends its own traces (next section).
- **When MLflow is not running,** chats work as before. The Guard keeps up to 100 traces and then drops the oldest. It
  tries again after a growing pause, from 1 second up to 1 minute. The Guard log says when traces stop and start again.
  When the Guard stops, it says how many traces were sent, dropped or still waiting.
- **On a shared computer,** another program on that port could receive the traces. Set `LP_TRACE_URL=off`, or leave
  `LP_TRACE_CONTENT` unset.

What the Guard checks before it sends a trace: [Traces to MLflow](security.md#traces-to-mlflow).

### Send a trace

Your agent needs only the small `mlflow-tracing` package (about 40 to 55 MB), in its own environment:

```bash
pip install mlflow-tracing==3.19.0
export MLFLOW_TRACKING_URI=http://127.0.0.1:5055 MLFLOW_DISABLE_TELEMETRY=true
```

1. In the agent's code, choose an experiment: `mlflow.set_experiment("my-agent")`.
2. Put `@mlflow.trace` on each function that you want to record.
3. Run the agent. In MLflow, open the experiment and choose **Traces**. Open a trace to see its steps.

[send_trace.py](../../launchpad/external-apps/mlflow/send_trace.py) is a complete example.

### What is set for you, and what it may still connect to

MLflow's usage reports (telemetry) are off. It gets only the basics of your environment: no `MLFLOW_*` setting, key or
token of yours. It may still connect to:

- **Services you choose** in its pages: the AI Gateway, LLM judges, the Playground, webhooks.
- **Whatever its Assistant panel uses**, if it is used: `claude` or `codex` from your PATH, or a model server set up in
  it (MLflow's AI Gateway, or Ollama).

### Where your traces are, and remove them

Traces, runs and experiments are in `.external-apps/mlflow/data/`. On macOS and Linux only your user can read this
folder. On Windows its rights were not checked. Stop MLflow first, then:

- **To remove MLflow and its data,** delete `.external-apps/mlflow/`.
- **To remove only the traces,** delete `data/mlflow.db` and `data/artifacts/` in it.

`LP_APPS_DIR` can move this folder ([Configuration](../reference.md#configuration)).

### When MLflow fails

| Problem | Fix |
| --- | --- |
| **Port 5055 is already in use** | Another program holds it. Stop that program. You cannot change this port. |
| **Chats do not appear as traces** | Start MLflow, then open the experiment **launchpad**. Check that traces are on. The Guard log gives the reason (`Traces are not reaching MLflow: ...`). |
| **The agent's traces do not appear** | Check that MLflow runs, and that the agent's `MLFLOW_TRACKING_URI` is `http://127.0.0.1:5055`. Then open the experiment that the agent named. |
| **Install failed** | Read the message. Check that you can reach the hosts named above. Other causes: unchecked. |

**Not checked:** MLflow on Windows and macOS, an install on an Intel Mac, and traces from a real llama-server. The checks
ran on Linux with a stand-in for llama-server.
