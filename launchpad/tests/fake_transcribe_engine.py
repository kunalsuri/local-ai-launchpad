"""A stand-in for the transcribe engine (launchpad/engines/transcribe/server.py), for tests. Run as
`python fake_transcribe_engine.py --port N [knobs]`. Standard library only.

It behaves like the real engine where the setup server depends on it:
  --listen-socket S  serve on the socket the launcher bound (fd:N or stdin), like the real engine
  --port N             listens on 127.0.0.1:N; prints its arguments first, then a ready line. A busy port: an error, exit 1.
  GET /health          503 for --load seconds (default 0.2), then 200 {"status": "ok", "engine": "transcribe",
                       "model_installed": true} (false with --no-model)
  POST /v1/stream/start       (empty body or JSON {"language": "en"}) -> {"stream": "fake1"}; 503 in words with
                       --no-model; 409 while a stream is open (one at a time, like the real engine)
  POST /v1/stream/feed?stream=ID    PCM16 body -> {"committed", "tentative", "display", "is_final", "revision",
                       "input_received_ms", ...}. The text grows deterministically: one word ("w1", "w2", ...) per
                       0.5 s of audio fed so far (16000 bytes), the last two of them tentative. An odd length is 400.
  POST /v1/stream/finish?stream=ID  -> the final text (every word committed); the stream is closed
  Like the real engine: another Host or any Origin header is refused (403) and every body is read first. An unknown
  stream is 404 in words.
Failure knobs: --exit CODE prints an error and exits before listening; --die-on-feed exits (code 3) when audio
arrives, without answering. Replies are written in 64 KB pieces (rule 9).
"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

CHUNK = 64 * 1024
BYTES_PER_WORD = 16000          # 0.5 s of PCM16 mono 16 kHz


sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engines"))
import engine_server  # noqa: E402


class Server(ThreadingHTTPServer):
    allow_reuse_address = False         # like engine_server.LocalServer: a busy port is refused, never shared
    daemon_threads = True

    def server_bind(self):
        # Bind only: HTTPServer.server_bind also runs socket.getfqdn() (see fake_ocr_engine.py).
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def words(count: int, final: bool) -> dict:
    items = [f"w{i}" for i in range(1, count + 1)]
    keep = len(items) if final else max(0, len(items) - 2)
    committed, tentative = " ".join(items[:keep]), " ".join(items[keep:])
    if committed and tentative:
        committed += " "
    return {"committed": committed, "tentative": tentative, "display": committed + tentative}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--load", type=float, default=0.2)
    parser.add_argument("--no-model", action="store_true")
    parser.add_argument("--exit", type=int, default=None)
    parser.add_argument("--die-on-feed", action="store_true")
    parser.add_argument("--listen-socket")
    args = parser.parse_args(argv)
    print("fake transcribe engine args: " + json.dumps(sys.argv[1:]), flush=True)
    if args.exit is not None:
        print("error: the fake transcribe engine was told to fail", flush=True)
        return args.exit
    ready_at = time.monotonic() + args.load
    state = {"count": 0, "stream": None, "bytes": 0, "revision": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            sys.stderr.write("[fake-transcribe] " + (fmt % a) + "\n")

        def answer(self, status, payload: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            for start in range(0, len(payload), CHUNK):
                self.wfile.write(payload[start:start + CHUNK])

        def json(self, status, data):
            self.answer(status, json.dumps(data).encode("utf-8"))

        def refusal(self):
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return "This engine answers only at 127.0.0.1 or localhost on its own port."
            if self.headers.get("Origin") is not None:
                return "Requests sent by another web page are refused."
            return ""

        def do_GET(self):
            why = self.refusal()
            if why:
                return self.json(403, {"error": why})
            if self.path == "/health":
                if time.monotonic() < ready_at:
                    return self.json(503, {"error": "loading"})
                return self.json(200, {"status": "ok", "engine": "transcribe", "model_installed": not args.no_model,
                                       "model": "fake-model.gguf"})
            self.json(404, {"error": f"Nothing at {self.path}."})

        def reply_text(self, final: bool):
            count = state["bytes"] // BYTES_PER_WORD
            state["revision"] += 1
            self.json(200, {**words(count, final), "is_final": final, "revision": state["revision"],
                            "input_received_ms": state["bytes"] // 32, "audio_committed_ms": 0, "ms": 0.1})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            parts, left = [], length
            while left > 0:
                piece = self.rfile.read(min(CHUNK, left))
                if not piece:
                    break
                parts.append(piece)
                left -= len(piece)
            body = b"".join(parts)
            why = self.refusal()
            if why:
                return self.json(403, {"error": why})
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path == "/v1/stream/start":
                if args.no_model:
                    return self.json(503, {"error": "The model is not in models/engines/transcribe yet: run this "
                                                    "engine with --pull first."})
                if state["stream"] is not None:
                    return self.json(409, {"error": "A stream is already open: this engine runs one stream at a time."})
                state["count"] += 1
                state["stream"], state["bytes"], state["revision"] = f"fake{state['count']}", 0, 0
                state["language"] = body.decode("utf-8", "replace")
                return self.json(200, {"stream": state["stream"]})
            if url.path not in ("/v1/stream/feed", "/v1/stream/finish"):
                return self.json(404, {"error": f"Nothing to POST at {self.path}."})
            if args.die_on_feed and url.path == "/v1/stream/feed":
                print("fake transcribe engine: dying while reading audio", flush=True)
                os._exit(3)
            if state["stream"] is None or (query.get("stream") or [""])[0] != state["stream"]:
                return self.json(404, {"error": "No open stream with that id: it may have finished, failed or been "
                                                "replaced. Start one with POST /v1/stream/start."})
            if url.path == "/v1/stream/feed":
                if len(body) % 2 or not body:
                    return self.json(400, {"error": "The audio must be 16-bit samples: an even number of bytes."})
                state["bytes"] += len(body)
                return self.reply_text(False)
            state["stream"] = None     # closed before the answer leaves: the next request may already be on its way
            self.reply_text(True)

    try:
        held = engine_server.listen_socket(args.listen_socket)
        server = Server(("127.0.0.1", args.port), Handler, bind_and_activate=held is None)
        if held is not None:
            server.socket.close()
            server.socket, server.server_address = held, held.getsockname()
            server.server_activate()
    except OSError as e:
        print(f"error: could not listen on 127.0.0.1:{args.port}: {e}", flush=True)
        return 1
    print(f"Fake transcribe engine is ready at http://127.0.0.1:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    import faults
    faults.watch_program()
    sys.exit(main())
