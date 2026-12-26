# A clean repository, ready for release 0.1.0

## Objective
The owner wants Launchpad clean and ready for release 0.1.0, with no new features. A review of commit 73b8f08 is done:
trust its facts here and check only the lines you change.

## User experience
A user installs current apps, cannot be driven by another account's setup page, and finds one version, a changelog and
a draft release. An agent starts in a cloud container with Python ready and one spec that says what is next.

## Scope
Six pull requests, one per session, in order. After each one: open a draft PR, read CI, update this spec, stop.

**Approved by the owner in chat on 2026-12-24**
- Delete the agent queue (`agent_*.py` in tools, `test_agent_*.py`, its guide), the starter file, the method page, the
  reports folder, and the local file organizer with its test and its text in `docs/reference.md`. Commit 73b8f08 keeps them.
- In `docs/dev/log.md`, turn links to deleted files into plain text. Change nothing else there.
- Allow `.claude/skills/` in `.gitignore` and in test_docs (CLAUDE_CONFIG), only for copies made from `.agents/skills/`.
- Fix B-10, with a new decision that supersedes that part of D-09.
- Rewrite the OCR engine's literal-text audit test (B-05), with equal or stronger checks.
- Move B-01 to B-04 to the roadmap. Split B-06. Close a row when its fix is merged.
- Delete the merged remote branches claude/apple-speed, claude/mac-cpu-meter, claude/memory-conflicts and
  claude/peaceful-gauss-x8upea.

**Not approved: ask first.** Merging, weakening a test, a new runtime package.

**Out of scope.** B-08, B-09, B-14, B-16, B-19 and B-24 (they need real machines, models or sources). No type checker,
new agents or new rules.

## Technical approach

**Roles.** Opus plans, writes briefs, reviews diffs, commits, pushes and opens the PR. It writes code only when an
implementer failed twice. Sonnet does code, tests and CI. Haiku does deletions, links, version text and docs. The owner
approves subagents. Always set `model`.

**Token rules**
1. One PR per session, then stop. This spec carries the state.
2. A brief has at most 250 words: goal, files it owns, facts, the `-k` tests, stop condition.
3. An implementer reads only its files. It does not commit, push, edit docs/dev/ or run the full suite. It reports in at
   most 10 lines: files changed, tests run, result, open problems. No code, diffs or logs.
4. At most 3 implementers in parallel, only when their files do not overlap.
5. For corrections, continue the same agent. Do not start a new one.
6. After two equal failures, stop retrying. Haiku goes to Sonnet, Sonnet goes to Opus.
7. Review with `git diff`, without lock files. Do not read whole files over 500 lines.
8. Send long output to a file and read only its end. Run the full suite once per PR.

**End of each session.** The pre-push skill. Opus is the fresh reviewer, because it did not write the code. Report in
Simple Technical English, at most 15 lines: result, checks not run, decisions for the owner, tokens per subagent.

**PR 1, clean up and Open WebUI.** The deletions. `parse_reply`, `parse_stream` and `local_models.delete` leave the
program (only tests used them). `send_trace.py` moves to the MLflow recipe. Open WebUI 0.14.0 to 0.14.3: 54 unique
advisories become 22. The audit job reports newer app versions, because Dependabot does not read `.lock` files.

**App updates (added by the owner in chat on 2026-12-24, own PR after PR 1).** The user is told when an installed app is
older than its recipe, on every visit of the page, and can update it. The check reads files on the computer. It never
offers the newest PyPI version, because the lock and the security claims are checked per version; CI tells the
maintainer about new ones every Monday. MLflow 3.18.1 to 3.19.0.

**PR 2, agent setup and a real llama-server test**
- SessionStart hook: when `CLAUDE_CODE_REMOTE` is "true", run the bootstrap. Allow
  `.venv/bin/python launchpad/tests/run.py` in `.claude/settings.json`.
- Generate `.claude/skills/` from `.agents/skills/`, with a drift test like the one for `ui_sync.py`. No symbolic links.
- Start llama-server through the program's own code, send one chat through the Guard, stop it. Model:
  ggml-org/test-model-stories260K, stories260K-f32.gguf, 1185376 bytes, SHA-256
  270cba1bd5109f42d03350f60406024560464db173c0e387d91f0426d3bd256d. Download it in CI. Do not commit it: its page shows
  no licence.
- On PRs: a pinned llama.cpp build, as a step in an existing `ci.yml` job (a new job needs a new ruleset). Weekly: the
  latest stable build, in a separate workflow file. Extend the action-pin tests to that file. If the container cannot
  download llama.cpp, test it in CI and say so.

**PR 3, the setup page token (B-10, security)**
- `GET /api/state` gives the page token to every account on the computer. Opus plans the design first. Pattern: a
  one-time code opens the browser, then the page gets a session. Other users must not see the code in the process list.
