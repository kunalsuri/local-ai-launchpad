"""Tests for utils/local_models.py: what is in the models folder, and deleting a model from it.

Deleting is the one destructive thing the setup page can do, so the rules are tested here and audited in
test_source_audit.py: only names this module listed itself, only inside the models folder, never a path from outside.
"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import local_models as lm  # noqa: E402
from test_gguf import F32, gguf_with_tensors  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dir = self.tmp / "models"
        self.dir.mkdir()

    def put(self, name, size=10, source=None):
        p = self.dir / name
        p.write_bytes(b"x" * size)
        if source:
            (self.dir / (name + ".source")).write_text(source, encoding="utf-8")
        return p

    def by_id(self):
        return {e["id"]: e for e in lm.scan(self.dir)}


class TestScan(Base):
    def test_lists_models_with_size_and_where_they_came_from(self):
        self.put("gemma-3-4b-it-Q4_K_M.gguf", 100, source="ggml-org/gemma-3-4b-it-GGUF")
        self.put("notes.txt")
        e = self.by_id()
        self.assertEqual(list(e), ["gemma-3-4b-it-Q4_K_M.gguf"])
        m = e["gemma-3-4b-it-Q4_K_M.gguf"]
        self.assertEqual((m["kind"], m["size"], m["repo"]), ("model", 100, "ggml-org/gemma-3-4b-it-GGUF"))
        self.assertEqual(m["files"], ["gemma-3-4b-it-Q4_K_M.gguf", "gemma-3-4b-it-Q4_K_M.gguf.source"])

    def test_a_split_model_is_one_entry_and_an_incomplete_set_says_so(self):
        for i in (1, 2):
            self.put(f"big-Q4-{i:05d}-of-00002.gguf", 50)
        self.put("half-Q4-00001-of-00003.gguf", 5)
        e = self.by_id()
        self.assertEqual(e["big-Q4-00001-of-00002.gguf"]["size"], 100)
        self.assertEqual(e["big-Q4-00001-of-00002.gguf"]["kind"], "model")
        self.assertEqual(len(e["big-Q4-00001-of-00002.gguf"]["files"]), 2)
        self.assertNotIn("big-Q4-00002-of-00002.gguf", e)
        self.assertEqual(e["half-Q4-00001-of-00003.gguf"]["kind"], "incomplete")

    def test_projectors_and_unfinished_downloads_are_listed_as_such(self):
        self.put("ggml-org--gemma-3-4b-it-GGUF--mmproj-model-f16.gguf", 7, source="ggml-org/gemma-3-4b-it-GGUF")
        self.put("mmproj-other.gguf", 3)
        self.put("qwen.gguf.part", 42)
        e = self.by_id()
        self.assertEqual(e["ggml-org--gemma-3-4b-it-GGUF--mmproj-model-f16.gguf"]["kind"], "projector")
        self.assertEqual(e["mmproj-other.gguf"]["kind"], "projector")
        self.assertEqual((e["qwen.gguf.part"]["kind"], e["qwen.gguf.part"]["size"]), ("partial", 42))

    def test_a_model_file_cut_short_is_incomplete_with_the_size_it_needs(self):
        """The bug: a 1.7 GB piece of a 25 GB model was listed as a model, with Compare and Serve all."""
        whole = gguf_with_tensors([("a", [8], F32, 0), ("b", [8], F32, 32)], 64)
        (self.dir / "cut.gguf").write_bytes(whole[:-5])
        (self.dir / "whole.gguf").write_bytes(whole)
        e = self.by_id()
        self.assertEqual((e["cut.gguf"]["kind"], e["cut.gguf"]["need"]), ("incomplete", len(whole)))
        self.assertEqual((e["whole.gguf"]["kind"], e["whole.gguf"]["need"]), ("model", 0))

    def test_a_file_whose_header_cannot_be_read_is_still_listed_as_a_model(self):
        """Only a header that proves the file is short marks it incomplete; the page shows header errors itself."""
        self.put("odd.gguf", 10)
        self.assertEqual(self.by_id()["odd.gguf"]["kind"], "model")

    def test_a_missing_folder_is_empty_not_an_error(self):
        self.assertEqual(lm.scan(self.tmp / "nope"), [])


class TestProjector(Base):
    """A vision model's projector (mmproj) is paired with its model by the repo both were downloaded from."""

    def test_the_projector_from_the_same_repo(self):
        self.put("gemma-3-4b-it-Q4_K_M.gguf", source="ggml-org/gemma-3-4b-it-GGUF")
        self.put("mmproj-model-f16.gguf", source="ggml-org/gemma-3-4b-it-GGUF")
        self.put("o--Other-GGUF--mmproj-model-f16.gguf", source="o/Other-GGUF")
        self.assertEqual(lm.projector_for(self.dir, "gemma-3-4b-it-Q4_K_M.gguf"), "mmproj-model-f16.gguf")

    def test_no_pairing_without_a_record_of_where_the_model_came_from(self):
        self.put("dropped-in.gguf")
        self.put("mmproj-model-f16.gguf")
        self.assertEqual(lm.projector_for(self.dir, "dropped-in.gguf"), "")
        self.put("m.gguf", source="o/M-GGUF")
        self.assertEqual(lm.projector_for(self.dir, "m.gguf"), "", "a projector from another repo is not used")


