"""Shared test doubles. FakeProbe is a whole fake computer for utils/detect_tools.py: a virtual file system,
a virtual PATH, canned program output and a record of every program it was asked to run (`.ran`).
It lets the Windows, macOS and Linux code paths be tested on any host, with nothing real executed.
"""
import atexit
import contextlib
import fnmatch
import os
import socket
import sys
import threading
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "utils"))
import detect_tools as dt  # noqa: E402


class FakeProbe(dt.Probe):
    def __init__(self, system="Linux", files=(), dirs=(), path=None, output=None, env=None, pkgs=None):
        self.system, self.machine = system, "x86_64"
        self.home = {"Windows": r"C:\Users\me", "Darwin": "/Users/me"}.get(system, "/home/me")
        self.root = {"Windows": r"C:\proj", "Darwin": "/Users/me/proj"}.get(system, "/home/me/proj")
        self.env = dict(env or {})
        self.files = {self._n(f) for f in files}
        self.dirs = {self._n(d) for d in dirs}
        self.path = dict(path or {})        # program name -> full path
        self.output = dict(output or {})    # full path -> text printed by `--version`
        self.pkgs = dict(pkgs or {})        # pip name -> version, "in this Python"
        self.ran = []

    @staticmethod
    def _n(path):
        return str(path).replace("\\", "/")

    def which(self, name):
        return self.path.get(name, "")

    def is_exe(self, path):
        return self._n(path) in self.files

    def is_dir(self, path):
        return self._n(path) in self.dirs

    def glob(self, pattern):
        pat = self._n(pattern).split("/")
        hits = []
        for f in sorted(self.files | self.dirs):
            parts = f.split("/")
            if len(parts) == len(pat) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pat)):
                hits.append(f)
        return hits

    def run(self, args, timeout=10):
        self.ran.append(list(args))
        return self.output.get(args[0], "")

    def py_package(self, name):
        return self.pkgs.get(name, "")


# One table of Host headers for both local servers (guard proxy and setup page): each refuses everything except
# 127.0.0.1 or localhost with its own port (DNS rebinding). "{port}" is the server's port, "{other}" another one.
HOST_CASES = [
    ("127.0.0.1:{port}", True), ("localhost:{port}", True),
    ("127.0.0.1:{other}", False), ("localhost:{other}", False), ("127.0.0.1", False), ("localhost", False),
    ("evil.example", False), ("evil.example:{port}", False), ("localhost.evil.example:{port}", False),
    ("127.0.0.1.evil.example:{port}", False), ("LOCALHOST:{port}", False), ("[::1]:{port}", False),
    ("127.0.0.1:{port}:80", False), ("0.0.0.0:{port}", False), ("", False),
]


# --- Model downloads (utils/downloads.py) ---------------------------------------------------------------------
ANY_SHA = "0" * 64


def parse_reply(body: bytes) -> tuple:
    """A JSON reply (/v1/chat/completions, /v1/messages, /v1/responses, /v1/completions, /completion) -> (text, [tool calls])."""
    import guard        # here, not at the top: only the Guard's tests need it
    return guard.read_reply(body, False)[:2]


def parse_stream(body: bytes) -> tuple:
    """A streamed reply (server-sent events, "data: {...}" lines) put back together -> (text, [tool calls])."""
    import guard
    return guard.read_reply(body, True)[:2]


# Below every automatic range (Linux from 32768, Windows and macOS from 49152): no connection or port-0 bind takes one.
FREE_PORTS = range(20000, 32000)
_BLOCK = 100
_reserved = []                      # one UDP socket per block of ports taken, open until this process ends
_blocks = iter(FREE_PORTS[::_BLOCK])
_ports = iter(())                   # what is left of this process's newest block
_ports_lock = threading.Lock()


def _bind_alone(kind: int, port: int) -> socket.socket:
    """A socket bound to 127.0.0.1:port that shares it with nobody; OSError if the port is taken."""
    s = socket.socket(socket.AF_INET, kind)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):      # Windows: else SO_REUSEADDR lets another program bind it too
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", port))
    except OSError:
        s.close()
        raise
    return s


def free_port() -> int:
    """A TCP port for a test server, never given twice and never to another test process. Asking for port 0 and
    letting it go let a parallel process take the port before the server started. A process reserves a block of
    ports with a UDP socket at its first number, which stops no TCP server and every other free_port(). One socket
    for each port would use up the open files (macOS allows 256)."""
    global _ports
    with _ports_lock:
        while True:
            for port in _ports:
                try:
                    _bind_alone(socket.SOCK_STREAM, port).close()
                except OSError:
                    continue
                return port
            start = next(_blocks, None)
            if start is None:
                raise RuntimeError(f"no free port left from {FREE_PORTS[0]} to {FREE_PORTS[-1]} for a test server")
            try:
                _reserved.append(_bind_alone(socket.SOCK_DGRAM, start))
            except OSError:
                continue                    # another test process has this block
            _ports = iter(range(start, start + _BLOCK))


@atexit.register
def _release_ports() -> None:
    while _reserved:
        _reserved.pop().close()


