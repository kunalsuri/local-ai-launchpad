"""local-ai-launchpad: the registry of engines, programs that run a model llama.cpp does not.

An engine is a folder launchpad/engines/<name>/ holding:
  engine.json       what this module checks (REQUIRED below), including the model's licence and the hosts its setup
                    step contacts
  requirements.txt  the engine's own packages, each pinned to one version (name==version) with its sha256 hashes
                    (uv pip compile --generate-hashes); they go into the engine's own environment, .engines/<name>/,
                    never into the project's .venv
  server.py         (the `entry`) a small server on 127.0.0.1; run with `--port N`, or with the `setup` arguments
  README.md         what it does and how to set it up by hand until the launchers do it

A folder whose name starts with "_" (the template) is checked but not listed as an engine.

This module only reads. It starts nothing, writes nothing and opens no connection: it checks each manifest and
says what is wrong in words, and builds the command lines that step 2 will run.

Python standard library only.
  python launchpad/utils/engines.py --list      every engine, its licence, the hosts its setup contacts, set up or not
  python launchpad/utils/engines.py --check     exit 1 and the problems when an engine breaks the contract
  python launchpad/utils/engines.py --json      the same as JSON
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]       # the repository (models, bin, state), not launchpad/
ENGINES_DIR = Path(__file__).resolve().parent.parent / "engines"
ENV_DIR = ROOT / ".engines"                      # one environment per engine, git-ignored

REQUIRED = ("name", "title", "kind", "summary", "entry", "requirements", "setup", "hosts", "licence", "api")
KINDS = ("ocr", "speech", "embedding", "image", "other")
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
HOST = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
ARG = re.compile(r"--?[A-Za-z0-9][A-Za-z0-9-]*(=[A-Za-z0-9._-]+)?")
PINNED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?==[A-Za-z0-9.!+_-]+")


HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")


def lock_problems(text: str, name: str = "requirements.txt") -> list:
    """What is wrong with a hash-locked requirements file (the output of `uv pip compile --generate-hashes`), in
    words; [] when every package is pinned to one version (name==version, an environment marker after ` ; ` is fine)
    and carries at least one sha256 hash. A line ending in a backslash goes on in the next one."""
    found, joined, cur = [], [], ""
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        cur += (" " if cur else "") + line.rstrip("\\").strip()
        if not line.endswith("\\"):
            if cur.strip():
                joined.append(cur.strip())
            cur = ""
    if cur.strip():
        joined.append(cur.strip())
    for entry in joined:
        spec, _, rest = entry.partition(" --hash=")
        spec, _, _ = spec.partition(" ; ")
        spec = spec.strip()
        if not PINNED.fullmatch(spec):
            found.append(f"{name} line `{spec}` is not pinned to one version (name==version)")
        elif not rest or not all(HASH.fullmatch(h) for h in ("--hash=" + rest).split()):
            found.append(f"{name} line `{spec}` has no sha256 hash (--hash=sha256:...): lock it with "
                         "`uv pip compile --universal --generate-hashes`")
    return found


def _plain_file(value) -> bool:
    """A file name with no folder in it: the entry and requirements live in the engine's own folder."""
    return (isinstance(value, str) and bool(value) and value == Path(value).name and "\\" not in value
            and ":" not in value and value not in (".", ".."))


def problems(data, folder: Path) -> list:
    """What is wrong with one engine's manifest, in words; [] when it keeps the contract."""
    if not isinstance(data, dict):
        return ["engine.json must hold one JSON object"]
    found = [f"engine.json has no `{key}`" for key in REQUIRED if key not in data]
    name = data.get("name")
    if "name" in data:
        if not isinstance(name, str) or not SAFE_NAME.fullmatch(name):
            found.append("`name` must be lower-case letters, digits and dashes")
        elif name != folder.name.lstrip("_"):
            found.append(f"`name` is {name!r} but the folder is {folder.name!r}: they must match")
    if "kind" in data and data["kind"] not in KINDS:
        found.append(f"`kind` must be one of {', '.join(KINDS)}")
    for key in ("title", "summary"):
        if key in data and not (isinstance(data[key], str) and data[key].strip()):
            found.append(f"`{key}` must be a non-empty text")
    for key in ("entry", "requirements"):
        if key not in data:
            continue
        if not _plain_file(data[key]):
            found.append(f"`{key}` must be a file name inside the engine folder, not {data[key]!r}")
        elif not (folder / data[key]).is_file():
            found.append(f"`{key}` file {data[key]} is missing from {folder.name}/")
        elif key == "requirements":
            found.extend(lock_problems((folder / data[key]).read_text(encoding="utf-8"), data[key]))
    if "setup" in data and not (isinstance(data["setup"], list)
                                and all(isinstance(a, str) and ARG.fullmatch(a) for a in data["setup"])):
        found.append("`setup` must be a list of plain options such as [\"--pull\"]")
    hosts = data.get("hosts")
    if "hosts" in data and not (isinstance(hosts, list) and all(isinstance(h, str) and HOST.fullmatch(h) for h in hosts)):
        found.append("`hosts` must be a list of bare host names (huggingface.co), the ones setup contacts")
    licence = data.get("licence")
    if "licence" in data:
        if not isinstance(licence, dict) or not all(isinstance(licence.get(k), str) and licence[k].strip()
                                                    for k in ("name", "url", "summary")):
            found.append("`licence` needs a `name`, a `url` and a plain-words `summary`")
        elif not licence["url"].startswith("https://"):
            found.append("`licence` url must start with https://")
    api = data.get("api")
    if "api" in data and not (isinstance(api, dict) and isinstance(api.get("health"), str)
                              and api["health"].startswith("/")):
        found.append("`api` needs a `health` path such as /health")
    return found


