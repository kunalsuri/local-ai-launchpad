# AGENTS.md — local-ai-launchpad AI Agent Guide

The entry point for AI agents (Claude Code, Codex, Antigravity or any other) and people working on a fork of
`local-ai-launchpad`. It is a short map: the full text is in the [.agents/](.agents/README.md) folder.

---

## 0. Start here

You are in the right file. It is for AI agents and people working on a fork: contributions to this repository are
not accepted at the moment ([CONTRIBUTING.md](CONTRIBUTING.md)). `CLAUDE.md` only imports this file.

| You want to | Go to |
| --- | --- |
| Start a session | `python launchpad/tools/orient.py` (Claude Code runs it at start), then [docs/dev/index.md](docs/dev/index.md). Before you edit a file: `python launchpad/tools/wiki.py about <file>` |
| Know what the project is | Section 1 below. The user's view is [README.md](README.md); the documentation home is [docs/README.md](docs/README.md) |
| Run it | `./launchpad.sh` (macOS: `launchpad.command`, Windows: `launchpad.bat`) opens the setup page, normally at `http://127.0.0.1:8765/`. From a terminal: [docs/guides/serve.md](docs/guides/serve.md) |
| Find the code for X | Section 2, then [docs/dev/layout.md](docs/dev/layout.md) (one line per file). What each screen does: [docs/setup-page.md](docs/setup-page.md). Where llama-server is looked for: `find_llama_server` in `launchpad/utils/hardware.py` (`launchpad/utils/detect_tools.py` is the separate installed-tools probe). What `serve` prints about the Guard: `Announcer` in `launchpad/utils/guard_run.py`; the Guard's checks: `launchpad/utils/guard.py`; their tests: `python launchpad/tests/run.py -k test_guard` |
| Follow the rules | Section 3: binding. The full text, with the bug behind each rule: [.agents/reference/golden-rules.md](.agents/reference/golden-rules.md) |
| Run tests | `python launchpad/tests/run.py -k <what you changed>` while you work, one full run at the end: [Spend test time once](#spend-test-time-once-the-owners-rule-2026-12-12). Flags, test doubles and the browser checks: [launchpad/tests/README.md](launchpad/tests/README.md) |
| Say "done" | The [pre-push skill](.agents/skills/pre-push/SKILL.md): the only checklist |
| Find a feature, open work or a decision | [docs/dev/features.md](docs/dev/features.md), [docs/dev/backlog.md](docs/dev/backlog.md) (open work, by area), [docs/dev/decisions.md](docs/dev/decisions.md) (binding; read its index table first) |
| Plan a feature | [Ideas](docs/dev/roadmap.md), [how the parts fit](docs/dev/index.md), [spec template](docs/dev/specs/README.md). Follow the loop below. |
| Answer the owner | In Simple Technical English: [section 5](#5-how-to-talk-to-the-owner-the-owners-rule-2026-12-18) |
| Record a finding you are not fixing | Under "Findings" in your final report; the owner approves the backlog row in the pre-push ledger pass (rule 16, [docs/dev/README.md](docs/dev/README.md)) |
| Check a claim about settings, ports or the Guard | [docs/reference.md](docs/reference.md) (every setting: [Configuration](docs/reference.md#configuration)) and [docs/guides/security.md](docs/guides/security.md) |

**If you change X, update Y in the same change:**

| Change | Update | Test that catches drift |
| --- | --- | --- |
| A setting that `utils/` reads | [Configuration in docs/reference.md](docs/reference.md#configuration) | `test_docs.TestClaims` |
| A port, an address or what the Guard does | [docs/guides/security.md](docs/guides/security.md), [docs/guides/serve.md](docs/guides/serve.md), README "Start" | partly `TestClaims` |
| A button or a screen label | Every place that quotes it: `grep -rn "Old label" . --exclude-dir=.git --exclude-dir=node_modules` (guides, `launchpad/tests/*.js`, `launchpad/tools/docs-media/scenes.js`, messages in `utils/`) | `test_docs.TestUserDocsSayWhatTheProgramDoes.test_every_button_the_guides_name_is_on_a_page` (a fixed list of labels, guides only); the page harnesses for the rest |
| `launchpad/ui/_shared/` | Run `python launchpad/tools/ui_sync.py` (rule 15) | `test_harness.TestSharedUiIsInSync` |
| A file or folder named in [docs/dev/layout.md](docs/dev/layout.md) | That tree. A new `utils/` module also needs `launchpad/tests/test_<name>.py` | `test_docs.TestAgentGuide`, `test_harness.TestEveryModuleHasTests` |
| A launcher | All three root launchers (`launchpad.bat`, `launchpad.sh`, `launchpad.command`) and both bootstraps in `launchpad/scripts/lib/` | `test_harness.TestLaunchers` |
| A CI action pin | Rule 13 and [.agents/reference/ci.md](.agents/reference/ci.md) | `test_harness.TestRepoCanBeCheckedOutByCi` |
| A documentation page | Link it from [docs/README.md](docs/README.md), list it in [docs/dev/layout.md](docs/dev/layout.md), follow [Writing these pages](docs/README.md#writing-these-pages) | `test_docs.TestLinks`, `test_docs.TestAgentGuide` |
| Code that a wiki page lists in `sources` | That page and its `checked_at`, in the [ledger pass](.agents/skills/ledger-pass/SKILL.md) | `test_docs.TestDevWiki` (lint); `wiki.py stale` warns |
| An instruction for agents | This file (short) or a page in `.agents/` (full), never `.claude/`, which holds Claude Code's settings only | `test_docs.TestAgentGuide` |

## 1. The project

Launchpad runs local models on Windows, macOS and Linux. See [project and Python 3.14 setup](.agents/reference/project.md).

## 2. Where things are

The file-by-file map is [docs/dev/layout.md](docs/dev/layout.md); the folders: [.agents/reference/project.md](.agents/reference/project.md#folders). Before you edit an area, read its rules:
[utils](.agents/rules/utils.md), [ui and tests](.agents/rules/ui-and-tests.md), [launchers](.agents/rules/launchers.md).
The push hook in `.claude/hooks/` runs only in Claude Code; for every other agent, CI is the gate.

## Feature workflow

Start one branch from current `main` per feature or fix. Never push directly or force-push to `main`.

1. Read the relevant code, tests and decisions. Check for an existing spec. Ideas on the roadmap need owner approval.
2. For a significant feature, or work that will span sessions, agree on one spec in `docs/dev/specs/<feature>.md` before coding. Small fixes can use the issue or PR.
3. Pick one unchecked criterion. Reproduce the gap, make the smallest change and run the focused check.
   Inspect actual output. For UI work, try the user flow. Mark progress only with evidence (`wiki.py spec <spec> --write` ticks a criterion when its test passes).
4. Repeat for the next criterion. If the same failure repeats twice, pause retries and inspect the cause.
   If blocked or scope must change, record the last check and next step in the same spec and ask the owner.
5. Review the diff against the criteria. Update each fact in one place. Follow rule 16 and the pre-push checklist.
   Keep results in the PR. Commit the spec before removing it so Git retains the plan.
   Remove it when all criteria pass and durable knowledge is saved. Keep unfinished specs for the next session.
   Never add separate session reports or handovers.
6. Use one PR per branch. Merge only after all checks pass on the final commit and the owner explicitly approves.
7. Verify the merge, delete only the merged branch if still present, then verify CI on the merge commit on `main`.

## 3. Golden rules (each exists because it caused a real bug)

1. **Test first.** Watch the test fail for the right reason, then fix. A bug fix starts with a test that reproduces it.
2. **Tests do not depend on the machine.** Pin platform, chip, environment, proxy and PATH (`launchpad/tests/fakes.py`).
3. **"Installed" is not "can run".** Show a command, button or claim only when the program it needs was found.
4. **State machines get scenario tests** in the Node page harnesses, not string checks on HTML.
5. **Log misses as well as hits.** A search records where it looked and found nothing.
6. **Never rebuild arguments by guessing how the user typed them.** Use the parsed values.
7. **Launchers keep the tool's exit status** (`test_harness.TestLauncherExitStatus`).
8. **Read a request body before you refuse the request**, or the client gets a connection reset.
9. **Test servers write in 64 KB chunks.** One huge write resets on Windows loopback.
10. **Do not write code through shell heredocs.** Escapes get eaten: use the file tools.
11. **A passing local run is not enough.** Push, read CI, and say which platforms were not run.
12. **`utils/` is standard library only**, within the audit's limits (`test_source_audit.py`, `test_harness.py`).
13. **CI must be able to check the repo out.** This sha256 repo needs an `actions/checkout` release verified for sha256.
14. **Verify before you claim, and put no unverified claim in the repo.** Read the source or reproduce; else say "unchecked".
15. **One source for the look:** `launchpad/ui/_shared/`, copied by `python launchpad/tools/ui_sync.py`. Icons plus words.
16. **Leave a trace, once, at the end.** Write nothing in `docs/dev/` while you work (active specs are separate). At the end, update the wiki pages and the log yourself; the owner answers the ledger pass ([docs/dev/README.md](docs/dev/README.md)).
17. **Never pass a gate by weakening it.** Fix the code, or stop and tell the owner why the test is wrong.

## 4. Commands

`python` here is the project's own: `.venv/bin/python` (Windows: `.venv\Scripts\python.exe`). Run tests only through
`launchpad/tests/run.py`, never bare `python -m unittest`.

```bash
python launchpad/tests/run.py -k <module, class or test>   # while you work (seconds)
python launchpad/tests/run.py --quiet --jobs auto          # the one full run, once, at the end (in parallel)
python launchpad/tests/run.py -k test_source_audit         # the static security audit
```

### Spend test time once (the owner's rule, 2026-12-12)

- **While you work:** only targeted `-k` runs. Not `--fast`, not the full suite after every edit.
- **At the end:** commit, then one full run with `--quiet --jobs auto`, in the background. Never start a second copy.
- **Not locally:** the `--as` personas and `--cov`, unless the owner asks. CI runs them.
- Full text, the timings and the diagnostics commands: [.agents/reference/testing.md](.agents/reference/testing.md).

## 5. How to talk to the owner (the owner's rule, 2026-12-18)

Use Simple Technical English (STE) in chat and reports. Use short, active sentences. Give the result and any decision the owner needs to make.
