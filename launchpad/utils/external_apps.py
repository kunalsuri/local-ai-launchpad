"""local-ai-launchpad: external apps, programs that work with the model the launchpad runs: Open WebUI and MLflow.

An engine (engines.py) runs a model; an external app talks to one, or (with "uses_model": false, MLflow) stores
what the programs that use one did. Each app is:
  a recipe in git     launchpad/external-apps/<name>/app.json (what this module checks) and README.md
  an install          <LP_APPS_DIR>/<name>/ (default .external-apps/, git-ignored): env/ (its own environment, built
                      from the Python its package needs), data/ (its chats, traces and settings), and for an app
                      that uses the model: key (the label the Guard names it by; not a secret), secret (its session
                      secret) and admin (the password of its one sign-in: login stays on, see OURS)

What this module may start, and nothing else (test_source_audit pins it):
  - the installer, launchpad/scripts/lib/app_install.py, with this Python, as an argument list. Only the installer
    and the bootstrap name the package tool; this module asks the installer (`--probe`) whether that tool was found.
  - the app's own program from its env/, with the arguments in its recipe ({port} filled in), in its data/ folder,
    with the environment start_env() builds: pointed at the guarded address with its key, nothing else (an app that
    does not use the model gets no address at all).
It writes no file: the installer makes env/, data/, key, secret and admin.

Python standard library only.
  python launchpad/utils/external_apps.py list [--check | --json]   every recipe, installed or not, its licence
  python launchpad/utils/external_apps.py install <name> [--yes]    show the licence and the warning, ask, install
  python launchpad/utils/external_apps.py start <name> [--port N]   run it in this terminal (Ctrl+C stops it); N is
                                                                    the guarded address (8080 for `serve`), unused
                                                                    by an app that does not use the model
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from chat_server import http_get, port_in_use, serialized_start
from engines import HOST, SAFE_NAME, lock_problems

ROOT = Path(__file__).resolve().parents[2]       # the repository (models, bin, state), not launchpad/
RECIPES_DIR = Path(__file__).resolve().parent.parent / "external-apps"
INSTALLER = Path(__file__).resolve().parent.parent / "scripts" / "lib" / "app_install.py"

REQUIRED = ("name", "title", "summary", "version", "package", "python", "port", "program", "args", "health",
            "install_hosts", "network", "licence", "env")
PINNED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.!+_-]+")
PYTHON = re.compile(r"3\.\d{1,2}")
PROGRAM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
ARG = re.compile(r"[A-Za-z0-9{}._:/=-]+")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
# Set by start_env() on every start, after the recipe, never by a recipe: where the app's data and model connection
# are, and its login. Login stays on (security): Open WebUI 0.14.3 answers any web origin by default
# (CORS_ALLOW_ORIGIN "*", config.py) and does not check Host, so with login off any page open in the browser could
# drive it, admin features that run Python included. Sign-up is off and the one account is made at first start
# (WEBUI_ADMIN_EMAIL / _PASSWORD, env.py; main.py creates it when no user exists).
OURS = ("DATA_DIR", "WEBUI_SECRET_KEY", "OPENAI_API_BASE_URLS", "OPENAI_API_KEYS", "WEBUI_AUTH", "ENABLE_SIGNUP",
        "CORS_ALLOW_ORIGIN", "WEBUI_ADMIN_EMAIL", "WEBUI_ADMIN_PASSWORD", "WEBUI_ADMIN_NAME")
ADMIN_EMAIL = "you@launchpad.local"              # the sign-in name of the one account (not a real address)
# Every app gets only these from the user's environment (names compared in upper case), then its recipe's env, then
# a home of its own (OWN_HOME): no API key, token (HF_TOKEN, cloud keys) or setting meant for something else reaches a
# third-party app, and a proxy and its certificates still work. LC_* (the locale) passes too. An allow-list,
# not a deny-list: the owner's decision.
KEEP_NAMES = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG",
              "LANGUAGE", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR",
              "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")
# Its home is its data folder: MLflow keeps its Assistant settings under ~/.mlflow (mlflow/assistant/config.py), and
# the coding-agent programs the Assistant can run (claude, codex) look for their sign-in under the home they are given;
# Open WebUI's document-search model is cached under ~/.cache/huggingface, so it stays in the app's folder too.
OWN_HOME = ("HOME", "USERPROFILE")
STOP_WAIT = 15.0                                  # seconds a stopped app gets to end before it is killed
DRAIN_WAIT = 5.0                                  # of those, how long its workers get once the app itself ended
SIGKILL = getattr(signal, "SIGKILL", 9)           # (Windows has none; the Windows stop does not use it)
PROBE_TTL = 30.0                                  # seconds a "was the package tool found?" answer is kept
NO_TOOL = ("uv was not found on your PATH (the installer, launchpad/scripts/lib/app_install.py, looked for it). "
           "It is the tool the launchpad already uses for its own Python: install it as the launchpad's start "
           "message says, then reload this page.")
NO_CHAT = ("Start a chat first: {title} reaches the model through the guarded address, which exists only while a "
           "chat started from this page is running.")


def uses_model(app: dict) -> bool:
    """False only for a recipe that says `"uses_model": false` (MLflow): it does not call the model, so it starts
    without a chat and gets no guarded address, key or sign-in (OURS are Open WebUI's settings)."""
    return app.get("uses_model", True) is not False


def apps_dir(environ=None) -> Path:
    env = os.environ if environ is None else environ
    return Path(env.get("LP_APPS_DIR") or ROOT / ".external-apps")


def lock_file_problems(data: dict, folder: Path) -> list:
    """The optional `lock`: a file next to app.json holding every package the app needs (its own dependencies too),
    each at one version with its sha256 hashes, made by `uv pip compile --universal --python-version <python>
    --generate-hashes`. The installer then installs with --require-hashes. It must contain the recipe's `package`."""
    lock = data["lock"]
    if not (isinstance(lock, str) and lock and lock == Path(lock).name and "\\" not in lock and ":" not in lock
            and lock not in (".", "..")):
        return [f"`lock` must be a file name inside the app's folder, not {lock!r}"]
    path = Path(folder) / lock
    if not path.is_file():
        return [f"`lock` file {lock} is missing from {Path(folder).name}/"]
    text = path.read_text(encoding="utf-8")
    found = lock_problems(text, lock)
    package = data.get("package")
    if isinstance(package, str) and not found and not re.search(
            r"(?im)^" + re.escape(package) + r"(?=[ \t;\\]|$)", text):
        found.append(f"`lock` file {lock} does not pin the app itself ({package})")
    return found


SERVER_OPTS = ("--uvicorn-opts", "--gunicorn-opts", "--waitress-opts")   # `mlflow server`: options for the server below


def bind_problems(args: list) -> list:
    """The address the app listens on, in every spelling (--host X, -h X, --host=X), must be 127.0.0.1, and no
    option may hand settings to the web server underneath (it could listen elsewhere)."""
    found = []
    for i, a in enumerate(args):
        value = args[i + 1:i + 2] if a in ("--host", "-h") else [a[7:]] if a.startswith("--host=") else None
        if value is not None and value != ["127.0.0.1"]:
            found.append("`args` must make the app listen on 127.0.0.1 only (--host 127.0.0.1)")
        if a.split("=", 1)[0] in SERVER_OPTS:
            found.append(f"`args` may not pass options to the web server underneath ({a.split('=', 1)[0]}): they "
                         f"could make it listen on another address")
    return list(dict.fromkeys(found))


def clashes(found) -> dict:
    """{recipe folder name: problem} for every recipe whose `port` another recipe has too: the two could not run at
    once, and the second would find the first's page there. `found` is discover()'s list."""
    names = collections.defaultdict(list)
    for data, folder in found:
        port = data.get("port") if isinstance(data, dict) else None
        if isinstance(port, int) and not isinstance(port, bool):
            names[port].append(Path(folder).name)
    return {n: f"{n}/: port {port} is also the port of {', '.join(o for o in same if o != n)}: each app needs its own"
            for port, same in names.items() if len(same) > 1 for n in same}


def problems(data, folder: Path) -> list:
    """What is wrong with one app's recipe, in words; [] when it keeps the contract."""
    if not isinstance(data, dict):
        return ["app.json must hold one JSON object"]
    found = [f"app.json has no `{key}`" for key in REQUIRED if key not in data]
    name = data.get("name")
    if "name" in data:
        if not isinstance(name, str) or not SAFE_NAME.fullmatch(name):
            found.append("`name` must be lower-case letters, digits and dashes")
        elif name != Path(folder).name:
            found.append(f"`name` is {name!r} but the folder is {Path(folder).name!r}: they must match")
    for key in ("title", "summary", "version"):
        if key in data and not (isinstance(data[key], str) and data[key].strip()):
            found.append(f"`{key}` must be a non-empty text")
    if "package" in data and not (isinstance(data["package"], str) and PINNED.fullmatch(data["package"])):
        found.append("`package` must be pinned to one version (name==version)")
    if "python" in data and not (isinstance(data["python"], str) and PYTHON.fullmatch(data["python"])):
        found.append("`python` must be a Python version such as \"3.12\"")
    if "lock" in data:
        found.extend(lock_file_problems(data, folder))
    if "uses_model" in data and not isinstance(data["uses_model"], bool):
        found.append("`uses_model` must be true or false")
    port = data.get("port")
    if "port" in data and not (isinstance(port, int) and not isinstance(port, bool) and 1024 <= port <= 65535):
        found.append("`port` must be a port number from 1024 to 65535")
    if "program" in data and not (isinstance(data["program"], str) and PROGRAM.fullmatch(data["program"])):
        found.append("`program` must be a plain program name inside the app's environment, not a path")
    args = data.get("args")
    if "args" in data:
        if not (isinstance(args, list) and all(isinstance(a, str) and ARG.fullmatch(a) for a in args)):
            found.append("`args` must be a list of plain words such as [\"serve\", \"--port\", \"{port}\"]")
        else:
            found.extend(bind_problems(args))
    if "health" in data and not (isinstance(data["health"], str) and data["health"].startswith("/")):
        found.append("`health` must be a path such as /health")
    hosts = data.get("install_hosts")
    if "install_hosts" in data and not (isinstance(hosts, list) and all(isinstance(h, str) and HOST.fullmatch(h)
                                                                         for h in hosts)):
        found.append("`install_hosts` must be a list of bare host names (pypi.org), the ones the install contacts")
    net = data.get("network")
    if "network" in data and not (isinstance(net, list) and all(
            isinstance(n, dict) and all(isinstance(n.get(k), str) and n[k].strip() for k in ("what", "host"))
            for n in net)):
        found.append("`network` must be a list of items, each with a `what` and a `host` in words")
    licence = data.get("licence")
    if "licence" in data:
        if not isinstance(licence, dict) or not all(isinstance(licence.get(k), str) and licence[k].strip()
                                                    for k in ("name", "url", "summary", "branding")):
            found.append("`licence` needs a `name`, a `url`, a plain-words `summary` and a `branding` note")
        elif not licence["url"].startswith("https://"):
            found.append("`licence` url must start with https://")
    env = data.get("env")
    if "env" in data:
        if not (isinstance(env, dict) and all(isinstance(k, str) and ENV_NAME.fullmatch(k) and isinstance(v, str)
                                              for k, v in env.items())):
            found.append("`env` must map upper-case names to text values")
        elif clash := sorted(set(env) & set(OURS)):
            found.append(f"`env` may not hold {', '.join(clash)}: those are set by the launchpad on every start")
    return found


def load(folder: Path) -> tuple:
    """-> (recipe or None, problems) for one recipe folder."""
    path = Path(folder) / "app.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, [f"app.json in {Path(folder).name}/ could not be read: {e}"]
    return data, problems(data, Path(folder))


def discover(recipes: Path | None = None) -> tuple:
    """-> ([(recipe, folder)], misses). A folder without app.json, or no recipes folder, is a miss in words (rule 5)."""
    recipes = Path(recipes or RECIPES_DIR)
    if not recipes.is_dir():
        return [], [f"no external-apps folder at {recipes}"]
    found, misses = [], []
    for folder in sorted(p for p in recipes.iterdir() if p.is_dir()):
        if folder.name.startswith(("_", ".")) or folder.name == "__pycache__":
            continue
        if not (folder / "app.json").is_file():
            misses.append(f"{folder.name}/ has no app.json: not an external app")
            continue
        data, _ = load(folder)
        if data is not None:
            found.append((data, folder))
    return found, misses


def program_path(app: dict, root: Path | None = None, windows: bool | None = None) -> Path:
    """The app's own program inside its environment (it may not exist yet)."""
    windows = os.name == "nt" if windows is None else windows
    env = Path(root or apps_dir()) / app["name"] / "env"
    return env / "Scripts" / (app["program"] + ".exe") if windows else env / "bin" / app["program"]


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def installed_version(app: dict, root: Path | None = None, windows: bool | None = None) -> str:
    """The version of the app's package in its environment, from the name of its `<package>-<version>.dist-info`
    folder (no process, no network). "" when there is none, or more than one."""
    windows = os.name == "nt" if windows is None else windows
    env = Path(root or apps_dir()) / app["name"] / "env"
    sites = [env / "Lib" / "site-packages"] if windows else list(env.glob("lib/python*/site-packages"))
    want = _normal(app["package"].split("==")[0])
    found = set()
    for site in sites:
        for info in site.glob("*.dist-info"):
            name, _, version = info.name[:-len(".dist-info")].partition("-")
            if _normal(name) == want:
                found.add(version)
    return found.pop() if len(found) == 1 else ""


def _numbers(version: str) -> list:
    """[0, 14, 3] for "0.14.3", trailing zeros dropped; [] for a version that is not only numbers."""
    if not re.fullmatch(r"\d+(\.\d+)*", version):
        return []
    parts = [int(x) for x in version.split(".")]
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    return parts


def update_for(installed: str, recipe: str) -> str:
    """The recipe's version when the installed one is older, else "" (also when either cannot be compared)."""
    old, new = _numbers(installed), _numbers(recipe)
    return recipe if old and new and old < new else ""


def shown_data_folder(name: str, root: Path) -> str:
    """The app's data folder for a person, without a full path (GET /api/apps needs the token; still no full path)."""
    try:
        return (Path(root).resolve() / name / "data").relative_to(ROOT).as_posix()
    except ValueError:
        return f"{name}/data in your LP_APPS_DIR folder"


def update_line(app: dict, root: Path, installed: str) -> str:
    return (f"Update available: {app['title']} {app['version']} (installed: {installed}). Stop it, copy "
            f"{Path(root) / app['name'] / 'data'}, then run: launchpad app install {app['name']}")


def running_elsewhere(app: dict, root: Path) -> str:
    """Why an installed app cannot be installed over now, else "": something listens on its port, maybe the app itself,
    started from another terminal, and the install would replace files under it. A first install has none to replace."""
    if not program_path(app, root).is_file() or not port_in_use(int(app["port"])):
        return ""
    return (f"Port {app['port']} is in use, so {app['title']} may be running (in another terminal?). Stop it first, "
            "then install again.")


def start_command(app: dict, root: Path | None = None, windows: bool | None = None) -> list:
    """The argument list that runs the app (no shell): its program, then its recipe's args with {port} filled in."""
    return [str(program_path(app, root, windows))] + [a.replace("{port}", str(int(app["port"]))) for a in app["args"]]


def install_command(name: str, root: Path | None = None, python: str | None = None, recipes: Path | None = None) -> list:
    """The argument list that installs an app: the installer, run by this Python (the project's own)."""
    argv = [python or sys.executable, str(INSTALLER), name, "--apps-dir", str(Path(root or apps_dir()))]
    if recipes is not None and Path(recipes).resolve() != RECIPES_DIR.resolve():
        argv += ["--recipes", str(recipes)]
    return argv


def probe_installer(python: str | None = None) -> dict:
    """Ask the installer whether the package tool is on PATH -> {"found": its path or ""}. A failed probe is "" too."""
    try:
        done = subprocess.run([python or sys.executable, str(INSTALLER), "--probe"], capture_output=True, text=True,
                              timeout=20, stdin=subprocess.DEVNULL)
        found = json.loads(done.stdout).get("found") if done.returncode == 0 else ""
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        found = ""
    return {"found": found if isinstance(found, str) else ""}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def app_keys(root: Path | None = None) -> dict:
    """{key: app name} for every installed app that has a key: the Guard names a request by it."""
    root = Path(root or apps_dir())
    keys = {}
    if not root.is_dir():
        return keys
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and SAFE_NAME.fullmatch(p.name)):
        if key := _read_text(folder / "key"):
            keys[key] = folder.name
    return keys


