# Decisions

What the owner decided and why, so nobody reopens it by accident. A decision here is binding: do not undo one because it
looks wrong; propose a superseding entry to the owner instead. Format: [README.md](README.md).

Each entry is `## D-nn: title`, followed by `Status:` (`accepted` or `superseded`), `Decided:` (a date, YYYY-MM-DD)
and `Why:` lines.

Read this index first, then open only the entry you need. A test keeps it equal to the entries.

| ID | Status | Decision |
| --- | --- | --- |
| D-01 | accepted | Speech-to-text is a learning lab, not a daily dictation tool |
| D-02 | accepted | transcribe.cpp runs as an engine, with Nvidia's Nemotron streaming model |
| D-03 | accepted | The Guard watches speech programs' network only, not their audio or text |
| D-04 | accepted | Decision (Jev, System-1) models: only the ones llama-server runs natively |
| D-05 | accepted | The llama.cpp installer into bin/ stays, for now |
| D-06 | accepted | whisper.cpp is optional and installed into bin/whisper/ only on the user's click |
| D-07 | accepted | Traces go to the local MLflow by default, with an On/Off switch on the Guard page |
| D-08 | accepted | llama.cpp is the latest stable release, never a daily build |
| D-09 | accepted | Two security findings are left as they are; app advisories are reported, not failed |
| D-10 | accepted | The official llama.cpp only: no PrismML fork for PQ2_0 files |
| D-11 | accepted | The catalog has one larger model for computers with a lot of memory |
| D-12 | accepted | Discover applies EXCLUDE_RE to its lists and sources |
| D-13 | accepted | A smaller memory overhead for models under 1 GB of weights |
| D-14 | accepted | A lowered CPU speed estimate for tensor types without a fast CPU kernel |
| D-15 | accepted | The server refuses to start a file with a tensor type llama.cpp does not know |
| D-16 | accepted | A symbolic link in the models folder is never started, and is shown as a shortcut |
| D-17 | accepted | docs/dev is also a wiki that agents keep, read through two tools |
| D-18 | accepted | Blind Test shows both answers only when both models have finished |
| D-19 | accepted | Blind Test saves only vote counts and model names |
| D-20 | accepted | A page gets the setup page's token for a one-time code; the guarded address stays open |

## D-01: Speech-to-text is a learning lab, not a daily dictation tool
Status: accepted
Decided: 2026-12-15
Why: The project exists to learn new local-AI tools. Windows Voice Access and the VS Code Speech extension already type
into any app, and VS Code Speech runs on the device; a web page cannot type into other apps. So the launchpad ships a
guide to the built-in dictation tools (which keep the voice local, and which settings make sure of it) and a Speech lab
page that sends the same microphone audio to several local engines and shows their text, time to first word and speed,
side by side. It does not try to replace the system's dictation. Scope: Windows and Linux first; macOS is a backlog row.

## D-02: transcribe.cpp runs as an engine, with Nvidia's Nemotron streaming model
Status: accepted
Decided: 2026-12-15
Why: transcribe.cpp (MIT, handy-computer/transcribe.cpp) runs 16 speech families from GGUF, true streaming included,
but ships no server program and no release binaries. It does ship a PyPI package, `transcribe-cpp` (MIT; native wheels
for Windows x64 and Linux x64/arm64) with a streaming API (`Stream.feed`). That is exactly the engine contract in
launchpad/engines/README.md: its own environment in `.engines/`, hash-pinned requirements, a 127.0.0.1 server through
engine_server.py, a fake model in its test. The model is nvidia/nemotron-3.5-asr-streaming-0.6b as GGUF
(handy-computer/nemotron-3.5-asr-streaming-0.6b-gguf), the model VS Code Speech uses on the device. Its licence is
OpenMDW-1.1: the page shows the licence before the download. Downloads go to `models/engines/`.

## D-03: The Guard watches speech programs' network only, not their audio or text
Status: accepted
Decided: 2026-12-15
Why: Audio-to-text programs cannot run tools, so they are not put behind the AuditProxy. What matters is that nothing
leaves the computer: the Guard's network check runs on the `whisper-server` and speech-engine processes and alerts on
any connection beyond the computer. A transcript that is sent to the chat is checked there, by the chat's own Guard
path. A speech page reaches its engines only through the setup server, with the page token.

## D-04: Decision (Jev, System-1) models: only the ones llama-server runs natively
Status: accepted
Decided: 2026-12-15
Why: llama-server serves typed decision models at `POST /v1/systemone` (the TypeSafe System One API) when the GGUF
carries `<arch>.decision.type` metadata, and reports `output_modalities: ["decisions"]` in `/v1/models`
(ggml-org/llama.cpp tools/server/server-decision.cpp). Those need no new runtime. Models whose answer is read outside
the server (a separate head file, a custom reader, LoRA plus pointer head, DM-JEPA) need PyTorch and are left out. The
Radar shows each model's licence: several (OpenJev, StartLux) are CC-BY-NC-4.0.

