"""A stand-in for the transcribe.cpp Python streaming API, for tests: `sys.modules["transcribe_cpp"] = fake_module()`.
The names and fields follow handy-computer/transcribe.cpp at fcdf11c, bindings/python/src/transcribe_cpp/__init__.py:
Model, Session, Session.stream() -> Stream, Stream.feed / finalize / text / reset / state, StreamUpdate, StreamText.
Standard library only.

Audio is 16 kHz mono float32 (a ctypes array, bytes, bytearray, memoryview, or a sequence of floats). The text grows
by one word per 0.5 s of non-silent audio fed. The newest word is tentative until another 0.5 s arrives, then it is
committed; finalize() commits everything. The module records what was fed: `.fed` (the sample count of each feed) and
`.finalized` (how many finalize calls). Knobs: words=[...], fail_after=N (the Nth feed raises TranscribeError),
streaming=False (stream() raises NotImplementedByModel). One open stream per model, else Busy; reset() or leaving the
`with` block (whose exit calls reset) frees it, as in the real API, where Stream has no close(). The parameters are
keyword-only as in transcribe-cpp 0.6.0 (a test compares the signatures).
"""
import array
import dataclasses
import types

SAMPLE_RATE = 16000
STEP = SAMPLE_RATE // 2         # samples per word
DEFAULT_WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


def to_floats(pcm) -> array.array:
    if isinstance(pcm, (bytes, bytearray, memoryview)):
        data = bytes(pcm)
        out = array.array("f")
        out.frombytes(data[:len(data) - len(data) % 4])
        return out
    return array.array("f", list(pcm))


def fake_module(words=None, fail_after=None, streaming=True):
    words = list(words or DEFAULT_WORDS)
    mod = types.ModuleType("transcribe_cpp")
    mod.fed = []
    mod.finalized = 0

    class TranscribeError(Exception):
        pass

    class Busy(TranscribeError):
        pass

    class NotImplementedByModel(TranscribeError):
        pass

    @dataclasses.dataclass(frozen=True)
    class Capabilities:
        native_sample_rate: int = SAMPLE_RATE
        supports_streaming: bool = True

    @dataclasses.dataclass(frozen=True)
    class StreamUpdate:
        result_changed: bool
        is_final: bool
        revision: int
        input_received_ms: int
        audio_committed_ms: int
        buffered_ms: int
        committed_changed: bool
        tentative_changed: bool

    @dataclasses.dataclass(frozen=True)
    class StreamText:
        full: str
        committed: str
        tentative: str

        @property
        def display(self):
            return self.committed + self.tentative

    class Model:
        def __init__(self, path, *, backend="auto", device=None, no_mmap=False, metadata_only=False):
            self.path = path
            self.capabilities = Capabilities(supports_streaming=streaming)
            self._open_stream = None

        def close(self):
            pass

    class Session:
        def __init__(self, model, *, n_threads=0, kv_type="auto", n_ctx=0):
            self.model, self.n_threads = model, n_threads

        def stream(self, *, task="transcribe", language=None, target_language=None, timestamps="none", pnc="default",
                   itn="default", diarize="default", transcript_style="default", keep_special_tags=False,
                   commit_policy="auto", stable_prefix_agreement_n=0, family=None, vocabulary=None, prompt=None):
            if not self.model.capabilities.supports_streaming:
                raise NotImplementedByModel("this model does not support streaming")
            if self.model._open_stream is not None:
                raise Busy("the model already has an open stream")
            stream = Stream(self.model, task, language)
            self.model._open_stream = stream
            return stream

    class Stream:
        def __init__(self, model, task, language):
            self._model, self.task, self.language = model, task, language
            self._feeds = 0
            self._samples = 0
            self._voiced = 0
            self._words = 0
            self._final = False
            self._revision = 0
            self._active = True
            self._state = "idle"

        @property
        def state(self):
            self._check()
            return self._state

        @state.setter
        def state(self, value):
            self._state = value

        def _check(self):
            if not self._active:
                raise TranscribeError("stream has been reset")

        def reset(self):
            """Frees the model's stream; the stream is unusable afterwards (a new session.stream() starts over).
            Idempotent."""
            if self._model._open_stream is self:
                self._model._open_stream = None
            self._active = False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.reset()
            return False

        def _split(self):
            shown = words_for(self._words)
            keep = len(shown) if self._final else max(len(shown) - 1, 0)
            committed = " ".join(shown[:keep])
            tentative = " ".join(shown[keep:])
            if tentative and committed:
                tentative = " " + tentative
            return committed, tentative

        def _update(self, before, final=False):
            committed, tentative = self._split()
            changed = (committed, tentative) != before
            if changed:
                self._revision += 1
            return StreamUpdate(
                result_changed=changed, is_final=final, revision=self._revision,
                input_received_ms=self._samples * 1000 // SAMPLE_RATE,
                audio_committed_ms=len(committed.split()) * 500,
                buffered_ms=self._samples * 1000 // SAMPLE_RATE - len(committed.split()) * 500,
                committed_changed=committed != before[0], tentative_changed=tentative != before[1])

        def feed(self, pcm):
            self._check()
            if self.state in ("finished", "failed"):
                raise TranscribeError(f"the stream is {self.state}")
            samples = to_floats(pcm)
            self._feeds += 1
            mod.fed.append(len(samples))
            if fail_after is not None and self._feeds >= fail_after:
                self.state = "failed"
                raise TranscribeError("the fake stream was told to fail")
            before = self._split()
            self.state = "active"
            self._samples += len(samples)
            if any(samples):
                self._voiced += len(samples)
            self._words = self._voiced // STEP
            return self._update(before)

        def finalize(self):
            self._check()
            if self.state == "failed":
                raise TranscribeError("the stream failed")
            mod.finalized += 1
            before = self._split()
            self._final = True
            self.state = "finished"
            return self._update(before, final=True)

        def text(self):
            self._check()
            committed, tentative = self._split()
            return StreamText(full=committed + tentative, committed=committed, tentative=tentative)

    def words_for(count):
        return [words[i % len(words)] for i in range(count)]

    for cls in (TranscribeError, Busy, NotImplementedByModel, Capabilities, StreamUpdate, StreamText, Model, Session, Stream):
        setattr(mod, cls.__name__, cls)
    return mod
