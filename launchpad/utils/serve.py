"""local-ai-launchpad: pick a .gguf model and an interface with the arrow keys, then serve it with llama-server.

This is the one `serve` for Windows, macOS and Linux (it replaced a Unix script and a PowerShell script, the same program
written twice). Python standard library only. What it does, in order:

  1. judges EXTRA_ARGS (chat_server.unsafe_extra: no network --host unless LP_ALLOW_LAN=1, no flag that makes
     llama-server download a model, only flags on the allowlist unless LP_ALLOW_ANY_ARGS=1), before anything starts
  2. finds llama-server (hardware.find_llama_server) and lists the models (local_models.scan: a split model is one
     model, listed once; a set with a part missing, a projector and an unfinished download are not models)
  3. asks for a model and an interface: arrow keys on a terminal, one number per line when stdin is not a terminal
  4. builds the llama-server command: --host 127.0.0.1 always, the page's own interface (--path), the model's vision
     projector (only when this llama-server lists --mmproj), the settings saved on the setup page, then EXTRA_ARGS
  5. runs it behind the guard (guard_run.py), unless LP_GUARD=0 or LP_ALLOW_LAN serves it to the network

Settings (all optional, environment variables; docs/reference.md#configuration lists them):
  MODELS_DIR, LLAMA_SERVER, PORT (8080), UI (default | translation | tasks), OPEN_BROWSER (1), EXTRA_ARGS, LP_GUARD.
There is no KILL_EXISTING: stopping every llama-server on the computer needs a process-killing program this project does
not start, and a busy port is reported by name (guard_run) so you decide what to stop.
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import chat_server
import guard
import guard_run
import hardware
import local_models
import model_setup
import one_model
import state
import term
from term import Style, err, init_style, say

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/
UI_NAMES = ("llama.cpp Default", "Translation", "Tasks")
UI_KEYS = ("default", "translation", "tasks")
UI_NOTES = ("built-in chat", "translator", "summarize, explain code, rewrite")
HELP_HINT = "up/down move, enter select, q quit"
MMPROJ_IN_HELP = re.compile(r"(^|[\s,])--mmproj([\s,]|$)")


# --- Keys and the menu -------------------------------------------------------------------------------------------
def decode_key(first: str, more) -> str:
    """One key press -> "up", "down", "enter", "quit" or "" (anything else). `first` is the first character read and
    `more()` returns the next one waiting, or "" when none is: a bare Escape is "quit", an arrow key is Escape plus two
    characters on a terminal (`[A`, or `OA` in application mode) and a null or 0xE0 prefix plus one on a Windows console."""
    if first in ("\r", "\n"):
        return "enter"
    if first in ("q", "Q", "\x03"):
        return "quit"
    if first in ("k", "K"):
        return "up"
    if first in ("j", "J"):
        return "down"
    if first in ("\x00", "\xe0"):
        return {"H": "up", "P": "down"}.get(more(), "")
    if first == "\x1b":
        a = more()
        if not a:
            return "quit"
        return {"[A": "up", "[B": "down", "OA": "up", "OB": "down"}.get(a + more(), "")
    return ""


class Keys:
    """Reads decoded key presses from the terminal, and puts the terminal back as it was (use it in a `with`)."""

    def __enter__(self):
        self.windows = platform.system() == "Windows"
        if not self.windows:
            import termios
            import tty
            self.fd = sys.stdin.fileno()
            self.saved = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)                       # Ctrl-C still raises KeyboardInterrupt
        return self

    def __exit__(self, *_):
        if not self.windows:
            import termios
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)

    def char(self, wait: float | None) -> str:
        if self.windows:
            import msvcrt
            if wait is not None and not msvcrt.kbhit():
                time.sleep(wait)
                if not msvcrt.kbhit():
                    return ""
            return msvcrt.getwch()
        import select
        if wait is not None and not select.select([self.fd], [], [], wait)[0]:
            return ""
        return os.read(self.fd, 1).decode("utf-8", "ignore")

    def read(self) -> str:
        return decode_key(self.char(None), lambda: self.char(0.05))


def menu_select(title: str, items: list, notes: list, keys, out=None) -> int | None:
    """Show an arrow-key menu -> the chosen index, or None when the user quits. `keys.read()` gives "up", "down", "enter"
    or "quit". The menu collapses once chosen, so the next step starts on a clean screen."""
    out = out or sys.stdout
    cyan = "\033[36m" if Style.on else ""
    last = len(items) - 1

    def draw(sel: int) -> None:
        for i, (item, note) in enumerate(zip(items, notes)):
            if i == sel:
                out.write(f"  {Style.ORANGE}{Style.B}> {item:<42}{Style.R} {cyan}{note:>8}{Style.R}\033[K\n")
            else:
                out.write(f"    {Style.D}{item:<42} {note:>8}{Style.R}\033[K\n")
        out.flush()

    out.write(f"  {Style.B}{title}{Style.R}  {Style.D}{HELP_HINT}{Style.R}\n\n\033[?25l")
    sel = 0
    try:
        draw(sel)
        while True:
            key = keys.read()
            if key == "enter":
                break
            if key == "quit":
                return None
            sel = max(0, sel - 1) if key == "up" else min(last, sel + 1) if key == "down" else sel
            out.write(f"\033[{len(items)}A")
            draw(sel)
    finally:
        out.write(f"\033[{len(items) + 2}A\033[J\033[?25h")        # collapse (items, blank line, heading), show the cursor
        out.flush()
    return sel


# --- What to serve -----------------------------------------------------------------------------------------------------
def list_models(models_dir) -> list:
    """[(file name, size in bytes)] of the models the folder holds, by name: only whole models (local_models.scan), a
    split model once, under the name of its first part and sized as the whole set."""
    found = [(e["id"], e["size"]) for e in local_models.scan(models_dir) if e["kind"] == "model"]
    return sorted(found, key=lambda m: m[0].lower())


def ask_number(label: str, count: int, default: int | None = None) -> int | None:
    """Non-interactive choice: one 1-based number on a line of stdin -> its 0-based index, or None when it is not one."""
    line = sys.stdin.readline().strip()
    if not line and default is not None:
        return default
    return int(line) - 1 if line.isdigit() and 1 <= int(line) <= count else None


def choose(models: list, ui_choice: str, interactive: bool, models_dir) -> tuple:
    """-> (model index, interface index, exit status). The status is None to go on."""
    sizes = [term.human_size(size) for _, size in models]
    keys = Keys() if interactive else None
    if interactive:
        say()
        say(f"  {Style.ORANGE}{Style.B}* local-ai-launchpad{Style.R}  {Style.D}local model server{Style.R}")
        say(f"  {Style.D}{models_dir}{Style.R}")
        say()
        with keys:
            picked = menu_select("Choose a model", [m[0] for m in models], sizes, keys)
        if picked is None:
            return 0, 0, 0
    else:
        picked = ask_number("model", len(models))
        if picked is None:
            say("Invalid model choice")
            return 0, 0, 1
    if interactive:
        say(f"  {Style.GREEN}ok{Style.R} {Style.D}Model{Style.R}      {Style.B}{models[picked][0]}{Style.R}")
    ui_idx = UI_KEYS.index(ui_choice) if ui_choice in UI_KEYS else -1
    if ui_idx < 0:
        if interactive:
            say()
            with keys:
                ui_idx = menu_select("Choose an interface", list(UI_NAMES), list(UI_NOTES), keys)
            if ui_idx is None:
                return picked, 0, 0
        else:
            ui_idx = ask_number("interface", len(UI_KEYS), default=0)
            if ui_idx is None:
                say("Invalid interface choice")
                return picked, 0, 1
    say(f"  {Style.GREEN}ok{Style.R} {Style.D}Interface{Style.R}  {Style.B}{UI_NAMES[ui_idx]}{Style.R}")
    return picked, ui_idx, None


# --- The command -------------------------------------------------------------------------------------------------------
def server_help(server: str) -> str:
    """What this llama-server prints for --help (empty when it cannot be run)."""
    return hardware.run_cmd([server, "--help"])


def build_args(model: Path, port: str, ui_key: str, models_dir: Path, server: str, extra: list) -> list:
    """The arguments llama-server gets, in this order: the model, this computer only, the port, the page's own
    interface, the model's vision projector, the settings saved on the setup page, and EXTRA_ARGS (so they still win)."""
    args = ["-m", str(model), "--host", "127.0.0.1", "--port", port]
    if ui_key != "default":                              # translation, tasks: a page of this project, served with --path
        page = Path(__file__).resolve().parent.parent / "ui" / ui_key
        if (page / "index.html").is_file():
            args += ["--path", str(page)]
        else:
            say(f"{Style.RED}{UI_NAMES[UI_KEYS.index(ui_key)]} UI not found at {page}, using the default.{Style.R}")
    projector = local_models.projector_for(models_dir, model.name)
    if projector:                                        # the same repo as the model; only if this llama-server takes it
        if MMPROJ_IN_HELP.search(server_help(server)):
            args += ["--mmproj", str(models_dir / projector)]
            say(f"  {Style.D}Image support{Style.R} {projector}")
        else:
            say(f"  {Style.D}Image support file found, but this llama-server has no --mmproj: not loaded{Style.R}")
    os.environ["LLAMA_SERVER"] = server                  # the settings are checked against the server run below
    saved = model_setup.profile_args(model.name)
    if saved:
        say(f"  {Style.D}Settings saved on the setup page:{Style.R} {' '.join(saved)}")
        args += saved
    return args + extra


