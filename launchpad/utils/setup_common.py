"""What the setup page's server (ui_server.py) and its topic modules (setup_*.py) share."""
from __future__ import annotations

import re
import threading
from pathlib import Path

import detect_tools
import guard
import state

GUARD_EVERY = guard.EVERY                    # seconds between the guard's checks of the running llama-server
SPEECH_NOTE = "This model makes speech: it has no chat, and no page here works with it."
DECISION_NOTE = ("This is a decision model: llama-server answers typed questions about a text at /v1/systemone, "
                 "and it has no chat. The chat, Translation and Tasks pages need a model that writes text.")
LLAMA_RELEASES = "github.com/ggml-org/llama.cpp/releases"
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
