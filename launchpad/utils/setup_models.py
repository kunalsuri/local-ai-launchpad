"""The setup page's models: My models and deleting, New models, downloads."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

import downloads
import gguf
import hf_discover
import hub
import library
import local_models
import one_model
import state
import whisper_server
from setup_common import CHAT_BUSY, DELETE_BLOCKS, download_error, launcher, serve_cmd, shown_path

SEARCH_FOR_USE = {"coding": "coder"}            # extra Hub search text per use
MAX_IDS = 200                                    # models one delete request may name


class ModelsTopic:
    """App's model list, delete, New models and download answers."""

    # --- My models: the models folder, and deleting from it (local_models.py) ---------------------------------
    def other_models(self) -> dict:
        """Display-only inventory. Never add another app's files to scan(), downloads or deletion plans."""
        rows, searched = local_models.external_models(self.probe, self.ms.models_dir())
        try:
            whisper = whisper_server.local_models(self.ms.models_dir())
        except OSError as e:
            whisper = {"models": [], "looked": f"Could not check Whisper models: {e}"}
        rows.extend({"source": "Whisper", "name": m["name"], "lab": "/speech"} for m in whisper["models"])
        searched.append({"where": whisper["looked"], "count": len(whisper["models"])})
        for engine, name, lab in ((self.ocr, "OCRia Nano", "/ocr"), (self.transcribe, "Nemotron 3.5 ASR", "/speech")):
            found = engine.model_installed()
            searched.append({"where": name, "count": int(bool(found))})
            if found:
                rows.append({"source": "Labs", "name": name, "lab": lab})
        return {"other": rows, "searched": searched}

    def local_models(self, inventory=False, catalogue=True) -> dict:
        d = self.ms.models_dir()
        rows = []
        for e in local_models.scan(d):
            row = dict(e, header_error="", draft="")
            if e["kind"] == "model":
                info = local_models.describe_model(d, e["files"])
                row["draft"] = info.get("draft", "")
                row["unknown_why"] = info.get("unknown_why", "")
                if info.get("error"):
                    row["header_error"] = info["error"]
                else:
                    s = info["shape"]
                    row.update(library.details(d / e["id"], {"general.author": info.get("author"),
                                                             "general.size_label": info.get("label"),
                                                             "general.file_type": info.get("file_type")}))
                    row.update(shape=s, arch=s["arch"], layers=s["n_layer"], train_ctx=s["train_ctx"],
                               name=info.get("name", ""),
                               parameters=0 if gguf.SHARD.match(e["id"]) else info.get("parameters", 0))
                    if not row["maker"]:
                        row["maker"] = row["repo"].split("/")[0]
            rows.append(row)
        try:
            free = shutil.disk_usage(d if d.is_dir() else d.parent).free
        except OSError:
            free = 0
        locations = self.library.inventory(rows) if catalogue else []
        if not catalogue:
            for row in rows:
                row.pop("shape", None)
        return {"dir": str(d), "models": rows, "locations": locations, "total": sum(r["size"] for r in rows), "free": free,
                **(self.other_models() if inventory else {})}

    # The busy checks below are the ONLY place that decides whether files in the models folder may go: the plan, the
    # delete and the cleanup all use them, so what the page is told is blocked is exactly what is refused.
    def _delete_busy(self) -> str:
        """Why NO file may be deleted right now (a download, a comparison, or all models being served), or ""."""
        return self.why_busy("delete")         # a download also counts when it was started in a terminal

    def _delete_blocks(self, d: Path, items: list) -> dict:
        """{id: why} for each of these plan_delete items that may not be deleted now: everything while _delete_busy,
        else the entries holding a file the running chat loaded (its image support file too)."""
        why = self._delete_busy()
        if why:
            return {i["id"]: why for i in items}
        chat = self.chat.status()
        if chat.get("state") not in CHAT_BUSY or not chat.get("model_path"):
            return {}
        loaded = {chat["model_path"]}
        proj = self._projector(Path(chat["model_path"]))
        if proj:
            loaded.add(str(proj))
        return {i["id"]: DELETE_BLOCKS["chat"] for i in items if {str(d / f) for f in i["files"]} & loaded}

    def models_plan(self, ids: list) -> tuple:
        """What deleting these ids would remove, and which of them are blocked right now. Touches nothing."""
        if not ids or len(ids) > MAX_IDS:
            return 400, {"error": "Name the models to check (ids=a.gguf,b.gguf)."}
        d = self.ms.models_dir()
        plan = local_models.plan_delete(d, ids)
        return 200, dict(plan, blocked=self._delete_blocks(d, plan["items"]))

    def delete_model(self, body: dict):
        if "ids" in body:
            return self.delete_models(body["ids"])
        mid = body.get("id")
        d = self.ms.models_dir()
        entry = next((e for e in local_models.scan(d) if e["id"] == mid), None) if isinstance(mid, str) else None
        if entry is None:
            return 404, {"error": local_models.NOT_HERE}
        with self.run_lock:
            blocked = self._delete_blocks(d, local_models.plan_delete(d, [mid])["items"])
            if mid in blocked:
                return 409, {"error": blocked[mid]}
            out = self._remove_files(d, [mid])
        error = out["errors"].get(mid, "")
        if error and not out["removed"]:
            return 409, {"error": error}
        return 200, dict(self.local_models(), removed=out["removed"], error=error, freed=out["freed"])

    @staticmethod
    def _remove_files(d, ids):
        with state.download_lock() as acquired:
            if not acquired:
                return {"errors": {mid: DELETE_BLOCKS["download"] for mid in ids}, "removed": [], "freed": 0}
            return local_models.delete_many(d, ids)

    def delete_models(self, ids) -> tuple:
        """Delete several at once. Each id that is unknown or blocked is left alone and named in "errors" with its
        reason; the rest go. 409 only when nothing could go (404 when nothing asked for is here at all)."""
        if (not isinstance(ids, list) or not ids or len(ids) > MAX_IDS
                or not all(isinstance(i, str) for i in ids)):
            return 400, {"error": "bad request"}
        d = self.ms.models_dir()
        with self.run_lock:
            plan = local_models.plan_delete(d, ids)
            blocked = self._delete_blocks(d, plan["items"])
            out = self._remove_files(d, [i["id"] for i in plan["items"] if i["id"] not in blocked])
        errors = {m: local_models.NOT_HERE for m in plan["missing"]}
        errors.update(blocked)
        errors.update(out["errors"])
        if not out["removed"] and errors:
            code = 404 if not plan["items"] else 409
            why = next(iter(blocked.values()), None) or next(iter(errors.values()))     # a busy reason says more
            return code, {"error": why, "errors": errors, "removed": [], "freed": 0}
        return 200, dict(self.local_models(), removed=out["removed"], freed=out["freed"], errors=errors)

    def cleanup_models(self) -> tuple:
        """Delete the leftovers (unfinished downloads, incomplete sets) in one go. Refused while a download runs (it
        would delete the .part being written), while a comparison runs, or while all models are served."""
        d = self.ms.models_dir()
        with self.run_lock:
            why = self._delete_busy()
            if why:
                return 409, {"error": why}
            plan = local_models.plan_delete(d, [e["id"] for e in local_models.leftovers(d)])
            blocked = self._delete_blocks(d, plan["items"])
            out = self._remove_files(d, [i["id"] for i in plan["items"] if i["id"] not in blocked])
        errors = {**blocked, **out["errors"]}
        return 200, dict(self.local_models(), removed=out["removed"], freed=out["freed"], errors=errors)

    def _have_download(self, model, files):
        try:
            with self.library.destination():
                return all(have for _, have in downloads.local_paths(model["repo"], files))
        except (ValueError, OSError):
            return False

    def card(self, m: dict) -> dict:
        ms = self.ms
        files = [(f, int(sz)) for f, sz in (m.get("files") or [(m["file"], m["size"])])]
        mid = f"{m['repo']}|{files[0][0]}"
        stem = Path(files[0][0]).stem
        quant = hf_discover.quant_of(stem)
        shard = gguf.SHARD.match(Path(files[0][0]).name)
        title = shard.group("stem") if shard else stem
        if quant:
            title = re.sub(re.escape(quant), "", title, flags=re.I)
        title = re.sub(r"[-_.]+$", "", title) or stem
        offer = {"repo": m["repo"], "files": files, "size": int(m["size"]),
                 "name": m.get("name") or stem, "title": title}
        if m.get("revision") and m.get("sha256"):       # a catalog model: fetched from this commit, checked against this hash
            offer["pin"] = (m["revision"], {files[0][0]: m["sha256"]})
        else:
            offer["pin"] = self.ms.catalog_pin(m["repo"], files)
        self.offered[mid] = offer
        tps = int(m["tps"])
        return {"id": mid, "title": title, "repo": m["repo"], "quant": quant, "size": int(m["size"]),
                "size_h": ms.human_size(int(m["size"])), "tps": tps,
                "tps_source": m.get("tps_source", "estimate"), "choice_reason": m.get("choice_reason", ""),
                "verdict": "tight" if m.get("mode") == "tight" or m.get("rating", "ok") != "ok" else ms.verdict(tps),
                "rating_note": m.get("rating_note", ""),
                "where": m.get("mode", "cpu"), "gpu_share": m.get("gpu_share", 0), "note": m.get("note", ""),
                "have": self._have_download(m, files) if any(l.get("default") for l in self.library.roots.values())
                else m["have"] if "have" in m else self._have_download(m, files),
                "need_mb": m.get("need_mb"), "ctx": m.get("ctx"), "memory_from": m.get("memory_from", "estimate"),
                "memory_bound": m.get("memory_bound", ""), "memory_note": m.get("memory_note", ""),
                "licence": m.get("licence", ""), "licence_check": ms.licence_needs_check(m.get("licence", "")),
                "licence_url": ms.licence_url(m["repo"]),
                "commands": self.download_commands(offer)}

    def download_commands(self, offer: dict) -> list:
        """Terminal commands for one model, for this OS, built only from programs that were found (rule 3).
          resume  the project's launcher: continues the app's own partial download (.part) and records the model
          manual  plain curl into the exact file the app looks for. A fresh download (curl cannot continue the
                  app's .part file), so it is labelled as such. Only when curl is on PATH; Windows needs curl.exe,
                  because `curl` in Windows PowerShell 5 is an alias of Invoke-WebRequest and rejects -L / -o."""
        system, repo, files = self.probe.system, offer["repo"], offer["files"]
        if not all(hub.hf_name_ok(repo, f) for f, _ in files):      # a name like x$(cmd) never reaches a shell
            return []
        # A split model is resumed whole. A download started in a terminal is only known by its first shard (and
        # the whole size), so a shard name alone also means "split": never --file one shard, never curl one shard.
        single = len(files) == 1 and not gguf.SHARD.match(files[0][0])
        resume = f'{launcher(system, "radar")} --download "{repo}"' + (f' --file "{files[0][0]}"' if single else "")
        out = [{"kind": "resume", "label": "Download or resume it from a terminal", "cmd": resume}]
        if single and self.probe.which("curl"):
            f, size = files[0]
            dest, _ = downloads.local_path(repo, f, size)
            url = offer.get("download_url") or hub.hf_resolve_url(repo, f, offer["pin"][0] if offer.get("pin") else "main")
            curl = "curl.exe" if system == "Windows" else "curl"
            out.append({"kind": "manual", "label": "Or download it by hand with curl (starts from zero)",
                        "cmd": f'{curl} -L -o "{shown_path(dest)}" "{url}"'})
        return out

    def _offer_hub_model(self, m: dict) -> None:
        """Make a New models row downloadable by id, and attach its terminal commands."""
        repo = m.get("repo", "")
        name = m.get("name") or repo.split("/")[-1] or "model"
        size = int(m.get("size_bytes") or m.get("size") or 0)
        fname = m.get("file") or (m.get("files")[0][0] if m.get("files") else f"{name}.gguf")
        files = m.get("files") or [(fname, size)]
        pin = self.ms.catalog_pin(repo, files)
        dl_url = hub.hf_resolve_url(repo, fname, pin[0]) if pin else m.get("download_url") or hub.hf_resolve_url(repo, fname)
        mid = f"{repo}|{fname}"
        offer = self.offered[mid] = {"repo": repo, "file": fname, "files": files, "size": size, "name": name,
                                     "title": m.get("title") or name, "download_url": dl_url, "pin": pin}
        m.update(id=mid, file=fname, files=files, download_url=dl_url, commands=self.download_commands(offer))

    def recommend(self, use: str) -> dict:
        """Assess catalog models for this machine without contacting the Hub."""
        return {"models": [self.card(m) for m in self.ms.recommend(use, self.hw)]}

    def more(self, use: str, everything: bool) -> dict:
        """Search all of Hugging Face (slow: one request per repo)."""
        ms = self.ms
        a = argparse.Namespace(hub="downloads", search=SEARCH_FOR_USE.get(use, ""), author=None, all=everything,
                               max_lookups=30, ctx=hf_discover.DEFAULT_CTX, min_tps=3)
        cands = ms.discover_candidates(a, self.hw, lambda _msg: None)
        if cands is None:
            return {"error": hub.last_failure()}            # the last request of discover_candidates, on this thread
        results, _ = ms.discover_check(cands, self.hw, a)
        rows = hf_discover.rank(results, "speed" if use == "fast" else "new")[:10]
        rows = [ms.refine_memory(r, self.hw, a.ctx) for r in rows]       # the model file's own header, if readable
        return {"models": [self.card(r) for r in rows]}

    # --- model barometer (barometer.py): the last snapshot is read from disk, a refresh runs on a click ------
    def barometer_view(self) -> dict:
        """The saved snapshot as the page shows it. A row that may be downloaded gets `offer`: the id of an offer made
        here, so the page starts the same download as the rest of the app (POST /api/install) and never names a repo or file."""
        import barometer
        view = barometer.view(hw=self.hw)
        self._offer_rows(((view.get("snapshot") or {}).get("rows") or {}).values())
        return view

    def _offer_rows(self, rows) -> None:
        """Give each New models row that may be downloaded an `offer` id (POST /api/install)."""
        for row in rows:
            best = row.get("best") or {}
            if row.get("downloadable") and best.get("files"):
                m = {"repo": best["repo"], "file": best["file"], "files": best["files"], "size_bytes": best["size"],
                     "name": row["name"], "title": row["name"]}
                self._offer_hub_model(m)
                row["offer"] = m["id"]

    def barometer_search(self, body: dict) -> tuple:
        """Search all of Hugging Face (barometer.search: a few requests, nothing saved); rows rated for this machine."""
        import barometer
        out = barometer.search(body.get("q"), self.hw)
        if out["state"] == "error":
            return 400, {"error": out["message"]}
        self._offer_rows(out["rows"])
        return 200, out

    def barometer_refresh(self) -> tuple:
        """Start a refresh in the background; the page polls GET /api/barometer. One at a time."""
        import barometer
        if barometer.status()["state"] == "running":
            return 409, {"error": "Already refreshing."}
        self.barometer_job.start(self._barometer_run, barometer)
        return 202, {"ok": True}

    def _barometer_run(self, barometer) -> None:
        """One refresh with the hardware note the page is holding; the note is cleared once a refresh has said it."""
        note = self.hw_note
        out = barometer.refresh(self.hw, hw_note=note) if note else barometer.refresh(self.hw)
        if note and out.get("state") == "done" and self.hw_note == note:
            self.hw_note = ""

    def barometer_makers(self, body: dict) -> tuple:
        """Add ('add': account) or remove ('remove': account) a maker of the user's own."""
        import barometer
        if isinstance(body.get("remove"), str):
            if not barometer.remove_account(body["remove"]):
                return 404, {"error": "That maker was not added."}
        else:
            ok, why = barometer.add_account(body.get("add"))
            if not ok:
                return 400, {"error": why}
        return 200, {"ok": True, "extra_accounts": barometer.extra_accounts()}

    # --- download job ------------------------------------------------------------------------------
    def snapshot(self) -> dict:
        if self.model_dl.is_in(("downloading", "testing")):
            return self.model_dl.snapshot()
        st = state.progress()

        def as_int(key):                                    # the same rule as state.get_int
            try:
                return int(st.get(key, ""))
            except ValueError:
                return 0
        job = st.get("dl_job")
        active = st.get("dl_active") == "1" or st.get("dl_state") == "testing"
        if active:
            self.terminal_job = job
        if active or (job and job == self.terminal_job):
            repo, file, total = st.get("dl_repo", ""), st.get("dl_file", ""), as_int("dl_total")
            return {
                "state": st.get("dl_state", "") or "downloading",
                "title": st.get("dl_title", "") or repo or "Terminal Download",
                "done": as_int("dl_done"),
                "total": total,
                "source": "terminal",
                "bench": st.get("dl_bench", ""),
                "tps": as_int("measured_tps"),
                "error": "Terminal download interrupted. Check the terminal or retry." if st.get("dl_state") == "error" else "",
                "repo": repo,
                "file": file,
                "commands": self.download_commands({"repo": repo, "files": [(file, total)],
                                                    "pin": self.ms.catalog_pin(repo, [(file, total)])}) if repo and file else [],
            }
        return self.model_dl.snapshot()

    def _set(self, **kw) -> None:
        self.model_dl.set(**kw)

    def start_install(self, mid: str):
        """-> (http status, body). Starts a background download of an offered model."""
        offer = self.offered.get(mid)
        if not offer:
            return 404, {"error": "Unknown model. Reload the page."}
        with self.run_lock, self.lock:          # run_lock: a blind test starts under it, self.lock: the other downloads
            why = self.why_busy("download")
            if why:
                return 409, {"error": why}
            self.terminal_job = None
            self.model_dl.replace({
                "state": "downloading",
                "id": mid,                      # the page starts the chat with this model when it is done
                "title": offer["title"],
                "done": 0,
                "total": offer["size"],
                "repo": offer["repo"],
                "file": offer.get("file", ""),
                "commands": self.download_commands(offer),
            })
            self.cancel.clear()                 # a stop asked for during the last download must not stop this one
        self.model_dl.start(self._install, offer)
        return 202, {"ok": True}

    def cancel_install(self) -> dict:
        """Ask the running download to stop. It stops at its next progress report and keeps its .part file, so the
        same download resumes. {"ok": False} when this page is not downloading (a terminal's download is not ours)."""
        with self.lock:
            if not self.model_dl.is_in(("downloading",)):
                return {"ok": False}
            self.cancel.set()
        return {"ok": True}

    def _install(self, offer: dict) -> None:
        with state.model_download_lock() as why:
            if why:
                self._set(state="error", error=why)
                return
            try:
                with self.library.destination():
                    self._install_locked(offer)
                if any(loc.get("default") for loc in self.library.roots.values()):
                    self.library.action({"action": "scan"})
            except (OSError, ValueError) as e:
                self._set(state="error", error=str(e))

    def _install_locked(self, offer: dict) -> None:
        ms = self.ms
        try:
            total_size = offer.get("size") or sum(sz for _, sz in offer.get("files", []))
            sys.stderr.write(f"\n[LAUNCHPAD] Starting download: {offer['repo']}\n")
            sys.stderr.write(f"[LAUNCHPAD] Total payload: {ms.human_size(total_size)}\n")
            sys.stderr.flush()

            def on_progress(cur, fn):
                self._set(done=cur)
                if not sys.stderr.isatty():
                    return
                pct = int(cur * 100 // max(total_size, 1))
                bar_len = 25
                filled = int(bar_len * pct // 100)
                bar = "=" * filled + (">" if filled < bar_len else "")
                bar = bar.ljust(bar_len, " ")
                sys.stderr.write(
                    f"\r[LAUNCHPAD] [{bar}] {pct:3d}%  {ms.human_size(cur)} / {ms.human_size(total_size)} ({fn})"
                )
                sys.stderr.flush()

            # downloads.run owns the checksum gate (one Hub request for the job), the parts loop, the stop and the dl_*
            # state (throttled, exact at the end of each part). The page keeps its own job record, bar and messages.
            got = downloads.run(offer["repo"], offer["files"], progress=on_progress, cancelled=self.cancel.is_set,
                                pin=offer.get("pin"),
                                track={**state.track(offer["title"]), "dl_total": total_size})
            if got.error == "cancelled":                        # stopped on purpose: the .part file stays, so it resumes
                sys.stderr.write("\n[LAUNCHPAD] Download stopped. The part that arrived is kept; start it again to continue.\n")
                sys.stderr.flush()
                self._set(state="cancelled")
                return
            if got.error:
                if got.error not in ("hub-unreachable", "no-checksum", "changed"):     # refused before the first byte: nothing to resume
                    resume = self.download_commands(offer)[0]["cmd"]
                    sys.stderr.write(f"\n[LAUNCHPAD] Download stopped. It keeps what it has; to continue, run:\n  {resume}\n")
                    sys.stderr.flush()
                self._set(state="error", error=download_error(got), file=got.file,
                          repo=offer["repo"])
                return
            paths = got.paths

            ms.record_installed(offer["name"], offer["repo"], offer["size"])

            def testing():
                sys.stderr.write("\n[LAUNCHPAD] Download complete! Running speed test with llama-bench...\n")
                sys.stderr.flush()
                self._set(state="testing")
                state.update({"dl_state": "testing"})
            rc, bench = one_model.speed_test(ms.check_model_speed, testing, paths[0], offer["size"], self.hw)
            tps = state.get_int("measured_tps") if rc == 0 else 0
            state.update({"dl_active": "0", "dl_state": "done", "dl_bench": bench})
            cmd = serve_cmd(self.probe.system)
            speed = "" if rc is None else f"Speed: ~{tps} tokens/s. "
            sys.stderr.write(f"[LAUNCHPAD] Ready! {speed}Start server with: {cmd}\n\n")
            sys.stderr.flush()
            try:                                            # why a slow run was slow (model_setup.diagnose_speed)
                notes = json.loads(state.get("speed_notes") or "[]") if rc == 0 else []
            except ValueError:
                notes = []
            self._set(state="done", bench=bench, tps=tps,
                      speed_notes=notes if isinstance(notes, list) else [])
        except Exception as e:                              # noqa: BLE001 - show the user something, never crash the page
            state.update({"dl_active": "0", "dl_state": "error"})
            sys.stderr.write(f"\n[LAUNCHPAD] Error during download: {e}\n")
            sys.stderr.flush()
            self._set(state="error", error=f"Something went wrong: {e}")
