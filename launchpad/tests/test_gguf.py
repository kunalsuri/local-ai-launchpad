"""Tests for utils/gguf.py: reading a model's header and the memory it needs.

The fixtures (tests/fixtures/*-shape.gguf) were written by llama.cpp's own `gguf` package
(tests/fixtures/make_gguf_fixtures.py), so the reader is checked against the reference writer, not against itself.
"""
import io
import shutil
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import gguf  # noqa: E402

FIX = HERE / "fixtures"
MB = 1048576


class CountingStream(io.BytesIO):
    """A stream that records how many bytes were read from it (a network read should stop early)."""
    def __init__(self, data):
        super().__init__(data)
        self.taken = 0

    def read(self, n=-1):
        out = super().read(n)
        self.taken += len(out)
        return out


class TestReadHeader(unittest.TestCase):
    def test_parameter_count(self):
        data = gguf_with_tensors([("a", [8], F32, 0), ("b", [4, 2], F32, 32)], 64)
        self.assertEqual(gguf.read_header(io.BytesIO(data), tensors=True)["__parameters__"], 16)

    def test_reads_the_shape_the_reference_writer_wrote(self):
        meta = gguf.read_file(FIX / "llama-shape.gguf")
        self.assertEqual(meta["general.architecture"], "llama")
        self.assertEqual(meta["general.name"], "Tiny Llama Shape")
        self.assertEqual(meta["llama.block_count"], 32)
        self.assertEqual(meta["llama.attention.head_count_kv"], 8)
        self.assertEqual(meta["llama.context_length"], 131072)
        self.assertIs(meta["tokenizer.ggml.add_bos_token"], True)
        self.assertIsNone(meta["tokenizer.ggml.tokens"], "a 5000-word vocabulary is read past, not kept")
        self.assertAlmostEqual(meta["llama.rope.freq_base"], 500000.0)

    def test_shape(self):
        s = gguf.shape(gguf.read_file(FIX / "llama-shape.gguf"))
        self.assertEqual((s["arch"], s["n_layer"], s["n_embd"]), ("llama", 32, 4096))
        self.assertEqual(s["n_head_kv"], [8] * 32)
        self.assertEqual((s["k_len"], s["v_len"]), (128, 128), "no key_length key: n_embd / n_head")
        self.assertEqual(s["train_ctx"], 131072)
        self.assertEqual(s["notes"], [])

    def test_per_layer_head_counts_are_summed_and_layers_without_attention_cost_nothing(self):
        s = gguf.shape(gguf.read_file(FIX / "per-layer-shape.gguf"))
        self.assertEqual(s["n_head_kv"], [2, 4, 0, 0])
        # (2 + 4) heads x (64 + 64) values x 2 bytes (f16) per token
        self.assertEqual(gguf.kv_cache_bytes(s, 1), 6 * 128 * 2)

    def test_sliding_window_models_are_an_upper_bound(self):
        s = gguf.shape(gguf.read_file(FIX / "gemma3-shape.gguf"))
        self.assertEqual((s["k_len"], s["v_len"]), (256, 256), "key_length given: used, not n_embd / n_head")
        self.assertIn("sliding", s["notes"])
        e = gguf.estimate(s, 2 * 1024 * MB, 8192)
        self.assertEqual(e["bound"], "at_most")
        self.assertIn("window", gguf.NOTE_TEXT["sliding"])

    def test_a_network_read_stops_before_the_vocabulary(self):
        data = (FIX / "llama-shape.gguf").read_bytes()
        whole, early = CountingStream(data), CountingStream(data)
        gguf.read_header(whole)
        meta = gguf.read_header(early, stop_at_tokenizer=True)
        self.assertTrue(meta.get("__partial__"))
        self.assertEqual(gguf.shape(meta)["n_layer"], 32)
        self.assertLess(early.taken, whole.taken // 10, (early.taken, whole.taken))

    def test_stop_at_tokenizer_keeps_reading_while_the_shape_is_unknown(self):
        """A file that puts tokenizer keys first must still be read until the shape is known."""
        def s(text):
            b = text.encode()
            return struct.pack("<Q", len(b)) + b
        kvs = [(s("tokenizer.ggml.model"), struct.pack("<I", 8) + s("gpt2")),
               (s("general.architecture"), struct.pack("<I", 8) + s("llama")),
               (s("llama.block_count"), struct.pack("<I", 4) + struct.pack("<I", 2)),
               (s("llama.embedding_length"), struct.pack("<I", 4) + struct.pack("<I", 64)),
               (s("llama.attention.head_count"), struct.pack("<I", 4) + struct.pack("<I", 4))]
        blob = b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs)) + b"".join(k + v for k, v in kvs)
        meta = gguf.read_header(io.BytesIO(blob), stop_at_tokenizer=True)
        self.assertEqual(meta["tokenizer.ggml.model"], "gpt2")
        self.assertEqual(gguf.shape(meta)["n_layer"], 2)

    def test_a_large_vocabulary_is_read_past_in_few_reads(self):
        """A 248,000-word vocabulary (Qwen 3.5 and Bonsai have one) took 0.6 s per file with one read per word, so a
        folder of 100 models opened in about a minute. It is read past in large blocks; the keys after it stay right."""
        blob, words = vocabulary_header(200_000)

        class CountingCalls(io.BytesIO):
            calls = 0

            def read(self, n=-1):
                CountingCalls.calls += 1
                return super().read(n)

        meta = gguf.read_header(CountingCalls(blob))
        self.assertLess(CountingCalls.calls, 1000)
        self.assertIsNone(meta["tokenizer.ggml.tokens"])
        self.assertEqual(meta["general.name"], "after the words")
        self.assertEqual(len(words), 200_000)

    def test_a_vocabulary_read_in_small_pieces_or_with_one_huge_word_reads_the_same(self):
        blob, _ = vocabulary_header(3000, huge=200_000)

        class Trickle(io.BytesIO):
            def read(self, n=-1):
                return super().read(min(n, 7) if n and n > 0 else n)     # a slow network: 7 bytes at a time

        for stream in (io.BytesIO(blob), Trickle(blob)):
            meta = gguf.read_header(stream)
            self.assertEqual(meta["general.name"], "after the words")
            self.assertEqual(meta["llama.block_count"], 2)

    def test_a_vocabulary_that_runs_past_the_end_or_the_limit_says_so(self):
        blob, _ = vocabulary_header(3000)
        with self.assertRaisesRegex(gguf.GGUFError, "ends inside its header"):
            gguf.read_header(io.BytesIO(blob[:len(blob) // 2]))
        with self.assertRaisesRegex(gguf.GGUFError, "larger than"):
            gguf.read_header(io.BytesIO(blob), limit=len(blob) // 2)
        lying = blob.replace(struct.pack("<IQ", 8, 3000), struct.pack("<IQ", 8, 1 << 40), 1)
        with self.assertRaisesRegex(gguf.GGUFError, "ends inside its header|larger than"):
            gguf.read_header(io.BytesIO(lying))

    def test_bad_files_say_what_is_wrong(self):
        data = (FIX / "llama-shape.gguf").read_bytes()
        cases = {b"PK\x03\x04" + data[4:]: "not a GGUF file", b"x": "not a GGUF file", b"": "not a GGUF file",
                 data[:4] + struct.pack("<I", 99) + data[8:]: "version 99",
                 data[:200]: "ends inside its header"}
        for blob, want in cases.items():
            with self.assertRaises(gguf.GGUFError) as cm:
                gguf.read_header(io.BytesIO(blob))
            self.assertIn(want, str(cm.exception))

    def test_arrays_nested_too_deep_are_refused_not_a_crash(self):
        """Security: arrays of arrays recursed without limit; a small file raised RecursionError, which no caller catches."""
        key = struct.pack("<Q", 1) + b"k"
        value = struct.pack("<I", 9) + struct.pack("<IQ", 9, 1) * 5000 + struct.pack("<IQ", 4, 0)
        blob = b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + key + value
        with self.assertRaises(gguf.GGUFError) as cm:
            gguf.read_header(io.BytesIO(blob))
        self.assertIn("nested", str(cm.exception))

    def test_many_small_arrays_are_not_all_kept_and_a_flood_of_keys_is_refused(self):
        """Security (audit): any Hugging Face author can publish a header of 64 MB made of thousands of short arrays.
        Each was decoded one value at a time and kept: about 655 MB and 21 s for one file, read by the setup page,
        the Guard and the models scan. The values kept are capped (MAX_KEPT_ITEMS) and too many keys are refused."""
        n = 3000
        one = struct.pack("<I", 9) + struct.pack("<IQ", 0, gguf.SMALL_ARRAY) + b"\x01" * gguf.SMALL_ARRAY
        keys = b"".join(struct.pack("<Q", len(k)) + k + one for k in (f"k{i}".encode() for i in range(n)))
        meta = gguf.read_header(io.BytesIO(b"GGUF" + struct.pack("<IQQ", 3, 0, n) + keys))
        kept = sum(len(v) for v in meta.values() if isinstance(v, list))
        self.assertLessEqual(kept, gguf.MAX_KEPT_ITEMS)
        self.assertEqual(meta["k0"], [1] * gguf.SMALL_ARRAY, "a short array early in the header is still kept")
        flood = b"GGUF" + struct.pack("<IQQ", 3, 0, gguf.MAX_KEYS + 1)
        with self.assertRaises(gguf.GGUFError) as cm:
            gguf.read_header(io.BytesIO(flood))
        self.assertIn("keys", str(cm.exception))

    def test_a_huge_length_is_refused_without_allocating_it(self):
        # first key's length claims 2**62 bytes: must fail cleanly, not try to read (or allocate) that much
        blob = b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", 2 ** 62)
        with self.assertRaises(gguf.GGUFError) as cm:
            gguf.read_header(io.BytesIO(blob))
        self.assertIn("larger than", str(cm.exception))

    def test_odd_values_in_a_header_give_no_shape_instead_of_an_exception(self):
        """Review finding: block_count stored as a string raised ValueError out of describe() and took
        /api/models down; a list raised TypeError; a huge count built an enormous list."""
        base = {"general.architecture": "llama", "llama.embedding_length": 64, "llama.attention.head_count": 4}
        for bad in ("32", [32], 10 ** 12, -1, None):
            with self.subTest(block_count=bad):
                self.assertIsNone(gguf.shape(dict(base, **{"llama.block_count": bad})))
        self.assertIsNone(gguf.shape(dict(base, **{"llama.block_count": 2, "llama.attention.head_count_kv": "8"})))
        self.assertIsNone(gguf.shape(dict(base, **{"llama.block_count": 2, "llama.context_length": "x"})))

    def test_describe_never_raises_on_a_strange_header(self):
        def s(text):
            b = text.encode()
            return struct.pack("<Q", len(b)) + b
        kvs = [(s("general.architecture"), struct.pack("<I", 8) + s("llama")),
               (s("llama.block_count"), struct.pack("<I", 8) + s("thirty-two")),
               (s("llama.embedding_length"), struct.pack("<I", 4) + struct.pack("<I", 64)),
               (s("llama.attention.head_count"), struct.pack("<I", 4) + struct.pack("<I", 4))]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "odd.gguf")
            p.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs)) + b"".join(k + v for k, v in kvs))
            self.assertIn("error", gguf.describe(p))

    def test_a_file_without_layers_has_no_shape(self):
        self.assertIsNone(gguf.shape({"general.architecture": "clip"}))
        self.assertIsNone(gguf.shape({}))


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.s = gguf.shape(gguf.read_file(FIX / "llama-shape.gguf"))

    def test_llama_8b_shape_needs_one_gigabyte_of_cache_at_8k_in_f16(self):
        # 32 layers x 8 heads x (128 + 128) x 2 bytes = 128 KiB per token; x 8192 tokens = 1 GiB
        self.assertEqual(gguf.kv_cache_bytes(self.s, 8192), 1024 * MB)

    def test_quantized_cache_is_smaller_by_its_block_size(self):
        self.assertEqual(gguf.kv_cache_bytes(self.s, 8192, "q8_0", "q8_0"), 1024 * MB * 34 // 64)
        self.assertEqual(gguf.kv_cache_bytes(self.s, 8192, "q8_0", "f16"), 512 * MB + 512 * MB * 34 // 64)
        with self.assertRaises(ValueError):
            gguf.kv_cache_bytes(self.s, 8192, "q3_k")

    def test_every_cache_type_llama_server_b12810_lists_is_sized(self):
        """The -ctk / -ctv list of the real b12810 --help, and ggml's bytes per 32-value block (bf16, f8_e4m3: per value)."""
        import re
        text = (FIX / "llama_server_help_b12810.txt").read_text(encoding="utf-8")
        listed = re.search(r"--cache-type-k TYPE.*?allowed values: ([^\n]+\n[^\n(]+)", text, re.S).group(1)
        types = [t.strip() for t in listed.replace("\n", " ").split(",")]
        self.assertEqual(types, ["f32", "f16", "bf16", "f8_e4m3", "q8_0", "q4_0", "q4_1", "iq4_nl", "q5_0", "q5_1"])
        per_32 = {"f32": 128, "f16": 64, "bf16": 64, "f8_e4m3": 32, "q8_0": 34, "q4_0": 18, "q4_1": 20,
                  "iq4_nl": 18, "q5_0": 22, "q5_1": 24}
        for t in types:
            # llama-shape: 128 KiB per token at f16 for K+V together = 64 KiB each; at 8192 tokens K alone is 512 MiB (f16)
            self.assertEqual(gguf.kv_cache_bytes(self.s, 8192, t, "f16"), 512 * MB * per_32[t] // 64 + 512 * MB, t)
            self.assertEqual(gguf.kv_cache_bytes(self.s, 8192, "f16", t), 512 * MB + 512 * MB * per_32[t] // 64, t)

    def test_f8_e4m3_is_one_byte_per_value(self):
        self.assertEqual(gguf.kv_cache_bytes(self.s, 8192, "f8_e4m3", "f8_e4m3"), 512 * MB)

    def test_an_unknown_cache_type_is_refused_with_the_known_ones_named(self):
        for bad in ("q3_k", "F16", "f8_e5m2", ""):
            with self.assertRaises(ValueError) as cm:
                gguf.kv_cache_bytes(self.s, 8192, "f16", bad)
            self.assertIn(repr(bad), str(cm.exception))
            self.assertIn("f8_e4m3", str(cm.exception))
        with self.assertRaises(ValueError):
            gguf.estimate(self.s, 0, 8192, "q9_9")

    def test_context_zero_means_the_trained_context_as_llama_server_does(self):
        e = gguf.estimate(self.s, 4 * 1024 * MB, 0)
        self.assertEqual(e["ctx"], 131072)
        self.assertEqual(e["kv_mb"], 16384)
        self.assertEqual(e["need_mb"], 4096 + 16384 + gguf.OVERHEAD_MB)
        self.assertEqual(e["bound"], "exact")

    def test_compressed_and_recurrent_models_are_labelled(self):
        meta = {"general.architecture": "deepseek2", "deepseek2.block_count": 2, "deepseek2.embedding_length": 64,
                "deepseek2.attention.head_count": 4, "deepseek2.attention.kv_lora_rank": 16}
        self.assertEqual(gguf.estimate(gguf.shape(meta), 0, 10)["bound"], "at_most")
        meta = {"general.architecture": "jamba", "jamba.block_count": 2, "jamba.embedding_length": 64,
                "jamba.attention.head_count": 4, "jamba.ssm.state_size": 16}
        s = gguf.shape(meta)
        self.assertEqual(s["notes"], ["recurrent"])
        self.assertEqual(gguf.estimate(s, 0, 10)["bound"], "at_least", "the recurrent state is not counted")


class TestOverhead(unittest.TestCase):
    """The memory added to weights and cache for compute buffers and the runtime. 600 MB over-counted small models
    (the owner's decision of 2026-12-19), so models under 1 GB of weights get a smaller figure, still on the safe side.
    Real peak memory, measured by the owner on CPU with llama.cpp b13368, against the estimate with 600 MB:
    Q2_0 2B at 4096 tokens 777 MB (estimate 1,313), Q1_0 1.7B at 8192 tokens 1,226 MB (1,732), Q2_0 2B at 262144
    tokens 3,808 MB (4,193). All three files have under 1 GB of weights."""

    MEASURED = [(1313, 777), (1732, 1226), (4193, 3808)]   # (estimate with 600 MB, real peak RSS), MB

    def test_small_models_get_the_smaller_figure_and_the_rest_keep_600(self):
        self.assertLess(gguf.overhead_mb(1023), gguf.OVERHEAD_MB)
        self.assertEqual(gguf.overhead_mb(1024), gguf.OVERHEAD_MB)
        self.assertEqual(gguf.overhead_mb(9000), 600)

    def test_the_estimate_stays_at_or_above_every_measured_peak(self):
        for old, real in self.MEASURED:
            with self.subTest(real=real):
                self.assertGreaterEqual(old - gguf.OVERHEAD_MB + gguf.overhead_mb(900), real)

    def test_the_estimate_uses_the_figure_for_its_weights(self):
        s = {"n_head_kv": [1], "k_len": 0, "v_len": 0, "train_ctx": 4096, "notes": []}
        small = gguf.estimate(s, 500 * MB, 4096)
        self.assertEqual((small["overhead_mb"], small["need_mb"]), (gguf.overhead_mb(500), 500 + gguf.overhead_mb(500)))
        big = gguf.estimate(s, 2048 * MB, 4096)
        self.assertEqual((big["overhead_mb"], big["need_mb"]), (600, 2048 + 600))

    def test_discover_and_the_header_estimate_use_the_same_figure(self):
        sys.path.insert(0, str(HERE.parent / "utils"))
        import hf_discover
        self.assertIs(hf_discover.overhead_mb, gguf.overhead_mb)
        self.assertEqual(hf_discover.OVERHEAD_MB, gguf.OVERHEAD_MB)


class TestHybridAttention(unittest.TestCase):
    """Found 2026-12-19 with prism-ml's Ternary-Bonsai-2-2B-Q2_0.gguf (arch qwen35, 24 layers, 2 KV heads of 256):
    the page said the whole 262,144-token context needs "at least 13,409 MB" and does not fit 16 GB; the real
    llama-server b13368 used 3.8 GB (RSS) there. Qwen 3.5 keeps a context cache only in every full_attention_interval-th
    layer; the others are linear attention with a fixed state (src/models/qwen35.cpp at b13368:
    is_recr[i] = (i + 1) % full_attn_interval != 0, default 4). The measured RSS grew 12 KiB per token from 4,096 to
    32,768 tokens: 6 layers x 2 heads x (256 + 256) x 2 bytes, not 24 layers' 48 KiB."""

    def meta(self, **extra):
        m = {"general.architecture": "qwen35", "qwen35.block_count": 24, "qwen35.embedding_length": 2048,
             "qwen35.attention.head_count": 8, "qwen35.attention.head_count_kv": 2,
             "qwen35.attention.key_length": 256, "qwen35.attention.value_length": 256,
             "qwen35.context_length": 262144, "qwen35.ssm.state_size": 128}
        m.update(extra)
        return m

    def test_only_every_interval_th_layer_keeps_a_cache(self):
        s = gguf.shape(self.meta(**{"qwen35.full_attention_interval": 4}))
        self.assertEqual(gguf.kv_cache_bytes(s, 8192), 8192 * 6 * 2 * 512 * 2)
        self.assertEqual(gguf.estimate(s, 0, 0)["kv_mb"], 3072)

    def test_the_interval_defaults_to_what_llama_cpp_uses_for_the_architecture(self):
        self.assertEqual(gguf.kv_cache_bytes(gguf.shape(self.meta()), 1), 6 * 2 * 512 * 2)
        m = {k.replace("qwen35", "minimax-01"): v for k, v in self.meta().items()}
        m["general.architecture"] = "minimax-01"
        self.assertEqual(gguf.kv_cache_bytes(gguf.shape(m), 1), 3 * 2 * 512 * 2, "minimax-01: every 8th layer")

    def test_a_recurrent_layers_array_wins_over_the_interval(self):
        flags = [True] * 24
        flags[0] = flags[23] = False
        s = gguf.shape(self.meta(**{"qwen35.full_attention_interval": 4, "qwen35.attention.recurrent_layers": flags}))
        self.assertEqual(gguf.kv_cache_bytes(s, 1), 2 * 2 * 512 * 2)

    def test_the_figure_stays_a_lower_bound_because_the_linear_state_is_not_counted(self):
        e = gguf.estimate(gguf.shape(self.meta()), 0, 4096)
        self.assertEqual(e["bound"], "at_least")

    def test_other_architectures_are_unchanged(self):
        m = {k.replace("qwen35", "llama"): v for k, v in self.meta(**{"qwen35.full_attention_interval": 4}).items()
             if "ssm" not in k}
        m["general.architecture"] = "llama"
        self.assertEqual(gguf.kv_cache_bytes(gguf.shape(m), 1), 24 * 2 * 512 * 2,
                         "the interval key counts only for the architectures llama.cpp reads it for")

    def test_a_damaged_interval_is_not_trusted(self):
        for bad in (0, -1, "4", 10 ** 9):
            with self.subTest(bad=bad):
                s = gguf.shape(self.meta(**{"qwen35.full_attention_interval": bad}))
                self.assertIsNone(s)


class TestActiveParameters(unittest.TestCase):
    """A mixture of experts reads only the experts it uses for each token, so its speed follows its active parameters.
    The header says how many experts there are, how many a token uses and how wide each is; the name may not."""

    def test_qwen3_30b_a3b_reads_about_three_billion_per_token(self):
        # Qwen's published figure is 3.3B active of 30.5B (the Hub's gguf "total" for the Q4_K_M file).
        active = gguf.active_params(gguf.read_file(FIX / "qwen3moe-shape.gguf"), 30_532_122_624)
        self.assertAlmostEqual(active / 1e9, 3.35, delta=0.05)

    def test_gpt_oss_20b_is_found_from_its_header_although_its_name_says_nothing(self):
        # 21B total, about 4B read per token (OpenAI states 3.6B active; the rest is embeddings, counted here as read).
        active = gguf.active_params(gguf.read_file(FIX / "gpt-oss-shape.gguf"), 20_914_757_184)
        self.assertAlmostEqual(active / 1e9, 4.2, delta=0.1)

    def test_a_dense_model_has_no_active_count(self):
        self.assertIsNone(gguf.active_params(gguf.read_file(FIX / "llama-shape.gguf"), 8e9))

    def test_dense_leading_layers_and_interleaved_experts_are_not_counted_as_experts(self):
        base = {"general.architecture": "x", "x.block_count": 10, "x.embedding_length": 1000, "x.expert_count": 10,
                "x.expert_used_count": 1, "x.expert_feed_forward_length": 1000}
        per_layer = 10 * 3 * 1000 * 1000                         # one MoE layer's experts: 30M
        total = 400_000_000
        self.assertEqual(gguf.active_params(base, total), total - 10 * per_layer * 9 // 10)
        lead = dict(base, **{"x.leading_dense_block_count": 2})
        self.assertEqual(gguf.active_params(lead, total), total - 8 * per_layer * 9 // 10)
        step = dict(base, **{"x.interleave_moe_layer_step": 2})
        self.assertEqual(gguf.active_params(step, total), total - 5 * per_layer * 9 // 10)

    def test_a_header_that_does_not_add_up_gives_no_count(self):
        base = {"general.architecture": "x", "x.block_count": 10, "x.embedding_length": 1000, "x.expert_count": 10,
                "x.expert_used_count": 1, "x.expert_feed_forward_length": 1000}
        self.assertIsNone(gguf.active_params(base, 100_000_000), "more expert weights than the whole model")
        self.assertIsNone(gguf.active_params(dict(base, **{"x.expert_used_count": 10}), 4e8), "every expert used")
        self.assertIsNone(gguf.active_params(dict(base, **{"x.expert_used_count": 0}), 4e8))
        self.assertIsNone(gguf.active_params(dict(base, **{"x.expert_feed_forward_length": "wide"}), 4e8))
        self.assertIsNone(gguf.active_params({k: v for k, v in base.items() if "feed_forward" not in k}, 4e8),
                          "no expert width: not guessed")
        self.assertIsNone(gguf.active_params(base, 0), "no total: nothing to subtract from")


F32, Q6_K, UNKNOWN_TYPE = 0, 14, 999


def gguf_with_tensors(tensors, data_len, alignment=None, layers=False) -> bytes:
    """A GGUF v3 file with real tensor entries: tensors = [(name, dims, ggml type, offset)], then data_len bytes of
    tensor data after the header (padded to the alignment, as the spec requires). layers: also the keys shape() needs."""
    s = lambda text: struct.pack("<Q", len(text.encode())) + text.encode()   # noqa: E731
    kv = [s("general.architecture") + struct.pack("<I", 8) + s("llama")]
    if layers:
        kv += [s(k) + struct.pack("<II", 4, n) for k, n in (("llama.block_count", 2), ("llama.embedding_length", 64),
                                                            ("llama.attention.head_count", 4))]
    if alignment:
        kv.append(s("general.alignment") + struct.pack("<II", 4, alignment))
    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(kv)) + b"".join(kv)
    for name, dims, ttype, offset in tensors:
        out += s(name) + struct.pack("<I", len(dims)) + b"".join(struct.pack("<Q", n) for n in dims)
        out += struct.pack("<IQ", ttype, offset)
    align = alignment or 32
    out += b"\0" * (-len(out) % align)
    return out + b"\1" * data_len


class TestUnknownWhy(unittest.TestCase):
    def test_a_header_with_thousands_of_unknown_types_gives_a_short_reason(self):
        """Review 2026-12-19: a damaged header can give each tensor its own unknown type; the reason goes into the
        models list, its cache and the router log, so it names a few and counts the rest."""
        text = gguf.unknown_why(list(range(200, 5200)))
        self.assertLess(len(text), 600)
        self.assertIn("200, 201, 202", text)
        self.assertIn("4,995 more", text)
        self.assertIn("type 142,", gguf.unknown_why([142]) + ",")


def vocabulary_header(n_words: int, huge: int = 0) -> tuple:
    """A header with a vocabulary of n_words strings (one of `huge` bytes if asked) and keys before and after it."""
    def s(text):
        b = text.encode() if isinstance(text, str) else text
        return struct.pack("<Q", len(b)) + b
    words = [f"w{i}" for i in range(n_words)]
    if huge:
        words[n_words // 2] = "x" * huge
    vocab = struct.pack("<IQ", 8, n_words) + b"".join(s(w) for w in words)
    kvs = [(s("general.architecture"), struct.pack("<I", 8) + s("llama")),
           (s("tokenizer.ggml.tokens"), struct.pack("<I", 9) + vocab),
           (s("general.name"), struct.pack("<I", 8) + s("after the words")),
           (s("llama.block_count"), struct.pack("<I", 4) + struct.pack("<I", 2))]
    return b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs)) + b"".join(k + v for k, v in kvs), words


def gguf_with_arch(arch: str, n_layer: int = 2) -> bytes:
    """A whole GGUF v3 header-only file of this architecture, with the keys shape() needs and no tensors."""
    s = lambda text: struct.pack("<Q", len(text.encode())) + text.encode()   # noqa: E731
    u32 = lambda n: struct.pack("<II", 4, n)                                  # noqa: E731
    kv = [s("general.architecture") + struct.pack("<I", 8) + s(arch),
          s(f"{arch}.block_count") + u32(n_layer), s(f"{arch}.embedding_length") + u32(64),
          s(f"{arch}.attention.head_count") + u32(4)]
    out = b"GGUF" + struct.pack("<IQQ", 3, 0, len(kv)) + b"".join(kv)
    return out + b"\0" * (-len(out) % 32)                                     # padded to the default alignment


class TestDraftOnly(unittest.TestCase):
    """Reported 2026-12-18: dflash-Qwen4-35B-A3B-Q8_0.gguf was offered with "Use this model", and llama-server stopped
    with "dflash requires ctx_other to be set". A DFlash, EAGLE-3 or Gemma 4 assistant file is a speculative-decoding
    draft: llama.cpp loads it only next to its target model (-md), never on its own (src/llama-context.cpp,
    docs/speculative.md, ggml-org/llama.cpp master, read 2026-12-18)."""

    def test_draft_architectures_say_why_they_cannot_run_alone(self):
        for arch in ("dflash", "eagle3", "gemma4-assistant"):
            with self.subTest(arch=arch):
                self.assertIn("draft", gguf.draft_why(arch))

    def test_ordinary_architectures_are_not_drafts(self):
        for arch in ("llama", "qwen3moe", "gemma3", "", None):
            with self.subTest(arch=arch):
                self.assertEqual(gguf.draft_why(arch), "")

    def test_describe_marks_a_draft_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "dflash-Qwen4-35B-A3B-Q8_0.gguf")
            p.write_bytes(gguf_with_arch("dflash"))
            info = gguf.describe(p)
            self.assertEqual(info["arch"], "dflash")
            self.assertIn("draft", info["draft"])
        self.assertEqual(gguf.describe(FIX / "llama-shape.gguf")["draft"], "")


class TestComplete(unittest.TestCase):
    """A model file cut short (an interrupted download copied in by hand, a full disk) must not look like a model:
    llama-server cannot load it. The tensor table in the header says where the last tensor ends."""

    def write(self, data: bytes) -> Path:
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = Path(d, "m.gguf")
        p.write_bytes(data)
        return p

    def test_a_whole_file_is_complete(self):
        data = gguf_with_tensors([("a", [8], F32, 0), ("b", [4, 2], F32, 32)], 64)
        d = gguf.describe(self.write(data))
        self.assertEqual(d["need_bytes"], len(data))
        self.assertNotIn("incomplete", d)

    def test_a_file_cut_short_says_how_much_is_there_and_how_much_is_needed(self):
        data = gguf_with_tensors([("a", [8], F32, 0), ("b", [4, 2], F32, 32)], 64)
        d = gguf.describe(self.write(data[:-1]))
        self.assertEqual(d["incomplete"], {"have": len(data) - 1, "need": len(data)})

    def test_quantized_tensors_are_sized_by_their_blocks(self):
        data = gguf_with_tensors([("q", [256, 2], Q6_K, 0)], 2 * 210)          # Q6_K: 210 bytes per 256 values
        self.assertNotIn("incomplete", gguf.describe(self.write(data)))
        self.assertIn("incomplete", gguf.describe(self.write(data[:-1])))

    def test_the_alignment_in_the_header_is_used(self):
        data = gguf_with_tensors([("a", [8], F32, 0)], 32, alignment=64)
        self.assertEqual(len(data) % 64, 32)
        self.assertNotIn("incomplete", gguf.describe(self.write(data)))
        self.assertIn("incomplete", gguf.describe(self.write(data[:-1])))

    def test_a_tensor_type_this_reader_does_not_know_counts_only_where_it_starts(self):
        """Never call a file incomplete on a guess: an unknown type's size is not counted, only its offset."""
        data = gguf_with_tensors([("a", [8], F32, 0), ("x", [1000], UNKNOWN_TYPE, 32)], 33)
        self.assertNotIn("incomplete", gguf.describe(self.write(data)))
        self.assertIn("incomplete", gguf.describe(self.write(data[:-2])))

    def test_the_newer_types_of_llama_cpp_b13368_are_sized(self):
        """ggml.h and ggml-common.h at b13368: NVFP4 40 (64 values, 36 bytes), Q1_0 41 (128, 18), Q2_0 42 (64, 18),
        F8_E4M3 43 (1, 1), PTQ1_0 143 (128, 28). Prism ML's Bonsai files use Q1_0 and Q2_0."""
        for ttype, values, size in ((40, 64, 36), (41, 128, 18), (42, 64, 18), (43, 1, 1), (143, 128, 28)):
            with self.subTest(ttype=ttype):
                data = gguf_with_tensors([("q", [values * 2], ttype, 0)], 2 * size)
                d = gguf.describe(self.write(data))
                self.assertNotIn("incomplete", d)
                self.assertEqual(d["unknown_types"], [])
                self.assertIn("incomplete", gguf.describe(self.write(data[:-1])))

    def test_a_type_llama_cpp_does_not_know_is_named(self):
        """Ternary-Bonsai-2-2B-PQ2_0.gguf has tensors of type 142, which upstream llama.cpp b13368 does not have:
        llama-server stops with "tensor 'token_embd.weight' of type 142 ((null)) ... not a multiple of block size".
        The page must say so before Start, not only in the log after."""
        data = gguf_with_tensors([("a", [8], F32, 0), ("x", [1000], 142, 32), ("y", [10], 142, 40)], 64)
        d = gguf.describe(self.write(data))
        self.assertEqual(d["unknown_types"], [142])
        self.assertIn("142", d["unknown_why"])
        self.assertIn("llama.cpp", d["unknown_why"])
        self.assertEqual(gguf.describe(FIX / "llama-shape.gguf")["unknown_why"], "")

    def test_header_only_fixtures_are_complete(self):
        for name in ("llama-shape.gguf", "gemma3-shape.gguf", "per-layer-shape.gguf"):
            with self.subTest(name=name):
                self.assertNotIn("incomplete", gguf.describe(FIX / name))


class TestFiles(unittest.TestCase):
    def test_a_split_model_weighs_all_its_parts(self):
        with tempfile.TemporaryDirectory() as d:
            for i, n in ((1, 100), (2, 50), (3, 25)):
                Path(d, f"m-Q4-{i:05d}-of-00003.gguf").write_bytes(b"x" * n)
            Path(d, "single.gguf").write_bytes(b"x" * 7)
            self.assertEqual(gguf.weights_bytes(Path(d, "m-Q4-00001-of-00003.gguf")), 175)
            self.assertEqual(gguf.weights_bytes(Path(d, "single.gguf")), 7)

    def test_describe_reports_unreadable_files_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d, "bad.gguf")
            bad.write_bytes(b"nope")
            self.assertIn("not a GGUF file", gguf.describe(bad)["error"])
            self.assertIn("error", gguf.describe(Path(d, "missing.gguf")))
        good = gguf.describe(FIX / "llama-shape.gguf")
        self.assertNotIn("error", good)
        self.assertEqual(good["weights_bytes"], (FIX / "llama-shape.gguf").stat().st_size)

    def test_command_line_says_when_a_file_is_cut_short(self):
        with tempfile.TemporaryDirectory() as d:
            whole = gguf_with_tensors([("a", [8], F32, 0)], 32)
            cut = Path(d, "cut.gguf")
            cut.write_bytes(whole[:-10])
            out = io.StringIO()
            with redirect_stdout(out):
                rc = gguf.main([str(cut)])
        self.assertEqual(rc, 1)
        self.assertIn("incomplete", out.getvalue())

    def test_command_line(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = gguf.main([str(FIX / "llama-shape.gguf"), "--ctx", "8192"])
        self.assertEqual(rc, 0)
        self.assertIn("32 layers", out.getvalue())
        self.assertIn("context cache 1024 MB (8192 tokens", out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            rc = gguf.main([str(FIX / "gemma3-shape.gguf"), "--ctx", "4096"])
        self.assertEqual(rc, 0)
        self.assertIn("at most", out.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(gguf.main([str(FIX / "make_gguf_fixtures.py")]), 1)


if __name__ == "__main__":
    unittest.main()