- Must still work: page reload, a second start that finds a running server, `--no-browser` (print the link), all pages in
  `launchpad/ui/`. Cover the guarded address and the log export named in B-10, or give the owner the choices.
- Before the push, one fresh Opus subagent reviews security, with only the diff and this spec.
- **Design.** The token header `X-LP-Token` stays. What changes is how a page gets the token.
  1. A code is `NONCE.MAC`. NONCE is random (at least 128 bits), MAC is HMAC-SHA256 of `open:PORT:NONCE` with the
     launch secret of the running server. A second start reads that secret from its private record, so it can make a
     code too. The server keeps the used nonces and refuses a second use. The launch secret now also exists for port 0.
  2. `GET /api/session` with the code in the header `X-LP-Code` answers `{"token": ...}` once, else 403. The header keeps
     web pages of other sites out (no CORS). The code is never read from the request's address.
  3. The terminal prints the link `http://127.0.0.1:PORT/?code=CODE#HASH`. A page opened with it asks for the token,
     removes the code from the address bar and keeps the token in `localStorage`. Not a cookie: every port of 127.0.0.1
     gets the same cookies, so a cookie would reach other programs.
  4. The browser is not started with the link, because its command line is public. It is started with the `file://`
     address of a new file that only the user can read (mode 0600 from its creation), with its own code, which sends
     the browser on. The file is in the home folder and not hidden: a snap browser (Firefox on Ubuntu) cannot read
     hidden folders. The server deletes it when the code is used and when it stops. If the file cannot be written, the
     terminal says so and the printed link still works.
  5. Every `/api/` GET needs the token, except `/api/instance` and `/api/session`. The page files stay open: they hold
     no data. The log export is fetched with the token and saved from the page.
  6. `api()` in `core.js` waits for the token. On 403 it reads `localStorage` again and tries once more (another tab may
     have a new token). After that every page shows one notice: open the link from the terminal, or start Launchpad again.
  7. The guarded address keeps asking for no key (the owner chose this on 2026-12-25). The guide says what that means.
  8. Known limit, written in the guide: another account that holds the port while Launchpad is stopped can leave a
     service worker or a cached page in the user's browser, and take the token later. A new address for each start would
     close it; that changes how the page is opened, so it is a proposal for the owner.

**PR 4, reliability**
- B-23: no two models in memory. Cover `serve`, `compare.py` and `launchpad setup --test`.
- B-17: do not rate IQ2 files, or files at 97 to 99 percent of the memory budget, as "ok". Propose the limits, with
  results before and after from the test fixtures.
- B-07: remove the timing and port races. Do not raise time limits. PR 1 added `fakes.free_port()`; tests that use
  `chat_server.free_port()` (setup server, whisper, OCR, transcribe) still have the race, and so has the program.
- B-12: log GET requests at the guarded address, with a limit per path.
- B-06: fix the small parts. Leave the rest as separate rows.

**PR 5, structure, no change in behaviour, in sequence**
- `ui_server.py`: split class App by topic (speech and OCR, models, chat, Guard). Tests stay unchanged, except imports.
- One shared host for `ocr_engine.py` and `transcribe_engine.py` (they share about 70 percent of their lines).
- A wiki page for ui_server. Measure coverage of child processes, then test the real gaps in `serve.py` (62 percent).

**PR 6, release 0.1.0**
- One source for the version, a `--version` option, a changelog, a short release checklist, "Supported versions" in
  `SECURITY.md`. README screenshots with `capture.py`, if it runs. A draft release: the owner publishes it.

**Rollback.** Revert the PR. Each one stands alone.

## Acceptance criteria
A test that does not exist yet has the name its PR must give it. Never name a test here that passes before the work:
`wiki.py spec --write` would tick it.

PR 1
- [x] No page links to a deleted file (test: test_docs.TestLinks.test_every_relative_link_and_anchor_resolves)
- [x] The layout map names every file and no deleted one (test: test_docs.TestAgentGuide.test_every_path_in_the_layout_tree_exists_or_says_it_is_git_ignored)
- [x] The shipped Open WebUI recipe is 0.14.3 and keeps its contract (test: test_external_apps.TestRecipeContract.test_the_shipped_open_webui_recipe_keeps_the_contract)
- [x] Deleting models through the one remaining function keeps every check (test: test_local_models.TestDelete)
- [x] The audit job names an app with a newer version, and a failed lookup is said, not hidden (test: test_app_updates)

App updates
- [x] An older installed app is named with both versions, on the page and in the terminal (test: test_external_apps.TestUpdates)
- [x] An update is refused while the app's port is in use (test: test_external_apps.TestRunner.test_an_update_is_refused_while_the_apps_port_is_in_use)