## D-05: The llama.cpp installer into bin/ stays, for now
Status: accepted
Decided: 2026-12-15
Why: The launchpad installs llama.cpp into `bin/` so that it works with nothing else installed. A system package wins
when there is one: llama.cpp is found through the `LLAMA_SERVER` setting or PATH before `bin/`
(hardware.find_llama_server). winget's `ggml.llamacpp` ships only the Vulkan build (no CUDA), so it cannot replace the
installer on Windows.

## D-06: whisper.cpp is optional and installed into bin/whisper/ only on the user's click
Status: accepted
Decided: 2026-12-15
Why: Nobody is made to install anything. The setup page looks for an existing `whisper-server` (the `WHISPER_SERVER`
setting, then PATH, then `bin/whisper/`) and offers an Install button only when none is found. There is no winget
package for whisper.cpp, and the Homebrew formula is built with `-DWHISPER_BUILD_SERVER=OFF`, so it has no
`whisper-server`. The install downloads the official ggml-org/whisper.cpp release (Windows zip: CPU, BLAS or CUDA; Linux
tar.gz: x64 or arm64) with the same SHA-256 and redirect checks as the llama.cpp installer
(llama_install.WhisperInstaller). It goes into its own folder, never flat into `bin/`: the release builds load their
ggml backend libraries from the program's own folder (`GGML_BACKEND_DL=ON`), and llama.cpp's files in `bin/` carry ggml
libraries of another version. whisper.cpp's releases are created as prereleases, so the installer reads the list of
releases, never `/releases/latest`. Whisper model files are whisper.cpp's own ggml `.bin` format, not GGUF; the Model
Radar lists them as such. `whisper-server` has no streaming endpoint (only `/inference` on a whole file), so the lab
shows Whisper's "imitated streaming": re-transcribing a sliding window, as whisper.cpp's `whisper-stream` example does.
That contrast is the lesson. Pinned by test_llama_install's whisper tests.

## D-07: Traces go to the local MLflow by default, with an On/Off switch on the Guard page
Status: accepted
Decided: 2026-12-15
Why: MLflow's server accepts OTLP traces as JSON at `/v1/traces` with an `x-mlflow-experiment-id` header
(mlflow/server/otel_api.py), so `utils/` sends traces with urllib and no new runtime package. Traces go to
`http://127.0.0.1:5055` by default, loopback only. A card on the Guard page, beside "When the guard finds something",
turns them off; the choice is kept across restarts, and `LP_TRACE_URL=off` turns traces off whatever the switch says.
Traces carry times, counts and Guard verdicts, not prompts, audio or transcripts (prompt text only with
`LP_TRACE_CONTENT=1`). MLflow itself is an external app, installed on demand. The Guard's HMAC-chained log is the record
that shows tampering; MLflow is a view of it.

## D-08: llama.cpp is the latest stable release, never a daily build
Status: accepted
Decided: 2026-12-16
Why: The launchpad uses the llama.cpp that packagers ship as stable. Homebrew ships the release llama.cpp marks stable.
On Windows and Linux the installer and the update check follow that stable release on GitHub (/releases/latest, then
the build its nightly-tag.txt names) and never take a release marked prerelease; when the stable release leads to no
build, nothing is installed and the page says so. macOS uses `brew install llama.cpp`. The launchpad does not ask
Homebrew or winget directly: that is one more host to contact. Pinned by test_llama_install's prerelease tests.

## D-09: Two security findings are left as they are; app advisories are reported, not failed
Status: accepted
Decided: 2026-12-16
Why: The setup page's token is readable by every account on the computer: fixing it changes how the page
starts. uv reads a uv.toml from the folder it is started in and its parents: `uv --no-config` would also ignore the
user's own uv mirror settings, so the launchers do not pass it. The external apps' known advisories are reported by CI, not failing it, because Open WebUI and MLflow pin
most of those versions themselves (B-05). Corrected on 2026-12-24: a new lock of a newer app version does remove some
(Open WebUI 0.14.0 to 0.14.3: 54 to 22), so CI also reports newer app versions. Every app gets an allow-list of the user's environment.
The part about the setup page's token is superseded by D-20 on 2026-12-25.

## D-10: The official llama.cpp only: no PrismML fork for PQ2_0 files
Status: accepted
Decided: 2026-12-19
Why: The launchpad uses the official llama.cpp only, as in D-08. Files of tensor types it does not know (PrismML's
PQ2_0) are shown as "Needs another llama.cpp build" and are not started; no code installs or runs a fork.

## D-11: The catalog has one larger model for computers with a lot of memory
Status: accepted
Decided: 2026-12-19
Why: The two small models (Qwen3 1.7B and 4B) leave large machines with a weak first choice. Qwen3-14B Q4_K_M from
ggml-org (apache-2.0) is in the catalog, pinned to revision af3732ec and its SHA-256, read from the Hugging Face API
and checked against the file's X-Linked-Size and X-Linked-ETag. It must never push the small models out on a 4 to 8 GB
computer. Pinned by test_model_setup's TestShippedCatalog (8 GB, 16 GB, 64 GB Apple, 24 GB NVIDIA).

