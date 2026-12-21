# System JSON export

## Objective
Help users check compatibility without sharing private setup data.

## User experience
In Settings under This computer, select Export system JSON. The browser downloads launchpad-system.json.
If the page cannot start the download, show a short error in a live status region.

## Scope
Owner approval pending. Use the latest loaded snapshot. No upload, telemetry, new probes or server changes.
Exclude free text including device names, paths, identifiers, commands, credentials and environment data.

## Technical approach
Use a fixed schema in setup/src/tools.js. Export OS and mode enums, RAM and VRAM in GB, CPU threads,
and detection flags for the primary and other GPU slots. No claim of a complete inventory.
Use a JSON Blob, a temporary link and delayed URL cleanup. Revert the UI change to roll back.

## Acceptance criteria
- [ ] Windows, macOS and Linux fixtures yield parseable JSON with only allowed values, including missing readings, CPU-only and both GPU slots. No request or private text escapes (test: test_ui_server.TestPageScript.test_scenarios)
- [ ] A labelled keyboard button downloads the fixed file, reflects sync, handles creation errors and allows retry (test: test_ui_server.TestPageScript.test_scenarios)

## Progress
- [2026-12-21] Verified main eff87c3 and setup state. Next obtain approval then demonstrate a failing scenario.

## Tried and failed
None.
