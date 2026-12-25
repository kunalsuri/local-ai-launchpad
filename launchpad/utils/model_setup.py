#!/usr/bin/env python3
"""local-ai-launchpad: model-setup.

Picks a model that fits your hardware, downloads it, speed-tests it, and later checks
Hugging Face for newer models that fit. One script for Linux, macOS and Windows.

Python standard library only. It reads your RAM/GPU, the model catalog next to it, and
talks to huggingface.co. It writes only into models/ and a small .launchpad-state file.

Usage:
  model_setup.py                   first-time wizard (detect hardware, recommend, download, test)
  model_setup.py --check-updates   look for new Hugging Face models that fit this machine
  model_setup.py --test [file]     speed-test an installed model
  model_setup.py --list            show recommendations only (no download)
  model_setup.py --discover        search all of Hugging Face for GGUF models this machine can run
  model_setup.py --ui              the same thing as a simple page in your browser (--port N, --no-browser)
  Options: --use chat|translation|coding|fast   --yes (accept defaults)
  Discover options: --search TEXT  --author NAME  --all  --hub downloads|trending|recent  --sort new|popular|size|speed
                    --ctx N  --min-tps N  --top N  --max-lookups N  --json   (--list = show only, no download)

Settings (optional environment variables):
  MODELS_DIR   folder for .gguf files                 (default: <project>/models)
  CHECK_DAYS   days between update prompts, 0 = off   (default: 7)
  LP_RAM_MB, LP_VRAM_MB   override detected memory (if detection is wrong)
  LLAMA_SERVER / LLAMA_BENCH   paths to the llama.cpp binaries (default: auto-detected)
  INCLUDE_ALL  1 = --check-updates also suggests unknown authors and fine-tunes
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import sys
import urllib.error
from pathlib import Path

import bench
import chat_server
import downloads
import gguf
import hf_discover
import hub
import one_model
import state
import term
from hardware import Hw, detect_hw, find_llama_server, gb, run_cmd
from term import Style, err, human_size, init_style, install_llama_line, say        # noqa: F401  (terminal output lives in term.py)

# The speed test, the speed table and the hardware-change notes live in bench.py (a domain module: the radar and the
# barometer use them too). These names stay here as re-exports, so model_setup's own code and older callers keep working.
save_hw, _as_int, _hardware_notes = bench.save_hw, bench._as_int, bench._hardware_notes
hardware_change, est_tps, tps_fn, default_tps = bench.hardware_change, bench.est_tps, bench.tps_fn, bench.default_tps
diagnose_speed, verdict, verdict_label = bench.diagnose_speed, bench.verdict, bench.verdict_label
find_bench, parse_bench_csv, run_bench = bench.find_bench, bench.parse_bench_csv, bench.run_bench
check_model_speed, record_installed = bench.check_model_speed, bench.record_installed

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/
HF_REPO = hf_discover.REPO

# Everything that talks to the Hub lives in hub.py (the one module that opens a connection). These names stay here
# as re-exports so older callers keep working; code in this file calls hub.* so a test patches one place.
HF_API, HF_BASE, HF_FILE, USER_AGENT = hub.HF_API, hub.HF_BASE, hub.HF_FILE, hub.USER_AGENT
hf_name_ok, hf_account_ok, hf_resolve_url = hub.hf_name_ok, hub.hf_account_ok, hub.hf_resolve_url
redirect_ok, _HttpsOnly, _HTTPS, urlopen = hub.redirect_ok, hub._HttpsOnly, hub._HTTPS, hub.urlopen
JSON_LIMIT, http_get, http_json, TEXT_LIMIT, http_text = hub.JSON_LIMIT, hub.http_get, hub.http_json, hub.TEXT_LIMIT, hub.http_text
HUB_WORKERS, fetch_many, HEADER_BYTES, http_open, fetch_file = hub.HUB_WORKERS, hub.fetch_many, hub.HEADER_BYTES, hub.http_open, hub.fetch_file
_hash_memo, hash_session, published_hashes, hashes_of = hub._hash_memo, hub.hash_session, hub.published_hashes, hub.hashes_of
published_sha256, files_without_checksum = hub.published_sha256, hub.files_without_checksum

# Checked for new uploads:
FETCH_AUTHORS = ["ggml-org", "unsloth", "bartowski", "lmstudio-community"]
# Suggested by default: the quantizers above plus official model makers. INCLUDE_ALL=1 opens it up.
TRUSTED_AUTHORS = set(FETCH_AUTHORS) | {
    "Qwen", "google", "meta-llama", "microsoft", "mistralai", "openbmb", "LiquidAI",
    "ibm-granite", "HuggingFaceTB", "nvidia", "allenai", "deepseek-ai", "zai-org",
}
# Quantization preference for suggested downloads (balance of size and quality).
# Q4_K_M stays first. An Unsloth dynamic file (UD-...) follows its plain equivalent, so it is picked only when the
# plain one is missing or does not fit, and is otherwise offered as an alternative.
QUANT_ORDER = ["Q4_K_M", "Q4_K_S", "UD-Q4_K_XL", "Q5_K_M", "UD-Q5_K_XL", "Q4_0", "IQ4_XS", "UD-IQ4_XS", "Q3_K_M",
               "UD-Q3_K_XL", "Q6_K", "UD-Q6_K_XL", "Q8_0", "UD-Q8_K_XL"]
MIN_MODEL_BYTES = 300_000_000   # smaller .gguf files are adapters or draft heads, not models

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass


# --- Settings (read at call time so tests and users can change the environment) ----------
models_dir = downloads.models_dir      # where models are written lives with the code that writes them (downloads.py)


def catalog_path() -> Path:
    return Path(os.environ.get("CATALOG") or Path(__file__).resolve().parent / "models.catalog")


def check_days() -> int:
    try:
        return int(os.environ.get("CHECK_DAYS", "7"))
    except ValueError:
        return 7


# --- Terminal output: Style, init_style, say, err and human_size live in term.py (imported above) ----------

# --- Dates ---------------------------------------------------------------------------------
def today() -> dt.date:
    return dt.date.fromisoformat(os.environ.get("LP_TODAY") or dt.date.today().isoformat())


def days_since(date_str: str) -> int:
    return (today() - dt.date.fromisoformat(date_str)).days


def add_days(date_str: str, n: int) -> str:
    return (dt.date.fromisoformat(date_str) + dt.timedelta(days=n)).isoformat()


# --- State file: lives in state.py; the old names stay here for callers and tests that still use them ---
state_path = state.path
state_all = state.all
state_get = state.get
state_set = state.set
state_update = state.update
state_int = state.get_int
_state_lock = state._lock


# --- Hardware (detection lives in hardware.py; this part saves and describes it) -------------
def describe_hw(hw: Hw) -> str:
    gpu, mode = "no GPU", "CPU mode"
    if hw.gpu_kind in ("nvidia", "gpu"):
        gpu = f"{hw.gpu_name}, {hw.vram_mb // 1024} GB"
        if hw.gpu_usable:
            mode = "GPU mode"
        else:
            gpu += " (not used by your llama.cpp build)"
    elif hw.gpu_kind == "apple":
        gpu, mode = hw.gpu_name, "GPU mode"
    return (f"{Style.B}Your system:{Style.R} {gb(hw.ram_mb)} GB RAM · {hw.cores} cores · "
            f"{gpu}  →  {Style.GREEN}{mode}{Style.R}")


# --- Fit and speed estimates ----------------------------------------------------------------
def assess(size_bytes: int, hw: Hw, name: str = "", quant: str = "", total_b: float = 0.0, ctx: int = hf_discover.DEFAULT_CTX,
           train_ctx: int = 0, *, cache_mb: int | None = None) -> dict:
    """Where a model file runs and how fast, by the one engine in hf_discover (the catalog, the weekly check, the
    radar and discover all use it). This only supplies this machine's speed table (est_tps)."""
    return hf_discover.assess(size_bytes, hw, tps_fn(hw), name, quant, total_b, ctx, train_ctx, cache_mb=cache_mb)


