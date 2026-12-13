<!--
Contributions to this repository are not accepted at the moment (CONTRIBUTING.md). This template is for the owner and
for AI agents working on it or on a fork. The rules it points to are in AGENTS.md (section 3, the Golden Rules); the
"done" checklist is .claude/skills/pre-push/SKILL.md. Delete a section only when it truly does not apply, and say why.
-->

## What

<!-- What a user sees or can do now. Name buttons and screens as the page names them, in bold. -->

## How

<!-- The modules, routes and pages changed, one line each. A change that moves files, renames something users type, or
changes a launcher says what moved, why, and what was run (rule 16). -->

## Tests

<!-- Test first (rule 1): which tests were written to fail before the fix, and which scenarios cover page behaviour
(launchpad/tests/*_harness.js, browser_check.js; rule 4). Any test changed or allowlist extended needs its own reason
here and in the commit message (rule 17). -->

- Targeted runs while working: `python launchpad/tests/run.py -k ...`
- One full run on the host OS (`--quiet --jobs auto`): <!-- N passed / failed, on commit ... -->
- **Not run locally:** <!-- usually the --as personas, coverage, and the other operating systems: CI runs them -->
- CI: <!-- "N jobs passed on commit X", or which step of which job failed (AGENTS.md section 4b) -->

## Verified, and where

<!-- Rule 14: every claim about another program (its flags, files, defaults, network use) with the source read:
repository, branch or tag, commit, file and lines, or the documentation URL. -->

**Not verified:** <!-- what was recalled, inferred or not run, said plainly. "None" only if that is true. -->

## Docs updated

<!-- AGENTS.md "If you change X, update Y": the reference table, guides that quote a label, launchpad/docs/README.md
links. README.md only with the owner's go-ahead. -->

## Findings

<!-- What you found and are not fixing, and what you decided, in words (never a ledger ID). These are proposals for the
ledger pass (rule 16, launchpad/dev/README.md): nothing is written in launchpad/dev/ until the owner says write. -->
