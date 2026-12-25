"""local-ai-launchpad: runs llama-server behind the guard, for the serve scripts (utils/serve.py).

    python utils/guard_run.py --port PORT [--model FILE] --server LLAMA_SERVER -- LLAMA_SERVER_ARGUMENTS...

The arguments are the ones the serve script built (they may contain --host and --port; --port is replaced). This
program starts llama-server on a private port of its own with a password of its own (--api-key, when this build
lists that flag; the password goes in a private --api-key-file when this build lists that, so it is not in the process
list), and opens the guard's audit address on PORT and on no other port (it stops if PORT is taken), the port the user
asked for. A --host that is not this computer is refused (serve does not use the guard then). Every
request sent to PORT is passed on with the password added; a POST that llama-server answers is checked against
guard_rules.json and left as one line in the guard log (guard.py), while a GET or a refused request leaves no line. Programs that talk to the private
port without the password get 401. The password is not a secret from programs running as the same user: they can read
the key file or the process list (docs/guides/security.md).

It is the same guard the setup page runs (guard.Follow): the chat template of --model is checked once, and
llama-server's own network connections every few seconds. llama-server is started by chat_server.ChatServer, which
hides the password wherever llama-server's output repeats it. Each new warning or alert the guard records (a chat
template with hidden instructions, a connection that leaves this computer) is printed once, in plain ASCII and without
anything a model wrote (Announcer); it changes nothing about whether the model runs. Ctrl-C or SIGTERM stops llama-server and the audit
address; the exit status is llama-server's own (0 when it was stopped on request).

Python standard library only. It starts no program but llama-server, writes only through the guard (its log), and
listens and connects on 127.0.0.1 only.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from pathlib import Path

import chat_server
import external_apps
import guard
import state


def safe_output() -> None:
    """A character the console cannot show (a cp1252 console, a file) prints as ? instead of raising."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def say(text: str) -> None:
    """Print a line. Never raises: chat_server's reader thread echoes llama-server's output through this, and a reader
    that died on a failed print would leave llama-server's pipe to fill up and hang it."""
    try:
        print(text, flush=True)
    except Exception:                                           # noqa: BLE001 - a closed pipe, an unshowable character
        pass


SHOWN = 240             # characters of one event shown in the terminal (the log and the Guard page keep the whole text)
MAX_TEXTS = 500         # distinct texts the terminal remembers having printed; after that it prints no new ones


def plain(text) -> str:
    """One line of printable ASCII, cut at SHOWN: anything else (a control or escape character, another script) is
    dropped. Text taken from a model file or a model's output must not be able to write to the terminal."""
    kept = "".join(c for c in str(text) if " " <= c <= "~")
    return kept if len(kept) <= SHOWN else kept[:SHOWN - 3] + "..."


def event_text(event: dict) -> str:
    """What the terminal says about a warn or alert event of the guard. The text of an event can hold what a model
    wrote (the name of a tool it called) or what a model file holds (the key of a template), so an event about a model's
    reply is rebuilt from the rule's own words (its `what` and id in guard_rules.json); the matched text, the tool
    name, prompts and replies are never printed."""
    finding = event.get("finding")
    if event.get("kind") in ("agent", "blocked") and isinstance(finding, dict) and finding.get("what"):
        if event["kind"] == "blocked":
            return f"The guard blocked a tool call: {finding['what']} (rule {finding.get('id', '?')}). It was not run."
        where = "a tool call" if finding.get("in") == "tool call" else "a reply"
        return f"{finding['what']}, in {where} (rule {finding.get('id', '?')})."
    return str(event.get("text", ""))


class Announcer:
    """Prints the guard's new warn and alert events (guard.Guard.events) to the terminal, once per distinct text,
    so `serve` never says nothing while the Guard page and the log hold an alert. It only reports: whether the model
    starts or a call is blocked is the guard's mode, not this. `out` is a function taking one line (never raises)."""

    def __init__(self, g, out=say):
        self.g, self.out = g, out
        self.count = 0                      # events recorded so far that were looked at (counts never shrink)
        self.texts = set()                  # printed already (at most MAX_TEXTS: a run can last weeks)
        self.capped = False                 # the one line about the cap was printed

    def poll(self) -> None:
        g = self.g
        with g.lock:
            total = sum(g.counts.values())
            if total == self.count:
                return
            fresh = list(g.events)[-min(total - self.count, len(g.events)):]   # the list keeps the newest MAX_EVENTS only
            self.count = total
        for event in fresh:
            if event.get("severity") not in ("warn", "alert"):
                continue
            text = plain(event_text(event))
            if text and text not in self.texts:
                if len(self.texts) >= MAX_TEXTS:
                    if not self.capped:
                        self.capped = True
                        self.out("Guard: further guard messages are in the log and on the Guard page.")
                    continue
                self.texts.add(text)
                label = "alert" if event["severity"] == "alert" else "warning"
                self.out(f"Guard {label}: {text}")


