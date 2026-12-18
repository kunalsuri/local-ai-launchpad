"""Tests for utils/downloads.py: the one place that downloads a model (gate, parts, checksum, state, cancel).

No network: file bytes come from a throw-away server on 127.0.0.1 (through the real hub.fetch_file, so resume,
Range and the streaming SHA-256 are the real ones), or from a fake hub.fetch_file when the test is about the job
and not the bytes; the Hub's checksum list is a fake hub.http_get that counts its questions.
Python standard library only.
"""
import builtins
import contextlib
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
UTILS = HERE.parent / "utils"
sys.path.insert(0, str(UTILS))
import downloads  # noqa: E402
import hub  # noqa: E402
import model_setup as ms  # noqa: E402
import state  # noqa: E402
import term  # noqa: E402


def shutil_usage(free: int):
    """What shutil.disk_usage answers, with only `free` mattering (rule 2: the test's disk is pinned)."""
    return shutil._ntuple_diskusage(free * 4, free * 3, free)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def handler_for(files: dict, log: list, ignore_range: bool, paths: list | None = None):
    class Files(http.server.BaseHTTPRequestHandler):
        """Serves files[name] at /<repo>/resolve/main/<name>, honours Range (unless told not to), records requests."""

        def do_GET(self):
            name = self.path.rsplit("/", 1)[-1]
            if paths is not None:
                paths.append(self.path)
            body = files.get(name)
            if body is None:
                self.send_error(404)
                return
            rng = self.headers.get("Range")
            log.append((name, rng))
            if rng and not ignore_range:
                body = body[int(rng.split("=")[1].rstrip("-")):]
                self.send_response(206)
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                for i in range(0, len(body), 65536):        # small writes: see AGENTS.md rule 9
                    self.wfile.write(body[i:i + 65536])
            except OSError:                                 # the client stopped on purpose (a cancel)
                pass

        def log_message(self, *a):
            pass
    return Files


class Base(unittest.TestCase):
    REPO = "org/repo-GGUF"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.dict(os.environ, {"STATE_FILE": str(self.tmp / "state"), "MODELS_DIR": str(self.tmp / "models")})
        p.start()
        self.addCleanup(p.stop)
        term.init_style(io.StringIO())                       # no colours
        self.payloads = {}              # file name -> the bytes the server has
        self.hashes = {}                # file name -> the SHA-256 the Hub publishes (None: it publishes none)
        self.requests = []              # (file name, Range header) of every byte download that reached the server
        self.paths = []                 # the URL path of every byte download
        self.lookups = []               # every checksum-list question asked of the Hub
        self.offline = False
        self.offline_exc = urllib.error.URLError("offline")     # what the failed Hub request raises while offline
        q = mock.patch.object(hub, "http_get", self.http_get)
        q.start()
        self.addCleanup(q.stop)

    def http_get(self, url, timeout=25, limit=None):
        self.lookups.append(url)
        if self.offline:
            raise self.offline_exc
        siblings = []
        for name, data in self.payloads.items():
            entry = {"rfilename": name, "size": len(data)}
            digest = self.hashes.get(name)
            if digest:
                entry["lfs"] = {"sha256": digest, "size": len(data)}
            siblings.append(entry)
        return json.dumps({"id": self.REPO, "siblings": siblings})

    def add(self, name, data, published=True):
        self.payloads[name] = data
        self.hashes[name] = sha(data) if published is True else (published or None)

    def serve(self, ignore_range=False):
        srv = http.server.HTTPServer(("127.0.0.1", 0), handler_for(self.payloads, self.requests, ignore_range, self.paths))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        p = mock.patch.object(hub, "HF_BASE", f"http://127.0.0.1:{srv.server_address[1]}")
        p.start()
        self.addCleanup(p.stop)

    def run_job(self, files, **kw):
        """downloads.run for this repo -> (Result, what it said on stderr)."""
        files = [(f, len(self.payloads[f])) if isinstance(f, str) else f for f in files]
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            res = downloads.run(self.REPO, files, **kw)
        return res, buf.getvalue()

    def models(self):
        return self.tmp / "models"

    def written(self):
        return sorted(p.name for p in self.models().iterdir()) if self.models().exists() else []

    def put(self, name, data, source=None):
        self.models().mkdir(parents=True, exist_ok=True)
        (self.models() / name).write_bytes(data)
        if source:
            downloads.claim_file(self.models() / name, source)


def split(n=3, size=1000):
    names = [f"m-Q4_K_M-{i:05d}-of-{n:05d}.gguf" for i in range(1, n + 1)]
    return names, {name: bytes([65 + i]) * size for i, name in enumerate(names)}


class TestLayering(unittest.TestCase):
    def test_downloads_imports_no_app_module(self):
        code = ("import sys, downloads; "
                "print(sorted(m for m in ('model_setup', 'ui_server', 'hf_radar', 'barometer', 'chat_server', "
                "'guard', 'llama_install', 'detect_tools', 'local_models', 'compare', 'router', 'clients') "
                "if m in sys.modules))")
        env = dict(os.environ, PYTHONPATH=str(UTILS))
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True, cwd=str(HERE))
        self.assertEqual(out.stdout.strip(), "[]", "downloads sits below every app and domain module")

    def test_model_setup_keeps_the_names_it_still_shares(self):
        self.assertIs(ms.models_dir, downloads.models_dir)

    def test_the_result_is_a_named_tuple(self):
        res = downloads.Result([Path("a")], "size", "a.gguf")
        self.assertEqual((res.paths, res.error, res.file), ([Path("a")], "size", "a.gguf"))
        self.assertFalse(res.ok)
        self.assertTrue(downloads.Result([], "", "").ok)


