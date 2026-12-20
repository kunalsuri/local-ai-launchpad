# Linux handover

**Linux CPU acceptance passed at bcc8f1e.** No active writer. No further full run for these records. Check PR 36 for native CI after the sparse fixture correction. Merge needs owner approval. The recovery task is paused. See the [final assessment](FINAL-REPORT.md).

Use the [current dashboard](STATUS.md) and [Linux results](TEST-RESULTS.md). The startup key, close-error handling and install version label reached 3965c6a. Verify the tip and lease before work. Never start a second acceptance suite. Native follow-up should check forced exit, unrelated listeners and password cleanup. Windows also needs the browser navigation timeouts and 30-minute test cancellation investigated. Keep optional packages isolated and review [upstream compatibility](sessions/S07.md) before changing any pins.

Start with [Recovery](RECOVERY.md) and [Linux tasks](sessions/LINUX.md). Use project-managed Python under .python and .venv to avoid first-run downloads during launcher tests. No further main push is authorised.

## Archived final handover

Start at [Recovery](RECOVERY.md). Use engineering/final-stabilisation. Runtime changes end at 6215027. Focused acceptance passed at 97cce19. See the [final report](FINAL-REPORT.md). The previous instructions below apply only to the archived phase.

# Archived merge handover

[Dashboard](STATUS.md) · [Test record](TEST-RESULTS.md) · [Review](../../REVIEW.md)

Next, check temporary key cleanup after forced exits and whether harmless messages hide the real startup error. Keep external checks separate from local results.

All completed work is on `main`. The hourly coordinator is paused. For new work, start from current `main` and use the dashboard to identify remaining risks.

## Previous workflow (archived)

1. Fetch the integration and topic heads. Check the current branch and uncommitted changes. Skip an active session. Use a separate worktree for each session. If a cloud checkout is missing, restore the remote branch. Read AGENTS.md, owner decisions and applicable area rules.
2. Select the highest-priority ready row in STATUS. S00 alone edits this folder. Record the base commit and assign a worker. Start the next change from the latest reviewed integration head. Fast-forward a clean topic where possible. If histories diverge, review both sides before merging. Never reset or force push. Serialize overlapping edits.
3. Reproduce the reported behavior with a regression test. Record the expected failure. Implement the smallest correction. Run the focused checks through the repository runner. If the behavior already passes, record the evidence and avoid a speculative fix.
4. Commit on the topic branch. A different reviewer reads the exact diff, tests and acceptance criteria. For any objection or failure, return to the worker, add a reproducer if needed, fix and recheck the new commit. After two cycles without progress, record the cause and move to another ready task. Reopen when new evidence arrives.
5. S00 merges only accepted commits into engineering/stabilisation. Repeat affected tests on the combined tree. Record commands, platform, failed and skipped cases, owner of review, commit, result and next step in the session and test record. Push the topic and integration branches. Confirm remote heads. Do not mix unresolved changes into integration.
6. S08 runs one full suite on the final assembled revision. Distinguish a local pass from CI. No pull requests, issue changes, changes to main, releases or ledger updates. Keep deferred policy choices intact. Never count an unavailable check as passing.
7. Update STATUS after each cycle. Report a blocker once. Pause the hourly coordinator when only owner decisions or unavailable environments remain, or when acceptance is complete. Do not modify the independent review timer.

A session is a workstream with a branch and a saved handover. Agents can be replaced. The session files carry the history between runs.
