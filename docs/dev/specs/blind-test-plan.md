# Blind Test: an arena for local models

## Objective
A person with two downloaded models wants to know which one they like more. Knowing the name changes the opinion. Blind
Test hides the names until the vote, and keeps the score.

## User experience
**Labs** → **Blind Test** (`/blind-test`). Choose two models, type 1 to 5 prompts, press **Start the blind test**. The
page shows which model works and how far it is. Then one round per prompt: answers A and B, four vote buttons, the reveal
with names and speeds. A scoreboard below adds up all votes. A failure says which model failed and why.

## Scope
Approved by the owner in the request of 2026-12-21, with permission to continue without a second approval.
Excluded: automatic quality scores, more than two models, online models.
Kept small: only models from the models folder, as Compare does. The answers are lost when the setup page stops.

## Technical approach
- `launchpad/utils/blind_test.py`. `BlindTest` wraps `compare.Comparison`, which already runs one model at a time, and
  gives the page a view without the link between answer and model. `Scoreboard` keeps totals per model in a JSON file
  beside the state file, through `hardware.write_atomic`.
- `launchpad/utils/ui_server.py`: the page, `GET /api/blind`, and POST start, stop, vote and clear. `CONFLICTS` gets the
  new job. The start body can be larger than 4 KB (5 prompts of 500 characters in any script), so this route has its own cap.
- `launchpad/ui/blind-test/index.html`: one file, with the shared design.
- Privacy risks: prompts in a log, in browser storage or in the vote file. A leak of the names: a server answer
  before the vote, answers shown while a model runs, a failure message.
- Rollback: remove the page, the module and the routes. The vote file is separate, so nothing else reads it.

## Acceptance criteria
- [x] 1. Two different models and 1 to 5 prompts of up to 500 characters, in any language; anything else is refused with the reason (test: test_blind_test.TestApi.test_start_takes_two_models_and_one_to_five_prompts_in_any_language)
- [x] 2. One model in memory at a time, with progress, and Stop ends the run (test: test_blind_test.TestApi.test_one_model_at_a_time_with_progress_and_stop)
- [x] 3. Each prompt has answers A and B, in an order drawn again for each prompt (test: test_blind_test.TestBlindTest.test_the_order_is_drawn_again_for_each_prompt)
- [x] 4. No answer of the server links a model to an answer before the vote on that prompt (test: test_blind_test.TestApi.test_no_response_links_a_model_to_an_answer_before_the_vote)
- [x] 5. Four votes; the vote shows names and speeds for that prompt only; a second vote is refused (test: test_blind_test.TestApi.test_a_vote_reveals_that_prompt_only_and_counts_once)
- [x] 6. The scoreboard counts, survives a restart and can be cleared (test: test_blind_test.TestApi.test_the_scoreboard_survives_a_restart_and_can_be_cleared)
- [x] 7. No prompt and no answer is written to disk (test: test_blind_test.TestApi.test_prompts_and_answers_are_never_written_to_disk)
- [x] 8. The page says personal opinion, not a benchmark, and says when the votes are too few; it asks before it clears (test: test_blind_test.TestPage.test_page_scenarios)
- [x] 9a. A failed model: the reason, and no vote (test: test_blind_test.TestApi.test_a_failed_model_gives_the_reason_and_no_vote)
- [x] 9b. No start while another job needs the memory (test: test_blind_test.TestApi.test_no_start_while_another_job_needs_the_memory)
- [x] 10. The full user flow in a real browser on the real server (test: test_browser.TestBlindTestEndToEnd.test_the_whole_blind_test_in_a_real_browser)

## Progress
- [2026-12-21] Spec written. Next: the server module, test first.
- [2026-12-21] Server, page, tests and guide written. All criteria have a passing test. Next: the independent review.
- [2026-12-21] Independent review: eight findings, no name leak. All fixed, each behaviour bug with a test first. Next: the pull request.

## Tried and failed
- Nothing yet.
