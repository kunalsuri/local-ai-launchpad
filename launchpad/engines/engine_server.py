"""The plumbing every engine's server.py shares. Python standard library only.

An engine server:
  - listens on 127.0.0.1 only, and never reuses an address another program holds;
  - answers only requests whose Host is 127.0.0.1:PORT or localhost:PORT, and refuses a request sent by another web
    page (an Origin other than its own), as the setup page does: without this, any site open in the browser could
    post files to it (DNS rebinding or a plain cross-site POST);
  - reads a request body before it refuses it, so the client gets the error and not a reset connection (rule 8);
  - caps the body it accepts and writes replies in 64 KB pieces (rule 9);
  - answers GET /health, and the POST routes the engine gives it, with JSON.

An engine keeps its own model code in its folder and imports its packages only inside functions, so the test suite
can load it on the project's Python and pass a fake (launchpad/tests/test_engines.py checks this).
"""
from __future__ import annotations

import json
import os
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

HOST = "127.0.0.1"
CHUNK = 64 * 1024
DEFAULT_MAX_BODY = 32 * 1024 * 1024
ASK = "[launchpad] listen-socket wanted by process "     # chat_server.LISTEN_ASK reads this line


def listen_socket(spec: str | None):
    """The socket the launcher bound for this engine (--listen-socket): "fd:N" (inherited) or "stdin" (Windows: say
    this process's id, then read what socket.share() made for it). None without the option."""
    if not spec:
        return None
    if spec.startswith("fd:"):
        return socket.socket(fileno=int(spec[3:]))
    if spec != "stdin":
        raise ValueError(f"--listen-socket takes fd:N or stdin, not {spec!r}")
    print(f"{ASK}{os.getpid()}", flush=True)
    data = sys.stdin.buffer.read()
    if not data:
        raise OSError("the launcher closed stdin without handing over the port")
    return socket.fromshare(data)


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False      # a port another program holds is refused, never shared
    allow_reuse_port = False
    daemon_threads = True

    def server_bind(self):
        # Bind only. HTTPServer.server_bind also runs socket.getfqdn(), which can take tens of seconds on macOS (seen on
        # the CI runner): the engine would listen that much later. ui_server.Server and chat_server do the same.
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def make_server(port: int, *, name: str, health, post_routes: dict, max_body: int = DEFAULT_MAX_BODY, sock=None) -> LocalServer:
    """A server on 127.0.0.1:port (0 = any free port), or on sock, a socket already bound (port is then not used).
    health() -> dict; post_routes maps a path to
    handler(body: bytes) -> (status, dict). A handler that
    sets `wants_query = True` is called handler(body, query) instead, query being the parsed query string
    ({"stream": ["abc"]}), for routes that name what they work on in the URL."""

    class Handler(BaseHTTPRequestHandler):
        server_version = f"launchpad-engine-{name}"
        sys_version = ""

        def log_message(self, fmt, *args):
            sys.stderr.write(f"[{name}] {self.address_string()} {fmt % args}\n")

        def _refusal(self) -> str:
            port = self.server.server_address[1]
            own = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if self.headers.get("Host", "") not in own:
                return "This engine answers only at 127.0.0.1 or localhost on its own port."
            origin = self.headers.get("Origin")
            if origin is not None and origin not in {f"http://{h}" for h in own}:
                return "Requests sent by another web page are refused."
            return ""

        def _read_body(self, keep: bool = True) -> tuple:
            """-> (body, 0, "") or (None, status, why). Reads everything the client sent first (rule 8). keep=False
            (a request already refused) reads it and drops it: any web page can send a big one."""
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                return None, 411, "Send the file with a Content-Length."
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self.close_connection = True
                return None, 400, "Content-Length is not a number."
            if length < 0:
                self.close_connection = True
                return None, 400, "Content-Length is not a number."
            parts, left = [], length
            while left > 0:
                piece = self.rfile.read(min(CHUNK, left))
                if not piece:
                    break
                left -= len(piece)
                if keep and length <= max_body:
                    parts.append(piece)
            if length > max_body:
                return None, 413, f"The file is larger than this engine accepts ({max_body // 1048576} MB)."
            return b"".join(parts), 0, ""

        def send_json(self, status: int, data: dict) -> None:
            payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            for start in range(0, len(payload), CHUNK):
                self.wfile.write(payload[start:start + CHUNK])

        def do_GET(self):
            why = self._refusal()
            if why:
                return self.send_json(403, {"error": why})
            path = self.path.split("?", 1)[0]
            if path == "/health":
                return self.send_json(200, health())
            self.send_json(404, {"error": f"Nothing at {path}. This engine answers GET /health and POST "
                                          f"{', '.join(sorted(post_routes)) or '(nothing)'}."})

        def do_POST(self):
            refusal = self._refusal()                    # from the headers alone, so a refused body is not kept
            body, status, why = self._read_body(keep=not refusal)
            if refusal:
                return self.send_json(403, {"error": refusal})
            if status:
                return self.send_json(status, {"error": why})
            path = self.path.split("?", 1)[0]
            route = post_routes.get(path)
            if route is None:
                return self.send_json(404, {"error": f"Nothing to POST at {path}."})
            try:
                if getattr(route, "wants_query", False):
                    status, data = route(body, urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query))
                else:
                    status, data = route(body)
            except Exception as e:      # the engine's own code failed: say what, keep serving
                status, data = 500, {"error": f"The engine failed: {type(e).__name__}: {e}"}
            self.send_json(status, data)

    if sock is None:
        return LocalServer((HOST, port), Handler)
    server = LocalServer((HOST, port), Handler, bind_and_activate=False)
    server.socket.close()
    server.socket, server.server_address = sock, sock.getsockname()
    server.server_name, server.server_port = HOST, server.server_address[1]
    server.server_activate()
    return server


def run(server: LocalServer, title: str) -> None:
    host, port = server.server_address[:2]
    print(f"{title} is ready at http://{host}:{port}/  (GET /health; Ctrl+C stops it)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
