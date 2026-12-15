"""local-ai-launchpad: the Speech lab's whisper-server. Starts and stops whisper.cpp's `whisper-server` for the setup page,
sends it a recording, and lists and downloads whisper.cpp's model files.

Which program, and why: the one program this module starts is the Speech lab's whisper-server, the file
hardware.find_whisper_server found (the WHISPER_SERVER setting, the PATH, or bin/whisper/ where the setup page installs
whisper.cpp's official release). It is started as an argument list with no shell, on 127.0.0.1 only. Its network is
watched by the Guard through the `watch` callback (the Guard watches speech programs' network only: no audit proxy).

Facts this file relies on, read from whisper.cpp's examples/server/server.cpp at c331e9c:
  - flags used: --host, --port, -m, --inference-path (default /inference). No other flag is ever passed: not --convert
    (it makes the server run ffmpeg through system()), not --public, and the server has no API key option
  - GET /health answers 503 {"status": "loading model"} while the model loads, then 200
  - POST /inference is multipart/form-data with the field `file` (a WAV, when --convert is off) and optional
    response_format (json gives {"text": ...}) and temperature
  - POST /load takes a model path on the server's disk and exits the server when the file is not a model. It is never
    forwarded: the model is chosen only at start, with -m, and only after is_whisper_model passed
Model files: whisper.cpp's own ggml format, not GGUF. src/whisper.cpp reads a uint32 and compares it with
GGML_FILE_MAGIC 0x67676d6c (ggml/include/ggml.h); read as a little-endian uint32 the first four bytes are b"lmgg".
That is derived from the source, not observed on a real model file; a GGUF file starts with b"GGUF" and is refused.
The models are in the Hugging Face repo ggerganov/whisper.cpp (MIT, per its model card; the sizes are from the Hugging
Face API on 2026-12-15, and each file has a published LFS SHA-256, which is what downloads.run insists on).

Rules this file keeps:
  - "installed" is not "can run" (rule 3): Start is refused, in words, when no whisper-server is found, and the words
    list every place looked (rule 5) and say the setup page can install it
  - it only ever stops the one program it started (terminate, then kill), the same way on every OS
  - a busy port is never shared: the first free port from DEFAULT_PORT up is used
  - it talks to the program on 127.0.0.1 only, with no Origin header; a recording is written in 64 KB pieces (rule 9)
  - the program's output is kept in memory (the last LOG_LINES lines); nothing is written
  - a model file is fetched only by downloads.run, so its published-SHA-256 gate and every other check there applies

Python standard library only.
"""
from __future__ import annotations

import collections
import http.client
import json
import os
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path

import chat_server
import downloads
import hardware
import llama_install

REPO = "ggerganov/whisper.cpp"
LICENCE = "MIT"
MAGIC = b"lmgg"                      # GGML_FILE_MAGIC 0x67676d6c as a little-endian uint32 (derived from source)
DEFAULT_PORT = 8093                  # internal: the page goes through the setup server
PORT_TRIES = 100
MAX_BODY = 64 * 1024 * 1024          # a recording larger than this is refused before it is sent
CHUNK = 64 * 1024                    # rule 9
LOG_LINES = 200
SHOWN_LOG = 40
READ_TIMEOUT = 300.0                 # a long recording on a slow CPU
START_TIMEOUT = 120.0                # a large model on a slow disk
WATCH_EVERY = 5                      # seconds between the Guard's network checks while it runs
POLL = 0.1
LAST_WORDS_WAIT = 2.0                # how long a failure waits for the program's output to end (see _fail)
NOT_RUNNING = "whisper-server is not running. Start it first."


def _model(file: str, size: int, label: str) -> dict:
    return {"name": file, "repo": REPO, "file": file, "size": size, "label": label, "licence": LICENCE}


MODELS = [
    _model("ggml-tiny.en.bin", 77704715, "tiny, English only, 78 MB"),
    _model("ggml-tiny.bin", 77691713, "tiny, many languages, 78 MB"),
    _model("ggml-base.en.bin", 147964211, "base, English only, 148 MB"),
    _model("ggml-base.bin", 147951465, "base, many languages, 148 MB"),
    _model("ggml-small.en.bin", 487614201, "small, English only, 488 MB"),
    _model("ggml-small.bin", 487601967, "small, many languages, 488 MB"),
]
MODEL_NAME = re.compile(r"(?:^|--)ggml-[A-Za-z0-9._-]+\.bin$")      # downloads.py may put the repo's name in front


