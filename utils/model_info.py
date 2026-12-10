#!/usr/bin/env python3
"""The facts a person needs before downloading a model, kept on disk so the page works offline.

Pure logic (overhaul plan 4.2): the caller fetches the Hugging Face answer and hands it in, so this module has
no network and starts no program. The only thing it writes is one small JSON file per repo, inside the folder
it is given, through hardware.write_atomic (never a half-written file).

Unknown values are None, never guessed. Whatever the hub sends is untrusted: a field with the wrong type is
treated as missing, never as an error.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import hardware
import hf_discover

# Quantization names as they appear in GGUF file names: Q4_K_M, IQ3_XS, Q8_0, F16, BF16 (also lower-case).
_QUANT = re.compile(r"(?<![A-Za-z0-9])((?:IQ|Q)\d(?:_[A-Z0-9]+)+|BF16|F16|F32)(?![A-Za-z0-9_])", re.I)
# "owner/name" and nothing else: no dots-only parts, no separators, no spaces, no drive letters (hf_discover's rule).
_REPO = hf_discover.REPO
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_LICENSE_TAG = "license:"

# pipeline_tag -> what the model takes in. Only tags that say so; anything else stays unknown.
_MODALITIES = {"text-generation": ["text"], "text2text-generation": ["text"],
               "image-text-to-text": ["text", "image"], "visual-question-answering": ["text", "image"]}


def _int(value):
    """A real integer (not a bool, not text) or None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str(value):
    return value if isinstance(value, str) and value.strip() else None


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def quant_from_name(name) -> str | None:
    """Q4_K_M out of 'Qwen3-4B-Q4_K_M.gguf' (upper-cased), or None when the name does not say."""
    if not isinstance(name, str):
        return None
    found = _QUANT.findall(name)
    return found[-1].upper() if found else None


def _languages(card: dict):
    lang = card.get("language")
    if isinstance(lang, str) and lang.strip():
        return [lang]
    if isinstance(lang, list):
        out = [x for x in lang if isinstance(x, str) and x.strip()]
        return out or None
    return None


def _license(card: dict, tags: list):
    lic = _str(card.get("license"))
    if lic:
        return lic
    for t in tags:
        if t.startswith(_LICENSE_TAG) and len(t) > len(_LICENSE_TAG):
            return t[len(_LICENSE_TAG):]
    return None


def _gated(raw):
    if raw is False:
        return False
    if raw is True or raw in ("auto", "manual"):
        return True
    return None


def normalize(hf_json, catalog_row=None, gguf_shape=None) -> dict:
    """One flat, predictable record from whatever we know. `hf_json` is the hub's model answer (or None when
    it could not be asked), `catalog_row` a models.catalog row, `gguf_shape` what gguf.py read from a local
    file. Anything that is not known is None."""
    hub = hf_json if isinstance(hf_json, dict) and hf_json else None
    row = _dict(catalog_row)
    shape = _dict(gguf_shape)
    h = hub or {}
    card = _dict(h.get("cardData"))
    gg = _dict(h.get("gguf"))
    tags_raw = h.get("tags")
    hub_tags = [t for t in tags_raw if isinstance(t, str)] if isinstance(tags_raw, list) else []

    repo = _str(h.get("id")) or _str(row.get("repo"))
    file_name = _str(row.get("file"))
    quant = quant_from_name(file_name)
    siblings = h.get("siblings") if isinstance(h.get("siblings"), list) else []
    ggufs = [s for s in siblings if isinstance(s, dict) and isinstance(s.get("rfilename"), str)
             and s["rfilename"].lower().endswith(".gguf")]
    if quant is None and len(ggufs) == 1:
        quant = quant_from_name(ggufs[0]["rfilename"])

    size = _int(row.get("size"))
    if not size or size < 0:
        size = None
        for s in ggufs:
            if file_name and s["rfilename"] == file_name and _int(s.get("size")) and s["size"] > 0:
                size = s["size"]

    total = gg.get("total")
    params_b = round(total / 1e9, 1) if isinstance(total, (int, float)) and not isinstance(total, bool) \
        and total > 0 else None
    updated = h.get("lastModified")
    updated = updated[:10] if isinstance(updated, str) and _DATE.match(updated) else None
    pipeline = h.get("pipeline_tag")
    row_tags = row.get("tags")

    return {
        "repo": repo,
        "license": _license(card, hub_tags),
        "params_b": params_b,
        "quant": quant,
        "context": _int(gg.get("context_length")) or _int(shape.get("train_ctx")),
        "arch": _str(gg.get("architecture")) or _str(shape.get("arch")),
        "languages": _languages(card),
        "modalities": _MODALITIES.get(pipeline) if isinstance(pipeline, str) else None,
        "gated": _gated(h.get("gated")),
        "downloads": _int(h.get("downloads")),
        "likes": _int(h.get("likes")),
        "updated": updated,
        "size_bytes": size,
        "summary": _str(row.get("note")),
        "tags": [t for t in row_tags if isinstance(t, str)] if isinstance(row_tags, list) else [],
        "source": "hub" if hub else "catalog",
    }


