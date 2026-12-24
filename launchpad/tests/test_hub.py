"""Tests for utils/hub.py: the one module that opens connections to Hugging Face (and reads the Ollama listing).

No network: every opener is faked, or it is a throw-away server on 127.0.0.1. Python standard library only.
The tests of the pieces that moved here from model_setup (A1b) keep their old names; they patch `hub.*` because that
is where the code looks the names up.
"""
import hashlib
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
UTILS = HERE.parent / "utils"
sys.path.insert(0, str(UTILS))
import hub  # noqa: E402
import model_setup as ms  # noqa: E402

MOVED = ("HF_API", "HF_BASE", "HF_FILE", "USER_AGENT", "hf_name_ok", "hf_account_ok", "hf_resolve_url", "redirect_ok",
         "_HttpsOnly", "_HTTPS", "urlopen", "JSON_LIMIT", "http_get", "http_json", "HUB_WORKERS", "fetch_many",
         "TEXT_LIMIT", "http_text", "HEADER_BYTES", "http_open", "_hash_memo", "hash_session", "published_hashes",
         "hashes_of", "published_sha256", "files_without_checksum", "fetch_file")


class _Answer:
    """A stand-in for an open HTTP response: reads at most the number of bytes it is asked for."""

    def __init__(self, body: bytes, status: int = 200):
        self.body, self.status = body, status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return self.body if n is None or n < 0 else self.body[:n]


class TestHubIsALowLayer(unittest.TestCase):
    def test_model_setup_re_exports_the_very_same_objects(self):
        for name in MOVED:
            with self.subTest(name):
                self.assertTrue(hasattr(hub, name), f"hub.{name} is missing")
                self.assertIs(getattr(ms, name), getattr(hub, name), f"model_setup.{name} must be hub.{name}")

    def test_hub_imports_without_model_setup_or_any_domain_module(self):
        code = ("import sys, hub; "
                "bad = sorted(m for m in ('model_setup', 'ui_server', 'hf_radar', 'barometer', 'state', "
                "'chat_server', 'guard', 'llama_install') if m in sys.modules); print(bad)")
        env = dict(os.environ, PYTHONPATH=str(UTILS))
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]", "hub may import the standard library and lower modules only")

    def test_HF_API_and_HF_BASE_are_read_from_the_environment_at_import(self):
        code = "import hub; print(hub.HF_API); print(hub.HF_BASE)"
        env = dict(os.environ, PYTHONPATH=str(UTILS), HF_API="https://mirror.example/api", HF_BASE="https://mirror.example")
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.split(), ["https://mirror.example/api", "https://mirror.example"], out.stderr)
        env.pop("HF_API"), env.pop("HF_BASE")
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.split(), ["https://huggingface.co/api", "https://huggingface.co"], out.stderr)


class TestRedirectsStayOnHttps(unittest.TestCase):
    def test_redirect_ok_only_for_https(self):
        self.assertTrue(hub.redirect_ok("https://cas-bridge.xethub.hf.co/x"))
        self.assertTrue(hub.redirect_ok("HTTPS://huggingface.co/x"))
        for bad in ("http://cdn-lfs.hf.co/x", "ftp://example.org/y", "file:///etc/passwd", ""):
            self.assertFalse(hub.redirect_ok(bad), bad)

    def serve(self):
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
        return f"http://127.0.0.1:{srv.server_port}"

    def test_a_redirect_to_plain_http_is_refused_by_every_reader(self):
        base = self.serve()
        with self.assertRaises(urllib.error.URLError) as cm:
            hub.http_get(base + "/go")
        self.assertIn("refused a redirect away from https", str(cm.exception))
        self.assertIsNone(hub.http_json(base + "/go"), "http_json answers None, as for any failed request")
        self.assertIsNone(hub.http_text(base + "/go"))
        with self.assertRaises(urllib.error.URLError):
            hub.http_open(base + "/go", {"Range": "bytes=0-9"})
        with self.assertRaises(urllib.error.URLError):
            hub.fetch_file(base + "/go", Path(os.devnull), 0)
        self.assertEqual(hub.http_json(base + "/ok"), [1], "a direct answer still works")

    def test_the_opener_is_built_on_the_https_only_handler(self):
        self.assertTrue(any(isinstance(h, hub._HttpsOnly) for h in hub._HTTPS.handlers))
        with self.assertRaises(urllib.error.URLError):
            hub._HttpsOnly().redirect_request(mock.Mock(), None, 302, "Found", {}, "http://example.org/x")


