"""local-ai-launchpad: the Speech lab's comparison. One microphone recording, in 0.5 s parts, is given to every running
speech engine at once; each engine reports its text, its time to first word and its speed.

The two engines hear the same audio and do the job in different ways, which is the lesson:

* "whisper.cpp" has no streaming. Its server only transcribes a whole WAV, so the lab imitates streaming the way
  whisper.cpp's own `whisper-stream` example does (examples/stream/stream.cpp at c331e9c: defaults `--step 3000
  --length 10000 --keep 200`, a window re-transcribed every step): every STEP_MS (500) of new audio the last WINDOW_MS
  (5000) is wrapped in a WAV and transcribed again. The text is the text of that window ALONE, so it can change from
  one part to the next: a word heard half-way is rewritten when more audio arrives, and the first words fall off the
  front once the recording is longer than the window. That instability is what true streaming avoids.
* "transcribe.cpp" streams: every part is fed to one open engine stream, and the text is the engine's `display`
  (committed words, which stay, followed by tentative words, which may still change).

Threads, and why: each engine's call runs in its own thread per part, and `feed` waits for those threads together, up to
READ_TIMEOUT seconds. An engine that has not answered by then is reported "busy" for that part and keeps working in the
background (its result is kept when it arrives); the part is never held up for it, so a slow whisper call cannot delay
transcribe.cpp's text. A busy engine is not given a second call at the same time: whisper.cpp then skips steps (its
next window is the newest audio), transcribe.cpp's audio waits in order and goes out together with the next part.
Running the engines one after the other in the request would have made the slower one set the pace of both.

The browser sends PCM16 little-endian mono at 16 kHz. Standard library only; the engines and the clock are injected so
the tests need no program (rule 2).
"""
import re
import secrets
import struct
import threading
import time

RATE = 16000
BYTES_PER_MS = RATE * 2 // 1000            # 32 bytes of PCM16 mono per millisecond
STEP_MS = 500
WINDOW_MS = 5000
MAX_PART_MS = 1000
MAX_PART = MAX_PART_MS * BYTES_PER_MS      # one part of audio, in bytes: a part is 0.5 s, up to 1 s is accepted
READ_TIMEOUT = 5.0                         # seconds a feed waits for the engines before it calls a slow one "busy"
FINISH_TIMEOUT = 60.0                      # seconds finish waits for an engine's last answer
IDLE_SECONDS = 120                         # a session with no part for this long is closed by the next start
WHISPER = "whisper.cpp"
TRANSCRIBE = "transcribe.cpp"
ENGINES = (WHISPER, TRANSCRIBE)
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
NOT_OPEN = "No recording is open with that id: it may have finished or been replaced. Start a new one."
BAD_SESSION = "The session id is not valid: use the id the start gave (letters, digits, - and _)."


def wav(pcm16: bytes) -> bytes:
    """A 44-byte RIFF/WAVE header (PCM, mono, 16 bit, 16 kHz) and then the samples."""
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm16)) + b"WAVE" + b"fmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16) + b"data" + struct.pack("<I", len(pcm16)) + pcm16)


def _words(answer) -> str:
    if isinstance(answer, dict) and answer.get("error"):
        return str(answer["error"])
    return "no reason given"


class Track:
    """One engine inside one session: its text and numbers, and the call that may still be running."""

    def __init__(self, name: str):
        self.name = name
        self.text = ""
        self.first_word_ms = None
        self.work_ms = 0
        self.state = "ok"                   # ok | failed ("busy" is not stored: it is "a call is running")
        self.error = ""
        self.thread = None                  # the running call, if any
        self.pending = b""                  # transcribe.cpp: audio not yet sent (a call was running)
        self.stream = None                  # transcribe.cpp: the engine's stream id
        self.ending = False                 # only one of finish and engine stop may end this stream
        self.last_call_at = 0               # whisper.cpp: the audio length (ms) at its last call
        self.dead = False                   # transcribe.cpp: the stream is lost, nothing more is sent


