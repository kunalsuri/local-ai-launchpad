"""local-ai-launchpad: the model barometer.

What is new on Hugging Face from the model makers, from the GGUF quantizers and among all GGUF repos (trending), and can
THIS machine run it?

The page asks for nothing when it opens: load() and view() only read the last snapshot. A refresh (one click) asks
the Hub for a few listings (about REQUEST_BUDGET requests in all), joins the copies of each model into one row, rates
every row against this machine with the one fit engine in hf_discover, and saves a snapshot under
LP_RADAR_DIR/barometer/ (written to a temporary file, then renamed).

Hub data is untrusted: every field is type-checked, bad entries are skipped with a reason, and a model is never
matched to a maker by its NAME, only by the Hugging Face account that published it or that it was copied from.
The Ollama tab reads one web page (ollama.com's library, most pulled first) per refresh, to show what is popular.
It downloads nothing from Ollama.
Python standard library only; network only through hub's two GET helpers: the Hub's JSON (huggingface.co)
and the Ollama library page (ollama.com).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import bench
import hardware
import hf_discover
import hub
import state

FORMAT = 1                          # snapshot layout: an older or newer file is ignored
REQUEST_BUDGET = 30                 # Hub requests per refresh: listings first, then real file sizes with what is left
MAKER_LIMIT = 30                    # newest repos asked from each maker account
SOURCE_LIMIT = 40                   # trending repos asked from each quantizer
MAX_LISTING = 100                   # a listing is cut here even if the Hub ignores `limit`
MAX_SIBLINGS = 500                  # files read from one repo
TOP_N = 5                           # newest models listed per maker
TAB_N = 20                          # models listed per source tab
MAX_ROWS = 400
MAX_DEPTH = 3                       # base_model steps followed (a chain, a list, a cycle stop here)
MAX_EXTRA = 20                      # makers the user may add
SOURCES = ("unsloth", "lmstudio-community", "ggml-org")
TRENDING = "trending"               # the list id of every GGUF repo on the Hub, in trending order (any account)
TEXT_PIPELINES = frozenset({"text-generation", "image-text-to-text"})
EXPAND = ("createdAt", "trendingScore", "downloads", "likes", "tags", "cardData", "gguf", "siblings", "gated",
          "pipeline_tag")
BUDGET_USED_UP = "request budget used up"
STATE_KEY = "barometer_accounts"    # accounts the user added (comma separated), kept in the state file
OLLAMA_LIBRARY = "https://ollama.com/library?sort=popular"   # viewing only: nothing is ever downloaded from Ollama
OLLAMA_ROWS = 20                    # models shown from Ollama's most-pulled list
OLLAMA_ENV = "LP_BAROMETER_OLLAMA"  # "0" turns the Ollama tab's one request off

_BASE_TAG = re.compile(r"^base_model:(?:(quantized|finetune|adapter|merge):)?([^:\s]+)$")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_LOCK = threading.Lock()            # one refresh at a time
_progress = {"state": "idle", "message": ""}


# --- Makers ----------------------------------------------------------------------------------------------
def load_makers() -> list:
    """The makers in makers.json (a malformed entry is skipped, never fatal)."""
    try:
        data = json.loads((Path(__file__).resolve().parent / "makers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    makers = data.get("makers") if isinstance(data, dict) else None
    return [m for m in makers or [] if isinstance(m, dict) and isinstance(m.get("name"), str)
            and isinstance(m.get("accounts"), list) and m["accounts"]]


def valid_account(name) -> bool:
    """A plain Hugging Face account name (the same rules as repo names: no path or shell characters)."""
    return hub.hf_account_ok(name) and ".." not in name


def extra_accounts() -> list:
    """Accounts the user added, from the state file (never from makers.json)."""
    seen, out = set(), []
    for name in state.get(STATE_KEY).split(","):
        name = name.strip()
        if valid_account(name) and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out[:MAX_EXTRA]


def all_makers() -> list:
    """The listed makers, then the accounts the user added (no country is guessed for those)."""
    added = [{"name": a, "accounts": [a], "country": "", "region": "other", "source": f"https://huggingface.co/{a}",
              "added": True} for a in extra_accounts()]
    return load_makers() + added


def makers_by_account(makers: list) -> dict:
    return {str(a).lower(): m for m in makers for a in m["accounts"]}


_accounts_lock = threading.Lock()         # add and remove read the list, change it and write it back: one at a time


def add_account(name) -> tuple:
    """Add an account to look at -> (True, "") or (False, why not)."""
    if not valid_account(name):
        return False, "That is not a plain Hugging Face account name (letters, digits, '.', '_' and '-')."
    known = makers_by_account(load_makers()).get(name.lower())
    if known:
        return False, f"{name} is already listed (under {known['name']})."
    with _accounts_lock:
        mine = extra_accounts()
        if name.lower() in (a.lower() for a in mine):
            return False, f"{name} is already added."
        if len(mine) >= MAX_EXTRA:
            return False, f"At most {MAX_EXTRA} makers can be added. Remove one first."
        state.update({STATE_KEY: ",".join(mine + [name])})
    return True, ""


def remove_account(name) -> bool:
    with _accounts_lock:
        mine = extra_accounts()
        keep = [a for a in mine if a.lower() != str(name).lower()]
        if len(keep) == len(mine):
            return False
        state.update({STATE_KEY: ",".join(keep)})
    return True


# --- Hub JSON in, clean items out ------------------------------------------------------------------------------
def listing_url(author: str, gguf: bool, sort: str, limit: int) -> str:
    """A Hub list query: a maker's newest text models, or GGUF repos in trending order (one quantizer's, or with no
    author every account's)."""
    # No pipeline_tag: text-generation alone would leave out image-text-to-text (TEXT_PIPELINES); _row drops the rest.
    parts = ([f"author={quote(author)}"] if author else []) + (["filter=gguf"] if gguf else [])
    parts += [f"sort={sort}", "direction=-1", f"limit={limit}"] + [f"expand[]={f}" for f in EXPAND]
    return f"{hub.HF_API}/models?" + "&".join(parts)


def detail_url(repo: str) -> str:
    return f"{hub.HF_API}/models/{quote(repo, safe='/')}?blobs=true"


