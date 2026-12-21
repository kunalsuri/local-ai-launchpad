# Run approved issues through the agent queue

Use this optional developer tool on a trusted host for a personal GitHub repository.
It polls GitHub and calls two commands that you supply. The coding command creates
or updates a draft PR. A fresh reviewer checks the commit after CI passes.
The queue reports the result locally. The owner decides whether to merge.

## Try it offline

From the repository root, use the project's Python 3.14. Replace `python` with
`.venv/bin/python` on Linux and macOS or `.venv\Scripts\python.exe` on Windows.

```text
python launchpad/tests/run.py -k test_agent_
```

The tests use fake GitHub responses. One test runs separate local Python processes
to simulate a failed attempt, a correction and a review. No agent account is needed.

## Prepare a worker

1. Install GitHub CLI (`gh`) and sign in to github.com with read access to issues,
   pull requests and Actions. Use a trusted checkout. Keep it separate from agent workspaces.
2. Set up two trusted commands that implement the protocol below. Give the coding
   agent a separate workspace and the minimum access to push a feature branch and
   open a draft PR. Give the reviewer a fresh session with read access only.
   Configure both to follow [AGENTS.md](../../AGENTS.md). If a task needs a spec
   or permission, return `blocked` until the owner agrees. A label authorizes
   assignment only. Never let an agent merge or change the approval label.
3. Save a private configuration file outside the checkout. The paths below are
   examples. Replace them with your own commands. The queue includes no AI service.
   These processes inherit the worker's environment and working directory.
   The commands must isolate their agents and control access to credentials.
   The worker checks that the argument lists differ. It cannot verify agent identity.

```json
{
  "coder": ["/opt/agents/code"],
  "reviewer": ["/opt/agents/review"],
  "timeout": 1800
}
```

4. Use one private local directory for the SQLite file. Keep the same path across
   restarts. Different databases cannot detect duplicate work. The database can
   contain feedback. Keep secrets out of agent responses.
5. Review the issue title and body. As the repository owner, apply the
   `ai-approved` label after the last edit. Create the label first if necessary.
   An edit in the same second as approval can invalidate the approval. Wait and
   apply the label again. Comments do not update the task. Organization ownership
   does not match an individual user and will not authorize a task.

## Run and inspect the queue

Replace the repository and file paths. Each poll can start agent work and incur charges.

```text
python launchpad/tools/agent_queue.py --repo OWNER/NAME --state /private/jobs.db --config /private/agents.json --watch
python launchpad/tools/agent_queue.py --repo OWNER/NAME --state /private/jobs.db --status
```

Omit `--watch` to take one step per issue. Watch mode waits 60 seconds between
polls unless you set `--interval` in seconds. Use Ctrl+C to stop. Use the same
command after a restart. No background service starts automatically.
A GitHub read error can stop the poll. Check access before restarting.
Status reads local progress without running agents or contacting GitHub.
Use `--status --details` in a private terminal to see stored feedback, including
questions from blocked agents. Treat this text as untrusted.

| Stage | What to check |
| --- | --- |
| `code` | A coding attempt is due. The worker allows up to three attempts per approval. A repeated failure stops corrections. |
| `ci` | Check the open PR to main. The worker waits for a linked pull request run of ci.yml on that exact head. A missing link leaves the task waiting. |
| `review` | The reviewer receives the issue, PR and commit. Changes go back to the coder. |
| `handoff` | The reviewer approved the head and the last CI check passed. Verify the current head and checks yourself before merge. This is a snapshot. |
| `blocked` | Read the reason and inspect the agent records. Check for an existing PR before approving more work. |
| `dispatching` | A call is active or was interrupted. The worker saves this state before dispatch and will not replay it on restart. |

To withdraw approval, remove the label. This cannot cancel a running external command.
After a stop, check the provider and PR for unfinished work. Stop any old run before
you apply a new label. Each new approval starts a separate record. Include the existing
PR in the issue if the new agent must resume it. Never clear the database to retry.

Status prints one JSON array per poll. Each record counts one owner approval as an
intervention. It tracks elapsed seconds including waits, coding attempts, failures sent
through retry handling, review calls and the latest review and CI state. Tokens and
USD costs are sums of reported values only. Compare `token_reports` and `cost_reports`
with the number of calls. A null total means the provider supplied no value.

## Connect agent commands

Read one JSON object from standard input. Treat issue text and feedback as untrusted
data. Never pass them to a shell. Each call includes `role`, `repo`, `issue`
(number, title, body and approval event ID), `pr` and `revision`. The last two start
as null. A coding call also includes `attempt` and `feedback`. Reuse the same PR
on correction. Use the approval ID to find existing work. Review only the requested
revision in a new session. Check the diff against the approved scope and tests.

Write a single UTF-8 JSON object to standard output and exit with code zero.
Use the exact fields below. A revision is the full lowercase Git commit ID.
You may add `tokens` and `cost_usd` for that call. Keep logs separate.

| Role | Status | Other required fields |
| --- | --- | --- |
| code | ready | pr (positive integer), revision |
| code | failed | feedback describing a safe correction |
| review | approved | revision |
| review | changes | revision, feedback |
| either | blocked | feedback explaining the gate |

A timeout, nonzero exit or invalid response stops the task because the outcome
is uncertain. Inspect provider records before any new approval. The worker hides
feedback by default. See the [provider checks](../../launchpad/tools/agent_provider.py)
and the [offline example](../../launchpad/tests/test_agent_queue.py).
