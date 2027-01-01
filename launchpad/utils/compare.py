"""local-ai-launchpad: compare two or three downloaded models on the same prompts, one after another.

Each model is started with llama-server (chat_server.ChatServer, the same command Start the Model runs), asked every
prompt through its /v1/chat/completions, and stopped before the next one starts, so only one model is in memory at
a time. What is recorded is what llama-server itself reports: its answer, generation speed (timings.
predicted_per_second) and time to the first token (timings.prompt_ms), plus how long the model took to load.

There is deliberately no quality score: a handful of prompts cannot rank models, so the answers are shown side by
side for the reader to judge.

Command line:  python utils/compare.py MODEL_A.gguf MODEL_B.gguf [--prompt TEXT ...] [--ctx N] [--max-tokens N]
Python standard library only. Writes nothing to disk but the empty lock file beside the state file (state.compare_lock),
which keeps a model download and a second comparison out of the memory while this one runs.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import threading
import time
from pathlib import Path

import chat_server
import one_model
import state
from hardware import find_llama_server

PROMPTS = [
    ("Explain", "Explain in three sentences why the sky is blue."),
    ("Write", "Write a short, polite email declining an invitation to a meeting on Friday."),
    ("Reason", "A train leaves at 14:10 and arrives at 16:45. How long is the journey? Answer briefly."),
    ("Code", "Write a Python function that returns the n-th Fibonacci number, with a one-line comment."),
]
LOAD_TIMEOUT_S = 600
MEMORY_BUSY = ("A model comparison, a blind test or a model download is running (on this page or in a terminal), and "
               "needs the memory. Try again when it has finished.")


def server_argv() -> list:
    found = find_llama_server()
    return [found] if found else []


class Comparison:
    """One comparison run in a background thread. status() is safe to call at any time.
    strict: a model that fails ends the run (blind_test.py needs the answers of every model)."""

    def __init__(self, models: list, find_server, prompts=None, settings=None, environ=None, system=None,
                 max_tokens: int = 256, strict: bool = False):
        if not 2 <= len(models) <= 3:
            raise ValueError("Compare two or three models.")
        self.models = [(Path(p), title) for p, title in models]
        self.find_server, self.prompts = find_server, list(prompts or PROMPTS)
        self.settings, self.environ, self.system = list(settings or []), environ, system
        self.max_tokens, self.strict = max_tokens, strict
        self.lock = threading.Lock()
        self.launch = threading.Lock()
        self.halt = threading.Event()
        self.server = None
        self.stopping = 0                       # stop() calls that still wait for the server to end
        self.memory = None                      # state.compare_lock(), while this run holds it
        self.ran = False                        # the run's thread starts no further server
        self.state = {"state": "idle", "prompts": [p[0] for p in self.prompts],
                      "models": [{"title": t, "file": p.name, "state": "waiting", "results": []} for p, t in self.models]}

    def status(self) -> dict:
        with self.lock:
            out = dict(self.state)
            out["models"] = [dict(m, results=list(m["results"])) for m in self.state["models"]]
            return out

    def _model(self, i: int, **kw) -> None:
        with self.lock:
            if not self.halt.is_set():
                self.state["models"][i].update(kw)

    def servers_running(self):
        """The llama-server this run started that is still running, or None."""
        cs = self.server
        return cs if cs is not None and cs.proc is not None and cs.proc.poll() is None else None

    def busy(self) -> bool:
        """Does this run still need the memory? "stopped" is said before llama-server has ended, which can take seconds."""
        with self.lock:
            if self.state["state"] == "running" or self.stopping:
                return True
        if self.servers_running() is not None:
            return True
        self._release()
        return self.memory is not None

    def _release(self) -> None:
        """Give the memory lock back, once the run has ended and no llama-server of it is left."""
        with self.lock:
            if self.memory is None or not self.ran or self.servers_running() is not None:
                return
            memory, self.memory = self.memory, None
            memory.__exit__(None, None, None)

    def start(self) -> dict:
        if not self.find_server():
            return {"error": chat_server.NOT_FOUND}
        with self.lock:
            if self.state["state"] != "idle":
                return {"error": "This comparison has already started."}
            memory = state.compare_lock()
            try:
                free = memory.__enter__()
            except OSError as exc:
                return {"error": f"Cannot check that the memory is free: {exc}"}
            if not free:
                memory.__exit__(None, None, None)
                return {"error": MEMORY_BUSY}
            try:
                why = one_model.refusal_beside_compare_lock(self.system)
            except BaseException:
                memory.__exit__(None, None, None)
                raise
            if why:
                memory.__exit__(None, None, None)
                return {"error": why}
            self.memory = memory
            self.state["state"] = "running"
            self.state["started"] = time.time()
        try:
            threading.Thread(target=self._run, daemon=True).start()
        except RuntimeError as exc:
            self._fail(exc)
            self.ran = True
            self._release()
        return self.status()

    def _fail(self, exc) -> None:
        with self.lock:
            if self.state["state"] == "running":
                self.halt.set()
                self.state.update(state="failed", error=str(exc))
                for model in self.state["models"]:
                    if model["state"] in ("waiting", "loading", "asking"):
                        model.update(state="failed", error=str(exc), finished=time.time())

    def stop(self) -> dict:
        """Stop the run and the llama-server it started. "stopped" is recorded first: the run's own thread,
        which ends as soon as its server goes away, must not report "done" in between."""
        with self.lock:
            self.halt.set()
            self.stopping += 1
            if self.state["state"] == "running":
                self.state["state"] = "stopped"
                for model in self.state["models"]:
                    if model["state"] in ("waiting", "loading", "asking"):
                        model.update(state="stopped", finished=time.time())
        try:
            with self.launch:
                if self.server is not None:
                    self.server.stop()
        finally:
            with self.lock:
                self.stopping -= 1
            self.ran = True                 # halt is set and launch was held: the run's thread starts no further server
            self._release()
        return self.status()

    def _run(self) -> None:
        for i, (path, title) in enumerate(self.models):
            if self.halt.is_set():
                break
            try:
                self._one(i, path, title)
            except Exception as exc:  # noqa: BLE001 - report this model and continue with the next
                self._model(i, state="failed", error=str(exc), finished=time.time())
            finally:
                if self.server is not None:
                    try:
                        self.server.stop()
                    except Exception as exc:  # noqa: BLE001 - never launch another model after failed cleanup
                        self._model(i, state="failed", error=str(exc), finished=time.time())
                        self._fail(exc)
            with self.lock:
                failed = self.state["models"][i]["state"] == "failed"
                why = self.state["models"][i].get("error") or "llama-server stopped"
            if self.strict and failed:
                self._fail(why)
        self.ran = True
        self._release()                         # before "done" is said, so what follows it finds the memory free
        with self.lock:
            if self.state["state"] == "running" and not self.halt.is_set():
                self.state["state"] = "done"

    def _why_no_answer(self, cs, answer) -> str:
        """The reason for a prompt without an answer: llama-server's own message, or why its process ended."""
        if answer:
            said = answer[1].get("error") if isinstance(answer[1], dict) else None
            said = said.get("message") if isinstance(said, dict) else said
            return f"llama-server answered {answer[0]}" + (f": {str(said)[:300]}" if said else "")
        end = time.monotonic() + 3                     # the server's thread needs a moment to see that it ended
        while time.monotonic() < end and not self.halt.is_set():
            s = cs.status()
            if s["state"] == "failed":
                return s.get("error") or "llama-server stopped"
            time.sleep(0.1)
        return "llama-server did not answer"

    def _one(self, i: int, path: Path, title: str) -> None:
        cs = chat_server.ChatServer(find_server=self.find_server, environ=self.environ, system=self.system)
        port = cs.port()
        port = port if not chat_server.port_in_use(port) else chat_server.next_free_port(port)
        t0 = time.monotonic()
        with self.launch:
            if self.halt.is_set():
                return
            self.server = cs
            self._model(i, state="loading", started=time.time())
            code, body = cs.start(path, title, port or None, self.settings)
        if code != 202:
            self._model(i, state="failed", error=body.get("error", "llama-server did not start."), log=[], finished=time.time())
            return
        self._model(i, cmd=body.get("cmd", ""))
        while not self.halt.is_set():
            s = cs.status()
            if s["state"] in ("running", "failed", "stopped"):
                break
            if time.monotonic() - t0 > LOAD_TIMEOUT_S:
                cs.stop()
                break
            time.sleep(0.1)
        s = cs.status()
        if s["state"] != "running":
            self._model(i, state="failed", error=s.get("error") or "llama-server did not finish loading the model.",
                        log=s.get("log", [])[-20:], finished=time.time())
            return
        self._model(i, state="asking", load_s=round(time.monotonic() - t0, 1))
        speeds = []
        for name, text in self.prompts:
            if self.halt.is_set():
                break
            answer = chat_server.http_post_json(port, "/v1/chat/completions", {
                "messages": [{"role": "user", "content": text}], "max_tokens": self.max_tokens,
                "temperature": 0, "stream": False})
            row = {"prompt": name, "text": "", "tps": 0.0, "first_ms": 0.0, "tokens": 0, "cut": False,
                   "error": ""}
            if not answer or answer[0] != 200 or not isinstance(answer[1], dict):
                row["error"] = self._why_no_answer(cs, answer)
            else:
                j = answer[1]
                timings = j.get("timings") or {}
                choice = (j.get("choices") or [{}])[0]
                row.update(text=str((choice.get("message") or {}).get("content") or ""),
                           cut=choice.get("finish_reason") == "length",
                           tps=round(float(timings.get("predicted_per_second") or 0), 1),
                           first_ms=round(float(timings.get("prompt_ms") or 0), 1),
                           tokens=int(timings.get("predicted_n") or (j.get("usage") or {}).get("completion_tokens") or 0))
                if row["tps"]:
                    speeds.append(row["tps"])
            with self.lock:
                if not self.halt.is_set():
                    self.state["models"][i]["results"].append(row)
            s = cs.status()
            if self.strict and s["state"] == "failed":     # it can also end right after a good answer
                self._model(i, state="failed", error=row["error"] or s.get("error") or "llama-server stopped",
                            log=s["log"][-20:], finished=time.time())
                return
        self._model(i, state="stopped" if self.halt.is_set() else "done",
                    tps=round(statistics.mean(speeds), 1) if speeds else 0.0, finished=time.time())


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="compare", description="Ask two or three models the same prompts, one at a time.")
    p.add_argument("models", nargs="+", help="two or three .gguf files")
    p.add_argument("--prompt", action="append", help="a prompt (repeatable; default: four built-in ones)")
    p.add_argument("--ctx", type=int, default=4096, help="context length for every model (default 4096)")
    p.add_argument("--max-tokens", type=int, default=256)
    a = p.parse_args(argv)
    prompts = [(f"Prompt {i}", t) for i, t in enumerate(a.prompt, 1)] if a.prompt else PROMPTS
    try:
        c = Comparison([(Path(m), Path(m).name) for m in a.models], find_server=server_argv, prompts=prompts,
                       settings=["-c", str(a.ctx)], max_tokens=a.max_tokens)
    except ValueError as e:
        print(e)
        return 2
    started = c.start()
    if started.get("error"):
        print(started["error"])
        return 1
    try:
        while c.status()["state"] == "running":
            time.sleep(0.2)
    except KeyboardInterrupt:
        c.stop()
        print("Stopped.")
        return 130
    s = c.status()
    for k, (name, text) in enumerate(prompts):
        print(f"\n=== {name}: {text}")
        for m in s["models"]:
            r = m["results"][k] if k < len(m["results"]) else None
            print(f"\n--- {m['file']}")
            print(r["error"] or r["text"] if r else m.get("error", "(no answer)"))
    print("\nModel".ljust(46) + "load      speed            first token")
    for m in s["models"]:
        if m["state"] == "failed":
            print(f"{m['file']:<45} failed: {m.get('error', '')}")
            continue
        first = statistics.mean(r["first_ms"] for r in m["results"]) if m["results"] else 0
        print(f"{m['file']:<45} {m.get('load_s', 0):>5.1f} s   {m.get('tps', 0):>6.1f} tokens/s   {first:>7.0f} ms")
    return 0 if all(m["state"] == "done" for m in s["models"]) else 1


if __name__ == "__main__":
    from term import require_python

    require_python()
    sys.exit(main())
