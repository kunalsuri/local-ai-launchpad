"""Tests for utils/hf_radar.py (offline, mocked)."""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))

import bench
import downloads
import hardware
import hf_radar
import hub
import model_setup
import state
from fakes import PublishesAny


class TestHttpJson(unittest.TestCase):
    """The radar reads the Hub through hub.http_json (one reader, one size cap, one redirect rule)."""

    def test_a_reply_larger_than_the_limit_is_not_read_whole(self):
        """Security: a hostile or broken server could send an endless reply; at most JSON_LIMIT bytes are read."""
        class Reply(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(hub, "JSON_LIMIT", 100):
            with mock.patch.object(hub, "urlopen", return_value=Reply(b"[" + b"1," * 500 + b"1]")) as opener:
                self.assertIsNone(hf_radar.fetch_hf_repos())
                self.assertGreaterEqual(opener.call_count, 1, "the radar's request went through hub.urlopen")
            with mock.patch.object(hub, "urlopen", return_value=Reply(b"[1, 2]")) as opener:
                self.assertEqual(hf_radar.fetch_hf_repos(), [1, 2])
                self.assertGreaterEqual(opener.call_count, 1)

    def test_a_redirect_to_plain_http_is_refused_for_radar_fetches(self):
        """The radar gets the same rule as every other fetch: a redirect may not leave https."""
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.split("?")[0] == "/ok":
                    body = b"[1]"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/ok")
                    self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_port}"
        with mock.patch.object(hf_radar, "HF_API", base + "/go"):
            self.assertIsNone(hf_radar.fetch_hf_repos(), "a redirect to http must not be followed")
        with mock.patch.object(hf_radar, "HF_API", base + "/ok"):
            self.assertEqual(hf_radar.fetch_hf_repos(), [1], "a direct answer still works")


class TestRadarClusters(unittest.TestCase):
    def test_classify_coding(self):
        meta = {"id": "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF", "tags": ["code"]}
        clusters = hf_radar.classify_clusters(meta, "qwen2.5-coder-7b")
        self.assertIn("coding", clusters)

    def test_classify_agentic(self):
        meta = {"id": "pragmaticcs/MiMo-HERO-Frontier-Agentic-Coder-9B-GGUF"}
        clusters = hf_radar.classify_clusters(meta)
        self.assertIn("agentic", clusters)
        self.assertIn("coding", clusters)

    def test_classify_reasoning(self):
        meta = {"id": "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B-GGUF"}
        clusters = hf_radar.classify_clusters(meta)
        self.assertIn("reasoning", clusters)

    def test_classify_creative(self):
        meta = {"id": "JonathanColetti/Qwen3.8-27B-Uncensored-GGUF"}
        clusters = hf_radar.classify_clusters(meta)
        self.assertIn("creative", clusters)

    def test_classify_chat_fallback(self):
        meta = {"id": "author/plain-general-model"}
        clusters = hf_radar.classify_clusters(meta)
        self.assertEqual(clusters, ["chat"])