class Session:
    """One recording: the audio so far (only the last WINDOW_MS is kept), and a Track for each engine asked for."""

    def __init__(self, session_id: str, names: list, clock):
        self.id = session_id
        self.clock = clock
        self.tracks = {name: Track(name) for name in names}
        self.tail = bytearray()             # the last WINDOW_MS of audio
        self.audio_bytes = 0
        self.first_at = None                # when the first part arrived
        self.last_at = clock()              # when the last part arrived
        self.lock = threading.RLock()       # the tracks' numbers
        self.feeding = threading.Lock()     # one part at a time
        self.final = False

    def audio_ms(self) -> int:
        return self.audio_bytes // BYTES_PER_MS

    def report(self) -> dict:
        with self.lock:
            engines = {}
            for name, t in self.tracks.items():
                ms = self.audio_ms()
                running = t.thread is not None and t.thread.is_alive()
                state = "failed" if t.state == "failed" else ("busy" if running else "ok")
                engines[name] = {"text": t.text, "first_word_ms": t.first_word_ms, "audio_ms": ms, "work_ms": t.work_ms,
                                 "rtf": round(t.work_ms / ms, 3) if ms else 0, "state": state, "error": t.error}
            return {"session": self.id, "audio_ms": self.audio_ms(), "final": self.final, "engines": engines}


