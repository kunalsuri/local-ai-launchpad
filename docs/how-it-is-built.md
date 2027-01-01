# How this project is built with coding agents

Launchpad has two goals:

1. **Help people to start with local AI.** One launcher finds a model that fits the computer, gets it and runs it.
2. **Show a way to build software with coding agents.** This repository is the worked example. A person decides, coding
   agents write code, and tests check the work.

This page explains the second goal. Back to the [documentation home](README.md).

## The idea

A coding agent starts each session with no memory, and it can say "done" too early. So the repository gives it three
things:

| The agent needs | What it is here |
| --- | --- |
| **A map**: where things are and which rules apply | [AGENTS.md](../AGENTS.md), and the full text in [.agents/](../.agents/README.md) |
| **A memory**: what is known, decided and still open | [docs/dev/](dev/index.md): a small wiki, [decisions](dev/decisions.md), [backlog](dev/backlog.md) |
| **A check it can run**: a clear pass or fail | [The tests](../launchpad/tests/README.md), run on the computer, and again on GitHub for Linux, macOS and Windows. This automatic run is called CI (continuous integration) |

## The loop

| Step | Who | What happens |
| --- | --- | --- |
| 1. Ask | Person | Say what you want, and how you would notice that it works |
| 2. Plan | Agent | For a big feature, or work that needs more than one session, write a short plan: a [spec](dev/specs/README.md). It lists what must be true at the end, and the test that shows each point |
| 3. Approve | **Person** | Read the plan. Correct it or accept it |
| 4. Test ("red") | Agent | Write a test first. See it fail for the right reason |
| 5. Code ("green") | Agent | Make the smallest change that passes. Then tidy the code |
| 6. Review | Another agent | Read the change with fresh eyes, because an agent rates its own work too well |
| 7. Remember | Agent | Update the wiki, so the next session starts with what this one learned |
| 8. Check | CI | Run the tests on every system |
| 9. Merge | **Person** | Accept the change, or send it back |

The same loop as two diagrams, and when an agent stops to ask: [the method](../.agents/reference/method.md)
(`.agents/reference/method.md`).

Steps 4 and 5 are test-driven development. The person keeps the important decisions: the plan, the
merge, and what goes into the lists of decisions and open work.

## Which agents can use it

The rules are plain Markdown in `AGENTS.md`, and the step-by-step procedures are
[Agent Skills](https://agentskills.io/specification) in `.agents/skills/`: a common file format. They do not belong to
one tool.

- **Claude Code** reads `CLAUDE.md`, which imports `AGENTS.md`. Its hooks (commands that the tool runs by itself)
  show the state of the work at the start, and stop a push when the tests did not pass.
- **Pi** reads `AGENTS.md` and finds `.agents/skills/` (its documentation says so; not tried with this project).
- **Another agent**: tell it to read `AGENTS.md` first. Without the hooks, CI is what stops a bad change.

## Use it in your own project

Start small. Add a part only when you miss it.

1. Write a short `AGENTS.md`: what the project is, where things are, the test command, and the rules you can check.
   For Claude Code, add a `CLAUDE.md` with the line `@AGENTS.md`.
2. Have one command that runs all tests. Run it in CI on each pull request.
3. Keep a list of decisions, each with its reason, so an agent does not undo one that looks wrong.
4. Use a spec for a big feature, or for work that needs more than one session. Copy the [template](dev/specs/README.md).
5. When an agent makes the same mistake twice, write a rule. If you can, write a test instead.

Then give your agent this message:

```text
Read AGENTS.md. I want: <what you want, and how I would notice that it works>.
Write a short plan with a test for each part. Stop, and wait for my approval.
```

Let an agent work alone only in a place where a mistake is cheap: a container, a virtual machine or a cloud session,
without your passwords.

## What this does not prove

This is one project by one person. The method was not compared with another one here. Tests find only what they check, and
an agent can write a wrong test for its own wrong code. That is why a person approves the plan and the merge.

## Read more

- [Best practices for Claude Code](https://code.claude.com/docs/en/best-practices): give the agent a check it can run,
  keep the instructions short, ask for evidence.
- [Pi](https://github.com/earendil-works/pi): a small agent that uses the same files.
- In this repository: [the 17 golden rules](../.agents/reference/golden-rules.md), with how to apply each, and
  [the feature workflow](../AGENTS.md#feature-workflow).
