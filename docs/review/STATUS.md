# Linux stabilisation

## Current Linux dashboard · 20 December 2026

All L00 records use engineering/linux-stabilisation. See [verification](TEST-RESULTS.md), [handover](HANDOVER.md) and [lease](RECOVERY.md). Rows without code changes do not need a merge.

| ID | Priority | Problem | Status | Owner | Branch | Commit | Tests | Review | Integration | Blocker | Next action |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L01 | P0 | Kill before readiness strands a key | Integrated | Astra | linux/lifecycle | 49f04de | 321 combined, real SIGKILL | L06 approved | 105ab86 | None | See L07 |
| L02 | P0 | Optional lock advisories and CI | Complete | SOL | linux/audit | 07ccb45 | [Trial lock](sessions/S07.md) | L00 checked logs | — | Compatibility pins | Recheck after upstream fixes |
| L03 | P1 | Timing, recording and transfer recovery | Verified | SOL | linux/resilience | 16b5c0d | 222 passed | L00 evidence | — | None | Full suite passed |
| L04 | P2 | Model support and resource estimates | Verified | L00 | engineering/linux-stabilisation | 3965c6a | 119 checks, CPU split generation | L00 evidence | — | No GPU or microphone | Measure on equipped host |
| L05 | P3 | Linux acceptance | Complete | L00 | engineering/linux-stabilisation | bcc8f1e | Full suite passed, 22 browser and page checks | L06 approved code | 3965c6a | PR 36 open | Check candidate CI |
| L07 | P1 | Close error interrupts startup or Stop | Integrated | L01 | linux/lifecycle | 27aec2f | 88 combined | L06 approved | 3965c6a | None | Acceptance passed |
| L08 | P2 | Unverified app version in heading | Integrated | L03 | linux/resilience | 9fe4688 | Page and API tests | L06 approved | 3262664 | None | Chromium passed |
| L09 | P1 | Windows sparse download stall | Integrated | L00 | linux/ci-fixtures | 26fd9ed | 175 combined, 18 browser and page | Astra approved revised diff | f66084c | Native checks on PR 36 | Verify latest Actions run |

Main advanced to 07ccb45 with owner approval. All six topics are included. Linux CPU acceptance passed. Hold merge pending candidate CI. See the [Linux queue](sessions/LINUX.md). Windows and macOS are deferred to the owner.

## Archived final stabilisation

**Hold merge.** Six reviewed changes integrated. The full Linux run failed. All six affected methods passed focused rechecks. See the [final report](FINAL-REPORT.md) for native platform and hardware gates.

[Live tasks and evidence](sessions/FINAL.md) · [Recovery](RECOVERY.md) · Integration branch `engineering/final-stabilisation`. The previous phase below is archived.

# Launchpad stabilisation

20 December 2026 UTC · **Twelve changes merged into `main` · 17 Linux rechecks passed · Final acceptance pending**

[Test evidence](TEST-RESULTS.md) · [Remaining risks](FINDINGS.md) · [Decisions](DECISIONS.md) · [Handover](HANDOVER.md) · [Engineering review](../../REVIEW.md)

The [stabilisation merge](https://github.com/kunalsuri/local-ai-launchpad/commit/d58adaa) and [review merge](https://github.com/kunalsuri/local-ai-launchpad/commit/c09adf0) include all ten work branches. The coordinator is paused. The table lists follow-up work.

| Session | State | Next check |
|---|---|---|
| [S00 · Coordination](sessions/S00.md) | Merged into `main` | Start future work from current `main` |
| [S01 · Processes](sessions/S01.md) | Linux forced-exit cleanup integrated | Address remaining key files and non-Linux supervision |
| [S02 · Speech](sessions/S02.md) | Chromium uses AudioWorklet | Verify real microphones and engines |
| [S03 · Models](sessions/S03.md) | Split-model validation integrated | Check replacement on other platforms and real weights |
| [S04 · Performance](sessions/S04.md) | Cache estimates corrected for three verified models | Measure memory on hardware |
| [S05 · Experience](sessions/S05.md) | Logs and download labels corrected | Check whether harmless messages hide startup errors |
| [S06 · Browser checks](sessions/S06.md) | Browser checks corrected | Investigate variable Guard scan times without raising limits |
| [S07 · Dependencies](sessions/S07.md) | Separate audits integrated | Review advisory applicability and live CI |
| [S08 · Acceptance](sessions/S08.md) | All four failures passed on focused rerun | Track Guard timing and external checks |

Real models, GPU recovery, Windows, macOS and candidate CI still need evidence.
