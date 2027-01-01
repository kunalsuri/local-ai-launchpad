"""local-ai-launchpad: the host the setup server's engines share. It starts and stops one engine (launchpad/engines/),
keeps its output, says its status and sends requests to it. ocr_engine.py and transcribe_engine.py subclass EngineHost
and say what differs.

Rules this file keeps:
  - the engine runs with its own Python, .engines/<name>/ (engines.serve_command), never the project's .venv, as an
    argument list (no shell); the project's own Python settings (PYTHONPATH, PYTHONHOME, VIRTUAL_ENV) are not passed on
  - "installed" is not "can run" (rule 3): Start is refused, in words, while the engine's Python is missing, and the
    page is given the exact setup steps for this OS, read from the engine's README ("Set it up"), and the pull command
  - it only ever stops the one engine it started (terminate, then kill), the same way on every OS
  - a busy port is never shared: the first free port from the engine's base port up is used
  - it talks to the engine on 127.0.0.1 only, with no Origin header, in 64 KB writes, and passes the engine's
    answer back unchanged
  - the engine's output is kept in memory (the last LOG_LINES lines); nothing is written

Python standard library only.
"""
from __future__ import annotations

import collections
import http.client
import json
import os
import platform
import re
import shlex
import subprocess
import threading
import time
from pathlib import Path

import chat_server
import engines

PORT_TRIES = 100                     # as far above the base port as chat_server.next_free_port looks
CHUNK = 64 * 1024                    # rule 9
LOG_LINES = 200
LAST_WORDS_WAIT = 2.0                # a descendant may keep the output pipe open after the engine exits
CHILD_DROPS = ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")      # the project's Python, not the engine's
SETUP_HEADING = re.compile(r"(?im)^## Set it up.*$")


def shown(argv: list, windows: bool) -> str:
    """A command as the user types it from the project folder: paths inside it are relative, Windows uses \\."""
    root = engines.ROOT.resolve()
    out = []
    for arg in argv:
        path = Path(arg)
        if path.is_absolute():
            try:
                path = path.resolve().relative_to(root)
            except ValueError:
                pass
            arg = path.as_posix()      # the host's separator out first: a Windows host can be asked for shell steps
        out.append(arg.replace("/", "\\") if windows else arg)
    return chat_server.powershell_line(out) if windows else shlex.join(out)


def setup_steps(folder: Path, windows: bool) -> tuple:
    """-> (the commands of the engine README's "Set it up" section for this OS, where they were looked for).
    The README is the one place the steps are written, so the page and the README cannot disagree."""
    lang = "powershell" if windows else "bash"
    readme = Path(folder) / "README.md"
    looked = f'{readme}, section "Set it up", the ```{lang} block'
    try:
        text = readme.read_text(encoding="utf-8")
    except OSError as e:
        return [], f"{looked}: the file could not be read ({e})"
    heading = SETUP_HEADING.search(text)
    if not heading:
        return [], f"{looked}: no such section"
    section = text[heading.end():].split("\n## ", 1)[0]
    block = re.search(r"```" + lang + r"\n(.*?)```", section, re.S)
    if not block:
        return [], f"{looked}: no such block"
    return [line.strip() for line in block.group(1).splitlines() if line.strip()], looked


