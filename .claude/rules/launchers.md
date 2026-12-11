---
paths:
  - "launchpad.*"
  - "launchpad/scripts/**"
---

# Launchers (loaded when you touch the root `launchpad.*` files or `launchpad/scripts/`)

- There is one launcher, `launchpad`, for Windows, macOS and Linux (`launchpad.bat`, `launchpad.command`, `launchpad.sh` in the repository root); a new
  command is a word after it (D-09), not a new file. It goes through the
  bootstrap in `launchpad/scripts/lib/` so it runs on the project's own Python, never the system's (D-08). Only the bootstrap names `uv`.
- A launcher returns the tool's exit status (rule 7): save `$?` or `%errorlevel%` before a pause or cleanup, then return it.
  `test_harness.TestLauncherExitStatus` enforces it.
- Every `.bat` sets `NoDefaultCurrentDirectoryInExePath=1` inside `setlocal` before its first command, and `where` searches
  `$PATH:` only.
- `.sh` and `.command` files have LF endings and mode `100755` in git; `.bat` and `.ps1` have CRLF (`.gitattributes`).
  Write them with the file tools, never a shell heredoc (rule 10), then check with `file`.
- Run `python launchpad/tests/run.py -k TestLaunchers -k TestProjectOwnPython -k TestLauncherExitStatus` after any change here.