def last_value(args: list, flag: str, default: str) -> str:
    """The value of flag that llama-server will get: the last one given (a flag may come in twice, the later wins)."""
    value = default
    for i, arg in enumerate(args):
        if arg == flag:
            value = args[i + 1] if i + 1 < len(args) else ""
        elif arg.startswith(flag + "="):
            value = arg[len(flag) + 1:]
    return value


def serve_host(args: list) -> str:
    """The --host llama-server will get."""
    return last_value(args, "--host", "127.0.0.1")


def open_when_ready(port: int, url: str) -> None:
    """Open the browser once /health answers OK (the guard's 502 before llama-server is up is not 'ready')."""
    def wait() -> None:
        for _ in range(120):
            answer = chat_server.http_get(port, "/health", timeout=2)
            if answer and 200 <= answer[0] < 300:
                webbrowser.open(url)
                return
            time.sleep(1)
    threading.Thread(target=wait, daemon=True).start()


def missing_server() -> int:
    say(f"{Style.RED}Could not find llama-server.{Style.R}")
    say(f"Looked in: $LLAMA_SERVER, your PATH, {ROOT / 'bin'}, ~/llama.cpp/build/bin")
    say()
    say(term.install_llama_line(platform.system()))
    say()
    say("Or install llama.cpp yourself and put it on your PATH or in " + str(ROOT / "bin") + " (see README.md), or run:")
    say("  LLAMA_SERVER=/path/to/llama-server serve" if platform.system() != "Windows"
        else '  $env:LLAMA_SERVER = "C:\\path\\to\\llama-server.exe"')
    return 1


