"""A stand-in for Open WebUI, for tests. Run as `python fake_open_webui.py serve --port N [--host H]`.

It behaves like the real `open-webui serve` where launchpad depends on it:
  serve --port N      listens on 127.0.0.1:N; GET /health answers 503 for FAKE_OWUI_LOAD_S seconds (default 0.3), then
                      200 {"status": true}; GET /api/version answers {"version": "0.0.0-fake"}; GET /api/config echoes
                      the OpenAI connection it was given, so a test can see where chats would go.
  --version           prints "0.0.0-fake" and exits 0
  Prints the settings it reads from the environment first (OPENAI_API_BASE_URL, ENABLE_OLLAMA_API, DATA_DIR,
  ANONYMIZED_TELEMETRY), as one JSON line, so tests see exactly how it was configured. A busy port: prints an error,
  exits 1. --host other than 127.0.0.1 is reported, never obeyed, so a test can prove launchpad never passed one.
Failure knobs: FAKE_OWUI_EXIT=<code> exits with that code before listening. Standard library only.
"""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

WATCHED = ("OPENAI_API_BASE_URL", "OPENAI_API_KEY", "ENABLE_OLLAMA_API", "DATA_DIR", "ANONYMIZED_TELEMETRY",
           "SCARF_NO_ANALYTICS", "DO_NOT_TRACK", "WEBUI_AUTH")


def arg(name, default=""):
    a = sys.argv[1:]
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default


def main():
    if "--version" in sys.argv:
        print("0.0.0-fake", flush=True)
        return 0
    seen = {k: os.environ.get(k) for k in WATCHED if os.environ.get(k) is not None}
    print("fake open-webui: " + json.dumps({"argv": sys.argv[1:], "env": seen}), flush=True)
    code = os.environ.get("FAKE_OWUI_EXIT")
    if code:
        print("error: could not start", flush=True)
        return int(code)
    port = int(arg("--port", "8080"))
    ready_at = time.monotonic() + float(os.environ.get("FAKE_OWUI_LOAD_S", "0.3"))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):
            if self.path == "/health":
                ok = time.monotonic() >= ready_at
                return self.answer(200 if ok else 503, {"status": True} if ok else {"detail": "starting"})
            if self.path == "/api/version":
                return self.answer(200, {"version": "0.0.0-fake"})
            if self.path == "/api/config":
                return self.answer(200, {"openai_api_base_url": seen.get("OPENAI_API_BASE_URL"),
                                         "ollama": seen.get("ENABLE_OLLAMA_API") != "false"})
            return self.answer(404, {"detail": "not found"})

        def answer(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            for i in range(0, len(data), 65536):            # small writes (AGENTS.md rule 9)
                self.wfile.write(data[i:i + 65536])

    class Server(ThreadingHTTPServer):
        allow_reuse_address = sys.platform != "win32"

        def server_bind(self):
            super(HTTPServer, self).server_bind()           # no getfqdn (slow on macOS)
            self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    try:
        server = Server(("127.0.0.1", port), Handler)
    except OSError as e:
        print(f"error: could not bind 127.0.0.1:{port} ({e})", flush=True)
        return 1
    print(f"Uvicorn running on http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