class TestTheGate(Base):
    """Every part still to download needs a published SHA-256, checked before the first byte is written."""

    def test_a_file_without_a_published_sha256_is_refused_before_any_byte(self):
        self.add("m.gguf", b"x" * 1000, published=False)
        self.serve()
        res, said = self.run_job(["m.gguf"])
        self.assertEqual((res.error, res.file, res.paths), ("no-checksum", "m.gguf", []))
        self.assertEqual(self.requests, [], "not even a partial download")
        self.assertEqual(self.written(), [], "nothing is written to models/")
        self.assertEqual(said, "Not downloaded: Hugging Face publishes no SHA-256 checksum for m.gguf, "
                               "so it cannot be checked. Nothing was written to models/.\n")

    def test_an_unreachable_hub_is_not_the_same_as_no_checksum(self):
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        self.offline = True
        res, said = self.run_job(["m.gguf"])
        self.assertEqual((res.error, res.file), ("hub-unreachable", "m.gguf"))
        self.assertEqual(self.requests, [], "no fallback to checking the size alone")
        self.assertEqual(self.written(), [])
        self.assertEqual(said, "Not downloaded: could not fetch the checksum from Hugging Face. "
                               f"{res.why} Nothing was written to models/.\n")
        self.assertIn("No answer from huggingface.co (network, firewall or proxy: offline)", res.why)

    def test_a_proxy_that_refuses_the_connection_is_called_the_network_not_gated(self):
        """urllib raises a proxy's refusal of CONNECT as URLError(OSError('Tunnel connection failed: 403 Forbidden'))."""
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        self.offline = True
        self.offline_exc = urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))
        for file_wording in (False, True):
            res, said = self.run_job(["m.gguf"], file_wording=file_wording)
            self.assertEqual(res.error, "hub-unreachable")
            self.assertIn("network, firewall or proxy: Tunnel connection failed: 403 Forbidden", said)
            self.assertIn("try again on another network", said)
            self.assertNotIn("gated", said)
            self.assertNotIn("Try again later", said)
            self.assertIn("Tunnel connection failed: 403 Forbidden", res.why)
        self.assertEqual(self.written(), [])

    def test_a_site_that_says_not_found_is_said_as_that_in_the_refusal(self):
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        self.offline = True
        self.offline_exc = urllib.error.HTTPError("https://huggingface.co/api/models/o/r", 404, "no", {}, io.BytesIO(b""))
        self.addCleanup(self.offline_exc.close)
        res, said = self.run_job(["m.gguf"])
        self.assertEqual(res.error, "hub-unreachable")
        self.assertIn("not found (misspelled, private or gated)", said)
        self.assertNotIn("network, firewall or proxy", said)

    def test_a_single_file_download_names_the_file_in_both_refusals(self):
        self.add("m.gguf", b"x" * 1000, published=False)
        self.serve()
        _, said = self.run_job(["m.gguf"], file_wording=True)
        self.assertEqual(said, "Not downloaded: Hugging Face publishes no SHA-256 checksum for m.gguf, "
                               "so the file cannot be checked. Nothing was written to models/.\n")
        self.offline = True
        res, said = self.run_job(["m.gguf"], file_wording=True)
        self.assertEqual(said, "Not downloaded: could not fetch the checksum for m.gguf from Hugging Face. "
                               f"{res.why} Nothing was written to models/.\n")

    def test_a_split_model_with_one_unchecked_part_writes_no_part_at_all(self):
        names, data = split()
        for n in names:
            self.add(n, data[n], published=n != names[2])
        self.serve()
        res, _ = self.run_job(names)
        self.assertEqual((res.error, res.file), ("no-checksum", names[2]))
        self.assertEqual(self.requests, [], "part 1 has a checksum, and is still not fetched")
        self.assertEqual(self.written(), [])

    def test_names_that_are_not_plain_hugging_face_names_are_refused_before_anything_is_asked(self):
        self.add("m.gguf", b"x" * 10)
        self.serve()
        bad = (("o/r", "../../evil.gguf"), ('o/r"; rm -rf ~; "', "m.gguf"), ("o/r", "m$(id).gguf"),
               ("a\\..\\..\\x", "m.gguf"), ("o/r", "C:/x.gguf"), ("o", "m.gguf"), ("o/r", "/abs.gguf"), ("o/..", "m.gguf"))
        for repo, file in bad:
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                res = downloads.run(repo, [(file, 10)])
            self.assertEqual((res.error, res.file, res.paths), ("name", file, []), (repo, file))
            self.assertIn("Not a plain Hugging Face name", buf.getvalue())
        self.assertEqual((self.lookups, self.requests), ([], []), "no request leaves for a name like that")
        self.assertEqual(self.written(), [])
        self.assertFalse((self.tmp / "evil.gguf").exists())

    def test_only_the_parts_still_to_download_need_a_checksum(self):
        names, data = split(2)
        self.add(names[0], data[names[0]], published=False)        # part 1 is already here: its hash is not needed
        self.add(names[1], data[names[1]])
        self.put(names[0], data[names[0]], source=self.REPO)
        self.serve()
        res, _ = self.run_job(names)
        self.assertTrue(res.ok, res)
        self.assertEqual([n for n, _ in self.requests], [names[1]])

    def test_nothing_to_download_asks_the_hub_nothing(self):
        names, data = split(2)
        for n in names:
            self.add(n, data[n])
            self.put(n, data[n], source=self.REPO)
        self.offline = True
        res, said = self.run_job(names)
        self.assertTrue(res.ok, res)
        self.assertEqual(self.lookups, [])
        self.assertEqual(said, "")
        self.assertEqual(res.paths, [self.models() / n for n in names])

    def test_a_part_that_vanishes_after_the_gate_is_refused_not_downloaded_unchecked(self):
        names, data = split(2)
        for n in names:
            self.add(n, data[n])
        self.serve()
        self.put(names[0], data[names[0]], source=self.REPO)         # present when the gate looks, so no hash is asked for
        res, _ = self.run_job([names[0]], on_start=(self.models() / names[0]).unlink)
        self.assertEqual((res.error, res.file), ("no-checksum", names[0]))
        self.assertEqual(self.requests, [])


