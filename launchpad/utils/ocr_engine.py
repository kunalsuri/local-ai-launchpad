"""local-ai-launchpad: the OCR page's engine. What is particular to the OCR engine
(launchpad/engines/ocria/server.py); engine_host.EngineHost starts, stops and watches it, and its rules hold here.

The setup server (ui_server.py) serves the OCR page at /ocr and answers its /api/ocr* requests through this module, so
the page talks only to its own address with the page token, and the engine keeps refusing every web page (its Host
and Origin checks in launchpad/engines/engine_server.py are unchanged).

The engine runs with its own Python, .engines/ocria/. A file is forwarded to it, and the engine's answer is passed
back unchanged.

Python standard library only.
"""
from __future__ import annotations

from pathlib import Path

from engine_host import EngineHost

NAME = "ocria"
MODEL_FOLDER = "ocria-nano"          # the folder LiteParse makes for the model (ocria/server.py MODEL)
DEFAULT_PORT = 8091                  # ocria/server.py DEFAULT_PORT; internal: the page goes through the setup server
MAX_BODY = 32 * 1024 * 1024          # the engine's own cap (ocria/server.py MAX_BODY)
READ_TIMEOUT = 600.0                 # a long PDF on a slow CPU
NOT_RUNNING = "The OCR engine is not running. Press Start first."
TOO_LARGE = "The file is larger than 32 MB."


class OcrEngine(EngineHost):
    """The one OCR engine the setup page runs."""

    NAME, LABEL, TITLE = NAME, "OCR engine", "OCR engine"

    def __init__(self, system=None, environ=None, engines_dir=None, env_root=None, model_dir=None, command=None,
                 base_port: int = DEFAULT_PORT):
        super().__init__(system, environ, engines_dir, env_root, model_dir, command, base_port)

    def model_installed(self):
        """True or False from the running engine, else whether the model folder exists; None when unknown."""
        with self.lock:
            if self.job.get("state") == "running" and self.model_seen is not None:
                return self.model_seen
        base = self.environ.get("LITEPARSE_MODEL_DIR") or self.model_dir
        try:
            return (Path(base) / MODEL_FOLDER).is_dir()
        except OSError:
            return None

    # --- reading a file ---
    def read(self, data: bytes) -> tuple:
        """Forward one file to the running engine -> (status, JSON object): the engine's own answer, or 409, 413, 502."""
        if len(data) > MAX_BODY:
            return 413, {"error": TOO_LARGE}
        port = self._running_port()
        if port is None:
            return 409, {"error": NOT_RUNNING}
        return self._forward(port, "POST", "/v1/ocr", data, READ_TIMEOUT)
