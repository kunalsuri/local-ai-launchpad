"""local-ai-launchpad: Blind Test, two downloaded models answer the same prompts and the user votes without the names.

BlindTest runs compare.Comparison (one model in memory at a time) and gives the page a view of it. Until the vote on a
prompt, that view never says which model wrote which answer: it leaves out the speeds, the command and llama-server's
output, and it shows no answer before both models have finished, because an answer that arrives while a model runs
names its writer. The order of A and B is drawn again for each prompt.

Scoreboard keeps the totals per model in one JSON file beside the state file. It is the only thing written to disk:
model names and counts, never a prompt or an answer.

Python standard library only.
"""
from __future__ import annotations

import json
import secrets
import threading
from pathlib import Path

import compare
import hardware
import state

MAX_PROMPTS = 5
MAX_CHARS = 500                 # characters as people count them in every script: code points, not bytes
MAX_TOKENS = 512
# Below this many votes the page says the result is not reliable yet. A rule of thumb: with 30 votes the 95% margin of
# a 50% win rate is still about 18 points (1.96 * sqrt(0.25 / 30)).
FEW_VOTES = 30
CHOICES = ("a", "b", "tie", "bad")
COUNTS = ("wins", "losses", "ties", "bad")


def board_path() -> Path:
    path = state.path()
    return path.with_name(path.name + ".votes.json")


def check_prompts(prompts) -> tuple:
    """-> (the prompts without spaces around them, "") or ([], why they are refused). Nothing is cut silently."""
    if not isinstance(prompts, list) or not 1 <= len(prompts) <= MAX_PROMPTS or not all(isinstance(p, str) for p in prompts):
        return [], f"Type 1 to {MAX_PROMPTS} prompts, one per line."
    prompts = [p.strip() for p in prompts]
    for n, p in enumerate(prompts, 1):
        if not p:
            return [], f"Prompt {n} is empty."
        if "\n" in p or "\r" in p:
            return [], f"Prompt {n} has more than one line."
        if len(p) > MAX_CHARS:
            return [], f"Prompt {n} has {len(p)} characters. The limit is {MAX_CHARS}."
    return prompts, ""


