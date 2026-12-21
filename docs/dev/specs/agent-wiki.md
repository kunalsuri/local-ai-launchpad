# Agent wiki: docs/dev as a checked map for agents

## Objective
Agents start each session with no memory. Today they read whole ledger files and study the code again from zero.
This change turns `docs/dev/` into a small wiki (Karpathy's "LLM Wiki" pattern) with tools that answer "what is
known about this file?" in a few lines, and a check that finds old or broken pages.

## User experience
The agent runs `python launchpad/tools/orient.py` (a Claude Code session does this at start). It sees the branch, the
test record, the active spec's next criterion and the wiki pages for the files it changed. It runs
`python launchpad/tools/wiki.py about <file>` before it edits a file. At the end it updates the wiki pages it touched
and adds one line to `docs/dev/log.md`.

## Scope
Approved by the owner in chat on 2026-12-21 ("implement this strategy"). Included: `docs/dev/index.md`, `log.md`,
`wiki/` with three pages (guard, chat-server, test-harness), the decisions index, the backlog Area column, the new spec
template, `wiki.py`, `orient.py`, two skills, a review step in pre-push, a SessionStart hook. Excluded: path-scoped
rules in `.claude/rules/` (the owner's rule keeps instructions out of `.claude/`), embeddings or search, wiki pages
for the other parts (added after a measurement).

## Technical approach
Standard library only. `wiki.py` reads front matter (`sources`, `tests`, `decisions`, `checked_at`), the decisions and
the backlog. It builds the graph in memory and never saves it. A stale page is a warning, not a failure. Rollback:
remove `docs/dev/wiki/`, the two tools and the hook entry.

## Acceptance criteria
- [x] `wiki.py about` lists the pages, decisions, backlog rows and tests for a path (test: test_wiki.TestAbout.test_a_path_finds_its_page_decision_backlog_row_and_tests)
- [x] `wiki.py lint` reports a missing source, an unknown decision and a page not in the index (test: test_wiki.TestLint.test_each_kind_of_problem_is_reported)
- [x] `wiki.py stale` names a page whose source changed after `checked_at` (test: test_wiki.TestStale.test_a_page_is_stale_after_its_source_changes)
- [x] `wiki.py spec` ticks a box only when its test passes (test: test_wiki.TestSpec.test_a_box_is_ticked_only_when_its_test_passes)
- [x] `orient.py` prints the next criterion and never fails without git (test: test_orient.TestOrient.test_it_names_the_next_criterion_and_survives_without_git)
- [x] The real wiki has no lint problem (test: test_docs.TestDevWiki.test_the_wiki_has_no_lint_problem)
- [x] The decisions index matches the decisions (test: test_docs.TestDevWiki.test_the_decisions_index_matches_the_decisions)
- [x] A Claude Code session runs orient.py at start (test: test_harness.TestSessionStartHook.test_a_session_starts_with_orient)

## Progress
- [2026-12-21] Spec written. Next: tests first.
- [2026-12-21] Tools, tests, pages, skills and hook done; a fresh reviewer's findings fixed; `wiki.py spec --write`
  ticked 8/8. Next: one full run, push, PR, read CI. Remove this spec when the owner approves the merge.

## Tried and failed
- Links in the decisions index table: the anchor of the 2026-12-16 audit decision contains the file name of a deleted
  audit, which `test_docs.TestClaims` forbids in every page. The table uses plain IDs instead.
- Committing a page with the code it describes: the page is stale at once. `checked_at` goes in a commit of its own.