class TestTheParts(Base):
    def test_a_split_model_arrives_whole_in_part_order(self):
        names, data = split()
        for n in names:
            self.add(n, data[n])
        self.serve()
        res, said = self.run_job(names)
        self.assertEqual((res.error, res.file), ("", ""))
        self.assertEqual(res.paths, [self.models() / n for n in names], "the paths are in part order")
        for n in names:
            self.assertEqual((self.models() / n).read_bytes(), data[n])
            self.assertEqual((self.models() / f"{n}.source").read_text(encoding="utf-8"), self.REPO)
        self.assertEqual([n for n, _ in self.requests], names)
        self.assertEqual(self.written(), sorted(names + [f"{n}.source" for n in names]), "no .part file is left")
        self.assertEqual(said.count("SHA-256 matches the checksum Hugging Face publishes."), 3)

    def test_the_messages_of_a_download_are_these_lines(self):
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        _, said = self.run_job(["m.gguf"])
        self.assertEqual(said.splitlines(), ["● Downloading m.gguf (0 MB)",
                                             "  Checking the file against the SHA-256 Hugging Face publishes...",
                                             "✔ SHA-256 matches the checksum Hugging Face publishes."])

    def test_parts_that_are_already_there_are_skipped_and_still_in_the_result(self):
        names, data = split()
        for n in names:
            self.add(n, data[n])
        self.put(names[0], data[names[0]], source=self.REPO)
        self.serve()
        res, said = self.run_job(names)
        self.assertEqual(res.paths, [self.models() / n for n in names])
        self.assertEqual([n for n, _ in self.requests], names[1:], "part 1 is not fetched again")
        self.assertNotIn(names[0], said)

    def test_one_checksum_lookup_per_job_however_many_parts(self):
        names, data = split(5)
        for n in names:
            self.add(n, data[n])
        self.serve()
        res, _ = self.run_job(names)
        self.assertTrue(res.ok, res)
        self.assertEqual(len([u for u in self.lookups if "blobs=true" in u]), 1)
        self.assertEqual(len(self.requests), 5)

    def test_a_failure_in_a_later_part_keeps_the_parts_before_it(self):
        names, data = split(3)
        for n in names:
            self.add(n, data[n])
        self.add(names[1], data[names[1]], published=sha(b"another file"))
        self.serve()
        res, _ = self.run_job(names)
        self.assertEqual((res.error, res.file), ("checksum", names[1]))
        self.assertEqual(res.paths, [self.models() / names[0]], "part 1 finished, part 2 failed, part 3 never started")
        self.assertEqual([n for n, _ in self.requests], names[:2])


