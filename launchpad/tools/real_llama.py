"""Fetch a real llama-server and a tiny model for tests/test_real_llama_server.py (CI, Linux).

    python launchpad/tools/real_llama.py DEST [--latest]

llama.cpp (CPU build) goes to DEST/bin, installed by the program's own installer (llama_install.Installer) with its
checks. The build is the one tests/fixtures/llama_pin.json pins; --latest takes the latest stable release instead.
The model goes to DEST/models and is refused unless its size and SHA-256 match. GITHUB_TOKEN, when set, is sent to
api.github.com only. Exit status 0, or 1 on any failure. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import hub  # noqa: E402
import llama_install  # noqa: E402

PIN = HERE.parent / "tests" / "fixtures" / "llama_pin.json"
MODEL_NAME = "stories260K-f32.gguf"
MODEL_URL = ("https://huggingface.co/ggml-org/test-model-stories260K/resolve/"
             "479896ec924af6d40fd419ab8f4d1eb2101de00d/" + MODEL_NAME)
MODEL_SIZE = 1185376
MODEL_SHA256 = "270cba1bd5109f42d03350f60406024560464db173c0e387d91f0426d3bd256d"
INSTALL_SECONDS = 600


def github_request(url: str, environ=None) -> urllib.request.Request:
    """The request for a GitHub release lookup. The token goes to https://api.github.com only, and as an unredirected
    header, so a redirect never carries it on."""
    environ = os.environ if environ is None else environ
    request = urllib.request.Request(url, headers={"User-Agent": llama_install.USER_AGENT,
                                                   "Accept": "application/vnd.github+json"})
    parsed = urlparse(url)
    token = environ.get("GITHUB_TOKEN")
    if token and parsed.scheme == "https" and parsed.netloc == "api.github.com":
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    return request


def fetch_json(url: str, timeout: float = 60):
    with hub.broken_answers(), urllib.request.urlopen(github_request(url), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_url(url: str, limit: int) -> bytes:
    """At most `limit` bytes of url."""
    request = urllib.request.Request(url, headers={"User-Agent": llama_install.USER_AGENT})
    with hub.broken_answers(), urllib.request.urlopen(request, timeout=60) as r:
        return r.read(limit)


def install_server(bin_dir: Path, latest: bool, pin: Path, system: str, machine: str, **fetchers) -> Path:
    """llama.cpp in bin_dir -> the path of its llama-server. Raises RuntimeError when it was not installed."""
    if latest:
        pin = bin_dir / "no-pin.json"            # never written: a missing pin file means the latest stable release
    elif not pin.is_file():
        raise RuntimeError(f"there is no pin file at {pin}")     # without this the installer would take the latest
    exe = bin_dir / ("llama-server.exe" if system == "Windows" else "llama-server")
    fetchers.setdefault("fetch_json", fetch_json)
    installer = llama_install.Installer(bin_dir, system, machine, lambda: "none",
                                        lambda: str(exe) if exe.is_file() else "", shutil.which,
                                        pin_file=pin, **fetchers)
    if installer.offer()["how"] != "download":
        raise RuntimeError(f"there is no llama.cpp release download for {system} {machine}")
    code, body = installer.start("cpu")
    if code != 202:
        raise RuntimeError(body.get("error") or "the install did not start")
    end = time.monotonic() + INSTALL_SECONDS
    while (status := installer.status())["state"] not in ("done", "failed"):
        if time.monotonic() > end:
            raise RuntimeError("the install took too long")
        time.sleep(0.1)
    print("\n".join(status["log"]), flush=True)
    if status["state"] != "done":
        raise RuntimeError(status.get("error") or "the install failed")
    return Path(status["path"])


def download_model(folder: Path, fetch=fetch_url) -> Path:
    data = fetch(MODEL_URL, MODEL_SIZE + 1)
    if len(data) != MODEL_SIZE or hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise RuntimeError(f"{MODEL_NAME}: the download ({len(data)} bytes) does not match the expected size and "
                           "SHA-256. It was not saved.")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MODEL_NAME
    path.write_bytes(data)
    return path


def main(argv=None, *, pin=PIN, system="", machine="", fetch=fetch_url, **fetchers) -> int:
    ap = argparse.ArgumentParser(prog="real_llama.py", description="Fetch a real llama-server and a tiny test model.")
    ap.add_argument("dest", help="the folder for bin/ and models/")
    ap.add_argument("--latest", action="store_true", help="the latest stable release instead of the pinned build")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 1 if e.code else 0
    try:
        dest = Path(args.dest).resolve()
        server = install_server(dest / "bin", args.latest, Path(pin), system or platform.system(),
                                machine or platform.machine(), **fetchers)
        model = download_model(dest / "models", fetch)
    except Exception as e:                      # noqa: BLE001 - any failure is exit status 1
        print(f"real_llama.py failed: {e}", file=sys.stderr, flush=True)
        return 1
    print(f"LP_REAL_LLAMA_SERVER={server}\nLP_REAL_MODEL={model}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