## D-12: Discover applies EXCLUDE_RE to its lists and sources
Status: accepted
Decided: 2026-12-19
Why: Discover's sources, the new-model check and discover all leave out the same names ("Uncensored" repos and the
like), through one rule: hf_discover.exclude_re. INCLUDE_ALL=1 brings them back. Pinned by test_barometer's
test_excluded_names_are_not_sources_or_rows_unless_include_all.

## D-13: A smaller memory overhead for models under 1 GB of weights
Status: accepted
Decided: 2026-12-19
Why: A flat 600 MB over-counts small models. Measured on CPU, llama.cpp b13368: Q2_0 2B at 4,096 tokens 777 MB
(estimate 1,313), Q1_0 1.7B at 8,192 tokens 1,226 MB (1,732), Q2_0 2B at 262,144 tokens 3,808 MB (4,193). Models under
1 GB of weights get 400 MB, which keeps every estimate above the measured peak; larger models get 600 MB (not
measured). gguf.overhead_mb is the one rule; hf_discover uses it. Pinned by test_gguf's TestOverhead.

## D-14: A lowered CPU speed estimate for tensor types without a fast CPU kernel
Status: accepted
Decided: 2026-12-19
Why: Measured on 4 CPU cores: PTQ1_0 3.5 tokens/s against an estimate of 37, Q2_0 26 against 29, Q1_0 39 to 45
against 64. hf_discover.CPU_SLOW_TYPES lowers the CPU part of the estimate by 0.09, 0.85 and 0.6, each below the
measured ratio. Only measured types are listed, and the graphics-card part is not changed (not measured). The figure
stays an estimate. Pinned by test_hf_discover's TestFit.

## D-15: The server refuses to start a file with a tensor type llama.cpp does not know
Status: accepted
Decided: 2026-12-19
Why: Hiding the button is not enough: a request could still start llama-server, which then stops. The chat start and
the comparison refuse such a file (and a speed-up draft) before llama-server starts, with the reason My models shows;
serving all models leaves it out. Pinned by test_library and test_ui_server tests.

## D-16: A symbolic link in the models folder is never started, and is shown as a shortcut
Status: accepted
Decided: 2026-12-19
Why: A link in the models folder can point anywhere, so it is not started. It is kind "link", shown as "Shortcut:
cannot start" with the reason (local_models.LINK_WHY), not as an incomplete model, and the leftovers cleanup leaves it
alone. Pinned by test_local_models' TestShortcuts.

## D-17: docs/dev is also a wiki that agents keep, read through two tools
Status: accepted
Decided: 2026-12-21
Why: An agent starts each session with no memory. docs/dev follows Karpathy's "LLM Wiki" pattern: `index.md` is read
first, `log.md` is the diary, and `wiki/` has one page per part, with front matter (sources, tests, decisions,
checked_at). `launchpad/tools/wiki.py` answers "what is known about this file?" and checks the pages;
`launchpad/tools/orient.py` prints where the work stands at the start of a session. In the final pass an agent writes
wiki pages and log lines without asking, because they describe the code and a test checks them; backlog rows and
decisions need the owner's write, edit or skip. A page older than its code is a warning, not a failure, so a code
change does not fail CI and nobody bumps checked_at without reading. Path-scoped rules are not put in `.claude/rules/`:
`.claude/` holds no instructions. The wiki has three pages (guard, chat-server, test-harness); others are added only
after a measurement shows the first ones help. Corrected on 2027-01-01: the wiki has a
fourth page, ui-server; index.md lists them all. Pinned by test_docs' TestDevWiki and test_wiki.

## D-18: Blind Test shows both answers only when both models have finished
Status: accepted
Decided: 2026-12-22
Why: The models run one after another, and the page shows which one works. An answer that appears while its model runs
names its writer, so the vote is no longer blind. The wait is the price: do not stream or show an answer early. The
server sends no answer text before both have finished, so the page cannot leak it. Pinned by test_blind_test's
test_no_response_links_a_model_to_an_answer_before_the_vote.

## D-19: Blind Test saves only vote counts and model names
Status: accepted
Decided: 2026-12-22
Why: Prompts can be private, and the scoreboard does not need them. The prompts and the answers stay in memory until the
next test or until the setup page closes, so there is no history of past tests. Pinned by test_blind_test's
test_prompts_and_answers_are_never_written_to_disk and test_source_audit's test_blind_test_writes_only_the_votes.

## D-20: A page gets the setup page's token for a one-time code; the guarded address stays open
Status: accepted
Decided: 2026-12-25
Why: Any account on the computer could read the token and drive the setup page (this supersedes that part of D-09). Now
every `/api/` request needs the token, and a page gets it once for a one-time code. The code is in the link the terminal
prints. The browser is started with a file that only the user can read, not with the link, because a command line is
public. The token is in the page's localStorage, not in a cookie: cookies on 127.0.0.1 go to every port. The guarded
address asks for no key (the owner's choice): a key would break programs that users have already set up, so other
accounts can use a running model there, checked and logged. Pinned by test_ui_server's TestPageSession.
