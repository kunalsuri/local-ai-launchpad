# Architecture and performance audit, 2026-12-10

An audit of `utils/` (the runtime), `ui/` and `scripts/` for structure and speed, with a plan to act on it. Security
findings are in [security-audit.md](security-audit.md); this page is about how the code is put together and where it
spends time.

**How to read the evidence.** Every finding says how it was established:

- *read*: from the source at commit `d9f3948`, with the file and function named;
- *measured*: timed on this audit's machine (Linux container, Python 3, local disk). Windows and macOS were **not**
  measured; where a cost is likely to differ there, the finding says so and does not guess a number;
- *unverified*: a belief that was not checked. Nothing in the plan depends on one without saying so.

## 1. What to keep

These are sound decisions; the plan builds on them and changes none of them.

- **Standard library only, no build step.** It keeps the tool installable anywhere Python 3.10 runs. The cost (no
  connection pooling, no async) is real but small for a single-user localhost tool.
- **Seams for tests are already in the right places.** `detect_tools.Probe` (a whole fake computer),
  `chat_server.ChatServer(find_server=..., run=..., which=...)`, `guard.Guard(run=..., which=...)` and
  `llama_install.Installer(**callbacks)` take their side effects as arguments. Most refactors below reuse this
  pattern rather than invent a new one.
- **Network egress is already meant to go through one door.** `hf_radar.py` and `barometer.py` open no connection
  themselves (`tests/test_source_audit.py` checks this). The problem (A1) is only that the door is `model_setup.py`.
- **The security posture of the setup server** (loopback bind, Host and Origin checks, per-run token, per-response
  CSP nonce, offer ids instead of file names). The plan keeps every check byte-for-byte; A4 only moves where they are
  declared.
- **`ui/_shared/` plus `tools/ui_sync.py`.** Copying shared CSS/JS into single-file pages is a reasonable answer to
  "pages are also served by `llama-server --path`, which serves one folder". Not worth replacing.

## 2. Findings

Ranked within each group by expected benefit over cost.

### 2.1 Performance

#### P1. The Guard page re-verifies the whole log every 2 seconds, and the log never stops growing (high)

- *Read.* `ui/guard/index.html` polls `GET /api/guard` every `POLL_MS = 2000`. `ui_server.App.guard_status()` calls
  `guard.verify_log()`, which reads the entire file and, per line, parses JSON, re-serialises it and hashes it. Nothing
  in `guard.py` rotates or caps the log (`grep` for rotate/truncate/size limits finds none; fixed by P1c, section 5).
- *Measured* (synthetic request lines, `guard.Guard.record`):

  | Log lines | Size | `verify_log` per call |
  | ---: | ---: | ---: |
  | 1,000 | 0.3 MB | 12 ms |
  | 10,000 | 3.2 MB | 107 ms |
  | 50,000 | 15.8 MB | 464 ms |

  So about 9 µs per line, linear. At 50k lines an open Guard page costs about 23 % of a core, and that work holds the
  GIL, which the audit proxy's streaming threads in the same process also need. With `LP_GUARD_LOG_CONTENT=1` each
  line is larger and the cost per line goes up. How many lines a week of agent use writes was not measured.
- **Recommendation.** (a) Verify incrementally: cache `(file identity, byte offset, line count, last hash)` and on
  each poll verify only the appended bytes. If the file shrank, or its identity (`st_ino`, `st_dev`) changed, start
  over from the beginning. (b) Run a full verification on page load, on **Check now** and on export, so an edit in the
  middle of the file is still caught at those points. Between them, the poll only proves that appended lines extend
  the chain; this trade-off must be written in `LOG_LIMIT`'s text. (c) Rotate at a size cap: the new file's first
  line records the previous file's last hash, so the chain carries across files.

#### P2. Hugging Face requests run one after another (high for `/api/more`, medium elsewhere)

- *Read.* `model_setup.discover_check` makes up to `max_lookups=30` sequential `http_json` calls, and
  `ui_server.App.more()` runs it inside the HTTP request, so the page waits for all of them. `hf_radar.sync_radar`
  fetches up to 30 repo details in sequence. `barometer._refresh` spends its request budget in sequence. Each call
  is a fresh `urllib` connection: a new TCP and TLS handshake every time.