def fit_detail(info, hw) -> dict:
    """Where it would run on this computer, in plain words -> {fits: gpu|cpu|tight|no|unknown, why}.
    Uses hf_discover.fit, the rule the wizard also uses, so the page and the wizard always agree. A size of 0 is
    unknown, never a fit."""
    size = _int(_dict(info).get("size_bytes"))
    if not size or size <= 0:
        return {"fits": "unknown", "why": "The download size is not known, so there is no way to say if it fits."}
    fits = hf_discover.fit(size, hw)
    gb = size / 1073741824
    ram = hardware.gb(hw.ram_mb)
    why = {"gpu": f"About {gb:.1f} GB: fits in your graphics memory, so it should run fast.",
           "cpu": f"About {gb:.1f} GB: fits in your {ram} GB of memory and will run on the processor.",
           "tight": f"About {gb:.1f} GB: it fits in memory but only just; close other programs and expect slow replies.",
           "no": f"About {gb:.1f} GB: not enough memory on this computer ({ram} GB). Pick a smaller model or quantization."
           }[fits]
    return {"fits": fits, "why": why}


def cache_path(root, repo) -> Path:
    """The one file for `repo` inside `root`. Raises ValueError for anything but a plain 'owner/name'."""
    if not isinstance(repo, str) or not _REPO.fullmatch(repo) or ".." in repo:
        raise ValueError(f"not a plain owner/name repo id: {repo!r}")
    # '~' cannot occur in a repo id, so two different repos never share a file name.
    return Path(root) / (repo.replace("/", "~") + ".json")


def save(root, info, now=None) -> Path:
    """Write `info` (and when) under `root`, atomically. Returns the file written."""
    path = cache_path(root, _dict(info).get("repo"))
    saved_at = int(time.time() if now is None else now)
    path.parent.mkdir(parents=True, exist_ok=True)
    hardware.write_atomic(path, json.dumps({"saved_at": saved_at, "info": info}, indent=2, sort_keys=True))
    return path


def load(root, repo):
    """{info, saved_at} from the cache, or None when there is none or it is damaged."""
    try:
        data = json.loads(cache_path(root, repo).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("info"), dict) or _int(data.get("saved_at")) is None:
        return None
    return {"info": data["info"], "saved_at": data["saved_at"]}


def age_text(saved_at, now=None) -> str:
    """'3 days ago' for the page's offline copy; 'never' when nothing was saved."""
    if _int(saved_at) is None and not isinstance(saved_at, float):
        return "never"
    secs = max(0, int((time.time() if now is None else now) - saved_at))
    for unit, span in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= span:
            n = secs // span
            return f"{n} {unit}{'' if n == 1 else 's'} ago"
    return "just now"
