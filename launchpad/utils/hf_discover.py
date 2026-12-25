"""local-ai-launchpad: Hugging Face discovery rules.

The logic behind `model-setup --discover`: which GGUF models on the Hub can this machine run with llama.cpp?

This file has no network and no file access. model_setup.py fetches the JSON and passes it in, so every rule
below can be tested offline. Python standard library only.

What it works out for each repo (from the Hub's own metadata, no model is downloaded):
  - the quantizations on offer and their real file sizes (split files are summed)
  - a memory estimate: weights + context cache + overhead (the cache is a rough guess, see kv_cache_mb)
  - where it would run (GPU, GPU+CPU split, CPU) and a speed estimate, using the same rules as model_setup
  - whether llama.cpp knows the architecture
"""
from __future__ import annotations

import os
import re
from urllib.parse import quote

import gguf

MIB = 1048576
MIN_MODEL_BYTES = 300_000_000    # smaller .gguf files are adapters or draft heads, not models
OVERHEAD_MB = gguf.OVERHEAD_MB   # compute buffers and runtime: one rule for both modules, gguf.overhead_mb
overhead_mb = gguf.overhead_mb
DEFAULT_CTX = 4096               # context length the memory estimate assumes
USABLE_TPS = 5                   # at or above this is "usable"
FIT_LIMIT = 95                   # percent of its run mode's memory budget above which a fit is rated "close", not "ok"

# Architectures (general.architecture) llama-server can load as a text or decision model. The list follows llama.cpp's
# src/llama-arch.cpp at ggml-org/llama.cpp fdbe493 (LLM_ARCH_NAMES), minus the names in NOT_CHAT_ARCHS and minus a few
# whose use there is not clear (t5, the diffusion models dream, llada, llada-moe, rnd1, and inkling2_loop). A newer name is
# not an error: it is shown as "unverified" because it may need a newer llama.cpp build. "solar" is no longer in llama.cpp,
# but an older build may still load it, so it stays. Native decision models (clef, clef-omni, clef2, vllm-decision2,
# graniteswitch, lfm3, ...) are in the list: llama-server serves them at /v1/systemone.
KNOWN_ARCHS = frozenset("""
afmoe apertus arcee arctic arwkv7 baichuan bailingmoe bailingmoe2 bailingmoe3 beam bienenelfe1 bitnet bloom chameleon
chatglm clef clef-omni clef2 clover_moe codeshell cogvlm cohere2 cohere2moe command-r dbrx deci deepseek deepseek2
deepseek2-ocr deepseek32 deepseek4 deepseek41 domynedge dots1 dots3note ergo ernie4_5 ernie4_5-moe exaone exaone-moe
exaone4 falcon falcon-h1 flint gemma gemma2 gemma3 gemma3n gemma4 glm-dsa glm4 glm4moe glm5-next gpt-oss gpt2 gptj
gptneox granite granite_swa granitehybrid granitemoe graniteswitch grok grovemoe hrm_text hunyuan-dense hunyuan-moe
hunyuan_vl hy_v3 hy_v4 hy_v4_flash inkling2 internlm2 jais jais2 jamba k2-horizon kimi-k3 kimi-k31 kimi-linear
kolibri1 laguna lfm2 lfm2moe lfm3 limite llama llama4 maincoder maion-coder mamba mamba2 maple mellum metis16 mimo2
minicpm minicpm3 minicpm5_moe minimax-01 minimax-m2 minimax-m3 mistral-large4 mistral3 mistral4 mpt muse-glimmer muse-spark
nanbeige nemotron nemotron_h nemotron_h_moe olmo olmo2 olmoe openelm orion paddleocr pangu-embedded phi2 phi3
phimoe plamo plamo2 plamo3 plm qwen qwen2 qwen2moe qwen2vl qwen3 qwen35 qwen35moe qwen3moe qwen3next qwen3vl
qwen3vlmoe qwen4exp raon1 refact ricursive rwkv6 rwkv6qwen2 rwkv7 seed_oss sensenova_u1 smallthinker smollm3 spark2_5
stablelm starcoder starcoder2 step35 talkie vllm-decision2 xing4_0 xverse zaya1 solar
""".split())
COMPAT_NOTE = "A new kind of model: it may need a newer llama.cpp. Update llama.cpp first if it will not load."
UNKNOWN_ARCH_NOTE = "The model type is not listed on Hugging Face, so it was not checked against llama.cpp."
# Embedding, vision and speech files: llama.cpp can load some of them, but they are not chat models.
NOT_CHAT_ARCHS = frozenset({"clip", "bert", "nomic-bert", "nomic-bert-moe", "jina-bert-v2", "neo-bert",
                            "modern-bert", "t5encoder", "wavtokenizer-dec", "mmproj",
                            # more of llama.cpp's names at fdbe493, each read in its source: BERT-family encoders
                            # (llama-model.cpp, with bert: no KV cache), embedding models (gemma-embedding*, llama-embed),
                            # speech (models/cohere-asr-v2.cpp transcribes; kokoro, tiny-voca, moshi, zonos3, pockettts
                            # and qwen3tts are text-to-speech or speech backbones with their head in the mmproj) and
                            # draft heads that need the target model's context (llama-context.cpp: ctx_other)
                            "eurobert", "jina-bert-v3", "gemma-embedding", "gemma-embedding2", "llama-embed",
                            "cohere_asr_v2", "kokoro", "tiny-voca", "moshi", "zonos3", "pockettts", "qwen3tts",
                            "eagle3", "dflash", "gemma4-assistant"})


