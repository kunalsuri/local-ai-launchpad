---
name: review
description: Review a change that you did not write - make one check of your own from the request first, then read the diff, compare changed tests with the owner's decisions, and report the faults. Use when asked to review a branch, a diff or a pull request in this repository.
---

# Review a change

Entry point for agents: [AGENTS.md](../../../AGENTS.md). You did not write this change. You need the request or the spec,
and the diff. If somebody tells you where to look or what is already fine, do not use it.

1. **Your own check first.** Read only the request or the spec. Write one check of the main behaviour in a temporary
   folder and run it. The author's tests can hold the author's mistake.
2. **Read the diff:** `git diff origin/main...HEAD`, and the code around it.
3. **Each criterion:** does its test prove the whole sentence, or only a part? Break the code in one place, in a temporary
   copy, and see if the test fails.
4. **Each changed or removed test:** list them with `git diff --stat origin/main...HEAD -- launchpad/tests`. Search
   [the decisions](../../../docs/dev/decisions.md) for the name of each one and of its class: many decisions end with "Pinned
   by". A test that now accepts something that a decision forbids is a blocking fault, also when all tests pass. So is a
   check that became weaker without a reason in the commit ([rule 17](../../../.agents/reference/golden-rules.md)).
5. **Look for** wrong results, cases that nobody tried, broken golden rules, claims without evidence, and pages that are
   no longer true.

Report each fault with: blocks or does not block, the file and the function, what goes wrong with which input, and how you
know. Leave out matters of taste. "No fault found" is a good answer. Say what you ran and what you did not look at.

Change no file of the repository, and leave `git status` as you found it.
