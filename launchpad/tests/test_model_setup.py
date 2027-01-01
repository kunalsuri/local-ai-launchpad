"""Tests for utils/model_setup.py. Standard library only: python3 -m unittest discover -s tests -v

No network, GPU or llama.cpp needed: Hugging Face, nvidia-smi, llama-bench and downloads are faked
with fixtures (tests/fixtures). One test starts a throw-away local HTTP server to check resume.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import bench  # noqa: E402
import downloads  # noqa: E402
import hardware as hwmod  # noqa: E402
import hub  # noqa: E402
import model_setup as ms  # noqa: E402
import state  # noqa: E402
import term  # noqa: E402
from fakes import PublishesAny, fake_fetch, make_sparse_file, running_comparison  # noqa: E402

FIX = HERE / "fixtures"
GB = 1073741824


def fixture(name):
    return (FIX / name).read_text(encoding="utf-8")


def download_one(repo, file, size):
    """One file through downloads.run, the way the single-file flows call it -> (path or None, error code)."""
    got = downloads.run(repo, [(file, size)], file_wording=True)
    return (got.paths[0] if got.ok else None), got.error


class Base(unittest.TestCase):
    """Fresh temp dirs, fixed date, and a fake Hugging Face."""

    hyped = "hf_model_gated.json"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {"STATE_FILE": str(self.tmp / "state"), "MODELS_DIR": str(self.tmp / "models"),
               "LP_TODAY": "2026-10-05", "LP_GPU_USABLE": "0"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for var in ("INCLUDE_ALL", "MIN_DL", "LP_RAM_MB", "LP_VRAM_MB", "LLAMA_SERVER", "CHECK_DAYS",
                    "LP_ASSUME_TTY"):
            os.environ.pop(var, None)
        self.urls = []
        patcher = mock.patch.object(hub, "http_get", self.fake_http_get)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Model headers (utils/gguf.py) are read over the network too: offline unless a test serves one.
        patcher = mock.patch.object(hub, "http_open", self.fake_http_open)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Results must not depend on the machine running the tests: on an Apple Silicon Mac (the macOS CI
        # runner) real detection reports unified-memory "apple" hardware and changes which model is picked.
        chip = mock.patch.object(hwmod.platform, "machine", return_value="x86_64")
        chip.start()
        self.addCleanup(chip.stop)
        # ...and an AMD card in the developer's machine must not change what detection finds (rule 2).
        drm = mock.patch.object(hwmod, "DRM_DIR", self.tmp / "no-drm")
        drm.start()
        self.addCleanup(drm.stop)
        ms.Ctx.assume_yes = False
        ms.init_style(io.StringIO())          # no colours

    def fake_http_get(self, url, timeout=25, limit=None):
        self.urls.append(url)
        if getattr(self, "offline", False):
            raise getattr(self, "offline_exc", None) or urllib.error.URLError("offline")
        if "/models?limit=1" in url:
            return "[]"
        if "/models?author=ggml-org" in url or "sort=trendingScore" in url:
            return getattr(self, "list_json", None) or fixture("hf_list.json")
        if "/models?author=" in url:
            return "[]"
        if "/models/ggml-org/NewModel-3B" in url:
            return fixture("hf_model_good.json")
        if "/models/random/Hyped-7B" in url:
            return fixture(self.hyped)
        raise urllib.error.HTTPError(url, 404, "nf", None, None)

    def publish_any_sha256(self):
        """A download is refused without a published SHA-256 (TestPublishedChecksumIsRequired). For tests whose fake
        download is not about checksums: the Hub publishes ANY_SHA for every file and the fake fetch (fakes.fake_fetch)
        reports that digest, so the fake file is taken to match it. The real comparison is tested in TestChecksum."""
        p = mock.patch.object(hub, "published_hashes", lambda repo: PublishesAny())
        p.start()
        self.addCleanup(p.stop)

    def fake_http_open(self, url, headers):
        self.urls.append(url)
        self.opened = getattr(self, "opened", []) + [(url, dict(headers))]
        header = getattr(self, "header_file", None)
        if header is None:
            raise urllib.error.URLError("offline (no model header in this test)")
        return io.BytesIO(Path(header).read_bytes())

    def hw(self, ram=16384, vram=0, kind="none", usable=False, cores=4):
        return ms.Hw(ram_mb=ram, cores=cores, gpu_kind=kind, gpu_name="Test", vram_mb=vram, gpu_usable=usable)

    def run_main(self, argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin)):
            rc = ms.main(argv)
        return rc, out.getvalue(), err.getvalue()


class TestDatesAndState(Base):
    def test_dates(self):
        with mock.patch.dict(os.environ, {"LP_TODAY": "2026-10-12"}):
            self.assertEqual(ms.days_since("2026-10-05"), 7)
        self.assertEqual(ms.days_since("2026-10-05"), 0)
        self.assertEqual(ms.add_days("2026-10-05", 7), "2026-10-12")
        self.assertEqual(ms.add_days("2026-10-26", 7), "2026-11-02")
        self.assertEqual(ms.add_days("2026-10-05", -30), "2026-09-05")

    def test_state_roundtrip(self):
        self.assertEqual(ms.state_get("nothing"), "")
        ms.state_set("a", 1)
        ms.state_set("b", "two words")
        ms.state_set("a", 3)
        self.assertEqual(ms.state_get("a"), "3")
        self.assertEqual(ms.state_get("b"), "two words")
        self.assertEqual(Path(os.environ["STATE_FILE"]).read_text(encoding="utf-8").count("a="), 1)

    def test_state_is_data_never_executed(self):
        marker = self.tmp / "pwned"
        ms.state_set("evil", f"$(touch {marker}); `touch {marker}`")
        self.assertIn("touch", ms.state_get("evil"))
        self.assertFalse(marker.exists())

    def test_state_strips_newlines_and_tolerates_junk(self):
        ms.state_set("multi", "x\ny")
        self.assertEqual(ms.state_get("multi"), "xy")
        Path(os.environ["STATE_FILE"]).write_text("garbage line\n=\nk=v\n", encoding="utf-8")
        self.assertEqual(ms.state_get("k"), "v")
        self.assertEqual(ms.state_int("k"), 0)         # not a number: 0, no crash

    def test_state_updates_from_several_threads_are_all_kept(self):
        """Each update reads the file, changes it and writes it back: two at once must not drop the other's key."""
        import threading
        errors = []

        def writer(n):
            for i in range(50):
                try:
                    ms.state_update({f"t{n}": i})
                except OSError as e:
                    errors.append(e)
        threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual([ms.state_get(f"t{n}") for n in range(4)], ["49"] * 4)

    def test_state_update_creates_missing_parent_directory(self):
        nested = self.tmp / "nested" / "dir" / "state"
        with mock.patch.dict(os.environ, {"STATE_FILE": str(nested)}):
            ms.state_set("a", 1)
            self.assertEqual(ms.state_get("a"), "1")
            self.assertTrue(nested.is_file())