class TestVerification(Base):
    def test_resume_needs_space_only_for_remaining_bytes_even_if_range_ignored(self):
        data = b"x" * 1000
        self.add("m.gguf", data)
        self.serve(ignore_range=True)
        self.put("m.gguf.part", data[:900])
        downloads.claim_file(self.models() / "m.gguf", self.REPO)
        with mock.patch.object(downloads.shutil, "disk_usage", return_value=mock.Mock(free=105)):
            res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertEqual(self.requests, [("m.gguf", "bytes=900-")])
        self.assertEqual(res.paths[0].read_bytes(), data)

    def test_a_wrong_checksum_empties_the_part_and_the_next_try_starts_over(self):
        data = b"y" * 1000
        self.add("m.gguf", data, published=sha(b"another file"))
        self.serve()
        res, said = self.run_job(["m.gguf"])
        self.assertEqual((res.error, res.file, res.paths), ("checksum", "m.gguf", []))
        self.assertIn("The SHA-256 checksum does not match the one Hugging Face publishes.", said)
        self.assertIn("The file was not kept; run the command again to download it from the start.", said)
        self.assertFalse((self.models() / "m.gguf").exists())
        part = self.models() / "m.gguf.part"
        self.assertEqual(part.stat().st_size, 0, "a bad file is not resumed")
        self.hashes["m.gguf"] = sha(data)
        res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertEqual(self.requests, [("m.gguf", None), ("m.gguf", None)], "the second try asked for the whole file")

    def test_a_short_file_keeps_its_part_for_resume_and_the_resume_completes_it(self):
        data = b"z" * 1000
        self.add("m.gguf", data)
        self.serve()
        short = {"m.gguf": data[:900]}
        with mock.patch.dict(self.payloads, short):
            res, said = self.run_job([("m.gguf", 1000)])
        self.assertEqual((res.error, res.file), ("size", "m.gguf"))
        self.assertIn("Downloaded size (900) does not match the expected size (1000).", said)
        self.assertTrue((self.models() / "m.gguf.part").exists())
        self.assertFalse((self.models() / "m.gguf").exists())
        res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertEqual(self.requests[-1], ("m.gguf", "bytes=900-"), "the rest was asked for, not the whole file")
        self.assertEqual((self.models() / "m.gguf").read_bytes(), data, "the resumed bytes hash to the published SHA-256")

    def test_a_dropped_connection_is_named_network_and_keeps_the_part(self):
        self.add("m.gguf", b"x" * 1000)

        def fetch(url, part, size, on_progress=None, free_bytes=None):
            part.write_bytes(b"x" * 100)
            raise urllib.error.URLError("down")
        with mock.patch.object(hub, "fetch_file", fetch):
            res, said = self.run_job(["m.gguf"])
        self.assertEqual((res.error, res.file), ("network", "m.gguf"))
        self.assertIn("Download failed (<urlopen error down>). Run the command again to resume.", said)
        self.assertEqual((self.models() / "m.gguf.part").stat().st_size, 100)

    def test_too_little_disk_space_stops_before_the_first_byte(self):
        self.add("big.gguf", b"x" * 1000)
        self.serve()
        with mock.patch.object(downloads.shutil, "disk_usage", return_value=mock.Mock(free=100)):
            res, said = self.run_job([("big.gguf", 5_000_000_000)])
        self.assertEqual((res.error, res.file), ("disk", "big.gguf"))
        self.assertIn("Not enough free disk space: need about 4.9 GB, have 0 MB.", said)
        self.assertEqual(self.requests, [])
        self.assertFalse((self.models() / "big.gguf.part").exists())

    def test_the_download_of_one_repo_never_overwrites_the_same_name_of_another(self):
        self.put("model.gguf", b"AAAA", source="o/a")
        self.add("model.gguf", b"B" * 10)
        self.serve()
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            res = downloads.run("o/b", [("model.gguf", 10)])
        self.assertTrue(res.ok, res)
        self.assertEqual((self.models() / "model.gguf").read_bytes(), b"AAAA")
        self.assertEqual(res.paths[0].read_bytes(), b"B" * 10)
        self.assertNotEqual(res.paths[0].name, "model.gguf")


class TestTheHashIsTakenWhileTheBytesArrive(Base):
    """P5b: the SHA-256 comes from the bytes as they stream in (hub.fetch_file), so a finished file is never read again.
    A resume hashes the bytes already in the .part file once, before the request."""

    @contextlib.contextmanager
    def reads(self):
        """Every file under models/ opened for reading (other than the small .source notes) -> [(name, bytes read)]."""
        real = builtins.open
        seen = []

        class Counted:
            def __init__(self, f, name):
                self.f, self.name, self.count = f, name, 0

            def read(self, n=-1):
                block = self.f.read(n)
                self.count += len(block)
                return block

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.f.close()
                seen.append((self.name, self.count))
                return False

            def __getattr__(self, attr):
                return getattr(self.f, attr)

        def spy(file, mode="r", *a, **k):
            f = real(file, mode, *a, **k)
            if "r" in str(mode) and "+" not in str(mode) and str(self.models()) in str(file) and not str(file).endswith(".source"):
                return Counted(f, Path(file).name)
            return f
        with mock.patch("builtins.open", spy), mock.patch("io.open", spy):
            yield seen

    def test_a_fresh_download_reads_nothing_back(self):
        data = bytes(range(256)) * 5000                    # 1.28 MB: more than one read chunk
        self.add("m.gguf", data)
        self.serve()
        with self.reads() as seen:
            res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertEqual(seen, [], "neither the .part file nor the finished file is read after it was written")
        self.assertEqual(res.paths[0].read_bytes(), data)

    def test_a_part_with_no_listed_size_is_fetched_with_the_free_space_of_models(self):
        """Seen in an audit: a part listed with size 0 was fetched with no bound. downloads gives hub.fetch_file the
        free space of models/, so the fetch can stop before the disk fills (hub.DISK_RESERVE)."""
        data = bytes(range(256)) * 5000
        self.add("m.gguf", data)
        self.serve()
        res, _ = self.run_job([("m.gguf", 0)])
        self.assertTrue(res.ok, res)
        self.assertEqual(res.paths[0].read_bytes(), data)
        (self.models() / "m.gguf").unlink()
        downloads.source_file(self.models() / "m.gguf").unlink()
        with mock.patch.object(downloads.shutil, "disk_usage",
                               lambda _p: shutil_usage(hub.DISK_RESERVE + 500_000)):
            res, said = self.run_job([("m.gguf", 0)])
        self.assertEqual(res.error, "network", said)
        self.assertIn("would leave less than", said)
        self.assertEqual((self.models() / "m.gguf.part").stat().st_size, 0, "the partial file is emptied")

    def test_a_download_is_accepted_on_the_digest_the_fetch_hands_back_not_on_a_second_reading(self):
        self.add("m.gguf", b"x" * 1000)
        calls = []

        def fetch(url, part, size, on_progress=None, free_bytes=None):
            calls.append(url)
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"x" * 1000)
            return sha(b"x" * 1000)
        with mock.patch.object(hub, "fetch_file", fetch), self.reads() as seen:
            res, _ = self.run_job(["m.gguf"])
        self.assertEqual(len(calls), 1, "the fake fetch was the one used (the patch is not vacuous)")
        self.assertTrue(res.ok, res)
        self.assertEqual(seen, [])

        def lying(url, part, size, on_progress=None, free_bytes=None):
            part.write_bytes(b"x" * 1000)                  # the bytes are right, the digest it reports is not
            return "0" * 64
        (self.models() / "m.gguf").unlink()
        with mock.patch.object(hub, "fetch_file", lying):
            res, _ = self.run_job(["m.gguf"])
        self.assertEqual(res.error, "checksum", "the digest the fetch reports decides, the file is not read again")

    def test_a_resume_hashes_the_bytes_already_there_once_and_the_whole_file_matches(self):
        data = bytes(range(256)) * 5000
        self.add("m.gguf", data)
        self.serve()
        self.put("m.gguf.part", data[:300_000], source=None)
        downloads.claim_file(self.models() / "m.gguf", self.REPO)
        with self.reads() as seen:
            res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertEqual(self.requests, [("m.gguf", "bytes=300000-")])
        self.assertEqual(seen, [("m.gguf.part", 300_000)], "one pass over the old bytes only, nothing after the download")
        self.assertEqual(res.paths[0].read_bytes(), data)

    def test_a_server_that_ignores_range_restarts_the_file_and_the_hash(self):
        data = bytes(range(256)) * 5000
        self.add("m.gguf", data)
        self.serve(ignore_range=True)
        self.put("m.gguf.part", b"stale bytes that are not the file" * 9000, source=None)
        downloads.claim_file(self.models() / "m.gguf", self.REPO)
        res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertEqual(self.requests, [("m.gguf", "bytes=%d-" % (len(b"stale bytes that are not the file") * 9000))])
        self.assertEqual(res.paths[0].read_bytes(), data, "restarted cleanly, and the digest only counts the new bytes")


