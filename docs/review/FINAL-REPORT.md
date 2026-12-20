# Linux engineering report

## Linux acceptance · 20 December 2026

**[PR 36](https://github.com/kunalsuri/local-ai-launchpad/pull/36) is open. Check CI before merging.** The tested Linux CPU configuration is suitable for trusted single-user use. This evidence does not establish general production readiness on shared hosts, GPUs or all optional apps.

- From main 07ccb45, engineering/linux-stabilisation integrated independently reviewed 49f04de, 27aec2f and 9fe4688. See the [dashboard](STATUS.md) for merge commits. No main, ledger or policy changes. See TEST-RESULTS.md for the subsequent test fixture change.
- Linux uses an anonymous key file through procfs. A forced launcher exit drops the handle before readiness. File close errors no longer interrupt state transitions. The setup page labels optional app versions as install targets.
- [Linux evidence](TEST-RESULTS.md) includes one passing 2,354-run suite at bcc8f1e, 22 required browser and page checks, managed bootstrap, concurrent Guard checks and real split CPU generation. The [process probe](sessions/S01.md) verified forced termination on both sides of readiness. No threshold change. PR 36 later changed the sparse test fixture.
- [Main CI](https://github.com/kunalsuri/local-ai-launchpad/actions/runs/50655300260) passed Linux. Windows browser waits failed and Windows Python exceeded 30 minutes. The owner will address Windows and Mac supervision and native testing separately.
- [Optional app findings](sessions/S07.md) remain report-only. Avoid untrusted documents. Keep the approved versions until compatibility and migration checks pass. Use a current official server with key-file support and accessible procfs. Keep the setup page on a trusted account and machine.
- GPU memory release, representative large weights, real microphone input, OCR and speech engines on native workloads remain unverified. Simulated input and a small CPU model cannot establish those results. No equipment was attached for GPU or audio checks.
- [Recovery](RECOVERY.md) is paused. The automation exposes inherited environment selection without execution evidence. Verify access before relying on scheduled continuation.

## Archived previous recommendation

**Hold merge.** Main stayed at 8a762d1. Six changes reached engineering/final-stabilisation after independent review. See the [commit map](sessions/FINAL.md) and [test results](TEST-RESULTS.md).

The server removes its temporary key when ready. Startup errors take precedence over harmless text. Guard avoids scanning the same overlap twice. Windows Whisper status and selection agree. The download fixture supports collisions. OCR and transcription limit the output wait after exit to two seconds.

The Linux suite at 3f20aed reported 2,348 tests and six failing methods. Managed Python resolved launcher setup failures. Removing internal identifiers from these records resolved the documentation and nested runner failures. All 178 targeted checks passed at 97cce19. The engine wait fix came after the full run. A separate Chromium run passed 14 checks. No full green result or branch CI.

## Release gates

1. Exercise real server startup and termination. Killing the launcher before readiness can leave a private key. Check when the supported server loads and closes the file before choosing an earlier cleanup point. Do not remove another run's files.
2. Windows and macOS lack forced-exit supervision. Validate Windows job ownership and macOS child supervision with a native host before shipping. Verify an unrelated listener survives and GPU resources return.
3. Recheck the optional app advisories with compatible upstream packages. Keep the approved reporting policy. Confirm microphone capture, transcription, split weights and memory estimates on actual hardware.
4. Require fresh cross-platform regression evidence. Branch pushes do not start the main or pull request workflow. No pull request was opened.
