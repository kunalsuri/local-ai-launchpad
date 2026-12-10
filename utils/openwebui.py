"""local-ai-launchpad: install, start and stop Open WebUI (a chat page) and point it at the guarded llama-server address.

Open WebUI lives in its own Python environment inside the project's .openwebui folder (never in the user's Python).
Chats go through the guard (guard.AuditProxy) and nothing is sent anywhere else: no Ollama, no telemetry.

Rules this file keeps (tests/test_source_audit.py checks them):
  - the only programs it starts are: uv, a Python 3.11/3.12 launcher (python3.12, python3.11, or `py -3.12`/`-3.11`),
    the open-webui program inside .openwebui/venv, and the `--version` question to the Windows `py` launcher.
    Always an argument list, never a shell. docker is only named in the explanation the page shows, never started
  - an install step is only shown, and only run, when the exact program was found (rule 3)
  - the files it makes (the environment, Open WebUI's data) are all inside the .openwebui folder it was given
  - Open WebUI always listens on 127.0.0.1; any other --host is refused
  - a busy port is never taken over: it says what is using it and offers the next free port
  - one process; stop() ends only the process this object started
  - the key chats use to reach the guard is never shown, and is hidden wherever Open WebUI's output repeats it

Python standard library only. Writes no file itself: Open WebUI's output is kept in memory (the last lines).
"""
from __future__ import annotations

import collections
import http.client
import os
import platform
import subprocess
import threading
import time
from pathlib import Path

import chat_server

ROOT_NAME = ".openwebui"
KEY = "sk-open-webui"                      # what Open WebUI presents to the guard; llama-server's real key stays in the guard
HOST = "127.0.0.1"
DEFAULT_PORT = 3000
LOG_LINES = 200
INSTALL_TIMEOUT = 1800                     # seconds for one install step (Open WebUI is a large download)
MASK_FROM = 8                              # keys shorter than this are not masked in output (they would garble it)
PYTHONS = ("python3.12", "python3.11")
NOT_INSTALLED = ("Open WebUI is not installed yet (looked for the open-webui program in this project's .openwebui "
                 "folder). Install it from the setup page first.")
DOCKER_GUARDED = ("Docker is not offered while the guard is on: the guard listens on 127.0.0.1 only, and a program "
                  "inside a container cannot reach that address, so its chats would skip the guard.")
DOCKER_OPEN = ("Without the guard, chats from Docker are not watched. Launchpad does not run Docker for you: start "
               "Open WebUI in Docker yourself.")


