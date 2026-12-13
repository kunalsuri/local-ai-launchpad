# Backlog

One row per thing found and not fixed, added in the pre-push ledger pass. This is v0.1: the ledger starts empty. Format and rules:
[README.md](README.md). Decisions: [decisions.md](decisions.md).

Status: `open`, `doing`, `done`, `wontfix`. Where: a path, plus a function or heading, never a line number.

| ID | Status | What | Where | Found by | Ref |
| --- | --- | --- | --- | --- | --- |
| B-01 | open | OpenCode 2 fetches its model list from models.opencode.ai in the background and no setting to stop it was found in its source; the page says so instead | `launchpad/utils/clients.py` `coding` (the network text) | Lab run of OpenCode 2.5.1, PR #2, 2026-12-13 | PR #2 |
| B-02 | open | The external-apps contract fits only Python apps in their own venv serving a port, so a native program such as OpenCode cannot be a recipe and is given as instructions | `launchpad/external-apps/README.md` | Code tile design, PR #2, 2026-12-13 | PR #2 |
| B-03 | open | A full test run prints `AttributeError: 'NoneType' object has no attribute 'guard_tick'` from `serve()`'s watch thread when a test gives it no app; the tests still pass (same on main) | `launchpad/tests/test_ui_server.py` `TestServe` | Full runs on main and PR #2, 2026-12-13 | PR #2 |
