"""Self-tests for the speech test doubles: they must behave like the programs they stand in for, or every later test
that uses them proves nothing.

What they stand in for, and the commits the facts were read at:
  fake_whisper_server.py   whisper.cpp's `whisper-server` (ggml-org/whisper.cpp c331e9c, examples/server/server.cpp)
  fake_transcribe_cpp.py   the transcribe.cpp Python streaming API (handy-computer/transcribe.cpp fcdf11c,
                           bindings/python/src/transcribe_cpp/__init__.py)
  fake_realtime_server.py  llama-server's WebSocket /v1/realtime transcription (ggml-org/llama.cpp fdbe493,
                           tools/server/README.md and server-realtime.cpp)
  speech_audio.py          audio made in code, so no binary file is committed
  fixtures/whisper_release_reconstructed.json   a whisper.cpp release listing (reconstructed, see its _provenance)
Everything runs on this computer only: random free ports on 127.0.0.1, temp dirs, no network, no real binary (rule 2).
"""
import array
import base64
import http.client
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
import unittest.mock
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fake_realtime_server as frs  # noqa: E402
import fake_transcribe_cpp as ftc  # noqa: E402
import fake_whisper_server as fws  # noqa: E402
import fakes  # noqa: E402
import speech_audio as sa  # noqa: E402

WHISPER_SCRIPT = HERE / "fake_whisper_server.py"
REALTIME_SCRIPT = HERE / "fake_realtime_server.py"
FIXTURE = HERE / "fixtures" / "whisper_release_reconstructed.json"


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_process(case: unittest.TestCase, script: Path, *args, expect_ready=True):
    """Start a fake as a real process on a free port; returns (process, port). It is stopped by the test's cleanup."""
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(script), "--port", str(port), *args], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True)
    guard = threading.Timer(30, proc.kill)      # a hung start must not hang the suite
    guard.start()

    def stop():
        guard.cancel()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
        proc.stdout.close()

    case.addCleanup(stop)
    if expect_ready:
        for line in proc.stdout:
            if "ready" in line:
                break
        else:
            case.fail("the fake never printed its ready line")
    return proc, port


def http_call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        reply = conn.getresponse()
        return reply.status, reply.read(), reply
    finally:
        conn.close()


class TestSpeechAudio(unittest.TestCase):
    def test_silence_is_zero_samples_of_the_right_length(self):
        pcm = sa.silence(0.5)
        self.assertEqual(len(pcm), 16000)       # 8000 samples * 2 bytes
        self.assertEqual(pcm, bytes(16000))
        self.assertEqual(len(sa.silence(1, rate=8000)), 16000)

    def test_tone_has_the_length_and_stays_inside_the_amplitude(self):
        pcm = sa.tone(1.0, hz=440, amplitude=0.3)
        samples = array.array("h")
        samples.frombytes(pcm)
        if sys.byteorder == "big":
            samples.byteswap()
        self.assertEqual(len(samples), 16000)
        peak = max(abs(x) for x in samples)
        self.assertGreater(peak, 0.25 * 32767)
        self.assertLessEqual(peak, 0.3 * 32767 + 1)

    def test_speech_like_is_deterministic_per_seed_and_not_silent(self):
        a, b = sa.speech_like(2.0, seed=1), sa.speech_like(2.0, seed=1)
        self.assertEqual(a, b)
        self.assertNotEqual(a, sa.speech_like(2.0, seed=2))
        self.assertEqual(len(a), 2 * 16000 * 2)
        self.assertTrue(any(a))
        self.assertTrue(any(sa.pcm16_to_float32(a)))

    def test_wav_header_reads_back_with_the_wave_module(self):
        pcm = sa.tone(0.25, rate=8000)
        data = sa.wav(pcm, rate=8000)
        self.assertEqual(len(data), 44 + len(pcm))
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(data[8:12], b"WAVE")
        with wave.open(io.BytesIO(data)) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 8000))
            self.assertEqual(w.getnframes(), 2000)
            self.assertEqual(w.readframes(2000), pcm)

    def test_chunks_add_up_to_the_input_and_the_last_may_be_short(self):
        pcm = sa.tone(1.3)
        parts = sa.chunks(pcm, seconds=0.5)
        self.assertEqual(len(parts), 3)
        self.assertEqual(b"".join(parts), pcm)
        self.assertEqual([len(p) for p in parts[:2]], [16000, 16000])
        self.assertLess(len(parts[-1]), 16000)
        self.assertEqual(sa.chunks(b""), [])

    def test_float32_conversion_range_and_length(self):
        pcm = array.array("h", [0, 16384, -16384, 32767, -32768])
        if sys.byteorder == "big":
            pcm.byteswap()
        out = sa.pcm16_to_float32(pcm.tobytes())
        self.assertEqual(out.typecode, "f")
        self.assertEqual(list(out), [0.0, 0.5, -0.5, 32767 / 32768, -1.0])
        self.assertTrue(all(-1.0 <= x <= 1.0 for x in sa.pcm16_to_float32(sa.tone(0.1))))

    def test_duration_in_seconds(self):
        self.assertEqual(sa.duration(sa.silence(1.5), 16000), 1.5)
        self.assertEqual(sa.duration(sa.silence(1.0, rate=8000), 8000), 1.0)


