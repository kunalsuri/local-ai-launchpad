"""Temporary stores, real GGUF headers and the setup server's guarded launch boundary."""
import os
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from test_ui_server import UiBase, HERE
import library


class TestLibrary(UiBase):
    def setUp(self):
        super().setUp()
        self.tmp = self.tmp.resolve()
        self.drive = self.tmp / "SSD 日本"
        self.drive.mkdir()
        self.file = self.drive / "Model 4B-Q4_K_M.gguf"
        shutil.copy(HERE / "fixtures/llama-shape.gguf", self.file)
        self.lib = self.app.library
        self.found_server = "fake"

    def add(self, path=None, **kw):
        code, result = self.post("/api/library", dict(action="add", path=str(path or self.drive), **kw))
        self.assertEqual(code, 200, result)
        self.lib.worker.join(10)
        self.assertFalse(self.lib.worker.is_alive())
        self.assertFalse(self.lib.error)
        return self.lib.locations()[0]["id"]

    def rows(self):
        return [r for r in self.app.local_models()["models"] if r.get("library")]

    def test_external_launch_read_only_and_reconnect(self):
        self.file.chmod(0o444)
        self.addCleanup(self.file.chmod, 0o644)
        key = self.add(external=True)
        row, = self.rows()
        self.assertEqual(row["availability"], "Ready to run")
        mid = row["id"]
        with patch.object(self.app.chat, "start", return_value=(202, {})) as start:
            self.assertEqual(self.app.chat_start({"id": mid})[0], 202)
            self.assertEqual(start.call_args.args[0], self.file)
        self.assertEqual(self.app.chat_start({"id": str(self.file)})[0], 404)
        self.assertEqual(self.app.delete_model({"id": mid})[0], 404)
        away = self.drive.rename(self.tmp / "away")
        self.assertEqual(self.rows()[0]["availability"], "Storage offline")
        self.assertNotEqual(self.app.chat_start({"id": mid})[0], 202)
        away.rename(self.drive)
        self.assertEqual(self.rows()[0]["availability"], "Ready to run")
        self.assertEqual(self.post("/api/library", {"action": "remove", "id": key})[0], 200)
        self.assertFalse(self.rows())
        self.assertTrue(self.file.exists())

    def test_a_draft_file_is_not_ready_to_run_and_says_why(self):
        """Reported 2026-12-18: a DFlash draft in the models folder showed "Ready to run" and "Use this model", and
        llama-server stopped with "dflash requires ctx_other to be set". The page shows the button only for
        "Ready to run", in the Launchpad folder and in an added folder alike."""
        from test_gguf import gguf_with_arch
        models = self.app.ms.models_dir()
        models.mkdir(parents=True, exist_ok=True)
        (models / "dflash-Qwen4-35B-A3B-Q8_0.gguf").write_bytes(gguf_with_arch("dflash"))
        (self.drive / "eagle-draft.gguf").write_bytes(gguf_with_arch("eagle3"))
        self.add()
        by = {Path(r["path"]).name: r for r in self.app.local_models()["models"]}
        for name in ("dflash-Qwen4-35B-A3B-Q8_0.gguf", "eagle-draft.gguf"):
            with self.subTest(name=name):
                self.assertEqual(by[name]["availability"], "Speed-up draft only")
                self.assertIn("draft", by[name]["draft"])
        self.assertEqual(by["Model 4B-Q4_K_M.gguf"]["availability"], "Ready to run")
        mid = by["eagle-draft.gguf"]["id"]
        with patch.object(self.app.chat, "start", return_value=(202, {})) as start:
            self.assertEqual(self.app.chat_start({"id": mid})[0], 409)
            start.assert_not_called()

    def test_a_file_with_a_type_llama_cpp_does_not_know_is_not_ready_to_run_and_says_why(self):
        """Found 2026-12-19: Ternary-Bonsai-2-2B-PQ2_0.gguf (tensor type 142, Prism ML's fork only) showed "Ready to
        run" and "Use this model"; the official llama-server b13368 then stopped while loading it."""
        from test_gguf import gguf_with_tensors
        models = self.app.ms.models_dir()
        models.mkdir(parents=True, exist_ok=True)
        (models / "Fork-PQ2_0.gguf").write_bytes(gguf_with_tensors([("a", [8], 0, 0), ("x", [64], 142, 32)], 64, layers=True))
        (self.drive / "fork-on-drive.gguf").write_bytes(gguf_with_tensors([("x", [64], 142, 0)], 32, layers=True))
        self.add()
        by = {Path(r["path"]).name: r for r in self.app.local_models()["models"]}
        for name in ("Fork-PQ2_0.gguf", "fork-on-drive.gguf"):
            with self.subTest(name=name):
                self.assertEqual(by[name]["availability"], "Needs another llama.cpp build")
                self.assertIn("type 142", by[name]["unknown_why"])
        self.assertEqual(by["Model 4B-Q4_K_M.gguf"]["availability"], "Ready to run")
        self.assertEqual(by["Model 4B-Q4_K_M.gguf"]["unknown_why"], "")
        # The owner's decision of 2026-12-19: the server refuses the start too, with the reason the page shows.
        with patch.object(self.app.chat, "start", return_value=(202, {})) as start:
            for name, mid in (("Fork-PQ2_0.gguf", "local:Fork-PQ2_0.gguf"), ("fork-on-drive.gguf", by["fork-on-drive.gguf"]["id"])):
                with self.subTest(start=name):
                    status, body = self.app.chat_start({"id": mid})
                    self.assertEqual((status, body.get("error")), (409, by[name]["unknown_why"]))
            start.assert_not_called()

    def test_a_link_in_the_models_folder_is_a_shortcut_not_missing_components(self):
        """The owner's decision of 2026-12-19: keep the rule (a link does not start), fix the label. It said
        "Missing model components" and "Clean up" offered it as junk."""
        models = self.app.ms.models_dir()
        models.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(self.file, models / "linked.gguf")
        except OSError as e:
            self.skipTest(f"this OS user cannot create symbolic links ({e})")
        row = next(r for r in self.app.local_models()["models"] if r.get("source") == "Launchpad")
        self.assertEqual((row["id"], row["kind"], row["availability"]), ("linked.gguf", "link", "Shortcut: cannot start"))
        self.assertIn("shortcut", row["why"])
        with patch.object(self.app.chat, "start", return_value=(202, {})) as start:
            status, body = self.app.chat_start({"id": "local:linked.gguf"})
            start.assert_not_called()
        self.assertEqual((status, body.get("error")), (409, row["why"]))

    def test_a_model_row_cached_by_an_older_version_is_read_again(self):
        from test_gguf import gguf_with_tensors
        path = self.drive / "fork.gguf"
        path.write_bytes(gguf_with_tensors([("x", [64], 142, 0)], 32, layers=True))
        loc = {"id": "x", "source": "Custom"}
        files = [str(path.relative_to(self.drive))]
        stamps = [library.stamp(self.drive, path, "Custom")]
        old = {"files": files, "stamps": stamps, "kind": "model", "name": "fork.gguf"}
        row = library.inspect_group(self.drive, self.drive, ["fork.gguf"], True, loc, {files[0]: old})
        self.assertIn("type 142", row["unknown_why"])
        again = library.inspect_group(self.drive, self.drive, ["fork.gguf"], True, loc, {files[0]: row})
        self.assertIs(again, row, "a current row is reused, not read again")

    def test_split_refusal_for_draft_in_added_folder(self):
        from test_gguf import gguf_with_arch
        first = self.drive / "Pair-00001-of-00002.gguf"
        first.write_bytes(self.file.read_bytes())
        (self.drive / "Pair-00002-of-00002.gguf").write_bytes(gguf_with_arch("dflash"))
        self.add()
        row = next(r for r in self.rows() if Path(r["path"]) == first)
        self.assertEqual(row["availability"], "Speed-up draft only")
        self.assertEqual(self.app.chat_start({"id": row["id"]}), (409, {"error": row["draft"]}))
        # A saved library from before the group check can be used before the next scan.
        old = next(r for loc in self.app.library.roots.values() for r in loc["rows"] if r["id"] == row["id"])
        old.pop("draft")
        old.pop("unknown_why")
        with patch.object(self.app.chat, "start", return_value=(202, {})) as start:
            self.assertEqual(self.app.chat_start({"id": row["id"]}), (409, {"error": row["draft"]}))
            start.assert_not_called()

    def test_split_and_duplicates(self):
        nested = self.drive / "sub"
        nested.mkdir()
        os.link(self.file, nested / "alias.gguf")
        for i in (1, 2):
            shutil.copy(self.file, nested / f"a-{i:05}-of-00002.gguf")
        shutil.copy(self.file, nested / "b-00002-of-00002.gguf")
        (nested / "bad.gguf.part").touch()
        (nested / "other.safetensors").touch()
        self.add()
        rows = self.rows()
        self.assertEqual(len(rows), 5)
        self.assertEqual(sum(r["availability"] == "Ready to run" for r in rows), 2)
        by_name = {r["name"]: r["availability"] for r in rows}
        self.assertEqual(by_name["b-00002-of-00002.gguf"], "Missing model components")
        self.assertEqual(by_name["bad.gguf.part"], "Unfinished download")
        self.assertIn("Incompatible format", [r["availability"] for r in rows])

    def test_only_the_active_part_says_downloading(self):
        import downloads
        import state
        folder = self.app.ms.models_dir()
        folder.mkdir(exist_ok=True)
        first = "test-00001-of-00002.gguf"
        second = "test-00002-of-00002.gguf"
        (folder / "abandoned.gguf.part").touch()
        (self.drive / (second + ".part")).touch()
        self.add()
        seen = []

        def fake(repo, name, size, expected, on_progress, **kwargs):
            part = folder / (name + ".part")
            part.touch()
            rows = self.app.local_models()["models"]
            seen.append([r["path"] for r in rows if r["availability"] == "Downloading"])
            if name == second:
                raise downloads.Failed("cancelled")
            return part.rename(folder / name)

        with state.download_lock() as acquired, patch.object(downloads.hub, "published_hashes",
                return_value={first: "a", second: "b"}), patch.object(downloads, "download_part", fake):
            self.assertTrue(acquired)
            job = downloads.run("org/Model", [(first, 1), (second, 1)], track=state.track("test"))
            self.assertEqual(job.error, "cancelled")
        self.assertEqual(seen, [[str(folder / (name + ".part"))] for name in (first, second)])
        by_id = {r["id"]: r["availability"] for r in self.app.local_models()["models"]}
        self.assertEqual(by_id[second + ".part"], "Unfinished download")
        self.assertEqual(by_id["abandoned.gguf.part"], "Unfinished download")
        self.assertEqual(by_id[first], "Missing model components")
        # A forced exit can leave the last progress record, but releases the writer lock.
        state.update({"dl_active": "1", "dl_state": "downloading"})
        self.assertEqual(state.get("dl_part"), state.part_id(folder / (second + ".part")))
        self.assertEqual(state.active_part(), "")

    def test_boundaries_and_incremental_scan(self):
        for path in ["../", str(self.tmp / "gone")]:
            self.assertEqual(self.post("/api/library", {"action":"add", "path":path})[0], 400)
        self.assertEqual(self.post("/api/library", {"action":"add", "path":str(self.drive)}, token=False)[0], 403)
        if os.name != "nt":
            (self.drive / "escape").symlink_to(self.tmp, target_is_directory=True)
        for i in range(250):
            shutil.copy(self.file, self.drive / f"{i}.gguf")
        self.add()
        self.assertEqual(len(self.rows()), 251)
        self.assertTrue(self.rows()[0]["duplicate"])
        with patch("gguf.read_file", side_effect=AssertionError):
            self.post("/api/library", {"action":"scan"})
            self.lib.worker.join(10)
            self.assertFalse(self.lib.error)
        self.assertEqual(len(library.Library(self.app).locations()), 1)

    def test_download_destination_and_projector(self):
        proj = self.drive / ("mmproj-" + self.file.name)
        shutil.copy(self.file, proj)
        key = self.add()
        self.assertEqual(self.app._projector(self.file), proj)
        self.assertEqual(self.post("/api/library", {"action":"default", "id":key})[0], 200)
        with self.lib.destination():
            self.assertEqual(self.app.ms.models_dir().parent, self.drive)
        self.assertNotEqual(self.app.ms.models_dir().parent, self.drive)
        self.assertEqual(self.post("/api/library", {"action":"toggle", "id":key})[0], 200)
        self.assertFalse(self.rows())

    def test_folder_scope_changed_file_and_foreign_storage(self):
        self.app.probe.home = str(self.tmp)
        store = self.tmp / ".lmstudio/models"
        store.mkdir(parents=True)
        other = store / self.file.name
        shutil.copy(self.file, other)
        key = self.add(store)
        row, = self.rows()
        self.assertEqual(row["source"], "LM Studio")
        self.assertEqual(self.post("/api/library", {"action": "default", "id": key})[0], 400)
        other.write_bytes(b"changed")
        self.assertEqual(self.app.chat_start({"id": row["id"]})[0], 409)
        self.add(self.file)
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(len(set(r["id"] for r in self.rows())), 2)

    def test_hugging_face_cache_and_escape(self):
        root = self.tmp / "hub"
        self.app.probe.env["HF_HUB_CACHE"] = str(root)
        repo = root / "models--org--model"
        blobs = repo / "blobs"
        blobs.mkdir(parents=True)
        blob = blobs / "hash"
        shutil.copy(self.file, blob)
        for version in ["v1", "v2"]:
            folder = repo / "snapshots" / version
            folder.mkdir(parents=True)
            file = folder / "model.gguf"
            if os.name == "nt":
                os.link(blob, file)
            else:
                file.symlink_to(blob)
                (folder / "escape.gguf").symlink_to(self.file)
        self.add(root)
        row, = self.rows()
        self.assertEqual(row["source"], "Hugging Face")
        self.assertTrue(self.lib.resolve(row["id"])[0].samefile(blob))

    def test_ollama_manifest_is_not_a_model(self):
        self.app.probe.env["OLLAMA_MODELS"] = str(self.drive)
        self.file.unlink()
        (self.drive / "blobs").mkdir()
        (self.drive / "blobs/sha256-a").write_bytes(b"{}")
        manifest = self.drive / "manifests/registry.ollama.ai/library/model/latest"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("{}")
        self.add()
        row, = self.rows()
        self.assertEqual(row["availability"], "Managed by another application")
        self.assertEqual(self.app.chat_start({"id": row["id"]})[0], 409)

    def test_cancel_keeps_previous_results_and_token_required_for_inventory(self):
        self.add()
        self.assertEqual(self.call("GET", "/api/models?library=1")[0], 403)
        self.assertEqual(self.get_json("/api/models")["models"], [])
        before = self.rows()
        shutil.copy(self.file, self.drive / "extra.gguf")
        self.lib.cancel.set()
        self.lib.scan(list(self.lib.roots.values()))
        self.assertEqual(self.rows(), before)

    def test_duplicate_between_launchpad_and_drive(self):
        folder = self.app.ms.models_dir()
        folder.mkdir(exist_ok=True)
        shutil.copy(self.file, folder / "renamed.gguf")
        self.add()
        self.assertTrue(all(r["duplicate"] for r in self.app.local_models()["models"]))

    def test_projector_source_and_split_completeness(self):
        proj = self.drive / "mmproj-f16.gguf"
        shutil.copy(self.file, proj)
        for file in [proj, self.file]:
            file.with_name(file.name + ".source").write_text("org/Model")
        for i in [1, 3]:
            shutil.copy(self.file, self.drive / f"bad-{i:05}-of-00002.gguf")
        self.add()
        self.assertEqual(self.app._projector(self.file), proj)
        self.assertIn("Missing model components", [r["availability"] for r in self.rows()])

    def test_drive_letter(self):
        with patch.object(os, "listmounts", create=True, return_value=["F:/"]):
            self.assertEqual(library.mounted({"volume":"guid", "relative":"AI", "path":"E:/AI"}), Path("F:/AI"))
