"""Tests for utils/hf_discover.py and `model-setup --discover`. No network, GPU or llama.cpp needed:
the Hugging Face API is faked, as in test_model_setup.py. Run: python3 -m unittest discover -s tests -v
"""
import json
import sys
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import downloads  # noqa: E402
import hf_discover as hd  # noqa: E402
import test_model_setup as tms  # noqa: E402  (module import: its test classes are not collected twice)
import hub  # noqa: E402
from fakes import PublishesAny  # noqa: E402
import model_setup as ms  # noqa: E402
import state  # noqa: E402

GB = 1073741824
MB = 1048576


def sib(name, size):
    return {"rfilename": name, "size": size}


def detail(files, arch="llama", total=None, **extra):
    d = {"gated": False, "private": False, "downloads": 1000, "likes": 5, "lastModified": "2026-09-01T00:00:00.000Z",
         "gguf": {"architecture": arch, "context_length": 32768, **({"total": total} if total else {})},
         "siblings": [sib(*f) for f in files]}
    d.update(extra)
    return d


def tps_for(hw):
    return lambda size, mode: ms.est_tps(size, mode, hw)


class TestNames(unittest.TestCase):
    def test_params(self):
        self.assertEqual(hd.parse_params_b("Qwen3-Coder-30B-A3B-Instruct-GGUF"), 30.0)
        self.assertEqual(hd.parse_params_b("Llama-3.2-1B-Instruct"), 1.0)
        self.assertEqual(hd.parse_params_b("gemma-3-4b-it"), 4.0)
        self.assertEqual(hd.parse_params_b("LFM2.5-230M"), None)
        self.assertEqual(hd.parse_active_b("Qwen3-Coder-30B-A3B-Instruct-GGUF"), 3.0)
        self.assertIsNone(hd.parse_active_b("Llama-3.2-1B"))

    def test_quant_names(self):
        for name, want in [("Model-Q4_K_M.gguf", "Q4_K_M"), ("dir/Model-UD-Q4_K_XL.gguf", "Q4_K_XL"),
                           ("m-q8_0.gguf", "Q8_0"), ("m-IQ4_XS.gguf", "IQ4_XS"), ("m-BF16.gguf", "BF16"),
                           ("m.F16.gguf", "F16"), ("Qwen3-4B.gguf", ""), ("m-Q6_K-00001-of-00002.gguf", "Q6_K"),
                           ("Ternary-Bonsai-2-2B-PTQ1_0.gguf", "PTQ1_0"), ("m-TQ1_0.gguf", "TQ1_0"), ("m-Q2_0.gguf", "Q2_0")]:
            self.assertEqual(hd.quant_of(name), want, name)

    def test_bits_rank_quality(self):
        order = ["IQ2_XS", "Q3_K_M", "Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "F16"]
        bits = [hd.quant_bits(q) for q in order]
        self.assertEqual(bits, sorted(bits))
        self.assertLess(hd.quant_bits("IQ1_S"), 3)
        self.assertEqual(hd.quant_bits("PTQ1_0"), 1.75, "128 values in 28 bytes (gguf.GGML_BLOCKS, type 143)")


class TestFiles(unittest.TestCase):
    def test_singles_shards_and_junk(self):
        g = hd.group_files([
            sib("README.md", 9000), sib("M-Q4_K_M.gguf", 2 * GB), sib("mmproj-M-f16.gguf", 800 * MB),
            sib("M-imatrix.gguf", 900 * MB), sib("tiny-Q4_0.gguf", 100 * MB),
            sib("big/M-Q8_0-00001-of-00002.gguf", 5 * GB), sib("big/M-Q8_0-00002-of-00002.gguf", 4 * GB),
            sib("broken-Q6_K-00001-of-00003.gguf", 3 * GB), sib("broken-Q6_K-00003-of-00003.gguf", 3 * GB)])
        self.assertEqual([(x["quant"], x["size"], len(x["files"])) for x in g],
                         [("Q4_K_M", 2 * GB, 1), ("Q8_0", 9 * GB, 2)])
        self.assertEqual(g[1]["files"][0][0], "big/M-Q8_0-00001-of-00002.gguf")   # first shard is what llama.cpp loads

    def test_shards_with_different_totals_are_never_one_model(self):
        """a-00001-of-00003 is not part 1 of a-...-of-00002: mixing them would download a set llama.cpp cannot load."""
        g = hd.group_files([sib("a-Q4_K_M-00001-of-00002.gguf", GB), sib("a-Q4_K_M-00002-of-00002.gguf", GB),
                            sib("a-Q4_K_M-00001-of-00003.gguf", GB)], 0)
        self.assertEqual([[f for f, _ in x["files"]] for x in g],
                         [["a-Q4_K_M-00001-of-00002.gguf", "a-Q4_K_M-00002-of-00002.gguf"]])

    def test_a_huge_declared_shard_count_costs_nothing(self):
        import time
        sibs = [sib(f"m{i}-00001-of-99999.gguf", GB) for i in range(3000)]
        began = time.monotonic()
        self.assertEqual(hd.group_files(sibs, 0), [])
        self.assertLess(time.monotonic() - began, 1.0)


    def test_malformed_hub_json_is_skipped_not_fatal(self):                                     # review 4
        junk = ["junk", None, 7, {"rfilename": 5}, {"rfilename": "x-Q4_K_M.gguf", "size": "big"}]
        g = hd.group_files([sib("M-Q4_K_M.gguf", 2 * GB)] + junk, 0)
        self.assertEqual([x["files"][0][0] for x in g if x["size"]], ["M-Q4_K_M.gguf"])
        hw = ms.Hw(ram_mb=65536, cores=8)
        for meta in ("junk", ["x"], {"total": "abc", "context_length": "lots", "architecture": 5}):
            d = detail([("M-Q4_K_M.gguf", 2 * GB)], gguf=meta)
            found, why = hd.evaluate_repo("o/M-GGUF", d, hw, tps_for(hw))
            self.assertTrue(found or why, meta)               # no exception: a result or a reason
        d = detail([("M-Q4_K_M.gguf", 2 * GB)], gguf="junk")
        d["siblings"] += junk
        with unittest.mock.patch.object(hub, "http_json", return_value=d):
            self.assertIsInstance(ms.dynamic_alternatives(d, hw, "M", 0.0, "M-Q4_K_M.gguf"), list)

    def test_find_upgrades_survives_a_malformed_detail(self):                                  # review 4
        hw = ms.Hw(ram_mb=65536, cores=8)
        d = detail([("M-Q4_K_M.gguf", 2 * GB)], gguf={"total": "abc"})
        d["siblings"] += ["junk", 3]
        with unittest.mock.patch.object(ms, "fetch_candidates", return_value=[("o/M-GGUF", 500, 1, "2026-10-01")]), \
                unittest.mock.patch.object(hub, "http_json", return_value=d), \
                unittest.mock.patch.object(state, "get", return_value=""), \
                unittest.mock.patch.object(state, "get_int", return_value=0):
            rows = ms.find_upgrades("2026-09-01", hw)
        self.assertEqual([r["repo"] for r in rows], ["o/M-GGUF"])


class TestProjector(unittest.TestCase):
    """Vision models ship a projector (mmproj) next to the model: pick one llama.cpp can load, best quality first."""

    def test_prefers_f16_then_bf16_then_q8(self):
        sibs = [sib("m-Q4_K_M.gguf", 2 * GB), sib("mmproj-model-q8_0.gguf", 400 * MB), sib("mmproj-model-f16.gguf", 800 * MB),
                sib("mmproj-BF16.gguf", 800 * MB)]
        self.assertEqual(hd.projector_for(sibs), ("mmproj-model-f16.gguf", 800 * MB))
        self.assertEqual(hd.projector_for(sibs[1:2] + sibs[3:]), ("mmproj-BF16.gguf", 800 * MB))
        self.assertEqual(hd.projector_for([sib("mmproj-x-Q8_0.gguf", 1), sib("mmproj-x-F32.gguf", 2)]), ("mmproj-x-Q8_0.gguf", 1))

    def test_none_when_the_repo_has_no_projector(self):
        self.assertIsNone(hd.projector_for([sib("m-Q4_K_M.gguf", GB), sib("imatrix.dat", 1)]))
        self.assertIsNone(hd.projector_for(None))

    def test_projector_files_are_still_never_offered_as_models(self):
        self.assertEqual([g["name"] for g in hd.group_files([sib("mmproj-model-f16.gguf", 900 * MB), sib("m-Q4_K_M.gguf", GB)])],
                         ["m-Q4_K_M"])


class TestFit(unittest.TestCase):
    def hw(self, ram=16384, vram=0, kind="none", usable=False):
        return ms.Hw(ram_mb=ram, cores=8, gpu_kind=kind, gpu_name="T", vram_mb=vram, gpu_usable=usable)

    def test_kv_cache_grows_with_model_and_context(self):
        small, big = hd.kv_cache_mb(1, 4096), hd.kv_cache_mb(70, 4096)
        self.assertTrue(100 < hd.kv_cache_mb(8, 4096) < 1000)
        self.assertGreater(big, small * 5)
        self.assertEqual(hd.kv_cache_mb(8, 4096), hd.kv_cache_mb(8, 8192, train_ctx=4096))   # capped by training length

    def test_place(self):
        gpu = self.hw(32768, 8192, "nvidia", True)
        self.assertEqual(hd.place(6000, gpu), ("gpu", 1.0))
        mode, share = hd.place(12000, gpu)
        self.assertEqual(mode, "partial")
        self.assertTrue(0.5 < share < 0.7)
        self.assertEqual(hd.place(30000, gpu)[0], "no")
        self.assertEqual(hd.place(12000, self.hw(32768, 8192, "nvidia", False)), ("cpu", 0.0))   # GPU unused by build
        self.assertEqual(hd.place(11000, self.hw(16384))[0], "tight")
        self.assertEqual(hd.place(9000, self.hw(16384))[0], "cpu")
        self.assertEqual(hd.place(8000, self.hw(16384, 0, "apple", True))[0], "gpu")

    def test_partial_speed_between_cpu_and_gpu(self):
        hw = self.hw(32768, 8192, "nvidia", True)
        f = tps_for(hw)
        size = 10 * GB
        part = hd.speed(size, "partial", 0.6, f)
        self.assertTrue(f(size, "cpu") < part < f(size, "gpu"))

    def test_partial_speed_is_not_cut_by_rounding_each_half_first(self):
        """Qwen3-14B Q4_K_M (9.0 GB) on an 8 GB card: three quarters on the GPU. Each half's speed is not rounded
        down to a whole number before the two are added: then the CPU half (1.78 t/s) would count as 1 and the estimate
        would fall from 6 to 3 t/s: 'slow' instead of 'usable'."""
        hw = self.hw(32768, 8192, "nvidia", True)
        size = 9_001_753_984
        mb = size // MB
        gpu, cpu = 2500 * 102 / mb, 150 * 102 / mb            # bench.default_tps without its rounding
        exact = 1 / (0.75 / gpu + 0.25 / cpu)
        self.assertEqual(int(exact), 6)
        self.assertEqual(hd.speed(size, "partial", 0.75, tps_for(hw)), 6)

    def test_a_cpu_half_under_one_token_a_second_is_not_counted_as_one(self):
        """A CPU half of 0.53 t/s was rounded to 0 and then raised to 1, so a 30 GB model with a fifth on the GPU
        was given 1 t/s instead of 0.66 (and passed a 1 t/s floor it does not reach)."""
        hw = self.hw(65536, 8192, "nvidia", True)
        size = 30 * GB
        mb = size // MB
        exact = 1 / (0.2 / (2500 * 102 / mb) + 0.8 / (150 * 102 / mb))
        self.assertLess(exact, 1)
        self.assertEqual(hd.speed(size, "partial", 0.2, tps_for(hw)), 0)

    def test_types_without_a_fast_cpu_kernel_get_a_lower_cpu_estimate(self):
        """The owner's measurements on 4 CPU cores, llama.cpp b13368: the bandwidth estimate says
        PTQ1_0 37, Q2_0 29 and Q1_0 64 tokens/s; the real speeds are 3.5, 26 and 39 to 45. The corrected estimate
        must not be above any real figure. Types that are not measured keep the plain estimate."""
        cpu = self.hw(16384)
        f = tps_for(cpu)
        for quant, plain, real in (("PTQ1_0", 37, 3.5), ("Q2_0", 29, 26), ("Q1_0", 64, 39)):
            with self.subTest(quant=quant):
                self.assertLessEqual(plain * hd.CPU_SLOW_TYPES[quant], real)
                size = 600 * MB
                self.assertEqual(hd.speed(size, "cpu", 0.0, f, quant=quant), int(f(size, "cpu") * hd.CPU_SLOW_TYPES[quant]))
                self.assertLess(hd.speed(size, "partial", 0.5, tps_for(self.hw(32768, 8192, "nvidia", True)), quant=quant),
                                hd.speed(size, "partial", 0.5, tps_for(self.hw(32768, 8192, "nvidia", True))))
        self.assertEqual(set(hd.CPU_SLOW_TYPES), {"PTQ1_0", "Q2_0", "Q1_0"}, "only measured types")
        for quant in ("Q4_K_M", "IQ2_XXS", "TQ1_0", ""):
            self.assertEqual(hd.speed(600 * MB, "cpu", 0.0, f, quant=quant), f(600 * MB, "cpu"), quant)
        gpu = self.hw(32768, 8192, "nvidia", True)
        self.assertEqual(hd.speed(600 * MB, "gpu", 1.0, tps_for(gpu), quant="PTQ1_0"), tps_for(gpu)(600 * MB, "gpu"),
                         "nothing was measured on a graphics card")

    def test_assess_passes_the_quantization_to_the_speed(self):
        cpu = self.hw(16384)
        plain = hd.assess(600 * MB, cpu, tps_for(cpu), "Bonsai-1.7B", "Q4_K_M")["tps"]
        slow = hd.assess(600 * MB, cpu, tps_for(cpu), "Bonsai-1.7B", "PTQ1_0")["tps"]
        self.assertEqual(slow, int(plain * hd.CPU_SLOW_TYPES["PTQ1_0"]))

    def test_budget_and_prefilter(self):
        cpu = self.hw(8192)
        self.assertTrue(hd.plausibly_fits("a/Tiny-1B-GGUF", cpu))
        self.assertTrue(hd.plausibly_fits("a/NoSizeInName-GGUF", cpu))
        self.assertFalse(hd.plausibly_fits("a/Huge-70B-GGUF", cpu))
        self.assertTrue(hd.plausibly_fits("a/Huge-70B-GGUF", self.hw(131072)))


class TestEvaluate(unittest.TestCase):
    hw = ms.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="T", vram_mb=12288, gpu_usable=True)

    def ev(self, repo, d, **kw):
        return hd.evaluate_repo(repo, d, self.hw, tps_for(self.hw), **kw)

    def test_picks_highest_quality_that_fits(self):
        d = detail([("M-Q2_K.gguf", 3 * GB), ("M-Q4_K_M.gguf", 5 * GB), ("M-Q6_K.gguf", 7 * GB),
                    ("M-Q8_0.gguf", 15 * GB)], total=8_000_000_000)
        r, why = self.ev("o/M-8B-GGUF", d)
        self.assertEqual((r["quant"], r["mode"], why), ("Q6_K", "gpu", ""))
        self.assertEqual(r["other_quants"], 2)
        self.assertEqual(r["compat"], "ok")

    def test_prefers_smaller_file_beyond_8_bit(self):
        d = detail([("M-F16.gguf", 3 * GB), ("M-Q8_0.gguf", 1600 * MB)], total=1_500_000_000)
        self.assertEqual(self.ev("o/M-1.5B-GGUF", d)[0]["quant"], "Q8_0")

    def test_split_model_is_summed_and_downloadable(self):
        d = detail([("M-Q4_K_M-00001-of-00002.gguf", 5 * GB), ("M-Q4_K_M-00002-of-00002.gguf", 4 * GB)])
        r, _ = self.ev("o/M-14B-GGUF", d)
        self.assertEqual((r["size"], len(r["files"]), r["mode"]), (9 * GB, 2, "gpu"))

    def test_reasons(self):
        big = detail([("M-Q4_K_M.gguf", 40 * GB)], total=70_000_000_000)
        self.assertEqual(self.ev("o/M-70B", big)[1], "too-big")
        self.assertEqual(self.ev("o/M", detail([("M-Q4_K_M.gguf", GB)], gated="auto"))[1], "gated")
        self.assertEqual(self.ev("o/M", detail([("README.md", 5)]))[1], "no-gguf")
        self.assertEqual(self.ev("o/M", detail([("m-F16.gguf", GB)], arch="bert"))[1], "not-chat")
        self.assertEqual(self.ev("o/M", None)[1], "unreadable")
        # fits in RAM but the speed estimate is below the floor
        cpu_hw = ms.Hw(ram_mb=32768, cores=8)
        slow = detail([("M-Q4_K_M.gguf", 14 * GB)], total=24_000_000_000)
        self.assertEqual(hd.evaluate_repo("o/M-24B", slow, cpu_hw, tps_for(cpu_hw), min_tps=5)[1], "too-slow")

    def test_speed_up_drafts_in_a_model_repo_are_never_the_file_offered(self):
        """Found 2026-12-19 on Discover, live: unsloth/Qwen4-35B-A3B-GGUF was rated "Runs well: about 493 tokens/s" on a
        4-core CPU with 16 GB, for MTP/dflash-Qwen4-35B-A3B-Q8_0.gguf (431 MB): a DFlash draft, which llama-server only
        loads next to its target model. The repo's own file list, sizes and gguf.total (56,376,690,560) from the Hub."""
        cpu = ms.Hw(ram_mb=16384, cores=4)
        files = [("MTP/dflash-Qwen4-35B-A3B-Q4_K_M.gguf", 240357440), ("MTP/dflash-Qwen4-35B-A3B-Q8_0.gguf", 431124544),
                 ("MTP/mtp-Qwen4-35B-A3B-Q4_K.gguf", 1578429920), ("MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf", 2006805984),
                 ("MTP/mtp-Qwen4-35B-A3B-BF16.gguf", 3763559936),
                 ("UD-IQ1_S/Qwen4-35B-A3B-UD-IQ1_S-00001-of-00002.gguf", 9752076384),
                 ("UD-IQ1_S/Qwen4-35B-A3B-UD-IQ1_S-00002-of-00002.gguf", 11520258240)]
        d = detail(files, arch="qwen4exp", total=56376690560)
        r, why = hd.evaluate_repo("unsloth/Qwen4-35B-A3B-GGUF", d, cpu, tps_for(cpu), keep_misses=True)
        self.assertNotIn("MTP/", r["file"], r)
        self.assertEqual(r["file"], "UD-IQ1_S/Qwen4-35B-A3B-UD-IQ1_S-00001-of-00002.gguf")
        self.assertIn(why, ("too-big", "too-slow"))

    def test_a_draft_file_the_user_names_is_still_found(self):
        """Review 2026-12-19: `radar --download REPO --file MTP/dflash-x.gguf` said the file could not be found (and
        that the repo may be private) once drafts were filtered out of what Discover offers. A named file is kept."""
        d = detail([("MTP/dflash-M-Q8_0.gguf", 431124544), ("M-Q4_K_M.gguf", 4800 * MB)], total=8_000_000_000)
        r, _ = self.ev("o/M-8B-GGUF", d, requested_file="MTP/dflash-M-Q8_0.gguf", keep_misses=True)
        self.assertEqual(r["file"], "MTP/dflash-M-Q8_0.gguf")

    def test_a_file_far_too_small_for_the_model_is_not_the_model(self):
        """Under one bit per weight a file cannot hold the model (IQ1_S is about 1.56, Prism ML's Q1_0 1.15)."""
        d = detail([("head-Q8_0.gguf", 400 * MB), ("M-Q4_K_M.gguf", 4800 * MB)], total=8_000_000_000)
        self.assertEqual(self.ev("o/M-8B-GGUF", d)[0]["file"], "M-Q4_K_M.gguf")
        bonsai = detail([("Bonsai-1.7B-Q1_0.gguf", 248302272)], arch="qwen3", total=1720028160)
        self.assertEqual(self.ev("prism-ml/Bonsai-1.7B-gguf", bonsai, min_bytes=0)[0]["file"], "Bonsai-1.7B-Q1_0.gguf")

    def test_unknown_architecture_is_flagged_not_dropped(self):
        r, _ = self.ev("o/M-3B", detail([("M-Q4_K_M.gguf", 2 * GB)], arch="brandnewarch"))
        self.assertEqual(r["compat"], "unverified")

    def test_architectures_of_llama_cpp_fdbe493_are_ok(self):
        """KNOWN_ARCHS follows src/llama-arch.cpp at ggml-org/llama.cpp fdbe493: newer text and decision models are ok."""
        for arch in ("qwen35", "qwen35moe", "lfm3", "gemma4", "graniteswitch", "clef", "vllm-decision2", "deepseek4", "solar"):
            with self.subTest(arch=arch):
                r, _ = self.ev("o/M-3B", detail([("M-Q4_K_M.gguf", 2 * GB)], arch=arch))
                self.assertEqual(r["compat"], "ok")
                self.assertEqual(hd.compat(arch), "ok")

    def test_names_llama_cpp_has_that_are_not_chat_models_are_not_offered(self):
        """Encoders, embedding models, speech models and draft heads, each named in llama.cpp's own source."""
        for arch in ("eurobert", "jina-bert-v3", "gemma-embedding", "llama-embed", "cohere_asr_v2", "kokoro", "moshi",
                     "qwen3tts", "eagle3", "dflash", "gemma4-assistant"):
            with self.subTest(arch=arch):
                self.assertEqual(self.ev("o/M", detail([("m-F16.gguf", GB)], arch=arch))[1], "not-chat")
                self.assertNotIn(arch, hd.KNOWN_ARCHS)

    def test_the_two_architecture_lists_do_not_overlap(self):
        self.assertEqual(hd.KNOWN_ARCHS & hd.NOT_CHAT_ARCHS, frozenset())

    def test_a_name_llama_cpp_does_not_have_stays_unverified(self):
        for arch in ("brandnewarch", "qwen99"):
            self.assertEqual(hd.compat(arch), "unverified")
        self.assertEqual(hd.compat(""), "unknown")

    def test_moe_is_faster_than_dense_of_same_size(self):
        files = [("M-Q4_K_M.gguf", 9 * GB)]
        dense, _ = self.ev("o/Dense-14B", detail(files, total=14_000_000_000))
        moe, _ = self.ev("o/Moe-14B-A2B", detail(files, total=14_000_000_000))
        self.assertTrue(moe["moe"])
        self.assertGreater(moe["tps"], dense["tps"])

    def test_moe_reduction_is_applied_before_speed_is_truncated_to_an_integer(self):
        """A dense estimate of 0 t/s times the MoE factor is still 0: the model was rejected as too slow."""
        hw = ms.Hw(ram_mb=65536, cores=8)
        d = detail([("M-Q4_K_M.gguf", 18 * GB)], total=30_000_000_000)
        r, why = hd.evaluate_repo("o/Qwen3-30B-A3B", d, hw, tps_for(hw), min_tps=3)
        self.assertEqual(why, "", why)
        self.assertGreaterEqual(r["tps"], 3)

    def test_context_changes_the_answer(self):
        d = detail([("M-Q4_K_M.gguf", 4 * GB)], total=7_000_000_000)
        short, _ = self.ev("o/M-7B", d, ctx=2048)
        long, _ = self.ev("o/M-7B", d, ctx=16384)
        self.assertGreater(long["need_mb"], short["need_mb"])
        self.assertEqual(self.ev("o/M-7B", d, ctx=10_000_000)[0]["ctx"], 32768)        # capped by the model's own limit

    def test_a_low_bit_file_is_not_flagged_as_poor(self):
        """The owner's decision: 1- and 2-bit models (PrismML's 1-bit Bonsai) are where local inference is going, so a
        file is never marked low quality for its bit count alone; the bits are reported as they are."""
        r, _ = self.ev("o/M-14B", detail([("M-IQ1_S.gguf", 3 * GB)], total=14_000_000_000))
        self.assertNotIn("low_quality", r)
        self.assertEqual(r["bits"], 1.3)


