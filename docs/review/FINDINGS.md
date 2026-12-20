# Findings and residual risk

## Linux cycle · 20 December 2026

- A launcher killed before readiness left a private password on disk. Existing direct-child death protection returned the port. No unrelated resource was lost. See [process evidence](sessions/S01.md).
- [Dependency assessment](sessions/S07.md) confirms the optional app alerts. A report-only pass does not clear them. The setup page receives a recipe version even when the only installed check is executable presence.
- Existing fixes cover recording teardown, shared setup challenge, redirected progress, partial labels, later shard validation, hidden controls, cache dimensions for three catalog hashes and startup diagnostics. Guard timing did not reproduce under concurrent checks. No threshold change.
- Official b13368 Clover and Zonos3 both require a positive interval without explicit recurrent flags. The zero sentinel in gguf.shape correctly rejects missing data. Retain the approved ranking, estimate and model policies. GPU polling and large-model memory and speed remain unmeasured here.
- Existing scope leaves Voxtral transport, speech-to-chat, engine consolidation, decision scanning changes, GET history and model ranking policy outside this stabilisation queue. Preserve the accepted setup-page account access and uv configuration risks. Use a trusted single-user machine.

## Historical findings

[Dashboard](STATUS.md) · [Original 30 assessments](../../REVIEW.md)

| Area | Finding | Remaining risk |
|---|---|---|
| Processes | Duplicate setup launches share one verified page on Linux. The direct stand-in now exits with the launcher. | A forced exit can leave the temporary key file. Windows and macOS still need forced-exit protection. Verify actual GPU release. |
| Speech | Startup now reserves one slot. Stop and shutdown release affected recordings. | A stalled engine may stay busy past the two-second wait. Chromium uses AudioWorklet. Check real engines. |
| Models | A later part could contain unsupported tensors or mark a draft. The setup page now checks the group before launch. | Repeat the synthetic replacement test on other filesystems and verify with real weights. |
| Performance | Three pinned models use verified cache dimensions. | Check total memory on hardware. Other models still use estimates. |
| Downloads | A simulated 2.30 GB transfer logged 186,570 bytes. | Logs now omit progress bars when redirected. Reopen My models to refresh download status. |
| Browser | Closed controls triggered false accessibility warnings. | Keep visible summaries under test. Guard scan timing also failed intermittently on Linux. |
| Dependencies | A combined audit stopped on duplicate alembic requirements. The report-only step can hide this behind a green job. | Separate audits produced findings. Check applicability before upgrading packages. |

The full assessment includes deferred and optional items. They are outside the current fix queue unless the owner changes scope.

## Final phase
- F01 reduces exposure after readiness. Startup termination, filesystem errors and legacy command-line keys remain risks. A surviving server can retain GPU memory.
- F04 Open WebUI includes document handling. The pypdf findings matter even with online search off. Review authentication dependencies before shared use. MLflow pins cryptography below 49 for Intel Mac wheels. Both locks need compatible upstream updates.
- F05 Windows and macOS bypass the Linux parent helper. No native forced-exit evidence here. Test with a separate control listener, kill the launcher during startup and after readiness, verify port and GPU release and inspect the private directory.
- F03 recognises common diagnostics and gives level E priority. Unrecognised formats can still require the full log.
