# Decisions

What the owner decided and why, so nobody reopens it by accident. A decision here is binding: do not undo one because it
looks wrong; propose a superseding entry to the owner instead. Format:
[README.md](README.md).

The first entry is `## D-01: title`, followed by `Status:` (`accepted` or `superseded`), `Decided:` (a date, YYYY-MM-DD)
and `Why:` lines.

Read this index first, then open only the entry you need. A test keeps it equal to the entries.

| ID | Status | Decision |
| --- | --- | --- |
| D-01 | accepted | Speech-to-text is a learning lab, not a daily dictation tool |
| D-02 | superseded | whisper.cpp is an optional component, installed into bin/ only on the user's click |
| D-03 | accepted | transcribe.cpp runs as an engine, with Nvidia's Nemotron streaming model |
| D-04 | accepted | The Guard watches speech programs' network only, not their audio or text |
| D-05 | accepted | Decision (Jev, System-1) models: only the ones llama-server runs natively |
| D-06 | superseded | MLflow is an optional trace sink, standard library only |
| D-07 | accepted | The llama.cpp installer into bin/ stays as it is, for now |
| D-08 | accepted | whisper.cpp is installed into bin/whisper/, its own folder, never flat into bin/ |
| D-09 | accepted | Traces to the local MLflow are on by default, with an On/Off switch on the Guard page |
| D-10 | accepted | llama.cpp is the latest stable release, never a daily build |
| D-11 | accepted | What the 2026-12-16 security audit fixed, and what it left |
| D-12 | accepted | The official llama.cpp only: no PrismML fork for PQ2_0 files |
| D-13 | accepted | The catalog has one larger model for computers with a lot of memory |
| D-14 | accepted | Discover applies EXCLUDE_RE to its lists and sources |
| D-15 | accepted | A smaller memory overhead for models under 1 GB of weights |
| D-16 | accepted | A lowered CPU speed estimate for tensor types without a fast CPU kernel |
| D-17 | accepted | The server refuses to start a file with a tensor type llama.cpp does not know |
| D-18 | accepted | A symbolic link in the models folder stays unstartable, and says it is a shortcut |
| D-19 | accepted | docs/dev is also a wiki that agents keep, read through two tools |

## D-01: Speech-to-text is a learning lab, not a daily dictation tool
Status: accepted
Decided: 2026-12-15
Why: The project exists to learn new local-AI tools. Windows Voice Access and the VS Code Speech extension already type
into any app, and VS Code Speech runs on the device; a web page cannot type into other apps. So the launchpad ships a
guide to the built-in dictation tools (which keep the voice local, and which settings make sure of it) and a Speech lab
page that sends the same microphone audio to several local engines and shows their text, time to first word and speed,
side by side. It does not try to replace the system's dictation. Scope: Windows and Linux first; macOS is a backlog row.

## D-02: whisper.cpp is an optional component, installed into bin/ only on the user's click
Status: superseded
Decided: 2026-12-15
Why: Nobody is made to install anything. The setup page first looks for an existing `whisper-server` (the
`WHISPER_SERVER` setting, then PATH) and only offers an Install button when none is found. There is no winget package
for whisper.cpp (microsoft/winget-pkgs searched 2026-12-15), and the Homebrew formula is built with
`-DWHISPER_BUILD_SERVER=OFF`, so it has no `whisper-server`. The install therefore downloads the official
ggml-org/whisper.cpp release (Windows zip: CPU, BLAS or CUDA; Linux tar.gz: x64 or arm64) with the same SHA-256 and
redirect checks as the llama.cpp installer, into `bin/`. Whisper model files are whisper.cpp's own ggml `.bin` format,
not GGUF (src/whisper.cpp checks GGML_FILE_MAGIC); the Model Radar lists them as such. `whisper-server` has no streaming
endpoint (only `/inference` on a whole file), so the lab shows Whisper's "imitated streaming": re-transcribing a sliding
window, as whisper.cpp's own `whisper-stream` example does. That contrast is the lesson.

## D-03: transcribe.cpp runs as an engine, with Nvidia's Nemotron streaming model
Status: accepted
Decided: 2026-12-15
Why: transcribe.cpp (MIT, handy-computer/transcribe.cpp) runs 16 speech families from GGUF, true streaming included,
but ships no server program and no release binaries. It does ship a PyPI package, `transcribe-cpp` (0.6.0, MIT; native
wheels for Windows x64 and Linux x64/arm64) with a streaming API (`Stream.feed`). That is exactly the engine contract in
launchpad/engines/README.md: its own environment in `.engines/`, hash-pinned requirements, a 127.0.0.1 server through
engine_server.py, a fake model in its test. The first model is nvidia/nemotron-3.5-asr-streaming-0.6b as GGUF
(handy-computer/nemotron-3.5-asr-streaming-0.6b-gguf), the model VS Code Speech uses on the device. Its licence is
OpenMDW-1.1: the page shows the licence before the download. Downloads go to `models/engines/`.

