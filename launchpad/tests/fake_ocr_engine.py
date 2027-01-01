"""A stand-in for the OCR engine (launchpad/engines/ocria/server.py), for tests. Run as
`python fake_ocr_engine.py --port N [knobs]`. Standard library only.

It behaves like the real engine where the setup server depends on it:
  --listen-socket S  serve on the socket the launcher bound (fd:N or stdin), like the real engine
  --port N        listens on 127.0.0.1:N; prints its arguments first, then a ready line. A busy port: an error, exit 1.
  GET /health     503 for --load seconds (default 0.2), then 200 {"status": "ok", "engine": "ocria",
                  "model_installed": true} (false with --no-model)
  POST /v1/ocr    the file as the body. Like the engine: another Host or any Origin header is refused (403), the body
                  is read first; a PDF or PNG gets 200 {"text", "pages", "bytes", "sha256"} (the size and digest of
                  what arrived, so a test can see the bytes were forwarded whole); anything else gets 415 in words.
Failure knobs: --exit CODE prints an error and exits before listening; --die-on-read exits (code 3) when a file
arrives, without answering; --not-json answers 200 with a plain-text body. Replies are written in 64 KB pieces (rule 9).
"""
import argparse
import hashlib
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

CHUNK = 64 * 1024


sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engines"))
import engine_server  # noqa: E402


class Server(ThreadingHTTPServer):
    allow_reuse_address = False         # like engine_server.LocalServer: a busy port is refused, never shared
    daemon_threads = True

    def server_bind(self):
        # Bind only. HTTPServer.server_bind also runs socket.getfqdn(), which outlasted every test's wait on the
        # macOS CI runner (as in fake_llama_server.py).
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--load", type=float, default=0.2)
    parser.add_argument("--no-model", action="store_true")
    parser.add_argument("--exit", type=int, default=None)
    parser.add_argument("--die-on-read", action="store_true")
    parser.add_argument("--not-json", action="store_true")
    parser.add_argument("--listen-socket")
    args = parser.parse_args(argv)
    print("fake ocr engine args: " + json.dumps(sys.argv[1:]), flush=True)
    if args.exit is not None:
        print("error: the fake OCR engine was told to fail", flush=True)
        return args.exit
    ready_at = time.monotonic() + args.load

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            sys.stderr.write("[fake-ocr] " + (fmt % a) + "\n")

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
                return self.json(200, {"status": "ok", "engine": "ocria", "model": "ocria-nano",
                                       "model_installed": not args.no_model})
            self.json(404, {"error": f"Nothing at {self.path}."})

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
            if self.path != "/v1/ocr":
                return self.json(404, {"error": f"Nothing to POST at {self.path}."})
            if args.die_on_read:
                print("fake ocr engine: dying while reading a file", flush=True)
                os._exit(3)
            if args.not_json:
                return self.answer(200, b"this is not JSON", "text/plain")
            if not body.startswith((b"%PDF-", b"\x89PNG\r\n\x1a\n")):
                return self.json(415, {"error": "Send a PDF, PNG, JPEG or TIFF file."})
            text = f"fake text of {len(body)} bytes"
            self.json(200, {"text": text, "pages": [{"page": 1, "markdown": text, "text": text}],
                            "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()})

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
    print(f"Fake OCR engine is ready at http://127.0.0.1:{args.port}/", flush=True)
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
