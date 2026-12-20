"""Tests for utils/router.py: every downloaded model behind one address, with llama-server's router mode.

llama-server started without -m and with --models-preset INI loads the model a request names, on demand
(llama.cpp tools/server/README.md, "Using multiple models"). The INI lists each model with its file (and projector).
"""
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import router  # noqa: E402
from test_gguf import gguf_with_arch, gguf_with_tensors  # noqa: E402

HELP = (HERE / "fixtures" / "llama_server_help.txt").read_text(encoding="utf-8")
HELP_B12810 = (HERE / "fixtures" / "llama_server_help_b12810.txt").read_text(encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dir = self.tmp / "models"
        self.dir.mkdir()

    def put(self, name, source=None, data=None):
        (self.dir / name).write_bytes(gguf_with_arch("llama") if data is None else data)
        if source:
            (self.dir / (name + ".source")).write_text(source, encoding="utf-8")


class TestEntries(Base):
    def test_unsupported_tensor_in_second_shard_excludes_the_whole_model(self):
        first = "Fork-00001-of-00002.gguf"
        self.put(first, "owner/repo")
        self.put("Fork-00002-of-00002.gguf", data=gguf_with_tensors([("x", [64], 142, 0)], 32, layers=True))
        left = []
        self.assertEqual(router.entries(self.dir, left), [])
        self.assertEqual([name for name, why in left], [first])
        self.assertIn("type 142", left[0][1])

    def test_each_complete_model_once_with_its_projector(self):
        self.put("gemma-3-4b-it-Q4_K_M.gguf", "ggml-org/gemma-3-4b-it-GGUF")
        self.put("mmproj-model-f16.gguf", "ggml-org/gemma-3-4b-it-GGUF")
        for i in (1, 2):
            self.put(f"Big-Q4-{i:05d}-of-00002.gguf")
        self.put("half-00001-of-00002.gguf")
        self.put("x.gguf.part")
        e = router.entries(self.dir)
        self.assertEqual([x["name"] for x in e], ["Big-Q4", "gemma-3-4b-it-Q4_K_M"])
        self.assertEqual(e[0]["model"], str(self.dir / "Big-Q4-00001-of-00002.gguf"), "a split model loads from part 1")
        self.assertEqual(e[1]["mmproj"], str(self.dir / "mmproj-model-f16.gguf"))
        self.assertEqual(e[0]["mmproj"], "")

    def test_the_router_reads_no_header_the_models_list_already_read(self):
        """Review 2026-12-19: My models loads /api/models and /api/router together; the router read every header again
        (a 248,000-word vocabulary each), past the cache the models list shares."""
        self.put("A-Q4_K_M.gguf")
        self.put("B-Q4_K_M.gguf")
        real, calls = router.local_models.gguf.describe, []
        def counting(path):
            calls.append(Path(path).name)
            return real(path)
        with unittest.mock.patch.object(router.local_models.gguf, "describe", counting):
            router.entries(self.dir)
            router.entries(self.dir)
        self.assertEqual(sorted(calls), ["A-Q4_K_M.gguf", "B-Q4_K_M.gguf"])

    def test_files_llama_server_cannot_load_alone_are_left_out_with_the_reason(self):
        """Found 2026-12-19: "All my models" listed Ternary-Bonsai-2-2B-PQ2_0.gguf (tensor type 142); a client asking
        for it got "failed to load". A speed-up draft and a file that is not GGUF fail the same way (rule 5: say so)."""
        self.put("Good-Q4_K_M.gguf")
        self.put("Other-Q8_0.gguf")
        self.put("Fork-PQ2_0.gguf", data=gguf_with_tensors([("x", [64], 142, 0)], 32, layers=True))
        self.put("dflash-draft.gguf", data=gguf_with_arch("dflash"))
        self.put("renamed.gguf", data=b"not a model")
        left = []
        self.assertEqual([x["name"] for x in router.entries(self.dir, left)], ["Good-Q4_K_M", "Other-Q8_0"])
        why = dict(left)
        self.assertEqual(sorted(why), ["Fork-PQ2_0.gguf", "dflash-draft.gguf", "renamed.gguf"])
        self.assertIn("type 142", why["Fork-PQ2_0.gguf"])
        self.assertEqual(why["Fork-PQ2_0.gguf"], router.local_models.describe(self.dir / "Fork-PQ2_0.gguf")["unknown_why"],
                         "the reason the page shows")
        self.assertIn("draft", why["dflash-draft.gguf"])
        self.assertIn("not a GGUF file", why["renamed.gguf"])

    def test_names_are_safe_and_unique(self):
        self.put("a b[1].gguf")
        self.put("a_b_1_.gguf")
        names = [x["name"] for x in router.entries(self.dir)]
        self.assertEqual(len(set(names)), 2, names)
        self.assertTrue(all(router.SAFE_NAME.fullmatch(n) for n in names), names)


class TestPresetFile(Base):
    def test_ini_lists_each_model_and_the_shared_settings(self):
        text = router.preset_ini([{"name": "A", "model": "/m/a.gguf", "mmproj": ""},
                                  {"name": "B", "model": "/m/b.gguf", "mmproj": "/m/p.gguf"}], {"c": 4096})
        self.assertEqual(text, "version = 1\n\n[*]\nc = 4096\n\n[A]\nmodel = /m/a.gguf\n\n[B]\nmodel = /m/b.gguf\n"
                               "mmproj = /m/p.gguf\n")

    def test_a_path_with_a_newline_cannot_add_settings(self):
        with self.assertRaises(ValueError):
            router.preset_ini([{"name": "A", "model": "/m/a.gguf\nmodels-max = 99", "mmproj": ""}], {})

    def test_write_replaces_the_file_whole(self):
        path = self.tmp / ".launchpad-models.ini"
        router.write_preset(path, "one\n")
        router.write_preset(path, "two\n")
        self.assertEqual(path.read_text(encoding="utf-8"), "two\n")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), [".launchpad-models.ini", "models"])


