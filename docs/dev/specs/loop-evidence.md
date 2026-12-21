# Better evidence for the agent loop

## Objective
The owner wants agents to work alone for longer. The queue stops too early, flaky checks look like bugs, and finished
plans look open. Give the loop better evidence before anyone adds more structure.

## User experience
The coder reads which test failed, not only which CI job. The owner sees a finished plan reported as finished. An
approval says which check the reviewer wrote. If test names are unavailable, the queue uses job and step names as before.

## Scope
Approved by the owner in chat on 2026-12-21 ("implement all improvements"), from a six-point review: failed test names,
a Guard timing test that does not depend on machine speed, protection of `main`, finished specs, a hidden check by the
reviewer, and a trial that can answer its question. Excluded: paid agent runs, the approval label (only the owner
applies it), a merge, new wiki pages, a code graph.

## Technical approach
1. `agent_github.py` reads the log of each failed job and keeps only test IDs. The worker compares job, step and test.
2. `test_guard.py`: time each rule alone on a short and a long text inside one scan window, and compare the growth.
   Prove that the check still fails on a pattern without a bound.
3. `orient.py` compares a completed spec with `main`. Remove the three merged specs.
4. The review reply must hold `hidden_check`. The queue shows it to the owner only and never sends it to the coder.
5. A GitHub ruleset for `main`: a pull request and passing CI. The session's GitHub access refused the write, so the
   repository holds the file and the owner imports it. Rollback: delete the ruleset in the settings.
6. `docs/reports/agent-workflow.md`: two conditions, cost as the main result, and what 48 runs can and cannot show.

## Acceptance criteria
- [x] The failed test names of a job are read from its log, and a log that cannot be read keeps the job and step (test: test_agent_github.TestAgentGitHub.test_failed_test_names)
- [x] Two different failed tests in one CI step allow a correction, and the same test twice stops the task (test: test_agent_worker.TestWorker.test_different_tests_in_one_step)
- [x] Each Guard rule takes time in proportion to the text, and a pattern without a bound is caught (test: test_guard.TestRules.test_each_rule_takes_time_in_proportion_to_the_text)
- [x] A completed spec that is on main is reported as finished, and one that is not on main still waits for the owner (test: test_orient.TestOrient.test_a_finished_spec_on_main_is_to_be_removed)
- [x] A review without a hidden check is refused (test: test_agent_provider.TestAgentProvider.test_review_needs_a_hidden_check)
- [x] The hidden check reaches the owner and never the coder (test: test_agent_worker.TestWorker.test_hidden_check_stays_hidden)
- [x] The ruleset file requires a pull request and every CI job by its real name (test: test_harness.TestMainRuleset.test_the_ruleset_requires_a_pull_request_and_every_ci_job)
- [ ] The owner imported the ruleset, and `gh api repos/kunalsuri/local-ai-launchpad/rulesets` lists it

## Progress
- [2026-12-21] Measured the Guard rules and reproduced the queue stop. Next: failed test names.
- [2026-12-21] All seven criteria with a test pass. An independent review found five small problems, all fixed. Next: the
  owner imports `.github/rulesets/main.json`, checks the last box and removes this spec.

## Tried and failed
- A looser limit for the old timing check (4 times harmless text) would miss a rule with an unbounded `.*`: measured at
  1.5 to 3.1 times, because the other rules hide its time.
- The old "text twice as long" check cannot find a slow pattern. The Guard scans in windows, so the total time always
  grows with the text. The pattern must be measured inside one window.