## D-04: The Guard watches speech programs' network only, not their audio or text
Status: accepted
Decided: 2026-12-15
Why: Audio-to-text programs cannot run tools, so the owner does not want them behind the AuditProxy. What matters is
that nothing leaves the computer: the Guard's network check runs on the `whisper-server` and speech-engine processes and
alerts on any connection beyond the computer. A transcript that is sent to the chat is checked there, by the chat's
own Guard path. A speech page reaches its engines only through the setup server, with the page token.

## D-05: Decision (Jev, System-1) models: only the ones llama-server runs natively
Status: accepted
Decided: 2026-12-15
Why: llama-server serves typed decision models at `POST /v1/systemone` (the TypeSafe System One API) when the GGUF
carries `<arch>.decision.type` metadata, and reports `output_modalities: ["decisions"]` in `/v1/models`
(ggml-org/llama.cpp tools/server/server-decision.cpp, README read 2026-12-15). Those need no new runtime. Models whose
answer is read outside the server (a separate head file, a custom reader, LoRA plus pointer head, DM-JEPA) need PyTorch
and are left out. The Radar shows each model's licence: several (OpenJev, StartLux) are CC-BY-NC-4.0.

## D-06: MLflow is an optional trace sink, standard library only
Status: superseded
Decided: 2026-12-15
Why: MLflow's server accepts OTLP traces as JSON at `/v1/traces` with an `x-mlflow-experiment-id` header (mlflow 3.18.1,
mlflow/server/otel_api.py), so `utils/` can send traces with urllib and no new runtime package. Traces are sent only when
an MLflow address is set; by default they carry times, counts and Guard verdicts, not prompts, audio or transcripts.
MLflow itself is an external app, installed on demand. The Guard's HMAC-chained log stays the record that shows
tampering; MLflow is a view of it.

## D-07: The llama.cpp installer into bin/ stays as it is, for now
Status: accepted
Decided: 2026-12-15
Why: The owner first asked to drop `bin/` and rely on system packages (winget, Homebrew, Nix), then kept it while the
speech work is done. Facts for when this is reopened: winget's `ggml.llamacpp` ships only the Vulkan build (no CUDA);
llama.cpp is found on PATH or the `LLAMA_SERVER` setting before `bin/` (hardware.find_llama_server), so a winget install
already wins.

## D-08: whisper.cpp is installed into bin/whisper/, its own folder, never flat into bin/
Status: accepted
Decided: 2026-12-15
Why: Supersedes D-02 on one point; the rest of D-02 holds (optional, installed only on the user's click, the official
ggml-org/whisper.cpp release with the llama.cpp installer's checks). The release builds load their ggml backend
libraries from the program's own folder (`GGML_BACKEND_DL=ON` in whisper.cpp's release.yml at c331e9c), and llama.cpp's
archives, unpacked flat into `bin/`, ship ggml libraries of another version: one shared folder would break one of the
two programs. So `whisper-server` is looked for in the `WHISPER_SERVER` setting, then PATH, then `bin/whisper/`, and
installed into `bin/whisper/` (llama_install.WhisperInstaller). whisper.cpp's releases are created as prereleases, so
the installer reads the list of releases, never `/releases/latest`. Pinned by test_llama_install's whisper tests.

## D-09: Traces to the local MLflow are on by default, with an On/Off switch on the Guard page
Status: accepted
Decided: 2026-12-15
Why: Supersedes D-06 on one point: the owner wants traces sent by default (to `http://127.0.0.1:5055`, as the merged
trace export already does), and a switch in the settings to turn them off. The switch is a card on the Guard page,
beside "When the guard finds something"; the choice is kept across restarts, and `LP_TRACE_URL=off` still turns
traces off whatever the switch says. The rest of D-06 holds: loopback only, standard library only, metadata by default
(prompt text only with `LP_TRACE_CONTENT=1`), and the Guard's HMAC-chained log stays the record that shows tampering.

## D-10: llama.cpp is the latest stable release, never a daily build
Status: accepted
Decided: 2026-12-16
Why: The owner wants the llama.cpp that packagers ship as stable. Homebrew ships the release llama.cpp marks stable
(v1.1.1 on formulae.brew.sh, read 2026-12-16). On Windows and Linux the installer and the update check follow that
stable release on GitHub (/releases/latest, then the build its nightly-tag.txt names) and never take a release marked
prerelease; when the stable release leads to no build, nothing is installed and the page says so. macOS keeps
`brew install llama.cpp`. Asking Homebrew or winget directly was not chosen: one more host to contact, and winget's data
could not be checked from the session. Pinned by test_llama_install's prerelease tests.

