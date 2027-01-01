---
name: wiki-lint
description: Check the docs/dev wiki - broken pages (a missing file or decision, a page the index does not link, a bad log line) and pages older than their code - and fix them. Use when wiki.py lint or orient.py reports a problem, or when the owner asks for a wiki check.
---

# Wiki lint

Entry point: [AGENTS.md](../../../AGENTS.md). The wiki's rules: [docs/dev/README.md](../../../docs/dev/README.md).

1. Run `python launchpad/tools/wiki.py lint`. Each line is one problem. Fix each one:
   - a source, test or decision that does not exist: find where it went (`git log --follow`), then fix the page;
   - a page the index does not link: add one line to `docs/dev/index.md`;
   - a bad log line: it must read `- [YYYY-MM-DD] kind | what happened`. Do not rewrite old lines for any other reason.
2. Run `python launchpad/tools/wiki.py stale`. It is a warning, not a failure. For each page it names, read the commits
   it lists and the page. Fix what is no longer true, then set `checked_at`. Never change `checked_at` without reading:
   that hides the warning and keeps the error.
   "unknown" means the commit is not in this clone (a shallow checkout): run `git fetch --unshallow` or skip the page.
3. Run `python launchpad/tests/run.py -k TestDevWiki`.
4. In the final pass only (rule 16: nothing in `docs/dev/` while you work), add one line to `docs/dev/log.md`:
   `- [YYYY-MM-DD] lint | <what you fixed>`. If you lint in the middle of other work, note the fixes for that pass.
