# CI and dependency hygiene

Entry point: [AGENTS.md](../../AGENTS.md). This page is the full text; AGENTS.md has the short form.

- **Read the failing step, not only the job name.** A job that died at `checkout`, `setup-*` or install says nothing about the tests (rule 13). Say which step failed and what that does and does not tell us.
- **Action pins are full commit SHAs with a version comment** (enforced for every action), **and all `actions/checkout` steps share one pin** (both enforced by `test_harness.TestRepoCanBeCheckedOutByCi`). Pins go stale: when CI logs a deprecation warning (for example a Node runtime), update the pin in the same change and read CI. `.github/dependabot.yml` opens weekly update PRs for the actions (guarded by `test_harness`); a Dependabot bump of `actions/checkout` will fail the allowlist guard until its sha256 support has been read from source.
- **Reproduce CI failures locally first** (`launchpad/tests/run.py --as <persona>`, or the failing step's command against a scratch repo with the same git object format) and show the failure, then the fix passing (rule 1).
- **A green CI run proves only what was run.** Report it as "N jobs passed on commit X", name what was not run, and do not claim the suite catches every bug: for a new guard, show it red against the broken state and green against the fixed one.
- **A hardcoded allowlist in a guard test (such as `SHA256_CAPABLE_CHECKOUTS`) is a maintained fact.** When the pin moves, read the new release's source, then add its commit with a comment on what you verified.
