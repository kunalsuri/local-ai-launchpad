"""OCRia-nano engine: local OCR of PDFs and pictures, run by LlamaIndex's LiteParse (D-10).

Runs in its own environment, .engines/ocria/ (README.md says how to make it), never in the project's .venv:
  server.py --pull            download OCRia-nano and ONNX Runtime once (LiteParse checks the model's SHA-256)
  server.py --port 8091       serve the OCR page at http://127.0.0.1:8091/ (launchpad/ui/ocr/index.html), and answer
                              POST /v1/ocr (the file as the request body) and GET /health, on 127.0.0.1 only
  server.py --file scan.png   read one file and print its Markdown, without a server

The model goes into models/engines/ocria-nano in this project (LITEPARSE_MODEL_DIR), unless that variable is set.
LiteParse is imported only inside the functions that use it, so the test suite can load this file without it.
API used, as read in LiteParse 2.23.3's source: LiteParse(ocr_backend=..., output_format=...).parse(path) -> result
with .text and .pages[].page_num / .markdown; models.pull("ocria-nano") -> the install folder.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine_server  # noqa: E402

REPO = HERE.parents[2]
MODEL_DIR = REPO / "models" / "engines"        # LiteParse adds ocria-nano/ under it; git-ignored
PAGE = HERE.parents[1] / "ui" / "ocr" / "index.html"   # served at GET /: drop a file, get its text
MODEL = "ocria-nano"
DEFAULT_PORT = 8091
MAX_BODY = 32 * 1024 * 1024
# The file's own first bytes decide its type; a name or a Content-Type header could say anything.
SIGNATURES = ((b"%PDF-", ".pdf"), (b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"),
              (b"II*\x00", ".tiff"), (b"MM\x00*", ".tiff"))
LICENCE_NOTE = ("OCRia-nano's weights are under their own licence (OCRia-nano Model License, based on Open RAIL-M), "
                "not LiteParse's Apache-2.0: https://huggingface.co/llamaindex/OCRia-nano")


def use_model_dir() -> Path:
    """Point LiteParse at this project's models folder, unless the user chose another one."""
    os.environ.setdefault("LITEPARSE_MODEL_DIR", str(MODEL_DIR))
    return Path(os.environ["LITEPARSE_MODEL_DIR"])


def model_installed() -> bool:
    return (Path(os.environ.get("LITEPARSE_MODEL_DIR") or MODEL_DIR) / MODEL).is_dir()


def suffix_of(data: bytes) -> str:
    return next((suffix for magic, suffix in SIGNATURES if data.startswith(magic)), "")


def make_parser():
    from liteparse import LiteParse
    return LiteParse(ocr_backend=MODEL, output_format="markdown")


def to_reply(result) -> dict:
    """Each page's Markdown and its plain text. The text is kept because LiteParse's Markdown can drop a line the
    model read (seen with 2.23.3: an invoice's title, read at confidence 0.99, missing from the Markdown)."""
    pages = []
    for i, page in enumerate(getattr(result, "pages", None) or []):
        text = getattr(page, "text", "") or ""
        pages.append({"page": getattr(page, "page_num", i + 1),
                      "markdown": getattr(page, "markdown", None) or text, "text": text})
    return {"text": getattr(result, "text", "") or "", "pages": pages}


class Reader:
    """Turns the bytes of one file into Markdown. The parser is made on first use and used by one request at a
    time (whether LiteParse is safe to share between threads is unchecked)."""

    def __init__(self, parser_factory=make_parser):
        self.factory = parser_factory
        self.parser = None
        self.lock = threading.Lock()

    def read(self, data: bytes) -> tuple:
        if not data:
            return 400, {"error": "Send the file as the request body."}
        suffix = suffix_of(data)
        if not suffix:
            return 415, {"error": "Send a PDF, PNG, JPEG or TIFF file."}
        folder = tempfile.mkdtemp(prefix="lp-ocria-")
        try:
            path = Path(folder) / f"page{suffix}"
            path.write_bytes(data)
            with self.lock:
                if self.parser is None:
                    self.parser = self.factory()
                result = self.parser.parse(str(path))
            return 200, to_reply(result)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


def pull(models_module=None, say=print) -> str:
    """Download OCRia-nano (and the ONNX Runtime it needs) into the models folder. Hosts: huggingface.co for the
    model, api.nuget.org or github.com for ONNX Runtime (engine.json lists them)."""
    folder = use_model_dir()
    if models_module is None:
        from liteparse import models as models_module
    say(LICENCE_NOTE)
    say(f"Downloading {MODEL} into {folder} ...")
    return models_module.pull(MODEL)


def make_server(port: int, reader: Reader | None = None):
    reader = reader or Reader()
    return engine_server.make_server(
        port, name="ocria", max_body=MAX_BODY, post_routes={"/v1/ocr": reader.read}, page=PAGE,
        health=lambda: {"status": "ok", "engine": "ocria", "model": MODEL, "model_installed": model_installed()})


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="OCRia-nano: local OCR of PDFs and pictures (LiteParse).")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--pull", action="store_true", help="download the model once")
    what.add_argument("--file", help="read one file and print its Markdown")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port on 127.0.0.1 (default {DEFAULT_PORT})")
    args = parser.parse_args(argv)
    use_model_dir()
    if args.pull:
        print(f"Ready: {pull()}")
        return 0
    if args.file:
        status, data = Reader().read(Path(args.file).read_bytes())
        if status != 200:
            print(data["error"], file=sys.stderr)
            return 1
        print(data["text"])
        return 0
    if not model_installed():
        print(f"The model is not in {use_model_dir()} yet: run this with --pull first.", file=sys.stderr)
    engine_server.run(make_server(args.port), "OCRia-nano", has_page=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
