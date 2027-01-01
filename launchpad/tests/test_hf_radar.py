"""Tests for utils/hf_radar.py, `launchpad radar`: the New models list in a terminal (read from the barometer's
snapshot) and the terminal download. Offline: the Hub and the download are faked."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))

import barometer
import barometer_fixture
import bench
import compare
import downloads
import hardware
import hf_radar
import hub
import model_setup
import state
from fakes import running_comparison
from fakes import PublishesAny


class TestHttpJson(unittest.TestCase):
    """`radar --download` reads a repo's file list through hub.http_json (one reader, one size cap, one redirect rule)."""

    def test_a_reply_larger_than_the_limit_is_not_read_whole(self):
        """Security: a hostile or broken server could send an endless reply; at most JSON_LIMIT bytes are read."""
        class Reply(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(hub, "JSON_LIMIT", 100):
            with mock.patch.object(hub, "urlopen", return_value=Reply(b'{"id": "' + b"x" * 500 + b'"}')) as opener:
                self.assertIsNone(hf_radar.fetch_repo_details("o/M"))
                self.assertGreaterEqual(opener.call_count, 1, "the radar's request went through hub.urlopen")
            with mock.patch.object(hub, "urlopen", return_value=Reply(b'{"id": "o/M"}')) as opener:
                self.assertEqual(hf_radar.fetch_repo_details("o/M"), {"id": "o/M"})
                self.assertGreaterEqual(opener.call_count, 1)

    def test_a_redirect_to_plain_http_is_refused_for_radar_fetches(self):
        """The radar gets the same rule as every other fetch: a redirect may not leave https."""
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/ok/"):
                    body = b'{"id": 1}'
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
            self.assertIsNone(hf_radar.fetch_repo_details("o/M"), "a redirect to http must not be followed")
        with mock.patch.object(hf_radar, "HF_API", base + "/ok"):
            self.assertEqual(hf_radar.fetch_repo_details("o/M"), {"id": 1}, "a direct answer still works")


class TestRadarList(unittest.TestCase):
    """`launchpad radar` shows the barometer's saved list: the same views, filters and sorts as the New models page
    (barometer.select), and opens that page when no list option is given."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.serve_calls = []
        for p in (mock.patch.dict(os.environ, {"LP_RADAR_DIR": str(self.tmp)}),
                  mock.patch.object(hardware, "detect_hw", lambda: barometer_fixture.HW),
                  mock.patch.object(hf_radar.ui_server, "serve",
                                    lambda ms, **kw: self.serve_calls.append(kw) or 0)):
            p.start()
            self.addCleanup(p.stop)
        self.snap = barometer_fixture.snapshot()
        barometer._write(self.snap)

    def run_main(self, *argv):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            rc = hf_radar.main(list(argv))
        return rc, out.getvalue()

    def names(self, text):
        return [m.group(1) for m in re.finditer(r"^\s+\d+\. (.+)$", text, re.M)]

    def want(self, **kw):
        return [r["name"] for r in barometer.select(self.snap, **kw)]

    def test_no_option_opens_the_new_models_page(self):
        rc, out = self.run_main()
        self.assertEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertEqual(self.serve_calls[0]["initial_hash"], "barometer")
        self.run_main("--no-browser", "--port", "9000")
        self.assertEqual((self.serve_calls[1]["port"], self.serve_calls[1]["open_browser"]), (9000, False))

    def test_list_prints_what_runs_here_in_the_page_order_with_its_verdict(self):
        rc, out = self.run_main("--list")
        self.assertEqual(rc, 0)
        self.assertEqual(self.serve_calls, [], "a printed list opens no page")
        self.assertTrue(out.startswith("Runs on this computer (list from "), out)
        self.assertEqual(self.names(out), self.want(view="runs"))
        self.assertIn("     Runs well · about 10 tokens/s (estimate)\n", out)
        self.assertIn("     Slow · Runs, but slowly: about 2 tokens/s (estimate)\n", out)
        self.assertIn("good for coding, chat · mixture of experts", out)
        self.assertIn("Q4_K_M, 4.6 GB (estimated)", out, "a size guessed from the parameter count says so")
        for old_spelling in ("--cli", "--dashboard"):
            self.assertEqual(self.run_main(old_spelling)[1], out)

    def test_the_list_is_printed_to_standard_output(self):
        """Not captured on purpose: test_harness checks that run.py --quiet hides what a passing test prints."""
        self.assertEqual(hf_radar.main(["--list", "--limit", "1"]), 0)

    def test_every_filter_and_sort_is_the_pages(self):
        cases = [(("--family", "qwen"), {"family": "qwen"}), (("--good-for", "reasoning"), {"good_for": "reasoning"}),
                 (("--cluster", "coding"), {"good_for": "coding"}), (("--cluster", "all"), {}),
                 (("--moe",), {"moe": True}), (("--search", "mistral instruct"), {"search": "mistral instruct"}),
                 (("--sort", "fastest"), {"sort": "fastest"}), (("--view", "trending"), {"view": "trending"}),
                 (("--view", "europe", "--sort", "name"), {"view": "europe", "sort": "name"}),
                 (("--view", "makers", "--limit", "100"), {"view": "makers"}), (("--gpu-only",), {"gpu_only": True})]
        for argv, kw in cases:
            rc, out = self.run_main("--list", *argv)
            self.assertEqual(rc, 0, argv)
            self.assertEqual(self.names(out), self.want(**dict({"view": "runs"}, **kw))[:100 if "--limit" in argv else 15], argv)
        self.assertIn("Nothing matches", self.run_main("--gpu-only")[1], "a filter alone prints the list")

    def test_hub_searches_all_of_hugging_face_and_prints_the_rows_like_the_list(self):
        """--hub TEXT asks Hugging Face itself (barometer.search), for a model no list follows, rated the same way."""
        first = self.snap["rows"][next(iter(self.snap["rows"]))]
        row = dict(first, name="prism-ml/Bonsai-8B", best=dict(first.get("best") or {}, quant_note="A 1-bit file: see this."))
        got = []

        def fake(query, hw, **k):
            got.append((query, hw))
            return {"state": "done", "rows": [row], "looked": [], "message": "1 model on Hugging Face matches \"bonsai\".",
                    "requests": 2, "query": query}
        with mock.patch.object(barometer, "search", fake):
            rc, out = self.run_main("--hub", "bonsai")
            self.assertEqual(rc, 0)
            self.assertEqual(got, [("bonsai", barometer_fixture.HW)])
            self.assertIn('1 model on Hugging Face matches "bonsai".', out)
            self.assertEqual(self.names(out), ["prism-ml/Bonsai-8B"])
            self.assertNotIn("list from", out, "a search is not the saved list")
            self.assertIn("     A 1-bit file: see this.\n", out, "what to know before running it")
            self.assertEqual([r["name"] for r in json.loads(self.run_main("--hub", "bonsai", "--json")[1])], ["prism-ml/Bonsai-8B"])
        self.assertEqual(self.serve_calls, [])

    def test_hub_says_why_when_it_cannot_search(self):
        for answer, rc in (({"state": "offline", "rows": [], "message": "No answer from Hugging Face."}, 1),
                           ({"state": "error", "rows": [], "message": "Use letters, digits"}, 2)):
            with mock.patch.object(barometer, "search", lambda q, hw, **k: dict(answer, looked=[], requests=0, query=q)):
                code, out = self.run_main("--hub", "x")
            self.assertEqual(code, rc)
            self.assertIn(answer["message"], out)

    def test_json_is_the_selected_rows(self):
        rc, out = self.run_main("--json", "--family", "gemma")
        self.assertEqual(rc, 0)
        self.assertEqual([r["key"] for r in json.loads(out)], [r["key"] for r in barometer.select(self.snap, family="gemma")])

    def test_limit_says_how_many_more(self):
        out = self.run_main("--list", "--limit", "2")[1]
        self.assertEqual(len(self.names(out)), 2)
        self.assertIn(f"... and {len(self.want(view='runs')) - 2} more (--limit {len(self.want(view='runs'))} shows all)", out)

    def test_with_no_list_saved_it_says_how_to_get_one(self):
        (self.tmp / "barometer" / "latest.json").unlink()
        with mock.patch.object(hf_radar.platform, "system", lambda: "Linux"):
            rc, out = self.run_main("--list")
        self.assertEqual(rc, 1)
        self.assertIn("No list saved yet. ./launchpad.sh radar --refresh asks Hugging Face", out)

    def test_refresh_asks_the_barometer_once_then_prints(self):
        calls = []

        def refresh(hw):
            calls.append(hw)
            return {"state": "done", "message": "Updated with 18 requests to Hugging Face."}
        with mock.patch.object(barometer, "refresh", refresh):
            for flag in ("--refresh", "--sync"):
                rc, out = self.run_main(flag)
                self.assertEqual(rc, 0)
                self.assertIn("Updated with 18 requests to Hugging Face.", out)
                self.assertIn("Runs on this computer", out)
        self.assertEqual(calls, [barometer_fixture.HW] * 2)

    def test_changes_say_why_there_is_nothing_to_compare_or_what_moved(self):
        rc, out = self.run_main("--changes")
        self.assertEqual(rc, 0)
        self.assertIn("first refresh", out)
        prev = json.loads(json.dumps(self.snap))
        prev["lists"]["trending"] = [prev["lists"]["trending"][1], prev["lists"]["trending"][0]]   # R1, coder
        moved = dict(self.snap, movers=barometer.movers(prev, self.snap))
        barometer._write(moved)
        for flag in ("--changes", "--history", "--diff"):
            out = self.run_main(flag)[1]
            self.assertIn("What changed since the refresh before", out)
            self.assertIn("New in a list (1):", out)
            self.assertIn("mistralai/Ministral-3-8B-Instruct  (Hugging Face, trending, #3)", out)
            self.assertIn("Moved up (1):", out)
            self.assertIn("Qwen/Qwen3-Coder-30B-A3B-Instruct  (Hugging Face, trending, #2 to #1)", out)
            self.assertIn("Moved down (1):", out)
            self.assertIn("deepseek-ai/DeepSeek-R1-Distill-Qwen-7B  (Hugging Face, trending, #1 to #2)", out)
        self.run_main("--changes", "--ui")
        self.assertEqual(self.serve_calls[-1]["initial_hash"], "barometer#changes")

    def test_a_list_rated_for_other_hardware_says_so(self):
        other = hardware.Hw(ram_mb=65536, cores=16, gpu_kind="none")
        with mock.patch.object(hardware, "detect_hw", lambda: other):
            out = self.run_main("--list")[1]
        self.assertIn("This list was rated for other hardware: --refresh rates it for this computer.", out)
        self.assertNotIn("other hardware", self.run_main("--list")[1])

    def test_the_old_snapshot_options_are_gone_not_ignored(self):
        with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as e:
            hf_radar.main(["--base", "2026-01-01"])
        self.assertEqual(e.exception.code, 2, "the radar's dated snapshots are gone: --base is refused, not ignored")

class TestRadarDownloadCli(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(hub, "published_hashes", lambda repo: PublishesAny())
        p.start()
        self.addCleanup(p.stop)

    @mock.patch("hf_radar.evaluate_repo", return_value={"repo": "t/m", "name": "m", "file": "m.gguf",
                                                        "files": [("m.gguf", 5)], "size_bytes": 5, "fit": "ok"})
    @mock.patch("hf_radar.fetch_repo_details", return_value={"id": "t/m", "siblings": []})
    @mock.patch("downloads.download_part", side_effect=downloads.Failed("network"))
    @mock.patch("downloads.models_dir")
    @mock.patch("state.update")
    def test_a_failed_download_names_the_command_that_really_resumes(self, _state, _path, _dl, _details, _ev):
        _path.return_value = Path(self.enterContext(tempfile.TemporaryDirectory()))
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

    Q4_SIZE = 400 * 1024**2
    Q8_SIZE = 800 * 1024**2
    DETAIL = {"id": "o/M-GGUF", "siblings": [
        {"rfilename": "M-Q4_K_M.gguf", "size": Q4_SIZE},
        {"rfilename": "M-Q8_0.gguf", "lfs": {"size": Q8_SIZE}},
    ]}

    def setUp(self):
        self.urls, self.calls, self.speed_calls = [], [], []
        self.models = Path(self.enterContext(tempfile.TemporaryDirectory()))
        hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        for target, attr, value in (
                (hardware, "detect_hw", lambda: hw),
                (hub, "http_json", self.fake_http),
                (bench, "tps_fn", lambda hw: lambda size, mode: 20 if size == self.Q4_SIZE else 10),
                (downloads, "download_part", self.fake_part),
                (hub, "published_hashes", lambda repo: PublishesAny()),
                (downloads, "models_dir", lambda: self.models),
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

    def test_no_download_starts_while_a_comparison_runs(self):
        out = io.StringIO()
        with running_comparison(), mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 1)
        self.assertEqual((self.calls, self.speed_calls), ([], []), "nothing is fetched and nothing is loaded")
        self.assertIn("A model comparison or a blind test is running.", out.getvalue())
        self.assertEqual(self.run_cli("o/M-GGUF"), 0, "it works when the comparison has ended")

    def test_no_comparison_starts_while_the_downloaded_model_is_speed_tested(self):
        said = []

        def speed(path, size, hw):
            run = compare.Comparison([("a.gguf", "A"), ("b.gguf", "B")], find_server=lambda: ["llama-server"],
                                     environ={}, system="Linux")
            with mock.patch.object(compare.Comparison, "_run", lambda self: None):
                said.append(run.start().get("error", ""))
            return 2
        with mock.patch.object(bench, "check_model_speed", speed):
            self.assertEqual(self.run_cli("o/M-GGUF"), 0)
        self.assertIn("model download", said[0])

    def test_occupied_download_name_uses_the_repository_prefix(self):
        name = "M-Q4_K_M.gguf"
        occupied = self.models / name
        occupied.write_bytes(b"other model")
        with mock.patch.object(downloads, "download_part", side_effect=self.fake_part) as download:
            self.assertEqual(self.run_cli("o/M-GGUF", custom_file=name), 0)
        self.assertEqual(download.call_args.kwargs["prefix"], 1)
        self.assertEqual(occupied.read_bytes(), b"other model")

    def fake_part(self, repo, f, size, expected, on_progress=None, revision="", *, prefix=0):
        self.calls.append((f, size))
        return downloads.local_path(repo, f, size, prefix=prefix)[0] if prefix else Path(f)

    def run_cli(self, *args, **kw):
        with mock.patch("sys.stdout", io.StringIO()):
            return hf_radar.download_model_cli(*args, **kw)

    def test_a_model_that_does_not_fit_is_refused_with_the_numbers(self):                    # review 2
        miss = {"repo": "o/M-GGUF", "name": "M-Q8_0", "file": "M-Q8_0.gguf", "size_bytes": 800, "fit": "too-big",
                "need_mb": 40960}
        out = io.StringIO()
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(miss)), \
                mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 1)
        self.assertEqual(self.calls, [], "nothing is downloaded")
        text = out.getvalue()
        self.assertIn("too-big", text)
        self.assertIn("40960", text)                         # what it needs, next to what this machine has

    def test_a_file_that_nearly_fills_memory_is_fit_close(self):
        limit = barometer_fixture.HW.ram_mb * 60 // 100 * 95 // 100
        real = hf_radar.evaluate_repo({"id": "o/M-GGUF", "gguf": {"architecture": "llama", "total": 8 * 10 ** 9}},
                                      [{"rfilename": "M-Q4_K_M.gguf", "size": (limit - 500) * 1048576}],
                                      barometer_fixture.HW)
        self.assertEqual(real["fit"], "close", real)
        self.assertIn("close other programs", real["note"])

    def test_a_cut_down_file_is_not_fit_ok_but_is_downloaded_with_the_note(self):
        parts = [("M-9B-IQ2_XXS.gguf", 3 * 10 ** 9)]
        real = hf_radar.evaluate_repo({"id": "o/M-GGUF", "gguf": {"architecture": "llama", "total": 9 * 10 ** 9}},
                                      [{"rfilename": parts[0][0], "size": parts[0][1]}], barometer_fixture.HW)
        self.assertEqual(real["fit"], "squeezed")
        self.assertIn("4 bits", real["note"])
        ev = dict(real, size_bytes=300, files=[(parts[0][0], 300)])
        out = io.StringIO()
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(ev)), \
                mock.patch.object(hub, "published_hashes", lambda repo: {parts[0][0]: "0" * 64}), \
                mock.patch.object(downloads, "download_part", lambda repo, f, size, expected, on_progress=None: Path(f)), \
                mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 0)
        self.assertIn("4 bits", out.getvalue())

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
        (self.models / parts[0][0]).write_bytes(b"x" * 300)
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(ev)), \
                mock.patch.object(downloads, "download_part", download), \
                mock.patch.object(state, "update", lambda m: writes.append(m.get("dl_done"))):
            self.assertEqual(self.run_cli("o/M-GGUF"), 0)
        self.assertEqual(seen, [300], "part 1 was already there, so the file says 300 before part 2 starts")

    def test_the_metadata_url_is_right(self):
        """It requested .../api/models/models/REPO (HF_API already ends in /api/models), so a fresh checkout failed."""
        self.assertEqual(self.run_cli("o/M-GGUF", custom_file="M-Q4_K_M.gguf"), 0)
        self.assertTrue(self.urls)
        self.assertNotIn("/models/models/", " ".join(self.urls))

    def test_a_named_file_is_checked_against_its_own_size(self):
        """The Q4 file keeps its size even when Q8 would be the automatic choice."""
        self.assertEqual(self.run_cli("o/M-GGUF", custom_file="M-Q4_K_M.gguf"), 0)
        self.assertEqual(self.calls, [("M-Q4_K_M.gguf", self.Q4_SIZE)])

    def test_without_a_named_file_the_chosen_one_keeps_its_size(self):
        self.assertEqual(self.run_cli("o/M-GGUF"), 0)
        self.assertEqual(self.calls, [("M-Q8_0.gguf", self.Q8_SIZE)])

    def test_explicit_download_refuses_a_file_that_is_too_big_or_too_slow(self):
        for size, tps, reason in ((20 * 1024**3, 10, "too-big"), (2 * 1024**3, 2, "too-slow")):
            with self.subTest(reason=reason):
                requested = "M-F16.gguf"
                detail = dict(self.DETAIL, siblings=[*self.DETAIL["siblings"], {"rfilename": requested, "size": size}])
                out = io.StringIO()
                with mock.patch.object(hf_radar, "fetch_repo_details", return_value=detail), \
                        mock.patch.object(bench, "tps_fn", return_value=lambda n, mode: tps if n == size else 20), \
                        mock.patch("sys.stdout", out):
                    self.assertEqual(hf_radar.download_model_cli("o/M-GGUF", custom_file=requested), 1)
                self.assertIn(requested, out.getvalue())
                self.assertIn(reason, out.getvalue())
                self.assertEqual(self.calls, [])

    def test_resolve_url_for_a_nested_later_shard_downloads_and_records_the_whole_model(self):
        parts = [(f"quants/Q4/M-Q4_K_M-0000{i}-of-00002.gguf", self.Q4_SIZE // 2) for i in (1, 2)]
        detail = dict(self.DETAIL, siblings=[*self.DETAIL["siblings"],
                     *({"rfilename": f, "size": size} for f, size in reversed(parts))])
        url = f"https://huggingface.co/o/M-GGUF/resolve/main/{parts[1][0]}?download=true"
        out = io.StringIO()
        with mock.patch.object(hf_radar, "fetch_repo_details", return_value=detail), \
                mock.patch.object(bench, "record_installed") as record, \
                mock.patch.object(bench, "check_model_speed", return_value=2) as benchmark, \
                mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.main(["--download", url]), 0)
        self.assertEqual(self.calls, parts)
        record.assert_called_once_with("M-Q4_K_M", "o/M-GGUF", self.Q4_SIZE)
        self.assertEqual(benchmark.call_args.args[:2], (Path(parts[0][0]), self.Q4_SIZE))
        self.assertIn(parts[0][0], out.getvalue())
        self.assertIn("Quantization:    Q4_K_M", out.getvalue())
        self.assertIn("~20 tok/s", out.getvalue())

    def test_the_speed_test_is_skipped_while_a_model_is_served(self):
        out, saved = io.StringIO(), {}
        with mock.patch.dict(os.environ, {"STATE_FILE": str(self.models / "state")}), state.serve_lock(), \
                mock.patch.object(state, "update", saved.update), mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 0)
        self.assertEqual(self.speed_calls, [])
        self.assertEqual((saved["dl_active"], saved["dl_state"], saved["dl_bench"]), ("0", "done", "busy"))
        self.assertIn("speed test was skipped", out.getvalue())
        self.assertNotIn("Speed test result", out.getvalue())

    def test_explicit_download_checks_every_shard_before_fetching_any(self):
        parts = [(f"nested/M-Q4_K_M-0000{i}-of-00002.gguf", self.Q4_SIZE // 2) for i in (1, 2)]
        detail = dict(self.DETAIL, siblings=[{"rfilename": f, "size": size} for f, size in parts])
        err = io.StringIO()
        with mock.patch.object(hf_radar, "fetch_repo_details", return_value=detail), \
                mock.patch.object(hub, "published_hashes", return_value={parts[0][0]: "0" * 64}), \
                mock.patch("sys.stderr", err):
            self.assertEqual(self.run_cli("o/M-GGUF", custom_file=parts[0][0]), 1)
        self.assertIn(f"no SHA-256 checksum for {parts[1][0]}", err.getvalue())
        self.assertEqual(self.calls, [])

    def test_resolve_url_only_accepts_a_non_main_revision_that_matches_the_catalog(self):
        file = "M-Q4_K_M.gguf"
        revision = "a" * 40
        url = f"https://huggingface.co/o/M-GGUF/resolve/{revision}/{file}"
        with mock.patch.object(model_setup, "catalog_pin", return_value=None):
            self.assertEqual(self.run_cli(url), 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.urls, [])
        pinned = (revision, {file: "b" * 64})
        with mock.patch.object(model_setup, "catalog_pin", return_value=pinned), \
                mock.patch.object(hub, "published_hashes", return_value=pinned[1]), \
                mock.patch.object(downloads, "download_part", side_effect=self.fake_part) as download:
            self.assertEqual(self.run_cli(url), 0)
        self.assertEqual(download.call_args.kwargs["revision"], revision)
        self.assertTrue(self.urls[0].endswith(f"/revision/{revision}?blobs=true"))

    def test_explicit_download_refuses_a_missing_file_and_an_incomplete_shard_group(self):
        shard = "nested/M-F16-00001-of-00002.gguf"
        detail = dict(self.DETAIL, siblings=[*self.DETAIL["siblings"], {"rfilename": shard, "size": self.Q4_SIZE}])
        with mock.patch.object(hf_radar, "fetch_repo_details", return_value=detail):
            for requested in ("missing.gguf", shard):
                self.assertEqual(self.run_cli("o/M-GGUF", custom_file=requested), 1)
        self.assertEqual(self.calls, [])

    def test_a_refused_download_prints_no_banner_and_leaves_state_error(self):
        """The banner (and its "Starting download") comes after the checksum gate, so a refusal shows only itself."""
        parts = [(f"M-Q8_0-0000{i}-of-00003.gguf", 100) for i in (1, 2, 3)]
        ev = {"repo": "o/M-GGUF", "name": "M-Q8_0", "file": parts[0][0], "size_bytes": 300, "files": parts, "fit": "ok"}
        writes, out, err = [], io.StringIO(), io.StringIO()
        with mock.patch.object(hf_radar, "evaluate_repo", lambda meta, sibs, hw_: dict(ev)), \
                mock.patch.object(hub, "published_hashes", lambda repo: {p: "0" * 64 for p, _ in parts[:2]}), \
                mock.patch.object(state, "update", lambda m: writes.append(dict(m))), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 1)
        self.assertEqual(self.calls, [])
        self.assertNotIn("TERMINAL DOWNLOAD", out.getvalue())
        self.assertNotIn("Download failed or interrupted", out.getvalue())
        self.assertIn(f"no SHA-256 checksum for {parts[2][0]}, so it cannot be checked", err.getvalue())
        self.assertEqual(writes[-1], {"dl_active": "0", "dl_state": "error"})

    def test_the_download_writes_the_state_the_page_shows_and_the_banner_comes_first(self):
        writes, out = [], io.StringIO()
        with mock.patch.object(state, "update", lambda m: writes.append(dict(m))), mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 0)
        self.assertEqual(self.calls, [("M-Q8_0.gguf", self.Q8_SIZE)])
        self.assertEqual({k: writes[0][k] for k in ("dl_active", "dl_state", "dl_title", "dl_repo", "dl_file", "dl_done", "dl_total")},
                         {"dl_active": "1", "dl_state": "downloading", "dl_title": "M-Q8_0", "dl_repo": "o/M-GGUF",
                          "dl_file": "M-Q8_0.gguf", "dl_done": 0, "dl_total": self.Q8_SIZE})
        self.assertEqual([w["dl_state"] for w in writes if "dl_state" in w], ["downloading", "testing", "done"])
        self.assertIn("Starting download into models/", out.getvalue())

    @mock.patch("hf_radar.download_model_cli")
    def test_main_download_flag(self, mock_cli_dl):
        mock_cli_dl.return_value = 0
        ret = hf_radar.main(["--download", "test/repo", "--file", "test.gguf"])
        self.assertEqual(ret, 0)
        mock_cli_dl.assert_called_once_with("test/repo", custom_file="test.gguf")


class TestDownloadCliSaysWhyThereWasNoAnswer(unittest.TestCase):
    """`radar --download` on a computer that cannot reach the Hub says why, not "check if the repository is private or
    gated", which would send the user to the wrong place. The real hub.http_json runs here; only the GET is faked."""

    def http_error(self, code):
        """An answer of the site itself. Closed after the test: an HTTPError holds a temporary file."""
        e = urllib.error.HTTPError("https://huggingface.co/api/models/o/M-GGUF", code, "refused", {}, io.BytesIO(b""))
        self.addCleanup(e.close)
        return e

    def run_download(self, exc):
        hw = hardware.Hw(ram_mb=16384, cores=8, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False)
        out = io.StringIO()
        with mock.patch.object(hardware, "detect_hw", lambda: hw), \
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
                mock.patch.object(hub, "http_get", return_value=json.dumps({"id": "o/M-GGUF", "siblings": []})), \
                mock.patch("sys.stdout", out):
            self.assertEqual(hf_radar.download_model_cli("o/M-GGUF"), 1)
        self.assertIn("Verify repository name", out.getvalue())
        self.assertNotIn("No answer from", out.getvalue())


if __name__ == "__main__":
    unittest.main()