class TestFakeWhisperServer(unittest.TestCase):
    def start(self, *args, **kw):
        return start_process(self, WHISPER_SCRIPT, *args, **kw)

    def post(self, port, wav_bytes=b"", path="/inference", fields=None, send_file=True):
        files = {"file": ("a.wav", wav_bytes, "audio/wav")} if send_file else {}
        ctype, body = fws.encode_multipart(fields or {}, files)
        status, data, reply = http_call(port, "POST", path, body, {"Content-Type": ctype})
        return status, data, reply

    def test_health_is_503_while_loading_then_200(self):
        _, port = self.start("--load", "1.0")
        status, data, _ = http_call(port, "GET", "/health")
        self.assertEqual((status, json.loads(data)), (503, {"status": "loading model"}))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            status, data, _ = http_call(port, "GET", "/health")
            if status == 200:
                break
            time.sleep(0.1)
        self.assertEqual((status, json.loads(data)), (200, {"status": "ok"}))

    def test_listens_on_this_computer_only_and_prints_its_arguments_first(self):
        proc, port = self.start("--load", "0", "-m", "x.bin", expect_ready=False)
        first = proc.stdout.readline()
        self.assertIn("-m", first)
        self.assertIn("x.bin", first)
        self.assertIn("ready", proc.stdout.readline())

    def test_json_is_the_default_reply(self):
        _, port = self.start("--load", "0")
        status, data, reply = self.post(port, sa.wav(sa.tone(1.0)))
        self.assertEqual(status, 200)
        self.assertIn("application/json", reply.getheader("Content-Type"))
        self.assertEqual(json.loads(data), {"text": "one two"})

    def test_text_format(self):
        _, port = self.start("--load", "0")
        status, data, reply = self.post(port, sa.wav(sa.tone(1.0)), fields={"response_format": "text"})
        self.assertEqual(status, 200)
        self.assertEqual(reply.getheader("Content-Type"), "text/html; charset=utf-8")
        self.assertEqual(data.decode("utf-8"), "one two")

    def test_verbose_json_format(self):
        _, port = self.start("--load", "0")
        status, data, _ = self.post(port, sa.wav(sa.tone(2.0)), fields={"response_format": "verbose_json"})
        body = json.loads(data)
        self.assertEqual(status, 200)
        self.assertEqual((body["task"], body["language"], body["text"]), ("transcribe", "english", "one two three four"))
        self.assertAlmostEqual(body["duration"], 2.0, places=2)
        self.assertEqual(body["segments"], [{"id": 0, "text": "one two three four", "start": 0.0, "end": body["duration"]}])

    def test_the_text_grows_with_the_audio_and_silence_gives_nothing(self):
        _, port = self.start("--load", "0")
        seen = [json.loads(self.post(port, sa.wav(sa.tone(s)))[1])["text"] for s in (0.4, 0.5, 1.0, 1.5, 3.0)]
        self.assertEqual(seen, ["", "one", "one two", "one two three", "one two three four five six"])
        self.assertEqual(json.loads(self.post(port, sa.wav(sa.silence(3.0)))[1]), {"text": ""})

    def test_a_fixed_text_overrides(self):
        _, port = self.start("--load", "0", "--text", "hello there")
        self.assertEqual(json.loads(self.post(port, sa.wav(sa.silence(0.2)))[1]), {"text": "hello there"})

    def test_a_missing_file_field_is_400(self):
        _, port = self.start("--load", "0")
        status, data, _ = self.post(port, send_file=False, fields={"temperature": "0"})
        self.assertEqual((status, json.loads(data)), (400, {"error": "no 'file' field in the request"}))

    def test_audio_that_is_not_a_wav_is_400(self):
        _, port = self.start("--load", "0")
        status, data, _ = self.post(port, b"ID3 this is an mp3, honest")
        self.assertEqual((status, json.loads(data)), (400, {"error": "failed to read audio data"}))

    def test_a_custom_inference_path(self):
        _, port = self.start("--load", "0", "--inference-path", "/v1/audio/transcriptions")
        self.assertEqual(self.post(port, sa.wav(sa.tone(0.5)), path="/v1/audio/transcriptions")[0], 200)
        self.assertEqual(self.post(port, sa.wav(sa.tone(0.5)), path="/inference")[0], 404)

    def test_load_cases(self):
        _, port = self.start("--load", "0")
        model = Path(self.enterContext(tempfile.TemporaryDirectory())) / "m.bin"
        model.write_bytes(b"x")

        def load(fields):
            ctype, body = fws.encode_multipart(fields, {})
            return http_call(port, "POST", "/load", body, {"Content-Type": ctype})

        status, data, _ = load({})
        self.assertEqual((status, json.loads(data)), (400, {"error": "no 'model' field in the request"}))
        status, data, _ = load({"model": str(model.parent / "nope.bin")})
        self.assertEqual((status, json.loads(data)), (400, {"error": "model not found!"}))
        status, data, reply = load({"model": str(model)})
        self.assertEqual((status, data), (200, b"Load was successful!"))
        self.assertEqual(reply.getheader("Content-Type"), "application/text")

    def test_fail_inference_answers_500(self):
        _, port = self.start("--load", "0", "--fail-inference")
        status, data, _ = self.post(port, sa.wav(sa.tone(1.0)))
        self.assertEqual(status, 500)
        self.assertIn("error", json.loads(data))

    def test_delay_holds_the_answer_back(self):
        _, port = self.start("--load", "0", "--delay", "0.6")
        started = time.monotonic()
        self.assertEqual(self.post(port, sa.wav(sa.tone(1.0)))[0], 200)
        self.assertGreaterEqual(time.monotonic() - started, 0.5)

    def test_exit_stops_before_listening(self):
        proc, _ = self.start("--exit", "7", expect_ready=False)
        self.assertEqual(proc.wait(15), 7)

    def test_die_on_inference_exits_3_without_answering(self):
        proc, port = self.start("--load", "0", "--die-on-inference")
        with self.assertRaises((ConnectionError, http.client.HTTPException, OSError)):
            self.post(port, sa.wav(sa.tone(1.0)))
        self.assertEqual(proc.wait(15), 3)

    def test_help_lists_the_flags_a_probe_looks_for(self):
        done = subprocess.run([sys.executable, str(WHISPER_SCRIPT), "--help"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")          # the real program prints its usage to stderr only
        for flag in ("--host", "--port", "--inference-path", "--convert"):
            self.assertIn(flag, done.stderr)

    def test_version_is_an_unknown_argument_like_the_real_server(self):
        done = subprocess.run([sys.executable, str(WHISPER_SCRIPT), "--version"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0)        # like the real one: exit 0, so the exit code tells nothing
        self.assertEqual(done.stdout, "")
        self.assertIn("error: unknown argument: --version", done.stderr)
        self.assertIn("--inference-path", done.stderr)      # the usage follows the error

    def test_record_has_one_line_per_request(self):
        record = Path(self.enterContext(tempfile.TemporaryDirectory())) / "rec.jsonl"
        _, port = self.start("--load", "0", "--record", str(record), "--convert")
        wav_bytes = sa.wav(sa.tone(1.0))
        self.post(port, wav_bytes, fields={"response_format": "text", "language": "en"})
        http_call(port, "GET", "/health")
        lines = [json.loads(x) for x in record.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lines), 2)
        self.assertEqual((lines[0]["method"], lines[0]["path"]), ("POST", "/inference"))
        self.assertEqual(sorted(lines[0]["fields"]), ["file", "language", "response_format"])
        self.assertEqual(lines[0]["values"], {"language": "en", "response_format": "text"})
        self.assertEqual(lines[0]["file_bytes"], len(wav_bytes))
        self.assertEqual((lines[1]["method"], lines[1]["path"]), ("GET", "/health"))

    def test_the_shim_from_make_fake_program_answers_help(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shim = fakes.make_fake_program(folder, "whisper-server", WHISPER_SCRIPT)
        self.assertEqual(shim.parent, folder)
        self.assertEqual(shim.suffix, ".cmd" if os.name == "nt" else "")
        if os.name != "nt":
            self.assertTrue(os.access(shim, os.X_OK))
        done = subprocess.run([str(shim), "--help"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--inference-path", done.stdout + done.stderr)

    def test_the_shim_puts_fixed_args_before_the_callers(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shim = fakes.make_fake_program(folder, "whisper-server", WHISPER_SCRIPT, "--exit", "9")
        done = subprocess.run([str(shim), "--port", "1"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 9)


class TestFakeTranscribeCpp(unittest.TestCase):
    STREAM_UPDATE_FIELDS = ["result_changed", "is_final", "revision", "input_received_ms", "audio_committed_ms",
                            "buffered_ms", "committed_changed", "tentative_changed"]

    def make(self, **kw):
        mod = ftc.fake_module(**kw)
        model = mod.Model("m.gguf")
        return mod, model, mod.Session(model)

    @staticmethod
    def half_second(n=1):
        return array.array("f", [0.2] * (8000 * n))

    def test_module_has_the_real_names(self):
        mod = ftc.fake_module()
        self.assertEqual(mod.__name__, "transcribe_cpp")
        for name in ("Model", "Session", "Stream", "StreamUpdate", "StreamText", "Capabilities", "TranscribeError",
                     "Busy", "NotImplementedByModel"):
            self.assertTrue(hasattr(mod, name), name)
        import dataclasses
        self.assertEqual([f.name for f in dataclasses.fields(mod.StreamUpdate)], self.STREAM_UPDATE_FIELDS)
        self.assertTrue(mod.StreamUpdate.__dataclass_params__.frozen)
        self.assertEqual([f.name for f in dataclasses.fields(mod.StreamText)], ["full", "committed", "tentative"])
        self.assertTrue(issubclass(mod.Busy, mod.TranscribeError))
        self.assertTrue(issubclass(mod.NotImplementedByModel, mod.TranscribeError))

    def test_capabilities(self):
        _, model, _ = self.make()
        self.assertEqual(model.capabilities.native_sample_rate, 16000)
        self.assertTrue(model.capabilities.supports_streaming)

    def test_the_newest_word_is_tentative_until_the_next_half_second_arrives(self):
        _, _, session = self.make()
        with session.stream() as stream:
            self.assertEqual(stream.state, "idle")
            up = stream.feed(self.half_second())
            self.assertEqual(stream.state, "active")
            self.assertTrue(up.result_changed and up.tentative_changed)
            self.assertFalse(up.committed_changed or up.is_final)
            text = stream.text()
            self.assertEqual((text.committed, text.tentative, text.full), ("", "one", "one"))
            up2 = stream.feed(self.half_second())
            self.assertTrue(up2.committed_changed)
            self.assertEqual(up2.revision, up.revision + 1)
            text = stream.text()
            self.assertEqual((text.committed, text.tentative), ("one", " two"))
            self.assertEqual(text.display, "one two")
            self.assertEqual(text.display, text.full)

    def test_timings(self):
        _, _, session = self.make()
        stream = session.stream()
        up = stream.feed(self.half_second(3))
        self.assertEqual(up.input_received_ms, 1500)
        self.assertEqual(up.audio_committed_ms, 1000)       # two words are committed, the third is tentative
        self.assertEqual(up.buffered_ms, 500)

    def test_silence_adds_no_words_and_no_change(self):
        _, _, session = self.make()
        stream = session.stream()
        up = stream.feed(array.array("f", [0.0] * 16000))
        self.assertFalse(up.result_changed)
        self.assertEqual(stream.text().full, "")
        self.assertEqual(up.input_received_ms, 1000)

    def test_finalize_commits_everything(self):
        _, _, session = self.make()
        stream = session.stream()
        stream.feed(self.half_second(3))
        up = stream.finalize()
        self.assertTrue(up.is_final)
        self.assertEqual(stream.state, "finished")
        text = stream.text()
        self.assertEqual((text.committed, text.tentative), ("one two three", ""))

    def test_pcm_may_be_bytes_a_memoryview_a_list_or_a_ctypes_array(self):
        import ctypes
        _, _, session = self.make()
        raw = self.half_second().tobytes()
        for pcm in (raw, bytearray(raw), memoryview(raw), [0.2] * 8000, (ctypes.c_float * 8000)(*([0.2] * 8000))):
            with session.stream() as stream:
                self.assertEqual(stream.feed(pcm).input_received_ms, 500, type(pcm).__name__)
                self.assertEqual(stream.text().full, "one")

    def test_a_stream_that_was_reset_is_unusable_and_a_new_one_starts_from_nothing(self):
        """The real Stream (transcribe.cpp fcdf11c) sets _active False in reset(), and every later feed, finalize,
        text or state raises TranscribeError("stream has been reset"). An earlier version of this test fed the same
        stream again after reset; the real API has no such behaviour, so a new stream is opened instead."""
        mod, _, session = self.make()
        stream = session.stream()
        stream.feed(self.half_second(2))
        stream.reset()
        for call in (lambda: stream.feed(self.half_second()), stream.finalize, stream.text, lambda: stream.state):
            with self.assertRaises(mod.TranscribeError) as ctx:
                call()
            self.assertIn("stream has been reset", str(ctx.exception))
        stream.reset()                                    # idempotent, as in the real API
        fresh = session.stream()
        self.assertEqual((fresh.state, fresh.text().full), ("idle", ""))
        fresh.feed(self.half_second())
        self.assertEqual(fresh.text().full, "one")

    def test_a_second_stream_on_one_model_is_busy_until_the_first_is_reset(self):
        mod, model, session = self.make()
        first = session.stream()
        with self.assertRaises(mod.Busy):
            session.stream()
        with self.assertRaises(mod.Busy):
            mod.Session(model).stream()
        first.reset()
        session.stream()

    # Printed from the real transcribe-cpp 0.6.0 with inspect.signature on 2026-12-15 (Linux x64):
    # (class, method) -> [(name, kind, default)], "-" for no default.
    REAL_SIGNATURES = {
        "Model.__init__": [("self", "POSITIONAL_OR_KEYWORD", "-"), ("path", "POSITIONAL_OR_KEYWORD", "-"),
                           ("backend", "KEYWORD_ONLY", "auto"), ("device", "KEYWORD_ONLY", None),
                           ("no_mmap", "KEYWORD_ONLY", False), ("metadata_only", "KEYWORD_ONLY", False)],
        "Session.__init__": [("self", "POSITIONAL_OR_KEYWORD", "-"), ("model", "POSITIONAL_OR_KEYWORD", "-"),
                             ("n_threads", "KEYWORD_ONLY", 0), ("kv_type", "KEYWORD_ONLY", "auto"),
                             ("n_ctx", "KEYWORD_ONLY", 0)],
        "Session.stream": [("self", "POSITIONAL_OR_KEYWORD", "-"), ("task", "KEYWORD_ONLY", "transcribe"),
                           ("language", "KEYWORD_ONLY", None), ("target_language", "KEYWORD_ONLY", None),
                           ("timestamps", "KEYWORD_ONLY", "none"), ("pnc", "KEYWORD_ONLY", "default"),
                           ("itn", "KEYWORD_ONLY", "default"), ("diarize", "KEYWORD_ONLY", "default"),
                           ("transcript_style", "KEYWORD_ONLY", "default"),
                           ("keep_special_tags", "KEYWORD_ONLY", False), ("commit_policy", "KEYWORD_ONLY", "auto"),
                           ("stable_prefix_agreement_n", "KEYWORD_ONLY", 0), ("family", "KEYWORD_ONLY", None),
                           ("vocabulary", "KEYWORD_ONLY", None), ("prompt", "KEYWORD_ONLY", None)],
    }

    def test_the_signatures_are_the_real_ones(self):
        import inspect
        mod = ftc.fake_module()
        for dotted, expected in self.REAL_SIGNATURES.items():
            cls, method = dotted.split(".")
            params = inspect.signature(getattr(getattr(mod, cls), method)).parameters.values()
            got = [(p.name, p.kind.name, "-" if p.default is p.empty else p.default) for p in params]
            self.assertEqual(got, expected, dotted)

    def test_keyword_only_parameters_cannot_be_given_by_position(self):
        mod, model, session = self.make()
        with self.assertRaises(TypeError):
            mod.Session(model, 4)
        with self.assertRaises(TypeError):
            session.stream("transcribe")
        with self.assertRaises(TypeError):
            mod.Model("m.gguf", "auto")

    def test_a_stream_has_no_close_and_reset_frees_the_model(self):
        mod, _, session = self.make()
        stream = session.stream()
        self.assertFalse(hasattr(stream, "close"))
        stream.reset()
        session.stream()

    def test_a_context_manager_frees_the_model(self):
        mod, _, session = self.make()
        with session.stream() as stream:
            stream.feed(self.half_second())
        with self.assertRaises(mod.TranscribeError):      # leaving the block called reset()
            stream.text()
        session.stream()

    def test_a_model_without_streaming_refuses_a_stream(self):
        mod, model, session = self.make(streaming=False)
        self.assertFalse(model.capabilities.supports_streaming)
        with self.assertRaises(mod.NotImplementedByModel):
            session.stream()

    def test_fail_after_raises_on_that_feed(self):
        mod, _, session = self.make(fail_after=2)
        stream = session.stream()
        stream.feed(self.half_second())
        with self.assertRaises(mod.TranscribeError):
            stream.feed(self.half_second())
        self.assertEqual(stream.state, "failed")

    def test_what_was_fed_is_recorded(self):
        mod, _, session = self.make()
        stream = session.stream()
        stream.feed(self.half_second())
        stream.feed(self.half_second(2))
        stream.finalize()
        self.assertEqual(mod.fed, [8000, 16000])
        self.assertEqual(mod.finalized, 1)

    def test_custom_words(self):
        _, _, session = self.make(words=["alpha", "beta"])
        stream = session.stream()
        stream.feed(self.half_second(3))
        self.assertEqual(stream.text().full, "alpha beta alpha")

    def test_it_can_stand_in_for_the_real_module(self):
        with unittest.mock.patch.dict(sys.modules, {"transcribe_cpp": ftc.fake_module()}):
            import transcribe_cpp
            self.assertTrue(transcribe_cpp.Model("x").capabilities.supports_streaming)


class RealtimeCase(unittest.TestCase):
    def open(self, *args, path="/v1/realtime?intent=transcription"):
        _, port = start_process(self, REALTIME_SCRIPT, *args)
        sock = frs.connect(port, path)
        self.addCleanup(sock.close)
        return port, sock

    def event(self, sock, **payload):
        frs.send_text(sock, json.dumps(payload))

    @staticmethod
    def b64(pcm):
        return base64.b64encode(pcm).decode("ascii")

    def append(self, sock, pcm):
        self.event(sock, type="input_audio_buffer.append", audio=self.b64(pcm))


class TestFakeRealtimeServer(RealtimeCase):
    def test_accept_key_is_the_one_from_rfc_6455(self):
        self.assertEqual(frs.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_the_handshake_is_a_101_with_the_accept_header(self):
        _, port = start_process(self, REALTIME_SCRIPT)
        import socket
        key = "dGhlIHNhbXBsZSBub25jZQ=="
        with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
            sock.sendall((f"GET /v1/realtime?intent=transcription HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                          f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                          "Sec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
            head = b""
            while b"\r\n\r\n" not in head:
                head += sock.recv(1)
        text = head.decode("latin-1")
        self.assertTrue(text.startswith("HTTP/1.1 101"), text)
        self.assertIn("Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", text)

    def test_a_wrong_websocket_version_is_refused(self):
        _, port = start_process(self, REALTIME_SCRIPT)
        status, _, reply = http_call(port, "GET", "/v1/realtime", headers={
            "Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version": "8"})
        self.assertEqual(status, 426)
        self.assertEqual(reply.getheader("Sec-WebSocket-Version"), "13")

    def test_a_plain_get_without_upgrade_is_refused(self):
        _, port = start_process(self, REALTIME_SCRIPT)
        self.assertEqual(http_call(port, "GET", "/v1/realtime")[0], 426)

    def test_session_created_comes_first(self):
        _, sock = self.open()
        first = frs.recv_event(sock)
        self.assertEqual(first["type"], "session.created")
        self.assertEqual(first["session"]["type"], "transcription")
        fmt = first["session"]["audio"]["input"]
        self.assertEqual(fmt["format"], {"type": "audio/pcm", "rate": 16000})
        self.assertIsNone(fmt["turn_detection"])

    def test_session_update_sets_the_rate_and_a_bad_rate_is_an_error(self):
        _, sock = self.open()
        frs.recv_event(sock)
        update = lambda rate: self.event(sock, type="session.update", session={
            "audio": {"input": {"format": {"type": "audio/pcm", "rate": rate}}}})
        update(24000)
        got = frs.recv_event(sock)
        self.assertEqual(got["type"], "session.updated")
        self.assertEqual(got["session"]["audio"]["input"]["format"]["rate"], 24000)
        for bad in (7999, 192001, "fast"):
            update(bad)
            got = frs.recv_event(sock)
            self.assertEqual(got["type"], "error", bad)
            self.assertEqual(got["error"]["message"], "session.update: the input audio rate must be between 8000 and 192000 Hz")
            self.assertEqual(got["error"]["type"], "invalid_request_error")
            self.assertIsNone(got["error"]["code"])
            self.assertIsNone(got["error"]["param"])

    def test_audio_gives_one_word_delta_per_half_second_and_commit_completes_the_item(self):
        _, sock = self.open()
        frs.recv_event(sock)
        for chunk in sa.chunks(sa.tone(1.5), 0.5):
            self.append(sock, chunk)
        deltas = [frs.recv_event(sock) for _ in range(3)]
        self.assertEqual([d["type"] for d in deltas], ["conversation.item.input_audio_transcription.delta"] * 3)
        self.assertEqual("".join(d["delta"] for d in deltas), "one two three")
        item = deltas[0]["item_id"]
        self.assertTrue(all(d["item_id"] == item for d in deltas))
        self.event(sock, type="input_audio_buffer.commit")
        committed, done = frs.recv_event(sock), frs.recv_event(sock)
        self.assertEqual(committed["type"], "input_audio_buffer.committed")
        self.assertEqual((committed["item_id"], committed["previous_item_id"]), (item, None))
        self.assertEqual(done["type"], "conversation.item.input_audio_transcription.completed")
        self.assertEqual((done["item_id"], done["transcript"]), (item, "one two three"))

    def test_the_second_item_points_back_at_the_first(self):
        _, sock = self.open()
        frs.recv_event(sock)
        ids = []
        for _ in range(2):
            self.append(sock, sa.tone(0.5))
            frs.recv_event(sock)
            self.event(sock, type="input_audio_buffer.commit")
            committed = frs.recv_event(sock)
            frs.recv_event(sock)
            ids.append(committed)
        self.assertEqual(ids[1]["previous_item_id"], ids[0]["item_id"])
        self.assertNotEqual(ids[1]["item_id"], ids[0]["item_id"])

    def test_the_rate_decides_how_long_half_a_second_is(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.event(sock, type="session.update", session={"audio": {"input": {"format": {"type": "audio/pcm", "rate": 24000}}}})
        frs.recv_event(sock)
        self.append(sock, sa.tone(0.5, rate=24000))
        self.assertEqual(frs.recv_event(sock)["delta"], "one")

    def test_silence_gives_no_delta_and_an_empty_transcript(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.append(sock, sa.silence(1.0))
        self.event(sock, type="input_audio_buffer.commit")
        self.assertEqual(frs.recv_event(sock)["type"], "input_audio_buffer.committed")
        self.assertEqual(frs.recv_event(sock)["transcript"], "")

    def test_committing_an_empty_buffer_is_an_error_with_its_own_type(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.event(sock, type="input_audio_buffer.commit")
        got = frs.recv_event(sock)
        self.assertEqual(got["type"], "error")
        self.assertEqual(got["error"]["type"], "input_audio_buffer_commit_empty")
        self.assertEqual(got["error"]["message"], "input_audio_buffer.commit: the buffer is empty")

    def test_clear_is_accepted_and_does_nothing(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.event(sock, type="input_audio_buffer.clear")
        self.assertEqual(frs.recv_event(sock), {"type": "input_audio_buffer.cleared"})
        self.append(sock, sa.tone(0.5))
        self.assertEqual(frs.recv_event(sock)["delta"], "one")

    def test_final_sends_only_completed_for_the_open_item_and_then_closes(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.append(sock, sa.tone(0.5))
        item = frs.recv_event(sock)["item_id"]
        self.event(sock, type="input_audio_buffer.commit", final=True)
        done = frs.recv_event(sock)             # no input_audio_buffer.committed first
        self.assertEqual(done["type"], "conversation.item.input_audio_transcription.completed")
        self.assertEqual((done["item_id"], done["transcript"]), (item, "one"))
        _, opcode, payload = frs.recv_frame(sock)
        self.assertEqual((opcode, int.from_bytes(payload[:2], "big")), (8, 1000))

    def test_final_with_no_audio_is_not_an_error_and_completes_with_nothing(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.event(sock, type="input_audio_buffer.commit", final=True)
        done = frs.recv_event(sock)
        self.assertEqual((done["type"], done["transcript"]), ("conversation.item.input_audio_transcription.completed", ""))
        self.assertEqual(frs.recv_frame(sock)[1], 8)

    def test_invalid_base64_is_an_error(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.event(sock, type="input_audio_buffer.append", audio="!!! not base64 !!!")
        self.assertEqual(frs.recv_event(sock)["error"]["message"], "invalid base64 audio")

    def test_unknown_events_and_bad_json_are_errors_not_a_dropped_connection(self):
        _, sock = self.open()
        frs.recv_event(sock)
        self.event(sock, type="nonsense")
        self.assertEqual(frs.recv_event(sock)["type"], "error")
        frs.send_text(sock, "{not json")
        self.assertEqual(frs.recv_event(sock)["type"], "error")
        self.event(sock, type="input_audio_buffer.commit")
        self.assertEqual(frs.recv_event(sock)["error"]["type"], "input_audio_buffer_commit_empty")

    def test_an_unmasked_frame_is_refused_with_close_1002(self):
        _, sock = self.open()
        frs.recv_event(sock)
        frs.send_frame(sock, 1, b'{"type":"input_audio_buffer.clear"}', masked=False)
        _, opcode, payload = frs.recv_frame(sock)
        self.assertEqual(opcode, 8)
        self.assertEqual(int.from_bytes(payload[:2], "big"), 1002)
        self.assertEqual(sock.recv(10), b"")        # then the server hangs up

    def test_ping_is_answered_with_a_pong_of_the_same_bytes(self):
        _, sock = self.open()
        frs.recv_event(sock)
        frs.send_frame(sock, 9, b"hello")
        _, opcode, payload = frs.recv_frame(sock)
        self.assertEqual((opcode, payload), (10, b"hello"))

    def test_close_is_echoed(self):
        _, sock = self.open()
        frs.recv_event(sock)
        frs.send_frame(sock, 8, (1000).to_bytes(2, "big"))
        _, opcode, payload = frs.recv_frame(sock)
        self.assertEqual((opcode, int.from_bytes(payload[:2], "big")), (8, 1000))

    def test_a_fragmented_message_is_put_together(self):
        _, sock = self.open()
        frs.recv_event(sock)
        text = json.dumps({"type": "input_audio_buffer.append", "audio": self.b64(sa.tone(0.5))}).encode("utf-8")
        frs.send_frame(sock, 1, text[:20], fin=False)
        frs.send_frame(sock, 0, text[20:])
        self.assertEqual(frs.recv_event(sock)["delta"], "one")

    def test_long_frames_with_16_bit_and_64_bit_lengths_round_trip(self):
        # The server echoes the unknown event type in its error, so a long type makes a long frame both ways.
        _, sock = self.open()
        frs.recv_event(sock)
        for size in (200, 1000, 65000, 70 * 1024, 200000):
            self.event(sock, type="x" * size)
            got = frs.recv_event(sock)
            self.assertEqual(got["type"], "error")
            self.assertIn("x" * size, got["error"]["message"])

    def test_a_long_audio_frame_goes_in(self):
        _, sock = self.open()
        frs.recv_event(sock)
        pcm = sa.tone(2.5)                                  # about 107 KB of base64 in one frame
        self.assertGreater(len(self.b64(pcm)), 70 * 1024)
        self.append(sock, pcm)
        self.assertEqual([frs.recv_event(sock)["delta"] for _ in range(5)], ["one", " two", " three", " four", " five"])

    def test_no_realtime_answers_404_with_json_and_no_upgrade(self):
        _, port = start_process(self, REALTIME_SCRIPT, "--no-realtime")
        status, data, _ = http_call(port, "GET", "/v1/realtime?intent=transcription", headers={
            "Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version": "13"})
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(data))
        self.assertEqual(http_call(port, "GET", "/health")[0], 200)

    def test_drop_after_closes_the_connection_without_a_close_frame(self):
        _, sock = self.open("--drop-after", "2")
        frs.recv_event(sock)
        self.event(sock, type="input_audio_buffer.clear")
        self.event(sock, type="input_audio_buffer.commit")          # the second frame: answered, then dropped
        self.assertEqual(frs.recv_event(sock)["type"], "input_audio_buffer.cleared")
        self.assertEqual(frs.recv_event(sock)["type"], "error")
        with self.assertRaises(ConnectionError):
            frs.recv_frame(sock)

    def test_health_and_models_answer_for_a_probe(self):
        _, port = start_process(self, REALTIME_SCRIPT)
        self.assertEqual(http_call(port, "GET", "/health")[0], 200)
        status, data, _ = http_call(port, "GET", "/v1/models")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(data)["data"]), 1)
        self.assertIn("id", json.loads(data)["data"][0])

    def test_record_lists_the_query_and_the_event_types(self):
        record = Path(self.enterContext(tempfile.TemporaryDirectory())) / "rec.jsonl"
        _, sock = self.open("--record", str(record), path="/v1/realtime?intent=transcription&model=m")
        frs.recv_event(sock)
        self.append(sock, sa.tone(0.5))
        frs.recv_event(sock)
        self.event(sock, type="input_audio_buffer.commit")
        frs.recv_event(sock)
        frs.recv_event(sock)
        frs.send_frame(sock, 8, (1000).to_bytes(2, "big"))
        frs.recv_frame(sock)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and "_close" not in (record.read_text(encoding="utf-8") if record.exists() else ""):
            time.sleep(0.05)
        lines = [json.loads(x) for x in record.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["type"] for x in lines], ["_connect", "input_audio_buffer.append", "input_audio_buffer.commit", "_close"])
        self.assertEqual(lines[0]["query"], "intent=transcription&model=m")


class TestWhisperReleaseFixture(unittest.TestCase):
    NAMES = [
        "whisper-bin-ubuntu-x64.tar.gz", "whisper-bin-ubuntu-arm64.tar.gz", "whisper-bin-x64.zip",
        "whisper-bin-Win32.zip", "whisper-blas-bin-x64.zip", "whisper-blas-bin-Win32.zip",
        "whisper-bin-win-cuda-12.4.0-x64.zip", "whisper-bin-win-cuda-11.8.0-x64.zip",
        "whisper-bin-win-cpu-arm64.zip", "whisper-bin-win-opencl-adreno-arm64.zip",
        "whisper-bin-win-cuda-13.5-arm64.zip", "whisper-v1.9.6-xcframework.zip",
    ]

    @classmethod
    def setUpClass(cls):
        cls.releases = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_it_is_a_newest_first_list_of_prereleases(self):
        self.assertEqual([r["tag_name"] for r in self.releases], ["v1.9.6", "v1.9.5"])
        for r in self.releases:
            self.assertIs(r["prerelease"], True)
            self.assertIs(r["draft"], False)

    def test_provenance_says_it_is_reconstructed_and_where_from(self):
        for r in self.releases:
            text = r["_provenance"]
            self.assertIn("RECONSTRUCTED", text)
            self.assertIn("not a saved API response", text)
            self.assertIn("c331e9ca30b539cb5104150cabd654b6d6cd011c", text)
            self.assertIn("release.yml", text)
            self.assertIn("git ls-remote --tags", text)
            self.assertIn("Release/", text)                 # the layout notes: a Windows zip has a top folder Release/
            self.assertIn("whisper-bin-ubuntu-", text)

    def test_every_asset_of_the_workflow_is_in_the_newest_release(self):
        have = [a["name"] for a in self.releases[0]["assets"]]
        self.assertEqual(sorted(have), sorted(self.NAMES))

    def test_the_older_release_has_a_smaller_set_that_uses_its_own_tag(self):
        have = [a["name"] for a in self.releases[1]["assets"]]
        self.assertLess(0, len(have))
        self.assertLess(len(have), len(self.NAMES))
        self.assertIn("whisper-v1.9.5-xcframework.zip", have)

    def test_every_digest_is_well_formed_except_one_that_is_null(self):
        bad = [a["name"] for a in self.releases[0]["assets"] if a["digest"] is None]
        self.assertEqual(len(bad), 1)
        for a in self.releases[0]["assets"]:
            if a["digest"] is not None:
                self.assertRegex(a["digest"], r"^sha256:[0-9a-f]{64}$", a["name"])

    def test_urls_match_tag_and_name_and_fields_are_present(self):
        for r in self.releases:
            for a in r["assets"]:
                self.assertEqual(a["browser_download_url"],
                                 f"https://github.com/ggml-org/whisper.cpp/releases/download/{r['tag_name']}/{a['name']}")
                self.assertIsInstance(a["size"], int)
                self.assertTrue(a["content_type"].startswith("application/"))

    def test_there_is_no_macos_server_binary(self):
        for r in self.releases:
            apple = [a["name"] for a in r["assets"] if re.search(r"mac|darwin|osx|xcframework", a["name"], re.I)]
            self.assertEqual(apple, [f"whisper-{r['tag_name']}-xcframework.zip"])


if __name__ == "__main__":
    unittest.main()