REV = "a" * 40


class TestCatalogPin(Base):
    """A catalog model comes from a fixed commit and must match the catalog's hash, whatever the repo says now."""

    def pin(self, name, data):
        return REV, {name: sha(data)}

    def test_catalog_install_then_reuse_does_not_reread_the_download(self):
        self.add("m.gguf", b"catalog")
        self.serve()
        pin = self.pin("m.gguf", b"catalog")
        with mock.patch.object(hashlib, "file_digest", wraps=hashlib.file_digest) as digest:
            for _ in range(2):
                self.assertTrue(self.run_job(["m.gguf"], pin=pin)[0].ok)
            digest.assert_not_called()
        self.assertEqual(len(self.requests), 1)

    def test_existing_same_size_file_checked_again_after_replacement(self):
        name = "m.gguf"
        self.add(name, b"good")
        self.serve()
        self.put(name, b"good")
        pin = self.pin(name, b"good")
        with mock.patch.object(hashlib, "file_digest", wraps=hashlib.file_digest) as digest:
            for _ in range(2):
                self.assertTrue(self.run_job([name], pin=pin)[0].ok)
            self.assertEqual(digest.call_count, 1)
        self.put("replacement", b"evil")
        (self.models() / "replacement").replace(self.models() / name)
        res, _ = self.run_job([name], pin=pin)
        self.assertTrue(res.ok, res)
        self.assertEqual(res.paths[0].read_bytes(), b"good")
        self.assertEqual((self.models() / name).read_bytes(), b"evil")

    def test_the_url_has_the_revision_not_main(self):
        data = b"c" * 1000
        self.add("m.gguf", data)
        self.serve()
        res, said = self.run_job(["m.gguf"], pin=self.pin("m.gguf", data))
        self.assertTrue(res.ok, res)
        self.assertEqual(self.paths, [f"/{self.REPO}/resolve/{REV}/m.gguf"])
        self.assertIn("the hash in this app's catalog", said)
        self.assertNotIn("Hugging Face publishes", said)

    def test_without_a_pin_the_url_is_main(self):
        self.add("m.gguf", b"c" * 1000)
        self.serve()
        self.run_job(["m.gguf"])
        self.assertEqual(self.paths, [f"/{self.REPO}/resolve/main/m.gguf"])

    def test_a_file_that_does_not_match_the_catalog_hash_is_refused_and_not_kept(self):
        data = b"c" * 1000
        self.add("m.gguf", data, published=False)        # the Hub lists no hash; the file is not what the catalog expected
        self.serve()
        res, said = self.run_job(["m.gguf"], pin=(REV, {"m.gguf": sha(b"what the catalog expected")}))
        self.assertEqual((res.error, res.paths), ("catalog-checksum", []))
        self.assertIn("does not match the hash in this app's catalog", said)
        self.assertFalse((self.models() / "m.gguf").exists())
        self.assertEqual((self.models() / "m.gguf.part").stat().st_size, 0)

    def test_a_live_hash_that_differs_from_the_catalog_is_refused_before_any_byte(self):
        data = b"c" * 1000
        self.add("m.gguf", data, published=sha(b"the owner replaced it"))
        self.serve()
        res, said = self.run_job(["m.gguf"], pin=self.pin("m.gguf", data))
        self.assertEqual((res.error, res.file), ("changed", "m.gguf"))
        self.assertIn("changed after the catalog was checked", said)
        self.assertEqual((self.requests, self.written()), ([], []))

    def test_an_unreachable_hub_does_not_stop_a_pinned_download(self):
        data = b"c" * 1000
        self.add("m.gguf", data)
        self.serve()
        self.offline = True
        res, _ = self.run_job(["m.gguf"], pin=self.pin("m.gguf", data))
        self.assertTrue(res.ok, res)

    def test_a_mirror_still_has_to_match_the_catalog_hash(self):
        self.add("m.gguf", b"mirror made this up" * 50, published=False)   # a mirror's Hub answer cannot be trusted
        self.serve()                                     # HF_BASE points at this "mirror"
        res, _ = self.run_job(["m.gguf"], pin=(REV, {"m.gguf": sha(b"the real file")}))
        self.assertEqual(res.error, "catalog-checksum")
        self.assertFalse((self.models() / "m.gguf").exists())

    def test_a_revision_that_is_not_a_commit_id_is_never_put_in_a_url(self):
        with self.assertRaises(ValueError):
            hub.hf_resolve_url("o/r", "f.gguf", "../main")


