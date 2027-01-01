# One clear method for every agent

## Objective
The owner wants every agent to work in the same way, alone for longer, and in parallel without double work. Today the
rules exist, but they stand in several places. The review has no agent of its own, and nothing stops two sessions that
take the same task.

## User experience
The owner writes a clear request, or only "Go on". The agent knows what to do next, and stops only for a real question.
The owner sees two diagrams that show who does what. If a rule needs a decision, the agent asks one question.

## Scope
Approved by the owner in chat on 2027-01-01: eight parts in three packages, with a process diagram and a sequence
diagram. The ideas come from other projects of the owner. They are written new here: no text and no code is copied.

Excluded: a shared branch with an integrator, a stop hook, a Git hook, a claims database, an automatic loop, a program
that guards the rules, session records. No new runtime package. CI on `main` stays as it is (the owner's choice).

## Packages
| Package | Needs | Files | State |
| --- | --- | --- | --- |
| A work rules | - | `AGENTS.md`, `.agents/reference/method.md`, `launchpad/tools/orient.py` | done 2027-01-01 |
| B review and safety | A | `.agents/skills/review/`, `.claude/agents/`, `.claude/settings.json`, `.agents/skills/pre-push/` | done 2027-01-01 |
| C parallel work | A | `docs/dev/specs/README.md`, `launchpad/tools/wiki.py`, `launchpad/tools/orient.py`, `.agents/reference/method.md` | done 2027-01-01 |

The owner asked for all of it at once, so one session builds the three packages in order, in one pull request.

## Technical approach
**A. Work rules.** One page, `.agents/reference/method.md`, holds the method and both diagrams. `AGENTS.md` links it and
keeps the short form. `orient.py` names it at the start of each session, so an agent meets it without a search.
1. A clear request that breaks no decision is the approval. A spec still needs a yes. The page lists when to stop.
2. Four questions, asked once for an area that has no answer in the decisions.

**B. Review and safety.**
3. A `review` skill holds the steps. `.claude/agents/reviewer.md` has no edit tools and only points to the skill.
4. The reviewer compares each changed test with the decisions, because one change can weaken both code and test.
   The pre-push skill says to open a draft pull request without a question. Before, it asked the owner first.
5. `.claude/settings.json` denies the usual commands that lose work or write to `main`. It is a safety net, not a wall.

**C. Parallel work.** Only for a plan with several packages.
6. A spec can hold a table of packages. `orient.py` names the next free one, so "Go on" is enough as a
   prompt. `wiki.py lint` reports a table that cannot work.
7. The branch `plan/<spec>-<package>` with a commit of its own is the lock. Git refuses the second push.
8. Each package names its files. Two packages that change the same file do not run at the same time.

**Rollback.** Revert the pull request. Nothing in the program that users run changes.

## Acceptance criteria
Package A
- [x] `AGENTS.md` and the start of each session lead to the method, and it says what "Go on" and a clear request mean (test: test_docs.TestAgentMethod.test_every_way_in_leads_to_the_method)
- [x] The output of `orient.py` names the method (test: test_orient.TestOrient.test_it_names_the_next_criterion_and_survives_without_git)
- [x] The method has a process diagram and a sequence diagram, and both show the two decisions of the owner (test: test_docs.TestAgentMethod.test_the_two_diagrams_show_the_decisions_of_the_owner)
- [ ] The owner answered the four questions, and the answers are in the decisions

Package B
- [x] The reviewer has no edit tools and gets its steps from the skill, which compares changed tests with the decisions (test: test_docs.TestAgentMethod.test_the_reviewer_cannot_edit_and_follows_the_skill)
- [x] The usual commands that lose work are denied, and the commands of daily work are not (test: test_harness.TestDeniedCommands)

Package C
- [x] A session start names the next free package, and a package whose needs are not done is not free (test: test_orient.TestPackages.test_the_next_free_package_is_named)
- [x] A table with an unknown state or need, or with two packages that share a file without an order, is reported (test: test_orient.TestPackages.test_a_table_that_cannot_work_is_reported)
- [x] The lock commands in the method, run from two clones, let only one session have the package (test: test_orient.TestPackages.test_only_one_of_two_sessions_gets_the_lock)

All
- [ ] The owner gave a new session only "Go on", and it followed the method

## Progress
- [2027-01-01] Spec written. Next: package A, tests first.
- [2027-01-01] All three packages are built, each test failed first. A fresh reviewer found one blocking fault (this table
  still said `waiting`) and seven smaller ones. Five are corrected. Open for the owner: two gaps in the denied commands, and
  the note that the draft pull request needs no question. Next: the two criteria that only the owner can do.

- [2027-01-01] The owner approved closing the gaps in the denied commands: more forms that write to `main` or discard work.

## Tried and failed
- Allow `git restore --staged` and deny `git restore <file>`: a deny rule in Claude Code has no exceptions, so both stay
  denied. `git reset <file>` takes a file out of the next commit.
