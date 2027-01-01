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

import hashlib
import hmac
import json
import os
import re
import secrets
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
import detect_tools
import external_apps
import guard
import hardware
import live_stats
import llama_install
import library
import ocr_engine
import speech_lab
import transcribe_engine
import state
import whisper_server
from setup_chat import ChatTopic
from setup_common import (
    CHAT_BUSY, CONFLICTS, find_program, GUARD_EVERY, INSTALL_BUSY, install_hint, Job, OFF_PATH, os_name, serve_cmd,
    START_CMD, START_NEEDS)
from setup_guard import GuardTopic
from setup_models import ModelsTopic
from setup_speech import SpeechTopic

PAGE = Path(__file__).resolve().parent.parent / "ui" / "setup" / "index.html"
GUARD_PAGE = Path(__file__).resolve().parent.parent / "ui" / "guard" / "index.html"
BAROMETER_PAGE = Path(__file__).resolve().parent.parent / "ui" / "barometer" / "index.html"
OCR_PAGE = Path(__file__).resolve().parent.parent / "ui" / "ocr" / "index.html"
SPEECH_PAGE = Path(__file__).resolve().parent.parent / "ui" / "speech" / "index.html"
BLIND_PAGE = Path(__file__).resolve().parent.parent / "ui" / "blind-test" / "index.html"
CAPTURE_URL = "/speech/capture.js"
TRANSCRIBE_PROGRAM = "transcribe engine"      # how the Guard names the speech engine's process in what it reports
USES = ("chat", "coding", "translation", "fast")
MAX_BODY = 4096
BLIND_LIMIT = (64 * 1024, "The prompts are too long.")      # /api/blind/start: 5 x 500 characters, up to 12 bytes each as JSON
RAW_MAX_BODY = ocr_engine.MAX_BODY              # a file for a raw=True route (/api/ocr/read): the engine's own cap
WHISPER_TOO_LARGE = f"The recording is larger than {whisper_server.MAX_BODY // (1024 * 1024)} MB."
WHISPER_LIMIT = (whisper_server.MAX_BODY, WHISPER_TOO_LARGE)     # /api/whisper/transcribe's own cap (Route.limit)
SPEECH_FEED_LIMIT = (speech_lab.MAX_PART + 1024,
                     "A part of audio is larger than 1 second: send parts of 0.5 s.")      # /api/speech/feed (Route.limit)
CHUNK = 64 * 1024                               # replies are written in pieces (rule 9)
IDLE_TIMEOUT = 120                              # seconds a connection may send nothing before it is closed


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


NOW_SHARE_S = 2.0                                       # /api/now: seconds one reading is shared between pages


class App(SpeechTopic, GuardTopic, ChatTopic, ModelsTopic):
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

    # --- installed tools (detect_tools.py) ------------------------------------------------------------------------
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
            except (ValueError, OSError, RecursionError):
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
