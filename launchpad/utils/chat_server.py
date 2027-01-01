"""local-ai-launchpad: "Start the Model" on the setup page. Runs llama-server for one model and reports on it.

The command is the one the serve scripts run (utils/serve.py):
    llama-server -m MODEL --port PORT [EXTRA_ARGS split on whitespace]
with PORT (default 8080) and EXTRA_ARGS read from the page server's environment when the command is built.

Rules this file keeps:
  - it only ever stops the one process it started itself (no "stop every llama-server", unlike KILL_EXISTING)
  - stopping works the same on Windows, macOS and Linux: Popen.terminate(), then Popen.kill() if it does not exit
    (TerminateProcess on Windows; no POSIX signals are named here)
  - a busy port is never taken over: it says what is using it (and where it looked) and offers the next free port
  - no command is shown or run unless llama-server was found
  - llama-server gets a password of its own every run (--api-key, only if its --help lists it); it is never shown,
    and the guard's address (guard.AuditProxy) sends it upstream, so a web page or program that finds llama-server's
    own port cannot skip the guard. A "Start the Model" run does not use --path, so no page needs that port without it.
  - when --help lists --api-key-file the password goes there instead of on the command line (which every local user
    can read in the process list): a file only its owner can read, anonymous on Linux, removed when
    llama-server becomes ready or exits, or if startup fails

Python standard library only. Its only file is that password file; the server's output is kept in memory (the last
lines).
"""
from __future__ import annotations

import collections
import functools
import http.client
import json
import os
import platform
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

DEFAULT_PORT = 8080
LOG_LINES = 200
NO_FLAGS_RETRY_S = 30       # seconds before a llama-server whose --help listed no flags is asked again
RETRY_WAIT_S = 2            # seconds the caller that starts such a retry waits for it: a --help that works needs less
NOT_FOUND = ("llama-server was not found (looked in LLAMA_SERVER, your PATH, this project's bin folder and "
             "~/llama.cpp/build/bin), so a chat cannot be started yet.")
# llama.cpp's load log says how many layers went to the GPU. The wording is reconstructed, not checked against a live
# build (tests/fixtures/llama_load_log_reconstructed.json), so only "offloaded 0/N layers" counts as a miss.
NO_GPU_LOG = re.compile(r"\boffloaded 0/\d+ layers\b")
GPU_NOTE = "llama.cpp did not use your graphics card for this model."
# llama-server's error lines: "0.00.081.718 E gguf_init_from_reader: ..." (llama.cpp's log level E), or, in builds
# without the level marker, a diagnostic at the start of a line or after a component name.
# A mention such as "error count = 0" is not a cause.
ERROR_LEVEL = re.compile(r"^\s*[\d.]+\s+E\s+(.*\S)")
ERROR_MESSAGE = re.compile(r"(?:^|:)\s*(?:error\s*:|error\s+(?:loading|opening|parsing|reading)\b|failed to\b)", re.I)


def first_error(lines) -> str:
    """The first line of llama-server's output that says why it stopped (timestamp and level left out), or ""."""
    lines = list(lines)
    for line in lines:
        m = ERROR_LEVEL.match(line)
        if m:
            return m.group(1)[:300]
    return next((line.strip()[:300] for line in lines if ERROR_MESSAGE.search(line)), "")
NGL_FLAGS = ("-ngl", "--gpu-layers", "--n-gpu-layers")
DEVICE_FLAGS = ("-dev", "--device")                 # "--device none": no device at all


# --- Ports ---------------------------------------------------------------------------------------
class _BindProbe(HTTPServer):
    allow_reuse_address = False
    STRICT = False

    def server_bind(self):
        # Windows: SO_REUSEADDR would let us bind a port another program is listening on, so never set it there.
        # Elsewhere set it as llama-server's HTTP library does, so a port in TIME_WAIT is not reported as busy.
        # It is a property of the real socket layer, so sys.platform decides, not platform.system() (which a test
        # persona fakes). Decided here, not at import, so a test can pin it.
        self.allow_reuse_address = not self.STRICT and sys.platform != "win32"
        # HTTPServer.server_bind also looks up the host name (socket.getfqdn), which can take seconds on macOS and
        # is done for every port tried. Binding is all this probe needs: call socketserver.TCPServer.server_bind.
        super(HTTPServer, self).server_bind()


def port_in_use(port: int) -> bool:
    """Is something listening on 127.0.0.1:port, or would llama-server fail to bind it?"""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
    try:
        conn.connect()
        return True
    except OSError:
        pass
    finally:
        conn.close()
    try:
        probe = _BindProbe(("127.0.0.1", port), BaseHTTPRequestHandler)
    except OSError:
        return True
    probe.server_close()
    return False


class _StrictProbe(_BindProbe):
    STRICT = True                   # binds as engine_server.LocalServer does: a port in TIME_WAIT is busy on macOS too


def held_for_a_strict_bind(port: int) -> bool:
    """Would a server that binds without SO_REUSEADDR (an engine, engine_server.LocalServer) fail on 127.0.0.1:port?
    port_in_use() binds as llama-server does, with reuse, so on macOS it calls a port in TIME_WAIT free (seen on the
    macOS CI runner: the OCR engine then failed with "Address already in use")."""
    try:
        probe = _StrictProbe(("127.0.0.1", port), BaseHTTPRequestHandler)
    except OSError:
        return True
    probe.server_close()
    return False


# --- Handing a bound port to our own engines: nothing can take it between the choice and the child's use of it ---
LISTEN_ASK = "[launchpad] listen-socket wanted by process "      # engine_server.ASK: the child's line on Windows
_WIN_SOL_SOCKET, _WIN_SO_EXCLUSIVEADDRUSE = 0xFFFF, -5          # winsock2.h (-5 is ~SO_REUSEADDR)


