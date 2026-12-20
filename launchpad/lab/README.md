# The lab: experiments

A place to try a model, a library or an idea before it becomes part of the launchpad. The entry point for agents is [AGENTS.md](../../AGENTS.md).

## Rules

- One folder per experiment, `launchpad/lab/<name>/`, with a `README.md`: what you tried, how to run it, what you
  found, and the date.
- Nothing here is shipped or started by the launchers, and `launchpad/utils/` never imports from here.
- The standard-library rule and the `utils/` audit do not apply: an experiment may use any package, in its own
  environment (`launchpad/lab/<name>/.venv/`, git-ignored), never the project's `.venv`.
- Still applies: Python files must compile without warnings and hold no stray control characters (the repository's own
  checks), and no model file, secret or personal data is committed.
- What you found goes into the experiment's README; anything worth doing next goes under "Findings" in your report, and
  the owner approves a row in [the backlog](../../engineering/backlog.md) in the ledger pass.

## From the lab to an engine

When an experiment proves useful, move it to `launchpad/engines/<name>/` and meet [the engines contract](../engines/README.md):
a manifest, pinned requirements, a server on 127.0.0.1, tests that run with a fake, and the licence in plain words.