def host_of(args: list) -> str:
    """The --host llama-server will listen on: the last one given ("--host X" or "--host=X"), "" when none."""
    host = ""
    for i, arg in enumerate(args):
        flag, eq, value = arg.partition("=")
        if flag.replace("_", "-") != "--host":
            continue
        host = value if eq else (args[i + 1] if i + 1 < len(args) else "")
    return host


def host_refusal(args: list) -> str:
    """Why the guard will not run for these arguments ("" when it will): llama-server would listen on the network,
    but the guard answers on this computer only and llama-server's key is known to nobody else."""
    host = host_of(args)
    if host in chat_server.LOOPBACK_HOSTS or not host:
        return ""
    return (f"llama-server was asked to listen on {host}, which the guard does not cover: it listens on this computer "
            "only, and a network address behind a key nobody has would be unusable. With LP_ALLOW_LAN=1 the launcher "
            "serves the model without the guard.")


def private_port(avoid: int) -> int:
    """A free port for llama-server that is not `avoid` (the guarded address, which is free too until it is opened)."""
    while True:
        port = chat_server.free_port()
        if port != avoid:
            return port


def stop_on_signals(stop: threading.Event) -> None:
    """Ctrl-C, SIGTERM and (macOS, Linux) SIGHUP, which closing the terminal sends, set `stop`. On Windows SIGBREAK
    (Ctrl-Break) is the one that arrives; a closed console window (CTRL_CLOSE_EVENT) is not mapped to any Python
    signal, so it ends this program without the cleanup."""
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())


def without_port(args: list) -> list:
    """args without any --port and its value (both "--port N" and "--port=N"): the private port is the launcher's
    choice, and a flag given twice would let the later one win."""
    kept, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg == "--port":
            skip = True
        elif not arg.startswith("--port="):
            kept.append(arg)
    return kept


def without_host(args: list) -> list:
    """args without any --host and its value ("--host X", "--host=X"; "_" read as "-", as llama.cpp does). Used once
    host_refusal has passed: chat_server gives llama-server its own HOST, and a second --host only made llama-server
    warn that the flag was given twice."""
    kept, skip = [], False
    for arg in args:
        flag = arg.partition("=")[0].replace("_", "-")
        if skip:
            skip = False
        elif flag == "--host":
            skip = "=" not in arg
        else:
            kept.append(arg)
    return kept


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="guard_run.py", description="Run llama-server behind the guard.",
                                 usage="guard_run.py --port PORT [--model FILE] --server PROGRAM [--server WORD ...] "
                                       "-- LLAMA_SERVER_ARGUMENTS...")
    ap.add_argument("--port", type=int, required=True, help="the port people and programs use (the guarded address)")
    ap.add_argument("--model", default="", help="the model file, whose chat template is checked")
    ap.add_argument("--server", action="append", default=[], help="the command that starts llama-server (repeat it "
                    "for a program followed by words before its arguments)")
    return ap


PORT_RETRIES = 3        # starts on another private port when somebody took the one chosen


def port_busy(cs, port: int) -> int:
    """Say what holds the guarded port (and a free one) -> the exit status 1."""
    busy = cs.busy(port)
    free = f" Port {busy['free_port']} is free." if busy["free_port"] else ""
    say(f"Port {port} is already in use by {busy['used_by'] or 'another program (it could not be identified)'}.{free}")
    return 1