def _num(value, field: str, repo: str, notes: list) -> int:
    """A Hub number as an int. None is fine (0); a string or other type is noted and counted as 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not -1e18 < value < 1e18:
        if value is not None:               # Infinity, NaN (fails every comparison), 1e999: int() of them raises
            notes.append(f"{repo}: {field} is not a number, ignored")
        return 0
    return int(value)


def _siblings(value, repo: str, notes: list) -> list:
    """File entries as [{rfilename, size[, lfs: {sha256}]}]; anything else is dropped."""
    if not isinstance(value, list):
        if value is not None:
            notes.append(f"{repo}: siblings is not a list, ignored")
        return []
    out = []
    for s in value[:MAX_SIBLINGS]:
        if not isinstance(s, dict) or not isinstance(s.get("rfilename"), str):
            continue
        entry = {"rfilename": s["rfilename"], "size": _num(s.get("size"), "size", repo, notes)}
        lfs = s.get("lfs")
        if isinstance(lfs, dict) and isinstance(lfs.get("sha256"), str):
            entry["lfs"] = {"sha256": lfs["sha256"]}
        out.append(entry)
    return out


def _base_ids(tags: list, card: dict) -> tuple:
    """-> ([base model repo ids, tags first], relation). relation: quantized | finetune | adapter | merge | ''."""
    ids, kinds = [], []
    for t in tags:
        m = _BASE_TAG.match(t)
        if m:
            kinds.append(m.group(1) or "")
            ids.append(m.group(2))
    declared = card.get("base_model")
    if isinstance(declared, str):
        declared = [declared]
    ids += [x for x in declared if isinstance(x, str)] if isinstance(declared, list) else []
    clean, seen = [], set()
    for x in ids:
        x = x.strip()
        if hf_discover.REPO.fullmatch(x) and x.lower() not in seen:
            seen.add(x.lower())
            clean.append(x)
    relation = "quantized" if "quantized" in kinds else next((k for k in kinds if k), "")
    return clean, relation


LICENSE_ID = re.compile(r"[A-Za-z0-9._+-]{1,40}")


def _license(card: dict, tags: list) -> str:
    """The licence id the model card states ("apache-2.0", "other"), else the Hub's `license:` tag, else "".
    Only a short plain id is kept (the page shows it); anything else is unknown, never guessed."""
    cands = [card.get("license")] + [t[8:] for t in tags if t.startswith("license:")]
    return next((c for c in cands if isinstance(c, str) and LICENSE_ID.fullmatch(c)), "")


def _parse_item(m, notes: list):
    """One Hub list entry -> a clean item dict, or None (with a note saying why it was skipped)."""
    if not isinstance(m, dict):
        notes.append(f"a list entry was a {type(m).__name__}, not an object: skipped")
        return None
    repo = m.get("id")
    if not isinstance(repo, str) or not repo.strip() or len(repo) > 200:
        notes.append("a list entry has no usable id: skipped")
        return None
    if m.get("private") or m.get("disabled"):
        notes.append(f"{repo}: private or disabled: skipped")
        return None
    tags = []
    if isinstance(m.get("tags"), list):
        tags = [t for t in m["tags"] if isinstance(t, str)]
    elif m.get("tags") is not None:
        notes.append(f"{repo}: tags is not a list, ignored")
    card = m.get("cardData") if isinstance(m.get("cardData"), dict) else {}
    meta = m.get("gguf") if isinstance(m.get("gguf"), dict) else {}
    siblings = _siblings(m.get("siblings"), repo, notes)
    base, relation = _base_ids(tags, card)
    created = m.get("createdAt")
    return {
        "id": repo, "author": repo.split("/", 1)[0].lower() if "/" in repo else "",
        "created": created[:10] if isinstance(created, str) else "",
        "downloads": _num(m.get("downloads"), "downloads", repo, notes), "likes": _num(m.get("likes"), "likes", repo, notes),
        "trending": _num(m.get("trendingScore"), "trendingScore", repo, notes),
        "pipeline": m["pipeline_tag"] if isinstance(m.get("pipeline_tag"), str) else "",
        "gated": m.get("gated") in (True, "auto", "manual"), "tags": tags, "base": base, "relation": relation,
        "has_gguf": bool(meta) or "gguf" in tags or any(s["rfilename"].lower().endswith(".gguf") for s in siblings),
        "arch": str(meta.get("architecture") or "") if isinstance(meta.get("architecture"), str) else "",
        "ctx": _num(meta.get("context_length"), "context_length", repo, notes),
        "total_b": _num(meta.get("total"), "gguf.total", repo, notes) / 1e9, "siblings": siblings,
        "license": _license(card, tags),
    }


def parse_listing(data, cap: int = MAX_LISTING) -> tuple:
    """Hub list JSON -> (items, notes). Wrong shapes are skipped and each skip is noted. Never more than `cap` items,
    even if the Hub ignored `limit`."""
    if not isinstance(data, list):
        return [], ["the Hub did not answer with a list"]
    items, notes = [], []
    for m in data:
        if len(items) >= cap:
            notes.append(f"the listing was cut at {cap} models")
            break
        item = _parse_item(m, notes)
        if item:
            items.append(item)
    return items, notes


def clean_detail(data) -> dict:
    """A /api/models/<repo>?blobs=true answer, with every field checked, in the shape hf_discover.evaluate_repo reads."""
    data = data if isinstance(data, dict) else {}
    meta = data.get("gguf") if isinstance(data.get("gguf"), dict) else {}
    notes = []
    return {"gated": data.get("gated") in (True, "auto", "manual"), "private": bool(data.get("private")),
            "downloads": _num(data.get("downloads"), "downloads", "", notes), "likes": _num(data.get("likes"), "likes", "", notes),
            "gguf": {"architecture": meta["architecture"] if isinstance(meta.get("architecture"), str) else "",
                     "context_length": _num(meta.get("context_length"), "context_length", "", notes),
                     "total": _num(meta.get("total"), "total", "", notes)},
            "siblings": _siblings(data.get("siblings"), "", notes)}


# --- Where a model comes from ----------------------------------------------------------------------------------
def is_copy(item: dict) -> bool:
    """A GGUF repo whose base model is not marked as a finetune, adapter or merge: the same model, repackaged."""
    return item["has_gguf"] and item["relation"] in ("quantized", "")


def _account(repo: str) -> str:
    return repo.split("/", 1)[0].lower() if "/" in repo else ""


def ancestors(item: dict, index: dict, depth: int = MAX_DEPTH) -> list:
    """Base models of `item`, nearest first, at most `depth` steps up. A list of bases is followed in each branch and a
    cycle is cut (every repo is visited once)."""
    seen, order, level = {item["id"].lower()}, [], [item]
    for _ in range(depth):
        nxt = []
        for it in level:
            for base in it["base"]:
                key = base.lower()
                if key not in seen:
                    seen.add(key)
                    order.append(key)
                    if key in index:
                        nxt.append(index[key])
        level = nxt
    return order


def _trace(item: dict, index: dict, by_account: dict, depth: int, seen: set):
    """-> (maker, via, same_model) for the first base model (within `depth` steps) whose account is a known maker."""
    for base in item["base"]:
        key = base.lower()
        if key in seen:
            continue
        seen.add(key)
        maker = by_account.get(_account(key))
        if maker:
            return maker, key, is_copy(item)
        parent = index.get(key)
        hit = _trace(parent, index, by_account, depth - 1, seen) if parent and depth > 1 else None
        if hit:
            return hit[0], hit[1], hit[2] and is_copy(item)
    return None


def origin(item: dict, index: dict, by_account: dict) -> dict:
    """Who made this model? -> {maker, country, region, relation, via}.
    relation: made_by (the account is the maker's, or this is a plain copy of the maker's model), based_on (a
    finetune or merge of the maker's model) or unknown. The name of a repo is never used."""
    def result(maker, relation, via=""):
        return {"maker": maker["name"] if maker else "", "country": maker["country"] if maker else "",
                "region": maker["region"] if maker else "", "relation": relation, "via": via}
    own = by_account.get(item["author"])
    if own:
        return result(own, "made_by")
    hit = _trace(item, index, by_account, MAX_DEPTH, {item["id"].lower()})
    return result(hit[0], "made_by" if hit[2] else "based_on", hit[1]) if hit else result(None, "unknown")


def root_key(item: dict, index: dict) -> str:
    """The lower-case repo id that all copies of one model share: a copy points at its base model, and so on up
    (at most MAX_DEPTH steps, stopping at the first repo that is not itself a copy). Everything else is its own row."""
    key, cur, seen = item["id"].lower(), item, {item["id"].lower()}
    for _ in range(MAX_DEPTH):
        if not is_copy(cur):
            break
        nxt = next((b.lower() for b in cur["base"] if b.lower() not in seen), "")
        if not nxt:
            break
        seen.add(nxt)
        key, cur = nxt, index.get(nxt)
        if cur is None:
            break
    return key


# --- Fit: one row per model ---------------------------------------------------------------------------------
def speed_basis(mode: str) -> str:
    """'measured' when a speed test on this machine set the bandwidth est_tps uses for this run mode, else 'estimate'."""
    modes = ("gpu", "cpu") if mode == "partial" else (mode,)
    return "measured" if state.get_int("eff_bw") > 0 and (state.get("eff_mode") or "cpu") in modes \
        else "estimate"


def _guess_detail(item: dict, largest_b: float = 0.0):
    """What a list entry alone tells: its file sizes if it has them, else a Q4_K_M size guessed from the parameter
    count. -> (detail for evaluate_repo, guessed) or (None, True) when there is nothing to go on.
    largest_b: the largest count among the copies of the same model; a count under a tenth of it is not this model's
    (the Hub counts one file of a repo, which can be a LoRA)."""
    params = hf_discover.plausible_total_b(item["total_b"], item["id"].split("/", 1)[-1])
    if largest_b and params < largest_b / 10:
        params = largest_b
    meta = {"architecture": item["arch"], "context_length": item["ctx"], "total": int(params * 1e9)}
    if any(s["size"] > 0 for s in item["siblings"]):
        return {"gated": item["gated"], "gguf": meta, "siblings": item["siblings"]}, False
    if not params:
        return None, True
    size = int(params * 1e9 * hf_discover.quant_bits("Q4_K_M") / 8)
    return {"gated": item["gated"], "gguf": meta,
            "siblings": [{"rfilename": "guess-Q4_K_M.gguf", "size": size}]}, True


_TIER = {"": 0, "too-slow": 1, "too-big": 2}


def _trusted(author: str) -> bool:
    """A built-in quantizer (SOURCES) or an account of a maker listed in makers.json; not an account the user added."""
    a = str(author).lower()
    return a in SOURCES or any(a == str(x).lower() for m in load_makers() for x in m["accounts"])


def _preference(entry: tuple):
    """Sort key: runs well first (real file sizes before guessed ones, then a copy from a built-in source or a listed
    maker before one from any other account, then the best quality), then the fastest of the slow, then the smallest
    of those too big."""
    item, res, reason, guessed = entry
    tier = _TIER[reason]
    return (tier, guessed, not _trusted(item.get("author", "")),
            (-min(res["bits"], 8.5), res["size"]) if tier == 0 else (-res["tps"], res["need_mb"]) if tier == 1
            else (res["need_mb"], 0))


def _evaluate(candidates: list, details: dict, hw, tps_fn) -> list:
    """Every copy of one model -> [(item, result, reason, guessed)]."""
    out = []
    largest = max((hf_discover.plausible_total_b(i["total_b"], i["id"].split("/", 1)[-1]) for i in candidates), default=0.0)
    for item in candidates:
        det, guessed = (clean_detail(details[item["id"].lower()]), False) if item["id"].lower() in details \
            else _guess_detail(item, largest)
        if det is None:
            out.append((item, None, "no-size", True))
            continue
        res, reason = hf_discover.evaluate_repo(item["id"], det, hw, tps_fn, min_tps=hf_discover.USABLE_TPS,
                                                min_bytes=0 if guessed else hf_discover.MIN_MODEL_BYTES, keep_misses=True)
        out.append((item, res, reason, guessed))
    return out


def _too_big_text(need_mb: int, hw) -> str:
    """The need rounded up and what this machine can give a model (hf_discover.budget_mb: the part of RAM, or of
    graphics memory, a model may use) rounded down, so the first number is always the larger."""
    return (f"Needs about {-(-need_mb // 1024)} GB of memory; "
            f"this computer can give a model about {hf_discover.budget_mb(hw) // 1024} GB")


def _label(entries: list, hw):
    """-> (code, icon, text, chosen entry or None). code: ok slow big nogguf gated newer unknown; None = not a chat model."""
    usable = [e for e in entries if e[2] in _TIER]
    if not usable:
        reasons = {e[2] for e in entries}
        if reasons and reasons <= {"not-chat"}:
            return None
        for code, icon, text, why in (("gated", "🔑", "Accept the licence on Hugging Face first", "gated"),
                                      ("unknown", "❔", "Size not listed on Hugging Face", "no-size")):
            if why in reasons:
                return code, icon, text, None
        return "nogguf", "⏳", "No GGUF yet", None
    entry = min(usable, key=_preference)
    _, res, reason, _ = entry
    basis = speed_basis(res["mode"])
    if reason == "too-big":
        return "big", "❌", _too_big_text(res["need_mb"], hw), entry
    if res["compat"] == "unverified":
        return "newer", "🔄", "Needs a newer llama.cpp (a kind of model it may not know yet)", entry
    if reason == "too-slow":
        return "slow", "⚠️", f"Runs, but slowly: about {res['tps']} tokens/s ({basis})", entry
    return "ok", "✅", f"Runs well: about {res['tps']} tokens/s ({basis})", entry


def _downloadable(code: str, entry, details: dict) -> bool:
    """Offered only for a model that runs, from real file data, with a plain name and a published SHA-256 for every part."""
    if code not in ("ok", "slow") or entry is None or entry[3]:
        return False
    item, res = entry[0], entry[1]
    hashes = hub.hashes_of(details.get(item["id"].lower()))
    return all(hub.hf_name_ok(item["id"], path) and path in hashes for path, _ in res["files"])


def _best(entry) -> dict | None:
    if entry is None:
        return None
    item, res, _, guessed = entry
    return {"repo": item["id"], "file": "" if guessed else res["file"], "files": [] if guessed else [list(f) for f in res["files"]],
            "quant": res["quant"], "size": res["size"], "tps": res["tps"], "mode": res["mode"], "need_mb": res["need_mb"],
            "dynamic": res["dynamic"], "arch": res["arch"], "moe": res["moe"], "params_b": res["params_b"],
            "quant_note": hf_discover.quant_note(res["quant"])}


def _europe_text(o: dict) -> str:
    if o["region"] != "europe":
        return ""
    return (f"Made by {o['maker']} ({o['country']})" if o["relation"] == "made_by"
            else f"Based on a European model by {o['maker']} ({o['country']})")


def _row(key: str, name: str, original, copies: list, index: dict, by_account: dict, details: dict, hw, tps_fn):
    """One row per model, or None when it is not a text model."""
    members = [m for m in [original] + copies if m]
    pipelines = [m["pipeline"] for m in members if m["pipeline"]]
    if pipelines and not any(p in TEXT_PIPELINES for p in pipelines):
        return None
    candidates = copies + ([original] if original and original["has_gguf"] else [])
    labelled = _label(_evaluate(candidates, details, hw, tps_fn), hw) if candidates else ("nogguf", "⏳", "No GGUF yet", None)
    if labelled is None:
        return None
    code, icon, text, entry = labelled
    o = origin(members[0], index, by_account)
    dates = [m["created"] for m in members if m["created"]]
    return {
        "key": key, "name": name, "maker": o["maker"], "country": o["country"], "region": o["region"],
        "origin": o["relation"], "via": o["via"], "europe": o["region"] == "europe" and o["relation"] != "unknown",
        "europe_text": _europe_text(o) if o["relation"] != "unknown" else "",
        "created": original["created"] if original and original["created"] else min(dates, default=""),
        "downloads": sum(m["downloads"] for m in members), "likes": sum(m["likes"] for m in members),
        "license": next((m["license"] for m in members if m["license"]), ""),
        "label": code, "icon": icon, "text": text, "speed_basis": speed_basis(entry[1]["mode"]) if entry else "",
        "estimated": bool(entry and entry[3]), "best": _best(entry),
        "downloadable": _downloadable(code, entry, details),
        "sources": [{"repo": c["id"], "author": c["author"], "downloads": c["downloads"]}
                    for c in sorted(candidates, key=lambda c: -c["downloads"])],
        "families": families(name), "good_for": good_for(name),
        "moe": is_moe(name, (entry[1]["arch"] if entry else "") or next((m["arch"] for m in members if m["arch"]), ""),
                      bool(entry and entry[1]["moe"])),
        "popularity": hf_discover.popularity({"downloads": sum(m["downloads"] for m in members),
                                              "likes": sum(m["likes"] for m in members)}),
    }


# --- What the page filters on, read from whole words of the model's name ------------------------------------------
# A word is a run of letters and digits ("Qwen2.5-Coder-7B" -> qwen2, 5, coder, 7b). Matching whole words, never part
# of one, keeps 'phi' out of 'dolphin', 'story' out of 'history' and 'code' out of 'encoder'. Only the name is read:
# a model card can say anything, and the page says these come from the name.
FAMILIES = ("qwen", "llama", "deepseek", "gemma", "mistral", "phi")
GOOD_FOR = ("coding", "reasoning", "agentic", "creative", "chat")
_MISTRAL = ("mistral", "ministral", "mixtral", "devstral", "magistral", "codestral", "pixtral", "mathstral", "voxtral")
_CODE_NAMES = ("codellama", "codegemma", "codestral", "codeqwen", "devstral", "codegeex")
_WORDS = {
    "reasoning": {"reasoning", "reasoner", "thinking", "think", "r1", "qwq", "cot", "math", "mathstral", "magistral"},
    "agentic": {"agent", "agents", "agentic", "tool", "tools", "tooluse", "function", "functions", "functionary"},
    "creative": {"roleplay", "rp", "story", "stories", "storywriter", "writer", "writing", "creative", "fiction",
                 "novel", "novelist"},
    "chat": {"instruct", "chat", "it", "assistant", "conversational"},
}
# Architectures that are mixtures of experts although "moe" is not in their name.
_MOE_ARCHS = {"gpt-oss", "dbrx", "llama4", "deepseek2"}


def _words(name: str) -> list:
    return [w for w in re.split(r"[^a-z0-9]+", str(name).split("/", 1)[-1].lower()) if w]


def families(name: str) -> list:
    """The model families named in a repo name, in FAMILIES order (a distill can name two: DeepSeek and Qwen)."""
    found = set()
    for w in _words(name):
        if "qwen" in w or w.startswith("qwq"):
            found.add("qwen")
        if w.startswith("llama") or w in ("codellama", "tinyllama", "openllama"):
            found.add("llama")
        if w.startswith("deepseek"):
            found.add("deepseek")
        if "gemma" in w:
            found.add("gemma")
        if w.startswith(_MISTRAL):
            found.add("mistral")
        if re.fullmatch(r"phi\d*", w):
            found.add("phi")
    return [f for f in FAMILIES if f in found]


def good_for(name: str) -> list:
    """What a model is made for, as its name says, in GOOD_FOR order. Chat when the name says instruct, chat or it, or
    when it names nothing else; never for a base model (not tuned to follow a conversation)."""
    words = _words(name)
    found = set()
    for w in words:
        stem = w.rstrip("0123456789")
        coder = stem.endswith("coder") and not stem.endswith(("encoder", "decoder"))      # starcoder, deepcoder
        if stem in ("code", "coding") or coder or w.startswith(_CODE_NAMES):
            found.add("coding")
        for kind, vocab in _WORDS.items():
            if w in vocab or stem in vocab:
                found.add(kind)
    if not found and "base" not in words:
        found.add("chat")
    return [k for k in GOOD_FOR if k in found]


def is_moe(name: str, arch: str, engine_says: bool) -> bool:
    """A mixture of experts: hf_discover found fewer active than total parameters, the name says so (35B-A3B, 8x7B),
    or the architecture is one (qwen3moe, gpt-oss, ...). False means none of these said so."""
    n = str(name).split("/", 1)[-1].lower()
    arch = str(arch).lower()
    return bool(engine_says or "moe" in arch or arch in _MOE_ARCHS or "moe" in _words(name)
                or re.search(r"(?<![a-z0-9])\d+(?:\.\d+)?b-a\d+(?:\.\d+)?b(?![a-z0-9])", n)
                or re.search(r"(?<![a-z0-9])\d+x\d+(?:\.\d+)?b(?![a-z0-9])", n))


# --- Views, filters and sorts (the page and `launchpad radar` show the same rows) ---------------------------------
VIEWS = ("runs", "makers", "trending", "europe")
SORTS = ("list", "popular", "newest", "fastest", "smallest", "name")


def facts(row: dict) -> dict:
    """A row's filter facts; a snapshot written before they existed gets them from the name, as a refresh would."""
    best = row.get("best") or {}
    name = str(row.get("name") or row.get("key") or "")
    return {"families": row["families"] if isinstance(row.get("families"), list) else families(name),
            "good_for": row["good_for"] if isinstance(row.get("good_for"), list) else good_for(name),
            "moe": row["moe"] if isinstance(row.get("moe"), bool) else is_moe(name, best.get("arch") or "", bool(best.get("moe"))),
            "popularity": row["popularity"] if isinstance(row.get("popularity"), int)
            else hf_discover.popularity({"downloads": hf_discover.as_int(row.get("downloads")),
                                         "likes": hf_discover.as_int(row.get("likes"))})}


def matches(row: dict, search: str) -> bool:
    """Every word of the search is in the model's name, its maker, its quantization or a source repo (any case)."""
    best = row.get("best") or {}
    hay = " ".join([str(row.get("name") or ""), str(row.get("maker") or ""), str(best.get("quant") or "")]
                   + [str(s.get("repo") or "") for s in row.get("sources") or [] if isinstance(s, dict)]).lower()
    return all(w in hay for w in str(search or "").lower().split())


def _view_keys(snap: dict, view: str) -> list:
    rows, lists = snap.get("rows") or {}, snap.get("lists") or {}
    if view == "trending":                          # the whole Hub's list, then each quantizer's
        keys = list(lists.get(TRENDING) or []) + [k for s in SOURCES for k in lists.get(f"source:{s}") or []]
    elif view == "makers":
        keys = [k for lid, ks in lists.items() if lid.startswith("maker:") for k in ks]
    else:
        chosen = [r for r in rows.values() if (r.get("label") in ("ok", "slow") if view == "runs" else r.get("europe"))]
        # Newest first (same day: the more popular); for "runs", what runs well before what runs slowly.
        chosen.sort(key=lambda r: facts(r)["popularity"], reverse=True)
        chosen.sort(key=lambda r: str(r.get("created") or ""), reverse=True)
        if view == "runs":
            chosen.sort(key=lambda r: r.get("label") != "ok")
        keys = [r["key"] for r in chosen]
    return [k for i, k in enumerate(keys) if k in rows and k not in keys[:i]]


def select(snap: dict, view: str = "runs", search: str = "", family: str = "", good_for: str = "", moe: bool = False,
           gpu_only: bool = False, sort: str = "list") -> list:
    """The rows of one view, filtered, in the view's order or sorted (ties keep the view's order).
    runs: what runs well (newest first), then what runs slowly. makers: each maker's newest. trending: every GGUF repo
    on the Hub, trending first, then the quantizers' own trending lists. europe: made in Europe or based on a European model, newest first.
    Sorts: list (the view's order), popular, newest, fastest, smallest (a row with no file last), name."""
    if view not in VIEWS:
        raise ValueError(f"unknown view {view!r}; one of {', '.join(VIEWS)}")
    if sort not in SORTS:
        raise ValueError(f"unknown sort {sort!r}; one of {', '.join(SORTS)}")
    rows = snap.get("rows") or {}
    out = []
    for key in _view_keys(snap, view):
        row, f = rows[key], facts(rows[key])
        best = row.get("best") or {}
        if ((family and family not in f["families"]) or (good_for and good_for not in f["good_for"])
                or (moe and not f["moe"]) or (gpu_only and best.get("mode") != "gpu") or not matches(row, search)):
            continue
        out.append(dict(row, **f))
    if sort == "popular":
        out.sort(key=lambda r: r["popularity"], reverse=True)
    elif sort == "newest":
        out.sort(key=lambda r: str(r.get("created") or ""), reverse=True)
    elif sort == "fastest":
        out.sort(key=lambda r: (not (r.get("best") or {}), -hf_discover.as_int((r.get("best") or {}).get("tps"))))
    elif sort == "smallest":
        out.sort(key=lambda r: (not hf_discover.as_int((r.get("best") or {}).get("size")),
                                hf_discover.as_int((r.get("best") or {}).get("size"))))
    elif sort == "name":
        out.sort(key=lambda r: str(r.get("name") or "").lower())        # lower(), as the page's toLowerCase()
    return out


def _group_rows(listings: dict, makers: list, hw, tps_fn, details: dict) -> tuple:
    """Every listed repo -> ({row key: row}, {lower-case repo: its row key}): copies of one model share a row."""
    by_account = makers_by_account(makers)
    index = {}
    exclude = None if os.environ.get("INCLUDE_ALL") == "1" else hf_discover.exclude_re()
    for items in listings.values():
        for it in items:
            if not (exclude and exclude.search(it["id"])):         # as the new-model check and discover: EXCLUDE_RE
                index.setdefault(it["id"].lower(), it)
    names = {k: it["id"] for k, it in index.items()}
    for it in index.values():
        for base in it["base"]:
            names.setdefault(base.lower(), base)
    key_of = {k: (root_key(it, index) if is_copy(it) and it["base"] else k) for k, it in index.items()}
    groups = {}
    for k, it in index.items():
        g = groups.setdefault(key_of[k], {"original": None, "copies": []})
        if key_of[k] == k:
            g["original"] = it
        else:
            g["copies"].append(it)
    all_rows = {}
    for key, g in groups.items():
        row = _row(key, names.get(key, key), g["original"], g["copies"], index, by_account, details, hw, tps_fn)
        if row:
            all_rows[key] = row
    return all_rows, key_of


def _keys_in_order(items: list, key_of: dict) -> list:
    out = []
    for it in items:
        k = key_of.get(it["id"].lower())
        if k and k not in out:
            out.append(k)
    return out


def assemble(listings: dict, makers: list, hw, tps_fn, details: dict | None = None) -> dict:
    """Parsed listings -> {rows, lists, makers, overview}.
    listings: {'maker:<name>': items, 'source:<author>': items}. details: {lower-case repo: ?blobs=true answer}.
    A row is one model; its copies (unsloth, lmstudio-community, ...) are its sources. `lists` hold row keys:
    a maker's newest TOP_N (whatever the size), and each source's trending order."""
    all_rows, key_of = _group_rows(listings, makers, hw, tps_fn, details or {})
    lists, info = {}, {}
    for m in makers:
        lid = f"maker:{m['name']}"
        info[m["name"]] = _maker_info(m, listings.get(lid), key_of, all_rows)
        lists[lid] = info[m["name"]]["top"]
    for lid, items in listings.items():
        if lid.startswith("source:") or lid == TRENDING:
            lists[lid] = [k for k in _keys_in_order(items, key_of) if k in all_rows][:TAB_N]
    shown = {k for keys in lists.values() for k in keys}
    rows = {k: all_rows[k] for k in all_rows if k in shown}
    top_keys = {k for name in info for k in info[name]["top"]}
    return {"rows": rows, "lists": lists, "makers": info, "overview": _overview([rows[k] for k in top_keys])}


def _maker_info(maker: dict, items, key_of: dict, all_rows: dict) -> dict:
    """The maker's newest TOP_N rows, and where it was looked (a miss is recorded too: rule 5)."""
    looked = [f"https://huggingface.co/{a}" for a in maker["accounts"]]
    info = {"name": maker["name"], "country": maker["country"], "region": maker["region"], "accounts": maker["accounts"],
            "source": maker["source"], "checked": maker.get("checked") is True, "country_note": str(maker.get("note") or ""),
            "looked": looked, "found": 0, "top": [], "note": ""}
    if items is None:
        info["note"] = "Did not look this time (no answer, or the request budget was used up)."
        return info
    keys = [k for k in _keys_in_order(items, key_of) if k in all_rows]
    info["found"] = len(keys)
    info["top"] = sorted(keys, key=lambda k: (all_rows[k]["created"], k), reverse=True)[:TOP_N]
    if not keys:
        info["note"] = "Looked at " + ", ".join(looked) + ": nothing new that is a text model."
    return info


def _overview(rows: list) -> dict:
    """Counts of the makers' newest models by label; they always add up to `new`."""
    ov = {k: 0 for k in ("ok", "slow", "big", "nogguf", "gated", "newer", "unknown")}
    for r in rows:
        ov[r["label"]] += 1
    return dict(ov, new=len(rows), by_label={k: v for k, v in ov.items() if v}, europe=sum(1 for r in rows if r["europe"]))


# --- Search all of Hugging Face (on a click; the saved lists are not touched) ----------------------------------------
SEARCH_LIMIT = 40                    # GGUF repos asked per search listing (most downloaded first)
SEARCH_BUDGET = 12                   # Hub requests per search: the listings, then real file sizes with what is left
SEARCH_ROWS = 20                     # rows answered
SEARCH_MAX = 100                     # characters in a query
_SEARCH_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,95})?")
_LABEL_ORDER = {"ok": 0, "slow": 1, "newer": 2, "big": 3, "gated": 4, "unknown": 5, "nogguf": 6}


