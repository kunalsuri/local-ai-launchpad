"""TEMPLATE engine: copy this folder to launchpad/engines/<name>/ to add an engine (README.md beside this file).

Replace `work` with the call into your model, import your packages inside it (never at the top of this file: the
test suite loads it without them), and keep the server from engine_server: it holds the protections every engine
needs (127.0.0.1 only, its own Host, no other web page, a size cap).
  server.py --port 8092    answer POST /v1/run (the input as the request body) and GET /health
  server.py --pull         the setup step: download what the model needs, once (remove it if nothing is needed)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine_server  # noqa: E402

NAME = "template"
DEFAULT_PORT = 8092


def work(body: bytes) -> dict:
    """The model call. Import the engine's packages here, inside the function."""
    return {"bytes": len(body)}


def make_server(port: int, work=work, sock=None):
    return engine_server.make_server(
        port, sock=sock, name=NAME, post_routes={"/v1/run": lambda body: (200, work(body))},
        health=lambda: {"status": "ok", "engine": NAME})


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Template engine.")
    parser.add_argument("--pull", action="store_true", help="download what the model needs, once")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--listen-socket", help="a socket the launcher bound: fd:N or stdin (used instead of --port)")
    args = parser.parse_args(argv)
    if args.pull:
        print("Nothing to download for the template.")
        return 0
    engine_server.run(make_server(args.port, sock=engine_server.listen_socket(args.listen_socket)), "Template engine")
    return 0


if __name__ == "__main__":
    sys.exit(main())
