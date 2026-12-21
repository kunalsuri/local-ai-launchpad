# Run approved agent tasks

## Objective
Let the owner queue work, supervise failures and review measured results across sessions.

## User experience
The owner labels an issue `ai-approved`. An opt-in worker polls GitHub and assigns the task
to a configured coding agent. A separate agent reviews the change. The worker shows
the current step and the reason for any stop. The owner controls scope and merge.

## Scope
One branch and PR for assignment, recovery, independent review, metrics and persistence.
Include a test harness and setup guide. No live service activation, paid runs, changes to
repository permissions or automatic merge. Await owner agreement on scope and checks.

## Technical approach
Use a Python developer tool, GitHub CLI, local durable state and explicit agent commands.
The agent provider supplies isolated workspaces and credentials. Treat issue text as data.
Check the owner label event and issue revision. Do not execute issue text as shell commands.
Stop on missing approvals or ambiguous remote results. Stop the worker to disable polling.

## Acceptance criteria
- [ ] Assign an approved issue once and reject unauthorized or stale approval (test: test_agent_worker.TestWorker.test_assignment)
- [ ] Send failures back for correction and stop on repeated failure or an approval gate (test: test_agent_worker.TestWorker.test_recovery)
- [ ] Require separate review of the current revision before handoff (test: test_agent_worker.TestWorker.test_review)
- [ ] Record timing, loops, failures, review, interventions, CI and available usage (test: test_agent_worker.TestWorker.test_metrics)
- [ ] Resume after restart without duplicate dispatch and handle interruptions safely (test: test_agent_worker.TestWorker.test_restart)

## Progress
- [2026-12-21] Started from fa16930. Orientation passed. Next step is owner approval.

## Tried and failed
- None.
