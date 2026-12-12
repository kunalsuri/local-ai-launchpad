"""The state file: key=value lines, parsed as data and never executed.

Where it lives: the STATE_FILE environment variable, else .launchpad-state in the checkout (read at call time).
Standard library plus hardware.write_atomic only. Callers write `import state` and then `state.get("key")`.

The public names `all` and `set` shadow the builtins inside this module, so nothing here may use the builtins.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from hardware import write_atomic

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/

# The setup page updates the state from several threads (download, refresh, makers).
_lock = threading.Lock()


def path() -> Path:
    return Path(os.environ.get("STATE_FILE") or ROOT / ".launchpad-state")


def all() -> dict:
    """Every key in the state file -> its value (one read). A missing file gives {}; of a repeated key the last
    line wins; a line without "=" is ignored; a value is the text after the first "="."""
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    out = {}
    for line in lines:
        k, sep, v = line.partition("=")
        if sep:
            out[k] = v
    return out


def get(key: str) -> str:
    return all().get(key, "")


def get_int(key: str) -> int:
    try:
        return int(get(key))
    except ValueError:
        return 0


def update(mapping: dict) -> None:
    """Read the state file, change these keys and write it back, one thread at a time (so no update is lost)."""
    target = path()
    with _lock:
        try:
            lines = target.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        cleaned = {k: str(v).replace("\n", "").replace("\r", "") for k, v in mapping.items()}
        lines = [ln for ln in lines if ln.partition("=")[0] not in cleaned] + [f"{k}={v}" for k, v in cleaned.items()]
        target.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(target, "\n".join(lines) + "\n")


def set(key: str, value) -> None:
    update({key: value})
