# Findings and residual risk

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
