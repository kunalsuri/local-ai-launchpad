"""The setup page's chat: the model, its settings and image support, the router, Compare and Blind Test."""
from __future__ import annotations

from pathlib import Path

import blind_test
import chat_server
import compare
import detect_tools
import downloads
import gguf
import guard
import hf_discover
import local_models
import router
import state
from setup_common import DECISION_NOTE, download_error, NO_GUARD_ADDRESS, SPEECH_NOTE


class ChatTopic:
    """App's chat, router, comparison and blind test answers."""

    def chat_view(self) -> dict:
        """The chat's status for the page. With a per-run --api-key, llama-server's own port refuses requests without
        the key, so "Open the chat" links to the guarded address, which adds it."""
        c = self.chat.status()
        if c.get("state") == "running":
            if self.guard_proxy is None or self.guard_pid != c.get("pid"):
                self.guard_tick()
            guarded = self._guarded_port()
            port = guarded or (0 if self.chat.api_key else c.get("port"))
            c["api_url"] = f"http://127.0.0.1:{port}/v1" if port else None
            if self.chat.api_key:
                if guarded:
                    c["url"] = f"http://127.0.0.1:{guarded}/"
                else:
                    c["url"], c["guard_error"] = None, NO_GUARD_ADDRESS
        c["pages"] = self._chat_pages(c)
        if c.get("decision_only"):          # rule 3: no chat link and no page for a model that cannot chat
            c["url"], c["pages"], c["decision_note"] = None, self._decision_pages(c), DECISION_NOTE
            c.pop("guard_error", None)
        elif c.get("speech_only"):
            c["url"], c["pages"], c["speech_note"] = None, [], SPEECH_NOTE
            c.pop("guard_error", None)
        return c

    def _chat_pages(self, c: dict) -> list:
        """What to do with the running model, each on the guarded address: llama.cpp's own chat, then this project's
        pages the guarded address serves (guard.AuditProxy.pages). None while nothing runs or there is no address.
        The Decisions page only for a model that reports "decisions" (a text model has no /v1/systemone)."""
        proxy = self.guard_proxy
        if c.get("state") != "running" or not c.get("url") or proxy is None:
            return []
        base = f"http://127.0.0.1:{proxy.port}/"
        has_decisions = "decisions" in (c.get("output_modalities") or [])
        pages = [{"id": "chat", "url": base}]
        return pages + [{"id": name, "url": f"{base}{name}/"} for name in guard.PAGE_NAMES
                        if name in proxy.pages and (name != "decisions" or has_decisions)]

    def _decision_pages(self, c: dict) -> list:
        """A decision-only model has no chat, Translation or Tasks (they need text): only the Decisions page, and only
        while the guarded address is up (rule 3)."""
        proxy = self.guard_proxy
        if c.get("state") != "running" or proxy is None or not getattr(proxy, "port", 0) or "decisions" not in proxy.pages:
            return []
        return [{"id": "decisions", "url": f"http://127.0.0.1:{proxy.port}/decisions/"}]

    # --- Start the Model ------------------------------------------------------------------------------
    def _chat_model(self, mid):
        """Resolve to first part, title and files to check. The library already checks every part on resolve."""
        if isinstance(mid, str) and mid.startswith("lib:"):
            try:
                path, title = self.library.resolve(mid)
                return (path, title, [path.name]), None
            except (OSError, ValueError) as e:
                return None, (409, {"error": str(e)})
        if isinstance(mid, str) and mid.startswith("local:"):
            directory = self.ms.models_dir()
            for entry in local_models.scan(directory):
                if entry["kind"] == "model" and entry["id"] == mid[6:]:
                    return (directory / entry["id"], Path(entry["id"]).stem, entry["files"]), None
                if entry["kind"] == "link" and entry["id"] == mid[6:]:
                    return None, (409, {"error": entry["why"]})
            return None, (404, {"error": local_models.NOT_HERE})
        offer = self.offered.get(mid) if isinstance(mid, str) else None
        if not offer:
            return None, (404, {"error": "Unknown model. Reload the page."})
        try:
            with self.library.destination():
                paths = downloads.local_paths(offer["repo"], offer["files"], offer.get("pin"))
        except (ValueError, OSError) as e:
            return None, (409, {"error": str(e)})
        if not all(have for _, have in paths):
            return None, (409, {"error": f"{offer['title']} is not downloaded yet. Get it first."})
        return (paths[0][0], offer["title"], [path.name for path, _ in paths]), None

    # --- settings presets (chat_server.PRESETS) and the memory each needs (gguf.py) -----------------------------
    def _gpu(self) -> bool:
        hw = self.hw
        return (hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable) or hw.gpu_kind == "apple"

    def _describe(self, path: Path) -> dict:
        """The model's header (gguf.describe), remembered while the file is unchanged (shared with the scan)."""
        return local_models.describe(path)

    def _cannot_start(self, path: Path, files: list) -> str:
        """Why llama-server would stop on this file, in the words My models shows, or "": a speed-up draft ("requires
        ctx_other") or a tensor type the official llama.cpp does not know. Checked before any llama-server starts."""
        info = local_models.describe_model(path.parent, files)
        return info.get("draft") or info.get("unknown_why") or ""

    def _memory(self, d: dict, preset: str, ctx, flags: set) -> dict:
        s, p = d["shape"], chat_server.PRESETS[preset]
        want = ctx if ctx is not None else p["ctx"]
        want = min(want, s["train_ctx"]) if want and s["train_ctx"] else want
        e = gguf.estimate(s, d["weights_bytes"], want, p.get("type_k", "f16"), "f16")
        where, share = hf_discover.place(e["need_mb"], self.hw)
        notes = [gguf.NOTE_TEXT[n] for n in e["notes"]]
        if not want:
            notes.insert(0, "This is at the model's whole trained context. "
                            + ("This llama-server has --fit, so it shrinks the context until the model fits your memory."
                               if "--fit" in flags else
                               "This llama-server has no --fit: it really asks for all of it, which may not load."))
        return dict(e, where=where, gpu_share=round(share, 2), note=" ".join(notes))

    def chat_extras(self, flags: set) -> dict:
        """The two extras that combine with every preset (chat_server.EXTRAS_INFO), and whether this llama-server
        lists the flags each needs (with the reason when not)."""
        why, info = chat_server.extras_unavailable(flags), chat_server.EXTRAS_INFO
        options = [{"id": o, "label": info["think"]["options"][o][0], "text": info["think"]["options"][o][1],
                    "available": not chat_server.think_why(flags, o), "why": chat_server.think_why(flags, o)}
                   for o in chat_server.THINK_ORDER]
        return {"spec": {"label": info["spec"]["label"], "text": info["spec"]["text"],
                         "available": not why["spec"], "why": why["spec"]},
                "think": {"label": info["think"]["label"], "text": info["think"]["text"],
                          "available": not why["think"], "why": why["think"], "options": options}}

    def chat_settings(self, path: Path, ctx=None, spec=False, think="default") -> list:
        """Every preset for this model: its flags (or why it cannot run here), exact command and memory. spec and
        think (already cut back to what this llama-server lists) are part of every preset's command."""
        flags, d = self.chat.help_flags(), self._describe(path)
        train = d["shape"]["train_ctx"] if "shape" in d else 0
        vision = self._projector_args(path)
        if "shape" in d and vision:                         # the projector is loaded too: count it
            d = dict(d, weights_bytes=d["weights_bytes"] + local_models.file_size(vision[1]))
        out = []
        for pid in chat_server.PRESET_ORDER:
            p = chat_server.PRESETS[pid]
            args, why = chat_server.settings_args(pid, flags, ctx, self._gpu(), train, spec, think)
            args = args + vision if not why else args
            row = {"id": pid, "label": p["label"], "text": p["text"], "available": not why, "why": why,
                   "args": args, "memory": None, "memory_error": d.get("error", "")}
            if not why:
                row["cmd"] = self.chat.shown(self.chat.command(path, settings=args)[0])
            if "shape" in d:
                row["memory"] = self._memory(d, pid, ctx, flags)
            out.append(row)
        return out

    def _settings_for(self, path: Path, preset, ctx, spec=False, think="default", strict=True) -> tuple:
        """-> (preset id, llama-server arguments, "") or (preset id, [], why not). A vision projector downloaded for
        this model is passed with --mmproj when this llama-server lists that flag. An extra this llama-server does
        not list is refused with the reason (strict: starting) or left out (not strict: the preview, which says
        why in its extras)."""
        flags = self.chat.help_flags()
        preset = preset or chat_server.default_preset(flags)
        d = self._describe(path)
        if not strict:
            spec, think = chat_server.usable_extras(flags, spec, think)
        args, why = chat_server.settings_args(preset, flags, ctx, self._gpu(),
                                              d["shape"]["train_ctx"] if "shape" in d else 0, spec, think)
        return preset, (args + self._projector_args(path) if not why else args), why

    # --- image support: the model's vision projector (mmproj) -------------------------------------------------
    def _projector(self, path: Path):
        if Path(path).parent != self.ms.models_dir():
            return self.library.projector(Path(path))
        name = local_models.projector_for(Path(path).parent, Path(path).name)
        return Path(path).parent / name if name else None

    def _projector_args(self, path: Path) -> list:
        proj = self._projector(path)
        return ["--mmproj", str(proj)] if proj and "--mmproj" in self.chat.help_flags() else []

    def _projector_offer(self, repo: str) -> tuple:
        """(file, size) of the repo's projector, or None, and why not: asked of the Hub once per repo."""
        cache = self._projectors
        if repo not in cache or cache[repo][0] is None and cache[repo][1].startswith(self.ms.PROJECTOR_CHECK_FAILED):
            cache[repo] = self.ms.find_projector(repo)
        return cache[repo]

    def vision(self, mid) -> tuple:
        found, refused = self._chat_model(mid)
        if refused:
            return refused
        # The job first, then the file: a download that finishes in between must not read "done" but "not here"
        # (seen on the macOS runner).
        job = self.vision_dl.snapshot()
        proj, flag = self._projector(found[0]), "--mmproj" in self.chat.help_flags()
        out = {"have": bool(proj), "file": proj.name if proj else "", "flag": flag, "available": None, "why": "",
               "job": job}
        if proj and not flag:
            out["why"] = ("The image support file is here, but this llama-server does not list --mmproj in its --help "
                          "(it may be an old build), so it is not loaded.")
        if not proj and mid in self.offered:
            offer, why = self._projector_offer(self.offered[mid]["repo"])
            out["available"] = {"file": offer[0], "size": offer[1]} if offer else None
            out["why"] = why
        return 200, out

    def vision_get(self, body: dict) -> tuple:
        mid = body.get("id")
        found, refused = self._chat_model(mid)
        if refused:
            return refused
        if mid not in self.offered:
            return 409, {"error": "Select a model from the download catalog to fetch image support."}
        repo = self.offered[mid]["repo"]
        offer, why = self._projector_offer(repo)
        if not offer:
            return 409, {"error": why}
        with self.run_lock, self.lock:          # run_lock: a delete runs under it, self.lock: the other downloads
            why = self.why_busy("vision")       # one download at a time: they share the connection and the disk
            if why:
                return 409, {"error": why}
            self.vision_dl.replace({"state": "downloading", "done": 0, "total": offer[1], "file": offer[0]})

        def run():
            def progress(done, _file):
                self.vision_dl.set(done=done)
            try:
                with state.download_lock() as acquired:
                    if not acquired:
                        self.vision_dl.replace({"state": "error", "error": "Another download is running."})
                        return
                    with self.library.destination():
                        got = downloads.run(repo, [offer], progress=progress, file_wording=True)
            except Exception as e:                          # noqa: BLE001 - report, never take the page down
                path, err = None, str(e)
            else:
                path = got.paths[0] if got.ok else None
                err = download_error(got)
            self.vision_dl.replace({"state": "done", "file": Path(path).name} if path
                                   else {"state": "error", "error": err})
        self.vision_dl.start(run)
        return 202, {"ok": True}

    def chat_status(self, mid=None, preset=None, ctx=None, spec=None, think=None) -> dict:
        """spec / think: None = not given, so a remembered choice (or off) is used; otherwise what the page shows."""
        out = {"chat": self.chat_view()}
        if mid:
            found, _ = self._chat_model(mid)
            if found:
                preset = preset if preset in chat_server.PRESETS else None
                if preset is None and ctx is None:          # the settings this model last ran with, if any
                    saved = self.ms.load_profile(mid if mid.startswith("lib:") else Path(found[0]).name)
                    if saved and saved["preset"] in chat_server.PRESETS:
                        preset, ctx = saved["preset"], saved["ctx"]
                        spec = saved["spec"] if spec is None else spec
                        think = saved["think"] if think is None else think
                flags = self.chat.help_flags()
                spec, think = chat_server.usable_extras(flags, spec, think)    # never shown on for what it cannot run
                preset, args, why = self._settings_for(found[0], preset, ctx, spec, think, strict=False)
                out["preview"] = self.chat.preview(found[0], settings=args)
                out["preview"].update(preset=preset, ctx=ctx, why=why, spec=spec, think=think,
                                      presets=self.chat_settings(found[0], ctx, spec, think),
                                      extras=self.chat_extras(flags))
        return out

    def chat_start(self, body: dict):
        port, preset, ctx = body.get("port"), body.get("preset"), body.get("ctx")
        if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
            return 400, {"error": "The port must be a number from 1024 to 65535."}
        if preset is not None and (not isinstance(preset, str) or preset not in chat_server.PRESETS):
            return 400, {"error": "Unknown setting. Reload the page."}
        if ctx is not None and (type(ctx) is not int or not chat_server.CTX_MIN <= ctx <= chat_server.CTX_MAX):
            return 400, {"error": f"The context length must be a whole number from {chat_server.CTX_MIN} to "
                                  f"{chat_server.CTX_MAX}."}
        spec, think = body.get("spec", False), body.get("think", "default")
        if type(spec) is not bool or not isinstance(think, str) or think not in chat_server.THINK_ARGS:
            return 400, {"error": "Unknown setting. Reload the page."}
        asked = self._ask_flags()
        with self.run_lock:
            why = self.why_busy("chat")
            if why:
                return 409, {"error": why}
            found, refused = self._chat_model(body.get("id"))
            if refused:
                return refused
            why = self._cannot_start(found[0], found[2])
            if why:
                return 409, {"error": why}
            used, args, why = self._settings_for(found[0], preset, ctx, spec, think)
            if why:
                return 409, {"error": why}
            code, out = self.chat.start(found[0], found[1], port, args, flags_asked=asked)
            if code == 202:                                  # remembered for next time, and for the serve scripts
                try:
                    self.ms.save_profile(body["id"] if body["id"].startswith("lib:") else Path(found[0]).name, used, ctx, spec, think)
                except OSError:
                    pass
            return code, out

    # --- All my models at one address: llama-server's router mode (router.py) ---------------------------------
    @property
    def router_preset(self) -> Path:
        return self._router_preset or detect_tools.ROOT / "config" / router.PRESET_NAME

    @router_preset.setter
    def router_preset(self, path) -> None:
        self._router_preset = Path(path)

    def _router_plan(self) -> dict:
        flags = self.chat.help_flags()
        left = []
        rows = router.entries(self.ms.models_dir(), left)
        out = {"available": False, "why": "", "models": [r["name"] for r in rows], "rows": rows,
               "left_out": [{"file": f, "why": w} for f, w in left]}
        if not self.chat.find_server():
            out["why"] = chat_server.NOT_FOUND
            return out
        args, why = router.router_args(self.router_preset, flags)
        if why:
            out["why"] = why
        elif len(rows) < 2:
            out["why"] = "Serving several models at one address needs at least two downloaded models."
        else:
            out.update(available=True, args=args, shared={"c": 4096} if "--ctx-size" in flags else {})
            out["idle_seconds"], out["idle_why"] = router.idle_sleep(flags)
        return out

    def router_info(self) -> dict:
        plan = self._router_plan()
        out = {k: plan[k] for k in ("available", "why", "models", "left_out")}
        if plan["available"]:
            out.update(idle_seconds=plan["idle_seconds"], idle_why=plan["idle_why"])
        if plan["available"]:
            out["cmd"] = self.chat.shown(self.chat.command(None, settings=plan["args"])[0])
            out["url"] = f"http://127.0.0.1:{self.chat.port()}/v1"
        return out

    def router_start(self) -> tuple:
        asked = self._ask_flags()
        with self.run_lock:
            why = self.why_busy("router", skip=("chat",))
            if why:
                return 409, {"error": why}
            plan = self._router_plan()
            if not plan["available"]:
                return 409, {"error": plan["why"]}
            why = self.why_busy("router", only=("chat",))       # asked after the plan: what is missing comes first
            if why:
                return 409, {"error": why}
            try:
                router.write_preset(self.router_preset, router.preset_ini(plan["rows"], plan["shared"]))
            except (OSError, ValueError) as e:
                return 500, {"error": f"Could not write the model list for llama-server: {e}"}
            code, body = self.chat.start(None, f"All my models ({len(plan['rows'])})", None, plan["args"], ready="/models",
                                         flags_asked=asked)
            if code == 202:
                self.chat._set(router=plan["models"])
                self.chat.log.append(f"launchpad: idle sleep after {plan['idle_seconds']} s ({router.SLEEP_FLAG} "
                                     f"{plan['idle_seconds']})" if plan["idle_seconds"] else f"launchpad: {plan['idle_why']}")
                for left in plan["left_out"]:
                    self.chat.log.append(f"launchpad: left out {left['file']}: {left['why']}")
                body = self.chat.status()
            return code, body

    # --- Compare models (compare.py): the same prompts on 2-3 models, one in memory at a time ------------------
    def _comparing(self) -> bool:
        return self.compare is not None and self.compare.busy()

    def compare_status(self) -> dict:
        return self.compare.status() if self.compare is not None else {"state": "idle", "models": [], "prompts": []}

    def _refuse_models(self, ids, counts: tuple, message: str):
        """None when `ids` are that many different models of the models folder and each one can start, else the reply."""
        d = self.ms.models_dir()
        models = {e["id"]: e for e in local_models.scan(d) if e["kind"] == "model"}
        if (not isinstance(ids, list) or len(ids) not in counts or len(set(map(str, ids))) != len(ids)
                or not all(isinstance(i, str) and i in models for i in ids)):
            return 400, {"error": message}
        for i in ids:
            why = self._cannot_start(d / i, models[i]["files"])
            if why:
                return 409, {"error": f"{i}: {why}"}
        return None

    def compare_start(self, body: dict):
        ids, d = body.get("ids"), self.ms.models_dir()
        refused = self._refuse_models(ids, (2, 3), "Pick two or three different models from the models folder.")
        if refused:
            return refused
        self._ask_flags()
        with self.run_lock:
            why = self.why_busy("compare")
            if why:
                return 409, {"error": why}
            flags = self.chat.help_flags()
            run = compare.Comparison(
                [(d / i, i) for i in ids], find_server=self.chat.find_server, system=lambda: self.probe.system,
                settings=["-c", "4096"] if "--ctx-size" in flags else [])
            before, self.compare = self.compare, run     # first, so that close() stops this one
            out = run.start()
            if out.get("error") and "state" not in out:
                self.compare = before                    # nothing started: the last result stays
        return (409, out) if out.get("error") else (202, out)

    def compare_stop(self) -> dict:
        return self.compare.stop() if self.compare is not None else self.compare_status()

    # --- Blind Test (blind_test.py): two models, the user's prompts, a vote without the names, a scoreboard ----
    def blind_status(self) -> dict:
        test = self.blind.status() if self.blind is not None else {"state": "idle", "models": [], "prompts": []}
        return dict(test, board=self.scoreboard.status())

    def blind_start(self, body: dict):
        ids, d = body.get("ids"), self.ms.models_dir()
        refused = self._refuse_models(ids, (2,), "Pick two different models from the models folder.")
        if refused:
            return refused
        prompts, why = blind_test.check_prompts(body.get("prompts"))
        if why:
            return 400, {"error": why}
        self._ask_flags()
        with self.run_lock:
            why = self.why_busy("blind")
            if why:
                return 409, {"error": why}
            flags = self.chat.help_flags()
            settings = ["-c", "4096"] if "--ctx-size" in flags else []
            if not chat_server.think_why(flags, "off"):       # a model that thinks could spend its whole answer on it
                settings = settings + chat_server.THINK_ARGS["off"]
            test = blind_test.BlindTest([(d / i, i) for i in ids], prompts, find_server=self.chat.find_server,
                                        board=self.scoreboard, settings=settings, system=lambda: self.probe.system)
            before, self.blind = self.blind, test     # first, so that close() stops this one
            out = test.start()
            if out.get("error") and "state" not in out:
                self.blind = before
                return 409, out
        return 202, self.blind_status()

    def blind_stop(self) -> dict:
        if self.blind is not None:
            self.blind.stop()
        return self.blind_status()

    def blind_vote(self, body: dict):
        if self.blind is None:
            return 409, {"error": "There are no answers to vote on."}
        code, out = self.blind.vote(body)
        return code, (dict(out, board=self.scoreboard.status()) if code == 200 else out)

    def blind_clear(self):
        try:
            self.scoreboard.clear()
        except OSError as e:
            return 500, {"error": f"The scoreboard could not be cleared: {e}"}
        return 200, self.blind_status()
