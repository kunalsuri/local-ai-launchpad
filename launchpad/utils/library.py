"""Read-only model roots. A scan replaces one snapshot only after a complete walk."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import closing, contextmanager

import downloads

import gguf
import hf_discover
import local_models
import state


def mounted(loc):
    if loc.get("volume"):
        mounts = os.listmounts(loc["volume"])
        if not mounts:
            raise OSError("Storage offline")
        return Path(mounts[0]) / loc["relative"]
    return Path(loc["path"])


def checked(path):
    if not path.is_absolute() or ".." in path.parts or str(path).startswith(("\\\\?", "\\\\.")):
        raise ValueError("Choose an absolute folder or file path.")
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError("Choose the original location instead of a link.")
    if not path.exists():
        raise ValueError("Location unavailable. Check the path and drive.")
    return path


def root_for(loc):
    root = checked(mounted(loc))
    st = root.stat()
    if [st.st_dev, st.st_ino] != loc["identity"]:
        raise ValueError("Storage changed")
    return root


def safe_file(root, p, source):
    if not p.is_relative_to(root) or ".." in p.parts:
        raise ValueError("Outside location")
    if p.is_symlink() and source == "Hugging Face":
        checked(p.parent)
        repo = next((a for a in p.parents if a.name.startswith("models--")), None)
        target = p.resolve(strict=True)
        if repo and target.parent == repo / "blobs" and target.is_relative_to(root):
            checked(target)
            return target
    return checked(p)


def stamp(root, path, source):
    actual = safe_file(root, path, source)
    if not actual.is_file():
        raise ValueError("Expected a file")
    st = actual.stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def sample(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        digest.update(f.read(4096))
        if f.seek(0, 2) > 4096:
            f.seek(-4096, 2)
            digest.update(f.read(4096))
    return digest.hexdigest()


def details(path, meta):
    def field(key):
        v = meta.get("general." + key)
        return v[:128] if isinstance(v, str) else ""

    def match(pattern):
        m = re.search(pattern, path.name, re.I)
        return m[0] if m else ""

    kind = meta.get("general.file_type")
    encoding = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1",
                15: "Q4_K_M", 17: "Q5_K_M", 18: "Q6_K", 32: "BF16"}
    return dict(name=field("name") or path.stem, arch=field("architecture"),
                maker=field("author") or field("organization"),
                params=field("size_label") or match(r"(?<!\d)\d+(?:\.\d+)?[BM](?![a-z])"),
                quant=hf_discover.quant_of(path.name) or (encoding.get(kind, "") if type(kind) is int else ""))


def groups(names):
    splits = {}
    for name in sorted(names):
        shard = gguf.SHARD.match(name)
        if shard:
            splits.setdefault((shard["stem"], int(shard["total"])), []).append(name)
        elif name.lower().endswith((".gguf", ".gguf.part", ".safetensors", ".onnx", ".bin", ".pt", ".incomplete")):
            yield [name], True
    for (_, total), parts in splits.items():
        yield parts, len(parts) == total and all(int(gguf.SHARD.match(n)["n"]) == i
                                                for i, n in enumerate(parts, 1))


def inspect_group(root, folder, parts, complete, loc, cache):
    path = folder / parts[0]
    source = loc["source"]
    files = [str((folder / n).relative_to(root)) for n in parts]
    stamps = [stamp(root, folder / n, source) for n in parts]
    old = cache.get(files[0])
    # Older model rows need one scan to check drafts and unsupported types across every shard.
    if old and old["files"] == files and old["stamps"] == stamps and (
            old.get("kind") != "model" or ("unknown_why" in old and "draft" in old)):
        return old
    row = dict(id="lib:" + hashlib.sha256((loc["id"] + files[0]).encode()).hexdigest()[:32],
               library=True, files=files, stamps=stamps, size=sum(s[2] for s in stamps),
               modified=max(s[3] for s in stamps) / 1e9, kind="unsupported", name=path.name)
    if source == "Ollama" and Path(files[0]).parts[0] == "manifests":
        return dict(row, name=path.parent.name + ":" + path.name, kind="managed")
    if not complete or path.name.lower().endswith((".part", ".incomplete")):
        return dict(row, kind="incomplete")
    if path.suffix.lower() != ".gguf" and source != "Ollama":
        return row
    try:
        parameters, unknown, draft = 0, set(), ""
        for i, name in enumerate(parts):
            header = gguf.read_file(folder / name)
            parameters += header["__parameters__"]
            unknown.update(header.get("__unknown_types__", []))
            draft = draft or gguf.draft_why(header.get("general.architecture"))
            if (header["__need_bytes__"] > stamps[i][2] or header.get("split.count", len(parts)) != len(parts)
                    or header.get("split.no", i) != i):
                return dict(row, kind="incomplete")
            if not i:
                meta = header
        row.update(details(path, meta), parameters=parameters, draft=draft, unknown_why=gguf.unknown_why(sorted(unknown)))
        if not row["maker"] and source == "Hugging Face":
            row["maker"] = next((p.split("--")[1] for p in path.parts if p.startswith("models--")), "")
        if not row["maker"] and source == "LM Studio" and len(Path(files[0]).parts) >= 3:
            row["maker"] = Path(files[0]).parts[0]
        if local_models.is_projector(path.name) or row["arch"] == "clip":
            row["kind"] = "projector"
        elif gguf.shape(meta):
            row.update(kind="model", shape=gguf.shape(meta), fingerprint=sample(path))
    except (gguf.GGUFError, TypeError, ValueError, OverflowError):
        pass
    return row


class Library:
    def __init__(self, app):
        self.app = app
        self.db = state.path().with_suffix(".library.sqlite3")
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.worker = None
        self.error = ""
        self.count = 0
        self.samples = {}
        self.roots = {}
        self.favourites = set()
        if self.db.exists():
            with closing(sqlite3.connect(self.db)) as db:
                for key, raw in db.execute("SELECT id, snapshot FROM catalogue"):
                    if key == "stars":
                        self.favourites = set(json.loads(raw))
                    else:
                        self.roots[key] = json.loads(raw)

    def save(self, key, value):
        self.db.parent.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS catalogue(id TEXT PRIMARY KEY, snapshot TEXT)")
            if value is None:
                db.execute("DELETE FROM catalogue WHERE id=?", (key,))
            else:
                db.execute("INSERT OR REPLACE INTO catalogue VALUES (?,?)", (key, json.dumps(value)))

    def stores(self):
        return local_models.stores_for(self.app.probe) + [
            ("Lemonade", Path(self.app.probe.home) / ".cache/lemonade")]

    def register(self, body):
        path = checked(Path(body.get("path", "")))
        single = path.name if path.is_file() else ""
        if single and not single.lower().endswith((".gguf", ".safetensors", ".onnx", ".bin", ".pt")):
            raise ValueError("Choose a model file or its enclosing folder.")
        root = path.parent if single else path
        if not root.is_dir():
            raise ValueError("Choose a folder or a model file.")
        if root == self.app.ms.models_dir():
            raise ValueError("Launchpad already checks its models folder.")
        if any(l["path"] == str(root) and l["single"] == single for l in self.roots.values()):
            raise ValueError("Already added. Use Scan folder.")
        source = next((s for s, d in self.stores() if root.is_relative_to(d)), "Custom")
        st = root.stat()
        loc = dict(id=secrets.token_hex(12), path=str(root), identity=[st.st_dev, st.st_ino],
                   single=single, recursive=body.get("recursive", True) is True, source=source,
                   external=body.get("external") is True, enabled=True, rows=[], scanned=0)
        if os.name == "nt" and not root.drive.startswith("\\\\"):
            for volume in os.listvolumes():
                try:
                    mounts = os.listmounts(volume)
                except OSError:
                    continue
                if root.anchor in mounts:
                    loc.update(volume=volume, relative=str(root.relative_to(root.anchor)))
                    break
        self.save(loc["id"], loc)
        self.roots[loc["id"]] = loc
        return loc

    @contextmanager
    def destination(self):
        loc = next((l for l in list(self.roots.values()) if l.get("default")), None)
        target = None
        if loc:
            if not loc["enabled"]:
                raise ValueError("Enable your download location in Settings.")
            target = checked(root_for(loc) / loc["downloads"])
            st = target.stat()
            if [st.st_dev, st.st_ino] != loc["download_identity"]:
                raise ValueError("Download folder changed. Check Settings.")
        token = downloads.destination.set(target)
        try:
            yield
        finally:
            downloads.destination.reset(token)

    def set_default(self, key):
        if key:
            loc = self.roots[key]
            if loc["single"] or loc["source"] != "Custom" or not loc["enabled"]:
                raise ValueError("Choose an enabled personal folder.")
            root = root_for(loc)
            if any(root.resolve().is_relative_to(d.resolve()) for _, d in self.stores()):
                raise ValueError("Application storage is read-only.")
            if not loc.get("downloads"):
                folder = root / ("Launchpad-" + key[:8])
                folder.mkdir()
                st = folder.stat()
                loc.update(downloads=folder.name, download_identity=[st.st_dev, st.st_ino])
        for loc in self.roots.values():
            loc["default"] = loc["id"] == key
            self.save(loc["id"], loc)

    def projector(self, path):
        for loc in list(self.roots.values()):
            if not loc["enabled"]:
                continue
            try:
                root = root_for(loc)
                if not path.is_relative_to(root):
                    continue
                want = "mmproj-" + path.name
                repo = local_models.source_for(path)
                for r in loc["rows"]:
                    file = root / r["files"][0]
                    if (r["kind"] == "projector" and file.parent == path.parent
                            and stamp(root, file, loc["source"]) == r["stamps"][0]
                            and (file.name == want or (repo and local_models.source_for(file) == repo))):
                        return file
            except (OSError, ValueError):
                continue
        return None

    def scan(self, locations):
        for loc in locations:
            if not loc["enabled"] or self.cancel.is_set():
                continue
            try:
                root = root_for(loc)
                rows = []
                cache = {r["files"][0]: r for r in loc["rows"]}
                pending = [root]
                while pending:
                    folder = checked(pending.pop())
                    names = []
                    for p in folder.iterdir():
                        if self.cancel.is_set():
                            return
                        if p.is_junction():
                            continue
                        if p.is_symlink() and loc["source"] != "Hugging Face":
                            continue
                        if p.is_dir():
                            if (loc["recursive"] or p.name == loc.get("downloads")) and not loc["single"] and not p.is_symlink() and not p.is_mount():
                                pending.append(p)
                        elif p.is_file():
                            names.append(p.name)
                    batches = groups(names)
                    if loc["source"] == "Ollama" and folder.name == "blobs":
                        batches = (([n], True) for n in names if n.startswith("sha256-"))
                    if loc["source"] == "Ollama" and folder.is_relative_to(root / "manifests"):
                        batches = (([n], True) for n in names)
                    for parts, complete in batches:
                        if self.cancel.is_set():
                            return
                        if loc["single"] and loc["single"] not in parts:
                            continue
                        self.count += 1
                        try:
                            row = inspect_group(root, folder, parts, complete, loc, cache)
                        except (ValueError, FileNotFoundError):
                            continue
                        if loc["source"] != "Ollama" or row["kind"] != "unsupported":
                            rows.append(dict(row, repo=local_models.source_for(folder / parts[0])))
                root_for(loc)
                logging.info("Library scan %s: %d results", root, len(rows))
                with self.lock:
                    if not self.cancel.is_set():
                        updated = dict(loc, rows=rows, scanned=time.time())
                        self.save(loc["id"], updated)
                        self.roots[loc["id"]] = updated
            except (OSError, ValueError, sqlite3.Error) as e:
                self.error = f"Could not scan {loc['path']}. {e}"
                logging.warning("%s", self.error)

    def locations(self):
        result = []
        for loc in list(self.roots.values()):
            item = {k: v for k, v in loc.items() if k != "rows"}
            unique = {tuple(s[:2]): s[2] for r in loc["rows"] for s in r["stamps"]}
            item.update(count=len({tuple(r["stamps"][0][:2]) for r in loc["rows"]}),
                        size=sum(unique.values()), online=False)
            if not loc["enabled"]:
                result.append(item)
                continue
            try:
                root = root_for(loc)
                item.update(path=str(root), free=shutil.disk_usage(root).free, online=True)
            except (ValueError, OSError):
                pass
            result.append(item)
        return result

    def resolve(self, mid):
        for loc in list(self.roots.values()):
            if loc["enabled"]:
                for r in loc["rows"]:
                    if r["id"] == mid and r["kind"] == "model":
                        if r.get("draft"):
                            raise ValueError(r["draft"])
                        if r.get("unknown_why"):         # every part's types: the official llama-server stops on it
                            raise ValueError(r["unknown_why"])
                        root = root_for(loc)
                        for name, old in zip(r["files"], r["stamps"]):
                            if stamp(root, root / name, loc["source"]) != old:
                                raise ValueError("The file changed. Scan this folder again.")
                        if "draft" not in r or "unknown_why" not in r:
                            # A saved group can be started before its first scan after an upgrade.
                            info = local_models.describe_model(root, r["files"])
                            if why := info.get("draft") or info.get("unknown_why"):
                                raise ValueError(why)
                        return root / r["files"][0], r["name"]
        raise ValueError("Model unavailable. Check Model locations.")

    def inventory(self, rows):
        seen, samples = set(), {}
        for r in rows:
            r.update(source="Launchpad", path=str(self.app.ms.models_dir() / r["id"]))
            try:
                path = Path(r["path"])
                if r["kind"] == "model" and not r["header_error"] and not path.is_symlink():
                    stat = path.stat()
                    key = (path, stat.st_ino, stat.st_size, stat.st_mtime_ns)
                    if key not in self.samples:
                        self.samples[key] = sample(path)
                    r["fingerprint"] = self.samples[key]
                for name in r["files"]:
                    st = (self.app.ms.models_dir() / name).stat()
                    seen.add((st.st_dev, st.st_ino))
            except OSError:
                pass
        locations = self.locations()
        for loc in locations:
            if not loc["enabled"]:
                continue
            for record in self.roots.get(loc["id"], {}).get("rows", []):
                keys = {tuple(s[:2]) for s in record["stamps"]}
                if keys <= seen:
                    continue
                seen.update(keys)
                path = Path(loc["path"]) / record["files"][0]
                r = dict(record, source=loc["source"], external=loc["external"], path=str(path),
                         offline=not loc["online"])
                rows.append(r)
        projectors = {Path(r["path"]) for r in rows if r["kind"] == "projector"}
        repos = {(Path(r["path"]).parent, r["repo"]) for r in rows if r["kind"] == "projector" and r.get("repo")}
        budget = hf_discover.budget_mb(self.app.hw)
        server = self.app.ms.find_llama_server() if rows else ""
        engine = bool(server and self.app._server_version(server)[0])
        active_part = None
        for r in rows:
            shape = r.pop("shape", None)
            r.pop("stamps", None)
            if fingerprint := r.pop("fingerprint", None):
                other = samples.setdefault((r["size"], fingerprint), r)
                if other is not r:
                    r["duplicate"] = other["duplicate"] = True
            r["favourite"] = r["id"] in self.favourites
            if shape:
                r.update(layers=shape["n_layer"], train_ctx=shape["train_ctx"])
                r["memory"] = gguf.estimate(shape, r["size"], 2048)["need_mb"]
                p = Path(r["path"])
                r["vision"] = p.with_name("mmproj-" + p.name) in projectors or (p.parent, r.get("repo")) in repos
            if r.get("offline"):
                status = "Storage offline"
            elif r["kind"] == "link":
                status = "Shortcut: cannot start"              # local_models.LINK_WHY says why
            elif r["kind"] in ("partial", "incomplete") and r["path"].lower().endswith(".gguf.part"):
                # Added folders (including old snapshots) file these under "incomplete".
                r["kind"] = "partial"
                if active_part is None:
                    active_part = state.active_part()
                status = "Downloading" if active_part == state.part_id(Path(r["path"])) else "Unfinished download"
            elif r["kind"] == "incomplete":
                status = "Missing model components"
            elif r["kind"] == "managed":
                status = "Managed by another application"
            elif r["kind"] == "projector":
                status = "Image support"
            elif r["kind"] != "model" or r.get("header_error"):
                status = "Incompatible format"
            elif r.setdefault("draft", gguf.draft_why(r.get("arch"))):
                status = "Speed-up draft only"                 # llama-server runs it only next to its target model
            elif r.setdefault("unknown_why", ""):
                status = "Needs another llama.cpp build"       # a tensor type the official llama-server stops on
            elif not engine:
                status = "llama.cpp unavailable"
            elif shape and r["memory"] > budget:
                status = "Insufficient hardware"
            else:
                status = "Ready to run"
            r["availability"] = status
        return [[l["id"], l["online"], l["enabled"], l["scanned"], l["path"]] for l in locations]

    def browse(self, raw):
        if not raw:
            return dict(folders=os.listdrives() if os.name == "nt" else ["/", str(Path.home())], files=[])
        root = checked(Path(raw))
        dirs, files = [], []
        for p in root.iterdir():
            if p.is_symlink() or p.is_junction():
                continue
            if p.is_dir():
                dirs.append(str(p))
            elif p.suffix.lower() in (".gguf", ".safetensors", ".onnx"):
                files.append(str(p))
        return dict(folders=sorted(dirs), files=sorted(files), parent=str(root.parent))

    def action(self, body):
        try:
            action, key = body.get("action"), body.get("id")
            if action == "browse":
                return 200, self.browse(body.get("path"))
            with self.lock:
                busy = self.worker and self.worker.is_alive()
                if action == "cancel":
                    self.cancel.set()
                    self.error = "Scan cancelled. Previous results kept for unfinished folders."
                elif action == "favourite" and isinstance(key, str):
                    if len(key) > 1024:
                        raise ValueError("Invalid favourite.")
                    self.favourites.symmetric_difference_update([key])
                    self.save("stars", sorted(self.favourites))
                elif action != "status":
                    if action in ("toggle", "remove", "default") and (self.app.model_dl.running() or self.app.vision_dl.running()):
                        return 409, {"error": "Wait for the download to finish first."}
                    if busy:
                        return 409, {"error": "Wait for the scan or cancel it first."}
                    if action == "add":
                        key = self.register(body)["id"]
                    if key is not None and key not in self.roots:
                        raise ValueError("Unknown location.")
                    if action in ("scan", "add"):
                        targets = [self.roots[key]] if key else list(self.roots.values())
                        self.count, self.error = 0, ""
                        self.cancel.clear()
                        self.worker = threading.Thread(target=self.scan, args=(targets,), daemon=True)
                        self.worker.start()
                    elif action == "default":
                        self.set_default(key)
                    elif action == "remove":
                        self.save(key, None)
                        del self.roots[key]
                    elif action in ("toggle", "recursive"):
                        field = "enabled" if action == "toggle" else action
                        loc = self.roots[key]
                        loc[field] = not loc[field]
                        self.save(key, loc)
                    else:
                        raise ValueError("Unknown action.")
            return 200, dict(managed=str(self.app.ms.models_dir()), locations=self.locations(), scanning=bool(self.worker and self.worker.is_alive()),
                             count=self.count, warning=self.error,
                             stores=[dict(source=s, path=str(d)) for s, d in self.stores() if d.is_dir()])
        except (KeyError, TypeError, OSError, ValueError, sqlite3.Error) as e:
            return 400, {"error": str(e)}