def fit(size_bytes: int, hw: Hw, name: str = "", quant: str = "") -> str:
    """Where would this model run? gpu | cpu | tight | no. The rule lives in hf_discover.fit."""
    return hf_discover.fit(size_bytes, hw, name, quant)



def upgrade_label(size_mb: int, installed_mb: int) -> str:
    if installed_mb <= 0:
        return "new"
    if size_mb <= installed_mb * 80 // 100:
        return "lighter, faster"
    if size_mb >= installed_mb * 115 // 100:
        return "bigger, more capable"
    return "similar size, newer"


# --- Catalog and recommendations ------------------------------------------------------------
CATALOG_FIELDS = "name|repo|file|size|tags|licence|note|revision|sha256"
# Licences anyone may use, change and share, commercially too, with attribution (Hugging Face's ids). Any other
# licence, or none stated, is shown with a request to read it first: some forbid commercial use or add limits.
OPEN_LICENCES = frozenset({"apache-2.0", "mit", "bsd-2-clause", "bsd-3-clause", "isc"})


def licence_needs_check(licence: str) -> bool:
    return (licence or "").strip().lower() not in OPEN_LICENCES


def licence_url(repo: str) -> str:
    """The model's Hugging Face page, which states its licence (a quantized copy carries the original's)."""
    return f"https://huggingface.co/{repo}"


def load_catalog() -> list:
    rows, path = [], catalog_path()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.rsplit("|", 2)                     # the note may hold anything but "|": the last two fields are fixed
        parts = parts[0].split("|", 6) + parts[1:] if len(parts) == 3 else []
        if len(parts) != 9 or not parts[5].strip():
            raise ValueError(f"{path.name} line {n}: expected {CATALOG_FIELDS} (the licence is the Hugging Face "
                             f"licence id, such as apache-2.0): {line}")
        name, repo, file, size, tags, licence, note, revision, sha256 = parts
        revision, sha256 = revision.strip().lower(), sha256.strip().lower()
        if not hub.COMMIT.fullmatch(revision) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError(f"{path.name} line {n}: the revision must be a 40-digit Hugging Face commit id and the "
                             f"sha256 a 64-digit hash (see the header of the file): {line}")
        rows.append({"name": name, "repo": repo, "file": file, "size": int(size), "tags": tags.split(","),
                     "licence": licence.strip().lower(), "note": note, "revision": revision, "sha256": sha256})
    return rows


def catalog_pin(repo: str, files: list):
    """(revision, {file: sha256}) when every file is a catalog model's file of this repo, else None: only those
    downloads are fetched from a fixed commit and checked against this app's own hash."""
    for m in load_catalog():
        if m["repo"] == repo and [f for f, _ in files] == [m["file"]]:
            return m["revision"], {m["file"]: m["sha256"]}
    return None


# GGUF metadata from the pinned models.catalog revisions, read with gguf.read_header(stop_at_tokenizer=True).
# These Qwen3 files have 8 KV heads per layer, key and value lengths 128, and a 40960-token context.
# Key by file digest so a changed model automatically goes back to the parameter estimate.
_QWEN3_LAYERS = {
    "d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5": 28,  # 1.7B
    "ab27b9bfa375a178d6cba48f3ad892b94b7739659dcc7aae8058ce0ffed6b328": 36,  # 4B
    "5ff1fe7a07aebc8d090682d01b17cf268a1b4680c6477050ce75a600aecb9efb": 40,  # 14B
}


