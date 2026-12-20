"""The state file: key=value lines, parsed as data and never executed.

Where it lives: the STATE_FILE environment variable, else config/.launchpad-state in the checkout (read at call time).
Standard library plus hardware.write_atomic only. Callers write `import state` and then `state.get("key")`.

The public names `all` and `set` shadow the builtins inside this module, so nothing here may use the builtins.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import threading
from contextlib import contextmanager
from pathlib import Path

from hardware import write_atomic

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/

# The setup page updates the state from several threads (download, refresh, makers).
_lock = threading.Lock()


def path() -> Path:
    override = os.environ.get("STATE_FILE")
    if override:
        return Path(override)
    old = ROOT / ".launchpad-state"
    current = ROOT / "config" / old.name
    # Keep the existing profile and its lock files together until the user moves them with Launchpad stopped.
    return old if not current.exists() and old.exists() else current


@contextmanager
def _file_lock(target: Path, *, transfer=False):
    """Keep the lock inode stable across atomic state replacements. Closing releases it even on process exit."""
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name(target.name + (".download.lock" if transfer else ".lock"))
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK if transfer else msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | (fcntl.LOCK_NB if transfer else 0))
        except (BlockingIOError, PermissionError):
            if not transfer:
                raise
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def download_lock():
    """One writer for the download and benchmark shared by setup and the CLI. Never wait behind a download."""
    return _file_lock(path(), transfer=True)


def track(title: str) -> dict:
    return {"dl_title": title, "dl_job": secrets.token_hex(12), "dl_bench": ""}


def part_id(part: Path) -> str:
    """Match the exact download destination across processes without recording a user's folder name."""
    return hashlib.sha256(os.fsencode(os.path.normcase(os.path.abspath(part)))).hexdigest()


def active_part() -> str:
    """A stale state file after an interrupted transfer must not mark a partial file as downloading."""
    st = all()
    if st.get("dl_part") and st.get("dl_job") and st.get("dl_active") == "1" and st.get("dl_state") == "downloading":
        with download_lock() as acquired:
            if not acquired:
                return st["dl_part"]
    return ""


def progress() -> dict:
    """An ownerless job was interrupted. Only recover jobs written by lock-aware launchers."""
    st = all()
    if st.get("dl_job") and (st.get("dl_active") == "1" or st.get("dl_state") == "testing"):
        with download_lock() as acquired:
            if acquired:
                st = all()    # a writer might have finished before we got the lock
                if st.get("dl_active") == "1" or st.get("dl_state") == "testing":
                    st.update(dl_active="0", dl_state="error")
                    update({"dl_active": "0", "dl_state": "error"})
    return st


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
    if isinstance(mapping.get("dl_part"), Path):
        mapping = {**mapping, "dl_part": part_id(mapping["dl_part"])}
    target = path()
    with _lock, _file_lock(target):
        try:
            lines = target.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        # One line each: drop every character splitlines() splits on (not only \n and \r: \x0b, \x85, U+2028, ...),
        # so a value from outside (a Hugging Face file name) cannot add a key such as guard_mode; a key holds no "=".
        cleaned = {"".join(str(k).splitlines()).replace("=", ""): "".join(str(v).splitlines())
                   for k, v in mapping.items()}
        lines = [ln for ln in lines if ln.partition("=")[0] not in cleaned] + [f"{k}={v}" for k, v in cleaned.items()]
        write_atomic(target, "\n".join(lines) + "\n")


def set(key: str, value) -> None:
    update({key: value})