class TestSizeCaps(unittest.TestCase):
    def test_an_oversized_json_reply_is_dropped_not_read_whole(self):                       # review 10
        big, small = _Answer(b"[" + b"1," * 600 + b"1]"), _Answer(b"[1,2]")
        with mock.patch.object(hub, "JSON_LIMIT", 1000), mock.patch.object(hub, "urlopen", return_value=big) as op:
            self.assertIsNone(hub.http_json("https://huggingface.co/api/x"))
            self.assertEqual(op.call_count, 1, "the fake opener was the one asked")
            with self.assertRaises(ValueError):
                hub.http_get("https://huggingface.co/api/x")
        with mock.patch.object(hub, "JSON_LIMIT", 1000), mock.patch.object(hub, "urlopen", return_value=small) as op:
            self.assertEqual(hub.http_json("https://huggingface.co/api/x"), [1, 2])
            self.assertEqual(op.call_count, 1)

    def test_the_json_limit_is_64_megabytes_and_a_text_page_two(self):
        self.assertEqual(hub.JSON_LIMIT, 64 * 1048576)
        self.assertLessEqual(hub.TEXT_LIMIT, 2 * 1048576)

    def test_http_text_is_a_capped_plain_get_that_says_none_when_there_is_no_answer(self):      # O2 helper
        seen = []

        def opener(req, timeout):
            seen.append(req)
            return _Answer(b"<a href='/library/gemma3'>" + b"x" * 5000)
        with mock.patch.object(hub, "urlopen", opener):
            text = hub.http_text("https://ollama.com/library?sort=popular", limit=100)
        self.assertEqual(len(text), 100, "a page longer than the cap is cut there")
        self.assertTrue(text.startswith("<a href='/library/gemma3'>"))
        self.assertIsNone(seen[0].data, "a GET: no request body")
        self.assertEqual(seen[0].get_method(), "GET")
        self.assertEqual(seen[0].get_header("User-agent"), hub.USER_AGENT)
        with mock.patch.object(hub, "urlopen", side_effect=OSError("down")) as op:
            self.assertIsNone(hub.http_text("https://ollama.com/library?sort=popular"))
            self.assertEqual(op.call_count, 1)
        with mock.patch.object(hub, "urlopen", lambda req, timeout: _Answer(b"\xff\xfe ok")):
            self.assertIn("ok", hub.http_text("https://ollama.com/library?sort=popular"), "bad bytes never crash a read")

    def test_a_web_page_is_read_up_to_two_megabytes_by_default(self):
        """The Ollama page is untrusted: without a limit given, http_text still stops at TEXT_LIMIT (2 MB)."""
        with mock.patch.object(hub, "urlopen", lambda req, timeout: _Answer(b"x" * (hub.TEXT_LIMIT + 5000))):
            self.assertEqual(len(hub.http_text("https://ollama.com/library?sort=popular")), hub.TEXT_LIMIT)

    def test_the_timeout_comes_from_LP_HTTP_TIMEOUT_when_set(self):
        seen = []
        with mock.patch.dict(os.environ, {"LP_HTTP_TIMEOUT": "7"}), \
                mock.patch.object(hub, "urlopen", lambda req, timeout: seen.append(timeout) or _Answer(b"[]")):
            hub.http_json("https://huggingface.co/api/x")
            hub.http_text("https://huggingface.co/x")
            hub.http_open("https://huggingface.co/x", {"Range": "bytes=0-1"})
        self.assertEqual(seen, [7, 7, 7])

    def test_http_open_sends_only_a_user_agent_and_a_range(self):
        seen = []
        with mock.patch.object(hub, "urlopen", lambda req, timeout: seen.append(req) or _Answer(b"")):
            hub.http_open("https://huggingface.co/a/b/resolve/main/c.gguf", {"Range": f"bytes=0-{hub.HEADER_BYTES - 1}"})
        self.assertEqual(len(seen), 1)
        self.assertEqual({k.lower(): v for k, v in seen[0].header_items()},
                         {"user-agent": hub.USER_AGENT, "range": f"bytes=0-{hub.HEADER_BYTES - 1}"})
        self.assertIsNone(seen[0].data)


