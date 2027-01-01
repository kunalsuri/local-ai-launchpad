# The method: how an agent works here

Entry point: [AGENTS.md](../../AGENTS.md). This page says who does what, and when an agent stops. The rules are in
[golden-rules.md](golden-rules.md), and the last steps are in the [pre-push skill](../skills/pre-push/SKILL.md).

**In one sentence:** the owner decides what to build and what goes into `main`; between these two, the agent works alone.

## The process

```mermaid
flowchart TD
    accTitle: How one piece of work goes from a request to main
    accDescr: The owner asks, approves the spec of a large change, and approves the merge. The agent does the rest.
    ask(["Owner: a clear request, or Go on"]) --> start["Agent: run orient.py, read the decisions"]
    start --> doubt{"Must I guess, or does it break a decision?"}
    doubt -- yes --> question["Agent: ask one question and stop"]
    question --> answer(["Owner: answer"])
    answer --> start
    doubt -- no --> size{"Large, or more than one session?"}
    size -- yes --> spec["Agent: write a spec with a test for each criterion"]
    spec --> yes1(["Owner: approve the spec"])
    yes1 --> red
    size -- "no: the request is the approval" --> red["Agent: write one test and see it fail"]
    red --> green["Agent: smallest change that passes"]
    green --> more{"Is a criterion open?"}
    more -- yes --> red
    more -- no --> review["Reviewer: own check first, then the diff"]
    review --> finding{"Is there a real fault?"}
    finding -- "yes: test first" --> red
    finding -- no --> full["Agent: wiki, commit, one full test run, pull request"]
    full --> ci{"Is CI green?"}
    ci -- no --> red
    ci -- yes --> yes2(["Owner: approve the merge"])
    yes2 --> done["Agent: check CI on main"]
```

## Who talks to whom

```mermaid
sequenceDiagram
    accTitle: The messages between the owner, the agent, the reviewer and GitHub
    accDescr: The agent reads the repository, asks for approval of a spec, has the change reviewed, and asks for the merge.
    actor Owner
    participant Agent
    participant Repo as Repository
    participant Reviewer
    participant GitHub
    Owner->>Agent: Request, or "Go on"
    Agent->>Repo: orient.py, decisions, wiki.py about a file
    Repo-->>Agent: State, next criterion, rules
    opt Large change
        Agent->>Owner: Spec, and only the questions that matter
        Owner-->>Agent: Approve the spec
    end
    opt Package of a plan
        Agent->>GitHub: Push the lock
        GitHub-->>Agent: Accepted, or rejected: take another package
    end
    loop Each criterion
        Agent->>Repo: Test that fails, then code, then commit
    end
    Agent->>Reviewer: Request or spec, and the diff. No hints
    Reviewer-->>Agent: Findings
    Agent->>Repo: Correct each real fault, test first
    Agent->>Repo: One full test run
    Agent->>GitHub: Push, pull request
    GitHub-->>Agent: CI result
    Agent->>Owner: Result, what was not run, one decision
    Owner-->>Agent: Approve the merge
    Agent->>GitHub: Merge, then check CI on main
```

## When to start

**A clear request that breaks no decision is the approval.** Start, and do not ask "shall I?". Two cases need a yes first:

- A large change, or work for more than one session: write a [spec](../../docs/dev/specs/README.md) and wait.
- An idea from the roadmap that the owner did not ask for.

The merge into `main` always needs its own yes.

## Go on

"Go on" means: take the next step without a new explanation. Take the first of these that exists:

1. Your own open pull request with a red check or an open finding.
2. The next free package of an approved plan (see [Parallel work](#parallel-work)).
3. The next open criterion of an approved spec. Leave out a criterion that only the owner can do, and name it in the report.
4. If nothing is open: propose one row of the [backlog](../../docs/dev/backlog.md), and stop.

## When to stop

Stop and ask one question when:

- you must guess what the owner wants, or the request breaks a [decision](../../docs/dev/decisions.md);
- the next step deletes data, costs money, needs a password, publishes something or adds a runtime package;
- a test, a check or a rule would have to become weaker;
- the same check failed twice and you know nothing new.

Before you stop, commit what is green and write the last check and the next step in the spec. In the question, say what
you found, name the choices and recommend one.

## Four questions

The code does not show what is only in the owner's head. Before the first spec for an area, look in the decisions. If they do
not answer these questions for that area, ask them once, with a real place in the code as the example:

1. What looks wrong here, but is right?
2. What must an agent never touch?
3. Which past mistake must not come back?
4. What needs your yes first?

"I do not know" is a good answer. Propose each answer as a decision in the [ledger pass](../skills/ledger-pass/SKILL.md),
so that nobody asks again.

## Review

An agent judges its own work too kindly. So one that did not write the change follows the
[review skill](../skills/review/SKILL.md). In Claude Code this is the agent `reviewer`, which has no edit tools. In another
tool, open a new session. Give it the request or the spec, and the diff: no hints, and no story of how you did it. If
nobody else can review, report "review: not run".

One round is enough for a small change. Order a second one after a large correction.

## Parallel work

Use this only for a plan with two or more packages. Work in a row is simpler, and it is safer when packages share files.

**The plan** is a spec with a table, as in the [template](../../docs/dev/specs/README.md#a-plan-with-packages). A package is the
work of one session: one branch and one pull request into `main`. First the owner approves the spec and it is merged into
`main`: before that, no other session can see the table.

- **Free** means: its state is `waiting`, each package that it needs is `done`, and it has no branch on GitHub. `orient.py`
  names the packages that the table allows. Only GitHub knows the locks.
- **Files.** Each package names the files that it changes. Two packages with the same file need an order.
  `wiki.py lint` reports a table without one. If you need a file of another package, stop and ask.
- **Shared lists,** such as `docs/dev/log.md`, `docs/dev/layout.md` and `CHANGELOG.md`, are open to each package. Add your own
  lines only. In a merge conflict, keep the lines of both sides.
- **State.** Write `done` with the date in the pull request of the package itself. So the table is true when it is merged.

### Lock a package

Do this before you read more or write code. `<session>` is a name for your session with the time, so that no two locks are
the same. First fetch, and look for a branch that exists already:

```bash
git fetch origin
git ls-remote origin "plan/*"
git checkout -b plan/<spec>-<package> origin/main
git commit --allow-empty -m "Lock <spec>-<package>: <session>"
git push origin plan/<spec>-<package>
```

- **The push is accepted:** the package is yours. Work on this branch.
- **The push is rejected:** another session was faster. Do not pull, merge or force. Delete your local branch and take
  the next free package.
- **The push is not allowed,** because your session may only push to another branch: you have no lock. Tell the owner, and
  work only if no other session runs.
- **No package is free:** say which ones are in work, and stop.
- **A session stopped:** its lock stays. Only the owner gives the package to another session.

The commit is needed. Git accepts a push that brings nothing new, so with a branch alone both sessions believe that they
have the package. In Claude Code the push hook first runs the fast tests in a new clone; this takes some time.

## What a program checks, and what it does not

| Part | Checked by |
| --- | --- |
| The way to this page, both diagrams, the reviewer's tools | `test_docs.TestAgentMethod` |
| The table of a plan, the next package, the lock commands | `test_orient.TestPackages`, `wiki.py lint` |
| Commands that lose work | `.claude/settings.json`, in Claude Code only. A script passes it. To unstage a file, use `git reset <file>` |
| A push without tests | The push hook, in Claude Code only, and CI |
| The questions, the stops, the quality of a review | Nothing. The owner sees them in the pull request |

No comparison shows that this method is faster or better. Change it when it gets in the way, and write down the case.
