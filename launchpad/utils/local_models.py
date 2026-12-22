"""local-ai-launchpad: what is in the models folder, and deleting a model from it ("My models" on the setup page).

Python standard library only. Deleting is the one destructive thing the page can do, so it is kept small:
  - only an id that scan() itself listed can be deleted; the browser never sends a path
  - every file removed is a direct child of the models folder (checked on the path itself, not on where a link
    points: deleting a link removes the link, never the file it points to)
  - what goes is the model's own files: every part of a split model, its .source record and its unfinished .part
"""
from __future__ import annotations

from pathlib import Path

import gguf

NOT_HERE = "That file is not in the models folder (reload the page)."
# A symbolic link in the models folder is not started (library.py starts only real files, checked where they are), but it
# is a shortcut, not a broken model: it says so, and Clean up leaves it alone.
LINK_WHY = ("This is a shortcut (a symbolic link) to a file in another place. Launchpad does not start a model through "
            "a shortcut: it can lead outside the folders you chose, and it can be changed to point at another file. To "
            "use the model, add the folder of the original file in Model locations.")


def source_for(path: Path) -> str:
    rec = path.with_name(path.name + ".source")
    try:
        if rec.is_symlink() or not rec.is_file() or rec.stat().st_size > 4096:
            return ""
        return rec.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def file_size(path) -> int:
    """Size of a file in bytes, 0 when it cannot be read."""
    return _size(Path(path))


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


_DESCRIBED: dict = {}                                        # path and file identity -> gguf.describe


