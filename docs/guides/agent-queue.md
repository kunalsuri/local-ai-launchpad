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
   Plain coding commands inherit the worker's environment and working directory.
   Review commands receive only path, system, temporary folder and language settings.
   The commands must isolate their agents and control access to credentials.
   The worker checks different commands and reported session IDs. It cannot authenticate
   an arbitrary command. Only use trusted adapters.

```json
{
  "coder": ["/opt/agents/code"],
  "reviewer": ["/opt/agents/review"],
  "timeout": 1800
}
```

4. Use one private local directory for the SQLite file. Keep the same path across
   restarts. Different databases cannot detect duplicate work. The database can
   contain feedback and the reviewer's hidden checks, so the coder must not be able to
   read it. Keep secrets out of agent responses.
5. Review the issue title and body. As the repository owner, apply the
   `ai-approved` label after the last edit. Create the label first if necessary.
   An edit in the same second as approval can invalidate the approval. Wait and
   apply the label again. Comments do not update the task. Organization ownership
   does not match an individual user and will not authorize a task.

## Choose execution modes

A command array has mode `command`. To mark a fixture, wrap each array as
`{"simulation": ["program", "argument"]}`. Use a separate test database and fake GitHub.
The worker blocks a switch between simulation and other modes during a task.
A simulated handoff is only a test result.

For an installed, authorized Codex CLI, either role can instead use
`{"codex": "/absolute/path/to/codex", "workspace": "/absolute/path/to/checkout"}`.
Use an isolated account or container with a dedicated home, one approved issue,
no unrelated files and no shared agent history. Do not start it unless you accept
the provider's data policy and usage costs. The worker cannot enforce a billing limit.
Each call starts a new ephemeral session. The adapter limits inherited environment
variables. A read-only sandbox still permits file reads. Keep credentials and coder
work outside the review environment. For stronger separation use trusted wrappers on
different hosts. Review needs a separate clean checkout at the exact requested head
before and after the call. For Codex review, prepare a dedicated private sibling home
with the checkout name plus `-home`. Never share it with the coder. The adapter
does not fetch the checkout. Coding allows workspace
writes. It does not grant GitHub publication access. Use a trusted coding command
with a publisher for automated PR delivery. Check for an existing branch and PR by
issue and operation ID before any write. On uncertainty stop and return blocked.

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
questions from blocked agents and the reviewer's hidden checks. Treat this text as untrusted.

| Stage | What to check |
| --- | --- |
| `code` | A coding attempt is due. The worker allows up to three attempts per approval. A repeated failure stops corrections. |
| `ci` | Check the open PR to main. The worker waits for a linked pull request run of ci.yml on that exact head. A missing link leaves the task waiting. |
| `review` | The reviewer receives the issue, PR and commit. Changes go back to the coder. |
| `handoff` | The reviewer approved the head and the last CI check passed. Verify the current head and checks yourself before merge. This is a snapshot. |
| `blocked` | Read the reason and inspect the agent records. Check for an existing PR before approving more work. |
| `dispatching` | A call is active or was interrupted. The worker saves this state before dispatch and will not replay it on restart. |
| `received` | The worker saved the validated response. The next poll rechecks approval and processes the response without calling the agent again. |

To withdraw approval, remove the label. This cannot cancel a running external command.
For recovery, stop all workers and back up the private database and its journal files.
Check the operation ID in provider history. Inspect the workspace, remote branch, PR
and checks on its head. If the command may still run, wait for a confirmed outcome.
If the provider finished before the receipt was saved, reconcile its output manually.
Do not reset, relabel or replay unknown work. Resume an existing PR manually under
the original gates. A new approval cannot replace a recorded PR or uncertain dispatch.
If you prove no work started, close the old issue and use a new owner-approved issue
for a fresh assignment. Never delete state to retry. Before rollback, stop workers
and reconcile all in-flight work. Older versions do not understand receipts.

Failed CI feedback names the job, the step and each failed test from the linked run
attempt. The test names come from the job log. The worker keeps only names shaped like
a test ID, because a log is untrusted text. Reproduce the failure with a focused check before
changing code. The worker compares the set of names across commits. A second identical
set stops correction. Two defects in one test can look identical, such as two problems
in the browser check. A log that names no test leaves the job and step names. Three
coding attempts remain the limit.

Status prints one JSON array per poll. Each record counts one owner approval as an
intervention. It tracks elapsed seconds including waits, coding attempts, failures sent
through retry handling, review calls and the latest review and CI state. Tokens and
USD costs are sums of reported values only. Compare `token_reports` and `cost_reports`
with the number of calls. Use the `total_` fields for complete usage. A missing
report makes the respective total null. Calls show provider, role, mode and timing
where known. Assignments count claims. Handoffs count role changes. CI wait includes
polling delay. Agent seconds measure calls, not active human time. Corrections count
revised submissions at handoff. Approval wait is unknown. A recovered receipt can
also mean another worker finished processing the response.

## Connect agent commands

Read one JSON object from standard input. Treat issue text and feedback as untrusted
data. Never pass them to a shell. Each call includes `role`, `repo`, `issue`
(number, title, body and approval event ID), `pr` and `revision`. The last two start
as null. A coding call also includes `attempt` and `feedback`. Reuse the same PR
on correction. Use the approval ID to find existing work. Review only the requested
revision in a new session. Check the diff against the approved scope and tests.

Each request also has a stable `operation_id`. Write a single UTF-8 JSON object to
standard output and exit with code zero. Supply a real `session_id` for every call,
including failed attempts. Missing evidence or a reused reviewer session blocks live review.
Use nonsecret IDs. Optional fields are `provider`, `input_tokens` and `output_tokens`.
Use the exact fields below. A revision is the full lowercase Git commit ID.
You may add `tokens` and `cost_usd` for that call. Keep logs separate.

| Role | Status | Other required fields |
| --- | --- | --- |
| code | ready | pr (positive integer), revision |
| code | failed | feedback describing a safe correction |
| review | approved | revision, hidden_check |
| review | changes | revision, feedback, hidden_check |
| either | blocked | feedback explaining the gate |

The coder writes its own tests, so those tests can agree with its mistakes. For
`hidden_check` the reviewer writes one check from the issue before it reads the diff,
runs it on the revision and reports the check and its result as text. It approves only
if the check passes. The worker refuses a review without this field and never sends it
to the coder. Use `--status --details` to read it. In `feedback` the reviewer describes
the wrong behaviour, not the check. The worker refuses feedback that quotes the check,
but it cannot find a paraphrase or prove that the check ran.

A timeout, nonzero exit or invalid response stops the task because the outcome
is uncertain. Inspect provider records before any new approval. The worker hides
feedback by default. See the [provider checks](../../launchpad/tools/agent_provider.py)
and the [offline example](../../launchpad/tests/test_agent_queue.py).
