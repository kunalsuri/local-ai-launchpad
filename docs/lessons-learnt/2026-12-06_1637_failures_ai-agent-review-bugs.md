# Failures 2026-12-06: bugs an AI agent wrote that a second reviewer found

**Written:** 2026-12-06 16:37 UTC. **Read when:** you write or change security code, a check, a parser, a
proxy or a launcher in this repo. Read it also before you open a PR that an AI agent wrote with no human in the loop.

## About this file

- This file uses ASD-STE100 Simplified Technical English (STE) style. Instructions have a maximum of 20 words.
  Descriptive sentences have a maximum of 25 words. Each instruction gives one action.
- The file is for two readers: a human who reads the TL;DR, and an AI agent that acts on the rules.
- **Source data:** Copilot review comments on PR #13 (15 findings) and PR #14 (9 findings), the agent replies, and
  the fix commits. Both PRs were written by an AI agent (Claude Code).
- **Terms used in this file:**
  - **Fail open:** the code cannot do a check, but it reports a "safe" or "empty" result.
  - **Fail closed:** the code cannot do a check, and it reports "not checked" or refuses the action.
  - **Sibling path:** a different code path that must obey the same rule (for example, a second route or relay).
  - **Oracle:** the thing that tells a test the correct answer.
  - **Fake:** a test stand-in for a real program, for example `tests/fake_llama_server.py`.

## TL;DR

- 24 bugs passed the full test suite and CI. A second reviewer (Copilot) found them. The author agent did not.
- The bugs are in 7 groups. The 3 largest groups are: fail open (6), wrong facts about other programs (5),
  and edges and limits (5).
- **Root cause:** the agent wrote the code and the tests from one mental model. When the model was wrong,
  the code and the test were wrong in the same way, and the test passed.
- **Why the harness missed them:** the harness checks that tests exist and run on all OSes. It does not check that
  tests try hostile, boundary or concurrent inputs. The fakes copy the agent's assumptions.
- **Most useful fixes:** compare against a simple reference implementation with random inputs, use a 3-state result
  (clean / found / not checked), test each rule over the full set of routes and paths, and do an independent
  adversarial review before you push.

## Rules we now follow

1. **Return 3 states from every check: clean, found, or not checked.** An empty result must never mean "safe" when
   the check failed. *(evidence: P13-03, P13-07, P13-10, P13-11, P13-15, P14-08; AGENTS.md rules 3 and 5)*
2. **Write the abuse cases before you write security code.** For each input, list: maximum size, input at the limit,
   malformed input, two at the same time, and a foreign origin. Make each line a red test.
   *(evidence: P14-02, P14-03, P14-04, P14-06)*
3. **Test windowed or chunked code against a whole-input reference.** Use random positions and random padding.
   The windowed result must equal the whole-input result. *(evidence: P14-02, P14-06; the
   property would also cover P14-03)*
4. **Test a rule over the full set, not item by item.** List every route, launcher or relay path in the test.
   A new item must fail the test until it obeys the rule or is on an explicit exempt list.
   *(evidence: P14-07, P14-09)*
5. **Verify each fact about another program in its source code or against the real program.** Do not trust memory.
   If you cannot read the source, write "not verified" in the PR. *(evidence: P13-01, P13-02, P13-06, P13-10, P14-05)*
6. **Check the fakes against the real program on a schedule.** A fake knows only what its author put in it.
   *(evidence: P13-02, P13-10, P14-05; see Fowler, n.d.)*
7. **Give each run an ownership token, and check it under the same lock that changes shared state.**
   *(evidence: P14-01, fix `de432f6`)*
8. **Write a forced-order test for each race.** `--repeat 3` almost never hits a narrow race window.
   *(evidence: P14-01, P13-14)*
9. **Use a real multi-process test for any file that more than one process writes.**
   *(evidence: P13-14, fix `18fc82d`)*
10. **Decode data to the form that the rule expects before you check it.** For example, decode JSON tool arguments
    before you scan them for shell commands. *(evidence: P13-05, P13-04)*
11. **Use a complete encoder for JSON, shell and HTML output.** Do not escape only some characters by hand.
    *(evidence: P13-12)*
12. **Do not claim more than the check proves.** Write what the check cannot detect next to its result.
    *(evidence: P13-10, P13-11)*
13. **Register cleanup before you start a server or proxy in a test.** *(evidence: P13-09)*
14. **Do an independent adversarial review before you push.** Use a fresh reviewer that sees only the diff.
    Tell it to break the code. *(evidence: all 24 findings; skills `/code-review`, `/security-review`)*
15. **Verify a reviewer's claim before you accept it.** A reviewer can also be wrong. *(evidence: the replies to
    P13-02 and P13-06 accepted upstream facts without a check)*
