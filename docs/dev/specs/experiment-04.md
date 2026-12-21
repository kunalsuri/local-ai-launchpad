# Experiment 04

## Objective
Let a trusted worker take approved work to a reviewed PR without repeating uncertain actions.

## User experience
Run one poll or a bounded trial. Inspect progress locally after restart. If the provider is
missing or a result is uncertain, show the reason and the evidence needed to continue.
The owner controls assignment, scope, ledger decisions and merge.

## Scope
Owner approved scope and checks including the trial. No extra costs or merge.
Keep the draft PR before GitHub CI and final independent review. Review this branch
independently before push too. No service, new dependency, paid activation or merge.
Trial candidate outside the application backlog is a small separate fix for wiki.py about
on test paths. It misses test_orient.py today. Require a real owner label after the last
issue edit and authorized provider access for live dispatch. Otherwise use isolated fixtures.

## Technical approach
1. First address duplicate work and review integrity (higher effort and risk).
   Keep SQLite claims. Persist operation identity, phase, PR and validated receipts.
   Recheck approval and remote state. Stop on ambiguity. Document provider history and
   PR checks before owner intervention. Stop workers and back up state before rollback.
   Keep command adapters. Add an opt-in Codex path with isolated sessions, restricted
   access and read-only review. Do not send coder history or secrets to reviewers.
2. Then improve corrections and local metrics (medium effort and risk). Use failed jobs
   and steps from the linked run. Separate failure identity from commit evidence.
   Keep generic fallback and retry limits. Store counts and times without logs or prompts.
3. Finally improve discovery and focused checks (lower risk). Share results only within
   one unchanged spec check. Keep full suite and platform gates intact.

## Acceptance criteria
- [x] Two workers make one claim. Missing, revoked or edited approval stops work (test: test_agent_worker.TestWorker.test_assignment_safety)
- [x] Interruptions before, during and after dispatch survive restart. Recover proven results once. Never replay unknown work or duplicate a PR (test: test_agent_worker.TestWorker.test_dispatch_recovery)
- [x] Missing commands, timeout and invalid responses give safe diagnostics. Live and simulated modes are distinct (test: test_agent_provider.TestAgentProvider.test_execution_modes)
- [x] Fresh review excludes coder context and rejects self-review and stale heads. Corrections need fresh approval of the new head (test: test_agent_worker.TestWorker.test_review_isolation)
- [x] Different failed steps across commits allow correction. A repeat or third unsuccessful attempt stops with feedback (test: test_agent_worker.TestWorker.test_ci_signatures)
- [x] A failing test, review defect and CI fault each route to correction in isolated trials. Verified recovery reaches handoff (test: test_agent_queue.TestAgentQueue.test_recovered_handoff)
- [x] Local status separates waits, execution, events and provider usage. Missing or partial totals remain unknown (test: test_agent_worker.TestWorker.test_measurements)
- [x] Unfinished specs appear first and completed owner gates remain visible (test: test_orient.TestOrient.test_active_first)
- [x] Identical selectors run once per check. Distinct checks remain independent (test: test_wiki.TestSpec.test_unique_selectors)

## Progress
- [2026-12-21] Rechecked all nine after review fixes at 66e37a3. All passed. Next run the full suite on a clean commit. Live publication remains unverified.
- [2026-12-21] All nine checks passed at 62368fc. No verified zero-charge provider. Keep the live trial gated.
- [2026-12-21] Owner approved both. Start with interruption and assignment checks.
- [2026-12-21] Main 547bde5 includes #43 and #44. All 31 focused queue tests passed on Python 3.14.10. Await owner agreement before the first failing test.

## Tried and failed
- The sandbox blocked bootstrap downloads. The approved network retry succeeded.
- Generic CI feedback cannot identify different failures. A dispatch claim alone cannot prove completion.
