"""Streaming speech to text engine: transcribe.cpp running Nvidia's Nemotron 3.5 ASR streaming 0.6B model.

Runs in its own environment, .engines/transcribe/ (README.md says how to make it), never in the project's .venv:
  server.py --pull [--quant Q4_K_M|Q8_0]   download the pinned model file once, check its size and SHA-256
  server.py --port 8092                    serve on 127.0.0.1:
    POST /v1/stream/start                  (empty body, or JSON {"language": "en"}) -> {"stream": id}
    POST /v1/stream/feed?stream=ID         body: PCM16 little-endian mono 16 kHz bytes -> the text so far
    POST /v1/stream/finish?stream=ID       -> the final text; the stream is closed
    GET  /health

The model goes into models/engines/transcribe/ in this project. transcribe_cpp is imported only inside the
functions that use it, so the test suite can load this file without it.

The transcribe.cpp API used was read from its source (MIT, github.com/handy-computer/transcribe.cpp, bindings/python/
src/transcribe_cpp/__init__.py at fcdf11c): Model(path), Session(model, n_threads=...), Session.stream(task=...,
language=...) -> Stream; Stream.feed(pcm) takes 16 kHz mono float32 (a buffer of format "f" is accepted) and returns a
StreamUpdate (is_final, revision, input_received_ms, audio_committed_ms, ...); Stream.finalize() ends the audio;
Stream.text() -> StreamText(full, committed, tentative) with display = committed + tentative; Stream.reset() frees
the model's one stream. A second stream on the same model raises Busy, so this engine allows one at a time.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from array import array
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine_server  # noqa: E402

REPO = HERE.parents[2]
MODEL_DIR = REPO / "models" / "engines" / "transcribe"       # git-ignored
DEFAULT_PORT = 8092
DEFAULT_QUANT = "Q4_K_M"
MAX_BODY = 4 * 1024 * 1024        # about two minutes of PCM16 in one feed; a browser sends a fraction of a second
IDLE_SECONDS = 120                # a stream nobody has fed for this long is given up, so a closed tab cannot block the model
LANGUAGE = re.compile(r"[A-Za-z][A-Za-z-]{0,15}")
LICENCE_NOTE = ("The Nemotron 3.5 ASR model is under the OpenMDW-1.1 licence (transcribe.cpp, which runs it, is MIT): "
                "https://openmdw.ai/license/1-1/")


class PullError(Exception):
    """A download that must not be used, said in words."""


def manifest() -> dict:
    return json.loads((HERE / "engine.json").read_text(encoding="utf-8"))


def model_files() -> dict:
    """The pinned files by quantisation: {"Q4_K_M": {"quant", "name", "size", "sha256"}, ...}."""
    return {f["quant"]: f for f in manifest()["model"]["files"]}


def pcm16_to_float32(pcm16: bytes) -> array:
    """PCM16 little-endian bytes to float32 samples in [-1, 1): the browser sends the first, transcribe.cpp wants
    the second. The byte order of the wire is little-endian whatever the host's is."""
    pcm = array("h")
    pcm.frombytes(pcm16[:len(pcm16) - len(pcm16) % 2])
    if sys.byteorder == "big":
        pcm.byteswap()
    return array("f", (x / 32768.0 for x in pcm))


def installed_file(model_dir: Path | None = None, quant: str | None = None) -> str | None:
    """The name of the model file to use: the asked quantisation, else the first pinned one that is there."""
    folder = Path(model_dir or MODEL_DIR)
    files = model_files()
    order = [quant] if quant else [DEFAULT_QUANT] + [q for q in files if q != DEFAULT_QUANT]
    for q in order:
        entry = files.get(q)
        if entry and (folder / entry["name"]).is_file():
            return entry["name"]
    return None


def load_session(path: Path):
    """Load the model and make a session (slow: once, at the first stream)."""
    import transcribe_cpp
    model = transcribe_cpp.Model(str(path))
    return transcribe_cpp.Session(model, n_threads=0)