class TestCancel(Base):
    def test_a_cancel_in_the_middle_of_a_part_keeps_the_part_and_a_resume_finishes_it(self):
        data = bytes(range(256)) * 12000                    # 3 MB: three read chunks
        self.add("m.gguf", data)
        self.serve()
        stop = threading.Event()
        seen = []

        def progress(done, file):
            seen.append((done, file))
            if done >= 1 << 20:
                stop.set()
        res, said = self.run_job(["m.gguf"], progress=progress, cancelled=stop.is_set)
        self.assertEqual((res.error, res.file, res.paths), ("cancelled", "m.gguf", []))
        part = self.models() / "m.gguf.part"
        self.assertTrue(part.exists())
        self.assertGreaterEqual(part.stat().st_size, 1 << 20)
        self.assertLess(part.stat().st_size, len(data))
        self.assertFalse((self.models() / "m.gguf").exists())
        self.assertNotIn("Download failed", said, "a stop is not a network failure")
        self.assertEqual([f for _, f in seen], ["m.gguf"] * len(seen))
        kept = part.stat().st_size
        stop.clear()
        res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertEqual(self.requests[-1], ("m.gguf", f"bytes={kept}-"))
        self.assertEqual(res.paths[0].read_bytes(), data, "resumed after a cancel, hash of old and new bytes matches")

    def test_the_file_handle_is_closed_by_a_cancel(self):
        data = b"x" * (3 << 20)
        self.add("m.gguf", data)
        self.serve()
        stop = threading.Event()
        res, _ = self.run_job(["m.gguf"], progress=lambda done, f: stop.set(), cancelled=stop.is_set)
        self.assertEqual(res.error, "cancelled")
        (self.models() / "m.gguf.part").unlink()            # fails on Windows if the handle was leaked

    def test_a_cancel_between_parts_stops_before_the_next_part(self):
        names, data = split(3, 1000)
        for n in names:
            self.add(n, data[n])
        self.serve()
        stop = threading.Event()
        res, _ = self.run_job(names, progress=lambda done, f: stop.set() if done >= 1000 else None, cancelled=stop.is_set)
        self.assertEqual((res.error, res.file), ("cancelled", names[1]))
        self.assertEqual(res.paths, [self.models() / names[0]], "part 1 is complete and kept")
        self.assertEqual([n for n, _ in self.requests], [names[0]], "part 2 was never asked for")

    def test_cancelled_is_asked_before_the_first_part_too(self):
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        res, _ = self.run_job(["m.gguf"], cancelled=lambda: True)
        self.assertEqual((res.error, res.file, res.paths), ("cancelled", "m.gguf", []))
        self.assertEqual(self.requests, [])