def health(port: int, timeout: float = 1.0):
    """GET /health on 127.0.0.1:port -> (status, parsed JSON or None), or None when nothing answered."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", "/health")
        reply = conn.getresponse()
        raw = reply.read(65536)
    except (OSError, http.client.HTTPException):
        return None
    finally:
        conn.close()
    try:
        return reply.status, json.loads(raw)
    except (ValueError, RecursionError):
        return reply.status, None


class EngineHost:
    """One engine the setup server runs. All state lives here; status() is safe to call any time.

    Everything that depends on the machine can be passed in (rule 2): the OS, the environment, the engines' folder
    and environments, the default models folder, the first port, and the command (tests start a fake engine).

    A subclass gives NAME (the engine's folder), LABEL (what messages call it), TITLE (when the manifest has none),
    model_installed(), and, if it wants one, _while_running()."""

    NAME = LABEL = TITLE = ""

    def __init__(self, system, environ, engines_dir, env_root, model_dir, command, base_port: int):
        self._system = system                    # "Windows" | "Darwin" | "Linux", or a function giving it
        self.environ = os.environ if environ is None else environ
        self.folder = Path(engines_dir or engines.ENGINES_DIR) / self.NAME
        self.env_root = env_root                 # None: engines.ENV_DIR (.engines/)
        self.model_dir = Path(model_dir or engines.ROOT / "models" / "engines")
        self.command = command                   # port -> argument list; None: the engine's own Python
        self.base_port = int(base_port)
        self.lock = threading.Lock()
        self.lifecycle = threading.Lock()
        self.proc = None
        self.job = {"state": "idle"}
        self.model_seen = None                   # model_installed from the running engine's /health
        self.log = collections.deque(maxlen=LOG_LINES)

    @property
    def windows(self) -> bool:
        s = self._system() if callable(self._system) else self._system
        return (s or platform.system()) == "Windows"

    def manifest(self) -> tuple:
        return engines.load(self.folder)

    def python(self) -> Path:
        return engines.env_python(self.NAME, self.env_root, self.windows)

    def argv(self, port: int) -> list:
        if self.command is not None:
            return list(self.command(port))
        manifest, _ = self.manifest()
        return engines.serve_command(manifest, self.folder, port, self.env_root, self.windows)

    def child_env(self) -> dict:
        # PYTHONUNBUFFERED is set for the engine (its lines reach the log as they are printed), not read here
        return {**{k: v for k, v in self.environ.items() if k not in CHILD_DROPS}, "PYTHONUNBUFFERED": "1"}

    def model_installed(self):
        """True, False or None when unknown: each engine looks for its own model."""
        raise NotImplementedError

    # --- status ---
    def status(self) -> dict:
        manifest, problems = self.manifest()
        manifest = manifest if isinstance(manifest, dict) else {}
        licence = manifest.get("licence") if isinstance(manifest.get("licence"), dict) else {}
        set_up = self.python().is_file()
        steps, looked = ([], "") if set_up else setup_steps(self.folder, self.windows)
        pull = ""
        if manifest and not problems:
            pull = shown(engines.setup_command(manifest, self.folder, self.env_root, self.windows), self.windows)
        with self.lock:
            proc, job = self.proc, dict(self.job)
            log = list(self.log)
            if job.get("state") == "running" and job.get("port"):
                port = job["port"]
            else:
                port = None
        if job.get("state") == "running" and port:
            answer = health(port)
            if answer and answer[0] == 200 and isinstance(answer[1], dict) and isinstance(answer[1].get("model_installed"), bool):
                with self.lock:
                    if self.proc is proc and self.job.get("state") == "running":
                        self.model_seen = answer[1]["model_installed"]
        out = {"engine": self.NAME, "title": manifest.get("title") or self.TITLE,
               "licence": {k: licence.get(k) for k in ("name", "url", "summary")},
               "set_up": set_up, "setup_steps": steps, "model_installed": self.model_installed(),
               "pull_command": pull, "state": job.get("state", "idle"),
               "port": job.get("port") if job.get("state") in ("starting", "running") else None,
               "log": log}
        if not set_up and not steps:
            out["setup_missing"] = looked            # rule 5: where the steps were looked for
        if problems:
            out["problems"] = problems
        if job.get("state") == "failed" and job.get("error"):
            out["error"] = job["error"]
        return out

    def _set(self, proc=None, expected=None, **kw) -> None:
        with self.lock:
            if proc is None or (proc is self.proc and self.job.get("state") == expected):
                self.job.update(kw)

    # --- start / stop ---
    @chat_server.serialized_start
    def start(self) -> tuple:
        """-> (http status, body). 202 when the engine was started (it is "starting" until /health answers 200).
        The slot is taken under the lock first, so two Start requests at once cannot both start an engine."""
        with self.lock:
            state = self.job.get("state")
            if state in ("starting", "running"):
                refusal = f"The {self.LABEL} is already running."
            elif state == "stopping":
                refusal = f"The {self.LABEL} is still stopping. Try again in a moment."
            else:
                refusal = ""
                previous = dict(self.job)
                self.proc = None  # a late watcher must not see its old child in a new starting job
                self.job = {"state": "starting", "port": None}
        if refusal:
            return 409, {**self.status(), "error": refusal}

        def release(code, error):
            with self.lock:
                self.job = previous
            return code, {**self.status(), "error": error}
        manifest, problems = self.manifest()
        if problems:
            return release(409, f"The {self.LABEL}'s manifest ({self.folder / 'engine.json'}) is not valid: "
                                f"{'; '.join(problems)}.")
        if not self.python().is_file():
            return release(409, f"The {self.LABEL} is not set up yet: its own Python was not found at {self.python()}. "
                                f"Run the setup steps shown on this page (they are in {self.folder / 'README.md'}, "
                                '"Set it up"), then press Start again.')
        port, held = chat_server.hold_port(self.base_port, PORT_TRIES + 1)
        if not port:
            return release(409, f"No free port was found for the {self.LABEL} (looked at 127.0.0.1, ports "
                                f"{self.base_port} to {self.base_port + PORT_TRIES}). Stop a program that uses "
                                "one of them and press Start again.")
        windows_pipe = False
        try:
            argv = self.argv(port)
            listen, handed = chat_server.handover(held)
            argv = argv + ["--listen-socket", listen]
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=self.child_env(), text=True, encoding="utf-8", errors="replace", **handed)
            windows_pipe = listen == "stdin"
        except OSError as e:
            error = f"The {self.LABEL} could not be started: {e}"
            with self.lock:
                self.job = {"state": "failed", "error": error}
            return 500, {"error": error}
        finally:
            if not windows_pipe:                # else the reader closes it, once the engine has asked for it
                held.close()
        with self.lock:
            self.proc = proc
            self.log.clear()
            self.model_seen = None
            self.job = {"state": "starting", "port": port, "pid": proc.pid, "started": time.time()}
        reader = threading.Thread(target=self._read, args=(proc, held if windows_pipe else None), daemon=True)
        reader.start()
        threading.Thread(target=self._watch, args=(proc, port, reader), daemon=True).start()
        return 202, self.status()

    def _read(self, proc, held=None) -> None:
        """held: the port's socket, when the engine has to ask for it (Windows); closed here on every path."""
        try:
            with proc.stdout:                               # closed when the engine's output ends
                for line in proc.stdout:
                    if held is not None and line.startswith(chat_server.LISTEN_ASK):
                        line, held = chat_server.give_socket(proc, held, line), None
                        if not line:
                            continue
                    with self.lock:
                        if proc is not self.proc:
                            return
                        self.log.append(line.rstrip("\r\n"))
        finally:
            if held is not None:
                held.close()
                proc.stdin.close()

    def _while_running(self, proc, last: float) -> float:
        """Called by the watcher on each turn while the engine runs; `last` is what the previous call returned."""
        return last

    def _watch(self, proc, port: int, reader) -> None:
        last_watch = 0.0
        while True:
            code = proc.poll()
            with self.lock:
                if proc is not self.proc:
                    return
                state = self.job.get("state")
            if code is not None:
                reader.join(LAST_WORDS_WAIT)
                if state in ("starting", "running"):
                    why = (f"The {self.LABEL} stopped unexpectedly" if state == "running"
                           else f"The {self.LABEL} stopped before it was ready")
                    self._set(proc, state, state="failed", exit_code=code, error=f"{why} (exit code {code}). Its output is below.")
                return
            if state == "starting":
                answer = health(port)
                if answer and answer[0] == 200:
                    with self.lock:
                        if proc is self.proc and self.job.get("state") == "starting":
                            self.job["state"] = "running"
                            if isinstance(answer[1], dict) and isinstance(answer[1].get("model_installed"), bool):
                                self.model_seen = answer[1]["model_installed"]
            elif state == "running":
                last_watch = self._while_running(proc, last_watch)
            time.sleep(0.25)

    def stop(self) -> dict:
        with self.lifecycle:
            return self._stop()

    def _stop(self) -> dict:
        """Stop the engine this server started, and nothing else."""
        with self.lock:
            proc = self.proc
            stoppable = proc is not None and self.job.get("state") in ("starting", "running")
            if stoppable:
                self.job["state"] = "stopping"
        if not stoppable:
            return self.status()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(10)
        self._set(state="stopped", exit_code=proc.poll())
        return self.status()

    # --- requests to the running engine ---
    def _running_port(self):
        """The running engine's port, or None."""
        with self.lock:
            running = self.job.get("state") == "running"
            port = self.job.get("port")
        return port if running and port else None

    def _forward(self, port: int, method: str, path: str, data: bytes, timeout: float) -> tuple:
        """Send one request to the engine on 127.0.0.1:port -> (status, the engine's JSON object), or 502 in words.
        Host is 127.0.0.1:port (what the engine accepts) and no Origin header is sent."""
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        try:
            conn.putrequest(method, path)
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Content-Length", str(len(data)))
            conn.endheaders()
            for start in range(0, len(data), CHUNK):
                conn.send(data[start:start + CHUNK])
            reply = conn.getresponse()
            status, raw = reply.status, reply.read()
        except (OSError, http.client.HTTPException) as e:
            return 502, {"error": f"The {self.LABEL} did not answer: {e or type(e).__name__}"}
        finally:
            conn.close()
        try:
            answer = json.loads(raw)
        except (ValueError, RecursionError):
            answer = None
        if not isinstance(answer, dict):
            return 502, {"error": f"The {self.LABEL} did not answer: its answer (HTTP {status}) was not JSON."}
        return status, answer
