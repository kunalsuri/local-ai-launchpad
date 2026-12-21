# The AI-native method: how this repository is set up for coding agents

Entry point: [AGENTS.md](../../AGENTS.md). This page explains the method as a whole, so that you can copy it into
another project. Each part names the file that holds it here; copy the file and change the project-specific lines.

## The problem it solves

- A coding agent starts every session with no memory.
- Without help, it reads whole files or studies the code again, which costs tokens and time.
- It can undo a choice that looks wrong but has a reason.
- It grades its own work too kindly, so "done" needs a check that the agent does not control.

The method gives the agent three things: a **map** (where things are), a **memory** (what is known and decided), and
**gates** (tests and hooks that keep both true).

## The three layers

The layers follow Karpathy's "LLM Wiki" pattern.

| Layer | What it is | Here |
| --- | --- | --- |
| Raw sources | The truth. Agents read it but never copy it into the wiki. | The code, the tests, Git history |
| Wiki | Short pages that agents write and keep current. They summarise the sources and link to them. | `docs/dev/` |
| Schema | The rules for the wiki: the formats, the procedure and the checks. | `AGENTS.md`, `.agents/`, `docs/dev/README.md`, the tests |

The wiki is small. It holds what the code cannot say: why a part works as it does, what must stay true, the traps,
the decisions and the open work. A number or a list that the code holds is linked, not copied, because a copy drifts.

## The file tree

```text
AGENTS.md                     The map: a short entry point for every agent tool (at most 110 lines)
CLAUDE.md                     One line: imports AGENTS.md (Claude Code reads CLAUDE.md)
.agents/
  README.md                   The table of everything in this folder
  rules/<area>.md             Rules for one area of the code; read before you edit that area
  reference/<topic>.md        Full text: the golden rules, the project, testing, CI, this page
  skills/<name>/SKILL.md      Procedures in the Agent Skills format: pre-push, ledger-pass, wiki-lint
.claude/
  settings.json               Claude Code settings only: the SessionStart hook and the push hook. No instructions
  hooks/pre_push_gate.py      Blocks `git push` until the tests pass on the exact tree being pushed
docs/dev/
  README.md                   The procedure for this folder and the formats
  index.md                    The catalogue: read first. How the parts fit, then one line per page
  log.md                      One line per event, newest last
  wiki/<part>.md              One page per part of the program, with front matter
  decisions.md                What the owner decided and why: an index table, then one entry per decision
  backlog.md                  What was found and not fixed: one row each, with an area
  features.md                 What ships: one row per feature, with its code and its user documentation
  specs/<work>.md             One spec per piece of work that spans sessions; the template is the README
  layout.md                   One line per file (a test keeps it true)
launchpad/tools/wiki.py       Answers questions about the wiki and checks it
launchpad/tools/orient.py     Prints where the work stands at the start of a session
```

Instructions live in `AGENTS.md` and `.agents/`, which every agent tool can read. Tool-specific folders such as
`.claude/` hold settings only, so two copies of a rule cannot disagree.

## The parts

### The map: AGENTS.md

