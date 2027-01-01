"""A realistic barometer snapshot for the page tests: the real barometer.assemble() run on the tests/fixtures/barometer_*
listings plus a few more models, so every label (ok, slow, big, nogguf, gated) and a European maker are on screen. The
page is tested on the shape the code really writes, not on a hand-made one."""
import json
import os
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import barometer  # noqa: E402
from hardware import Hw  # noqa: E402

FIXTURES = HERE / "fixtures"
GB = 1_000_000_000
NOW = 1_800_000_000.0
HW = Hw(ram_mb=32768, cores=8, gpu_kind="none")        # about 19.6 GB usable for a model


def tps(size, mode):
    """A computer with 40 GB/s of memory bandwidth: a 4 GB file runs at 10 tokens/s, a 14 GB one at 2."""
    return 40 * GB // max(size, 1)


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def raw(repo, **kw):
    d = {"id": repo, "createdAt": "2026-12-01T00:00:00.000Z", "downloads": 1000, "likes": 5,
         "pipeline_tag": "text-generation", "tags": [], "cardData": {}}
    d.update(kw)
    return d


def copy_of(repo, base, **kw):
    return raw(repo, tags=["gguf", f"base_model:quantized:{base}"], cardData={"base_model": base},
               gguf={"architecture": "llama", "context_length": 8192, "total": 8 * GB}, **kw)


def detail(files, **extra):
    d = {"gated": False, "private": False, "gguf": {"architecture": "llama", "context_length": 8192, "total": 8 * GB},
         "siblings": [{"rfilename": n, "size": s, "lfs": {"sha256": "ab" * 32}} for n, s in files]}
    d.update(extra)
    return d


def listings() -> dict:
    """Parsed listings per list, the way a refresh would hand them to assemble()."""
    raws = {
        "maker:Mistral AI": fixture("barometer_listing_mistralai.json")["models"],
        "source:unsloth": fixture("barometer_listing_unsloth.json")["models"]
        + [copy_of("unsloth/gemma-4-12b-it-GGUF", "google/gemma-4-12b-it", downloads=90000),
           copy_of("unsloth/Kimi-Plan-GGUF", "someone/Kimi-Plan", gated="manual")],
        "source:lmstudio-community": fixture("barometer_listing_lmstudio.json")["models"],
        "source:ggml-org": fixture("barometer_listing_ggml.json")["models"]
        + [copy_of("ggml-org/gemma-4-e2b-it-GGUF", "google/gemma-4-e2b-it")],
        "maker:Google": [raw("google/gemma-4-12b-it", createdAt="2026-12-03T00:00:00.000Z"),
                         raw("google/gemma-4-e2b-it", createdAt="2026-11-20T00:00:00.000Z")],
        "maker:Amazon": [raw("amazon/Nova-Lite-9B", createdAt="2026-12-07T00:00:00.000Z")],
        # Every GGUF repo on the Hub, trending first: a coding mixture of experts and a reasoning distill join the rows.
        "trending": [copy_of("bartowski/Qwen3-Coder-30B-A3B-Instruct-GGUF", "Qwen/Qwen3-Coder-30B-A3B-Instruct",
                             downloads=250000, createdAt="2026-11-25T00:00:00.000Z"),
                     copy_of("unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF", "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
                             downloads=40000, createdAt="2026-10-01T00:00:00.000Z")]
        + fixture("barometer_listing_unsloth.json")["models"][:1],
    }
    return {lid: barometer.parse_listing(items)[0] for lid, items in raws.items()}


DETAILS = {
    "unsloth/gemma-4-12b-it-gguf": detail([("gemma-4-12b-it-Q4_K_M.gguf", 4 * GB)]),
    "ggml-org/gemma-4-e2b-it-gguf": detail([("gemma-4-e2b-it-Q8_0.gguf", 2 * GB)]),
}


OLLAMA = {"status": "ok", "note": "Read from the Ollama library page; it may break when that page changes.", "looked": "ollama.com/library",
          "rows": [{"name": "gemma4", "pulls": 2700000, "pulls_text": "2.7M", "hf_key": "google/gemma-4-12b-it"},
                   {"name": "an-ollama-model-with-a-very-long-name-that-has-nowhere-to-wrap-1234567890", "pulls": 310000, "pulls_text": "310K", "hf_key": None}]}


def snapshot(now: float = NOW, ollama: bool = False) -> dict:
    """A saved snapshot, as a refresh writes it (ollama=True adds the Ollama tab's data)."""
    out = barometer.assemble(listings(), barometer.all_makers(), HW, tps, DETAILS)
    state = {lid: {"ok": True, "why": "", "count": len(keys)} for lid, keys in out["lists"].items()}
    snap = dict(out, format=barometer.FORMAT, updated_at=barometer.iso(now), updated_ts=now, hw=HW.sig(),
                status={"lists": state, "requests": 20, "skipped": 0, "details_wanted": 3, "details_fetched": 3, "notes": []})
    snap["movers"] = barometer.movers(None, snap)
    if ollama:
        snap["ollama"] = json.loads(json.dumps(OLLAMA))
    return snap


def make_view(folder, now: float = NOW, age: int = 90, ollama: bool = False) -> dict:
    """Write the snapshot under `folder` (as LP_RADAR_DIR) and return what GET /api/barometer answers `age` seconds later."""
    with mock.patch.dict(os.environ, {"LP_RADAR_DIR": str(folder)}):
        barometer._write(snapshot(now, ollama))
        return barometer.view(now=now + age)