class TestFit(Base):
    def test_cpu_budget(self):
        h = self.hw(16384)
        self.assertEqual(ms.fit(5 * GB // 2, h), "cpu")
        self.assertEqual(ms.fit(7 * GB, h), "cpu")
        # The shared engine sizes the context cache from the model (0.8 GB at 8 GB of weights), not a flat 15%: 8 GB now fits.
        self.assertEqual(ms.fit(8 * GB, h), "cpu")
        self.assertEqual(ms.fit(9 * GB, h), "tight")
        self.assertEqual(ms.fit(10 * GB, h), "tight")
        self.assertEqual(ms.fit(15 * GB, h), "no")
        self.assertEqual(ms.fit(7 * GB, self.hw(8192)), "no")
        self.assertEqual(ms.fit(3 * GB, self.hw(8192)), "cpu")

    def test_usable_gpu(self):
        h = self.hw(16384, 12288, "nvidia", True, 8)
        self.assertEqual(ms.fit(7 * GB, h), "gpu")
        self.assertEqual(ms.fit(10 * GB, h), "tight")

    def test_unusable_gpu_is_ignored(self):
        self.assertEqual(ms.fit(1 * GB, self.hw(16384, 2048, "nvidia", False, 2)), "cpu")

    def test_apple_unified_memory(self):
        h = self.hw(16384, 0, "apple", True, 8)
        self.assertEqual(ms.fit(8 * GB, h), "gpu")
        self.assertEqual(ms.fit(10 * GB, h), "tight")

    def test_speed_estimates(self):
        h = self.hw()
        self.assertEqual(ms.est_tps(5 * GB // 2, "cpu", h), 5)
        self.assertEqual(ms.est_tps(2489757856, "cpu", h), 6)        # real gemma-3-4b file
        self.assertEqual(ms.est_tps(799525120, "cpu", h), 20)        # close to a real 2-core laptop (18)
        self.assertGreater(ms.est_tps(GB, "gpu", h), ms.est_tps(GB, "cpu", h))

    def test_measured_speed_replaces_default(self):
        ms.state_set("eff_bw", 14800)
        ms.state_set("eff_mode", "cpu")
        self.assertEqual(ms.est_tps(799525120, "cpu", self.hw()), 19)
        self.assertEqual(ms.est_tps(2900 * 1048576, "cpu", self.hw()), 5)

    def test_verdicts(self):
        self.assertEqual([ms.verdict(t) for t in (15, 14, 5, 4)], ["smooth", "usable", "usable", "slow"])

    def test_upgrade_labels(self):
        self.assertEqual(ms.upgrade_label(1000, 2500), "lighter, faster")
        self.assertEqual(ms.upgrade_label(3000, 2500), "bigger, more capable")
        self.assertEqual(ms.upgrade_label(2500, 2500), "similar size, newer")
        self.assertEqual(ms.upgrade_label(2500, 0), "new")


class TestRecommend(Base):
    """The ranking, on the 13-model catalog that covers every use and size (tests/fixtures/catalog_13.catalog). The
    shipped catalog holds three models; TestShippedCatalog checks it."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"CATALOG": str(FIX / "catalog_13.catalog")})
        p.start()
        self.addCleanup(p.stop)

    def names(self, use, hw):
        return [m["name"] for m in ms.recommend(use, hw)]

    def test_chat_on_16gb_cpu(self):
        rows = ms.recommend("chat", self.hw())
        self.assertLessEqual(len(rows), 5)
        self.assertIn("4B", rows[0]["name"])                          # biggest model that still runs usably
        names = [r["name"] for r in rows]
        self.assertFalse(any("12b" in n.lower() or "14B" in n for n in names), "too slow on CPU")
        self.assertFalse(any("coder" in n.lower() for n in names), "chat excludes coding-only models")

    def test_use_filters(self):
        self.assertTrue(any("Coder-7B" in n for n in self.names("coding", self.hw(32768))))
        self.assertFalse(any("gemma" in n for n in self.names("coding", self.hw())))

    def test_fast_sorts_by_speed(self):
        self.assertIn("1b", ms.recommend("fast", self.hw())[0]["name"].lower())

    def test_small_machines(self):
        self.assertFalse(any("4b" in n.lower() for n in self.names("chat", self.hw(4096))))
        two_gb = ms.recommend("chat", self.hw(2048))
        self.assertTrue(two_gb and all(r["verdict"] == "tight" for r in two_gb), "tight fits never look usable")
        self.assertEqual(ms.recommend("chat", self.hw(1024)), [])

    def test_row_shape(self):
        row = ms.recommend("chat", self.hw())[0]
        for key in ("name", "repo", "file", "size", "mode", "tps", "verdict", "note", "licence"):
            self.assertIn(key, row)

    def test_recommendation_prefers_a_usable_local_file_and_exposes_tradeoffs(self):
        small = next(m for m in ms.load_catalog() if m["name"].startswith("Qwen3-1.7B"))
        path, _ = downloads.local_path(small["repo"], small["file"], small["size"])
        path.parent.mkdir()
        make_sparse_file(path, small["size"])
        with mock.patch.object(bench, "find_bench", return_value=""):
            rows = ms.recommend("chat", self.hw())
            coding = ms.recommend("coding", self.hw())
        top = rows[0]
        self.assertEqual(top["name"], small["name"])
        self.assertTrue(top["have"])
        self.assertEqual(top["choice_reason"], "reuse")
        self.assertEqual((top["ctx"], top["tps_source"], top["memory_from"]), (4096, "estimate", "estimate"))
        self.assertGreater(top["need_mb"] * 1048576, small["size"])
        self.assertTrue(any(not row["have"] for row in rows[1:]))
        self.assertNotIn(small["name"], [m["name"] for m in coding])

    def test_local_measurement_beats_a_slow_estimate_and_stays_with_its_file(self):
        model = ms.load_catalog()[2]
        with mock.patch.object(ms.hf_discover, "assess", return_value={"mode": "cpu", "gpu_share": 0, "tps": 2, "need_mb": 2037}), \
                mock.patch.object(downloads, "local_path", return_value=(self.tmp / "test.gguf", True)), \
                mock.patch.object(bench, "measured_speed", return_value=8):
            row, = ms.recommend("any", self.hw(), [model])
            self.assertEqual((row["tps"], row["tps_source"], row["choice_reason"]), (8, "measured", "reuse"))

    def test_the_fixture_catalog_is_well_formed(self):
        self.assert_well_formed(ms.load_catalog(), at_least=13)

    def assert_well_formed(self, rows, at_least):
        self.assertGreaterEqual(len(rows), at_least)
        for m in rows:
            self.assertTrue(m["file"].endswith(".gguf"), m)
            self.assertGreater(m["size"], 300_000_000, m)
            self.assertTrue(set(m["tags"]) <= {"chat", "translation", "coding", "fast"}, m)
            self.assertRegex(m["repo"], r"^[\w.-]+/[\w.-]+$")
            self.assertRegex(m["licence"], r"^[a-z0-9][a-z0-9.-]*$", f"{m['name']}: licence is the Hub's id, lower case")
            self.assertRegex(m["revision"], r"^[0-9a-f]{40}$", f"{m['name']}: a Hugging Face commit id")
            self.assertRegex(m["sha256"], r"^[0-9a-f]{64}$", f"{m['name']}: the file's SHA-256")
        self.assertEqual(len({m["name"] for m in rows}), len(rows), "duplicate names")


class TestShippedCatalog(Base):
    """The shipped catalog is the models the owner chose, each with its licence: two small ones for every computer, and
    one larger one for computers with a lot of memory (the owner's decision)."""

    def test_pinned_cache_sizes_and_changed_pin_fallback(self):
        hw = self.hw(32768, 24576, "nvidia", True, 8)
        for model, cache in zip(ms.load_catalog(), (448, 576, 640), strict=True):
            with self.subTest(model=model["name"]):
                row, = ms.recommend("chat", hw, [model])
                self.assertEqual(row["need_mb"], model["size"] // 1048576 + cache + 600)
                self.assertEqual(ms._catalog_cache_mb(model, 8192), cache * 2)
                other, = ms.recommend("chat", hw, [dict(model, sha256="f" * 64)])
                fallback = ms.hf_discover.kv_cache_mb(ms.hf_discover.parse_params_b(model["name"]), 4096)
                self.assertEqual(other["need_mb"], model["size"] // 1048576 + fallback + 600)
        self.assertEqual(self.urls, [])

    def test_pinned_cache_changes_placement_in_both_directions(self):
        small, _, large = ms.load_catalog()
        # 2160 MiB of usable VRAM cannot fit the small model. 9837 MiB can fit the large one.
        for model, vram, mode in ((small, 2400, "partial"), (large, 10930, "gpu")):
            row, = ms.recommend("chat", self.hw(32768, vram, "nvidia", True, 8), [model])
            self.assertEqual(row["mode"], mode)

    def test_it_is_qwen3_1_7b_4b_and_14b_all_apache(self):
        rows = ms.load_catalog()
        TestRecommend.assert_well_formed(self, rows, at_least=1)
        self.assertEqual([(m["repo"], m["licence"]) for m in rows],
                         [("ggml-org/Qwen3-1.7B-GGUF", "apache-2.0"), ("ggml-org/Qwen3-4B-GGUF", "apache-2.0"),
                          ("ggml-org/Qwen3-14B-GGUF", "apache-2.0")])

    def chat(self, ram, vram=0, kind="none", usable=False, cores=8):
        return [m["name"] for m in ms.recommend("chat", self.hw(ram, vram, kind, usable, cores))]

    def test_4_and_8_gb_still_get_the_small_models_and_never_the_large_one(self):
        for ram in (4096, 8192):
            with self.subTest(ram=ram):
                names = self.chat(ram, cores=4)
                self.assertIn("Qwen3-1.7B-Q4_K_M", names)
                self.assertNotIn("Qwen3-14B-Q4_K_M", names)

    def test_16_gb_without_a_graphics_card_leads_with_a_small_model(self):
        names = self.chat(16384)
        self.assertEqual(names[0], "Qwen3-4B-Q4_K_M")
        self.assertIn("Qwen3-1.7B-Q4_K_M", names)

    def test_64_gb_apple_leads_with_the_large_model(self):
        names = self.chat(65536, 0, "apple", True)
        self.assertEqual(names[0], "Qwen3-14B-Q4_K_M")
        self.assertIn("Qwen3-1.7B-Q4_K_M", names)

    def test_24_gb_nvidia_leads_with_the_large_model_on_the_card(self):
        rows = ms.recommend("chat", self.hw(32768, 24576, "nvidia", True, 8))
        self.assertEqual((rows[0]["name"], rows[0]["mode"]), ("Qwen3-14B-Q4_K_M", "gpu"))

    def test_every_use_still_has_a_model(self):
        tags = {t for m in ms.load_catalog() for t in m["tags"]}
        self.assertEqual(tags, {"chat", "translation", "coding", "fast"})


class TestLicence(Base):
    def test_common_open_licences_need_no_extra_check_and_the_rest_do(self):
        for licence in ("apache-2.0", "mit", "bsd-3-clause", "Apache-2.0"):
            self.assertFalse(ms.licence_needs_check(licence), licence)
        for licence in ("", "other", "gemma", "llama3.2", "qwen-research", "cc-by-nc-4.0"):
            self.assertTrue(ms.licence_needs_check(licence), licence)

    def test_a_catalog_line_without_a_valid_revision_and_sha256_is_refused_in_words(self):
        rev, digest = "b" * 40, "c" * 64
        base = "m|o/r-GGUF|m.gguf|400000000|chat|apache-2.0|A note"
        for tail in ("", f"|{rev}", f"|{rev[:39]}|{digest}", f"|{rev}|{digest[:63]}", f"|main|{digest}",
                     f"|{rev}|{'g' * 64}"):
            bad = self.tmp / "bad.catalog"
            bad.write_text(base + tail + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CATALOG": str(bad)}):
                with self.assertRaisesRegex(ValueError, r"bad\.catalog line 1", msg=tail):
                    ms.load_catalog()
        bad.write_text(f"{base}|{rev}|{digest}\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"CATALOG": str(bad)}):
            self.assertEqual(ms.load_catalog()[0]["sha256"], digest)

    def test_the_shipped_catalog_pins_its_files(self):
        got = {m["repo"]: (m["revision"], m["sha256"]) for m in ms.load_catalog()}
        # Read from huggingface.co/api/models/ggml-org/Qwen3-14B-GGUF?blobs=true, and the same size and
        # hash from the X-Linked-Size and X-Linked-ETag of the file's resolve address at that revision.
        self.assertEqual(got["ggml-org/Qwen3-14B-GGUF"], ("af3732ec4e23a1dfff21a0479cd3545ace763e38",
                         "5ff1fe7a07aebc8d090682d01b17cf268a1b4680c6477050ce75a600aecb9efb"))
        size = {m["repo"]: m["size"] for m in ms.load_catalog()}["ggml-org/Qwen3-14B-GGUF"]
        self.assertEqual(size, 9001753376)
        self.assertEqual(got["ggml-org/Qwen3-4B-GGUF"], ("2f3b082b1356a6123f7ed71e65aea340da25d53c",
                         "ab27b9bfa375a178d6cba48f3ad892b94b7739659dcc7aae8058ce0ffed6b328"))

    def test_catalog_pin_is_for_catalog_files_only(self):
        m = ms.load_catalog()[0]
        self.assertEqual(ms.catalog_pin(m["repo"], [(m["file"], m["size"])]), (m["revision"], {m["file"]: m["sha256"]}))
        self.assertIsNone(ms.catalog_pin(m["repo"], [("other.gguf", 1)]))
        self.assertIsNone(ms.catalog_pin("someone/else-GGUF", [(m["file"], m["size"])]))

    def test_a_catalog_line_without_the_licence_field_is_refused_in_words(self):
        old = self.tmp / "old.catalog"
        old.write_text("m|o/r-GGUF|m.gguf|400000000|chat|A note\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"CATALOG": str(old)}):
            with self.assertRaisesRegex(ValueError, r"(?s)old\.catalog line 1.*licence"):
                ms.load_catalog()

    def test_the_terminal_list_shows_each_licence_and_where_to_read_one_that_needs_checking(self):
        out = io.StringIO()
        rows = [dict(name="Open", repo="o/open-GGUF", size=1, verdict="smooth", tps=30, note="n", licence="apache-2.0"),
                dict(name="Gated", repo="o/gated-GGUF", size=1, verdict="smooth", tps=30, note="n", licence="gemma")]
        with contextlib.redirect_stdout(out):
            ms.print_rows(rows)
        text = out.getvalue()
        self.assertIn("Licence: apache-2.0", text)
        self.assertIn("Licence: gemma", text)
        self.assertIn("check it before you use it: https://huggingface.co/o/gated-GGUF", text)
        self.assertNotIn("https://huggingface.co/o/open-GGUF", text)


class TestHardware(Base):
    def test_linux_detection_and_gpu(self):
        # Pretend to be Linux so this runs (and means the same thing) on every host.
        with mock.patch.object(hwmod.platform, "system", return_value="Linux"), \
                mock.patch.dict(os.environ, {"MEMINFO_FILE": str(FIX / "meminfo_16g")}):
            with mock.patch.object(hwmod, "run_cmd", return_value=""):
                h = ms.detect_hw()
                self.assertEqual((h.ram_mb, h.gpu_kind), (15625, "none"))
            smi = "NVIDIA GeForce RTX 3060, 12288\n"
            with mock.patch.object(hwmod, "run_cmd", return_value=smi), \
                    mock.patch.dict(os.environ, {"LP_GPU_USABLE": "1"}):
                h = ms.detect_hw()
                self.assertEqual((h.gpu_kind, h.gpu_name, h.vram_mb, h.gpu_usable),
                                 ("nvidia", "NVIDIA GeForce RTX 3060", 12288, True))
            with mock.patch.object(hwmod, "run_cmd", return_value=smi):       # CPU-only llama.cpp build
                self.assertFalse(ms.detect_hw().gpu_usable)
            with mock.patch.object(hwmod, "run_cmd", return_value="garbage"):
                self.assertEqual(ms.detect_hw().gpu_kind, "none")

    def test_overrides(self):
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "8192", "LP_VRAM_MB": "6144"}), \
                mock.patch.object(hwmod, "run_cmd", return_value=""):
            h = ms.detect_hw()
        self.assertEqual((h.ram_mb, h.vram_mb, h.gpu_kind), (8192, 6144, "gpu"))

    def test_signature_changes_with_hardware(self):
        self.assertNotEqual(self.hw(16384).sig(), self.hw(32768).sig())

    def test_description_has_only_hardware_facts(self):
        text = ms.describe_hw(self.hw(16384, 2048, "nvidia", False, 2))
        for needle in ("16 GB RAM", "not used by your llama.cpp build", "CPU mode"):
            self.assertIn(needle, text)
        self.assertNotIn(str(Path.home()), text)

    def test_gpu_usable_needs_a_gpu_backend(self):
        with mock.patch.object(hwmod, "find_llama_server", return_value="/x/llama-server"):
            with mock.patch.object(hwmod, "run_cmd", return_value="Available devices:\n  CUDA0: GeForce"):
                self.assertTrue(hwmod.gpu_usable())
            with mock.patch.object(hwmod, "run_cmd", return_value="Available devices:\n"):
                self.assertFalse(hwmod.gpu_usable())
        with mock.patch.object(hwmod, "find_llama_server", return_value=""):
            self.assertFalse(hwmod.gpu_usable())


class TestParsers(Base):
    def test_parse_models(self):
        rows = ms.parse_models(json.loads(fixture("hf_list.json")), "2026-09-01")
        ids = [r[0] for r in rows]
        self.assertIn("ggml-org/NewModel-3B-GGUF", ids)
        self.assertNotIn("ggml-org/OldModel-3B-GGUF", ids)            # too old
        self.assertNotIn("someone/Private-GGUF", ids)                 # private
        self.assertEqual(rows[0], ("ggml-org/NewModel-3B-GGUF", 900, 4, "2026-10-01"))
        self.assertEqual(ms.parse_models(None, "2026-01-01"), [])
        self.assertEqual(ms.parse_models([{"no": "id"}, {"id": "a/b"}], "2026-01-01"), [])

    def test_model_files(self):
        files = dict(ms.model_files(json.loads(fixture("hf_model_good.json"))))
        self.assertEqual(files["NewModel-3B-Q4_K_M.gguf"], 2000000000)
        self.assertIn("NewModel-3B-Q8_0.gguf", files)
        self.assertEqual(len(files), 2, "no mmproj, split, subfolder or non-gguf files")
        self.assertEqual(ms.model_files(json.loads(fixture("hf_model_gated.json"))), [])
        self.assertEqual(ms.model_files(None), [])
        self.assertEqual(ms.model_files({"siblings": None}), [])

    def test_choose_quant(self):
        files = [("m-Q8_0.gguf", 3_400_000_000), ("m-Q4_K_M.gguf", 2_000_000_000)]
        self.assertEqual(ms.choose_quant(files, self.hw())[0], "m-Q4_K_M.gguf")      # prefers Q4_K_M
        self.assertIsNone(ms.choose_quant(files, self.hw(3072)))                       # nothing fits
        self.assertIsNone(ms.choose_quant([("adapter-Q4_K_M.gguf", 200_000_000)], self.hw()))  # too small
        self.assertIsNone(ms.choose_quant([("big-Q4_K_M.gguf", 4_500_000_000)], self.hw()))    # too slow (3 t/s)
        self.assertEqual(ms.choose_quant([("q-q4_k_m.GGUF", 2_000_000_000)], self.hw())[0], "q-q4_k_m.GGUF")

    def test_trust(self):
        self.assertTrue(ms.is_trusted("bartowski/Foo-GGUF"))
        self.assertTrue(ms.is_trusted("openbmb/MiniCPM5-2B-GGUF"))
        self.assertFalse(ms.is_trusted("someone/Foo-GGUF"))
        self.assertFalse(ms.is_trusted("bartowski-fake/Foo-GGUF"))

    def test_bench_csv_real_output(self):
        self.assertEqual(ms.parse_bench_csv(fixture("bench.csv")), 19)
        self.assertIsNone(ms.parse_bench_csv("not,csv\n1,2"))
        self.assertIsNone(ms.parse_bench_csv(""))


class TestPrompt(Base):
    def setUp(self):
        super().setUp()
        os.environ["LP_ASSUME_TTY"] = "1"

    def test_rules(self):
        self.assertFalse(ms.should_prompt(), "no profile yet: the wizard handles it")
        ms.state_set("hw_sig", "x")
        self.assertTrue(ms.should_prompt(), "never checked")
        for last, want in (("2026-09-20", True), ("2026-09-28", True), ("2026-09-29", False)):
            ms.state_set("last_checked", last)
            self.assertEqual(ms.should_prompt(), want, last)
        ms.state_set("last_checked", "2026-09-01")
        for snooze, want in (("2026-10-10", False), ("2026-10-05", True), ("2026-10-01", True)):
            ms.state_set("next_prompt", snooze)
            self.assertEqual(ms.should_prompt(), want, snooze)
        ms.state_set("check_updates", "off")
        self.assertFalse(ms.should_prompt())
        ms.state_set("check_updates", "on")
        with mock.patch.dict(os.environ, {"CHECK_DAYS": "0"}):
            self.assertFalse(ms.should_prompt())
        with mock.patch.dict(os.environ, {"CHECK_DAYS": "14"}):
            ms.state_set("last_checked", "2026-09-25")
            ms.state_set("next_prompt", "")
            self.assertFalse(ms.should_prompt(), "10 days < 14")

    def test_never_blocks_when_not_interactive(self):
        ms.state_set("hw_sig", "x")
        os.environ.pop("LP_ASSUME_TTY")
        self.assertFalse(ms.should_prompt(interactive=False))
        rc, out, err = self.run_main(["--weekly-prompt"])        # stdin is not a tty here
        self.assertEqual((rc, out), (0, ""))

    def test_answers(self):
        ms.state_set("hw_sig", "x")
        ms.state_set("last_checked", "2026-09-01")
        rc, out, _ = self.run_main(["--weekly-prompt"], "n\n")
        self.assertIn("34 days since", out)
        self.assertEqual(ms.state_get("next_prompt"), "2026-10-12")
        self.assertEqual(ms.state_get("last_checked"), "2026-09-01", "n is not a check")
        ms.state_set("next_prompt", "")
        for ans in ("later\n", "\n", ""):
            self.run_main(["--weekly-prompt"], ans)
            self.assertEqual(ms.state_get("next_prompt"), "", repr(ans))
        self.run_main(["--weekly-prompt"], "never\n")
        self.assertEqual(ms.state_get("check_updates"), "off")
        self.assertFalse(ms.should_prompt())

    def test_yes_runs_the_check(self):
        ms.state_set("hw_sig", "x")
        ms.state_set("last_checked", "2026-09-01")
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""):
            rc, out, _ = self.run_main(["--weekly-prompt"], "y\n")
        self.assertIn("Checking Hugging Face", out)
        self.assertEqual(ms.state_get("last_checked"), "2026-10-05")
        self.assertFalse(ms.should_prompt(), "right after a check, no prompt")


class TestUpdates(Base):
    def setUp(self):
        super().setUp()
        ms.state_set("installed_size_mb", 2374)
        ms.state_set("installed_repo", "ggml-org/gemma-3-4b-it-GGUF")
        ms.state_set("installed", "gemma-3-4b-it-Q4_K_M")
        ms.state_set("last_checked", "2026-09-01")

    def upgrades(self, hw=None):
        return ms.find_upgrades("2026-09-01", hw or self.hw())

    def test_finds_new_trusted_model(self):
        rows = self.upgrades()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["repo"], r["file"], r["size"], r["tps"], r["label"], r["downloads"], r["created"]),
                         ("ggml-org/NewModel-3B-GGUF", "NewModel-3B-Q4_K_M.gguf", 2000000000, 8,
                          "similar size, newer", 900, "2026-10-01"))

    def test_unknown_authors_skipped_by_default(self):
        repos = [r["repo"] for r in self.upgrades()]
        self.assertFalse(any("Hyped" in r or "Nobody" in r or "Private" in r or "Old" in r for r in repos))

    def test_include_all_still_filters_gated_unpopular_and_slow(self):
        with mock.patch.dict(os.environ, {"INCLUDE_ALL": "1", "MIN_DL": "1000"}):
            self.assertFalse(any("Hyped" in r["repo"] for r in self.upgrades()), "gated")
            self.assertFalse(any("Nobody" in r["repo"] for r in self.upgrades()), "download floor")
            self.hyped = "hf_model_big.json"
            self.assertFalse(any("Hyped" in r["repo"] for r in self.upgrades()), "3 t/s on this CPU")
            rows = self.upgrades(self.hw(16384, 8192, "nvidia", True, 8))
            hyped = [r for r in rows if "Hyped" in r["repo"]]
            self.assertEqual(len(hyped), 1)
            self.assertEqual(hyped[0]["label"], "bigger, more capable")

    def test_excluded_names_even_when_trusted(self):
        data = json.loads(fixture("hf_list.json"))
        data[0]["id"] = "bartowski/Foo-abliterated-GGUF"
        self.list_json = json.dumps(data)
        self.assertFalse(any("abliterated" in r["repo"] for r in self.upgrades()))

    def test_never_suggests_what_is_installed(self):
        ms.state_set("installed_repo", "ggml-org/NewModel-3B-GGUF")
        self.assertEqual(self.upgrades(), [])

    def test_queries_trusted_authors_and_trending(self):
        self.upgrades()
        joined = "\n".join(self.urls)
        for needle in ("author=ggml-org", "author=bartowski", "sort=trendingScore"):
            self.assertIn(needle, joined)
        for url in self.urls:
            self.assertTrue(url.startswith("https://huggingface.co/"), url)

    def test_check_updates_flow(self):
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""):
            rc, out, _ = self.run_main(["--check-updates", "--yes"])
        self.assertEqual(rc, 0)
        for needle in ("released since 2026-09-01", "NewModel-3B-GGUF", "a hint, not a quality score"):
            self.assertIn(needle, out)
        self.assertEqual(ms.state_get("last_checked"), "2026-10-05")
        self.assertEqual(ms.state_get("next_prompt"), "2026-10-12")
        self.assertFalse((self.tmp / "models").exists(), "default answer (n) downloads nothing")

    def test_offline_does_not_advance_last_checked(self):
        self.offline = True
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""):
            rc, out, _ = self.run_main(["--check-updates"])
        self.assertEqual(rc, 1)
        self.assertIn("No answer from huggingface.co", out)
        self.assertEqual(ms.state_get("last_checked"), "2026-09-01")

    def test_check_updates_says_network_when_the_proxy_refuses_the_tunnel(self):
        """A proxy that answers CONNECT with 403 is the network, not a gated model (urllib: URLError wrapping OSError)."""
        self.offline = True
        self.offline_exc = urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""):
            rc, out, _ = self.run_main(["--check-updates"])
        self.assertEqual(rc, 1)
        self.assertIn("No answer from huggingface.co (network, firewall or proxy: Tunnel connection failed: 403 Forbidden)", out)
        self.assertIn("If this computer blocks that site (firewall, proxy), models cannot be fetched; "
                      "try again on another network.", out)
        self.assertNotIn("private or gated", out)
        self.assertEqual(ms.state_get("last_checked"), "2026-09-01")

    def test_check_updates_when_the_site_itself_refuses_says_private_or_gated(self):
        self.offline = True
        self.offline_exc = urllib.error.HTTPError("https://huggingface.co/api/models?limit=1", 403, "no", {}, io.BytesIO(b""))
        self.addCleanup(self.offline_exc.close)
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""):
            rc, out, _ = self.run_main(["--check-updates"])
        self.assertEqual(rc, 1)
        self.assertIn("private or gated", out)
        self.assertNotIn("network, firewall or proxy", out)

    def test_nothing_new(self):
        self.list_json = "[]"
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""):
            rc, out, _ = self.run_main(["--check-updates"])
        self.assertIn("Nothing new fits", out)

    def test_hardware_change_is_noticed(self):
        ms.state_set("hw_sig", "1-0-none-0-4")
        ms.state_set("eff_bw", 9999)
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""):
            rc, out, _ = self.run_main(["--check-updates"])
        self.assertIn("hardware changed", out)
        self.assertEqual(ms.state_get("eff_bw"), "")

    def test_picking_a_candidate_downloads_and_tests_it(self):
        self.publish_any_sha256()

        fetched = []

        def write(url, part, size):
            fetched.append(url)
            part.parent.mkdir(parents=True, exist_ok=True)
            make_sparse_file(part, size)
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"}), mock.patch.object(hwmod, "run_cmd", return_value=""), \
                mock.patch.object(hub, "fetch_file", fake_fetch(write)), \
                mock.patch.object(bench, "run_bench", return_value=12) as speed_test:
            rc, out, err = self.run_main(["--check-updates"], "1\n")
        self.assertEqual(len(fetched), 1, "the fake fetch is the one that ran")
        self.assertEqual(speed_test.call_count, 1, "the fake speed test is the one that ran (bench.py looks it up)")
        self.assertIn("Generation speed: 12 t/s", out)
        self.assertTrue((self.tmp / "models" / "NewModel-3B-Q4_K_M.gguf").is_file())
        self.assertEqual(ms.state_get("installed"), "NewModel-3B-Q4_K_M")
        self.assertEqual(ms.state_get("installed_size_mb"), "1907")


