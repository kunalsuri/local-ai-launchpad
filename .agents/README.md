# .agents/: everything an AI agent needs, for any tool

Entry point: [AGENTS.md](../AGENTS.md), the short map. This folder holds the full text. Any agent can read it: Claude
Code, Codex, Antigravity or another. The one page for Claude Code only is `CLAUDE.md`, which imports `AGENTS.md`;
`.claude/` holds Claude Code's settings, the push hook they start, `.claude/agents/reviewer.md` (the tools of the reviewer, and a
pointer to the review skill), and `.claude/skills/`: copies of `skills/`, because
Claude Code looks only there. Edit the source, then run `python launchpad/tools/skills_sync.py`. Write no instructions in
`.claude/`.

| Path | What it is | When to read it |
| --- | --- | --- |
| [skills/pre-push/SKILL.md](skills/pre-push/SKILL.md) | The one "done" checklist, as an [Agent Skill](https://agentskills.io/specification) | Before you push or say a change is finished |
| [skills/review/SKILL.md](skills/review/SKILL.md) | How to review a change that you did not write | When you are the reviewer |
| [skills/ledger-pass/SKILL.md](skills/ledger-pass/SKILL.md) | The final pass over `docs/dev/`: the wiki and the log, then the ledger with the owner | Parts 1 and 3 before the full run. Part 2 after CI passes. |
| [skills/wiki-lint/SKILL.md](skills/wiki-lint/SKILL.md) | Fix broken or old wiki pages | When `wiki.py lint` or `orient.py` reports a problem |
| [rules/utils.md](rules/utils.md) | Rules for the program | Before you edit `launchpad/utils/` |
| [rules/ui-and-tests.md](rules/ui-and-tests.md) | Rules for the pages and the tests | Before you edit `launchpad/ui/` or `launchpad/tests/` |
| [rules/launchers.md](rules/launchers.md) | Rules for the launchers | Before you edit `launchpad.*` or `launchpad/scripts/` |
| [reference/method.md](reference/method.md) | How an agent works here: two diagrams, when to start and stop, parallel work | At the start of a task |
| [reference/golden-rules.md](reference/golden-rules.md) | The 17 golden rules in full, with how to apply each | When a short rule in AGENTS.md is not clear |
| [reference/project.md](reference/project.md) | The mission, the runtime rules and the folders | When you start on the project |
| [reference/testing.md](reference/testing.md) | Test time, its measurements, and the diagnostics commands | Before a long test run |
| [reference/ci.md](reference/ci.md) | CI and dependency hygiene | When CI fails or you change an action pin |
| [reference/release.md](reference/release.md) | The release checklist: version, changelog, draft release | When you prepare a release |

Skills follow the Agent Skills specification: one folder per skill under `skills/`, with a `SKILL.md` whose `name`
equals the folder's name. A link in a skill must also resolve from the copy. `.agents/skills/` is the place that tools share (agentskills.io, "Adding skills support").
`test_docs.TestAgentGuide` checks this folder: every page here is linked from AGENTS.md, and every skill follows the
specification.
