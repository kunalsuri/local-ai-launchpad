"""A stand-in for llama-server's WebSocket /v1/realtime transcription, for tests. Run as
`python fake_realtime_server.py --port N [knobs]`. Standard library only; the RFC 6455 server side is written out here.
Facts read from ggml-org/llama.cpp at fdbe493: README.md 'WebSocket /v1/realtime', server-realtime.cpp, and
server-context.cpp (the streaming-encoder loop that Voxtral uses).

  GET /v1/realtime?intent=transcription   upgrade (Upgrade: websocket, Sec-WebSocket-Version: 13, 101 with the accept
                  key). Client frames must be masked: an unmasked one is answered with close 1002. Text, continuation,
                  ping (pong) and close (echoed) frames; server frames are unmasked, 7, 16 or 64-bit lengths.
  on open         session.created (audio.input.format rate 16000, turn_detection null)
  session.update  only audio.input.format.rate (8000..192000) -> session.updated, else an error
  input_audio_buffer.append    base64 PCM16 mono; one word delta (conversation.item.input_audio_transcription.delta)
                  per 0.5 s of non-silent audio at the session rate; bad base64 is an error
  input_audio_buffer.commit    empty: an error of type input_audio_buffer_commit_empty; else input_audio_buffer.committed
                  (item_id, previous_item_id) then conversation.item.input_audio_transcription.completed (transcript).
                  "final": true ends the input and sends NO committed: only .completed for the open item (its words,
                  "" when no audio came, never the empty-buffer error), then the server closes (1000)
  input_audio_buffer.clear     answers input_audio_buffer.cleared; the fake keeps what it heard
  Any other event type, or text that is not JSON, is an error whose message names it.
Also GET /health (200) and GET /v1/models (one model). Knobs: --no-realtime (404 JSON, no upgrade, like an old
llama.cpp), --drop-after N (hang up without a close frame once N client frames are handled), --record PATH (one JSON
line for the connect, each event type, and the close). Replies are written in 64 KB pieces (rule 9).

The test-only client: connect(port, path), send_text, send_frame, recv_frame, recv_event. The real client comes later.
"""
import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

CHUNK = 64 * 1024
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
MODEL_ID = "fake-realtime-model"
TRANSCRIPTION = "conversation.item.input_audio_transcription"


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


# --- frames (used by the server and by the test client) -------------------------------------------------------
def encode_frame(opcode: int, payload: bytes = b"", masked=False, fin=True, mask_key=b"\x37\xfa\x21\x3d") -> bytes:
    head = bytes([(0x80 if fin else 0) | opcode])
    n = len(payload)
    flag = 0x80 if masked else 0
    if n < 126:
        head += bytes([flag | n])
    elif n < 65536:
        head += bytes([flag | 126]) + struct.pack(">H", n)
    else:
        head += bytes([flag | 127]) + struct.pack(">Q", n)
    if masked:
        head += mask_key
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload)) if n < 4096 else _mask_long(payload, mask_key)
    return head + payload


