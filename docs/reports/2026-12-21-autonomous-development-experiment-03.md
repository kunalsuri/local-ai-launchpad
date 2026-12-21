# Autonomous development experiment 03

## Summary

Settings can download seven compatibility fields without a new server route.
The team recovered a plan from disk, tested the feature in Chromium and corrected
one review finding. The queue handled scripted faults. Real agent work used
separate sessions under a coordinator. The queue did not start those sessions.

## Delivery and measurements

The coordinator handled planning, implementation, documentation and verification.
Seven fresh agents covered architecture, queue QA, context recovery, two test
harnesses, security review and code review. One deliberate recovery handoff
used no prior messages. The reviewers received the diff, spec and rules independently.

At 14:50 UTC the spec was in Git. The owner approved the scope and checks in one
response. Work resumed by 17:22 UTC. The gap includes waiting. At 17:24 UTC
the branch contained two implementation iterations. Elapsed time from 14:46 to
that checkpoint was about 158 minutes by the workspace clock. Active time, per-agent
and total tokens and cost were unavailable. No estimate uses synthetic usage.

1. The setup server already returns a hardware snapshot alongside secrets. We read
   only validated enums, positive capacities, integer thread count and two presence
   flags from the current page. Zero capacity maps to null. The alternate adapter
   is often a fallback. The flags cannot enumerate installed GPUs. No new backend,
   permissions, telemetry or dependencies were necessary.
2. Both new Node scenarios and one Chromium check failed on the missing button.
   The page class then passed all 12 tests. Chromium used Enter to download and
   parse the file and compare CPU and RAM. Windows, macOS and Linux inputs were
   fixtures. This did not test real graphics cards. We extended two harness files.
3. Security review found no leak. Code review found that export could overwrite
   sync feedback. A new assertion failed on that case. The coordinator separated
   the two live regions in c7dd6bb. This was an agent correction outside the queue.
   No feature failure triggered the two-repeat stop.
4. One of 117 documentation tests expected the download in Git. We registered
   the runtime filename alongside the OpenCode output in test_docs.py. Chromium
   checks the exact name. The follow-up review found no remaining status issue.
   The final spec run passed all three checks.

The test runner and generated page kept the source and shipping copy together.
wiki.py spec runs the same test twice for two related criteria. Keep the browser
check separate because the fake DOM cannot verify a downloaded file. Keep owner
control over scope and ledger changes. The approval gap makes wall time a poor
measure of coding effort. Keep the single full run and GitHub Actions matrix.
The PR records the final diff counts, full run, CI wait, checks by commit and
ledger response so recording results does not change the tested revision.

## Objective and baseline

Measure how much of a private system export the team can deliver under existing controls.
At 14:46 UTC on 2026-12-21 the coordinator queried GitHub with gh after the sandbox blocked
the first request. GitHub reported PR #43 merged at 14:35 UTC. The main clone pointed to
eff87c3. We started feature/system-json there. Python 3.14.10 ran the repository harness.

## Queue experiment

The QA session ran `launchpad/tests/run.py -k test_agent_`. All 31 tests passed in 0.195 s.
These tests use simulated GitHub responses and providers. The worker, SQLite and child
processes are real. No live issue was assigned. No paid provider was enabled.

| Capability and failure | Observed response |
| --- | --- |
| Assignment, missing approval and edited issue | test_assignment rejects ineligible work. test_revocation_during_review prevents handoff. |
| Two claimants | Two workers synchronized before the SQLite claim. Only one dispatched. |
| Recovery after a bad implementation | A temporary provider returned 5 for distance(4). The assertion failed. A second implementation passed the positive case. |
| Independent review | A separate scripted check caught distance(-3) returning -3. The next provider used abs. Review passed on that revision. This tests routing, not AI judgement. |
| Failed CI and repeats | test_ci_failure_and_review_changes routes failure to code. test_recovery stops the second identical failure. Two different revisions with failed CI also stopped because CI feedback was generic. |
| Stale review | test_review and test_recheck_before_handoff reject mismatched or superseded revisions. |
| Invalid provider output | test_reject_ambiguous_results and test_command_failure reject invalid results. |
| Measurement | test_metrics used fixture usage. test_missing_usage_is_unknown preserved null. The temporary run recorded three attempts, two failures, two reviews and one intervention. Tokens and cost stayed null. |
| Persistence | test_restart reopened state and continued from CI. KeyboardInterrupt during review left dispatching on restart. No duplicate call occurred. An operator must resolve that uncertainty. |

The extra exercise used temporary Python processes, synthetic revisions and simulated CI.
It reopened the database between polls and reached handoff in 0.257 s. Its counts exclude
the feature work. It cannot verify live provider identity, GitHub permissions or billing.

## Context recovery and repository design

One fresh session received the objective, checkout path and a read-only recovery task.
It found eff87c3, the untracked spec, both open criteria, the approval gate and the
first failing test to write. It repeated a small source lookup to locate sync and its
test. It retained the privacy boundary. It flagged unspecified enum and missing-value
rules. No transcript was needed. An independent clone would miss an untracked spec.

AGENTS.md and the thin CLAUDE.md import keep rules in one place. Only the former
was tested directly. Keep the area rules and pre-push and ledger skills. The index and
log led to the queue. The decision index and backlog showed no competing export plan.
wiki.py about found the ledger rule but no export guide. Source search found Settings.
orient.py identified the exact base as in the [earlier trial](2026-12-21-orient.md).
It also listed two completed specs from main. These distract from unfinished work.
The [workflow study](agent-workflow.md) called for trials. This single handoff gives
evidence of recovery in a shared checkout. It cannot establish cost savings.

## Improvement roadmap

No critical failure was observed in the isolated runs. Effort and risk below are estimates.

| Priority | Evidence and proposal | Benefit | Effort and risk |
| --- | --- | --- | --- |
| High | Interrupted dispatch stayed pending. Document a reconciliation check against provider history before an owner resets it. | Resume safely | Small. A blind reset could duplicate work. |
| Medium | CI retries got identical feedback across revisions. Include stable failed check names when available. Keep the attempt cap. | Separate distinct failures | Medium. Changing names may hide repeats. |
| Medium | Both criteria use one scenario suite. Give each scenario a selectable test ID. | Avoid rerunning unrelated cases and checking both boxes too early | Medium. Keep full suite coverage. |
| Low | orient.py listed two finished plans. Group completed specs below active tasks. | Shorter recovery output | Small. Keep pending merge gates visible. |