class TestTightFits(unittest.TestCase):
    """A file that fills a memory budget to the last percent (rated "close"), and a file cut down to 1 or 2 bits (IQ1,
    IQ2: "squeezed"), are not rated "ok". Where a file runs does not change."""
    CPU = ms.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
    APPLE = ms.Hw(ram_mb=16384, cores=8, gpu_kind="apple", gpu_name="T", vram_mb=0, gpu_usable=True)
    NVIDIA = ms.Hw(ram_mb=32768, cores=8, gpu_kind="nvidia", gpu_name="T", vram_mb=12288, gpu_usable=True)
    #        name, machine, the budget in MB of the mode, that mode
    BUDGETS = (("cpu", CPU, 16384 * 60 // 100, "cpu"), ("apple", APPLE, 16384 * 65 // 100, "gpu"),
               ("nvidia", NVIDIA, 12288 * 90 // 100, "gpu"), ("split", NVIDIA, 32768 * 60 // 100, "partial"))

    @staticmethod
    def size_needing(need_mb):
        """The file size whose memory estimate (9B, 4096 tokens) is need_mb, to the MB."""
        kv = hd.kv_cache_mb(9, 4096)
        mb = need_mb - kv
        while mb + kv + hd.overhead_mb(mb) > need_mb:
            mb -= 1
        return mb * hd.MIB

    def ev(self, hw, files, **kw):
        d = detail([(f"M-{quant}.gguf", self.size_needing(need)) for quant, need in files], total=9_000_000_000)
        return hd.evaluate_repo("o/M-9B-GGUF", d, hw, tps_for(hw), min_tps=0, **kw)[0]

    def test_above_95_percent_of_the_budget_is_close_not_ok(self):
        self.assertEqual(hd.FIT_LIMIT, 95)
        for name, hw, budget, mode in self.BUDGETS:
            with self.subTest(name):
                row = self.ev(hw, [("Q4_K_M", budget * 94 // 100)])
                self.assertEqual((row["mode"], row["rating"], row["rating_note"]), (mode, "ok", ""))
                for pct in (97, 99):
                    row = self.ev(hw, [("Q4_K_M", budget * pct // 100)])
                    self.assertEqual((row["mode"], row["rating"]), (mode, "close"), pct)
                    self.assertIn("close other programs", row["rating_note"])

    def test_an_iq2_file_is_never_ok(self):
        for name, hw, budget, mode in self.BUDGETS:
            for pct in (94, 97, 99):
                with self.subTest(name, pct=pct):
                    row = self.ev(hw, [("IQ2_XXS", budget * pct // 100)])
                    self.assertEqual((row["mode"], row["rating"]), (mode, "squeezed"))
                    self.assertIn("about 2 bits", row["rating_note"])
                    self.assertIn("4 bits", row["rating_note"])
                    self.assertEqual("close other programs" in row["rating_note"], pct > 95)

    def test_a_smaller_ok_file_wins_over_a_close_one_and_close_over_squeezed(self):
        budget = 16384 * 60 // 100
        row = self.ev(self.CPU, [("Q4_K_M", 6000), ("Q6_K", budget * 97 // 100)])
        self.assertEqual((row["quant"], row["rating"]), ("Q4_K_M", "ok"))
        row = self.ev(self.CPU, [("IQ2_M", 6000), ("Q4_K_M", budget * 97 // 100)])
        self.assertEqual((row["quant"], row["rating"]), ("Q4_K_M", "close"))

    def test_which_types_are_squeezed(self):
        for q in ("IQ1_S", "IQ1_M", "IQ2_XXS", "IQ2_XS", "IQ2_M", "iq2_s"):
            self.assertTrue(hd.is_squeezed(q), q)
        for q in ("Q1_0", "Q2_0", "TQ1_0", "PTQ1_0", "Q2_K", "IQ3_XXS", "IQ4_XS", "Q4_K_M", ""):
            self.assertFalse(hd.is_squeezed(q), q)

    def test_a_file_that_is_not_cut_down_wins_over_one_that_is(self):
        """The note says only cut-down files fit, so it must be true."""
        d = detail([("M-TQ1_0.gguf", 2 * GB), ("M-IQ2_M.gguf", 3 * GB)], total=9_000_000_000)
        row, _ = hd.evaluate_repo("o/M-9B", d, self.CPU, tps_for(self.CPU))
        self.assertEqual((row["quant"], row["rating"]), ("TQ1_0", "ok"))

    def test_a_named_file_is_rated_as_itself(self):
        row = self.ev(self.CPU, [("IQ2_XXS", 4000)], requested_file="M-IQ2_XXS.gguf")
        self.assertEqual(row["rating"], "squeezed")
        self.assertTrue(row["rating_note"].startswith("This file"), row["rating_note"])

    def test_close_then_squeezed_rank_after_ok(self):
        rows = [{"repo": "close", "tps": 20, "size": 5, "downloads": 500, "likes": 5, "rating": "close",
                 "created": "2026-06-01"},
                {"repo": "cut", "tps": 40, "size": 9, "downloads": 9000, "likes": 9, "rating": "squeezed",
                 "created": "2026-12-09"},
                {"repo": "ok", "tps": 6, "size": 1, "downloads": 1, "likes": 0, "rating": "ok", "created": "2026-01-01"}]
        for sort in ("new", "popular", "size", "speed"):
            self.assertEqual([r["repo"] for r in hd.rank(rows, sort)], ["ok", "close", "cut"], sort)


class TestRank(unittest.TestCase):
    rows = [{"repo": "slow-pop", "tps": 4, "size": 9, "downloads": 9000, "likes": 0},
            {"repo": "fast", "tps": 40, "size": 1, "downloads": 10, "likes": 0},
            {"repo": "pop", "tps": 12, "size": 5, "downloads": 500, "likes": 10}]

    def test_orders(self):
        names = lambda s: [r["repo"] for r in hd.rank(self.rows, s)]   # noqa: E731
        self.assertEqual(names("popular"), ["pop", "fast", "slow-pop"])    # usable first, then popularity
        self.assertEqual(names("size"), ["pop", "fast", "slow-pop"])
        self.assertEqual(names("speed"), ["fast", "pop", "slow-pop"])

    def test_list_urls_and_parse(self):
        urls = hd.list_urls("https://huggingface.co/api", "trending", "coder x", [], ["a", "b"])
        self.assertEqual(len(urls), 3)
        self.assertIn("sort=trendingScore", urls[0])
        self.assertIn("search=coder%20x", urls[0])
        self.assertIn("author=a", urls[1])
        self.assertEqual(len(hd.list_urls("https://huggingface.co/api", authors=["me"], default_authors=["a"])), 1)
        got = hd.parse_list([{"id": "a/b", "downloads": 3}, {"id": "c/d", "private": True}, {"nope": 1}])
        self.assertEqual(got, [{"id": "a/b", "downloads": 3, "likes": 0}])
        self.assertEqual(hd.parse_list(None), [])


class TestDiscoverCommand(tms.Base):
    """End to end through model_setup.main with a fake Hub."""

    LIST = [
        {"id": "ggml-org/Small-3B-GGUF", "downloads": 9000, "likes": 30},
        {"id": "bartowski/Mid-8B-GGUF", "downloads": 20000, "likes": 50},
        {"id": "unsloth/Huge-70B-GGUF", "downloads": 90000, "likes": 500},
        {"id": "random/Hyped-7B-GGUF", "downloads": 80000, "likes": 800},
        {"id": "ggml-org/Locked-8B-GGUF", "downloads": 7000, "likes": 20},
        {"id": "bartowski/Odd-4B-GGUF", "downloads": 6000, "likes": 9},
        {"id": "ggml-org/Nobody-1B-GGUF", "downloads": 5, "likes": 0},
        {"id": "someone/Private-3B-GGUF", "downloads": 9999, "likes": 9, "private": True},
    ]
    DETAIL = {
        "ggml-org/Small-3B-GGUF": detail([("S-Q4_K_M.gguf", 2 * GB), ("S-Q8_0.gguf", 3400 * MB)], total=3_000_000_000),
        "bartowski/Mid-8B-GGUF": detail([("M-Q4_K_M.gguf", 5 * GB), ("M-Q6_K.gguf", 6600 * MB)], total=8_000_000_000),
        "random/Hyped-7B-GGUF": detail([("H-Q4_K_M.gguf", 4500 * MB)], total=7_000_000_000),
        "ggml-org/Locked-8B-GGUF": detail([("L-Q4_K_M.gguf", 5 * GB)], gated="manual"),
        "bartowski/Odd-4B-GGUF": detail([("O-Q4_K_M.gguf", 2500 * MB)], arch="newarch", total=4_000_000_000),
    }

    def setUp(self):
        super().setUp()
        self.fetched = []
        self.hw16 = ms.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test", vram_mb=8192, gpu_usable=True)
        p = unittest.mock.patch.object(ms, "detect_hw", lambda: self.hw16)
        p.start()
        self.addCleanup(p.stop)

    def fake_http_get(self, url, timeout=25):
        self.fetched.append(url)
        if getattr(self, "offline", False):
            raise urllib.error.URLError("offline")
        if "/models?" in url:
            return json.dumps(self.LIST)
        repo = url.split("/api/models/", 1)[1].split("?", 1)[0]
        if repo in self.DETAIL:
            return json.dumps(self.DETAIL[repo])
        raise urllib.error.HTTPError(url, 404, "nf", None, None)

    def models(self, argv):
        rc, out, _ = self.run_main(["--discover", "--json"] + argv)
        self.assertEqual(rc, 0)
        return json.loads(out)

    def test_json_default_is_trusted_and_fits(self):
        data = self.models([])
        repos = [m["repo"] for m in data["models"]]
        self.assertIn("bartowski/Mid-8B-GGUF", repos)
        self.assertIn("ggml-org/Small-3B-GGUF", repos)
        self.assertNotIn("random/Hyped-7B-GGUF", repos)            # unknown author
        self.assertNotIn("ggml-org/Locked-8B-GGUF", repos)         # gated
        self.assertEqual(data["skipped"].get("gated"), 1)
        self.assertEqual(data["hardware"]["vram_mb"], 8192)
        self.assertFalse(any("Huge-70B" in u and "blobs" in u for u in self.fetched), "hopeless repos are not fetched")
        self.assertFalse(any("Nobody-1B" in u and "blobs" in u for u in self.fetched), "low-download repos are not fetched")
        self.assertFalse(any("Private" in u and "blobs" in u for u in self.fetched))

    def test_all_includes_unknown_authors(self):
        self.assertIn("random/Hyped-7B-GGUF", [m["repo"] for m in self.models(["--all"])["models"]])

    def test_sort_and_top(self):
        data = self.models(["--sort", "size", "--top", "1"])
        self.assertEqual([m["repo"] for m in data["models"]], ["bartowski/Mid-8B-GGUF"])

    def test_table_output_and_flags(self):
        rc, out, _ = self.run_main(["--discover", "--list"])
        self.assertEqual(rc, 0)
        self.assertIn("bartowski/Mid-8B-GGUF", out)
        self.assertIn("may need a newer llama.cpp", out)   # Odd-4B: its compat_note
        self.assertIn("Q6_K", out)

    def test_nothing_fits(self):
        self.hw16.ram_mb, self.hw16.gpu_kind, self.hw16.gpu_usable = 1024, "none", False
        rc, out, _ = self.run_main(["--discover", "--list"])
        self.assertEqual(rc, 1)
        self.assertIn("Nothing", out)

    def test_a_cut_down_file_says_so_in_the_table(self):
        self.DETAIL = {"ggml-org/Small-3B-GGUF": detail([("S-IQ2_XXS.gguf", 1 * GB)], total=3_000_000_000)}
        rc, out, _ = self.run_main(["--discover", "--list"])
        self.assertEqual(rc, 0)
        self.assertIn("cut to about 2 bits", out)

    def test_the_rating_follows_the_memory_read_from_the_header(self):
        limit = 16384 * 60 // 100 * 95 // 100
        base = {"repo": "o/M", "files": [("m.gguf", 4 * GB)], "size": 4 * GB, "quant": "Q4_K_M", "mode": "cpu",
                "gpu_share": 0.0, "tps": 9, "params_b": 7.0}
        hw = hw_of(16384)
        for need, before, after in ((limit + 50, "ok", "close"), (limit - 50, "close", "ok")):
            with unittest.mock.patch.object(ms, "remote_header", return_value=({"x": 1}, "")), \
                    unittest.mock.patch.object(ms.gguf, "shape", return_value={"train_ctx": 4096}), \
                    unittest.mock.patch.object(ms.gguf, "active_params", return_value=0), \
                    unittest.mock.patch.object(ms.gguf, "estimate", return_value={
                        "need_mb": need, "kv_mb": 100, "ctx": 4096, "bound": "about", "notes": []}):
                row = ms.refine_memory(dict(base, rating=before, rating_note="x" if before == "close" else ""), hw, 4096)
            self.assertEqual((row["rating"], bool(row["rating_note"])), (after, after == "close"), need)

    def test_offline(self):
        self.offline = True
        rc, out, _ = self.run_main(["--discover", "--list"])
        self.assertEqual(rc, 1)
        self.assertIn("No answer from huggingface.co", out)
        self.assertIn("try again on another network", out)

    def test_download_pick_installs_and_records(self):
        calls = []
        unittest.mock.patch.object(downloads, "download_part",
                                   lambda repo, f, size, expected, on_progress=None: calls.append((repo, f)) or (self.tmp / f)).start()
        unittest.mock.patch.object(ms, "check_model_speed", lambda *a: 0).start()
        unittest.mock.patch.object(hub, "published_hashes", lambda repo: PublishesAny()).start()   # every part published
        self.addCleanup(unittest.mock.patch.stopall)
        rc, out, _ = self.run_main(["--discover", "--sort", "size"], stdin="1\n")
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [("bartowski/Mid-8B-GGUF", "M-Q6_K.gguf")])
        self.assertEqual(ms.state_get("installed_repo"), "bartowski/Mid-8B-GGUF")

    def test_no_prompt_default_is_skip(self):
        rc, _, _ = self.run_main(["--discover"], stdin="")
        self.assertEqual(rc, 0)
        self.assertEqual(ms.state_get("installed"), "")

    # --- memory read from the model file's header (utils/gguf.py) ---
    def test_memory_comes_from_the_model_header_when_it_can_be_read(self):
        self.header_file = HERE / "fixtures" / "llama-shape.gguf"      # 32 layers, 8 KV heads: 128 KiB per token
        data = self.models(["--sort", "size", "--top", "1"])
        m = data["models"][0]
        self.assertEqual(m["repo"], "bartowski/Mid-8B-GGUF")
        self.assertEqual(m["memory_from"], "header")
        self.assertEqual(m["kv_mb"], 512, "4096 tokens x 128 KiB")
        self.assertEqual(m["need_mb"], m["size"] // MB + 512 + hd.OVERHEAD_MB)
        url, headers = self.opened[0]
        self.assertTrue(url.endswith("/bartowski/Mid-8B-GGUF/resolve/main/" + m["file"]), url)
        self.assertRegex(headers.get("Range", ""), r"^bytes=0-\d+$", "only the start of the file is asked for")

    def test_only_the_shown_rows_have_their_header_read(self):
        self.header_file = HERE / "fixtures" / "llama-shape.gguf"
        self.models(["--top", "1"])
        self.assertEqual(len(self.opened), 1)

    def test_an_unreadable_header_keeps_the_estimate_and_says_why(self):
        data = self.models(["--sort", "size", "--top", "1"])            # offline for headers (Base)
        m = data["models"][0]
        self.assertEqual(m["memory_from"], "estimate")
        self.assertIn("offline", m["memory_note"])
        rc, out, _ = self.run_main(["--discover", "--list", "--sort", "size", "--top", "1"])
        self.assertIn("rough estimate", out)

    def test_table_says_the_memory_was_read_from_the_file(self):
        self.header_file = HERE / "fixtures" / "llama-shape.gguf"
        rc, out, _ = self.run_main(["--discover", "--list", "--sort", "size", "--top", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("read from the model file", out)

    def test_a_bigger_cache_than_guessed_moves_the_model_off_the_gpu(self):
        """The header can change the verdict: at 32k tokens this shape needs 4 GB of cache, not the guess."""
        self.header_file = HERE / "fixtures" / "llama-shape.gguf"
        data = self.models(["--sort", "size", "--top", "1", "--ctx", "32768"])
        m = data["models"][0]
        self.assertEqual(m["kv_mb"], 4096)
        self.assertNotEqual(m["mode"], "gpu", "5 GB weights + 4 GB cache do not fit an 8 GB card")

    # --- a model the rough guess turns away gets its header read before it is dropped ---
    OSS = {"id": "ggml-org/Oss-20B-GGUF", "downloads": 50000, "likes": 100}
    OSS_DETAIL = detail([("oss-20b-MXFP4.gguf", 12_109_566_624)], arch="gpt-oss", total=20_914_757_184)

    def with_oss(self):
        """gpt-oss-20b's file on a 32 GB computer with an 8 GB card. Its name has no 'A3B', so the guess takes it
        for a dense 21B model split between GPU and CPU: under 3 t/s, dropped as too slow."""
        self.LIST = self.LIST + [self.OSS]
        self.DETAIL = dict(self.DETAIL, **{self.OSS["id"]: self.OSS_DETAIL})
        self.hw16 = ms.Hw(ram_mb=32768, cores=8, gpu_kind="nvidia", gpu_name="Test", vram_mb=8192, gpu_usable=True)

    def test_the_guess_alone_drops_a_mixture_of_experts_it_cannot_recognise(self):
        self.with_oss()
        data = self.models([])                                      # offline for headers (Base)
        self.assertNotIn(self.OSS["id"], [m["repo"] for m in data["models"]])
        self.assertEqual(data["skipped"].get("too-slow"), 1)

    def test_its_header_shows_the_experts_and_the_model_is_kept(self):
        self.with_oss()
        self.header_file = HERE / "fixtures" / "gpt-oss-shape.gguf"
        data = self.models([])
        oss = [m for m in data["models"] if m["repo"] == self.OSS["id"]]
        self.assertEqual(len(oss), 1, "kept once its header is read")
        m = oss[0]
        self.assertEqual(m["memory_from"], "header")
        self.assertTrue(m["moe"])
        self.assertGreater(m["moe_ratio"], 4, "about 4B of 21B parameters are read per token")
        self.assertGreaterEqual(m["tps"], hd.USABLE_TPS)
        self.assertNotIn("too-slow", data["skipped"])
        reads = [u for u, _ in self.opened if "Oss-20B" in u]
        self.assertEqual(len(reads), 1, "its header is read once, not again for the shown rows")

    def test_a_header_that_does_not_change_the_verdict_keeps_the_model_out(self):
        self.with_oss()
        self.header_file = HERE / "fixtures" / "llama-shape.gguf"   # a dense shape: still too slow
        data = self.models([])
        self.assertNotIn(self.OSS["id"], [m["repo"] for m in data["models"]])
        self.assertEqual(data["skipped"].get("too-slow"), 1)

    def test_only_a_few_turned_away_models_have_their_header_read(self):
        """One request each: the number is capped so a search of hopeless models stays quick."""
        self.with_oss()
        many = [{"id": f"ggml-org/Oss{i}-20B-GGUF", "downloads": 50000 - i, "likes": 1} for i in range(12)]
        self.LIST = self.LIST + many
        self.DETAIL = dict(self.DETAIL, **{m["id"]: self.OSS_DETAIL for m in many})
        self.models([])                                             # offline for headers: every try fails
        tried = {u.split("/resolve/")[0] for u, _ in getattr(self, "opened", []) if "Oss" in u}
        self.assertEqual(len(tried), ms.MAX_HEADER_RECHECKS)



def hw_of(ram, vram=0, kind="none", usable=False, cores=8):
    return ms.Hw(ram_mb=ram, cores=cores, gpu_kind=kind, gpu_name="Test", vram_mb=vram, gpu_usable=usable)


class TestOneEngine(tms.Base):
    """F7: every path (catalog, weekly check, radar, discover) must give the same place and speed for the same file.
    Before the shared engine each had its own memory formula and its own speed table, so a model could be 'tight,
    0 t/s' in one list and '6 t/s' in another."""

    MACHINES = {"cpu8": hw_of(8192, cores=4), "cpu32": hw_of(32768), "nv12": hw_of(32768, 12288, "nvidia", True),
                "mac16": hw_of(16384, 0, "apple", True)}
    SIZES = [(1 * GB, 2), (2500 * MB, 4), (5 * GB, 8), (9 * GB, 14), (18 * GB, 30), (40 * GB, 70)]   # (file bytes, params in B)

    def cells(self):
        for hname, hw in self.MACHINES.items():
            for size, params in self.SIZES:
                for moe in (False, True):
                    for split in (False, True):
                        name = f"Grid-{params}B" + (f"-A{params / 10:g}B" if moe else "")
                        yield hname, hw, size, params, moe, split, name

    @staticmethod
    def siblings(name, size, split):
        if not split:
            return [sib(f"{name}-Q4_K_M.gguf", size)]
        half = size // 2
        return [sib(f"{name}-Q4_K_M-00001-of-00002.gguf", half), sib(f"{name}-Q4_K_M-00002-of-00002.gguf", size - half)]

    def test_every_path_agrees_on_where_and_how_fast(self):
        import hf_radar
        seen = {"shown": 0, "hidden": 0}
        for hname, hw, size, params, moe, split, name in self.cells():
            cell = f"{hname} {size // MB}MB {'moe' if moe else 'dense'} {'split' if split else 'whole'}"
            ref = hd.assess(size, hw, tps_for(hw), name=name, quant="Q4_K_M", total_b=params)
            sibs = self.siblings(name, size, split)
            meta = {"id": f"o/{name}", "downloads": 1000, "likes": 1, "createdAt": "2026-12-01T00:00:00Z",
                    "gguf": {"architecture": "llama", "context_length": 32768, "total": params * 1e9}}
            # discover: shows only what runs here (min 0 t/s so that speed itself is compared)
            found, _ = hd.evaluate_repo(f"o/{name}", dict(meta, siblings=sibs), hw, tps_for(hw), min_tps=0)
            if ref["mode"] in ("gpu", "partial", "cpu"):
                self.assertIsNotNone(found, cell)
                self.assertEqual((found["mode"], found["tps"], found["need_mb"]), (ref["mode"], ref["tps"], ref["need_mb"]), cell)
            else:
                self.assertIsNone(found, cell)
            # radar: keeps everything, with the same place and speed
            row = hf_radar.evaluate_repo(meta, sibs, hw)
            self.assertIsNotNone(row, cell)
            self.assertEqual((row["fit_mode"], row["tps"], row["need_mb"]), (ref["mode"], ref["tps"], ref["need_mb"]), cell)
            # weekly check: offers it when it runs here at 5+ t/s
            with unittest.mock.patch.object(ms, "fetch_candidates", return_value=[(f"o/{name}", 5000, 1, "2026-12-01")]), \
                    unittest.mock.patch.object(hub, "http_json", return_value=dict(meta, siblings=sibs)):
                weekly = ms.find_upgrades("2026-11-01", hw)
            runs = ref["mode"] in ("gpu", "partial", "cpu") and ref["tps"] >= 5
            self.assertEqual(len(weekly), 1 if runs else 0, cell)
            if runs:
                self.assertEqual((weekly[0]["size"], weekly[0]["tps"]), (size, ref["tps"]), cell)
            # catalog: shows anything but 'no' at 3+ t/s
            cat = ms.recommend("any", hw, [{"name": name, "repo": f"o/{name}", "file": f"{name}-Q4_K_M.gguf", "size": size,
                                             "tags": ["chat"], "note": ""}])
            shown = ref["mode"] != "no" and ref["tps"] >= 3
            self.assertEqual(len(cat), 1 if shown else 0, cell)
            if shown:
                self.assertEqual((cat[0]["mode"], cat[0]["tps"]), (ref["mode"], ref["tps"]), cell)
            seen["shown" if shown else "hidden"] += 1
        self.assertGreater(seen["shown"], 20, "the grid must include models that run")
        self.assertGreater(seen["hidden"], 20, "...and models that do not")

    def test_moe_speed_uses_active_not_total_parameters(self):
        """F10: 'A3B' in the name (or expert counts in the header) says how much is read per token."""
        hw = hw_of(65536)
        dense = hd.assess(18 * GB, hw, tps_for(hw), name="X-30B", quant="Q4_K_M")
        moe = hd.assess(18 * GB, hw, tps_for(hw), name="X-30B-A3B", quant="Q4_K_M")
        self.assertTrue(moe["moe"] and not dense["moe"])
        self.assertGreater(moe["tps"], dense["tps"] * 3)

    def test_moe_memory_still_counts_every_expert(self):
        """F11: faster is not smaller. A 30B-A3B file needs the memory of a 30B file."""
        hw = hw_of(16384)
        dense = hd.assess(18 * GB, hw, tps_for(hw), name="X-30B", quant="Q4_K_M")
        moe = hd.assess(18 * GB, hw, tps_for(hw), name="X-30B-A3B", quant="Q4_K_M")
        self.assertEqual(moe["need_mb"], dense["need_mb"])
        self.assertEqual((moe["mode"], dense["mode"]), ("no", "no"), "18 GB of weights never fit a 16 GB machine")


class TestRecencyRanking(unittest.TestCase):
    base = {"tps": 12, "size": 5, "likes": 0}

    def row(self, repo, **kw):
        return dict(self.base, repo=repo, **kw)

    def test_a_newer_model_ranks_above_an_older_more_downloaded_one(self):
        """F12: within 'runs well', a 4-day-old model beats a 9-month-old one with 50x the downloads."""
        rows = [self.row("old", downloads=50000, created="2026-03-01"), self.row("new", downloads=1000, created="2026-12-05")]
        self.assertEqual([r["repo"] for r in hd.rank(rows)], ["new", "old"])

    def test_runs_well_always_ranks_above_runs_slowly(self):
        """F13: recency never lifts a slow model above a good one."""
        rows = [self.row("slow-new", tps=2, downloads=9, created="2026-12-08"),
                self.row("good-old", tps=9, downloads=9, created="2025-01-01")]
        self.assertEqual([r["repo"] for r in hd.rank(rows)], ["good-old", "slow-new"])

    def test_the_same_day_falls_back_to_popularity_and_unknown_dates_go_last(self):
        rows = [self.row("quiet", downloads=10, created="2026-12-01"), self.row("busy", downloads=900, created="2026-12-01"),
                self.row("undated", downloads=10 ** 6)]
        self.assertEqual([r["repo"] for r in hd.rank(rows)], ["busy", "quiet", "undated"])


class TestMinimumDownloadFloor(tms.Base):
    def test_the_minimum_download_floor_still_applies(self):
        """F14: a brand-new repo with 3 downloads is not promoted just because it is new."""
        listing = [{"id": "ggml-org/Fresh-3B-GGUF", "downloads": 3, "likes": 0, "createdAt": "2026-12-08T00:00:00Z"},
                   {"id": "ggml-org/Older-3B-GGUF", "downloads": 900, "likes": 1, "createdAt": "2026-11-01T00:00:00Z"}]
        a = unittest.mock.Mock(hub="downloads", search="", author=[], all=False, max_lookups=10)
        with unittest.mock.patch.object(hub, "http_json", return_value=listing):
            got = ms.discover_candidates(a, hw_of(16384), lambda *_: None)
        self.assertEqual([r["id"] for r in got], ["ggml-org/Older-3B-GGUF"])


class TestUnslothNames(unittest.TestCase):
    def test_unsloth_dynamic_files_are_recognised(self):
        """F15: UD-Q4_K_XL, UD-Q2_K_XL and UD-IQ1_S are read as quantizations, with sensible bits."""
        self.assertEqual(hd.quant_of("Qwen3-30B-A3B-UD-Q4_K_XL.gguf"), "Q4_K_XL")
        self.assertEqual(hd.quant_of("dir/M-UD-Q2_K_XL.gguf"), "Q2_K_XL")
        self.assertEqual(hd.quant_of("M-UD-IQ1_S.gguf"), "IQ1_S")
        self.assertTrue(hd.is_dynamic("M-UD-Q4_K_XL.gguf"))
        self.assertFalse(hd.is_dynamic("M-Q4_K_M.gguf"))
        self.assertGreater(hd.quant_bits("Q4_K_XL"), hd.quant_bits("Q4_0"))
        self.assertLess(hd.quant_bits("Q2_K_XL"), 3.5)
        self.assertLess(hd.quant_bits("IQ1_S"), 2)

    def test_an_unknown_architecture_is_kept_and_says_update_llama_cpp(self):
        """F17: a new architecture is never dropped; the row says why it may not load."""
        hw = hw_of(16384)
        r, why = hd.evaluate_repo("o/M-3B", detail([("M-Q4_K_M.gguf", 2 * GB)], arch="brandnewarch"), hw, tps_for(hw))
        self.assertEqual((why, r["compat"]), ("", "unverified"))
        self.assertIn("newer llama.cpp", r["compat_note"])
        ok, _ = hd.evaluate_repo("o/M-3B", detail([("M-Q4_K_M.gguf", 2 * GB)]), hw, tps_for(hw))
        self.assertEqual(ok["compat_note"], "")

    def test_a_missing_architecture_is_unknown_not_new(self):
        """No architecture in the Hub's data says nothing about llama.cpp: it must not claim a new kind of model."""
        hw = hw_of(16384)
        r, why = hd.evaluate_repo("o/M-3B", detail([("M-Q4_K_M.gguf", 2 * GB)], arch=""), hw, tps_for(hw))
        self.assertEqual((why, r["compat"]), ("", "unknown"))
        self.assertNotIn("new kind", r["compat_note"])
        self.assertIn("not listed", r["compat_note"])

    def test_a_projector_size_that_is_not_a_number_does_not_crash(self):
        """The file list is data from the Hub: a size given as text is read as no size, not a crash."""
        sibs = [{"rfilename": "mmproj-F16.gguf", "size": "big"}, {"rfilename": "mmproj-Q8_0.gguf", "size": None}]
        self.assertEqual(hd.projector_for(sibs), ("mmproj-F16.gguf", 0))


class TestDiscoverCheckConcurrency(unittest.TestCase):
    """discover_check asks the Hub a few repos at a time; what it returns must equal the one-by-one run."""
    hw = hw_of(16384, 12288, "nvidia", True)

    def run_check(self, workers, cands, answers):
        args = unittest.mock.Mock(ctx=hd.DEFAULT_CTX, min_tps=3)
        calls = []

        def fake_http_json(url):
            rid = url.split("/models/", 1)[1].split("?", 1)[0]
            return answers.get(rid)
        with unittest.mock.patch.object(hub, "HUB_WORKERS", workers), unittest.mock.patch.object(hub, "http_json", fake_http_json):
            out = ms.discover_check(cands, self.hw, args, lambda i, n: calls.append((i, n)))
        return out, calls

    def test_same_results_order_skips_and_progress_as_one_by_one(self):
        good = lambda n: detail([(f"{n}-Q4_K_M.gguf", 2 * GB)], total=3_000_000_000)      # noqa: E731
        answers = {"o/A-3B-GGUF": good("A"), "o/B-GGUF": None, "o/C-70B-GGUF": detail([("C-Q4_K_M.gguf", 40 * GB)], total=70_000_000_000),
                   "o/D-3B-GGUF": good("D"), "o/E-GGUF": detail([("E-Q4_K_M.gguf", GB)], gated="auto"),
                   "o/F-3B-GGUF": good("F"), "o/G-GGUF": detail([("README.md", 5)]), "o/H-3B-GGUF": good("H")}
        cands = [{"id": rid, "downloads": 10 * i, "likes": i} for i, rid in enumerate(answers)]
        (want, want_skip), want_calls = self.run_check(1, cands, answers)
        (got, got_skip), got_calls = self.run_check(4, cands, answers)
        self.assertEqual([r["repo"] for r in want], ["o/A-3B-GGUF", "o/D-3B-GGUF", "o/F-3B-GGUF", "o/H-3B-GGUF"])
        self.assertEqual(got, want)
        self.assertEqual(got_skip, want_skip)
        self.assertEqual(sum(want_skip.values()), 4)
        self.assertEqual(want_calls, [(i, 8) for i in range(9)])
        self.assertEqual(got_calls, want_calls)

    def test_no_candidates_and_one_candidate(self):
        for workers in (1, 4):
            (res, skipped), calls = self.run_check(workers, [], {})
            self.assertEqual((res, skipped, calls), ([], {}, [(0, 0)]))
            (res, skipped), calls = self.run_check(workers, [{"id": "o/Z-GGUF", "downloads": 1, "likes": 1}], {})
            self.assertEqual((res, skipped, calls), ([], {"unreadable": 1}, [(0, 1), (1, 1)]))


if __name__ == "__main__":
    unittest.main()
