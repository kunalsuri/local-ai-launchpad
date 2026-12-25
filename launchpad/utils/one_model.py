"""One model in memory: may `serve`, a comparison or a speed test start now?

Each of them takes its own lock first (state.serve_lock or state.compare_lock) and asks here after: two that start at
once can then both be refused, never both run.

An unguarded `serve` (LP_GUARD=0, LP_ALLOW_LAN) can be killed and leave llama-server running with nothing that holds a
lock. So serve records the server's process id and port in the state file until it has ended, and orphan() asks the
operating system whether that process still holds that port.
"""
from __future__ import annotations

import platform
import re
import shutil
import time

import chat_server
import state
from hardware import run_cmd
from term import say

SERVING = ("A model is already running (serve in a terminal, or the chat on the setup page), and only one fits in "
           "memory at a time. Stop it first.")
MEMORY_BUSY = ("A model comparison, a blind test or a speed test is running, and needs the memory. Try again when it "
               "has finished.")
PROCESS = re.compile(r"(?:.*? \(process (\d+)\)|process (\d+))")       # chat_server.who_uses: the holder comes first


def record(pid: int, port) -> None:
    try:
        state.update({"serve_pid": pid, "serve_port": port})
    except OSError:
        pass                                    # an unwritable state file does not keep the model from running


def forget(pid: int) -> None:
    try:
        if state.get("serve_pid") == str(pid):
            state.update({"serve_pid": "", "serve_port": ""})
    except OSError:
        pass


def orphan(system=None, which=None, run=None) -> str:
    """-> why nothing may start: the llama-server an earlier unguarded `serve` started still holds its port. "" when
    it does not. A port that is in use by a program nothing can identify counts as held."""
    pid, port = state.get_int("serve_pid"), state.get_int("serve_port")
    if pid <= 0 or not 0 < port < 65536 or not chat_server.port_in_use(port):
        return ""
    system = (system() if callable(system) else system) or platform.system()
    used_by, looked = chat_server.who_uses(port, system, which or shutil.which, run or run_cmd)
    found = PROCESS.match(used_by)
    if found:
        if int(found.group(1) or found.group(2)) != pid:
            return ""
        return (f"The llama-server that an earlier serve started is still running (process {pid}, port {port}) and "
                "holds its model in memory. Stop that process first.")
    return (f"Port {port}, where an earlier serve started llama-server (process {pid}), is in use, and this computer "
            f"could not tell by which program ({'; '.join(looked)}). Stop what uses that port first.")


def _stays(held) -> bool:
    """Is the lock still held after a moment? Another program that only looks (state.serving) holds it very briefly."""
    for _ in range(3):
        if not held():
            return False
        time.sleep(0.05)
    return True


def refusal_to_serve(marked: bool) -> str:
    """For `serve`, inside its own serve_lock (marked: it got one). A model download that is still downloading needs no
    memory, so it does not stop serve."""
    if _stays(lambda: state.serving(beside=1 if marked else 0)):
        return SERVING
    if _stays(state.comparing) and not state.active_part():
        return MEMORY_BUSY
    return orphan()


def refusal_beside_compare_lock(system=None) -> str:
    """For a comparison or a speed test, inside its own compare_lock."""
    return SERVING if _stays(state.serving) else orphan(system)


def speed_test(check, testing, *args) -> tuple:
    """The speed test that ends a download, inside its compare_lock: check(*args) loads the model, so it does not run
    while another one is in memory, and that is said. testing() is called first when it does run.
    -> (check's exit status or None, the dl_bench word)"""
    why = refusal_beside_compare_lock()
    if why:
        say(f"The speed test was skipped. {why}")
        return None, "busy"
    testing()
    rc = check(*args)
    return rc, "ok" if rc == 0 else "skipped" if rc == 2 else "failed"