def _catalog_cache_mb(model: dict, ctx: int) -> int | None:
    layers = _QWEN3_LAYERS.get(model.get("sha256"))
    if not layers:
        return None
    shape = dict(n_head_kv=[8] * layers, k_len=128, v_len=128, train_ctx=40960)
    return gguf.kv_cache_bytes(shape, min(ctx, shape["train_ctx"])) // gguf.MIB


def recommend(use: str, hw: Hw, catalog: list | None = None) -> list:
    """Up to five use-matched catalog files, with viable fits and usable local copies first."""
    ranked = []
    for m in catalog if catalog is not None else load_catalog():
        if use not in ("any", "") and use not in m["tags"]:
            continue
        # A bandwidth estimate can use a previous run. Only this file's benchmark can be labelled measured.
        a = assess(m["size"], hw, m["name"], hf_discover.quant_of(m["file"]),
                   cache_mb=_catalog_cache_mb(m, hf_discover.DEFAULT_CTX))
        mode, estimate = a["mode"], a["tps"]
        if mode == "no":
            continue
        try:
            # The download path verifies the pin before reuse. Skip hashing gigabytes while drawing the choices.
            path, have = downloads.local_path(m["repo"], m["file"], m["size"])
        except (OSError, UnicodeError):
            path, have = None, False
        measured = bench.measured_speed(path, hw) if have else None
        tps = estimate if measured is None else measured
        if tps < 3:
            continue
        v = "tight" if mode == "tight" else verdict(tps)
        usable = mode != "tight" and tps >= 5
        reuse = usable and have and use != "fast"
        if usable:
            reason = "reuse" if reuse else "speed" if use == "fast" else "fit"
        else:
            reason = "tight" if mode == "tight" else "slow"
        key = tps if use == "fast" else m["size"] // 1048576
        row = dict(m, mode=mode, gpu_share=a["gpu_share"], tps=tps, verdict=v, have=have,
                   tps_source="estimate" if measured is None else "measured", need_mb=a["need_mb"],
                   ctx=hf_discover.DEFAULT_CTX, memory_from="estimate", choice_reason=reason)
        ranked.append((usable, reuse, key, row))
    ranked.sort(key=lambda r: r[:3], reverse=True)
    return [r[3] for r in ranked[:5]]


# --- Hugging Face discovery --------------------------------------------------------------------

def remote_header(repo: str, file: str):
    """The metadata at the start of a model file on Hugging Face (utils/gguf.py) -> (meta, "") or (None, why).
    Asks for the first HEADER_BYTES only (HTTP Range), and stops reading at the vocabulary."""
    url = hub.hf_resolve_url(repo, file)
    try:
        with hub.broken_answers(), hub.http_open(url, {"Range": f"bytes=0-{hub.HEADER_BYTES - 1}"}) as resp:
            return gguf.read_header(resp, hub.HEADER_BYTES, stop_at_tokenizer=True), ""
    except (urllib.error.URLError, OSError) as e:
        return None, f"could not read the start of {file} ({e})"
    except gguf.GGUFError as e:
        return None, f"{file}: {e}"


def refine_memory(row: dict, hw: Hw, ctx: int) -> dict:
    """Replace a discovered model's guessed context cache with the one its own header gives (utils/gguf.py).
    Where it runs and how fast follow from the new figure. When the header cannot be read, the guess stays and
    the row says why (memory_from "estimate", memory_note). The header's expert counts also show a mixture of experts
    whose name does not say so (gpt-oss-20b), and its speed then follows the parameters a token reads.
    A row whose header was already read (memory_from "header") is returned as it is."""
    if row.get("memory_from") == "header":
        return row
    meta, why = remote_header(row["repo"], row["files"][0][0])
    s = gguf.shape(meta) if meta else None
    if not s:
        return dict(row, memory_from="estimate", memory_note=why or "the file does not list its layers")
    ctx = min(ctx, s["train_ctx"]) if s["train_ctx"] else ctx
    e = gguf.estimate(s, row["size"], ctx)
    mode, share = hf_discover.place(e["need_mb"], hw)
    moe, ratio = row.get("moe", False), row.get("moe_ratio", 1.0)
    if not moe:                                             # the name gave no active count: the header may
        active = gguf.active_params(meta, row.get("params_b", 0) * 1e9)
        if active:
            moe, ratio = True, row["params_b"] * 1e9 / active
    out = dict(row, kv_mb=e["kv_mb"], need_mb=e["need_mb"], ctx=e["ctx"], memory_from="header",
               memory_bound=e["bound"], memory_note=" ".join(gguf.NOTE_TEXT[n] for n in e["notes"]),
               moe=moe, moe_ratio=ratio)
    out["rating"], out["rating_note"] = hf_discover.rate(row.get("quant", ""), e["need_mb"], mode, hw)
    if (mode, round(share, 2), ratio) != (row["mode"], row["gpu_share"], row.get("moe_ratio", 1.0)):
        tps = hf_discover.speed(row["size"], mode, share, lambda size, m: est_tps(size, m, hw),
                                ratio, row.get("quant", "")) if mode not in ("no", "tight") else 0
        out.update(mode=mode, gpu_share=round(share, 2), tps=tps)
    return out


def is_trusted(repo_id: str) -> bool:
    return repo_id.split("/", 1)[0] in TRUSTED_AUTHORS


def parse_models(data, since: str) -> list:
    """Model list JSON -> [(id, downloads, likes, created)] for public repos created on/after `since`."""
    out = []
    for m in data or []:
        created = (m.get("createdAt") or "")[:10]
        if m.get("private") or created < since or not m.get("id"):
            continue
        out.append((m["id"], int(m.get("downloads") or 0), int(m.get("likes") or 0), created))
    return out


