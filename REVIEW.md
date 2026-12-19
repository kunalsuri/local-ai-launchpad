# Local AI Launchpad engineering review

[Source snapshot](https://github.com/kunalsuri/local-ai-launchpad/tree/11243ad2600613fde7695343ef4fb19cd359b09fb4c3ac8443ccee690d6ede84) · main after [PR 35](https://github.com/kunalsuri/local-ai-launchpad/pull/35)

## Release recommendation

Continue single-user trials on trusted computers. Fix recording ownership and split-model checks before expanding those features. Demonstrate recovery after a forced exit before recommending unattended use. Shared computers need a separate decision on account isolation. The existing D-11 choice remains in effect.

## Engineering assessment

The [launcher](launchpad.sh) delegates environment setup to a [locked bootstrap](launchpad/scripts/lib/bootstrap.sh#L92). The lock protects installation. It ends before the application starts, which explains why B-27 can be fixed while B-36 remains open. The Python standard library keeps the core small. Catalog downloads support [revision and digest pins](launchpad/utils/downloads.py#L247) and [file replacement](launchpad/utils/downloads.py#L230). Keep those checks when adding new model sources.

The [setup application](launchpad/utils/ui_server.py#L318) coordinates downloads, engine processes, model selection and browser state. The [route table](launchpad/utils/ui_server.py#L1645) makes access requirements easy to review. The highest maintenance cost is enforcing the same rule across independent paths. For example, an import can reject a file group that routing accepts. Move that decision into one function before splitting larger modules. Keep process ownership separate from browser state. A page refresh should recover the same job status.

The [Guard](launchpad/utils/guard.py#L1757) records exchange metadata and makes content logging optional. Recording an operation name does not prove that the payload was inspected. A local parse_reply check with a typed answers object returned empty text and no calls. Explain that limit in the decision workflow. Treat the [single-user assumption](launchpad/docs/guides/security.md) as a deployment constraint. This review did not independently test account isolation or reassess individual dependency advisories.

### Scorecard

Scores are engineering judgments on a five-point scale. Three means the common path has evidence but material gaps remain. Four means strong controls with specific gaps. Five requires representative end-to-end evidence. The weighted result is **69/100**. A high-impact gap can still block a deployment.

| Area | Weight | Score | Basis |
|---|---:|---:|---|
| Architecture | 15% | 4 | Clear process and UI boundaries. App coordinates many lifecycles. |
| Code quality | 15% | 3 | Duplicate engine and model rules, B-16 and B-43. |
| Reliability | 15% | 3 | Concurrent recording and restart risks. |
| Security and privacy | 15% | 3 | Explicit route controls. Shared-account and dependency limits. |
| Tests | 10% | 4 | Cross-platform tests and fixtures. B-25 and B-39 limit confidence. |
| Performance | 10% | 3 | Shared samples help. Hardware estimates still need calibration. |
| CI and release | 10% | 4 | Pinned actions and 12 successful jobs. External audit is advisory. |
| Documentation | 5% | 4 | Runnable setup and explicit uncertainty in B-24. |
| Backlog | 5% | 4 | Traceable decisions. B-20 combines four acceptance checks. |

### Recommended order of work

1. **Next patch.** Give the recording and model checks one owner each. Add the two regression fixtures below. Fix B-39 before relying on page acceptance checks.
2. **Before wider trials.** Test B-36 and B-37 together. Do not reconnect to a listener solely by port number. Run B-25 with a fixed, consented audio sample and a known decision input. Record exact engine and model revisions. Keep B-28 as a gate for shared deployments.
3. **Next release.** Calibrate B-34 and B-35 before changing ranking thresholds in B-40. Measure cold and warm starts, memory and tokens per second on the same hardware. Review external package results weekly under B-30.
4. **Later.** Consolidate engine lifecycle code only after parity tests protect both hosts. Keep Voxtral deferred until there is an approved transport design.

### Verification record

On Linux, npm ci --ignore-scripts and npm run browsers installed the locked test tools. Running ./launchpad.sh --help prepared Python 3.14.10 and printed usage. The local experiments below used temporary data. All 12 jobs at the source revision succeeded, including coverage, four personas and browser jobs on Linux, macOS and Windows. These are baseline results. No PR was opened. Local coverage, personas, Windows, macOS, physical GPU and real-model checks were not run. The review covers the open ledger and selected implementation paths. It does not certify every model, platform or third-party package.

## Scope and evidence

GitHub search returned zero open issues. The [open items API](https://api.github.com/repos/kunalsuri/local-ai-launchpad/issues?state=open&per_page=100) returned an empty first page, including pull requests. There were no open GitHub discussions attached to issues to inspect. These are live queries and can change.

The [project backlog](launchpad/dev/backlog.md) has 44 entries. Of these, 30 are open, 13 are done and B-29 is marked wontfix. The assessment uses those local IDs. It leaves the ledger and [owner decisions](launchpad/dev/decisions.md) unchanged. The newest changes matter here. [PR 34](https://github.com/kunalsuri/local-ai-launchpad/pull/34) prompted the full-system checks. PR 35 changed catalog choices and refusal rules. Historical observations need fresh checks against this revision.

The [main workflow](https://github.com/kunalsuri/local-ai-launchpad/actions/runs/50553083151) succeeded at this SHA. [CI](.github/workflows/ci.yml#L3) runs the full matrix on main and pull requests. A report branch push does not start it. The external app audit can report problems without failing the workflow.

## Findings

**B-43 · A split model can pass an incomplete compatibility check.** I built two temporary GGUF files with the [existing fixture](launchpad/tests/test_router.py#L68). For types (F32, F32), router.entries returned one model. For (142, F32), it returned zero and named the unsupported type. For (F32, 142), it returned one again. This verifies the routing defect. It does not measure a real server launch. Use one group check across import, listing, draft selection, comparison, chat and routing. Cache by the identity of every part. Changing only part two must invalidate the result.

**Additional finding · P1 / M · A recording can lose its session.** The [threaded server](launchpad/utils/ui_server.py#L1943) can dispatch simultaneous starts. [Lab.start](launchpad/utils/speech_lab.py#L143) releases its lock between checking availability and publishing a session. I paused a fake Transcribe host at stream_start, started Whisper, then released Transcribe. Both calls returned 200. Only the Transcribe session remained current. Reserve the slot before opening a stream. Release the reservation on failure. Test for one success and one 409, then verify that a failed start allows immediate retry. Address B-15 in the same lifecycle tests.

**B-39 · The browser test counts hidden controls.** In headless Chromium 160 I put a button after the summary of a details element. The test predicate returned true when closed, open and closed again. The native visibility check returned false, true and false. This affects the reliability of the test results.

## Open ledger review

P1 means high impact under the stated conditions. P2 means a material improvement, P3 a localized change and P4 optional work. Estimates cover the next change or verification step. XS is under two hours, S up to a day, M one to three days and L three to five days. Estimates exclude hardware procurement and upstream waits. Confirmed means direct source evidence. Reproduced means a local experiment also demonstrated the behavior.

| ID | Assessment | Priority / effort | Evidence and impact | Next check or acceptance condition |
|---|---|---|---|---|
| B-05 | Deferred | P4 / L | [Lab](launchpad/utils/speech_lab.py#L42) accepts two engines. The [audit](launchpad/tests/test_source_audit.py#L151) restricts imports needed by the proposed client. | Keep the owner's deferral. Resolve B-06 before testing guarded Voxtral. |
| B-06 | Confirmed | P3 / L | [Guard](launchpad/utils/guard.py#L2148) strips Upgrade [when forwarding](launchpad/utils/guard.py#L2367). A WebSocket cannot open. | If B-05 resumes, test bidirectional traffic, audit events and disconnects together. |
| B-11 | Partial | P2 / M | [Installer](launchpad/utils/llama_install.py#L1011) requires manual setup on macOS. [Homebrew](https://github.com/Homebrew/homebrew-core/blob/main/Formula/w/whisper.cpp.rb) explicitly disables the server. No macOS server asset appeared in the [v1.9.6 release](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.9.6). | Check both distributions and run a short transcription on a Mac. |
| B-13 | Likely | P2 / M | [Page policy](launchpad/utils/ui_server.py#L275) permits scripts by nonce. [Capture](launchpad/ui/speech/index.html#L1090) loads a Blob and silently falls back on failure. | Check data-path in each browser. Prefer a scoped worklet resource and keep other pages restricted. |
| B-14 | Enhancement | P3 / M | [Result buttons](launchpad/ui/speech/index.html#L972) copy text. Users must paste it into chat. | Test an explicit transfer to an editable draft with no automatic send. |
| B-15 | Confirmed | P2 / M | [Engine shutdown](launchpad/utils/ui_server.py#L538) skips lab cleanup. An abandoned [session](launchpad/utils/speech_lab.py#L145) can block restart for 120 seconds. | Stop mid-recording, restart immediately and verify that late audio cannot reach a new session. |
| B-16 | Confirmed | P3 / L | [Transcribe](launchpad/utils/transcribe_engine.py#L12) duplicates OCR lifecycle code. The [audit](launchpad/tests/test_source_audit.py#L466) checks a specific file. | Obtain approval before sharing the host. Preserve per-engine launch and transport checks. |
| B-17 | Confirmed | P2 / S | Both [OCR](launchpad/utils/ocr_engine.py#L298) and [Transcribe](launchpad/utils/transcribe_engine.py#L276) wait up to ten seconds on output after exit. | Hold the pipe open in a fixture and check both report failure within [Whisper's two-second limit](launchpad/utils/whisper_server.py#L80). |
| B-18 | Confirmed | P3 / XS | The [fake](launchpad/tests/test_hf_radar.py#L306) rejects the real [download function's](launchpad/utils/downloads.py#L190) prefix keyword. | Pass a nonzero prefix and verify resumed progress. |
| B-19 | Likely | P2 / S | [Discovery](launchpad/utils/hardware.py#L126) trusts a file and X_OK. Windows can accept an unusable configured file. | On Windows, test invalid overrides and a valid fallback. Verify the selected binary can start. |
| B-20 | Partial | P2 / M | [Guard](launchpad/utils/guard.py#L1679) labels decisions but extracts no text from [answers](launchpad/ui/decisions/index.html#L862). It does not scan input state. [Chat gating](launchpad/utils/chat_server.py#L194) excludes decision-only models but misses audio-only output. Router entries lack modality data. [Hub](launchpad/utils/hf_discover.py#L396) filters to text generation. | Define which typed fields need review. Test text, audio, decision and mixed outputs through both launch modes. Check alternative Hub tags with a known model. |
| B-23 | Unverified | P2 / M | [Guard timing](launchpad/tests/test_guard.py#L249), [browser start](launchpad/tests/browser_check.js#L110) and [OCR restart](launchpad/tests/test_ocr_engine.py#L179) remain separate checks. Historical failures need runner evidence. | Compare failing and passing job logs. Repeat each case on its affected runner before changing thresholds. |
| B-24 | Unverified | P2 / S | [Dictation guide](launchpad/docs/guides/dictation.md#L19) discloses uncertainty about Windows Voice access. Privacy guidance still needs confirmation. | Check Microsoft documentation by Windows version and distinguish Voice access from Win+H. |
| B-25 | Verification gap | P1 / M | [Speech tests](launchpad/tests/test_speech_lab.py#L3) simulate engines. [Decision tests](launchpad/tests/decisions_check.js#L1) intercept requests. Neither measures real model behavior. | Before claiming support, record model revisions, hardware, first-word latency, transcript accuracy and a known decision result. |
| B-28 | Accepted risk | P1 / L | [Setup](launchpad/utils/ui_server.py#L1737) returns a [session token](launchpad/utils/ui_server.py#L815) to local clients. Loopback does not separate OS accounts. D-11 defers a change. | Limit deployment to trusted accounts. Before shared use, require independent session authorization and verify isolation across two OS accounts for setup, inference and log export. |
| B-30 | Confirmed policy | P2 / M | [CI](.github/workflows/ci.yml#L126) tolerates external app audit failures. [Open WebUI](launchpad/external-apps/open-webui/requirements.lock#L3112) and [MLflow](launchpad/external-apps/mlflow/requirements.lock#L1281) remain pinned. Current advisory impact needs a fresh review. | Review each weekly result against installed features. Test upstream updates on Intel Macs before changing constraints. |
| B-31 | Confirmed | P3 / S | [Proxy](launchpad/utils/guard.py#L2358) records POST exchanges. Ordinary GET polling leaves no equivalent request history. | Count by path and status in fixed time windows. Verify bounded log volume with two polling tabs. |
| B-32 | Confirmed | P3 / S | [macOS](launchpad/utils/live_stats.py#L213) reports load per core. [Home](launchpad/ui/setup/src/home.js#L192) drops it because it expects a percentage. | Test a load-only reading and show load with its own label. |
| B-33 | Unmeasured | P3 / S | [Two-second reuse](launchpad/utils/ui_server.py#L315) limits duplicate [GPU calls](launchpad/utils/live_stats.py#L241). Two five-second polls offset by 2.5 seconds can still miss the cache. | Measure call count and latency on NVIDIA with aligned and staggered tabs. |
| B-34 | Confirmed method | P2 / M | [Recommendations](launchpad/utils/model_setup.py#L225) estimate [cache size](launchpad/utils/hf_discover.py#L305) from parameters before checking local copies. The [catalog](launchpad/utils/models.catalog#L14) now includes 14B under D-13. Historical error rates remain unverified. | Compare all three pinned models with header estimates at 4K and 8K. Check for changes in fit. |
| B-35 | Confirmed default | P2 / M | [Apple GPU estimates](launchpad/utils/bench.py#L103) use one bandwidth. A 40 GiB dense file scores 2 tokens/s and falls below the [catalog cutoff](launchpad/utils/model_setup.py#L235) without calibration. | Check base and Max measurements before hiding borderline models. |
| B-36 | Confirmed behavior | P2 / M | [Setup](launchpad/utils/ui_server.py#L1965) creates a fresh App and tries 20 ports. [Tests](launchpad/tests/test_ui_server.py#L3520) require fallback on busy ports. Duplicate pages have separate process controls. | Reopen a verified same-user instance. Keep fallback for unrelated listeners and test concurrent starts. |
| B-37 | Confirmed ownership gap | P1 / M | [Cleanup](launchpad/utils/ui_server.py#L1999) cannot run on SIGKILL. [Stop](launchpad/utils/chat_server.py#L932) requires the original process handle. A surviving server can hold GPU memory and block restart. | Kill a disposable parent and check restart with a stand-in child. Recover only a verified child. Never stop by port alone. |
| B-38 | Confirmed writer | P3 / XS | [Setup](launchpad/utils/ui_server.py#L1586) writes and flushes stderr on every [callback](launchpad/utils/downloads.py#L307). [Hub](launchpad/utils/hub.py#L311) reads 1 MiB per chunk. Only its own bar checks for a terminal. About 2,200 writes at 90 bytes explain 200 KB. | Gate the setup bar on a terminal. Redirect stderr and verify bounded output, final status and live page updates. |
| B-39 | Reproduced | P2 / S | [Visibility](launchpad/tests/browser_check.js#L54) returned true for a button inside closed, open and reclosed details in a Chromium 156 fixture. Native checkVisibility() returned false, true, false. Hidden controls can fail tap-size checks. | Use checkVisibility() and test all three states. Count controls in the visible summary in all three states. |
| B-40 | Policy question | P2 / M | [Selection](launchpad/utils/hf_discover.py#L376) can choose IQ2 when higher precision fails. Nearly 100% of a [budget](launchpad/utils/hf_discover.py#L255) still leaves physical headroom. The cited files were not rechecked. | Test fit near each threshold and warn separately about quality. Retain D-15 and D-16. |
| B-41 | Partial | P3 / S | [Inventory](launchpad/utils/library.py#L408) labels partial files as missing components. The [UI badge](launchpad/ui/setup/src/library.js#L59) already says unfinished download. | Compare active and interrupted downloads in both views. Show active progress separately. |
| B-42 | Matches upstream | P3 / S | [Zero defaults](launchpad/utils/gguf.py#L289) fail interval validation when both metadata hints are absent. They do not prove zero cache use. | Both [Clover](https://github.com/ggml-org/llama.cpp/blob/b13368/src/models/clover-moe.cpp#L22-L30) and [Zonos3](https://github.com/ggml-org/llama.cpp/blob/b13368/src/models/zonos3.cpp#L15-L23) require a positive interval without layer flags. Add regression cases and consider closing this research item. |
| B-43 | Reproduced | P1 / M | [My models](launchpad/utils/ui_server.py#L1117) and [router](launchpad/utils/router.py#L58) check the first shard for unsupported types. [Import](launchpad/utils/library.py#L133) checks all. A later unsupported shard can defeat the early refusal required by D-17. | Put an unsupported type only in shard two. Require the same refusal before chat, comparison and routing. |
| B-44 | Confirmed | P3 / S | [Fallback](launchpad/utils/chat_server.py#L53) accepts “error count 0” when no explicit error level exists. It can obscure the cause of a failed start. | Test benign lines before a real failure and retain explicit error priority. |