16. **Keep PRs small. When parallel agents work on one PR, give one agent ownership of cross-module rules.**
    *(evidence: PR #14 merged 5 worktree-agent branches; P14-01, P14-07, P14-09 cross module borders)*
17. **Expect each fix to add new bugs.** Review fix commits with the same care as new code.
    *(evidence: P14-02, P14-03, P14-04, P14-06 are in windowed scanning and block mode, new code in PR #14)*

## What broke

Severity is the author's estimate. H = a security control can be bypassed. M = a wrong or unsafe report, a denial of
service, or broken auth. L = a robustness or test-hygiene problem.

### PR #13 (fixes in `816f9dd`, and `18fc82d` for P13-14)

| ID | Sev | Group | Symptom → root cause → fix |
| --- | --- | --- | --- |
| P13-01 | H | Other programs | `EXTRA_ARGS='--h* 0.0.0.0'` with a file named `--host` passed the check, then launched on the network → Bash globbed the unquoted variable a second time → run the checked array. |
| P13-02 | H | Other programs | `--model_url` and `--hf_repo` bypassed the download block → llama.cpp reads `_` as `-` in long options → read `_` as `-` in all 3 launchers. |
| P13-03 | M | Fail open | A failed socket tool showed "no connections" → the error became an empty list → a tool that sees no llama-server socket is a failed check; try the next tool. |
| P13-04 | M | Data form | Streamed tool calls from different choices merged into one → key ignored the choice index → key on (choice, tool index). |
| P13-05 | H | Data form | `{"command": "rm -rf ~"}` missed the wipe rule → arguments were scanned as JSON text → decode JSON, scan each string value. |
| P13-06 | H | Other programs | A cross-site web page could reach the model through the guard → header whitelist removed the headers llama-server uses to block browsers → refuse foreign `Origin` and `Sec-Fetch-Site`. |
| P13-07 | M | Fail open | A reply longer than the capture limit showed as empty activity → truncation was not recorded → mark it `truncated` and warn. |
| P13-08 | M | Race | OpenCode settings pointed at llama-server, not the guard → the model was ready before the next guard tick → run a guard round first. |
| P13-09 | L | Test hygiene | Tests left proxy sockets and threads open → no cleanup registered → register `App.close` first. |
| P13-10 | M | Fail open | "Nothing is added to prompts" when the GGUF had no template → llama.cpp uses a built-in fallback template → show "not checked" and say why. |
| P13-11 | M | Fail open | The log check claimed "nothing was removed" → a hash chain cannot detect deletion of the last lines or the whole file → state that limit on the page and in docs. |
| P13-12 | L | Data form | A model name with a newline made `opencode.json` invalid → hand-made escaping missed control characters → escape U+0000–U+001F. |
| P13-13 | L | Edges | A malformed log crashed `/api/guard` → read and decode errors were not caught → return a failed log check. |
| P13-14 | M | Race | Two processes broke the shared hash chain → each process cached its own chain tip → read the tip from the file under an OS file lock. |
| P13-15 | M | Fail open | Router mode showed an old template result → the stale result was not cleared → clear it and say "not checked". |

### PR #14 (fixes in `de432f6`, `eb5e8a9`, `b7a6e4f`)

| ID | Sev | Group | Symptom → root cause → fix |
| --- | --- | --- | --- |
| P14-01 | M | Race | An old watcher thread cleared the new run's API key → no ownership check under the lock → check `proc is self.proc` under the lock. |
| P14-02 | H | Edges | A 424-character `Remove-Item` match at a window edge passed block mode → overlap (400) was smaller than the widest match → overlap 1000; a test computes each rule's widest match. |
| P14-03 | H | Edges | `rm -rf ~` after a 2 MB comment passed block mode → only the first `MAX_SCAN` characters were scanned → block a tool call that is too long to scan. |
| P14-04 | M | Edges | An SSE line with no end used unlimited memory → the size limit applied only after a flag was set → limit the buffer before the delimiter search. |
| P14-05 | M | Other programs | A user `--api-key` broke the guard with 401 → llama-server uses the last flag; the launcher stored its own key → refuse a user key when the launcher sets one. |
| P14-06 | M | Edges | `rm -rf /tmp/build-cache` was blocked as `rm -rf /` → regex `endpos` made `$` match at the window edge → search past the edge, drop matches that start after it. |
| P14-07 | M | Sibling path | A long streamed text reply said `truncated: false` → the new relay did not copy the cut flag from `relay()` → pass and set the flag. |
| P14-08 | M | Fail open | With no free guard port, the page offered the direct URL, which needs the hidden key → fallback to an unusable address → show the reason and a recovery step. |
| P14-09 | M | Sibling path | `/api/vision` could start Hugging Face requests from a foreign page → the route was not on the token list → require the page token. |

## Why the agent wrote these bugs

1. **One mental model wrote the code and the test.** When the model is wrong, both are wrong, and the test passes.
   This is a form of the test oracle problem (Barr et al., 2015).
2. **Test-first finds errors in how you do an idea, not errors in the idea.** A red test needs a failure that the
   author can imagine. The author did not imagine any of these 24 failures.
3. **The default picture of input is cooperative.** Security code needs the attacker's question: "How do I get past
   this?" The agent asks this only when a checklist or task makes it.
4. **Fail open is the easy path.** `except: return []` makes code run and tests pass. A 3-state result needs more work
   in the caller and the UI.
5. **Facts about other programs came from memory.** The session could not read the llama.cpp source. The replies to
   P13-02 and P13-06 say this. Copilot cited the upstream source.
6. **The agent reasons about one function at a time.** Races and sibling paths need a whole-system view. Parallel
   worktree agents made this worse in PR #14.
7. **Big PRs hide bugs.** PR #14 had 9 audit findings plus items A–I. Less attention reaches each line.

**Outside evidence (scoped):** Pearce et al. (2022) found about 40% of 1,689 Copilot-generated programs vulnerable in
security-relevant scenarios. Perry et al. (2023) found that users with an AI assistant wrote insecure code more often
on 4 of 5 tasks. Those users were also more confident that their code was secure.
Both studies used 2021–2022 models and specific tasks. Do not apply their numbers to current agents. The direction of
the result matches this repo's experience.

## Why the test harness did not catch them

| Harness check | What it proves | What it does not prove | Missed |
| --- | --- | --- | --- |
| Every `utils/*.py` has a test file | A test file exists | The tests try hostile input | All |
| Every `/api` route is called by a test | The route runs | The route is protected | P14-09 |
| Coverage ≥ 85% | Lines ran | A boundary was tried. Overlap 400 and 1000 run the same lines | P14-02, P14-06 |
| 3 OSes × 3 runs | No OS or flaky dependency | A narrow race was hit | P14-01, P13-14 |
| `FakeProbe`, `fake_llama_server.py` | Code works with the fake | The fake acts like the real program | P13-02, P13-10, P14-05 |
| Guard rule examples (catch / do not catch) | Short examples work | Long, padded or edge-placed input works | P14-02, P14-03, P14-06 |
| Single-process tests | Logic in one process | Two processes on one file | P13-14 |

**Summary:** the harness proves that the code does what the author meant, on every OS. It does not prove that the
author meant the right thing.

## Practices to add (with sources)

| Practice | What it catches | Status in this repo | Source |
| --- | --- | --- | --- |
| Property-based or differential tests (random inputs, compare to a reference) | Edges and limits | Not used. `hypothesis` is not in `requirements.txt`; a seeded random loop needs no new package | MacIver et al. (2019) |
| Mutation testing (change the code, see if a test fails) | Tests that run lines but check nothing | Not used | Jia & Harman (2011); Petrović & Ivanković (2018) |
| Fail-safe defaults (decide on permission; a failure refuses) | Fail open | AGENTS.md rules 3 and 5 say this; no mechanical check | Saltzer & Schroeder (1975); OWASP (n.d.) |
| Contract tests for fakes, run on a schedule against the real program | Wrong facts about other programs | Not used | Fowler (n.d.) |
| Set-wide rule tests | Sibling paths | Partial (`test_harness.py` lists routes, not their protection) | Author's practice; no outside source checked |
| Forced-order race tests | Races | Added after review (`de432f6`, `18fc82d`) | Author's practice; no outside source checked |
| Independent adversarial review before push | All groups | Done after push (Copilot), not before | Author's practice; no outside source checked |

## How to re-check

- `python tests/run.py -k test_the_overlap_is_wider_than_the_longest_match_of_every_rule`: fails if a rule can match
  wider than `LINE_OVERLAP`.
- `python tests/run.py -k test_a_safe_path_cut_by_a_window_edge_is_not_a_wipe`: fails if a window edge makes `$` match.
- `python tests/run.py -k test_a_tool_call_too_long_to_scan_is_blocked_not_forwarded_unchecked`: fails if block mode
  forwards text it did not scan.
- `python tests/run.py -k test_an_old_watcher_cannot_clear_the_key_of_a_replacement_run`: fails if the P14-01 race returns.
- `python tests/run.py -k test_separate_processes_writing_at_the_same_moment_keep_one_chain`: fails if the log lock is removed.
- `python tests/run.py -k test_a_tool_that_answers_nothing_is_a_failed_check_and_the_next_is_tried`: fails if a socket
  check fails open.
- `python tests/run.py -k test_the_projector_lookup_needs_the_page_token`: fails if `/api/vision` loses its token check.
- `python tests/run.py -k test_extra_args_are_passed_exactly_as_checked`: fails if a launcher expands `EXTRA_ARGS` again.

## Facts and sources

Checked: 2026-12-06, by web search only. The session's network policy blocked direct page fetches and `doi.org`.
So no DOI below was resolved directly. Each DOI matched at least one search result, except where marked.

- Barr, E. T., Harman, M., McMinn, P., Shahbaz, M., & Yoo, S. (2015). The oracle problem in software testing: A survey.
  *IEEE Transactions on Software Engineering, 41*(5), 507–525. https://doi.org/10.1109/TSE.2014.2372785
- Fowler, M. (n.d.). *ContractTest*. martinfowler.com. https://martinfowler.com/bliki/ContractTest.html
  — Fact used: run your tests against the double; run contract tests against the real service on a schedule.
  A failed contract test means you must update the double. **Not verified:** the publication date (page fetch blocked).
- Jia, Y., & Harman, M. (2011). An analysis and survey of the development of mutation testing.
  *IEEE Transactions on Software Engineering, 37*(5), 649–678. https://doi.org/10.1109/TSE.2010.62
- MacIver, D. R., Hatfield-Dodds, Z., & many other contributors. (2019). Hypothesis: A new approach to property-based
  testing. *Journal of Open Source Software, 4*(43), Article 1891. https://doi.org/10.21105/joss.01891
- OWASP. (n.d.). *OWASP secure coding practices quick reference guide: Checklist*.
  https://owasp.org/www-project-secure-coding-practices-quick-reference-guide/stable-en/02-checklist/05-checklist
  — Facts used: "All authentication controls should fail securely"; deny all access if the application cannot read
  its security configuration. The guide is archived; its content moved to the OWASP Developer Guide.
- Pearce, H., Ahmad, B., Tan, B., Dolan-Gavitt, B., & Karri, R. (2022). Asleep at the keyboard? Assessing the security
  of GitHub Copilot's code contributions. In *2022 IEEE Symposium on Security and Privacy (SP)* (pp. 754–768). IEEE.
  https://doi.org/10.1109/SP46214.2022.9833571 — Preprint: https://arxiv.org/abs/2108.09293
- Perry, N., Srivastava, M., Kumar, D., & Boneh, D. (2023). Do users write more insecure code with AI assistants?
  In *Proceedings of the 2023 ACM SIGSAC Conference on Computer and Communications Security* (pp. 2785–2799). ACM.
  https://doi.org/10.1145/3576915.3623157
- Petrović, G., & Ivanković, M. (2018). State of mutation testing at Google. In *Proceedings of the 40th International
  Conference on Software Engineering: Software Engineering in Practice* (pp. 163–171). ACM.
  https://doi.org/10.1145/3183519.3183521
- Saltzer, J. H., & Schroeder, M. D. (1975). The protection of information in computer systems. *Proceedings of the
  IEEE, 63*(9), 1278–1308. https://web.mit.edu/Saltzer/www/publications/protection/
  — **Not verified:** the DOI 10.1109/PROC.1975.9939, the issue number and the end page. Search confirmed the
  September 1975 *Proceedings of the IEEE* and the fail-safe defaults principle.
- STE rules (20 / 25 words, one instruction per sentence) come from secondary sources:
  https://en.wikipedia.org/wiki/Simplified_Technical_English and https://www.boeing.com/company/simplified-english-checker.
  The official specification is at https://asd-europe.org/standards-specifications/simplified-technical-english.
  **Not verified:** the current issue number and the full rule text. The specification is controlled by ASD.

**Re-check by:** 2027-06-06, or when a source is cited in a new rule.

## Open items

- [ ] Add an abuse-case step and the 3-state rule to `.claude/skills/test-first/SKILL.md`. Owner: maintainer decision.
- [ ] Add an independent adversarial review (`/code-review` or `/security-review`) to `.claude/skills/pre-push/SKILL.md`.
- [ ] Add a set-wide test: every side-effect route needs the page token or an explicit exemption.
- [ ] Add a differential test for `guard.scan`: windowed result equals whole-input result for random inputs.
- [ ] Decide on a scheduled CI job that runs a real llama-server release against the facts the fakes assume.
- [ ] Try one mutation-testing run on `utils/guard.py` to measure how many changes the tests detect.
- [ ] Give the session read access to `ggml-org/llama.cpp`, so agents can verify upstream behaviour.
- **Not verified:** the often-cited "review at most 200–400 lines per session" figure (Cisco / SmartBear study).
  Only vendor pages and blogs were found, not the primary report. Rule 16 does not depend on this number.