- Section 0 is a table: "You want to ... Go to ...". An agent finds its next file in one read.
- The [related updates table](project.md#related-updates) links each change to affected files and checks.
- The golden rules: one line each. The full text, with how to apply each rule, is in
  [golden-rules.md](golden-rules.md).
- A test (`test_docs.TestAgentGuide`) checks that every path and test name in the map exists, that the file stays
  under its line limit, and that every page in `.agents/` is linked from it.

### Wiki pages

Each page in `docs/dev/wiki/` starts with front matter:

```yaml
---
sources: [path/to/module.py, path/to/page.html]
tests: [path/to/test_module.py]
decisions: [D-nn]
checked_at: <commit>
---
```

- `sources` and `tests` tie the page to the code. `wiki.py about <file>` finds the page from any of its sources.
- `decisions` names the decisions that bind this part.
- `checked_at` is the commit at which someone read the sources and found the page true. `wiki.py stale` lists pages
  whose sources changed after that commit. This is a warning, not a failure: a code change does not fail CI because a
  page was not re-read, and nobody is pushed to bump `checked_at` without reading.
- The body has fixed headings: what the part does, what must stay true, traps, where the code is.
- Start with three pages, for the parts agents work on most. Add a page only when it saves reading.

### The ledger: decisions, backlog, features

- **Decisions** are binding. An agent does not undo one because it looks wrong; it proposes a new entry to the owner.
  Each entry has `Status:`, `Decided:` and `Why:` lines. A table at the top lists every entry, so an agent reads the
  table and opens only the entry it needs. A test keeps the table equal to the entries.
- **Backlog** rows have the columns `ID | Status | Area | What | Where | Found by | Ref`. "Where" is a path plus a
  function or heading, never a line number, because line numbers change with every edit. "Area" is one word from a
  fixed list, so a search finds every row for one part.
- **Features** has one row per feature: what it does, its code, its user documentation.
- IDs (`D-nn`, `B-nn`) are used only inside `docs/dev/`. Code, user docs and tests give the reason in words. The link
  runs one way, from the ledger to the code. A test checks this.

### Specs

- One spec per piece of work that spans sessions, from the template in `docs/dev/specs/README.md`.
- Each acceptance criterion can end with `(test: module.Class.method)`. `wiki.py spec <file> --write` runs those tests
  and ticks only the criteria whose test passes. The agent never ticks a criterion by hand.
- "Progress" has one line per session: the last check, its result, the next step. The next session starts there.
- "Tried and failed" records what did not work and why, so the next session does not try it again.
- When every criterion passes and the knowledge is saved in the wiki, the spec is deleted. Git keeps it.

### The tools

`launchpad/tools/wiki.py` (standard library only):

| Command | What it does |
| --- | --- |
| `about <file>` | The wiki pages, decisions, open backlog rows and tests for one file |
| `lint` | Missing front matter, a source or test that does not exist, an unknown decision, a page `index.md` does not link, a bad log line |
| `stale` | Pages whose sources changed after `checked_at` |
| `graph` | The links from each page to its sources, tests, decisions and other pages |
| `spec <file> [--write]` | Runs the tests named by a spec's criteria; with `--write`, ticks those that pass |

`launchpad/tools/orient.py` prints, in about 20 lines: the branch, the files changed against `main` (files with a wiki
page first), whether a full test run passed on this exact checkout, each spec's next criterion and last Progress line,
the last log lines, and the lint and stale counts. It never fails: a session start must not break.

### The hooks

- **SessionStart** (in `.claude/settings.json`) runs `orient.py`, so every Claude Code session starts with the
  summary. Other tools: run `python launchpad/tools/orient.py` first, as AGENTS.md says.
- **Pre-push** (`.claude/hooks/pre_push_gate.py`) blocks `git push` unless the tests passed on the exact tree being
  pushed. A full run records that tree in `.git/launchpad-tested.json`, so the hook does not run the suite twice. For
  agents without hooks, CI is the gate.

## The loop

1. **Orient.** Run `orient.py`. Read `docs/dev/index.md`. Read the decisions index table before non-trivial work.
2. **Ask before you edit.** Run `wiki.py about <file>` for each file you will change.
3. **Plan.** For work that spans sessions, write a spec with test-linked criteria. Get the owner's approval.
4. **Work one criterion at a time.** Write the test first and watch it fail for the right reason. Make the smallest
   change. Run only the targeted tests (`run.py -k <name>`). If the same failure repeats twice, stop and find the
   cause.
5. **Write nothing in `docs/dev/` while you work**, except your spec. Findings you do not fix go under "Findings" in
   the final report.
6. **Review with fresh eyes.** A separate agent, with no part in the work, reads the diff against the spec and the
   rules, because an agent grades its own work too kindly.
7. **Before the full run**, check the active spec and complete part 1 (the [ledger-pass skill](../skills/ledger-pass/SKILL.md)): update each wiki page whose
   sources changed, set `checked_at` in a commit of its own, add one log line. No owner approval is needed: these pages
   describe the code, and a test checks them.
8. **One full test run**, then push, then read CI on every platform.
9. **After CI passes**, complete part 2 and propose new backlog rows and decisions to the owner. The owner answers write, edit or skip.
   Only on write do they go in.

## The gates

| Gate | What it stops |
| --- | --- |
| `test_docs.TestAgentGuide` | A map that names a missing file or test, or an `.agents/` page that AGENTS.md does not link |
| `test_docs.TestDevLedger` | A badly formed row or decision, a line number in "Where", a ledger ID outside `docs/dev/` |
| `test_docs.TestDevWiki` | A lint problem, a decisions table that differs from the entries, two pages with one name |
| The pre-push hook | A push of a tree that no full test run passed |
| CI on every platform | "It passed on my machine" |
| The GitHub ruleset for `main` ([ci.md](ci.md)) | A direct push or a merge with a failed check. It runs on GitHub, outside the agent's shell. An agent with admin access could still change it |
| Golden rule 17 | Passing a gate by weakening it: fix the code, or stop and tell the owner |

## How to adopt it in another project

1. Copy `AGENTS.md` and keep its shape: section 0 (the two tables), the project, where things are, the feature
   workflow, the golden rules, the commands, how to talk to the owner. Replace the content.
2. Add `CLAUDE.md` with one line, `@AGENTS.md`, if you use Claude Code.
3. Copy `.agents/` and keep the skills `pre-push`, `ledger-pass` and `wiki-lint`. Write your own `rules/` per area and
   your own golden rules: one line each, each a rule you can check.
4. Create `docs/dev/` with `README.md`, `index.md`, an empty `log.md`, `decisions.md` with an empty index table,
   `backlog.md` with the header row, `features.md`, `docs/dev/specs/README.md` (the spec template), and `layout.md`.
5. Copy `wiki.py` and `orient.py`. Change the paths they read if your layout differs. Both use the Python standard
   library only.
6. Write three wiki pages for the parts you change most. Set `checked_at` to the commit you read.
7. Copy the documentation tests (`TestAgentGuide`, `TestDevLedger`, `TestDevWiki`) and point them at your files.
8. Add the SessionStart hook and the pre-push hook, or the equivalent in your agent tool. Make CI run the tests.
9. Measure: compare tokens and time per task before and after. Add pages only where the numbers show a gain.

What to leave out at the start: embeddings, a search index, a database. At this size (tens of pages), plain Markdown,
front matter and `grep` are enough.

## Sources

- Karpathy, A. (2026, April 4). *LLM Wiki* [GitHub Gist].
  https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f
- Anthropic. (2025, November 26). *Effective harnesses for long-running agents*.
  https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
- Anthropic. (2025, September 29). *Effective context engineering for AI agents*.
  https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- Carlini, N. (2026, February 5). *Building a C compiler with a team of parallel Claudes*. Anthropic.
  https://www.anthropic.com/engineering/building-c-compiler
- Rajasekaran, P. (2026, March 24). *Harness design for long-running apps*. Anthropic.
  https://www.anthropic.com/engineering/harness-design-long-running-apps
- Anthropic. *Equipping agents for the real world with Agent Skills*.
  https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills
- Agent Skills specification. https://agentskills.io/specification
- Claude Code documentation: memory and best practices. https://code.claude.com/docs/en/memory,
  https://code.claude.com/docs/en/best-practices