class _HeldPort(_StrictProbe):
    """Binds and does not listen: the port is this process's until the child that gets the socket listens on it."""

    def server_bind(self):
        if sys.platform == "win32":             # else a program that sets SO_REUSEADDR could bind it too
            self.socket.setsockopt(_WIN_SOL_SOCKET, _WIN_SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def server_activate(self):
        pass


def hold_port(first: int, tries: int) -> tuple:
    """-> (port, its bound socket) for the first free port from `first`, or (0, None). The caller closes the socket."""
    for port in range(first, min(first + tries, 65536)):
        if port_in_use(port):
            continue
        try:
            return port, _HeldPort(("127.0.0.1", port), BaseHTTPRequestHandler).socket
        except OSError:
            continue                            # taken since the check, or in TIME_WAIT (a strict bind)
    return 0, None


def handover(sock) -> tuple:
    """-> (what --listen-socket gets, the Popen arguments that go with it) to give a held socket to a child.
    POSIX: the child inherits it. Windows: the child asks on its output and gets it on stdin (give_socket)."""
    if sys.platform == "win32":
        return "stdin", {"stdin": subprocess.PIPE}
    return f"fd:{sock.fileno()}", {"stdin": subprocess.DEVNULL, "pass_fds": (sock.fileno(),)}


def give_socket(proc, sock, asked: str) -> str:
    """Windows: share sock with the process that asked (a venv's python.exe starts the interpreter as its own child,
    so that is not proc.pid), through proc's stdin, then close both. -> "" or why it failed."""
    try:
        proc.stdin.buffer.write(sock.share(int(asked[len(LISTEN_ASK):])))
        return ""
    except (OSError, ValueError) as e:
        return f"[launchpad] The port could not be handed to the engine: {e}"
    finally:
        try:
            proc.stdin.close()                  # the child reads to the end
        except OSError:
            pass
        sock.close()


def next_free_port(port: int) -> int:
    for p in range(port + 1, min(port + 101, 65536)):
        if not port_in_use(p):
            return p
    return 0


def free_port() -> int:
    """A port nothing holds right now on 127.0.0.1, chosen by the OS (the private port guard_run.py gives llama-server)."""
    probe = _BindProbe(("127.0.0.1", 0), BaseHTTPRequestHandler)
    try:
        return probe.server_address[1]
    finally:
        probe.server_close()


KEYS = {}          # port -> the --api-key of the llama-server this process started there (see ChatServer.start)
MASK = "HIDDEN"


def auth_headers(port: int) -> dict:
    """The Authorization header for the llama-server this process started on port (none when it has no key)."""
    key = KEYS.get(port)
    return {"Authorization": f"Bearer {key}"} if key else {}


def http_get(port: int, path: str, timeout: float = 1.0, auth: bool = True):
    """GET http://127.0.0.1:port/path, directly (never through a proxy) -> (status, headers, body) or None.
    The body is read up to 64 KB. auth=False: never send the key of a llama-server this process started there (the
    guard's trace export talks to a program that must not get it)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", path, headers=auth_headers(port) if auth else {})
        r = conn.getresponse()
        return r.status, r, r.read(65536)
    except (OSError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def http_post_json(port: int, path: str, body: dict, timeout: float = 600.0, headers: dict | None = None,
                   limit: int | None = None, auth: bool = True):
    """POST JSON to http://127.0.0.1:port/path, directly (never through a proxy) -> (status, parsed JSON or None),
    or None when nothing answered (or not within `timeout`). headers: more request headers (the guard's trace export
    names MLflow's experiment in one). limit: read at most this many bytes of the answer (the rest is not read; a cut
    answer parses as None). auth=False: never send the key of a llama-server this process started on that port."""
    data = json.dumps(body).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("POST", path, body=data,
                     headers={**(headers or {}), "Content-Type": "application/json",
                              **(auth_headers(port) if auth else {})})
        r = conn.getresponse()
        raw = r.read() if limit is None else r.read(limit)
        try:
            return r.status, json.loads(raw)
        except (ValueError, RecursionError):
            return r.status, None
    except (OSError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def output_modalities(body):
    """GET /v1/models (parsed) -> the model's `architecture.output_modalities` as a list of strings, or None when the
    server does not say (an older build has no `architecture`: the caller keeps the old behaviour). Values it does not
    know are kept, and non-strings dropped: llama.cpp's README says to check membership and tolerate new values."""
    data = body.get("data") if isinstance(body, dict) else None
    entry = data[0] if isinstance(data, list) and data else None
    arch = entry.get("architecture") if isinstance(entry, dict) else None
    mods = arch.get("output_modalities") if isinstance(arch, dict) else None
    return [m for m in mods if isinstance(m, str)] if isinstance(mods, list) else None


def is_decision_only(mods) -> bool:
    """A native decision model that cannot write text: it is answered at /v1/systemone and has no chat."""
    return bool(mods) and "decisions" in mods and "text" not in mods


def is_speech_only(mods) -> bool:
    """A model that makes speech and cannot write text or decide: it has no chat."""
    return bool(mods) and "audio" in mods and "text" not in mods and "decisions" not in mods


def http_probe(port: int) -> tuple:
    """What answers HTTP on the port? -> (description or "", what was checked, for the log)."""
    where = f"HTTP on 127.0.0.1:{port}"
    props = http_get(port, "/props")
    if props is None:
        return "", f"{where}: no answer over HTTP"
    if props[0] == 200:
        try:
            model = json.loads(props[2]).get("model_path") or ""
        except (ValueError, AttributeError, RecursionError):
            model = ""
        if model:
            name = re.split(r"[\\/]", model)[-1]
            return f"another llama-server (model {name})", f"{where}: a llama-server answered /props"
    server = props[1].getheader("Server") or ""
    if server:
        return f"a web server that calls itself {server}", f"{where}: answered, Server header {server!r}"
    return "a program that answers HTTP", f"{where}: answered, but did not say what it is"


def _lsof(port, which, run):
    exe = which("lsof")
    if not exe:
        return "", "lsof: not found"
    out = run([exe, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpc"])
    pid = re.search(r"(?m)^p(\d+)$", out)
    cmd = re.search(r"(?m)^c(.+)$", out)
    if pid and cmd:
        return f"{cmd.group(1).strip()} (process {pid.group(1)})", f"lsof: process {pid.group(1)} listens on {port}"
    return "", f"lsof: no listener on {port} that this user can see"


def _ss(port, which, run):
    exe = which("ss")
    if not exe:
        return "", "ss: not found"
    out = run([exe, "-ltnpH", f"sport = :{port}"])
    m = re.search(r'users:\(\("([^"]+)",pid=(\d+)', out)
    if m:
        return f"{m.group(1)} (process {m.group(2)})", f"ss: process {m.group(2)} listens on {port}"
    return "", f"ss: no listener on {port} that this user can see"


def _netstat(port, which, run):
    exe = which("netstat")
    if not exe:
        return "", "netstat: not found"
    pid = ""
    for line in run([exe, "-ano", "-p", "TCP"]).splitlines():
        cols = line.split()
        if len(cols) >= 5 and cols[0].upper() == "TCP" and cols[1].endswith(f":{port}") and cols[3].upper() == "LISTENING":
            pid = cols[4]
            break
    if not pid:
        return "", f"netstat: no listener on {port}"
    tasklist = which("tasklist")
    if not tasklist:
        return f"process {pid}", f"netstat: process {pid} listens on {port}; tasklist: not found"
    m = re.match(r'\s*"([^"]+)"', run([tasklist, "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]))
    name = m.group(1) if m else ""
    return (f"{name} (process {pid})" if name else f"process {pid}"), f"netstat: process {pid} listens on {port}"


# --- What llama-server may be told to do -----------------------------------------------------------------
# It always listens on this computer only. EXTRA_ARGS are the user's own flags and come last (so they win), which
# is why the two kinds of flag that would undo the guard rails are refused there, with the reason, never dropped:
#   - a --host other than this computer: anyone on the same network could use the model (llama-server has no
#     password unless --api-key is given). LP_ALLOW_LAN=1 allows it on purpose.
#   - flags that make llama-server fetch a model by itself (-hf..., --model-url, --docker-repo): no SHA-256 check,
#     no record on the setup page, and a network connection from the process the guard expects to stay offline.
HOST = "127.0.0.1"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
DOWNLOAD_FLAG = re.compile(r"^(-hf.*|--hf-.*|-mu|--model-url|-mmu|--mmproj-url|-dr|--docker-repo"
                           r"|--(embd-gemma|fim-qwen-.*|gpt-oss-.*|vision-gemma-.*)-(default|spec))$")
# (any -hf..., any --hf-..., and any preset name, so a model size llama.cpp adds later is refused too)

# EXTRA_ARGS is an allowlist: a flag that is not here is refused (LP_ALLOW_ANY_ARGS=1 turns that off; the download
# refusal and the --host rule stay). Read from the real flags of llama-server b12810 (tests/fixtures/
# llama_server_help_b12810.txt): threads and CPU placement, context and batch sizes, GPU and memory, KV cache, RoPE,
# sampling, speculative decoding, chat template, reasoning, parallel slots, logging. Left out on purpose: anything
# that fetches from the network or takes a URL, opens a proxy, tools or MCP, changes the address, port, path, API
# prefix, API key, CORS or SSL, serves or writes files (--path, --media-path, --log-file, --slot-save-path, lookup
# caches), picks another model (-m, the router flags) or runs a program (--video-ffmpeg-dir). This is the one copy:
# serve.py asks for its verdict with `model_setup.py --check-extra-args`.
ALLOWED_FLAGS = frozenset("""
-t --threads -tb --threads-batch -C --cpu-mask -Cr --cpu-range --cpu-strict --prio --poll -Cb --cpu-mask-batch
-Crb --cpu-range-batch --cpu-strict-batch --prio-batch --poll-batch
-c --ctx-size -n --predict --n-predict -b --batch-size -ub --ubatch-size --keep --swa-full -fa --flash-attn
--perf --no-perf -e --escape --no-escape
--rope-scaling --rope-scale --rope-freq-base --rope-freq-scale --yarn-orig-ctx --yarn-ext-factor
--yarn-attn-factor --yarn-beta-slow --yarn-beta-fast
-kvo --kv-offload -nkvo --no-kv-offload --repack -nr --no-repack --no-host -ctk --cache-type-k -ctv --cache-type-v
-lm --load-mode -lzm --lazy-mode --mmap --no-mmap --mlock --numa -dev --device
-ot --override-tensor -cmoe --cpu-moe -ncmoe --n-cpu-moe --moe-cache-mib --moe-cache-cpu-share -ncffn --n-cpu-ffn
-ngl --gpu-layers --n-gpu-layers -sm --split-mode -ts --tensor-split -mg --main-gpu
-fit --fit -fitt --fit-target -fitc --fit-ctx --check-tensors --override-kv --op-offload --no-op-offload
--lora --lora-scaled --lora-init-without-apply
--control-vector --control-vector-scaled --control-vector-layer-range
--log-disable --log-colors --log-jsonl --no-log-jsonl -v --verbose --log-verbose -lv --verbosity --log-verbosity
--log-prefix --no-log-prefix --log-timestamps --no-log-timestamps --offline
--spec-draft-type-k -ctkd --cache-type-k-draft --spec-draft-type-v -ctvd --cache-type-v-draft
--samplers -s --seed --sampler-seq --sampling-seq --ignore-eos --temp --temperature --top-k --top-p --min-p
--top-nsigma --top-n-sigma --xtc-probability --xtc-threshold --typical --typical-p --repeat-last-n
--repeat-penalty --presence-penalty --frequency-penalty --dry-multiplier --dry-base --dry-allowed-length
--dry-penalty-last-n --dry-sequence-breaker --adaptive-target --adaptive-decay --dynatemp-range --dynatemp-exp
--mirostat --mirostat-lr --mirostat-ent -l --logit-bias --grammar --grammar-file -j --json-schema -jf
--json-schema-file -bs --backend-sampling --defrag-thold
--spec-draft-threads -td --threads-draft --spec-draft-threads-batch -tbd --threads-batch-draft
--spec-draft-cpu-mask -Cd --cpu-mask-draft --spec-draft-cpu-range -Crd --cpu-range-draft
--spec-draft-cpu-strict --cpu-strict-draft --spec-draft-prio --prio-draft --spec-draft-poll --poll-draft
--spec-draft-cpu-mask-batch -Cbd --cpu-mask-batch-draft --spec-draft-cpu-strict-batch --cpu-strict-batch-draft
--spec-draft-prio-batch --prio-batch-draft --spec-draft-poll-batch --poll-batch-draft
--spec-draft-override-tensor -otd --override-tensor-draft --spec-draft-cpu-moe -cmoed --cpu-moe-draft
--spec-draft-n-cpu-moe --spec-draft-ncmoe -ncmoed --n-cpu-moe-draft --spec-draft-n-max --spec-draft-n-min
--spec-draft-n-ubatch --spec-synth-len --spec-synth-rates --spec-draft-p-split --draft-p-split --spec-draft-p-min
--draft-p-min --spec-draft-backend-sampling --no-spec-draft-backend-sampling --spec-draft-sampling
--spec-draft-device -devd --device-draft --spec-draft-ngl -ngld --gpu-layers-draft --n-gpu-layers-draft
--spec-draft-model -md --model-draft --spec-type
--spec-ngram-mod-n-min --spec-ngram-mod-n-max --spec-ngram-mod-n-match
--spec-ngram-simple-size-n --spec-ngram-simple-size-m --spec-ngram-simple-min-hits
--spec-ngram-map-k-size-n --spec-ngram-map-k-size-m --spec-ngram-map-k-min-hits
--spec-ngram-map-k4v-size-n --spec-ngram-map-k4v-size-m --spec-ngram-map-k4v-min-hits
--kv-unified-per-slot -ctxcp --ctx-checkpoints --swa-checkpoints -cms --checkpoint-min-step -cram --cache-ram
-kvu --kv-unified -no-kvu --no-kv-unified --cache-idle-slots --no-cache-idle-slots
--context-shift --no-context-shift -r --reverse-prompt -sp --special --warmup --no-warmup --spm-infill --pooling
-np --parallel -cb --cont-batching -nocb --no-cont-batching
-mm --mmproj --mmproj-auto --no-mmproj --no-mmproj-auto --mmproj-offload --no-mmproj-offload -mmdev
--mmproj-device --image-min-tokens --image-max-tokens --mtmd-batch-max-tokens --video-fps
--video-timestamp-interval -a --alias --tags --embd-normalize --host
--ui --webui --no-ui --no-webui --embedding --embeddings --rerank --reranking --chat-template-kwargs
-to --timeout --sse-ping-interval --threads-http --cache-prompt --no-cache-prompt --cache-reuse --metrics
--slots --no-slots -sps --slot-prompt-similarity --sleep-idle-seconds --tts-lang --tts-voice
--jinja --no-jinja --reasoning-format -rea --reasoning --reasoning-effort --reasoning-budget
--reasoning-budget-message --reasoning-preserve --no-reasoning-preserve --chat-template --chat-template-file
--skip-chat-parsing --no-skip-chat-parsing --prefill-assistant --no-prefill-assistant
""".split())
NUMBER = re.compile(r"^-[0-9.]")                      # "-1" after a flag is its value, not another flag


def powershell_line(argv: list) -> str:
    """A command as a person pastes it into PowerShell (Windows): a word that is not plain (letters, digits, . _ - / \\ :
    = +) is single-quoted, its quotes doubled (the straight one and the four typographic ones PowerShell also ends a
    string at), so $(...), ; and backticks in a file name stay text; a quoted program is started with &. cmd's quoting
    (subprocess.list2cmdline) quotes only spaces, and PowerShell expands $(...) inside double quotes."""
    def word(text: str) -> str:
        text = str(text)
        if text and all(c.isascii() and (c.isalnum() or c in "._-/\\:=+") for c in text):
            return text
        for q in ("'", chr(0x2018), chr(0x2019), chr(0x201A), chr(0x201B)):
            text = text.replace(q, q + q)
        return "'" + text + "'"
    words = [word(a) for a in argv]
    if words and words[0].startswith("'"):
        words[0] = "& " + words[0]
    return " ".join(words)


def _start_process(argv, env):
    """On Linux, keep the creating thread alive even when the HTTP request thread ends."""
    def start(args, **extra):
        return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env=env, text=True, encoding="utf-8", errors="replace", **extra)

    if sys.platform != "linux":
        return start(argv)
    helper = Path(__file__).resolve().parents[1] / "scripts" / "lib" / "linux_parent.py"
    ready = threading.Event()
    result = []

    def own():
        try:
            read_fd, write_fd = os.pipe()
            try:
                try:
                    args = [sys.executable, "-I", "-S", str(helper), str(os.getpid()), str(write_fd), *argv]
                    proc = start(args, pass_fds=(write_fd,))
                finally:
                    os.close(write_fd)
                try:
                    status = _launch_status(read_fd)
                except OSError:
                    proc.kill()
                    proc.wait()
                    proc.stdout.close()
                    raise
            finally:
                os.close(read_fd)
            if status != b"ready":
                proc.wait()
                proc.stdout.close()
                reason = status.removeprefix(b"ready").decode("utf-8", "replace") or "launcher unavailable"
                raise OSError(f"Linux parent protection or server startup failed: {reason}")
            result.append(proc)
        except Exception as exc:
            result.append(exc)
            return
        finally:
            ready.set()
        proc.wait()

    threading.Thread(target=own, daemon=True).start()
    ready.wait()
    if isinstance(result[0], Exception):
        raise result[0]
    return result[0]


def _launch_status(fd):
    """The helper's close-on-exec pipe closes before the server loads a model."""
    deadline = time.monotonic() + 15
    os.set_blocking(fd, False)
    status = b""
    while time.monotonic() < deadline:
        try:
            chunk = os.read(fd, 2048)
        except BlockingIOError:
            time.sleep(0.01)
            continue
        if not chunk:
            return status
        status += chunk
    raise TimeoutError("The Linux launcher did not finish starting the server within 15 seconds.")


def child_env(environ) -> tuple:
    """-> (the environment llama-server is started with, the names left out of it). llama-server reads LLAMA_ARG_<FLAG>
    (and LLAMA_API_KEY) as if the flag were given, so an inherited one would get past unsafe_extra and key_refusal:
    LLAMA_ARG_TOOLS, LLAMA_ARG_HF_REPO, LLAMA_ARG_CHAT_TEMPLATE_FILE. They are left out; EXTRA_ARGS is the way in."""
    dropped = sorted(k for k in environ if k.upper().startswith("LLAMA_ARG_") or k.upper() == "LLAMA_API_KEY")
    return {k: v for k, v in environ.items() if k not in dropped}, dropped


def unsafe_extra(extra: list, environ) -> str:
    """-> why these extra llama-server flags are refused, or "" when they are fine."""
    allow_lan = str(environ.get("LP_ALLOW_LAN") or "") == "1"
    allow_any = str(environ.get("LP_ALLOW_ANY_ARGS") or "") == "1"
    for i, arg in enumerate(extra):
        flag, eq, value = arg.partition("=")
        flag = "--" + flag[2:].replace("_", "-") if flag.startswith("--") else flag    # llama.cpp reads _ as -
        if DOWNLOAD_FLAG.match(flag):
            return (f"EXTRA_ARGS contains {flag}, which makes llama-server download a model by itself (no SHA-256 "
                    "check, and a network connection the guard treats as an alert). Download models with the setup "
                    "page instead, then start them from there.")
        if flag == "--host" and not allow_lan:
            value = value if eq else (extra[i + 1] if i + 1 < len(extra) else "")
            if value not in LOOPBACK_HOSTS:
                return (f"EXTRA_ARGS asks llama-server to listen on {value or '(nothing given)'}, which lets other "
                        "computers on your network use the model, with no password. Remove --host from EXTRA_ARGS, "
                        "or set LP_ALLOW_LAN=1 if you really want that.")
        if flag.startswith("-") and not NUMBER.match(flag) and flag not in ALLOWED_FLAGS and not allow_any:
            return (f"EXTRA_ARGS contains {flag}, which is not on the list of llama-server flags this launcher passes "
                    "on (speed, memory, sampling, context, chat template and similar settings). Flags that fetch "
                    "files, open a proxy or tools, or change what llama-server serves or listens on are left out. "
                    "Remove it, or set LP_ALLOW_ANY_ARGS=1 to pass any flag (downloads and a network --host stay "
                    "refused).")
    return ""


def key_refusal(args: list) -> str:
    """-> why these flags may not be used when the launcher gives llama-server its own --api-key, or "". A user
    --api-key / --api-key-file would override the launcher's and the guard would get 401, even with LP_ALLOW_ANY_ARGS=1.
    The text names the flag, never its value."""
    for arg in args:
        flag = arg.partition("=")[0].replace("_", "-")
        if flag in ("--api-key", "--api-key-file"):
            return (f"EXTRA_ARGS contains {flag}, but the launcher manages llama-server's password itself "
                    "(a fresh one every run, used by the guarded address). Remove it from EXTRA_ARGS.")
    return ""


def hide_key(argv: list) -> list:
    """argv with the value of --api-key replaced by MASK: the key is never shown."""
    return [MASK if i and argv[i - 1] == "--api-key" else ("--api-key=" + MASK if a.startswith("--api-key=") else a)
            for i, a in enumerate(argv)]


_KeyFile = collections.namedtuple("_KeyFile", "path handle", defaults=(None,))


def _write_key_file(key: str) -> _KeyFile:
    """Keep the secret off the command line. On Linux the launcher alone holds an anonymous file open.
    The server opens it through procfs at startup. Even a forced launcher exit drops the handle."""
    if sys.platform == "linux":
        handle = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        try:
            path = f"/proc/{os.getpid()}/fd/{handle.fileno()}"
            if not os.path.samefile(path, handle.fileno()) or not os.access(path, os.R_OK):
                raise OSError("Cannot read the private key file through /proc")
            handle.write(key + "\n")
            handle.flush()
            return _KeyFile(path, handle)
        except BaseException:
            handle.close()
            raise

    folder = tempfile.mkdtemp(prefix="lp-key-")
    path = os.path.join(folder, "api-key")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(key + "\n")
    except OSError:
        _remove_key_file(_KeyFile(path))
        raise
    return _KeyFile(path)


def _remove_key_file(key_file) -> bool:
    """Return whether the key and private folder are gone. Retry a failed removal at shutdown."""
    if not key_file:
        return True
    if key_file.handle is not None:
        # Closing the file object twice is safe even if another run has reused its descriptor number.
        try:
            key_file.handle.close()
        except OSError:
            # A close can report an error after releasing the file. Retry only a still-open handle.
            return key_file.handle.closed
        return True
    path = key_file.path
    for remove, target in ((os.remove, path), (os.rmdir, os.path.dirname(path))):
        try:
            remove(target)
        except FileNotFoundError:
            pass
        except OSError:
            return False
    return True


def who_uses(port: int, system: str, which, run) -> tuple:
    """-> (what is using the port, or "" if nothing could tell; every place looked, hit or miss)."""
    http_desc, looked_http = http_probe(port)
    looked = [looked_http]
    finders = [_netstat] if system == "Windows" else [_lsof] + ([_ss] if system == "Linux" else [])
    proc_desc = ""
    for find in finders:
        proc_desc, note = find(port, which, run)
        looked.append(note)
        if proc_desc:
            break
    return ", ".join(d for d in (proc_desc, http_desc) if d), looked


# --- Settings: plain-language presets that map to real llama-server flags --------------------------------
# A preset is only offered when this llama-server lists every flag it needs in its --help (rule 3). Tokens are
# about 3/4 of an English word, so 4096 tokens hold roughly 3,000 words.
PRESETS = {
    "auto": {"label": "Let llama.cpp decide", "ctx": 0,
             "text": "llama.cpp picks the context length and how much goes on the graphics card."},
    "short": {"label": "Short chats", "ctx": 4096,
              "text": "Remembers about 3,000 words of the conversation. Uses the least memory."},
    "long": {"label": "Long documents", "ctx": 32768, "type_k": "q8_0",
             "text": "Remembers about 24,000 words, so you can paste long documents. Uses much more memory; "
                     "part of it is stored at 8 bits to save space."},
    "fast": {"label": "Fastest replies", "ctx": 2048, "gpu": True,
             "text": "A short memory, and every layer of the model on the graphics card."},
}
PRESET_ORDER = ("short", "long", "fast", "auto")
FLAG_FOR = {"-c": "--ctx-size", "-ctk": "--cache-type-k", "-ngl": "--n-gpu-layers"}
CTX_MIN, CTX_MAX = 256, 1048576

# Extras that combine with any preset above (they do not change the context, so they are not presets):
#   spec:  n-gram speculative decoding. The server guesses the next tokens by looking for the same words earlier in
#          the conversation, and checks them in one go. No second model needed. It only helps when the reply copies
#          the input (rewriting, explaining or editing code, summaries that quote); it does little for open chat.
#          n-min / n-max / n-match are left at llama.cpp's own defaults. (--draft, --draft-max and --draft-min were
#          removed from llama.cpp; they are never passed.)
#   think: how long a model that thinks may think before it answers, as a token budget. "default" passes nothing
#          (llama.cpp's own default is unrestricted). Only models that think are affected.
SPEC_ARGS = ["--spec-type", "ngram-mod"]
THINK_ARGS = {"default": [], "short": ["--reasoning-budget", "1024"], "off": ["--reasoning-budget", "0"]}
THINK_ORDER = ("default", "short", "off")
# What the setup page says about them. Plain claims only: no speed-up figure, because none was measured here (the
# speed test runs llama-bench on a synthetic prompt and passes no llama-server flags, so it cannot show this).
EXTRAS_INFO = {
    "spec": {"label": "Faster replies when the answer repeats the input",
             "text": "Helps when the reply copies from what you gave the model: rewriting a text, explaining or "
                     "editing code, summaries that quote it. It does little for open conversation. It needs no "
                     "second model. How much it helps depends on what you ask, and this page does not measure it: "
                     "try it on your own task."},
    "think": {"label": "Thinking models: think less, answer sooner",
              "text": "Only for models that think before they answer (other models ignore it). A limit makes the "
                      "model stop thinking sooner, so the answer comes sooner, but it can be less careful on hard "
                      "questions.",
              "options": {"default": ("Let the model decide", "No limit is set."),
                          "short": ("Think briefly", "At most about 1,000 tokens (roughly 750 words) of thinking."),
                          "off": ("Skip thinking", "The model answers straight away.")}},
}


VALUED_FLAGS = ("--cache-type-k",)                  # flags whose "allowed values:" list is recorded as "--flag=value"


def server_flags(help_text: str) -> set:
    """The long flags a llama-server --help lists. Only the flag column is read (the leading parts of a line, split
    on wide gaps, that start with a dash: "-m,    --model FNAME      model path"), so a flag named in another
    flag's description does not count, nor does one that starts a wrapped (indented) description line. A flag that
    takes one of a listed set of values ("--spec-type none,ngram-mod, ...") also adds one "--spec-type=ngram-mod"
    entry per value, so "does this build know that value" is the same membership check as "does it know that flag".
    VALUED_FLAGS do the same from the "allowed values: f32, f16, q8_0, ..." list a recent build prints in the
    description (indented lines, wrapped at 70 columns); an older build lists none, and then only the flag is there."""
    flags, entry, text = set(), set(), []

    def take_values():
        found = re.search(r"allowed values:\s*(.*?)\s*(?:\(default|\(env:|$)", " ".join(text))
        for f in entry & set(VALUED_FLAGS) if found else ():
            flags.update(f"{f}={v.strip()}" for v in found.group(1).split(",") if v.strip())

    for line in (help_text or "").splitlines():
        if line[:1].isspace():                          # a continuation line of the current flag's description
            text.append(line.strip())
            continue
        take_values()
        entry, text = set(), []
        parts = re.split(r"\s{2,}", line.strip())
        for i, part in enumerate(parts):
            if not part.startswith("-"):
                text = parts[i:]
                break
            entry.update(re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", part))
        flags |= entry
        m = re.match(r"--spec-type\s+(\S+)", line)
        if m:                                   # the values are the first word after the flag, with or without a
            flags.update(f"--spec-type={v}" for v in m.group(1).split(",") if v)    # description on the same line
    take_values()
    return flags


def flag_values(flags: set, flag: str) -> set:
    """The values this llama-server lists for flag (see server_flags); empty when its --help lists none."""
    return {f.split("=", 1)[1] for f in flags if f.startswith(flag + "=")}


def spec_why(flags: set) -> str:
    if "--spec-type" not in flags:
        return "This llama-server does not list --spec-type in its --help (it may be an old build)."
    if "--spec-type=ngram-mod" not in flags:
        listed = sorted(f.split("=", 1)[1] for f in flags if f.startswith("--spec-type="))
        return ("This llama-server lists --spec-type but not its ngram-mod value (it lists: "
                + (", ".join(listed) or "none") + "); it may be an old build.")
    return ""


def think_why(flags: set, think: str) -> str:
    if think not in THINK_ARGS:
        return f"Unknown thinking setting {think!r}."
    if THINK_ARGS[think] and "--reasoning-budget" not in flags:
        return "This llama-server does not list --reasoning-budget in its --help (it may be an old build)."
    return ""


def extras_unavailable(flags: set) -> dict:
    """-> {"spec": why, "think": why}: "" when this llama-server can run the extra (the thinking limit is judged on
    "short", which needs the same flag as "off")."""
    return {"spec": spec_why(flags), "think": think_why(flags, "short")}


def usable_extras(flags: set, spec, think) -> tuple:
    """-> (spec, think) cut back to what this llama-server can run and what is a real choice. For remembered
    settings, which must never turn into a command this build would refuse; the page and the serve scripts both use it."""
    spec = spec is True and not spec_why(flags)
    think = think if isinstance(think, str) and think in THINK_ARGS and not think_why(flags, think) else "default"
    return spec, think


def default_preset(flags: set) -> str:
    """A build with --fit sizes the context to the memory it finds: let it. Without --fit, -c 0 means the model's
    whole trained context (often 128k tokens), so ask for a short one instead, when -c can be set at all."""
    return "short" if "--ctx-size" in flags and "--fit" not in flags else "auto"


def settings_args(preset: str, flags: set, ctx=None, gpu: bool = False, train_ctx: int = 0,
                  spec: bool = False, think: str = "default") -> tuple:
    """-> (arguments for llama-server, "") or ([], why this preset cannot run here). ctx: a context length the
    user typed, replacing the preset's. train_ctx: the model's own limit (from its header); never asked to exceed it.
    spec / think: the extras above; asking for one this llama-server does not list is refused with the reason."""
    p = PRESETS.get(preset)
    if p is None:
        return [], f"Unknown setting {preset!r}."
    if type(spec) is not bool:
        return [], "Unknown speed-up setting."
    why = think_why(flags, think) if isinstance(think, str) else "Unknown thinking setting."
    if why or (spec and spec_why(flags)):
        return [], why or spec_why(flags)
    if ctx is not None and (type(ctx) is not int or not CTX_MIN <= ctx <= CTX_MAX):
        return [], f"The context length must be a whole number from {CTX_MIN} to {CTX_MAX}."
    if p.get("gpu") and not gpu:
        return [], "This needs a graphics card that llama.cpp can use, and none was found."
    args = []
    want = ctx if ctx is not None else p["ctx"]
    if want:
        args += ["-c", str(min(want, train_ctx) if train_ctx else want)]
    if p.get("type_k"):
        args += ["-ctk", p["type_k"]]
    if p.get("gpu"):
        args += ["-ngl", "99"]
    missing = [FLAG_FOR[a] for a in args if a in FLAG_FOR and FLAG_FOR[a] not in flags]
    if missing:
        return [], f"This llama-server does not list {', '.join(missing)} in its --help (it may be an old build)."
    allowed = flag_values(flags, "--cache-type-k")
    if p.get("type_k") and allowed and p["type_k"] not in allowed:  # no list (older builds): nothing to check
        return [], (f"This llama-server does not accept {p['type_k']} for --cache-type-k; its --help lists "
                    f"{', '.join(sorted(allowed))}.")
    return args + (SPEC_ARGS if spec else []) + THINK_ARGS[think], ""


# --- The server this page runs -----------------------------------------------------------------
def asked_for_cpu(argv: list) -> bool:
    """True when the command asks for no layers on the GPU (-ngl 0, also as -ngl=0) or for no device (--device none,
    -dev none): then the card not being used is what was asked for, and the page says nothing about it."""
    for i, arg in enumerate(argv):
        flag, _, value = arg.partition("=")
        if flag not in NGL_FLAGS + DEVICE_FLAGS:
            continue
        if not value and i + 1 < len(argv):
            value = argv[i + 1]
        if value == "0" and flag in NGL_FLAGS or value.lower() == "none" and flag in DEVICE_FLAGS:
            return True
    return False


def serialized_start(start):
    """Stop waits for startup to publish its child. A competing start gets a conflict immediately."""
    @functools.wraps(start)
    def launch(self, *args, **kwargs):
        if not self.lifecycle.acquire(blocking=False):
            return 409, {"error": "Another start or stop is in progress."}
        previous = self.proc
        try:
            return start(self, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - undo a partial launch, including a failed thread start
            proc = self.proc
            if proc is not None and proc is not previous:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(10)
                proc.stdout.close()
            self._unmark(proc if proc is not previous else None)
            error = f"Could not start the program: {type(exc).__name__}."
            with self.lock:
                self.job = {"state": "failed", "error": error}
            return 500, {"error": error}
        finally:
            self.lifecycle.release()
    return launch


class ChatServer:
    """One llama-server started by the setup page. All state lives here; status() is safe to call any time."""

    def __init__(self, find_server, environ=None, system=None, which=None, run=None, help=None, echo=None,
                 gpu_usable=None, mark=None):
        import shutil
        from hardware import run_cmd
        self.find_server = find_server                     # -> argument list that starts llama-server, or []
        self.environ = os.environ if environ is None else environ
        self._system = system                               # "Windows" | "Darwin" | "Linux", or a function giving it
        self.which = which or shutil.which
        self.run = run or run_cmd
        self.help = help or (lambda argv: run_cmd(argv + ["--help"], 20))      # -> llama-server --help output
        self.echo = echo                                    # called with each line llama-server prints, key hidden (guard_run.py)
        self.gpu_usable = gpu_usable or (lambda: False)    # -> True when this machine has a graphics card llama.cpp can use
        self.gpu_expected = False                           # this run asked for the card (see start() and _read())
        self._flags = {}                                    # llama-server argv -> (its file, its flags, when): see help_flags
        self._flags_lock = threading.Lock()                 # for _flags; a first --help runs under it too
        self.help_running = threading.Lock()                # held while --help runs, and while an install replaces files
        self._retry = (None, None)                          # (what the last retry of --help is for, its thread)
        self.lock = threading.Lock()
        self.lifecycle = threading.Lock()
        self.mark = mark                                    # state.serve_lock: held while this server's process lives
        self._marked = None                                 # (the entered mark, its process or None before the launch)
        self.proc = None
        self.argv = []                                      # what the running llama-server was started with (key hidden)
        self.reader = None                                  # the thread that reads llama-server's output
        self.job = {"state": "idle"}
        self.log = collections.deque(maxlen=LOG_LINES)
        self.api_key = ""                                   # this run's --api-key ("" when none); see start()
        self.key_file = ""                                  # pending cleanup after startup or on exit

    @property
    def system(self) -> str:
        s = self._system() if callable(self._system) else self._system
        return s or platform.system()

    # --- the command ---
    def port(self, chosen=None) -> int:
        if chosen:
            return int(chosen)
        value = str(self.environ.get("PORT") or "").strip()
        return int(value) if value.isdigit() and 0 < int(value) < 65536 else DEFAULT_PORT

    def help_flags(self, patient: bool = False) -> set:
        """The flags this llama-server lists in --help (none when it is not found). Asked once while the program's file
        stays the same: an install or an upgrade puts another build at the same path. An answer with no flags is a
        --help that failed (a timeout, a missing library), so after NO_FLAGS_RETRY_S the next caller asks again. That
        one may hang as the last did, so it runs on its own thread and its caller waits RETRY_WAIT_S. patient: wait
        until it ends, and use no failed answer of a --help that began before this call. A start needs that: without
        the flags, llama-server would get no password."""
        argv = tuple(self.find_server())
        if not argv:
            return set()
        try:
            st = os.stat(argv[0])                           # follows links: a Homebrew upgrade repoints one
            file = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        except OSError:
            file = None
        flags = self._flags                                 # this dict all through: see forget_flags
        known, asked = flags.get(argv), False
        if not known or known[0] != file:
            with self._flags_lock:                          # callers at the same time share one --help
                known = flags.get(argv)
                if not known or known[0] != file:
                    known, asked = (file, self._ask_help(argv), time.monotonic()), True
                    flags[argv] = known
        if known[1] or asked:
            return known[1]
        for _ in range(2 if patient else 1):
            with self._flags_lock:
                known = flags.get(argv, known)
                if known[1]:
                    return known[1]
                thread = self._running_retry(flags, argv)
                started = thread is None and (patient or time.monotonic() - known[2] >= NO_FLAGS_RETRY_S)
                if started:
                    thread = self._start_retry(flags, argv, known)
            if patient or started:
                thread.join(None if patient else RETRY_WAIT_S)
            if started:
                break                                       # else, for a start: that one began before it, so ask again
        return flags.get(argv, known)[1]

    def _running_retry(self, flags: dict, argv: tuple):
        what, thread = self._retry
        return thread if what == (id(flags), argv) and thread.is_alive() else None

    def _ask_help(self, argv: tuple) -> set:
        with self.help_running:
            return server_flags(self.help(list(argv)))

    def _start_retry(self, flags: dict, argv: tuple, known: tuple) -> threading.Thread:
        """Ask --help again on a thread. The caller holds _flags_lock, so nobody sees the thread before it runs."""
        def ask():
            answer = self._ask_help(argv)
            with self._flags_lock:
                if flags.get(argv) is known:                # else the program's file changed, and was asked since
                    flags[argv] = (known[0], answer, time.monotonic())
        thread = threading.Thread(target=ask, daemon=True)
        thread.start()
        self._retry = ((id(flags), argv), thread)
        return thread

    def forget_flags(self) -> None:
        """Ask --help again at the next use, even if the program's file looks the same (after an install). A new dict,
        so that a --help running now cannot leave its answer about the old build here."""
        self._flags = {}

    def command(self, model: Path, port=None, settings=None, key: str = "", key_file: str = "") -> tuple:
        """settings (from settings_args) go before EXTRA_ARGS: for a flag given twice the last wins, so flags the
        user set in the environment keep winning, as in the serve scripts. key: passed as --api-key (start() gives
        a fresh one, preview() the mask); key_file: passed as --api-key-file instead, so the key is not on the
        command line."""
        port = self.port(port)
        model_args = ["-m", str(model)] if model is not None else []          # None: router mode (router.py)
        key_args = ["--api-key-file", key_file] if key_file else ["--api-key", key] if key else []
        return (list(self.find_server()) + key_args + model_args + ["--host", HOST, "--port", str(port)]
                + list(settings or []) + self.extra(), port)

    def key_wanted(self) -> bool:
        """llama-server gets its own password only when this build lists --api-key in its --help (rule 3)."""
        return "--api-key" in self.help_flags()

    def key_file_wanted(self) -> bool:
        """The password goes in a file (not on the command line) when this build lists --api-key-file (rule 3)."""
        return self.key_wanted() and "--api-key-file" in self.help_flags()

    def extra(self) -> list:
        return str(self.environ.get("EXTRA_ARGS") or "").split()

    def refusal(self) -> str:
        """Why EXTRA_ARGS may not be used (key_refusal when the launcher gives llama-server its own --api-key, then
        unsafe_extra), or ""."""
        return (key_refusal(self.extra()) if self.key_wanted() else "") or unsafe_extra(self.extra(), self.environ)

    def shown(self, argv: list) -> str:
        """The command as text, with the value of --api-key hidden: the key is never shown."""
        argv = hide_key(argv)
        return powershell_line(argv) if self.system == "Windows" else shlex.join(argv)

    def preview(self, model: Path, port=None, check_port: bool = True, settings=None) -> dict:
        """What Start the Model would run, and whether its port is free. Starts nothing."""
        masked = MASK if self.find_server() and self.key_wanted() else ""
        argv, port = self.command(model, port, settings, masked, masked if self.key_file_wanted() else "")
        if not self.find_server():
            return {"missing": NOT_FOUND, "port": port}
        out = {"cmd": self.shown(argv), "port": port, "busy": None}
        if self.refusal():
            out["refused"] = self.refusal()
        if check_port and port_in_use(port):
            out["busy"] = self.busy(port)
        return out

    def busy(self, port: int) -> dict:
        used_by, looked = who_uses(port, self.system, self.which, self.run)
        return {"port": port, "used_by": used_by, "looked": looked, "free_port": next_free_port(port)}

    # --- status ---
    def status(self) -> dict:
        with self.lock:
            out = dict(self.job)
            out["log"] = list(self.log)
        return out

    def _set(self, proc=None, expected=None, **kw) -> None:
        with self.lock:
            if proc is None or (proc is self.proc and self.job.get("state") == expected):
                self.job.update(kw)

    def _released_soon(self, port: int, wait: float = 3.0) -> bool:
        """Windows can keep a port busy for a moment after its process exits. If this server stopped that very port
        a moment ago, look again for a few seconds; any other busy port is somebody else's and is reported at once."""
        stopped_port, at = getattr(self, "_stopped", (0, 0.0))
        if port != stopped_port or time.monotonic() - at > 10:
            return False
        end = time.monotonic() + wait
        while time.monotonic() < end:
            time.sleep(0.2)
            if not port_in_use(port):
                return True
        return False

    # --- start / stop ---
    @serialized_start
    def start(self, model: Path, title: str, port=None, settings=None, ready: str = "/health",
              flags_asked: bool = False) -> tuple:
        """-> (http status, body). 202 when llama-server was started (it is then "starting" until it answers).
        flags_asked: the caller has just called help_flags(patient=True), which can take long, so it is not repeated.
        The slot is reserved under the lock first, so two Start requests at once cannot both launch a server."""
        with self.lock:
            state = self.job.get("state")
            if state in ("starting", "running", "reserved"):
                return 409, {"error": "A chat server is already running. Stop it first.", **self.job}
            if state == "stopping":
                return 409, {"error": "The chat server is still stopping. Try again in a moment.", **self.job}
            previous = dict(self.job)
            self.job = {"state": "reserved"}

        def release(code, body):
            with self.lock:
                self.job = previous
            return code, body
        if not self.find_server():
            return release(409, {"error": NOT_FOUND, "missing": True})
        if not flags_asked:
            self.help_flags(patient=True)                   # refusal() and the password depend on them
        if self.refusal():
            return release(409, {"error": self.refusal(), "refused": True})
        key = secrets.token_urlsafe(24) if self.key_wanted() else ""     # this run's password for llama-server
        key_file = _write_key_file(key) if key and self.key_file_wanted() else ""
        try:
            return self._launch(model, title, port, settings, ready, key, key_file, release)
        except Exception:
            self._drop_key(self.job.get("port"), self.proc)
            _remove_key_file(key_file)
            raise

    def _launch(self, model, title, port, settings, ready, key, key_file, release):
        argv, port = self.command(model, port, settings, "" if key_file else key, key_file.path if key_file else "")
        if port_in_use(port) and not self._released_soon(port):
            _remove_key_file(key_file)
            busy = self.busy(port)
            who = busy["used_by"] or "another program (it could not be identified)"
            free = f" Port {busy['free_port']} is free." if busy["free_port"] else ""
            return release(409, {"error": f"Port {port} is already in use by {who}.{free}", "port_busy": busy})
        env, dropped = child_env(os.environ)
        libdir = str(Path(argv[0]).parent)           # release builds keep their libraries next to llama-server
        for var in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            env[var] = libdir + (os.pathsep + env[var] if env.get(var) else "")
        if self.mark:                                   # before the process exists
            held = self.mark()
            held.__enter__()
            with self.lock:
                self._marked = (held, None)
        try:
            proc = _start_process(argv, env)
        except OSError as e:
            self._unmark(None)
            _remove_key_file(key_file)
            error = f"llama-server could not be started: {e}"
            with self.lock:
                self.job = {"state": "failed", "error": error, "cmd": self.shown(argv), "port": port, "model": title}
            return 500, {"error": error}
        with self.lock:
            self.proc = proc
            if self._marked:
                self._marked = (self._marked[0], proc)
            self.argv = hide_key(argv)
            self.log.clear()
            if dropped:                                  # said, never silently changed (rule 5); names only
                note = (f"Not passed to llama-server from the environment: {', '.join(dropped)}. llama-server would "
                        "read them as flags the launcher has not checked; put settings in EXTRA_ARGS.")
                self.log.append(note)
                if self.echo:                            # the terminal (guard_run.py) sees it too; never raises
                    self._echo(note)
            self.api_key = key
            self.key_file = key_file
            self.gpu_expected = bool(self.gpu_usable()) and not asked_for_cpu(argv)
            if key:
                KEYS[port] = key
            self.job = {"state": "starting", "cmd": self.shown(argv), "port": port, "model": title,
                        "model_path": str(model) if model is not None else "",
                        "url": f"http://127.0.0.1:{port}/", "pid": proc.pid, "started": time.time()}
        reader = threading.Thread(target=self._read, args=(proc,), daemon=True)
        self.reader = reader
        reader.start()
        threading.Thread(target=self._watch, args=(proc, port, reader, ready), daemon=True).start()
        return 202, self.status()

    def _unmark(self, proc) -> None:
        """Give back the mark of the server `proc`, which has ended (None: the launch gave no process). Once only, and a
        late caller holding an older process changes nothing. Call it before the job leaves a busy state."""
        with self.lock:
            if self._marked and self._marked[1] is proc:
                held, self._marked = self._marked[0], None
                held.__exit__(None, None, None)

    def _drop_key(self, port: int, proc) -> None:
        """The server `proc` is gone: forget its key (a later server on the same port gets its own). A late caller
        holding an older process changes nothing: the check and the clearing happen under one lock."""
        with self.lock:
            if proc is not self.proc:
                return
            if self.api_key and KEYS.get(port) == self.api_key:
                del KEYS[port]
            self.api_key = ""
            _remove_key_file(self.key_file)
            self.key_file = ""

    def _read(self, proc) -> None:
        with self.lock:
            key = self.api_key                              # hidden wherever llama-server's own output repeats it
        with proc.stdout:                                   # closed when llama-server's output ends
            for line in proc.stdout:
                line = line.rstrip("\r\n")
                line = line.replace(key, MASK) if key else line
                note = ""
                with self.lock:
                    if proc is not self.proc:
                        return
                    self.log.append(line)
                    # Once per run: the first load line that says no layers went to the card, when one was expected.
                    if self.gpu_expected and proc is self.proc and "note" not in self.job and NO_GPU_LOG.search(line):
                        self.job["note"] = note = GPU_NOTE
                if self.echo:
                    self._echo(line)
                    if note:
                        self._echo(note)

    def _echo(self, line: str) -> None:
        """Hand a line to the echo. A failing echo (a console that cannot show a character, a closed pipe) must never
        stop the reader: nobody would then empty llama-server's pipe and it would hang."""
        try:
            self.echo(line)
        except Exception:                                   # noqa: BLE001 - anything: the reader has to go on
            pass

    def _watch(self, proc, port: int, reader=None, ready: str = "/health") -> None:
        while True:
            code = proc.poll()
            with self.lock:
                if proc is not self.proc:
                    return
                state = self.job.get("state")
            if code is not None:
                self._unmark(proc)
                self._drop_key(port, proc)
                if reader is not None:
                    reader.join(10)                         # report the failure with llama-server's last words
                if state in ("starting", "running"):
                    why = ("llama-server stopped unexpectedly" if state == "running"
                           else "llama-server stopped before it was ready")
                    with self.lock:
                        cause = first_error(self.log)
                    self._set(proc, state, state="failed", exit_code=code,
                              error=f"{why} (exit code {code})" + (f": {cause}" if cause else "") + ". Its output is below.")
                return
            if state == "starting":
                answer = http_get(port, ready)
                if answer and answer[0] == 200:
                    # llama-server reads its key at startup. Keep the Guard's copy in memory, but leave
                    # no file for a forced launcher exit to strand. A stale watcher must not touch a new run.
                    with self.lock:
                        if proc is not self.proc:
                            return
                        if _remove_key_file(self.key_file):
                            self.key_file = ""
                    self._set(proc, state, state="running", **self._modalities(port))
            time.sleep(0.25)

    def _modalities(self, port: int) -> dict:
        """What the running llama-server says it produces (GET /v1/models), as job fields; nothing when it does not say."""
        answer = http_get(port, "/v1/models", timeout=3.0)
        try:
            mods = output_modalities(json.loads(answer[2])) if answer and answer[0] == 200 else None
        except (ValueError, RecursionError):
            mods = None
        if mods is None:
            return {}
        return {"output_modalities": mods, **({"decision_only": True} if is_decision_only(mods) else {}),
                **({"speech_only": True} if is_speech_only(mods) else {})}

    def stop(self) -> dict:
        with self.lifecycle:
            return self._stop()

    def _stop(self) -> dict:
        """Stop the llama-server this page started, and nothing else."""
        with self.lock:
            proc = self.proc
            if proc is None or self.job.get("state") not in ("starting", "running"):
                return dict(self.job, log=list(self.log))
            self.job["state"] = "stopping"
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(10)
        self._unmark(proc)
        self._drop_key(self.job.get("port") or 0, proc)
        self._stopped = (self.job.get("port") or 0, time.monotonic())
        self._set(state="stopped", exit_code=proc.poll())
        return self.status()
