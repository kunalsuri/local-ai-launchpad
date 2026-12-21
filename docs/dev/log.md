# Log

One line per event, newest last: `- [YYYY-MM-DD] kind | what happened`. Kinds: `ingest` (wiki pages updated after a
change), `lint` (the wiki checked), `restructure`, `wip` (work stopped unfinished: the branch and the next step).
Read the last lines with `python launchpad/tools/orient.py`. Never edit an old line.

- [2026-12-21] restructure | docs/dev becomes a wiki: index.md, log.md, wiki/ (guard, chat-server, test-harness), wiki.py, orient.py
- [2026-12-21] ingest | wiki/test-harness.md checked against 985deb5 (SessionStart hook test added); guard.md and chat-server.md unchanged
- [2026-12-21] restructure | docs/guides/decisions.md renamed decision-models.md: one name, one file (docs/dev/decisions.md is the owner's log)