EXCLUDE_DEFAULT = "abliterated|uncensored|nsfw"


def exclude_re():
    """The EXCLUDE_RE setting (case does not matter): repo names that are not suggested unless INCLUDE_ALL=1. The new-model
    check, discover and the barometer all use it."""
    return re.compile(os.environ.get("EXCLUDE_RE", EXCLUDE_DEFAULT), re.I)


# --- Names: parameter counts and quantizations ----------------------------------------------------
_PARAMS = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)[Bb](?![A-Za-z])")
_ACTIVE = re.compile(r"(?<![A-Za-z0-9.])[Aa](\d+(?:\.\d+)?)[Bb](?![A-Za-z])")
_QUANT = re.compile(r"(?<![A-Za-z0-9])(IQ\d(?:_[A-Z0-9]+)*|PTQ\d_\d|TQ\d_\d|Q\d(?:_K)?(?:_[A-Z0-9]+)?|MXFP4|BF16|F16|F32)"
                    r"(?![A-Za-z0-9])", re.I)
# Hub names: an account is NAME, a repo is account/name. Bounded, plain characters only (no path or shell tricks).
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}"
ACCOUNT = re.compile(_NAME)
REPO = re.compile(_NAME + "/" + _NAME)
_SKIP_FILES = re.compile(r"mmproj|imatrix|vocab", re.I)
# Speed-up drafts that model repos ship beside the model (unsloth's MTP/dflash-*.gguf and MTP/mtp-*.gguf): llama-server
# loads them only next to their target model (-md), never alone. By name (DFlash, EAGLE-3 only: "MTP" and "Eagle" are
# also in names of whole models, such as RWKV's Eagle-7B), and by size: under MIN_BITS bits per weight of the repo's
# gguf.total a file cannot be the model (IQ1_S is about 1.56, Prism ML's Bonsai Q1_0 about 1.15).
_DRAFT_FILES = re.compile(r"(^|[/_-])(dflash\d*|eagle3)[_-]", re.I)
MIN_BITS = 0.9


def parse_params_b(name: str):
    """'Qwen3-Coder-30B-A3B-GGUF' -> 30.0 (billions of parameters in the name), or None."""
    m = _PARAMS.search(name)
    return float(m.group(1)) if m else None


def plausible_total_b(total_b: float, name: str) -> float:
    """The parameter count to use, in billions. The Hub's gguf.total is the count of ONE file in the repo, which can be a
    LoRA or a draft (AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF: 26,817,024). Under a tenth of the size in the name it
    is not the model's: the name's figure is used. Without a figure in the name the Hub's count stands."""
    named = parse_params_b(name) or 0.0
    return named if named and (not total_b or total_b < named / 10) else total_b


def parse_active_b(name: str):
    """'Qwen3-Coder-30B-A3B-GGUF' -> 3.0 (a mixture-of-experts model's active parameters), or None."""
    m = _ACTIVE.search(name)
    return float(m.group(1)) if m else None


