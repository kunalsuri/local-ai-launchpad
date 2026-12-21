# .agents/: everything an AI agent needs, for any tool

Entry point: [AGENTS.md](../AGENTS.md), the short map. This folder holds the full text. Any agent can read it: Claude
Code, Codex, Antigravity or another. The one page for Claude Code only is `CLAUDE.md`, which imports `AGENTS.md`;
`.claude/` holds Claude Code's settings and the push hook they start, never instructions.

| Path | What it is | When to read it |
| --- | --- | --- |
| [skills/pre-push/SKILL.md](skills/pre-push/SKILL.md) | The one "done" checklist, as an [Agent Skill](https://agentskills.io/specification) | Before you push or say a change is finished |
| [skills/ledger-pass/SKILL.md](skills/ledger-pass/SKILL.md) | The final pass over `docs/dev/`: the wiki and the log, then the ledger with the owner | Parts 1 and 3 before the full run. Part 2 after CI passes. |
| [skills/wiki-lint/SKILL.md](skills/wiki-lint/SKILL.md) | Fix broken or old wiki pages | When `wiki.py lint` or `orient.py` reports a problem |
| [rules/utils.md](rules/utils.md) | Rules for the program | Before you edit `launchpad/utils/` |
| [rules/ui-and-tests.md](rules/ui-and-tests.md) | Rules for the pages and the tests | Before you edit `launchpad/ui/` or `launchpad/tests/` |
| [rules/launchers.md](rules/launchers.md) | Rules for the launchers | Before you edit `launchpad.*` or `launchpad/scripts/` |
| [reference/golden-rules.md](reference/golden-rules.md) | The 17 golden rules in full, with how to apply each | When a short rule in AGENTS.md is not clear |
| [reference/project.md](reference/project.md) | The mission, the runtime rules and the folders | When you start on the project |
| [reference/testing.md](reference/testing.md) | Test time, its measurements, and the diagnostics commands | Before a long test run |
| [reference/ci.md](reference/ci.md) | CI and dependency hygiene | When CI fails or you change an action pin |
| [reference/ai-native-method.md](reference/ai-native-method.md) | The method as a whole: map, wiki, ledger, tools, loop and gates, and how to adopt it elsewhere | When you copy this setup into another project, or need the big picture |

Skills follow the Agent Skills specification: one folder per skill under `skills/`, with a `SKILL.md` whose `name`
equals the folder's name. `.agents/skills/` is the place that tools share (agentskills.io, "Adding skills support").
`test_docs.TestAgentGuide` checks this folder: every page here is linked from AGENTS.md, and every skill follows the
specification.