def search_plan(query) -> tuple:
    """A query -> (its words, [(what was asked, Hub URL)]). Raises ValueError, in words, for a query that is not one.
    The Hub matches one piece of a repo name, so the longest word is asked and every word is checked on the answers.
    A word that is an account name also lists that account; owner/name lists the owner's repos with that name."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Type part of a model's name, such as Bonsai or Qwen3.")
    if len(query) > SEARCH_MAX:
        raise ValueError(f"The search is longer than {SEARCH_MAX} characters.")
    words = query.split()
    if not all(_SEARCH_WORD.fullmatch(w) and ".." not in w for w in words):
        raise ValueError("Use letters, digits, - _ . and one / (account/name).")
    expand = "".join(f"&expand[]={f}" for f in EXPAND)
    tail = f"filter=gguf&sort=downloads&direction=-1&limit={SEARCH_LIMIT}{expand}"
    plan = []
    if len(words) == 1 and "/" in words[0]:
        owner, name = words[0].split("/", 1)
        plan.append((f"{owner}'s repos named {name}", f"{hub.HF_API}/models?author={quote(owner)}&search={quote(name)}&{tail}"))
    else:
        term = max(words, key=len)
        plan.append((f"GGUF repos named {term}", f"{hub.HF_API}/models?search={quote(term)}&{tail}"))
        if len(words) == 1 and valid_account(term):
            plan.append((f"GGUF repos of the account {term}", f"{hub.HF_API}/models?author={quote(term)}&{tail}"))
    return [w.lower() for w in words if "/" not in w] or [words[0].split("/", 1)[1].lower()], plan


def search(query, hw, fetch=None, budget: int = SEARCH_BUDGET, tps_fn=None) -> dict:
    """Search all of Hugging Face for GGUF repos and rate each model for `hw`, like the lists' rows (copies of one
    model are one row; real file sizes are asked for the first rows). Asks at most `budget` requests and saves nothing.
    -> {state: done | offline | error, query, rows, looked: [{what, found}], message, requests}."""
    out = {"state": "error", "query": query if isinstance(query, str) else "", "rows": [], "looked": [], "message": "",
           "requests": 0}
    try:
        words, plan = search_plan(query)
    except ValueError as e:
        return dict(out, message=str(e))
    budgeted = _Hub(_fetch_or_hub(fetch), budget)
    listings, answered = {}, False
    for i, (what, url) in enumerate(plan):
        data, _ = budgeted.get(url)
        items, _notes = parse_listing(data) if data is not None else ([], [])
        answered = answered or data is not None
        listings[f"search:{i}"] = items
        out["looked"].append({"what": what, "found": len(items), "answered": data is not None})
    if not answered:
        return dict(out, state="offline", requests=budgeted.used,
                    message=budgeted.failure or "No answer from Hugging Face. Check the connection and search again.")
    tps_fn = tps_fn or bench.tps_fn(hw)
    makers = all_makers()

    def ranked(details: dict) -> list:
        rows, _ = _group_rows(listings, makers, hw, tps_fn, details)
        found = [r for r in rows.values() if all(w in _search_hay(r) for w in words)]
        found.sort(key=lambda r: r["popularity"], reverse=True)
        found.sort(key=lambda r: _LABEL_ORDER.get(r["label"], 9))
        return found[:SEARCH_ROWS]

    rows = ranked({})
    wanted = []
    for r in rows:                                   # the official repo's real sizes first: it is the most downloaded
        repo = next((src["repo"] for src in r["sources"] if hub.hf_name_ok(src["repo"], "m.gguf")), "")
        if repo and r["label"] != "gated" and repo not in wanted:
            wanted.append(repo)
    details = {}
    for repo, (data, _) in zip(wanted, budgeted.get_many([detail_url(x) for x in wanted])):
        if isinstance(data, dict):
            details[repo.lower()] = data
    if details:
        rows = ranked(details)
    text = " ".join(query.split())
    if rows:
        message = (f"{len(rows)} models on Hugging Face match \"{text}\"." if len(rows) != 1
                   else f"1 model on Hugging Face matches \"{text}\".")
    else:
        message = (f"No GGUF model on Hugging Face matches \"{text}\". Looked at: "
                   + "; ".join(f"{x['what']} ({x['found']} found)" for x in out["looked"]) + ".")
    return dict(out, state="done", rows=rows, requests=budgeted.used, message=message)


def _fetch_or_hub(fetch):
    """The caller's fetch, else the Hub's own (hub.http_json): the one default, for refresh and search alike."""
    return fetch or hub.http_json


def _search_hay(row: dict) -> str:
    return " ".join([str(row.get("name") or "")] + [str(s.get("repo") or "") for s in row.get("sources") or []]).lower()


# --- What changed since last time ----------------------------------------------------------------------------
def movers(prev, cur: dict) -> dict:
    """Compare two snapshots' lists: up, down (list position), new and gone. Refused when there is no earlier
    snapshot, or when it was made for different hardware (the ratings would not be comparable)."""
    out = {"available": False, "reason": "", "up": [], "down": [], "new": [], "gone": []}
    if not isinstance(prev, dict):
        out["reason"] = "This is the first refresh, so there is nothing to compare with yet."
        return out
    if not hardware.same_hardware(prev.get("hw"), cur.get("hw")):
        out["reason"] = "Your hardware changed since the last refresh, so the two are not compared."
        return out
    out["available"] = True
    old, new = prev.get("lists") or {}, cur.get("lists") or {}

    def entry(lid, key, was, now):
        row = (cur["rows"].get(key) or (prev.get("rows") or {}).get(key) or {})
        return {"list": lid, "key": key, "name": row.get("name", key), "maker": row.get("maker", ""),
                "from": was, "to": now}
    for lid in new:
        before = {k: i + 1 for i, k in enumerate(old.get(lid) or [])}
        for i, key in enumerate(new[lid]):
            if key not in before:
                out["new"].append(entry(lid, key, None, i + 1))
            elif i + 1 < before[key]:
                out["up"].append(entry(lid, key, before[key], i + 1))
            elif i + 1 > before[key]:
                out["down"].append(entry(lid, key, before[key], i + 1))
        out["gone"] += [entry(lid, k, before[k], None) for k in before if k not in new[lid]]
    return out


# --- Ollama (view only) -------------------------------------------------------------------------------------------
# Ollama has no public list of its library (its API lists only the models installed on a machine), so the Ollama
# tab reads the library page, sorted by popularity, once per refresh. Nothing from Ollama is ever downloaded.
_OLLAMA_LINK = re.compile(r'href="/library/([a-z0-9][a-z0-9._-]{0,63})"')
_OLLAMA_PULLS = re.compile(r"(?<![\d.,])(\d[\d.,]{0,15})\s*([KMB]?)\s*Pulls", re.IGNORECASE)   # bounded: the page is untrusted
_OLLAMA_WINDOW = 2000                       # look this far after a model link for its pull count, no further
_TAG = re.compile(r"<[^>]+>")
_FAMILY_STOP = re.compile(r"^(?:e?a?\d+(?:\.\d+)?[bm]|instruct|it|chat|base|gguf)$", re.IGNORECASE)
_MULT = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}


def parse_pulls(text) -> int:
    """'4.1M' -> 4100000, '310K' -> 310000, '1.2B' -> 1200000000, '1,234' -> 1234. Anything else -> 0."""
    m = re.fullmatch(r"\s*(\d[\d.,]*)\s*([KMB]?)\s*", str(text or ""), re.IGNORECASE)
    if not m:
        return 0
    try:
        return int(round(float(m.group(1).replace(",", "")) * _MULT[m.group(2).upper()]))
    except ValueError:                      # "1.2.3" is not a number
        return 0


def parse_ollama_library(html: str) -> tuple:
    """Ollama's library page -> ([{name, pulls, pulls_text, hf_key}], note). Up to OLLAMA_ROWS models, page order.

    ASSUMPTION, checked only against tests/fixtures/ollama_library.html (reconstructed, not fetched live): each model
    is a link href="/library/<name>", and its pull count ("4.1M Pulls") comes after that link and before the next
    model link. A link with no pull count after it is navigation, not a model. If no model is found, the note says the
    page could not be read, so the tab is never silently empty (rule 5). The live-check shows the real markup."""
    found = list(_OLLAMA_LINK.finditer(html))
    rows, seen = [], set()
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(html)
        end = min(end, m.end() + _OLLAMA_WINDOW)
        text = " ".join(_TAG.sub(" ", html[m.end():end]).split())
        pulls = _OLLAMA_PULLS.search(text)
        name = m.group(1).lower()
        if not pulls or name in seen:
            continue
        seen.add(name)
        shown = pulls.group(1) + pulls.group(2).upper()
        rows.append({"name": name, "pulls": parse_pulls(shown), "pulls_text": shown, "hf_key": None})
        if len(rows) == OLLAMA_ROWS:
            break
    if not rows:
        return [], ("Couldn't read Ollama's library page: no model with a pull count was found. "
                    "The page may have changed, so the Ollama list needs a look.")
    return rows, f"Read {len(rows)} models from Ollama's library page, most pulled first. Viewing only: nothing is downloaded."


def normalise_family(name) -> str:
    """The model family in a name, so a Hugging Face row and an Ollama name can be compared:
    'google/gemma-3-12b-it' -> 'gemma3', 'Qwen3.5-35B-A3B' -> 'qwen3.5'. The organisation, the size and the variant
    words are dropped, and the separators go."""
    base = re.sub(r"-gguf$", "", str(name or "").lower().split("/")[-1])
    family = []
    for tok in re.split(r"[-_\s]+", base):
        if not tok or _FAMILY_STOP.match(tok):
            break
        family.append(tok)
    return "".join(family)


def match_ollama(models: list, hf_rows: dict) -> list:
    """Set each Ollama model's hf_key to the one snapshot row of the same family. Two or more rows of that family, or
    none, is not a match (None): a guess would put the wrong model next to the name."""
    families = {}
    for key, row in hf_rows.items():
        fam = normalise_family((row or {}).get("name") or key)
        if fam:
            families.setdefault(fam, []).append(key)
    for m in models:
        candidates = families.get(normalise_family(m["name"]), [])
        m["hf_key"] = candidates[0] if len(candidates) == 1 else None
    return models


def ollama_section(fetch_text, hf_rows: dict) -> dict:
    """The Ollama part of the snapshot: status ok | unread | offline | off, a note saying so, and the rows.
    One GET of the library page through fetch_text. It is not counted against the Hub budget, and no failure here
    reaches the Hugging Face part."""
    section = {"status": "off", "note": "", "looked": OLLAMA_LIBRARY, "rows": []}
    if os.environ.get(OLLAMA_ENV, "1") == "0":
        return dict(section, note=f"Off: {OLLAMA_ENV}=0. ollama.com was not asked.")
    try:
        html = fetch_text(OLLAMA_LIBRARY)
    except Exception:                       # noqa: BLE001 - a broken Ollama step must not break the Hugging Face part
        html = None
    if not isinstance(html, str):
        return dict(section, status="offline", note="Ollama's library page did not answer, so this list is empty for now.")
    rows, note = parse_ollama_library(html)
    if not rows:
        return dict(section, status="unread", note=note)
    return dict(section, status="ok", note=note, rows=match_ollama(rows, hf_rows))


# --- Snapshot file -----------------------------------------------------------------------------------------------
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "hf_history"     # the repository's data/, git-ignored


def barometer_dir() -> Path:
    """Snapshots live in data/hf_history/barometer/ (LP_RADAR_DIR replaces data/hf_history, as it always has)."""
    return Path(os.environ.get("LP_RADAR_DIR") or DEFAULT_DATA_DIR) / "barometer"


def iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat(timespec="seconds")


def _valid(data) -> bool:
    return (isinstance(data, dict) and data.get("format") == FORMAT and isinstance(data.get("rows"), dict)
            and isinstance(data.get("lists"), dict) and isinstance(data.get("updated_at"), str)
            and isinstance(data.get("updated_ts"), (int, float)))


def load():
    """The last snapshot, or None (missing, corrupt or in another format). Never touches the network."""
    try:
        data = json.loads((barometer_dir() / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if _valid(data) else None


def _write(snap: dict) -> None:
    """Write beside the file, then rename over it: a reader never sees half a snapshot."""
    folder = barometer_dir()
    folder.mkdir(parents=True, exist_ok=True)
    hardware.write_atomic(folder / "latest.json", json.dumps(snap, indent=1))


def age_text(seconds) -> str:
    if seconds is None:
        return "never"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'' if n == 1 else 's'}"
    return "just now"


def ago(seconds) -> str:
    """'10 minutes ago', or 'just now' (never 'just now ago')."""
    text = age_text(seconds)
    return text if text in ("just now", "never") else f"{text} ago"


def status() -> dict:
    return dict(_progress)


def _set(phase: str, message: str = "") -> None:
    global _progress
    _progress = {"state": phase, "message": message}


def stale_for(snap, hw) -> bool:
    """True when the saved list was rated for other hardware than `hw` (no hardware given, or no saved list: False)."""
    if snap is None or hw is None:
        return False
    made_for = snap.get("hw_sig") or snap.get("hw") or ""
    return bool(made_for) and not hardware.same_hardware(made_for, hw.sig())


def view(now: float | None = None, hw=None) -> dict:
    """What the page shows when it opens: the last snapshot and its age, the refresh state, the makers. No network."""
    snap = load()
    if snap is not None:                            # the filter facts, also for a snapshot written before they existed
        snap["rows"] = {k: dict(r, **facts(r)) for k, r in snap["rows"].items()}
    age = None if snap is None else max(0, int((time.time() if now is None else now) - snap["updated_ts"]))
    return {"snapshot": snap, "age_s": age, "age_text": age_text(age), "refresh": status(), "budget": REQUEST_BUDGET,
            "stale_hw": stale_for(snap, hw),
            "makers": [{k: m.get(k) for k in ("name", "country", "region", "accounts", "source", "added", "checked", "note")}
                       for m in all_makers()], "extra_accounts": extra_accounts()}


# --- Refresh (the only part that asks the Hub) ----------------------------------------------------------------
class _Hub:
    """Counts requests and stops asking when the budget is used up."""

    def __init__(self, fetch, budget: int):
        self.fetch, self.budget, self.used, self.skipped = fetch, budget, 0, 0
        self.failure = ""                   # in words, why the last request of get() that got no answer failed

    def get(self, url: str) -> tuple:
        """-> (answer or None, why not). why: '' | 'no answer from Hugging Face' | BUDGET_USED_UP. The words of the
        failure itself (the network, a proxy, a refusal) are kept in self.failure when the fetch is the Hub's own
        (hub.http_json): only that one writes hub.last_failure(), on this thread, right before it returns None."""
        if self.used >= self.budget:
            self.skipped += 1
            return None, BUDGET_USED_UP
        self.used += 1
        data = self.fetch(url)
        if data is None and self.fetch is hub.http_json:
            self.failure = hub.last_failure()
        return data, "" if data is not None else "no answer from Hugging Face"

    def get_many(self, urls: list) -> list:
        """Like calling get on each url in turn and stopping at the first BUDGET_USED_UP, but the requests that fit in
        the budget run a few at a time. -> [(answer or None, why not)] for those requests only (counters the same)."""
        allowed = max(0, self.budget - self.used)
        batch = urls[:allowed]
        if len(urls) > allowed:
            self.skipped += 1                                   # the one-by-one loop counts a single skip at its break
        self.used += len(batch)
        answers = hub.fetch_many(self.fetch, batch)
        return [(data, "" if data is not None else "no answer from Hugging Face") for data in answers]


def _list_plan(makers: list) -> list:
    """[(list id, account, gguf?, sort, limit)]: the quantizers' trending lists and the whole Hub's (4 requests), then
    each maker."""
    plan = [(f"source:{s}", s, True, "trendingScore", SOURCE_LIMIT) for s in SOURCES]
    plan.append((TRENDING, "", True, "trendingScore", SOURCE_LIMIT))
    return plan + [(f"maker:{m['name']}", a, False, "createdAt", MAKER_LIMIT) for m in makers for a in m["accounts"]]


def _detail_targets(out: dict) -> list:
    """Repos whose real file sizes are worth a request, most visible first: the makers' newest by position, then the tabs."""
    lists = out["lists"]
    order = [lists[lid][i] for i in range(TOP_N) for lid in lists if lid.startswith("maker:") and i < len(lists[lid])]
    order += lists.get(TRENDING, []) + [k for lid in lists if lid.startswith("source:") for k in lists[lid]]
    repos = []
    for key in order:
        row = out["rows"].get(key)
        if not row or row["label"] == "gated":
            continue
        repo = next((s["repo"] for s in row["sources"] if hub.hf_name_ok(s["repo"], "m.gguf")), "")
        if repo and repo not in repos:
            repos.append(repo)
    return repos


