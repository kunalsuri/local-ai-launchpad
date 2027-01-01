---
sources: [launchpad/utils/guard.py, launchpad/utils/guard_run.py, launchpad/utils/guard_rules.json, launchpad/ui/guard/index.html]
tests: [launchpad/tests/test_guard.py, launchpad/tests/test_guard_run.py, launchpad/tests/test_guard_traces.py]
decisions: [D-03, D-07, D-09, D-20]
checked_at: 1cf3ed9
---
# The Guard

Watches what the local AI does and reports it on the Guard page (`/guard`). Full text: the module docstring of
`launchpad/utils/guard.py`. User view: [security guide](../../guides/security.md).

## What it does
- **Network:** reads llama-server's own sockets (and whisper-server's while the setup page runs it) every few seconds
  with the OS's tools. A connection that leaves the computer, or a port others can reach, is an alert.
- **Agent:** `AuditProxy` is a localhost address in front of llama-server. It checks each reply and tool call against
  `guard_rules.json`. Log mode (the default) only reports; block mode stops a tool call that breaks an alert rule.
- **Model:** checks the chat template stored in the model file for hidden instructions, addresses and invisible
  characters.
- **Log:** each line has an HMAC over the line and the line before it (`verify_log`). The log rotates; the chain runs
  across the files (`verify_chain`).
- **GET requests** are not checked, but logged with a limit per path and status (`Guard.saw_get`, `GET_EVERY`,
  `GET_KEYS`), without the query. Their kind is `get`, so counts of model requests stay true.
- **Traces:** each exchange can go to a local MLflow (`TraceExporter`); on by default, with a switch (D-07).

## What must stay true
- Standard library only. It runs no program itself: the caller gives it `which()` and `run()`.
- It talks only to 127.0.0.1.
- A check that could not run is a warning that says where it looked (rule 5).
- Speech programs are watched for network only, not audio or text (D-03).
- The guarded address asks for no key, so other accounts can use it (D-20). The log export needs the setup page's token.
- Programs that talk to llama-server's own port, not the guarded address, are not checked. The page says so.

## Traps
- Write in 64 KB chunks (`CHUNK`, rule 9); read a request body before you refuse it (rule 8).
- Three limits stop a client from holding a thread for good. `IDLE_TIMEOUT` and `REQUEST_TIMEOUT` are for the request
  (`_RequestReader`); `forward` then sets `ANSWER_TIMEOUT`, which is long, because a program may read slowly.
- Lines of a streamed reply end at CR LF, LF or CR only (`_sse_lines`). `str.splitlines()` also splits at characters that JSON
  may hold unescaped, such as U+2028: a tool call with one in it was cut in two and log mode did not report it.
- A tool call that cannot be read (`UNREADABLE`) is refused in block mode and a warning in log mode. Only log mode forgives a
  cut end (`read_reply(stopped=True)`): a user who presses Stop leaves half an event.
- `json.loads` raises `RecursionError`, not `ValueError`, on JSON nested too deeply. Catch both, for requests, replies and
  the log's own files: one such request was once in no log.
- An unexpected error in `Guard.review` leaves a warning event with the kind of error only, and then goes on to the
  terminal (`forward`). So the test run still sees it as a fault.
- Block mode also judges what follows the last blank line of a stream (`relay_stream_checked`): it once passed that on unchecked.
- Whoever can read the log key can write a log that passes: the log is not proof against the user's own account.
- The Guard page asks nothing while its tab is hidden (`whileVisible`). The server checks on a thread of its own.
- `serve` prints Guard alerts through `Announcer` in `launchpad/utils/guard_run.py`.

- `scan` searches in windows of `LINE_MAX` plus `LINE_OVERLAP`, so the time of a whole scan always grows with the text.
  So a pattern without a bound does not show there: `test_guard.TestRules.growth` times each rule on a text of four
  windows that is not cut.

## Open work
`python launchpad/tools/wiki.py about launchpad/utils/guard.py` lists the open backlog rows.