def start_env(app: dict, guarded: int, key: str, secret: str, data_dir: Path, admin: str, base=None) -> dict:
    """The environment the app starts with: only KEEP_NAMES (and LC_*) of the user's environment (PATH, a proxy and its
    certificates, the locale), the recipe's fixed settings, and its data folder as its home (OWN_HOME). An app that
    uses the model then gets ours (OURS), last so nothing can loosen them: its data folder, its secret, the guarded
    address with its key as the one and only model connection, login on with one account and no sign-up, and only its
    own address as a web origin. An app that does not use the model gets no address, key or sign-in."""
    base = os.environ if base is None else base
    env = {k: v for k, v in base.items() if k.upper() in KEEP_NAMES or k.upper().startswith("LC_")}
    env.update({k: v for k, v in (app.get("env") or {}).items() if k not in OURS})
    env.update({k: str(data_dir) for k in OWN_HOME})
    if not uses_model(app):
        return env
    port = int(app["port"])
    env.update({"DATA_DIR": str(data_dir), "WEBUI_SECRET_KEY": secret,
                "OPENAI_API_BASE_URLS": f"http://127.0.0.1:{int(guarded)}/v1", "OPENAI_API_KEYS": key,
                "WEBUI_AUTH": "True", "ENABLE_SIGNUP": "False",
                "CORS_ALLOW_ORIGIN": f"http://127.0.0.1:{port};http://localhost:{port}",
                "WEBUI_ADMIN_EMAIL": ADMIN_EMAIL, "WEBUI_ADMIN_PASSWORD": admin, "WEBUI_ADMIN_NAME": "You"})
    return env