def default_run(argv: list, timeout: int = 0) -> tuple:
    """Run a program (never through a shell) -> (its output, exit code). A program that cannot start is code 127."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout or None)
        return (done.stdout or "") + (done.stderr or ""), done.returncode
    except subprocess.TimeoutExpired:
        return f"timed out after {timeout} seconds", 124
    except OSError as e:
        return str(e), 127


class OpenWebUI:
    """One Open WebUI started by the setup page. All state lives here; status() is safe to call any time."""

    def __init__(self, root, which=None, run=None, environ=None, system=None, launcher=None):
        import shutil
        self.root = Path(root)                              # the .openwebui folder
        self.which = which or shutil.which
        self.run = run or default_run                       # (argv, timeout=) -> (output, exit code), for install steps
        self.environ = os.environ if environ is None else environ
        self._system = system                               # "Windows" | "Darwin" | "Linux", or a function giving it
        self._launcher = list(launcher) if launcher else []     # tests and dev: a program to start instead
        self.lock = threading.Lock()
        self.proc = None
        self.job = {"state": "idle"}
        self.log = collections.deque(maxlen=LOG_LINES)
        self.key = ""

    @property
    def system(self) -> str:
        s = self._system() if callable(self._system) else self._system
        return s or platform.system()

    # --- where things are ---
    @property
    def venv(self) -> Path:
        return self.root / "venv"

    def venv_python(self) -> Path:
        return self.venv / ("Scripts" if self.system == "Windows" else "bin") / ("python.exe" if self.system == "Windows" else "python")

    def launcher(self) -> list:
        """The argument list that starts Open WebUI, or [] when it is not installed."""
        if self._launcher:
            return list(self._launcher)
        bindir = self.venv / ("Scripts" if self.system == "Windows" else "bin")
        exe = bindir / ("open-webui.exe" if self.system == "Windows" else "open-webui")
        return [str(exe)] if exe.is_file() else []

    # --- install methods ---
    def _python(self) -> tuple:
        """-> (argument-list prefix that runs Python 3.11 or 3.12, or [], what was looked for)."""
        for name in PYTHONS:
            exe = self.which(name)
            if exe:
                return [exe], ""
        looked = ", ".join(PYTHONS)
        py = self.which("py") if self.system == "Windows" else ""
        if py:
            for version in ("3.12", "3.11"):
                out, code = self.run([py, f"-{version}", "--version"], timeout=20)
                if code == 0 and f"Python {version}" in out:
                    return [py, f"-{version}"], ""
            looked += ", or the py launcher with -3.12 / -3.11"
        return [], looked

    def methods(self, guarded: bool) -> list:
        """-> [{id, label, available, why, steps}]. steps are argument lists; empty unless the program was found."""
        venv, vpy = str(self.venv), str(self.venv_python())
        uv = self.which("uv")
        py, looked = self._python()
        docker = self.which("docker")
        if docker and guarded:
            docker_why = DOCKER_GUARDED
        elif docker:
            docker_why = DOCKER_OPEN
        else:
            docker_why = "Docker was not found on your PATH." + (" " + DOCKER_GUARDED if guarded else "")
        return [
            {"id": "uv", "label": "uv (a Python environment inside .openwebui)", "available": bool(uv),
             "why": "" if uv else "uv was not found on your PATH, so it cannot be used to install Open WebUI.",
             "steps": [[uv, "venv", venv, "--python", "3.12"],
                       [uv, "pip", "install", "--python", vpy, "open-webui"]] if uv else []},
            {"id": "pip", "label": "pip (a Python 3.11 or 3.12 environment inside .openwebui)", "available": bool(py),
             "why": "" if py else f"Python 3.11 or 3.12 was not found (looked for {looked}). Open WebUI needs one of them.",
             "steps": [py + ["-m", "venv", venv], [vpy, "-m", "pip", "install", "open-webui"]] if py else []},
            {"id": "docker", "label": "Docker (a container)", "available": bool(docker) and not guarded,
             "why": docker_why, "steps": []},
        ]

    def install(self, method: str) -> dict:
        """Run the steps of one method, in order, stopping at the first that fails -> {"ok": bool, "error"?, "log"}."""
        chosen = {m["id"]: m for m in self.methods(guarded=True)}.get(method)
        if chosen is None:
            return {"ok": False, "error": f"Unknown install method {method!r}.", "log": []}
        if not chosen["available"] or not chosen["steps"]:
            return {"ok": False, "error": chosen["why"] or "This method has nothing to run.", "log": []}
        with self.lock:
            if self.job.get("state") in ("installing", "reserved", "starting", "running", "stopping"):
                return {"ok": False, "error": "Open WebUI is busy (installing or running). Try again when it is idle.",
                        "log": []}
            self.job = {"state": "installing", "method": method}
        done = []
        try:
            for step in chosen["steps"]:
                out, code = self.run(step, timeout=INSTALL_TIMEOUT)
                done.append(out)
                if code != 0:
                    tail = "\n".join(out.strip().splitlines()[-5:])
                    error = f"Install step failed (exit code {code}): {' '.join(step[:3])} ...\n{tail}"
                    with self.lock:
                        self.job = {"state": "error", "error": error}
                    return {"ok": False, "error": error, "log": done}
        except BaseException:
            with self.lock:
                self.job = {"state": "idle"}
            raise
        with self.lock:
            self.job = {"state": "idle"}
        return {"ok": True, "log": done}

    # --- configuration and command ---
    def env(self, guard_port: int, key: str) -> dict:
        """What Open WebUI is told (added to the environment). Sign-in stays on: WEBUI_AUTH is never set here."""
        env = {"ENABLE_OLLAMA_API": "false", "ANONYMIZED_TELEMETRY": "false", "SCARF_NO_ANALYTICS": "true",
               "DO_NOT_TRACK": "true", "DATA_DIR": str(self.root / "data")}
        if guard_port:
            env["OPENAI_API_BASE_URL"] = f"http://127.0.0.1:{int(guard_port)}/v1"
            env["OPENAI_API_KEY"] = key
        return env

    def command(self, port, host: str = HOST) -> list:
        if host != HOST:
            raise ValueError(f"Open WebUI only listens on {HOST} (this computer); {host!r} is refused.")
        if type(port) is not int or not 0 < port < 65536:
            raise ValueError("The port must be a whole number from 1 to 65535.")
        launcher = self.launcher()
        if not launcher:
            raise ValueError(NOT_INSTALLED)
        return launcher + ["serve", "--host", HOST, "--port", str(port)]

    # --- status ---
    def status(self) -> dict:
        with self.lock:
            out = dict(self.job)
            out["log"] = list(self.log)
        out["installed"] = bool(self.launcher())
        return out

    def _set(self, **kw) -> None:
        with self.lock:
            self.job.update(kw)

    # --- start / stop ---
    def start(self, port, guard_port: int, key: str = KEY) -> tuple:
        """-> (http status, body). 202 when Open WebUI was started (it is then "starting" until /health answers 200).
        The slot is reserved under the lock first, so two Start requests at once cannot both launch a process."""
        with self.lock:
            state = self.job.get("state")
            if state in ("starting", "running", "reserved"):
                return 409, {"error": "Open WebUI is already running. Stop it first.", **self.job}
            if state in ("stopping", "installing"):
                return 409, {"error": f"Open WebUI is busy ({state}). Try again in a moment.", **self.job}
            previous = dict(self.job)
            self.job = {"state": "reserved"}

        def release(code, body):
            with self.lock:
                self.job = previous if code == 409 else {"state": "idle"}
            return code, body
        try:
            argv = self.command(port)
        except ValueError as e:
            return release(409 if not self.launcher() else 400, {"error": str(e)})
        if chat_server.port_in_use(port):
            used_by, looked = chat_server.who_uses(port, self.system, self.which, _run_text)
            free = chat_server.next_free_port(port)
            who = used_by or "another program (it could not be identified)"
            more = f" Port {free} is free." if free else ""
            return release(409, {"error": f"Port {port} is already in use by {who}.{more}", "used_by": used_by,
                                 "looked": looked, "free_port": free})
        env = dict(os.environ)
        env.update(self.env(guard_port, key))
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=env, text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            error = f"Open WebUI could not be started: {e}"
            with self.lock:
                self.job = {"state": "error", "error": error, "port": port}
            return 500, {"error": error}
        with self.lock:
            self.proc = proc
            self.log.clear()
            self.key = key if key and len(key) >= MASK_FROM else ""
            self.job = {"state": "starting", "port": port, "url": f"http://127.0.0.1:{port}", "pid": proc.pid,
                        "started": time.time(), "guard_port": guard_port}
        reader = threading.Thread(target=self._read, args=(proc,), daemon=True)
        reader.start()
        threading.Thread(target=self._watch, args=(proc, port, reader), daemon=True).start()
        return 202, self.status()

    def _read(self, proc) -> None:
        with self.lock:
            key = self.key                                  # hidden wherever Open WebUI's own output repeats it
        with proc.stdout:
            for line in proc.stdout:
                line = line.rstrip("\r\n")
                with self.lock:
                    self.log.append(line.replace(key, chat_server.MASK) if key else line)

    def _watch(self, proc, port: int, reader) -> None:
        while True:
            code = proc.poll()
            with self.lock:
                if proc is not self.proc:
                    return
                state = self.job.get("state")
            if code is not None:
                reader.join(10)                             # report the failure with Open WebUI's last words
                if state in ("starting", "running"):
                    why = "stopped unexpectedly" if state == "running" else "stopped before it was ready"
                    self._set(state="error", exit_code=code,
                              error=f"Open WebUI {why} (exit code {code}). Its output is below.")
                return
            if state == "starting" and _healthy(port):
                self._set(state="running")
            time.sleep(0.25)

    def stop(self) -> dict:
        """Stop the Open WebUI this object started, and nothing else."""
        with self.lock:
            proc = self.proc
            idle = proc is None or self.job.get("state") not in ("starting", "running")
            if not idle:
                self.job["state"] = "stopping"
        if idle:
            return self.status()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(10)
        with self.lock:
            self.proc = None
            self.key = ""
            self.job = {"state": "idle"}
        return self.status()


def _run_text(argv: list, timeout: int = 20) -> str:
    """Output of a port-lookup tool (lsof, ss, netstat, tasklist): chat_server.who_uses wants text, not a tuple."""
    return default_run(argv, timeout)[0]


def _healthy(port: int) -> bool:
    conn = http.client.HTTPConnection(HOST, port, timeout=1.0)
    try:
        conn.request("GET", "/health")
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()