class TestDelete(Base):
    def test_deletes_the_model_and_its_record(self):
        self.put("a.gguf", source="o/A-GGUF")
        self.put("b.gguf")
        out = lm.delete_many(self.dir, ["a.gguf"])
        self.assertEqual(out["errors"], {})
        self.assertEqual(sorted(out["removed"]), ["a.gguf", "a.gguf.source"])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["b.gguf"])

    def test_deletes_every_part_of_a_split_model(self):
        for i in (1, 2, 3):
            self.put(f"s-{i:05d}-of-00003.gguf")
        out = lm.delete_many(self.dir, ["s-00001-of-00003.gguf"])
        self.assertEqual(out["errors"], {})
        self.assertEqual(sorted(out["removed"]), [f"s-{i:05d}-of-00003.gguf" for i in (1, 2, 3)])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_only_names_it_listed_itself(self):
        outside = self.put("../outside.gguf")
        self.put("a.gguf")
        for bad in ("../outside.gguf", str(outside), "a.gguf/../../outside.gguf", "", "nope.gguf", "a.gguf.source"):
            with self.subTest(id=bad):
                out = lm.delete_many(self.dir, [bad])
                self.assertEqual((out["removed"], out["freed"], list(out["errors"])), ([], 0, [bad]))
                self.assertIn("not in the models folder", out["errors"][bad])
        self.assertTrue(outside.exists())
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.gguf"])

    def test_a_link_to_a_file_elsewhere_removes_the_link_not_the_file(self):
        target = self.tmp / "elsewhere.gguf"
        target.write_bytes(b"keep me")
        try:
            os.symlink(target, self.dir / "linked.gguf")
        except OSError as e:                 # Windows without Developer Mode refuses to create links
            self.skipTest(f"this OS user cannot create symbolic links ({e})")
        out = lm.delete_many(self.dir, ["linked.gguf"])
        self.assertEqual((out["removed"], out["errors"]), (["linked.gguf"], {}))
        self.assertTrue(target.exists())


class TestShortcuts(Base):
    """The owner's decision: a symbolic link in the models folder cannot start, but it is a shortcut, not an incomplete model. It must not say "incomplete", and "Clean up" must not offer it as junk."""

    def link(self, name="linked.gguf"):
        target = self.tmp / "elsewhere.gguf"
        target.write_bytes(b"keep me")
        try:
            os.symlink(target, self.dir / name)
        except OSError as e:                 # Windows without Developer Mode refuses to create links
            self.skipTest(f"this OS user cannot create symbolic links ({e})")
        return target

    def test_a_link_is_a_shortcut_that_says_why_it_cannot_start(self):
        self.link()
        e, = lm.scan(self.dir)
        self.assertEqual(e["kind"], "link")
        self.assertIn("shortcut", e["why"])
        self.assertIn("Model locations", e["why"])
        self.assertNotIn("incomplete", e["why"].lower())

    def test_clean_up_does_not_offer_or_remove_a_link(self):
        target = self.link()
        self.put("unfinished.gguf.part", 4)
        self.assertEqual([e["id"] for e in lm.leftovers(self.dir)], ["unfinished.gguf.part"])
        lm.cleanup(self.dir)
        self.assertTrue((self.dir / "linked.gguf").is_symlink())
        self.assertTrue(target.exists())


class TestPlanDelete(Base):
    """Show what a delete would remove, touch nothing."""

    def test_lists_files_and_total_size_and_removes_nothing(self):
        self.put("a.gguf", 100, source="o/A-GGUF")
        for i in (1, 2):
            self.put(f"s-{i:05d}-of-00002.gguf", 40)
        plan = lm.plan_delete(self.dir, ["a.gguf", "s-00001-of-00002.gguf"])
        self.assertEqual(plan["total"], 180)
        self.assertEqual([i["id"] for i in plan["items"]], ["a.gguf", "s-00001-of-00002.gguf"])
        self.assertEqual(plan["items"][0]["size"], 100)
        self.assertIn("a.gguf.source", plan["items"][0]["files"])
        self.assertEqual(plan["missing"], [])
        self.assertEqual(len(list(self.dir.iterdir())), 4, "planning is read-only")

    def test_unknown_ids_are_reported_never_guessed_and_never_turned_into_paths(self):
        self.put("a.gguf", 5)
        plan = lm.plan_delete(self.dir, ["a.gguf", "../x.gguf", "nope.gguf", "a.gguf.source", 7, None])
        self.assertEqual([i["id"] for i in plan["items"]], ["a.gguf"])
        self.assertEqual(plan["total"], 5)
        self.assertEqual(len(plan["missing"]), 5)

    def test_the_same_id_twice_counts_once(self):
        self.put("a.gguf", 5)
        plan = lm.plan_delete(self.dir, ["a.gguf", "a.gguf"])
        self.assertEqual((len(plan["items"]), plan["total"]), (1, 5))