# --- stopping an app and every process it started ----------------------------------------------------------------
# `mlflow server` starts uvicorn, a job runner and about 8 huey_consumer workers. Ending only the top process leaves
# them running, holding the port. POSIX: the app starts in a session of its own (start_new_session), so one process
# group holds all of them and os.killpg reaches every one. Windows has no such group: the tree is walked by parent id.
# (uv's mlflow.exe launcher puts its child in a job object that lets that child's own children break away silently:
# uv-trampoline bounce.rs and uv-windows job.rs, read on uv's main branch; so the job does not end the workers.)
def descendants(root: int, table) -> list:
    """`root` and every process whose parent chain leads to it, parents before their children. `table` is
    [(pid, parent pid)]; an id that is its own parent (Windows' System Idle, 0) and loops are skipped."""
    children = collections.defaultdict(list)
    for pid, parent in table:
        if pid != parent:
            children[parent].append(pid)
    order, seen = [root], {root}
    for pid in order:                               # the list grows while it is read: breadth first
        for child in children.get(pid, ()):
            if child not in seen:
                seen.add(child)
                order.append(child)
    return order


def _windows_processes() -> list:
    """[(pid, parent pid)] of every process now, from a Toolhelp snapshot (Windows, through ctypes); [] if unread."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):                  # PROCESSENTRY32W
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                    ("parent", wintypes.DWORD), ("priority", ctypes.c_long), ("flags", wintypes.DWORD),
                    ("exe", ctypes.c_wchar * 260)]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)    # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    table = []
    try:
        entry = Entry()
        entry.size = ctypes.sizeof(Entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            table.append((int(entry.pid), int(entry.parent)))
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return table


def _windows_kill_tree(pid: int) -> None:
    """End `pid` and every process under it (Windows): TerminateProcess on each, parents first."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    for each in descendants(int(pid), _windows_processes()):
        handle = k32.OpenProcess(0x0001, False, each)   # PROCESS_TERMINATE
        if handle:
            try:
                k32.TerminateProcess(handle, 1)
            finally:
                k32.CloseHandle(handle)