def _mask_long(payload: bytes, key: bytes) -> bytes:
    stream = (key * (len(payload) // 4 + 1))[:len(payload)]
    return (int.from_bytes(payload, "big") ^ int.from_bytes(stream, "big")).to_bytes(len(payload), "big")


def read_frame(read_exact):
    """(fin, opcode, masked, payload) from read_exact(n), which raises ConnectionError at the end of the stream."""
    b1, b2 = read_exact(2)
    n = b2 & 0x7F
    if n == 126:
        n = struct.unpack(">H", read_exact(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", read_exact(8))[0]
    masked = bool(b2 & 0x80)
    key = read_exact(4) if masked else b""
    payload = read_exact(n) if n else b""
    if masked and n:
        payload = _mask_long(payload, key)
    return bool(b1 & 0x80), b1 & 0x0F, masked, payload


def send_all(sock, data: bytes):
    for start in range(0, len(data), CHUNK):
        sock.sendall(data[start:start + CHUNK])


# --- the test-only client -------------------------------------------------------------------------------------
def _recv_exact(sock, n):
    parts = []
    while n:
        piece = sock.recv(min(n, CHUNK))
        if not piece:
            raise ConnectionError("the connection ended")
        parts.append(piece)
        n -= len(piece)
    return b"".join(parts)


def connect(port, path="/v1/realtime?intent=transcription", timeout=10):
    """Open the socket, do the handshake and check the answer; returns the socket."""
    sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    sock.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
    head = b""
    while not head.endswith(b"\r\n\r\n"):         # byte by byte: the first frame may follow at once
        piece = sock.recv(1)
        if not piece:
            sock.close()
            raise ConnectionError("the server hung up during the handshake")
        head += piece
    text = head.decode("latin-1")
    if not text.startswith("HTTP/1.1 101") or f"Sec-WebSocket-Accept: {accept_key(key)}" not in text:
        sock.close()
        raise ConnectionError("no upgrade: " + text.splitlines()[0])
    return sock


def send_frame(sock, opcode, payload=b"", masked=True, fin=True):
    send_all(sock, encode_frame(opcode, payload, masked=masked, fin=fin))


def send_text(sock, text: str):
    send_frame(sock, 1, text.encode("utf-8"))


def recv_frame(sock):
    """(fin, opcode, payload)"""
    fin, opcode, _, payload = read_frame(lambda n: _recv_exact(sock, n))
    return fin, opcode, payload


def recv_event(sock) -> dict:
    """The next text frame as a dict; answers nothing, skips pongs."""
    while True:
        _, opcode, payload = recv_frame(sock)
        if opcode == 1:
            return json.loads(payload.decode("utf-8"))
        if opcode == 8:
            raise ConnectionError("the server closed: " + payload.hex())
        if opcode != 10:
            raise AssertionError(f"unexpected frame, opcode {opcode}")


# --- the server -----------------------------------------------------------------------------------------------
class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def error_event(message, kind="invalid_request_error"):
    return {"type": "error", "error": {"type": kind, "code": None, "message": message, "param": None}}


def session_object(rate):
    return {"type": "transcription", "audio": {"input": {"format": {"type": "audio/pcm", "rate": rate}, "turn_detection": None}}}


class Conversation:
    """What one connection has heard so far."""

    def __init__(self):
        self.rate = 16000
        self.items = 0
        self.previous = None
        self.fresh_item()

    def fresh_item(self):
        self.items += 1
        self.item_id = f"item_{self.items:04d}"
        self.pending = 0            # bytes appended since the last commit
        self.voiced = 0             # samples of non-silent chunks
        self.words = []

    def add_audio(self, pcm: bytes):
        """The new word deltas this audio makes."""
        self.pending += len(pcm)
        if any(pcm):
            self.voiced += len(pcm) // 2
        deltas = []
        while len(self.words) < self.voiced // (self.rate // 2):
            word = WORDS[len(self.words) % len(WORDS)]
            self.words.append(word)
            deltas.append(word if len(self.words) == 1 else " " + word)
        return deltas


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--no-realtime", action="store_true")
    parser.add_argument("--drop-after", type=int, default=None)
    parser.add_argument("--record", default=None)
    args = parser.parse_args(argv)
    print("fake realtime server args: " + json.dumps(sys.argv[1:]), flush=True)
    record_lock = threading.Lock()

    def record(entry):
        if args.record:
            with record_lock, open(args.record, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *a):
            sys.stderr.write("[fake-realtime] " + (fmt % a) + "\n")

        def answer(self, status, data, headers=()):
            payload = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            for start in range(0, len(payload), CHUNK):
                self.wfile.write(payload[start:start + CHUNK])

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.path == "/health":
                return self.answer(200, {"status": "ok"})
            if url.path == "/v1/models":
                return self.answer(200, {"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]})
            if url.path != "/v1/realtime" or args.no_realtime:
                return self.answer(404, {"error": {"code": 404, "message": "File Not Found", "type": "not_found_error"}})
            h = self.headers
            if "websocket" not in (h.get("Upgrade") or "").lower() or "upgrade" not in (h.get("Connection") or "").lower():
                return self.answer(426, {"error": {"code": 426, "message": "Upgrade Required", "type": "invalid_request_error"}},
                                   [("Sec-WebSocket-Version", "13")])
            if h.get("Sec-WebSocket-Version") != "13":
                return self.answer(426, {"error": {"code": 426, "message": "unsupported WebSocket version", "type": "invalid_request_error"}},
                                   [("Sec-WebSocket-Version", "13")])
            key = h.get("Sec-WebSocket-Key")
            if not key:
                return self.answer(400, {"error": {"code": 400, "message": "no Sec-WebSocket-Key", "type": "invalid_request_error"}})
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept_key(key))
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            record({"type": "_connect", "query": url.query})
            try:
                self.talk()
            except (ConnectionError, OSError):
                pass

        # -- the conversation --
        def read_exact(self, n):
            data = self.rfile.read(n)
            if len(data) < n:
                raise ConnectionError("the client hung up")
            return data

        def send(self, opcode, payload=b""):
            send_all(self.connection, encode_frame(opcode, payload))

        def say(self, event):
            self.send(1, json.dumps(event).encode("utf-8"))

        def close(self, code):
            self.send(8, struct.pack(">H", code))

        def talk(self):
            convo = Conversation()
            self.say({"type": "session.created", "session": session_object(convo.rate)})
            message, frames = b"", 0
            while True:
                fin, opcode, masked, payload = read_frame(self.read_exact)
                frames += 1
                if not masked:
                    record({"type": "_unmasked"})
                    return self.close(1002)
                if opcode == 8:
                    record({"type": "_close"})
                    return self.send(8, payload[:2])
                if opcode == 9:
                    self.send(10, payload)
                elif opcode == 10:
                    pass
                elif opcode in (1, 0):
                    message += payload
                    if fin:
                        text, message = message, b""
                        if self.event(convo, text) == "end":
                            return self.close(1000)
                else:
                    return self.close(1003)
                if args.drop_after is not None and frames >= args.drop_after:
                    record({"type": "_drop"})
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return

        def event(self, convo, raw: bytes):
            try:
                data = json.loads(raw.decode("utf-8"))
                kind = data["type"]
            except (ValueError, KeyError, TypeError):
                record({"type": "_not_json"})
                return self.say(error_event("invalid JSON event"))
            record({"type": kind})
            if kind == "session.update":
                try:
                    rate = data["session"]["audio"]["input"]["format"]["rate"]
                except (KeyError, TypeError):
                    rate = None
                if isinstance(rate, bool) or not isinstance(rate, int) or not 8000 <= rate <= 192000:
                    return self.say(error_event("session.update: the input audio rate must be between 8000 and 192000 Hz"))
                convo.rate = rate
                return self.say({"type": "session.updated", "session": session_object(rate)})
            if kind == "input_audio_buffer.append":
                try:
                    pcm = base64.b64decode(data.get("audio", ""), validate=True)
                except (ValueError, TypeError):
                    return self.say(error_event("invalid base64 audio"))
                for delta in convo.add_audio(pcm):
                    self.say({"type": TRANSCRIPTION + ".delta", "item_id": convo.item_id, "delta": delta})
                return None
            if kind == "input_audio_buffer.commit":
                if data.get("final") is True:
                    self.say({"type": TRANSCRIPTION + ".completed", "item_id": convo.item_id,
                              "transcript": "".join(w if i == 0 else " " + w for i, w in enumerate(convo.words))})
                    return "end"
                if convo.pending == 0:
                    self.say(error_event("input_audio_buffer.commit: the buffer is empty", "input_audio_buffer_commit_empty"))
                else:
                    self.say({"type": "input_audio_buffer.committed", "item_id": convo.item_id,
                              "previous_item_id": convo.previous})
                    self.say({"type": TRANSCRIPTION + ".completed", "item_id": convo.item_id,
                              "transcript": "".join(w if i == 0 else " " + w for i, w in enumerate(convo.words))})
                    convo.previous = convo.item_id
                    convo.fresh_item()
                return None
            if kind == "input_audio_buffer.clear":
                return self.say({"type": "input_audio_buffer.cleared"})
            return self.say(error_event(f"unknown event type: {kind}"))

    try:
        server = Server(("127.0.0.1", args.port), Handler)
    except OSError as e:
        print(f"error: could not listen on 127.0.0.1:{args.port}: {e}", flush=True)
        return 1
    print(f"Fake realtime server is ready at http://127.0.0.1:{args.port}/", flush=True)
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
