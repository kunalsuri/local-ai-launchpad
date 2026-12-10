"""Tests for utils/model_info.py: the facts a person needs before downloading a model (license, size, context,
quantization, languages, whether it fits this computer), kept on disk so the page works offline.

Pure logic: fetching is done by the caller, so nothing here touches the network (rule 2).
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import model_info as mi  # noqa: E402
from hardware import Hw  # noqa: E402

FULL = json.loads((HERE / "fixtures" / "hf_model_info_full.json").read_text(encoding="utf-8"))
ROW = {"name": "NewModel-3B-Q4_K_M", "repo": "ggml-org/NewModel-3B-GGUF", "file": "NewModel-3B-Q4_K_M.gguf",
       "size": 2000000000, "tags": ["chat", "translation"], "note": "Small all-rounder"}


class TestQuantFromName(unittest.TestCase):
    def test_reads_the_quantization_out_of_a_file_name(self):
        for name, want in (("Qwen3-4B-Q4_K_M.gguf", "Q4_K_M"), ("qwen2.5-coder-1.5b-q8_0.gguf", "Q8_0"),
                           ("m-IQ3_XS.gguf", "IQ3_XS"), ("x-f16.gguf", "F16"), ("x-BF16.gguf", "BF16"),
                           ("Llama-3.2-3B-Instruct-Q6_K-00001-of-00002.gguf", "Q6_K")):
            with self.subTest(name=name):
                self.assertEqual(mi.quant_from_name(name), want)

    def test_says_none_instead_of_guessing(self):
        for name in ("mystery.gguf", "", "model-v2.gguf", None):
            with self.subTest(name=name):
                self.assertIsNone(mi.quant_from_name(name))


class TestNormalize(unittest.TestCase):
    def test_full_hub_answer(self):
        i = mi.normalize(FULL, ROW)
        self.assertEqual(i["repo"], "ggml-org/NewModel-3B-GGUF")
        self.assertEqual(i["license"], "apache-2.0")
        self.assertEqual(i["params_b"], 3.1)
        self.assertEqual(i["context"], 32768)
        self.assertEqual(i["quant"], "Q4_K_M")
        self.assertEqual(i["languages"], ["en", "fr", "de"])
        self.assertIs(i["gated"], False)
        self.assertEqual((i["downloads"], i["likes"]), (183204, 412))
        self.assertEqual(i["updated"], "2026-11-02")
        self.assertEqual(i["summary"], "Small all-rounder")
        self.assertEqual(i["tags"], ["chat", "translation"])
        self.assertEqual(i["source"], "hub")

    def test_what_the_hub_did_not_say_is_none_never_a_guess(self):
        i = mi.normalize({"id": "o/M-GGUF"}, {"name": "m", "repo": "o/M-GGUF", "file": "weird.gguf", "size": 5,
                                              "tags": [], "note": ""})
        for key in ("license", "params_b", "context", "quant", "languages", "downloads", "likes", "updated"):
            with self.subTest(key=key):
                self.assertIsNone(i[key])
        self.assertIsNone(i["gated"], "unknown is not 'open'")

    def test_gated_models_are_flagged_whatever_form_the_hub_uses(self):
        for raw, want in ((False, False), (True, True), ("auto", True), ("manual", True)):
            with self.subTest(raw=raw):
                self.assertIs(mi.normalize(dict(FULL, gated=raw), ROW)["gated"], want)

    def test_catalog_only_when_the_hub_could_not_be_asked(self):
        i = mi.normalize(None, ROW)
        self.assertEqual(i["source"], "catalog")
        self.assertEqual((i["repo"], i["quant"], i["summary"]), (ROW["repo"], "Q4_K_M", "Small all-rounder"))
        self.assertIsNone(i["license"])

    def test_the_license_comes_from_the_tags_when_the_card_has_none(self):
        raw = dict(FULL, cardData={})
        self.assertEqual(mi.normalize(raw, ROW)["license"], "apache-2.0")

    def test_a_local_gguf_header_fills_what_the_hub_lacks(self):
        raw = {"id": "o/M-GGUF"}
        i = mi.normalize(raw, dict(ROW, repo="o/M-GGUF"), gguf_shape={"arch": "qwen3", "n_layer": 36, "train_ctx": 40960})
        self.assertEqual(i["context"], 40960)
        self.assertEqual(i["arch"], "qwen3")

    def test_hub_data_with_wrong_types_never_crashes(self):
        for bad in ({"downloads": "many", "likes": None, "tags": "gguf", "gguf": "x", "cardData": []}, [], "text", 7):
            with self.subTest(bad=bad):
                i = mi.normalize(bad, ROW)
                self.assertIn(i["source"], ("hub", "catalog"))
                self.assertEqual(i["repo"], ROW["repo"])


class TestFitDetail(unittest.TestCase):
    def test_says_where_it_runs_and_why_in_plain_words(self):
        info = mi.normalize(FULL, ROW)
        gpu = mi.fit_detail(info, Hw(ram_mb=32768, cores=8, gpu_kind="nvidia", vram_mb=12288, gpu_usable=True))
        self.assertEqual(gpu["fits"], "gpu")
        self.assertTrue(gpu["why"])
        cpu = mi.fit_detail(info, Hw(ram_mb=16384, cores=8))
        self.assertEqual(cpu["fits"], "cpu")
        no = mi.fit_detail(info, Hw(ram_mb=2048, cores=2))
        self.assertEqual(no["fits"], "no")
        self.assertIn("memory", no["why"].lower())

    def test_an_unknown_size_is_not_called_a_fit(self):
        info = dict(mi.normalize(None, dict(ROW, size=0)))
        out = mi.fit_detail(info, Hw(ram_mb=65536, cores=8))
        self.assertEqual(out["fits"], "unknown")


class TestCache(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_save_then_load_round_trips_with_the_time_it_was_saved(self):
        info = mi.normalize(FULL, ROW)
        mi.save(self.root, info, now=1_700_000_000)
        got = mi.load(self.root, ROW["repo"])
        self.assertEqual(got["info"], info)
        self.assertEqual(got["saved_at"], 1_700_000_000)

    def test_the_path_cannot_leave_the_folder(self):
        for repo in ("../x", "a/../../x", "/etc/passwd", "C:\\x", "", "a/b/c", "a b/c", None, 5):
            with self.subTest(repo=repo):
                with self.assertRaises(ValueError):
                    mi.cache_path(self.root, repo)

    def test_a_normal_repo_id_maps_to_one_file_inside_the_folder(self):
        p = mi.cache_path(self.root, "ggml-org/NewModel-3B-GGUF")
        self.assertEqual(p.parent.resolve(), self.root.resolve())
        self.assertTrue(p.name.endswith(".json"))

    def test_a_missing_or_damaged_file_is_none_not_an_error(self):
        self.assertIsNone(mi.load(self.root, "o/Nothing-GGUF"))
        mi.cache_path(self.root, "o/Bad-GGUF").write_text("{not json", encoding="utf-8")
        self.assertIsNone(mi.load(self.root, "o/Bad-GGUF"))

    def test_saving_is_atomic_and_leaves_no_temporary_file(self):
        mi.save(self.root, mi.normalize(FULL, ROW), now=1)
        mi.save(self.root, mi.normalize(FULL, ROW), now=2)
        names = [p.name for p in self.root.iterdir()]
        self.assertEqual(len(names), 1, names)
        self.assertEqual(mi.load(self.root, ROW["repo"])["saved_at"], 2)

    def test_age_in_plain_words(self):
        self.assertEqual(mi.age_text(1_000, now=1_000), "just now")
        self.assertEqual(mi.age_text(1_000, now=1_000 + 3 * 86400), "3 days ago")
        self.assertEqual(mi.age_text(None, now=5), "never")


if __name__ == "__main__":
    unittest.main()