class Transcriber:
    """One model, one stream at a time. The model is loaded at the first start, with `session_factory(path)`
    (injectable for tests). Every call holds one lock: transcribe.cpp itself runs one compute call at a time."""

    def __init__(self, session_factory=load_session, model_dir: Path | None = None, clock=time.monotonic):
        self.factory = session_factory
        self.model_dir = Path(model_dir) if model_dir else None
        self.clock = clock
        self.lock = threading.Lock()
        self.session = None
        self.stream = None
        self.stack = None
        self.stream_id = None
        self.last_used = 0.0

    def _folder(self) -> Path:
        return self.model_dir or MODEL_DIR

    def _close(self) -> None:
        """Give the model's one stream back. Never raises: the caller is already answering a failure."""
        stack, self.stack, self.stream, self.stream_id = self.stack, None, None, None
        if stack is not None:
            try:
                stack.close()
            except Exception:
                pass

    @staticmethod
    def _failed(e: Exception) -> tuple:
        return 500, {"error": f"{type(e).__name__}: {e}"}

    @staticmethod
    def _reply(update, text, started: float, clock) -> dict:
        return {"committed": text.committed, "tentative": text.tentative, "display": text.committed + text.tentative,
                "is_final": bool(update.is_final), "revision": update.revision,
                "input_received_ms": update.input_received_ms, "audio_committed_ms": update.audio_committed_ms,
                "ms": round((clock() - started) * 1000, 1)}

    def health(self) -> dict:
        name = installed_file(self._folder())
        return {"status": "ok", "engine": "transcribe", "model_installed": name is not None,
                "model": name or model_files()[DEFAULT_QUANT]["name"]}

    def start(self, body: bytes) -> tuple:
        language = None
        if body.strip():
            try:
                options = json.loads(body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return 400, {"error": 'Send nothing, or JSON such as {"language": "en"}.'}
            if not isinstance(options, dict):
                return 400, {"error": 'Send nothing, or a JSON object such as {"language": "en"}.'}
            language = options.get("language")
            if language is not None and not (isinstance(language, str) and LANGUAGE.fullmatch(language)):
                return 400, {"error": 'The language must be a short code such as "en", or left out.'}
        with self.lock:
            if self.stream is not None:
                if self.clock() - self.last_used < IDLE_SECONDS:
                    return 409, {"error": "A stream is already open: this engine runs one stream at a time. "
                                          "Finish it first (POST /v1/stream/finish?stream=ID)."}
                self._close()      # nobody has fed it for IDLE_SECONDS: it was abandoned
            name = installed_file(self._folder())
            if name is None:
                return 503, {"error": f"The model is not in {self._folder()} yet: run this engine with --pull first."}
            try:
                if self.session is None:
                    self.session = self.factory(self._folder() / name)
                stack = contextlib.ExitStack()
                self.stream = stack.enter_context(self.session.stream(task="transcribe", language=language))
                self.stack = stack
            except Exception as e:
                self._close()
                return self._failed(e)
            self.stream_id = secrets.token_hex(8)
            self.last_used = self.clock()
            return 200, {"stream": self.stream_id}

    def _find(self, query: dict):
        wanted = (query.get("stream") or [""])[0]
        if self.stream is not None and wanted and secrets.compare_digest(wanted, self.stream_id):
            return None
        return 404, {"error": "No open stream with that id: it may have finished, failed or been replaced. "
                              "Start one with POST /v1/stream/start and pass ?stream=ID."}

    def feed(self, body: bytes, query: dict) -> tuple:
        if len(body) % 2:
            return 400, {"error": "The audio must be 16-bit samples: an even number of bytes (PCM16, mono, 16 kHz)."}
        if not body:
            return 400, {"error": "Send the audio as the request body (PCM16 little-endian, mono, 16 kHz)."}
        with self.lock:
            missing = self._find(query)
            if missing:
                return missing
            started = self.clock()
            try:
                update = self.stream.feed(pcm16_to_float32(body))
                reply = self._reply(update, self.stream.text(), started, self.clock)
            except Exception as e:
                self._close()
                return self._failed(e)
            self.last_used = self.clock()
            return 200, reply

    def finish(self, body: bytes, query: dict) -> tuple:
        with self.lock:
            missing = self._find(query)
            if missing:
                return missing
            started = self.clock()
            try:
                update = self.stream.finalize()
                reply = self._reply(update, self.stream.text(), started, self.clock)
            except Exception as e:
                self._close()
                return self._failed(e)
            self._close()
            return 200, reply


# These routes name their stream in the URL (?stream=ID): engine_server hands them the parsed query.
Transcriber.feed.wants_query = True
Transcriber.finish.wants_query = True


# --- --pull -------------------------------------------------------------------------------------------------

class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Follow a redirect (Hugging Face sends the file from its CDN) only when it stays on https."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError(f"refused a redirect to {newurl!r}: only https is followed")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(url: str):
    opener = urllib.request.build_opener(HttpsOnlyRedirect())
    return opener.open(urllib.request.Request(url, headers={"User-Agent": "local-ai-launchpad"}), timeout=60)


def pull(quant: str = DEFAULT_QUANT, *, model_dir: Path | None = None, opener=None, say=print,
         files: dict | None = None) -> Path:
    """Download the pinned model file into the models folder. The only host contacted besides the package index is
    Hugging Face and the file host it redirects to (engine.json lists them). The file is written to a .part file,
    checked for size and SHA-256, and only then renamed; a file that does not match is deleted and refused."""
    files = files or model_files()
    entry = files.get(quant)
    if entry is None:
        raise PullError(f"There is no {quant!r} file pinned. Choose one of: {', '.join(files)}.")
    folder = Path(model_dir or MODEL_DIR)
    final = folder / entry["name"]
    say(LICENCE_NOTE)
    if final.is_file() and final.stat().st_size == entry["size"] and _sha256_of(final) == entry["sha256"]:
        say(f"{final} is already here and matches the pinned SHA-256: nothing to download.")
        return final
    pinned = manifest()["model"]
    url = f"https://huggingface.co/{pinned['repo']}/resolve/{pinned['revision']}/{entry['name']}"
    folder.mkdir(parents=True, exist_ok=True)
    part = final.with_name(final.name + ".part")
    say(f"Downloading {entry['name']} ({entry['size'] // 1048576} MB) into {folder} ...")
    try:
        try:
            with (opener or open_url)(url) as response:
                if not response.geturl().lower().startswith("https://"):
                    raise PullError(f"The download ended on {response.geturl()!r}: only https is accepted.")
                digest, total = hashlib.sha256(), 0
                with open(part, "wb") as out:
                    while True:
                        piece = response.read(1024 * 1024)
                        if not piece:
                            break
                        total += len(piece)
                        if total > entry["size"]:
                            raise PullError(f"The file is larger than the pinned {entry['size']} bytes: refused.")
                        digest.update(piece)
                        out.write(piece)
        except (urllib.error.URLError, OSError) as e:
            raise PullError(f"The download failed: {e}") from e
        if total != entry["size"]:
            raise PullError(f"The file is {total} bytes, the pinned size is {entry['size']} bytes: refused.")
        if digest.hexdigest() != entry["sha256"]:
            raise PullError("The file's SHA-256 does not match the pinned one: refused. "
                            f"Got {digest.hexdigest()}, wanted {entry['sha256']}.")
        part.replace(final)
    finally:
        part.unlink(missing_ok=True)
    say(f"Ready: {final}")
    return final


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for piece in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(piece)
    return digest.hexdigest()


def make_server(port: int, engine: Transcriber | None = None, sock=None):
    engine = engine or Transcriber()
    return engine_server.make_server(
        port, sock=sock, name="transcribe", max_body=MAX_BODY, health=engine.health,
        post_routes={"/v1/stream/start": engine.start, "/v1/stream/feed": engine.feed,
                     "/v1/stream/finish": engine.finish})


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Streaming speech to text: transcribe.cpp with Nemotron 3.5 ASR.")
    parser.add_argument("--pull", action="store_true", help="download the model file once")
    parser.add_argument("--quant", choices=list(model_files()), default=None,
                        help=f"with --pull, which file to download (default {DEFAULT_QUANT}); serving uses the one installed")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port on 127.0.0.1 (default {DEFAULT_PORT})")
    parser.add_argument("--listen-socket", help="a socket the launcher bound: fd:N or stdin (used instead of --port)")
    args = parser.parse_args(argv)
    if args.pull:
        try:
            pull(args.quant or DEFAULT_QUANT)
        except PullError as e:
            print(str(e), file=sys.stderr)
            return 1
        return 0
    if installed_file(MODEL_DIR) is None:
        print(f"The model is not in {MODEL_DIR} yet: run this with --pull first.", file=sys.stderr)
    engine_server.run(make_server(args.port, sock=engine_server.listen_socket(args.listen_socket)), "The transcribe engine")
    return 0


if __name__ == "__main__":
    sys.exit(main())
