"""Tests for launchpad/engines/transcribe/server.py: true streaming speech to text with transcribe.cpp and Nvidia's
Nemotron 3.5 ASR streaming model.

The transcribe-cpp package is not installed in the project's Python, and must not be: fake_transcribe_cpp stands in
(sys.modules["transcribe_cpp"]). Its names follow transcribe.cpp at fcdf11c, bindings/python/src/transcribe_cpp/
__init__.py, which was read for this engine: Model(path), Session(model, n_threads=...), Session.stream(task=...,
language=...) -> Stream, Stream.feed(pcm) / finalize() -> StreamUpdate, Stream.text() -> StreamText(full, committed,
tentative), Stream.reset(); the audio is 16 kHz mono float32 and one stream may be open per model. What is checked is
the engine's own behaviour: the PCM16 to float32 conversion, one stream at a time, what each route answers, a
failure said in words, where the model file is looked for, and that --pull checks size and SHA-256 before a file
is renamed into place. No test touches the network or the real models folder.
"""
import hashlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fake_transcribe_cpp  # noqa: E402
import speech_audio  # noqa: E402
from test_engine_server import Running, load_entry  # noqa: E402

tr = load_entry("transcribe", "engine_transcribe")

DEFAULT_FILE = "nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf"


class Base(unittest.TestCase):
    """A temporary models folder holding a stand-in model file, the fake transcribe_cpp, a server on a free port."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lp-test-transcribe-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        (self.tmp / DEFAULT_FILE).write_bytes(b"not a real model")
        self.fake = fake_transcribe_cpp.fake_module()
        patcher = mock.patch.dict(sys.modules, {"transcribe_cpp": self.fake})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = [1000.0]
        self.engine = tr.Transcriber(model_dir=self.tmp, clock=lambda: self.clock[0])
        self.run_ = Running(self, tr.make_server(0, self.engine))

    def call(self, method, path, body=None, headers=None):
        return self.run_.call(method, path, body=body, headers=headers)

    def start(self, body=None):
        status, data, _ = self.call("POST", "/v1/stream/start", body=body)
        return status, data

    def feed(self, stream, pcm):
        status, data, _ = self.call("POST", f"/v1/stream/feed?stream={stream}", body=pcm)
        return status, data

    def finish(self, stream):
        status, data, _ = self.call("POST", f"/v1/stream/finish?stream={stream}", body=b"")
        return status, data


class TestPcmConversion(unittest.TestCase):
    def test_pcm16_becomes_float32_exactly_on_known_samples(self):
        import array
        pcm = array.array("h", [0, 1, -1, 16384, -16384, 32767, -32768])
        if sys.byteorder == "big":
            pcm.byteswap()           # the wire format is little-endian whatever the host is
        floats = tr.pcm16_to_float32(pcm.tobytes())
        self.assertEqual(floats.typecode, "f")
        self.assertEqual(list(floats), [0.0, 1 / 32768, -1 / 32768, 0.5, -0.5, 32767 / 32768, -1.0])

    def test_it_matches_the_test_helper_on_speech_like_audio(self):
        pcm = speech_audio.speech_like(1.0, seed=3)
        self.assertEqual(list(tr.pcm16_to_float32(pcm)), list(speech_audio.pcm16_to_float32(pcm)))

    def test_it_reads_little_endian_bytes_whatever_the_host(self):
        self.assertEqual(list(tr.pcm16_to_float32(b"\x00\x40")), [0.5])           # 0x4000
        self.assertEqual(list(tr.pcm16_to_float32(b"\x00\xc0")), [-0.5])          # 0xc000


class TestStreaming(Base):
    def test_start_returns_a_stream_id(self):
        status, data = self.start()
        self.assertEqual(status, 200)
        self.assertEqual(list(data), ["stream"])
        self.assertTrue(data["stream"] and isinstance(data["stream"], str))

    def test_start_accepts_a_language_and_passes_it_on(self):
        seen = []
        real = self.fake.Session.stream
        self.fake.Session.stream = lambda s, **kw: seen.append(kw) or real(s, **kw)
        status, _ = self.start(json.dumps({"language": "en"}).encode())
        self.assertEqual(status, 200)
        self.assertEqual(seen[0]["language"], "en")
        self.assertEqual(seen[0]["task"], "transcribe")

    def test_start_refuses_a_body_that_is_not_the_documented_json(self):
        for body in (b"{nope", b"[1]", json.dumps({"language": 5}).encode(), json.dumps({"language": "x" * 40}).encode()):
            with self.subTest(body=body):
                status, data = self.start(body)
                self.assertEqual(status, 400)
                self.assertRegex(data["error"], "JSON|language")      # in words, not a traceback
        self.assertEqual(self.start()[0], 200, "none of the refused calls opened a stream")

    def test_a_second_start_while_one_is_open_is_409_in_words(self):
        self.assertEqual(self.start()[0], 200)
        status, data = self.start()
        self.assertEqual(status, 409)
        self.assertIn("one stream at a time", data["error"])

    def test_an_abandoned_stream_is_replaced_after_it_has_been_idle_for_a_while(self):
        first = self.start()[1]["stream"]
        self.clock[0] += tr.IDLE_SECONDS - 1
        self.assertEqual(self.start()[0], 409)
        self.clock[0] += 2
        status, data = self.start()
        self.assertEqual(status, 200)
        self.assertNotEqual(data["stream"], first)
        status, data = self.feed(first, speech_audio.speech_like(0.5))
        self.assertEqual(status, 404)

    def test_each_feed_keeps_an_open_stream_from_going_idle(self):
        stream = self.start()[1]["stream"]
        for _ in range(3):
            self.clock[0] += tr.IDLE_SECONDS - 1
            self.assertEqual(self.feed(stream, speech_audio.speech_like(0.5))[0], 200)
        self.assertEqual(self.start()[0], 409)

    def test_the_text_grows_as_half_second_parts_are_fed_tentative_first_then_committed(self):
        stream = self.start()[1]["stream"]
        parts = speech_audio.chunks(speech_audio.speech_like(3.0), seconds=0.5)
        shown = []
        for part in parts:
            status, data = self.feed(stream, part)
            self.assertEqual(status, 200)
            shown.append(data)
        displays = [d["display"] for d in shown]
        self.assertEqual(displays, sorted(displays, key=len), "the text never shrinks")
        self.assertGreater(len(displays[-1]), len(displays[0]))
        self.assertEqual(shown[0]["committed"], "")
        self.assertEqual(shown[0]["tentative"], "one", "the newest word is tentative first")
        self.assertEqual(shown[1]["committed"], "one", "and committed when more audio arrived")
        for d in shown:
            self.assertEqual(d["display"], d["committed"] + d["tentative"])
            self.assertFalse(d["is_final"])
        self.assertGreater(shown[-1]["audio_committed_ms"], shown[1]["audio_committed_ms"])
        self.assertEqual(shown[-1]["input_received_ms"], 3000)

    def test_the_reply_has_the_documented_shape(self):
        stream = self.start()[1]["stream"]
        data = self.feed(stream, speech_audio.speech_like(0.5))[1]
        self.assertEqual(set(data), {"committed", "tentative", "display", "is_final", "revision", "input_received_ms",
                                     "audio_committed_ms", "ms"})
        self.assertIsInstance(data["revision"], int)
        self.assertIsInstance(data["ms"], (int, float))
        self.assertGreaterEqual(data["ms"], 0)

    def test_the_model_gets_float32_samples_not_the_raw_bytes(self):
        stream = self.start()[1]["stream"]
        self.feed(stream, speech_audio.speech_like(0.5))
        self.assertEqual(self.fake.fed, [8000], "8000 samples: 0.5 s at 16 kHz, not 16000 bytes")

    def test_the_model_is_loaded_once_and_only_at_the_first_start(self):
        made = []
        real = self.fake.Model.__init__
        self.fake.Model.__init__ = lambda s, path, *a, **kw: (made.append(path), real(s, path, *a, **kw))[1]
        self.assertEqual(made, [])
        stream = self.start()[1]["stream"]
        self.finish(stream)
        self.start()
        self.assertEqual(made, [str(self.tmp / DEFAULT_FILE)])

    def test_an_odd_byte_count_is_400_in_words(self):
        stream = self.start()[1]["stream"]
        status, data = self.feed(stream, b"\x00" * 7)
        self.assertEqual(status, 400)
        self.assertIn("16-bit", data["error"])
        self.assertEqual(self.fake.fed, [])
        self.assertEqual(self.feed(stream, speech_audio.speech_like(0.5))[0], 200, "the stream is still open")

    def test_an_empty_body_is_400_in_words(self):
        stream = self.start()[1]["stream"]
        status, data = self.feed(stream, b"")
        self.assertEqual(status, 400)
        self.assertIn("audio", data["error"])

    def test_an_unknown_or_missing_stream_id_is_404_in_words(self):
        self.start()
        for path in ("/v1/stream/feed?stream=nope", "/v1/stream/feed", "/v1/stream/finish?stream=nope"):
            with self.subTest(path=path):
                status, data, _ = self.call("POST", path, body=speech_audio.speech_like(0.5))
                self.assertEqual(status, 404)
                self.assertIn("stream", data["error"])
        self.assertEqual(self.fake.fed, [])

    def test_finish_gives_the_final_text_and_closes_the_stream_so_a_new_one_can_start(self):
        stream = self.start()[1]["stream"]
        for part in speech_audio.chunks(speech_audio.speech_like(2.0), seconds=0.5):
            last = self.feed(stream, part)[1]
        self.assertNotEqual(last["tentative"], "")
        status, data = self.finish(stream)
        self.assertEqual(status, 200)
        self.assertTrue(data["is_final"])
        self.assertEqual(data["tentative"], "")
        self.assertEqual(data["committed"], "one two three four")
        self.assertEqual(data["display"], "one two three four")
        self.assertEqual(self.fake.finalized, 1)
        self.assertEqual(self.feed(stream, speech_audio.speech_like(0.5))[0], 404, "the stream is closed")
        self.assertEqual(self.finish(stream)[0], 404)
        status, data = self.start()
        self.assertEqual(status, 200, "the model's one stream was given back")
        self.assertNotEqual(data["stream"], stream)

    def test_a_finished_stream_is_never_touched_again_and_a_new_start_works(self):
        """The real Stream is unusable after reset() (transcribe.cpp fcdf11c: it raises "stream has been reset"), and
        the fake does the same, so touching a closed stream would show here as a 500 and not as a 404 in words."""
        stream = self.start()[1]["stream"]
        self.feed(stream, speech_audio.speech_like(0.5))
        self.finish(stream)
        fed_before = list(self.fake.fed)
        status, data = self.feed(stream, speech_audio.speech_like(0.5))
        self.assertEqual(status, 404)
        self.assertIn("No open stream", data["error"])
        self.assertEqual(self.finish(stream)[0], 404)
        self.assertEqual(self.fake.fed, fed_before, "the closed stream did not reach the model")
        status, data = self.start()
        self.assertEqual(status, 200)
        self.assertEqual(self.feed(data["stream"], speech_audio.speech_like(0.5))[1]["display"], "one")

    def test_a_new_stream_starts_with_no_text_from_the_one_before(self):
        stream = self.start()[1]["stream"]
        self.feed(stream, speech_audio.speech_like(1.0))
        self.finish(stream)
        stream = self.start()[1]["stream"]
        self.assertEqual(self.feed(stream, speech_audio.speech_like(0.5))[1]["display"], "one")

    def test_a_transcribe_error_on_feed_is_500_in_words_and_the_stream_is_closed(self):
        self.fake = fake_transcribe_cpp.fake_module(fail_after=2)
        with mock.patch.dict(sys.modules, {"transcribe_cpp": self.fake}):
            engine = tr.Transcriber(model_dir=self.tmp)
            run = Running(self, tr.make_server(0, engine))
            stream = run.call("POST", "/v1/stream/start")[1]["stream"]
            pcm = speech_audio.speech_like(0.5)
            self.assertEqual(run.call("POST", f"/v1/stream/feed?stream={stream}", body=pcm)[0], 200)
            status, data, _ = run.call("POST", f"/v1/stream/feed?stream={stream}", body=pcm)
            self.assertEqual(status, 500)
            self.assertIn("told to fail", data["error"])
            self.assertIn("TranscribeError", data["error"])
            self.assertEqual(run.call("POST", f"/v1/stream/feed?stream={stream}", body=pcm)[0], 404, "closed")
            self.assertEqual(run.call("POST", "/v1/stream/start")[0], 200, "and the model is free again")

    def test_a_model_that_cannot_stream_is_said_in_words(self):
        self.fake = fake_transcribe_cpp.fake_module(streaming=False)
        with mock.patch.dict(sys.modules, {"transcribe_cpp": self.fake}):
            run = Running(self, tr.make_server(0, tr.Transcriber(model_dir=self.tmp)))
            status, data, _ = run.call("POST", "/v1/stream/start")
        self.assertEqual(status, 500)
        self.assertIn("does not support streaming", data["error"])

    def test_start_without_the_model_file_says_to_run_pull(self):
        for child in self.tmp.iterdir():
            child.unlink()
        status, data = self.start()
        self.assertEqual(status, 503)
        self.assertIn("--pull", data["error"])

    def test_another_web_page_cannot_use_the_stream(self):
        status, data, _ = self.call("POST", "/v1/stream/start", headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(self.start()[0], 200, "the refused request opened nothing")


class TestHealthAndModelFile(Base):
    def test_health_says_the_model_is_installed(self):
        status, data, _ = self.call("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"status": "ok", "engine": "transcribe", "model_installed": True, "model": DEFAULT_FILE})

    def test_health_without_the_model_file(self):
        (self.tmp / DEFAULT_FILE).unlink()
        data = self.call("GET", "/health")[1]
        self.assertEqual((data["status"], data["model_installed"]), ("ok", False))
        self.assertEqual(data["model"], DEFAULT_FILE, "it names the file --pull would fetch")

    def test_a_part_file_is_not_a_model(self):
        (self.tmp / DEFAULT_FILE).unlink()
        (self.tmp / (DEFAULT_FILE + ".part")).write_bytes(b"half")
        self.assertFalse(self.call("GET", "/health")[1]["model_installed"])

    def test_the_q8_file_is_used_when_it_is_the_one_there(self):
        q8 = "nemotron-3.5-asr-streaming-0.6b-Q8_0.gguf"
        (self.tmp / DEFAULT_FILE).unlink()
        (self.tmp / q8).write_bytes(b"x")
        data = self.call("GET", "/health")[1]
        self.assertEqual((data["model_installed"], data["model"]), (True, q8))

    def test_the_default_model_folder_is_in_models_engines_and_git_ignored(self):
        self.assertEqual(tr.MODEL_DIR.parts[-3:], ("models", "engines", "transcribe"))
        ignore = (tr.REPO / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("models/engines/*", ignore)


class FakeResponse:
    """What urllib's opener returns: read(n), geturl(), headers, and a context manager."""

    def __init__(self, data: bytes, url="https://us.aws.cdn.hf.co/file"):
        self.buf, self.url, self.headers = io.BytesIO(data), url, {"Content-Length": str(len(data))}

    def read(self, n=-1):
        return self.buf.read(n)

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestPull(unittest.TestCase):
    PAYLOAD = b"tiny gguf stand-in" * 1000

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lp-test-pull-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.files = {"Q4_K_M": {"quant": "Q4_K_M", "name": "model-Q4_K_M.gguf", "size": len(self.PAYLOAD),
                                 "sha256": hashlib.sha256(self.PAYLOAD).hexdigest()}}
        self.said, self.asked = [], []

    def pull(self, data=None, url="https://us.aws.cdn.hf.co/file", quant="Q4_K_M", files=None):
        def opener(asked):
            self.asked.append(asked)
            self.said.append("<download>")
            return FakeResponse(self.PAYLOAD if data is None else data, url)
        return tr.pull(quant, model_dir=self.tmp, opener=opener, say=self.said.append, files=files or self.files)

    def test_a_good_file_is_renamed_into_place_and_no_part_file_is_left(self):
        path = self.pull()
        self.assertEqual(path, self.tmp / "model-Q4_K_M.gguf")
        self.assertEqual(path.read_bytes(), self.PAYLOAD)
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["model-Q4_K_M.gguf"])

    def test_it_asks_for_the_pinned_revision_over_https(self):
        self.pull()
        manifest = json.loads((tr.HERE / "engine.json").read_text(encoding="utf-8"))
        self.assertEqual(self.asked, [f"https://huggingface.co/{manifest['model']['repo']}/resolve/"
                                      f"{manifest['model']['revision']}/model-Q4_K_M.gguf"])

    def test_the_licence_is_printed_before_the_download_starts(self):
        self.pull()
        first = self.said.index("<download>")
        before = " ".join(self.said[:first])
        self.assertIn("OpenMDW-1.1", before)
        self.assertIn("https://openmdw.ai/license/1-1/", before)

    def test_a_wrong_sha256_is_refused_and_the_part_file_is_removed(self):
        same_size = b"X" * len(self.PAYLOAD)
        with self.assertRaises(tr.PullError) as ctx:
            self.pull(data=same_size)
        self.assertIn("SHA-256", str(ctx.exception))
        self.assertEqual(list(self.tmp.iterdir()), [], "neither the .part nor the final file is left")

    def test_a_wrong_size_is_refused_and_the_part_file_is_removed(self):
        for data in (self.PAYLOAD[:-1], self.PAYLOAD + b"more"):
            with self.subTest(size=len(data)):
                with self.assertRaises(tr.PullError) as ctx:
                    self.pull(data=data)
                self.assertIn("bytes", str(ctx.exception))
                self.assertEqual(list(self.tmp.iterdir()), [])

    def test_a_file_that_is_already_there_and_checks_out_is_not_downloaded_again(self):
        self.pull()
        self.asked.clear()
        self.pull()
        self.assertEqual(self.asked, [])
        self.assertTrue(any("already" in line for line in self.said))

    def test_a_bad_file_already_there_is_replaced(self):
        (self.tmp / "model-Q4_K_M.gguf").write_bytes(b"old and wrong")
        self.pull()
        self.assertEqual((self.tmp / "model-Q4_K_M.gguf").read_bytes(), self.PAYLOAD)

    def test_a_plain_http_redirect_is_refused(self):
        handler = tr.HttpsOnlyRedirect()
        request = urllib.request.Request("https://huggingface.co/x")
        with self.assertRaises(urllib.error.URLError) as ctx:
            handler.redirect_request(request, None, 302, "Found", {}, "http://cdn.example/x")
        self.assertIn("https", str(ctx.exception))
        followed = handler.redirect_request(request, None, 302, "Found", {}, "https://us.aws.cdn.hf.co/x")
        self.assertEqual(followed.full_url, "https://us.aws.cdn.hf.co/x")

    def test_a_download_that_ended_on_plain_http_is_refused_whatever_the_opener_did(self):
        with self.assertRaises(tr.PullError) as ctx:
            self.pull(url="http://cdn.example/file")
        self.assertIn("https", str(ctx.exception))
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_a_network_failure_is_said_in_words_and_leaves_nothing(self):
        def opener(url):
            raise urllib.error.URLError("no route")
        with self.assertRaises(tr.PullError) as ctx:
            tr.pull("Q4_K_M", model_dir=self.tmp, opener=opener, say=lambda s: None, files=self.files)
        self.assertIn("no route", str(ctx.exception))
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_an_unknown_quant_is_refused_in_words(self):
        with self.assertRaises(tr.PullError) as ctx:
            self.pull(quant="Q2_K")
        self.assertIn("Q4_K_M", str(ctx.exception))
        self.assertEqual(self.asked, [])

    def test_main_pull_returns_1_with_the_reason_when_the_file_does_not_match(self):
        err = io.StringIO()
        with mock.patch.object(tr, "model_files", return_value=self.files), \
                mock.patch.object(tr, "MODEL_DIR", self.tmp), \
                mock.patch.object(tr, "open_url", lambda url: FakeResponse(b"X" * len(self.PAYLOAD))), \
                mock.patch("sys.stderr", err), mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(tr.main(["--pull"]), 1)
        self.assertIn("SHA-256", err.getvalue())