PR 2
- [x] In a cloud session the start hook prepares Python; elsewhere it does nothing (test: test_harness.TestCloudSessionStart)
- [x] `.claude/skills/` equals `.agents/skills/` (test: test_harness.TestSkillsSync)
- [x] A real llama-server starts, answers one chat through the Guard and stops (test: test_real_llama_server)
- [x] Each workflow file pins its actions (test: test_harness.TestWorkflowPins)

PR 3
- [x] Another account's request to `/api/state` gets no token (test: test_ui_server.TestPageSession.test_state_gives_no_token)
- [x] A one-time code works once, and never appears in a command line (test: test_ui_server.TestPageSession.test_the_code_works_once_and_is_not_in_a_command_line)
- [x] Reload, a second start, `--no-browser` and every page still work (test: test_ui_server.TestPageSession.test_every_way_in)

PR 4
- [x] `serve`, `compare.py` and `setup --test` refuse a second model (test: test_serve.TestOneModelInMemory)
- [x] An IQ2 file or a file at 97 percent of the budget is not "ok" (test: test_hf_discover.TestTightFits)
- [x] The engine start has no gap between finding a port and using it (test: test_ocr_engine.TestPortHandover)
- [x] GET requests at the guarded address are logged, within a limit per path (test: test_guard.TestGetLog)

PR 5
- [x] The two engines use one host, and the audit still checks it (test: test_source_audit.TestSharedEngineHost)
- [x] No topic of the setup server is over the size limit the PR sets, and the old tests pass (test: test_ui_server.TestTopicModules)

PR 6
- [x] `--version` prints the one version, and the changelog names it (test: test_release.TestVersion)

## Progress
- [2026-12-24] PR 1 is ready on claude/serene-newton-6zciyj. Open WebUI 0.14.3 was installed and started on Linux with a
  fake model: health, login and the model list work. Not tried: Windows, macOS, a document upload. The ruleset list is
  empty, so `loop-evidence.md` stays. Next: the owner merges PR 1, then PR 2.
- [2026-12-24] PR 1 is merged (PR 57), CI on main is green. App updates are ready in their own PR: a real update of Open
  WebUI and of MLflow on Linux kept the data. Next: PR 2.
- [2026-12-25] App updates are merged (PR 59). PR 2 is written on claude/project-thread-2mcmbe. The start hook built
  Python in an empty copy of the project in a cloud container. The container cannot download llama.cpp (HTTP 403), so
  only CI runs the real llama-server. In CI (PR 60, commit 0ca3871) build b13368 answered one chat through the Guard and stopped; all 12 jobs
  passed. Not run: the weekly workflow (GitHub offers it only after the merge). Next: the owner merges PR 60, then PR 3.
- [2026-12-25] The owner asked for the remaining PRs in parallel. PR 6 is ready on claude/project-thread-jdpfd3, without the
  draft release: that waits for PRs 3 to 5, and their entries must first go into `CHANGELOG.md`. capture.py ran with a real
  llama-server (b13368 now downloads in the container): the `views` scene works, the `setup` scene stops at llama.cpp's
  chat page, so the README shows one picture. Next: the owner merges PR 6; the draft release comes after PR 5.
- [2026-12-25] PR 3 is written on claude/project-thread-6z066u, while PR 4 and PR 6 run in other threads (the owner asked
  for this in chat). A real Chromium on Linux passed: link through a file, reload, all pages, log export, second start,
  second browser, restart. A fresh reviewer tried the attacks: one limit stays (design, point 8). Not tried: Windows,
  macOS, Firefox, Safari, a snap browser, a real second account. Next: the owner merges PR 3; PR 5 needs PR 3 and PR 4.
- [2026-12-25] PR 4 is ready on claude/project-thread-isbtxr. Limits proposed to the owner: above 95 percent of the memory
  budget, and IQ1 and IQ2 files, are "Tight fit". A GET path gets one log line in 10 minutes. B-06: only the chat link of a
  speech-only model is fixed. Still possible: the setup page's chat starts beside a `serve`. PR 3 is merged (PR 62).
  Next: the owner merges PR 4 (PR 63), then PR 5.
- [2026-12-25] PR 5 is written on claude/project-thread-p69rbd. Size limits: 600 lines for a topic, 1100 for
  `ui_server.py`. Moved code is unchanged: compared by syntax tree. `serve.py`, tests of serve and the runner only: 73 percent
  with child processes counted, 99 percent after the new tests. Next: the owner merges PR 5, then the draft release.
- [2026-12-26] PRs 3 to 5 are merged (PRs 62 to 64), CI on main is green. `CHANGELOG.md` has their entries and the release
  date; PR 5 needs no entry (checked against its diff). Next: the owner merges this change, then the draft release goes on
  its merge commit, and the owner publishes it.

## Tried and failed
- The four merged branches were confirmed to be in `main`, but this session's GitHub access refuses to delete a branch
  (HTTP 403). The owner deletes them on GitHub.