def _reap(proc) -> None:
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        pass


def stop_tree(proc, windows=None, killpg=None, kill_tree=None, wait=STOP_WAIT, drain=DRAIN_WAIT) -> None:
    """End an app and every process it started. POSIX: TERM to its process group; `wait` seconds for the app, then up
    to `drain` more (within `wait`) for its workers; then KILL to whatever of the group is left, so the fall-back
    reaches the workers too. Windows: every process under it is ended (kill_tree), then the app."""
    windows = os.name == "nt" if windows is None else windows
    if windows:
        try:
            (kill_tree or _windows_kill_tree)(proc.pid)
        except OSError:
            pass
        if proc.poll() is None:
            proc.kill()
        _reap(proc)
        return
    killpg = killpg or os.killpg

    def send(sig) -> bool:
        try:
            killpg(proc.pid, sig)
            return True
        except (ProcessLookupError, PermissionError):   # the group is gone (macOS says EPERM when only zombies are)
            return False
    start = time.monotonic()
    send(signal.SIGTERM)
    try:
        proc.wait(wait)
    except subprocess.TimeoutExpired:
        pass
    end = min(start + wait, time.monotonic() + drain)
    while time.monotonic() < end and send(0):
        time.sleep(0.1)
    send(SIGKILL)
    if proc.poll() is None:
        proc.kill()
    _reap(proc)


