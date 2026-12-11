# Template engine

Copy this folder to `launchpad/engines/<name>/` to add an engine; [the engines contract](../README.md) says what each
file must hold. As it stands it answers `POST /v1/run` with the size of what it was sent, which is what
`launchpad/tests/test_engine_server.py` checks.

Replace, in this order:

1. `engine.json`: `name` (the new folder's name), `title`, `kind`, `summary`, the `hosts` your setup contacts, the
   model's `licence` in plain words, and the `routes` you serve.
2. `requirements.txt`: your packages, each `name==version`.
3. `server.py`: `work()` calls your model, importing its packages inside the function; `--pull` downloads what the
   model needs into `models/engines/`.
4. This README: what the engine does, its licence, how to set it up.

Then write `launchpad/tests/test_engine_<name>.py` with a fake in place of the model.
