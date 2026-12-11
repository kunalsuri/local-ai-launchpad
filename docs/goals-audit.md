# Goals audit, 2026-12-10

Does the codebase do what the project is for? Three goals were checked, each against the code:

1. **Latest verified models** from Hugging Face that fit this computer.
2. **Latest llama.cpp** running those models.
3. **Safe inference**: what if the model, or the program that reads it, tries to connect somewhere it should not?

## Method and how far to trust it

Three read-only Claude Sonnet sub-agents, one per goal, each asked for `file:line` evidence and for "unchecked" instead
of a guess. The main session (Claude Opus advising) then re-read the lines behind the claims that matter most, listed
as *re-read* below. Every other line number is the sub-agent's and was not re-opened, so treat those as leads to
confirm, not as proof. **The line numbers refer to commit `b32982b`**, the tree that was audited (`git show b32982b:<path>` shows it); later edits have moved many lines, so find a cited place by its function or heading, not by number. No live call was made to Hugging Face or GitHub for this audit, and no exploit was attempted. Where a claim is about what a third-party program does (llama.cpp, `lsof`), it is marked
**unchecked** unless the code of this repo settles it.

## The short answer

| Goal | Verdict |
| --- | --- |
| 1. Latest verified models | **Mostly met, with a narrow meaning of "verified".** Downloads are refused unless the Hub publishes a SHA-256 and the streamed bytes match it. That proves the file is the one the Hub lists. It does not prove who made it or that it is safe. |
| 2. Latest llama.cpp | **Met on Windows and Linux through the setup page.** Not met in the terminal flow (no update prompt), on macOS (Homebrew's version, not the newest release), or for "does this model need a newer build" (a static list, not the installed build). No rollback. |
| 3. Safe inference | **Detection and hardening, not containment.** It always binds loopback, refuses flags that download or open the network, watches llama-server's sockets every 3 seconds and checks agent tool calls. Nothing stops an outbound connection, and a connection shorter than the poll interval is missed. |

The honest framing, which the Guard guide already uses: a model file is numbers and cannot open a socket. The risks are
**llama-server** (native code that parses the file) and **agents** that act on the model's text. The project watches
those two places. It cannot see inside the weights.

## Goal 1: latest verified models

### Verified

- **A missing checksum means no download.** If the Hub is unreachable or any file still to fetch has no published
  SHA-256, nothing is written (`utils/downloads.py:183-188`, *re-read*). Split models are refused if any part lacks a
  hash (`utils/hub.py:262-267`).
- **The hash is taken from the bytes as they stream**, including the existing `.part` on resume, and compared before
  the rename (`utils/hub.py:169-200`, `utils/downloads.py:133-148`).
- **One door for downloads.** Setup page, terminal wizard and radar all go through `downloads.run`; names are checked
  by `hub.hf_name_ok`; redirects away from https are refused (`utils/downloads.py:176-179`, `utils/hub.py:26-62`).
- **Only `.gguf` files are considered** (`utils/hf_discover.py:121`), so pickle and `.bin` weights are excluded by
  construction. Gated, private and disabled repos are skipped.
- **Fit is worked out, not guessed**: weights plus context cache (read from the real GGUF header by an HTTP Range read)
  plus overhead, against RAM and VRAM, with "tight" and "no" never suggested (`utils/hf_discover.py:185-231`,
  `utils/model_setup.py:206-236`). RAM detection exists for Linux, macOS and Windows; Apple Silicon counts as unified
  memory (`utils/hardware.py:124-149,244-245`).
- **Freshness comes from the live Hub API**, not a bundled list (radar, barometer, weekly check), and falls back to the
  last saved snapshot when offline, marked stale (`utils/hf_radar.py:98-112,422-425`, `utils/barometer.py:765-823`).

### Gaps

| # | Severity | Gap | Evidence |
| --- | --- | --- | --- |
| 1.1 | High (for goal 3) | **The checksum is integrity, not authenticity.** The file and its expected hash both come from huggingface.co. A malicious upload has a matching hash. | `utils/hub.py:43,233` |
| 1.2 | Medium | **No publisher gate in the radar.** It lists the global trending, newest and most-downloaded GGUF repos with no author check, and `radar --download` takes any repo. The barometer ranks known makers first but still offers copies from any account that has hashes. | `utils/hf_radar.py:98-112,548-561`, `utils/barometer.py:370,414-420` |
| 1.3 | Medium | **The trusted-author list is bypassable and there are two of them.** `TRUSTED_AUTHORS` (17 accounts, `model_setup.py`) is dropped by `INCLUDE_ALL=1`, `--all` or `--author`. The barometer uses `makers.json` instead; the lists differ. | `utils/model_setup.py:73-76,292,566`, `utils/barometer.py:358-361` |
| 1.4 | Medium | **`makers.json` says nothing is verified**: all 14 entries have `"checked": false` (*re-read*). It labels, it does not gate. | `utils/makers.json` |
| 1.5 | Medium | **Downloads track `/resolve/main/`, a moving branch**, and the hash is read in a separate call. A push in between fails with a checksum error (safe), but no commit is pinned, so nothing records exactly which revision you got. | `utils/hub.py:43`, `utils/downloads.py:183` |
| 1.6 | Medium | **A file already in `models/` is trusted.** The gate is skipped for present files, and a file with no `.source` record is accepted when its size matches. | `utils/downloads.py:95-100,180,209` |
| 1.7 | Medium | **Compatibility is a static list, not the installed llama.cpp.** `KNOWN_ARCHS` (*re-read*) is "when this list was written". A newer architecture is "unverified" even if your build supports it, and a listed one is "ok" even if your build is too old. It warns; it does not block. | `utils/hf_discover.py:27-37,249-250`, `utils/model_setup.py:651-668` |
| 1.8 | Medium | **Vulkan, AMD and Intel GPUs count as CPU-only for fit**; only the first NVIDIA GPU is read; Apple Silicon `gpu_usable` is hard-coded true. Models are under-rated on those machines. | `utils/hardware.py:45-47,215-255` |
| 1.9 | Low | "Newest" means newest *repository*: sort is by creation date, so a new quant in an old repo does not surface. | `utils/hf_radar.py:106`, `utils/model_setup.py:286` |
| 1.10 | Low | `hf_radar.py` hard-codes the Hub URL and ignores the override `hub.py` honours. | `utils/hf_radar.py:27`, `utils/hub.py:24` |
| 1.11 | Low | The catalog is 13 static entries, several from community quantizers rather than the makers. Each still passes the checksum gate. | `utils/models.catalog:6-18` |
| 1.12 | Info | Popularity (downloads, likes) is the only quality signal, and the code says so. | `utils/model_setup.py:527` |

## Goal 2: latest llama.cpp

### Verified

- **Source and selection.** Official `ggml-org/llama.cpp` releases through the GitHub API; downloads limited to that
  repo's release URL, https-only redirects to GitHub hosts (`utils/llama_install.py:35-36,66-75,142-146`). NVIDIA gets
  CUDA, capped at what the driver supports, then Vulkan, then CPU; other GPUs get Vulkan, then CPU (`:100-122`).
- **Verification before use.** When GitHub publishes a digest, a mismatch aborts with "Nothing was installed"; the
  unpacked `llama-server` must answer `--version` before anything moves into `bin/` (`:696-721`). Extraction refuses
  absolute paths, `..`, drive colons and outside symlinks (`:442-500`).
- **Update check on the setup page** compares the installed build with what this machine would actually install, is
  cached for an hour, and never installs on its own (`:552-612`, `utils/ui_server.py:404-415`).
- **A copy earlier on PATH is reported** after an install (`:749-753`).

### Gaps

| # | Severity | Gap | Evidence |
| --- | --- | --- | --- |
| 2.1 | Medium | **No digest published means install on a size check only.** It is a visible warning, not a refusal, and the digest comes from the same API reply as the download (*re-read*). | `utils/llama_install.py:706-708`, `tests/test_llama_install.py:399` |
| 2.2 | Medium | **macOS is Homebrew's version.** Release downloads are Windows and Linux only (*re-read*); nothing warns that brew can lag the newest build, and the official macOS (Metal) archives in the fixtures are never used. | `utils/llama_install.py:87-88,595-662` |
| 2.3 | Medium | **The terminal flow never mentions llama.cpp versions.** `update_info` is called only from the setup page; `serve.sh` / `serve.ps1` have no update prompt. | `utils/ui_server.py:415`; `serve.sh` has no version logic |
| 2.4 | Medium | **No "this model needs a newer build" check** against the installed build. A load failure is reported as a generic "stopped before it was ready" with the raw log, and no hint to update. | `utils/chat_server.py:764-773` |
| 2.5 | Medium | **No rollback.** An update overwrites `bin/` in place with `os.replace`; the old build is not kept, and only "latest" can be chosen. The smoke test is `--version`, not loading a model. | `utils/llama_install.py:716-734` |
| 2.6 | Low | **Asset names are a hard-coded regex.** If upstream renames them the error says "no build for this machine", not "naming changed". The test fixtures are *reconstructed* (the file says so), so the tests cannot catch an upstream change. | `utils/llama_install.py:106-138`, `tests/fixtures/llama_release_reconstructed.json` |
| 2.7 | Low | "Latest" can be a stable `vX.Y` release if `/releases/latest` carries a matching asset, even when newer `bNNNN` builds exist. Whether upstream ever does this is unchecked. | `utils/llama_install.py:183-187` |

## Goal 3: safe inference

### Verified (what it does well)

- **Loopback only.** `--host 127.0.0.1` is always passed; `EXTRA_ARGS` is checked against an allowlist; flags that
  download a model or open the network are refused, in the setup page, `serve.sh`, `serve.ps1` and `guard_run.py`
  (`utils/chat_server.py:212,231-303,596`, `scripts/unix/serve.sh:96-120`). `LP_ALLOW_LAN=1` and `LP_ALLOW_ANY_ARGS=1`
  are deliberate switches, and `LP_ALLOW_LAN` turns the guard off.
- **Socket watch.** Every 3 seconds, `lsof` (macOS, Linux), `ss` (Linux) or `netstat` (Windows) lists llama-server's
  sockets; any remote beyond this computer, or a listener open to the network, is an alert; a check that cannot run is
  a warning, never "all clear" (`utils/guard.py:70,188-218,959-976`, *re-read*). IPv6 and UDP are parsed.
- **Chat template check.** Every `tokenizer.chat_template*` key in the file is scanned for hidden instructions, web
  addresses and invisible characters (`utils/guard.py:277-290,999`).
- **Agent tool calls** go through a guarded address and are checked against `guard_rules.json`; `LP_GUARD_MODE=block`
  stops alert-level calls (`utils/guard.py:1035-1044`).
- **Log.** One metadata line per POST that llama-server answers, no prompt text unless asked, created `0600`, hash-chained, with the chain's
  limits documented (`utils/guard.py:557-569,768`, `docs/guides/security.md`).
- **The limits are stated** in the guide, on the Guard page and in the README. One claim in this repo's own README was too strong and was corrected in the same change: it said the launchpad
  talks only to Hugging Face and GitHub, but the code also reads `ollama.com` (see `docs/guides/security.md`). The
  other claims checked match the code.

### Gaps

| # | Severity | Gap | Evidence |
| --- | --- | --- | --- |
| 3.1 | **High** | **Nothing prevents an outbound connection.** No sandbox, network namespace, firewall rule or seccomp; llama-server is a plain `subprocess.Popen`. The guide says so ("not part of the launchpad yet"). A connection alert reports; it does not stop the process. | `utils/chat_server.py:696`, `docs/guides/security.md:271-272`, `utils/guard.py:972-973` |
| 3.2 | **High** | **A poll can miss a short connection.** The watch is a 3-second snapshot with nothing recording what happened in between (*re-read*). | `utils/guard.py:70,959-976` |
| 3.3 | **High** | **Only one PID is queried.** A child process of llama-server is not covered, and Unix-domain sockets are not listed (the second is inferred from the command flags, not tested). | `utils/guard.py:160-198` |
| 3.4 | **High** | **The model file reaches llama.cpp's native parser unchecked.** The Python header read runs *after* llama-server has started (*re-read*), covers metadata only, and nothing hashes or inspects tensor data. | `utils/guard_run.py:159-168`, `utils/guard.py:983-1005`, `utils/gguf.py:123-152` |
| 3.5 | Medium | **Same-user rewrite of the log.** The chain has no key and no append-only protection; a compromised process running as you can rewrite it. Documented. | `utils/guard.py:557-569`, `docs/guides/security.md:219-232` |
| 3.6 | Medium | **Template check is regex-only and partial.** Jinja is not parsed; a template from `--chat-template(-file)`, the built-in fallback and router mode are not checked; the result is cached per path. | `utils/guard.py:277-290,985-988`, `docs/guides/security.md:84` |
| 3.7 | Medium | **The guard can be off.** `LP_GUARD=0`, `LP_ALLOW_LAN=1` with a LAN host, (with no Python 3.14, `serve` does not start at all). Default mode is log, not block. | `docs/guides/security.md:58-64` |
| 3.8 | Medium | **Windows: closing the console can leave llama-server running.** Documented. | `docs/guides/security.md:36-38` |
| 3.9 | Low | A loopback remote is always "stays on this computer", so a local relay is not flagged; the allowlist admits local-file flags (`--lora`, `--grammar-file`, `-md`, `--chat-template-file`). Whether llama-server fetches URLs given to those is unchecked. | `utils/guard.py:211-216`, `utils/chat_server.py:231-277` |
| 3.10 | Medium | **No isolation advice and no offline mode.** The tool does not tell you to check a new model on an isolated or offline machine, and sets neither `--offline` nor `HF_HUB_OFFLINE`. Downloading and running happen in the same session. | grep of `utils/`, `docs/`, `README.md` |
| 3.11 | Medium | **Same-user bypass of the guard through the proxy key.** When llama-server takes `--api-key-file`, the key is in a file only your user can read (otherwise it is on the command line, or there is none), but a program running as you can read it (its path is in llama-server's command line) and talk to the private port directly. The key keeps out other users, not a same-user agent. Documented; no fix planned (owner decision). | `utils/chat_server.py:323-333,594`, `docs/guides/security.md` ("What a program running as you can do") |
| 3.12 | Medium | **Same-user control of the setup page through its token.** `GET /api/state` answers without a token and includes the page token, so any program running as you that can reach the page's port can use every action the page has, including switching the Guard to log, starting or stopping chats, downloading and deleting models. The token keeps other web pages out, not local programs. Documented; no fix planned (owner decision). | `utils/ui_server.py` (the `/api/state` route has `token=False`), `docs/guides/security.md` ("The setup page's token") |

## What to build next, in order of value for these goals

These are proposals. None is built, and feasibility is **unchecked** for each (they depend on OS behaviour this audit
did not test).

1. **Contain llama-server's network (closes 3.1, 3.2 for the process and its children).** Run it with no route out and
   only loopback: a network namespace or `bwrap --unshare-net` on Linux, a `sandbox-exec` profile on macOS, a firewall
   rule scoped to the program on Windows. The guard talks to llama-server over loopback, so loopback must stay up
   inside the sandbox: this is the design question to settle first. The guard's socket watch then becomes a check that
   the containment worked, not the only defence.
2. **Check the model against the installed build.** Read `general.architecture` from the downloaded file and compare it
   with what the installed llama-server supports (or with a minimum build per architecture), before starting. Replace
   the "stopped before it was ready" message with "this model probably needs a newer llama.cpp".
3. **Make the missing-digest llama.cpp install opt-in** (2.1), and keep the previous build in `bin/` so an update can
   be undone (2.5).
4. **Bring the update check to the terminal** (2.3), and say on macOS when Homebrew trails the newest release (2.2).
5. **Pin the revision** a model was downloaded at (1.5) and show it. Offer a "trusted makers only" mode for the radar
   and barometer, using one list instead of two (1.2, 1.3).
6. **Walk the process tree and list Unix sockets** in the watch (3.3). Consider a kernel-side record for short
   connections where the OS offers one (3.2).
7. **Say it in the docs:** to test an untrusted model, run it on an isolated or offline machine, or in a VM.

## Unchecked

Live behaviour of Hugging Face and GitHub (no network); whether upstream publishes asset digests today; how `lsof`,
`ss` and `netstat` list Unix and UDP sockets on each OS version; whether llama-server fetches URLs passed to `--lora`,
`--mmproj` or `--chat-template-file`, or enforces `--offline`; how `serve.ps1` resolves settings; `bench.py` speed
estimates; whether tests cover the child-process and Unix-socket gaps (`tests/test_source_audit.py` was not read).
