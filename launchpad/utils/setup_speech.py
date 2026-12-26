"""The setup page's OCR page and Speech lab: whisper.cpp, the comparison and the transcribe engine."""
from __future__ import annotations

import speech_lab
import state
import whisper_server
from setup_common import download_error, INSTALL_BUSY

WHISPER_VARIANTS = ("auto", "cpu", "blas", "cuda")


class SpeechTopic:
    """App's OCR and Speech lab answers."""

    # --- the OCR page (ocr_engine.py): its engine is a child of this server; files reach it only through here ---
    def ocr_status(self) -> tuple:
        return 200, self.ocr.status()

    def _engine_start(self, start) -> tuple:
        """Start the OCR or a speech engine, unless a comparison or a blind test needs the memory. Both start under
        this same lock."""
        with self.run_lock:
            why = self.why_busy("engine")
            return (409, {"error": why}) if why else start()

    def ocr_start(self) -> tuple:
        return self._engine_start(self.ocr.start)

    def ocr_stop(self) -> tuple:
        return 200, self.ocr.stop()

    def ocr_read(self, data: bytes) -> tuple:
        return self.ocr.read(data)

    # --- the Speech lab's whisper.cpp (whisper_server.py): its program is a child of this server ---------------
    def whisper_local(self) -> tuple:
        """-> ({a MODELS name: the path of the file on disk}, whisper_server.local_models' answer). A file the download
        put under the repo's name in front (ggerganov--whisper.cpp--ggml-tiny.bin) counts for its model; a file that
        is not a whisper.cpp model is not here, it is in the answer's "refused"."""
        found = whisper_server.local_models(self.ms.models_dir())
        paths = {}
        for entry in found["models"]:
            for model in whisper_server.MODELS:
                if entry["name"] == model["name"] or entry["name"].endswith("--" + model["name"]):
                    paths.setdefault(model["name"], entry["path"])
        return paths, found

    def whisper_status(self) -> dict:
        # The jobs first, the files after: a job that ends in between must not be "done" beside files it had not made.
        download, install = self.whisper_dl.snapshot(), self.whisper_installer.status()
        paths, found = self.whisper_local()
        server = self.whisper.status()
        return {"found": server["found"], "looked": server["looked"], "offer": self.whisper_installer.offer(),
                "install": install, "server": server,
                "models": [{"name": m["name"], "label": m["label"], "size": m["size"], "licence": m["licence"],
                            "repo": m["repo"], "local": m["name"] in paths} for m in whisper_server.MODELS],
                "refused": found["refused"], "looked_for_models": found["looked"],
                "download": download}

    def whisper_install(self, body: dict) -> tuple:
        variant = body.get("variant", "auto")
        if not isinstance(variant, str) or variant not in WHISPER_VARIANTS:
            return 400, {"error": "variant must be one of: " + ", ".join(WHISPER_VARIANTS) + "."}
        with self.run_lock, self.lock:          # run_lock: whisper-server starts under it, self.lock: the model download
            why = self.why_busy("whisper_install")
            if why:
                return 409, {"error": why}
            return self.whisper_installer.start(variant)

    def whisper_model(self, body: dict) -> tuple:
        name = body.get("name")
        model = next((m for m in whisper_server.MODELS if isinstance(name, str) and m["name"] == name), None)
        if model is None:
            return 400, {"error": "Name one of the whisper models this page offers: "
                                  + ", ".join(m["name"] for m in whisper_server.MODELS) + "."}
        with self.lock:
            why = self.why_busy("whisper_download")
            if why:
                return 409, {"error": why}
            self.whisper_dl.replace({"state": "downloading", "name": name, "done": 0, "total": model["size"],
                                     "error": ""})
        self.whisper_dl.start(self._whisper_download, name)
        return 202, {"ok": True, "download": self.whisper_dl.snapshot()}

    def _whisper_download(self, name: str) -> None:
        """The thread of a whisper model download. downloads.run owns the checksum gate; state's download lock keeps it
        from running beside a model download of another process (a terminal's)."""
        try:
            with state.download_lock() as acquired:
                if not acquired:
                    self.whisper_dl.set(state="error", error="Another download is running.")
                    return
                got = whisper_server.download(name, progress=lambda done, file: self.whisper_dl.set(done=done))
            if got.error:
                self.whisper_dl.set(state="error", error=download_error(got))
            else:
                self.whisper_dl.set(state="done", done=self.whisper_dl.snapshot().get("total", 0))
        except Exception as e:                              # noqa: BLE001 - always end in a state the page can show
            self.whisper_dl.set(state="error", error=f"The download stopped: {e}")

    def whisper_start(self, body: dict) -> tuple:
        name = body.get("model")
        if not isinstance(name, str) or name not in {m["name"] for m in whisper_server.MODELS}:
            return 400, {"error": "Name one of the whisper models by its name (for example ggml-tiny.en.bin), "
                                  "never by a path: " + ", ".join(m["name"] for m in whisper_server.MODELS) + "."}
        path = self.whisper_local()[0].get(name)
        if path is None:
            return 400, {"error": f"{name} is not downloaded yet (or is not a whisper.cpp model file). Download it first."}

        def start():                            # under run_lock, as the install's own check is
            if self.whisper_installer.status().get("state") in INSTALL_BUSY:
                return 409, {"error": "whisper.cpp is being installed. Start whisper-server when the install has finished."}
            return self.whisper.start(path)
        return self._engine_start(start)

    # --- the Speech lab's comparison (speech_lab.py): the same audio to every running engine ---------------------
    def speech_start(self, body: dict) -> tuple:
        return self.speech.start(body.get("engines"))

    def speech_feed(self, q: dict, pcm: bytes) -> tuple:
        return self.speech.feed((q.get("session") or [""])[0], pcm)

    def speech_finish(self, q: dict) -> tuple:
        return self.speech.finish((q.get("session") or [""])[0])

    # --- the Speech lab's transcribe engine (transcribe_engine.py): a child of this server; audio reaches it only here ---
    def transcribe_status(self) -> tuple:
        return 200, self.transcribe.status()

    def transcribe_start(self) -> tuple:
        return self._engine_start(self.transcribe.start)

    def transcribe_stop(self) -> tuple:
        return 200, self.speech.stop_engine(speech_lab.TRANSCRIBE)

    def transcribe_stream_start(self, body: dict) -> tuple:
        return self.transcribe.stream_start(body)

    def transcribe_stream_feed(self, q: dict, pcm: bytes) -> tuple:
        return self.transcribe.stream_feed((q.get("stream") or [""])[0], pcm)

    def transcribe_stream_finish(self, q: dict) -> tuple:
        return self.transcribe.stream_finish((q.get("stream") or [""])[0])
