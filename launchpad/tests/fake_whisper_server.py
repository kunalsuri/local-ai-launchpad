"""A stand-in for whisper.cpp's `whisper-server`, for tests. Run as `python fake_whisper_server.py --port N [knobs]`.
Standard library only. Facts read from ggml-org/whisper.cpp at c331e9c, examples/server/server.cpp.

  --host H --port N -m MODEL --inference-path P --convert   as the real flags (--convert is only recorded)
  -h, --help      prints the usage to stderr only (whisper_print_usage) and exits 0. It lists --host, --port,
                  --inference-path and --convert, so a probe can look for them.
  anything else   an unknown argument (--version is one: the real server has none): `error: unknown argument: <arg>`
                  and then the usage, both on stderr, and exit 0 too. A probe cannot tell a known flag from an
                  unknown one by the exit code; it must read stderr.
  GET /health     503 {"status": "loading model"} for --load seconds (default 0.2), then 200 {"status": "ok"}
  POST <path>     multipart/form-data, field `file` (a WAV; else 400 "failed to read audio data"), optional
                  response_format json (default), text, verbose_json (srt and vtt are text). The text is one word per
                  full 0.5 s of audio ("one two ..."), nothing for all-zero samples; --text TEXT fixes it.
  POST /load      multipart field `model`: a path that exists gets 200 "Load was successful!"
Knobs: --delay SECONDS, --fail-inference (500), --exit CODE (before listening), --die-on-inference (exit 3, no answer),
--record PATH (one JSON line per request: method, path, fields, values, file_bytes). Binds 127.0.0.1 only (or the
Unix socket, with --sockets). The body is
read before any refusal (rule 8); replies are written in 64 KB pieces (rule 9).
--sockets       a build like whisper.cpp v1.9.6 (examples/server/server.cpp, read 2026-12-18): its usage says --host
                takes "a unix socket path ending in .sock", and a --host ending in .sock listens on that Unix socket
                (no TCP port). Without the knob, an older build: the usage has no such words and --host is an address.
"""
import argparse
import email.parser
import email.policy
import io
import json
import os
import socketserver
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

CHUNK = 64 * 1024
WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
USAGE = """usage: whisper-server [options]

options:
  -h,        --help              show this help message and exit
             --host HOST         [127.0.0.1] the IP address to listen on
             --port N            [8080     ] the port number to listen on
  -m FNAME,  --model FNAME       [models/ggml-base.en.bin] model path
             --inference-path P  [/inference] the path of the inference endpoint
             --convert           [false    ] convert audio to WAV, requires ffmpeg on the server
"""
SOCKET_USAGE = USAGE.replace("the IP address to listen on",
                             "Hostname/ip-adress for the server, or a unix socket path ending in .sock")


def encode_multipart(fields: dict, files: dict, boundary="----fakeboundary7MA4YWxkTrZu0gW"):
    """Test helper: (content type, body) for multipart/form-data. files: name -> (filename, bytes, content type)."""
    out = []
    for name, value in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
    for name, (filename, data, ctype) in files.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                   f"Content-Type: {ctype}\r\n\r\n".encode("utf-8") + data + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode("utf-8"))
    return f"multipart/form-data; boundary={boundary}", b"".join(out)


def parse_multipart(content_type: str, body: bytes):
    """(values, files): the text fields, and the file fields as name -> bytes."""
    message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        b"Content-Type: " + content_type.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    values, files = {}, {}
    if not message.is_multipart():
        return values, files
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if name is None:
            continue
        payload = part.get_payload(decode=True) or b""
        if part.get_filename() is not None:
            files[name] = payload
        else:
            values[name] = payload.decode("utf-8", "replace")
    return values, files


def read_wav(data: bytes):
    """(seconds, silent) of a PCM16 WAV, or None when it is not one."""
    if not (data[:4] == b"RIFF" and data[8:12] == b"WAVE"):
        return None
    try:
        with wave.open(io.BytesIO(data)) as w:
            if w.getsampwidth() != 2 or w.getframerate() <= 0:
                return None
            frames = w.readframes(w.getnframes())
            return w.getnframes() / w.getframerate(), not any(frames)
    except (wave.Error, EOFError):
        return None


def canned_text(seconds: float, silent: bool) -> str:
    if silent:
        return ""
    count = int(seconds / 0.5 + 1e-9)
    return " ".join(WORDS[i % len(WORDS)] for i in range(count))


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        # Bind only: HTTPServer.server_bind also runs socket.getfqdn(), which outlasts a test's wait on macOS CI.
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