class TestNamesAndAddresses(unittest.TestCase):
    def test_hf_resolve_url_honours_HF_BASE(self):
        self.assertEqual(hub.hf_resolve_url("a/b", "c.gguf"), f"{hub.HF_BASE}/a/b/resolve/main/c.gguf")
        with mock.patch.object(hub, "HF_BASE", "https://mirror.example"):
            self.assertEqual(hub.hf_resolve_url("a/b", "d/c.gguf"), "https://mirror.example/a/b/resolve/main/d/c.gguf")

    def test_repo_and_file_names_are_plain(self):
        for repo, file in (("org/repo-GGUF", "m-Q4_K_M.gguf"), ("unsloth/Qwen3.5-9B-GGUF", "Q4_K_M/x-00001-of-00002.gguf")):
            self.assertTrue(hub.hf_name_ok(repo, file), (repo, file))
        for repo, file in (("../x/y", "m.gguf"), ("o/r", "../m.gguf"), ("o/r", "a\\b.gguf"), ("o/r", "C:x.gguf"),
                           ("o/r", "/abs.gguf"), ("o/r", "x$(cmd).gguf"), ("", "m.gguf"), ("o/r", ""), (None, None)):
            self.assertFalse(hub.hf_name_ok(repo, file), (repo, file))

    def test_account_names_use_the_same_character_rule(self):
        self.assertTrue(hub.hf_account_ok("unsloth"))
        self.assertTrue(hub.hf_account_ok("Qwen"))
        for bad in ("", "a/b", "..", "-x", "a b", "a" * 97, "x$(cmd)", None, 5):
            self.assertFalse(hub.hf_account_ok(bad), repr(bad))


class TestFetchMany(unittest.TestCase):
    """hub.fetch_many: the Hub requests run a few at a time, the answers come back as if one after another."""

    def test_results_keep_the_input_order_when_calls_finish_out_of_order(self):
        def fetch(n):
            time.sleep(0.05 * (5 - n))              # earlier items take longer
            return n * 10
        self.assertEqual(hub.fetch_many(fetch, [0, 1, 2, 3, 4], workers=5), [0, 10, 20, 30, 40])

    def test_never_more_than_the_workers_in_flight_and_really_concurrent(self):
        lock, state = threading.Lock(), {"now": 0, "max": 0}

        def fetch(n):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.03)
            with lock:
                state["now"] -= 1
            return n
        self.assertEqual(hub.HUB_WORKERS, 4)
        self.assertEqual(hub.fetch_many(fetch, list(range(12))), list(range(12)))
        self.assertLessEqual(state["max"], 4)
        self.assertGreater(state["max"], 1, "it is concurrent, not one after another")

    def test_the_default_worker_count_is_read_at_call_time(self):
        seen = []

        def fetch(n):
            seen.append(threading.get_ident())
            return n
        with mock.patch.object(hub, "HUB_WORKERS", 1):
            self.assertEqual(hub.fetch_many(fetch, [1, 2, 3]), [1, 2, 3])
        self.assertEqual(set(seen), {threading.get_ident()}, "HUB_WORKERS = 1 is sequential, in the calling thread")

    def test_one_worker_or_one_item_runs_in_the_calling_thread(self):
        seen = []

        def fetch(n):
            seen.append(threading.get_ident())
            return n
        self.assertEqual(hub.fetch_many(fetch, [1, 2, 3], workers=1), [1, 2, 3])
        self.assertEqual(hub.fetch_many(fetch, [9]), [9])
        self.assertEqual(set(seen), {threading.get_ident()})

    def test_the_lowest_index_error_is_raised_after_every_thread_finished(self):
        running = {"now": 0}
        lock = threading.Lock()

        def fetch(n):
            with lock:
                running["now"] += 1
            try:
                time.sleep(0.05 if n == 1 else 0.01)
                if n in (1, 3):
                    raise ValueError(f"bad {n}")
                return n
            finally:
                with lock:
                    running["now"] -= 1
        with self.assertRaises(ValueError) as cm:
            hub.fetch_many(fetch, [0, 1, 2, 3], workers=4)
        self.assertEqual(str(cm.exception), "bad 1", "what the sequential loop would have raised first")
        self.assertEqual(running["now"], 0, "no thread was still running when it was raised")

    def test_on_done_counts_are_one_to_n_in_order(self):
        counts = []

        def fetch(n):
            time.sleep(0.01 * (n % 3))
            return n
        hub.fetch_many(fetch, list(range(9)), workers=4, on_done=counts.append)
        self.assertEqual(counts, list(range(1, 10)))
        counts.clear()
        hub.fetch_many(fetch, list(range(4)), workers=1, on_done=counts.append)
        self.assertEqual(counts, [1, 2, 3, 4])

    def test_an_empty_list_gives_an_empty_list(self):
        self.assertEqual(hub.fetch_many(lambda x: 1 / 0, []), [])


