# Spec template

One spec for each piece of work that spans more than one session: every significant feature, and any smaller fix that
stops unfinished. Copy the headings below into one file named after the work. Get owner approval for scope and checks.
Follow the [feature workflow](../../../AGENTS.md#feature-workflow).

A new session resumes from the first unchecked criterion after it verifies the last Progress line. A criterion that
ends with `(test: module.Class.method)` is ticked only by `python launchpad/tools/wiki.py spec <this file> --write`,
which runs that test: never tick it by hand. A criterion with no test is checked by the owner.

## Objective
Who needs this and what problem does it solve?

## User experience
Describe the steps, expected result and failure message.

## Scope
List what is included and excluded. Record the approval and any constraints.

## Technical approach
Name the components, existing patterns, privacy risks and rollback path.

## Acceptance criteria
- [ ] Given a starting state, when the user acts, the observable result (test: test_module.TestClass.test_name)
- [ ] A failure case, and existing behaviour still works (test: test_module.TestClass.test_name)

## Progress
- [YYYY-MM-DD] One line per session: the last check, its result and the next step.

## Tried and failed
- What did not work and why, so the next session does not try it again.

## A plan with packages
Only for work that several sessions share. Add this table to the spec, before "Technical approach". A package is one branch
and one pull request. How to lock one: [parallel work](../../../.agents/reference/method.md#parallel-work).

```markdown
## Packages
| Package | Needs | Files | State |
| --- | --- | --- | --- |
| A short name | - | `launchpad/utils/example.py` | waiting |
| B other name | A | `launchpad/ui/` | waiting |
```

- **Package:** the first word is its ID. The branch is `plan/<spec>-<package>` in small letters, such as `plan/my-plan-a`.
- **Needs:** the packages that must be done first, or `-`. Two packages that change the same file need an order.
- **Files:** each path in backticks. A folder ends with `/`.
- **State:** `waiting`, `done YYYY-MM-DD` or `blocked: reason`.

`python launchpad/tools/wiki.py lint` reports a table that cannot work, and `orient.py` names the packages that are free.