## D-11: What the 2026-12-16 security audit fixed, and what it left
Status: accepted
Decided: 2026-12-16
Why: A security audit of the whole project, and a real run on Linux, led to fixes in PR #18. The owner chose to fix
everything but two findings: the setup page's token is readable by every account on the computer (B-28; fixing it
changes how the page starts), and uv reads a uv.toml from the folder it is started in (B-29; the fix would also ignore
the user's own uv mirror settings). The external apps' known advisories are reported by CI, not failing it, because
Open WebUI and MLflow pin those versions themselves (B-30). Every app now gets an allow-list of the user's environment.

## D-12: The official llama.cpp only: no PrismML fork for PQ2_0 files
Status: accepted
Decided: 2026-12-19
Why: The owner keeps the official llama.cpp only, as in D-10. Files of tensor types it does not know (PrismML's PQ2_0)
are shown as "Needs another llama.cpp build" and are not started; no code installs or runs a fork. No code change.

## D-13: The catalog has one larger model for computers with a lot of memory
Status: accepted
Decided: 2026-12-19
Why: The two small models (Qwen3 1.7B and 4B) left large machines with a weak first choice. Qwen3-14B Q4_K_M from
ggml-org (apache-2.0) is added, pinned to revision af3732ec and its SHA-256, read from the Hugging Face API and checked
against the file's X-Linked-Size and X-Linked-ETag. It must never push the small models out on a 4 to 8 GB computer.
Pinned by test_model_setup's TestShippedCatalog (8 GB, 16 GB, 64 GB Apple, 24 GB NVIDIA).

## D-14: Discover applies EXCLUDE_RE to its lists and sources
Status: accepted
Decided: 2026-12-19
Why: Discover's sources listed "Uncensored" repos while the new-model check and discover left them out. All three now
use hf_discover.exclude_re; INCLUDE_ALL=1 brings them back. Pinned by test_barometer's
test_excluded_names_are_not_sources_or_rows_unless_include_all.

## D-15: A smaller memory overhead for models under 1 GB of weights
Status: accepted
Decided: 2026-12-19
Why: 600 MB over-counted small models. Measured on CPU, llama.cpp b13368: Q2_0 2B at 4,096 tokens 777 MB (estimate
1,313), Q1_0 1.7B at 8,192 tokens 1,226 MB (1,732), Q2_0 2B at 262,144 tokens 3,808 MB (4,193). Models under 1 GB of
weights now get 400 MB, which keeps every estimate above the measured peak; larger models keep 600 MB (not measured).
gguf.overhead_mb is the one rule; hf_discover uses it. Pinned by test_gguf's TestOverhead.

## D-16: A lowered CPU speed estimate for tensor types without a fast CPU kernel
Status: accepted
Decided: 2026-12-19
Why: Measured on 4 CPU cores: PTQ1_0 3.5 tokens/s against an estimate of 37, Q2_0 26 against 29, Q1_0 39 to 45
against 64. hf_discover.CPU_SLOW_TYPES lowers the CPU part of the estimate by 0.09, 0.85 and 0.6, each below the
measured ratio. Only measured types are listed, and the graphics-card part is not changed (not measured). The figure
stays an estimate. Pinned by test_hf_discover's TestFit.

## D-17: The server refuses to start a file with a tensor type llama.cpp does not know
Status: accepted
Decided: 2026-12-19
Why: Hiding the button was not enough: a request could still start llama-server, which then stopped. The chat start
and the comparison now refuse such a file (and a speed-up draft) before llama-server starts, with the reason My models
shows; serving all models already left it out. Pinned by test_library and test_ui_server tests.

## D-18: A symbolic link in the models folder stays unstartable, and says it is a shortcut
Status: accepted
Decided: 2026-12-19
Why: The rule of commit 1a272c1 holds: a link is not started. But it was labelled "incomplete" and "Missing model
components", and the leftovers cleanup offered it as junk. It is now kind "link", shown as "Shortcut: cannot start"
with the reason (local_models.LINK_WHY), and the cleanup leaves it alone. Pinned by test_local_models' TestShortcuts.

## D-19: docs/dev is also a wiki that agents keep, read through two tools
Status: accepted
Decided: 2026-12-21
Why: An agent starts each session with no memory, so it read whole ledger files or studied the code again. The owner
chose Karpathy's "LLM Wiki" pattern: `index.md` is read first, `log.md` is the diary, and `wiki/` has one page per
part, with front matter (sources, tests, decisions, checked_at). `launchpad/tools/wiki.py` answers "what is known about
this file?" and checks the pages; `launchpad/tools/orient.py` prints where the work stands at the start of a session.
In the final pass an agent writes wiki pages and log lines without asking, because they describe the code and a test
checks them; backlog rows and decisions still need the owner's write, edit or skip. A page older than its code is a
warning, not a failure, so a code change does not fail CI and nobody bumps checked_at without reading. Path-scoped
rules are not put in `.claude/rules/` (the rule that `.claude/` holds no instructions stays). Start with three pages
(guard, chat-server, test-harness); add others only after a measurement shows the first ones help. Pinned by
test_docs' TestDevWiki and test_wiki.
