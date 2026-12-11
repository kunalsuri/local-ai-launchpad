"""The plumbing every engine's server.py shares (D-10 rule 3). Python standard library only.

An engine server:
  - listens on 127.0.0.1 only, and never reuses an address another program holds;
  - answers only requests whose Host is 127.0.0.1:PORT or localhost:PORT, and refuses a request sent by another web
    page (an Origin other than its own), as the setup page does: without this, any site open in the browser could
    post files to it (DNS rebinding or a plain cross-site POST);
  - reads a request body before it refuses it, so the client gets the error and not a reset connection (rule 8);
  - caps the body it accepts and writes replies in 64 KB pieces (rule 9);
  - answers GET /health, and the POST routes the engine gives it, with JSON;
  - may serve one page of its own at GET / (an engine's page in launchpad/ui/), with a policy that runs only that
    page's script (a fresh nonce per answer) and lets it talk to this engine only. Served from the engine's own
    origin, the page passes the Origin check above as it is: nothing is opened to other pages (backlog B-82).

An engine keeps its own model code in its folder and imports its packages only inside functions, so the test suite
can load it on the project's Python and pass a fake (launchpad/tests/test_engines.py checks this).
"""
from __future__ import annotations

import json
import re
import secrets
import sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
CHUNK = 64 * 1024
DEFAULT_MAX_BODY = 32 * 1024 * 1024
# The setup page's policy (utils/ui_server.py CSP_TEMPLATE): only the page's own script runs, it can reach only this
# engine, and no other site can frame it. style-src keeps 'unsafe-inline' for the same reason as there.
PAGE_CSP = ("default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False      # a port another program holds is refused, never shared (backlog B-12)
    allow_reuse_port = False
    daemon_threads = True


def page_with_nonce(path: Path) -> tuple:
    """-> (the page with a fresh nonce on its <script> tags, the policy that allows exactly those scripts)."""
    nonce = secrets.token_urlsafe(18)
    html = re.sub(rb"<script(?=[\s>])", f'<script nonce="{nonce}"'.encode(), path.read_bytes())
    return html, PAGE_CSP.format(nonce=nonce)


def make_server(port: int, *, name: str, health, post_routes: dict, max_body: int = DEFAULT_MAX_BODY,
                page: Path | None = None) -> LocalServer:
    """A server on 127.0.0.1:port (0 = any free port). health() -> dict; post_routes maps a path to
    handler(body: bytes) -> (status, dict); page, when given, is served at GET / and /index.html."""
    routes = (["GET /"] if page else []) + ["GET /health"] + [f"POST {r}" for r in sorted(post_routes)]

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

        def _read_body(self) -> tuple:
            """-> (body, 0, "") or (None, status, why). Reads everything the client sent first (rule 8)."""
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
                if length <= max_body:
                    parts.append(piece)
            if length > max_body:
                return None, 413, f"The file is larger than this engine accepts ({max_body // 1048576} MB)."
            return b"".join(parts), 0, ""

        def send_bytes(self, status: int, payload: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for header, value in (extra or {}).items():
                self.send_header(header, value)
            self.end_headers()
            for start in range(0, len(payload), CHUNK):
                self.wfile.write(payload[start:start + CHUNK])

        def send_json(self, status: int, data: dict) -> None:
            self.send_bytes(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def send_page(self) -> None:
            try:
                html, csp = page_with_nonce(page)
            except OSError:
                return self.send_json(404, {"error": f"This engine's page is missing: {page}. Get the project's files "
                                                     "again (git) or use the engine's API without it."})
            self.send_bytes(200, html, "text/html; charset=utf-8", {
                "Content-Security-Policy": csp, "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})

        def do_GET(self):
            why = self._refusal()
            if why:
                return self.send_json(403, {"error": why})
            path = self.path.split("?", 1)[0]
            if path == "/health":
                return self.send_json(200, health())
            if page and path in ("/", "/index.html"):
                return self.send_page()
            self.send_json(404, {"error": f"Nothing at {path}. This engine answers {', '.join(routes)}."})

        def do_POST(self):
            body, status, why = self._read_body()
            refusal = self._refusal()
            if refusal:
                return self.send_json(403, {"error": refusal})
            if status:
                return self.send_json(status, {"error": why})
            path = self.path.split("?", 1)[0]
            route = post_routes.get(path)
            if route is None:
                return self.send_json(404, {"error": f"Nothing to POST at {path}."})
            try:
                status, data = route(body)
            except Exception as e:      # the engine's own code failed: say what, keep serving
                status, data = 500, {"error": f"The engine failed: {type(e).__name__}: {e}"}
            self.send_json(status, data)

    return LocalServer((HOST, port), Handler)


def run(server: LocalServer, title: str, has_page: bool = False) -> None:
    host, port = server.server_address[:2]
    if has_page:
        print(f"{title} is ready. Open http://{host}:{port}/ in your browser.  (Ctrl+C stops it)", flush=True)
    else:
        print(f"{title} is ready at http://{host}:{port}/  (GET /health; Ctrl+C stops it)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
