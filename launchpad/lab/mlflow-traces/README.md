# MLflow for agent traces

Experiment of 2026-12-14. Question: can MLflow store and show traces of agent runs, with the agents depending on as
little as possible? Nothing here is shipped or started by the launchers.

## Run it

Needs `uv` and the project's Python 3.14. Run from this folder:

```bash
uv venv --python 3.14 server/.venv && uv pip install --python server/.venv/bin/python mlflow
uv venv --python 3.14 agent/.venv  && uv pip install --python agent/.venv/bin/python mlflow-tracing
export MLFLOW_DISABLE_TELEMETRY=true MLFLOW_DISABLE_AGENT_HINT=1
server/.venv/bin/mlflow server --host 127.0.0.1 --port 5055 \
  --backend-store-uri sqlite:///data/mlflow.db --default-artifact-root ./data/artifacts
agent/.venv/bin/python agent/send_trace.py        # then open http://127.0.0.1:5055/
```

Both environments are git-ignored (`.venv/`, `data/`). Versions tried: `mlflow` and `mlflow-tracing` 3.18.1, CPython 3.14.6.

## What was measured

| Question | Result |
| --- | --- |
| Does full `mlflow` install on Python 3.14? | Yes, in about 5 s with uv's cache warm. 89 packages. About 670 MB on disk (`du -sm` of the environment: 675 MB here, 674 MB for the recipe's locked install, both on Linux) |
| Does `mlflow-tracing` alone install and send a trace? | Yes. 25 packages, about 40 to 55 MB (`du` readings of fresh environments, 37 to 54 MB; the difference was not explained) |
| Does a trace sent by `mlflow-tracing` reach the server and get stored? | Yes. `launchpad/lab/mlflow-traces/agent/send_trace.py` (agent, tool and LLM spans) came back from the REST search with 3 spans, state OK |
| Does the full server serve the web UI? | The page and a `main.*.js` bundle are referenced, and `index.html` answers 200. Later, while the recipe was written, the implementer saw the Traces list and a trace's span view render in headless Chromium (Linux only, once) |
| Can `mlflow-skinny` be the server? | No. 73 MB, but `mlflow server` fails on `import flask` (not a dependency of skinny), and its wheel has no `server/js/build`, so no UI |
| Does the server phone home? | Yes by default: it tried `config.mlflow-telemetry.io`, which the session's proxy refused. With `MLFLOW_DISABLE_TELEMETRY=true` the proxy reported no refused connection. The variable name is in the package's own source (its `mlflow.telemetry` module) |
| Does it write a hint for AI agents into its log? | Yes: an INFO line telling a coding agent to load a bundled skill. `MLFLOW_DISABLE_AGENT_HINT=1` silences it (named in the line itself; not verified in source) |

## Not tried

- Viewing a trace in a browser other than headless Chromium on Linux.
- Sending spans from a non-MLflow OpenTelemetry client. The server has an OTLP route (the `otel_api` module of `mlflow.server`); it was read, not called.
- Tracing a real `llama-server` call through the Guard (the LLM span here is faked).
- Authentication. The server has none by default; here it listens on 127.0.0.1 only.
- Python 3.12 (the Open WebUI recipe uses it), other platforms, Windows.

## What it means for the launchpad

- Agents depend on `mlflow-tracing` only; the server and UI live in one isolated environment, as an external app.
- A recipe must set `MLFLOW_DISABLE_TELEMETRY=true` in `env`, or list `config.mlflow-telemetry.io` honestly under
  `network`. The first fits the project's stance on network use better.
- The licence has since been read: the Apache License 2.0, from `LICENSE.txt` in the 3.18.1 wheel, the same file as at
  the `v3.18.1` tag (PyPI's metadata field held only a copyright line).
- The recipe is `launchpad/external-apps/mlflow/app.json`; it starts the server with `--artifacts-destination` instead
  of the `--default-artifact-root` used above.
