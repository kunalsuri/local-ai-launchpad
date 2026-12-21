# Can the project structure help coding agents?

Reviewed on 2026-12-21 at 10:20 UTC. The baseline was commit `dac7c2e` on main.

## Conclusion

Keep the structure. It gives an agent a way to find project rules, earlier decisions and tests for a particular file.
We still need controlled coding trials to know whether agents finish more tasks or cost less.

## What works

- [AGENTS.md](../../AGENTS.md) tells an agent how to start. The [agent directory](../../.agents/README.md)
  separates rules for each area from procedures and detailed references. An agent can read only what it needs.
- The [development index](../dev/index.md) connects component pages, decisions, open issues and features.
  The log records recent work. A new session can use the [spec template](../dev/specs/README.md) to find the
  last check, failed attempts and next step. A test can confirm a criterion before the tool marks it complete.
- The test suite checks links, the layout and wiki structure. These checks can find missing files.
  A reviewer still needs to check whether the explanations match the code.

## Evidence from other projects

The [Agent Skills specification](https://agentskills.io/specification) describes loading detail as needed.
Anthropic describes [context management](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents),
[progress records across sessions](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
and [automated verification in a compiler project](https://www.anthropic.com/engineering/building-c-compiler).
These examples explain the design choices. They cannot predict results for Launchpad.

Gloaguen and colleagues studied repository instructions in
[Evaluating AGENTS.md](https://arxiv.org/abs/2602.11988). They found no general improvement in task success.
Average inference cost rose by more than 20%. Agents often followed specific project instructions.
The study did not test this combination of skills, wiki pages and tools.

## Changes and measurements

1. **Shorten the guide.** The detailed [update table](../../.agents/reference/project.md#related-updates)
   now lives in the project reference. All 17 rules remain in the guide. The count fell from 1,412 to 990 words
   (30% fewer). Compare `git show dac7c2e:AGENTS.md | wc -w` with `wc -w AGENTS.md` on this revision.
   Word counts measure reading length. They cannot measure model cost.
2. **Fix the order of work.** The [ledger skill](../../.agents/skills/ledger-pass/SKILL.md) previously told agents
   to start after CI, even though its body required earlier work. Check changed files, wiki pages, the log and
   active spec before the full run. Include local changes and new files. Ask about decisions and backlog entries
   after CI passes.
3. **Check what agents can retrieve.** I ran `python launchpad/tools/wiki.py about launchpad/utils/guard.py`
   and repeated the lookup for the other two files below. Each count is the number of matching output rows.

| File in launchpad/utils | Wiki pages | Decisions | Open issues | Test or helper files |
| --- | ---: | ---: | ---: | ---: |
| guard.py | 1 | 3 | 3 | 3 |
| chat_server.py | 1 | 0 | 2 | 2 |
| hardware.py | 0 | 0 | 0 | 1 |

The index had three pages covering the Guard, chat server and test harness. The hardware lookup found a test
without a wiki page. An empty result does not prove that no constraints apply. Read the source and tests.
Add pages where repeated errors show that a rule is hard to discover. Track the cost of keeping pages current.

## File discovery experiment

I compared the old and revised ledger instructions in a temporary Git worktree. The branch changed ten files.
I then staged a change to the development index, edited the development README without staging it and added
one untracked file. Each path was distinct. I checked the output against the 13 known paths.

| Procedure | Paths found | Local changes missed |
| --- | ---: | ---: |
| Compare the branch commits with main | 10 of 13 | 3 |
| Also check the working tree against HEAD and list untracked files | 13 of 13 | 0 |

This tests the commands an agent follows. It does not show how often an agent chooses the right commands.

## Controlled coding experiment

**Revised later on 2026-12-21.** The first plan had four conditions with 12 runs each. That is too few to compare
success rates. A two-sided Fisher exact test at 5% finds a real change from 50% to 75% in 14% of such trials. With two
conditions and 24 runs each it finds it in 34%, and a change from 50% to 95% in 95%. A published trial with 288 runs
found no measurable effect of context files on correctness
([Khatri, 2026](https://arxiv.org/abs/2607.27250), abstract only read). So:

- Compare only A and D below, with 24 runs each: four tasks, six repeats. B and C explain a difference. Run them only
  if A and D differ.
- The main results are cost, time and human corrections per task. Report the success rate with its confidence
  interval and draw no conclusion from a small difference.
- Write the acceptance tests before the runs and keep them out of the working copies.
- First take one small issue through the live queue. It needs the owner's `ai-approved` label, a coding command that can
  publish a draft PR, and a spending limit. Fix what fails there before you pay for 48 runs.

Use temporary copies of the same revision. Keep the model, tools, time limit and task prompts fixed.
Give every run the same safety limits and test runner. Disable automatic instruction imports from outside the copy.
The four conditions are below. Verify what each agent actually reads.

| Condition | Information available |
| --- | --- |
| A | Source, tests and user documentation |
| B | A plus the root agent guide |
| C | B plus the agent directory |
| D | C plus the development records, orientation and wiki tools |

Use a bug fix, a UI change, a refactor and a feature with a session break. Prepare independent acceptance tests
before the trials. Use the same break point for the feature and preserve the working tree across the break.
Start each trial in a clean copy with a fresh session. Randomize condition order and repeat each task six times
in each of the two conditions, 48 runs in total. Keep failed attempts and timeouts in the results.

Score each trial in a separate, complete checkout of the same revision. Apply only the agent's edits.
Exclude changes made to set up the condition. Otherwise missing instructions could cause documentation
tests to fail before the agent makes any edits. Check the unmodified scoring checkout first.

Use one row per trial. Record unavailable measurements as unknown. Keep trial data outside the working copy.

```csv
revision,model,task,condition,repeat,accepted,tests_passed,tests_total,seconds,input_tokens,output_tokens,cost,unrelated_files,human_corrections,resumed,doc_errors,doc_seconds
```

Count a task as successful when all acceptance tests pass and review confirms the requested scope.
Compare successful runs out of all attempts by task and condition. Report median time and cost across all attempts.
Check whether the resumed agent continues from the last verified step. Review unrelated edits and incorrect docs
without showing the reviewer the condition. Report missing data and variation across repeats.
To isolate the effect of shortening the guide, repeat D with the original guide and hold all other files fixed.

The lookup measurements above are complete. No controlled coding trials have been run for this report.
