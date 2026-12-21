# System JSON export

## Objective
Help users check compatibility without sharing private setup data.

## User experience
In Settings under This computer, select Export system JSON. The browser downloads launchpad-system.json.
If the page cannot start the download, show a short error in a live status region.

## Scope
Owner approved scope and checks on 2026-12-21. Use the latest loaded snapshot. No upload, telemetry, new probes or server changes.
Exclude free text including device names, paths, identifiers, commands, credentials and environment data.

## Technical approach
Use a fixed schema in setup/src/tools.js. Export OS and mode enums, RAM and VRAM in GB, CPU threads,
and detection flags for the primary and other GPU slots. No claim of a complete inventory.
Use a JSON Blob, a temporary link and delayed URL cleanup. Revert the UI change to roll back.

## Acceptance criteria
- [x] Windows, macOS and Linux fixtures yield parseable JSON with only allowed values, including missing readings, CPU-only and both GPU slots. No request or private text escapes (test: test_ui_server.TestPageScript.test_scenarios)
- [x] Export reflects sync, handles creation errors and allows retry (test: test_ui_server.TestPageScript.test_scenarios)
- [x] A labelled keyboard button downloads the fixed file in Chromium (test: test_browser.TestBrowser.test_layout_rendering_and_flows_in_a_real_browser)

## Progress
- [2026-12-21] Verified main eff87c3 and setup state. Next obtain approval then demonstrate a failing scenario.
- [2026-12-21] Owner approved. Test browser and page scenarios before implementation.
- [2026-12-21] All checks passed with wiki.py spec --write after c7dd6bb. Next run the pre-push checks.

## Tried and failed
The first version reused the sync status. Review and a regression test showed it lost sync feedback.
