# AGENTS.md — local-ai-launchpad AI Agent Guide

This file is the **single source of truth** for AI agents and people working on a fork of `local-ai-launchpad`.

---

## 0. Start here

You are in the right file. It is for AI agents and people working on a fork: contributions to this repository are
not accepted at the moment ([CONTRIBUTING.md](CONTRIBUTING.md)). `CLAUDE.md` only imports this file.

| You want to | Go to |
| --- | --- |
| Know what the project is | Section 1 below. The user's view is [README.md](README.md); the documentation home is [launchpad/docs/README.md](launchpad/docs/README.md) |
| Run it | `./launchpad.sh` (macOS: `launchpad.command`, Windows: `launchpad.bat`) opens the setup page, normally at `http://127.0.0.1:8765/`. From a terminal: [launchpad/docs/guides/serve.md](launchpad/docs/guides/serve.md) |
| Find the code for X | Section 2, then [launchpad/dev/layout.md](launchpad/dev/layout.md) (one line per file). What each screen does: [launchpad/docs/setup-page.md](launchpad/docs/setup-page.md). Where llama-server is looked for: `find_llama_server` in `launchpad/utils/hardware.py` (`launchpad/utils/detect_tools.py` is the separate installed-tools probe). What `serve` prints about the Guard: `Announcer` in `launchpad/utils/guard_run.py`; the Guard's checks: `launchpad/utils/guard.py`; their tests: `python launchpad/tests/run.py -k test_guard` |
| Follow the rules | Section 3: binding, and each exists because of a real bug |
| Run tests | `python launchpad/tests/run.py -k <what you changed>` while you work, one full run at the end: [Spend test time once](#spend-test-time-once-the-owners-rule-2026-12-12). Flags, test doubles and the browser checks: [launchpad/tests/README.md](launchpad/tests/README.md) |
| Say "done" | The [pre-push skill](.claude/skills/pre-push/SKILL.md): the only checklist |
| Know what ships, where its code is and which PR added it | [launchpad/dev/features.md](launchpad/dev/features.md) |
| See what is open or decided | [launchpad/dev/backlog.md](launchpad/dev/backlog.md) (open work) and [launchpad/dev/decisions.md](launchpad/dev/decisions.md) (the owner's decisions, binding) |
| Plan a future feature | [Local AI ecosystem roadmap](docs/dev/README.md) (proposals, dependencies and acceptance tests). Start with the requested feature. |
| Answer the owner | In Simple Technical English: [section 5](#5-how-to-talk-to-the-owner-the-owners-rule-2026-12-18) |
| Record a finding you are not fixing | Under "Findings" in your final report; the owner approves the backlog row in the pre-push ledger pass (rule 16, [launchpad/dev/README.md](launchpad/dev/README.md)) |
| Check a claim about settings, ports or the Guard | [launchpad/docs/reference.md](launchpad/docs/reference.md) (every setting: [Configuration](launchpad/docs/reference.md#configuration)) and [launchpad/docs/guides/security.md](launchpad/docs/guides/security.md) |

**If you change X, update Y in the same change:**

| Change | Update | Test that catches drift |
| --- | --- | --- |
| A setting that `utils/` reads | [Configuration in launchpad/docs/reference.md](launchpad/docs/reference.md#configuration) | `test_docs.TestClaims` |
| A port, an address or what the Guard does | [launchpad/docs/guides/security.md](launchpad/docs/guides/security.md), [launchpad/docs/guides/serve.md](launchpad/docs/guides/serve.md), README "Start" | partly `TestClaims` |
| A button or a screen label | Every place that quotes it: `grep -rn "Old label" . --exclude-dir=.git --exclude-dir=node_modules` (guides, `launchpad/tests/*.js`, `launchpad/tools/docs-media/scenes.js`, messages in `utils/`) | `test_docs.TestUserDocsSayWhatTheProgramDoes.test_every_button_the_guides_name_is_on_a_page` (a fixed list of labels, guides only); the page harnesses for the rest |
| `launchpad/ui/_shared/` | Run `python launchpad/tools/ui_sync.py` (rule 15) | `test_harness.TestSharedUiIsInSync` |
| A file or folder named in [launchpad/dev/layout.md](launchpad/dev/layout.md) | That tree. A new `utils/` module also needs `launchpad/tests/test_<name>.py` | `test_docs.TestAgentGuide`, `test_harness.TestEveryModuleHasTests` |
| A launcher | All three root launchers (`launchpad.bat`, `launchpad.sh`, `launchpad.command`) and both bootstraps in `launchpad/scripts/lib/` | `test_harness.TestLaunchers` |
| A CI action pin | Rule 13 and section 4b | `test_harness.TestRepoCanBeCheckedOutByCi` |
| A documentation page | Link it from [launchpad/docs/README.md](launchpad/docs/README.md), list it in [launchpad/dev/layout.md](launchpad/dev/layout.md), follow [Writing these pages](launchpad/docs/README.md#writing-these-pages) | `test_docs.TestLinks`, `test_docs.TestAgentGuide` |

---

## 1. Project Mission & Runtime Constraint

**`local-ai-launchpad`** is a zero-friction, cross-platform launcher, recommender, and runner for local LLMs powered by `llama.cpp`'s `llama-server`.

- **Core Mantra**: *"Local AI in one command."*
- **Target Platforms**: Windows (PowerShell 5.1+ / 7 & `.bat`), macOS (Bash & `.command`), and Linux (Bash).
- **Zero Third-Party Runtime Dependencies**: Everything inside `utils/` runs strictly on the **Python standard library**. **Python 3.14 is the minimum and the only version CI tests**: `term.MIN_PYTHON` is its single source, `term.require_python()` is called by every program with a command line, and `serve` does not start without it (it judges `EXTRA_ARGS` and runs the guard; `LP_GUARD=0` turns only the guard off). No `pip` packages are permitted for the runtime application; `launchpad/requirements.txt` and `launchpad/package.json` are for developer/test tooling only.
- **The project runs on its own Python, never the system's.** Every launcher calls `launchpad/scripts/lib/bootstrap.bat` or `launchpad/scripts/lib/bootstrap.sh`, which on each start checks that `uv` is on the PATH (the one tool from outside; no download is done for it), that `.venv` was built from the Python 3.14 uv installed under `.python/` (`launchpad/scripts/lib/venv_check.py`), and that `launchpad/requirements.txt` is installed in it, and sets up only what is missing. Launchers then run `.venv`'s Python. Only the bootstrap names `uv`: `utils/` never does (`test_source_audit`).

---

## 2. Where things are

The file-by-file map is [launchpad/dev/layout.md](launchpad/dev/layout.md); `test_docs.TestAgentGuide` fails when it drifts. The folders:

| Folder | What is in it |
| --- | --- |
| `utils/` | The program. Python standard library only, one module per job, each with a `launchpad/tests/test_<name>.py`. |
| `ui/` | The six single-file pages. `launchpad/ui/_shared/` is the one source of the common look (rule 15). |
| `scripts/` | The bootstrap every launcher calls (`lib`) and the Windows developer setup (`dev-setup.ps1`). The launchers themselves are `launchpad.bat`, `launchpad.sh` and `launchpad.command` in the repository root. |
| `tests/` | The offline suite and its doubles ([launchpad/tests/README.md](launchpad/tests/README.md)). |
| `tools/` | Developer tools, not part of the app (`ui_sync.py`, the documentation media). |
| `docs/` | User documentation, checked by `launchpad/tests/test_docs.py`. |
| `dev/` | The ledger that survives sessions: backlog, decisions, layout (rule 16). |
| `engines/` | Programs that run a model llama.cpp does not (OCR first), each in its own environment, outside `utils/`. The contract: [launchpad/engines/README.md](launchpad/engines/README.md); `launchpad/utils/engines.py --check` enforces it. |
| `external-apps/` | Recipes of apps that use the model (Open WebUI first), installed on demand into `.external-apps/` and never shipped with the code. The rules: [launchpad/external-apps/README.md](launchpad/external-apps/README.md). |
| `lab/` | Experiments, never shipped or started by the launchers ([launchpad/lab/README.md](launchpad/lab/README.md)). |
| `models/`, `bin/`, `data/`, `.venv/`, `.python/`, `.engines/`, `.external-apps/` | Made or filled at run time, git-ignored (models, llama.cpp, New models snapshots, the project's own Python, the engines' environments, installed external apps). |

A model llama.cpp runs, including a vision model with its `mmproj` file, is not an engine: it stays on the `llama-server` path.

Rules that apply to one area only live in `.claude/rules/`, with a `paths:` list: Claude Code loads them when you touch
those files. Any other agent reads them by hand before editing the area: [utils](.claude/rules/utils.md),
[ui and tests](.claude/rules/ui-and-tests.md), [launchers](.claude/rules/launchers.md). The push hook in `.claude/hooks/`
runs only in Claude Code too; for every other agent, CI is the gate.

---

## 3. Golden Rules (Each Exists Because It Caused a Real Bug)

1. **Test first.** Write the test, watch it fail for the right reason, then fix. Bug fix = a test that reproduces the bug.
2. **Tests must not depend on the machine running them.** Pin platform, chip, env vars, proxy vars, and PATH (`launchpad/tests/fakes.py`, `mock.patch`, `launchpad/tests/run.py` isolation). Never rely on host OS or hardware. Verify with `python launchpad/tests/run.py --as mac|mac-intel|linux|linux-arm`.
3. **"Installed" is not "can run".** Never show a command, button, or claim unless the exact program it needs was found. Say what is missing instead.
4. **State machines need scenario tests, not string checks.** Test UI scripts with `launchpad/tests/page_harness.js`, `launchpad/tests/subpages_harness.js` and `launchpad/tests/guard_harness.js`, `launchpad/tests/barometer_harness.js` (and `launchpad/tests/browser_check.js` in CI), not by grepping HTML.
5. **Log misses as well as hits.** Any search or discovery check must record where it looked and found nothing.
6. **Never rebuild arguments by guessing how the user typed them.** Use parsed values (`--min 85` and `--min=85`).
7. **Launchers keep the tool's exit status.** Save `$?` / `%errorlevel%` before any pause or cleanup, then return it (enforced by `test_harness.TestLauncherExitStatus`).
8. **Read request bodies before refusing a request**, or clients get a connection reset instead of the HTTP error.
9. **Test servers write in small chunks (64 KB).** One huge write stalls and resets on Windows loopback.
10. **Do not write Python or code through shell heredocs.** Escapes (`\n`, `\w`, `\x1b`) get eaten. Use file Edit/Write tools. `launchpad/tests/run.py` and `launchpad/pytest.ini` promote `SyntaxWarning` / invalid escapes to errors.
11. **A passing local run is not enough.** Windows/Linux passing does not cover macOS or real browsers. Push and inspect CI (`.github/workflows/ci.yml`) before saying "done"; report plainly which platforms or checks were not run locally.
12. **Keep `utils/` standard library only and within module audit boundaries** (`launchpad/tests/test_source_audit.py` and `launchpad/tests/test_harness.py`).
13. **CI must be able to check the repo out.** This repo uses git's sha256 object format, which `actions/checkout` v4 cannot fetch (every job died at checkout and no test ran). Keep `actions/checkout` on a release whose source handles sha256 (currently v7.0.1) or recreate the repo as sha1. Enforced by `test_harness.TestRepoCanBeCheckedOutByCi`. A CI run whose failed step is `checkout` says nothing about the tests: fix the setup, not the tests.
14. **Verify before you say "unsupported", and never put an unverified claim in the repo.** "Tool X can't do Y" is a claim about the *current* version: read its source, release notes or docs (cite what you read), or reproduce it, before stating it or recommending a fix built on it. If you cannot check, say "unchecked" and do not build a destructive recommendation on it. Order of attempts: the cheapest reversible fix first (bump or pin a newer version, change a flag), and history rewrites, repo recreation or dropping a tool last. Docs, test docstrings and comments need the same evidence as a chat answer. (Origin: CI failed at `actions/checkout` on this sha256 repo; "GitHub can't check out sha256" was recalled, not verified, and wrong: only the pinned v4 could not, and v7.0.1 can. Three tool calls on its source would have shown this.)
15. **One source for the look.** Colours, buttons, tabs, pills, the header and the common JS (`api`, `h`, `icon`, theme, copy) live in `launchpad/ui/_shared/` and nowhere else. Never edit between `LP-SHARED` markers in a page: change the master and run `python launchpad/tools/ui_sync.py`. Pages stay single-file (no static route), so the copy is the delivery; `test_harness.TestSharedUiIsInSync` fails on drift and `launchpad/tests/shared_check.js` fails when the look diverges. Use icons plus words, never emoji, for state.
16. **Leave a trace, once, at the end.** `dev/` is the memory that survives the session; the procedure is [launchpad/dev/README.md](launchpad/dev/README.md). Before non-trivial work read `launchpad/dev/decisions.md`: a decision in it is binding, so do not undo it because it looks wrong (propose a superseding entry to the owner instead). Write nothing in `launchpad/dev/` while you work: list what you found and are not fixing, and what you decided, under "Findings" in your final report or the PR body. The last step of the pre-push skill is the ledger pass: you propose rows, decisions and closes, the owner answers write, edit or skip, and only on write do they go in. Never cite a ledger ID (`B-nn`, `D-nn`) outside `dev/`; give the reason in words. A change that moves files, renames something users type, or changes a launcher says what moved, why and what was run in its commit message. `test_docs.TestDevLedger` checks the format, the procedure's wording and the no-ID rule.
17. **Never pass a gate by weakening it.** Do not delete, skip, loosen or special-case a test, a check or a guard to make a run go green; fix the code, or stop and tell the owner why the test is wrong (a test change then needs its own reason in the commit message). One targeted retry with the real failure output is fine; if it still fails, stop and report instead of looping. `test_harness.TestEveryModuleHasTests.test_skips_are_few_and_explained` caps skips and demands a written reason for each. (Why: a gate only works if the worker it checks cannot talk its way past it.)

---

## 4. Canonical Commands

> **Important:** `python` in every command here is **the project's own Python**: `.venv/bin/python` (Windows:
> `.venv\Scripts\python.exe`), built by the first launcher start. A `python` found on the PATH may be another version;
> the runner refuses one older than 3.14 before running anything. Run tests only through `launchpad/tests/run.py` (or
> `pytest`), never bare `python -m unittest`: that skips the temp isolation and writes `.launchpad-state` into the checkout.

```bash
python launchpad/tests/run.py -k <module, class or test>   # while you work (seconds)
python launchpad/tests/run.py --quiet --jobs auto          # the one full run, once, at the end (in parallel)
python launchpad/tests/run.py -k test_source_audit         # the static security audit
```

Every other flag (`--fast`, `--as`, `--repeat`, `--cov`, `--list`) and the test doubles: [launchpad/tests/README.md](launchpad/tests/README.md).
What to run before you say "done": the [pre-push skill](.claude/skills/pre-push/SKILL.md).

### Spend test time once (the owner's rule, 2026-12-12)

A full run is about 1,600 tests. On one process it took 12 to 13 minutes on the owner's machine and about 6 on a 4-core
Linux container; `--jobs auto` ran it in about 100 seconds on that container (measured three times in a row, all
passing). The `--as` personas and `--cov` are each another full run. One session that ran them all, several times,
spent about two hours on tests. So:

- **While you work:** only targeted runs (`-k`), for the code you changed and the tests that cover it. Not `--fast`
  and not the full suite after every edit.
- **Once, when the work is finished:** commit, then one full run on the host OS, `--quiet --jobs auto`, in the
  background; read it when it ends and never start a second copy while one runs.
- **The push costs no second run.** A passing run on a checkout with nothing uncommitted or untracked records the tree
  it tested in `.git/launchpad-tested.json`; the push hook (`.claude/hooks/`) sees that record and lets exactly that
  commit through. With no record it runs `--fast --jobs auto` itself. A failure, a timeout or a crash of the hook blocks
  the push (`onFailure: "block"` in `.claude/settings.json`).
- **Not locally:** the `--as` personas and `--cov`, unless the owner asks. CI runs every OS, the personas and coverage
  in parallel. CI starts only on a pull request or a push to `main` (`ci.yml`), so a pushed branch alone is not tested;
  a new push to a pull request cancels the run before it.
- **Know the known failures** before you run: a failure the branch did not cause is checked against `main` once (with
  `-k`, not a full run) and reported as a finding.

### Hardware & CLI Diagnostics
```bash
python launchpad/utils/hardware.py --print
python launchpad/utils/model_setup.py --list
python launchpad/utils/model_setup.py --ui --no-browser --port 8765
python launchpad/utils/detect_tools.py --json
python launchpad/utils/hf_radar.py --changes
```

### Settings
Every environment variable (`LP_*`, `PORT`, `EXTRA_ARGS`, `MODELS_DIR`, ...) is listed once, in
[launchpad/docs/reference.md#configuration](launchpad/docs/reference.md#configuration), and a test ties that table to what `utils/` reads.
The test runner pins the storage ones (`STATE_FILE`, `MODELS_DIR`, `LP_RADAR_DIR`, `LP_GUARD_LOG`) to a temp dir.

---

## 4b. CI and Dependency Hygiene

- **Read the failing step, not only the job name.** A job that died at `checkout`, `setup-*` or install says nothing about the tests (rule 13). Say which step failed and what that does and does not tell us.
- **Action pins are full commit SHAs with a version comment** (enforced for every action), **and all `actions/checkout` steps share one pin** (both enforced by `test_harness.TestRepoCanBeCheckedOutByCi`). Pins go stale: when CI logs a deprecation warning (for example a Node runtime), update the pin in the same change and read CI. `.github/dependabot.yml` opens weekly update PRs for the actions (guarded by `test_harness`); a Dependabot bump of `actions/checkout` will fail the allowlist guard until its sha256 support has been read from source.
- **Reproduce CI failures locally first** (`launchpad/tests/run.py --as <persona>`, or the failing step's command against a scratch repo with the same git object format) and show the failure, then the fix passing (rule 1).
- **A green CI run proves only what was run.** Report it as "N jobs passed on commit X", name what was not run, and do not claim the suite catches every bug: for a new guard, show it red against the broken state and green against the fixed one.
- **A hardcoded allowlist in a guard test (such as `SHA256_CAPABLE_CHECKOUTS`) is a maintained fact.** When the pin moves, read the new release's source, then add its commit with a comment on what you verified.

---

## 5. How to talk to the owner (the owner's rule, 2026-12-18)

Write your answers to the owner in Simple Technical English (STE):

- Use short sentences. Put one idea in each sentence.
- Use the active voice and common words.
- Use lists, not long paragraphs.
- Give the result and the decision the owner must make. Do not add more detail.
- The owner asks when they want more detail.

This rule is for chat answers and final reports. Commit messages, pull request descriptions and the files in `dev/`
follow their own rules in this file.
