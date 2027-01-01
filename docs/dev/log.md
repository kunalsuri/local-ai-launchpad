# Log

One line per event, newest last: `- [YYYY-MM-DD] kind | what happened`. Kinds: `ingest` (wiki pages updated after a
change), `lint` (the wiki checked), `restructure`, `wip` (work stopped unfinished: the branch and the next step).
Read the last lines with `python launchpad/tools/orient.py`. Never edit an old line.

- [2026-12-21] restructure | docs/dev is a wiki: index.md, log.md, wiki/ (guard, chat-server, test-harness); tools wiki.py and orient.py
- [2026-12-21] restructure | Shorter agent guide, two stages for documentation checks and an agent workflow study in docs/reports/.
- [2026-12-21] ingest | orient.py shows the short commit ID. Updated the layout and linked the experiment.
- [2026-12-21] ingest | Added the optional agent queue, offline checks and layout entries.
- [2026-12-21] ingest | Added local system JSON export in Settings and the experiment report.
- [2026-12-21] ingest | Updated the queue guide, recovery, review and local measurements. See Experiment 04.
- [2026-12-21] wip | Better evidence for the agent queue: failed test names, hidden checks, a Guard timing test by growth, finished specs, a ruleset for `main`. Branch claude/beautiful-dijkstra-x3gv30. Next: the owner imports the ruleset.
- [2026-12-21] ingest | Added [Blind Test](../guides/blind-test.md) in Labs: two local models, votes without names, a scoreboard. Checked the chat-server, guard and test-harness pages; no text changed.
- [2026-12-22] ingest | Added experiment 05: Blind Test from one request to green CI, and which check found which defect.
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
- [2026-12-24] restructure | PR 1 of the release plan ([spec](specs/release-foundation.md)): removed the agent queue, the starter file, the method page, the reports, the finished MLflow experiment and the file organizer (73b8f08 keeps them). B-01 to B-04 moved to the roadmap.
- [2026-12-24] ingest | Open WebUI 0.14.3; CI's audit job says when an app has a newer version. Functions that only tests called left the program. Updated the test-harness page; checked the guard page, no text changed.
- [2026-12-24] ingest | Test servers get their port from `fakes.free_port()`, after a port race failed Windows CI. Updated the test-harness page.
- [2026-12-24] ingest | The setup page and the terminal say when an installed Open WebUI or MLflow is older than its recipe, and offer the update; MLflow 3.19.0. Checked the guard page, no text changed.
- [2026-12-25] ingest | A cloud session prepares Python at its start; `.claude/skills/` holds copies of the skills; CI starts a real llama-server and sends it one chat through the Guard, and a weekly run does it with the latest stable release. Updated the test-harness page.
- [2026-12-25] ingest | One version source (`term.VERSION`) with `--version`, a changelog, a release checklist and the first real README screenshot. No wiki page changed.
- [2026-12-25] ingest | A page gets the setup page's token for a one-time code, and every `/api/` request needs it (D-20). The guarded address stays open. Updated the guard page.
- [2026-12-25] ingest | One model in memory for serve, compare and the speed test; "Tight fit" ratings; our engines get a port that is already bound; the Guard logs GET requests with a limit per path. Updated the chat-server, guard and test-harness pages.
- [2026-12-25] ingest | The Guard's 2 MB timing test compares the rules with a reference rule on the same text, after it failed on one CI CPU. Updated the test-harness page.
- [2026-12-25] ingest | The setup server's class App is split by topic, the OCR and transcribe engines share one host, and coverage counts the programs that tests start. New page: ui-server. Updated the test-harness page.
- [2026-12-26] ingest | The changelog gives 0.1.0 its release date. No wiki page changed.
- [2026-12-26] ingest | Two tests failed in CI on busy machines: the retry test counts only its own thread's waits, and the Guard's 2 MB timing test takes the median of per-turn ratios. Checked the guard page, no text changed.
- [2026-12-26] ingest | The answer about whisper.cpp reads the jobs before the files, so a finished download or install is never shown without its files. Checked the ui-server page, no text changed.
- [2027-01-01] ingest | Two designs for every page (`launchpad/ui/designs/`), DESIGN.md in the root, page scripts of the tests in `pages/` and `browser/`, README for the public debut. The plan is done and removed (Git keeps it). Updated the test-harness page; checked the guard and ui-server pages.
- [2027-01-01] ingest | Two tests had a race in CI: the transcribe stand-in closes its stream before it answers, and the conflict matrix waits until the download threads ended. The changelog dates 0.1.0 to 2027-01-01. Checked the ui-server page, no text changed.
- [2027-01-01] ingest | New user page `docs/how-it-is-built.md`: the agent method in simple words, for people and agents (the longer method page went on 2026-12-24). Getting started says how to get the project, with Git or as a ZIP. No wiki page changed.
- [2027-01-01] ingest | One method page for agents with a process and a sequence diagram (`.agents/reference/method.md`), a review skill with a reviewer that cannot edit, denied commands, and plans with packages and locks (`wiki.py lint`, `orient.py`). Checked the test-harness page, no text changed.
- [2027-01-01] ingest | A race in the coverage job: SIGTERM during the exit of a stand-in broke its coverage data (`launchpad/tests/faults.py`). Updated the test-harness page (a trap).
- [2027-01-01] ingest | The 2 MB timing test of the Guard takes its samples in small turns; a made-up machine that changes its speed checks the verdicts. The limits are the same. Updated the test-harness page (timing tests).
- [2027-01-01] ingest | The growth check of the Guard rules times four windows of text in one piece: inside one window a CI processor hid a pattern without a bound. The limit is the same. Updated the Guard page (windows) and the test-harness page (timing tests).