class TestLocalDigest(unittest.TestCase):
    """A model of many gigabytes is hashed once, and again as soon as the file is another one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "m.gguf"
        self.file.write_bytes(b"one")
        self.enterContext(mock.patch.dict(hub._digests, clear=True))
        self.read = self.enterContext(mock.patch.object(hub.hashlib, "file_digest", wraps=hashlib.file_digest))

    def test_an_unchanged_file_is_read_once_and_a_changed_one_again(self):
        want = hashlib.sha256(b"one").hexdigest()
        self.assertEqual([hub.local_digest(self.file), hub.local_digest(self.file)], [want, want])
        self.assertEqual(self.read.call_count, 1)
        self.file.write_bytes(b"other")
        self.assertEqual(hub.local_digest(self.file), hashlib.sha256(b"other").hexdigest())

    def test_the_checksum_of_a_download_is_not_worked_out_again(self):
        hub.remember_digest(self.file, "d" * 64)
        self.assertEqual(hub.local_digest(self.file), "d" * 64)
        self.assertEqual(self.read.call_count, 0)

    def test_a_file_that_changes_while_it_is_read_has_no_checksum(self):
        def swap(stream, name):
            self.file.write_bytes(b"swapped")
            return hashlib.sha256(b"one")
        self.read.side_effect = swap
        with self.assertRaises(OSError):
            hub.local_digest(self.file)
        self.assertEqual(hub._digests, {})

    def test_the_memory_of_checksums_does_not_grow_without_end(self):
        for i in range(300):
            hub._cache_digest(i, "x")
        self.assertEqual((len(hub._digests), 299 in hub._digests, 0 in hub._digests), (256, True, False))


class TestChecksumLookups(unittest.TestCase):
    """hub.published_hashes and hash_session: one checksum-list request per download job, per thread."""

    PARTS = ["m-00001-of-00003.gguf", "m-00002-of-00003.gguf", "m-00003-of-00003.gguf"]

    def hub_says(self, answer="doc"):
        sha = hashlib.sha256(b"x" * 1000).hexdigest()
        doc = json.dumps({"siblings": [{"rfilename": f, "size": 1000, "lfs": {"sha256": sha, "size": 1000}} for f in self.PARTS]})
        asked = []

        def http_get(url, timeout=25):
            asked.append(url)
            if answer is None:
                raise urllib.error.URLError("offline")
            return doc
        p = mock.patch.object(hub, "http_get", http_get)
        p.start()
        self.addCleanup(p.stop)
        return asked

    def test_the_question_asked_is_the_blobs_listing_of_the_repo(self):
        asked = self.hub_says()
        hashes = hub.published_hashes("o/r-GGUF")
        self.assertEqual(asked, [f"{hub.HF_API}/models/o/r-GGUF?blobs=true"])
        self.assertEqual(sorted(hashes), sorted(self.PARTS))

    def test_a_session_asks_once_and_outside_one_every_call_asks(self):
        asked = self.hub_says()
        with hub.hash_session():
            first = hub.published_hashes("o/r-GGUF")
            self.assertEqual(sorted(hub.published_hashes("o/r-GGUF")), sorted(self.PARTS), "the remembered answer, not None")
            self.assertEqual(hub.published_hashes("o/r-GGUF"), first)
        self.assertEqual(len(asked), 1)
        hub.published_hashes("o/r-GGUF")
        hub.published_hashes("o/r-GGUF")
        self.assertEqual(len(asked), 3)

    def test_no_answer_is_not_remembered_and_is_none_not_empty(self):
        asked = self.hub_says(answer=None)
        with hub.hash_session():
            self.assertIsNone(hub.published_hashes("o/r-GGUF"))
            self.assertIsNone(hub.published_hashes("o/r-GGUF"))
            self.assertIsNone(hub.published_sha256("o/r-GGUF", self.PARTS[0]))
            self.assertIsNone(hub.files_without_checksum("o/r-GGUF", self.PARTS))
        self.assertEqual(len(asked), 4)

    def test_the_memo_is_per_repo_and_dropped_when_the_outermost_session_ends(self):
        asked = self.hub_says()
        with hub.hash_session():
            with hub.hash_session():
                hub.published_hashes("o/r-GGUF")
            hub.published_hashes("o/r-GGUF")             # the inner session left the memo alone
            hub.published_hashes("o/other-GGUF")
            self.assertEqual(len(asked), 2)
        hub.published_hashes("o/r-GGUF")
        self.assertEqual(len(asked), 3, "after the outermost session nothing is remembered")

    def test_a_session_belongs_to_its_thread(self):
        asked = self.hub_says()
        other = []
        with hub.hash_session():
            hub.published_hashes("o/r-GGUF")
            t = threading.Thread(target=lambda: other.append(hub.published_hashes("o/r-GGUF")))
            t.start()
            t.join()
            self.assertEqual(len(asked), 2, "another thread has no session, so it asks")
            hub.published_hashes("o/r-GGUF")
            self.assertEqual(len(asked), 2)
        self.assertEqual(sorted(other[0]), sorted(self.PARTS))

    def test_published_sha256_and_files_without_checksum(self):
        self.hub_says()
        sha = hashlib.sha256(b"x" * 1000).hexdigest()
        self.assertEqual(hub.published_sha256("o/r-GGUF", self.PARTS[0]), sha)
        self.assertEqual(hub.published_sha256("o/r-GGUF", "other.gguf"), "", "no checksum published for that file")
        self.assertEqual(hub.files_without_checksum("o/r-GGUF", self.PARTS + ["other.gguf"]), ["other.gguf"])

    def test_hashes_of_lists_only_files_that_can_be_checked(self):
        good = "A" * 64
        data = {"siblings": [{"rfilename": "a.gguf", "lfs": {"sha256": good}},
                             {"rfilename": "b.gguf", "lfs": {"sha256": "zz"}},
                             {"rfilename": "c.gguf"},
                             {"rfilename": 5, "lfs": {"sha256": good}},
                             "junk"]}
        self.assertEqual(hub.hashes_of(data), {"a.gguf": good.lower()})
        self.assertEqual(hub.hashes_of(None), {})
        self.assertEqual(hub.hashes_of({"siblings": None}), {})


class RangeHandler(http.server.BaseHTTPRequestHandler):
    """Minimal static server that honours Range (or ignores it when ignore_range is set)."""
    payload = b""
    ignore_range = False

    def do_GET(self):
        rng = self.headers.get("Range")
        if rng and not self.ignore_range:
            start = int(rng.split("=")[1].rstrip("-"))
            body = self.payload[start:]
            self.send_response(206)
        else:
            body = self.payload
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        # Small writes on purpose: one 1.3 MB write stalls ~19 s and then resets on Windows loopback in about
        # 1 run in 4 (measured: 9 of 40 runs; 0 of 40 with 64 KB writes). That was the "random" suite failure.
        for i in range(0, len(body), 65536):
            self.wfile.write(body[i:i + 65536])

    def log_message(self, *a):
        pass


class TestRealFetch(unittest.TestCase):
    """fetch_file against a local HTTP server: fresh download, resume, and a server that ignores Range."""

    def setUp(self):
        import tempfile
        import shutil
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def serve(self, payload, ignore_range=False):
        handler = type("H", (RangeHandler,), {"payload": payload, "ignore_range": ignore_range})
        srv = http.server.HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}/f.gguf"

    def test_fresh_resume_and_range_ignored(self):
        data = bytes(range(256)) * 5000                    # 1.28 MB, spans two read chunks
        url = self.serve(data)
        part = self.tmp / "f.part"
        hub.fetch_file(url, part, len(data))
        self.assertEqual(part.read_bytes(), data)
        part.write_bytes(data[:300_000])                   # interrupted download
        hub.fetch_file(url, part, len(data))
        self.assertEqual(part.read_bytes(), data, "resumed from the partial file")
        url2 = self.serve(data, ignore_range=True)
        part.write_bytes(data[:300_000])
        hub.fetch_file(url2, part, len(data))
        self.assertEqual(part.read_bytes(), data, "server ignored Range: restarted cleanly, no corruption")

    def test_a_server_that_sends_more_than_the_size_is_stopped_there(self):
        """Bytes past the size Hugging Face lists are not written: a server that kept sending could otherwise fill
        the disk before the size check. It stops at the size, and the .part never passes it."""
        data = bytes(range(256)) * 5000                    # 1.28 MB
        part = self.tmp / "f.part"
        with self.assertRaises(OSError) as cm:
            hub.fetch_file(self.serve(data), part, 1_000_000)
        self.assertIn("more than", str(cm.exception))
        self.assertLessEqual(part.stat().st_size, 1_000_000)

    def test_a_file_with_no_listed_size_stops_before_the_disk_is_full_and_keeps_nothing(self):
        """With no listed size (0, as hf_discover gives for a projector the listing has no size for), the free space
        caps the bytes, so a server that keeps sending cannot fill the disk. It stops while DISK_RESERVE is
        still free, and the .part is emptied: its bytes cannot be the file, and they would hold the space."""
        data = bytes(range(256)) * 5000                    # 1.28 MB: the first 1 MiB chunk would cross the reserve
        part = self.tmp / "f.part"
        with self.assertRaises(OSError) as cm:
            hub.fetch_file(self.serve(data), part, 0, free_bytes=lambda: hub.DISK_RESERVE + 500_000)
        self.assertIn("would leave less than 1.0 GB free", str(cm.exception))
        self.assertEqual(part.stat().st_size, 0, "nothing is kept")

    def test_a_file_with_no_listed_size_and_no_free_space_check_is_refused(self):
        part = self.tmp / "f.part"
        with self.assertRaises(OSError) as cm:
            hub.fetch_file(self.serve(b"x" * 1000), part, 0)
        self.assertIn("no way to check the free disk space", str(cm.exception))
        self.assertEqual(part.stat().st_size, 0)

    def test_a_file_with_no_listed_size_downloads_whole_when_there_is_room(self):
        data = bytes(range(256)) * 5000
        part = self.tmp / "f.part"
        self.assertEqual(hub.fetch_file(self.serve(data), part, 0, free_bytes=lambda: hub.DISK_RESERVE + 10 * len(data)),
                         hashlib.sha256(data).hexdigest())
        self.assertEqual(part.read_bytes(), data)

    def test_the_digest_it_returns_is_the_sha256_of_the_whole_part_file(self):
        """P5b: the hash is taken while the bytes stream in, and covers the whole .part file: fresh, resumed (the bytes
        that were already there are hashed once, first) and restarted (the server ignored Range: the old bytes and their
        hash are dropped together)."""
        data = bytes(range(256)) * 5000
        part = self.tmp / "f.part"
        self.assertEqual(hub.fetch_file(self.serve(data), part, len(data)), hashlib.sha256(data).hexdigest(), "fresh")
        part.write_bytes(data[:300_000])
        self.assertEqual(hub.fetch_file(self.serve(data), part, len(data)), hashlib.sha256(data).hexdigest(), "resumed")
        self.assertEqual(part.read_bytes(), data)
        part.write_bytes(b"not the start of the file" * 20_000)
        self.assertEqual(hub.fetch_file(self.serve(data, ignore_range=True), part, len(data)),
                         hashlib.sha256(data).hexdigest(), "restarted")
        self.assertEqual(part.read_bytes(), data)

    def test_a_resume_reads_the_old_bytes_once_and_a_fresh_download_reads_nothing(self):
        data = b"q" * 2_000_000
        part = self.tmp / "r.part"
        reads = []
        real = open

        def spy(file, mode="r", *a, **k):
            if "r" in mode and "+" not in mode:
                reads.append((Path(file).name, mode))
            return real(file, mode, *a, **k)
        with mock.patch("builtins.open", spy):
            hub.fetch_file(self.serve(data), part, len(data))
            self.assertEqual(reads, [], "nothing is read back from a file that was just written")
            part.write_bytes(data[:1_000_000])
            hub.fetch_file(self.serve(data), part, len(data))
        self.assertEqual(reads, [("r.part", "rb")], "one read of the bytes that were already there")

    def test_a_part_that_is_already_complete_is_hashed_whole(self):
        data = b"w" * 5000
        part = self.tmp / "c.part"
        part.write_bytes(data)
        with mock.patch.object(hub, "urlopen", side_effect=AssertionError("complete part needs no Range")):
            self.assertEqual(hub.fetch_file(self.serve(data), part, len(data)), hashlib.sha256(data).hexdigest())
        self.assertEqual(part.read_bytes(), data)

    def test_oversized_part_restarts(self):
        part = self.tmp / "large.part"
        part.write_bytes(b"too large")
        hub.fetch_file(self.serve(b"ok"), part, 2)
        self.assertEqual(part.read_bytes(), b"ok")

    def test_a_failed_connection_leaves_the_part_file_as_it_was(self):
        part = self.tmp / "k.part"
        part.write_bytes(b"abc")
        with mock.patch.object(hub, "urlopen", side_effect=urllib.error.URLError("down")), self.assertRaises(urllib.error.URLError):
            hub.fetch_file("https://example.invalid/x", part, 10)
        self.assertEqual(part.read_bytes(), b"abc")
        fresh = self.tmp / "n.part"
        with mock.patch.object(hub, "urlopen", side_effect=urllib.error.URLError("down")), self.assertRaises(urllib.error.URLError):
            hub.fetch_file("https://example.invalid/x", fresh, 10)
        self.assertFalse(fresh.exists(), "no empty .part file appears when the connection never opened")

    def test_progress_callback_and_the_terminal_bar_are_unchanged(self):
        """On a terminal the bar is rewritten in place ("\\r  NN%  X / Y") and ends with a newline; sizes read like
        model_setup.human_size ("1.0 GB" from a gigabyte, whole MB below it). Off a terminal nothing is printed."""
        class Tty(io.StringIO):
            def isatty(self):
                return True
        data = b"y" * 3_000_000
        url = self.serve(data)
        part, seen, bar = self.tmp / "g.part", [], Tty()
        with mock.patch.object(sys, "stderr", bar):
            hub.fetch_file(url, part, len(data), on_progress=seen.append)
        self.assertEqual(seen[-1], len(data))
        self.assertEqual(seen, sorted(seen))
        text = bar.getvalue()
        self.assertTrue(text.startswith("\r  "), repr(text))
        self.assertTrue(text.endswith("100%  2 MB / 2 MB\n"), repr(text))
        quiet = io.StringIO()
        with mock.patch.object(sys, "stderr", quiet):
            hub.fetch_file(url, self.tmp / "h.part", len(data))
        self.assertEqual(quiet.getvalue(), "")

    def test_the_bar_sizes_read_exactly_like_model_setup_human_size(self):
        for n in (0, 1, 1048575, 1048576, 123_456_789, 1073741823, 1073741824, 5_368_709_120, 64 * 1073741824):
            self.assertEqual(hub._human_size(n), ms.human_size(n), n)


class TestWhyARequestFailed(unittest.TestCase):
    """A request that got no answer is not the same as one the server refused: the text must say which, and a
    blocked network must never read as "private or gated". No sockets: the exceptions are built here. How urllib
    really raises the two 403 cases was checked once against a throw-away local proxy: a proxy that answers a CONNECT
    with 403 gives URLError(OSError('Tunnel connection failed: 403 Forbidden')), a 403 from the site itself gives
    HTTPError."""

    HOST = "huggingface.co"

    def http_error(self, code: int):
        """An answer of the site itself. Closed after the test: an HTTPError holds a temporary file."""
        e = urllib.error.HTTPError("https://huggingface.co/api/models/o/r", code, "text", {}, io.BytesIO(b""))
        self.addCleanup(e.close)
        return e

    def test_why_a_request_failed_names_the_host_and_the_kind_of_failure(self):
        network = {
            "connection refused": urllib.error.URLError(ConnectionRefusedError()),
            "timeout": TimeoutError("timed out"),
            "timeout inside URLError": urllib.error.URLError(TimeoutError("timed out")),
            "reset": ConnectionResetError(),
            "proxy tunnel refused": urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden")),
            "plain text reason": urllib.error.URLError("offline"),
        }
        for name, exc in network.items():
            text = hub.failure_text(exc, self.HOST)
            self.assertIn(self.HOST, text, name)
            self.assertIn("network, firewall or proxy", text, name)
            self.assertIn("try again on another network", text, name)
            self.assertNotIn("private or gated", text, name)
        self.assertIn("Tunnel connection failed: 403 Forbidden",
                      hub.failure_text(network["proxy tunnel refused"], self.HOST), "the proxy's own words are kept")
        self.assertIn("connection refused", hub.failure_text(network["connection refused"], self.HOST))
        self.assertIn("timed out", hub.failure_text(network["timeout"], self.HOST))

    def test_text_taken_from_the_error_is_one_line_of_printable_ascii_and_short(self):
        """A proxy's reason phrase (or an OSError message) reaches the terminal as it is. A fake proxy that answers
        `HTTP/1.1 403 <ESC>[2J<ESC>[Hfake text` to a CONNECT made the terminal clear the screen."""
        nasty = "Tunnel connection failed: 403 \x1b[2J\x1b[Hfake\r\ntext \x07 café ‮" + "x" * 5000
        for name, exc in {"URLError": urllib.error.URLError(OSError(nasty)),
                          "OSError": OSError(nasty),
                          "ValueError": ValueError(nasty)}.items():
            text = hub.failure_text(exc, self.HOST)
            self.assertIn(self.HOST, text, name)
            self.assertRegex(text, r"\A[\x20-\x7e]+\Z", f"{name}: one line, printable ASCII only")
            self.assertLess(len(text), 400, name)
        proxy = hub.failure_text(urllib.error.URLError(OSError(nasty)), self.HOST)
        self.assertIn("Tunnel connection failed: 403", proxy, "the readable start of the proxy's words is kept")
        detail = re.search(r"proxy: (.*)\)\. If", proxy).group(1)
        self.assertLessEqual(len(detail), 160)

    def test_the_text_of_a_reason_that_is_only_control_characters_is_not_empty(self):
        text = hub.failure_text(urllib.error.URLError(OSError("\x1b\x1b\r\n")), self.HOST)
        self.assertRegex(text, r"\A[\x20-\x7e]+\Z")
        self.assertIn("OSError", text, "the name of the error stands in for words that cannot be shown")

    def test_a_404_or_a_401_from_the_site_is_not_found_or_private_or_gated(self):
        """Hugging Face answers an unauthenticated 401 for a private or gated repo AND for one that does not exist,
        and huggingface_hub 2.7.0 (src/huggingface_hub/utils/_http.py, lines 953-963) treats both as
        RepositoryNotFound. This launcher sends no token, so 401 reads like 404."""
        gone = hub.failure_text(self.http_error(404), self.HOST)
        self.assertIn("not found (misspelled, private or gated)", gone)
        self.assertNotIn("network", gone)
        unauthorized = hub.failure_text(self.http_error(401), self.HOST)
        self.assertIn("was not found, or is private or gated", unauthorized)
        self.assertIn("Check the name", unauthorized)
        self.assertIn(self.HOST, unauthorized)
        self.assertNotIn("network", unauthorized)

    def test_a_403_from_the_site_is_a_refusal_for_a_private_or_gated_repository(self):
        text = hub.failure_text(self.http_error(403), self.HOST)
        self.assertIn("private or gated", text)
        self.assertIn(self.HOST, text)
        self.assertIn("403", text)
        self.assertNotIn("network", text)

    def test_any_other_answer_of_the_site_is_said_with_its_code(self):
        text = hub.failure_text(self.http_error(503), self.HOST)
        self.assertIn("HTTP 503", text)
        self.assertNotIn("private or gated", text)
        self.assertNotIn("network, firewall or proxy", text, "the site answered, so the network is fine")

    def test_an_answer_that_cannot_be_read_is_not_blamed_on_the_network(self):
        text = hub.failure_text(ValueError("answer is larger than 5 bytes"), self.HOST)
        self.assertIn(self.HOST, text)
        self.assertNotIn("network, firewall or proxy", text)
        self.assertNotIn("private or gated", text)

    def test_http_json_still_says_none_and_the_reason_is_read_with_last_failure(self):
        url = f"{hub.HF_API}/models/o/r?blobs=true"
        with mock.patch.object(hub, "http_get", side_effect=urllib.error.URLError(ConnectionRefusedError())):
            self.assertIsNone(hub.http_json(url))
        why = hub.last_failure()
        self.assertIn("No answer from huggingface.co (", why)
        self.assertIn("network, firewall or proxy", why)
        self.assertIn("If this computer blocks that site (firewall, proxy), models cannot be fetched", why)
        with mock.patch.object(hub, "http_get", side_effect=self.http_error(403)):
            self.assertIsNone(hub.http_json(url))
        self.assertIn("private or gated", hub.last_failure(), "a refusal from the site itself is told apart")
        with mock.patch.object(hub, "http_get", side_effect=urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))):
            self.assertIsNone(hub.http_json(url))
        self.assertNotIn("private or gated", hub.last_failure(), "a proxy that refuses the tunnel is the network")
        self.assertIn("network, firewall or proxy", hub.last_failure())

    def test_the_host_in_the_text_is_the_host_that_was_asked(self):
        with mock.patch.object(hub, "http_get", side_effect=urllib.error.URLError("offline")):
            self.assertIsNone(hub.http_json("https://mirror.example.org/api/models?limit=1"))
        self.assertIn("No answer from mirror.example.org (", hub.last_failure())

    def test_an_answer_clears_the_last_failure_and_http_text_records_its_own(self):
        with mock.patch.object(hub, "http_get", side_effect=urllib.error.URLError("offline")):
            self.assertIsNone(hub.http_text("https://ollama.com/library"))
        self.assertIn("No answer from ollama.com (", hub.last_failure())
        with mock.patch.object(hub, "http_get", return_value="[]"):
            self.assertEqual(hub.http_json(f"{hub.HF_API}/models?limit=1"), [])
        self.assertIn("No usable answer from huggingface.co", hub.last_failure(), "no failure is on record after an answer")
        self.assertNotIn("network, firewall or proxy", hub.last_failure(), "and no cause is named")

    def test_a_failure_belongs_to_its_thread(self):
        with mock.patch.object(hub, "http_get", side_effect=urllib.error.URLError(ConnectionRefusedError())):
            self.assertIsNone(hub.http_json(f"{hub.HF_API}/models?limit=1"))
        seen = []
        t = threading.Thread(target=lambda: seen.append(hub.last_failure()))
        t.start()
        t.join()
        self.assertNotIn("connection refused", seen[0])


if __name__ == "__main__":
    unittest.main()