class TestWeeklyCheckUsesTheSharedEngine(Base):
    """F1, F2, F16, F9: the weekly check and the catalog use the same fit and speed rules as discover."""

    def offered(self, repo, siblings, hw, total=None, arch="qwen3moe"):
        detail = {"id": repo, "gated": False, "private": False, "siblings": siblings,
                  "gguf": dict({"architecture": arch, "context_length": 32768}, **({"total": total} if total else {}))}
        with mock.patch.object(ms, "fetch_candidates", return_value=[(repo, 5000, 10, "2026-10-01")]), \
                mock.patch.object(hub, "http_json", return_value=detail):
            return ms.find_upgrades("2026-09-01", hw)

    def test_weekly_check_keeps_a_moe_model_that_discover_says_runs(self):
        """F1: a 30B-A3B file of 18.6 GB on a 32 GB CPU-only machine: only 3B parameters are read per token."""
        rows = self.offered("bartowski/Qwen3-30B-A3B-GGUF",
                            [{"rfilename": "Qwen3-30B-A3B-Q4_K_M.gguf", "size": 18_600_000_000}], self.hw(32768, cores=8))
        self.assertEqual([r["file"] for r in rows], ["Qwen3-30B-A3B-Q4_K_M.gguf"])
        self.assertGreaterEqual(rows[0]["tps"], 5)

    def test_weekly_check_sees_a_model_split_into_parts(self):
        """F2: a 2-part GGUF is one candidate; its size is the sum and every part is listed for the download."""
        parts = [{"rfilename": f"M-3B-Q4_K_M-0000{i}-of-00002.gguf", "size": 1_500_000_000} for i in (1, 2)]
        rows = self.offered("bartowski/M-3B-GGUF", parts, self.hw(16384), arch="llama")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["file"], rows[0]["size"]), ("M-3B-Q4_K_M-00001-of-00002.gguf", 3_000_000_000))
        self.assertEqual([f for f, _ in rows[0]["files"]], [p["rfilename"] for p in parts])

    def test_weekly_check_offers_an_unsloth_dynamic_file_when_it_is_the_only_4bit(self):
        """F16: a repo with only UD files is not skipped: the quantization list knows the names."""
        rows = self.offered("unsloth/M-3B-GGUF", [{"rfilename": "M-3B-UD-Q4_K_XL.gguf", "size": 2_000_000_000}],
                            self.hw(16384), arch="llama")
        self.assertEqual([r["file"] for r in rows], ["M-3B-UD-Q4_K_XL.gguf"])

    def test_q4_k_m_stays_the_default_and_the_unsloth_file_is_the_alternative(self):
        """Decision: when both fit, Q4_K_M is picked and the UD file is listed as an alternative."""
        rows = self.offered("unsloth/M-3B-GGUF", [{"rfilename": "M-3B-UD-Q4_K_XL.gguf", "size": 2_100_000_000},
                                                   {"rfilename": "M-3B-Q4_K_M.gguf", "size": 2_000_000_000}],
                            self.hw(16384), arch="llama")
        self.assertEqual(rows[0]["file"], "M-3B-Q4_K_M.gguf")
        self.assertEqual([a["file"] for a in rows[0]["alternatives"]], ["M-3B-UD-Q4_K_XL.gguf"])

    def test_catalog_verdicts_for_dense_models_do_not_move(self):
        """F9 (safety net): the label (smooth / usable / slow / no) of every catalog model on four reference machines.
        Recorded from the code before the shared engine; if the engine ever changes one on purpose, change it here
        with the reason."""
        machines = {"cpu8": self.hw(8192, cores=4), "cpu16": self.hw(16384, cores=8),
                    "nv12": self.hw(32768, 12288, "nvidia", True, 8), "mac16": self.hw(16384, 0, "apple", True, 8)}
        s, u, w, n = "smooth", "usable", "slow", "no"
        expected = {   # catalog order: 1b, 1b, 1.7B, coder-1.5b, 3B, Phi, gemma-4b, Qwen3-4B, coder-3b, coder-7B, 12b, 8B-Q8, 14B
            "cpu8": [s, s, u, u, u, u, u, u, w, n, n, n, n],
            "cpu16": [s, s, u, u, u, u, u, u, w, w, n, n, n],
            "nv12": [s] * 13,
            "mac16": [s, s, s, s, s, s, s, s, s, s, u, u, u],
        }
        with mock.patch.dict(os.environ, {"CATALOG": str(FIX / "catalog_13.catalog")}):   # the 13 models
            catalog = ms.load_catalog()
        self.assertEqual(len(catalog), 13)
        for key, hw in machines.items():
            got = [(ms.recommend("any", hw, [m]) or [{"verdict": n}])[0]["verdict"] for m in catalog]
            self.assertEqual(got, expected[key], key)


