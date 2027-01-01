# The project and its folders

Entry point: [AGENTS.md](../../AGENTS.md). This page is the full text; AGENTS.md has the short form.

## Mission and runtime

**`local-ai-launchpad`** is a zero-friction, cross-platform launcher, recommender, and runner for local LLMs powered by `llama.cpp`'s `llama-server`.

- **Core Mantra**: *"Local AI in one command."*
- **Target Platforms**: Windows (PowerShell 5.1+ / 7 & `.bat`), macOS (Bash & `.command`), and Linux (Bash).
- **Zero Third-Party Runtime Dependencies**: Everything inside `utils/` runs strictly on the **Python standard library**. **Python 3.14 is the minimum and the only version CI tests**: `term.MIN_PYTHON` is its single source, `term.require_python()` is called by every program with a command line, and `serve` does not start without it (it judges `EXTRA_ARGS` and runs the guard; `LP_GUARD=0` turns only the guard off). No `pip` packages are permitted for the runtime application; `launchpad/requirements.txt` and `launchpad/package.json` are for developer/test tooling only.
- **The project runs on its own Python, never the system's.** Every launcher calls `launchpad/scripts/lib/bootstrap.bat` or `launchpad/scripts/lib/bootstrap.sh`, which on each start checks that `uv` is on the PATH (the one tool from outside; no download is done for it) and that `.venv` was built from the Python 3.14 uv installed under `.python/` (`launchpad/scripts/lib/venv_check.py`), and sets up only what is missing. It installs no packages: developers install `launchpad/requirements.txt` with [one command](../../launchpad/tests/README.md#coverage). Launchers then run `.venv`'s Python. In `launchpad/scripts/`, only the bootstrap, `launchpad/scripts/lib/app_install.py` and `launchpad/scripts/dev-setup.ps1` run `uv`: `utils/` never does (`test_source_audit`).

## Folders

The file-by-file map is [docs/dev/layout.md](../../docs/dev/layout.md); `test_docs.TestAgentGuide` fails when it drifts. The folders:

| Folder | What is in it |
| --- | --- |
| `utils/` | The program. Python standard library only, one module per job, each with a `launchpad/tests/test_<name>.py`. |
| `ui/` | The single-file pages, one folder each. `launchpad/ui/_shared/` is the one source of the common look (rule 15). |
| `scripts/` | The bootstrap every launcher calls (`lib`) and the Windows developer setup (`dev-setup.ps1`). The launchers themselves are `launchpad.bat`, `launchpad.sh` and `launchpad.command` in the repository root. |
| `tests/` | The offline suite and its doubles ([launchpad/tests/README.md](../../launchpad/tests/README.md)). |
| `tools/` | Developer tools, not part of the app (`ui_sync.py`, `skills_sync.py`, the documentation media). |
| `docs/dev/specs/` | One approved plan per active feature. |
| `docs/` | User documentation, checked by `launchpad/tests/test_docs.py`. |
| `docs/dev/` | The ledger that survives sessions: backlog, decisions, layout (rule 16). |
| `engines/` | Programs that run a model llama.cpp does not (OCR first), each in its own environment, outside `utils/`. The contract: [launchpad/engines/README.md](../../launchpad/engines/README.md); `launchpad/utils/engines.py --check` enforces it. |
| `external-apps/` | Recipes of apps that use the model (Open WebUI first), installed on demand into `.external-apps/` and never shipped with the code. The rules: [launchpad/external-apps/README.md](../../launchpad/external-apps/README.md). |
| `lab/` | Experiments, never shipped or started by the launchers ([launchpad/lab/README.md](../../launchpad/lab/README.md)). |
| `models/`, `bin/`, `data/`, `.venv/`, `.python/`, `.engines/`, `.external-apps/` | Made or filled at run time, git-ignored (models, llama.cpp, New models snapshots, the project's own Python, the engines' environments, installed external apps). |

A model llama.cpp runs, including a vision model with its `mmproj` file, is not an engine: it stays on the `llama-server` path.

## Related updates

For labels and documentation, see [Start here](../../AGENTS.md#0-start-here). Check these dependencies before editing. Update related files in the same change.

| Change | Update | Test that catches drift |
| --- | --- | --- |
| A setting that `utils/` reads | [Configuration in docs/reference.md](../../docs/reference.md#configuration) | `test_docs.TestClaims` |
| A port, an address or what the Guard does | [docs/guides/security.md](../../docs/guides/security.md), [docs/guides/serve.md](../../docs/guides/serve.md), README "Start" | partly `TestClaims` |
| `launchpad/ui/_shared/`, `launchpad/ui/designs/` | Run `python launchpad/tools/ui_sync.py` (rule 15) | `test_harness.TestSharedUiIsInSync` |
| A skill in `.agents/skills/` | Run `python launchpad/tools/skills_sync.py`; a new skill also needs its lines in `.gitignore` | `test_harness.TestSkillsSync` |
| A file or folder named in [docs/dev/layout.md](../../docs/dev/layout.md) | That tree. A new `utils/` module also needs `launchpad/tests/test_<name>.py` | `test_docs.TestAgentGuide`, `test_harness.TestEveryModuleHasTests` |
| How an agent works | [The method](method.md) with both diagrams, the short form in `AGENTS.md`, [how it is built](../../docs/how-it-is-built.md) | `test_docs.TestAgentMethod` |
| A launcher | All three root launchers (`launchpad.bat`, `launchpad.sh`, `launchpad.command`) and both bootstraps in `launchpad/scripts/lib/` | `test_harness.TestLaunchers` |
| A CI action pin | Rule 13 and [.agents/reference/ci.md](ci.md) | `test_harness.TestRepoCanBeCheckedOutByCi` |
| Code that a wiki page lists in `sources` | That page and its `checked_at`, in the [ledger pass](../skills/ledger-pass/SKILL.md) | `test_docs.TestDevWiki` (lint); `wiki.py stale` warns |
| An instruction for agents | `AGENTS.md` (short) or a page in `.agents/` (full), never written in `.claude/` (Claude Code's settings, the reviewer's tools and copies of the skills) | `test_docs.TestAgentGuide` |