def main(argv=None) -> int:
    argparse.ArgumentParser(prog="serve", description=(__doc__ or "").split("\n\n")[0]).parse_args(argv)
    guard_run.safe_output()
    init_style()
    environ = os.environ
    models_dir = Path(environ.get("MODELS_DIR") or ROOT / "models")
    port = environ.get("PORT") or "8080"
    if not (port.isdigit() and 0 < int(port) < 65536):
        err("PORT must be a number from 1 to 65535.")
        return 2
    extra = str(environ.get("EXTRA_ARGS") or "").split()
    why = chat_server.unsafe_extra(extra, environ)
    if why:
        err(why)
        return 2
    server = hardware.find_llama_server()
    if not server:
        return missing_server()
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if interactive:
        model_setup.weekly_prompt()                       # silent unless set up before and the check is due
    models = list_models(models_dir)
    if not models:
        say(f"{Style.RED}No .gguf models found in {models_dir}{Style.R}")
        say(f"Not sure which model suits your machine? {Style.B}launchpad setup{Style.R} picks one for you.")
        if interactive and input("Run it now? [Y/n] ").strip().lower() not in ("n", "no"):
            return model_setup.main([])
        return 1
    picked, ui_idx, status = choose(models, (environ.get("UI") or "").lower(), interactive, models_dir)
    if status is not None:
        return status
    name = models[picked][0]
    url = f"http://127.0.0.1:{port}"            # not localhost: that can be ::1 first, where the guard does not listen
    with state.serve_lock() as marked:        # held first, then checked: two that start at once cannot both run
        why = one_model.refusal_to_serve(marked)
        if why:
            err(why)
            return 1
        say()
        say(f"  {Style.GREEN}*{Style.R} Loading {Style.B}{name}{Style.R}")
        say(f"  {Style.D}Serving at{Style.R} {url}  {Style.D}(Ctrl+C to stop){Style.R}")
        say()
        if environ.get("OPEN_BROWSER", "1") == "1":
            open_when_ready(int(port), url)
        args = build_args(models_dir / name, port, UI_KEYS[ui_idx], models_dir, server, extra)
        if not marked:
            say(f"  {Style.D}Could not mark this model as running: the setup page will not see it before a "
                f"comparison or a blind test.{Style.R}")
        return run_server(server, args, port, models_dir / name, environ)


def call_server(server: str, args: list, port: str) -> int:
    """Run llama-server without the guard -> its exit status. Its process is recorded until it has ended: if serve is
    killed, the next start can still see it (one_model.orphan)."""
    with subprocess.Popen([server] + args) as proc:
        one_model.record(proc.pid, port)
        try:
            return proc.wait()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            if proc.poll() is not None:
                one_model.forget(proc.pid)


def run_server(server: str, args: list, port: str, model: Path, environ) -> int:
    """Run llama-server, behind the guard unless it is off -> its exit status."""
    if environ.get("LP_GUARD", "1") == "0":
        say(f"  {Style.RED}The guard is OFF{Style.R}{Style.D} (LP_GUARD=0): requests are not checked or logged.{Style.R}")
        guard.record_guard_off()
    elif serve_host(args) not in ("127.0.0.1", "localhost", "::1"):
        # LP_ALLOW_LAN: llama-server listens on the network. The guard listens on this computer only, and llama-server's
        # key would be one nobody has, so it is not used.
        say(f"  {Style.RED}The guard is OFF: LP_ALLOW_LAN serves the model to your network directly.{Style.R}")
    else:
        return guard_run.main(["--port", port, "--model", str(model), "--server", server, "--"] + args)
    try:
        return call_server(server, args, last_value(args, "--port", port))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    term.require_python()
    sys.exit(main())
