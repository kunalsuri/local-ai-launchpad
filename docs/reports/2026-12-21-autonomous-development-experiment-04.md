# Autonomous development experiment 04

## Result

The queue can resume a saved response without repeating a provider call.
It can send different failed checks back for correction and stop a repeat.
We verified this with local processes and fixtures. We did not prove that the
queue can deliver a real issue without a coordinator.

## Baseline and decisions

GitHub reported #43 and #44 merged. Main at 547bde5 contained the SQLite queue
and Settings export. All 31 baseline queue tests passed on Python 3.14.10.
[Experiment 03](2026-12-21-autonomous-development-experiment-03.md) reported a
stuck dispatch, generic CI feedback, repeated selectors and completed plans first.
We confirmed these in the worker, wiki tests and orientation output.

We kept the [queue](../guides/agent-queue.md), separate commands and three attempts.
A draft PR must exist before PR CI can run. Review follows CI on that head.
The worker saves an operation ID and a validated receipt in separate transactions.
A crash between external completion and receipt storage still requires reconciliation.
The provider controls publication. SQLite cannot guarantee uniqueness across hosts
with separate databases. Keep one state file and back it up before rollback.

## Capability matrix

| Capability | Before | After |
| --- | --- | --- |
| Assignment and exclusive claim | Verified through controlled simulation | Verified through controlled simulation |
| Recovery of saved response before transition | Not implemented | Verified through controlled simulation |
| Recovery without evidence | Not implemented | Not implemented. Unsafe to replay |
| CI job and step comparison | Not implemented | Verified through controlled simulation |
| Independent review | Partially verified | Partially verified. Session checks use trusted metadata |
| Codex command and event parsing | Not implemented | Verified through controlled simulation |
| Live issue to PR via queue | Blocked by an external dependency | Blocked by an external dependency |
| Complete usage accounting | Partially verified | Partially verified. Synthetic values only |
| Active plans first and selector reuse | Not implemented | Fully verified with real execution of the local tools and tests |
| Independent human merge gate | Partially verified | Partially verified. No merge attempted |

## Team, timing and intervention

One coordinator and eight subagent identities covered architecture and CI,
context and testing, fresh recovery and QA, providers, metrics, security and code
review. The coordinator wrote the spec, worker, integration fixes and documentation.
These were real assignments outside the queue. Separate model session counts,
tokens, costs and active time are unknown. No paid service was enabled.

The workspace clock showed 18:11 UTC at setup, 18:13 at plan commit 16d7791
and 18:45 on resumption. One owner decision approved scope and a trial without
extra costs. The gap includes waiting. Exact approval time is unknown. By 18:52
about 41 minutes had elapsed including the gap. This excludes final verification.
The PR is the record for final diff counts, full run, CI timing and owner ledger
decision. Updating this file after CI would change the tested revision.

## Controlled failures

These checks use temporary databases, scripted commands or mocked boundaries.
The three child-process trials each needed two code attempts and one PR number.
They check a small file index. They do not change the application.

| Cases | Evidence and result |
| --- | --- |
| 1–3, 20 | test_recovered_handoff caught a missing entry by assertion, a duplicate by review and unsorted output by simulated CI in separate runs. Each corrected result reached handoff. The review case required a second review. |
| 4–5, 19 | test_ci_signatures allowed different steps on different revisions, stopped a repeated step and stopped after the third attempt. Names identify checks, not root causes. |
| 6–9, 18 | test_dispatch_recovery restarted before the claim, after saving a response and during review. It reused PR 8. A lost response before storage is indistinguishable from an interrupted call and stays held. |
| 10–12 | test_assignment_safety interleaved two workers. Only one dispatched. Missing, revoked and edited approval prevented further work. test_recovered_revocation rejected a stale approval. |
| 13 | test_review and test_recheck_before_handoff rejected a mismatched review and a changed head. |
| 14–15, 17 | test_execution_modes rejected invalid output, a missing program and a timeout. No live network outage was induced. |
| 16 | test_measurements used fixture usage and a controlled clock. A missing cost report kept total cost unknown. CI wait included polling. |

## Independent review and recovery

Separate reviewers examined 7a7b644 and revisited 62368fc. Tests reproduced
mixed execution, missing identity, stale approval, draft checks, inherited
environment settings, stale spec writes and old uncertain rows. We fixed those
cases and added checks for missing failed-session IDs and legacy relabels at
66e37a3. A restricted environment cannot isolate the filesystem. Use a dedicated
host and trusted adapters. Session IDs alone cannot prove who operated a command.

A fresh reader used five read-only command batches at 16d7791. It found the
objective, pending approval, nine open criteria, baseline results, next test and
dispatch risk. It did not report the bootstrap failure. This was before approval,
so it could not recover a later decision. Keep the thin CLAUDE import, existing
rules and single active spec. No context token savings were measured.

A second fresh reader at 28c7e09 recovered the approval, all nine checks,
setup failure, delivery limits and next action in four command batches. It found
that the oldest progress line appeared last. We put the lines in time order.
The reviewers also identified an overlap between the reviewer home and coder
checkout. A failing regression test reproduced it. All seven provider tests
passed after checking the resolved paths.

## Testing and live limits

All 48 focused queue tests and nine specification selectors passed. The wiki
checks now run an identical selector once within one invocation. They preserve
edits made during verification. The full harness and platform matrix are unchanged.
Separate browser scenario selection remains future work.

The Linux full run at 28c7e09 had one failure in 2,435 test runs. The Guard
scan took 0.505 seconds against 0.500. The same test passed alone on both
main and this branch. We left the timing limit and Guard code unchanged.

The proposed trial was a test-path lookup in the wiki tool. The application backlog
had no equally small matching task. No approved GitHub issue was available.
The installed CLI reported a signed-in account but no verified zero-charge limit.
We did not invoke the live CLI, apply a label or publish a trial change.
The index fixture exercised the remaining loop. The built-in coding sandbox does
not supply a publisher or prepare a review checkout.

Next, provision an isolated no-extra-cost runner, a trusted publisher that checks
existing PRs and an owner-labelled issue. Test provider history lookup by operation
ID before permitting automatic recovery of missing receipts. Keep merge manual.
