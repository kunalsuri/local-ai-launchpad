"""local-ai-launchpad: the installer of external apps. In launchpad/scripts/, only this, the
bootstrap and dev-setup.ps1 run uv.

Usage (run with the project's own Python; utils/external_apps.py starts it as an argument list, never a shell):
  app_install.py --probe                         print {"found": <uv's path or "">} as JSON
  app_install.py <name> [--apps-dir D] [--recipes R]
      read launchpad/external-apps/<name>/app.json (R overrides the folder, for the tests), then:
        1. uv python install --no-bin <python>      the Python the app needs, under <project>/.python (as the bootstrap)
        2. uv venv --managed-python --python <python> D/<name>/env     only when env/ has no Python yet
        3. uv pip install --python D/<name>/env/... <package==version>
           or, when the recipe has a `lock` (a requirements file with every package at one version and its hashes,
           next to app.json): uv pip sync --python D/<name>/env/... --require-hashes <lock>, so that on an update
           the packages only the old version needed leave env/
        4. D/<name>/data/, and D/<name>/key, secret and admin (its sign-in password) when they do not exist yet
           (kept on a reinstall); none of the three for a recipe with "uses_model": false (MLflow)
      Each step's exit status ends the install when it is not 0, and is returned (rule 7).

Standard library only. It never uses a Python found on the system for the app: uv puts the one the recipe names under
the project's .python folder, as the bootstrap does for the project's own 3.14.
"""
import argparse
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]                 # the project root (launchpad/scripts/lib -> root)
RECIPES = ROOT / "launchpad" / "external-apps"
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")             # the same rule as utils/engines.py SAFE_NAME
PINNED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.!+_-]+")
PYTHON = re.compile(r"3\.\d{1,2}")
UV = "uv"
NO_UV = ("uv was not found on your PATH. It is the tool the launchpad already uses for its own Python. Install it "
         "(Windows: winget install --id astral-sh.uv; macOS: brew install uv; any OS: "
         "https://docs.astral.sh/uv/getting-started/installation/), then open a NEW terminal and try again.")


def find_uv() -> str:
    """uv on PATH only: on Windows, shutil.which would look in the current folder first unless this is set (a
    planted uv.exe there would run), the same reason every .bat sets it."""
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    return shutil.which(UV) or ""


def uv_env() -> dict:
    """uv's Pythons go under the project's .python (as the bootstrap sets), never a system or user-wide folder."""
    env = {k: v for k, v in os.environ.items() if k not in ("UV_PYTHON", "VIRTUAL_ENV")}
    env.update(UV_PYTHON_INSTALL_DIR=str(ROOT / ".python"), UV_MANAGED_PYTHON="1")
    return env


def env_python(env_dir: Path) -> Path:
    return env_dir / "Scripts" / "python.exe" if os.name == "nt" else env_dir / "bin" / "python"


def write_once(path: Path, text: str) -> None:
    """Write a key or a secret the first time only, readable by this user only where the OS allows it."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise OSError(f"{path} is not a regular credential file.")
        try:
            contents = path.read_text(encoding="utf-8")
        except UnicodeError:
            raise OSError(f"{path} contains an invalid credential.") from None
        # The installer always writes the newline last, including on Windows.
        value = contents.removesuffix("\n")
        if not contents.endswith("\n") or not value.strip() or not value.isprintable():
            raise OSError(f"{path} contains an invalid or incomplete credential.")
        return
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(text + "\n")


def recipe(name: str, recipes: Path):
    """-> the app's recipe, or None with the reason printed. The name is checked before it is used as a folder."""
    if not SAFE_NAME.fullmatch(name):
        print(f"{name!r} is not an app name (lower-case letters, digits and dashes).")
        return None
    try:
        data = json.loads((recipes / name / "app.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"No usable recipe for {name} in {recipes}: {e}")
        return None
    if not (isinstance(data, dict) and data.get("name") == name and PINNED.fullmatch(str(data.get("package")))
            and PYTHON.fullmatch(str(data.get("python")))):
        print(f"The recipe {recipes / name / 'app.json'} is not valid (python external_apps.py list --check says why).")
        return None
    lock = data.get("lock")
    if lock is not None and not (isinstance(lock, str) and lock == Path(lock).name and ":" not in lock
                                 and "\\" not in lock and lock not in (".", "..")
                                 and (recipes / name / lock).is_file()):
        print(f"The recipe {recipes / name / 'app.json'} names a lock file that is not in its folder: {lock!r}.")
        return None
    return data


def run(step: str, argv: list) -> int:
    print(f"  {step} ...", flush=True)
    code = subprocess.run(argv, env=uv_env(), stdin=subprocess.DEVNULL).returncode
    if code != 0:
        print(f"  {step} failed (exit code {code}). Nothing more was done.", flush=True)
    return code


def install(name: str, apps: Path, recipes: Path) -> int:
    data = recipe(name, recipes)
    if data is None:
        return 2
    uv = find_uv()
    if not uv:
        print(NO_UV)
        return 1
    home = apps / name
    env_dir = home / "env"
    py = env_python(env_dir)
    print(f"Installing {data['package']} into {home} (Python {data['python']}, set up by uv under {ROOT / '.python'})")
    no_registry = ["--no-registry"] if os.name == "nt" else []           # as the Windows bootstrap does
    steps = [(f"Python {data['python']}", [uv, "python", "install", "--no-bin", *no_registry, data["python"]])]
    if not py.is_file():
        steps.append(("its own environment", [uv, "venv", "--managed-python", "--python", data["python"], str(env_dir)]))
    lock = data.get("lock")
    if lock is None:
        steps.append((data["package"], [uv, "pip", "install", "--python", str(py), data["package"]]))
    else:
        steps.append((f"{data['package']} and its dependencies, each checked against its hash",
                      [uv, "pip", "sync", "--python", str(py), "--require-hashes", str(recipes / name / lock)]))
    for step, argv in steps:
        if code := run(step, argv):
            return code
    (home / "data").mkdir(parents=True, exist_ok=True)
    if os.name != "nt":                                  # chats, uploads, traces, settings: this user only (POSIX; on
        (home / "data").chmod(0o700)                     # Windows the folder keeps the rights it inherits)
    if data.get("uses_model", True) is False:            # MLflow: no Guard key, session secret or sign-in to make
        print(f"{data['title']} is installed.", flush=True)
        return 0
    try:
        write_once(home / "key", "lp-app-" + secrets.token_urlsafe(18))
        write_once(home / "secret", secrets.token_urlsafe(32))
        write_once(home / "admin", secrets.token_urlsafe(24))   # the app's one sign-in (login stays on)
    except OSError as e:
        print(f"Could not prepare credentials for {name}: {e}", flush=True)
        return 1
    print(f"{data['title']} is installed.", flush=True)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Install an external app into the project.")
    parser.add_argument("name", nargs="?")
    parser.add_argument("--probe", action="store_true", help="say whether uv was found, as JSON")
    parser.add_argument("--apps-dir", default=os.environ.get("LP_APPS_DIR") or str(ROOT / ".external-apps"))
    parser.add_argument("--recipes", default=str(RECIPES), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.probe:
        print(json.dumps({"found": find_uv()}))
        return 0
    if not args.name:
        parser.error("name the app to install, e.g. open-webui")
    return install(args.name, Path(args.apps_dir), Path(args.recipes))


if __name__ == "__main__":
    sys.exit(main())
