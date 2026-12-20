# Final work queue
Base 8a762d1. F00 coordinates and reviews F01–03. Until recorded below, commits, verification and reviews are pending.
| ID | Priority | Session and branch | State and next action |
|---|---|---|---|
| F01 | P0 | keys final/keys | Reproduce retained file after readiness |
| F02 | P1 | guard final/guard | Profile large lines without changing limits |
| F03 | P1 | startup final/startup | Reproduce masked errors |
| F04 | P0 | F00 integration | Run three independent lock audits and inspect exposure |
| F05 | P0 | F00 integration | Assess Windows and macOS supervision |
| F06 | P1–2 | F00 integration | Reconcile speech, interrupted transfers, compatibility and estimates |
| F07 | P3 | F00 integration | Verify combined revision and document platform gaps |

## F00 acceptance checkpoint
The following results supersede the assignments above. See [test evidence](../TEST-RESULTS.md).
- F01 2a0a147 reviewed by startup and integrated at 5fb0bfa. Check early termination on native hosts.
- F02 a7c26f0 reviewed by F00 and integrated at 6319a9b. Check timing under parallel load.
- F03 2e241c1 reviewed by F00 and integrated at ad267af. Retain full logs for novel diagnostics.
- F04 reviewed audit results. Await compatible upstream locks under the accepted audit policy.
- F05 final/windows b648d9d reviewed by startup and integrated at 1bd3e36. Native lifecycle checks remain open.
- F06 final/radar 6e2561d reviewed by startup and integrated at 24360c5. Recheck speech, memory and transfers in acceptance. Real microphone, GPU, weights and other filesystems remain external.
- F07 F00 owns the single Linux acceptance run on the assembled tree. Check evidence before retrying anything.

## Acceptance result
F08 P1 startup final/pipes 6215027. F00 reviewed both diffs and integrated by fast-forward. Check output held by real descendants on native hosts.
F07 P3 F00 integration 97cce19. Full Linux run failed on 3f20aed. All affected selections passed after setup and documentation fixes. See [evidence](../TEST-RESULTS.md). Next gate is fresh CI with managed Python and native hosts. No merge recommendation.