class Scoreboard:
    """Wins, losses, ties and "both are bad" per model. `path` is asked at every use, as state.path() is."""

    def __init__(self, path=board_path):
        self.path = path

    def _read(self) -> dict:
        """{model: counts}. ValueError when the file is damaged: a vote must not replace what a person could repair."""
        try:
            data = json.loads(self.path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (ValueError, RecursionError) as e:
            raise ValueError("it is not valid JSON") from e
        models = data.get("models") if isinstance(data, dict) and data.get("version") == 1 else None
        if not isinstance(models, dict) or not all(
                isinstance(row, dict) and all(type(row.get(k)) is int and row[k] >= 0 for k in COUNTS)
                for row in models.values()):
            raise ValueError("it has an unknown format")
        return models

    def status(self) -> dict:
        """Most wins first, then fewest losses, then by name."""
        try:
            models, error = self._read(), ""
        except (OSError, ValueError) as e:
            models, error = {}, f"The scoreboard file cannot be read ({self.path()}): {e}. Clear the scoreboard to start again."
        rows = []
        for name, row in models.items():
            votes = sum(row[k] for k in COUNTS)
            rows.append({"name": name, **{k: row[k] for k in COUNTS}, "votes": votes, "few": votes < FEW_VOTES})
        rows.sort(key=lambda r: (-r["wins"], r["losses"], r["name"]))
        return {"models": rows, "error": error, "few_votes": FEW_VOTES}

    def add(self, one: str, two: str, result: str) -> None:
        """Count one vote: `result` is the winner's name, "tie" or "bad". It raises when the vote could not be saved."""
        with state._file_lock(self.path()):
            models = self._read()
            for name in (one, two):
                row = models.setdefault(name, dict.fromkeys(COUNTS, 0))
                row["ties" if result == "tie" else "bad" if result == "bad" else "wins" if result == name else "losses"] += 1
            hardware.write_atomic(self.path(), json.dumps({"version": 1, "models": models}, indent=1) + "\n")

    def clear(self) -> None:
        with state._file_lock(self.path()):
            self.path().unlink(missing_ok=True)


class BlindTest:
    """One test: two models [(path, name)], 1 to 5 checked prompts. status() is safe to call at any time."""

    def __init__(self, models: list, prompts: list, find_server, board: Scoreboard, settings=None, system=None,
                 draw=lambda: secrets.choice((False, True))):
        if len(models) != 2:
            raise ValueError("A blind test needs two models.")
        self.id = secrets.token_hex(8)              # a vote names its test: a page left open cannot vote in the next one
        self.names = [name for _path, name in models]
        self.prompts, self.board = list(prompts), board
        self.flips = [bool(draw()) for _ in self.prompts]          # True: A is the second model
        self.votes = {}                             # prompt index -> choice
        self.lock = threading.Lock()
        self.comparison = compare.Comparison(models, find_server=find_server, prompts=[("", p) for p in self.prompts],
                                             settings=settings, system=system, max_tokens=MAX_TOKENS, strict=True)

    def start(self) -> dict:
        out = self.comparison.start()
        return {"error": out["error"]} if out.get("error") else self.status()

    def stop(self) -> dict:
        self.comparison.stop()
        return self.status()

    def running(self) -> bool:
        """Does this test still need the memory? Also while a stopped llama-server is ending."""
        return self.comparison.busy()

    def status(self) -> dict:
        with self.lock:
            return self._view()

    def _view(self) -> dict:
        run = self.comparison.status()
        out = {"state": run["state"], "id": self.id, "models": list(self.names), "max_tokens": MAX_TOKENS, "error": "",
               "log": [], "progress": None}
        if run["state"] == "done":
            out["prompts"] = [self._round(k, run["models"]) for k in range(len(self.prompts))]
            return out
        out["prompts"] = [{"text": p, "state": "waiting"} for p in self.prompts]
        if run["state"] == "running":
            out["progress"] = self._progress(run["models"])
        elif run["state"] == "failed":
            which = next((i for i, m in enumerate(run["models"]) if m["state"] == "failed"), 0)
            why = str(run["models"][which].get("error") or run.get("error") or "llama-server stopped")
            out.update(error=f"{self.names[which]}: {why}", log=list(run["models"][which].get("log") or []))
        return out

    def _progress(self, models: list) -> dict:
        i = next((i for i, m in enumerate(models) if m["state"] not in ("done", "failed")), len(models) - 1)
        step = "loading" if models[i]["state"] in ("waiting", "loading") else "asking"
        return {"model": i + 1, "of": len(models), "name": self.names[i], "step": step,
                "answered": len(models[i]["results"]), "total": len(self.prompts)}

    def _round(self, k: int, models: list) -> dict:
        """One prompt as the page may see it. Names and speeds only after the vote."""
        rows = [m["results"][k] if k < len(m["results"]) else {"error": "it did not answer."} for m in models]
        failed = [f"{name}: {why}" for name, row in zip(self.names, rows) if (why := self._why_failed(row))]
        if failed:                                  # no answer is shown, so naming the model gives nothing away
            return {"text": self.prompts[k], "state": "failed", "reason": " ".join(failed)}
        order = self._order(k)
        out = {"text": self.prompts[k], "state": "open",
               **{side: {"text": rows[i]["text"].strip(), "cut": rows[i]["cut"]} for side, i in order.items()}}
        if k in self.votes:
            out.update(state="voted", vote=self.votes[k], names={side: self.names[i] for side, i in order.items()},
                       speeds={side: rows[i]["tps"] for side, i in order.items()})
        return out

    def _order(self, k: int) -> dict:
        return {"a": 1, "b": 0} if self.flips[k] else {"a": 0, "b": 1}

    @staticmethod
    def _why_failed(row: dict) -> str:
        if row["error"]:
            return row["error"]
        if row["text"].strip():
            return ""
        if row["cut"]:
            return f"it used its {row['tokens'] or MAX_TOKENS} tokens and wrote no answer (it may think before it answers)."
        return "it gave an empty answer."

    def vote(self, body: dict) -> tuple:
        """-> (http status, body). The vote is saved first and revealed after: a vote that could not be saved is not
        counted and can be sent again."""
        k, choice = body.get("prompt"), body.get("vote")
        with self.lock:
            if body.get("id") != self.id:
                return 409, {"error": "This vote belongs to an earlier test. Reload the page."}
            view = self._view()
            if view["state"] != "done":
                return 409, {"error": "There are no answers to vote on."}
            if type(k) is not int or not 0 <= k < len(self.prompts) or not isinstance(choice, str) or choice not in CHOICES:
                return 400, {"error": "bad request"}
            if view["prompts"][k]["state"] == "voted":
                return 409, {"error": "You already voted on this prompt."}
            if view["prompts"][k]["state"] == "failed":
                return 409, {"error": "There is no vote on this prompt: a model did not answer."}
            result = self.names[self._order(k)[choice]] if choice in ("a", "b") else choice
            try:
                self.board.add(*self.names, result)
            except (OSError, ValueError) as e:
                return 500, {"error": f"The vote was not counted, because it could not be saved: {e}"}
            self.votes[k] = choice
            return 200, self._view()