class PublishesAny(dict):
    """hub.published_hashes' answer for a test that is not about checksums: every file has ANY_SHA published
    (pair it with fake_fetch, whose digest is ANY_SHA too)."""

    def get(self, key, default=None):
        return ANY_SHA


def wait_until(read, done, seconds=60.0, clock=time.monotonic, sleep=time.sleep):
    """Poll read() every 50 ms until done(its value) is true, and return that value; after `seconds` return the last
    value (the caller asserts on it, so a job that never finishes still fails the test, with its state in the message).
    The stand-in download tests waited a fixed 5 s; a slow Windows machine needed more, and a download that finished a
    moment after the 5 s failed the test with its state already 'done'. A fast machine still returns at once."""
    deadline = clock() + seconds
    value = read()
    while not done(value) and clock() < deadline:
        sleep(0.05)
        value = read()
    return value


def make_sparse_file(path, size):
    """Create (or cut) `path` so it is `size` bytes long without allocating those bytes on any OS.

    Mark NTFS files sparse before extending them. Even with that attribute, Python 3.14 on Windows uses
    _chsize_s for truncate, which writes zeros across the entire extension. Seek over the hole instead.
    A failure to set the attribute raises OSError and never falls back to writing the data.
    """
    with open(path, "wb") as f:
        if os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes
            FSCTL_SET_SPARSE = 0x000900C4
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.DeviceIoControl.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
            kernel32.DeviceIoControl.restype = wintypes.BOOL
            returned = wintypes.DWORD(0)
            if not kernel32.DeviceIoControl(msvcrt.get_osfhandle(f.fileno()), FSCTL_SET_SPARSE, None, 0, None, 0,
                                            ctypes.byref(returned), None):
                code = ctypes.get_last_error()
                raise OSError(code, f"FSCTL_SET_SPARSE failed on {path}: {ctypes.FormatError(code)}")
        if size:
            f.seek(size - 1)
            f.write(b"\0")


def write_model_header(path, name="Test Model", arch="qwen3", layers=36, width=2560, heads=32, kv_heads=8, ctx=40960):
    """Write a small GGUF v3 header at the start of `path`, leaving the rest of the file (and its length) as it is.

    A sparse stand-in download is all zeros, so the setup page calls it "Incompatible format" and Home never shows a
    model ready to run. With this header gguf.describe reads a language model (architecture, layers, width, heads,
    trained context, name) and no tensors, so the file counts as complete at any length."""
    import struct

    def s(text):
        b = text.encode()
        return struct.pack("<Q", len(b)) + b

    def u32(key, value):
        return s(key) + struct.pack("<II", 4, value)
    kv = [s("general.architecture") + struct.pack("<I", 8) + s(arch), s("general.name") + struct.pack("<I", 8) + s(name),
          u32(arch + ".block_count", layers), u32(arch + ".embedding_length", width),
          u32(arch + ".attention.head_count", heads), u32(arch + ".attention.head_count_kv", kv_heads),
          u32(arch + ".context_length", ctx)]
    head = b"GGUF" + struct.pack("<IQQ", 3, 0, len(kv)) + b"".join(kv)
    with open(path, "r+b") as f:
        f.write(head)


def fake_fetch(write, digest=ANY_SHA):
    """A stand-in for hub.fetch_file. write(url, part, size) puts the bytes in the .part file; the stand-in then
    hands back what the real one does, the SHA-256 of the whole .part file: `digest`, or (digest=None) the real
    SHA-256 of the bytes written. It takes the progress callback and the free-space function the real one takes."""
    import hashlib

    def fetch(url, part, size, on_progress=None, free_bytes=None):
        write(url, part, size)
        return digest if digest is not None else hashlib.sha256(part.read_bytes()).hexdigest()
    return fetch


# --- A fake program found on the PATH ---------------------------------------------------------------------------
def make_fake_program(folder, name, script, *args):
    """Write a shim `name` in `folder` that runs the project's Python on `script` with `args`, then the caller's
    arguments, and return its path: `<name>.cmd` on Windows, an executable `<name>` elsewhere. Put `folder` on a
    test's PATH and the program is "installed" without anything real being run (rule 2)."""
    import os
    import shlex
    import subprocess
    py = getattr(sys, "_base_executable", sys.executable)
    folder = Path(folder)
    if os.name == "nt":
        shim = folder / (name + ".cmd")
        line = subprocess.list2cmdline([py, str(script), *map(str, args)])
        shim.write_text(f"@{line} %*\r\n", encoding="utf-8")
    else:
        shim = folder / name
        line = " ".join(shlex.quote(str(x)) for x in (py, script, *args))
        shim.write_text(f'#!/bin/sh\nexec {line} "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
    return shim


@contextlib.contextmanager
def running_comparison():
    """A compare.Comparison that stays in its first model until the block ends: no llama-server is started."""
    import compare
    gate = threading.Event()
    with mock.patch.object(compare.Comparison, "_one", lambda *a: gate.wait(60)):
        run = compare.Comparison([("a.gguf", "A"), ("b.gguf", "B")], find_server=lambda: ["llama-server"],
                                 environ={}, system="Linux")
        out = run.start()
        assert not out.get("error"), out
        try:
            yield run
        finally:
            gate.set()
            wait_until(run.busy, lambda busy: not busy)
