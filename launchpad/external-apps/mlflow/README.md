# MLflow

[MLflow](https://github.com/mlflow/mlflow) is a tracking server with a web page. The launchpad can install version 3.18.1
into `.external-apps/mlflow/`, start it on `http://127.0.0.1:5050` and let the Guard send it traces, so you can look at
times, token counts and verdicts in MLflow's own pages. **It is optional:** the Guard, the chat and every other feature work
without it. The code is downloaded from PyPI on your computer; it is not part of this project. The recipe is
[app.json](app.json); the rules for recipes are in [the external apps README](../README.md). The steps for users are in
[Install and run an app](../../docs/guides/external-apps.md#mlflow-optional).

MLflow does not use the model, so unlike Open WebUI it needs no chat running, gets no model address or key, and has no
sign-in (`"uses_model": false` in the recipe). MLflow itself has no login unless you set one up; the server answers only
on this computer (see below).

## Licence in plain words

MLflow uses the **Apache License 2.0**. You may use, change and share it, including for work. If you share it you keep its
licence and copyright notices and say what you changed. It comes with no warranty. The launchpad never changes its name or
logo. Read the licence yourself: [LICENSE.txt at v3.18.1](https://github.com/mlflow/mlflow/blob/v3.18.1/LICENSE.txt).
Not legal advice.

## Install, start, stop, open

| To | Do |
| --- | --- |
| Install | `launchpad app install mlflow` (it shows the licence and the network note and asks y/N). The setup page's app card has the same **Install** button |
| Start | **Start** on the app card, or `launchpad app start mlflow` in a terminal. Ctrl+C stops it. No chat is needed |
| Stop | **Stop** on the page. There is no `launchpad app stop` |
| Open | **Open** on the page, or `http://127.0.0.1:5050` |

The install is large: the lock lists 92 packages (a machine-learning stack: pandas, scikit-learn, scipy, matplotlib,
pyarrow). The download size is not measured. It installs Python 3.12 into `.python/` and creates
`.external-apps/mlflow/env`.

## Point the Guard's traces at it

Set these before you start the setup page or `serve` (the settings are in
[Configuration](../../docs/reference.md#configuration)):

```bash
LP_MLFLOW_URL=http://127.0.0.1:5050
LP_MLFLOW_EXPERIMENT=0        # optional; 0 is the default experiment
```

What is sent, what is never sent, and what happens when MLflow is down is in
[Send the Guard's traces to MLflow](../../docs/guides/security.md#send-the-guards-traces-to-mlflow-optional). In short:
timings, token counts, the route, the verdict and the model file's name; never a prompt, a reply or a file path.

## How it is started

The command is `mlflow server --host 127.0.0.1 --port 5050 --backend-store-uri sqlite:///<data>/mlflow.db
--artifacts-destination <data>/artifacts`, where `<data>` is `.external-apps/mlflow/data`, and the program starts in that
folder. Everything below was read in MLflow's source at tag `v3.18.1` (commit 76d5d5a), unless it says "not checked".

| What | Why and where it was read |
| --- | --- |
| `--host 127.0.0.1` | The default is also `127.0.0.1` (mlflow/utils/cli_args.py, `HOST`); the recipe says it so the launchpad's check can see it |
| `--port 5050` | MLflow's own default is 5000 (cli_args.py, `PORT`); 5050 is the launchpad's choice |
| `--backend-store-uri sqlite:///<data>/mlflow.db` | Without it MLflow writes `sqlite:///mlflow.db` in the current folder (mlflow/cli/__init__.py, help of `--backend-store-uri`) |
| `--artifacts-destination <data>/artifacts` | Its default is `./mlartifacts` (cli_args.py, `ARTIFACTS_DESTINATION`); the server proxies artifact requests there because `--serve-artifacts` is on by default (cli_args.py, `SERVE_ARTIFACTS`) |
| `MLFLOW_DISABLE_TELEMETRY=true`, `DO_NOT_TRACK=true` | Either turns MLflow's usage telemetry off (mlflow/telemetry/utils.py, `is_telemetry_disabled`). At v3.18.1 only `DO_NOT_TRACK=true` counts, so the recipe sets both |

The launchpad also removes every `MLFLOW_` variable from the environment MLflow gets, so a setting meant for another MLflow
(a tracking address, a bind address, an allowed-hosts list) cannot change this one.

**The Host header.** MLflow's server checks it and answers 403 for a host it does not allow. With no `--allowed-hosts` the
default is localhost and private addresses (cli_args.py, `ALLOWED_HOSTS`; mlflow/server/fastapi_security.py,
`HostValidationMiddleware`), and `/health` and `/version` are exempt. The recipe leaves the default.

**The health path** is `/health`, which answers `OK` (mlflow/server/server_info_api.py).

**Python.** MLflow 3.18.1 needs Python 3.10 or newer (`pyproject.release.toml`, `requires-python`; the repository's
development version needs 3.11). The recipe uses 3.12, as Open WebUI's does.

**The package.** `mlflow-skinny` is not enough: it does not bring Flask, which mlflow/server/__init__.py imports, so the
tracking server would not start from it (resolved with uv: skinny pulls fastapi and uvicorn but not flask; starting it was
not tried). The `mlflow` package pins `mlflow-skinny` and `mlflow-tracing` to the same version
(`pyproject.release.toml`).

**Experiment 0** is the Default experiment: `DEFAULT_EXPERIMENT_ID = "0"` in mlflow/store/tracking/sqlalchemy_store.py,
created when the store starts.

## What it may still connect to

- **Nothing at start**, as far as the source shows, once telemetry is off. With telemetry on, MLflow would fetch a settings
  file from `config.mlflow-telemetry.io` and send usage events to the address in it (mlflow/telemetry/constant.py,
  client.py), and its web page's settings would come from `d139nb52glx00z.cloudfront.net`
  (mlflow/telemetry/utils.py, `fetch_ui_telemetry_config`, which returns a built-in fallback when telemetry is off).
- **Services you choose.** MLflow has features that call model providers or other services. Not checked.

## Not checked yet

An update check in MLflow: a search of `mlflow/` for an update or version check found none, but only the `server`,
`tracing`, `utils`, `telemetry`, `cli` and `store` folders were read. What the browser side of the MLflow page loads from
the internet (fonts, scripts): not checked. Whether the sqlite path works with a space or non-ASCII characters in the
folder name, and on Windows: not tried. The server itself was not started for this recipe.

## Where the data is, and how to remove it

Runs, traces and artifacts are in `.external-apps/mlflow/data/`. To remove MLflow and everything it stored, stop it and
delete the folder `.external-apps/mlflow/` (or the folder `LP_APPS_DIR` points to). Python 3.12 stays in `.python/`.
