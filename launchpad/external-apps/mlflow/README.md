# MLflow

[MLflow](https://github.com/mlflow/mlflow) is a server with pages in your browser. Here it is a local **trace server**:
your agents send it a record of each run (their steps, tool calls and model calls), the Guard sends it every chat with
the model ([below](#chats-traced-by-the-guard)), and you read them there.
Experiments and the model registry are in the same pages. The launchpad installs version 3.19.0 into
`.external-apps/mlflow/` and starts it on `http://127.0.0.1:5055`. The code is downloaded from PyPI on your computer; it
is not part of this project. The recipe is [app.json](app.json); the rules for recipes are in
[the external apps README](../README.md). The steps for users are in
[Install and run an app](../../../docs/guides/external-apps.md#mlflow-a-trace-server-for-your-agents).

MLflow does not call the model (`"uses_model": false` in the recipe): it starts without a chat, and the launchpad gives
it no guarded address, Guard key or sign-in.

## Licence in plain words

MLflow uses the **Apache License 2.0** (the `LICENSE.txt` in the 3.19.0 wheel, the same file as at the `v3.19.0` tag,
which starts with "Copyright 2018 Databricks, Inc."). You may use, change and share it, also commercially. If you pass it
on, include the licence, keep its copyright notices and mark the files you changed. Its contributors grant a patent
licence, which ends for anyone who sues over a patent in it. There is no warranty. It gives no right to use the MLflow
name or marks beyond saying where the code comes from (its section 6). The tag has no `NOTICE` file. The launchpad
shows it under its own name, changes none of its code, name or marks, and does not ship it. Read the licence yourself:
[LICENSE.txt at v3.19.0](https://github.com/mlflow/mlflow/blob/v3.19.0/LICENSE.txt). Not legal advice.

## Install, start, stop, open

| To | Do |
| --- | --- |
| Install | On the setup page's MLflow card (**Settings**, under **Apps you can install**) press **Install** (it shows the licence and the network warning first; pressing it is your consent), or run `launchpad app install mlflow` (it shows the same text and asks y/N) |
| Start | On the page press **Start** (no chat is needed), or `launchpad app start mlflow` in a terminal. Ctrl+C stops it |
| Stop | **Stop** on the page. There is no `launchpad app stop`: stopping by process id could hit a reused id |
| Open | **Open MLflow** on the page (a new tab), or `http://127.0.0.1:5055` |

The install fills `.external-apps/mlflow/env` (about 640 MB after the install and
700 MB after a first start on Linux, measured with `du`) from a lock file of 89
packages, some for one operating system only, with a hash for every file (`requirements.lock`, made with
`uv pip compile --universal --python-version 3.14 --generate-hashes requirements.in -c constraints.txt -o requirements.lock`).
[constraints.txt](constraints.txt) holds `cryptography` below 49: 49.0.0 to 51.0.1 have no wheel for Intel Macs on PyPI
(read 2026-12-24), so they would be built from source there; 48.0.1 has one, and mlflow 3.19.0 accepts it. Every other
locked package has a wheel for Intel Macs and Python 3.14 (or one for every platform), read from PyPI; an install on an
Intel Mac was not tried. It uses the
Python 3.14 that the launchpad itself runs on, in `.python/`. The install contacts `pypi.org`, `files.pythonhosted.org`
and `github.com` (uv's Python download, only when Python 3.14 is not in `.python/` yet; unchecked).

`mlflow-skinny`, the small package, cannot be the server: it has no Flask and no pages. So the app is the full `mlflow`.

## How it is started

The command, in `.external-apps/mlflow/data/`:

```
mlflow server --host 127.0.0.1 --port 5055 --backend-store-uri sqlite:///mlflow.db --artifacts-destination artifacts --workers 1
```

| Part | Why |
| --- | --- |
| `--host 127.0.0.1` | **The server has no login.** Only programs on this computer can reach it. Never change this to `0.0.0.0`: anyone on your network could then read and delete your traces |
| `--port 5055` | Not one of the launchpad's own ports (8080 llama-server, 8081 the guarded address, 8765 the setup page, 3000 Open WebUI) |
| `--backend-store-uri sqlite:///mlflow.db` | Runs, experiments and traces go into `data/mlflow.db` (a relative path, so in the folder it is started in) |
| `--artifacts-destination artifacts` | Files the agents send (trace data included) are uploaded through the server into `data/artifacts/`. A `--default-artifact-root` folder instead would make each agent write into a folder relative to wherever it runs |
| `--workers 1` | One uvicorn web worker is enough for one person; MLflow's default is 4. MLflow still starts more processes: on Linux a running server was 11 (the `mlflow` command, uvicorn, a job runner and 8 `huey_consumer` workers). Windows and macOS were not counted |
| `MLFLOW_DISABLE_TELEMETRY=true` | MLflow otherwise sends usage data: the server fetched its settings from `config.mlflow-telemetry.io` when this was not set (seen twice while the recipe was written), and its pages ask the server for theirs. Read in its `mlflow.telemetry.utils` and `mlflow.server.handlers` modules |
| `MLFLOW_DISABLE_AGENT_HINT=1` | Stops a log line that tells coding agents to load a skill bundled with MLflow (its `mlflow.agent.hint` module) |

It does not inherit your environment. It gets only `PATH`, the language (`LANG`, `LANGUAGE`, `LC_*`), `TZ`, the temp
folders, the Windows basics (`SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`, `COMSPEC`, `PATHEXT`), proxy settings and
certificate files (`KEEP_NAMES` in `launchpad/utils/external_apps.py`), then the two settings above, then `HOME` and
`USERPROFILE` set to its data folder. So no `MLFLOW_*` setting of yours (for example a tracking URI meant for another
server), no API key and no token reaches it or the programs it starts, and it keeps its own settings (`~/.mlflow`) in
`data/.mlflow/`. On macOS and Linux the installer makes `data/` readable by your user only; on Windows the folder keeps
the rights it inherits (not checked).

**Stop** ends MLflow and every process it started: on macOS and Linux it runs in a process group of its own, which gets
TERM, then, after up to 15 seconds, KILL; on Windows every process under it is ended. If MLflow's own process dies, the
launchpad ends the rest. On Linux, after Stop (and after a KILL of the `mlflow` process from outside), none of the 11
processes ran on and port 5055 was free. On Windows and macOS this was tried only with test doubles.

What protects it beyond 127.0.0.1, from its own security code (`mlflow.server.security_utils` module, checked against the running
server): it refuses a request whose `Host` header is not a local or private address or a name ending in
`.svc.cluster.local` (so a public web page cannot reach it by DNS rebinding), and it refuses a change (`POST`, `DELETE`, ...) sent by a web page from another origin. A page served from
`localhost` or `127.0.0.1` on any port counts as local and is not refused, and nothing turns that off.

**The risk that stays.** With no login, any program on this computer, any other user account on it, and any web page
served from `localhost` or `127.0.0.1` can change MLflow's settings. A settings change for the Assistant panel, sent with
the origin `http://localhost:3000`, was accepted. The Assistant can run `claude` or `codex` if one is on the PATH,
with their permission prompts off (`--permission-mode bypassPermissions`, `--dangerously-bypass-approvals-and-sandbox`,
in its `mlflow.assistant.providers` modules), call a model server set up in it, and run commands through its own tool.
MLflow 3.19.0 has no setting that turns the Assistant off (its `mlflow.environment_variables` module was read:
`MLFLOW_ENABLE_REMOTE_ASSISTANT` only opens it to other computers). The launchpad keeps its environment and its home
apart (above), which keeps your keys and a sign-in kept in your home folder from it; it does not stop a local page from
driving it, or a `claude` or `codex` that finds a sign-in elsewhere (for example the macOS Keychain; not checked). Stop
MLflow when you do not use it.

The recipe check refuses any spelling of an address other than `127.0.0.1` (`--host`, `-h`, `--host=`) and the options
that hand settings to the web server underneath (`--uvicorn-opts`, `--gunicorn-opts`, `--waitress-opts`).

## Send a trace from an agent

An agent needs only the small `mlflow-tracing` package (25 packages, about 40 to 55 MB), not the server, in its own
environment:

```bash
pip install mlflow-tracing==3.19.0
export MLFLOW_TRACKING_URI=http://127.0.0.1:5055 MLFLOW_DISABLE_TELEMETRY=true
```

Then in its code, `mlflow.set_experiment("my-agent")` and the `@mlflow.trace` decorator on the functions to record. A
complete example that sends one agent run (agent, tool and model-call steps) is
[send_trace.py](send_trace.py). Open the experiment in
MLflow and choose **Traces**.

## Chats traced by the Guard

The Guard sends every exchange through the guarded address to MLflow as one trace (OTLP over HTTP, JSON, to its
`/v1/traces` route with the `x-mlflow-experiment-id` header), into the experiment `launchpad`, which it makes through
MLflow's REST API when it is missing. The code is `TraceExporter` and `build_otlp` in `launchpad/utils/guard.py`, with
the Python standard library only; the setting is `LP_TRACE_URL` (default `http://127.0.0.1:5055`, `off` turns it off,
only this computer), and `LP_TRACE_CONTENT=1` adds the text. What a trace holds, what is not traced and what happens
when MLflow is down: [Every chat through the Guard is traced](../../../docs/guides/external-apps.md#every-chat-through-the-guard-is-traced).

Before the first trace the Guard checks that the program on the port answers `/health`, `/version` and the experiment
lookup as MLflow does. That catches a wrong port; it is not proof. On a computer others share, a program that listens
on 5055 while MLflow does not could receive the traces (their text too, with `LP_TRACE_CONTENT=1`): set
`LP_TRACE_URL=off`, or leave `LP_TRACE_CONTENT` unset.

How the trace maps onto MLflow 3.19.0, read in its source and seen in a running server: the root span carries the
OpenTelemetry GenAI names (`gen_ai.operation.name` = `chat` makes it a chat-model span, `gen_ai.request.model` its
model, `gen_ai.usage.input_tokens` and `output_tokens` its token counts, in the `mlflow.tracing.otel.translation`
modules); a tool call the model asked for is a child span with `mlflow.spanType` = `TOOL`; text, only with
`LP_TRACE_CONTENT=1`, goes into `mlflow.spanInputs` and `mlflow.spanOutputs`. The server's OTLP route
(`mlflow.server.otel_api`) reads hex trace and span ids in JSON. The first trace after the server started was accepted within 0.5
seconds, the next ones faster (one run on Linux; with 3.18.1 the first one once took about 8 seconds).

## What it may still connect to

- **Services you choose.** Features you set up in its pages (the AI Gateway, LLM judges, the Playground, webhooks) contact
  the services and addresses you enter there.
- **The Assistant panel**, if it is used. It has four providers (its `mlflow.assistant.providers` package, 3.19.0):
  Claude Code (`claude`) and Codex (`codex`), programs it finds on your PATH, which make their own connections; MLflow's
  AI Gateway; and Ollama (by default `http://localhost:11434`). It cannot be switched off (see above).

With telemetry off, the server made no outside connection while it started, stored a trace and served its pages, and
the pages (opened in Chromium) loaded nothing from outside `127.0.0.1`. That was one run on Linux, not a promise for
every page and feature.

## Not checked yet

Windows and macOS; Python versions other than 3.14; OpenTelemetry clients other than the Guard (its OTLP route was
called only by the Guard); a real llama-server traced through the Guard (a stand-in answered the chats); Stop on Windows and
macOS with the real server (only test doubles there; on Linux it ends all 11 processes); an install on an Intel Mac.
Anything else not listed above is also unchecked, not known to be absent.

## Where the data is, and how to remove it

Traces, runs and experiments are in `.external-apps/mlflow/data/` (`mlflow.db` and the `artifacts` folder). To remove MLflow and
everything it stored, stop it and delete the folder `.external-apps/mlflow/` (or the one `LP_APPS_DIR` points to). To
keep the program but start with no traces, stop it and delete only `data/mlflow.db` and `data/artifacts/`.
