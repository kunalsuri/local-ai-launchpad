"""local-ai-launchpad: the simple setup page (`model-setup --ui`).

A tiny web server for ONE page (ui/setup/index.html). The page asks what you want to do, shows the model
that fits your computer, and downloads and speed-tests it. All the real work is done by model_setup.py;
this file only exposes it over HTTP.

Python standard library only. Safe by construction:
  - listens on 127.0.0.1 only, and refuses requests whose Host header is not localhost (DNS rebinding)
  - changing things (download) needs a random per-run token that only the page itself is given
  - the browser never sends a repo or file name: it sends an id of a model this server offered earlier
  - serves one fixed file; no directory listing, no file paths from the browser
  - contacts nothing itself: Hugging Face traffic goes through model_setup.py, as in the command line
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import secrets
import shutil
import sys
import threading
import time
import webbrowser
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import chat_server
import clients
import code_folder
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
import local_models
import ocr_engine
import opencode_web
import router
import state

PAGE = Path(__file__).resolve().parent.parent / "ui" / "setup" / "index.html"
GUARD_PAGE = Path(__file__).resolve().parent.parent / "ui" / "guard" / "index.html"
BAROMETER_PAGE = Path(__file__).resolve().parent.parent / "ui" / "barometer" / "index.html"
OCR_PAGE = Path(__file__).resolve().parent.parent / "ui" / "ocr" / "index.html"
GUARD_EVERY = guard.EVERY                    # seconds between the guard's checks of the running llama-server
USES = ("chat", "coding", "translation", "fast")
SEARCH_FOR_USE = {"coding": "coder"}            # extra Hub search text per use
MAX_BODY = 4096
RAW_MAX_BODY = ocr_engine.MAX_BODY              # a file for a raw=True route (/api/ocr/read): the engine's own cap
RAW_DRAIN = 2 * RAW_MAX_BODY                    # an over-cap body up to this is read and dropped, so the 413 arrives
CHUNK = 64 * 1024                               # replies are written in pieces (rule 9)
LLAMA_RELEASES = "github.com/ggml-org/llama.cpp/releases"
MAX_IDS = 200                                    # models one delete request may name
DELETE_BLOCKS = {
    "download": "A download is running. Delete models when it has finished.",
    "compare": "A model comparison is running. Delete models when it has finished.",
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
# router (serve all models), compare, llama_install, vision (image support download), download (a model download),
# delete (delete or clean up files). Busy jobs: chat (any), router (a chat serving all models), install (llama.cpp
# being installed), compare, download (a model download, also while its speed is tested), vision, terminal (a download
# started in a terminal). App.why_busy(action) looks them up; tests/test_ui_server.py TestConflictMatrix enumerates it.
CONFLICTS = {
    "chat": {"install": "llama.cpp is being installed. Start the chat when the install has finished.",
             "compare": "A model comparison is running (My models). Start the chat when it has finished."},
    "router": {"install": "llama.cpp is being installed. Start when the install has finished.",
               "compare": "A model comparison is running (My models). Start when it has finished.",
               "chat": "A chat server is already running. Stop it first."},
    "compare": {"chat": "Stop the chat first: a comparison loads each model in turn and needs the memory.",
                "install": "llama.cpp is being installed. Compare when the install has finished.",
                "compare": "A comparison is already running."},
    "llama_install": {"chat": "Stop the chat first, and wait until it has stopped: llama-server cannot be replaced "
                              "while it is running.",
                      "compare": "A model comparison is running llama-server. Install when it has finished."},
    "vision": {"vision": "Image support is already downloading.",
               "download": "A model download is running. Add image support when it has finished."},
    "download": {"download": "Another download is running.", "vision": "Another download is running."},
    "delete": {"download": DELETE_BLOCKS["download"], "vision": DELETE_BLOCKS["download"],
               "terminal": DELETE_BLOCKS["download"], "compare": DELETE_BLOCKS["compare"],
               "router": DELETE_BLOCKS["router"]},
}


# Scripts run only with the per-response nonce (see page_with_nonce): no inline handlers, no eval, nothing injected
# can run. style-src keeps 'unsafe-inline' on purpose: the pages use inline style="" attributes and CSS cannot run
# code here, so the risk is lower; the cost of removing them is not worth it.
CSP_TEMPLATE = ("default-src 'none'; script-src {script}; style-src 'unsafe-inline'; "
                "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
CSP = CSP_TEMPLATE.format(script="'none'")             # answers that are not pages run no script at all


def page_with_nonce(path: Path) -> tuple[bytes, str]:
    """-> (the page with a fresh nonce on its <script> tags, the CSP that allows exactly those scripts)."""
    nonce = secrets.token_urlsafe(18)
    html = re.sub(rb"<script(?=[\s>])", f'<script nonce="{nonce}"'.encode(), path.read_bytes())
    return html, CSP_TEMPLATE.format(script=f"'nonce-{nonce}'")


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

# What the page says next to OpenCode's browser link (plain words, in this order).
CODE_WEB_NOTES = [
    "The link works once and expires in 5 minutes. Open it in this browser: that is what signs this browser in.",
    "In the browser OpenCode can open any folder on this computer. Open your project's folder, the one with "
    "opencode.json: the local model appears only there.",
    "With the settings this page gives it, OpenCode asks before it edits a file or runs a command.",
    "OpenCode keeps running in the background after you close the tab, and this browser stays signed in to it, until "
    "you press \"Stop OpenCode's background service\" or run `opencode service stop`.",
]


class App:
    """Everything the page can ask for. `ms` is the model_setup module (passed in, so there is one copy of it)."""

    def __init__(self, ms, probe=None):
        self.ms = ms
        self.probe = probe or detect_tools.Probe()          # tests pass a fake computer
        self.code_home = Path.home()                        # the Code tile's folder rules (code_folder.py); tests move them
        self.code_root = detect_tools.ROOT
        self.now = live_stats.Sampler()                     # the Guard page's "This computer now" card
        self.token = secrets.token_urlsafe(24)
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
        self._described = {}                    # (path, mtime, size) -> gguf.describe: see _describe
        self._projectors = {}                   # repo -> (projector file, size) or (None, why): see _projector_offer
        self._router_preset = None              # router_preset's override (tests); None = the project's file
        # "Start the Model": the one llama-server this page runs. It follows self.probe, which tests replace.
        self.chat = chat_server.ChatServer(
            find_server=lambda: [p] if (p := ms.find_llama_server()) else [],
            system=lambda: self.probe.system, which=lambda name: self.probe.which(name),
            run=lambda args, timeout=20: self.probe.run(args, timeout),
            gpu_usable=lambda: self.hw.gpu_usable)
        # The OCR page's engine: started with the engine's own Python, reached only through /api/ocr/read.
        self.ocr = ocr_engine.OcrEngine(system=lambda: self.probe.system)
        # Installing llama.cpp: into the project's bin/ (Windows, Linux) or with Homebrew (macOS, if found).
        self.bin_dir = detect_tools.ROOT / "bin"
        self.llama_version = llama_install.server_version       # `llama-server --version`: does the copy found run?
        self._version_cache = None      # (key, result) of the last `--version` run: see _server_version
        self.installer = self.make_installer()
        # Starting a chat and installing llama.cpp exclude each other: an install replaces the files a chat runs.
        self.run_lock = threading.Lock()
        # The guard (guard.py): watches the llama-server this page runs, and puts an audit address in front of it.
        # the page's choice outlives a restart; else LP_GUARD_MODE (guard.mode_choice says which, serve() prints it)
        mode, _ = guard.mode_choice(os.environ, state.get("guard_mode"))
        self.guard = guard.Guard(guard.log_path(), system=lambda: self.probe.system,
                                 which=lambda name: self.probe.which(name),
                                 run=lambda args, timeout=20: self.probe.run(args, timeout),
                                 mode=mode)
        self.follow = guard.Follow(self.guard)               # the chat server's llama-server: its audit address and pid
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
        if kind == "download":
            return self.model_dl.is_in(("downloading", "testing"))
        if kind == "vision":
            return self.vision_dl.is_in(("downloading",))
        return state.get("dl_active") == "1"                # terminal: a download started outside this page

    def why_busy(self, action: str, skip=(), only=None) -> str:
        """The 409 message of the first job that stops `action` right now (CONFLICTS), or "". `skip` leaves those jobs
        out and `only` looks at just those: for an action that asks something else between its checks."""
        for kind, message in CONFLICTS[action].items():
            if kind not in skip and (only is None or kind in only) and self._is_busy(kind):
                return message
        return ""

    def make_installer(self, **kw):
        args = dict(bin_dir=lambda: self.bin_dir, system=lambda: self.probe.system, machine=lambda: self.probe.machine,
                    gpu_kind=self._install_gpu_kind, cuda_max=lambda: getattr(self.hw, "cuda_version", ""),
                    find=lambda: self.ms.find_llama_server(),
                    which=lambda name: self.probe.which(name), version=lambda argv: self.llama_version(argv),
                    on_done=self._after_install)
        args.update(kw)
        return llama_install.Installer(**args)

    def _install_gpu_kind(self) -> str:
        """Which build to install: an AMD / Intel Arc card (hw.other_gpu) wants the Vulkan build, like a GPU set by
        hand. hw.gpu_kind itself is left alone, so recommendations do not change."""
        kind = self.hw.gpu_kind
        return "gpu" if kind == "none" and getattr(self.hw, "other_gpu", "") else kind

    def _after_install(self) -> None:
        """A new llama.cpp build may use the GPU where the old one could not: detect again, so picks follow."""
        self._version_cache = None      # a fresh install is always asked again, even if the file identity matched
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
        with self.run_lock:
            why = self.why_busy("llama_install")
            if why:
                return 409, {"error": why}
            if not self.llama_info()["need"]:                  # nothing missing: only a newer release is a reason
                update = self.llama_info(check_update=True)["update"]
                if not (update["status"] == "update" and update["how"] == "download"):
                    return 409, {"error": "A working llama-server that can use this computer is already installed, "
                                          "and there is no newer release this page can install over it."}
            return self.installer.start(variant)

    def close(self) -> None:
        """The page server is stopping: stop the chat, the OCR engine and the external apps it started (and nothing
        else), and the guard's address."""
        self.apps.close()
        self.chat.stop()
        self.ocr.stop()
        self.guard_tick()

    # --- the OCR page (ocr_engine.py): its engine is a child of this server; files reach it only through here ---
    def ocr_status(self) -> tuple:
        return 200, self.ocr.status()

    def ocr_start(self) -> tuple:
        return self.ocr.start()

    def ocr_stop(self) -> tuple:
        return 200, self.ocr.stop()

    def ocr_read(self, data: bytes) -> tuple:
        return self.ocr.read(data)

    # --- the guard (guard.py) ---------------------------------------------------------------------------------
    def guard_tick(self) -> None:
        """One round of the guard: follow the chat server (a new one is watched and gets an audit address; a stopped
        one closes it), then check its network connections. serve() runs this every GUARD_EVERY seconds."""
        with self.guard_lock:
            c = self.chat.status()
            pid = c.get("pid") if c.get("state") in CHAT_BUSY else None
            port = c.get("port") or 0
            self.follow.tick(pid, port, c.get("model") or "", c.get("model_path") or "", self.chat.api_key,
                             listen=port + 1 if 0 < port < 65535 else 0)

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
        if c.get("state") == "running" and self.chat.api_key:
            if self.guard_proxy is None or self.guard_pid != c.get("pid"):     # not yet, or a previous run's
                self.guard_tick()
            if self.guard_proxy is not None:
                c["url"] = f"http://127.0.0.1:{self.guard_proxy.port}/"
            else:                                       # the direct address needs the hidden key: do not offer it
                c["url"], c["guard_error"] = None, NO_GUARD_ADDRESS
        c["pages"] = self._chat_pages(c)
        return c

    def _chat_pages(self, c: dict) -> list:
        """What to do with the running model, each on the guarded address: llama.cpp's own chat, then this project's
        pages the guarded address serves (guard.AuditProxy.pages). None while nothing runs or there is no address."""
        proxy = self.guard_proxy
        if c.get("state") != "running" or not c.get("url") or proxy is None:
            return []
        base = f"http://127.0.0.1:{proxy.port}/"
        pages = [{"id": "chat", "url": base}]
        return pages + [{"id": name, "url": f"{base}{name}/"} for name in guard.PAGE_NAMES if name in proxy.pages]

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
                "elsewhere": self.guard.elsewhere(),       # models started in a terminal write to the same log
                "facts": guard.FACTS, "log_check": {"ok": ok, "lines": lines, "why": why, "limit": guard.LOG_LIMIT,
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

    # --- read-only answers ------------------------------------------------------------------------
    def state(self) -> dict:
        ms, hw = self.ms, self.hw
        gpu = hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable
        llama = self.llama_info()
        return {
            "token": self.token,
            "ram_gb": hardware.gb(hw.ram_mb),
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
        """An offered, fully downloaded model -> (path of its first part, title), or (http status, error body)."""
        offer = self.offered.get(mid) if isinstance(mid, str) else None
        if not offer:
            return None, (404, {"error": "Unknown model. Reload the page."})
        paths = [downloads.local_path(offer["repo"], f, size) for f, size in offer["files"]]
        if not all(have for _, have in paths):
            return None, (409, {"error": f"{offer['title']} is not downloaded yet. Get it first."})
        return (paths[0][0], offer["title"]), None

    # --- settings presets (chat_server.PRESETS) and the memory each needs (gguf.py) -----------------------------
    def _gpu(self) -> bool:
        hw = self.hw
        return (hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable) or hw.gpu_kind == "apple"

    def _describe(self, path: Path) -> dict:
        """The model's header (gguf.describe), remembered while the file is unchanged."""
        try:
            st = Path(path).stat()
            key = (str(path), st.st_mtime_ns, st.st_size)
        except OSError:
            return gguf.describe(path)
        if key not in self._described:
            self._described[key] = gguf.describe(path)
        return self._described[key]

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
        if not proj:
            offer, why = self._projector_offer(self.offered[mid]["repo"])
            out["available"] = {"file": offer[0], "size": offer[1]} if offer else None
            out["why"] = why
        return 200, out

    def vision_get(self, body: dict) -> tuple:
        mid = body.get("id")
        found, refused = self._chat_model(mid)
        if refused:
            return refused
        repo = self.offered[mid]["repo"]
        offer, why = self._projector_offer(repo)
        if not offer:
            return 409, {"error": why}
        with self.lock:
            why = self.why_busy("vision")       # one download at a time: they share the connection and the disk
            if why:
                return 409, {"error": why}
            self.vision_dl.replace({"state": "downloading", "done": 0, "total": offer[1], "file": offer[0]})

        def run():
            def progress(done, _file):
                self.vision_dl.set(done=done)
            try:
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
                    saved = self.ms.load_profile(Path(found[0]).name)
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

    def _client_target(self):
        """-> (port, model names, guarded port) of the running llama-server, or an {"error"} dict saying why not."""
        c = self.chat.status()
        if c.get("state") != "running":
            return {"error": "Start a chat (or All my models) first: other programs connect to the running llama-server."}
        names = c.get("router") or [Path(c.get("model_path") or "local").stem]
        if c.get("pid") != self.guard_pid:  # running before the watch thread's next round: guard it now
            self.guard_tick()
        guarded = self.guard_proxy.port if self.guard_proxy is not None else 0
        if not guarded and self.chat.api_key:
            return {"error": NO_GUARD_ADDRESS}
        return c["port"], names, guarded

    def clients(self) -> dict:
        """What to type into other programs to use the running llama-server (clients.py)."""
        target = self._client_target()
        if isinstance(target, dict):
            return target
        port, names, guarded = target
        return {"clients": clients.snippets(port, names, self.probe.system, self.probe.which, guarded=guarded)}

    def code(self) -> dict:
        """The Code tile: is OpenCode installed (detect_tools, never run), how to install or start it, and its
        opencode.json for the running model (clients.coding)."""
        target = self._client_target()
        if isinstance(target, dict):
            return target
        port, names, guarded = target
        found = detect_tools.check_tool(detect_tools.spec_opencode(self.probe), self.probe, want_version=False)
        out = clients.coding(port, names, self.probe.system, self.probe.which, found, guarded=guarded)
        program, looked = code_folder.terminal_program(self.probe.system, self.probe.which)
        out["terminal"] = {"program": program, "looked": looked}
        out["example_folder"] = code_folder.example_folder(self.probe.system)
        return out

    def _code_plan(self):
        """-> (the code() answer, "") or (None, a refusal (status, body)): what the two folder actions start from. The
        file text and the start command are rebuilt here, never taken from the request."""
        out = self.code()
        if "error" in out:
            return None, (409, out)
        return out, ""

    def code_save(self, body: dict) -> tuple:
        """Save opencode.json into the folder the user typed (code_folder.save_config: never overwrites)."""
        out, refusal = self._code_plan()
        if out is None:
            return refusal
        r = code_folder.save_config(body.get("folder"), out["config"], str(self.code_home), str(self.code_root))
        return (200, r) if r.get("ok") else (400, r)

    def code_terminal(self, body: dict) -> tuple:
        """Open a terminal in that folder and start OpenCode there (code_folder.open_terminal)."""
        out, refusal = self._code_plan()
        if out is None:
            return refusal
        if not out["opencode"]["installed"]:
            return 409, {"error": "OpenCode was not found on this computer, so there is nothing to start. Install it "
                                  "first, then press Check again."}
        if not out["terminal"]["program"]:
            return 409, {"error": "No terminal program was found to open (looked for: "
                                  + ", ".join(out["terminal"]["looked"]) + "). Open a terminal yourself, go to your "
                                  "project's folder and run the command shown on this page."}
        r = code_folder.open_terminal(self.probe.system, body.get("folder"), out["start"], self.probe.which,
                                      str(self.code_home), str(self.code_root))
        return (200, r) if r.get("ok") else (400, r)

    def _opencode_path(self) -> tuple:
        """-> (path of the OpenCode that was found, "") or ("", a refusal (status, body)). Needs a running model."""
        out, refusal = self._code_plan()
        if out is None:
            return "", refusal
        if not out["opencode"]["installed"] or not out["opencode"]["path"]:
            return "", (409, {"error": "OpenCode was not found on this computer, so there is nothing to start. Install "
                                       "it first, then press Check again."})
        return out["opencode"]["path"], ""

    def code_web(self) -> tuple:
        """Open OpenCode 2 in the browser: its one-time sign-in link (opencode_web.pair). The link is a credential: it
        is answered to this token POST only, never by a GET, and never logged. OpenCode 1's web mode has no password,
        so it is refused."""
        path, refusal = self._opencode_path()
        if refusal:
            return refusal
        major, text = opencode_web.major_version(path, opencode_web.run_program)
        if major != 2:
            if major == 1:
                return 409, {"error": f"This is OpenCode 1 ({text}). Its browser mode has no password unless you set "
                                      "one yourself, so anyone on this computer could use it. OpenCode 2 has a "
                                      "password-protected browser mode: install OpenCode 2 to use it. In the terminal "
                                      "OpenCode 1 works as shown above."}
            return 409, {"error": "The version of OpenCode could not be read, so its browser mode was not started"
                                  + (f" (it said: {text})." if text else ".")}
        r = opencode_web.pair(path, opencode_web.run_program, opencode_web.environment(os.environ))
        if "url" not in r:
            return 502, r
        return 200, {"url": r["url"], "notes": CODE_WEB_NOTES}

    def code_web_stop(self) -> tuple:
        """Stop OpenCode's background service (opencode_web.stop)."""
        path, refusal = self._opencode_path()
        if refusal:
            return refusal
        r = opencode_web.stop(path, opencode_web.run_program, opencode_web.environment(os.environ))
        return (200, r) if r.get("ok") else (502, r)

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
        if preset is not None and preset not in chat_server.PRESETS:
            return 400, {"error": "Unknown setting. Reload the page."}
        if ctx is not None and (type(ctx) is not int or not chat_server.CTX_MIN <= ctx <= chat_server.CTX_MAX):
            return 400, {"error": f"The context length must be a whole number from {chat_server.CTX_MIN} to "
                                  f"{chat_server.CTX_MAX}."}
        spec, think = body.get("spec", False), body.get("think", "default")
        if type(spec) is not bool or not isinstance(think, str) or think not in chat_server.THINK_ARGS:
            return 400, {"error": "Unknown setting. Reload the page."}
        with self.run_lock:
            why = self.why_busy("chat")
            if why:
                return 409, {"error": why}
            found, refused = self._chat_model(body.get("id"))
            if refused:
                return refused
            used, args, why = self._settings_for(found[0], preset, ctx, spec, think)
            if why:
                return 409, {"error": why}
            code, out = self.chat.start(found[0], found[1], port, args)
            if code == 202:                                  # remembered for next time, and for the serve scripts
                try:
                    self.ms.save_profile(Path(found[0]).name, used, ctx, spec, think)
                except OSError:
                    pass
            return code, out

    # --- My models: the models folder, and deleting from it (local_models.py) ---------------------------------
    def local_models(self) -> dict:
        d = self.ms.models_dir()
        rows = []
        for e in local_models.scan(d):
            row = dict(e, header_error="")
            if e["kind"] == "model":
                info = self._describe(d / e["files"][0])
                if info.get("error"):
                    row["header_error"] = info["error"]
                else:
                    s = info["shape"]
                    row.update(arch=s["arch"], layers=s["n_layer"], train_ctx=s["train_ctx"], name=info.get("name", ""))
            rows.append(row)
        try:
            free = shutil.disk_usage(d if d.is_dir() else d.parent).free
        except OSError:
            free = 0
        return {"dir": str(d), "models": rows, "total": sum(r["size"] for r in rows), "free": free}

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
            out = local_models.delete_many(d, [mid])
        error = out["errors"].get(mid, "")
        if error and not out["removed"]:
            return 409, {"error": error}
        return 200, dict(self.local_models(), removed=out["removed"], error=error, freed=out["freed"])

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
            out = local_models.delete_many(d, [i["id"] for i in plan["items"] if i["id"] not in blocked])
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
            out = local_models.delete_many(d, [i["id"] for i in plan["items"] if i["id"] not in blocked])
        errors = {**blocked, **out["errors"]}
        return 200, dict(self.local_models(), removed=out["removed"], freed=out["freed"], errors=errors)

    # --- All my models at one address: llama-server's router mode (router.py) ---------------------------------
    @property
    def router_preset(self) -> Path:
        return self._router_preset or detect_tools.ROOT / router.PRESET_NAME

    @router_preset.setter
    def router_preset(self, path) -> None:
        self._router_preset = Path(path)

    def _router_plan(self) -> dict:
        flags = self.chat.help_flags()
        rows = router.entries(self.ms.models_dir())
        out = {"available": False, "why": "", "models": [r["name"] for r in rows], "rows": rows}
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
        out = {k: plan[k] for k in ("available", "why", "models")}
        if plan["available"]:
            out.update(idle_seconds=plan["idle_seconds"], idle_why=plan["idle_why"])
        if plan["available"]:
            out["cmd"] = self.chat.shown(self.chat.command(None, settings=plan["args"])[0])
            out["url"] = f"http://127.0.0.1:{self.chat.port()}/v1"
        return out

    def router_start(self) -> tuple:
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
            code, body = self.chat.start(None, f"All my models ({len(plan['rows'])})", None, plan["args"], ready="/models")
            if code == 202:
                self.chat._set(router=plan["models"])
                self.chat.log.append(f"launchpad: idle sleep after {plan['idle_seconds']} s ({router.SLEEP_FLAG} "
                                     f"{plan['idle_seconds']})" if plan["idle_seconds"] else f"launchpad: {plan['idle_why']}")
                body = self.chat.status()
            return code, body

    # --- Compare models (compare.py): the same prompts on 2-3 models, one in memory at a time ------------------
    def _comparing(self) -> bool:
        return self.compare is not None and self.compare.status()["state"] == "running"

    def compare_status(self) -> dict:
        return self.compare.status() if self.compare is not None else {"state": "idle", "models": [], "prompts": []}

    def compare_start(self, body: dict):
        ids = body.get("ids")
        d = self.ms.models_dir()
        models = {e["id"]: e for e in local_models.scan(d) if e["kind"] == "model"}
        if (not isinstance(ids, list) or not 2 <= len(ids) <= 3 or len(set(map(str, ids))) != len(ids)
                or not all(isinstance(i, str) and i in models for i in ids)):
            return 400, {"error": "Pick two or three different models from the models folder."}
        with self.run_lock:
            why = self.why_busy("compare")
            if why:
                return 409, {"error": why}
            flags = self.chat.help_flags()
            self.compare = compare.Comparison(
                [(d / i, i) for i in ids], find_server=self.chat.find_server, system=lambda: self.probe.system,
                settings=["-c", "4096"] if "--ctx-size" in flags else [])
            out = self.compare.start()
        return (409, out) if out.get("error") else (202, out)

    def compare_stop(self) -> dict:
        return self.compare.stop() if self.compare is not None else self.compare_status()

    def tools(self, ids=None, verbose: bool = False) -> dict:
        """Which of Ollama / llama.cpp / LM Studio / Unsloth are installed: detect_tools.py, plus next-step hints."""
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
        offer = self.offered[mid] = {"repo": m["repo"], "files": files, "size": int(m["size"]),
                                     "name": m.get("name") or stem, "title": title}
        tps = int(m["tps"])
        return {"id": mid, "title": title, "repo": m["repo"], "quant": quant, "size": int(m["size"]),
                "size_h": ms.human_size(int(m["size"])), "tps": tps,
                "verdict": "tight" if m.get("mode") == "tight" else ms.verdict(tps),
                "where": m.get("mode", "cpu"), "gpu_share": m.get("gpu_share", 0), "note": m.get("note", ""),
                "have": all(downloads.local_path(m["repo"], f, sz)[1] for f, sz in files),
                "need_mb": m.get("need_mb"), "memory_from": m.get("memory_from", "estimate"),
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
            url = offer.get("download_url") or hub.hf_resolve_url(repo, f)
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
        dl_url = m.get("download_url") or hub.hf_resolve_url(repo, fname)
        mid = f"{repo}|{fname}"
        offer = self.offered[mid] = {"repo": repo, "file": fname, "files": files, "size": size, "name": name,
                                     "title": m.get("title") or name, "download_url": dl_url}
        m.update(id=mid, file=fname, files=files, download_url=dl_url, commands=self.download_commands(offer))

    def recommend(self, use: str) -> dict:
        """The best catalog models for this machine (instant, no network)."""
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
        ms = self.ms
        st = state.all()                                 # one read of the state file per poll, not seven

        def as_int(key):                                    # the same rule as state.get_int
            try:
                return int(st.get(key, ""))
            except ValueError:
                return 0
        if st.get("dl_active", "") == "1":
            repo, file, total = st.get("dl_repo", ""), st.get("dl_file", ""), as_int("dl_total")
            return {
                "state": st.get("dl_state", "") or "downloading",
                "title": st.get("dl_title", "") or repo or "Terminal Download",
                "done": as_int("dl_done"),
                "total": total,
                "source": "terminal",
                "repo": repo,
                "file": file,
                "commands": self.download_commands({"repo": repo, "files": [(file, total)]}) if repo and file else [],
            }
        return self.model_dl.snapshot()

    def _set(self, **kw) -> None:
        self.model_dl.set(**kw)

    def start_install(self, mid: str):
        """-> (http status, body). Starts a background download of an offered model."""
        offer = self.offered.get(mid)
        if not offer:
            return 404, {"error": "Unknown model. Reload the page."}
        with self.lock:
            why = self.why_busy("download")
            if why:
                return 409, {"error": why}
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
        ms = self.ms
        try:
            total_size = offer.get("size") or sum(sz for _, sz in offer.get("files", []))
            sys.stderr.write(f"\n[LAUNCHPAD] Starting download: {offer['repo']}\n")
            sys.stderr.write(f"[LAUNCHPAD] Total payload: {ms.human_size(total_size)}\n")
            sys.stderr.flush()

            def on_progress(cur, fn):
                self._set(done=cur)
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
                                track={"dl_title": offer["title"], "dl_file": offer.get("file", ""), "dl_total": total_size})
            if got.error == "cancelled":                        # stopped on purpose: the .part file stays, so it resumes
                sys.stderr.write("\n[LAUNCHPAD] Download stopped. The part that arrived is kept; start it again to continue.\n")
                sys.stderr.flush()
                self._set(state="cancelled")
                return
            if got.error:
                if got.error not in ("hub-unreachable", "no-checksum"):     # refused before the first byte: nothing to resume
                    resume = self.download_commands(offer)[0]["cmd"]
                    sys.stderr.write(f"\n[LAUNCHPAD] Download stopped. It keeps what it has; to continue, run:\n  {resume}\n")
                    sys.stderr.flush()
                self._set(state="error", error=download_error(got), file=got.file,
                          repo=offer["repo"])
                return
            paths = got.paths

            sys.stderr.write("\n[LAUNCHPAD] Download complete! Running speed test with llama-bench...\n")
            sys.stderr.flush()
            ms.record_installed(offer["name"], offer["repo"], offer["size"])
            self._set(state="testing")
            state.update({"dl_state": "testing"})
            rc = ms.check_model_speed(paths[0], offer["size"], self.hw)
            tps = state.get_int("measured_tps") if rc == 0 else 0
            state.update({"dl_active": "0", "dl_state": "done"})
            cmd = serve_cmd(self.probe.system)
            sys.stderr.write(
                f"[LAUNCHPAD] Ready! Speed: ~{tps} tokens/s. Start server with: {cmd}\n\n"
            )
            sys.stderr.flush()
            try:                                            # why a slow run was slow (model_setup.diagnose_speed)
                notes = json.loads(state.get("speed_notes") or "[]") if rc == 0 else []
            except ValueError:
                notes = []
            self._set(state="done", bench="ok" if rc == 0 else "skipped" if rc == 2 else "failed", tps=tps,
                      speed_notes=notes if isinstance(notes, list) else [])
        except Exception as e:                              # noqa: BLE001 - show the user something, never crash the page
            state.update({"dl_active": "0", "dl_state": "error"})
            sys.stderr.write(f"\n[LAUNCHPAD] Error during download: {e}\n")
            sys.stderr.flush()
            self._set(state="error", error=f"Something went wrong: {e}")


Route = namedtuple("Route", "fn token effects raw", defaults=(False, False))
Route.__doc__ = """One URL the setup server answers.

fn(app, q, body) returns (status, object) for JSON, or a Raw for a page or a download. q is the parsed query,
body the parsed JSON object (empty for a GET), or, for a POST marked raw=True, the request's bytes as they came
(a file, up to RAW_MAX_BODY: see Handler.post_raw).
token is required, on purpose, with no default: True = X-LP-Token must match, False = open, or a function of the
query that says so, for a route that is open until a query asks for the expensive form (/api/guard?full=1).
effects marks a GET that asks the network or writes a cache: it must not be open, because a web page can fire a GET
with <img src>. Every POST needs the token and says so with token=True; tests/test_harness.py checks both."""
Raw = namedtuple("Raw", "body ctype csp extra", defaults=(CSP, None))      # a reply that is not JSON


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


def _barometer(app, q, body):
    import barometer                    # only reads the saved snapshot: opening the page asks Hugging Face for nothing
    return 200, app.barometer_view()


def _guard_export(app, q, body):
    # No token, like /api/guard, which shows the same events: a page on another site can read
    # neither (the Host check refuses a rebound name, there is no CORS, and the CSP blocks it).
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


# Every route, once. GETs that ask the network or write caches need the page token (which only a script that read
# /api/state has), like a POST; the rest of the guards (Host, Origin, body size) are applied once in the handler.
ROUTES = {
    ("GET", "/"): Route(_page(PAGE, "setup"), token=False),
    ("GET", "/guard"): Route(_page(GUARD_PAGE, "guard"), token=False),
    ("GET", "/barometer"): Route(_page(BAROMETER_PAGE, "barometer"), token=False),
    ("GET", "/ocr"): Route(_page(OCR_PAGE, "ocr"), token=False),
    ("GET", "/api/ocr"): Route(lambda app, q, body: app.ocr_status(), token=False),
    ("GET", "/api/barometer"): Route(_barometer, token=False),
    ("GET", "/api/now"): Route(lambda app, q, body: (200, app.now_status()), token=False),
    ("GET", "/api/guard"): Route(lambda app, q, body: (200, app.guard_status(full=_flag(q, "full"))),
                                 token=lambda q: _flag(q, "full"), effects=True),
    ("GET", "/api/guard/export"): Route(_guard_export, token=False),
    ("GET", "/api/models/plan"): Route(
        lambda app, q, body: app.models_plan([i for i in ",".join(q.get("ids") or []).split(",") if i]), token=False),
    ("GET", "/api/state"): Route(lambda app, q, body: (200, app.state()), token=False),
    ("GET", "/api/recommend"): Route(lambda app, q, body: (200, app.recommend(_use(q))), token=False),
    ("GET", "/api/more"): Route(lambda app, q, body: (200, app.more(_use(q), _flag(q, "all"))),
                                token=True, effects=True),
    ("GET", "/api/progress"): Route(lambda app, q, body: (200, app.snapshot()), token=False),
    ("GET", "/api/chat"): Route(_chat_status, token=False),
    ("GET", "/api/llama"): Route(lambda app, q, body: (200, app.llama_info(check_update=True)),
                                 token=True, effects=True),
    ("GET", "/api/models"): Route(lambda app, q, body: (200, app.local_models()), token=False),
    ("GET", "/api/compare"): Route(lambda app, q, body: (200, app.compare_status()), token=False),
    ("GET", "/api/router"): Route(lambda app, q, body: (200, app.router_info()), token=False),
    ("GET", "/api/clients"): Route(lambda app, q, body: (200, app.clients()), token=False),
    ("GET", "/api/code"): Route(lambda app, q, body: (200, app.code()), token=False),
    ("POST", "/api/code/save"): Route(lambda app, q, body: app.code_save(body), token=True),
    ("POST", "/api/code/terminal"): Route(lambda app, q, body: app.code_terminal(body), token=True),
    ("POST", "/api/code/web"): Route(lambda app, q, body: app.code_web(), token=True),
    ("POST", "/api/code/web/stop"): Route(lambda app, q, body: app.code_web_stop(), token=True),
    ("GET", "/api/vision"): Route(lambda app, q, body: app.vision((q.get("id") or [None])[0]),
                                  token=True, effects=True),
    ("GET", "/api/tools"): Route(_tools, token=False),

    ("GET", "/api/apps"): Route(lambda app, q, body: (200, app.apps_status()), token=False),
    ("POST", "/api/apps/install"): Route(lambda app, q, body: app.apps.install(body.get("name")), token=True),
    ("POST", "/api/apps/start"): Route(lambda app, q, body: app.apps_start(body), token=True),
    ("POST", "/api/apps/stop"): Route(lambda app, q, body: app.apps.stop(body.get("name")), token=True),
    # The app's sign-in password: only with the token (GET /api/apps, open, never carries it).
    ("POST", "/api/apps/credentials"): Route(lambda app, q, body: app.apps.credentials(body.get("name")), token=True),
    ("POST", "/api/install"): Route(_install, token=True),
    ("POST", "/api/chat/start"): Route(lambda app, q, body: app.chat_start(body), token=True),
    ("POST", "/api/chat/stop"): Route(lambda app, q, body: (200, app.chat.stop()), token=True),
    ("POST", "/api/guard/check"): Route(_guard_check, token=True),
    ("POST", "/api/guard/mode"): Route(lambda app, q, body: app.guard_set_mode(body), token=True),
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
    ("POST", "/api/ocr/read"): Route(lambda app, q, body: app.ocr_read(body), token=True, raw=True),
}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "launchpad-ui"

        def log_message(self, *_args):                      # keep the terminal quiet
            pass

        # --- guards ---
        def host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)
            return host[0] in ("127.0.0.1", "localhost") and (len(host) == 2 and host[1] == str(self.server.server_address[1]))

        def token_ok(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-LP-Token") or "", app.token)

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
                return self.send(200, out.body, out.ctype, out.csp, out.extra)
            self.reply(*out)

        # --- routes: one table (ROUTES), the guards applied once ---
        def do_GET(self):
            if not self.host_ok():
                return self.reply(403, {"error": "forbidden"})
            url = urlparse(self.path)
            q = parse_qs(url.query)
            route = ROUTES.get(("GET", url.path))
            if route is None:
                return self.reply(404, {"error": "not found"})
            need = route.token(q) if callable(route.token) else route.token
            if need and not self.token_ok():
                return self.reply(403, {"error": "forbidden"})
            self.answer(route, q, {})

        def refusal(self) -> bool:
            """Host, Origin and token, the checks every POST passes; True when one failed (and was answered)."""
            if not self.host_ok():
                self.reply(403, {"error": "forbidden"})
                return True
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                self.reply(403, {"error": "forbidden"})
                return True
            if not self.token_ok():
                self.reply(403, {"error": "forbidden"})
                return True
            return False

        def post_raw(self, route) -> None:
            """A POST whose body is a file (raw=True: /api/ocr/read), not JSON. Its whole body is read before any
            refusal (rule 8). A body over RAW_MAX_BODY is read and dropped up to RAW_DRAIN, then answered 413; past
            that, or without a Content-Length (chunked), the connection is closed after the answer."""
            chunked = bool(self.headers.get("Transfer-Encoding"))
            try:
                length = -1 if chunked else int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            parts, left = [], min(length, RAW_DRAIN)
            while left > 0:
                piece = self.rfile.read(min(CHUNK, left))
                if not piece:
                    break
                left -= len(piece)
                if length <= RAW_MAX_BODY:
                    parts.append(piece)
            if length < 0 or length > RAW_MAX_BODY:
                self.close_connection = True
            if self.refusal():
                return
            if chunked:
                return self.reply(411, {"error": "Send the file with a Content-Length."})
            if length < 0:
                return self.reply(400, {"error": "Content-Length is not a number."})
            if length > RAW_MAX_BODY:
                return self.reply(413, {"error": ocr_engine.TOO_LARGE})
            self.answer(route, {}, b"".join(parts))

        def do_POST(self):
            route = ROUTES.get(("POST", urlparse(self.path).path))
            if route is not None and route.raw:
                return self.post_raw(route)
            # Read the body first, even if we are about to refuse the request: answering without reading it
            # makes the client's connection reset (WinError 10054) instead of showing our 403.
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            raw = self.rfile.read(length) if 0 < length <= MAX_BODY else b""
            if length < 0 or length > MAX_BODY:
                self.close_connection = True                # the unread rest of a huge body is not worth draining
            if not self.host_ok():
                return self.reply(403, {"error": "forbidden"})
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return self.reply(403, {"error": "forbidden"})
            if not self.token_ok():                         # every POST, even to a path that does not exist
                return self.reply(403, {"error": "forbidden"})
            try:
                body = json.loads(raw or b"{}")
            except (ValueError, OSError):
                return self.reply(400, {"error": "bad request"})
            if not isinstance(body, dict):
                return self.reply(400, {"error": "bad request"})
            route = ROUTES.get(("POST", urlparse(self.path).path))
            if route is None:
                return self.reply(404, {"error": "not found"})
            self.answer(route, {}, body)

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        # Reuse the address off Windows, as chat_server.port_in_use() does, so a port in TIME_WAIT after a quick restart
        # is not skipped. On Windows reuse would let another program share (and read) our port. The real socket layer
        # decides (sys.platform; a test persona fakes only platform.system()). Decided here, not at import, so a test
        # can pin it.
        self.allow_reuse_address = sys.platform != "win32"
        # Bind only: HTTPServer.server_bind also runs socket.getfqdn(), which can take seconds on macOS, per port tried.
        super(HTTPServer, self).server_bind()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def serve(ms, port: int = 8765, open_browser: bool = True, initial_hash: str = "") -> int:
    """Run the page until Ctrl+C. Uses the first free port from `port` upward."""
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
    target = f"{initial_hash}" if initial_hash else ""
    url = f"http://127.0.0.1:{server.server_address[1]}/{target}"
    print(f"\n  local-ai-launchpad setup page: {url}\n  Only this computer can open it. Press Ctrl+C to stop.\n")
    print(f"  Guard (what the local AI does): http://127.0.0.1:{server.server_address[1]}/guard")
    print(f"  {guard.mode_choice(os.environ, state.get('guard_mode'))[1]}\n")
    if open_browser:
        threading.Timer(0.6, webbrowser.open, [url]).start()

    def watch():
        while True:
            try:
                app.guard_tick()
            except Exception as e:                  # noqa: BLE001 - the guard must keep running, and say why it missed
                app.guard.record("warn", "guard", f"A guard check failed: {e}")
            time.sleep(GUARD_EVERY)
    threading.Thread(target=watch, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if hasattr(app, "close"):
            app.close()                 # stops the llama-server this page started, if any
    return 0