class TestDeleteMany(Base):
    def test_removes_every_listed_model_and_says_how_much_was_freed(self):
        self.put("a.gguf", 100, source="o/A-GGUF")
        self.put("b.gguf", 50)
        self.put("keep.gguf", 7)
        out = lm.delete_many(self.dir, ["a.gguf", "b.gguf"])
        self.assertEqual(out["errors"], {})
        self.assertEqual(sorted(out["removed"]), ["a.gguf", "a.gguf.source", "b.gguf"])
        self.assertEqual(out["freed"], 150 + len("o/A-GGUF"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["keep.gguf"])

    def test_one_failure_never_stops_the_others(self):
        self.put("a.gguf", 1)
        self.put("b.gguf", 1)
        real = Path.unlink

        def flaky(path, *a, **kw):
            if path.name == "a.gguf":
                raise PermissionError("in use")
            return real(path, *a, **kw)
        with mock.patch.object(Path, "unlink", flaky):
            out = lm.delete_many(self.dir, ["a.gguf", "b.gguf"])
        self.assertEqual(out["errors"], {"a.gguf": "Could not delete a.gguf: in use"})
        self.assertEqual(out["removed"], ["b.gguf"])

    def test_the_folder_is_read_once_however_many_go(self):
        ids = [self.put(f"m{i}.gguf", 1).name for i in range(5)]
        with mock.patch.object(lm, "scan", side_effect=lm.scan) as scan:
            out = lm.delete_many(self.dir, ids)
        self.assertEqual((out["removed"], out["errors"]), (ids, {}))
        self.assertEqual(scan.call_count, 1)

    def test_an_unfinished_part_that_went_with_its_model_is_not_an_error(self):
        self.put("a.gguf", 3)
        self.put("a.gguf.part", 2)
        out = lm.delete_many(self.dir, ["a.gguf", "a.gguf.part"])
        self.assertEqual((sorted(out["removed"]), out["freed"], out["errors"]), (["a.gguf", "a.gguf.part"], 5, {}))

    def test_a_file_that_somebody_else_removed_is_reported(self):
        self.put("a.gguf", 1)
        listed = lm.scan(self.dir)
        (self.dir / "a.gguf").unlink()
        with mock.patch.object(lm, "scan", return_value=listed):
            out = lm.delete_many(self.dir, ["a.gguf"])
        self.assertEqual((out["removed"], out["freed"], out["errors"]), ([], 0, {"a.gguf": lm.NOT_HERE}))

    def test_the_same_safety_as_delete_for_names_from_outside(self):
        outside = self.put("../outside.gguf", 3)
        out = lm.delete_many(self.dir, ["../outside.gguf", str(outside)])
        self.assertEqual(out["removed"], [])
        self.assertEqual(set(out["errors"]), {"../outside.gguf", str(outside)})
        self.assertTrue(outside.exists())


class TestLeftovers(Base):
    """Unfinished downloads and incomplete sets are junk the user can clear in one click ("Free up space")."""

    def test_lists_only_partial_and_incomplete_entries(self):
        self.put("good.gguf", 9)
        self.put("unfinished.gguf.part", 4)
        self.put("half-Q4-00001-of-00003.gguf", 5)
        self.put("mmproj-x.gguf", 2)
        self.assertEqual(sorted(e["id"] for e in lm.leftovers(self.dir)),
                         ["half-Q4-00001-of-00003.gguf", "unfinished.gguf.part"])

    def test_cleanup_removes_leftovers_and_nothing_else(self):
        self.put("good.gguf", 9, source="o/G-GUF")
        self.put("unfinished.gguf.part", 4)
        self.put("half-Q4-00001-of-00003.gguf", 5)
        out = lm.cleanup(self.dir)
        self.assertEqual(out["freed"], 4 + 5)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["good.gguf", "good.gguf.source"])

    def test_cleanup_of_a_folder_with_no_leftovers_is_a_clean_no_op(self):
        self.put("good.gguf", 9)
        self.assertEqual(lm.cleanup(self.dir), {"removed": [], "freed": 0, "errors": {}})
        self.assertEqual(lm.cleanup(self.tmp / "nope"), {"removed": [], "freed": 0, "errors": {}})


if __name__ == "__main__":
    unittest.main()