class TestDownload(Base):
    def setUp(self):
        super().setUp()
        self.publish_any_sha256()

    def test_success_path_and_url(self):
        calls = []

        def write(url, part, size):
            calls.append(url)
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"x" * size)
        with mock.patch.object(hub, "fetch_file", fake_fetch(write)), contextlib.redirect_stderr(io.StringIO()):
            path, error = download_one("org/repo-GGUF", "m-Q4_K_M.gguf", 1000)
        self.assertEqual((path, error), (self.tmp / "models" / "m-Q4_K_M.gguf", ""))
        self.assertEqual(calls, ["https://huggingface.co/org/repo-GGUF/resolve/main/m-Q4_K_M.gguf"])
        self.assertFalse(Path(str(path) + ".part").exists())

    def test_size_mismatch_keeps_part_for_resume(self):
        def write(url, part, size):
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"x" * 900)
        buf = io.StringIO()
        with mock.patch.object(hub, "fetch_file", fake_fetch(write)), contextlib.redirect_stderr(buf):
            self.assertEqual(download_one("o/r", "m.gguf", 1000), (None, "size"))
        self.assertIn("does not match", buf.getvalue())
        self.assertFalse((self.tmp / "models" / "m.gguf").exists())
        self.assertTrue((self.tmp / "models" / "m.gguf.part").exists())

    def test_low_disk_space_stops_before_downloading(self):
        called = []
        buf = io.StringIO()
        with mock.patch.object(hub, "fetch_file", lambda *a: called.append(a)), \
                mock.patch.object(downloads.shutil, "disk_usage", return_value=mock.Mock(free=100)) as usage, \
                contextlib.redirect_stderr(buf):
            self.assertEqual(download_one("o/r", "big.gguf", 5_000_000_000), (None, "disk"))
        usage.assert_called()
        self.assertIn("Not enough free disk space", buf.getvalue())
        self.assertEqual(called, [])

    def test_network_failure(self):
        buf = io.StringIO()
        with mock.patch.object(hub, "fetch_file", side_effect=urllib.error.URLError("down")) as fetch, \
                contextlib.redirect_stderr(buf):
            self.assertEqual(download_one("o/r", "m.gguf", 10), (None, "network"))
        fetch.assert_called_once()
        self.assertIn("Download failed", buf.getvalue())

    def test_names_that_are_not_plain_hugging_face_names_are_refused(self):
        """Security: repo and file names come from Hugging Face (later, maybe from MCP tools). Path tricks and shell
        characters are refused before anything is written or fetched."""
        called = []
        bad = (("o/r", "../../evil.gguf"), ('o/r"; rm -rf ~; "', "m.gguf"), ("o/r", "m$(id).gguf"),
               ("a\\..\\..\\x", "m.gguf"), ("o/r", "C:/x.gguf"), ("o", "m.gguf"), ("o/r", "/abs.gguf"), ("o/..", "m.gguf"))
        for repo, file in bad:
            with mock.patch.object(hub, "fetch_file", lambda *a: called.append(a)), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(download_one(repo, file, 10), (None, "name"), (repo, file))
            self.assertFalse(ms.hf_name_ok(repo, file), (repo, file))
        self.assertEqual(called, [])
        self.assertFalse((self.tmp / "evil.gguf").exists())
        for repo, file in (("org/repo-GGUF", "m-Q4_K_M.gguf"), ("unsloth/Qwen3.5-9B-GGUF", "Q4_K_M/x-00001-of-00002.gguf")):
            self.assertTrue(ms.hf_name_ok(repo, file), (repo, file))

    def test_downloads_follow_redirects_only_over_https(self):
        self.assertTrue(ms.redirect_ok("https://cas-bridge.xethub.hf.co/x"))
        for bad in ("http://cdn-lfs.hf.co/x", "ftp://example.org/y", "file:///etc/passwd"):
            self.assertFalse(ms.redirect_ok(bad), bad)


