# AGENTS.md — local-ai-launchpad AI Agent Guide

## 0. Start here

For AI agents and people working on a fork. See [CONTRIBUTING.md](CONTRIBUTING.md) for the current contribution policy.

1. Run `python launchpad/tools/orient.py` and read [the index](docs/dev/index.md).
2. Before editing, run `python launchpad/tools/wiki.py about <file>`. Read the relevant rules in section 2.
3. Check [what else to update](.agents/reference/project.md#related-updates) and follow the feature workflow.

| Task | Where to look |
| --- | --- |
| Start Launchpad | [README](README.md), [docs](docs/README.md), [terminal guide](docs/guides/serve.md) |
| Check settings or access | [Reference](docs/reference.md), [configuration](docs/reference.md#configuration), [security](docs/guides/security.md) |
| Know how to work and when to stop | [The method](.agents/reference/method.md), with two diagrams |
| Plan work | [Features](docs/dev/features.md), [backlog](docs/dev/backlog.md), [binding decisions](docs/dev/decisions.md), [roadmap](docs/dev/roadmap.md), [spec](docs/dev/specs/README.md) |
| Understand a rule | [Agent resources](.agents/README.md), [golden rules](.agents/reference/golden-rules.md), [CI](.agents/reference/ci.md) |
| Test and finish | [Test guide](launchpad/tests/README.md), [pre-push checklist](.agents/skills/pre-push/SKILL.md), [release checklist](.agents/reference/release.md). Report unresolved issues under Findings. |
| Find llama-server or Guard output | `find_llama_server` in `launchpad/utils/hardware.py`, `Announcer` in `launchpad/utils/guard_run.py`. Run `python launchpad/tests/run.py -k test_guard`. |
| A button or a screen label | Run `grep -rn "Old label" . --exclude-dir=.git --exclude-dir=node_modules`. Update guides, JS tests, docs-media scenes and messages. Check `test_every_button_the_guides_name_is_on_a_page` and page harnesses. |
| Change how a page looks | [DESIGN.md](DESIGN.md), then [designs](launchpad/ui/designs/README.md). Run `python launchpad/tests/run.py -k test_designs`. |
| A documentation page | Link from [docs/README.md](docs/README.md), follow its [writing guide](docs/README.md#writing-these-pages) and update [docs/dev/layout.md](docs/dev/layout.md). Run `TestLinks`, `TestAgentGuide` and `TestDevLedger`. |

## 1. The project

Launchpad has two goals: help people to start with local AI on Windows, macOS and Linux, and show [how a project is built with coding agents](docs/how-it-is-built.md). See [project and Python 3.14 setup](.agents/reference/project.md).

## 2. Where things are

The file-by-file map is [docs/dev/layout.md](docs/dev/layout.md); the folders: [.agents/reference/project.md](.agents/reference/project.md#folders). Before you edit an area, read its rules:
[utils](.agents/rules/utils.md), [ui and tests](.agents/rules/ui-and-tests.md), [launchers](.agents/rules/launchers.md).
The push hook in `.claude/hooks/` runs only in Claude Code; for every other agent, CI is the gate.

## Feature workflow

Start one branch from current `main` per feature or fix. Never push directly or force-push to `main`.
[The method](.agents/reference/method.md) has the diagrams, the list of cases where you stop and ask, and parallel work.

- **A clear request that breaks no decision is the approval.** Start. A spec and a merge still need their own yes.
- **"Go on"** means: take the next free package or open criterion of an approved spec. [The order](.agents/reference/method.md#go-on).

1. Read the relevant code, tests and decisions. Check for an existing spec. Ideas on the roadmap need owner approval.
2. For a significant feature, or work that will span sessions, agree on one spec in `docs/dev/specs/<feature>.md` before coding. Small fixes can use the issue or PR.
   For a new area, ask the owner the [four questions](.agents/reference/method.md#four-questions) once.
3. Pick one unchecked criterion. Reproduce the gap, make the smallest change and run the focused check.
   Inspect actual output. For UI work, try the user flow. Mark progress only with evidence (`wiki.py spec <spec> --write` ticks a criterion when its test passes).
4. Repeat for the next criterion. If the same failure repeats twice, pause retries and inspect the cause.
   If blocked or scope must change, record the last check and next step in the same spec and ask the owner.
5. Have the change reviewed by an agent that did not write it ([review skill](.agents/skills/review/SKILL.md)). Update each fact in one place. Follow rule 16 and the pre-push checklist.
   Keep results in the PR. Commit the spec before removing it so Git retains the plan.
   Remove it when all criteria pass and durable knowledge is saved. Keep unfinished specs for the next session.
   Never add separate session reports or handovers.
6. Use one PR per branch. Merge only after all checks pass on the final commit and the owner explicitly approves.
7. Verify the merge, delete only the merged branch if still present, then verify CI on the merge commit on `main`.

## 3. Golden rules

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
15. **One source for the look:** `launchpad/ui/_shared/` and `launchpad/ui/designs/`, copied by `python launchpad/tools/ui_sync.py`. Icons plus words.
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

### Spend test time once (the owner's rule)

- **While you work:** only targeted `-k` runs. Not `--fast`, not the full suite after every edit.
- **At the end:** commit, then one full run with `--quiet --jobs auto`, in the background. Never start a second copy.
- **Not locally:** the `--as` personas and `--cov`, unless the owner asks. CI runs them.
- Full text, the timings and the diagnostics commands: [.agents/reference/testing.md](.agents/reference/testing.md).

## 5. How to talk to the owner (the owner's rule)

Use Simple Technical English (STE) in chat and reports. Use short, active sentences. Give the result and any decision the owner needs to make.