def describe(path) -> dict:
    """gguf.describe, remembered while the file is unchanged: the header includes the vocabulary, a few megabytes to
    read past. The scan and the setup page share it, so one listing reads each header once."""
    try:
        st = Path(path).stat()
    except OSError:
        return gguf.describe(path)
    key = (str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    if key not in _DESCRIBED:
        _DESCRIBED[key] = gguf.describe(path)
    return _DESCRIBED[key]


def describe_model(folder: Path, files: list) -> dict:
    """Keep the first header's model metadata and check drafts and tensor support across all shards."""
    first = describe(folder / files[0])
    draft = first.get("draft", "")
    unknown = set(first.get("unknown_types", []))
    for name in files[1:]:
        if name.lower().endswith(".gguf"):                 # scan also includes .source and .part records
            part = describe(folder / name)
            draft = draft or part.get("draft", "")
            unknown.update(part.get("unknown_types", []))
    if not unknown and not draft:
        return first
    types = sorted(unknown)
    return dict(first, draft=draft, unknown_types=types, unknown_why=gguf.unknown_why(types))


def _need(path: Path) -> int:
    """How long this .gguf file must be, from its tensor table; 0 when the header cannot say (never a guess)."""
    return describe(path).get("need_bytes", 0) if path.exists() else 0


def _cut_short(d: Path, files: list) -> int:
    """The bytes a model needs when any of its files ends before its last tensor does, else 0."""
    needs = [(_need(d / f), _size(d / f)) for f in files]
    return sum(max(n, s) for n, s in needs) if any(s < n for n, s in needs) else 0


def is_projector(name: str) -> bool:
    """A vision projector (mmproj) file: llama.cpp loads it next to a model, it is not a model itself."""
    return "mmproj" in name.lower()


def scan(models_dir) -> list:
    """Everything in the folder that is part of a model -> [{id, kind, files, size, need, repo, modified}], largest
    first. kind: model | incomplete (a split model with parts missing, or a file that ends before its last tensor:
    need is then the size it should have) | projector | partial (an unfinished download) | link (a symbolic link: it
    does not start, and why says so)."""
    d = Path(models_dir)
    try:
        names = sorted(p.name for p in d.iterdir() if p.is_file() or p.is_symlink())
    except OSError:
        return []
    have, out, sets = set(names), [], {}
    for name in names:
        low = name.lower()
        if low.endswith(".gguf.part"):
            out.append({"id": name, "kind": "partial", "files": [name], "size": _size(d / name), "repo": "",
                        "modified": _mtime(d / name)})
            continue
        if not low.endswith(".gguf"):
            continue
        m = gguf.SHARD.match(name)
        if m:
            sets.setdefault((m.group("stem"), m.group("total")), []).append(name)
            continue
        out.append({"id": name, "kind": "projector" if is_projector(name) else "model", "files": [name],
                    "size": _size(d / name), "repo": source_for(d / name), "modified": _mtime(d / name)})
    for (stem, total), parts in sets.items():
        first = f"{stem}-00001-of-{total}.gguf"
        parts = sorted(parts)
        complete = len(parts) == int(total) and first in parts and all(
            int(gguf.SHARD.match(p)["n"]) == i for i, p in enumerate(parts, 1))
        out.append({"id": parts[0], "kind": "model" if complete else "incomplete", "files": parts,
                    "size": sum(_size(d / p) for p in parts), "repo": source_for(d / parts[0]),
                    "modified": max(_mtime(d / p) for p in parts)})
    for e in out:                                           # a file cut short cannot load, whatever its name says
        if any((d / f).is_symlink() for f in e["files"]):
            e["kind"], e["why"] = "link", LINK_WHY
        e["need"] = _cut_short(d, e["files"]) if e["kind"] == "model" else 0
        if e["need"]:
            e["kind"] = "incomplete"
    for e in out:                                           # each model's own records go with it
        extra = [f + ".source" for f in e["files"] if f + ".source" in have]
        extra += [f + ".part" for f in e["files"] if f + ".part" in have and e["kind"] != "partial"]
        e["files"] = e["files"] + extra
    return sorted(out, key=lambda e: (-e["size"], e["id"]))


def stores_for(probe):
    home = Path(probe.home)
    # Lemonade and other clients share this store. Do not attribute a cached file to one of them.
    hf_home = Path(probe.env.get("HF_HOME") or home / ".cache/huggingface")
    hub = Path(probe.env.get("HF_HUB_CACHE") or hf_home / "hub")
    stores = [("LM Studio", home / ".lmstudio/models"),
              ("LM Studio", home / ".cache/lm-studio/models"),
              ("Hugging Face", hub),
              ("Ollama", home / ".ollama/models")]
    if probe.system == "Linux":
        stores.append(("Ollama", Path("/usr/share/ollama/.ollama/models")))
    if probe.env.get("OLLAMA_MODELS"):
        stores.append(("Ollama", Path(probe.env["OLLAMA_MODELS"])))
    return stores


def external_models(probe, managed) -> tuple:
    """Check only known model stores, at bounded depths. Report names without opening third-party files."""
    rows, searched, seen = [], [], set()
    for source, folder in stores_for(probe):
        before = len(rows)
        if source == "Ollama":
            folder = folder / "manifests"
            patterns = ["*/*/*/*"]
        elif source == "Hugging Face":
            patterns = ["models--*/snapshots/*/*.gguf", "models--*/snapshots/*/*/*.gguf"]
        else:
            patterns = ["*.gguf", "*/*.gguf", "*/*/*.gguf"]
        for pattern in patterns:
            for file in sorted(folder.glob(pattern)):
                if not file.is_file() or file.parent == managed:
                    continue
                parts = file.relative_to(folder).parts
                if source == "Ollama":
                    registry, owner, model, tag = parts
                    prefix = "" if registry == "registry.ollama.ai" else registry + "/"
                    name = prefix + ("" if owner == "library" else owner + "/") + model + ":" + tag
                else:
                    shard = gguf.SHARD.match(file.name)
                    if is_projector(file.name) or (shard and shard.group("n") != "00001"):
                        continue
                    if source == "Hugging Face":
                        # Revision directories may share a blob. List the logical repo/file once.
                        parts = (parts[0].removeprefix("models--").replace("--", "/"), *parts[3:])
                    name = "/".join(parts)
                if (source, name) in seen:
                    continue
                seen.add((source, name))
                rows.append({"source": source, "name": name})
        searched.append({"where": str(folder), "count": len(rows) - before})
    return rows, searched


def projector_for(models_dir, model_id: str) -> str:
    """The vision projector downloaded from the same Hugging Face repo as this model -> its file name, or "".
    Pairing is by the .source record both files carry; a file dropped in by hand has none, so it is never guessed."""
    d = Path(models_dir)
    repo = source_for(d / model_id) if model_id and model_id == Path(model_id).name else ""
    if not repo:
        return ""
    return next((e["id"] for e in sorted(scan(d), key=lambda e: e["id"])
                 if e["kind"] == "projector" and e["repo"] == repo), "")


def _inside(models_dir: Path, name: str) -> bool:
    """A plain file name whose path is a direct child of the folder (the link itself, not its target)."""
    if not name or name != Path(name).name or name in (".", ".."):
        return False
    return (models_dir / name).parent.resolve() == models_dir.resolve()


def delete(models_dir, entry_id: str) -> tuple:
    """Delete one entry that scan() lists -> (names removed, "" or why nothing was removed)."""
    d = Path(models_dir)
    return _remove(d, next((e for e in scan(d) if e["id"] == entry_id), None) if isinstance(entry_id, str) else None)


def _remove(d: Path, entry) -> tuple:
    """delete() for an entry of scan(d), or None when it lists none."""
    if entry is None or not all(_inside(d, f) for f in entry["files"]):
        return [], NOT_HERE
    removed = []
    for name in entry["files"]:
        try:
            (d / name).unlink()
            removed.append(name)
        except FileNotFoundError:
            continue
        except OSError as e:
            return removed, f"Could not delete {name}: {e}"
    return removed, ""


def _unique_ids(ids) -> tuple:
    """(distinct str ids in order, the rest as text for reporting). A non-str id is never looked up, let alone a path."""
    seen, good, bad = set(), [], []
    for i in ids or []:
        if not isinstance(i, str):
            if repr(i) not in bad:
                bad.append(repr(i))
        elif i not in seen:
            seen.add(i)
            good.append(i)
    return good, bad


def plan_delete(models_dir, ids) -> dict:
    """What deleting these ids would remove, touching nothing -> {items: [{id, files, size}], total, missing}.
    An id scan() does not list (or that is not a string) goes to missing; the same id twice counts once."""
    d = Path(models_dir)
    good, bad = _unique_ids(ids)
    listed = {e["id"]: e for e in scan(d)}
    items, missing = [], list(bad)
    for i in good:
        e = listed.get(i)
        if e is None or not all(_inside(d, f) for f in e["files"]):
            missing.append(i)
            continue
        items.append({"id": i, "files": list(e["files"]), "size": e["size"]})
    return {"items": items, "total": sum(i["size"] for i in items), "missing": missing}


def delete_many(models_dir, ids) -> dict:
    """Delete each id as delete() does -> {removed: [name], freed: bytes, errors: {id: why}}. One failure never stops
    the others; freed counts only files that were actually removed (sizes are read before they go). The folder is read
    once: reading it again for each id took most of the time."""
    d = Path(models_dir)
    good, bad = _unique_ids(ids)
    out = {"removed": [], "freed": 0, "errors": {b: NOT_HERE for b in bad}}
    listed = {e["id"]: e for e in scan(d)} if good else {}
    for i in good:
        files = listed[i]["files"] if i in listed else []
        sizes = {f: _size(d / f) for f in files}
        removed, error = _remove(d, listed.get(i))
        if not removed and not error and not set(files) <= set(out["removed"]):
            error = NOT_HERE                                # gone since the folder was read, and not by this call
        out["removed"] += removed
        out["freed"] += sum(sizes.get(n, 0) for n in removed)
        if error:
            out["errors"][i] = error
    return out


def leftovers(models_dir) -> list:
    """Unfinished downloads and incomplete models: junk that can be cleared in one go."""
    return [e for e in scan(models_dir) if e["kind"] in ("partial", "incomplete")]


def cleanup(models_dir) -> dict:
    """Delete every leftover(), nothing else -> same shape as delete_many."""
    return delete_many(models_dir, [e["id"] for e in leftovers(models_dir)])