class TestRadarHistory(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_failure_while_writing_leaves_the_previous_latest_json_intact(self):
        """latest.json is what the radar page reads: a full disk or a crash mid-write must not leave half a file."""
        hf_radar.record_history([{"repo": "t/old", "name": "old", "size_bytes": 1}], self.tmp)
        before = (self.tmp / "latest.json").read_text(encoding="utf-8")
        real = Path.write_text

        def half_then_fail(path, text, *a, **k):
            if "latest" in path.name:
                real(path, text[: len(text) // 2], *a, **k)
                raise OSError("disk full")
            return real(path, text, *a, **k)
        with mock.patch.object(Path, "write_text", half_then_fail):
            with self.assertRaises(OSError):
                hf_radar.record_history([{"repo": "t/new", "name": "new", "size_bytes": 2}], self.tmp)
        self.assertEqual((self.tmp / "latest.json").read_text(encoding="utf-8"), before)
        self.assertEqual(hf_radar.load_latest(self.tmp)["models"][0]["repo"], "t/old")
        self.assertEqual([p.name for p in self.tmp.glob("*.tmp")], [], "no temporary file is left behind")

    def test_record_and_load_latest(self):
        models = [
            {
                "repo": "test/model-1",
                "name": "model-1-Q4_K_M",
                "quant": "Q4_K_M",
                "size_bytes": 4000000000,
                "size_mb": 3814.7,
                "arch": "qwen2",
                "params_b": 7.0,
                "moe": False,
                "fit_mode": "gpu",
                "tps": 25,
                "verdict": "smooth",
                "downloads": 50000,
                "likes": 500,
                "created_at": "2026-10-01",
                "compat": "ok",
                "other_quants": 2,
            }
        ]
        hf_radar.record_history(models, self.tmp)
        latest = hf_radar.load_latest(self.tmp)
        self.assertIsNotNone(latest)
        self.assertEqual(len(latest["models"]), 1)
        self.assertEqual(latest["models"][0]["repo"], "test/model-1")
        self.assertIn("clusters", latest["models"][0])

        # History log check
        entries = hf_radar.load_history_entries(self.tmp, days=30)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["repo"], "test/model-1")

    def test_compute_sync_diff(self):
        snap_dir = self.tmp / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)

        snap1 = {
            "updated_at": "2026-10-31T00:00:00Z",
            "models": [
                {
                    "repo": "common/model",
                    "name": "common-model",
                    "fit_mode": "gpu",
                    "tps": 20,
                    "downloads": 1000,
                    "likes": 50,
                },
                {
                    "repo": "old/retired-model",
                    "name": "retired-model",
                    "fit_mode": "cpu",
                    "tps": 10,
                    "downloads": 500,
                    "likes": 20,
                },
            ],
        }
        (snap_dir / "2026-10-31.json").write_text(json.dumps(snap1), encoding="utf-8")

        snap2 = {
            "updated_at": "2026-11-01T00:00:00Z",
            "models": [
                {
                    "repo": "common/model",
                    "name": "common-model",
                    "fit_mode": "gpu",
                    "tps": 20,
                    "downloads": 1500,
                    "likes": 75,
                },
                {
                    "repo": "new/agentic-coder",
                    "name": "agentic-coder-q4",
                    "fit_mode": "gpu",
                    "tps": 35,
                    "downloads": 800,
                    "likes": 120,
                },
            ],
        }
        (snap_dir / "2026-11-01.json").write_text(json.dumps(snap2), encoding="utf-8")
        (self.tmp / "latest.json").write_text(json.dumps(snap2), encoding="utf-8")

        diff = hf_radar.compute_sync_diff(self.tmp)
        self.assertTrue(diff["has_previous"])
        self.assertEqual(diff["summary"]["new_count"], 1)
        self.assertEqual(diff["summary"]["removed_count"], 1)
        self.assertEqual(diff["summary"]["persisted_count"], 1)
        self.assertEqual(diff["summary"]["gpu_ready_new"], 1)
        self.assertEqual(diff["new_models"][0]["repo"], "new/agentic-coder")
        self.assertEqual(diff["removed_models"][0]["repo"], "old/retired-model")
        self.assertEqual(diff["top_movers"][0]["delta_downloads"], 500)
        self.assertEqual(diff["top_movers"][0]["delta_likes"], 25)

        rendered = hf_radar.render_history_diff(diff)
        self.assertIn("WHAT CHANGED SINCE LAST SYNC", rendered)
        self.assertIn("new/agentic-coder", rendered)
        self.assertIn("common/model", rendered)
        self.assertIn("old/retired-model", rendered)

    def test_render_dashboard_with_cluster_filter(self):
        data = {
            "updated_at": "2026-11-01T00:00:00Z",
            "models": [
                {
                    "repo": "test/coder-7b",
                    "name": "coder-7b-q4",
                    "quant": "Q4_K_M",
                    "size_mb": 4000.0,
                    "fit_mode": "gpu",
                    "tps": 20,
                    "clusters": ["coding", "chat"],
                },
                {
                    "repo": "test/chat-7b",
                    "name": "chat-7b-q4",
                    "quant": "Q4_K_M",
                    "size_mb": 4000.0,
                    "fit_mode": "gpu",
                    "tps": 20,
                    "clusters": ["chat"],
                },
            ],
        }
        text_coding = hf_radar.render_dashboard(data, cluster="coding", limit=10)
        self.assertIn("test/coder-7b", text_coding)
        self.assertNotIn("test/chat-7b", text_coding)

        text_all = hf_radar.render_dashboard(data, cluster="all", limit=10)
        self.assertIn("test/coder-7b", text_all)
        self.assertIn("test/chat-7b", text_all)


class TestRadarEvaluation(unittest.TestCase):
    def test_evaluate_repo_no_siblings(self):
        hw = hardware.Hw(
            ram_mb=49152,
            cores=14,
            gpu_kind="apple",
            gpu_name="Apple Silicon",
            vram_mb=0,
            gpu_usable=True,
        )
        res = hf_radar.evaluate_repo({"id": "some/repo"}, [], hw)
        self.assertIsNone(res)

    def test_evaluate_repo_valid_gguf(self):
        hw = hardware.Hw(
            ram_mb=49152,
            cores=14,
            gpu_kind="apple",
            gpu_name="Apple Silicon",
            vram_mb=0,
            gpu_usable=True,
        )
        meta = {
            "id": "author/test-7b-gguf",
            "modelId": "author/test-7b-gguf",
            "downloads": 12000,
            "likes": 340,
            "createdAt": "2026-10-15T00:00:00.000Z",
            "tags": ["gguf", "code"],
        }
        siblings = [
            {"rfilename": "test-7b-Q4_K_M.gguf", "size": 4500000000},
            {"rfilename": "test-7b-Q8_0.gguf", "size": 8000000000},
        ]
        res = hf_radar.evaluate_repo(meta, siblings, hw)
        self.assertIsNotNone(res)
        self.assertEqual(res["repo"], "author/test-7b-gguf")
        self.assertIn(res["quant"], ("Q8_0", "Q4_K_M"))
        self.assertEqual(res["fit_mode"], "gpu")
        self.assertGreater(res["tps"], 0)
        self.assertIn("clusters", res)
        self.assertIn("coding", res["clusters"])

    def test_download_urls_follow_the_HF_BASE_setting(self):
        """One resolve-URL builder (hub.hf_resolve_url): a mirror set by HF_BASE is used by the radar too."""
        hw = hardware.Hw(ram_mb=49152, cores=14, gpu_kind="apple", gpu_name="Apple Silicon", vram_mb=0, gpu_usable=True)
        meta = {"id": "author/test-7b-gguf", "downloads": 9, "likes": 0, "createdAt": "2026-10-15T00:00:00.000Z"}
        siblings = [{"rfilename": "test-7b-Q4_K_M.gguf", "size": 4500000000}]
        with mock.patch.object(hub, "HF_BASE", "https://mirror.example"):
            res = hf_radar.evaluate_repo(meta, siblings, hw)
            self.assertEqual(res["download_url"], "https://mirror.example/author/test-7b-gguf/resolve/main/test-7b-Q4_K_M.gguf")
            row = hf_radar._normalize_model_entry({"repo": "a/b", "file": "x.gguf"})
            self.assertEqual(row["download_url"], "https://mirror.example/a/b/resolve/main/x.gguf")


class TestRadarSync(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    @mock.patch("hf_radar.fetch_hf_repos")
    def test_sync_radar_mocked(self, mock_repos):
        mock_repos.return_value = [
            {
                "id": "test/model-gguf",
                "downloads": 500,
                "likes": 50,
                "createdAt": "2026-10-20T00:00:00Z",
                "siblings": [{"rfilename": "model-Q4_K_M.gguf", "size": 2000000000}],
            }
        ]
        hw = hardware.Hw(
            ram_mb=49152,
            cores=14,
            gpu_kind="apple",
            gpu_name="Apple Silicon",
            vram_mb=0,
            gpu_usable=True,
        )
        data = hf_radar.sync_radar(hw, hdir=self.tmp, max_repos=5)
        self.assertEqual(data["total_compatible"], 1)
        self.assertTrue((self.tmp / "latest.json").is_file())


class TestRadarSyncFetchesDetailsTogether(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def sync(self, workers):
        repos = [{"id": f"t/m{i}-7B-GGUF", "downloads": 500 - i, "likes": 1, "createdAt": "2026-12-01T00:00:00Z"} for i in range(9)]
        repos[3]["siblings"] = [{"rfilename": "m3-Q4_K_M.gguf", "size": 2_000_000_000}]     # one needs no detail request

        def details(rid):
            n = int(rid.split("/m")[1].split("-")[0])
            time.sleep(0.01 * (9 - n))
            if n == 5:
                return None                                                                 # no answer for this one
            return {"siblings": [{"rfilename": f"m{n}-Q4_K_M.gguf", "size": (n + 1) * 500_000_000}]}
        hw = hardware.Hw(ram_mb=49152, cores=14, gpu_kind="apple", gpu_name="Apple Silicon", vram_mb=0, gpu_usable=True)
        with mock.patch.object(hub, "HUB_WORKERS", workers), mock.patch.object(hf_radar, "fetch_hf_repos", return_value=repos), \
                mock.patch.object(hf_radar, "fetch_repo_details", details), mock.patch.object(hf_radar, "record_history"):
            return hf_radar.sync_radar(hw, hdir=self.tmp, max_repos=9)

    def test_same_models_in_the_same_order_as_one_by_one(self):
        want, got = self.sync(1), self.sync(4)
        self.assertGreater(len(want["models"]), 3)
        self.assertEqual([m["repo"] for m in got["models"]], [m["repo"] for m in want["models"]])
        self.assertEqual(got["models"], want["models"])
        self.assertEqual([m["repo"] for m in got["not_here"]], [m["repo"] for m in want["not_here"]])


def listing(tag, n, created="2026-12-01T00:00:00Z"):
    """n distinct public repos, each with one 2 GB Q4_K_M file (so no detail request is needed)."""
    return [{"id": f"{tag}/m{i}-7B-GGUF", "downloads": 1000 - i, "likes": 1, "createdAt": created,
             "siblings": [{"rfilename": f"m{i}-Q4_K_M.gguf", "size": 2_000_000_000}]} for i in range(n)]


class TestRadarHardwareNote(unittest.TestCase):
    """A sync saves the hardware its list was made for (hw_sig) and what changed since the last one (hw_note)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"STATE_FILE": str(self.tmp / "state")})
        env.start()
        self.addCleanup(env.stop)
        p = mock.patch("hf_radar.fetch_hf_repos", return_value=[
            {"id": "test/model-gguf", "downloads": 500, "likes": 50, "createdAt": "2026-10-20T00:00:00Z",
             "siblings": [{"rfilename": "model-Q4_K_M.gguf", "size": 2000000000}]}])
        p.start()
        self.addCleanup(p.stop)

    def test_a_sync_saves_the_hardware_and_says_what_changed(self):
        model_setup.save_hw(hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none"))         # the machine before
        now = hardware.Hw(ram_mb=49152, cores=14, gpu_kind="apple", gpu_name="Apple Silicon", vram_mb=0, gpu_usable=True)
        data = hf_radar.sync_radar(now, hdir=self.tmp, max_repos=5)
        self.assertEqual(data["hw_note"], "Memory 16 GB -> 48 GB, CPU cores 8 -> 14, Graphics card now usable")
        saved = json.loads((self.tmp / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["hw_sig"], now.sig())
        self.assertEqual(saved["hw_note"], data["hw_note"])
        snap = json.loads(next((self.tmp / "snapshots").glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(snap["hw_sig"], now.sig(), "the snapshot keeps the hardware too")

    def test_the_command_line_sync_says_what_changed(self):
        model_setup.save_hw(hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none"))
        now = hardware.Hw(ram_mb=49152, cores=14, gpu_kind="apple", gpu_name="Apple Silicon", vram_mb=0, gpu_usable=True)
        with mock.patch.dict(os.environ, {"LP_RADAR_DIR": str(self.tmp / "radar")}), \
                mock.patch.object(hardware, "detect_hw", return_value=now), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            hf_radar.main(["--sync"])
        self.assertIn("Your hardware changed: Memory 16 GB -> 48 GB", out.getvalue())

    def test_a_note_the_page_was_holding_is_put_in_the_sync(self):
        """The page notices a changed machine when it starts; the next sync carries that note (hw_note=)."""
        now = hardware.Hw(ram_mb=49152, cores=14, gpu_kind="apple", gpu_name="Apple Silicon", vram_mb=0, gpu_usable=True)
        data = hf_radar.sync_radar(now, hdir=self.tmp, max_repos=5, hw_note="Memory 16 GB -> 48 GB")
        self.assertEqual(data["hw_note"], "Memory 16 GB -> 48 GB")
        self.assertEqual(json.loads((self.tmp / "latest.json").read_text(encoding="utf-8"))["hw_note"], "Memory 16 GB -> 48 GB")

    def test_a_sync_on_the_same_hardware_says_nothing_new(self):
        now = hardware.Hw(ram_mb=49152, cores=14, gpu_kind="apple", gpu_name="Apple Silicon", vram_mb=0, gpu_usable=True)
        hf_radar.sync_radar(now, hdir=self.tmp, max_repos=5)
        data = hf_radar.sync_radar(now, hdir=self.tmp, max_repos=5)
        self.assertEqual(data["hw_note"], "")
        self.assertEqual(json.loads((self.tmp / "latest.json").read_text(encoding="utf-8"))["hw_note"], "")


class TestRadarSources(unittest.TestCase):
    """F3-F5: the radar asks every listing (recent, trending, downloads) and takes a fixed share of each."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        self.asked = []

    def sync(self, lists, **kw):
        def fake(sort="trendingScore", limit=40, search=None):
            self.asked.append(sort)
            return lists.get(sort)
        with mock.patch.object(hf_radar, "fetch_hf_repos", side_effect=fake):
            return hf_radar.sync_radar(self.hw, hdir=self.tmp, **kw)

    def full(self):
        return {"trendingScore": listing("t", 40), "createdAt": listing("r", 40), "downloads": listing("d", 40)}

    def test_sync_asks_for_recent_models_even_when_trending_is_full(self):
        self.sync(self.full())
        self.assertEqual(sorted(self.asked), ["createdAt", "downloads", "trendingScore"])

    def test_sync_takes_a_share_from_each_listing(self):
        out = self.sync(self.full())
        self.assertEqual({k: v["taken"] for k, v in out["sources"].items()},
                         {"createdAt": 15, "trendingScore": 10, "downloads": 5})
        self.assertEqual(out["total_scanned"], 30)
        owners = [m["repo"].split("/")[0] for m in out["models"]]
        self.assertEqual((owners.count("r"), owners.count("t"), owners.count("d")), (15, 10, 5))

    def test_a_repo_in_two_listings_is_counted_once(self):
        lists = self.full()
        lists["trendingScore"] = lists["createdAt"][:5] + lists["trendingScore"]     # the first 5 repeat the recent list
        out = self.sync(lists)
        ids = [m["repo"] for m in out["models"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(out["sources"]["trendingScore"]["taken"], 10, "its duplicates are skipped, not counted")
        self.assertEqual(out["total_scanned"], 30)

    def test_a_listing_that_fails_is_reported_and_the_others_are_used(self):
        lists = self.full()
        lists["createdAt"] = None                                                   # this request failed
        out = self.sync(lists)
        self.assertEqual(out["sources"]["createdAt"], {"ok": False, "taken": 0})
        self.assertEqual(out["sources_failed"], ["createdAt"])
        self.assertTrue(out["sources"]["trendingScore"]["ok"])
        self.assertGreater(len(out["models"]), 0)
        self.assertFalse(out["offline"])

    def test_the_newest_list_skips_repos_nobody_downloads(self):                            # review 5
        """Newest-first ranking would put a brand-new repo with 3 downloads on top; the same floor as setup applies."""
        lists = {"trendingScore": [], "downloads": [], "createdAt": [
            dict(listing("empty", 1, "2026-12-08T00:00:00Z")[0], downloads=3),
            dict(listing("used", 1, "2026-12-01T00:00:00Z")[0], downloads=500)]}
        out = self.sync(lists)
        self.assertEqual([m["repo"].split("/")[0] for m in out["models"]], ["used"])
        with mock.patch.dict(os.environ, {"MIN_DL": "1"}):
            out = self.sync(lists)
        self.assertEqual(len(out["models"]), 2, "MIN_DL is the same setting as in setup")

    def test_newest_first_within_the_models_that_run_well(self):
        lists = {"trendingScore": [], "downloads": [], "createdAt": [
            dict(listing("old", 1, "2026-03-01T00:00:00Z")[0], downloads=90000),
            dict(listing("new", 1, "2026-12-06T00:00:00Z")[0], downloads=900)]}
        out = self.sync(lists)
        self.assertEqual([m["repo"].split("/")[0] for m in out["models"]], ["new", "old"])


class TestRadarKeepsWhatDoesNotFit(unittest.TestCase):
    """F6, F8: a model too big for this machine stays in the data, with what it needs; speed follows the measurement."""

    def setUp(self):
        self.hw = hardware.Hw(ram_mb=8192, cores=4, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        self.meta = {"id": "o/Big-70B-GGUF", "downloads": 5000, "likes": 3, "createdAt": "2026-12-01T00:00:00Z",
                     "gguf": {"architecture": "llama", "total": 70e9, "context_length": 32768}}
        self.sibs = [{"rfilename": "Big-70B-Q4_K_M.gguf", "size": 40_000_000_000}]

    def test_a_model_too_big_here_is_kept_with_what_it_needs(self):
        row = hf_radar.evaluate_repo(self.meta, self.sibs, self.hw)
        self.assertIsNotNone(row)
        self.assertEqual((row["fit"], row["fit_mode"], row["tps"]), ("too-big", "no", 0))
        self.assertGreater(row["need_mb"], 40_000_000_000 // 1048576)
        self.assertEqual(row["repo"], "o/Big-70B-GGUF")

    def test_a_listing_with_no_gguf_file_is_still_dropped(self):
        self.assertIsNone(hf_radar.evaluate_repo(self.meta, [{"rfilename": "README.md", "size": 5}], self.hw))

    def test_sync_keeps_them_apart_from_the_models_that_run(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        lists = [dict(self.meta, siblings=self.sibs)] + listing("o", 1)
        with mock.patch.object(hf_radar, "fetch_hf_repos", return_value=lists):
            out = hf_radar.sync_radar(self.hw, hdir=tmp)
        self.assertEqual([m["repo"] for m in out["models"] if m["fit"] != "ok"], [])
        self.assertEqual([m["repo"] for m in out["not_here"]], ["o/Big-70B-GGUF"])
        self.assertEqual(out["total_compatible"], len(out["models"]))

    def test_radar_uses_the_speed_measured_on_this_machine(self):
        """F8: the radar's t/s moved with the saved measurement only for the catalog and weekly check, never for it."""
        import model_setup
        meta = {"id": "o/M-3B-GGUF", "downloads": 9, "likes": 0, "createdAt": "2026-12-01T00:00:00Z"}
        sibs = [{"rfilename": "M-3B-Q4_K_M.gguf", "size": 2_000_000_000}]
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"STATE_FILE": str(Path(d) / "state")}):
            default = hf_radar.evaluate_repo(meta, sibs, self.hw)["tps"]
            model_setup.state_set("eff_bw", 50000)
            model_setup.state_set("eff_mode", "cpu")
            measured = hf_radar.evaluate_repo(meta, sibs, self.hw)["tps"]
        self.assertEqual(measured, 50000 // (2_000_000_000 // 1048576))
        self.assertGreater(measured, default)


class TestRadarMain(unittest.TestCase):
    @mock.patch("hf_radar.load_latest")
    def test_main_cli_dashboard(self, mock_load):
        mock_load.return_value = {
            "updated_at": "2026-11-01T00:00:00Z",
            "models": [],
        }
        ret = hf_radar.main(["--cli", "--dashboard", "--cluster", "coding"])
        self.assertEqual(ret, 0)

    @mock.patch("hf_radar.compute_sync_diff")
    def test_main_cli_history(self, mock_diff):
        mock_diff.return_value = {
            "has_previous": True,
            "latest_sync": "2026-11-01T00:00:00Z",
            "previous_sync": "2026-10-31T00:00:00Z",
            "summary": {"new_count": 0, "removed_count": 0, "persisted_count": 0, "gpu_ready_new": 0},
            "new_models": [],
            "top_movers": [],
            "removed_models": [],
        }
        ret = hf_radar.main(["--history", "--cli"])
        self.assertEqual(ret, 0)

    @mock.patch("hf_radar.load_latest")
    def test_main_json(self, mock_load):
        mock_load.return_value = {
            "updated_at": "2026-11-01T00:00:00Z",
            "models": [],
        }
        ret = hf_radar.main(["--json"])
        self.assertEqual(ret, 0)

    @mock.patch("ui_server.serve")
    @mock.patch("hf_radar.load_latest")
    def test_main_ui_launch(self, mock_load, mock_serve):
        mock_load.return_value = {
            "updated_at": "2026-11-01T00:00:00Z",
            "models": [],
        }
        mock_serve.return_value = 0
        ret = hf_radar.main(["--ui", "--port", "9999", "--no-browser"])
        self.assertEqual(ret, 0)
        mock_serve.assert_called_once()
        _, kwargs = mock_serve.call_args
        self.assertEqual(kwargs.get("port"), 9999)
        self.assertEqual(kwargs.get("initial_hash"), "#radar")
        self.assertEqual(kwargs.get("open_browser"), False)


class TestAppRadarApi(unittest.TestCase):
    """Regression (rule 2): this used to read the real radar folder, the real hardware and, with no saved scan,
    the real Hugging Face, so it passed only on a machine that had synced before. Now everything is pinned."""

    def setUp(self):
        import model_setup
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict("os.environ", {"LP_RADAR_DIR": str(self.tmp / "radar"),
                                             "STATE_FILE": str(self.tmp / "state"), "MODELS_DIR": str(self.tmp / "m")})
        env.start()
        self.addCleanup(env.stop)
        hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=True)
        for target, value in ((model_setup, "detect_hw"), (hub, "http_json")):
            fake = (lambda: hw) if value == "detect_hw" else self.no_network
            p = mock.patch.object(target, value, fake)
            p.start()
            self.addCleanup(p.stop)
        old = [{"repo": "a/old-coder-GGUF", "name": "old-coder-Q4_K_M", "size_bytes": 2 << 30, "downloads": 10,
                "fit_mode": "gpu", "tps": 40, "clusters": ["coding"]}]
        new = old + [{"repo": "b/new-chat-GGUF", "name": "new-chat-Q4_K_M", "size_bytes": 3 << 30, "downloads": 5,
                      "fit_mode": "cpu", "tps": 9, "clusters": ["chat"]}]
        snaps = self.tmp / "radar" / "snapshots"
        snaps.mkdir(parents=True)
        for day, models in (("2026-10-31", old), ("2026-11-01", new)):
            (snaps / f"{day}.json").write_text(json.dumps({"updated_at": day + "T08:00:00Z", "models": models}))
        (self.tmp / "radar" / "latest.json").write_text(json.dumps({"updated_at": "2026-11-01T08:00:00Z", "models": new}))

    def no_network(self, url, timeout=25):
        raise AssertionError("tried to reach the network: " + url)

    def test_app_radar_clusters_and_history(self):
        import model_setup
        import ui_server

        app = ui_server.App(model_setup)
        data = app.radar()
        self.assertEqual(data["updated_at"], "2026-11-01T08:00:00Z")
        self.assertEqual(len(data["models"]), 2)
        for m in data["models"]:
            self.assertIn("clusters", m)
            self.assertIn("file", m)
            self.assertIn("download_url", m)

        coding_data = app.radar(cluster="coding")
        self.assertEqual([m["repo"] for m in coding_data["models"]], ["a/old-coder-GGUF"])

        hist = app.radar_history()
        self.assertIn("summary", hist)
        self.assertEqual([m["repo"] for m in hist["new_models"]], ["b/new-chat-GGUF"])
        self.assertIn("snapshots", hist)
        self.assertEqual(len(app.offered), 2)

        # Verify offered entries have exact file and download_url
        for mid, offer in app.offered.items():
            self.assertIn("file", offer)
            self.assertIn("files", offer)
            self.assertIn("download_url", offer)
            self.assertTrue(offer["download_url"].startswith("https://huggingface.co/"))

    def test_a_list_made_for_other_hardware_is_marked_stale(self):
        import ui_server

        app = ui_server.App(model_setup)
        latest = self.tmp / "radar" / "latest.json"
        data = json.loads(latest.read_text(encoding="utf-8"))
        self.assertFalse(app.radar().get("stale_hw"), "a list saved before hw_sig existed is not called stale")
        data["hw_sig"] = "1-0-none-0-4"                                         # a smaller machine made it
        latest.write_text(json.dumps(data), encoding="utf-8")
        self.assertTrue(app.radar()["stale_hw"])
        data["hw_sig"] = app.hw.sig()
        latest.write_text(json.dumps(data), encoding="utf-8")
        self.assertFalse(app.radar().get("stale_hw"))

    def test_app_snapshot_reflects_terminal_download(self):
        import model_setup
        import ui_server

        app = ui_server.App(model_setup)        # setUp pins the hardware and the state file
        # Mock active terminal download in model_setup state
        state_vals = {
            "dl_active": "1",
            "dl_state": "downloading",
            "dl_title": "Qwen2.5-Coder",
            "dl_repo": "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF",
            "dl_file": "qwen2.5-coder-7b-instruct-q8_0.gguf",
            "dl_done": "500000000",
            "dl_total": "1000000000",
        }
        with mock.patch.object(state, "all", return_value=state_vals):
            snap = app.snapshot()
            self.assertEqual(snap["state"], "downloading")
            self.assertEqual(snap["source"], "terminal")
            self.assertEqual(snap["done"], 500000000)
            self.assertEqual(snap["total"], 1000000000)
            self.assertEqual(snap["file"], "qwen2.5-coder-7b-instruct-q8_0.gguf")


class TestSyncOffline(unittest.TestCase):
    """A sync that reaches nothing must say so; the page used to show "No matching models" instead."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)

    def test_no_listing_means_offline_and_nothing_is_recorded(self):
        with mock.patch.object(hub, "http_json", return_value=None) as asked:          # every request failed
            out = hf_radar.sync_radar(self.hw, hdir=self.tmp)
        self.assertGreaterEqual(asked.call_count, 1, "the radar asked through hub.http_json (the patch is not vacuous)")
        self.assertTrue(out["offline"])
        self.assertEqual(out["models"], [])
        self.assertFalse((self.tmp / "latest.json").exists())

    def test_an_offline_sync_with_nothing_saved_has_no_date(self):
        """Offline, nothing evaluated and nothing saved: the page printed "Synced <today>" next to "no saved scan yet"
        because the answer was stamped with the current time. There was no sync, so there is no date."""
        with mock.patch.object(hub, "http_json", return_value=None):
            out = hf_radar.sync_radar(self.hw, hdir=self.tmp)
        self.assertTrue(out["offline"])
        self.assertEqual(out["models"], [])
        self.assertEqual(out["updated_at"], "")

    def test_an_offline_sync_hands_back_the_date_of_the_saved_scan(self):
        saved = {"updated_at": "2026-10-30T00:00:00Z", "models": [{"repo": "a/b-GGUF"}]}
        (self.tmp / "latest.json").write_text(json.dumps(saved), encoding="utf-8")
        with mock.patch.object(hub, "http_json", return_value=None):
            out = hf_radar.sync_radar(self.hw, hdir=self.tmp)
        self.assertTrue(out["offline"])
        self.assertEqual(out["updated_at"], "2026-10-30T00:00:00Z")

    def test_an_offline_sync_says_why_and_a_proxy_that_refuses_the_connection_is_not_gated(self):
        refused = urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))
        saved = {"updated_at": "2026-10-30T00:00:00Z", "models": [{"repo": "a/b-GGUF"}]}
        for name, held in (("nothing saved", None), ("a saved scan", saved)):
            if held:
                (self.tmp / "latest.json").write_text(json.dumps(held), encoding="utf-8")
            with mock.patch.object(hub, "http_get", side_effect=refused):
                out = hf_radar.sync_radar(self.hw, hdir=self.tmp)
            self.assertTrue(out["offline"], name)
            self.assertIn("network, firewall or proxy: Tunnel connection failed: 403 Forbidden", out["offline_why"], name)
            self.assertNotIn("gated", out["offline_why"], name)

    def test_an_answered_sync_has_no_offline_reason(self):
        with mock.patch.object(hub, "http_json", return_value=[]):
            out = hf_radar.sync_radar(self.hw, hdir=self.tmp)
        self.assertNotIn("offline_why", out)

    def test_an_answered_sync_with_no_matches_still_has_a_date(self):
        with mock.patch.object(hub, "http_json", return_value=[]):
            out = hf_radar.sync_radar(self.hw, hdir=self.tmp)
        self.assertFalse(out["offline"])
        self.assertTrue(out["updated_at"], "the Hub answered, so this is a real (empty) sync")

    def test_the_dashboard_does_not_print_an_empty_date(self):
        text = hf_radar.render_dashboard({"updated_at": "", "models": []})
        self.assertIn("Last Updated: unknown", text)

    def test_a_search_that_matches_nothing_is_not_offline(self):
        """Review finding: an answered request with no matches used to be reported as "could not reach the Hub"."""
        with mock.patch.object(hub, "http_json", return_value=[]):            # answered: zero results
            out = hf_radar.sync_radar(self.hw, hdir=self.tmp, search="no-such-model-xyz")
        self.assertFalse(out["offline"])
        self.assertEqual(out["models"], [])

    def test_fetch_tells_a_failed_request_from_an_empty_answer(self):
        with mock.patch.object(hub, "http_json", return_value=None) as asked:
            self.assertIsNone(hf_radar.fetch_hf_repos())
            self.assertEqual(asked.call_count, 1, "asked through hub.http_json, once")
        with mock.patch.object(hub, "http_json", return_value=[]) as asked:
            self.assertEqual(hf_radar.fetch_hf_repos(), [])
            self.assertEqual(asked.call_count, 1)

    def test_a_listing_that_came_back_is_not_offline(self):
        with mock.patch.object(hf_radar, "fetch_hf_repos", return_value=[{"id": "a/b-GGUF", "siblings": []}]):
            out = hf_radar.sync_radar(self.hw, hdir=self.tmp)
        self.assertFalse(out["offline"])


class TestRadarDownloadCli(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(hub, "published_hashes", lambda repo: PublishesAny())
        p.start()
        self.addCleanup(p.stop)

    @mock.patch("hf_radar.load_latest")
    @mock.patch("downloads.download_part", side_effect=downloads.Failed("network"))
    @mock.patch("downloads.local_path", return_value=(Path("m.gguf"), False))
    @mock.patch("state.update")
    def test_a_failed_download_names_the_command_that_really_resumes(self, _state, _path, _dl, load):
        load.return_value = {"models": [{"repo": "t/m", "file": "m.gguf", "size_bytes": 5}]}
        out = io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch.object(hf_radar.sys, "platform", "win32"), \
                mock.patch.object(hf_radar, "platform", types.SimpleNamespace(system=lambda: "Windows")):
            self.assertEqual(hf_radar.download_model_cli("t/m"), 1)
        text = out.getvalue()
        self.assertIn('launchpad.bat radar --download "t/m"', text)
        _dl.assert_called_once()
        self.assertNotIn("python3", text)
        self.assertNotIn("-C -", text, "curl cannot continue the app's .part file")


class TestDownloadCliResolvesTheRequestedFile(unittest.TestCase):
    """Review findings on the resume command the setup page shows (`radar --download REPO --file FILE`)."""

    DETAIL = {"id": "o/M-GGUF", "siblings": [
        {"rfilename": "M-Q4_K_M.gguf", "size": 400},
        {"rfilename": "M-Q8_0.gguf", "lfs": {"size": 800}},
    ]}

    def setUp(self):
        self.urls, self.calls, self.speed_calls = [], [], []
        hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        for target, attr, value in (
                (hardware, "detect_hw", lambda: hw),
                (hub, "http_json", self.fake_http),
                (hf_radar, "evaluate_repo", lambda meta, sibs, hw_: {"repo": meta["id"], "name": "M-Q8_0",
                                                                     "file": "M-Q8_0.gguf", "size_bytes": 800}),
                (downloads, "download_part", self.fake_part),
                (hub, "published_hashes", lambda repo: PublishesAny()),
                (downloads, "local_path", lambda repo, f, size: (Path(f), False)),
                (state, "update", lambda *a, **k: None),
                (bench, "record_installed", lambda *a, **k: None),
                (bench, "check_model_speed", self.fake_speed)):
            p = mock.patch.object(target, attr, value)
            p.start()
            self.addCleanup(p.stop)

    def fake_http(self, url, timeout=25):
        self.urls.append(url)
        return dict(self.DETAIL) if url.startswith("https://huggingface.co/api/models/o/M-GGUF") else None

    def fake_speed(self, path, size, hw):
        """The speed test the radar runs after a download (bench.check_model_speed); it fails on purpose (2 = no llama-bench)."""
        self.speed_calls.append(Path(path))
        return 2

    def fake_part(self, repo, f, size, expected, on_progress=None):
        self.calls.append((f, size))
        return Path(f)

    def run_cli(self, *args, cached=None, **kw):
        with mock.patch.object(hf_radar, "load_latest", return_value=cached), mock.patch("sys.stdout", io.StringIO()):
            return hf_radar.download_model_cli(*args, **kw)

    def test_a_model_that_does_not_fit_is_refused_with_the_numbers(self):                    # review 2
        miss = {"repo": "o/M-GGUF", "name": "M-Q8_0", "file": "M-Q8_0.gguf", "size_bytes": 800, "fit": "too-big",
                "need_mb": 40960}
        out = io.StringIO()
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(miss)), \
                mock.patch.object(hf_radar, "load_latest", return_value=None), mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 1)
        self.assertEqual(self.calls, [], "nothing is downloaded")
        text = out.getvalue()
        self.assertIn("too-big", text)
        self.assertIn("40960", text)                         # what it needs, next to what this machine has

    def test_a_split_model_with_an_unchecked_part_downloads_nothing(self):                  # review 3
        parts = [(f"M-Q8_0-0000{i}-of-00003.gguf", 100) for i in (1, 2, 3)]
        ev = {"repo": "o/M-GGUF", "name": "M-Q8_0", "file": parts[0][0], "size_bytes": 300, "files": parts, "fit": "ok"}
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(ev)), \
                mock.patch.object(hub, "published_hashes", lambda repo: {p: "0" * 64 for p, _ in parts[:2]}):
            self.assertEqual(self.run_cli("o/M-GGUF"), 1)
        self.assertEqual(self.calls, [], "part 3 has no checksum: no part is fetched")

    def test_progress_is_written_to_the_state_file_rarely_not_once_per_chunk(self):
        """Each state write rewrites the whole file, so a terminal download throttles its per-chunk progress."""
        writes = []
        parts = [(f"M-Q8_0-0000{i}-of-00002.gguf", 300) for i in (1, 2)]
        ev = {"repo": "o/M-GGUF", "name": "M-Q8_0", "file": parts[0][0], "size_bytes": 600, "files": parts, "fit": "ok"}

        at_part_start = []

        def many_chunks(repo, f, size, expected, on_progress=None):
            at_part_start.append(writes[-1])            # what the state file says when this part begins
            for done in range(1, size + 1):
                on_progress(done)
            return Path(f)
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(ev)), \
                mock.patch.object(downloads, "download_part", many_chunks), \
                mock.patch.object(state, "update", lambda m: writes.append(m.get("dl_done"))):
            self.assertEqual(self.run_cli("o/M-GGUF"), 0)
        self.assertEqual(len(self.speed_calls), 1, "the speed test after the download is the fake (bench.py)")
        chunk_writes = [w for w in writes if w not in (None, 0, 600)]
        self.assertGreaterEqual(len(chunk_writes), 1, "the first chunk is written so progress shows at once")
        self.assertLess(len(chunk_writes), 20, f"600 callbacks wrote {len(chunk_writes)} times")
        self.assertIn(600, writes, "the end is exact")
        self.assertEqual(at_part_start, [0, 300], "the file is exact at the end of part 1")

    def test_a_part_already_on_disk_is_counted_in_the_state_file(self):
        writes = []
        parts = [(f"M-Q8_0-0000{i}-of-00002.gguf", 300) for i in (1, 2)]
        ev = {"repo": "o/M-GGUF", "name": "M-Q8_0", "file": parts[0][0], "size_bytes": 600, "files": parts, "fit": "ok"}
        seen = []

        def download(repo, f, size, expected, on_progress=None):
            seen.append(writes[-1])
            return Path(f)
        have_first = lambda repo, f, size: (Path(f), f == parts[0][0])      # noqa: E731
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(ev)), \
                mock.patch.object(downloads, "local_path", have_first), \
                mock.patch.object(downloads, "download_part", download), \
                mock.patch.object(state, "update", lambda m: writes.append(m.get("dl_done"))):
            self.assertEqual(self.run_cli("o/M-GGUF"), 0)
        self.assertEqual(seen, [300], "part 1 was already there, so the file says 300 before part 2 starts")

    def test_with_no_radar_cache_the_metadata_url_is_right(self):
        """It requested .../api/models/models/REPO (HF_API already ends in /api/models), so a fresh checkout failed."""
        self.assertEqual(self.run_cli("o/M-GGUF", custom_file="M-Q4_K_M.gguf"), 0)
        self.assertTrue(self.urls)
        self.assertNotIn("/models/models/", " ".join(self.urls))

    def test_a_named_file_is_checked_against_its_own_size(self):
        """The radar picked Q8 (800 bytes); resuming the Q4 file (400 bytes) checked it against 800 and failed."""
        cached = {"models": [{"repo": "o/M-GGUF", "name": "M-Q8_0", "file": "M-Q8_0.gguf", "size_bytes": 800}]}
        self.assertEqual(self.run_cli("o/M-GGUF", custom_file="M-Q4_K_M.gguf", cached=cached), 0)
        self.assertEqual(self.calls, [("M-Q4_K_M.gguf", 400)])

    def test_without_a_named_file_the_chosen_one_keeps_its_size(self):
        self.assertEqual(self.run_cli("o/M-GGUF"), 0)
        self.assertEqual(self.calls, [("M-Q8_0.gguf", 800)])

    def test_a_refused_download_prints_no_banner_and_leaves_state_error(self):
        """The banner (and its "Starting download") comes after the checksum gate, so a refusal shows only itself."""
        parts = [(f"M-Q8_0-0000{i}-of-00003.gguf", 100) for i in (1, 2, 3)]
        ev = {"repo": "o/M-GGUF", "name": "M-Q8_0", "file": parts[0][0], "size_bytes": 300, "files": parts, "fit": "ok"}
        writes, out, err = [], io.StringIO(), io.StringIO()
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(ev)), \
                mock.patch.object(hub, "published_hashes", lambda repo: {p: "0" * 64 for p, _ in parts[:2]}), \
                mock.patch.object(state, "update", lambda m: writes.append(dict(m))), \
                mock.patch.object(hf_radar, "load_latest", return_value=None), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 1)
        self.assertEqual(self.calls, [])
        self.assertNotIn("TERMINAL DOWNLOAD", out.getvalue())
        self.assertNotIn("Download failed or interrupted", out.getvalue())
        self.assertIn(f"no SHA-256 checksum for {parts[2][0]}, so it cannot be checked", err.getvalue())
        self.assertEqual(writes[-1], {"dl_active": "0", "dl_state": "error"})

    def test_the_download_writes_the_state_the_page_shows_and_the_banner_comes_first(self):
        writes, out = [], io.StringIO()
        with mock.patch.object(state, "update", lambda m: writes.append(dict(m))), mock.patch("sys.stdout", out), \
                mock.patch.object(hf_radar, "load_latest", return_value=None):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 0)
        self.assertEqual(self.calls, [("M-Q8_0.gguf", 800)])
        self.assertEqual({k: writes[0][k] for k in ("dl_active", "dl_state", "dl_title", "dl_repo", "dl_file", "dl_done", "dl_total")},
                         {"dl_active": "1", "dl_state": "downloading", "dl_title": "M-Q8_0", "dl_repo": "o/M-GGUF",
                          "dl_file": "M-Q8_0.gguf", "dl_done": 0, "dl_total": 800})
        self.assertEqual([w["dl_state"] for w in writes if "dl_state" in w], ["downloading", "testing", "done"])
        self.assertIn("Starting download into models/", out.getvalue())

    def test_normalize_model_entry(self):
        m = {"repo": "author/model-name", "size_bytes": 1024}
        hf_radar._normalize_model_entry(m)
        self.assertEqual(m["file"], "model-name.gguf")
        self.assertEqual(m["files"], [("model-name.gguf", 1024)])
        self.assertEqual(m["download_url"], "https://huggingface.co/author/model-name/resolve/main/model-name.gguf")
        self.assertIn("clusters", m)

    @mock.patch("hf_radar.load_latest")
    @mock.patch("downloads.download_part")
    @mock.patch("downloads.local_path")
    @mock.patch("bench.record_installed")
    @mock.patch("bench.check_model_speed")
    @mock.patch("state.update")
    def test_download_model_cli(self, mock_state, mock_speed, mock_record, mock_path, mock_dl, mock_load):
        mock_load.return_value = {
            "updated_at": "2026-11-01T00:00:00Z",
            "models": [{
                "repo": "test/model",
                "name": "test-model-q4",
                "file": "test-model-q4.gguf",
                "files": [("test-model-q4.gguf", 5000)],
                "size_bytes": 5000,
                "quant": "Q4_K_M",
                "fit_mode": "gpu",
                "tps": 30,
            }],
        }
        mock_path.return_value = (Path("/tmp/models/test-model-q4.gguf"), False)
        mock_dl.return_value = Path("/tmp/models/test-model-q4.gguf")
        mock_speed.return_value = 0

        rc = hf_radar.download_model_cli("test/model")
        self.assertEqual(rc, 0)
        mock_dl.assert_called_once()
        mock_record.assert_called_once()
        mock_speed.assert_called_once()

    @mock.patch("hf_radar.download_model_cli")
    def test_main_download_flag(self, mock_cli_dl):
        mock_cli_dl.return_value = 0
        ret = hf_radar.main(["--download", "test/repo", "--file", "test.gguf"])
        self.assertEqual(ret, 0)
        mock_cli_dl.assert_called_once_with("test/repo", custom_file="test.gguf")


class TestDownloadCliSaysWhyThereWasNoAnswer(unittest.TestCase):
    """`radar --download` on a computer that cannot reach the Hub used to say "check if the repository is private or
    gated", which sends the user to the wrong place. The real hub.http_json runs here; only the GET is faked."""

    def http_error(self, code):
        """An answer of the site itself. Closed after the test: an HTTPError holds a temporary file."""
        e = urllib.error.HTTPError("https://huggingface.co/api/models/o/M-GGUF", code, "refused", {}, io.BytesIO(b""))
        self.addCleanup(e.close)
        return e

    def run_download(self, exc):
        hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        out = io.StringIO()
        with mock.patch.object(hardware, "detect_hw", lambda: hw), \
                mock.patch.object(hf_radar, "load_latest", return_value=None), \
                mock.patch.object(hub, "http_get", side_effect=exc), \
                mock.patch("sys.stdout", out):
            rc = hf_radar.download_model_cli("o/M-GGUF")
        return rc, out.getvalue()

    def test_download_of_an_unreachable_hub_says_network_not_private(self):
        for exc in (urllib.error.URLError(ConnectionRefusedError()),
                    urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))):
            rc, text = self.run_download(exc)
            self.assertEqual(rc, 1)
            self.assertNotIn("private or gated", text, repr(exc))
            self.assertNotIn("Verify repository name", text, repr(exc))
            self.assertIn("No answer from huggingface.co", text, repr(exc))
            self.assertIn("network, firewall or proxy", text, repr(exc))
            self.assertIn("try again on another network", text, repr(exc))

    def test_a_repository_the_site_says_is_not_found_or_private_keeps_that_advice(self):
        rc, text = self.run_download(self.http_error(404))
        self.assertEqual(rc, 1)
        self.assertIn("not found (misspelled, private or gated)", text)
        self.assertNotIn("network, firewall or proxy", text)
        rc, text = self.run_download(self.http_error(403))
        self.assertIn("private or gated", text)
        self.assertNotIn("network, firewall or proxy", text)

    def test_an_answer_without_a_usable_gguf_still_says_to_check_the_name(self):
        """The Hub answered; there was just nothing to download: that is where "check the name" belongs."""
        hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        out = io.StringIO()
        with mock.patch.object(hardware, "detect_hw", lambda: hw), \
                mock.patch.object(hf_radar, "load_latest", return_value=None), \
                mock.patch.object(hub, "http_get", return_value=json.dumps({"id": "o/M-GGUF", "siblings": []})), \
                mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 1)
        self.assertIn("Verify repository name", out.getvalue())
        self.assertNotIn("No answer from", out.getvalue())


if __name__ == "__main__":
    unittest.main()