def quant_of(filename: str) -> str:
    """'dir/Model-UD-Q4_K_XL.gguf' -> 'Q4_K_XL'. Empty when the name carries no quantization."""
    found = _QUANT.findall(filename.rsplit("/", 1)[-1])
    return found[-1].upper() if found else ""


# Quantizations llama.cpp learnt recently: an older llama-server cannot load them. Each note says from when, with the
# change it rests on. Q1_0 (1-bit, PrismML's Bonsai): ggml-org/llama.cpp pull 21273 (CPU) merged 2026-04-06, Metal 21528,
# Vulkan 21539 and CUDA 21629 by 2026-04-15. Q2_0 is in ggml.h too (GGML_TYPE_Q2_0); when it arrived was not checked.
QUANT_NOTES = {
    "Q1_0": "A 1-bit file: llama.cpp runs it from April 2026 on. If it does not load, update llama.cpp first.",
    "Q2_0": "A new 2-bit format that only a recent llama.cpp runs. If it does not load, update llama.cpp first.",
    "PTQ1_0": "A new 1-bit format. The official llama.cpp may not know it, and on the processor it runs much slower "
              "than other files of its size: the speed shown is a lowered estimate.",
}

# Tensor types without a fast CPU kernel: on the processor they generate slower than their size says. Factor = a
# cautious share of the bandwidth estimate, from the owner's measurements on 4 CPU cores with llama.cpp b13368:
# PTQ1_0 3.5 of 37 tokens/s estimated, Q2_0 26 of 29, Q1_0 39 to 45 of 64. Each factor is rounded down
# below the slowest real figure. Only measured types are here, and only the CPU part is corrected: nothing was
# measured on a graphics card.
CPU_SLOW_TYPES = {"PTQ1_0": 0.09, "Q2_0": 0.85, "Q1_0": 0.6}


def quant_note(quant: str) -> str:
    """What to know before running a file of this quantization ("" for the usual ones)."""
    return QUANT_NOTES.get((quant or "").upper(), "")


_DYNAMIC = re.compile(r"(?<![A-Za-z0-9])UD-(?=IQ|TQ|Q\d)", re.I)


def is_dynamic(filename: str) -> bool:
    """True for an Unsloth dynamic file ('Model-UD-Q4_K_XL.gguf'): its layers use different bit widths."""
    return bool(_DYNAMIC.search(filename.rsplit("/", 1)[-1]))


def quant_bits(quant: str) -> float:
    """Rough bits per weight: a quality ranking of quantizations (higher keeps more of the original)."""
    q = (quant or "").upper()
    if q == "F32":
        return 32.0
    if q in ("F16", "BF16"):
        return 16.0
    if q == "MXFP4":
        return 4.3
    if q == "PTQ1_0":
        return 1.75                                     # 128 values in 28 bytes (gguf.GGML_BLOCKS, type 143)
    m = re.match(r"(IQ|TQ|Q)(\d)", q)
    if not m:
        return 4.0
    d = int(m.group(2))
    if m.group(1) == "TQ":
        return 2.0
    if m.group(1) == "IQ":
        return d + 0.3
    return d + (0.9 if "_K" in q else 0.5)


def is_squeezed(quant: str) -> bool:
    """IQ1_* and IQ2_*: the file of a model made for 4 or more bits, cut down to 1 or 2. A type a model is made in at
    low bits (Q1_0, Q2_0, TQ, PTQ) is not."""
    return (quant or "").upper().startswith(("IQ1", "IQ2"))


SQUEEZED_NOTE = ("Every file that fits here and runs well enough is cut to about 2 bits. "
                 "Try a smaller model at 4 bits too and compare.")
SQUEEZED_FILE_NOTE = "This file is cut to about 2 bits. Try a smaller model at 4 bits too and compare."
CLOSE_NOTE = ("It uses almost all the memory a model may use here: close other programs first, "
              "or take a smaller file.")
RATINGS = ("ok", "close", "squeezed")     # best first


def is_close(need_mb: int, mode: str, hw) -> bool:
    """True when need_mb is above FIT_LIMIT percent of the budget of the mode it runs in (the budgets of place())."""
    if mode == "gpu":
        budget = hw.ram_mb * 65 // 100 if hw.gpu_kind == "apple" else hw.vram_mb * 90 // 100
    else:
        budget = hw.ram_mb * 60 // 100
    return need_mb > budget * FIT_LIMIT // 100