def exit_status(code) -> int:
    return 1 if code is None else code if code >= 0 else 128 - code      # killed by signal N: 128 + N, as a shell


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    head, rest = (argv[:argv.index("--")], argv[argv.index("--") + 1:]) if "--" in argv else (argv, [])
    try:
        args = parser().parse_args(head)
    except SystemExit as e:
        return int(e.code or 0)
    safe_output()
    if not args.server or not 0 < args.port < 65536:
        say("guard_run.py needs --port (1-65535) and --server (the llama-server to run).")
        return 2
    say(guard.log_summary(guard.log_path()))             # before anything is written to the log
    title = Path(args.model).name if args.model else "a model"
    # The graphics card as saved by the last setup or sync (no hardware detection at launch).
    cs = chat_server.ChatServer(lambda: list(args.server), environ={}, echo=say,
                                gpu_usable=lambda: state.get("hw_usable") == "1")
    passed = without_port(rest)
    if cs.key_wanted() and chat_server.key_refusal(passed):
        say(chat_server.key_refusal(passed) + " To keep a key of your own, start it without the guard: LP_GUARD=0.")
        return 2
    if host_refusal(passed):
        say(host_refusal(passed))
        return 2
    passed = without_host(passed)                        # loopback only (checked above): chat_server adds its HOST
    if chat_server.port_in_use(args.port):
        return port_busy(cs, args.port)
    saved = state.get("guard_mode")               # the mode chosen on the Guard page; else LP_GUARD_MODE
    mode, mode_text = guard.mode_choice(os.environ, saved)
    watch = guard.Follow(guard.Guard(guard.log_path(), system=cs.system, which=cs.which, run=cs.run,
                                     mode=mode, writer="guard_run"))
    watch.guard.app_keys = external_apps.app_keys()     # external apps are named in the log by their keys
    traces = watch.guard.start_traces(chat_server.http_get, chat_server.http_post_json,
                                      saved=state.get("guard_traces"))   # LP_TRACE_URL (MLflow), then the Guard page's switch
    stop = threading.Event()
    stop_on_signals(stop)
    # llama-server cannot be handed a bound port, so another program can take the private one before it binds: it is
    # started again on another one (PORT_RETRIES times at most).
    private, retries = private_port(avoid=args.port), 0

    def move(why: str) -> None:
        nonlocal private, retries
        taken, retries = private, retries + 1
        private = private_port(avoid=args.port)
        text = (f"{why} and another program holds port {taken}; starting it again on private port {private} "
                f"(retry {retries} of {PORT_RETRIES}).")
        say(text)
        watch.guard.record("warn", "session", text)

    def launch() -> tuple:
        while True:
            code, body = cs.start(None, title, private, settings=passed)
            if code == 409 and body.get("port_busy") and retries < PORT_RETRIES:
                move("llama-server was not started")
                continue
            return code, body

    code, body = launch()
    if code != 202:
        say(body.get("error") or "llama-server could not be started.")
        return 1
    proc = cs.proc

    def follow(pid) -> None:
        watch.tick(pid, private, title, args.model, cs.api_key, listen=args.port, strict=True,
                   argv=cs.argv)   # PORT, never a neighbour
    try:
        follow(proc.pid)                                        # inside try: an error here still stops llama-server
    except BaseException:
        cs.stop()
        raise
    if watch.proxy is None:
        cs.stop()
        say("The guarded address could not be opened, so llama-server is stopped: it would be running with nobody "
            "able to reach it.")
        return port_busy(cs, args.port)
    say(f"Guard on: http://127.0.0.1:{watch.proxy.port} (everything sent there is checked and logged to {watch.guard.log_file}).")
    pages = [f"{name.capitalize()} http://127.0.0.1:{watch.proxy.port}/{name}/" for name in guard.PAGE_NAMES
             if name in watch.proxy.pages]
    if pages:
        say("Also on this address: " + ", ".join(pages) + " (this project's pages, using the same model).")
    say(mode_text)
    say(traces)
    if "--api-key-file" in cs.argv:
        say(f"llama-server runs on private port {private} with a key in a private file at startup. A program running as you can read "
            "it during startup (see docs/guides/security.md). LP_GUARD=0 starts it without the guard.")
    elif cs.api_key:
        say(f"llama-server runs on private port {private} with a key on its command line, which other users of this "
            "computer can list; a program running as you can read it too (see docs/guides/security.md). A newer "
            "llama.cpp keeps the key off the command line. LP_GUARD=0 starts it without the guard.")
    else:
        say(f"llama-server runs on private port {private} with no key: this llama-server does not list --api-key, so "
            "other programs on this computer can reach that port without the guard. A newer llama.cpp closes it.")
    announce = Announcer(watch.guard)
    announce.poll()                                             # what the first check found (the chat template), after the mode line
    last, ready = time.monotonic(), False
    try:
        while True:
            while proc.poll() is None and not stop.wait(0.25):
                ready = ready or cs.status().get("state") == "running"
                announce.poll()                                 # also what agents' replies and the connections check found
                if time.monotonic() - last >= guard.EVERY:
                    follow(proc.pid)
                    last = time.monotonic()
            if (stop.is_set() or ready or cs.status().get("state") == "running" or retries >= PORT_RETRIES
                    or not chat_server.port_in_use(private)):
                break
            cs.stop()                                           # removes the key file of the run that ended
            if cs.reader is not None:
                cs.reader.join(10)
            move("llama-server stopped before it was ready")
            code, body = launch()
            if code != 202:
                say(body.get("error") or "llama-server could not be started.")
                break
            proc = cs.proc
            follow(proc.pid)                                    # the guarded address now leads to the new port
            if watch.proxy is None:
                say("The guarded address could not be opened again, so llama-server is stopped.")
                break
    finally:
        # Always, even when llama-server is already gone: a terminal's Ctrl-C (Ctrl-Break on Windows) reaches both
        # programs, and the watcher thread that would remove the key file may not run again before this one exits.
        # stop() terminates a server still running and removes the key file; on a finished run it does nothing more.
        cs.stop()
        if cs.reader is not None:
            cs.reader.join(10)                                  # llama-server's last words
        announce.poll()                                         # what came in since the last poll (up to 0.25 s ago)
        follow(None)                                           # closes the guarded address, says so in the log
        if summary := watch.guard.stop_traces():               # traces sent, missed and dropped (also in the log)
            say(summary)
    return 0 if stop.is_set() else exit_status(proc.poll())


if __name__ == "__main__":
    from term import require_python

    require_python()
    sys.exit(main())
