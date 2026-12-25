# Release checklist

Use this for each release. The owner publishes every release. An agent never publishes one.

1. Set `VERSION` in `launchpad/utils/term.py`. This is the one source for the version number.
2. Give the newest heading in [CHANGELOG.md](../../CHANGELOG.md) the same version (`test_release.TestVersion` checks it). Replace "not released yet" with the date.
3. Run the [pre-push checklist](../skills/pre-push/SKILL.md) on the release branch.
4. Merge the branch to `main` after the owner approves it, as the [feature workflow](../../AGENTS.md#feature-workflow) says.
5. Wait until CI is green on the merge commit on `main`. Do not tag a commit that has not passed CI.
6. Create a **draft** GitHub release with the tag `v<version>` on that merge commit.
7. Paste the text for the release from the matching CHANGELOG.md section into the draft.
8. Check the draft: the tag, the commit, the text and the links.
9. The owner reads the draft and publishes it. No agent publishes a release.
