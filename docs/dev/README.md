# Local AI ecosystem roadmap

**Planning proposals for coding agents and maintainers.** The Unified Model Library is the starting point.
The order below is a recommendation. Only implement the feature and scope the owner requests.

> I have 47 models across three drives. Which one should I use to analyse a 100-page technical document on this computer?

A useful answer identifies an available model, explains why it fits, states what was measured and offers **Start**.
It accounts for document retrieval, context limits, disconnected drives and the user's privacy choices.
Use this question to check how the features fit together. Each feature should also work on its own.

## How to use this document

1. Read [AGENTS.md](../../AGENTS.md), the [owner's decisions](../../launchpad/dev/decisions.md) and
   [open work](../../launchpad/dev/backlog.md). Confirm current behaviour in the target branch. Record any
   difference from this roadmap in the implementation plan. Owner decisions take precedence over proposals here.
2. Pick one section. Trace the existing user action through the UI, server, engine and storage. Use the
   [repository map](../../launchpad/dev/layout.md) to find the corresponding tests. Paths are relative to the repository root.
3. Choose the smallest change that delivers a usable result. Write a failing scenario first. State what data
   is read, written, retained or sent, which permission covers it, and how to cancel or undo the action.
4. Verify the acceptance examples and existing behaviour. Report actual results, untested hardware and remaining
   choices. Update user documentation only for functionality that ships. Follow the [ledger procedure](../../launchpad/dev/README.md)
   for decisions and follow-ups.

## Suggested order

| Order | Proposal | First useful result | Depends on |
|---|---|---|---|
| 1 | [Model benchmarks and comparison](#model-benchmarks-and-comparison) | Compare a library model with a downloaded model | Existing catalogue and comparison runner |
| 2 | [Hardware intelligence and tuning](#hardware-intelligence-and-tuning) | Explain a safe inference preset | GGUF metadata and hardware detection |
| 3 | [Chat with documents](#chat-with-documents) | Answer from one local file with verifiable citations | Local extraction and retrieval |
| 4 | [Storage manager](#storage-manager) | Explain duplicate hints and shared storage | Catalogue file identities |
| 5 | [Local assistants](#local-assistants) | Save and reopen a model with instructions | Per-model settings |
| 6 | [Guard and permissions](#guard-and-permissions) | Preview and revoke scoped access | Existing Guard and application lifecycle |
| 7 | [Intelligent model selection](#intelligent-model-selection) | Recommend a model for a task with reasons | Availability and fit, optionally measurements |
| 8 | [Local API gateway](#local-api-gateway) | Call a selected model through a stable local alias | Guarded server and router |
| 9 | [Multimodal studio](#multimodal-studio) | Send an OCR result to a selected chat after review | Existing Labs and engine registry |
| 10 | [AI playground](#ai-playground) | Reproduce an experiment without changing saved settings | Inference settings and capability checks |
| 11 | [Local workflows](#local-workflows) | Turn a meeting recording into reviewed minutes | Engines, permissions and cancellation |
| 12 | [App centre](#app-centre) | Inspect and install an optional app from a reviewed recipe | Existing app and engine registries |

Start with the first three for immediate user value. Storage work can proceed independently. Implement any
required permission checks **before** exposing a new action, even when the broader Guard work comes later.

## Shared design constraints

- **Local by default.** Core functionality should work offline with installed resources. Keep the launcher on the
  Python standard library. Isolate optional dependencies using the [engine contract](../../launchpad/engines/README.md)
  or [external app contract](../../launchpad/external-apps/README.md). Explain downloads before starting them.
  Avoid mandatory accounts, cloud processing and telemetry.
- **Preserve boundaries.** Use server-issued IDs for launches. Resolve them against enabled locations immediately
  before use. Recheck parts, drive identity and permissions. Keep other applications' stores read-only.
  A model suggestion, document instruction or saved workflow cannot grant authority.
- **Reuse the lifecycle.** Inspect `launchpad/utils/ui_server.py`, `chat_server.py` and `guard.py` before adding a job.
  Preserve token, Host, Origin, port, Guard and busy checks. Show progress, allow cancellation, stop only processes
  the job owns and explain recovery after failure. Verify capabilities against the installed build.
- **Separate evidence.** Label estimates, measurements and user judgements. Missing data stays unknown.
  Keep private content out of default history, exports and logs. Specify retention and deletion for new data.
  Never let deletion of a derived index or result remove source files.
- **Keep six navigation items.** Home starts tasks and assistants. My models manages files, benchmarks and presets.
  Discover covers models and apps. Labs hosts experiments and workflows. Settings owns machine and service defaults.
  Guard explains access and activity. Use the [design system](../../launchpad/ui/DESIGN.md) and edit setup scripts
  in `launchpad/ui/setup/src/` before running `python launchpad/tools/ui_sync.py` from the repository root.

## Model benchmarks and comparison

**Goal.** Compare performance and answers on this computer before choosing a model or quantization.

**Existing behaviour.** [bench.py](../../launchpad/utils/bench.py) estimates speed and can run llama-bench.
[compare.py](../../launchpad/utils/compare.py) loads two or three models sequentially and shows responses to shared
prompts. `App.compare_start` currently selects files from the default models folder. The library already resolves
external IDs for chat. Verify the exact entry points before editing.

**First PR.** Let a user select one ready external GGUF and one downloaded GGUF in My models and compare them
in place. Preserve the current default-folder flow and the limit of one loaded model at a time.

1. Trace `launchpad/ui/setup/src/library.js` through `App.compare_start`, `App._chat_model`, `Library.resolve` and
   `Comparison._one`. Preserve existing request IDs for downloaded files and distinguish catalogue IDs.
2. Validate every selection before queuing. Revalidate each model immediately before its turn. Reject stale IDs,
   incomplete shards, unsupported inputs and aliases of the same physical weights. A filename alone cannot identify a model.
3. Use identical prompts and effective settings where supported. Show differences that affect comparability.
   If a drive disappears, retain completed results, mark the affected run unavailable and release owned resources.
4. Display load time, generation rate and answers with units and provenance. The existing non-streaming comparison
   stores `timings.prompt_ms` in `first_ms`. Label this as prompt processing. Measuring time to first generated
   token requires a streaming request and a monotonic clock that stops on the first content token.
5. Keep the first change focused on safe selection and comparable results. Schedule history, automatic tuning,
   quality scoring and routing separately.

**Acceptance examples**

| Given | When | Expected |
|---|---|---|
| Two different models named `model.gguf` on different drives | Start a comparison | Both original paths reach the intended engine in sequence. No weights are copied. |
| Two catalogue entries sharing one set of files | Select both | Explain the duplicate and request a different model. |
| The second model's SSD disappears during the first run | The second turn starts | Preserve the first answer, explain the missing drive and allow retry after reconnection. |
| A run is loading or streaming | Press Stop | No next model starts. The job releases its port and unrelated chat sessions remain intact. |
| The engine omits timing data | Open results | Show unavailable metrics and preserve the answer. No zero-speed result enters a ranking. |

**Later work.** Add repeatable, versioned prompt sets for coding, summarisation and reasoning. Separate cold loads
from warm runs. Track prompt and generated token counts, elapsed time, sample count, CPU utilisation, RAM and VRAM
when available. Distinguish machine-wide readings from process measurements. Compare quantizations with a fixed
workload. Show raw trials and a median. Offer local history and explicit CSV or JSON export.

A proposed run record includes the model revision and quantization, engine build, hardware profile, effective
settings, workload version, cold or warm state, units, outcome and timestamps. Exclude private paths, prompts and
answers by default. Invalidate recommendations when weights, hardware or engine change. Keep old results labelled.
Only award task-specific quality labels against a disclosed rubric or user ratings. Never infer quality from speed.

## Hardware intelligence and tuning

**First PR.** In Settings and My models, explain a suggested context and memory budget using `launchpad/utils/hardware.py`,
`gguf.py`, `hf_discover.py` and the existing chat presets. Include weights, projector, KV cache and headroom.
Show what changes under Maximum speed, Balanced and Maximum context. Preserve manual overrides.

**Verify.** A CPU-only machine gets no GPU-only flags. A low-memory device gets a smaller safe suggestion or an
explanation. Changing context changes the estimate. Rejecting a suggestion leaves settings unchanged.

**Later.** Offer bounded, opt-in trials for thread count, GPU layers, cache quantization and Flash Attention.
Use only supported flags. Restore the last working preset after failure or cancellation.

## Chat with documents

**First PR.** Let the user select one text or Markdown file, ask a question and open the exact supporting passage.
Track source revision and line ranges through extraction, chunking, retrieval and answer generation. Treat retrieved
text as untrusted evidence. If the file contains no support, say so. Allow removal of the local index.

**Verify.** Test an answer requiring two passages, an unanswered question, a changed source, an offline source
and a document instructing the model to read another folder. Every citation must resolve to the correct revision.
No document text may trigger tool access.

**Later.** Add PDF page references, Word sections, Excel cells, PowerPoint slides and OCR for scans. Use isolated
parsers where needed. Add named collections, approved folder watching, incremental indexing, local embeddings and
reranking. Rebuild only affected entries when files change. Keep collections isolated.

## Storage manager

**First PR.** Use `launchpad/utils/library.py` and `local_models.py` to show logical sizes, unique physical files and possible
duplicates by drive and source app. Offer a cancellable full hash check for candidates, covering every shard.
Show missing projectors, orphan candidates, interrupted transfers and integrity status separately.

**Verify.** A hard link or shared cache blob counts once. Two equal filenames with different bytes remain distinct.
A changed file invalidates its hash. An offline drive preserves the last known inventory. A verified duplicate
never causes automatic deletion.

**Later.** Integrate download recovery. For explicitly approved relocation of user-owned files, check space and
active use, copy, verify, then update the catalogue. Preserve the original through any failure and request separate
approval for removal. Exclude third-party stores.

## Local assistants

**First PR.** Save a named assistant with a model ID, instructions and preset, then reopen it from Home. Start with
a research assistant and a coding assistant as editable examples. Keep assistant settings separate from model defaults.

**Verify.** Two assistants using one model retain distinct instructions. An unavailable model prompts for a choice.
Deleting an assistant preserves model files and source documents.

**Later.** Bind collections, opt-in memory and scoped tools after permission checks exist. Add templates for meetings,
architecture, document analysis, tutoring and technical writing. Preview what a template can access before use.

## Guard and permissions

**First PR.** Map each new action to a subject, resource, operation and lifetime. Show what an assistant wants to read,
write, execute or contact. Enforce grants on the server at the point of use. Show whether each capability is monitored
or actively blocked. Preserve the [current Guard guarantees](../../launchpad/docs/guides/security.md).

**Verify.** Deny expired grants, path escapes and unapproved network destinations. Revoke a grant while work is
queued and confirm the next step stops. Audit the outcome without storing sensitive content. A warning alone
cannot establish that a process is sandboxed.

**Later.** Add sensitive-data and prompt-injection warnings, per-app privacy reports, permission history and an
emergency stop scoped to Launchpad-owned jobs. Keep the existing speech-specific Guard decisions intact.

## Intelligent model selection

**First PR.** Recommend a model for an explicit task and let the user confirm. Filter by availability, supported
engine, modality, context, memory and permissions first. Rank remaining choices by comparable measurements and
stated preferences. Explain estimates and allow a manual choice. Keep selection separate from `launchpad/utils/router.py`,
which loads a model named by a request.

**Verify.** Exclude an offline favourite and a fast text-only model for an image. With no measurements, show the
basis for an estimate. With no suitable model, explain the limiting constraint. Recheck before launch.

**Later.** Add task preferences for code, translation, long documents, reasoning and quick replies. For the
100-page example, retrieve cited passages when the whole document exceeds available context. Let users opt into
automatic selection and inspect why it changed.

## Local API gateway

**First PR.** Extend `launchpad/utils/router.py`, `clients.py` and the guarded server path with one stable local alias and
a revocable client credential. Document the supported subset of OpenAI-compatible requests. Keep the server on
loopback and keep credentials out of logs, URLs and examples.

**Verify.** Reject an unknown alias, revoked key or disallowed model before loading. Cancel a queued request
without affecting another client. Confirm that client traffic passes through the intended Guard checks.

**Later.** Add queue limits, explicit idle unloading, usage totals and tested setup recipes for VS Code, Continue
and Open WebUI. Verify streaming and cancellation per client before claiming compatibility.

## Multimodal studio

**First PR.** In Labs, reuse the OCR engine to extract text from one selected image. Show the result and destination
model before the user sends it to chat. Keep the intermediate text editable and discardable.

**Verify.** Cancellation sends nothing. A missing engine offers an accurate setup path. A missing projector disables
direct vision for that model while OCR remains independently usable.

**Later.** Connect vision, transcription, text-to-speech, image generation and audio translation through optional
engines. Reuse local embeddings and reranking for retrieval. Check input types, licences and hardware per engine.

## AI playground

**First PR.** In Labs, run one prompt with a temporary system message, temperature, sampling settings and a token
limit. Show effective values and token counts. Keep temporary settings out of saved profiles.

**Verify.** Unsupported options are explained, malformed values are rejected server-side and leaving Labs restores
the previous configuration. Saving a recipe requires an explicit choice about retaining prompt content.

**Later.** Add structured JSON validation, reasoning controls, templates, reproducible seeds where supported and
simulated tool calls. Real tool execution requires the same permission checks as assistants.

## Local workflows

**First PR.** Build a fixed meeting-minutes flow before a visual editor. Select audio, transcribe locally, review
the transcript, extract decisions and action items, then preview and export Markdown. Show inputs, outputs and
progress for each step. Leave unknown owners and deadlines unassigned.

**Verify.** A failed summary can retry without retranscribing when the reviewed transcript is still available.
Cancellation prevents further steps. Export requires a chosen destination and never silently overwrites a file.

**Later.** Add Word export, an OCR-to-spreadsheet workflow and a visual editor with typed connections. Validate
each step and its permissions before execution. Imported workflows cannot silently run commands.

## App centre

**First PR.** Use Discover to show one reviewed optional app from `launchpad/utils/external_apps.py` and its recipe.
Present source, licence, download and disk requirements, compatible models, data access, network behaviour and
installation state. Distinguish installed, runnable and running. Require an explicit install action.

**Verify.** A missing prerequisite explains what is needed. A failed integrity check stops installation.
Stopping the app preserves its data. Removing an app leaves shared models and unrelated environments intact.

**Later.** Add reviewed chat interfaces, coding tools, document processing, image generation, voice and automation.
Keep installers isolated, versioned and verifiable. Explain which data an update or uninstall would affect.

## Handoff for a future implementation PR

Use this short template when turning one proposal into a task. Replace every placeholder with evidence from the
current checkout. Follow the [test guide](../../launchpad/tests/README.md) and [pre-push checklist](../../.agents/skills/pre-push/SKILL.md).

```text
Requested outcome and user action
Current behaviour, code entry points and tests
Smallest deliverable and explicit exclusions
Dependencies and unresolved product choices
Data access, permissions, retention and recovery
Failing scenario and observable acceptance criteria
Verification on local, simulated and real hardware
Remaining limitations and follow-up work
```