- *Not measured* (it needs the network, and this container's proxy would distort timings). The expected gain is
  roughly the concurrency factor for latency, because the work is waiting on I/O.
- **Recommendation.** One `fetch_many(urls, workers=4)` helper in the egress module (A1), built on `threading` (or
  `concurrent.futures`, a deliberate addition to the audit's stdlib allowlist). Results return in input order, so
  rankings stay deterministic, and the barometer's request budget is still counted. *Unverified:* Hugging Face's rate
  limit for anonymous API calls. Keep the concurrency at 4 or less, and keep the existing graceful `None` path.

#### P3. The same checksum list is fetched N+1 times per split download (medium)

- *Read.* `files_without_checksum(repo, files)` fetches `/api/models/REPO?blobs=true` once, then `download()` calls
  `published_sha256` → `published_hashes`, the same URL, once more **per part**. `find_projector` fetches it again for
  image support.
- **Recommendation.** Fetch the hashes once per download job and pass them in: `download(..., hashes=...)`. This
  falls out of A2 for free.

#### P4. `llama-server --version` runs as a subprocess on every `/api/llama` poll (medium)

- *Read.* `App.llama_info()` calls `llama_install.server_version([found])` (`subprocess.run`, 60 s timeout) every time.
  The setup page polls `/api/llama` every 700 ms during an install. `/api/state`, requested on every page load (all
  three pages), calls it as well. A GPU build may load its backends to print the version; that start-up cost was
  not measured.
- **Recommendation.** Cache the result keyed by `(path, st_mtime_ns, st_size)` of the binary. An install changes the
  file, so the cache invalidates itself; `_after_install` may also clear it explicitly.

#### P5. A download re-reads the whole file to hash it, and rewrites the state file every MiB (low to medium)

- *Read.* `model_setup.download()` streams to `.part`, then `sha256_file(part)` reads the whole file again. Its progress
  callback (`ui_server.App._install.on_chunk`, `hf_radar.download_model_cli`) calls `state_update` per 1 MiB chunk,
  and each call reads, rewrites and renames the whole state file.
- *Measured.* `state_update` costs 271 µs, so about 1.4 s across a 5 GB download (5,000 chunks): small on Linux. On
  Windows, `os.replace` contends with readers (`write_atomic` retries it) and antivirus scans each new file; that cost
  is *unmeasured* and may be much larger. The second full read of a 5 GB file costs a few seconds of disk at the
  end of every download (*not measured* here).
- **Recommendation.** Hash while streaming (when resuming, hash the existing `.part` once first), and throttle the
  state write to at most one every 0.5 s. `ui_server.App.snapshot()` reads the state file seven times per poll:
  read it once with a `state_all()`.

### 2.2 Structure

#### A1. `model_setup.py` is a hidden service layer (high)

- *Read.* One 1,286-line module holds the HTTP client and redirect policy, the state store, terminal styling, fit
  and speed estimates, catalog and recommendations, downloads and checksums, the benchmark, per-model profiles and
  three CLI flows. `barometer`, `hf_radar`, `guard_run` and `model_info` import it for HTTP or state, and
  `ui_server.App` receives the module itself as `ms` and calls about 30 of its functions.
- **Why it matters.** Any feature that needs "an HTTP GET" or "a saved setting" imports the whole CLI wizard. And
  the security audit has to describe the egress door as "exactly 3 `urlopen(` in `model_setup.py`".
- **Recommendation.** Extract, behaviour-neutral, with re-exports left in `model_setup` so callers and tests keep
  working during the move:
  - `state.py`: `state_path`, `get`, `set`, `update`, `get_int`, `all`, and the lock;
  - `hub.py`: the **only** module that opens connections to Hugging Face, Ollama or GitHub listings.
    `urlopen` with HTTPS-only redirects, `http_get`/`http_json`/`http_text`/`http_open`, `hf_name_ok`,
    `hf_resolve_url`, `hashes_of`, `published_hashes`, and later `fetch_many` (P2);
  - `downloads.py`: see A2.

  The audit then gets simpler and stronger: "only `hub.py` (and `llama_install.py`'s GitHub-only opener) may open a
  connection".

#### A2. Four copies of "download a model" (high)

- *Read.* The sequence "checksum gate → each part (skip if present) → record installed → speed test → state flags" is
  written out in `ui_server.App._install`, `hf_radar.download_model_cli`, `model_setup.check_updates` and
  `model_setup.install_discovered` (`model_setup.pick_and_install` has a fifth, single-file variant). They differ in
  small ways: only two set `dl_active`, and only the page can cancel. Failure reasons travel back through a
  module-global, `model_setup.last_download_error` (15 uses), which is a return value carried by global state.
- **Recommendation.** One `downloads.run(offer, *, progress, cancelled, hashes=None) -> Result(path(s), error_code)`
  that owns the gate, the parts loop, the throttled state writes (P5), hash-while-streaming (P5) and fetching the
  hashes once (P3). The page and the three CLI flows become thin callers with their own progress output. Keep
  `last_download_error` as a compatibility shim until the callers move, then delete it.

#### A3. `ui_server.App` is a 1,079-line class with 76 methods and six home-grown job runners (high)

- *Read.* Downloads, image-support downloads, the Open WebUI install, comparisons, the llama.cpp installer and the
  barometer refresh each keep their own `{state: ...}` dict, lock usage and thread start. Mutual exclusion is
  re-checked by hand in each handler: "chat busy / install busy / comparing / downloading" appears in `chat_start`,
  `router_start`, `compare_start`, `llama_install`, `vision_get`, `start_install` and `_delete_busy`, each with its
  own subset. `self.__dict__.setdefault(...)` creates attributes lazily in 8 places (`vision_job`, `_described`,
  `_projectors`, `_router_preset`), which hides state from `__init__`.
- **Recommendation.**
  1. A small `Job` class (state dict, lock, thread, cancel event, `snapshot()`) used by every background task.
  2. **One conflict table**: `CONFLICTS = {"chat": {"install", "compare"}, "install": {"chat", "compare"}, ...}`
     and `why_busy(action) -> str`. The rules become one piece of data that a matrix test can enumerate, instead
     of seven hand-written subsets that can drift apart.
  3. Split `App` into controllers composed by a thin `App`: downloads, chat and router, guard, models and delete,
     Open WebUI, radar and barometer. Each controller is constructed with the same injected seams as today.
  4. Declare every attribute in `__init__`.

#### A4. Routing is two 100-line `if` chains, and which GETs need the token is a separate list (medium)

- *Read.* `make_handler.do_GET` / `do_POST` dispatch by `if url.path == ...` (40 routes). Which GETs have side effects
  (network, cache writes) and therefore need `X-LP-Token` is a separate condition at the top of `do_GET`. A new
  side-effecting GET added to the chain but not to that condition is open to any web page that can make a browser
  send a GET, for example with `<img src>`.
- **Recommendation.** A route table: `{("GET", "/api/more"): Route(handler, token=True), ...}`. Leave the
  Host, Origin, token and body-first rules exactly as they are, applied once from the table. A harness test then
  checks that every route declares `token=` explicitly, and that no route both writes and opts out.

#### A5. Layering runs both ways (medium)

- *Read.* `hf_radar.py` imports `ui_server` (for its `--ui` entry point), and `model_setup.py` imports it lazily too:
  domain modules depend on the HTTP layer. Domain modules also import `model_setup` (A1).
- **Recommendation.** Target layers, enforced by a new harness test that parses imports:
  `foundation` (hardware, gguf, state, hub) → `domain` (hf_discover, hf_radar, barometer, model_info,
  local_models, router, downloads, llama_install, chat_server, guard, openwebui, clients, detect_tools) → `app`
  (ui_server, model_setup CLI, guard_run, compare CLI). `--ui` entry points move to `app` code. Lazy imports count
  as imports.

#### A6. The `EXTRA_ARGS` policy is written three times, and only the allowlist is compared (medium)

- *Read.* The download-flag refusal and the `--host` rule exist in `chat_server.py` (regex), `serve.sh` (`case`
  globs) and `serve.ps1` (regex). `test_harness` compares the allowlists, and checks that certain substrings appear.
  The patterns are not identical: the Bash glob `--fim-qwen-*-default` matches more than Python's
  `fim-qwen-[0-9.]+b`. Today the difference errs towards refusing more, but nothing would catch a drift in the
  other direction.
- **Recommendation.** Now: a behavioural conformance test that runs one corpus of flags through all three
  implementations and requires identical verdicts (PowerShell where available, skipped with a reason otherwise).
  **A decision for the maintainer:** Python is already a requirement, so the scripts could delegate the check to
  `python utils/chat_server.py --check-extra` and drop two copies. That changes what runs when Python is missing.

#### A7. The security audit is tied to file names and call counts (low now, enables everything above)

- *Read.* `tests/test_source_audit.py` asserts, for example, exactly 3 `urlopen(` in `model_setup.py` and exactly 2
  `model_setup.http_json(` in `hf_radar.py`. These are good invariants, but each module move must edit them in
  step.
- **Recommendation.** Do **not** loosen it. Each extraction in A1/A2 updates the audit in the same change, moving
  the invariant with the code: "exactly N `urlopen(` in `hub.py`". A later, optional step: a declarative capability
  manifest (module → hosts, writes, programs), run *alongside* the current checks before any check is retired.

### 2.3 Deliberately not recommended

- **Server-sent events or WebSockets instead of polling.** Polling localhost is cheap. Pushing updates would need
  a long-lived thread per open page and a new failure mode, for little gain.
- **asyncio or a framework.** `ThreadingHTTPServer` is adequate for one user. A rewrite would put the security
  checks at risk for no measured benefit.
- **Parallel downloads of a split model's parts.** The gain is bounded by bandwidth, and it makes resume and
  progress more complex.
- **A UI build step.** See section 1.

## 3. Plan

Opus does the audit, the briefs and the review. Sonnet and Haiku write the code. Each work package is a
self-contained brief: the files to touch, the behaviour to keep, the failing test to write first (AGENTS.md rule 1,
`.claude/skills/test-first`) and the acceptance checks. After each package, before it is committed:

1. Opus reads the full diff against the brief and this audit.
2. `python tests/run.py --quiet` on the full suite, plus `--repeat 3` for packages that touch threads.
3. Personas `--as mac|mac-intel|linux|linux-arm`, and `--cov --min 85`.
4. Packages that move code edit `tests/test_source_audit.py` in the same commit, and the old invariant must be seen
   failing against the moved code before it is updated.

Real macOS, Windows and Chromium are covered only by CI after a push (rule 11). The plan says so, not "done".

**Baseline before any change** (commit `d9f3948`, this audit's Linux container): `python tests/run.py --quiet` passes
1,156 test runs in 4 min 54 s, with the Chromium checks included. Every package must keep that suite green and
must not add measurably to its time.

| Wave | Package | Model | Depends on | Risk |
| --- | --- | --- | --- | --- |
| 1 | P4 cache `llama-server --version` by file identity | Haiku | – | low |
| 1 | P5a throttle state writes; `state_all()` for `snapshot()` | Haiku | – | low |
| 1 | P1 incremental `verify_log`, full check on load / Check now / export | Sonnet | – | medium: tamper-evidence wording |
| 2 | A1a extract `state.py` (re-exports in `model_setup`) | Sonnet | wave 1 | low |
| 2 | A1b extract `hub.py`; move audit invariants with it | Sonnet | A1a | medium: audit edits |
| 3 | A2 `downloads.run()` with P3 and P5b inside; migrate 4 callers | Sonnet | A1b | medium |
| 4 | A3 `Job` + conflict table + controllers; A4 route table | Sonnet | A2 | medium: largest diff |
| 4 | P2 `hub.fetch_many` for discover / radar / barometer | Sonnet | A1b | low to medium |
| 5 | A5 import-layer test; move `--ui` entry points | Haiku | A1–A3 | low |
| 5 | A6 three-way `EXTRA_ARGS` conformance test | Sonnet | – | low |
| 6 | P1c log rotation with chain continuity | Sonnet | P1 | medium |
| later | A7 capability manifest beside the current audit | Sonnet | all | medium |

Packages in the same wave with no dependency between them can run in parallel, each in its own git worktree.

## 4. Open questions for the maintainer

1. A6: may the serve scripts require Python for the `EXTRA_ARGS` check (one implementation), or must they keep
   working without it (three implementations plus a conformance test)?
2. ~~P1: is "appended lines are verified on every poll; the whole file on load, Check now and export" acceptable as
   the Guard page's promise?~~ Settled by the design that shipped (section 5): every poll still hashes the whole
   checked prefix, so an edit anywhere is found on the very next poll. The promise is unchanged.
3. ~~P1c: what size cap for the guard log, and how many rotated files to keep?~~ Settled by the maintainer: cap
   16 MB, keep 3 rotated files (`guard.LOG_MAX_BYTES`, `guard.LOG_KEEP`); shipped as P1c (section 5).
4. ~~`test_a_two_megabyte_line_is_scanned_in_about_two_seconds` does not detect the regression its `scan()` comment
   names: with `LINE_MAX` raised so the whole 2 MB line is one window, the test still passes (8.5 s here), because
   the current rules are bounded and stay linear without windows. It does catch a rule that is slow in itself.
   Should a test pin the windowing directly (e.g. no `rx.search` call ever spans more than `LINE_MAX +
   LINE_OVERLAP`)?~~ Settled: yes. `TestRules.test_scan_never_gives_a_rule_more_than_one_window_and_covers_the_whole_text`
   (commit 45579f6) spies on every rule's `rx.search`. Seen failing with `scan()` set to one window; it also checks that
   the windows cover the text and that the findings equal those of scanning in one piece.

## 5. Part 1 results (performance, P1–P5a)

Shipped on PR #4 ahead of the structural waves: P2 and P3 went in before A1/A2 rather than inside them, as small
helpers in `model_setup` (`fetch_many`, `hash_session`) that A1b/A2 can move unchanged.

| Item | What changed | Evidence |
| --- | --- | --- |
| P1 | `guard.LogVerifier`: every poll hashes the already-checked prefix once (SHA-256) and parses only new lines; the checkpoint advances only after a fully good check. `verify_log` and the verifier share `_check_line`. | 50k lines (15.9 MB), this container: `verify_log` 516 ms; verifier first call 475 ms, unchanged log 22 ms, +5 lines 16 ms. Differential fuzz: 24,785 checks over 500 seeds, identical answers to `verify_log`. |
| P2 | `model_setup.fetch_many`: up to `HUB_WORKERS = 4` threads, results in input order, the lowest-index error re-raised after every thread joins; sequential when workers ≤ 1. Used by discover, radar sync and barometer (`_Hub.get_many` keeps the request budget and counters exact). | Equivalence tests with `HUB_WORKERS = 1`; 1,500 randomized runs (order, errors, `on_done`, peak concurrency ≤ workers, no live threads after return). Wall-clock gain on the real Hub not measured. |
| P3 | `hash_session`: one checksum-list fetch per download job, per thread, nestable. | `TestOneChecksumLookupPerJob`. |
| P4 | `llama-server --version` cached by (callable, path, dev, inode, size, mtime_ns); only successful answers are cached; an install clears it; the cache is read once (no race with that clear). | `TestLlamaVersionCache` (7 tests). |
| P5a | Progress writes throttled to one per 0.5 s (`Every`), with an exact write at each part boundary and at the end; `snapshot()` reads the state file once (`state_all`). | Throttle and part-exact tests in `test_ui_server` and `test_hf_radar`. At 271 µs a write, the saving is ≤ 1.4 s per 5 GB on Linux (derived, not measured end to end). |

Bugs found in review and fixed, each with a test seen failing first:

- A guard-log line nested too deep for `json.loads` (`"[" * 100000`) raised `RecursionError` out of `verify_log`
  and crashed the Guard page (pre-existing). Swept at every nesting depth around the parser's limit on Python
  3.11–3.13: no exception escapes and `verify_log` and `LogVerifier` agree.
- `write_atomic` retried `os.replace` ten times with no wait, so on Windows a target held for a millisecond failed
  the write (`PermissionError`). Pre-existing: the same test was red on `main` at `d9f3948`. It now backs off
  1 ms → 50 ms, under 0.8 s in all.
- The 2 MB guard-scan timing test failed on a busy macOS runner (3.3 s and 4.1 s against 2.64 s, scanner
  unchanged). Each timing is now the best of up to three, stopping early under the limit or at more than three
  times over it. Checked with injected delays: clean passes in one try; a first-run burst passes on the second; slow
  on every run fails after three; a runaway fails after one.

### P1c: the guard log is rotated, and the chain carries across the files

| Item | What changed | Evidence |
| --- | --- | --- |
| P1c | A write that would take `.launchpad-guard.log` past `LOG_MAX_BYTES` (16 MB) goes into a new file. The full file becomes `.1` (older ones `.2`, `.3`; the one past `LOG_KEEP` = 3 is deleted). The new file's first line is a `rotate` entry whose `prev` is the full file's last hash and whose `continues` names it. `verify_log` accepts such a first line (and rejects what it rejected before); `verify_chain(path)` checks every kept file and each rotation entry against the file before it, and says plainly when the oldest kept file continues one that was deleted; `export_text()` returns all kept files, oldest first, as one chain; `LogVerifier` follows a file replaced by rotation. | See the tests and measurements below. |

- **Concurrent writers.** The lock is still `flock` / `msvcrt.locking` on the log. After taking it a writer compares its open
  file with the file at the log's path (`st_dev`, `st_ino`) and reopens if it was rotated away while it waited, so no
  line goes to a rotated file. On macOS and Linux the new file is written whole under a temporary name and locked, the
  full file gets a second name by hard link, and the new file takes the log's name with one `os.replace`: there is no
  moment with no file at the log's path. The new file stays locked by the rotating writer until the older files have
  been renamed (`.2` to `.3` and so on, then the full file to `.1`), so a second rotation cannot overlap the first. No
  rotation starts before the file is half full (a line longer than the cap cannot rotate on every write). A rotation
  that was interrupted (its temporary name `.rotating` is left) is finished by the next writer before it rotates.
- **Windows.** A file that any process has open cannot be renamed, and that includes the writer's own handle. The
  Windows variant therefore closes its handle (giving up the lock), renames, and reads the last hash from the renamed
  file; if another process has the log open the rename is refused (`PermissionError`), the line is appended to the full
  log, the page says the log is over its limit (`log_error`), and the next write tries again. **Not run on Windows.** The
  tests run this variant on Linux by switching `guard._RENAME_OPEN_FILES` off and inject the refusal by patching
  `guard._rename`; what Windows really does with an open file is from its documented behaviour, not from a run. CI runs
  the suite on Windows after a push (rule 11).
- **A bug found by stress, fixed.** The first version gave the new file its name and only then renamed the older files.
  In one of eight runs of four processes writing 120 lines each (cap 4 KB), writers filled the new file and rotated it
  while the first writer was still renaming: the shared temporary name was deleted, a whole file was lost (460 of 480
  lines present, `verify_chain` broke between two files). The test
  `test_a_second_rotation_cannot_start_while_the_first_is_still_renaming_the_older_files` reproduces it
  deterministically (seen failing on that version) and the new file is now locked until the renames are done; after
  the fix, 61 runs of the same stress script (36 of them three at a time, under load) lost no line, and the suite's
  four-process test passed 3 repeats.
- **Tests** (all in `tests/test_guard.py`, each seen failing before the code existed; `TestRotation`, 26 tests):
  the cap and `LOG_KEEP`; the rotation entry's `prev`, `continues` and no line lost; `verify_log` accepts a leading
  rotation entry and still rejects an edited line, a line removed from the middle, a first line that is not a rotation
  entry but has a `prev`, and a forged rotation entry anywhere but first; `verify_chain` finds an edited, shortened,
  extended, removed or swapped older file; the verifier follows rotation (and the 30-seed differential fuzz now includes
  rotation, forged rotation entries and changed older files); two `Guard` objects interleaving across rotations; a
  writer that waited for the lock while the log was rotated (seen failing with the inode check removed: its line went into
  `.1`); four processes writing 480 lines across rotations; the refused rename (both variants); export as one chain.
- **Measured** (this audit's Linux container, 100-character events, default 16 MB cap): 241,926 lines written across five
  rotations, each file under the cap (16,776,897 to 16,777,183 bytes); a write costs 309 µs on average; the writes that
  rotated took 0.8, 0.9, 1.6, 13.2 and 13.6 ms; `verify_chain` over the three full files plus the current one took
  about 1.5 s; `export_text()` of 48 MB took 0.36 s. The Guard page's poll still reads only the current file.
- **Source audit.** `tests/test_source_audit.py` forbade `unlink` and `os.replace` in `guard.py`; it failed on the new code
  and was updated in the same commit to count each rename and delete and name its arguments (only the log's own files).
- **Review follow-up (third commit).**
  - *Rotation lock.* All rotation work (including finishing an interrupted `.rotating`) runs under a lock file beside the
    log (`.launchpad-guard.log.lock`, never renamed or deleted, mode 0600, git-ignored). Lock order is always rotation
    lock, then a log lock: a writer that finds the log full closes it before asking for the rotation lock, then
    reopens the log and checks again that it is still full, so nobody holding a log lock ever waits for the rotation
    lock. This closes the Windows-variant overlap (the log's own lock is given up before the rename). Seen failing
    first: `test_a_second_rotator_waits_for_the_rotation_lock_even_when_the_first_gave_up_the_log_lock`. A writer that
    creates an empty log while `.rotating` exists now waits for the rotation to finish instead of starting an
    unchained file (red first: `test_a_writer_that_creates_the_log_while_it_is_renamed_away_...`; without it 13 of 36
    stress runs of the closed variant ended with a reported chain break, never a lost line).
  - *No hard links.* If `os.link` fails (FAT/exFAT, some network shares) rotation falls back to the close-and-rename
    variant instead of being refused every time (red first, with `os.link` raising `EPERM`).
  - *The page.* `guard_status(full=True)` (page load: `GET /api/guard?full=1`; Check now: `POST /api/guard/check`) runs
    `verify_chain`; the 2 s poll stays on the cheap current-file `LogVerifier` and carries the last full answer as
    `log_check.chain`. The page shows "Across all the files" (ok or broken) and the "older files were deleted" note as
    information (`tests/guard_harness.js`, `test_ui_server`).
  - *Stress*, this container, 4 processes x 120 lines, cap 4 KB, three runs at a time: default variant 36 of 36 runs
    and closed variant (`_RENAME_OPEN_FILES` off, on Linux) 36 of 36 runs with 480 of 480 lines and an unbroken chain.
- **Not done / limits.** `verify_chain` reads every kept file (about 1.5 s for four full files), so it runs on load and
  Check now, not on every poll. The deletion of the last lines or of an older file that was already past `LOG_KEEP`
  cannot be shown. Export holds all kept files in memory (at most 64 MB).

Not covered here: real Windows and macOS (CI only), and wall-clock gains of P2/P3 against the live Hub.

### A2 + P5b: one download job (`utils/downloads.py`)

| Item | What changed | Evidence |
| --- | --- | --- |
| A2 | `downloads.run(repo, files, progress=, cancelled=, track=, on_start=, file_wording=) -> Result(paths, error, file)` owns the name check, the checksum gate, the parts loop (present parts skipped), disk check, claim, fetch, size and checksum check, rename and the `dl_*` state. The page (`_install`, `vision_get`), the radar (`download_model_cli`) and `model_setup`'s three flows (`check_updates`, `install_discovered`, `pick_and_install`) are callers; each keeps its own progress output, resume text and speed test. `model_setup.last_download_error` is gone: 15 uses in `utils/` and 10 in `tests/` before, 0 after (`git grep`). `Style`/`err`/`say`/`human_size` moved down to `utils/term.py` so `downloads.py` can print the same stderr lines without importing `model_setup`. | `tests/test_downloads.py` (gate, present parts, order, cancel, throttle, state), `TestInstallFlows` in `tests/test_model_setup.py`; `test_only_downloads_fetches_model_files` and `test_downloads_is_a_domain_module_below_the_apps` in `tests/test_source_audit.py`. Layering checked by importing `downloads` in a fresh interpreter: no app or domain module is loaded. |
| P3 | One `hub.published_hashes` call per job, then each part's hash is passed down (no `hash_session` needed by the job). Nothing is asked when every part is already in `models/`. | `test_one_checksum_lookup_per_job_however_many_parts` (5 parts, 1 lookup), `test_nothing_to_download_asks_the_hub_nothing`, and per flow in `test_every_flow_asks_the_hub_for_checksums_once_per_job`. |
| P5b | `hub.fetch_file` returns the SHA-256 of the whole `.part`, computed while the bytes arrive. A resume hashes the bytes already there once, before the request; a server that ignores Range restarts the file and the hash together. `downloads.py` no longer reads a finished file (`sha256_file` deleted, no `hashlib` import). | `test_a_fresh_download_reads_nothing_back` and `test_a_resume_hashes_the_bytes_already_there_once_and_the_whole_file_matches` fail (seen red) when the checksum is taken by reading the finished file back; digest equals `sha256` of the file fresh, resumed and restarted in `tests/test_hub.py`. Wall-clock saving not measured: the old second read costs one extra pass over the file at the end of each download. |
| Bug | `check_updates` called the download for every part of a split model, parts already in `models/` included; `install_discovered` and the radar skipped them. With `run()` every caller skips present parts. | `test_check_updates_does_not_fetch_a_part_that_is_already_here`: seen failing on the code before the change (part 1 fetched again), passing after. |
| Behaviour | The three `model_setup` flows now write the `dl_*` state too (a download started in a terminal shows on the setup page, through "testing" to "done"), and a refused or failed run leaves `dl_state=error`, `dl_active=0`. | `test_a_terminal_install_writes_the_state_the_setup_page_shows`, `test_a_refused_terminal_install_leaves_state_error_and_says_why`; red before the change (`dl_state` stayed empty). |

Not covered: real Windows and macOS (CI only). `hub.hash_session`, `published_sha256` and `files_without_checksum` are no longer called by the job (kept, tested in `tests/test_hub.py`); removing them is a separate cleanup.

### The other structural packages (Part 2)

| Item | What changed | Evidence |
| --- | --- | --- |
| A1a | `utils/state.py` holds the state file (`path`, `all`, `get`, `set`, `update`, `get_int`, the lock); `model_setup` re-exports the old `state_*` names. barometer, hf_radar, guard_run and ui_server call `state.*`. | `tests/test_state.py`; `test_state_py_writes_the_state_file_only_through_write_atomic`. Two test patches that would have passed with no effect after the move now assert that the patched call happened. |
| A1b | `utils/hub.py` is the only module that opens a connection to Hugging Face or Ollama (3 `urlopen(`, https-only redirects, capped replies, `fetch_many`, the checksum lookups, `fetch_file`); `llama_install.py` keeps its GitHub-only opener. | `test_only_hub_and_llama_install_open_network_connections`: seen failing on the code before the move. Each moved invariant (3 `urlopen(`, `hub.http_json(` in hf_radar and barometer, the Ollama read) was seen failing against the moved code before it was updated. |
| A3 | `ui_server.Job` (state, lock, thread, cancel, `snapshot()`) for the model download, image-support download, Open WebUI install and barometer refresh; one `CONFLICTS` table and `App.why_busy(action)` replace seven hand-written busy checks; every attribute is declared in `__init__` (no `__dict__.setdefault`). Splitting `App` into controllers was not done. | `TestConflictMatrix` was written and passed against the code before the change (every busy job x 7 actions, exact 409 text), then left unchanged through the refactor; `--repeat 3` of `test_ui_server`. |
| A4 | `ui_server.ROUTES` declares every route with an explicit `token=` (`True`, `False` or a rule on the query: `/api/radar?sync=1`, `/api/model-info?refresh=1`, `/api/guard?full=1`); the Host, Origin, body-size and read-body-first checks are applied once. | Harness tests that every `Route(...)` names `token=` and that no state-changing route opts out; `TestRouteTable` walks every route with and without the token. A side-effecting GET still has to be marked `effects=True` by hand. |
| A5 | `TestImportLayers` parses every import (lazy ones too) and enforces foundation -> domain -> app with no cycles. `fit` moved into `hf_discover`; `utils/bench.py` took the speed test, estimates and hardware notes, so barometer and model_info import no app module. | The test listed 4 upward imports and 1 cycle before the fixes. One edge remains on a commented allowlist: hf_radar imports model_setup and ui_server for its `--ui` entry point, which radar.sh / radar.bat run. |
| A6 | `TestExtraArgsConformance` runs one corpus of about 240 cases through `chat_server.unsafe_extra`, the real `serve.sh` and the real `serve.ps1` (when PowerShell exists) and requires the same verdict. It found drift: Python and PowerShell missed some `-hf…` / preset spellings that bash refused, and bash missed the `-spec` presets; all three now refuse the union. | Red on 32 cases before the fixes. The PowerShell leg did not run here (no PowerShell in this container); Windows CI is its first run. |

Kept as they are and pinned by `TestConflictMatrix`, for the maintainer to decide: a chat, comparison, router or llama.cpp install may start while a model download runs; `start_install` ignores a download started in a terminal (only delete checks it); the router's "a chat server is already running" shows only after its plan check.

Not done: A3's split into controllers, and A7 (capability manifest).