class TestChecksum(Base):
    """Downloads are checked against the SHA-256 Hugging Face publishes (GET /api/models/REPO?blobs=true ->
    siblings[].lfs.sha256, the key huggingface_hub's own client reads), not only by size."""

    DATA = b"x" * 1000

    def blobs(self, sha="match", fail=False):
        good = hashlib.sha256(self.DATA).hexdigest()
        lfs = {"sha256": good if sha == "match" else sha, "size": len(self.DATA), "pointerSize": 134}
        sibling = {"rfilename": "m-Q4_K_M.gguf", "size": len(self.DATA)}
        if sha is not None:
            sibling["lfs"] = lfs
        doc = {"id": "org/repo-GGUF", "siblings": [{"rfilename": "README.md", "size": 10}, sibling]}
        seen = []

        def http_get(url, timeout=25):
            seen.append(url)
            if fail:
                raise urllib.error.URLError("offline")
            return json.dumps(doc)
        p = mock.patch.object(hub, "http_get", http_get)
        p.start()
        self.addCleanup(p.stop)
        return seen

    def download(self, data=DATA):
        def write(url, part, size):
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(data)
        err = io.StringIO()
        with mock.patch.object(hub, "fetch_file", fake_fetch(write, digest=None)), contextlib.redirect_stderr(err):
            path, error = download_one("org/repo-GGUF", "m-Q4_K_M.gguf", len(self.DATA))
        return path, error, err.getvalue()

    def test_a_matching_checksum_is_said_and_the_file_is_kept(self):
        seen = self.blobs()
        path, error, err = self.download()
        self.assertEqual((path, error), (self.tmp / "models" / "m-Q4_K_M.gguf", ""))
        self.assertIn("SHA-256 matches", err)
        self.assertIn("https://huggingface.co/api/models/org/repo-GGUF?blobs=true", seen)

    def test_a_wrong_checksum_keeps_nothing_and_the_next_try_starts_over(self):
        self.blobs()
        path, error, err = self.download(b"y" * 1000)          # right size, wrong bytes
        self.assertIsNone(path)
        self.assertIn("SHA-256", err)
        self.assertIn("does not match", err)
        self.assertEqual(error, "checksum")
        self.assertFalse((self.tmp / "models" / "m-Q4_K_M.gguf").exists())
        part = self.tmp / "models" / "m-Q4_K_M.gguf.part"
        self.assertEqual(part.stat().st_size if part.exists() else 0, 0, "a bad file is not resumed")

    def test_other_failures_are_named_too(self):
        self.blobs()

        def write(url, part, size):
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"x" * 10)
        with mock.patch.object(hub, "fetch_file", fake_fetch(write)), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(download_one("org/repo-GGUF", "m-Q4_K_M.gguf", 1000), (None, "size"))