class Runner:
    """One app: installs it (through the installer), starts it, stops it, and says its state for the setup page.
    Only what this Runner started is ever stopped."""

    def __init__(self, app: dict, folder: Path, root: Path | None = None, python: str | None = None,
                 popen=None, probe=None, health=None, echo=None, recipes: Path | None = None,
                 windows: bool | None = None, killpg=None, kill_tree=None):
        self.app, self.folder, self.root = app, Path(folder), Path(root or apps_dir())
        self.python, self.recipes = python or sys.executable, recipes
        self.popen = popen or subprocess.Popen
        self.windows = os.name == "nt" if windows is None else windows
        self.killpg, self.kill_tree = killpg or getattr(os, "killpg", None), kill_tree or _windows_kill_tree
        self.probe = probe or (lambda: probe_installer(self.python))
        self.health = health or (lambda port, path: http_get(port, path))
        self.echo = echo
        self.lock = threading.Lock()
        self.lifecycle = threading.Lock()
        self.job, self.proc, self.kind = {"state": "idle"}, None, ""
        self.log = collections.deque(maxlen=200)
        self._probe_at, self._probe = 0.0, {}

    @property
    def name(self) -> str:
        return self.app["name"]

    def home(self) -> Path:
        return self.root / self.name

    def installed(self) -> bool:
        return program_path(self.app, self.root).is_file()

    def tool(self) -> str:
        """The package tool's path, or "" (kept PROBE_TTL seconds: the page asks every few seconds)."""
        now = time.monotonic()
        if not self._probe_at or now - self._probe_at > PROBE_TTL:
            self._probe, self._probe_at = self.probe() or {}, now
        return self._probe.get("found") or ""

    def blocked(self, guarded: int) -> str:
        return "" if guarded or not uses_model(self.app) else NO_CHAT.format(title=self.app["title"])

    def status(self, guarded: int = 0) -> dict:
        with self.lock:
            job, log = dict(self.job), list(self.log)[-40:]
        state = job["state"]
        missing = ""
        if state == "idle":
            if self.installed():
                state = "installed"
            elif self.tool():
                state = "not_installed"
            else:
                state, missing = "missing", NO_TOOL
        a = self.app
        installed = "" if state in ("missing", "not_installed") else installed_version(a, self.root, self.windows)
        return {"name": a["name"], "title": a["title"], "version": a["version"], "summary": a["summary"],
                "installed_version": installed, "update": update_for(installed, a["version"]),
                "data_folder": shown_data_folder(a["name"], self.root),
                "licence": a["licence"], "network": a["network"], "install_hosts": a["install_hosts"],
                "state": state, "missing": missing,
                "blocked": self.blocked(guarded) if state == "installed" else "",
                "sign_in": (ADMIN_EMAIL if uses_model(a) and state in ("installed", "starting", "running")
                            else ""),                                                     # never the password
                "url": f"http://127.0.0.1:{int(a['port'])}", "log": log, "error": job.get("error", "")}

    # --- install ---
    @serialized_start
    def install(self) -> tuple:
        with self.lock:
            if self.job["state"] in ("installing", "starting", "running", "stopping"):
                return 409, {"error": f"{self.app['title']} is busy ({self.job['state']}). Wait or stop it first."}
            self.proc = None
            self.job = {"state": "installing"}
        if not self.tool():
            with self.lock:
                self.job = {"state": "idle"}
            return 409, {"error": NO_TOOL}
        if why := running_elsewhere(self.app, self.root):
            with self.lock:
                self.job = {"state": "idle"}
            return 409, {"error": why}
        return self._spawn("install", install_command(self.name, self.root, self.python, self.recipes), {})

    # --- start / stop ---
    @serialized_start
    def start(self, guarded: int) -> tuple:
        with self.lock:
            if self.job["state"] in ("installing", "starting", "running", "stopping"):
                return 409, {"error": f"{self.app['title']} is already {self.job['state']}."}
            self.proc = None
            self.job = {"state": "starting"}

        def refuse(code, text):
            with self.lock:
                self.job = {"state": "idle"}
            return code, {"error": text}
        if not self.installed():
            return refuse(409, f"{self.app['title']} is not installed: press Install, or run "
                               f"`launchpad app install {self.name}`.")
        if self.blocked(guarded):
            return refuse(409, self.blocked(guarded))
        if port_in_use(int(self.app["port"])):
            return refuse(409, f"Port {self.app['port']} is already in use by another program, so "
                               f"{self.app['title']} cannot start. Stop that program and try again.")
        key, secret, admin = ((_read_text(self.home() / n) for n in ("key", "secret", "admin")) if uses_model(self.app)
                              else ("", "", ""))                       # none is made for an app without the model
        if uses_model(self.app) and not (key and secret and admin):
            return refuse(409, self.incomplete())
        env = start_env(self.app, guarded, key, secret, self.home() / "data", admin)
        group = {} if self.windows else {"start_new_session": True}       # its workers in one group (stop_tree)
        return self._spawn("app", start_command(self.app, self.root),
                           {"cwd": str(self.home() / "data"), "env": env, **group}, mask=(key, secret, admin))

    def incomplete(self) -> str:
        return (f"The install of {self.app['title']} is incomplete (no key, secret or admin password in "
                f"{self.home()}). Press Install again.")

    def credentials(self) -> tuple:
        """The sign-in the installer made (POST /api/apps/credentials, which needs the page token). Never in status():
        GET /api/apps needs the token, but its answer carries no password."""
        if not uses_model(self.app):
            return 409, {"error": f"{self.app['title']} has no sign-in: the launchpad starts it without a login, "
                                  f"on 127.0.0.1 only."}
        admin = _read_text(self.home() / "admin")
        if not admin:
            return 409, {"error": self.incomplete()}
        return 200, {"email": ADMIN_EMAIL, "password": admin}

    def _spawn(self, kind: str, argv: list, extra: dict, mask=()) -> tuple:
        try:
            proc = self.popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", **extra)
        except OSError as e:
            with self.lock:
                self.job = {"state": "failed", "error": f"{argv[0]} could not be started: {e}"}
            return 500, {"error": self.job["error"]}
        with self.lock:
            self.proc, self.kind = proc, kind
            self.log.clear()
        reader = threading.Thread(target=self._read, args=(proc, mask), daemon=True)
        reader.start()
        threading.Thread(target=self._watch, args=(proc, reader), daemon=True).start()
        return 202, {"state": self.job["state"]}

    def _read(self, proc, mask) -> None:
        with proc.stdout:
            for line in proc.stdout:
                line = line.rstrip("\r\n")
                for secret in mask:
                    line = line.replace(secret, "***") if secret else line
                with self.lock:
                    if proc is not self.proc:
                        return
                    self.log.append(line)
                if self.echo:
                    try:
                        self.echo(line)
                    except Exception:                       # noqa: BLE001 - a console that cannot show a line
                        pass

    def _set(self, proc, expected, **job) -> None:
        with self.lock:
            if proc is self.proc and self.job["state"] == expected:
                self.job = job

    def _watch(self, proc, reader) -> None:
        title = self.app["title"]
        while True:
            code = proc.poll()
            with self.lock:
                if proc is not self.proc:
                    return
                state, kind = self.job["state"], self.kind
            if code is not None:
                if kind == "app":                           # its workers would keep the port and the output open
                    self._end_rest(proc)
                reader.join(10)                             # report with the program's last words
                if state == "installing":
                    if code != 0:
                        self._set(proc, state, state="failed", error=f"The install failed (exit code {code}). Its output "
                                                                "is below.")
                    elif not self.installed():
                        self._set(proc, state, state="failed", error=f"The installer finished, but {self.app['program']} "
                                                                f"was not found after the install (looked for "
                                                                f"{program_path(self.app, self.root)}).")
                    else:
                        self._set(proc, state, state="idle")
                elif state in ("starting", "running"):
                    why = "stopped unexpectedly" if state == "running" else "stopped before it was ready"
                    self._set(proc, state, state="failed", error=f"{title} {why} (exit code {code}). Its output is below.")
                return
            if state == "starting":
                answer = self.health(int(self.app["port"]), self.app["health"])
                if answer and answer[0] == 200:
                    self._set(proc, state, state="running")
            time.sleep(0.25)

    def stop(self) -> dict:
        with self.lifecycle:
            return self._stop()

    def _stop(self) -> dict:
        """Stop the app this Runner started, and nothing else. An install is not stopped here."""
        with self.lock:
            proc = self.proc
            running = proc is not None and self.kind == "app" and self.job["state"] in ("starting", "running")
            if running:
                self.job = {"state": "stopping"}
        if running:                                 # even when its own process has ended: its workers may still run
            stop_tree(proc, self.windows, self.killpg, self.kill_tree)
            self._set(proc, "stopping", state="idle")
        return self.status(0)

    def _end_rest(self, proc) -> None:
        """The app's own process ended (a crash, or a kill from outside): end what is left of what it started."""
        try:
            if self.windows:
                self.kill_tree(proc.pid)
            else:
                self.killpg(proc.pid, SIGKILL)
        except OSError:                             # ProcessLookupError, PermissionError: nothing is left
            pass