def rate(quant: str, need_mb: int, mode: str, hw, named: bool = False) -> tuple:
    """-> (rating, note) of a file that runs here: the worst of "squeezed" and "close" that applies, else ("ok", "").
    The note gives every reason. named: the user chose this file, so the note speaks of it alone."""
    squeezed, close = is_squeezed(quant), is_close(need_mb, mode, hw)
    notes = [(SQUEEZED_FILE_NOTE if named else SQUEEZED_NOTE)] if squeezed else []
    notes += [CLOSE_NOTE] if close else []
    return "squeezed" if squeezed else "close" if close else "ok", " ".join(notes)


# --- Files ---------------------------------------------------------------------------------------
def as_int(value) -> int:
    """A number from untrusted Hub JSON -> int; anything that is not a plain number is 0."""
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value \
        and abs(value) != float("inf") else 0


def gguf_meta(detail) -> dict:
    """The "gguf" block of a Hub model answer, or {} when it is missing or not an object."""
    meta = detail.get("gguf") if isinstance(detail, dict) else None
    return meta if isinstance(meta, dict) else {}


def group_files(siblings, min_bytes: int = MIN_MODEL_BYTES) -> list:
    """Repo file list -> one entry per downloadable model file set:
    {name, quant, size, files: [(path, size), ...]} where files[0] is what llama.cpp is pointed at.
    Split files (-00001-of-00003.gguf) are summed; incomplete sets and projector/imatrix files are dropped."""
    groups, shards = [], {}
    for s in siblings if isinstance(siblings, list) else []:
        f = s.get("rfilename") if isinstance(s, dict) else None       # Hub JSON is untrusted: skip what is not a file entry
        if not isinstance(f, str) or not f.lower().endswith(".gguf") or _SKIP_FILES.search(f):
            continue
        lfs = s.get("lfs")
        size = as_int(s.get("size")) or (as_int(lfs.get("size")) if isinstance(lfs, dict) else 0)
        m = gguf.SHARD.match(f)
        if m:
            # keyed by stem and total: -00001-of-00003 is never a part of the -of-00002 set
            g = shards.setdefault((m.group("stem"), m.group("total")), {"total": int(m.group("total")), "parts": {}})
            g["parts"][int(m.group("n"))] = (f, size)
        else:
            groups.append({"name": f.rsplit("/", 1)[-1][:-5], "quant": quant_of(f), "size": size, "files": [(f, size)],
                           "dynamic": is_dynamic(f)})
    for (stem, _), g in shards.items():
        parts = g["parts"]                                  # numbers are unique keys: N of them from 1 to N is every part
        if len(parts) != g["total"] or min(parts) != 1 or max(parts) != g["total"]:
            continue                                        # a shard is missing: unusable
        files = [g["parts"][i] for i in sorted(g["parts"])]
        groups.append({"name": stem.rsplit("/", 1)[-1], "quant": quant_of(stem), "size": sum(x[1] for x in files),
                       "files": files, "dynamic": is_dynamic(stem)})
    return sorted((g for g in groups if g["size"] >= min_bytes), key=lambda g: g["size"])


PROJECTOR_ORDER = ("f16", "bf16", "q8_0", "f32")       # projector precision, best first (f32: twice the size of f16)


def projector_for(siblings):
    """A vision model's projector (mmproj) file in a repo -> (path, size) or None. llama.cpp loads it next to the
    model (--mmproj). The highest-precision one that is not wastefully large is picked."""
    found = [(s.get("rfilename", ""), as_int(s.get("size"))) for s in siblings or []
             if isinstance(s, dict) and s.get("rfilename", "").lower().endswith(".gguf")
             and "mmproj" in s.get("rfilename", "").lower()]

    def rank(item):
        name = item[0].lower()
        return next((i for i, p in enumerate(PROJECTOR_ORDER) if re.search(rf"(?<![a-z0-9]){p}(?![a-z0-9])", name)),
                    len(PROJECTOR_ORDER)), name
    return min(found, key=rank) if found else None


