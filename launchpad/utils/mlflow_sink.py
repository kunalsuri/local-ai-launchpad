"""local-ai-launchpad: an optional sink that sends the Guard's traces to an MLflow server on this computer.

Off unless LP_MLFLOW_URL is set. MLflow's server takes OpenTelemetry (OTLP) traces as JSON at POST /v1/traces with an
`x-mlflow-experiment-id` header (mlflow/server/otel_api.py). Standard library only: http.client to 127.0.0.1.

What is sent, and only this:
  one span per reviewed model request: name gen_ai.<operation>, the operation, token counts (when the reply said
  them), the route (path without query), the Guard's verdict (ok, warn, alert) and how many findings, the model
  file's NAME (not its path), start and end time;
  one span per Guard warn or alert event: its severity and kind.
Never a request, a reply, a prompt, a tool call's arguments, a file path, audio or a transcript. The Guard's own
HMAC-chained log stays the record that shows tampering; MLflow is a view of it.

Nothing here blocks or raises into the Guard: spans wait in a bounded queue (the oldest is dropped when it is full and
the drops are counted), and a background thread sends them in batches. A failure is reported once per kind (and again
after a success) through `report`, and the batch is retried with a longer wait each time.
"""
from __future__ import annotations

import collections
import http.client
import json
import os
import re
import secrets
import threading
import time

CHUNK = 65536                 # rule 9: write in small chunks
MAX_QUEUE = 1000              # spans waiting to be sent; beyond this the oldest is dropped
BATCH = 100                   # most spans in one request (all or nothing on MLflow's side)
FLUSH_EVERY = 1.0             # seconds the thread waits for more spans before it sends what it has
TIMEOUT = 3                   # seconds for connecting, and for each read or write
BACKOFF_FIRST, BACKOFF_MAX = 1.0, 60.0
DEFAULT_EXPERIMENT = "0"
SERVICE = "local-ai-launchpad"
SCOPE = "local-ai-launchpad.guard"
SCHEME = "http://"
ADDRESS_RE = re.compile(r"(?i)(127\.0\.0\.1|localhost):([0-9]{1,5})/?")


def parse_url(url: str) -> tuple:
    """(port, "") for http://127.0.0.1:PORT or http://localhost:PORT; (0, why) for anything else (never a host
    outside this computer: the app's own code talks only to the hosts docs/guides/security.md lists)."""
    text = (url or "").strip()
    m = ADDRESS_RE.fullmatch(text[len(SCHEME):]) if text.lower().startswith(SCHEME) else None
    if not m or not 0 < int(m.group(2)) < 65536:
        return 0, (f"LP_MLFLOW_URL is {url!r}, which is not http://127.0.0.1:PORT or http://localhost:PORT. The launchpad "
                   "sends traces only to an MLflow server on this computer, so the MLflow sink stays off.")
    return int(m.group(2)), ""


def _attr(key: str, value) -> dict:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": str(value)}}


def _nanos(seconds: float) -> int:
    whole = int(seconds)
    return whole * 1_000_000_000 + round((seconds - whole) * 1e9)


def make_span(name: str, start: float, end: float, attributes: dict, error: bool = False) -> dict:
    """One OTLP span (its own trace). start and end are seconds since the epoch; None attributes are left out."""
    start_ns = _nanos(start)
    return {"traceId": secrets.token_hex(16), "spanId": secrets.token_hex(8), "name": name, "kind": 1,
            "startTimeUnixNano": str(start_ns), "endTimeUnixNano": str(max(start_ns, _nanos(end))),
            "attributes": [_attr(k, v) for k, v in attributes.items() if v is not None and v != ""],
            "status": {"code": 2 if error else 1}}


def verdict_of(findings: list) -> str:
    severities = {f.get("severity") for f in findings}
    return "alert" if "alert" in severities else "warn" if "warn" in severities else "ok"


def request_span(op: str, path: str, findings: list, tokens: tuple, started: float, ended: float, model_file: str = "") -> dict:
    """The span of one reviewed request (op: guard.operation_of(path)). Takes counts and names only: no body ever
    reaches this module."""
    verdict = verdict_of(findings)
    return make_span(f"gen_ai.{op or 'other'}", started, ended, {
        "gen_ai.operation.name": op, "gen_ai.usage.input_tokens": tokens[0], "gen_ai.usage.output_tokens": tokens[1],
        "http.route": (path or "").partition("?")[0], "launchpad.guard.verdict": verdict,
        "launchpad.guard.findings": len(findings), "launchpad.model.file": model_file}, error=verdict == "alert")


def event_span(event: dict) -> dict:
    """The span of one Guard warn or alert event: severity and kind only. Not its text, which can quote what the
    model wrote (and so a prompt or a secret in it)."""
    when = event.get("time") or time.time()
    return make_span(f"launchpad.guard.{event.get('kind', 'event')}", when, when, {
        "launchpad.guard.severity": event.get("severity"), "launchpad.guard.kind": event.get("kind")},
        error=event.get("severity") == "alert")


