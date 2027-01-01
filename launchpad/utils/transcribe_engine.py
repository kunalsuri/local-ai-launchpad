"""local-ai-launchpad: the Speech lab's transcribe engine. What is particular to the transcribe engine
(launchpad/engines/transcribe/server.py: transcribe.cpp with Nvidia's Nemotron streaming model);
engine_host.EngineHost starts, stops and watches it, and its rules hold here.

The engine runs with its own Python from .engines/transcribe/. The setup server (ui_server.py) answers
/api/transcribe* through this module, which passes the stream calls (start, feed, finish) to the engine, so a page
talks only to its own address with the page token, and the engine keeps refusing every web page (its Host and Origin
checks in launchpad/engines/engine_server.py are unchanged). The Guard watches the engine's network: `watch(pid)` is
called every WATCH_EVERY seconds while it runs (the setup server passes Guard.check_network with the program name
"transcribe engine").

The engine's answer is passed back unchanged (its 503 without the model, in words, included). A stream id is passed
on only when it is short and made of letters, digits, - and _.

Python standard library only.
"""
from __future__ import annotations

import json
import re
import time

from engine_host import EngineHost

NAME = "transcribe"
DEFAULT_PORT = 8092                  # transcribe/server.py DEFAULT_PORT; internal: the page goes through the setup server
MAX_FEED = 4 * 1024 * 1024           # the engine's own cap on one feed (transcribe/server.py MAX_BODY)
READ_TIMEOUT = 60.0                  # one feed: a fraction of a second of audio; the first start loads the model
WATCH_EVERY = 3.0                    # seconds between the Guard's network checks of the running engine
NOT_RUNNING = "The transcribe engine is not running. Press Start first."
TOO_LARGE = "The audio is larger than 4 MB in one piece."
BAD_STREAM = "The stream id is not valid: use the id the engine gave at the start (letters, digits, - and _)."
STREAM_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class TranscribeEngine(EngineHost):
    """The one transcribe engine the setup server runs.

    Besides what EngineHost takes, the Guard callback and its interval can be passed in."""

    NAME, LABEL, TITLE = NAME, "transcribe engine", "Transcribe engine"

    def __init__(self, system=None, environ=None, engines_dir=None, env_root=None, model_dir=None, command=None,
                 base_port: int = DEFAULT_PORT, watch=None, watch_every: float = WATCH_EVERY):
        super().__init__(system, environ, engines_dir, env_root, model_dir, command, base_port)
        self.watch = watch                       # pid -> None: the Guard's network check, called while it runs
        self.watch_every = float(watch_every)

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

    # --- the Guard ---
    def _guard(self, proc) -> None:
        """One Guard check of the running engine's network; a check that fails is said in the log (rule 5)."""
        try:
            self.watch(proc.pid)
        except Exception as e:                              # noqa: BLE001 - the engine goes on, and says why it was not watched
            with self.lock:
                if proc is self.proc:
                    self.log.append(f"[launchpad] The Guard's network check of this engine failed: {e}")

    def _while_running(self, proc, last: float) -> float:
        if self.watch is None or time.monotonic() - last < self.watch_every:
            return last
        last = time.monotonic()
        self._guard(proc)
        return last

    # --- the stream ---
    def _call(self, path: str, data: bytes = b"", stream: str | None = None) -> tuple:
        port = self._running_port()
        if port is None:
            return 409, {"error": NOT_RUNNING}
        if stream is not None:
            if not STREAM_ID.fullmatch(stream):                  # never put an unchecked text in the address
                return 400, {"error": BAD_STREAM}
            path = f"{path}?stream={stream}"
        return self._forward(port, "POST", path, data, READ_TIMEOUT)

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