if hasattr(socketserver, "ThreadingUnixStreamServer"):
    class UnixServer(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

        def get_request(self):
            conn, _ = super().get_request()
            return conn, ("unix", 0)        # BaseHTTPRequestHandler wants a (host, port) pair to name the client
else:
    UnixServer = None


def build_parser():
    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    p.add_argument("-h", "--help", action="store_true")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("-m", "--model", default="")
    p.add_argument("--inference-path", default="/inference")
    p.add_argument("--convert", action="store_true")
    p.add_argument("--load", type=float, default=0.2)
    p.add_argument("--text", default=None)
    p.add_argument("--delay", type=float, default=0.0)
    p.add_argument("--fail-inference", action="store_true")
    p.add_argument("--exit", type=int, default=None)
    p.add_argument("--die-on-inference", action="store_true")
    p.add_argument("--record", default=None)
    p.add_argument("--sockets", action="store_true")
    return p


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args, unknown = build_parser().parse_known_args(argv)
    usage = SOCKET_USAGE if args.sockets else USAGE
    if args.help:
        sys.stderr.write(usage)
        return 0
    if unknown:
        sys.stderr.write(f"error: unknown argument: {unknown[0]}\n{usage}")
        return 0
    print("fake whisper-server args: " + json.dumps(argv), flush=True)
    if args.exit is not None:
        print("error: the fake whisper-server was told to fail", flush=True)
        return args.exit
    ready_at = time.monotonic() + args.load
    record_lock = threading.Lock()

    def record(entry):
        if args.record:
            with record_lock, open(args.record, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            sys.stderr.write("[fake-whisper] " + (fmt % a) + "\n")

        def answer(self, status, payload: bytes, ctype="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            for start in range(0, len(payload), CHUNK):
                self.wfile.write(payload[start:start + CHUNK])

        def json(self, status, data):
            self.answer(status, json.dumps(data).encode("utf-8"))

        def do_GET(self):
            record({"method": "GET", "path": self.path})
            if self.path == "/health":
                if time.monotonic() < ready_at:
                    return self.json(503, {"status": "loading model"})
                return self.json(200, {"status": "ok"})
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
            values, files = parse_multipart(self.headers.get("Content-Type", ""), b"".join(parts))
            record({"method": "POST", "path": self.path, "fields": sorted(list(values) + list(files)), "values": values,
                    "file_bytes": len(files["file"]) if "file" in files else None})
            if self.path == "/load":
                return self.load(values)
            if self.path != args.inference_path:
                return self.json(404, {"error": f"Nothing to POST at {self.path}."})
            if time.monotonic() < ready_at:
                return self.json(503, {"status": "loading model"})
            if args.die_on_inference:
                print("fake whisper-server: dying while transcribing", flush=True)
                os._exit(3)
            if args.delay:
                time.sleep(args.delay)
            if args.fail_inference:
                return self.json(500, {"error": "the fake whisper-server was told to fail"})
            if "file" not in files:
                return self.json(400, {"error": "no 'file' field in the request"})
            audio = read_wav(files["file"])
            if audio is None:
                return self.json(400, {"error": "failed to read audio data"})
            seconds, silent = audio
            text = args.text if args.text is not None else canned_text(seconds, silent)
            fmt = values.get("response_format", "json")
            if fmt in ("text", "srt", "vtt"):
                return self.answer(200, text.encode("utf-8"), "text/html; charset=utf-8")
            if fmt == "verbose_json":
                seconds = round(seconds, 3)
                return self.json(200, {"task": "transcribe", "language": "english", "duration": seconds, "text": text,
                                       "segments": [{"id": 0, "text": text, "start": 0.0, "end": seconds}]})
            self.json(200, {"text": text})

        def load(self, values):
            if "model" not in values:
                return self.json(400, {"error": "no 'model' field in the request"})
            if not os.path.exists(values["model"]):
                return self.json(400, {"error": "model not found!"})
            self.answer(200, b"Load was successful!", "application/text")

    on_socket = args.sockets and args.host.endswith(".sock")
    try:
        if on_socket:
            server = UnixServer(args.host, Handler)
        else:
            server = Server(("127.0.0.1", args.port), Handler)
    except OSError as e:
        print(f"error: could not listen on {args.host if on_socket else f'127.0.0.1:{args.port}'}: {e}", flush=True)
        return 1
    print(f"Fake whisper-server is ready at {'unix://' + args.host if on_socket else f'http://127.0.0.1:{args.port}/'}",
          flush=True)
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