class TestTheStateFile(Base):
    """track=... makes run() write the dl_* keys the setup page shows for a download started anywhere."""

    def fake_fetch(self, at_part_start=None):
        def fetch(url, part, size, on_progress=None, free_bytes=None):
            name = url.rsplit("/", 1)[-1]
            data = self.payloads[name]
            if at_part_start is not None:
                at_part_start.append(state.get("dl_done"))
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(data)
            for done in range(1, len(data) + 1):
                on_progress(done)
            return sha(data)
        p = mock.patch.object(hub, "fetch_file", fetch)
        p.start()
        self.addCleanup(p.stop)

    def writes(self):
        real, seen = state.update, []

        def spy(mapping):
            seen.append(dict(mapping))
            real(mapping)
        p = mock.patch.object(state, "update", spy)
        p.start()
        self.addCleanup(p.stop)
        return seen

    def test_a_download_without_track_writes_no_state(self):
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        res, _ = self.run_job(["m.gguf"])
        self.assertTrue(res.ok, res)
        self.assertFalse(state.path().exists())

    def test_the_start_writes_what_the_page_shows_and_track_adds_to_it(self):
        names, data = split(2, 300)
        for n in names:
            self.add(n, data[n])
        self.fake_fetch()
        res, _ = self.run_job(names, track={"dl_title": "Big-Q4"})
        self.assertTrue(res.ok, res)
        st = state.all()
        self.assertEqual((st["dl_active"], st["dl_state"], st["dl_title"], st["dl_repo"], st["dl_file"], st["dl_done"], st["dl_total"]),
                         ("1", "downloading", "Big-Q4", self.REPO, names[0], "600", "600"),
                         "on success the job is still active: the speed test that follows is the caller's to report")
        res, _ = self.run_job(names, track={"dl_title": "Big", "dl_file": "x.gguf", "dl_total": 9999})
        st = state.all()
        self.assertEqual((st["dl_file"], st["dl_total"]), ("x.gguf", "9999"), "the caller's own values win")

    def test_progress_reaches_the_state_file_rarely_and_exactly_at_every_part_boundary(self):
        names, data = split(2, 300)
        for n in names:
            self.add(n, data[n])
        at_part_start = []
        self.fake_fetch(at_part_start)
        writes = self.writes()
        res, _ = self.run_job(names, track={"dl_title": "Big"})
        self.assertTrue(res.ok, res)
        done = [w["dl_done"] for w in writes if "dl_done" in w]
        chunk_writes = [d for d in done if d not in (0, 300, 600)]
        self.assertGreaterEqual(len(chunk_writes), 1, "the first chunk is written so progress shows at once")
        self.assertLess(len(chunk_writes), 20, f"600 callbacks wrote {len(chunk_writes)} times")
        self.assertEqual(at_part_start, ["0", "300"], "the file is exact at the end of part 1")
        self.assertEqual(done[-1], 600, "and exact at the end")

    def test_throttling_follows_the_clock(self):
        data = b"x" * 10
        self.add("m.gguf", data)
        self.fake_fetch()
        writes = self.writes()
        now = [0.0]

        class Ticking(downloads.Every):
            def __init__(self, seconds):
                super().__init__(seconds, clock=lambda: now[0])

            def due(self):
                now[0] += 0.25                               # a chunk every quarter second
                return super().due()
        with mock.patch.object(downloads, "Every", Ticking):
            self.run_job(["m.gguf"], track={})
        chunk = [w["dl_done"] for w in writes if w.get("dl_done") not in (None, 0, 10)]
        self.assertEqual(chunk, [1, 3, 5, 7, 9], "one write at the first chunk, then one per 0.5 s window")

    def test_parts_already_there_count_in_the_state_file(self):
        names, data = split(2, 300)
        for n in names:
            self.add(n, data[n])
        self.put(names[0], data[names[0]], source=self.REPO)
        at_part_start = []
        self.fake_fetch(at_part_start)
        res, _ = self.run_job(names, track={})
        self.assertTrue(res.ok, res)
        self.assertEqual(at_part_start, ["300"], "part 1 was already there, so the file says 300 before part 2 starts")

    def test_a_failure_leaves_the_job_inactive_with_state_error(self):
        self.add("m.gguf", b"x" * 1000, published=False)
        res, _ = self.run_job(["m.gguf"], track={"dl_title": "M"})
        self.assertEqual(res.error, "no-checksum")
        st = state.all()
        self.assertEqual((st["dl_active"], st["dl_state"], st["dl_title"]), ("0", "error", "M"))

    def test_a_cancel_says_cancelled_not_error(self):
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        res, _ = self.run_job(["m.gguf"], track={}, cancelled=lambda: True)
        self.assertEqual(res.error, "cancelled")
        self.assertEqual((state.get("dl_active"), state.get("dl_state")), ("0", "cancelled"))

    def test_an_unexpected_exception_still_clears_the_active_flag(self):
        self.add("m.gguf", b"x" * 1000)

        def boom(url, part, size, on_progress=None, free_bytes=None):
            raise RuntimeError("boom")
        with mock.patch.object(hub, "fetch_file", boom), self.assertRaises(RuntimeError):
            self.run_job(["m.gguf"], track={})
        self.assertEqual((state.get("dl_active"), state.get("dl_state")), ("0", "error"))


class TestProgressAndStart(Base):
    def test_progress_counts_all_parts_and_ends_each_part_exactly(self):
        names, data = split(2, 300)
        for n in names:
            self.add(n, data[n])
        self.put(names[0], data[names[0]], source=self.REPO)

        def fetch(url, part, size, on_progress=None, free_bytes=None):
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(data[names[1]])
            for done in (100, 200, 300):
                on_progress(done)
            return sha(data[names[1]])
        seen = []
        with mock.patch.object(hub, "fetch_file", fetch):
            self.run_job(names, progress=lambda done, f: seen.append((done, f)))
        self.assertEqual(seen, [(300, names[0]), (400, names[1]), (500, names[1]), (600, names[1]), (600, names[1])])

    def test_on_start_runs_after_the_gate_and_before_the_first_byte(self):
        self.add("m.gguf", b"x" * 1000)
        self.serve()
        order = []
        res, _ = self.run_job(["m.gguf"], on_start=lambda: order.append(("start", list(self.requests))))
        self.assertTrue(res.ok, res)
        self.assertEqual(order, [("start", [])])

    def test_on_start_does_not_run_when_the_gate_refuses(self):
        self.add("m.gguf", b"x" * 1000, published=False)
        order = []
        res, _ = self.run_job(["m.gguf"], on_start=lambda: order.append(1))
        self.assertEqual(res.error, "no-checksum")
        self.assertEqual(order, [])