class TestManifest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((tr.HERE / "engine.json").read_text(encoding="utf-8"))

    def test_the_manifest_and_the_server_agree(self):
        self.assertEqual(self.manifest["name"], "transcribe")
        self.assertEqual(self.manifest["kind"], "speech")
        for route in ("POST /v1/stream/start", "POST /v1/stream/feed", "POST /v1/stream/finish"):
            self.assertIn(route, self.manifest["api"]["routes"])
        self.assertEqual(self.manifest["api"]["health"], "/health")
        self.assertEqual(self.manifest["setup"][0], "--pull")

    def test_every_host_the_download_and_install_use_is_listed(self):
        for host in ("pypi.org", "files.pythonhosted.org", "huggingface.co", "us.aws.cdn.hf.co"):
            self.assertIn(host, self.manifest["hosts"])

    def test_the_two_quantisations_are_pinned_with_a_size_and_a_full_sha256(self):
        files = tr.model_files()
        self.assertEqual(set(files), {"Q4_K_M", "Q8_0"})
        for quant, entry in files.items():
            with self.subTest(quant=quant):
                self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
                self.assertGreater(entry["size"], 400_000_000)
                self.assertTrue(entry["name"].endswith(f"-{quant}.gguf"))
        self.assertEqual(tr.DEFAULT_QUANT, "Q4_K_M")
        self.assertEqual(files["Q4_K_M"]["size"], 495831520)
        self.assertTrue(files["Q4_K_M"]["sha256"].startswith("41c99fa5fb6f"))
        self.assertEqual(files["Q8_0"]["size"], 751094240)
        self.assertTrue(files["Q8_0"]["sha256"].startswith("b94545b313b3"))

    def test_the_model_is_pinned_to_a_commit_not_a_branch(self):
        self.assertRegex(self.manifest["model"]["revision"], r"^[0-9a-f]{40}$")

    def test_the_licence_summary_names_the_licence_and_the_other_one(self):
        licence = self.manifest["licence"]
        self.assertIn("OpenMDW-1.1", licence["name"])
        self.assertIn("MIT", licence["name"])
        self.assertTrue(licence["url"].startswith("https://"))


if __name__ == "__main__":
    unittest.main()
