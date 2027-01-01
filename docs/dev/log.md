# Log

One line per event, newest last: `- [YYYY-MM-DD] kind | what happened`. Kinds: `ingest` (wiki pages updated after a
change), `lint` (the wiki checked), `restructure`, `wip` (work stopped unfinished: the branch and the next step).
Read the last lines with `python launchpad/tools/orient.py`. Never edit an old line.

- [2027-01-01] restructure | The public repository starts here, with version 0.1.0 and without the history of the private one. Older commits and pull requests that the decisions and the backlog name are in the private repository. Checked the four wiki pages.
- [2027-01-01] restructure | Audited the user pages in docs/ against the code and rewrote them in Simple Technical English, with test reports and repeated text removed. Corrected the address of the Translation and Decisions pages from the setup page (the guarded port), old screen labels and the Continue settings. Added that Blind Test runs without the Guard.