class TestLocalPath(Base):
    """Two repos can both ship `model.gguf`. A file is reused only if it came from this repo (or, when nothing
    says where it came from, only if its size is the expected one); otherwise it is stored under a separate name."""

    def test_download_records_where_the_file_came_from(self):
        self.add("model.gguf", b"x" * 10)
        self.serve()
        res, _ = self.run_job(["model.gguf"])
        self.assertEqual(downloads.local_path(self.REPO, "model.gguf", 10), (res.paths[0], True))
        self.assertEqual(downloads.local_path("o/b", "model.gguf", 10)[1], False)

    def test_same_repo_reuses_its_file(self):
        self.put("model.gguf", b"x" * 10, source="o/a")
        self.assertEqual(downloads.local_path("o/a", "model.gguf", 10), (downloads.models_dir() / "model.gguf", True))
        self.assertFalse(downloads.local_path("o/a", "model.gguf", 11)[1])

    def test_foreign_later_shard_blocks_the_plain_and_claimed_prefixes(self):
        names, data = split(2)
        for n in names:
            self.add(n, data[n])
        self.serve()
        for prefix in ("", "org--repo-GGUF--"):
            self.put(prefix + names[1], b"old", source="o/a")
        res, _ = self.run_job(names)
        self.assertTrue(res.ok, res)
        self.assertEqual(res.paths[1].name, res.paths[0].name.replace("-00001-", "-00002-"))
        for prefix in ("", "org--repo-GGUF--"):
            path = self.models() / (prefix + names[1])
            self.assertEqual(path.read_bytes(), b"old")
            self.assertEqual(downloads.source_file(path).read_text(), "o/a")

    def test_other_repo_gets_its_own_name_and_does_not_see_the_first_as_installed(self):
        self.put("model.gguf", b"x", source="o/a")
        path, have = downloads.local_path("o/b", "model.gguf", 10)
        self.assertFalse(have)
        self.assertNotEqual(path.name, "model.gguf")
        self.assertTrue(path.name.endswith("model.gguf"))
        self.assertEqual(path.parent, downloads.models_dir())

    def test_file_of_unknown_origin_is_reused_only_if_the_size_matches(self):
        self.put("model.gguf", b"x" * 10)
        self.assertTrue(downloads.local_path("o/a", "model.gguf", 10)[1])
        self.assertFalse(downloads.local_path("o/a", "model.gguf", 11)[1])

    def test_partial_download_of_another_repo_is_not_resumed(self):
        self.put("model.gguf.part", b"AAAA")
        downloads.claim_file(downloads.models_dir() / "model.gguf", "o/a")
        path, have = downloads.local_path("o/b", "model.gguf", 10)
        self.assertFalse(have)
        self.assertNotEqual(path.name, "model.gguf")

    def test_every_part_of_a_split_model_gets_the_name_its_first_part_gets(self):
        """llama.cpp finds parts 2..N by the first part's name, so all parts share one prefix (or none). Here the other
        repo owns only part 1's plain name; part 2's plain name is free, and must still not be used."""
        p1, p2 = "Big-Q4_K_M-00001-of-00002.gguf", "Big-Q4_K_M-00002-of-00002.gguf"
        self.put(p1, b"x", source="o/a")
        first, _ = downloads.local_path("o/b", p1, 10)
        second, _ = downloads.local_path("o/b", p2, 10)
        self.assertNotEqual(first.name, p1)
        self.assertEqual(second.name, first.name.replace("-00001-of-", "-00002-of-"))

    def test_a_later_part_already_here_is_reused_when_part_one_is(self):
        p1, p2 = "Big-Q4_K_M-00001-of-00002.gguf", "Big-Q4_K_M-00002-of-00002.gguf"
        self.put(p1, b"x", source="o/a")
        self.put(p2, b"x" * 10, source="o/a")
        self.assertEqual(downloads.local_path("o/a", p2, 10), (downloads.models_dir() / p2, True))

    def test_the_claim_file_sits_next_to_the_model_file(self):
        path = downloads.models_dir() / "m.gguf"
        downloads.models_dir().mkdir(parents=True)
        downloads.claim_file(path, "o/a")
        self.assertEqual(downloads.source_file(path), downloads.models_dir() / "m.gguf.source")
        self.assertEqual(downloads.source_file(path).read_text(encoding="utf-8"), "o/a")


class TestModelsDir(unittest.TestCase):
    def test_models_dir_is_read_at_call_time(self):
        with mock.patch.dict(os.environ, {"MODELS_DIR": "/somewhere/else"}):
            self.assertEqual(downloads.models_dir(), Path("/somewhere/else"))
        with mock.patch.dict(os.environ):
            os.environ.pop("MODELS_DIR", None)
            self.assertEqual(downloads.models_dir(), downloads.ROOT / "models")


class TestEvery(unittest.TestCase):
    def test_due_is_true_first_then_once_per_window(self):
        now = [100.0]
        every = downloads.Every(0.5, clock=lambda: now[0])
        self.assertTrue(every.due())
        self.assertFalse(every.due())
        now[0] += 0.49
        self.assertFalse(every.due())
        now[0] += 0.02
        self.assertTrue(every.due())
        self.assertFalse(every.due())

    def test_the_progress_window_is_half_a_second(self):
        self.assertEqual(downloads.PROGRESS_EVERY, 0.5)


if __name__ == "__main__":
    unittest.main()
