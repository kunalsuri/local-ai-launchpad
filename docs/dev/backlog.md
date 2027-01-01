# Backlog

One row per thing found and not fixed, added in the pre-push ledger pass. Format and rules:
[README.md](README.md). Decisions: [decisions.md](decisions.md).

Next unused ID is B-13. Advance this counter when adding a row. Closed items stay in Git history, and their
IDs are not used again: a gap in the numbers is a closed row.

Status: `open`, `doing`, `done`, `wontfix`. Area: one word from the list in [README.md](README.md#formats). Where: a
path, plus a function or heading, never a line number.

| ID | Status | Area | What | Where | Found by | Ref |
| --- | --- | --- | --- | --- | --- | --- |
| B-01 | open | models | Decision models: the Guard does not scan a decision exchange's state or answer; text-to-speech-only models get a chat link; router mode does not read output_modalities; Hub discovery may miss decision models (pipeline_tag) | `launchpad/utils/guard.py`, `launchpad/utils/chat_server.py`, `launchpad/utils/hf_discover.py` | agent, code review |  |
| B-02 | open | tests | The setup page's Start the Model browser flow can fail on slow Windows CI runners and pass on re-run. No change aimed at it is known | `launchpad/tests/browser/browser_check.js` | agent, CI |  |
| B-03 | open | docs | The dictation guide's Windows statements rest on Microsoft's privacy page and are not re-checked; Voice access keeping audio local is unconfirmed | `docs/guides/dictation.md` | agent, code review |  |
| B-04 | open | speech | Not checked with the real models: whisper.cpp and transcribe.cpp transcription, speed and quality, and the Decisions page against a real decision model | `launchpad/utils/speech_lab.py`, `launchpad/engines/transcribe/`, `launchpad/ui/decisions/index.html` | agent, code review |  |
| B-05 | open | apps | The external apps' locks carry published advisories. A new lock helps in part: Open WebUI 0.14.3 has 22 unique ones, 0.14.0 had 54. The rest are in versions that the apps pin themselves; MLflow keeps cryptography below 49 for Intel Macs. CI's audit job reports advisories and newer app versions without failing. Choices for the rest: override the pins, wait for new releases, or drop an app | `launchpad/external-apps/open-webui/requirements.lock`, `launchpad/external-apps/mlflow/constraints.txt`, `.github/workflows/ci.yml` job audit | agent, pip-audit | D-09 |
| B-06 | open | ui | The cost of one nvidia-smi run is not measured (no NVIDIA card to test on). Each /api/now reading runs it; the server shares one reading for 2 s between Home and the Guard page, so two open pages run it once per poll | `launchpad/utils/live_stats.py` Sampler.read, `launchpad/utils/ui_server.py` NOW_SHARE_S | agent, code review |  |
| B-07 | open | chat | Verify Windows and macOS forced exits before and after readiness. Check child, key, port and GPU cleanup and leave unrelated listeners alone. Linux direct-child protection exists. | `launchpad/utils/chat_server.py` ChatServer.stop | agent, full-system check |  |
| B-08 | open | speech | Verify recovery from a stalled speech engine beyond the cleanup deadline with real engines. | `launchpad/utils/speech_lab.py` Lab | agent, Linux review |  |
| B-09 | open | models | Check on a real Mac: the speed estimates that use the chip's own memory bandwidth, and whether the speed test's note "computers like this one usually manage about" now appears too often on Max and Ultra chips. Discover keeps the old estimates until its next refresh | `launchpad/utils/bench.py` apple_gbs, diagnose_speed, `launchpad/utils/hf_discover.py` | agent, code review |  |
| B-10 | open | docs | The `setup` scene of the capture tool cannot finish with llama.cpp b13368: it waits for a `textarea` in llama.cpp's chat page and finds none, so the setup and chat pictures cannot be made | `launchpad/tools/docs-media/scenes.js` the setup scene | agent, capture run on Linux |  |
| B-11 | open | docs | The capture tool looks for models in `launchpad/models`, but the program uses `models/` in the repository root: without `MODELS_DIR` it finds no model to chat with and leaves the model out of the manifest | `launchpad/tools/docs-media/capture.py` pick_model, main | agent, capture run on Linux |  |
| B-12 | open | guard | The guarded address asks for no key, so every account on the computer can use a running model through it (the Guard checks and logs it). A key would break programs that are already set up; the owner keeps it open for now | `launchpad/utils/guard.py` _proxy_handler, `docs/guides/security.md` heading "The setup page's token" | owner, decision card | D-20 |
