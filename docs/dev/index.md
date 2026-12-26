# docs/dev index: read this first

The catalogue of the project's memory between sessions. One line per page. The rules for this folder:
[README.md](README.md). Where the work stands now: `python launchpad/tools/orient.py`. What is known about one file:
`python launchpad/tools/wiki.py about <file>`.

## How the parts fit
- Launchers prepare Python and open the setup page. The UI in `launchpad/ui/` calls the local API in
  `launchpad/utils/ui_server.py` ([page](wiki/ui-server.md)). A fresh challenge identifies a running setup instance; a port or a saved process ID
  alone does not prove ownership.
- Discovery recommends files. The library indexes approved locations. A live transfer identifies an active download.
  Cache sizes use verified dimensions for three pinned hashes and estimates elsewhere.
- `chat_server.py` manages llama-server ([page](wiki/chat-server.md)). The Guard checks model access and traffic
  ([page](wiki/guard.md); limits on shared machines: [security guide](../guides/security.md)).
- OCR and speech run separately. The speech page allows the fixed capture module. Stopping a participating engine ends
  the recording; detach it before waiting for cleanup.
- Optional apps have separate environments. Audit alerts need review even when CI passes. Test dependency changes
  separately.

## Wiki: one page per part
- [The Guard](wiki/guard.md): network, agent and model checks, the signed log, traces
- [The chat server](wiki/chat-server.md): "Start the Model", one llama-server, its password and its stop
- [The setup server](wiki/ui-server.md): routes, the token, one class per topic, what is busy, the engines' host
- [The test harness](wiki/test-harness.md): run.py, the tested record, the push hook, CI

## Ledger
- [Decisions](decisions.md): what the owner decided, binding. Read the index table at the top
- [Backlog](backlog.md): what was found and not fixed, by area
- [Features](features.md): what ships, with its code and docs
- [Log](log.md): one line per event, newest last
- [Specs](specs/README.md): the plan of work that spans sessions, and the template

## Maps
- [Layout](layout.md): every file, one line each (a test keeps it true)
- [Roadmap](roadmap.md): ideas the owner may choose next
