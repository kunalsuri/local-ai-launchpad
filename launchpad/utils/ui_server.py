"""local-ai-launchpad: the simple setup page (`model-setup --ui`).

A tiny web server for ONE page (ui/setup/index.html). The page asks what you want to do, shows the model
that fits your computer, and downloads and speed-tests it. All the real work is done by model_setup.py;
this file only exposes it over HTTP.

Python standard library only. Safe by construction:
  - listens on 127.0.0.1 only, and refuses requests whose Host header is not localhost (DNS rebinding)
  - every /api/ request needs a random per-run token (except the two that give nothing away without a secret). A page
    gets it for a one-time code: from the link the terminal prints, or from a file only this user can read, which is
    what the browser is started with (a command line is public)
  - the browser never sends a repo or file name: it sends an id of a model this server offered earlier
  - serves one fixed file; no directory listing, no file paths from the browser
  - verifies duplicate launches on loopback only. Hugging Face traffic goes through model_setup.py.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import sys
import threading
import time
import webbrowser
from collections import namedtuple
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import blind_test
import chat_server
import clients
import compare
import detect_tools
import downloads
import external_apps
import gguf
import guard
import hardware
import hf_discover
import hub
import live_stats
import llama_install
import library
import local_models
import ocr_engine
import one_model
import speech_lab
import transcribe_engine
import router
import state
import whisper_server

PAGE = Path(__file__).resolve().parent.parent / "ui" / "setup" / "index.html"
GUARD_PAGE = Path(__file__).resolve().parent.parent / "ui" / "guard" / "index.html"
BAROMETER_PAGE = Path(__file__).resolve().parent.parent / "ui" / "barometer" / "index.html"
OCR_PAGE = Path(__file__).resolve().parent.parent / "ui" / "ocr" / "index.html"
SPEECH_PAGE = Path(__file__).resolve().parent.parent / "ui" / "speech" / "index.html"
BLIND_PAGE = Path(__file__).resolve().parent.parent / "ui" / "blind-test" / "index.html"
CAPTURE_URL = "/speech/capture.js"
TRANSCRIBE_PROGRAM = "transcribe engine"      # how the Guard names the speech engine's process in what it reports
GUARD_EVERY = guard.EVERY                    # seconds between the guard's checks of the running llama-server
USES = ("chat", "coding", "translation", "fast")
SPEECH_NOTE = "This model makes speech: it has no chat, and no page here works with it."
DECISION_NOTE = ("This is a decision model: llama-server answers typed questions about a text at /v1/systemone, "
                 "and it has no chat. The chat, Translation and Tasks pages need a model that writes text.")
SEARCH_FOR_USE = {"coding": "coder"}            # extra Hub search text per use
MAX_BODY = 4096
BLIND_LIMIT = (64 * 1024, "The prompts are too long.")      # /api/blind/start: 5 x 500 characters, up to 12 bytes each as JSON
RAW_MAX_BODY = ocr_engine.MAX_BODY              # a file for a raw=True route (/api/ocr/read): the engine's own cap
WHISPER_TOO_LARGE = f"The recording is larger than {whisper_server.MAX_BODY // (1024 * 1024)} MB."
WHISPER_LIMIT = (whisper_server.MAX_BODY, WHISPER_TOO_LARGE)     # /api/whisper/transcribe's own cap (Route.limit)
SPEECH_FEED_LIMIT = (speech_lab.MAX_PART + 1024,
                     "A part of audio is larger than 1 second: send parts of 0.5 s.")      # /api/speech/feed (Route.limit)
WHISPER_VARIANTS = ("auto", "cpu", "blas", "cuda")
CHUNK = 64 * 1024                               # replies are written in pieces (rule 9)
IDLE_TIMEOUT = 120                              # seconds a connection may send nothing before it is closed
LLAMA_RELEASES = "github.com/ggml-org/llama.cpp/releases"
MAX_IDS = 200                                    # models one delete request may name
DELETE_BLOCKS = {
    "download": "A download is running. Delete models when it has finished.",
    "compare": "A model comparison is running. Delete models when it has finished.",
    "blind": "A blind test is running (Labs). Delete models when it has finished.",
    "router": "llama-server is serving all your models. Stop it first, then delete.",
    "chat": "The chat is using this file. Stop the chat first, then delete it.",
}


def _llama_cpp_install(probe) -> dict:
    """Windows: winget. macOS: Homebrew. Linux: Homebrew if present, else the release download (LLAMA_RELEASES).
    A command is only given when its package manager was found (rule 3); otherwise say what to do instead."""
    if probe.system == "Windows":
        if probe.which("winget"):
            return {"install_cmd": "winget install ggml.llamacpp"}
        return {"install": f"Download a Windows release from {LLAMA_RELEASES} and copy llama-server.exe into this "
                           "project's bin folder. (winget, which installs it in one step, was not found.)"}
    if probe.which("brew"):
        return {"install_cmd": "brew install llama.cpp"}
    if probe.system == "Darwin":
        return {"install": "Install Homebrew (see brew.sh), then run: brew install llama.cpp"}
    return {"install": f"Download a Linux release from {LLAMA_RELEASES} and copy llama-server into this project's "
                       "bin folder, or build it from source."}


def _unsloth_install(probe) -> dict:
    pip = "pip" if probe.which("pip") else "pip3" if probe.which("pip3") else ""
    if pip:
        return {"install_cmd": f"{pip} install unsloth"}
    return {"install": "Install it with pip: pip install unsloth (pip was not found on your PATH)."}


# What to tell the user about each local-LLM tool: plain text (the page never links elsewhere), or a function of the
# machine returning {"install": text} and/or {"install_cmd": a command whose program was found}.
INSTALL_HINTS = {
    "ollama": "Download it from ollama.com/download",
    "llama-cpp": _llama_cpp_install,
    "lmstudio": "Download it from lmstudio.ai",
    "lemonade": "Download it from lemonade-server.ai",
    "unsloth": _unsloth_install,
}


# What to add when the package-manager check itself failed (the README has no install steps to point at).
INSTALL_UNCHECKED = {
    "llama-cpp": f"Download a build for your system from {LLAMA_RELEASES} and copy llama-server into this project's "
                 "bin folder.",
    "unsloth": "Install it with pip: pip install unsloth.",
}


def install_hint(tool_id: str, probe) -> dict:
    """-> {"install": always text to show, "install_cmd": only when it is a command that can run here}."""
    hint = INSTALL_HINTS[tool_id]
    try:
        out = dict(hint(probe)) if callable(hint) else {"install": hint}
    except Exception:                                       # noqa: BLE001 - a failed check must not take the page down
        out = {"install": f"Could not check this computer for a package manager. {INSTALL_UNCHECKED.get(tool_id, '')}".strip()}
    out.setdefault("install", out.get("install_cmd", ""))
    return out


def os_name(system: str) -> str:
    return {"Windows": "windows", "Darwin": "mac"}.get(system, "linux")


def launcher(system: str, name: str) -> str:
    """The one launcher for this OS, with the word for what to run: launcher(system, "launchpad") opens the setup page,
    launcher(system, "serve") is `launchpad serve` (also "setup", "radar", "detect"). It runs on the project's own Python."""
    script = "launchpad.bat" if system == "Windows" else "./launchpad.sh"
    return script if name == "launchpad" else f"{script} {name}"
# A start command is only offered when the program it runs was really found (not just an app bundle, a Python
# package or a sibling program): tool id -> (program the command needs, what to say when it is missing).
START_NEEDS = {
    "ollama": ("ollama", "The ollama command was not found. Open the Ollama app, or add ollama to your PATH."),
    "llama-cpp": ("llama-server", "llama-server was not found, and the serve script needs it. {install}"),
    "lmstudio": ("lms", "The lms command was not found. Start the server from the LM Studio app instead."),
}
# Found, but not where the start command will look: say where it is instead of showing a command that fails.
OFF_PATH = {
    "ollama": "ollama was found at {path}, but it is not on your PATH, so 'ollama serve' would fail. "
              "Add its folder to your PATH.",
    "llama-cpp": "llama-server was found at {path}, but the serve script does not look there. "
                 "Set LLAMA_SERVER to that path, or copy it into this project's bin folder.",
    "lmstudio": "lms was found at {path}, but it is not on your PATH, so 'lms server start' would fail. "
                "Add its folder to your PATH.",
}
START_CMD = {"ollama": "ollama serve", "lmstudio": "lms server start"}      # llama.cpp: the project's serve script
CHAT_BUSY = ("reserved", "starting", "running", "stopping")             # chat_server.ChatServer states
INSTALL_BUSY = ("checking", "downloading", "verifying", "installing")    # llama_install.Installer states
# What the page says when a download fails, by the reason it gives (downloads.Result.error).
DOWNLOAD_ERRORS = {
    "": "The download did not finish (disk space or connection). Press Try again to resume, or resume it from a terminal.",
    "disk": "There is not enough free disk space for this model. Free some space, then press Try again.",
    "network": "The connection to Hugging Face failed. Press Try again to resume, or resume it from a terminal.",
    "size": "The download stopped before the whole file arrived. Press Try again to resume, or resume it from a terminal.",
    "checksum": "The downloaded file does not match the SHA-256 checksum Hugging Face publishes, so it was not kept. "
                "Press Try again to download it from the start.",
    "catalog-checksum": "The downloaded file does not match the hash in this app's catalog, so it was not kept. "
                        "Press Try again to download it from the start.",
    "changed": "Hugging Face now lists a different SHA-256 for this file than this app's catalog, so the repository "
               "changed after it was checked. Nothing was downloaded.",
    "no-checksum": "Hugging Face publishes no SHA-256 checksum for this file, so it cannot be checked and nothing was "
                   "downloaded.",
    "hub-unreachable": "Could not fetch the checksum from Hugging Face. Nothing was downloaded.",
}


def download_error(got) -> str:
    """The page's words for a download that did not finish (a downloads.Result). A checksum lookup that failed says
    why (the network or a proxy, a refusal of the site: Result.why) instead of a bare "try again later"."""
    if got.error == "hub-unreachable" and got.why:
        return f"Could not fetch the checksum from Hugging Face. {got.why} Nothing was downloaded."
    return DOWNLOAD_ERRORS.get(got.error, DOWNLOAD_ERRORS[""])


class Job:
    """One background task of the page: its state (the dict the page is shown), a lock, the thread that runs it and a
    cancel event. Jobs of one App share the App's lock, so "is another download running?" and "now this one runs" are
    one step. The lock is re-entrant: a caller that holds it may call any method here."""

    def __init__(self, lock=None, idle=None):
        self.lock = lock if lock is not None else threading.RLock()
        self.idle = dict(idle) if idle is not None else {"state": "idle"}
        self.state = dict(self.idle)
        self.thread = None
        self.cancel = threading.Event()

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)

    def is_in(self, states) -> bool:
        with self.lock:
            return self.state.get("state") in states

    def set(self, **kw) -> None:
        with self.lock:
            self.state.update(kw)

    def replace(self, state: dict) -> None:
        with self.lock:
            self.state = dict(state)

    def start(self, target, *args) -> None:
        """Run target(*args) on a daemon thread (the caller has already put the state in its first step)."""
        self.thread = threading.Thread(target=target, args=args, daemon=True)
        self.thread.start()

    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()


# ONE table of what may not start while something else is busy. action -> {busy job: the 409 message}; the first busy
# job in the action's list is the one the page is told about, so the order matters. Actions: chat (start the chat),
# router (serve all models), compare, blind (the blind test), engine (start the OCR or a speech engine),
# llama_install, vision (image support download), download (a model download), delete (delete or clean up files),
# whisper_install (whisper.cpp's release into bin/whisper), whisper_download (a whisper model). Busy jobs: chat (any),
# router (a chat serving all models), install (llama.cpp being installed), compare, blind, download (a model download,
# also while its speed is tested), vision, terminal (a download started in a terminal), ocr and speech (an engine that
# holds a model in memory), serve (a model that `serve` runs in a terminal: state.serving), whisper_dl (a whisper model
# download), whisper_run (whisper-server running from the folder an install replaces). App.why_busy(action) looks them
# up; tests/test_ui_server.py TestConflictMatrix enumerates it.
CONFLICTS = {
    "chat": {"install": "llama.cpp is being installed. Start the chat when the install has finished.",
             "compare": "A model comparison is running (My models). Start the chat when it has finished.",
             "blind": "A blind test is running (Labs). Start the chat when it has finished."},
    "router": {"install": "llama.cpp is being installed. Start when the install has finished.",
               "compare": "A model comparison is running (My models). Start when it has finished.",
               "blind": "A blind test is running (Labs). Start when it has finished.",
               "chat": "A chat server is already running. Stop it first."},
    "compare": {"chat": "Stop the chat first: a comparison loads each model in turn and needs the memory.",
                "serve": "A model is running in a terminal (serve). Stop it there (Ctrl+C) first: a comparison loads each "
                         "model in turn and needs the memory.",
                "install": "llama.cpp is being installed. Compare when the install has finished.",
                "compare": "A comparison is already running.",
                "blind": "A blind test is running (Labs). Compare when it has finished.",
                "download": "A model download is running, and its speed test needs the memory. Compare when it has "
                            "finished.",
                "terminal": "A model download is running in a terminal, and its speed test needs the memory. Compare "
                            "when it has finished.",
                "ocr": "Stop the OCR engine first (Labs, OCR): it holds a model in memory.",
                "speech": "Stop the speech engine first (Labs, Speech lab): it holds a model in memory."},
    "blind": {"chat": "Stop the chat first: a blind test loads each model in turn and needs the memory.",
              "serve": "A model is running in a terminal (serve). Stop it there (Ctrl+C) first: a blind test loads each "
                       "model in turn and needs the memory.",
              "install": "llama.cpp is being installed. Start the blind test when the install has finished.",
              "compare": "A model comparison is running (My models). Start the blind test when it has finished.",
              "blind": "A blind test is already running, or is still stopping.",
              "download": "A model download is running, and its speed test needs the memory. Start the blind test when it "
                          "has finished.",
              "terminal": "A model download is running in a terminal, and its speed test needs the memory. Start the blind "
                          "test when it has finished.",
              "ocr": "Stop the OCR engine first (Labs, OCR): it holds a model in memory.",
              "speech": "Stop the speech engine first (Labs, Speech lab): it holds a model in memory."},
    "engine": {"compare": "A model comparison is running (My models) and needs the memory. Start when it has finished.",
               "blind": "A blind test is running (Labs) and needs the memory. Start when it has finished."},
    "llama_install": {"chat": "Stop the chat first, and wait until it has stopped: llama-server cannot be replaced "
                              "while it is running.",
                      "compare": "A model comparison is running llama-server. Install when it has finished.",
                      "blind": "A blind test is running llama-server. Install when it has finished."},
    "vision": {"vision": "Image support is already downloading.",
               "download": "A model download is running. Add image support when it has finished."},
    "download": {"download": "Another download is running.", "vision": "Another download is running.",
                 "compare": "A model comparison is running (My models). Download when it has finished: a download ends "
                            "with a speed test, which needs the memory.",
                 "blind": "A blind test is running (Labs). Download when it has finished: a download ends with a speed "
                          "test, which needs the memory."},
    "whisper_install": {"whisper_dl": "A whisper model is downloading. Install whisper.cpp when it has finished.",
                        "whisper_run": "Stop whisper-server first: it cannot be replaced while it is running."},
    "whisper_download": {"download": "Another download is running.", "vision": "Another download is running.",
                         "terminal": "Another download is running.",
                         "whisper_dl": "A whisper model is already downloading."},
    "delete": {"download": DELETE_BLOCKS["download"], "vision": DELETE_BLOCKS["download"],
               "terminal": DELETE_BLOCKS["download"], "compare": DELETE_BLOCKS["compare"],
               "blind": DELETE_BLOCKS["blind"],
               "router": DELETE_BLOCKS["router"]},
}