def model_files(model: dict) -> list:
    """One model's JSON -> [(file, size)] of usable GGUFs (nothing if gated or private). A model split into parts
    (-00001-of-00003.gguf) is one entry: its first part, with the size of all parts added up. Single files in a
    sub-folder are left out, as before."""
    if not isinstance(model, dict) or model.get("gated") or model.get("private") or model.get("disabled"):
        return []
    sibs = [s for s in model.get("siblings") or [] if isinstance(s, dict)]
    return [(g["files"][0][0], g["size"]) for g in hf_discover.group_files(sibs, 0)
            if len(g["files"]) > 1 or "/" not in g["files"][0][0]]


def _is_quant(filename: str, q: str) -> bool:
    """Is `q` ('Q4_K_M', 'UD-Q4_K_XL') this file's quantization? Whole names only, so Q4_K_M never matches Q4_K_MX."""
    return bool(re.search(rf"(?<![A-Z0-9]){re.escape(q)}(?![A-Z0-9])", filename.rsplit("/", 1)[-1].upper()))


def choose_quant(files: list, hw: Hw, name: str = "", total_b: float = 0.0):
    """Best quantization that fits this machine at 5+ t/s (tight fits are never suggested). QUANT_ORDER decides
    (Q4_K_M first). name and total_b let a mixture-of-experts model count as fast. Returns (file, size) or None."""
    for q in QUANT_ORDER:
        for f, size in files:
            if size < MIN_MODEL_BYTES or not _is_quant(f, q) or hf_discover.is_dynamic(f) != q.startswith("UD-"):
                continue
            a = assess(size, hw, name, hf_discover.quant_of(f), total_b)
            if a["mode"] in ("no", "tight") or a["tps"] < 5:
                continue
            return f, size
    return None


def fetch_candidates(since: str) -> list:
    seen, rows = {}, []
    urls = [f"{hub.HF_API}/models?author={a}&filter=gguf&pipeline_tag=text-generation&sort=createdAt&direction=-1&limit=40"
            for a in FETCH_AUTHORS]
    urls.append(f"{hub.HF_API}/models?filter=gguf&pipeline_tag=text-generation&sort=trendingScore&limit=40")
    for url in urls:
        for row in parse_models(hub.http_json(url), since):
            seen.setdefault(row[0], row)
    include_all = os.environ.get("INCLUDE_ALL") == "1"
    exclude = hf_discover.exclude_re()
    min_dl = int(os.environ.get("MIN_DL", "100"))
    for rid, dl, likes, created in seen.values():
        if not include_all and (not is_trusted(rid) or exclude.search(rid)):
            continue
        if dl >= min_dl:
            rows.append((rid, dl, likes, created))
    return rows


