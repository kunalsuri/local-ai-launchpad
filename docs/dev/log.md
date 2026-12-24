# Log

One line per event, newest last: `- [YYYY-MM-DD] kind | what happened`. Kinds: `ingest` (wiki pages updated after a
change), `lint` (the wiki checked), `restructure`, `wip` (work stopped unfinished: the branch and the next step).
Read the last lines with `python launchpad/tools/orient.py`. Never edit an old line.

- [2026-12-21] restructure | docs/dev is a wiki: index.md, log.md, wiki/ (guard, chat-server, test-harness); tools wiki.py and orient.py
- [2026-12-21] restructure | Shorter agent guide, two stages for documentation checks and an agent workflow study in docs/reports/.
- [2026-12-21] ingest | orient.py shows the short commit ID. Updated the layout and linked the [experiment](../reports/2026-12-21-orient.md).
- [2026-12-21] ingest | Added the optional [agent queue](../guides/agent-queue.md), offline checks and layout entries.
- [2026-12-21] ingest | Added local system JSON export in Settings and the [experiment report](../reports/2026-12-21-autonomous-development-experiment-03.md).
- [2026-12-21] ingest | Updated the [queue guide](../guides/agent-queue.md), recovery, review and local measurements. See [Experiment 04](../reports/2026-12-21-autonomous-development-experiment-04.md).
- [2026-12-21] wip | Better evidence for the [agent queue](../guides/agent-queue.md): failed test names, hidden checks, a Guard timing test by growth, finished specs, a ruleset for `main`. Branch claude/beautiful-dijkstra-x3gv30. Next: the owner imports the ruleset.
- [2026-12-21] ingest | Added [Blind Test](../guides/blind-test.md) in Labs: two local models, votes without names, a scoreboard. Checked the chat-server, guard and test-harness pages; no text changed.
- [2026-12-22] ingest | Added [experiment 05](../reports/2026-12-22-autonomous-development-experiment-05.md): Blind Test from one request to green CI, and which check found which defect.
- [2026-12-22] ledger | The owner approved two backlog rows (B-20, B-21) and two decisions (D-18, D-19) for Blind Test.
- [2026-12-22] ingest | Fixed stale llama-server flags after an install, jobs that could start together, and stalled clients of the guarded address. Updated the chat-server and guard pages.
- [2026-12-22] ingest | The guarded address limits slow requests and clients that stop reading; the release lookup and --help run outside the shared lock. Updated the chat-server and guard pages.
- [2026-12-22] ingest | Multiple deletes read the folder once, a hidden Guard page asks nothing, an install waits for a running --help, unused code removed. Updated the chat-server and guard pages.
- [2026-12-22] ingest | CI runs the tests on each OS in parallel processes, and the audit job runs ruff (F rules only). Updated the test-harness page.
- [2026-12-22] ingest | A normal start installs no packages; developers install pytest and coverage with one command, and `dev-setup.ps1` runs it. Updated the test-harness page.
- [2026-12-22] ingest | The package check and the hints of `dev-setup.ps1` are right again (they read the wrong folder and named `pip`), and a `.bat` start with a good `.venv` has a test. No wiki page changed.
- [2026-12-22] ingest | Added a starter file that sets up an agentic workflow in another project (docs/learn/). No wiki page changed.
- [2026-12-23] ingest | Compare models and the OCR and speech engines no longer run at the same time: each is refused while the other holds a model. No wiki page changed.
- [2026-12-23] ledger | The owner approved closing B-18 (Windows CI has been green and takes 4 to 5 minutes) and B-20 (PR 52), a shorter B-07 (the Guard timing test was reworked) and a new row, B-22.
- [2026-12-23] ingest | Compare models and a model download do not run at the same time, also from a terminal, and a comparison or a blind test sees a model that `serve` runs: both by lock files beside the state file (`launchpad/utils/state.py`). Checked the test-harness page; no text changed.
- [2026-12-23] ingest | Speed estimates on a Mac use the memory bandwidth of its own Apple chip, with the Apple page of each number in `launchpad/utils/bench.py`. No wiki page changed.
- [2026-12-23] ingest | Home shows the processor load per core on macOS, where there is no percentage of use. No wiki page changed.
- [2026-12-23] ledger | The owner approved closing B-13 (PR 53), B-15 (PR 54), B-21 and B-22 (PR 55), a longer B-07 (the OCR engine's port) and two new rows, B-23 and B-24.
- [2026-12-24] ingest | A stricter test harness: a test fails for what it did not see (background threads, server handlers, the internet), made-up inputs from a fixed seed, broken web answers over a real socket, `--shuffle`, a coverage floor of 90 and `launchpad/tools/mutate.py`. The faults it found are fixed, one of them in the Guard's log mode. Updated the test-harness and guard pages.
- [2026-12-24] ingest | Log mode warns about a tool call that cannot be read, as block mode refuses it. Block mode also checks a last streamed event with no blank line after it. `--jobs auto` starts two processes per CPU. The stand-in servers report their hidden faults to the test run (`launchpad/tests/faults.py`). Updated the guard and test-harness pages.
