# Linux work queue

## Closed · 20 December 2026

Full Linux suite passed at bcc8f1e. Review records only after that commit. No unresolved reproduced Linux code defect in this queue. See [final assessment](../FINAL-REPORT.md). Coordinator paused. No native Windows or Mac acceptance in this phase.

## Reviewed integration · 3965c6a

L00 integrated 49f04de through 105ab86, 9fe4688 through 3262664 and 27aec2f through 3965c6a. GPT-6.3 Astra handled L01 and independent L06 review in separate sessions. GPT-6.2 SOL handled L02 and L03 including L08. No outstanding review findings. See the [combined results](../TEST-RESULTS.md).

## Active cycle · 16b5c0d

The [dashboard](../STATUS.md) supersedes the opening queue below. L00 holds the integration lease. L01 reproduced an orphaned key after SIGKILL during a 503 response. The child released the port and the unrelated listener and decoy survived. L02 checked the main audit archive. L03 completed three concurrent rounds. L04 exercised the official server with real split weights. See [evidence](../TEST-RESULTS.md).

## Opening queue

L00 coordinates engineering/linux-stabilisation from 07ccb45. [Opening checks](../TEST-RESULTS.md) passed 24 cases. New fixes await reproduction, assignment, test evidence, review and commit.

| ID | Priority | State | Next action |
|---|---|---|---|
| L01 | P0 | Ready | Kill a bounded launcher before readiness in a private temporary directory. Verify owned key cleanup, port release and survival of an unrelated listener. |
| L02 | P0 | L00 tracking | Check [main CI](https://github.com/kunalsuri/local-ai-launchpad/actions/runs/50655300260). Audit job passed. Verify Linux jobs and review optional app advisories under existing policy. |
| L03 | P1 | Ready | Repeat Guard timing under load. Keep limits unchanged. Check speech interruption, resumed transfers and resource release. |
| L04 | P2 | Hardware dependent | Check real weights, memory estimates, GPU release and microphone input where available. Record missing hardware. |
| L05 | P3 | Pending | Run final Linux acceptance once on the reviewed tree with managed Python and Chromium. Separate skips and hardware gaps. |

Owner follow-up starts with Windows, then macOS. The [previous main run](https://github.com/kunalsuri/local-ai-launchpad/actions/runs/50612515570) failed in the Windows browser job. Check the newer run before diagnosing it.