class Apps:
    """Every recipe's Runner, for the setup page (GET /api/apps and its POST routes)."""

    def __init__(self, recipes: Path | None = None, root: Path | None = None, python: str | None = None, **kw):
        found, self.misses = discover(recipes)
        clash = clashes(found)
        self.misses += list(clash.values())
        self.root = Path(root or apps_dir())
        self.runners = {d["name"]: Runner(d, f, self.root, python, recipes=recipes, **kw)
                        for d, f in found if not problems(d, f) and Path(f).name not in clash}

    def _get(self, name):
        return self.runners.get(name) if isinstance(name, str) else None

    def status(self, guarded: int = 0) -> dict:
        return {"apps": [r.status(guarded) for r in self.runners.values()], "misses": self.misses}

    def install(self, name) -> tuple:
        r = self._get(name)
        return r.install() if r else (404, {"error": f"No external app named {name!r}."})

    def start(self, name, guarded: int) -> tuple:
        r = self._get(name)
        return r.start(guarded) if r else (404, {"error": f"No external app named {name!r}."})

    def stop(self, name) -> tuple:
        r = self._get(name)
        return (200, r.stop()) if r else (404, {"error": f"No external app named {name!r}."})

    def credentials(self, name) -> tuple:
        r = self._get(name)
        return r.credentials() if r else (404, {"error": f"No external app named {name!r}."})

    def close(self) -> None:
        for r in self.runners.values():
            r.stop()