class TestPublishedChecksumIsRequired(Base):
    """A file is downloaded only when Hugging Face publishes its SHA-256 (every part of a split model has its own).
    The check runs before anything is written to models/, so a refused file leaves nothing behind."""

    DATA = b"x" * 1000

    def sha(self):
        return hashlib.sha256(self.DATA).hexdigest()

    def hub(self, shards, fail=False):
        """The Hub's reply for org/repo-GGUF. shards: {file name: its SHA-256, or None when none is published}."""
        siblings = []
        for name, digest in shards.items():
            entry = {"rfilename": name, "size": len(self.DATA)}
            if digest is not None:
                entry["lfs"] = {"sha256": digest, "size": len(self.DATA), "pointerSize": 134}
            siblings.append(entry)
        doc = json.dumps({"id": "org/repo-GGUF", "siblings": siblings})

        def http_get(url, timeout=25):
            if fail:                                    # True: no answer; an exception: that is what the request raises
                raise fail if isinstance(fail, BaseException) else urllib.error.URLError("offline")
            return doc
        p = mock.patch.object(hub, "http_get", http_get)
        p.start()
        self.addCleanup(p.stop)

    def fetches(self):
        """Every byte download the code starts is recorded here; a refused file must not reach it."""
        calls = []

        def write(url, part, size):
            calls.append(url)
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(self.DATA)
        p = mock.patch.object(hub, "fetch_file", fake_fetch(write, digest=None))
        p.start()
        self.addCleanup(p.stop)
        return calls

    def run_download(self, file="m-Q4_K_M.gguf"):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            path, error = download_one("org/repo-GGUF", file, len(self.DATA))
        return path, error, err.getvalue()

    def written(self):
        folder = self.tmp / "models"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def test_a_file_without_a_published_sha256_is_not_downloaded(self):                    # S1
        self.hub({"m-Q4_K_M.gguf": None})
        calls = self.fetches()
        path, error, err = self.run_download()
        self.assertIsNone(path)
        self.assertEqual(error, "no-checksum")
        self.assertIn("SHA-256", err)
        self.assertEqual(calls, [], "not even a partial download")
        self.assertEqual(self.written(), [], "nothing is written to models/")

    def test_when_the_checksum_cannot_be_fetched_the_download_does_not_start(self):         # S2
        self.hub({"m-Q4_K_M.gguf": self.sha()}, fail=True)
        calls = self.fetches()
        path, error, err = self.run_download()
        self.assertIsNone(path)
        self.assertEqual(error, "hub-unreachable", "not the same as 'no checksum published'")
        self.assertIn("could not fetch the checksum for m-Q4_K_M.gguf from Hugging Face. No answer from huggingface.co", err)
        self.assertEqual(calls, [], "no fallback to checking the size alone")
        self.assertEqual(self.written(), [])
        self.assertIsNone(ms.published_hashes("org/repo-GGUF"), "no answer is None, not 'no hashes'")
        self.assertIsNone(ms.files_without_checksum("org/repo-GGUF", ["m-Q4_K_M.gguf"]))

    def test_the_wizard_download_behind_a_proxy_that_refuses_the_connection_names_the_proxy(self):
        """The new user's real failure: the CONNECT is answered 403, urllib raises URLError(OSError('Tunnel ...'))."""
        self.hub({"m-Q4_K_M.gguf": self.sha()},
                 fail=urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden")))
        calls = self.fetches()
        path, error, err = self.run_download()
        self.assertEqual((path, error), (None, "hub-unreachable"))
        self.assertIn("network, firewall or proxy: Tunnel connection failed: 403 Forbidden", err)
        self.assertNotIn("gated", err)
        self.assertNotIn("Try again later", err)
        self.assertEqual(calls, [])

    def test_an_answer_with_no_checksum_is_still_no_checksum(self):                         # review 11b
        self.hub({"m-Q4_K_M.gguf": None})
        self.assertEqual(ms.published_hashes("org/repo-GGUF"), {})

    def test_a_split_model_with_an_unchecked_last_part_downloads_nothing_from_check_updates(self):   # review 3
        parts = [f"m-Q4_K_M-0000{i}-of-00003.gguf" for i in (1, 2, 3)]
        self.hub({parts[0]: self.sha(), parts[1]: self.sha(), parts[2]: None})
        calls = self.fetches()
        row = {"repo": "org/repo-GGUF", "file": parts[0], "size": 3000, "files": [(p, 1000) for p in parts],
               "tps": 10, "label": "x", "downloads": 1, "likes": 1, "created": "2026-10-01"}
        with mock.patch.object(ms, "find_upgrades", return_value=[row]), mock.patch.object(ms, "ask", return_value="1"), \
                mock.patch.object(ms, "check_model_speed") as speed, mock.patch.object(ms, "detect_hw", return_value=self.hw()):
            rc = ms.check_updates()
        self.assertEqual(rc, 1)
        self.assertEqual(calls, [])
        self.assertEqual(self.written(), [], "part 3 has no checksum: nothing at all is written")
        speed.assert_not_called()

    def test_every_part_of_a_split_model_needs_its_own_sha256(self):                       # S3
        first, second = "m-Q4_K_M-00001-of-00002.gguf", "m-Q4_K_M-00002-of-00002.gguf"
        self.hub({first: self.sha(), second: None})
        self.assertEqual(ms.files_without_checksum("org/repo-GGUF", [first, second]), [second])
        calls = self.fetches()
        path, error, _ = self.run_download(second)
        self.assertIsNone(path)
        self.assertEqual(error, "no-checksum")
        self.assertEqual(calls, [])
        self.assertEqual(self.written(), [])

    def test_a_wrong_checksum_still_empties_the_part_file(self):                           # S4 (kept behaviour)
        self.hub({"m-Q4_K_M.gguf": hashlib.sha256(b"another file").hexdigest()})
        calls = self.fetches()
        path, error, _ = self.run_download()
        self.assertIsNone(path)
        self.assertEqual(error, "checksum")
        self.assertEqual(len(calls), 1, "the file was fetched, and then refused")
        part = self.tmp / "models" / "m-Q4_K_M.gguf.part"
        self.assertEqual(part.stat().st_size, 0)

    def test_files_already_in_models_still_run(self):                                     # S6 (kept behaviour)
        self.hub({"m-Q4_K_M.gguf": None})                  # nothing published, but the file is already here
        folder = ms.models_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "m-Q4_K_M.gguf").write_bytes(self.DATA)
        calls = self.fetches()
        path, have = downloads.local_path("org/repo-GGUF", "m-Q4_K_M.gguf", len(self.DATA))
        self.assertTrue(have)
        self.assertEqual(path, folder / "m-Q4_K_M.gguf")
        self.assertEqual(calls, [], "an installed file is not downloaded again")
        self.assertEqual(download_one("org/repo-GGUF", "m-Q4_K_M.gguf", len(self.DATA)), (path, ""),
                         "and a run over it is a success that asks the Hub nothing")


class TestInstallFlows(Base):
    """check_updates, install_discovered and pick_and_install all download through downloads.run: a part that is
    already in models/ is fetched no second time, and a terminal install writes the dl_* state the setup page shows."""

    REPO = "org/repo-GGUF"

    def setUp(self):
        super().setUp()
        self.parts = [f"m-Q4_K_M-0000{i}-of-00003.gguf" for i in (1, 2, 3)]
        self.data = {p: bytes([65 + i]) * 1000 for i, p in enumerate(self.parts)}
        self.published = {p: hashlib.sha256(d).hexdigest() for p, d in self.data.items()}
        self.lookups, self.fetched, self.speed_saw = [], [], []

        def http_get(url, timeout=25, limit=None):
            self.lookups.append(url)
            return json.dumps({"id": self.REPO, "siblings": [
                {"rfilename": p, "size": 1000, **({"lfs": {"sha256": s, "size": 1000}} if s else {})}
                for p, s in self.published.items()]})

        def write(url, part, size):
            name = url.rsplit("/", 1)[-1]
            self.fetched.append(name)
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(self.data[name])

        def speed(path, size, hw):
            self.speed_saw.append((Path(path), state.get("dl_state"), state.get("dl_active")))
            return 0
        for module, target, value in ((hub, "http_get", http_get), (hub, "fetch_file", fake_fetch(write, digest=None)),
                                      (ms, "check_model_speed", speed), (ms, "ask", lambda *a, **k: "1"),
                                      (ms, "detect_hw", lambda: self.hw())):
            p = mock.patch.object(module, target, value)
            p.start()
            self.addCleanup(p.stop)

    def row(self):
        return {"repo": self.REPO, "file": self.parts[0], "name": "m-Q4_K_M", "size": 3000,
                "files": [(p, 1000) for p in self.parts], "tps": 10, "label": "x", "downloads": 1, "likes": 1,
                "created": "2026-10-01"}

    def single(self, i=0):
        """A one-file row, the shape pick_and_install takes from the catalog."""
        return dict(self.row(), file=self.parts[i], size=1000, files=None)

    def have(self, name):
        d = self.tmp / "models"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(self.data[name])
        (d / f"{name}.source").write_text(self.REPO, encoding="utf-8")

    def written(self):
        folder = self.tmp / "models"
        return sorted(p.name for p in folder.iterdir() if not p.name.endswith(".source")) if folder.exists() else []

    def check_updates(self):
        err = io.StringIO()
        with mock.patch.object(ms, "find_upgrades", return_value=[self.row()]), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            return ms.check_updates(), err.getvalue()

    def install_discovered(self):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            return ms.install_discovered([self.row()], ms.Hw(ram_mb=16384, cores=8)), err.getvalue()

    def pick_and_install(self, row=None):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            return ms.pick_and_install([row or self.single()], ms.Hw(ram_mb=16384, cores=8)), err.getvalue()

    def test_no_terminal_install_starts_while_a_comparison_runs(self):
        """Each of them ends with a speed test that loads the model beside the comparison's one."""
        for label, flow in (("check_updates", self.check_updates), ("install_discovered", self.install_discovered),
                            ("pick_and_install", self.pick_and_install)):
            with self.subTest(label):
                self.speed_saw.clear()
                self.fetched.clear()
                shutil.rmtree(self.tmp / "models", ignore_errors=True)
                out = io.StringIO()
                with running_comparison(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch.object(ms, "find_upgrades", return_value=[self.row()]):
                    rc = {"check_updates": ms.check_updates,
                          "install_discovered": lambda: ms.install_discovered([self.row()], self.hw()),
                          "pick_and_install": lambda: ms.pick_and_install([self.single()], self.hw())}[label]()
                self.assertEqual((rc, self.fetched, self.speed_saw), (1, [], []))
                self.assertIn("A model comparison or a blind test is running.", out.getvalue())
                self.assertEqual(flow()[0], 0, "it works when the comparison has ended")

    def test_check_updates_does_not_fetch_a_part_that_is_already_here(self):
        """Bug: check_updates downloaded every part of a split model, present ones included (install_discovered and the
        radar skipped them)."""
        self.have(self.parts[0])
        (rc, _) = self.check_updates()
        self.assertEqual(rc, 0)
        self.assertEqual(self.fetched, self.parts[1:], "part 1 was in models/ and is not fetched again")
        self.assertEqual(self.written(), self.parts)
        self.assertEqual(self.speed_saw[0][0], self.tmp / "models" / self.parts[0], "the speed test gets part 1")
        self.assertEqual(ms.state_get("installed"), "m-Q4_K_M-00001-of-00003")

    def test_every_flow_asks_the_hub_for_checksums_once_per_job(self):
        for flow in (self.check_updates, self.install_discovered):
            self.lookups.clear()
            self.fetched.clear()
            shutil.rmtree(self.tmp / "models", ignore_errors=True)
            self.assertEqual(flow()[0], 0)
            self.assertEqual(len(self.fetched), 3)
            self.assertEqual(len([u for u in self.lookups if "blobs=true" in u]), 1, flow.__name__)

    def test_a_terminal_install_writes_the_state_the_setup_page_shows(self):
        flows = (("check_updates", self.check_updates, "m-Q4_K_M-00001-of-00003"),
                 ("install_discovered", self.install_discovered, "m-Q4_K_M"),
                 ("pick_and_install", self.pick_and_install, "m-Q4_K_M"))
        for label, flow, title in flows:
            with self.subTest(label):
                shutil.rmtree(self.tmp / "models", ignore_errors=True)
                self.speed_saw.clear()
                state.update({"dl_state": "", "dl_active": "", "dl_title": "", "dl_repo": "", "dl_done": "", "dl_total": ""})
                rc, _ = flow()
                self.assertEqual(rc, 0)
                self.assertEqual(self.speed_saw[0][1:], ("testing", "0"), "while it is speed-tested the page sees `testing`")
                st = state.all()
                self.assertTrue(st.get("dl_job"))
                self.assertEqual(st.get("dl_bench"), "ok")
                self.assertEqual((st["dl_state"], st["dl_active"], st["dl_title"], st["dl_repo"]),
                                 ("done", "0", title, self.REPO))
                self.assertEqual(int(st["dl_total"]), int(st["dl_done"]))

    def test_a_refused_terminal_install_leaves_state_error_and_says_why(self):
        self.published[self.parts[2]] = None
        for label, flow in (("check_updates", self.check_updates), ("install_discovered", self.install_discovered),
                            ("pick_and_install", lambda: self.pick_and_install(self.single(2)))):
            with self.subTest(label):
                rc, err = flow()
                self.assertEqual(rc, 1)
                self.assertEqual(self.fetched, [], "part 3 has no checksum: nothing is fetched, not even part 1")
                self.assertEqual(self.written(), [])
                self.assertEqual((state.get("dl_state"), state.get("dl_active")), ("error", "0"))
                self.assertIn(f"Hugging Face publishes no SHA-256 checksum for {self.parts[2]}, ", err)
                self.assertEqual(self.speed_saw, [])

    def test_the_two_wordings_of_a_refusal_are_the_ones_each_flow_always_used(self):
        """A model's flows (check_updates, install_discovered) said "so it cannot be checked"; the single-file flow
        (pick_and_install) named the file: "so the file cannot be checked"."""
        self.published[self.parts[2]] = None
        _, err = self.check_updates()
        self.assertIn("so it cannot be checked. Nothing was written to models/.", err)
        _, err = self.pick_and_install(self.single(2))
        self.assertIn("so the file cannot be checked. Nothing was written to models/.", err)

    def test_a_file_already_in_models_is_not_a_download_and_writes_no_download_state(self):
        self.have(self.parts[0])
        state.update({"dl_state": ""})
        rc, err = self.pick_and_install()
        self.assertEqual(rc, 0)
        self.assertEqual((self.fetched, self.lookups), ([], []))
        self.assertEqual(state.get("dl_state"), "", "nothing was downloaded, so the page is told nothing")
        self.assertEqual(ms.state_get("installed"), "m-Q4_K_M")

    def test_install_discovered_writes_no_part_when_one_part_has_no_checksum(self):
        """--discover checks every part's published SHA-256 before the first byte, like the other download paths."""
        self.published[self.parts[1]] = None
        rc, err = self.install_discovered()
        self.assertEqual(rc, 1)
        self.assertEqual(self.fetched, [])
        self.assertIn(f"no SHA-256 checksum for {self.parts[1]}", err)
        self.assertEqual(self.written(), [])

    def test_install_discovered_downloads_when_only_the_other_repos_file_exists(self):
        d = ms.models_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "model.gguf").write_bytes(b"x")
        (d / "model.gguf.source").write_text("o/a", encoding="utf-8")
        self.publish_any_sha256()                       # install_discovered checks every part's checksum first
        row = {"repo": "o/b", "name": "model", "size": 10, "files": [("model.gguf", 10)]}
        calls = []

        def part(repo, f, size, expected, on_progress=None, *, prefix=0):
            self.assertEqual(prefix, 1, "the other repository's file keeps its plain name")
            calls.append((repo, f))
            return ms.models_dir() / "x.gguf"
        with mock.patch.object(downloads, "download_part", part), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ms.install_discovered([row], ms.Hw(ram_mb=16384, cores=8)), 0)
        self.assertEqual(calls, [("o/b", "model.gguf")])


