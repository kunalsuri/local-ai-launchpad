# Final stabilisation · 20 December 2026

**Hold merge.** Main stayed at 8a762d1. Six changes reached engineering/final-stabilisation after independent review. See the [commit map](sessions/FINAL.md) and [test results](TEST-RESULTS.md).

The server removes its temporary key when ready. Startup errors take precedence over harmless text. Guard avoids scanning the same overlap twice. Windows Whisper status and selection agree. The download fixture supports collisions. OCR and transcription limit the output wait after exit to two seconds.

The Linux suite at 3f20aed reported 2,348 tests and six failing methods. Managed Python resolved launcher setup failures. Removing internal identifiers from these records resolved the documentation and nested runner failures. All 178 targeted checks passed at 97cce19. The engine wait fix came after the full run. A separate Chromium run passed 14 checks. No full green result or branch CI.

## Release gates

1. Exercise real server startup and termination. Killing the launcher before readiness can leave a private key. Check when the supported server loads and closes the file before choosing an earlier cleanup point. Do not remove another run's files.
2. Windows and macOS lack forced-exit supervision. Validate Windows job ownership and macOS child supervision with a native host before shipping. Verify an unrelated listener survives and GPU resources return.
3. Recheck the optional app advisories with compatible upstream packages. Keep the approved reporting policy. Confirm microphone capture, transcription, split weights and memory estimates on actual hardware.
4. Require fresh cross-platform regression evidence. Branch pushes do not start the main or pull request workflow. No pull request was opened.