def _refresh(hw, fetch, budget: int, now: float, fetch_text, held_note: str = "") -> dict:
    makers, prev, budgeted = all_makers(), load(), _Hub(fetch, budget)
    listings, lists, notes = {}, {}, []
    for lid, author, gguf, sort, limit in _list_plan(makers):
        data, why = budgeted.get(listing_url(author, gguf, sort, limit))
        entry = lists.setdefault(lid, {"ok": False, "why": why, "count": 0})
        if data is None:
            if not entry["ok"]:
                entry["why"] = why
            continue
        items, found = parse_listing(data)
        notes += found
        listings.setdefault(lid, []).extend(items)
        entry.update(ok=True, why="", count=len(listings[lid]))
    if not any(e["ok"] for e in lists.values()):
        age = None if prev is None else max(0, int(now - prev["updated_ts"]))
        said = budgeted.failure or "No answer from Hugging Face."      # the Hub's own words say network, proxy or refusal
        message = (f"{said} Showing the snapshot from {ago(age)}." if prev
                   else f"{said} There is no saved snapshot yet.")
        return {"state": "offline", "kept": prev is not None, "age_s": age, "message": message}

    tps_fn = bench.tps_fn(hw)
    out = assemble(listings, makers, hw, tps_fn)
    wanted, details = _detail_targets(out), {}
    for repo, (data, _) in zip(wanted, budgeted.get_many([detail_url(r) for r in wanted])):
        if isinstance(data, dict):
            details[repo.lower()] = data
    if details:
        out = assemble(listings, makers, hw, tps_fn, details)
    for lid, entry in lists.items():                                  # a list that failed keeps its last answer
        if not entry["ok"] and prev and lid in prev["lists"]:
            out["lists"][lid] = prev["lists"][lid]
            out["rows"].update({k: dict(prev["rows"][k], stale=True) for k in prev["lists"][lid]
                                if k in prev["rows"] and k not in out["rows"]})
            entry["stale"] = True
            name = lid.split(":", 1)[1]
            if lid.startswith("maker:") and name in (prev.get("makers") or {}):
                out["makers"][name] = dict(prev["makers"][name], stale=True)
    # The rows are rated for this machine: say what changed (or what the page found when it started: the hardware is
    # already saved by then, so hardware_change finds nothing).
    hw_note = bench.hardware_change(hw) or held_note
    snap = dict(out, format=FORMAT, updated_at=iso(now), updated_ts=now, hw=hw.sig(), hw_sig=hw.sig(), hw_note=hw_note,
                status={"lists": lists, "requests": budgeted.used, "skipped": budgeted.skipped, "details_wanted": len(wanted),
                        "details_fetched": len(details), "notes": notes[:20]})
    snap["movers"] = movers(prev, snap)
    snap["ollama"] = ollama_section(fetch_text, snap["rows"])     # one page, outside the Hub budget (view only)
    _write(snap)
    message = f"Updated with {budgeted.used} requests to Hugging Face."
    if hw_note:
        message += f" Your hardware changed: {hw_note}."
    return {"state": "done", "message": message, "requests": budgeted.used}


def refresh(hw, fetch=None, budget: int = REQUEST_BUDGET, now: float | None = None, fetch_text=None,
            hw_note: str = "") -> dict:
    """Ask the Hub (about `budget` requests), rate every model for `hw` and save a snapshot. Also reads Ollama's
    popular-models page once (fetch_text; view only, not part of the budget). hw_note: a hardware change the page
    noticed at its start (said in the snapshot when this refresh finds nothing newer to say).
    -> {state: done | offline | busy | error, ...}. A second call while one runs returns busy and asks for nothing.
    Offline keeps the last snapshot as it was."""
    if not _LOCK.acquire(blocking=False):
        return {"state": "busy", "message": "Already refreshing."}
    try:
        _set("running", "Asking Hugging Face...")
        try:
            out = _refresh(hw, _fetch_or_hub(fetch), budget, time.time() if now is None else now,
                           fetch_text or hub.http_text, hw_note)
        except Exception as e:                      # noqa: BLE001 - a failed refresh must not take the page down
            out = {"state": "error", "message": f"The refresh failed: {type(e).__name__}: {e}"}
        _set("idle" if out["state"] == "done" else out["state"], out["message"])
        return out
    finally:
        _LOCK.release()
