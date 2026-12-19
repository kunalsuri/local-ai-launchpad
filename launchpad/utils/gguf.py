"""local-ai-launchpad: read a GGUF model's header, and work out how much memory it needs.

A .gguf file starts with a header of key/value metadata (spec: github.com/ggml-org/ggml, docs/gguf.md). It holds
exactly what the old estimate had to guess: how many layers the model has, how many key/value heads each layer
keeps and how wide they are, and the context it was trained on. With those, the context cache is arithmetic:

    cache bytes = context x sum over layers (kv_heads x (key_length + value_length)) x bytes per element

Some models keep less than that, and this file says so instead of pretending to be exact:
  - sliding-window attention (Gemma 2/3, ...): some layers only keep the last N tokens  -> "at most" figure
  - compressed attention (DeepSeek MLA): the cache is smaller than the plain formula       -> "at most" figure
  - recurrent layers (Mamba, RWKV, hybrids): a fixed-size state, not counted here         -> said so

Python standard library only. Reads files it is given and never writes. The network read (the first megabytes of
a file on Hugging Face, with an HTTP Range request) goes through model_setup.py, which owns all Hub traffic.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

MAGIC = b"GGUF"
MIB = 1048576
MAX_HEADER_BYTES = 64 * MIB          # a header bigger than this is not one we should be reading
OVERHEAD_MB = 600                    # compute buffers and runtime (hf_discover uses overhead_mb below too)
SMALL_WEIGHTS_MB = 1024              # a model with less weight than this gets SMALL_OVERHEAD_MB instead
SMALL_OVERHEAD_MB = 400              # measured peaks of small models were 64 to 215 MB over weights + cache
SMALL_ARRAY = 4096                   # arrays up to this length are kept (per-layer head counts); longer ones skipped
SKIP_BLOCK = 1 << 16                 # bytes read at a time to pass a vocabulary (a network read takes no more)
MAX_KEPT_ITEMS = 1 << 16            # array values kept from one header in all: past this, arrays are read and dropped
MAX_KEYS = 1 << 16                   # key/value pairs in one header (real files have under a hundred); more is refused

# GGUF value types (docs/gguf.md, enum gguf_metadata_value_type) -> struct format, size in bytes.
_SCALARS = {0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2), 4: ("<I", 4), 5: ("<i", 4), 6: ("<f", 4),
            7: ("<?", 1), 10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8)}
_STRING, _ARRAY = 8, 9

# Bytes per cached element for each llama-server --cache-type-k / --cache-type-v value. Quantized types store
# blocks of 32 values: q8_0 = 32 bytes + a 2-byte scale, q4_0 = 16 + 2, q4_1 = 16 + 2 + 2, q5_0 = 20 + 2, ...
# f8_e4m3 is an 8-bit float: one byte per value. This is exactly the list llama-server b12810 prints for -ctk / -ctv;
# a type that is not here is refused, never guessed.
CACHE_TYPES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "f8_e4m3": 1.0, "q8_0": 34 / 32, "q4_0": 18 / 32,
               "q4_1": 20 / 32, "iq4_nl": 18 / 32, "q5_0": 22 / 32, "q5_1": 24 / 32}


# ggml tensor types (ggml.h, enum ggml_type) -> (values per block, bytes per block), from ggml.c's type_traits.
# Used to find where the last tensor ends, so a file cut short is caught. A type missing here is never guessed:
# only its start (offset) counts, so an unknown type can make a short file look whole, never a whole file look short.
GGML_BLOCKS = {0: (1, 4), 1: (1, 2), 2: (32, 18), 3: (32, 20), 6: (32, 22), 7: (32, 24), 8: (32, 34), 9: (32, 36),
               10: (256, 84), 11: (256, 110), 12: (256, 144), 13: (256, 176), 14: (256, 210), 15: (256, 292),
               16: (256, 66), 17: (256, 74), 18: (256, 98), 19: (256, 50), 20: (32, 18), 21: (256, 110),
               22: (256, 82), 23: (256, 136), 24: (1, 1), 25: (1, 2), 26: (1, 4), 27: (1, 8), 28: (1, 8),
               29: (256, 56), 30: (1, 2), 34: (256, 54), 35: (256, 66), 39: (32, 17),
               # ggml.h and ggml-common.h at b13368: NVFP4, Q1_0, Q2_0, F8_E4M3, PTQ1_0
               40: (64, 36), 41: (128, 18), 42: (64, 18), 43: (1, 1), 143: (128, 28)}
GGML_TYPES_AT = "b13368"             # the llama.cpp release whose type list GGML_BLOCKS is
# Hybrid models whose header may leave out full_attention_interval: llama.cpp's default for each (src/models/*.cpp at
# b13368). Only these read the key; in them, layer i keeps a context cache only when (i + 1) % interval == 0.
FULL_ATTENTION_DEFAULT = {"qwen35": 4, "qwen35moe": 4, "qwen3next": 4, "qwen4exp": 4, "minimax-01": 8,
                          "clover_moe": 0, "zonos3": 0}
MAX_INTERVAL = 1 << 12
DEFAULT_ALIGNMENT = 32               # docs/gguf.md: tensor data starts at a multiple of general.alignment (default 32)
MAX_DIMS = 8                         # ggml tensors have at most 4; anything above this is a damaged table


class GGUFError(ValueError):
    """Not a GGUF file, a version this reader does not know, or a header that ends too early."""


_U64 = struct.Struct("<Q")


class _Reader:
    def __init__(self, stream, limit: int):
        self.stream, self.limit, self.pos = stream, limit, 0
        self.kept = 0                                        # array values kept so far (MAX_KEPT_ITEMS)
        self.ahead = b""                                     # bytes taken from the stream but not yet used

    def _take(self, n: int) -> bytes:
        """Up to n bytes: first those read ahead, then the stream. b"" only at the end of the stream."""
        if self.ahead:
            out, self.ahead = self.ahead[:n], self.ahead[n:]
            return out
        return self.stream.read(n)

    def read(self, n: int) -> bytes:
        if n < 0 or self.pos + n > self.limit:
            raise GGUFError(f"the header is larger than {self.limit // MIB} MB, or a length in it is wrong")
        out = bytearray()
        while len(out) < n:                                  # network streams can return less than asked
            chunk = self._take(n - len(out))
            if not chunk:
                raise GGUFError("the file ends inside its header (it may be incomplete)")
            out += chunk
        self.pos += n
        return bytes(out)

    def skip_strings(self, count: int) -> None:
        """Read past `count` strings (a vocabulary) a block at a time. One read per string made a 248,000-word
        vocabulary cost 0.6 s per file. Bytes read past the last string are kept for the next read."""
        while count:
            if self.pos >= self.limit:
                self.read(1)                                 # says the header is too large
            block = bytearray()
            while len(block) < min(SKIP_BLOCK, self.limit - self.pos):   # a short block only at the end of the file
                chunk = self._take(min(SKIP_BLOCK, self.limit - self.pos) - len(block))
                if not chunk:
                    break
                block += chunk
            if not block:
                self.read(1)                                 # says the file ends inside its header
            block = bytes(block)
            self.pos += len(block)
            at, end = 0, len(block)
            while count and at + 8 <= end:
                size = _U64.unpack_from(block, at)[0]
                if size > end - at - 8:
                    break
                at += 8 + size
                count -= 1
            self.pos -= end - at                             # give back what is not used yet
            self.ahead = block[at:] + self.ahead
            if count and at == 0:                            # one string longer than a block: skip it whole
                self.skip(self.unpack("<Q", 8))
                count -= 1

    def skip(self, n: int) -> None:
        while n > 0:
            step = min(n, MIB)
            self.read(step)
            n -= step

    def unpack(self, fmt: str, size: int):
        return struct.unpack(fmt, self.read(size))[0]

    def string(self) -> str:
        n = self.unpack("<Q", 8)
        return self.read(n).decode("utf-8", errors="replace")


MAX_NESTING = 4         # arrays of arrays: real files use none; a damaged one must not exhaust the stack


def _value(r: _Reader, vtype: int, depth: int = 0):
    if depth > MAX_NESTING:
        raise GGUFError(f"arrays nested more than {MAX_NESTING} deep (the header is damaged)")
    if vtype in _SCALARS:
        return r.unpack(*_SCALARS[vtype])
    if vtype == _STRING:
        return r.string()
    if vtype == _ARRAY:
        etype, count = r.unpack("<I", 4), r.unpack("<Q", 8)
        # A header from anyone on Hugging Face: thousands of short arrays must not all be kept (MAX_KEPT_ITEMS).
        keep = count <= SMALL_ARRAY and etype != _ARRAY and r.kept + count <= MAX_KEPT_ITEMS
        if etype in _SCALARS:
            fmt, size = _SCALARS[etype]
            if not keep:                                     # e.g. token scores: skip without decoding
                r.skip(size * count)
                return None
            r.kept += count
            return list(struct.unpack(f"<{count}{fmt[1]}", r.read(size * count)))    # one call, not one per value
        if not keep and etype == _STRING:                    # vocabularies: read past in blocks, not kept
            r.skip_strings(count)
            return None
        if not keep:
            for _ in range(count):
                _value(r, etype, depth + 1)
            return None
        r.kept += count
        return [_value(r, etype, depth + 1) for _ in range(count)]
    raise GGUFError(f"unknown value type {vtype} in the header")


def _tensor_end(r: _Reader) -> tuple:
    """Read one tensor entry -> the offset (from the start of the tensor data) where its bytes end, the value count
    and the ggml type."""
    r.string()                                               # name
    n_dims = r.unpack("<I", 4)
    if n_dims > MAX_DIMS:
        raise GGUFError(f"a tensor with {n_dims} dimensions (the tensor table is damaged)")
    count = 1
    for _ in range(n_dims):
        count *= r.unpack("<Q", 8)
    ttype, offset = r.unpack("<I", 4), r.unpack("<Q", 8)
    per_block, block_bytes = GGML_BLOCKS.get(ttype, (0, 0))
    return offset + (count // per_block * block_bytes if per_block else 0), count, ttype


def read_header(stream, limit: int = MAX_HEADER_BYTES, stop_at_tokenizer: bool = False, tensors: bool = False) -> dict:
    """Read the metadata of a GGUF file from a binary stream -> {key: value}. Long arrays (the vocabulary) are
    read past and stored as None. stop_at_tokenizer: stop at the first "tokenizer." key once the model's shape is
    known (converters write the shape first), so a network read does not fetch a whole vocabulary.
    tensors: also read the tensor table, and store in "__need_bytes__" how long the whole file must be."""
    r = _Reader(stream, limit)
    try:
        magic = r.read(4)
    except GGUFError:
        magic = b""                                          # shorter than the magic itself
    if magic != MAGIC:
        raise GGUFError("not a GGUF file")
    version = r.unpack("<I", 4)
    if version not in (2, 3):
        raise GGUFError(f"GGUF version {version} is not supported (2 and 3 are)")
    n_tensors = r.unpack("<Q", 8)
    n_kv = r.unpack("<Q", 8)
    if n_kv > MAX_KEYS:
        raise GGUFError(f"the header claims {n_kv:,} keys (more than {MAX_KEYS:,}: it is damaged or not a model)")
    meta = {"__version__": version}
    for _ in range(n_kv):
        key = r.string()
        if stop_at_tokenizer and key.startswith("tokenizer.") and shape(meta):
            meta["__partial__"] = True
            return meta
        meta[key] = _value(r, r.unpack("<I", 4))
    if tensors:
        end = parameters = 0
        unknown = set()
        for _ in range(n_tensors):
            stop, count, ttype = _tensor_end(r)
            end = max(end, stop)
            parameters += count
            if ttype not in GGML_BLOCKS:
                unknown.add(ttype)
        meta["__parameters__"] = parameters
        meta["__unknown_types__"] = sorted(unknown)
        align = meta.get("general.alignment")
        align = align if type(align) is int and align > 0 else DEFAULT_ALIGNMENT
        meta["__need_bytes__"] = -(-r.pos // align) * align + end
    return meta


def read_file(path) -> dict:
    """The header of a .gguf file on disk (the first part, for a split model), with its tensor table."""
    with open(path, "rb") as f:
        return read_header(f, tensors=True)


# --- The model's shape and its memory ---------------------------------------------------------------------
MAX_LAYERS, MAX_WIDTH, MAX_CTX = 4096, 1 << 20, 1 << 26      # far beyond any real model; anything larger is junk
MAX_EXPERTS = 1 << 16                                         # experts in one layer (real models: up to a few hundred)


def _int(value, hi: int, default=None) -> int:
    """A count from the header: a real integer from 0 to hi. Anything else (a string, a list, a float, a huge number)
    raises ValueError, so a strange file reads as "no shape" instead of taking the caller down."""
    if value is None and default is not None:
        return default
    if type(value) is not int or not 0 <= value <= hi:
        raise ValueError(f"unexpected value {value!r}")
    return value


def _per_layer(value, n_layer: int) -> list:
    if isinstance(value, list):
        return [_int(v, MAX_WIDTH) for v in value[:n_layer]] + [0] * max(0, n_layer - len(value))
    return [_int(value, MAX_WIDTH, 0)] * n_layer


def shape(meta: dict):
    """The numbers the cache depends on -> dict, or None when the header lacks them, or holds values no real model
    has (not a language model, a layout this reader does not know, or a damaged file)."""
    try:
        return _shape(meta)
    except ValueError:
        return None


def _shape(meta: dict):
    arch = meta.get("general.architecture")
    if not isinstance(arch, str) or not arch:
        return None
    g = lambda k: meta.get(f"{arch}.{k}")                    # noqa: E731
    if g("block_count") is None or g("embedding_length") is None or g("attention.head_count") is None:
        return None
    n_layer = _int(g("block_count"), MAX_LAYERS)
    n_embd = _int(g("embedding_length"), MAX_WIDTH)
    if not n_layer or not n_embd:
        return None
    n_head = _per_layer(g("attention.head_count"), n_layer)
    kv = g("attention.head_count_kv")
    n_head_kv = _per_layer(kv, n_layer) if kv is not None else list(n_head)
    if arch in FULL_ATTENTION_DEFAULT:                       # linear-attention layers keep a state, not a cache
        recurrent = g("attention.recurrent_layers")
        if isinstance(recurrent, list) and len(recurrent) >= n_layer:
            flags = [bool(v) for v in recurrent[:n_layer]]
        else:
            every = g("full_attention_interval")
            every = FULL_ATTENTION_DEFAULT[arch] if every is None else every
            if type(every) is not int or not 0 < every <= MAX_INTERVAL:
                raise ValueError("full_attention_interval")
            flags = [(i + 1) % every != 0 for i in range(n_layer)]
        n_head_kv = [0 if r else h for h, r in zip(n_head_kv, flags)]
    widest = max(n_head) or 1
    k_len = _int(g("attention.key_length"), MAX_WIDTH, n_embd // widest)
    v_len = _int(g("attention.value_length"), MAX_WIDTH, n_embd // widest)
    notes = []
    if g("attention.sliding_window"):
        notes.append("sliding")
    if g("attention.kv_lora_rank"):
        notes.append("compressed")
    if any(k.startswith(f"{arch}.ssm.") or k.startswith(f"{arch}.rwkv.") or k.startswith(f"{arch}.wkv.")
           for k in meta):
        notes.append("recurrent")
    return {"arch": arch, "n_layer": n_layer, "n_embd": n_embd, "n_head_kv": n_head_kv, "k_len": k_len,
            "v_len": v_len, "train_ctx": _int(g("context_length"), MAX_CTX, 0), "notes": notes,
            "name": meta.get("general.name") or ""}


def active_params(meta: dict, total: float):
    """A mixture of experts: the parameters one token reads -> a number, or None for a dense model or a header that
    does not say enough (nothing is guessed). The name may not say it is one (gpt-oss-20b); the header does.
    In llama.cpp each mixture-of-experts layer holds expert_count copies of three matrices of embedding_length x
    expert_feed_forward_length (gate, up, down: src/models/qwen3moe.cpp and openai-moe.cpp, ggml-org/llama.cpp master
    at ef5421c), and a token uses expert_used_count of them. Shared experts, attention and embeddings are read for every
    token, so they stay in. Layers before leading_dense_block_count have no experts, and with interleave_moe_layer_step
    or moe_every_n_layers only every n-th layer has them. total: the file's parameter count (the Hub's gguf "total")."""
    arch = meta.get("general.architecture") if isinstance(meta, dict) else None
    if not isinstance(arch, str) or not arch or not total or total <= 0:
        return None
    g = lambda k: meta.get(f"{arch}.{k}")                    # noqa: E731
    try:
        n_layer = _int(g("block_count"), MAX_LAYERS)
        n_embd = _int(g("embedding_length"), MAX_WIDTH)
        n_expert = _int(g("expert_count"), MAX_EXPERTS, 0)
        used = _int(g("expert_used_count"), MAX_EXPERTS, 0)
        width = g("expert_feed_forward_length")
        width = _per_layer(width, n_layer)[-1] if width is not None else 0
        lead = _int(g("leading_dense_block_count"), n_layer, 0)
        step = max(_int(g("interleave_moe_layer_step"), MAX_LAYERS, 1), _int(g("moe_every_n_layers"), MAX_LAYERS, 1), 1)
    except ValueError:
        return None
    if not (0 < used < n_expert) or not width:
        return None
    expert_layers = (n_layer - lead) // step
    experts = expert_layers * n_expert * 3 * n_embd * width
    if not 0 < experts < total:
        return None
    return total - experts * (n_expert - used) // n_expert


def cache_type_bytes(name: str) -> float:
    if name not in CACHE_TYPES:
        raise ValueError(f"unknown cache type {name!r}; llama-server takes: {', '.join(CACHE_TYPES)}")
    return CACHE_TYPES[name]


def kv_cache_bytes(s: dict, ctx: int, type_k: str = "f16", type_v: str = "f16") -> int:
    """Bytes of context cache for `ctx` tokens. ctx 0 means what llama-server does with -c 0: the trained context."""
    ctx = ctx or s["train_ctx"]
    heads = sum(s["n_head_kv"])
    per_token = heads * (s["k_len"] * cache_type_bytes(type_k) + s["v_len"] * cache_type_bytes(type_v))
    return int(ctx * per_token)


def overhead_mb(weights_mb: int) -> int:
    """Memory for compute buffers and the runtime, on top of weights and cache, in MB. 600 MB over-counted small models:
    llama-server b13368 on CPU peaked 64 to 215 MB above weights + cache for 2B and 1.7B files with under 1 GB of
    weights, at 4,096 to 262,144 tokens (measured by the owner, 2026-12-19). Those get 400 MB, still above every
    measured figure; nothing was measured for larger models, so they keep 600 MB."""
    return SMALL_OVERHEAD_MB if weights_mb < SMALL_WEIGHTS_MB else OVERHEAD_MB


def estimate(s: dict, weights_bytes: int, ctx: int, type_k: str = "f16", type_v: str = "f16") -> dict:
    """Memory to run the model: weights + cache + overhead, in MB, and how sure the figure is."""
    kv = kv_cache_bytes(s, ctx, type_k, type_v) // MIB
    weights = weights_bytes // MIB
    notes = set(s["notes"])
    bound = "at_most" if {"sliding", "compressed"} & notes else "at_least" if "recurrent" in notes else "exact"
    extra = overhead_mb(weights)
    return {"weights_mb": weights, "kv_mb": kv, "overhead_mb": extra, "need_mb": weights + kv + extra,
            "ctx": ctx or s["train_ctx"], "train_ctx": s["train_ctx"], "type_k": type_k, "type_v": type_v,
            "bound": bound, "notes": list(s["notes"])}


NOTE_TEXT = {
    "sliding": "Some layers only remember a window of recent text, so the real cache is smaller than this.",
    "compressed": "This model compresses its cache, so the real cache is smaller than this.",
    "recurrent": "Its recurrent layers keep a small fixed-size state that is not counted here.",
}


SHARD = re.compile(r"^(?P<stem>.+)-(?P<n>\d{5})-of-(?P<total>\d{5})\.gguf$", re.I)   # one part of a split model


def weights_bytes(path: Path) -> int:
    """Size of a model on disk; a split model (-00001-of-00003.gguf) is all of its parts."""
    path = Path(path)
    m = SHARD.match(path.name)
    if not m or int(m.group("n")) != 1:
        return path.stat().st_size
    total = 0
    for i in range(1, int(m.group("total")) + 1):
        part = path.with_name(f"{m.group('stem')}-{i:05d}-of-{m.group('total')}.gguf")
        total += part.stat().st_size if part.is_file() else 0
    return total


# Speculative-decoding drafts: llama.cpp loads one only next to its target model (llama-server -m TARGET -md DRAFT),
# never on its own: alone, llama-server stops with "<arch> requires ctx_other to be set". Names from src/llama-arch.cpp,
# the check from src/llama-context.cpp and the use from docs/speculative.md (ggml-org/llama.cpp master, read 2026-12-18).
# DFlash2, DSpark and LiliCorr drafts are DFlash backbones and carry the dflash architecture (docs/speculative.md).
DRAFT_ARCHS = {"dflash": "DFlash", "eagle3": "EAGLE-3", "gemma4-assistant": "Gemma 4 assistant"}


def draft_why(arch) -> str:
    """Why a file of this architecture cannot run on its own, or "" when it can."""
    kind = DRAFT_ARCHS.get(arch) if isinstance(arch, str) else None
    if not kind:
        return ""
    return (f"This is a {kind} draft file, not a model you can chat with. It only makes its own target model reply "
            "faster: llama-server loads it next to that model (-md), never alone.")


UNKNOWN_NAMED = 5                    # unknown tensor types named in the reason; the rest are counted


def unknown_why(types) -> str:
    """Why upstream llama-server may not load a file with tensors of these ggml types, or "" when there are none."""
    if not types:
        return ""
    types = list(types)
    names = ", ".join(str(t) for t in types[:UNKNOWN_NAMED])       # a damaged header can list thousands
    if len(types) > UNKNOWN_NAMED:
        names += f" and {len(types) - UNKNOWN_NAMED:,} more"
    return (f"This file has tensors of type {names}, which llama.cpp {GGML_TYPES_AT} does not know. The official "
            "llama-server stops when it loads it. It needs a llama.cpp build that knows this type (often the "
            "publisher's own fork), or a file of the same model in a common type such as Q4_K_M.")


def describe(path) -> dict:
    """Everything the page and the CLI show about one local model file -> dict (with "error" if unreadable)."""
    path = Path(path)
    try:
        meta = read_file(path)
    except (OSError, GGUFError) as e:
        return {"file": path.name, "error": str(e)}
    s = shape(meta)
    out = {"file": path.name, "arch": meta.get("general.architecture") or "", "name": meta.get("general.name") or "",
           "need_bytes": meta["__need_bytes__"], "parameters": meta["__parameters__"],
           "author": meta.get("general.author"), "label": meta.get("general.size_label"),
           "file_type": meta.get("general.file_type")}
    out["draft"] = draft_why(out["arch"])
    out["unknown_types"] = meta.get("__unknown_types__", [])
    out["unknown_why"] = unknown_why(out["unknown_types"])
    have = path.stat().st_size
    if have < out["need_bytes"]:
        out["incomplete"] = {"have": have, "need": out["need_bytes"]}
    if not s:
        out["error"] = "the header does not describe a language model's layers"
        return out
    out.update(shape=s, weights_bytes=weights_bytes(path))
    return out


def main(argv=None) -> int:
    """`python utils/gguf.py FILE [--ctx N] [--cache-type-k T] [--cache-type-v T]`: print what FILE needs."""
    import argparse
    p = argparse.ArgumentParser(prog="gguf", description="How much memory a .gguf model needs to run.")
    p.add_argument("file")
    p.add_argument("--ctx", type=int, default=0, help="context length (default: the model's trained context)")
    p.add_argument("--cache-type-k", default="f16", choices=sorted(CACHE_TYPES))
    p.add_argument("--cache-type-v", default="f16", choices=sorted(CACHE_TYPES))
    a = p.parse_args(argv)
    d = describe(a.file)
    if d.get("incomplete"):
        cut = d["incomplete"]
        print(f"{d['file']}: incomplete, {cut['have'] // MIB} MB of {cut['need'] // MIB} MB. llama-server cannot "
              "load it: download it again.")
        return 1
    if d.get("error"):
        print(f"{d['file']}: {d['error']}")
        return 1
    e = estimate(d["shape"], d["weights_bytes"], a.ctx, a.cache_type_k, a.cache_type_v)
    s = d["shape"]
    print(f"{d['file']}  ({s['arch']}, {s['n_layer']} layers, trained on {s['train_ctx']} tokens)")
    word = {"at_most": "at most ", "at_least": "at least "}.get(e["bound"], "")
    print(f"  weights {e['weights_mb']} MB + context cache {word}{e['kv_mb']} MB ({e['ctx']} tokens, "
          f"K {e['type_k']} / V {e['type_v']}) + overhead {e['overhead_mb']} MB = {word}{e['need_mb']} MB")
    for n in e["notes"]:
        print("  " + NOTE_TEXT[n])
    return 0


if __name__ == "__main__":
    from term import require_python

    require_python()
    raise SystemExit(main())