class Lab:
    """The Speech lab: one session at a time over the engines it is given (a WhisperServer and a TranscribeEngine)."""

    def __init__(self, whisper, transcribe, clock=time.monotonic, read_timeout: float | None = None,
                 idle_seconds: float = IDLE_SECONDS):
        self.hosts = {WHISPER: whisper, TRANSCRIBE: transcribe}
        self.clock = clock
        self.read_timeout = READ_TIMEOUT if read_timeout is None else read_timeout
        self.idle_seconds = idle_seconds
        self.finish_timeout = FINISH_TIMEOUT
        self.lock = threading.Lock()
        self.starting = None
        self.stopping = {name: 0 for name in ENGINES}
        self.closed = False
        self.session = None

    # --- what runs ---
    def running(self) -> dict:
        return {name: self.hosts[name].status().get("state") == "running" for name in ENGINES}

    def status(self) -> dict:
        with self.lock:
            session = self.session
        return {"engines": [{"name": name, "running": up} for name, up in self.running().items()],
                "step_ms": STEP_MS, "window_ms": WINDOW_MS, "session": session.report() if session else None}

    def close(self) -> None:
        """Detach all recordings before the setup server stops both child processes."""
        with self.lock:
            self.closed = True
            self.starting = self.session = None

    def stop_engine(self, name: str) -> dict:
        """Cancel only recordings that use this engine, including starts still awaiting a reply."""
        with self.lock:
            self.stopping[name] += 1
            if self.starting and name in self.starting.tracks:
                self.starting = None
            old = self.session
            if old and name in old.tracks:
                self.session = None
        try:
            if name == WHISPER and old and name in old.tracks and TRANSCRIBE in old.tracks:
                # The surviving engine accepts one stream. Release it without waiting for a stuck call.
                cleanup = threading.Thread(target=self._close_quietly, args=(old,), daemon=True)
                cleanup.start()
                cleanup.join(2)
            return self.hosts[name].stop()
        finally:
            with self.lock:
                self.stopping[name] -= 1

    # --- start ---
    def start(self, engines) -> tuple:
        if not isinstance(engines, list) or not engines or not all(isinstance(e, str) for e in engines):
            return 400, {"error": "Name the engines to compare, as a list of: " + ", ".join(ENGINES) + "."}
        unknown = [e for e in engines if e not in ENGINES]
        if unknown:
            return 400, {"error": f"Unknown engine {', '.join(unknown)}. The lab compares: " + ", ".join(ENGINES) + "."}
        names = [e for e in ENGINES if e in engines]            # once each, in the lab's order
        session = Session(secrets.token_hex(16), names, self.clock)
        with self.lock:
            if self.closed or any(self.stopping[n] for n in names):
                return 409, {"error": "The Speech lab or a selected engine is stopping."}
            if self.starting:
                return 409, {"error": "A recording is starting. Wait for it to open."}
            self.starting = session
        try:
            return self._start_session(session)
        finally:
            with self.lock:
                if self.starting is session:
                    self.starting = None

    def _start_session(self, session: Session) -> tuple:
        """Keep the one recording slot reserved without holding the lab lock during engine calls."""
        up = self.running()
        down = [n for n in session.tracks if not up[n]]
        if down:
            return 409, {"error": (f"{' and '.join(down)} {'is' if len(down) == 1 else 'are'} not running. "
                                   "Start it on this page first, then record.")}
        with self.lock:
            if self.starting is not session:
                return 409, {"error": NOT_OPEN}
            old = self.session
            if old is not None and self.clock() - old.last_at < self.idle_seconds:
                return 409, {"error": "A recording is already open. Stop it (finish) before starting another."}
            self.session = None
        if old is not None:
            self._close_quietly(old)                            # idle: the engine allows one stream, so end it first
        if TRANSCRIBE in session.tracks:
            with self.lock:
                if self.starting is not session:
                    return 409, {"error": NOT_OPEN}
            status, answer = self.hosts[TRANSCRIBE].stream_start({})
            stream = answer.get("stream") if isinstance(answer, dict) else None
            if status != 200 or not isinstance(stream, str):
                return (status if status >= 400 else 502), {"error": f"{TRANSCRIBE} could not start a stream: "
                                                                     + _words(answer)}
            session.tracks[TRANSCRIBE].stream = stream
        with self.lock:
            if self.starting is session:
                self.session = session
                self.starting = None
                return 200, session.report()
        self._close_quietly(session)
        return 409, {"error": NOT_OPEN}

    def _close_quietly(self, session: Session) -> None:
        track = session.tracks.get(TRANSCRIBE)
        if track is not None and track.stream and not track.dead:
            try:
                self._end_stream(track)
            except Exception:                                   # an engine that is gone has nothing to close
                pass

    def _open(self, session_id) -> Session | None:
        with self.lock:
            s = self.session
        return s if s is not None and s.id == session_id else None

    # --- feed ---
    def feed(self, session_id, pcm16: bytes) -> tuple:
        if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
            return 400, {"error": BAD_SESSION}
        if not pcm16 or len(pcm16) % 2:
            return 400, {"error": "The audio must be 16-bit samples: a body with an even number of bytes, not empty "
                                  "(PCM16, mono, 16 kHz)."}
        if len(pcm16) > MAX_PART:
            return 400, {"error": f"A part of audio is at most {MAX_PART_MS // 1000} second ({MAX_PART} bytes): "
                                  f"send parts of {STEP_MS / 1000} s."}
        session = self._open(session_id)
        if session is None:
            return 404, {"error": NOT_OPEN}
        with session.feeding:
            if self._open(session_id) is not session:
                return 404, {"error": NOT_OPEN}
            with session.lock:
                if session.first_at is None:
                    session.first_at = self.clock()
                session.last_at = self.clock()
                session.audio_bytes += len(pcm16)
                session.tail += pcm16
                del session.tail[:max(0, len(session.tail) - WINDOW_MS * BYTES_PER_MS)]
                started = [t for t in (self._launch(session, track, pcm16) for track in session.tracks.values()) if t]
            deadline = time.monotonic() + self.read_timeout
            for thread in started:
                thread.join(max(0.0, deadline - time.monotonic()))
        return 200, session.report()

    def _launch(self, session: Session, track: Track, pcm16: bytes):
        """Start this part's call for one engine, unless it is still on the last one (lock held). -> the thread or None."""
        running = track.thread is not None and track.thread.is_alive()
        if track.name == TRANSCRIBE:
            if track.dead:
                return None
            track.pending += pcm16
            if running:
                return None
            data, track.pending = track.pending, b""
            work = lambda: self._transcribe_call(session, track, data)
        else:
            if running or session.audio_ms() - track.last_call_at < STEP_MS:
                return None
            track.last_call_at = session.audio_ms()
            window = wav(bytes(session.tail))
            work = lambda: self._whisper_call(session, track, window)
        track.thread = threading.Thread(target=work, daemon=True)
        track.thread.start()
        return track.thread

    def _record(self, session: Session, track: Track, began: float, text, failure: str | None) -> None:
        """One call's outcome (called from the call's thread)."""
        with session.lock:
            now = self.clock()
            track.work_ms += int(round((now - began) * 1000))
            if failure is not None:
                track.state, track.error = "failed", f"{track.name}: {failure}"
                return
            track.state, track.error, track.text = "ok", "", text
            if text.strip() and track.first_word_ms is None and session.first_at is not None:
                track.first_word_ms = int(round((now - session.first_at) * 1000))

    def _whisper_call(self, session: Session, track: Track, window: bytes) -> None:
        if self._open(session.id) is not session:
            return
        began = self.clock()
        try:
            status, answer = self.hosts[WHISPER].transcribe(window)
        except Exception as e:
            return self._record(session, track, began, "", f"the call failed ({e})")
        if status == 200 and isinstance(answer, dict) and isinstance(answer.get("text"), str):
            return self._record(session, track, began, answer["text"].strip(), None)
        self._record(session, track, began, "", _words(answer))

    def _transcribe_call(self, session: Session, track: Track, pcm: bytes) -> None:
        if self._open(session.id) is not session:
            return
        began = self.clock()
        try:
            status, answer = self.hosts[TRANSCRIBE].stream_feed(track.stream, pcm)
        except Exception as e:
            status, answer = 502, {"error": f"the call failed ({e})"}
        if status == 200 and isinstance(answer, dict) and isinstance(answer.get("display"), str):
            return self._record(session, track, began, answer["display"], None)
        track.dead = True                                       # the stream is gone: it is not continued
        self._record(session, track, began, "", _words(answer))

    # --- finish ---
    def finish(self, session_id) -> tuple:
        """The last pass of each engine, then the final report; the session is closed (even when an engine failed)."""
        if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
            return 400, {"error": BAD_SESSION}
        session = self._open(session_id)
        if session is None:
            return 404, {"error": NOT_OPEN}
        with session.feeding:
            if self._open(session_id) is not session:
                return 404, {"error": NOT_OPEN}
            for track in session.tracks.values():               # let the call that is running end first
                thread = track.thread
                if thread is not None:
                    thread.join(self.finish_timeout)
            threads = []
            with session.lock:
                for track in session.tracks.values():
                    if track.thread is not None and track.thread.is_alive():
                        track.state, track.error = "failed", f"{track.name} did not answer in time."
                    elif track.name == TRANSCRIBE:
                        if not track.dead:
                            threads.append(self._finish_stream(session, track))
                    elif session.audio_bytes:
                        window = wav(bytes(session.tail))
                        track.thread = threading.Thread(target=self._whisper_call, args=(session, track, window),
                                                        daemon=True)
                        threads.append(track.thread)
                for t in threads:
                    t.start()
            for t in threads:
                t.join(self.finish_timeout)
            session.final = True
            with self.lock:
                if self.session is not session:
                    return 404, {"error": NOT_OPEN}
                self.session = None
            return 200, session.report()

    def _finish_stream(self, session: Session, track: Track):
        def work():
            if self._open(session.id) is not session:
                return
            began = self.clock()
            try:
                status, answer = self._flush_then_finish(track)
            except Exception as e:
                status, answer = 502, {"error": f"the call failed ({e})"}
            if status == 200 and isinstance(answer, dict) and isinstance(answer.get("display"), str):
                return self._record(session, track, began, answer["display"], None)
            self._record(session, track, began, "", _words(answer))
        track.thread = threading.Thread(target=work, daemon=True)
        return track.thread

    def _flush_then_finish(self, track: Track) -> tuple:
        """Audio held back while a call was running goes out before the stream ends."""
        data, track.pending = track.pending, b""
        if data:
            status, answer = self.hosts[TRANSCRIBE].stream_feed(track.stream, data)
            if status != 200:
                return status, answer
        return self._end_stream(track)

    def _end_stream(self, track: Track) -> tuple:
        with self.lock:
            if track.ending:
                return 404, {"error": NOT_OPEN}
            track.ending = True
        return self.hosts[TRANSCRIBE].stream_finish(track.stream)