class TestArgs(unittest.TestCase):
    def test_router_arguments_only_when_this_llama_server_has_router_mode(self):
        import chat_server
        flags = chat_server.server_flags(HELP)
        self.assertEqual(router.router_args("/p/x.ini", flags),
                         (["--models-preset", "/p/x.ini", "--models-max", "1", "--sleep-idle-seconds", "600"], ""))
        args, why = router.router_args("/p/x.ini", {"--port"})
        self.assertEqual(args, [])
        self.assertIn("--models-preset", why)

    def test_idle_sleep_is_added_only_when_help_lists_it_and_its_absence_is_recorded(self):
        import chat_server
        for text in (HELP, HELP_B12810):
            flags = chat_server.server_flags(text)
            self.assertIn("--sleep-idle-seconds", flags)
            args, why = router.router_args("/p/x.ini", flags)
            self.assertEqual(why, "")
            self.assertEqual(args[-2:], ["--sleep-idle-seconds", str(router.SLEEP_IDLE_SECONDS)])
            self.assertEqual(router.idle_sleep(flags), (router.SLEEP_IDLE_SECONDS, ""))
        flags = {"--models-preset", "--models-max", "--port"}           # router mode, but no idle sleep
        args, why = router.router_args("/p/x.ini", flags)
        self.assertEqual(args, ["--models-preset", "/p/x.ini", "--models-max", "1"])
        self.assertEqual(why, "")
        seconds, note = router.idle_sleep(flags)
        self.assertEqual(seconds, 0)
        self.assertIn("--sleep-idle-seconds", note)
        self.assertIn("not", note)

    def test_idle_sleep_is_not_required_for_router_mode(self):
        self.assertNotIn("--sleep-idle-seconds", router.NEEDS)

    def test_the_hard_limit_of_one_model_stays_with_memory_margin_listed(self):
        """--models-memory-margin is in b12810's help, but it only says "unload LRU models until a new one fits":
        nothing there says how to pick the margin or that it works without a device, so --models-max 1 stays."""
        import chat_server
        args, _ = router.router_args("/p/x.ini", chat_server.server_flags(HELP_B12810))
        self.assertIn("--models-max", args)
        self.assertEqual(args[args.index("--models-max") + 1], "1")
        self.assertNotIn("--models-memory-margin", args)


if __name__ == "__main__":
    unittest.main()