# --- Memory and speed ---------------------------------------------------------------------------------
def kv_cache_mb(params_b: float, ctx: int, train_ctx: int = 0) -> int:
    """Rough size of the context cache (f16) in MB. The Hub does not list layer or head counts, so this is
    fitted to common models (about 125 KB per token at 8B, 330 KB at 70B). It is an estimate, not a guarantee."""
    if train_ctx:
        ctx = min(ctx, train_ctx)
    per_token = 40 * 1024 * max(params_b, 0.5) ** 0.55
    return int(ctx * per_token / MIB)


def budget_mb(hw) -> int:
    """The most memory any run mode on this machine could offer a model (used to skip hopeless repos early)."""
    b = hw.ram_mb * 60 // 100
    if hw.gpu_kind == "apple":
        b = max(b, hw.ram_mb * 65 // 100)
    if hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable:
        b = max(b, hw.vram_mb * 90 // 100)
    return b


def plausibly_fits(repo_id: str, hw) -> bool:
    """False when the parameter count in the repo name rules the model out even at a 2-bit quantization."""
    p = parse_params_b(repo_id.split("/", 1)[-1])
    return not p or p * 0.25 * 1024 + overhead_mb(int(p * 0.25 * 1024)) <= budget_mb(hw)


def place(need_mb: int, hw):
    """Where would this run? -> (mode, gpu_share). mode: gpu | partial | cpu | tight | no.
    Same budgets as model_setup.fit(); 'partial' = does not fit the GPU but fits RAM, so layers are split."""
    gpu = hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable
    if gpu and need_mb <= hw.vram_mb * 90 // 100:
        return "gpu", 1.0
    if hw.gpu_kind == "apple" and need_mb <= hw.ram_mb * 65 // 100:
        return "gpu", 1.0
    if need_mb <= hw.ram_mb * 60 // 100:
        share = hw.vram_mb * 0.90 / need_mb if gpu and hw.vram_mb else 0.0
        return ("partial", share) if share >= 0.15 else ("cpu", 0.0)
    if need_mb <= hw.ram_mb * 80 // 100:
        return "tight", 0.0
    return "no", 0.0


_PRECISION = 64     # speed() asks tps_fn about 1/64 of the bytes, so a whole-number answer keeps two more digits


def speed(size_bytes: int, mode: str, share: float, tps_fn, moe_ratio: float = 1.0, quant: str = "") -> int:
    """Estimated tokens/s. tps_fn(size_bytes, mode) is model_setup.est_tps. A split model is limited by its
    slow half, so the GPU and CPU times add up. A mixture-of-experts model only reads its active experts,
    so the bytes read per token shrink BEFORE tps_fn truncates to an integer (18 GiB dense = 0 t/s, 5 as MoE).
    quant: a type in CPU_SLOW_TYPES lowers the part that runs on the processor (every mode but gpu)."""
    slow = CPU_SLOW_TYPES.get((quant or "").upper(), 1.0)
    size_bytes = int(size_bytes / max(moe_ratio * 0.7, 1.0))
    if mode == "partial":
        # tps_fn answers in whole tokens/s. Rounding each half before adding them made a 1.78 t/s CPU half count as 1
        # (Qwen3-14B on an 8 GB card: 3 t/s instead of 6) and a 0.5 t/s half as 1. Speed is bandwidth / bytes read, so
        # the speed of 1/64 of the bytes, divided by 64, is the same speed with its fraction kept.
        part = max(size_bytes // _PRECISION, 1)
        t = share / max(tps_fn(part, "gpu") / _PRECISION, 1e-9) + (1 - share) / max(tps_fn(part, "cpu") * slow / _PRECISION, 1e-9)
        tps = 1 / t
    else:
        tps = tps_fn(size_bytes, mode) * (1.0 if mode == "gpu" else slow)
    return int(tps)


# --- One file: where it runs and how fast (the one engine every path uses) -----------------------------
def assess(size_bytes: int, hw, tps_fn, name: str = "", quant: str = "", total_b: float = 0.0,
           ctx: int = DEFAULT_CTX, train_ctx: int = 0, *, cache_mb: int | None = None) -> dict:
    """One model file (all parts summed) -> {mode, gpu_share, need_mb, kv_mb, tps, params_b, moe, moe_ratio}.
    The catalog, the weekly check, New models, the radar command and discover all call this, so a model gets one verdict.
    name: the repo or model name; '30B' and 'A3B' in it give the parameter counts (total_b overrides the total).
    Memory counts every weight (a mixture-of-experts file is not smaller); speed counts only the active experts."""
    total_b = total_b or parse_params_b(name) or 0.0
    active_b = parse_active_b(name)
    moe = bool(active_b and total_b and active_b < total_b * 0.8)
    ratio = total_b / active_b if moe else 1.0
    params = total_b or size_bytes * 8 / (quant_bits(quant) * 1e9)
    kv = kv_cache_mb(params, ctx, train_ctx) if cache_mb is None else cache_mb
    need = size_bytes // MIB + kv + overhead_mb(size_bytes // MIB)
    mode, share = place(need, hw)
    tps = 0 if mode == "no" else speed(size_bytes, mode, share, tps_fn, ratio, quant)
    return {"mode": mode, "gpu_share": round(share, 2), "need_mb": need, "kv_mb": kv, "tps": tps,
            "params_b": params, "moe": moe, "moe_ratio": ratio}


def fit(size_bytes: int, hw, name: str = "", quant: str = "") -> str:
    """Where would this model run? gpu | cpu | tight | no. (A GPU+CPU split counts as cpu here; assess() tells them apart.)
    Same memory rule as discover: weights + a context cache sized to the model + runtime overhead."""
    mode = assess(size_bytes, hw, lambda size, m: 1, name, quant)["mode"]
    return "cpu" if mode == "partial" else mode


# --- One repo ------------------------------------------------------------------------------------------
def compat(arch: str) -> str:
    """ok: llama.cpp knew this architecture when KNOWN_ARCHS was written. unverified: a name not in that list (it may
    need a newer llama.cpp). unknown: the Hub gave no architecture, which says nothing either way."""
    return "ok" if arch in KNOWN_ARCHS else "unknown" if not arch else "unverified"


def _row(repo, detail, arch, best, a, ctx, train_ctx, n_quants, hw):
    """The result dict for one chosen file set (best) and its assessment (a)."""
    return {
        "repo": repo, "file": best["files"][0][0], "files": best["files"], "name": best["name"],
        "quant": best["quant"], "bits": round(quant_bits(best["quant"]), 1), "size": best["size"],
        "mode": a["mode"], "gpu_share": a["gpu_share"], "tps": a["tps"], "need_mb": a["need_mb"],
        "kv_mb": a["kv_mb"], "ctx": min(ctx, train_ctx) if train_ctx else ctx, "arch": arch,
        "compat": compat(arch), "compat_note": {"ok": "", "unknown": UNKNOWN_ARCH_NOTE}.get(compat(arch), COMPAT_NOTE),
        "params_b": round(a["params_b"], 1),
        "moe": a["moe"], "moe_ratio": a["moe_ratio"],
        "dynamic": bool(best.get("dynamic")), "other_quants": n_quants,
        "rating": rate(best["quant"], a["need_mb"], a["mode"], hw)[0], "rating_note": "",
        "downloads": as_int(detail.get("downloads")), "likes": as_int(detail.get("likes")),
        "updated": (detail.get("lastModified") or "")[:10], "created": (detail.get("createdAt") or "")[:10],
    }


def evaluate_repo(repo: str, detail, hw, tps_fn, ctx: int = DEFAULT_CTX, min_tps: int = 3,
                  min_bytes: int = MIN_MODEL_BYTES, keep_misses: bool = False, requested_file: str | None = None):
    """Hub model JSON (fetched with ?blobs=true) -> (result, reason).
    result is the best quantization that runs here (dict), or None, in which case reason says why:
    unreadable | gated | not-chat | no-gguf | too-big | too-slow.
    "rating" is one of RATINGS (rate()), and a file with a better one is chosen first: "close" nearly fills the memory,
    "squeezed" is cut down to 1 or 2 bits. "rating_note" says why in words.
    With requested_file, assess only the complete file set containing that exact path. If it is absent or
    has an unknown part size, the result is None with no-gguf.
    With keep_misses, a too-big or too-slow repo still returns a result (the smallest, or the fastest, file set,
    with its mode and need_mb) next to the reason, so a caller can show what it would take."""
    if not isinstance(detail, dict):
        return None, "unreadable"
    if detail.get("gated") or detail.get("private") or detail.get("disabled"):
        return None, "gated"
    meta = gguf_meta(detail)
    arch = str(meta.get("architecture") or "")
    if arch in NOT_CHAT_ARCHS:
        return None, "not-chat"
    groups = group_files(detail.get("siblings"), min_bytes)
    total_b = plausible_total_b(as_int(meta.get("total")) / 1e9, repo.split("/", 1)[-1])
    if requested_file is None:                             # a file the user names is theirs to choose, draft or not
        groups = [g for g in groups if not _DRAFT_FILES.search(g["files"][0][0])
                  and not (total_b and g["size"] * 8 < MIN_BITS * total_b * 1e9)]
    else:
        groups = [g for g in groups if any(f == requested_file for f, _ in g["files"])
                  and all(size > 0 for _, size in g["files"])]
    if not groups:
        return None, "no-gguf"
    name = repo.split("/", 1)[-1]
    train_ctx = as_int(meta.get("context_length"))

    fits, slow, all_rows = [], [], []
    for g in groups:
        a = assess(g["size"], hw, tps_fn, name, g["quant"], total_b, ctx, train_ctx)
        all_rows.append((g, a))
        if a["mode"] in ("no", "tight"):
            continue
        (fits if a["tps"] >= min_tps else slow).append((g, a))
    if not fits:
        if not keep_misses:
            return None, "too-slow" if slow else "too-big"
        g, a = max(slow, key=lambda p: p[1]["tps"]) if slow else min(all_rows, key=lambda p: p[1]["need_mb"])
        return _row(repo, detail, arch, g, a, ctx, train_ctx, 0, hw), "too-slow" if slow else "too-big"
    # The best rating first, then the highest quality that still runs well; beyond 8-bit extra size buys nothing, so the
    # smaller file wins.
    g, a = max(fits, key=lambda p: (-RATINGS.index(rate(p[0]["quant"], p[1]["need_mb"], p[1]["mode"], hw)[0]),
                                    min(quant_bits(p[0]["quant"]), 8.5), -p[0]["size"]))
    row = _row(repo, detail, arch, g, a, ctx, train_ctx, len(fits) - 1, hw)
    row["rating_note"] = rate(g["quant"], a["need_mb"], a["mode"], hw, named=requested_file is not None)[1]
    return row, ""


# --- Candidate lists and ranking ------------------------------------------------------------------------
HUB_SORTS = {"downloads": "downloads", "trending": "trendingScore", "recent": "createdAt"}


def list_urls(api: str, hub: str = "downloads", search: str = "", authors=(), default_authors=(), limit: int = 60) -> list:
    """Hub list queries to run: one per named author, else one global query plus one per default author."""
    base = (f"{api}/models?filter=gguf&pipeline_tag=text-generation&sort={HUB_SORTS.get(hub, 'downloads')}"
            f"&direction=-1&limit={limit}")
    if search:
        base += "&search=" + quote(search)
    names = list(authors) or [None] + list(default_authors)
    return [base + (f"&author={quote(a)}" if a else "") for a in names]


def parse_list(data) -> list:
    """Hub list JSON -> [{id, downloads, likes}] for public repos."""
    out = []
    for m in data if isinstance(data, list) else []:
        if isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"] and not m.get("private"):
            out.append({"id": m["id"], "downloads": as_int(m.get("downloads")), "likes": as_int(m.get("likes"))})
    return out


def popularity(row: dict) -> int:
    return row["downloads"] + row["likes"] * 20


def rank(results: list, sort: str = "new") -> list:
    """Usable models (>= 5 t/s) first, then newest first (same day: most popular; no date: last), or by
    popularity, size (bigger = more capable) or speed. In the default order popularity only breaks ties between
    models of the same day. In every order, the ratings come as in RATINGS (among the usable ones).
    This function applies no download floor: a caller that wants one (setup's MIN_DL, the
    radar's newest-models list) must filter before ranking."""
    def good(r):
        return -RATINGS.index(r.get("rating") or "ok")
    keys = {"size": lambda r: (r["tps"] >= USABLE_TPS, good(r), r["size"]),
            "speed": lambda r: (good(r), r["tps"], r["size"]),
            "popular": lambda r: (r["tps"] >= USABLE_TPS, good(r), popularity(r))}
    key = keys.get(sort, lambda r: (r["tps"] >= USABLE_TPS, good(r), r.get("created") or r.get("created_at") or "",
                                    popularity(r)))
    return sorted(results, key=key, reverse=True)
