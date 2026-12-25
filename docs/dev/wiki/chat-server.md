---
sources: [launchpad/utils/chat_server.py, launchpad/scripts/lib/linux_parent.py]
tests: [launchpad/tests/test_chat_server.py, launchpad/tests/fake_llama_server.py]
decisions: []
checked_at: 73b87a1
---
# The chat server ("Start the Model")

Runs llama-server for one model and reports on it. Full text: the module docstring of
`launchpad/utils/chat_server.py`. User view: [Home in the setup page guide](../../setup-page.md#home-).

## What it does
- Builds the same command as `serve`: `llama-server -m MODEL --port PORT` plus `EXTRA_ARGS` (`launchpad/utils/serve.py`).
- `ChatServer` starts, watches and stops that one process. It keeps the last output lines in memory.
- Gives llama-server a new password each run (`--api-key`, only if its `--help` lists it). The Guard's address sends
  it upstream, so a page that finds llama-server's own port cannot skip the Guard.
- Uses `--api-key-file` when llama-server has it, so the password is not in the process list.

## What must stay true
- It stops only the process it started. Never "stop every llama-server".
- Stopping is the same on every OS: `terminate()`, then `kill()`. No POSIX signal is named.
- A busy port is never taken over: it says who uses it, where it looked, and offers the next free port.
- No command is shown or run unless llama-server was found (rule 3; `find_llama_server` in
  `launchpad/utils/hardware.py`).
- Only one model is in memory. The setup page's chat holds a `serve` lock while its process lives (`mark`), and `serve`,
  a comparison and a speed test ask `launchpad/utils/one_model.py` after they take their own lock. The page's chat
  itself does not ask.

## Traps
- Our own engines get a port that is already bound (`hold_port`, `handover`). On Windows the engine first prints its
  process id: a venv's `python.exe` runs the interpreter as a child, so the id of the started process is the wrong one.
- llama-server and whisper-server take no socket. When another program takes their port before they are ready, they
  start again on another one (`PORT_RETRIES`).
- `help_flags` remembers the flags for the program's file, not for its path: an install puts a new build at the same
  path. An empty answer is a `--help` that failed, so it is asked again after `NO_FLAGS_RETRY_S`,
  on a thread of its own (`_start_retry`): it may hang as the last one did.
- `help_running` is held while `--help` runs. An install holds it while it replaces the files (`Installer.replacing`).
- A start calls `help_flags(patient=True)`. It waits for the whole `--help`, and uses
  no failed answer of one that began before it. Without the flags llama-server would start without its password.
- Linux protects the direct child when the launcher exits (`launchpad/scripts/lib/linux_parent.py`). Native Windows and
  macOS forced exits are not yet checked (see the backlog).
- Tests use `fake_llama_server.py`, a real localhost process. They do not need llama.cpp.
