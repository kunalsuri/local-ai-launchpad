# Backlog

One row per thing found and not fixed, added in the pre-push ledger pass. This is v0.1: the ledger starts empty. Format and rules:
[README.md](README.md). Decisions: [decisions.md](decisions.md).

Status: `open`, `doing`, `done`, `wontfix`. Where: a path, plus a function or heading, never a line number.

| ID | Status | What | Where | Found by | Ref |
| --- | --- | --- | --- | --- | --- |
| B-01 | open | Guide "Local dictation on your computer": the dictation built into Windows, Linux and VS Code, which keep the voice on the device, and the settings that make sure of it (decision D-01) | `launchpad/docs/README.md` | owner, 2026-12-15 | D-01 |
| B-02 | open | whisper.cpp as an optional component: find `whisper-server` (setting, PATH, `bin/`), Install button for the official release with SHA-256 checks, Whisper `.bin` files in the Model Radar, Guard network watch (D-02, D-04) | `launchpad/utils/llama_install.py` (installer to share), `launchpad/utils/hardware.py` find_llama_server | owner, 2026-12-15 | D-02 |
| B-03 | open | transcribe.cpp engine with Nvidia Nemotron 3.5 ASR Streaming 0.6B (GGUF), streaming audio in, text out; licence shown before download (D-03) | `launchpad/engines/_template/README.md`, `launchpad/utils/ocr_engine.py` (the engine host to copy or share) | owner, 2026-12-15 | D-03 |
| B-04 | open | Speech lab page: microphone audio in 0.5 s parts to every installed engine; text, time to first word and speed side by side; copy or send to chat (D-01) | `launchpad/ui/_shared/` (rule 15), `launchpad/utils/ui_server.py` ROUTES | owner, 2026-12-15 | D-01 |
| B-05 | open | Voxtral Realtime through llama-server's `/v1/realtime` WebSocket as a third lab engine; needs a standard-library WebSocket client | `launchpad/utils/ui_server.py` | owner, 2026-12-15 | D-01 |
| B-06 | open | The Guard's audit proxy drops the `Upgrade` header, so no WebSocket (such as `/v1/realtime`) passes the guarded address | `launchpad/utils/guard.py` HOP_BY_HOP | Claude session, read of guard.py, 2026-12-15 | |
| B-07 | open | Native decision models: detect `decisions` in `/v1/models`, no chat offered for decision-only models, a Decisions page for `/v1/systemone` (D-05) | `launchpad/utils/serve.py`, `launchpad/utils/model_setup.py` | owner, 2026-12-15 | D-05 |
| B-08 | open | `guard.operation_of` does not know `/v1/systemone`, so a decision exchange is reviewed as if it were chat | `launchpad/utils/guard.py` operation_of | Claude session, read of guard.py, 2026-12-15 | D-05 |
| B-09 | open | `KNOWN_ARCHS` lacks `qwen35` and `lfm3`, so the Radar calls most decision and speech GGUFs "unverified" | `launchpad/utils/hf_discover.py` KNOWN_ARCHS | Claude session, read of hf_discover.py, 2026-12-15 | |
| B-10 | open | MLflow trace sink (OTLP JSON over urllib, metadata only by default) and an MLflow external-app recipe (D-06) | `launchpad/utils/guard.py` Guard.record, `launchpad/external-apps/README.md` | owner, 2026-12-15 | D-06 |
| B-11 | open | macOS for the speech work: whisper.cpp publishes no macOS server binary (only an xcframework) and Homebrew builds it without `whisper-server` | `launchpad/docs/setup-page.md` heading "Get llama.cpp" | owner, 2026-12-15 | D-01 |