def find_upgrades(since: str, hw: Hw) -> list:
    """Up to 5 candidates: dicts with repo, file, size, tps, label, downloads, likes, created."""
    installed_mb, installed_repo = state.get_int("installed_size_mb"), state.get("installed_repo")
    # Newest first (popularity only breaks ties: the MIN_DL floor already dropped repos nobody uses).
    cands = sorted(fetch_candidates(since), key=lambda r: (r[3], r[1] + r[2] * 20), reverse=True)
    out = []
    for rid, dl, likes, created in cands[: int(os.environ.get("LP_MAX_LOOKUPS", "20"))]:
        if rid == installed_repo:
            continue
        detail = hub.http_json(f"{hub.HF_API}/models/{rid}?blobs=true")
        name = rid.split("/", 1)[-1]
        total_b = hf_discover.as_int(hf_discover.gguf_meta(detail).get("total")) / 1e9
        pick = choose_quant(model_files(detail), hw, name, total_b)
        if not pick:
            continue
        f, size = pick
        parts = {g["files"][0][0]: g for g in hf_discover.group_files(detail.get("siblings"), 0)}
        a = assess(size, hw, name, hf_discover.quant_of(f), total_b)
        out.append({"repo": rid, "file": f, "size": size, "files": parts[f]["files"], "tps": a["tps"],
                    "mode": a["mode"], "gpu_share": a["gpu_share"], "need_mb": a["need_mb"], "moe": a["moe"],
                    "alternatives": dynamic_alternatives(detail, hw, name, total_b, f),
                    "label": upgrade_label(size // 1048576, installed_mb),
                    "downloads": dl, "likes": likes, "created": created})
    return out[:5]


def dynamic_alternatives(detail: dict, hw: Hw, name: str, total_b: float, chosen: str) -> list:
    """Unsloth dynamic files (UD-...) of the same repo that also run well here, other than the chosen file:
    [{file, size, quant, files}]. Offered next to the default (Q4_K_M), not instead of it."""
    out = []
    for g in hf_discover.group_files(detail.get("siblings"), MIN_MODEL_BYTES):
        f = g["files"][0][0]
        if not g.get("dynamic") or f == chosen or ("/" in f and len(g["files"]) == 1):
            continue
        a = assess(g["size"], hw, name, g["quant"], total_b)
        if a["mode"] not in ("no", "tight") and a["tps"] >= 5:
            out.append({"file": f, "size": g["size"], "quant": g["quant"], "files": g["files"], "tps": a["tps"]})
    return out


# --- Download (downloads.py) and speed test ----------------------------------------------------
PROJECTOR_CHECK_FAILED = "Could not check whether this model can read images."     # the setup page asks again after this


def find_projector(repo: str):
    """A vision model's projector file in its Hugging Face repo -> ((file, size), "") or (None, why not). When the
    Hub gave no answer, why starts with PROJECTOR_CHECK_FAILED and says why (the network, a proxy, a refusal)."""
    data = hub.http_json(f"{hub.HF_API}/models/{repo}?blobs=true")
    if not isinstance(data, dict):
        return None, f"{PROJECTOR_CHECK_FAILED} {hub.last_failure()}"
    found = hf_discover.projector_for(data.get("siblings"))
    return (found, "") if found else (None, "This model does not read images (its repository has no mmproj file).")




# --- Settings remembered per model (the setup page saves them when a chat starts) ----------------------------
def _profiles() -> dict:
    try:
        data = json.loads(state.get("chat_profiles") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def save_profile(model_name: str, preset: str, ctx, spec: bool = False, think: str = "default") -> None:
    """Remember what a chat was started with, as ids (never as flags: those are rebuilt, and re-checked, each time)."""
    profiles = _profiles()
    profiles[model_name] = {"preset": preset, "ctx": ctx if type(ctx) is int else None,
                            "spec": spec is True, "think": think if think in chat_server.THINK_ARGS else "default"}
    state.set("chat_profiles", json.dumps(profiles, sort_keys=True))


def load_profile(model_name: str):
    """-> {"preset", "ctx", "spec", "think"} or None. Records from before the extras existed load with them off."""
    p = _profiles().get(model_name)
    if not isinstance(p, dict) or not isinstance(p.get("preset"), str):
        return None
    think = p.get("think")
    return {"preset": p["preset"], "ctx": p["ctx"] if type(p.get("ctx")) is int else None,
            "spec": p.get("spec") is True, "think": think if isinstance(think, str) and think in chat_server.THINK_ARGS else "default"}


def profile_args(model_name: str) -> list:
    """The remembered settings of a model as llama-server arguments, checked against the llama-server found now:
    [] when there are none, or when this llama-server would not accept them (rule 3). An extra (n-gram speculation,
    the thinking limit) this llama-server does not list is left out and the rest kept. Used by the serve scripts."""
    p = load_profile(model_name)
    server = find_llama_server() if p else ""
    if not server:
        return []
    flags = chat_server.server_flags(run_cmd([server, "--help"]))
    hw = detect_hw()
    gpu = (hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable) or hw.gpu_kind == "apple"
    path = models_dir() / Path(model_name).name
    info = gguf.describe(path) if path.is_file() else {}
    train = info["shape"]["train_ctx"] if "shape" in info else 0
    spec, think = chat_server.usable_extras(flags, p["spec"], p["think"])
    args, why = chat_server.settings_args(p["preset"], flags, p["ctx"], gpu, train, spec, think)
    return [] if why else args


def installed_and_tested(name: str, repo: str, size: int, path: Path, hw: Hw, tracked: bool = True) -> int:
    """What every terminal install does after the download: record the model, speed-test it. `tracked`: the download
    wrote the dl_* state (downloads.run(track=...)), so say "testing", then "done", and the setup page shows a download
    started in a terminal through to its end."""
    record_installed(name, repo, size)
    rc, word = one_model.speed_test(
        check_model_speed,
        lambda: tracked and state.update({"dl_active": "0", "dl_state": "testing", "dl_done": size, "dl_total": size}),
        path, size, hw)
    if tracked:
        state.update({"dl_active": "0", "dl_state": "done", "dl_bench": word})
    return 2 if rc is None else rc


# --- Prompts ------------------------------------------------------------------------------------
class Ctx:
    assume_yes = False


def prompt(text: str) -> str:
    """Show a question on stderr (so stdout stays clean) and read one line; '' at end of input."""
    sys.stderr.write(text + " ")
    sys.stderr.flush()
    try:
        return input().strip()
    except EOFError:
        return ""


def ask(question: str, default: str) -> str:
    if Ctx.assume_yes:
        return default
    return prompt(f"{question} {Style.D}[{default}]{Style.R}") or default


def ask_use() -> str:
    err("What will you use it for?")
    err("  1) General chat   2) Translation   3) Coding   4) Smallest and fastest")
    return {"2": "translation", "translation": "translation", "3": "coding", "coding": "coding",
            "4": "fast", "fast": "fast"}.get(ask("Choose", "1"), "chat")


# --- Flows -----------------------------------------------------------------------------------------
def banner() -> None:
    say(f"\n  {Style.ORANGE}✻ local-ai-launchpad{Style.R}  model setup\n")


def print_rows(rows: list) -> None:
    for i, m in enumerate(rows, 1):
        size = human_size(m["size"])
        download = f"local file (downloads {size} if it doesn't match)" if m.get("have") else f"{size} download"
        speed_source = "measured" if m.get("tps_source") == "measured" else "estimated"
        say(f"  {Style.B}{i}){Style.R} {m['name']:<34} {download}  "
            f"{verdict_label(m['verdict'])}  {Style.D}{m['tps']} t/s {speed_source}{Style.R}")
        if m.get("need_mb"):
            say(f"       {Style.D}About {m['need_mb'] / 1024:.1f} GB memory at 4K context · {m['repo']}{Style.R}")
        say(f"       {Style.D}{m['note']}{Style.R}")
        licence = m.get("licence") or "not stated"
        say(f"       {Style.D}Licence: {licence}{Style.R}" + (
            f"  {Style.YELLOW}check it before you use it: {licence_url(m['repo'])}{Style.R}"
            if licence_needs_check(m.get("licence", "")) else ""))


def pick_and_install(rows: list, hw: Hw) -> int:
    choice = ask(f"Choose a model (1-{len(rows)}, or n to skip)", "1")
    if choice.lower() in ("n", "no", ""):
        say("Skipped.")
        return 0
    if not choice.isdigit() or not 1 <= int(choice) <= len(rows):
        say(f"{Style.RED}Invalid choice.{Style.R}")
        return 1
    m = rows[int(choice) - 1]
    files = [(m["file"], m["size"])]
    pin = (m["revision"], {m["file"]: m["sha256"]}) if m.get("revision") else catalog_pin(m["repo"], files)
    with state.model_download_lock() as why:
        if why:
            say(why)
            return 1
        path, have = downloads.local_paths(m["repo"], files, pin)[0]
        if have:
            say(f"{Style.GREEN}✔{Style.R} {path.name} is already in {models_dir()}")
        else:
            got = downloads.run(m["repo"], files, track=state.track(m["name"]), file_wording=True, pin=pin)
            if got.error:
                return 1
            path = got.paths[0]
        installed_and_tested(m["name"], m["repo"], m["size"], path, hw, tracked=not have)
    state.set("last_checked", today().isoformat())
    say(f"\nReady. Start it with: {Style.B}{term.launchpad_launcher(platform.system(), "serve")}{Style.R}")
    return 0


def wizard(use_arg: str | None, list_only: bool) -> int:
    banner()
    say(f"{Style.B}1/3{Style.R} Scanning your system...")
    hw = detect_hw()
    save_hw(hw)
    say(describe_hw(hw))
    if hw.ram_mb <= 0:
        say(f"{Style.RED}Could not read your RAM.{Style.R} Set LP_RAM_MB=<megabytes> and run again.")
        return 1
    if not find_llama_server():
        say(f"{Style.YELLOW}llama-server was not found.{Style.R} {install_llama_line()}")
    say(f"\n{Style.B}2/3{Style.R} Choose a use")
    use = use_arg or ask_use()
    state.set("use", use)
    say(f"\n{Style.B}3/3{Style.R} Recommended for you")
    rows = recommend(use, hw)
    if not rows:
        say(f"{Style.RED}No catalog model fits this machine well.{Style.R} "
            "Try a smaller model from https://huggingface.co/ggml-org")
        return 1
    print_rows(rows)
    say()
    return 0 if list_only else pick_and_install(rows, hw)


def check_updates() -> int:
    banner()
    hw = detect_hw()
    change = hardware_change(hw)
    if change:
        say(f"{Style.YELLOW}Your hardware changed since the last setup.{Style.R} {change}. Fit estimates use the new values.")
    say(describe_hw(hw))
    since = state.get("last_checked") or add_days(today().isoformat(), -30)
    say(f"{Style.ORANGE}●{Style.R} Checking Hugging Face for GGUF models released since {since}...")
    if hub.http_json(f"{hub.HF_API}/models?limit=1") is None:
        say(f"{Style.YELLOW}{hub.last_failure()}{Style.R}")
        return 1
    rows = find_upgrades(since, hw)
    state.update({
        "last_checked": today().isoformat(),
        "next_prompt": add_days(today().isoformat(), check_days()),
    })
    if not rows:
        say(f"{Style.GREEN}✔{Style.R} Nothing new fits your hardware at a usable speed. Checked {today()}.")
        return 0
    installed = state.get("installed")
    say(f"New models that fit your machine{f' (you run {installed})' if installed else ''}:\n")
    for i, r in enumerate(rows, 1):
        say(f"  {Style.B}{i}){Style.R} {r['repo']:<40} {human_size(r['size']):>8}  {Style.D}~{r['tps']} t/s{Style.R}")
        say(f"       {Style.D}{r['label']} · {r['downloads']} downloads · {r['likes']} likes · released {r['created']}{Style.R}")
    say(f"{Style.D}Community popularity is a hint, not a quality score. The speed test below shows what it does on your machine.{Style.R}\n")
    choice = ask(f"Download which one? (1-{len(rows)}, or n to skip)", "n")
    if choice.lower() in ("n", "no", ""):
        return 0
    if not choice.isdigit() or not 1 <= int(choice) <= len(rows):
        say(f"{Style.RED}Invalid choice.{Style.R}")
        return 1
    r = rows[int(choice) - 1]
    parts = r.get("files") or [(r["file"], r["size"])]
    name = Path(r["file"]).stem
    with state.model_download_lock() as why:
        if why:
            say(why)
            return 1
        got = downloads.run(r["repo"], parts, track=state.track(name), pin=catalog_pin(r["repo"], parts))
        if got.error:
            return 1
        installed_and_tested(name, r["repo"], r["size"], got.paths[0], hw)
    say(f"Start it with: {Style.B}{term.launchpad_launcher(platform.system(), "serve")}{Style.R}")
    return 0


# --- Discover: search the whole Hub for models this machine can run ---------------------------------
def mode_label(r: dict) -> str:
    if r["mode"] == "gpu":
        return "all on GPU"
    if r["mode"] == "partial":
        return f"GPU+CPU split, ~{int(r['gpu_share'] * 100)}% on GPU"
    return "CPU"


def discover_candidates(a, hw: Hw, note) -> list | None:
    """Hub list queries -> repos worth looking at, most popular first. None = Hugging Face unreachable."""
    urls = hf_discover.list_urls(hub.HF_API, a.hub, a.search or "", a.author or [], FETCH_AUTHORS)
    seen, reached = {}, False
    for url in urls:
        data = hub.http_json(url)
        reached = reached or data is not None
        for row in hf_discover.parse_list(data):
            seen.setdefault(row["id"], row)
    if not reached:
        return None
    exclude = hf_discover.exclude_re()
    open_door = a.all or a.author or os.environ.get("INCLUDE_ALL") == "1"
    min_dl = int(os.environ.get("MIN_DL", "100"))
    rows = [r for r in seen.values()
            if r["downloads"] >= min_dl and hf_discover.plausibly_fits(r["id"], hw)
            and (open_door or (is_trusted(r["id"]) and not exclude.search(r["id"])))]
    rows.sort(key=hf_discover.popularity, reverse=True)
    note(f"{len(seen)} GGUF repos found, {len(rows)} worth checking against your hardware.")
    return rows[: a.max_lookups]


MAX_HEADER_RECHECKS = 5     # turned-away models whose own header is read (one request each) before they are dropped


def discover_check(cands: list, hw: Hw, a, on_progress=None):
    """Inspect each candidate repo (one request each, a few at once) -> (results, skipped-reason counts).
    on_progress(i, n) is called with i = 0..n in order, as when the repos were asked one after another.
    The Hub lists no layer or expert counts, so the first verdict rests on a guess that can be wrong both ways (a
    mixture of experts whose name does not say so looks too slow). A model turned away as too big or too slow whose
    weights could fit gets its header read (refine_memory), for the most popular MAX_HEADER_RECHECKS of them, and is
    kept when the header shows it runs here."""
    results, skipped, n = [], {}, len(cands)
    if on_progress and n:
        on_progress(0, n)
    details = hub.fetch_many(lambda rid: hub.http_json(f"{hub.HF_API}/models/{rid}?blobs=true"), [row["id"] for row in cands],
                         on_done=(lambda c: on_progress(c, n) if c < n else None) if on_progress else None)
    recheck = []
    for row, detail in zip(cands, details):
        found, why = hf_discover.evaluate_repo(row["id"], detail, hw, tps_fn(hw), a.ctx, a.min_tps, keep_misses=True)
        if found and not why:
            found["downloads"] = found["downloads"] or row["downloads"]
            found["likes"] = found["likes"] or row["likes"]
            results.append(found)
        elif (found and why in ("too-big", "too-slow") and len(recheck) < MAX_HEADER_RECHECKS
              and found["size"] // hf_discover.MIB + hf_discover.overhead_mb(found["size"] // hf_discover.MIB)
              <= hf_discover.budget_mb(hw)):
            recheck.append((row, found, why))
        else:
            skipped[why] = skipped.get(why, 0) + 1
    for row, found, why in recheck:
        r = refine_memory(found, hw, a.ctx)
        if r["memory_from"] == "header" and r["mode"] in ("gpu", "partial", "cpu") and r["tps"] >= a.min_tps:
            r["downloads"] = r["downloads"] or row["downloads"]
            r["likes"] = r["likes"] or row["likes"]
            results.append(r)
        else:
            skipped[why] = skipped.get(why, 0) + 1
    if on_progress:
        on_progress(len(cands), len(cands))
    return results, skipped


def discover_cmd(a) -> int:
    quiet = a.json                                   # --json: only the JSON goes to stdout
    note = err if quiet else say
    if not quiet:
        banner()
    hw = detect_hw()
    save_hw(hw)
    note(describe_hw(hw))
    if hw.ram_mb <= 0:
        note(f"{Style.RED}Could not read your RAM.{Style.R} Set LP_RAM_MB=<megabytes> and run again.")
        return 1
    note(f"{Style.ORANGE}●{Style.R} Searching Hugging Face for GGUF models "
         f"(assuming a {a.ctx}-token context)...")
    cands = discover_candidates(a, hw, note)
    if cands is None:
        note(f"{Style.YELLOW}{hub.last_failure()}{Style.R}")
        return 1

    def progress(i, n):
        if sys.stderr.isatty():
            sys.stderr.write(f"\r  checking {i}/{n}  " if i < n else "\r" + " " * 30 + "\r")
            sys.stderr.flush()

    results, skipped = discover_check(cands, hw, a, progress)
    rows = [refine_memory(r, hw, a.ctx) for r in hf_discover.rank(results, a.sort)[: a.top]]
    if quiet:
        print(json.dumps({"hardware": {"ram_mb": hw.ram_mb, "vram_mb": hw.vram_mb, "gpu": hw.gpu_kind,
                                       "gpu_usable": hw.gpu_usable},
                          "ctx": a.ctx, "checked": len(cands), "skipped": skipped, "models": rows}, indent=2))
        return 0
    why_not = ", ".join(f"{n} {k}" for k, n in sorted(skipped.items())) or "none"
    if not rows:
        say(f"{Style.RED}Nothing from the {len(cands)} repos checked runs well here{Style.R} ({why_not}). "
            "Try --search, --all, or a smaller --ctx.")
        return 1
    say(f"\n{len(results)} of {len(cands)} repos checked can run here. Best quantization of each:\n")
    print_discovered(rows)
    say(f"{Style.D}Skipped: {why_not}. Memory is read from each model file's header where it could be (else a "
        f"rough guess); speed is an estimate: the speed test after download shows the real number.{Style.R}\n")
    return 0 if a.list else install_discovered(rows, hw)


def print_discovered(rows: list) -> None:
    for i, r in enumerate(rows, 1):
        say(f"  {Style.B}{i}){Style.R} {r['repo']:<44} {r['quant'] or '?':<8} {human_size(r['size']):>8}  "
            f"{verdict_label(verdict(r['tps']))}  {Style.D}~{r['tps']} t/s · {mode_label(r)}{Style.R}")
        bits = [r["arch"] or "unknown arch", f"{r['params_b']}B" + (" MoE" if r["moe"] else ""),
                f"{r['downloads']:,} downloads", f"{r['likes']} likes",
                f"needs {'at most ' if r.get('memory_bound') == 'at_most' else '~'}"
                f"{human_size(r['need_mb'] * 1048576)} at {r['ctx']} ctx "
                f"({'read from the model file' if r.get('memory_from') == 'header' else 'rough estimate'})"]
        if r["other_quants"]:
            bits.append(f"+{r['other_quants']} other quants fit")
        say(f"       {Style.D}{' · '.join(bits)}{Style.R}")
        if r.get("rating_note"):
            say(f"       {Style.YELLOW}▲ {r['rating_note']}{Style.R}")
        if r["compat"] != "ok":
            say(f"       {Style.YELLOW}▲ {r['compat_note']}{Style.R}")


def install_discovered(rows: list, hw: Hw) -> int:
    choice = ask(f"Download which one? (1-{len(rows)}, or n to skip)", "n")
    if choice.lower() in ("n", "no", ""):
        return 0
    if not choice.isdigit() or not 1 <= int(choice) <= len(rows):
        say(f"{Style.RED}Invalid choice.{Style.R}")
        return 1
    r = rows[int(choice) - 1]
    with state.model_download_lock() as why:
        if why:
            say(why)
            return 1
        got = downloads.run(r["repo"], r["files"], track=state.track(r["name"]), pin=catalog_pin(r["repo"], r["files"]))
        if got.error:
            return 1
        installed_and_tested(r["name"], r["repo"], r["size"], got.paths[0], hw)
    say(f"Start it with: {Style.B}{term.launchpad_launcher(platform.system(), "serve")}{Style.R}")
    return 0


def should_prompt(interactive: bool | None = None) -> bool:
    """Weekly nudge rule: True = ask the user now."""
    if interactive is None:
        interactive = sys.stdin.isatty() or os.environ.get("LP_ASSUME_TTY") == "1"
    if not interactive or check_days() <= 0 or not state.get("hw_sig"):
        return False                                    # no profile yet: the wizard handles that
    if state.get("check_updates") == "off":
        return False
    np, last = state.get("next_prompt"), state.get("last_checked")
    if np and today() < dt.date.fromisoformat(np):
        return False
    if last and days_since(last) < check_days():
        return False
    return True


def weekly_prompt() -> int:
    if not should_prompt():
        return 0
    last = state.get("last_checked")
    say(f"It has been {days_since(last)} days since your last model check." if last
        else "You have not checked for new models yet.")
    ans = prompt(f"Check Hugging Face for new models that fit your machine? "
                 f"{Style.D}[y = yes / n = in {check_days()} days / later / never]{Style.R}").lower()
    if ans in ("y", "yes"):
        check_updates()
        say()
    elif ans in ("n", "no"):
        state.set("next_prompt", add_days(today().isoformat(), check_days()))
    elif ans == "never":
        state.set("check_updates", "off")
        say("OK. Run model-setup --check-updates whenever you like.")
    return 0                                            # anything else = later: ask again next launch


def test_cmd(file: str | None) -> int:
    path = Path(file) if file else None
    if not path:
        inst = state.get("installed")
        found = sorted(models_dir().glob(f"{inst}*.gguf")) if inst else []
        found = found or sorted(models_dir().glob("*.gguf"))
        path = found[0] if found else None
    if not path or not path.is_file():
        say(f"No model to test. Put a .gguf in {models_dir()} or run model-setup.")
        return 1
    with state.compare_lock() as free:          # held first, then checked: the test loads the model
        why = one_model.refusal_beside_compare_lock() if free else one_model.MEMORY_BUSY
        if why:
            say(why)
            return 1
        say(f"Testing {path.name}...")
        return 1 if check_model_speed(path, path.stat().st_size, detect_hw()) == 1 else 0


def main(argv: list | None = None) -> int:
    p = argparse.ArgumentParser(prog="model-setup", description="Pick, download and test a model for this machine.")
    p.add_argument("--version", action="version", version=f"local-ai-launchpad {term.VERSION}")
    p.add_argument("--check-updates", action="store_true", help="look for new models that fit this machine")
    p.add_argument("--test", nargs="?", const="", metavar="FILE", help="speed-test an installed model")
    p.add_argument("--list", action="store_true", help="show recommendations only (no download)")
    p.add_argument("--discover", action="store_true", help="search all of Hugging Face for GGUF models that run here")
    p.add_argument("--search", metavar="TEXT", help="--discover: only repos matching this text (e.g. coder)")
    p.add_argument("--author", action="append", metavar="NAME", help="--discover: only this Hub author (repeatable)")
    p.add_argument("--all", action="store_true", help="--discover: include unknown authors and fine-tunes")
    p.add_argument("--hub", choices=list(hf_discover.HUB_SORTS), default="downloads",
                   help="--discover: which Hub ranking to scan")
    p.add_argument("--sort", choices=["new", "popular", "size", "speed"], default="new", help="--discover: result order")
    p.add_argument("--ctx", type=int, default=hf_discover.DEFAULT_CTX, help="--discover: context tokens to plan memory for")
    p.add_argument("--min-tps", type=int, default=3, help="--discover: drop models slower than this estimate")
    p.add_argument("--top", type=int, default=10, help="--discover: how many results to show")
    p.add_argument("--max-lookups", type=int, default=30, help="--discover: repos to inspect (one request each)")
    p.add_argument("--json", action="store_true", help="--discover: print JSON instead of a table")
    p.add_argument("--ui", action="store_true", help="open the simple setup page in your browser (localhost only)")
    p.add_argument("--port", type=int, default=8765, help="--ui: port to listen on (next free one is used)")
    p.add_argument("--no-browser", action="store_true", help="--ui: do not open the browser")
    p.add_argument("--weekly-prompt", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--profile-args", metavar="MODEL_FILE",
                   help="print the settings remembered for this model as llama-server arguments, one per line")
    p.add_argument("--check-extra-args", action="store_true",
                   help="judge the EXTRA_ARGS of the environment (what serve asks): print the accepted "
                        "flags one per line, or the reason on stderr and exit 2")
    p.add_argument("--use", choices=["chat", "translation", "coding", "fast"])
    p.add_argument("--yes", "-y", action="store_true", help="accept the defaults")
    a = p.parse_args(argv)
    init_style()
    Ctx.assume_yes = a.yes
    if a.weekly_prompt:
        return weekly_prompt()
    if a.check_extra_args:
        extra = str(os.environ.get("EXTRA_ARGS") or "").split()
        why = chat_server.unsafe_extra(extra, os.environ)
        if why:
            err(why)
            return 2
        for arg in extra:
            print(arg)
        return 0
    if a.profile_args is not None:
        for arg in profile_args(a.profile_args):
            print(arg)
        return 0
    if a.ui:
        import ui_server
        return ui_server.serve(sys.modules[__name__], a.port, not a.no_browser)
    if a.discover:
        return discover_cmd(a)
    if a.check_updates:
        return check_updates()
    if a.test is not None:
        return test_cmd(a.test or None)
    return wizard(a.use, a.list)


if __name__ == "__main__":
    from term import require_python

    require_python()
    sys.exit(main())