# --- command line ------------------------------------------------------------------------------------------------
def _describe(app: dict) -> list:
    lines = [f"{app['title']} {app['version']}: {app['summary']}",
             f"Licence: {app['licence']['name']}", f"  {app['licence']['summary']}", f"  {app['licence']['branding']}",
             f"  Read it: {app['licence']['url']}",
             "This app may connect to the internet:"]
    lines += [f"  - {n['what']} ({n['host']})" for n in app["network"]]
    lines.append(f"Installing downloads from: {', '.join(app['install_hosts'])}")
    return lines


def _cmd_list(args, found, misses) -> int:
    root = Path(args.apps_dir) if args.apps_dir else apps_dir()
    clash = clashes(found)
    rows = [{"name": d.get("name"), "title": d.get("title"), "folder": str(f),
             "licence": (d.get("licence") or {}).get("name") if isinstance(d.get("licence"), dict) else None,
             "installed": not problems(d, f) and program_path(d, root).is_file(),
             "installed_version": "", "update": "",
             "problems": problems(d, f) + ([clash[Path(f).name]] if Path(f).name in clash else [])}
            for d, f in found]
    for row, (d, f) in zip(rows, found):
        if row["installed"]:
            row["installed_version"] = installed_version(d, root)
            row["update"] = update_for(row["installed_version"], d["version"])
    bad = [r for r in rows if r["problems"]]
    if args.json:
        print(json.dumps({"apps": rows, "misses": misses}, indent=2))
        return 1 if bad else 0
    if not rows:
        print("No external app found.")
    for r in rows:
        print(f"{r['name']}  ({'installed' if r['installed'] else 'not installed'})  {r['title']}")
        print(f"    licence: {r['licence']}")
        if r["update"]:
            app, _ = _find(r["name"], found)
            print("    " + update_line(app, root, r["installed_version"]))
        for p in r["problems"]:
            print(f"    problem: {p}")
    for m in misses:
        print(f"Skipped: {m}")
    return 1 if (bad and args.check) else 0