# Inline scripts require a fresh nonce. Only Speech also permits one fixed worklet URL (see Handler.answer).
# style-src keeps 'unsafe-inline' on purpose: the pages use inline style="" attributes and CSS cannot run
# code here, so the risk is lower; the cost of removing them is not worth it.
CSP_TEMPLATE = ("default-src 'none'; script-src {script}; style-src 'unsafe-inline'; "
                "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
CSP = CSP_TEMPLATE.format(script="'none'")             # answers that are not pages run no script at all


def page_with_nonce(path: Path) -> tuple[bytes, str]:
    """-> (the page with a fresh nonce on its <script> tags, the CSP that allows exactly those scripts)."""
    nonce = secrets.token_urlsafe(18)
    html = re.sub(rb"<script(?=[\s>])", f'<script nonce="{nonce}"'.encode(), path.read_bytes())
    return html, CSP_TEMPLATE.format(script=f"'nonce-{nonce}'")


def make_code(secret: bytes, port: int) -> str:
    """A one-time code "NONCE.MAC" that the server with this launch secret, on this port, exchanges for its page token."""
    nonce = secrets.token_urlsafe(16)
    return f"{nonce}.{_open_mac(secret, port, nonce)}"


def _open_mac(secret: bytes, port: int, nonce: str) -> str:
    return hmac.new(secret, f"open:{port}:{nonce}".encode(), "sha256").hexdigest()


def page_link(port: int, code: str, fragment: str = "") -> str:
    return f"http://127.0.0.1:{port}/?code={code}{fragment}"


# The files a browser is started with: in the home folder and not hidden (a snap browser cannot read hidden folders).
OPEN_FILE = re.compile(r"launchpad-open-[0-9]{1,5}-[0-9a-f]{32}\.html")
OPEN_FILE_MAX_AGE = 3600                        # seconds before a start deletes a file that was left behind


def open_file(port: int, code: str) -> Path:
    """The browser file of a code. The port says whose it is, so a server can delete its own when it stops, also one
    that a second launcher made. The rest is a hash of the nonce, so the name tells nothing about the code."""
    return Path.home() / f"launchpad-open-{port}-{hashlib.sha256(code.split('.')[0].encode()).hexdigest()[:32]}.html"


def write_open_file(secret: bytes, port: int, fragment: str) -> Path | None:
    """A new file, readable by this user only from its creation, that sends the browser on to the page with its own
    code. -> None (and why is printed) when it cannot be written."""
    code = make_code(secret, port)
    link = page_link(port, code, fragment).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    path = None
    try:
        path = open_file(port, code)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write('<!doctype html>\n<meta charset="utf-8">\n<meta name="referrer" content="no-referrer">\n'
                    f'<meta http-equiv="refresh" content="0;url={link}">\n<a href="{link}">Open Launchpad</a>\n')
        return path
    except (OSError, RuntimeError) as exc:                  # RuntimeError: there is no home folder
        if path is not None and not isinstance(exc, FileExistsError):
            remove_open_file(path)
        print(f"  Could not write the file that opens the browser ({exc}). Open the link above yourself.", flush=True)
        return None


def remove_open_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        print(f"Could not remove {path}: {exc}")


def remove_port_open_files(port: int) -> None:
    """Delete the browser files of the server on this port. Call it while the port is still held: then no other running
    Launchpad can have it."""
    try:
        for path in Path.home().glob(f"launchpad-open-{port}-*.html"):
            if OPEN_FILE.fullmatch(path.name):
                remove_open_file(path)
    except (OSError, RuntimeError) as exc:
        print(f"Could not look for browser files in your home folder: {exc}")


def remove_old_open_files() -> None:
    """Delete browser files left behind (a crash, a browser that never started) more than an hour ago."""
    try:
        for path in Path.home().glob("launchpad-open-*.html"):
            if OPEN_FILE.fullmatch(path.name) and time.time() - path.lstat().st_mtime > OPEN_FILE_MAX_AGE:
                remove_open_file(path)
    except (OSError, RuntimeError) as exc:
        print(f"Could not look for old browser files in your home folder: {exc}")


def find_program(tool: dict, program: str, probe) -> tuple:
    """Where is the executable `program`? -> (path or "", runnable: will the start command reach it?).
    Found in a known location is not enough: `lms server start` needs lms on PATH. The serve script (llama.cpp)
    also looks in $LLAMA_SERVER, the project's bin folder and ~/llama.cpp/build/bin."""
    j = probe.join
    serve_dirs = [j(probe.root, "bin")] + ([] if probe.system == "Windows" else [j(probe.home, "llama.cpp", "build", "bin")])
    serve_dirs = [probe.norm(d) for d in serve_dirs]
    found = ""
    for e in tool["evidence"]:
        stem = re.split(r"[\\/]", e["path"])[-1].lower()
        stem = stem[:-4] if stem.endswith(".exe") else stem
        if not (e["kind"].startswith("env-") or (e["kind"] in ("on-PATH", "known-location") and stem == program)):
            continue
        found = found or e["path"]
        parent = probe.norm(e["path"]).rsplit("/", 1)[0]
        if e["kind"] == "on-PATH" or (tool["id"] == "llama-cpp" and (e["kind"].startswith("env-") or parent in serve_dirs)):
            return e["path"], True
    return found, False


def serve_cmd(system: str) -> str:
    return launcher(system, "serve")


def shown_path(path: Path) -> str:
    """A path as the user should type it from the project folder: relative when inside it, else as is."""
    try:
        return str(Path(path).resolve().relative_to(detect_tools.ROOT.resolve()))
    except ValueError:
        return str(path)


NO_GUARD_ADDRESS = ("The guarded address could not be opened (no free port), and llama-server's own address needs a "
                    "password that is not shown, so nothing can connect yet. Stop other programs that use ports "
                    "near it, then start the chat again.")


NOW_SHARE_S = 2.0                                       # /api/now: seconds one reading is shared between pages


class App:
    """Everything the page can ask for. `ms` is the model_setup module (passed in, so there is one copy of it)."""

    def __init__(self, ms, probe=None):
        self.ms = ms
        self.probe = probe or detect_tools.Probe()          # tests pass a fake computer
        # The Guard page's "This computer now" card and Home's "This computer" panel. Both poll every 5 s; a reading
        # under 2 s old is shared, so two open pages run nvidia-smi once, not twice.
        self.now = live_stats.Sampler(fresh=NOW_SHARE_S)
        self.library = library.Library(self)
        self.token = secrets.token_urlsafe(24)
        self.launch_secret = secrets.token_bytes(32)    # makes the one-time codes and proves this is the running page
        self.used_codes: set = set()
        self.code_lock = threading.Lock()
        self.hw = ms.detect_hw()
        # hardware_change saves the hardware too, so a refresh made from this page would find nothing changed: the page
        # keeps what it found and the next New models refresh says it (once).
        self.hw_note = ms.hardware_change(self.hw)
        self.offered = {}                       # id -> what may be downloaded; the browser can only pick from this
        self.lock = threading.RLock()           # shared by the jobs below: a check and the start that follows are one step
        self.model_dl = Job(self.lock)          # the model download this page runs (see the `job` and `cancel` properties)
        self.vision_dl = Job(self.lock)         # the image-support download (the `vision_job` property)
        self.barometer_job = Job(self.lock)     # the barometer refresh thread (its progress is barometer.status())
        self.compare = None                     # the running or last compare.Comparison
        self.blind = None                       # the running or last blind_test.BlindTest
        self.scoreboard = blind_test.Scoreboard()
        self.terminal_job = None                # only report a completed CLI job this page saw running
        self._projectors = {}                   # repo -> (projector file, size) or (None, why): see _projector_offer
        self._router_preset = None              # router_preset's override (tests); None = the project's file
        # "Start the Model": the one llama-server this page runs. It follows self.probe, which tests replace.
        self.chat = chat_server.ChatServer(
            find_server=lambda: [p] if (p := ms.find_llama_server()) else [],
            system=lambda: self.probe.system, which=lambda name: self.probe.which(name),
            run=lambda args, timeout=20: self.probe.run(args, timeout),
            gpu_usable=lambda: self.hw.gpu_usable, mark=state.serve_lock)
        # The OCR page's engine: started with the engine's own Python, reached only through /api/ocr/read.
        self.ocr = ocr_engine.OcrEngine(system=lambda: self.probe.system)
        # The Speech lab's whisper-server (whisper.cpp): a child of this server, reached only through /api/whisper*. Its
        # network is watched by the same Guard as llama-server's (self.guard, made below; read when the check runs).
        self.whisper = whisper_server.WhisperServer(
            watch=lambda pid: self.guard.check_network(pid, program="whisper-server"))
        self.whisper_dl = Job(self.lock)        # the whisper model download this page runs

        # The Speech lab's engine: same way, and the Guard watches its network while it runs (decision: speech
        # programs' network only, reached only through this server with the page token).
        self.transcribe = transcribe_engine.TranscribeEngine(
            system=lambda: self.probe.system,
            watch=lambda pid: self.guard.check_network(pid, program=TRANSCRIBE_PROGRAM))
        self.speech = speech_lab.Lab(self.whisper, self.transcribe)     # the same audio to both, side by side
        # Installing llama.cpp: into the project's bin/ (Windows, Linux) or with Homebrew (macOS, if found).
        self.bin_dir = detect_tools.ROOT / "bin"
        self.llama_version = llama_install.server_version       # `llama-server --version`: does the copy found run?
        self._version_cache = None      # (key, result) of the last `--version` run: see _server_version
        self.installer = self.make_installer()
        self.whisper_installer = self.make_whisper_installer()
        # Held from a why_busy check to the start that follows, by every action that excludes one of another kind: a
        # chat, an install, a comparison, a blind test, an engine, a model download, a delete. Where self.lock is
        # needed too, this one is taken first, never after it.
        self.run_lock = threading.Lock()
        # The guard (guard.py): watches the llama-server this page runs, and puts an audit address in front of it.
        # the page's choice outlives a restart; else LP_GUARD_MODE (guard.mode_choice says which, serve() prints it)
        mode, _ = guard.mode_choice(os.environ, state.get("guard_mode"))
        self.guard = guard.Guard(guard.log_path(), system=lambda: self.probe.system,
                                 which=lambda name: self.probe.which(name),
                                 run=lambda args, timeout=20: self.probe.run(args, timeout),
                                 mode=mode)
        self.follow = guard.Follow(self.guard)               # the chat server's llama-server: its audit address and pid
        # Each exchange through the guarded address also goes to a local MLflow as a trace (LP_TRACE_URL); no thread
        # starts before the first one. serve() prints the line.
        # The Guard page's switch (state key guard_traces, on when absent) is read here and in guard_run.py.
        self.trace_text = self.guard.start_traces(chat_server.http_get, chat_server.http_post_json,
                                                  saved=state.get("guard_traces"))
        self.guard_lock = threading.Lock()
        self.guard_chain = None                              # the last full check of all the log files (guard_status(full=True))
        # External apps: Open WebUI and others, installed into the project and pointed at the guarded address.
        self.apps = external_apps.Apps()
        self.guard.app_keys = external_apps.app_keys(self.apps.root)   # the Guard names their requests by these keys

    # The model download and the image-support download keep their state as plain dicts for the page (and the tests).
    @property
    def job(self) -> dict:
        return self.model_dl.state

    @job.setter
    def job(self, state: dict) -> None:
        self.model_dl.replace(state)

    @property
    def vision_job(self) -> dict:
        return self.vision_dl.state

    @vision_job.setter
    def vision_job(self, state: dict) -> None:
        self.vision_dl.replace(state)

    @property
    def cancel(self) -> threading.Event:
        """"Stop the download": checked in the download's progress callback."""
        return self.model_dl.cancel

    def redeem(self, code: str) -> bool:
        """True once for a code made with this server's launch secret and port; its browser file is deleted."""
        found = re.fullmatch(r"([A-Za-z0-9_-]{22,64})\.([0-9a-f]{64})", code)
        if not found:
            return False
        nonce, mac = found.groups()
        if not hmac.compare_digest(mac, _open_mac(self.launch_secret, self.follow.setup_port, nonce)):
            return False
        with self.code_lock:
            if nonce in self.used_codes:
                return False
            self.used_codes.add(nonce)
        try:
            remove_open_file(open_file(self.follow.setup_port, code))
        except RuntimeError:                                # no home folder: there is no file either
            pass
        return True

    # --- what is busy, and what that stops (CONFLICTS) --------------------------------------------------------
    def _is_busy(self, kind: str) -> bool:
        if kind == "chat":
            return self.chat.status().get("state") in CHAT_BUSY
        if kind == "router":                                # a chat that serves all models
            chat = self.chat.status()
            return chat.get("state") in CHAT_BUSY and bool(chat.get("router"))
        if kind == "install":
            return self.installer.status().get("state") in INSTALL_BUSY
        if kind == "compare":
            return self._comparing()
        if kind == "blind":
            return self.blind is not None and self.blind.running()
        if kind == "ocr":
            return self.ocr.status().get("state") in CHAT_BUSY
        if kind == "speech":
            return any(e.status().get("state") in CHAT_BUSY for e in (self.whisper, self.transcribe))
        if kind == "serve":
            return state.serving()
        if kind == "download":
            return self.model_dl.is_in(("downloading", "testing"))
        if kind == "vision":
            return self.vision_dl.is_in(("downloading",))
        if kind == "whisper_dl":
            return self.whisper_dl.is_in(("downloading",))
        if kind == "whisper_run":
            return self._whisper_runs_from_install()
        st = state.progress()
        return st.get("dl_active") == "1" or st.get("dl_state") == "testing"

    def why_busy(self, action: str, skip=(), only=None) -> str:
        """The 409 message of the first job that stops `action` right now (CONFLICTS), or "". `skip` leaves those jobs
        out and `only` looks at just those: for an action that asks something else between its checks."""
        for kind, message in CONFLICTS[action].items():
            if kind not in skip and (only is None or kind in only) and self._is_busy(kind):
                return message
        return ""

    def _ask_flags(self) -> bool:
        """Ask llama-server for its flags before taking run_lock: the first --help can take 20 seconds, and under the
        lock everything else would wait for it. Not during an install, which replaces the program. -> asked?"""
        if self._is_busy("install"):
            return False
        self.chat.help_flags(patient=True)
        return True

    def make_installer(self, **kw):
        args = dict(bin_dir=lambda: self.bin_dir, system=lambda: self.probe.system, machine=lambda: self.probe.machine,
                    gpu_kind=self._install_gpu_kind, cuda_max=lambda: getattr(self.hw, "cuda_version", ""),
                    find=lambda: self.ms.find_llama_server(),
                    which=lambda name: self.probe.which(name), version=lambda argv: self.llama_version(argv),
                    on_done=self._after_install, replacing=self.chat.help_running)
        args.update(kw)
        return llama_install.Installer(**args)

    def make_whisper_installer(self, **kw):
        args = dict(bin_dir=lambda: self.bin_dir, system=lambda: self.probe.system, machine=lambda: self.probe.machine,
                    gpu_kind=self._install_gpu_kind, cuda_max=lambda: getattr(self.hw, "cuda_version", ""),
                    find=lambda: hardware.find_whisper_server())
        args.update(kw)
        return llama_install.WhisperInstaller(**args)

    def _whisper_runs_from_install(self) -> bool:
        """Is whisper-server (starting, running or stopping) the copy inside bin/whisper, the folder an install replaces?"""
        if self.whisper.status()["state"] not in ("starting", "running", "stopping"):
            return False
        found = hardware.find_whisper_server()
        if not found:
            return False
        try:
            Path(found).resolve().relative_to(self.whisper_installer.dest.resolve())
        except ValueError:
            return False
        return True

    def _install_gpu_kind(self) -> str:
        """Which build to install: an AMD / Intel Arc card (hw.other_gpu) wants the Vulkan build, like a GPU set by
        hand. hw.gpu_kind itself is left alone, so recommendations do not change."""
        kind = self.hw.gpu_kind
        return "gpu" if kind == "none" and getattr(self.hw, "other_gpu", "") else kind

    def _after_install(self) -> None:
        """A new llama.cpp build may use the GPU where the old one could not: detect again, so picks follow."""
        self._version_cache = None      # a fresh install is always asked again, even if the file identity matched
        self.chat.forget_flags()
        self.hw = self.ms.detect_hw()
        self.ms.save_hw(self.hw)

    def _server_version(self, found: str) -> tuple:
        """self.llama_version([found]), but not again while the file found is the same one. /api/state and /api/llama
        poll this, and each answer starts a llama-server process. The key follows symlinks (a Homebrew upgrade that
        repoints one changes it) and includes the function itself, so a different build behind the same path is asked.
        Only the latest answer is kept, and only one that ran and printed a version. A failure is always asked again
        (a missing library or a timeout that is fixed shows on the next poll, without a restart). A path that cannot
        be stat'ed is not cached."""
        try:
            st = os.stat(found)
        except OSError:
            return self.llama_version([found])
        key = (self.llama_version, found, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        cached = self._version_cache    # read once: an install on another thread may set it to None at any moment
        if cached is not None and cached[0] == key:
            return cached[1]
        result = self.llama_version([found])
        self._version_cache = (key, result) if result[0] else None
        return result

    def llama_info(self, check_update: bool = False) -> dict:
        """What llama-server the serve scripts would use, whether it runs, and why (and how) to install one.
        check_update adds "update": is there a newer release, and how could it be installed. That asks GitHub (cached
        for an hour), so only /api/llama and the install route ask: /api/state is polled and never waits for it."""
        found = self.ms.find_llama_server()
        works, out = self._server_version(found) if found else (False, "")
        version = next((line.strip() for line in out.splitlines() if "version" in line.lower()), "") if works else ""
        info = {"found": found, "works": works, "version": version,
                "need": llama_install.why_install(found, works, self.hw),
                "offer": self.installer.offer(), "job": self.installer.status()}
        if check_update:
            info["update"] = self.installer.update_info(found, works, out)
        return info

    def llama_install(self, body: dict):
        variant = body.get("variant", "auto")
        if variant not in ("auto", "cpu"):
            return 400, {"error": "bad request"}
        why = self.why_busy("llama_install")
        if why:
            return 409, {"error": why}
        # Before run_lock: the lookup asks GitHub, and a download or a chat must not wait for that.
        if not self.llama_info()["need"]:                      # nothing missing: only a newer release is a reason
            update = self.llama_info(check_update=True)["update"]
            if not (update["status"] == "update" and update["how"] == "download"):
                return 409, {"error": "A working llama-server that can use this computer is already installed, "
                                      "and there is no newer release this page can install over it."}
        with self.run_lock:
            why = self.why_busy("llama_install")               # again: a chat may have started during the lookup
            return (409, {"error": why}) if why else self.installer.start(variant)

    def close(self) -> None:
        """The page server is stopping: stop the chat, the OCR engine and the external apps it started (and nothing
        else), and the guard's address."""
        self.speech.close()
        self.library.cancel.set()
        self.compare_stop()
        self.blind_stop()
        self.apps.close()
        self.chat.stop()
        self.ocr.stop()
        self.whisper.stop()

        self.transcribe.stop()
        self.guard_tick()
        self.guard.stop_traces()                             # what was sent and missed goes to the guard log

    # --- the OCR page (ocr_engine.py): its engine is a child of this server; files reach it only through here ---
    def ocr_status(self) -> tuple:
        return 200, self.ocr.status()

    def _engine_start(self, start) -> tuple:
        """Start the OCR or a speech engine, unless a comparison or a blind test needs the memory. Both start under
        this same lock."""
        with self.run_lock:
            why = self.why_busy("engine")
            return (409, {"error": why}) if why else start()

    def ocr_start(self) -> tuple:
        return self._engine_start(self.ocr.start)

    def ocr_stop(self) -> tuple:
        return 200, self.ocr.stop()

    def ocr_read(self, data: bytes) -> tuple:
        return self.ocr.read(data)

    # --- the Speech lab's whisper.cpp (whisper_server.py): its program is a child of this server ---------------
    def whisper_local(self) -> tuple:
        """-> ({a MODELS name: the path of the file on disk}, whisper_server.local_models' answer). A file the download
        put under the repo's name in front (ggerganov--whisper.cpp--ggml-tiny.bin) counts for its model; a file that
        is not a whisper.cpp model is not here, it is in the answer's "refused"."""
        found = whisper_server.local_models(self.ms.models_dir())
        paths = {}
        for entry in found["models"]:
            for model in whisper_server.MODELS:
                if entry["name"] == model["name"] or entry["name"].endswith("--" + model["name"]):
                    paths.setdefault(model["name"], entry["path"])
        return paths, found

    def whisper_status(self) -> dict:
        paths, found = self.whisper_local()
        server = self.whisper.status()
        return {"found": server["found"], "looked": server["looked"], "offer": self.whisper_installer.offer(),
                "install": self.whisper_installer.status(), "server": server,
                "models": [{"name": m["name"], "label": m["label"], "size": m["size"], "licence": m["licence"],
                            "repo": m["repo"], "local": m["name"] in paths} for m in whisper_server.MODELS],
                "refused": found["refused"], "looked_for_models": found["looked"],
                "download": self.whisper_dl.snapshot()}

    def whisper_install(self, body: dict) -> tuple:
        variant = body.get("variant", "auto")
        if not isinstance(variant, str) or variant not in WHISPER_VARIANTS:
            return 400, {"error": "variant must be one of: " + ", ".join(WHISPER_VARIANTS) + "."}
        with self.run_lock, self.lock:          # run_lock: whisper-server starts under it, self.lock: the model download
            why = self.why_busy("whisper_install")
            if why:
                return 409, {"error": why}
            return self.whisper_installer.start(variant)

    def whisper_model(self, body: dict) -> tuple:
        name = body.get("name")
        model = next((m for m in whisper_server.MODELS if isinstance(name, str) and m["name"] == name), None)
        if model is None:
            return 400, {"error": "Name one of the whisper models this page offers: "
                                  + ", ".join(m["name"] for m in whisper_server.MODELS) + "."}
        with self.lock:
            why = self.why_busy("whisper_download")
            if why:
                return 409, {"error": why}
            self.whisper_dl.replace({"state": "downloading", "name": name, "done": 0, "total": model["size"],
                                     "error": ""})
        self.whisper_dl.start(self._whisper_download, name)
        return 202, {"ok": True, "download": self.whisper_dl.snapshot()}

    def _whisper_download(self, name: str) -> None:
        """The thread of a whisper model download. downloads.run owns the checksum gate; state's download lock keeps it
        from running beside a model download of another process (a terminal's)."""
        try:
            with state.download_lock() as acquired:
                if not acquired:
                    self.whisper_dl.set(state="error", error="Another download is running.")
                    return
                got = whisper_server.download(name, progress=lambda done, file: self.whisper_dl.set(done=done))
            if got.error:
                self.whisper_dl.set(state="error", error=download_error(got))
            else:
                self.whisper_dl.set(state="done", done=self.whisper_dl.snapshot().get("total", 0))
        except Exception as e:                              # noqa: BLE001 - always end in a state the page can show
            self.whisper_dl.set(state="error", error=f"The download stopped: {e}")

    def whisper_start(self, body: dict) -> tuple:
        name = body.get("model")
        if not isinstance(name, str) or name not in {m["name"] for m in whisper_server.MODELS}:
            return 400, {"error": "Name one of the whisper models by its name (for example ggml-tiny.en.bin), "
                                  "never by a path: " + ", ".join(m["name"] for m in whisper_server.MODELS) + "."}
        path = self.whisper_local()[0].get(name)
        if path is None:
            return 400, {"error": f"{name} is not downloaded yet (or is not a whisper.cpp model file). Download it first."}

        def start():                            # under run_lock, as the install's own check is
            if self.whisper_installer.status().get("state") in INSTALL_BUSY:
                return 409, {"error": "whisper.cpp is being installed. Start whisper-server when the install has finished."}
            return self.whisper.start(path)
        return self._engine_start(start)

    # --- the Speech lab's comparison (speech_lab.py): the same audio to every running engine ---------------------
    def speech_start(self, body: dict) -> tuple:
        return self.speech.start(body.get("engines"))

    def speech_feed(self, q: dict, pcm: bytes) -> tuple:
        return self.speech.feed((q.get("session") or [""])[0], pcm)

    def speech_finish(self, q: dict) -> tuple:
        return self.speech.finish((q.get("session") or [""])[0])

    # --- the Speech lab's transcribe engine (transcribe_engine.py): a child of this server; audio reaches it only here ---
    def transcribe_status(self) -> tuple:
        return 200, self.transcribe.status()

    def transcribe_start(self) -> tuple:
        return self._engine_start(self.transcribe.start)

    def transcribe_stop(self) -> tuple:
        return 200, self.speech.stop_engine(speech_lab.TRANSCRIBE)

    def transcribe_stream_start(self, body: dict) -> tuple:
        return self.transcribe.stream_start(body)

    def transcribe_stream_feed(self, q: dict, pcm: bytes) -> tuple:
        return self.transcribe.stream_feed((q.get("stream") or [""])[0], pcm)

    def transcribe_stream_finish(self, q: dict) -> tuple:
        return self.transcribe.stream_finish((q.get("stream") or [""])[0])

    # --- the guard (guard.py) ---------------------------------------------------------------------------------
    def guard_tick(self) -> None:
        """One round of the guard: follow the chat server (a new one is watched and gets an audit address; a stopped
        one closes it), then check its network connections. serve() runs this every GUARD_EVERY seconds."""
        with self.guard_lock:
            c = self.chat.status()
            pid = c.get("pid") if c.get("state") in CHAT_BUSY else None
            port = c.get("port") or 0
            self.follow.tick(pid, port, c.get("model") or "", c.get("model_path") or "", self.chat.api_key,
                             listen=port + 1 if 0 < port < 65535 else 0, argv=self.chat.argv)

    @property
    def guard_proxy(self):
        """The audit address of the running chat (guard.AuditProxy), or None."""
        return self.follow.proxy

    @guard_proxy.setter
    def guard_proxy(self, proxy) -> None:
        self.follow.proxy = proxy

    @property
    def guard_pid(self):
        return self.follow.pid

    @guard_pid.setter
    def guard_pid(self, pid) -> None:
        self.follow.pid = pid

    def chat_view(self) -> dict:
        """The chat's status for the page. With a per-run --api-key, llama-server's own port refuses requests without
        the key, so "Open the chat" links to the guarded address, which adds it."""
        c = self.chat.status()
        if c.get("state") == "running":
            if self.guard_proxy is None or self.guard_pid != c.get("pid"):
                self.guard_tick()
            guarded = self._guarded_port()
            port = guarded or (0 if self.chat.api_key else c.get("port"))
            c["api_url"] = f"http://127.0.0.1:{port}/v1" if port else None
            if self.chat.api_key:
                if guarded:
                    c["url"] = f"http://127.0.0.1:{guarded}/"
                else:
                    c["url"], c["guard_error"] = None, NO_GUARD_ADDRESS
        c["pages"] = self._chat_pages(c)
        if c.get("decision_only"):          # rule 3: no chat link and no page for a model that cannot chat
            c["url"], c["pages"], c["decision_note"] = None, self._decision_pages(c), DECISION_NOTE
            c.pop("guard_error", None)
        elif c.get("speech_only"):
            c["url"], c["pages"], c["speech_note"] = None, [], SPEECH_NOTE
            c.pop("guard_error", None)
        return c

    def _chat_pages(self, c: dict) -> list:
        """What to do with the running model, each on the guarded address: llama.cpp's own chat, then this project's
        pages the guarded address serves (guard.AuditProxy.pages). None while nothing runs or there is no address.
        The Decisions page only for a model that reports "decisions" (a text model has no /v1/systemone)."""
        proxy = self.guard_proxy
        if c.get("state") != "running" or not c.get("url") or proxy is None:
            return []
        base = f"http://127.0.0.1:{proxy.port}/"
        has_decisions = "decisions" in (c.get("output_modalities") or [])
        pages = [{"id": "chat", "url": base}]
        return pages + [{"id": name, "url": f"{base}{name}/"} for name in guard.PAGE_NAMES
                        if name in proxy.pages and (name != "decisions" or has_decisions)]

    def _decision_pages(self, c: dict) -> list:
        """A decision-only model has no chat, Translation or Tasks (they need text): only the Decisions page, and only
        while the guarded address is up (rule 3)."""
        proxy = self.guard_proxy
        if c.get("state") != "running" or proxy is None or not getattr(proxy, "port", 0) or "decisions" not in proxy.pages:
            return []
        return [{"id": "decisions", "url": f"http://127.0.0.1:{proxy.port}/decisions/"}]

    def guard_status(self, full: bool = False) -> dict:
        """The Guard page's answer. The 2 s poll checks the current log file, incrementally (cheap). full=True (page
        load, Check now) also checks every kept file against the next (guard.verify_chain, which reads them all); the
        answer is kept and shown by the polls after it, so it does not disappear between checks."""
        c = self.chat.status()
        proxy = self.guard_proxy.port if self.guard_proxy is not None else 0
        ok, lines, why = self.guard.verifier.check(self.guard.log_file)
        if full:
            chain_ok, chain_lines, chain_why, note = guard.verify_chain(self.guard.log_file, self.guard.keep)
            self.guard_chain = {"ok": chain_ok, "lines": chain_lines, "why": chain_why, "note": note,
                                "checked": time.time()}
        return {"guard": self.guard.status(), "every": GUARD_EVERY, "system": self.probe.system,
                "chat": {k: c.get(k) for k in ("state", "pid", "port", "model", "url")},
                "proxy": {"port": proxy, "url": f"http://127.0.0.1:{proxy}/v1"} if proxy else None,
                "verify": guard.verify_commands(self.probe.system, self.guard_pid) if self.guard_pid else [],
                "traces": guard.traces_view(state.get("guard_traces")),     # the "Traces to MLflow" card
                "elsewhere": self.guard.elsewhere(),       # models started in a terminal write to the same log
                "facts": guard.FACTS, "log_check": {"ok": ok, "lines": lines, "why": why, "limit": guard.LOG_LIMIT,
                              "kind": self.guard.verifier.kind, "kind_text": guard.KIND_TEXT[self.guard.verifier.kind],
                              "chain": self.guard_chain}}

    def now_status(self) -> dict:
        """The Guard page's "This computer now" card: memory, processor and graphics card (live_stats), and the speed
        of the newest reply that said one (llama-server's own figure, guard.parse_speed), or None."""
        out = self.now.read()
        last = next((a for a in reversed(self.guard.status()["activity"]) if a.get("tps")), None)
        out["speed"] = {"tps": last["tps"], "model": last.get("model") or ""} if last else None
        return out

    def guard_set_mode(self, body: dict) -> tuple:
        """Switch the guard between log and block, and remember the choice (read again at the next start)."""
        mode = body.get("mode")
        if not isinstance(mode, str) or mode not in guard.MODES:
            return 400, {"error": "bad request"}
        self.guard.set_mode(mode)
        try:
            state.set("guard_mode", mode)
        except OSError as e:
            self.guard.record("warn", "guard", f"The mode is {mode} for now, but it could not be saved ({e}): after a "
                                               "restart the guard starts in the mode LP_GUARD_MODE names.")
        return 200, self.guard_status()

    def guard_set_traces(self, body: dict) -> tuple:
        """Turn the trace export to MLflow on or off at once, and remember the choice (read again at the next start,
        also by serve). LP_TRACE_URL=off, or an address that is refused, wins: turning on is then a 409."""
        on = body.get("on")
        if not isinstance(on, bool):
            return 400, {"error": "bad request: \"on\" must be true or false"}
        view = guard.traces_view("on" if on else "off")
        if on and view["why_off"]:
            return 409, {"error": "Traces cannot be turned on: " + view["why_off"]}
        try:
            state.set("guard_traces", "on" if on else "off")
        except OSError as e:
            self.guard.record("warn", "guard", f"Traces are {'on' if on else 'off'} for now, but the choice could not "
                                               f"be saved ({e}): after a restart the saved choice is used again.")
        self.guard.stop_traces()                             # a flush; what was sent and missed goes to the guard log
        if on:
            self.trace_text = self.guard.start_traces(chat_server.http_get, chat_server.http_post_json, saved="on")
        else:
            self.trace_text = "Traces: off (switched off on the Guard page)."
        return 200, self.guard_status()

    def sync_hardware(self) -> tuple:
        """Repeat the startup probe, keeping the previous profile if the OS cannot report memory."""
        with self.lock:
            try:
                hw = self.ms.detect_hw()
                if not hw.ram_mb:
                    return 503, {"error": "Could not read memory. Kept the previous hardware profile."}
                self.hw_note = self.ms.hardware_change(hw) or self.hw_note
            except OSError as e:
                return 503, {"error": f"Could not sync this computer: {e}"}
            self.hw = hw
            self._version_cache = None
        return 200, self.state()

    # --- read-only answers ------------------------------------------------------------------------
    def state(self) -> dict:
        hw = self.hw
        gpu = hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable
        llama = self.llama_info()
        return {
            "ram_gb": hardware.gb(hw.ram_mb),
            "cores": hw.cores,
            "other_gpu": getattr(hw, "other_gpu", ""),
            "gpu": hw.gpu_name if hw.gpu_kind != "none" else "",
            "vram_gb": hw.vram_mb // 1024,
            "gpu_unused": (hw.gpu_kind in ("nvidia", "gpu") and not hw.gpu_usable)
                          or bool(getattr(hw, "other_gpu", "") and not getattr(hw, "other_gpu_usable", False)),
            "mode": "gpu" if gpu or hw.gpu_kind == "apple" else "cpu",
            "llama_server": bool(llama["found"] and llama["works"]),     # found AND runs (rule 3)
            "llama": llama,
            "llama_install": install_hint("llama-cpp", self.probe),
            "installed": state.get("installed"),
            "os": os_name(self.probe.system),
            "serve_cmd": serve_cmd(self.probe.system),
            "chat": self.chat_view(),
        }

    # --- Start the Model ------------------------------------------------------------------------------
    def _chat_model(self, mid):
        """Resolve to first part, title and files to check. The library already checks every part on resolve."""
        if isinstance(mid, str) and mid.startswith("lib:"):
            try:
                path, title = self.library.resolve(mid)
                return (path, title, [path.name]), None
            except (OSError, ValueError) as e:
                return None, (409, {"error": str(e)})
        if isinstance(mid, str) and mid.startswith("local:"):
            directory = self.ms.models_dir()
            for entry in local_models.scan(directory):
                if entry["kind"] == "model" and entry["id"] == mid[6:]:
                    return (directory / entry["id"], Path(entry["id"]).stem, entry["files"]), None
                if entry["kind"] == "link" and entry["id"] == mid[6:]:
                    return None, (409, {"error": entry["why"]})
            return None, (404, {"error": local_models.NOT_HERE})
        offer = self.offered.get(mid) if isinstance(mid, str) else None
        if not offer:
            return None, (404, {"error": "Unknown model. Reload the page."})
        try:
            with self.library.destination():
                paths = downloads.local_paths(offer["repo"], offer["files"], offer.get("pin"))
        except (ValueError, OSError) as e:
            return None, (409, {"error": str(e)})
        if not all(have for _, have in paths):
            return None, (409, {"error": f"{offer['title']} is not downloaded yet. Get it first."})
        return (paths[0][0], offer["title"], [path.name for path, _ in paths]), None

    # --- settings presets (chat_server.PRESETS) and the memory each needs (gguf.py) -----------------------------
    def _gpu(self) -> bool:
        hw = self.hw
        return (hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable) or hw.gpu_kind == "apple"

    def _describe(self, path: Path) -> dict:
        """The model's header (gguf.describe), remembered while the file is unchanged (shared with the scan)."""
        return local_models.describe(path)

    def _cannot_start(self, path: Path, files: list) -> str:
        """Why llama-server would stop on this file, in the words My models shows, or "": a speed-up draft ("requires
        ctx_other") or a tensor type the official llama.cpp does not know. Checked before any llama-server starts."""
        info = local_models.describe_model(path.parent, files)
        return info.get("draft") or info.get("unknown_why") or ""

    def _memory(self, d: dict, preset: str, ctx, flags: set) -> dict:
        s, p = d["shape"], chat_server.PRESETS[preset]
        want = ctx if ctx is not None else p["ctx"]
        want = min(want, s["train_ctx"]) if want and s["train_ctx"] else want
        e = gguf.estimate(s, d["weights_bytes"], want, p.get("type_k", "f16"), "f16")
        where, share = hf_discover.place(e["need_mb"], self.hw)
        notes = [gguf.NOTE_TEXT[n] for n in e["notes"]]
        if not want:
            notes.insert(0, "This is at the model's whole trained context. "
                            + ("This llama-server has --fit, so it shrinks the context until the model fits your memory."
                               if "--fit" in flags else
                               "This llama-server has no --fit: it really asks for all of it, which may not load."))
        return dict(e, where=where, gpu_share=round(share, 2), note=" ".join(notes))

    def chat_extras(self, flags: set) -> dict:
        """The two extras that combine with every preset (chat_server.EXTRAS_INFO), and whether this llama-server
        lists the flags each needs (with the reason when not)."""
        why, info = chat_server.extras_unavailable(flags), chat_server.EXTRAS_INFO
        options = [{"id": o, "label": info["think"]["options"][o][0], "text": info["think"]["options"][o][1],
                    "available": not chat_server.think_why(flags, o), "why": chat_server.think_why(flags, o)}
                   for o in chat_server.THINK_ORDER]
        return {"spec": {"label": info["spec"]["label"], "text": info["spec"]["text"],
                         "available": not why["spec"], "why": why["spec"]},
                "think": {"label": info["think"]["label"], "text": info["think"]["text"],
                          "available": not why["think"], "why": why["think"], "options": options}}

    def chat_settings(self, path: Path, ctx=None, spec=False, think="default") -> list:
        """Every preset for this model: its flags (or why it cannot run here), exact command and memory. spec and
        think (already cut back to what this llama-server lists) are part of every preset's command."""
        flags, d = self.chat.help_flags(), self._describe(path)
        train = d["shape"]["train_ctx"] if "shape" in d else 0
        vision = self._projector_args(path)
        if "shape" in d and vision:                         # the projector is loaded too: count it
            d = dict(d, weights_bytes=d["weights_bytes"] + local_models.file_size(vision[1]))
        out = []
        for pid in chat_server.PRESET_ORDER:
            p = chat_server.PRESETS[pid]
            args, why = chat_server.settings_args(pid, flags, ctx, self._gpu(), train, spec, think)
            args = args + vision if not why else args
            row = {"id": pid, "label": p["label"], "text": p["text"], "available": not why, "why": why,
                   "args": args, "memory": None, "memory_error": d.get("error", "")}
            if not why:
                row["cmd"] = self.chat.shown(self.chat.command(path, settings=args)[0])
            if "shape" in d:
                row["memory"] = self._memory(d, pid, ctx, flags)
            out.append(row)
        return out

    def _settings_for(self, path: Path, preset, ctx, spec=False, think="default", strict=True) -> tuple:
        """-> (preset id, llama-server arguments, "") or (preset id, [], why not). A vision projector downloaded for
        this model is passed with --mmproj when this llama-server lists that flag. An extra this llama-server does
        not list is refused with the reason (strict: starting) or left out (not strict: the preview, which says
        why in its extras)."""
        flags = self.chat.help_flags()
        preset = preset or chat_server.default_preset(flags)
        d = self._describe(path)
        if not strict:
            spec, think = chat_server.usable_extras(flags, spec, think)
        args, why = chat_server.settings_args(preset, flags, ctx, self._gpu(),
                                              d["shape"]["train_ctx"] if "shape" in d else 0, spec, think)
        return preset, (args + self._projector_args(path) if not why else args), why

    # --- image support: the model's vision projector (mmproj) -------------------------------------------------
    def _projector(self, path: Path):
        if Path(path).parent != self.ms.models_dir():
            return self.library.projector(Path(path))
        name = local_models.projector_for(Path(path).parent, Path(path).name)
        return Path(path).parent / name if name else None

    def _projector_args(self, path: Path) -> list:
        proj = self._projector(path)
        return ["--mmproj", str(proj)] if proj and "--mmproj" in self.chat.help_flags() else []

    def _projector_offer(self, repo: str) -> tuple:
        """(file, size) of the repo's projector, or None, and why not: asked of the Hub once per repo."""
        cache = self._projectors
        if repo not in cache or cache[repo][0] is None and cache[repo][1].startswith(self.ms.PROJECTOR_CHECK_FAILED):
            cache[repo] = self.ms.find_projector(repo)
        return cache[repo]

    def vision(self, mid) -> tuple:
        found, refused = self._chat_model(mid)
        if refused:
            return refused
        # The job first, then the file: a download that finishes in between must not read "done" but "not here"
        # (seen on the macOS runner).
        job = self.vision_dl.snapshot()
        proj, flag = self._projector(found[0]), "--mmproj" in self.chat.help_flags()
        out = {"have": bool(proj), "file": proj.name if proj else "", "flag": flag, "available": None, "why": "",
               "job": job}
        if proj and not flag:
            out["why"] = ("The image support file is here, but this llama-server does not list --mmproj in its --help "
                          "(it may be an old build), so it is not loaded.")
        if not proj and mid in self.offered:
            offer, why = self._projector_offer(self.offered[mid]["repo"])
            out["available"] = {"file": offer[0], "size": offer[1]} if offer else None
            out["why"] = why
        return 200, out

    def vision_get(self, body: dict) -> tuple:
        mid = body.get("id")
        found, refused = self._chat_model(mid)
        if refused:
            return refused
        if mid not in self.offered:
            return 409, {"error": "Select a model from the download catalog to fetch image support."}
        repo = self.offered[mid]["repo"]
        offer, why = self._projector_offer(repo)
        if not offer:
            return 409, {"error": why}
        with self.run_lock, self.lock:          # run_lock: a delete runs under it, self.lock: the other downloads
            why = self.why_busy("vision")       # one download at a time: they share the connection and the disk
            if why:
                return 409, {"error": why}
            self.vision_dl.replace({"state": "downloading", "done": 0, "total": offer[1], "file": offer[0]})

        def run():
            def progress(done, _file):
                self.vision_dl.set(done=done)
            try:
                with state.download_lock() as acquired:
                    if not acquired:
                        self.vision_dl.replace({"state": "error", "error": "Another download is running."})
                        return
                    with self.library.destination():
                        got = downloads.run(repo, [offer], progress=progress, file_wording=True)
            except Exception as e:                          # noqa: BLE001 - report, never take the page down
                path, err = None, str(e)
            else:
                path = got.paths[0] if got.ok else None
                err = download_error(got)
            self.vision_dl.replace({"state": "done", "file": Path(path).name} if path
                                   else {"state": "error", "error": err})
        self.vision_dl.start(run)
        return 202, {"ok": True}

    def chat_status(self, mid=None, preset=None, ctx=None, spec=None, think=None) -> dict:
        """spec / think: None = not given, so a remembered choice (or off) is used; otherwise what the page shows."""
        out = {"chat": self.chat_view()}
        if mid:
            found, _ = self._chat_model(mid)
            if found:
                preset = preset if preset in chat_server.PRESETS else None
                if preset is None and ctx is None:          # the settings this model last ran with, if any
                    saved = self.ms.load_profile(mid if mid.startswith("lib:") else Path(found[0]).name)
                    if saved and saved["preset"] in chat_server.PRESETS:
                        preset, ctx = saved["preset"], saved["ctx"]
                        spec = saved["spec"] if spec is None else spec
                        think = saved["think"] if think is None else think
                flags = self.chat.help_flags()
                spec, think = chat_server.usable_extras(flags, spec, think)    # never shown on for what it cannot run
                preset, args, why = self._settings_for(found[0], preset, ctx, spec, think, strict=False)
                out["preview"] = self.chat.preview(found[0], settings=args)
                out["preview"].update(preset=preset, ctx=ctx, why=why, spec=spec, think=think,
                                      presets=self.chat_settings(found[0], ctx, spec, think),
                                      extras=self.chat_extras(flags))
        return out

    def clients(self) -> tuple:
        """What to type into other programs to use the running llama-server (clients.py)."""
        c = self.chat.status()
        if c.get("state") != "running":
            return {"error": "Start a chat (or All my models) first: other programs connect to the running llama-server."}
        names = c.get("router") or [Path(c.get("model_path") or "local").stem]
        if c.get("pid") != self.guard_pid:  # running before the watch thread's next round: guard it now
            self.guard_tick()
        guarded = self.guard_proxy.port if self.guard_proxy is not None else 0
        if not guarded and self.chat.api_key:
            return {"error": NO_GUARD_ADDRESS}
        return {"clients": clients.snippets(c["port"], names, self.probe.system, self.probe.which, guarded=guarded)}

    # --- external apps ------------------------------------------------------------------------------------
    def _guarded_port(self) -> int:
        """The guarded address an external app talks to: the running chat's audit address, or 0 when there is none."""
        proxy = self.guard_proxy
        return int(proxy.port) if proxy is not None and getattr(proxy, "port", 0) else 0

    def apps_status(self) -> dict:
        return self.apps.status(self._guarded_port())

    def apps_start(self, body: dict) -> tuple:
        code, out = self.apps.start(body.get("name"), self._guarded_port())
        self.guard.app_keys = external_apps.app_keys(self.apps.root)    # an install since the page opened has a key
        return code, out

    def chat_start(self, body: dict):
        port, preset, ctx = body.get("port"), body.get("preset"), body.get("ctx")
        if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
            return 400, {"error": "The port must be a number from 1024 to 65535."}
        if preset is not None and (not isinstance(preset, str) or preset not in chat_server.PRESETS):
            return 400, {"error": "Unknown setting. Reload the page."}
        if ctx is not None and (type(ctx) is not int or not chat_server.CTX_MIN <= ctx <= chat_server.CTX_MAX):
            return 400, {"error": f"The context length must be a whole number from {chat_server.CTX_MIN} to "
                                  f"{chat_server.CTX_MAX}."}
        spec, think = body.get("spec", False), body.get("think", "default")
        if type(spec) is not bool or not isinstance(think, str) or think not in chat_server.THINK_ARGS:
            return 400, {"error": "Unknown setting. Reload the page."}
        asked = self._ask_flags()
        with self.run_lock:
            why = self.why_busy("chat")
            if why:
                return 409, {"error": why}
            found, refused = self._chat_model(body.get("id"))
            if refused:
                return refused
            why = self._cannot_start(found[0], found[2])
            if why:
                return 409, {"error": why}
            used, args, why = self._settings_for(found[0], preset, ctx, spec, think)
            if why:
                return 409, {"error": why}
            code, out = self.chat.start(found[0], found[1], port, args, flags_asked=asked)
            if code == 202:                                  # remembered for next time, and for the serve scripts
                try:
                    self.ms.save_profile(body["id"] if body["id"].startswith("lib:") else Path(found[0]).name, used, ctx, spec, think)
                except OSError:
                    pass
            return code, out

    # --- My models: the models folder, and deleting from it (local_models.py) ---------------------------------
    def other_models(self) -> dict:
        """Display-only inventory. Never add another app's files to scan(), downloads or deletion plans."""
        rows, searched = local_models.external_models(self.probe, self.ms.models_dir())
        try:
            whisper = whisper_server.local_models(self.ms.models_dir())
        except OSError as e:
            whisper = {"models": [], "looked": f"Could not check Whisper models: {e}"}
        rows.extend({"source": "Whisper", "name": m["name"], "lab": "/speech"} for m in whisper["models"])
        searched.append({"where": whisper["looked"], "count": len(whisper["models"])})
        for engine, name, lab in ((self.ocr, "OCRia Nano", "/ocr"), (self.transcribe, "Nemotron 3.5 ASR", "/speech")):
            found = engine.model_installed()
            searched.append({"where": name, "count": int(bool(found))})
            if found:
                rows.append({"source": "Labs", "name": name, "lab": lab})
        return {"other": rows, "searched": searched}

    def local_models(self, inventory=False, catalogue=True) -> dict:
        d = self.ms.models_dir()
        rows = []
        for e in local_models.scan(d):
            row = dict(e, header_error="", draft="")
            if e["kind"] == "model":
                info = local_models.describe_model(d, e["files"])
                row["draft"] = info.get("draft", "")
                row["unknown_why"] = info.get("unknown_why", "")
                if info.get("error"):
                    row["header_error"] = info["error"]
                else:
                    s = info["shape"]
                    row.update(library.details(d / e["id"], {"general.author": info.get("author"),
                                                             "general.size_label": info.get("label"),
                                                             "general.file_type": info.get("file_type")}))
                    row.update(shape=s, arch=s["arch"], layers=s["n_layer"], train_ctx=s["train_ctx"],
                               name=info.get("name", ""),
                               parameters=0 if gguf.SHARD.match(e["id"]) else info.get("parameters", 0))
                    if not row["maker"]:
                        row["maker"] = row["repo"].split("/")[0]
            rows.append(row)
        try:
            free = shutil.disk_usage(d if d.is_dir() else d.parent).free
        except OSError:
            free = 0
        locations = self.library.inventory(rows) if catalogue else []
        if not catalogue:
            for row in rows:
                row.pop("shape", None)
        return {"dir": str(d), "models": rows, "locations": locations, "total": sum(r["size"] for r in rows), "free": free,
                **(self.other_models() if inventory else {})}

    # The busy checks below are the ONLY place that decides whether files in the models folder may go: the plan, the
    # delete and the cleanup all use them, so what the page is told is blocked is exactly what is refused.
    def _delete_busy(self) -> str:
        """Why NO file may be deleted right now (a download, a comparison, or all models being served), or ""."""
        return self.why_busy("delete")         # a download also counts when it was started in a terminal

    def _delete_blocks(self, d: Path, items: list) -> dict:
        """{id: why} for each of these plan_delete items that may not be deleted now: everything while _delete_busy,
        else the entries holding a file the running chat loaded (its image support file too)."""
        why = self._delete_busy()
        if why:
            return {i["id"]: why for i in items}
        chat = self.chat.status()
        if chat.get("state") not in CHAT_BUSY or not chat.get("model_path"):
            return {}
        loaded = {chat["model_path"]}
        proj = self._projector(Path(chat["model_path"]))
        if proj:
            loaded.add(str(proj))
        return {i["id"]: DELETE_BLOCKS["chat"] for i in items if {str(d / f) for f in i["files"]} & loaded}

    def models_plan(self, ids: list) -> tuple:
        """What deleting these ids would remove, and which of them are blocked right now. Touches nothing."""
        if not ids or len(ids) > MAX_IDS:
            return 400, {"error": "Name the models to check (ids=a.gguf,b.gguf)."}
        d = self.ms.models_dir()
        plan = local_models.plan_delete(d, ids)
        return 200, dict(plan, blocked=self._delete_blocks(d, plan["items"]))

    def delete_model(self, body: dict):
        if "ids" in body:
            return self.delete_models(body["ids"])
        mid = body.get("id")
        d = self.ms.models_dir()
        entry = next((e for e in local_models.scan(d) if e["id"] == mid), None) if isinstance(mid, str) else None
        if entry is None:
            return 404, {"error": local_models.NOT_HERE}
        with self.run_lock:
            blocked = self._delete_blocks(d, local_models.plan_delete(d, [mid])["items"])
            if mid in blocked:
                return 409, {"error": blocked[mid]}
            out = self._remove_files(d, [mid])
        error = out["errors"].get(mid, "")
        if error and not out["removed"]:
            return 409, {"error": error}
        return 200, dict(self.local_models(), removed=out["removed"], error=error, freed=out["freed"])

    @staticmethod
    def _remove_files(d, ids):
        with state.download_lock() as acquired:
            if not acquired:
                return {"errors": {mid: DELETE_BLOCKS["download"] for mid in ids}, "removed": [], "freed": 0}
            return local_models.delete_many(d, ids)

    def delete_models(self, ids) -> tuple:
        """Delete several at once. Each id that is unknown or blocked is left alone and named in "errors" with its
        reason; the rest go. 409 only when nothing could go (404 when nothing asked for is here at all)."""
        if (not isinstance(ids, list) or not ids or len(ids) > MAX_IDS
                or not all(isinstance(i, str) for i in ids)):
            return 400, {"error": "bad request"}
        d = self.ms.models_dir()
        with self.run_lock:
            plan = local_models.plan_delete(d, ids)
            blocked = self._delete_blocks(d, plan["items"])
            out = self._remove_files(d, [i["id"] for i in plan["items"] if i["id"] not in blocked])
        errors = {m: local_models.NOT_HERE for m in plan["missing"]}
        errors.update(blocked)
        errors.update(out["errors"])
        if not out["removed"] and errors:
            code = 404 if not plan["items"] else 409
            why = next(iter(blocked.values()), None) or next(iter(errors.values()))     # a busy reason says more
            return code, {"error": why, "errors": errors, "removed": [], "freed": 0}
        return 200, dict(self.local_models(), removed=out["removed"], freed=out["freed"], errors=errors)

    def cleanup_models(self) -> tuple:
        """Delete the leftovers (unfinished downloads, incomplete sets) in one go. Refused while a download runs (it
        would delete the .part being written), while a comparison runs, or while all models are served."""
        d = self.ms.models_dir()
        with self.run_lock:
            why = self._delete_busy()
            if why:
                return 409, {"error": why}
            plan = local_models.plan_delete(d, [e["id"] for e in local_models.leftovers(d)])
            blocked = self._delete_blocks(d, plan["items"])
            out = self._remove_files(d, [i["id"] for i in plan["items"] if i["id"] not in blocked])
        errors = {**blocked, **out["errors"]}
        return 200, dict(self.local_models(), removed=out["removed"], freed=out["freed"], errors=errors)

    # --- All my models at one address: llama-server's router mode (router.py) ---------------------------------
    @property
    def router_preset(self) -> Path:
        return self._router_preset or detect_tools.ROOT / "config" / router.PRESET_NAME

    @router_preset.setter
    def router_preset(self, path) -> None:
        self._router_preset = Path(path)

    def _router_plan(self) -> dict:
        flags = self.chat.help_flags()
        left = []
        rows = router.entries(self.ms.models_dir(), left)
        out = {"available": False, "why": "", "models": [r["name"] for r in rows], "rows": rows,
               "left_out": [{"file": f, "why": w} for f, w in left]}
        if not self.chat.find_server():
            out["why"] = chat_server.NOT_FOUND
            return out
        args, why = router.router_args(self.router_preset, flags)
        if why:
            out["why"] = why
        elif len(rows) < 2:
            out["why"] = "Serving several models at one address needs at least two downloaded models."
        else:
            out.update(available=True, args=args, shared={"c": 4096} if "--ctx-size" in flags else {})
            out["idle_seconds"], out["idle_why"] = router.idle_sleep(flags)
        return out

    def router_info(self) -> dict:
        plan = self._router_plan()
        out = {k: plan[k] for k in ("available", "why", "models", "left_out")}
        if plan["available"]:
            out.update(idle_seconds=plan["idle_seconds"], idle_why=plan["idle_why"])
        if plan["available"]:
            out["cmd"] = self.chat.shown(self.chat.command(None, settings=plan["args"])[0])
            out["url"] = f"http://127.0.0.1:{self.chat.port()}/v1"
        return out

    def router_start(self) -> tuple:
        asked = self._ask_flags()
        with self.run_lock:
            why = self.why_busy("router", skip=("chat",))
            if why:
                return 409, {"error": why}
            plan = self._router_plan()
            if not plan["available"]:
                return 409, {"error": plan["why"]}
            why = self.why_busy("router", only=("chat",))       # asked after the plan: what is missing comes first
            if why:
                return 409, {"error": why}
            try:
                router.write_preset(self.router_preset, router.preset_ini(plan["rows"], plan["shared"]))
            except (OSError, ValueError) as e:
                return 500, {"error": f"Could not write the model list for llama-server: {e}"}
            code, body = self.chat.start(None, f"All my models ({len(plan['rows'])})", None, plan["args"], ready="/models",
                                         flags_asked=asked)
            if code == 202:
                self.chat._set(router=plan["models"])
                self.chat.log.append(f"launchpad: idle sleep after {plan['idle_seconds']} s ({router.SLEEP_FLAG} "
                                     f"{plan['idle_seconds']})" if plan["idle_seconds"] else f"launchpad: {plan['idle_why']}")
                for left in plan["left_out"]:
                    self.chat.log.append(f"launchpad: left out {left['file']}: {left['why']}")
                body = self.chat.status()
            return code, body

    # --- Compare models (compare.py): the same prompts on 2-3 models, one in memory at a time ------------------
    def _comparing(self) -> bool:
        return self.compare is not None and self.compare.busy()

    def compare_status(self) -> dict:
        return self.compare.status() if self.compare is not None else {"state": "idle", "models": [], "prompts": []}

    def _refuse_models(self, ids, counts: tuple, message: str):
        """None when `ids` are that many different models of the models folder and each one can start, else the reply."""
        d = self.ms.models_dir()
        models = {e["id"]: e for e in local_models.scan(d) if e["kind"] == "model"}
        if (not isinstance(ids, list) or len(ids) not in counts or len(set(map(str, ids))) != len(ids)
                or not all(isinstance(i, str) and i in models for i in ids)):
            return 400, {"error": message}
        for i in ids:
            why = self._cannot_start(d / i, models[i]["files"])
            if why:
                return 409, {"error": f"{i}: {why}"}
        return None

    def compare_start(self, body: dict):
        ids, d = body.get("ids"), self.ms.models_dir()
        refused = self._refuse_models(ids, (2, 3), "Pick two or three different models from the models folder.")
        if refused:
            return refused
        self._ask_flags()
        with self.run_lock:
            why = self.why_busy("compare")
            if why:
                return 409, {"error": why}
            flags = self.chat.help_flags()
            run = compare.Comparison(
                [(d / i, i) for i in ids], find_server=self.chat.find_server, system=lambda: self.probe.system,
                settings=["-c", "4096"] if "--ctx-size" in flags else [])
            before, self.compare = self.compare, run     # first, so that close() stops this one
            out = run.start()
            if out.get("error") and "state" not in out:
                self.compare = before                    # nothing started: the last result stays
        return (409, out) if out.get("error") else (202, out)

    def compare_stop(self) -> dict:
        return self.compare.stop() if self.compare is not None else self.compare_status()

    # --- Blind Test (blind_test.py): two models, the user's prompts, a vote without the names, a scoreboard ----
    def blind_status(self) -> dict:
        test = self.blind.status() if self.blind is not None else {"state": "idle", "models": [], "prompts": []}
        return dict(test, board=self.scoreboard.status())

    def blind_start(self, body: dict):
        ids, d = body.get("ids"), self.ms.models_dir()
        refused = self._refuse_models(ids, (2,), "Pick two different models from the models folder.")
        if refused:
            return refused
        prompts, why = blind_test.check_prompts(body.get("prompts"))
        if why:
            return 400, {"error": why}
        self._ask_flags()
        with self.run_lock:
            why = self.why_busy("blind")
            if why:
                return 409, {"error": why}
            flags = self.chat.help_flags()
            settings = ["-c", "4096"] if "--ctx-size" in flags else []
            if not chat_server.think_why(flags, "off"):       # a model that thinks could spend its whole answer on it
                settings = settings + chat_server.THINK_ARGS["off"]
            test = blind_test.BlindTest([(d / i, i) for i in ids], prompts, find_server=self.chat.find_server,
                                        board=self.scoreboard, settings=settings, system=lambda: self.probe.system)
            before, self.blind = self.blind, test     # first, so that close() stops this one
            out = test.start()
            if out.get("error") and "state" not in out:
                self.blind = before
                return 409, out
        return 202, self.blind_status()

    def blind_stop(self) -> dict:
        if self.blind is not None:
            self.blind.stop()
        return self.blind_status()

    def blind_vote(self, body: dict):
        if self.blind is None:
            return 409, {"error": "There are no answers to vote on."}
        code, out = self.blind.vote(body)
        return code, (dict(out, board=self.scoreboard.status()) if code == 200 else out)

    def blind_clear(self):
        try:
            self.scoreboard.clear()
        except OSError as e:
            return 500, {"error": f"The scoreboard could not be cleared: {e}"}
        return 200, self.blind_status()

    def tools(self, ids=None, verbose: bool = False) -> dict:
        """Which of Ollama / llama.cpp / LM Studio / Lemonade / Unsloth are installed: detect_tools.py, plus next-step hints."""
        result = detect_tools.detect(self.probe, ids)
        system = self.probe.system
        for tool in result["tools"]:
            if not verbose:
                del tool["searched"]
            hint = install_hint(tool["id"], self.probe)
            if tool["status"] == "installed" and tool["id"] in START_NEEDS:
                program, missing = START_NEEDS[tool["id"]]
                where, runnable = find_program(tool, program, self.probe)
                if runnable:
                    hint["start"] = serve_cmd(system) if tool["id"] == "llama-cpp" else START_CMD[tool["id"]]
                elif where:
                    hint["setup"] = OFF_PATH[tool["id"]].format(path=where)
                else:
                    hint["setup"] = missing.format(install=hint["install"])
            tool["hint"] = hint
        return result

    def _have_download(self, model, files):
        try:
            with self.library.destination():
                return all(have for _, have in downloads.local_paths(model["repo"], files))
        except (ValueError, OSError):
            return False

    def card(self, m: dict) -> dict:
        ms = self.ms
        files = [(f, int(sz)) for f, sz in (m.get("files") or [(m["file"], m["size"])])]
        mid = f"{m['repo']}|{files[0][0]}"
        stem = Path(files[0][0]).stem
        quant = hf_discover.quant_of(stem)
        shard = gguf.SHARD.match(Path(files[0][0]).name)
        title = shard.group("stem") if shard else stem
        if quant:
            title = re.sub(re.escape(quant), "", title, flags=re.I)
        title = re.sub(r"[-_.]+$", "", title) or stem
        offer = {"repo": m["repo"], "files": files, "size": int(m["size"]),
                 "name": m.get("name") or stem, "title": title}
        if m.get("revision") and m.get("sha256"):       # a catalog model: fetched from this commit, checked against this hash
            offer["pin"] = (m["revision"], {files[0][0]: m["sha256"]})
        else:
            offer["pin"] = self.ms.catalog_pin(m["repo"], files)
        self.offered[mid] = offer
        tps = int(m["tps"])
        return {"id": mid, "title": title, "repo": m["repo"], "quant": quant, "size": int(m["size"]),
                "size_h": ms.human_size(int(m["size"])), "tps": tps,
                "tps_source": m.get("tps_source", "estimate"), "choice_reason": m.get("choice_reason", ""),
                "verdict": "tight" if m.get("mode") == "tight" or m.get("rating", "ok") != "ok" else ms.verdict(tps),
                "rating_note": m.get("rating_note", ""),
                "where": m.get("mode", "cpu"), "gpu_share": m.get("gpu_share", 0), "note": m.get("note", ""),
                "have": self._have_download(m, files) if any(l.get("default") for l in self.library.roots.values())
                else m["have"] if "have" in m else self._have_download(m, files),
                "need_mb": m.get("need_mb"), "ctx": m.get("ctx"), "memory_from": m.get("memory_from", "estimate"),
                "memory_bound": m.get("memory_bound", ""), "memory_note": m.get("memory_note", ""),
                "licence": m.get("licence", ""), "licence_check": ms.licence_needs_check(m.get("licence", "")),
                "licence_url": ms.licence_url(m["repo"]),
                "commands": self.download_commands(offer)}

    def download_commands(self, offer: dict) -> list:
        """Terminal commands for one model, for this OS, built only from programs that were found (rule 3).
          resume  the project's launcher: continues the app's own partial download (.part) and records the model
          manual  plain curl into the exact file the app looks for. A fresh download (curl cannot continue the
                  app's .part file), so it is labelled as such. Only when curl is on PATH; Windows needs curl.exe,
                  because `curl` in Windows PowerShell 5 is an alias of Invoke-WebRequest and rejects -L / -o."""
        system, repo, files = self.probe.system, offer["repo"], offer["files"]
        if not all(hub.hf_name_ok(repo, f) for f, _ in files):      # a name like x$(cmd) never reaches a shell
            return []
        # A split model is resumed whole. A download started in a terminal is only known by its first shard (and
        # the whole size), so a shard name alone also means "split": never --file one shard, never curl one shard.
        single = len(files) == 1 and not gguf.SHARD.match(files[0][0])
        resume = f'{launcher(system, "radar")} --download "{repo}"' + (f' --file "{files[0][0]}"' if single else "")
        out = [{"kind": "resume", "label": "Download or resume it from a terminal", "cmd": resume}]
        if single and self.probe.which("curl"):
            f, size = files[0]
            dest, _ = downloads.local_path(repo, f, size)
            url = offer.get("download_url") or hub.hf_resolve_url(repo, f, offer["pin"][0] if offer.get("pin") else "main")
            curl = "curl.exe" if system == "Windows" else "curl"
            out.append({"kind": "manual", "label": "Or download it by hand with curl (starts from zero)",
                        "cmd": f'{curl} -L -o "{shown_path(dest)}" "{url}"'})
        return out

    def _offer_hub_model(self, m: dict) -> None:
        """Make a New models row downloadable by id, and attach its terminal commands."""
        repo = m.get("repo", "")
        name = m.get("name") or repo.split("/")[-1] or "model"
        size = int(m.get("size_bytes") or m.get("size") or 0)
        fname = m.get("file") or (m.get("files")[0][0] if m.get("files") else f"{name}.gguf")
        files = m.get("files") or [(fname, size)]
        pin = self.ms.catalog_pin(repo, files)
        dl_url = hub.hf_resolve_url(repo, fname, pin[0]) if pin else m.get("download_url") or hub.hf_resolve_url(repo, fname)
        mid = f"{repo}|{fname}"
        offer = self.offered[mid] = {"repo": repo, "file": fname, "files": files, "size": size, "name": name,
                                     "title": m.get("title") or name, "download_url": dl_url, "pin": pin}
        m.update(id=mid, file=fname, files=files, download_url=dl_url, commands=self.download_commands(offer))

    def recommend(self, use: str) -> dict:
        """Assess catalog models for this machine without contacting the Hub."""
        return {"models": [self.card(m) for m in self.ms.recommend(use, self.hw)]}

    def more(self, use: str, everything: bool) -> dict:
        """Search all of Hugging Face (slow: one request per repo)."""
        ms = self.ms
        a = argparse.Namespace(hub="downloads", search=SEARCH_FOR_USE.get(use, ""), author=None, all=everything,
                               max_lookups=30, ctx=hf_discover.DEFAULT_CTX, min_tps=3)
        cands = ms.discover_candidates(a, self.hw, lambda _msg: None)
        if cands is None:
            return {"error": hub.last_failure()}            # the last request of discover_candidates, on this thread
        results, _ = ms.discover_check(cands, self.hw, a)
        rows = hf_discover.rank(results, "speed" if use == "fast" else "new")[:10]
        rows = [ms.refine_memory(r, self.hw, a.ctx) for r in rows]       # the model file's own header, if readable
        return {"models": [self.card(r) for r in rows]}

    # --- model barometer (barometer.py): the last snapshot is read from disk, a refresh runs on a click ------
    def barometer_view(self) -> dict:
        """The saved snapshot as the page shows it. A row that may be downloaded gets `offer`: the id of an offer made
        here, so the page starts the same download as the rest of the app (POST /api/install) and never names a repo or file."""
        import barometer
        view = barometer.view(hw=self.hw)
        self._offer_rows(((view.get("snapshot") or {}).get("rows") or {}).values())
        return view

    def _offer_rows(self, rows) -> None:
        """Give each New models row that may be downloaded an `offer` id (POST /api/install)."""
        for row in rows:
            best = row.get("best") or {}
            if row.get("downloadable") and best.get("files"):
                m = {"repo": best["repo"], "file": best["file"], "files": best["files"], "size_bytes": best["size"],
                     "name": row["name"], "title": row["name"]}
                self._offer_hub_model(m)
                row["offer"] = m["id"]

    def barometer_search(self, body: dict) -> tuple:
        """Search all of Hugging Face (barometer.search: a few requests, nothing saved); rows rated for this machine."""
        import barometer
        out = barometer.search(body.get("q"), self.hw)
        if out["state"] == "error":
            return 400, {"error": out["message"]}
        self._offer_rows(out["rows"])
        return 200, out

    def barometer_refresh(self) -> tuple:
        """Start a refresh in the background; the page polls GET /api/barometer. One at a time."""
        import barometer
        if barometer.status()["state"] == "running":
            return 409, {"error": "Already refreshing."}
        self.barometer_job.start(self._barometer_run, barometer)
        return 202, {"ok": True}

    def _barometer_run(self, barometer) -> None:
        """One refresh with the hardware note the page is holding; the note is cleared once a refresh has said it."""
        note = self.hw_note
        out = barometer.refresh(self.hw, hw_note=note) if note else barometer.refresh(self.hw)
        if note and out.get("state") == "done" and self.hw_note == note:
            self.hw_note = ""

    def barometer_makers(self, body: dict) -> tuple:
        """Add ('add': account) or remove ('remove': account) a maker of the user's own."""
        import barometer
        if isinstance(body.get("remove"), str):
            if not barometer.remove_account(body["remove"]):
                return 404, {"error": "That maker was not added."}
        else:
            ok, why = barometer.add_account(body.get("add"))
            if not ok:
                return 400, {"error": why}
        return 200, {"ok": True, "extra_accounts": barometer.extra_accounts()}

    # --- download job ------------------------------------------------------------------------------
    def snapshot(self) -> dict:
        if self.model_dl.is_in(("downloading", "testing")):
            return self.model_dl.snapshot()
        st = state.progress()

        def as_int(key):                                    # the same rule as state.get_int
            try:
                return int(st.get(key, ""))
            except ValueError:
                return 0
        job = st.get("dl_job")
        active = st.get("dl_active") == "1" or st.get("dl_state") == "testing"
        if active:
            self.terminal_job = job
        if active or (job and job == self.terminal_job):
            repo, file, total = st.get("dl_repo", ""), st.get("dl_file", ""), as_int("dl_total")
            return {
                "state": st.get("dl_state", "") or "downloading",
                "title": st.get("dl_title", "") or repo or "Terminal Download",
                "done": as_int("dl_done"),
                "total": total,
                "source": "terminal",
                "bench": st.get("dl_bench", ""),
                "tps": as_int("measured_tps"),
                "error": "Terminal download interrupted. Check the terminal or retry." if st.get("dl_state") == "error" else "",
                "repo": repo,
                "file": file,
                "commands": self.download_commands({"repo": repo, "files": [(file, total)],
                                                    "pin": self.ms.catalog_pin(repo, [(file, total)])}) if repo and file else [],
            }
        return self.model_dl.snapshot()

    def _set(self, **kw) -> None:
        self.model_dl.set(**kw)

    def start_install(self, mid: str):
        """-> (http status, body). Starts a background download of an offered model."""
        offer = self.offered.get(mid)
        if not offer:
            return 404, {"error": "Unknown model. Reload the page."}
        with self.run_lock, self.lock:          # run_lock: a blind test starts under it, self.lock: the other downloads
            why = self.why_busy("download")
            if why:
                return 409, {"error": why}
            self.terminal_job = None
            self.model_dl.replace({
                "state": "downloading",
                "id": mid,                      # the page starts the chat with this model when it is done
                "title": offer["title"],
                "done": 0,
                "total": offer["size"],
                "repo": offer["repo"],
                "file": offer.get("file", ""),
                "commands": self.download_commands(offer),
            })
            self.cancel.clear()                 # a stop asked for during the last download must not stop this one
        self.model_dl.start(self._install, offer)
        return 202, {"ok": True}

    def cancel_install(self) -> dict:
        """Ask the running download to stop. It stops at its next progress report and keeps its .part file, so the
        same download resumes. {"ok": False} when this page is not downloading (a terminal's download is not ours)."""
        with self.lock:
            if not self.model_dl.is_in(("downloading",)):
                return {"ok": False}
            self.cancel.set()
        return {"ok": True}

    def _install(self, offer: dict) -> None:
        with state.model_download_lock() as why:
            if why:
                self._set(state="error", error=why)
                return
            try:
                with self.library.destination():
                    self._install_locked(offer)
                if any(loc.get("default") for loc in self.library.roots.values()):
                    self.library.action({"action": "scan"})
            except (OSError, ValueError) as e:
                self._set(state="error", error=str(e))

    def _install_locked(self, offer: dict) -> None:
        ms = self.ms
        try:
            total_size = offer.get("size") or sum(sz for _, sz in offer.get("files", []))
            sys.stderr.write(f"\n[LAUNCHPAD] Starting download: {offer['repo']}\n")
            sys.stderr.write(f"[LAUNCHPAD] Total payload: {ms.human_size(total_size)}\n")
            sys.stderr.flush()

            def on_progress(cur, fn):
                self._set(done=cur)
                if not sys.stderr.isatty():
                    return
                pct = int(cur * 100 // max(total_size, 1))
                bar_len = 25
                filled = int(bar_len * pct // 100)
                bar = "=" * filled + (">" if filled < bar_len else "")
                bar = bar.ljust(bar_len, " ")
                sys.stderr.write(
                    f"\r[LAUNCHPAD] [{bar}] {pct:3d}%  {ms.human_size(cur)} / {ms.human_size(total_size)} ({fn})"
                )
                sys.stderr.flush()

            # downloads.run owns the checksum gate (one Hub request for the job), the parts loop, the stop and the dl_*
            # state (throttled, exact at the end of each part). The page keeps its own job record, bar and messages.
            got = downloads.run(offer["repo"], offer["files"], progress=on_progress, cancelled=self.cancel.is_set,
                                pin=offer.get("pin"),
                                track={**state.track(offer["title"]), "dl_total": total_size})
            if got.error == "cancelled":                        # stopped on purpose: the .part file stays, so it resumes
                sys.stderr.write("\n[LAUNCHPAD] Download stopped. The part that arrived is kept; start it again to continue.\n")
                sys.stderr.flush()
                self._set(state="cancelled")
                return
            if got.error:
                if got.error not in ("hub-unreachable", "no-checksum", "changed"):     # refused before the first byte: nothing to resume
                    resume = self.download_commands(offer)[0]["cmd"]
                    sys.stderr.write(f"\n[LAUNCHPAD] Download stopped. It keeps what it has; to continue, run:\n  {resume}\n")
                    sys.stderr.flush()
                self._set(state="error", error=download_error(got), file=got.file,
                          repo=offer["repo"])
                return
            paths = got.paths

            ms.record_installed(offer["name"], offer["repo"], offer["size"])

            def testing():
                sys.stderr.write("\n[LAUNCHPAD] Download complete! Running speed test with llama-bench...\n")
                sys.stderr.flush()
                self._set(state="testing")
                state.update({"dl_state": "testing"})
            rc, bench = one_model.speed_test(ms.check_model_speed, testing, paths[0], offer["size"], self.hw)
            tps = state.get_int("measured_tps") if rc == 0 else 0
            state.update({"dl_active": "0", "dl_state": "done", "dl_bench": bench})
            cmd = serve_cmd(self.probe.system)
            speed = "" if rc is None else f"Speed: ~{tps} tokens/s. "
            sys.stderr.write(f"[LAUNCHPAD] Ready! {speed}Start server with: {cmd}\n\n")
            sys.stderr.flush()
            try:                                            # why a slow run was slow (model_setup.diagnose_speed)
                notes = json.loads(state.get("speed_notes") or "[]") if rc == 0 else []
            except ValueError:
                notes = []
            self._set(state="done", bench=bench, tps=tps,
                      speed_notes=notes if isinstance(notes, list) else [])
        except Exception as e:                              # noqa: BLE001 - show the user something, never crash the page
            state.update({"dl_active": "0", "dl_state": "error"})
            sys.stderr.write(f"\n[LAUNCHPAD] Error during download: {e}\n")
            sys.stderr.flush()
            self._set(state="error", error=f"Something went wrong: {e}")


Route = namedtuple("Route", "fn token effects raw limit", defaults=(False, False, None))
Route.__doc__ = """One URL the setup server answers.

fn(app, q, body) returns (status, object) for JSON, or a Raw for a page or a download. q is the parsed query,
body the parsed JSON object (empty for a GET, except /api/session: {"code": the X-LP-Code header}), or, for a POST
marked raw=True, the request's bytes as they came (a file, up to RAW_MAX_BODY: see Handler.post_raw); q is then still
the query (?stream=ID).
limit is (largest body in bytes, the 413 message in words); None means the file cap for a raw route, else MAX_BODY.
token is required, on purpose, with no default: True = X-LP-Token must match, False = open. Under /api/, only
/api/instance and /api/session are open: another account on this computer can connect too. The page files are open;
they hold no data. effects marks a GET that asks the network or writes a cache. Every POST needs the token and says
so with token=True; tests/test_harness.py checks both."""
Raw = namedtuple("Raw", "body ctype csp extra", defaults=(CSP, None))      # a reply that is not JSON


def address(text: str):
    """urlparse, except that a path or an Origin that is no address (an opening bracket for a host) reads as empty: it
    matches no route and no host, so it is refused with an answer. urlparse raises ValueError, which closed the
    connection without one."""
    try:
        return urlparse(text)
    except ValueError:
        return urlparse("")


def _flag(q: dict, name: str) -> bool:
    return (q.get(name) or ["0"])[0] == "1"


def _use(q: dict) -> str:
    use = (q.get("use") or ["chat"])[0]
    return use if use in USES else "chat"


def _page(path, name: str):
    def serve(app, q, body):
        try:
            html, csp = page_with_nonce(path)
            return Raw(html, "text/html; charset=utf-8", csp)
        except OSError:
            return 500, {"error": f"ui/{name}/index.html is missing"}
    return serve


def _speech_capture(app, q, body):
    try:
        return Raw(SPEECH_PAGE.with_name("capture.js").read_bytes(), "text/javascript; charset=utf-8")
    except OSError:
        return 500, {"error": "ui/speech/capture.js is missing"}


def _barometer(app, q, body):
    return 200, app.barometer_view()    # only reads the saved snapshot: opening the page asks Hugging Face for nothing


def _session(app, q, body):
    """The page token for a one-time code. The code comes in a header, never in the address: a page on another site
    cannot send that header (there is no CORS)."""
    return (200, {"token": app.token}) if app.redeem(body["code"]) else (403, {"error": "forbidden"})


def _guard_export(app, q, body):
    return Raw(app.guard.export_text().encode("utf-8"), "text/plain; charset=utf-8",
               extra={"Content-Disposition": 'attachment; filename="launchpad-guard-log.txt"'})


def _chat_status(app, q, body):
    ctx = (q.get("ctx") or [""])[0]
    spec, think = (q.get("spec") or [""])[0], (q.get("think") or [""])[0]
    return 200, app.chat_status(
        (q.get("id") or [None])[0], (q.get("preset") or [None])[0],
        int(ctx) if ctx.isascii() and ctx.isdigit() and len(ctx) < 9 else None,
        {"1": True, "0": False}.get(spec), think if think in chat_server.THINK_ARGS else None)


def _tools(app, q, body):
    ids = q.get("tool") or None
    if ids and any(i not in detect_tools.SPECS for i in ids):
        return 400, {"error": "unknown tool"}
    try:
        return 200, app.tools(ids, _flag(q, "verbose"))
    except Exception:                                   # noqa: BLE001 - a failed check must not take the page down
        return 500, {"error": "Could not check for installed tools."}


def _install(app, q, body):
    if not isinstance(body.get("id"), str):
        return 404, {"error": "not found"}
    return app.start_install(body["id"])


def _guard_check(app, q, body):
    app.guard_tick()
    return 200, app.guard_status(full=True)


def _instance_proof(app, q, body):
    """Prove which page is listening without disclosing the launch secret or the page token."""
    challenge = (q.get("challenge") or [""])[0]
    if not re.fullmatch("[0-9a-f]{64}", challenge) or not getattr(app, "launch_secret", None):
        return 400, {"error": "Invalid launch challenge."}
    return 200, _proof(app.launch_secret, app.follow.setup_port, challenge)


def _proof(secret: bytes, port: int, challenge: str) -> str:
    return hmac.new(secret, f"{port}:{challenge}".encode(), "sha256").hexdigest()


# Every route, once. Every /api/ route but the two open ones needs the page token (a page gets it from /api/session);
# the rest of the guards (Host, Origin, body size) are applied once in the handler.
ROUTES = {
    ("GET", "/api/instance"): Route(_instance_proof, token=False),
    ("GET", "/api/session"): Route(_session, token=False),
    ("POST", "/api/library"): Route(lambda app, q, body: app.library.action(body), token=True),
    ("GET", "/"): Route(_page(PAGE, "setup"), token=False),
    ("GET", "/guard"): Route(_page(GUARD_PAGE, "guard"), token=False),
    ("GET", "/barometer"): Route(_page(BAROMETER_PAGE, "barometer"), token=False),
    ("GET", "/ocr"): Route(_page(OCR_PAGE, "ocr"), token=False),
    ("GET", "/speech"): Route(_page(SPEECH_PAGE, "speech"), token=False),
    ("GET", "/blind-test"): Route(_page(BLIND_PAGE, "blind-test"), token=False),
    ("GET", CAPTURE_URL): Route(_speech_capture, token=False),
    ("GET", "/api/ocr"): Route(lambda app, q, body: app.ocr_status(), token=True),
    ("GET", "/api/barometer"): Route(_barometer, token=True),
    ("GET", "/api/now"): Route(lambda app, q, body: (200, app.now_status()), token=True),
    ("GET", "/api/guard"): Route(lambda app, q, body: (200, app.guard_status(full=_flag(q, "full"))),
                                 token=True, effects=True),
    ("GET", "/api/guard/export"): Route(_guard_export, token=True),
    ("GET", "/api/models/plan"): Route(
        lambda app, q, body: app.models_plan([i for i in ",".join(q.get("ids") or []).split(",") if i]), token=True),
    ("GET", "/api/state"): Route(lambda app, q, body: (200, app.state()), token=True),
    ("GET", "/api/recommend"): Route(lambda app, q, body: (200, app.recommend(_use(q))), token=True),
    ("GET", "/api/more"): Route(lambda app, q, body: (200, app.more(_use(q), _flag(q, "all"))),
                                token=True, effects=True),
    ("GET", "/api/progress"): Route(lambda app, q, body: (200, app.snapshot()), token=True),
    ("GET", "/api/chat"): Route(_chat_status, token=True),
    ("GET", "/api/llama"): Route(lambda app, q, body: (200, app.llama_info(check_update=True)),
                                 token=True, effects=True),
    ("GET", "/api/models"): Route(
        lambda app, q, body: (200, app.local_models(inventory=_flag(q, "inventory"),
                                                  catalogue=_flag(q, "inventory") or _flag(q, "library"))),
        token=True),
    ("POST", "/api/hardware/sync"): Route(lambda app, q, body: app.sync_hardware(), token=True),
    ("GET", "/api/compare"): Route(lambda app, q, body: (200, app.compare_status()), token=True),
    # The user's prompts and the answers: only for a page that has the token.
    ("GET", "/api/blind"): Route(lambda app, q, body: (200, app.blind_status()), token=True),
    ("POST", "/api/blind/start"): Route(lambda app, q, body: app.blind_start(body), token=True, limit=BLIND_LIMIT),
    ("POST", "/api/blind/stop"): Route(lambda app, q, body: (200, app.blind_stop()), token=True),
    ("POST", "/api/blind/vote"): Route(lambda app, q, body: app.blind_vote(body), token=True),
    ("POST", "/api/blind/clear"): Route(lambda app, q, body: app.blind_clear(), token=True),
    ("GET", "/api/router"): Route(lambda app, q, body: (200, app.router_info()), token=True),
    ("GET", "/api/clients"): Route(lambda app, q, body: (200, app.clients()), token=True),
    ("GET", "/api/vision"): Route(lambda app, q, body: app.vision((q.get("id") or [None])[0]),
                                  token=True, effects=True),
    ("GET", "/api/tools"): Route(_tools, token=True),

    ("GET", "/api/apps"): Route(lambda app, q, body: (200, app.apps_status()), token=True),
    ("POST", "/api/apps/install"): Route(lambda app, q, body: app.apps.install(body.get("name")), token=True),
    ("POST", "/api/apps/start"): Route(lambda app, q, body: app.apps_start(body), token=True),
    ("POST", "/api/apps/stop"): Route(lambda app, q, body: app.apps.stop(body.get("name")), token=True),
    # The app's sign-in password: only when asked for (GET /api/apps never carries it).
    ("POST", "/api/apps/credentials"): Route(lambda app, q, body: app.apps.credentials(body.get("name")), token=True),
    ("POST", "/api/install"): Route(_install, token=True),
    ("POST", "/api/chat/start"): Route(lambda app, q, body: app.chat_start(body), token=True),
    ("POST", "/api/chat/stop"): Route(lambda app, q, body: (200, app.chat.stop()), token=True),
    ("POST", "/api/guard/check"): Route(_guard_check, token=True),
    ("POST", "/api/guard/mode"): Route(lambda app, q, body: app.guard_set_mode(body), token=True),
    ("POST", "/api/guard/traces"): Route(lambda app, q, body: app.guard_set_traces(body), token=True),
    ("POST", "/api/barometer/refresh"): Route(lambda app, q, body: app.barometer_refresh(), token=True),
    ("POST", "/api/barometer/makers"): Route(lambda app, q, body: app.barometer_makers(body), token=True),
    ("POST", "/api/barometer/search"): Route(lambda app, q, body: app.barometer_search(body), token=True),
    ("POST", "/api/install/cancel"): Route(lambda app, q, body: (200, app.cancel_install()), token=True),
    ("POST", "/api/models/cleanup"): Route(lambda app, q, body: app.cleanup_models(), token=True),
    ("POST", "/api/llama/install"): Route(lambda app, q, body: app.llama_install(body), token=True),
    ("POST", "/api/router/start"): Route(lambda app, q, body: app.router_start(), token=True),
    ("POST", "/api/compare/start"): Route(lambda app, q, body: app.compare_start(body), token=True),
    ("POST", "/api/compare/stop"): Route(lambda app, q, body: (200, app.compare_stop()), token=True),
    ("POST", "/api/vision/get"): Route(lambda app, q, body: app.vision_get(body), token=True),
    ("POST", "/api/models/delete"): Route(lambda app, q, body: app.delete_model(body), token=True),
    ("POST", "/api/ocr/start"): Route(lambda app, q, body: app.ocr_start(), token=True),
    ("POST", "/api/ocr/stop"): Route(lambda app, q, body: app.ocr_stop(), token=True),
    ("GET", "/api/transcribe"): Route(lambda app, q, body: app.transcribe_status(), token=True),
    ("POST", "/api/transcribe/start"): Route(lambda app, q, body: app.transcribe_start(), token=True),
    ("POST", "/api/transcribe/stop"): Route(lambda app, q, body: app.transcribe_stop(), token=True),
    ("POST", "/api/transcribe/stream/start"): Route(lambda app, q, body: app.transcribe_stream_start(body), token=True),
    ("POST", "/api/transcribe/stream/feed"): Route(lambda app, q, body: app.transcribe_stream_feed(q, body), token=True,
                                                   raw=True, limit=(transcribe_engine.MAX_FEED, transcribe_engine.TOO_LARGE)),
    ("POST", "/api/transcribe/stream/finish"): Route(lambda app, q, body: app.transcribe_stream_finish(q), token=True),
    ("GET", "/api/speech"): Route(lambda app, q, body: (200, app.speech.status()), token=True),
    ("POST", "/api/speech/start"): Route(lambda app, q, body: app.speech_start(body), token=True),
    ("POST", "/api/speech/feed"): Route(lambda app, q, body: app.speech_feed(q, body), token=True, raw=True,
                                        limit=SPEECH_FEED_LIMIT),
    ("POST", "/api/speech/finish"): Route(lambda app, q, body: app.speech_finish(q), token=True),
    ("POST", "/api/ocr/read"): Route(lambda app, q, body: app.ocr_read(body), token=True, raw=True),
    ("GET", "/api/whisper"): Route(lambda app, q, body: (200, app.whisper_status()), token=True),
    ("POST", "/api/whisper/install"): Route(lambda app, q, body: app.whisper_install(body), token=True),
    ("POST", "/api/whisper/model"): Route(lambda app, q, body: app.whisper_model(body), token=True),
    ("POST", "/api/whisper/start"): Route(lambda app, q, body: app.whisper_start(body), token=True),
    ("POST", "/api/whisper/stop"): Route(lambda app, q, body: (200, app.speech.stop_engine(speech_lab.WHISPER)), token=True),
    ("POST", "/api/whisper/transcribe"): Route(lambda app, q, body: app.whisper.transcribe(body), token=True, raw=True,
                                               limit=WHISPER_LIMIT),
}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "launchpad-ui"
        timeout = IDLE_TIMEOUT          # a request that stops half-way must not hold a thread for good

        def log_message(self, *_args):                      # keep the terminal quiet
            pass

        # --- guards ---
        def host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)
            return host[0] in ("127.0.0.1", "localhost") and (len(host) == 2 and host[1] == str(self.server.server_address[1]))

        def token_ok(self) -> bool:
            return secrets.compare_digest((self.headers.get("X-LP-Token") or "").encode("utf-8", "surrogateescape"), app.token.encode())

        def send(self, code: int, body: bytes, ctype: str, csp: str = CSP, extra: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", csp)
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            for start in range(0, len(body), CHUNK):          # an OCR answer can be megabytes (rule 9)
                self.wfile.write(body[start:start + CHUNK])

        def reply(self, code: int, obj) -> None:
            self.send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def answer(self, route, q: dict, body: dict) -> None:
            out = route.fn(app, q, body)
            if isinstance(out, Raw):
                csp = out.csp
                if route is ROUTES[("GET", "/speech")]:
                    # do_GET already verified the exact loopback Host and bound port.
                    source = f"http://{self.headers['Host']}{CAPTURE_URL}"
                    csp = csp.replace("script-src ", f"script-src {source} ", 1)
                return self.send(200, out.body, out.ctype, csp, out.extra)
            self.reply(*out)

        # --- routes: one table (ROUTES), the guards applied once ---
        def do_GET(self):
            if not self.host_ok():
                return self.reply(403, {"error": "forbidden"})
            url = address(self.path)
            q = parse_qs(url.query)
            route = ROUTES.get(("GET", url.path))
            if route is None:
                return self.reply(404, {"error": "not found"})
            if route.token and not self.token_ok():
                return self.reply(403, {"error": "forbidden"})
            body = {"code": self.headers.get("X-LP-Code") or ""} if url.path == "/api/session" else {}
            self.answer(route, q, body)

        def refused(self) -> bool:
            """Host, Origin and token, the checks every POST passes, from the headers alone: True when one fails."""
            origin = self.headers.get("Origin")
            return (not self.host_ok() or bool(origin and address(origin).netloc != self.headers.get("Host"))
                    or not self.token_ok())

        def refusal(self) -> bool:
            """refused(), and the 403 answered when it is."""
            if self.refused():
                self.reply(403, {"error": "forbidden"})
                return True
            return False

        def post_raw(self, route) -> None:
            """A POST whose body is a file (raw=True: /api/ocr/read), not JSON. Its whole body is read before any
            refusal (rule 8). A body over the route's cap (RAW_MAX_BODY, or its limit) is read and dropped up to twice the cap, then answered 413; past
            that, or without a Content-Length (chunked), the connection is closed after the answer."""
            cap, too_large = route.limit or (RAW_MAX_BODY, ocr_engine.TOO_LARGE)
            chunked = bool(self.headers.get("Transfer-Encoding"))
            try:
                length = -1 if chunked else int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            # Refused from the headers alone (Host, Origin, token): the body is still read (rule 8) but dropped, never
            # kept. Any web page can send one with fetch(no-cors), and tens of megabytes each piled up before the 403.
            refused = self.refused()
            keep = not refused and length <= cap
            parts, left = [], min(length, 2 * cap)
            while left > 0:
                piece = self.rfile.read(min(CHUNK, left))
                if not piece:
                    break
                left -= len(piece)
                if keep:
                    parts.append(piece)
            if length < 0 or length > cap:
                self.close_connection = True
            if refused:
                return self.reply(403, {"error": "forbidden"})
            if chunked:
                return self.reply(411, {"error": "Send the file with a Content-Length."})
            if length < 0:
                return self.reply(400, {"error": "Content-Length is not a number."})
            if length > cap:
                return self.reply(413, {"error": too_large})
            self.answer(route, parse_qs(address(self.path).query), b"".join(parts))

        def do_POST(self):
            route = ROUTES.get(("POST", address(self.path).path))
            if route is not None and route.raw:
                return self.post_raw(route)
            cap, too_large = route.limit if route is not None and route.limit else (MAX_BODY, "Request too large.")
            # Drain a bounded amount before refusing so Windows clients see the HTTP error.
            lengths = self.headers.get_all("Content-Length", [])
            chunked = "Transfer-Encoding" in self.headers
            try:
                value = lengths[0] if lengths else "0"
                length = int(value) if len(lengths) <= 1 and re.fullmatch(r"[0-9]+", value) else -1
            except ValueError:
                length = -1
            raw = self.rfile.read(min(length, cap * 2)) if length > 0 and not chunked else b""
            if chunked or length != len(raw) or length > cap:
                self.close_connection = True
            if self.refusal():
                return
            if chunked:
                return self.reply(411, {"error": "Send JSON with a Content-Length."})
            if length > cap:
                return self.reply(413, {"error": too_large})
            if length != len(raw):
                return self.reply(400, {"error": "Invalid or incomplete request body."})
            try:
                body = json.loads(raw or b"{}")
            except (ValueError, OSError):
                return self.reply(400, {"error": "bad request"})
            if not isinstance(body, dict):
                return self.reply(400, {"error": "bad request"})
            route = ROUTES.get(("POST", address(self.path).path))
            if route is None:
                return self.reply(404, {"error": "not found"})
            self.answer(route, parse_qs(address(self.path).query), body)      # ?stream=ID of the speech routes

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        """A client that went quiet (IDLE_TIMEOUT) or away is closed without a traceback in the terminal."""
        if isinstance(sys.exc_info()[1], (TimeoutError, ConnectionError)):
            return
        super().handle_error(request, client_address)

    def server_bind(self):
        # Reuse the address off Windows, as chat_server.port_in_use() does, so a port in TIME_WAIT after a quick restart
        # is not skipped. On Windows reuse would let another program share (and read) our port. The real socket layer
        # decides (sys.platform; a test persona fakes only platform.system()). Decided here, not at import, so a test
        # can pin it.
        self.allow_reuse_address = sys.platform != "win32"
        # Bind only: HTTPServer.server_bind also runs socket.getfqdn(), which can take seconds on macOS, per port tried.
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def _instance_path(port: int) -> Path:
    # Private profile directory, independent of any shared checkout or STATE_FILE.
    folder = Path.home() / ".local-ai-launchpad-instances"
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir() or (
            os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise PermissionError(f"Expected a private folder: {folder}")
    checkout = hashlib.sha256(os.fsencode(os.path.normcase(str(state.ROOT)))).hexdigest()
    return folder / f"{checkout}-{port}"


def _verified_instance(record: Path) -> tuple | None:
    """-> (port, launch secret) of the running page that the record names, once it has proved it knows the secret."""
    try:
        number, key = record.read_text(encoding="ascii").split()
        actual = int(number)
        if not 0 < actual < 65536 or not re.fullmatch("[0-9a-f]{64}", key):
            return None
    except (OSError, ValueError):
        return None
    challenge = secrets.token_hex(32)
    answer = chat_server.http_get(actual, "/api/instance?challenge=" + challenge, timeout=0.5, auth=False)
    expected = json.dumps(_proof(bytes.fromhex(key), actual, challenge)).encode()
    if answer and answer[0] == 200 and hmac.compare_digest(answer[2], expected):
        return actual, bytes.fromhex(key)
    return None


def serve(ms, port: int = 8765, open_browser: bool = True, initial_hash: str = "") -> int:
    """Reuse the same account's setup page for this checkout and requested port. Zero requests a fresh port."""
    if port == 0:
        return _serve(ms, port, open_browser, initial_hash, None)
    with ExitStack() as stack:
        try:
            record = _instance_path(port)
            owner = stack.enter_context(state._file_lock(record, transfer=True))
        except (OSError, RuntimeError) as exc:
            print(f"Could not lock the setup page. Check your home folder permissions: {exc}")
            return 1
        if owner:
            try:
                return _serve(ms, port, open_browser, initial_hash, record)
            finally:
                # Keep the lock inode stable. A leftover record after a crash is never enough to reuse a page.
                try:
                    record.unlink(missing_ok=True)
                except OSError as exc:
                    print(f"Could not remove the setup page record: {exc}")
        # The first launcher may still be detecting hardware or binding a fallback port.
        until = time.monotonic() + 15
        while time.monotonic() < until:
            found = _verified_instance(record)
            if found:
                actual, secret = found
                url = page_link(actual, make_code(secret, actual), initial_hash)
                print(f"  local-ai-launchpad setup page: {url}\n  Already running in another window. "
                      "The link works once.", flush=True)
                # The running page deletes the file when the browser has used it.
                opened = write_open_file(secret, actual, initial_hash) if open_browser else None
                if opened:
                    webbrowser.open(opened.as_uri())
                return 0
            time.sleep(0.2)
        print("Another setup launch is in progress but could not be verified. Try again shortly.")
        return 1


def _serve(ms, port, open_browser, initial_hash, record):
    app = App(ms)
    server = None
    for p in range(port, port + 20):
        try:
            server = Server(("127.0.0.1", p), make_handler(app))
            break
        except OSError:
            continue
    if server is None:
        print(f"Could not open a port between {port} and {port + 19}. Try --port N.")
        return 1
    app.follow.setup_port = server.server_address[1]
    app.launch_secret = secrets.token_bytes(32)
    if record is not None:
        try:
            hardware.write_atomic(record, f"{app.follow.setup_port} {app.launch_secret.hex()}", mode=0o600)
        except OSError as exc:
            server.server_close()
            app.close()
            print(f"Could not save the setup page address: {exc}")
            return 1
    actual = server.server_address[1]
    url = page_link(actual, make_code(app.launch_secret, actual), initial_hash)
    print(f"\n  local-ai-launchpad setup page: {url}\n  The link works once, on this computer. Press Ctrl+C to stop.\n",
          flush=True)
    print(f"  Guard (what the local AI does): http://127.0.0.1:{server.server_address[1]}/guard")
    print(f"  {guard.mode_choice(os.environ, state.get('guard_mode'))[1]}")
    print(f"  {getattr(app, 'trace_text', '')}\n")
    remove_old_open_files()
    opened = write_open_file(app.launch_secret, actual, initial_hash) if open_browser else None
    timer = threading.Timer(0.6, webbrowser.open, [opened.as_uri()]) if opened else None
    if timer:
        timer.start()

    def watch():
        while True:
            try:
                app.guard_tick()
            except Exception as e:                  # noqa: BLE001 - the guard must keep running, and say why it missed
                app.guard.record("warn", "guard", f"A guard check failed: {e}")
            time.sleep(GUARD_EVERY)
    threading.Thread(target=watch, daemon=True).start()
    restore = stop_on_signals()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for sig, old in restore:
            signal.signal(sig, old)
        if timer:
            timer.cancel()
        remove_port_open_files(actual)
        server.server_close()
        if hasattr(app, "close"):
            app.close()                 # stops the llama-server this page started, if any
    return 0


def stop_on_signals() -> list:
    """SIGTERM (`kill`, a shutdown), SIGHUP (closing the terminal, macOS and Linux) and SIGBREAK (Ctrl-Break, Windows)
    stop the page as Ctrl-C does, so the llama-server it started stops too (as guard_run.stop_on_signals does for
    `serve`). Without this the page ended and its llama-server kept running. -> [(signal, old handler)] to put back.
    Only the main thread may set handlers: from any other (a test) nothing is changed."""
    if threading.current_thread() is not threading.main_thread():
        return []

    def stop(*_):
        raise KeyboardInterrupt

    restore = []
    for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, name):
            sig = getattr(signal, name)
            if signal.getsignal(sig) is not signal.SIG_IGN:   # `nohup` ignores SIGHUP: keep it so
                restore.append((sig, signal.signal(sig, stop)))
    return restore