class TestProfiles(Base):
    """Settings remembered per model (the setup page saves them when a chat starts); the serve scripts ask for them
    with --profile-args, which re-checks them against the llama-server found now (rule 3)."""
    HELP = (HERE / "fixtures" / "llama_server_help.txt").read_text(encoding="utf-8")
    B12810 = (HERE / "fixtures" / "llama_server_help_b12810.txt").read_text(encoding="utf-8")

    def args(self, name, help_text=None):
        with mock.patch.object(ms, "find_llama_server", return_value="/x/llama-server"), \
                mock.patch.object(ms, "run_cmd", return_value=self.HELP if help_text is None else help_text), \
                mock.patch.object(ms, "detect_hw", return_value=self.hw()):
            return ms.profile_args(name)

    def test_save_and_load(self):
        self.assertIsNone(ms.load_profile("m.gguf"))
        ms.save_profile("m.gguf", "long", 6000)
        ms.save_profile("other.gguf", "short", None)
        self.assertEqual(ms.load_profile("m.gguf"), {"preset": "long", "ctx": 6000, "spec": False, "think": "default"})
        self.assertEqual(ms.load_profile("other.gguf"), {"preset": "short", "ctx": None, "spec": False, "think": "default"})

    def test_the_extras_are_remembered_as_ids_and_old_records_still_load(self):
        ms.save_profile("m.gguf", "long", 6000, spec=True, think="short")
        self.assertEqual(ms.load_profile("m.gguf"), {"preset": "long", "ctx": 6000, "spec": True, "think": "short"})
        self.assertNotIn("--spec-type", ms.state_get("chat_profiles"), "ids are stored, never flags")
        ms.state_set("chat_profiles", '{"old.gguf": {"preset": "short", "ctx": null}, '
                                      '"bad.gguf": {"preset": "short", "ctx": null, "spec": "yes", "think": "--evil"}}')
        self.assertEqual(ms.load_profile("old.gguf"), {"preset": "short", "ctx": None, "spec": False, "think": "default"})
        self.assertEqual(ms.load_profile("bad.gguf"), {"preset": "short", "ctx": None, "spec": False, "think": "default"})

    def test_profile_args_include_the_extras_this_llama_server_lists(self):
        ms.save_profile("m.gguf", "short", None, spec=True, think="off")
        self.assertEqual(self.args("m.gguf"), ["-c", "4096", "--spec-type", "ngram-mod", "--reasoning-budget", "0"])
        self.assertEqual(self.args("m.gguf", help_text=self.B12810),
                         ["-c", "4096", "--spec-type", "ngram-mod", "--reasoning-budget", "0"])

    def test_a_remembered_extra_this_build_lacks_is_dropped_and_the_rest_kept(self):
        """A build without ngram-mod (or without --reasoning-budget) must not get a flag it would refuse (rule 3),
        and one missing extra must not throw away the context settings."""
        ms.save_profile("m.gguf", "long", 6000, spec=True, think="short")
        no_ngram = self.B12810.replace("ngram-simple,ngram-map-k,ngram-map-k4v,ngram-mod,ngram-cache", "ngram-simple,ngram-cache")
        self.assertNotEqual(no_ngram, self.B12810)
        self.assertEqual(self.args("m.gguf", help_text=no_ngram),
                         ["-c", "6000", "-ctk", "q8_0", "--reasoning-budget", "1024"])
        old = "\n".join(line for line in self.HELP.splitlines() if "--spec-type" not in line and "--reasoning-budget" not in line)
        self.assertEqual(self.args("m.gguf", help_text=old), ["-c", "6000", "-ctk", "q8_0"])

    def test_profile_args_are_the_presets_flags_for_this_llama_server(self):
        ms.save_profile("m.gguf", "long", 6000)
        self.assertEqual(self.args("m.gguf"), ["-c", "6000", "-ctk", "q8_0"])
        self.assertEqual(self.args("unknown.gguf"), [])
        self.assertEqual(self.args("m.gguf", help_text="--port PORT   port\n"), [], "an old build: nothing it would refuse")

    def test_a_broken_record_is_ignored(self):
        ms.state_set("chat_profiles", "{not json")
        self.assertIsNone(ms.load_profile("m.gguf"))
        ms.state_set("chat_profiles", '{"m.gguf": {"preset": "rm -rf", "ctx": "9"}}')
        self.assertEqual(self.args("m.gguf"), [])

    def test_command_line_prints_one_argument_per_line(self):
        ms.save_profile("m.gguf", "short", None)
        with mock.patch.object(ms, "find_llama_server", return_value="/x/llama-server"), \
                mock.patch.object(ms, "run_cmd", return_value=self.HELP), \
                mock.patch.object(ms, "detect_hw", return_value=self.hw()):
            rc, out, _ = self.run_main(["--profile-args", "m.gguf"])
        self.assertEqual((rc, out), (0, "-c\n4096\n"))