def refusal(path) -> str:
    """"" when path is a whisper.cpp model file, else why not, in words."""
    path = Path(path)
    try:
        if not path.is_file():
            return f"{path} is not a file." if path.exists() else f"{path} does not exist."
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError as e:
        return f"{path} could not be read ({e})."
    if head == MAGIC:
        return ""
    if head == b"GGUF":
        return (f"{path.name} is a GGUF file. whisper.cpp reads its own ggml .bin files, not GGUF "
                "(the Model Radar lists them as such).")
    return f"{path.name} is not a whisper.cpp model file: it does not start with whisper.cpp's file marker."


def is_whisper_model(path) -> bool:
    """A regular file whose first four bytes are whisper.cpp's marker (b"lmgg"); a GGUF file is not one."""
    return not refusal(path)


def local_models(models_dir) -> dict:
    """The whisper models in models_dir -> {"models": [{name, path, size}], "refused": [{name, reason}], "looked": words}.
    It looks at the ggml-*.bin files; a file that is not a whisper.cpp model is named with the reason (rule 5)."""
    folder = Path(models_dir)
    out = {"models": [], "refused": [], "looked": ""}
    try:
        names = sorted(p for p in folder.iterdir() if MODEL_NAME.search(p.name) and p.is_file())
    except OSError as e:
        out["looked"] = (f"Looked for ggml-*.bin files in {folder}: the folder does not exist." if not folder.exists()
                         else f"Looked for ggml-*.bin files in {folder}: it could not be read ({e}).")
        return out
    for path in names:
        why = refusal(path)
        if why:
            out["refused"].append({"name": path.name, "reason": why})
        else:
            out["models"].append({"name": path.name, "path": str(path), "size": path.stat().st_size})
    out["looked"] = (f"Looked for ggml-*.bin files in {folder}: {len(out['models'])} whisper model(s), "
                     f"{len(out['refused'])} refused.")
    return out


def download(name: str, **kw):
    """Download one of MODELS into models/ -> what downloads.run returns (a downloads.Result). A name that is not in
    MODELS is refused with the code "name" and nothing is fetched. kw (progress, cancelled, track, on_start) go on."""
    model = next((m for m in MODELS if m["file"] == name), None)
    if model is None:
        return downloads.Result([], "name", str(name), f"{name!r} is not one of the whisper models this app offers.")
    return downloads.run(model["repo"], [(model["file"], model["size"])], **kw)


# --- Talking to the program -----------------------------------------------------------------------------------------
def multipart(wav: bytes) -> tuple:
    """-> (content type, body parts): the `file`, response_format json and temperature 0 fields."""
    boundary = "----lp" + secrets.token_hex(12)
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
            "Content-Type: audio/wav\r\n\r\n").encode("ascii")
    tail = "".join(f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}'
                   for k, v in (("response_format", "json"), ("temperature", "0"))) + f"\r\n--{boundary}--\r\n"
    return f"multipart/form-data; boundary={boundary}", [head, wav, tail.encode("ascii")]


def forward(port: int, wav: bytes, timeout: float = READ_TIMEOUT) -> tuple:
    """POST the recording to 127.0.0.1:port/inference -> (status, the program's JSON object), or 502 in words.
    Host is 127.0.0.1:port (http.client's own) and no Origin header is sent."""
    ctype, parts = multipart(wav)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.putrequest("POST", "/inference")
        conn.putheader("Content-Type", ctype)
        conn.putheader("Content-Length", str(sum(len(p) for p in parts)))
        conn.endheaders()
        for part in parts:
            for start in range(0, len(part), CHUNK):
                conn.send(part[start:start + CHUNK])
        reply = conn.getresponse()
        status, raw = reply.status, reply.read()
    except (OSError, http.client.HTTPException) as e:
        return 502, {"error": f"whisper-server did not answer: {e or type(e).__name__}"}
    finally:
        conn.close()
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        return 502, {"error": f"whisper-server did not answer: its answer (HTTP {status}) was not JSON."}
    return status, answer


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
    except ValueError:
        return reply.status, None


