# Linux stabilisation

## Current Linux dashboard · 20 December 2026

All L00 records use engineering/linux-stabilisation. See [verification](TEST-RESULTS.md), [handover](HANDOVER.md) and [lease](RECOVERY.md). Rows without code changes do not need a merge.

| ID | Priority | Problem | Status | Owner | Branch | Commit | Tests | Review | Integration | Blocker | Next action |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L01 | P0 | Kill before readiness strands a key | Integrated | Astra | linux/lifecycle | 49f04de | 321 combined, real SIGKILL | L06 approved | 105ab86 | None | Check close failure follow-up |
| L02 | P0 | Optional lock advisories and CI | Complete | SOL | linux/audit | 07ccb45 | [Trial lock](sessions/S07.md) | L00 checked logs | — | Compatibility pins | Recheck after upstream fixes |
| L03 | P1 | Timing, recording and transfer recovery | Verified | SOL | linux/resilience | 16b5c0d | 222 passed | L00 evidence | — | None | Monitor final suite |
| L04 | P2 | Model support and resource estimates | Testing | L00 | engineering/linux-stabilisation | 16b5c0d | 119 checks, CPU split generation | L00 evidence | — | No GPU or microphone | Check final build |
| L05 | P3 | Linux acceptance | Pending | L00 | engineering/linux-stabilisation | 16b5c0d | 134 bootstrap and 43 security selections passed | Pending | — | Await L01 | Run Chromium and one complete suite |

Main advanced to 07ccb45 with owner approval. All six topics are included. Production acceptance remains open. See the [Linux queue](sessions/LINUX.md). Windows and macOS are deferred to the owner.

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