def load(folder: Path) -> tuple:
    """-> (manifest or None, problems) for one engine folder."""
    path = Path(folder) / "engine.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, [f"engine.json in {Path(folder).name}/ could not be read: {e}"]
    return data, problems(data, Path(folder))


def discover(engines_dir: Path | None = None) -> tuple:
    """-> ([(manifest, folder)], misses). Folders starting with "_" are skipped; a folder without engine.json, or
    no engines folder at all, is a miss in words (rule 5: say where we looked and found nothing)."""
    engines_dir = Path(engines_dir or ENGINES_DIR)
    if not engines_dir.is_dir():
        return [], [f"no engines folder at {engines_dir}"]
    found, misses = [], []
    for folder in sorted(p for p in engines_dir.iterdir() if p.is_dir()):
        if folder.name.startswith(("_", ".")) or folder.name == "__pycache__":
            continue
        if not (folder / "engine.json").is_file():
            misses.append(f"{folder.name}/ has no engine.json: not an engine")
            continue
        data, _ = load(folder)
        if data is not None:
            found.append((data, folder))
    return found, misses


def env_python(name: str, env_root: Path | None = None, windows: bool | None = None) -> Path:
    """The Python of an engine's own environment (it may not exist yet)."""
    windows = os.name == "nt" if windows is None else windows
    base = Path(env_root or ENV_DIR) / name
    return base / "Scripts" / "python.exe" if windows else base / "bin" / "python"


def serve_command(engine: dict, folder: Path, port: int, env_root: Path | None = None,
                  windows: bool | None = None) -> list:
    """The argument list that runs an engine's server on 127.0.0.1:port (no shell)."""
    return [str(env_python(engine["name"], env_root, windows)), str(Path(folder) / engine["entry"]),
            "--port", str(int(port))]


def setup_command(engine: dict, folder: Path, env_root: Path | None = None, windows: bool | None = None) -> list:
    """The argument list of an engine's setup step (downloads go here, never into serve)."""
    return [str(env_python(engine["name"], env_root, windows)), str(Path(folder) / engine["entry"])] + list(engine["setup"])


def report(engines_dir: Path | None = None, env_root: Path | None = None) -> dict:
    found, misses = discover(engines_dir)
    rows = []
    for data, folder in found:
        rows.append({"name": data.get("name"), "title": data.get("title"), "kind": data.get("kind"),
                     "licence": (data.get("licence") or {}).get("name") if isinstance(data.get("licence"), dict) else None,
                     "hosts": data.get("hosts"), "folder": str(folder),
                     "set_up": env_python(str(data.get("name")), env_root).is_file(),
                     "problems": problems(data, folder)})
    return {"engines": rows, "misses": misses}


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="The engines: models that llama.cpp does not run.")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--list", action="store_true", help="every engine, its licence, set up or not (default)")
    what.add_argument("--check", action="store_true", help="exit 1 when an engine breaks the contract")
    what.add_argument("--json", action="store_true", help="the same as JSON")
    parser.add_argument("--dir", help=argparse.SUPPRESS)          # the tests point it at a temporary folder
    args = parser.parse_args(argv)
    data = report(Path(args.dir) if args.dir else None)
    bad = [r for r in data["engines"] if r["problems"]]
    if args.json:
        print(json.dumps(data, indent=2))
        return 1 if bad else 0
    if not data["engines"]:
        print("No engine found.")
    for r in data["engines"]:
        state = "set up" if r["set_up"] else "not set up"
        print(f"{r['name']}  ({r['kind']}, {state})  {r['title']}")
        print(f"    licence: {r['licence']}; setup contacts: {', '.join(r['hosts'] or []) or 'nothing'}")
        for p in r["problems"]:
            print(f"    problem: {p}")
    for m in data["misses"]:
        print(f"Skipped: {m}")
    return 1 if (bad and (args.check or not args.list)) else 0


if __name__ == "__main__":
    from term import require_python

    require_python()
    sys.exit(main())