def _find(name, found):
    for d, f in found:
        if d.get("name") == name and not problems(d, f):
            return d, f
    return None, None


def main(argv: list | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--recipes", help=argparse.SUPPRESS)       # the tests point these at temporary folders
    common.add_argument("--apps-dir", help=argparse.SUPPRESS)
    parser = argparse.ArgumentParser(description="External apps that work with the model: Open WebUI and MLflow.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list", parents=[common], help="every app, installed or not, its licence")
    p_list.add_argument("--check", action="store_true", help="exit 1 when a recipe breaks the contract")
    p_list.add_argument("--json", action="store_true", help="the same as JSON")
    p_inst = sub.add_parser("install", parents=[common], help="show the licence and the warning, ask, install")
    p_inst.add_argument("name")
    p_inst.add_argument("--yes", action="store_true", help="do not ask (you have read the licence and the warning)")
    p_start = sub.add_parser("start", parents=[common], help="run it here; Ctrl+C stops it")
    p_start.add_argument("name")
    p_start.add_argument("--port", type=int, default=8080,
                         help="the guarded address it talks to (default 8080, where `serve` answers); "
                              "unused by an app that does not use the model (MLflow)")
    args = parser.parse_args(argv)
    recipes = Path(args.recipes) if args.recipes else None
    root = Path(args.apps_dir) if args.apps_dir else apps_dir()
    found, misses = discover(recipes)
    if args.cmd == "list":
        return _cmd_list(args, found, misses)
    app, folder = _find(args.name, found)
    if app is None:
        print(f"No external app named {args.name}. `launchpad app list` shows the ones there are.")
        return 1
    if args.cmd == "install":
        print("\n".join(_describe(app)))
        if not probe_installer().get("found"):
            print(NO_TOOL)
            return 1
        if why := running_elsewhere(app, root):
            print(why)
            return 1
        if not args.yes:
            print(f"Install {app['title']} into {root / app['name']}? [y/N] ", end="", flush=True)
            if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                print("Nothing was installed.")
                return 1
        return subprocess.run(install_command(app["name"], root, recipes=recipes)).returncode
    # start
    runner = Runner(app, folder, root, recipes=recipes, echo=print)
    if not runner.installed():
        print(f"{app['title']} is not installed. Install it first: launchpad app install {app['name']}")
        return 1
    if update_for(old := installed_version(app, root), app["version"]):
        print(update_line(app, root, old))
    if uses_model(app) and not port_in_use(args.port):
        print(f"Nothing answers on 127.0.0.1:{args.port}, the guarded address {app['title']} talks to. Start the "
              "model first (launchpad serve), or give its address with --port.")
        return 1
    code, body = runner.start(args.port)
    if code != 202:
        print(body["error"])
        return 1
    shown = False
    try:
        while (s := runner.status(args.port))["state"] in ("starting", "running"):
            if s["state"] == "running" and not shown:
                print(f"{app['title']} is running: {s['url']} (Ctrl+C stops it)")
                if uses_model(app):
                    _, who = runner.credentials()
                    print(f"Sign in as {who.get('email')} with the password in {runner.home() / 'admin'}")
                else:
                    print(f"It has no login: any program on this computer can reach it at {s['url']}.")
                shown = True
            time.sleep(0.5)
    except KeyboardInterrupt:
        runner.stop()
        print(f"{app['title']} stopped.")
        return 0
    print(runner.status(args.port)["error"] or f"{app['title']} stopped.")
    return 1


if __name__ == "__main__":
    from term import require_python

    require_python()
    sys.exit(main())
