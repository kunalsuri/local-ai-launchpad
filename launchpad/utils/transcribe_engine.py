"""local-ai-launchpad: the Speech lab's transcribe engine. Starts and stops the transcribe engine
(launchpad/engines/transcribe/server.py) for the setup server, and passes the stream calls (start, feed, finish) to it.

The engine is a program the setup server starts: the Speech lab's transcribe engine (transcribe.cpp with Nvidia's
Nemotron streaming model), run with its own Python from .engines/transcribe/ (engines.serve_command). The setup server
(ui_server.py) answers /api/transcribe* through this module, so a page talks only to its own address with the page
token, and the engine keeps refusing every web page (its Host and Origin checks in launchpad/engines/engine_server.py
are unchanged). The Guard watches the engine's network: `watch(pid)` is called every WATCH_EVERY seconds while it
runs (the setup server passes Guard.check_network with the program name "transcribe engine").

Same pattern as ocr_engine.py, which it borrows the README and command-display helpers from (the OCR module is kept
as it was; a shared host class would have changed its audited text).

Rules this file keeps:
  - the engine runs with its own Python, never the project's .venv, as an argument list (no shell); the project's
    own Python settings (PYTHONPATH, PYTHONHOME, VIRTUAL_ENV) are not passed on
  - "installed" is not "can run" (rule 3): Start is refused, in words, while the engine's Python is missing, and the
    page is given the exact setup steps for this OS, read from the engine's README ("Set it up"), and the pull command
  - it only ever stops the one engine it started (terminate, then kill), the same way on every OS
  - a busy port is never shared: the first free port from DEFAULT_PORT up is used
  - it talks to the engine on 127.0.0.1 only, with no Origin header, in 64 KB writes, and passes the engine's
    answer back unchanged (its 503 without the model, in words, included)
  - a stream id is passed on only when it is short and made of letters, digits, - and _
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
import subprocess
import threading
import time
from pathlib import Path

import chat_server
import engines
from ocr_engine import health, setup_steps, shown

NAME = "transcribe"
DEFAULT_PORT = 8092                  # transcribe/server.py DEFAULT_PORT; internal: the page goes through the setup server
PORT_TRIES = 100
MAX_FEED = 4 * 1024 * 1024           # the engine's own cap on one feed (transcribe/server.py MAX_BODY)
CHUNK = 64 * 1024                    # rule 9
LOG_LINES = 200
LAST_WORDS_WAIT = 2.0                # a descendant may keep the output pipe open after the engine exits
READ_TIMEOUT = 60.0                  # one feed: a fraction of a second of audio; the first start loads the model
WATCH_EVERY = 3.0                    # seconds between the Guard's network checks of the running engine
CHILD_DROPS = ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")
NOT_RUNNING = "The transcribe engine is not running. Press Start first."
TOO_LARGE = "The audio is larger than 4 MB in one piece."
BAD_STREAM = "The stream id is not valid: use the id the engine gave at the start (letters, digits, - and _)."
STREAM_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def forward(port: int, method: str, path: str, data: bytes = b"", stream: str | None = None,
            timeout: float = READ_TIMEOUT) -> tuple:
    """Send one request to the engine on 127.0.0.1:port -> (status, the engine's JSON object), or 502 in words.
    Host is 127.0.0.1:port (what the engine accepts) and no Origin header is sent."""
    if stream is not None:
        if not STREAM_ID.fullmatch(stream):                  # never put an unchecked text in the address
            return 400, {"error": BAD_STREAM}
        path = f"{path}?stream={stream}"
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
        return 502, {"error": f"The transcribe engine did not answer: {e or type(e).__name__}"}
    finally:
        conn.close()
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        return 502, {"error": f"The transcribe engine did not answer: its answer (HTTP {status}) was not JSON."}
    return status, answer


class TranscribeEngine:
    """The one transcribe engine the setup server runs. All state lives here; status() is safe to call any time.

    Everything that depends on the machine can be passed in (rule 2): the OS, the environment, the engines' folder
    and environments, the default models folder, the first port, the command (tests start a fake engine), the Guard callback and its interval."""

    def __init__(self, system=None, environ=None, engines_dir=None, env_root=None, model_dir=None, command=None,
                 base_port: int = DEFAULT_PORT, watch=None, watch_every: float = WATCH_EVERY):
        self._system = system                    # "Windows" | "Darwin" | "Linux", or a function giving it
        self.environ = os.environ if environ is None else environ
        self.folder = Path(engines_dir or engines.ENGINES_DIR) / NAME
        self.env_root = env_root                 # None: engines.ENV_DIR (.engines/)
        self.model_dir = Path(model_dir or engines.ROOT / "models" / "engines")
        self.command = command                   # port -> argument list; None: the engine's own Python
        self.base_port = int(base_port)
        self.watch = watch                       # pid -> None: the Guard's network check, called while it runs
        self.watch_every = float(watch_every)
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
        return engines.env_python(NAME, self.env_root, self.windows)

    def argv(self, port: int) -> list:
        if self.command is not None:
            return list(self.command(port))
        manifest, _ = self.manifest()
        return engines.serve_command(manifest, self.folder, port, self.env_root, self.windows)

    def child_env(self) -> dict:
        # PYTHONUNBUFFERED is set for the engine (its lines reach the log as they are printed), not read here
        return {**{k: v for k, v in self.environ.items() if k not in CHILD_DROPS}, "PYTHONUNBUFFERED": "1"}

    def model_installed(self):
        """True or False from the running engine, else whether one of engine.json's model files is in
        models/engines/transcribe/; None when unknown."""
        with self.lock:
            if self.job.get("state") == "running" and self.model_seen is not None:
                return self.model_seen
        manifest, _ = self.manifest()
        files = ((manifest or {}).get("model") or {}).get("files") if isinstance(manifest, dict) else None
        if not isinstance(files, list):
            return None
        try:
            return any(isinstance(f, dict) and isinstance(f.get("name"), str) and (self.model_dir / NAME / f["name"]).is_file()
                       for f in files)
        except OSError:
            return None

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
        out = {"engine": NAME, "title": manifest.get("title") or "Transcribe engine",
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
                refusal = "The transcribe engine is already running."
            elif state == "stopping":
                refusal = "The transcribe engine is still stopping. Try again in a moment."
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
            return release(409, f"The transcribe engine's manifest ({self.folder / 'engine.json'}) is not valid: "
                                f"{'; '.join(problems)}.")
        if not self.python().is_file():
            return release(409, f"The transcribe engine is not set up yet: its own Python was not found at {self.python()}. "
                                f"Run the setup steps shown on this page (they are in {self.folder / 'README.md'}, "
                                '"Set it up"), then press Start again.')
        port, held = chat_server.hold_port(self.base_port, PORT_TRIES + 1)
        if not port:
            return release(409, f"No free port was found for the transcribe engine (looked at 127.0.0.1, ports "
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
            error = f"The transcribe engine could not be started: {e}"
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

    def _guard(self, proc) -> None:
        """One Guard check of the running engine's network; a check that fails is said in the log (rule 5)."""
        try:
            self.watch(proc.pid)
        except Exception as e:                              # noqa: BLE001 - the engine goes on, and says why it was not watched
            with self.lock:
                if proc is self.proc:
                    self.log.append(f"[launchpad] The Guard's network check of this engine failed: {e}")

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
                    why = ("The transcribe engine stopped unexpectedly" if state == "running"
                           else "The transcribe engine stopped before it was ready")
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
            elif state == "running" and self.watch is not None and time.monotonic() - last_watch >= self.watch_every:
                last_watch = time.monotonic()
                self._guard(proc)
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

    # --- the stream ---
    def _call(self, path: str, data: bytes = b"", stream: str | None = None) -> tuple:
        with self.lock:
            running = self.job.get("state") == "running"
            port = self.job.get("port")
        if not running or not port:
            return 409, {"error": NOT_RUNNING}
        return forward(port, "POST", path, data, stream)

    def stream_start(self, body: dict | None = None) -> tuple:
        """Open a stream (body: {} or {"language": "en"}) -> the engine's own answer: {"stream": id}, or its 503
        in words while the model is missing, or 409, 502."""
        return self._call("/v1/stream/start", json.dumps(body).encode("utf-8") if body else b"")

    def stream_feed(self, stream_id: str, pcm: bytes) -> tuple:
        """Send PCM16 (mono, 16 kHz, little-endian) to a stream -> the engine's answer: the text so far."""
        if not isinstance(stream_id, str) or not STREAM_ID.fullmatch(stream_id):
            return 400, {"error": BAD_STREAM}
        if len(pcm) > MAX_FEED:
            return 413, {"error": TOO_LARGE}
        if not pcm or len(pcm) % 2:
            return 400, {"error": "The audio must be 16-bit samples: a body with an even number of bytes, not empty "
                                  "(PCM16, mono, 16 kHz)."}
        return self._call("/v1/stream/feed", pcm, stream_id)

    def stream_finish(self, stream_id: str) -> tuple:
        """End a stream -> the engine's answer: the final text."""
        if not isinstance(stream_id, str) or not STREAM_ID.fullmatch(stream_id):
            return 400, {"error": BAD_STREAM}
        return self._call("/v1/stream/finish", b"", stream_id)
