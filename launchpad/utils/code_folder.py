"""local-ai-launchpad: save opencode.json into a folder the user typed, and open a terminal there with OpenCode.

The browser cannot give the setup page a real folder path, so the user types it. That text is untrusted data:
  - it is never put through a shell: a terminal is started as an argument list (no shell), and where a shell or
    PowerShell or AppleScript has to read the folder inside one command text, it is quoted for that language;
  - opencode.json is created with exclusive-create mode, so a file that exists (or appears a moment later) is never
    overwritten, and opencode.jsonc counts as the same file;
  - the folder must exist, be typed in full, and must not be the home folder, the top of a drive or the launchpad's own
    folder (OpenCode would then pick the file up for every project below it, or the launchpad would change itself).
The text of the file and the start command come from the server's own clients.coding(), never from a request.

Python standard library only.
"""
from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

NAMES = ("opencode.json", "opencode.jsonc")
# Linux: the terminal programs tried, in this order, and how each is told to run a program with its arguments.
LINUX_TERMINALS = (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"),
                   ("xfce4-terminal", "-x"), ("xterm", "-e"))
WINDOWS_SHELLS = ("powershell", "pwsh")
EXAMPLES = {"Darwin": "/Users/you/my-project", "Windows": "C:\\Users\\you\\my-project"}


def example_folder(system: str) -> str:
    """A folder to show as a hint: made of nothing about this user."""
    return EXAMPLES.get(system, "/home/you/my-project")


def _exists_there(folder: Path) -> str:
    """The name of opencode.json or opencode.jsonc if either is in `folder` (a link counts, even a dangling one)."""
    for name in NAMES:
        p = folder / name
        if p.exists() or p.is_symlink():
            return name
    return ""


def check_folder(folder, home: str, project_root: str):
    """-> (resolved folder Path, "") or (None, a plain reason that says what to do)."""
    if not isinstance(folder, str) or not folder.strip():
        return None, "Type the folder of your project first, in full (for example " + example_folder("Linux") + ")."
    folder = folder.strip()
    if any(ord(c) < 32 for c in folder):
        return None, "That folder name has a control character in it (such as a new line). Type a plain folder path."
    if not (os.path.isabs(folder) or (len(folder) > 2 and folder[1] == ":" and folder[2] in "\\/")):
        return None, "Type the folder in full, starting from the top (not a short or relative name such as ~ or .)."
    try:
        p = Path(folder).resolve()
    except (OSError, RuntimeError, ValueError):
        return None, "That folder could not be read. Check the path."
    if not p.exists():
        return None, f"{p} does not exist. Make the folder first, or type the folder of an existing project."
    if not p.is_dir():
        return None, f"{p} is not a folder. Type the folder that holds your project."
    if p.parent == p:
        return None, "That is the top of a drive. Type your project's own folder instead."
    try:
        if home and p == Path(home).resolve():
            return None, "That is your home folder. Type your project's own folder instead, so OpenCode's settings " \
                         "stay with one project."
        if project_root:
            root = Path(project_root).resolve()
            if p == root or root in p.parents:
                return None, "That is the folder of local-ai-launchpad itself. Type the folder of your own project."
    except (OSError, RuntimeError, ValueError):
        return None, "That folder could not be compared with the home folder. Check the path."
    return p, ""


def save_config(folder, text: str, home: str, project_root: str) -> dict:
    """Write `text` as opencode.json in `folder`. Never overwrites. -> {"ok": True, "path"} or {"error"}."""
    p, why = check_folder(folder, home, project_root)
    if p is None:
        return {"error": why}
    there = _exists_there(p)
    refused = {"error": f"{there} is already in {p}, so nothing was written and it was not changed. The settings shown "
                        "on this page can be merged into it by hand."}
    if there:
        return refused
    target = p / NAMES[0]
    try:
        with open(target, "x", encoding="utf-8", newline="") as f:
            f.write(text)
    except FileExistsError:
        return refused
    except OSError as e:
        return {"error": f"Could not write {target}: {e.strerror or e}. Check that you may write in that folder."}
    return {"ok": True, "path": str(target)}


def _ps_quote(text: str) -> str:
    """A PowerShell single-quoted string: each quote that could end it (the straight one and the four typographic
    ones, U+2018 to U+201B) is doubled."""
    for q in ("'", chr(0x2018), chr(0x2019), chr(0x201A), chr(0x201B)):
        text = text.replace(q, q + q)
    return "'" + text + "'"


def _applescript_string(text: str) -> str:
    """Inside an AppleScript "..." string only the backslash and the double quote mean anything."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _choose(system: str, which):
    """-> (kind, program path, flag, looked): the first terminal program found, and every one looked for and missed."""
    looked = []
    if system == "Darwin":
        names = [("osascript", "")]
    elif system == "Windows":
        names = [(n, "") for n in WINDOWS_SHELLS]
    else:
        names = list(LINUX_TERMINALS)
    for name, flag in names:
        at = which(name)
        if at:
            return name, at, flag, looked
        looked.append(name)
    return "", "", "", looked


def terminal_program(system: str, which) -> tuple:
    """-> (name to show, programs looked for and not found). Terminal is the app macOS opens through osascript."""
    name, _, _, looked = _choose(system, which)
    return ("Terminal" if name == "osascript" else name), looked


def terminal_argv(system: str, folder: str, start_cmd: str, which) -> tuple:
    """-> (argument list or None, programs looked for and not found). A terminal that was found (rule 3), running
    `start_cmd` in `folder`. The folder is quoted for the language that reads it; it is never a separate shell."""
    name, at, flag, looked = _choose(system, which)
    if not name:
        return None, looked
    if system == "Darwin":
        shell = f"cd {shlex.quote(folder)} && {start_cmd}"
        return [at, "-e", f'tell application "Terminal" to do script "{_applescript_string(shell)}"',
                "-e", 'tell application "Terminal" to activate'], looked
    if system == "Windows":
        return [at, "-NoExit", "-Command", f"Set-Location -LiteralPath {_ps_quote(folder)}; {start_cmd}"], looked
    return [at, flag, "bash", "-lc", f"cd {shlex.quote(folder)} && {start_cmd}; exec bash"], looked


def open_terminal(system: str, folder, start_cmd: str, which, home: str, project_root: str) -> dict:
    """Open a terminal in `folder` (which must already hold opencode.json or opencode.jsonc) and run OpenCode there.
    -> {"ok": True, "program", "cmd"} or {"error"}."""
    p, why = check_folder(folder, home, project_root)
    if p is None:
        return {"error": why}
    if not _exists_there(p):
        return {"error": f"There is no opencode.json in {p}. Save opencode.json there first, then open the terminal."}
    argv, looked = terminal_argv(system, str(p), start_cmd, which)
    if argv is None:
        return {"error": "No terminal program was found to open (looked for: " + ", ".join(looked) + "). Open a "
                         f"terminal yourself, go to {p} and run the command shown on this page."}
    extra = ({"creationflags": getattr(subprocess, "CREATE_NEW_CONSOLE", 0)} if system == "Windows"
             else {"start_new_session": True})
    try:
        subprocess.Popen(argv, cwd=str(p), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **extra)
    except OSError as e:
        return {"error": f"Could not start {os.path.basename(argv[0])}: {e.strerror or e}. Open a terminal yourself, "
                         f"go to {p} and run the command shown on this page."}
    program, _ = terminal_program(system, which)
    return {"ok": True, "program": program, "cmd": f"cd {p} && {start_cmd}"}