class TestCheckExtraArgs(Base):
    """serve does not judge EXTRA_ARGS themselves: it asks `model_setup.py --check-extra-args`, which
    applies chat_server.unsafe_extra to the EXTRA_ARGS of the environment. Accepted flags come back one per line,
    exactly the tokens that were checked (the launcher runs those and nothing else); a refusal is the reason on stderr,
    nothing on stdout, exit status 2."""

    def check(self, **env):
        with mock.patch.dict(os.environ, {"EXTRA_ARGS": "", "LP_ALLOW_LAN": "", "LP_ALLOW_ANY_ARGS": "", **env}):
            return self.run_main(["--check-extra-args"])

    def test_accepted_flags_are_printed_one_per_line_as_checked(self):
        self.assertEqual(self.check(EXTRA_ARGS="-t 4  --temp\t0.7 -ot .*=CPU"), (0, "-t\n4\n--temp\n0.7\n-ot\n.*=CPU\n", ""))
        self.assertEqual(self.check(), (0, "", ""), "nothing given is fine")

    def test_a_refusal_is_the_reason_on_stderr_and_status_2_with_nothing_to_run(self):
        for extra, env, words in (("-t 4 -hf org/model", {}, "download a model by itself"),
                                  ("--host 0.0.0.0", {}, "LP_ALLOW_LAN=1"), ("--path /tmp", {}, "LP_ALLOW_ANY_ARGS=1")):
            with self.subTest(extra=extra):
                rc, out, err = self.check(EXTRA_ARGS=extra, **env)
                self.assertEqual((rc, out), (2, ""))
                self.assertIn("EXTRA_ARGS contains" if "--host" not in extra else "EXTRA_ARGS asks", err)
                self.assertIn(words, err)

    def test_the_two_switches_are_read_from_the_environment(self):
        self.assertEqual(self.check(EXTRA_ARGS="--host 0.0.0.0", LP_ALLOW_LAN="1")[:2], (0, "--host\n0.0.0.0\n"))
        self.assertEqual(self.check(EXTRA_ARGS="--path /tmp", LP_ALLOW_ANY_ARGS="1")[:2], (0, "--path\n/tmp\n"))
        self.assertEqual(self.check(EXTRA_ARGS="-hf x", LP_ALLOW_ANY_ARGS="1", LP_ALLOW_LAN="1")[0], 2, "downloads stay refused")


class TestCli(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"LP_RAM_MB": "16384"})
        p.start()
        self.addCleanup(p.stop)
        for module, target, kw in ((hwmod, "run_cmd", {"return_value": ""}), (bench, "run_bench", {"return_value": 12}),
                                   (hwmod, "find_llama_server", {"return_value": ""}),
                                   (ms, "find_llama_server", {"return_value": ""}),
                                   (bench, "find_llama_server", {"return_value": ""})):
            q = mock.patch.object(module, target, **kw)
            q.start()
            self.addCleanup(q.stop)
        self.fetches = []
        # Catalog downloads are checked against the catalog's own hash, so the fake file "has" it; the Hub is out of reach.
        q = mock.patch.object(hub, "published_hashes", lambda repo: None)
        q.start()
        self.addCleanup(q.stop)
        pins = {m["file"]: m["sha256"] for m in ms.load_catalog()}

        def write(url, part, size):
            self.fetches.append(url)
            part.parent.mkdir(parents=True, exist_ok=True)
            make_sparse_file(part, size)

        def fetch(url, part, size, on_progress=None, free_bytes=None):
            write(url, part, size)
            return pins[url.rsplit("/", 1)[-1]]
        q = mock.patch.object(hub, "fetch_file", fetch)
        q.start()
        self.addCleanup(q.stop)

    def test_list_only(self):
        rc, out, _ = self.run_main(["--list", "--use", "chat"])
        self.assertEqual(rc, 0)
        self.assertIn("Recommended for you", out)
        self.assertEqual(self.fetches, [])
        self.assertTrue(Path(os.environ["STATE_FILE"]).exists(), "hardware profile saved")

    def test_without_llama_server_the_wizard_points_at_the_setup_pages_install_button(self):
        """There is no 'README step 1': the way to install llama.cpp is the setup page, started by the OS's own
        launcher. Same sentence in both OS spellings; the system is pinned, never read from the host."""
        for system, launcher in (("Linux", "./launchpad.sh"), ("Darwin", "./launchpad.sh"),
                                 ("Windows", "launchpad.bat")):
            with self.subTest(system=system), mock.patch.object(term, "platform", mock.Mock(system=lambda: system)):
                rc, out, _ = self.run_main(["--list", "--use", "chat"])
            self.assertEqual(rc, 0)
            self.assertIn("llama-server was not found", out)
            self.assertIn(f"run {launcher} (it offers an Install llama.cpp button when it can install it here)", out)
            self.assertIn("The setup page installs llama.cpp where it can, or shows the steps", out)
            self.assertNotIn("README step", out)

    def test_full_wizard_then_rerun(self):
        rc, out, err = self.run_main(["--yes", "--use", "chat"])
        self.assertEqual(rc, 0)
        for needle in ("Your system: 16 GB RAM", "Qwen3-4B-Q4_K_M", "Generation speed: 12 t/s", "launchpad.", " serve"):
            self.assertIn(needle, out)
        self.assertIn("Downloading Qwen3-4B-Q4_K_M.gguf", err)
        self.assertTrue((self.tmp / "models" / "Qwen3-4B-Q4_K_M.gguf").is_file())
        state = Path(os.environ["STATE_FILE"]).read_text(encoding="utf-8")
        for needle in ("installed=Qwen3-4B-Q4_K_M", "measured_tps=12", "last_checked=2026-10-05", "use=chat"):
            self.assertIn(needle, state)
        self.assertNotIn(str(Path.home()), state)
        self.assertEqual(len(self.fetches), 1)
        rc, out, _ = self.run_main(["--yes", "--use", "chat"])
        self.assertIn("already in", out)
        self.assertEqual(len(self.fetches), 1, "second run does not download again")

    def test_wizard_interactive_choices(self):
        rc, out, err = self.run_main([], "3\n1\n")          # use = coding, first pick
        self.assertEqual(rc, 0)
        self.assertEqual(ms.state_get("use"), "coding")
        # Qwen3-4B carries the coding tag and runs usably here, so it outranks the slow 7B coder
        self.assertEqual(ms.state_get("installed"), "Qwen3-4B-Q4_K_M")

    def test_invalid_choice_and_skip(self):
        rc, out, _ = self.run_main(["--use", "chat"], "99\n")
        self.assertEqual(rc, 1)
        rc, out, _ = self.run_main(["--use", "chat"], "n\n")
        self.assertIn("Skipped", out)
        self.assertEqual(self.fetches, [])

    def test_test_command(self):
        model = self.tmp / "models" / "Qwen3-4B-Q4_K_M.gguf"
        model.parent.mkdir()
        model.write_bytes(b"x" * 1000)
        ms.state_set("installed", "Qwen3-4B-Q4_K_M")
        rc, out, _ = self.run_main(["--test"])
        self.assertEqual(rc, 0)
        self.assertIn("Testing Qwen3-4B-Q4_K_M.gguf", out)
        with mock.patch.object(bench, "run_bench", return_value=None):
            self.assertEqual(self.run_main(["--test", str(model)])[0], 1)
        model.unlink()
        rc, out, _ = self.run_main(["--test"])
        self.assertEqual(rc, 1)
        self.assertIn("No model to test", out)

    def test_tiny_machine_and_unreadable_ram(self):
        with mock.patch.dict(os.environ, {"LP_RAM_MB": "1024"}):
            rc, out, _ = self.run_main(["--yes", "--use", "chat"])
        self.assertEqual(rc, 1)
        self.assertIn("No catalog model fits", out)
        with mock.patch.dict(os.environ, {"LP_RAM_MB": ""}), mock.patch.object(hwmod, "read_ram_mb", return_value=0):
            rc, out, _ = self.run_main(["--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("Could not read your RAM", out)

    def test_unknown_option_and_help(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            ms.main(["--bogus"])
        self.assertEqual(cm.exception.code, 2)
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as cm:
            ms.main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("--check-updates", out.getvalue())


class TestSharedPolicies(Base):
    """One home for each shared rule: speed table, resolve URL, repo/account names."""

    def test_tps_fn_is_the_one_speed_table(self):
        hw = hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        fn = ms.tps_fn(hw)
        self.assertEqual(fn(4 * GB, "cpu"), ms.est_tps(4 * GB, "cpu", hw))
        self.assertEqual(fn(4 * GB, "gpu"), ms.est_tps(4 * GB, "gpu", hw))

    def test_repo_names_are_checked_by_one_bounded_pattern(self):
        import hf_discover
        long = "a" * 97
        for repo in ("a/b", "A-b.c_d/E-f.g_h", "x" * 96 + "/" + "y" * 96):
            self.assertTrue(ms.HF_REPO.fullmatch(repo), repo)
        for repo in (long + "/b", "a/" + long, "a", "a/b/c", "-a/b", "a/.b", "a b/c", "../x", "a/b\n"):
            self.assertFalse(ms.HF_REPO.fullmatch(repo), repr(repo))
        self.assertEqual(ms.HF_REPO.pattern, hf_discover.REPO.pattern)


class TestFindProjectorFailures(Base):
    def lookup(self, exc):
        with mock.patch.object(hub, "http_get", side_effect=exc):
            return ms.find_projector("o/M-GGUF")

    def test_a_proxy_that_refuses_the_connection_is_named_not_called_gated(self):
        found, why = self.lookup(urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden")))
        self.assertIsNone(found)
        self.assertTrue(why.startswith(ms.PROJECTOR_CHECK_FAILED), why)
        self.assertIn("network, firewall or proxy: Tunnel connection failed: 403 Forbidden", why)
        self.assertNotIn("gated", why)

    def test_a_site_that_answers_with_an_error_is_not_blamed_on_the_network(self):
        gone = urllib.error.HTTPError("https://huggingface.co/api/models/o/M-GGUF", 503, "x", {}, io.BytesIO(b""))
        self.addCleanup(gone.close)
        found, why = self.lookup(gone)
        self.assertIsNone(found)
        self.assertIn("HTTP 503", why)
        self.assertNotIn("network, firewall or proxy", why)


class TestStateAll(Base):
    def test_state_all_reads_the_file_like_state_get(self):
        self.assertEqual(ms.state_all(), {})
        ms.state_path().write_text("a=1\nb=two words\nnoequals\na=3\nc=x=y\n=empty\n", encoding="utf-8")
        st = ms.state_all()
        self.assertEqual(st["a"], "3", "the last of a repeated key wins")
        self.assertEqual(st["b"], "two words")
        self.assertEqual(st["c"], "x=y", "the value is the text after the first =")
        self.assertNotIn("noequals", st)
        for key in list(st) + ["missing"]:
            self.assertEqual(ms.state_get(key), st.get(key, ""), key)


if __name__ == "__main__":
    unittest.main()