class WhisperServer:
    """The one whisper-server the setup page runs. All state lives here; status() is safe to call any time.

    watch(pid): called with the child's process id every watch_every seconds while it runs, from the thread that watches
    the child (the setup server gives it the Guard's network check). Everything that depends on the machine can be
    passed in (rule 2): the interval and clock, the first port and the timeouts."""

    def __init__(self, watch=None, watch_every: float = WATCH_EVERY, clock=time.monotonic, base_port: int = DEFAULT_PORT,
                 start_timeout: float = START_TIMEOUT):
        self.watch, self.watch_every, self.clock = watch, watch_every, clock
        self.base_port = int(base_port)
        self.start_timeout = start_timeout
        self.lock = threading.Lock()
        self.lifecycle = threading.Lock()
        self.proc = None
        self.job = {"state": "idle"}
        self.log = collections.deque(maxlen=LOG_LINES)

    # --- status ---
    def status(self) -> dict:
        looked = [{"where": where, "path": path, "found": bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)}
                  for where, path in hardware.whisper_server_candidates()]
        with self.lock:
            job, log = dict(self.job), list(self.log)[-SHOWN_LOG:]
        live = job.get("state") in ("starting", "running")
        out = {"found": hardware.find_whisper_server(), "looked": looked, "state": job.get("state", "idle"),
               "model": job.get("model", ""), "port": job.get("port") if live else None,
               "pid": job.get("pid") if live else None, "error": job.get("error", ""), "log": log}
        return out

    def _set(self, proc=None, expected=None, **kw) -> None:
        with self.lock:
            if proc is None or (proc is self.proc and self.job.get("state") in (expected if isinstance(expected, tuple) else (expected,))):
                self.job.update(kw)

    def _not_found(self) -> str:
        places = "; ".join(f"{where}: " + (path + " (not a program you can run)" if path else "nothing set or found")
                           for where, path in hardware.whisper_server_candidates())
        return ("whisper-server was not found, so it cannot be started. Looked at: " + places + ". The setup page "
                "can install whisper.cpp's official release, or set WHISPER_SERVER to the program.")

    # --- start / stop ---
    @chat_server.serialized_start
    def start(self, model_path) -> tuple:
        """-> (http status, body). 202 when whisper-server was started (it is "starting" until /health answers 200).
        409 in words when it is not found, the file is not a whisper model, or one is already running."""
        with self.lock:
            state = self.job.get("state")
            if state in ("starting", "running"):
                refused = "whisper-server is already running. Stop it first."
            elif state == "stopping":
                refused = "whisper-server is still stopping. Try again in a moment."
            else:
                refused = ""
                previous = dict(self.job)
                self.proc = None                  # a late watcher must not see its old child in a new starting job
                self.job = {"state": "starting", "model": str(model_path), "port": None}
        if refused:
            return 409, {**self.status(), "error": refused}

        def release(code, error):
            with self.lock:
                self.job = previous
            return code, {**self.status(), "error": error}
        program = hardware.find_whisper_server()
        if not program:
            return release(409, self._not_found())
        why = refusal(model_path)
        if why:
            return release(409, why)
        port = next((p for p in range(self.base_port, min(self.base_port + PORT_TRIES + 1, 65536))
                     if not chat_server.port_in_use(p) and not chat_server.held_for_a_strict_bind(p)), 0)
        if not port:
            return release(409, f"No free port was found for whisper-server (looked at 127.0.0.1, ports {self.base_port} "
                                f"to {self.base_port + PORT_TRIES}). Stop a program that uses one of them and try again.")
        argv = [program, "--host", "127.0.0.1", "--port", str(port), "-m", str(model_path), "--inference-path", "/inference"]
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=llama_install.program_env(program), text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            error = f"whisper-server could not be started: {e}"
            with self.lock:
                self.job = {"state": "failed", "error": error, "model": str(model_path)}
            return 500, {"error": error}
        with self.lock:
            self.proc = proc
            self.log.clear()
            self.job = {"state": "starting", "model": str(model_path), "port": port, "pid": proc.pid, "started": time.time()}
        reader = threading.Thread(target=self._read, args=(proc,), daemon=True)
        reader.start()
        threading.Thread(target=self._watch, args=(proc, port, reader), daemon=True).start()
        return 202, self.status()

    def _read(self, proc) -> None:
        with proc.stdout:                                   # closed when the program's output ends
            for line in proc.stdout:
                with self.lock:
                    if proc is not self.proc:
                        return
                    self.log.append(line.rstrip("\r\n"))

    def _tail(self) -> str:
        with self.lock:
            lines = list(self.log)[-5:]
        return " Its last output: " + " | ".join(lines) if lines else " It printed nothing."

    def _fail(self, proc, why: str, reader=None) -> None:
        if reader is not None:
            # Report the failure with the program's last words, but not forever: a program started through a shim
            # (cmd.exe on Windows) leaves a grandchild that keeps the pipe open after the child is killed.
            reader.join(LAST_WORDS_WAIT)
        self._set(proc, ("starting", "running"), state="failed", error=why + self._tail(), exit_code=proc.poll())

    def _watch(self, proc, port: int, reader) -> None:
        started, next_watch = self.clock(), None
        while True:
            code = proc.poll()
            with self.lock:
                if proc is not self.proc:
                    return
                state = self.job.get("state")
            if code is not None:
                if state in ("starting", "running"):
                    why = ("whisper-server stopped unexpectedly" if state == "running"
                           else "whisper-server stopped before it was ready")
                    self._fail(proc, f"{why} (exit code {code}).", reader)
                return
            if state == "starting":
                answer = health(port)
                if answer and answer[0] == 200:
                    with self.lock:
                        if proc is self.proc and self.job.get("state") == "starting":
                            self.job["state"] = "running"
                elif self.clock() - started > self.start_timeout:
                    proc.kill()
                    self._fail(proc, f"whisper-server did not finish loading the model within {self.start_timeout:g} "
                                     f"second{'s' if self.start_timeout != 1 else ''}, so it was stopped.", reader)
                    proc.wait(10)
                    return
            elif state == "running" and self.watch is not None:
                now = self.clock()
                if next_watch is None or now >= next_watch:
                    next_watch = now + self.watch_every
                    try:
                        self.watch(proc.pid)
                    except Exception as e:      # noqa: BLE001 - a broken check must not end the watching of the child
                        with self.lock:
                            self.log.append(f"[launchpad] the network check failed: {type(e).__name__}: {e}")
            time.sleep(POLL)

    def stop(self) -> dict:
        with self.lifecycle:
            return self._stop()

    def _stop(self) -> dict:
        """Stop the program this server started, and nothing else."""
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
        self._set(state="idle", exit_code=proc.poll())
        return self.status()

    # --- a recording ---
    def transcribe(self, wav: bytes, timeout: float = READ_TIMEOUT) -> tuple:
        """Send one WAV to the running program -> (200, {"text", "ms"}), or 400 (it could not read the audio), 409 (not
        running), 413 (too large) or 502 (it failed or died; the words say what it answered)."""
        if len(wav) > MAX_BODY:
            return 413, {"error": f"The recording is larger than {MAX_BODY // (1024 * 1024)} MB."}
        with self.lock:
            proc, port, running = self.proc, self.job.get("port"), self.job.get("state") == "running"
        if not running or not port:
            return 409, {"error": NOT_RUNNING}
        began = time.monotonic()
        status, answer = forward(port, wav, timeout)
        ms = int((time.monotonic() - began) * 1000)
        if status == 502 and proc is not None:
            try:
                proc.wait(2)                                # a program that died mid-request: say so, with its output
            except subprocess.TimeoutExpired:
                pass
            else:
                self._fail(proc, f"whisper-server stopped unexpectedly (exit code {proc.returncode}).",
                           reader=None)
            return 502, answer
        if status == 200:
            if isinstance(answer.get("text"), str):
                return 200, {"text": answer["text"].strip(), "ms": ms}
            return 502, {"error": "whisper-server answered with no text field."}
        said = answer.get("error") or answer.get("status") or "no reason given"
        if 400 <= status < 500:
            return 400, {"error": f"whisper-server could not use the recording (HTTP {status}): {said}"}
        return 502, {"error": f"whisper-server could not transcribe the recording (HTTP {status}): {said}"}