def body_of(spans: list) -> bytes:
    return json.dumps({"resourceSpans": [{
        "resource": {"attributes": [_attr("service.name", SERVICE)]},
        "scopeSpans": [{"scope": {"name": SCOPE}, "spans": spans}]}]}, separators=(",", ":")).encode("utf-8")


class Sink:
    """Queue spans and send them from a background thread. Every public method is safe to call from the Guard."""

    def __init__(self, port: int, experiment: str = DEFAULT_EXPERIMENT, report=None, flush_every: float = FLUSH_EVERY,
                 backoff: float = BACKOFF_FIRST, max_queue: int = MAX_QUEUE, batch: int = BATCH, start: bool = True):
        self.port, self.experiment = port, experiment or DEFAULT_EXPERIMENT
        self.report = report or (lambda kind, text: None)
        self.flush_every, self.backoff_first, self.batch = flush_every, backoff, batch
        self.queue = collections.deque()
        self.max_queue = max_queue
        self.dropped = self.sent = 0
        self.reported = set()
        self._pending = []
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="mlflow-sink", daemon=True)
        if start:
            self.thread.start()

    def submit(self, span: dict) -> None:
        try:
            with self.lock:
                if len(self.queue) >= self.max_queue:
                    self.queue.popleft()
                    self.dropped += 1
                self.queue.append(span)
            self.wake.set()
        except Exception:               # noqa: BLE001 - never raise into the Guard
            pass

    def submit_request(self, *args, **kwargs) -> None:
        try:
            self.submit(request_span(*args, **kwargs))
        except Exception:               # noqa: BLE001
            pass

    def submit_event(self, event: dict) -> None:
        try:
            self.submit(event_span(event))
        except Exception:               # noqa: BLE001
            pass

    def close(self, wait: float = 5.0) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(wait)

    def flush(self, wait: float = 5.0) -> bool:
        """For tests and shutdown: True once the queue is empty and nothing is being retried."""
        end = time.monotonic() + wait
        while time.monotonic() < end:
            with self.lock:
                if not self.queue and not self._pending:
                    return True
            time.sleep(0.01)
        return False

    def _take(self) -> list:
        with self.lock:
            return [self.queue.popleft() for _ in range(min(self.batch, len(self.queue)))]

    def _run(self) -> None:
        delay = 0.0
        while not self.stop.is_set():
            if delay:
                if self.stop.wait(delay):
                    break
            else:
                if not self.queue:
                    self.wake.wait(self.flush_every)
                    self.wake.clear()
                    if self.stop.is_set():
                        break
                    if not self.queue:
                        continue
                if len(self.queue) < self.batch:
                    self.stop.wait(self.flush_every)                 # let a burst gather into one batch
            if not self._pending:
                self._pending = self._take()
            if not self._pending:
                continue
            try:
                kind, text = self._send(self._pending)
            except Exception as e:      # noqa: BLE001
                kind, text = "error", f"The MLflow sink failed: {type(e).__name__}."
            if kind:
                delay = min(self.backoff_first if not delay else delay * 2, BACKOFF_MAX)
                self._fail(kind, text)
            else:
                self.sent += len(self._pending)
                self._pending, delay = [], 0.0
                self.reported.clear()

    def _fail(self, kind: str, text: str) -> None:
        if kind in self.reported:
            return
        self.reported.add(kind)
        try:
            self.report(kind, text + f" The spans wait and are sent again (up to {self.max_queue} are kept; the oldest "
                                     "are dropped past that). The Guard's own log is not affected.")
        except Exception:               # noqa: BLE001
            pass

    def _send(self, spans: list) -> tuple:
        """("", "") when MLflow took the batch, else (kind, words)."""
        body = body_of(spans)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=TIMEOUT)
        try:
            conn.putrequest("POST", "/v1/traces")
            for k, v in (("Content-Type", "application/json"), ("Content-Length", str(len(body))),
                         ("x-mlflow-experiment-id", self.experiment)):
                conn.putheader(k, v)
            conn.endheaders()
            for i in range(0, len(body), CHUNK):
                conn.send(body[i:i + CHUNK])
            reply = conn.getresponse()
            reply.read(65536)
            if reply.status >= 400:
                return "rejected", f"The MLflow server on port {self.port} answered {reply.status} to the traces."
            return "", ""
        except TimeoutError:
            return "timeout", f"The MLflow server on port {self.port} did not answer in {TIMEOUT} seconds."
        except (OSError, http.client.HTTPException) as e:
            return "unreachable", f"The MLflow server on port {self.port} could not be reached ({type(e).__name__})."
        finally:
            conn.close()


def from_environment(report, environ=None):
    """(Sink or None, refusal words). None when LP_MLFLOW_URL is unset or empty (no thread is started) or refused."""
    environ = os.environ if environ is None else environ
    url = (environ.get("LP_MLFLOW_URL") or "").strip()
    if not url:
        return None, ""
    port, why = parse_url(url)
    if why:
        return None, why
    return Sink(port, (environ.get("LP_MLFLOW_EXPERIMENT") or DEFAULT_EXPERIMENT).strip() or DEFAULT_EXPERIMENT,
                report=report), ""
