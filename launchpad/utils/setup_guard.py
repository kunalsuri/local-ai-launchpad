"""The setup page's Guard page, and what other programs connect to."""
from __future__ import annotations

import time
from pathlib import Path

import chat_server
import clients
import external_apps
import guard
import state
from setup_common import CHAT_BUSY, GUARD_EVERY, NO_GUARD_ADDRESS


class GuardTopic:
    """App's Guard, client and external app answers."""

    # --- the guard (guard.py) ---------------------------------------------------------------------------------
    def guard_tick(self) -> None:
        """One round of the guard: follow the chat server (a new one is watched and gets an audit address; a stopped
        one closes it), then check its network connections. serve() runs this every GUARD_EVERY seconds."""
        with self.guard_lock:
            c = self.chat.status()
            pid = c.get("pid") if c.get("state") in CHAT_BUSY else None
            port = c.get("port") or 0
            self.follow.tick(pid, port, c.get("model") or "", c.get("model_path") or "", self.chat.api_key,
                             listen=port + 1 if 0 < port < 65535 else 0, argv=self.chat.argv)

    @property
    def guard_proxy(self):
        """The audit address of the running chat (guard.AuditProxy), or None."""
        return self.follow.proxy

    @guard_proxy.setter
    def guard_proxy(self, proxy) -> None:
        self.follow.proxy = proxy

    @property
    def guard_pid(self):
        return self.follow.pid

    @guard_pid.setter
    def guard_pid(self, pid) -> None:
        self.follow.pid = pid

    def guard_status(self, full: bool = False) -> dict:
        """The Guard page's answer. The 2 s poll checks the current log file, incrementally (cheap). full=True (page
        load, Check now) also checks every kept file against the next (guard.verify_chain, which reads them all); the
        answer is kept and shown by the polls after it, so it does not disappear between checks."""
        c = self.chat.status()
        proxy = self.guard_proxy.port if self.guard_proxy is not None else 0
        ok, lines, why = self.guard.verifier.check(self.guard.log_file)
        if full:
            chain_ok, chain_lines, chain_why, note = guard.verify_chain(self.guard.log_file, self.guard.keep)
            self.guard_chain = {"ok": chain_ok, "lines": chain_lines, "why": chain_why, "note": note,
                                "checked": time.time()}
        return {"guard": self.guard.status(), "every": GUARD_EVERY, "system": self.probe.system,
                "chat": {k: c.get(k) for k in ("state", "pid", "port", "model", "url")},
                "proxy": {"port": proxy, "url": f"http://127.0.0.1:{proxy}/v1"} if proxy else None,
                "verify": guard.verify_commands(self.probe.system, self.guard_pid) if self.guard_pid else [],
                "traces": guard.traces_view(state.get("guard_traces")),     # the "Traces to MLflow" card
                "elsewhere": self.guard.elsewhere(),       # models started in a terminal write to the same log
                "facts": guard.FACTS, "log_check": {"ok": ok, "lines": lines, "why": why, "limit": guard.LOG_LIMIT,
                              "kind": self.guard.verifier.kind, "kind_text": guard.KIND_TEXT[self.guard.verifier.kind],
                              "chain": self.guard_chain}}

    def now_status(self) -> dict:
        """The Guard page's "This computer now" card: memory, processor and graphics card (live_stats), and the speed
        of the newest reply that said one (llama-server's own figure, guard.parse_speed), or None."""
        out = self.now.read()
        last = next((a for a in reversed(self.guard.status()["activity"]) if a.get("tps")), None)
        out["speed"] = {"tps": last["tps"], "model": last.get("model") or ""} if last else None
        return out

    def guard_set_mode(self, body: dict) -> tuple:
        """Switch the guard between log and block, and remember the choice (read again at the next start)."""
        mode = body.get("mode")
        if not isinstance(mode, str) or mode not in guard.MODES:
            return 400, {"error": "bad request"}
        self.guard.set_mode(mode)
        try:
            state.set("guard_mode", mode)
        except OSError as e:
            self.guard.record("warn", "guard", f"The mode is {mode} for now, but it could not be saved ({e}): after a "
                                               "restart the guard starts in the mode LP_GUARD_MODE names.")
        return 200, self.guard_status()

    def guard_set_traces(self, body: dict) -> tuple:
        """Turn the trace export to MLflow on or off at once, and remember the choice (read again at the next start,
        also by serve). LP_TRACE_URL=off, or an address that is refused, wins: turning on is then a 409."""
        on = body.get("on")
        if not isinstance(on, bool):
            return 400, {"error": "bad request: \"on\" must be true or false"}
        view = guard.traces_view("on" if on else "off")
        if on and view["why_off"]:
            return 409, {"error": "Traces cannot be turned on: " + view["why_off"]}
        try:
            state.set("guard_traces", "on" if on else "off")
        except OSError as e:
            self.guard.record("warn", "guard", f"Traces are {'on' if on else 'off'} for now, but the choice could not "
                                               f"be saved ({e}): after a restart the saved choice is used again.")
        self.guard.stop_traces()                             # a flush; what was sent and missed goes to the guard log
        if on:
            self.trace_text = self.guard.start_traces(chat_server.http_get, chat_server.http_post_json, saved="on")
        else:
            self.trace_text = "Traces: off (switched off on the Guard page)."
        return 200, self.guard_status()

    def clients(self) -> tuple:
        """What to type into other programs to use the running llama-server (clients.py)."""
        c = self.chat.status()
        if c.get("state") != "running":
            return {"error": "Start a chat (or All my models) first: other programs connect to the running llama-server."}
        names = c.get("router") or [Path(c.get("model_path") or "local").stem]
        if c.get("pid") != self.guard_pid:  # running before the watch thread's next round: guard it now
            self.guard_tick()
        guarded = self.guard_proxy.port if self.guard_proxy is not None else 0
        if not guarded and self.chat.api_key:
            return {"error": NO_GUARD_ADDRESS}
        return {"clients": clients.snippets(c["port"], names, self.probe.system, self.probe.which, guarded=guarded)}

    # --- external apps ------------------------------------------------------------------------------------
    def _guarded_port(self) -> int:
        """The guarded address an external app talks to: the running chat's audit address, or 0 when there is none."""
        proxy = self.guard_proxy
        return int(proxy.port) if proxy is not None and getattr(proxy, "port", 0) else 0

    def apps_status(self) -> dict:
        return self.apps.status(self._guarded_port())

    def apps_start(self, body: dict) -> tuple:
        code, out = self.apps.start(body.get("name"), self._guarded_port())
        self.guard.app_keys = external_apps.app_keys(self.apps.root)    # an install since the page opened has a key
        return code, out
