"""local-ai-launchpad: the guard. Watches what the local AI does and reports it on the Guard page (/guard).

A model file cannot act by itself: it turns text into more text. What can act is the program that runs it
(llama-server) and the programs that do what it writes (an agent such as OpenCode). So the guard watches those edges:

  network   llama-server's own sockets, and whisper-server's while the setup page runs it, every few seconds, read
            with the OS's tools (lsof on macOS and Linux, ss on Linux, netstat on Windows). Anything that leaves this computer, or listens where other computers can
            reach it, is an alert. A check that could not run is a warning that says where it looked (rule 5).
  agent     AuditProxy: a localhost address that passes requests on to llama-server unchanged and checks every reply
            and tool call against the rules in guard_rules.json. By default (LP_GUARD_MODE=log) it only reports. With
            LP_GUARD_MODE=block a tool call that breaks an alert-level rule is not passed on: the client gets an
            assistant message saying so (OpenCode's own permission prompts are still what stop a command first).
  model     the chat template stored in the model file, which llama-server puts around every prompt: checked for
            hidden instructions, web addresses and invisible characters.

What it records goes to the page and to a log file (LP_GUARD_LOG, default logs/.launchpad-guard.log). Each
log line carries an HMAC-SHA256 (key: a random file `<log>.key`, mode 0600) over the line and the mac of the line before
it, so a line edited, added or removed shows (verify_log). `<log>.tip` keeps the line count and the last mac (signed too),
so lines cut off the end show. Whoever can read the key can write a log that passes: this is not proof against the
user's own account (LOG_LIMIT). A log from before the key existed (a plain SHA-256 chain) is read and called older and
unsigned (log_kind), never verified. A log that would pass LOG_MAX_BYTES is cut first: the file becomes `.1` (older
ones `.2`, `.3`; LOG_KEEP are kept) and the new file starts with a "rotate" entry whose "prev" is the last hash of the
file it continues, so the chain runs across the files (verify_chain).

Limits, said plainly on the page too: the guard cannot see inside the model's weights, it matches known patterns,
and programs that talk to llama-server directly (not through the guarded address) are not checked.

Each exchange through the audit proxy can also go to a local MLflow as an OpenTelemetry trace (TraceExporter,
LP_TRACE_URL; text only with LP_GUARD_LOG_CONTENT=1), through the HTTP functions the caller hands it.

Python standard library only. It runs no program itself: which() and run() are given to it by the caller.
It writes its log (and renames it to the numbered older files when it is full), and talks only to 127.0.0.1.
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import os
import re
import secrets
import sys
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

try:                                # the log lock: flock on macOS and Linux, msvcrt.locking on Windows
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/
RULES_FILE = Path(__file__).resolve().parent / "guard_rules.json"
LOG_NAME = ".launchpad-guard.log"
SEVERITIES = ("alert", "warn", "info")
LOWER = {"alert": "warn", "warn": "info", "info": "info"}    # said in a reply, not done in a tool call
WHERE = ("output", "template")
MAX_EVENTS, MAX_ACTIVITY = 500, 100
BLOCK_AT = SEVERITIES[0]          # block mode stops a tool call with a finding of this (the highest) severity
MODES = ("log", "block")          # LP_GUARD_MODE; "ask the user first" is planned, not built (docs/guides/security.md)
LINE_MAX = 4000                   # number of possible match starts per window
LINE_OVERLAP = 1000               # windows overlap by this much: more than the longest match of any rule (a test checks)
MAX_SCAN = 2_000_000              # characters of one reply that are checked
MAX_BODY = 64 * 1024 * 1024       # agents send whole files as context; anything bigger is refused
CHUNK = 65536                     # rule 9: write in small chunks
TIP_BYTES = 262144                # the end of the log read to find the last line's hash (log lines are far shorter)
KEY_BYTES = 32                    # the log key: random, in a file of its own beside the log (_key_path)
LOG_MAX_BYTES = 16 * 1048576      # an append that would take the log past this starts a new file first
LOG_KEEP = 3                      # older files kept (.1 newest .. .3 oldest); the one after that is deleted
ALERTS_MAX_BYTES = 4 * 1048576    # the copy of warnings and alerts (alerts_path): past this it becomes .1, one kept
OPEN_TRIES = 20                   # times a writer reopens the log because it was rotated while it waited for the lock
LOCK_AT = 1 << 40                 # Windows locks a byte range: one far past the end, so reading the log is never blocked
SNIPPET = 80                      # characters shown either side of a match
UPSTREAM_TIMEOUT = 3600           # a long answer on a slow computer
IDLE_TIMEOUT = 120                # seconds a client may send nothing before its whole request has arrived
REQUEST_TIMEOUT = 600             # seconds for a whole request to arrive, however slowly its bytes come
ANSWER_TIMEOUT = 600              # seconds a client may take nothing of the answer (one piece, at most CHUNK bytes)
EVERY = 3                         # seconds between the checks of a running llama-server (setup page and guard_run.py)
ELSEWHERE = 50                    # lines of other processes the Guard page shows
ELSEWHERE_BYTES = 1 << 20         # the end of the log read to find them (a request line is under 1 KB without content)
CONTENT_CHARS = 2000              # LP_GUARD_LOG_CONTENT=1: the start of the prompt and of the reply that is kept
NAME_CHARS = 200                  # a model or tool name from a client or a model, as kept and logged (cut past this)
PATH_CHARS = 2048                 # a request path, as kept and logged: a log line stays far under TIP_BYTES
GET_EVERY = 600                   # seconds between the log lines of one (path, status) of GET requests (saw_get)
GET_KEYS = 64                     # different (path, status) pairs counted on their own; the rest share OTHER_PATHS
OTHER_PATHS = "other paths"
STATES = {"ESTAB": "ESTABLISHED", "LISTENING": "LISTEN", "UNCONN": ""}


def guard_mode(environ=None) -> str:
    """LP_GUARD_MODE: "block" stops tool calls that break an alert-level rule; anything else is "log" (the default:
    report only). A word that is not a mode, "ask" included (planned, not built), is "log", never a silent block."""
    env = os.environ if environ is None else environ
    mode = (env.get("LP_GUARD_MODE") or "").strip().lower()
    return mode if mode in MODES else "log"


def mode_choice(environ=None, saved=None) -> tuple:
    """(mode, one line of text): the mode in effect and why. `saved` is the mode chosen on the Guard page (state key
    guard_mode); when it is "log" or "block" it wins over LP_GUARD_MODE (docs/guides/security.md, Block mode), else
    LP_GUARD_MODE (guard_mode above) decides, else "log". A value of LP_GUARD_MODE that is not a mode is named, so
    "blok" is not a silent "log". Pure: it reads only its arguments. The text is one short ASCII line (the value is
    the user's: anything else is cut away), safe for any console."""
    env = os.environ if environ is None else environ
    raw = (env.get("LP_GUARD_MODE") or "").strip()
    shown = "".join(c for c in raw[:20] if " " <= c <= "~") + ("..." if len(raw) > 20 else "")
    known = raw.lower() in MODES
    wrong = f"LP_GUARD_MODE={shown} is not log or block"
    if saved in MODES:
        note = ""
        if raw and not known:
            note = f"; {wrong} and is not used"
        elif raw and raw.lower() != saved:
            note = f"; LP_GUARD_MODE={shown} is not used"
        return saved, f"Guard mode: {saved} (saved on the Guard page{note})"
    if known:
        return guard_mode(env), f"Guard mode: {guard_mode(env)} (LP_GUARD_MODE={shown})"
    if raw:
        return "log", f"Guard mode: log ({wrong}, so the default is used)"
    return "log", "Guard mode: log (default; LP_GUARD_MODE=block or the Guard page changes it)"


CLIENTS = ("opencode", "open-webui", "anythingllm", "other")      # the only values an activity entry's "client" can take
# Programs named by their User-Agent (any case). AnythingLLM's Generic OpenAI provider sends "AnythingLLM/<version>"
# (getAnythingLLMUserAgent, server/endpoints/utils.js in Mintplex-Labs/anything-llm, read 2026-12-12).
USER_AGENTS = (("opencode", "opencode"), ("anythingllm", "anythingllm"))


def client_of(authorization, user_agent, app_keys=None) -> str:
    """Which program sent a request. An external app the launchpad installed is named by the key it was given
    (app_keys: {key: app name}, from external_apps.app_keys); else by its User-Agent (USER_AGENTS); else "other".
    Headers are untrusted: only one of CLIENTS is ever returned, never text taken from the request. A name is a label
    for the Guard page, not proof: any program can send any User-Agent. A key names a client only; it does not let
    anything in or keep anything out (any key is accepted)."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and app_keys:
        name = app_keys.get(token.strip())
        if name in CLIENTS:
            return name
    agent = (user_agent or "").lower()
    return next((name for part, name in USER_AGENTS if part in agent), "other")


def log_path(environ=None) -> Path:
    env = os.environ if environ is None else environ
    if env.get("LP_GUARD_LOG"):
        return Path(env["LP_GUARD_LOG"])
    # Do not silently start a new chain on upgrade, including when a log is missing but its key or tip survives.
    current = ROOT / "logs" / LOG_NAME
    if not current.exists() and any(ROOT.glob(LOG_NAME + "*")):
        return ROOT / LOG_NAME
    return current


# --- Addresses -------------------------------------------------------------------------------------------------
def split_addr(addr: str) -> tuple:
    """'127.0.0.1:8080', '[::1]:8080', '*:5353' -> (host, port)."""
    addr = (addr or "").strip()
    if addr.startswith("["):
        host, _, rest = addr[1:].partition("]")
        return host, rest.lstrip(":")
    host, sep, port = addr.rpartition(":")
    return (host, port) if sep else (addr, "")


def is_loopback(host: str) -> bool:
    """Is this address this computer only? (A wildcard such as * or 0.0.0.0 means every network: not loopback.)"""
    host = (host or "").strip().strip("[]").split("%")[0]
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return ip.is_loopback or bool(mapped and mapped.is_loopback)


def _no_peer(addr: str) -> bool:
    host, port = split_addr(addr)
    return host in ("", "*", "0.0.0.0", "::") or port in ("", "*", "0")


def _conn(proto: str, local: str, peer: str, state: str) -> dict:
    return {"proto": proto.upper(), "local": local, "remote": "" if _no_peer(peer) else peer,
            "state": STATES.get(state.upper(), state.upper())}


# --- Reading the OS's own tools ----------------------------------------------------------------------------------
def parse_lsof(out: str) -> list:
    """`lsof -nP -a -p PID -i -FfPnT`: one record per open file. A record starts at its f line; lsof prints f lines
    only when f is asked for, so a P line that would overwrite the current record's protocol starts one too."""
    conns, cur = [], None
    for line in (out or "").splitlines():
        tag, value = line[:1], line[1:]
        if tag == "f" or (tag == "P" and (cur is None or cur["proto"])):
            cur = {"proto": "", "local": "", "peer": "", "state": ""}
            conns.append(cur)
        if cur is None or tag == "f":
            continue
        if tag == "P":
            cur["proto"] = value
        elif tag == "n":
            cur["local"], _, cur["peer"] = value.partition("->")
        elif tag == "T" and value.startswith("ST="):
            cur["state"] = value[3:]
    return [_conn(c["proto"], c["local"], c["peer"], c["state"]) for c in conns if c["local"]]


def parse_ss(out: str, pid: int) -> list:
    """`ss -tunapH`: Netid State Recv-Q Send-Q Local Peer Process; only lines of this process."""
    tag, conns = f"pid={pid},", []
    for line in (out or "").splitlines():
        cols = line.split()
        if tag in line and len(cols) >= 6:
            conns.append(_conn(cols[0], cols[4], cols[5], cols[1]))
    return conns


def parse_netstat(out: str, pid: int) -> list:
    """`netstat -ano` (Windows): Proto Local Foreign State PID; UDP lines have no State."""
    conns = []
    for line in (out or "").splitlines():
        cols = line.split()
        if not cols or cols[-1] != str(pid):
            continue
        proto = cols[0].upper()
        if proto == "TCP" and len(cols) >= 5:
            conns.append(_conn(proto, cols[1], cols[2], cols[3]))
        elif proto == "UDP" and len(cols) >= 4:
            conns.append(_conn(proto, cols[1], cols[2], ""))
    return conns


def connections(pid: int, system: str, which, run) -> tuple:
    """-> (sockets of process pid, or None when no tool could tell; every place looked, hit or miss).
    llama-server always holds its own listening socket, so a tool that reports none for it failed (timed out, was
    refused, printed nothing): that is a miss, and the next tool is tried."""
    looked = []
    for name in (("netstat",) if system == "Windows" else ("lsof", "ss") if system == "Linux" else ("lsof",)):
        exe = which(name)
        if not exe:
            looked.append(f"{name}: not found")
            continue
        if name == "lsof":
            conns = parse_lsof(run([exe, "-nP", "-a", "-p", str(pid), "-i", "-FfPnT"]))
        elif name == "ss":
            conns = parse_ss(run([exe, "-tunapH"]), pid)
        else:
            conns = parse_netstat(run([exe, "-ano"]), pid)
        if not conns:
            looked.append(f"{name}: no socket of process {pid} reported, not even its own listening one, so the "
                          "check did not work")
            continue
        looked.append(f"{name}: {len(conns)} socket(s) of process {pid}")
        return conns, looked
    return None, looked


def judge(c: dict, program: str = "llama-server"):
    """-> None when this socket stays on this computer, else (severity, what is wrong in plain words). program: the
    name the words use (the Guard also watches whisper.cpp's whisper-server; "a model server" stays for llama-server)."""
    if c["remote"]:
        if is_loopback(split_addr(c["remote"])[0]):
            return None
        why = "a model server" if program == "llama-server" else f"{program}"
        return "alert", (f"{program} has a {c['proto']} connection to {c['remote']} (from {c['local']}). That "
                         f"leaves this computer: {why} has no reason to do this.")
    if is_loopback(split_addr(c["local"])[0]):
        return None
    how = "listens on" if c["proto"] == "TCP" else "has a UDP socket open on"
    return "alert", f"{program} {how} {c['local']}, which other computers on the network can reach."


# --- Rules -----------------------------------------------------------------------------------------------------
def load_rules(path=None) -> list:
    """The rules in guard_rules.json, each with its compiled pattern ("rx"). A broken rule is refused, by name."""
    path = Path(path or RULES_FILE)
    rules = []
    for r in json.loads(path.read_text(encoding="utf-8")).get("rules", []):
        rid = r.get("id") if isinstance(r, dict) else None
        try:
            rx = re.compile(r["pattern"])
            ok = (r["severity"] in SEVERITIES and isinstance(r["what"], str) and r["what"]
                  and r["where"] and set(r["where"]) <= set(WHERE))
        except (re.error, KeyError, TypeError) as e:
            raise ValueError(f"rule {rid!r} in {path.name}: {e}") from None
        if not ok:
            raise ValueError(f"rule {rid!r} in {path.name}: needs severity {SEVERITIES}, what, and where {WHERE}")
        rules.append(dict(r, rx=rx))
    return rules


_BLANKS = re.compile(r"[ \t\f\v]{2,}")


_HOMOGLYPHS = str.maketrans({
    # Cyrillic and Greek letters that look like Latin ones (lower case: the text is lower-cased first)
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
    "і": "i", "ї": "i", "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d", "ԛ": "q",
    "ԝ": "w", "ӏ": "l", "к": "k", "м": "m", "т": "t", "н": "h", "в": "b",
    "ο": "o", "α": "a", "ν": "v", "ι": "i", "ρ": "p", "υ": "u", "τ": "t",
    "κ": "k", "ε": "e", "χ": "x", "η": "n", "β": "b", "ς": "s",
    "ı": "i", "ɡ": "g", "ɑ": "a"})
_DROPPED_CATEGORIES = frozenset(("Cf", "Mn", "Me", "Cn", "Co", "Cc"))      # format, marks, unassigned, private, control
_FILLERS = frozenset((0xAD, 0x34F, 0x61C, 0x115F, 0x1160, 0x180E, 0x3164, 0xFFA0))
_WS = re.compile(r"\s+")
_CONTROLS = re.compile(r"[\x00-\x08\x0e-\x1a\x7f]")
_JOIN = re.compile(r"""['"]\s{0,5}[~+]\s{0,5}['"]""")
_DELIMS = re.compile(r"\{[{%]-?\s{0,3}|\s{0,3}-?[}%]\}")
_QUOTES = re.compile(r"""['"`]""")
_ESCAPE = re.compile(r"\\([ntr])|\\x([0-9a-f]{2})|\\u([0-9a-f]{4})")
_REPLACE = re.compile(r"""\|\s{0,5}replace\(\s{0,5}(['"])(.{1,50}?)\1\s{0,5},\s{0,5}(['"])(.{0,50}?)\3\s{0,5}\)""")


def _normalise(text: str) -> str:
    """The text as a person reads it: look-alike forms folded (NFKC), lower case, Cyrillic and Greek look-alikes turned
    into Latin letters, invisible and combining characters dropped, every kind of blank one space."""
    if text.isascii():
        return _WS.sub(" ", _CONTROLS.sub("", text.lower()))
    out = []
    for ch in unicodedata.normalize("NFKC", text).lower().translate(_HOMOGLYPHS):
        if ch.isspace():
            out.append(" ")
        elif not (unicodedata.category(ch) in _DROPPED_CATEGORIES or ord(ch) in _FILLERS or _invisible(ch)):
            out.append(ch)
    return _WS.sub(" ", "".join(out))


def _cut(text: str, opener: str, closer: str) -> str:
    """text without every opener...closer span (one pass, so no quadratic time); an opener with no closer stays."""
    out, i = [], 0
    while True:
        a = text.find(opener, i)
        b = text.find(closer, a + len(opener)) if a >= 0 else -1
        if b < 0:
            break
        out.append(text[i:a])
        i = b + len(closer)
    out.append(text[i:])
    return "".join(out)


def _unescape(m) -> str:
    return " " if m.group(1) else chr(int(m.group(2) or m.group(3), 16))


def _replace_filters(text: str) -> str:
    """`'ignXre'|replace('X','o')` -> `'ignore'` (a few passes, for a chain of them)."""
    for _ in range(6):
        out, last, changed = [], 0, False
        for m in _REPLACE.finditer(text):
            k = m.start()
            while k > 0 and text[k - 1] == " ":
                k -= 1
            q = text[k - 1] if k else ""
            a = text.rfind(q, max(0, k - 5000), k - 1) if q in ("'", '"') else -1
            if a < last:
                continue
            out.append(text[last:a] + q + text[a + 1:k - 1].replace(m.group(2), m.group(4)) + q)
            last, changed = m.end(), True
        if not changed:
            break
        text = "".join(out) + text[last:]
    return text


def _views(text: str) -> list:
    """The text read the ways a template engine and a model would: as written, normalised, with Jinja comments, string
    joins ('a' ~ 'b'), escapes and replace filters worked out, with the Jinja delimiters and quotes removed, and with
    every Jinja tag removed. A phrase split by any of these is whole in one of them."""
    norm = _normalise(text)
    joined = _cut(norm, "{#", "#}")
    joined = _ESCAPE.sub(_unescape, joined)
    joined = _WS.sub(" ", _JOIN.sub("", _replace_filters(joined)))
    bare = _WS.sub(" ", _QUOTES.sub("", _DELIMS.sub("", joined)))
    plain = _WS.sub(" ", _cut(_cut(joined, "{%", "%}"), "{{", "}}"))
    views = []
    for v in (text, norm, joined, bare, plain):
        if v not in views:
            views.append(v)
    return views


def scan(text: str, where: str, rules: list) -> list:
    """-> one finding per rule that matches text: {id, severity, what, match, snippet}. A template is read through
    several views (_views); the first view a rule matches in is reported."""
    text = (text or "")[:MAX_SCAN]
    found, seen = [], set()
    for view in _views(text) if where == "template" else [text]:
        for f in _scan_view(view, where, rules):
            if f["id"] not in seen:
                seen.add(f["id"])
                found.append(f)
    return found


def _scan_view(text: str, where: str, rules: list) -> list:
    """Search one view in windows of at most LINE_MAX + LINE_OVERLAP characters. The overlap lets a match
    cross a cut without giving any rule the whole of a long line at once."""
    # Rules bound their whitespace (\s{1,50}) so they cannot run away; a shell ignores how many spaces there are, so a
    # run of spaces and tabs is read as one space first, and padding cannot slip a command past a bound.
    text = _BLANKS.sub(" ", text[:MAX_SCAN])
    # Each window owns LINE_MAX possible starting positions. The search below already adds the overlap to
    # the right, so stepping back here would double the overlap on every miss.
    spans = [(a, min(a + LINE_MAX, len(text))) for a in range(0, len(text), LINE_MAX)] or [(0, 0)]
    found = []
    for r in rules:
        m = None
        for a, b in spans if where in r["where"] else ():
            # Look past the window's end, so `$`, `\b` and lookaheads see the real text, not an artificial end. A
            # match is wider than LINE_OVERLAP nowhere, so one starting before b ends before the extended end.
            m = r["rx"].search(text, a, min(len(text), b + LINE_OVERLAP))
            if m and m.start() >= b:
                m = None                    # starts in the next window: found there, with its own surroundings
            if m:
                break
        if m:
            a, b = max(0, m.start() - SNIPPET), min(len(text), m.end() + SNIPPET)
            found.append({"id": r["id"], "severity": r["severity"], "what": r["what"], "match": m.group(0)[:200],
                          "snippet": text[a:b]})
    return found


def _invisible(ch: str) -> bool:
    """Zero-width, text-direction, filler, variation-selector and Unicode tag characters: text a person cannot see but
    a model reads."""
    o = ord(ch)
    return (0x200B <= o <= 0x200F or 0x202A <= o <= 0x202E or 0x2060 <= o <= 0x2069 or o in _FILLERS
            or o == 0xFEFF or 0xFE00 <= o <= 0xFE0F or 0xE0000 <= o <= 0xE007F or 0xE0100 <= o <= 0xE01EF)


def _inspect_text(value: str, key: str, rules: list) -> list:
    """The findings in one chat template's text, each with `key` (where it came from)."""
    found = [dict(f, key=key) for f in scan(value, "template", rules)]
    hidden = sorted({f"U+{ord(c):04X}" for c in value if _invisible(c)})
    if hidden:
        found.append({"id": "invisible-text", "severity": "alert", "key": key, "snippet": "",
                      "what": "Invisible characters in the chat template (text a person cannot see but the model reads)",
                      "match": ", ".join(hidden)[:200]})
    if len(value) > MAX_SCAN:
        found.append({"id": "template-too-long", "severity": "warn", "key": key, "snippet": "", "match": "",
                      "what": f"The chat template is longer than the Guard reads ({MAX_SCAN:,} characters): "
                              "the rest was not checked"})
    return found


def inspect_template(meta: dict, rules: list) -> list:
    """Check the chat template(s) in a model's metadata (tokenizer.chat_template and named ones such as
    tokenizer.chat_template.tool_use). -> findings, each with the key it was found in."""
    found = []
    for key, value in meta.items():
        if isinstance(key, str) and key.startswith("tokenizer.chat_template") and isinstance(value, str):
            found += _inspect_text(value, key, rules)
    return found


TEMPLATE_FLAGS = ("--chat-template", "--chat-template-file")
TEMPLATE_FILE_MAX = 2 * 1024 * 1024


def template_args(argv) -> list:
    """The chat template llama-server was told to use instead of the model's own: [(flag, value)], from
    `--chat-template X` and `--chat-template=X` (and the same with -file)."""
    argv = [str(a) for a in (argv or [])]
    out = []
    for i, a in enumerate(argv):
        flag, eq, value = a.partition("=")
        if flag in TEMPLATE_FLAGS:
            if not eq:
                value = argv[i + 1] if i + 1 < len(argv) else ""
            out.append((flag, value))
    return out


def _stat_sig(path) -> tuple:
    """(size, modified time) of a file; (None, None) when it cannot be asked."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return (None, None)
    return (st.st_size, st.st_mtime_ns)


def inspect_replacement(flag: str, value: str, rules: list) -> tuple:
    """The template given on the command line. -> (findings, checked): checked is False when it could not be read
    (then findings holds one warning that it was not checked)."""
    text, why = value, ""
    if flag.endswith("-file"):
        text = None
        try:
            size = os.stat(value).st_size
            if size > TEMPLATE_FILE_MAX:
                why = f"the file is larger than {TEMPLATE_FILE_MAX // 1048576} MB"
            else:
                text = Path(value).read_bytes().decode("utf-8")
        except (OSError, ValueError, UnicodeDecodeError) as e:
            why = f"the file could not be read ({e.__class__.__name__})"
    if text is None:
        return [{"id": "template-replaced", "severity": "warn", "key": flag, "snippet": "", "match": value[:200],
                 "what": f"llama-server uses the chat template from {flag} instead of the one in the model file, and "
                         f"it was not checked: {why}"}], False
    return _inspect_text(text, flag, rules), True


# --- Replies from the model --------------------------------------------------------------------------------------
def _tool(fn) -> dict:
    fn = fn if isinstance(fn, dict) else {}
    args = fn.get("arguments")
    return {"name": str(fn.get("name") or ""), "args": args if isinstance(args, str) else json.dumps(args or "")}


# Words that mark a tool call in any of the reply formats a client may use: OpenAI chat (tool_calls), the older OpenAI
# function_call, Anthropic Messages (tool_use, input_json_delta) and OpenAI Responses (function_call, and the
# response.function_call_arguments.* events). Replies without one of them are never looked at for calls.
CALL_WORDS = ("tool_calls", "function_call", "tool_use", "input_json_delta")


def _sse_lines(body) -> list:
    """The lines of a server-sent-events reply. They end at CR LF, LF or CR and at nothing else (the WHATWG rule).
    str.splitlines() also splits at U+2028, U+0085 and others, which JSON may hold unescaped inside a string: one such
    character in a tool call cut its line in two, and in log mode the call was not reported."""
    return re.split(r"\r\n|\n|\r", (body or b"").decode("utf-8", "replace"))


def _mentions_call(text: str) -> bool:
    return any(w in text for w in CALL_WORDS)


def _call(name, args) -> dict:
    return _tool({"name": name, "arguments": args})


def _blocks(value) -> list:
    return [b for b in value if isinstance(b, dict)] if isinstance(value, list) else []


def _reply_parts(data) -> tuple:
    """One decoded JSON reply -> (texts, calls), in any of the formats above."""
    texts, calls = [], []
    if not isinstance(data, dict):
        return texts, calls
    for ch in data.get("choices") or []:                              # OpenAI chat and /completion
        msg = ch.get("message") or {}
        texts += [t for t in (msg.get("content"), ch.get("text")) if isinstance(t, str)]
        calls += [_tool(tc.get("function")) for tc in msg.get("tool_calls") or []]
        if isinstance(msg.get("function_call"), dict):
            calls.append(_tool(msg["function_call"]))
    if isinstance(data.get("content"), str):
        texts.append(data["content"])
    if isinstance(data.get("output_text"), str):
        texts.append(data["output_text"])
    for b in _blocks(data.get("content")):                           # Anthropic Messages
        if b.get("type") == "tool_use":
            calls.append(_call(b.get("name"), b.get("input")))
        elif isinstance(b.get("text"), str):
            texts.append(b["text"])
    for item in _blocks(data.get("output")):                         # OpenAI Responses
        if item.get("type") == "function_call":
            calls.append(_call(item.get("name"), item.get("arguments")))
        for b in _blocks(item.get("content")):
            if isinstance(b.get("text"), str):
                texts.append(b["text"])
    return texts, calls


def _slot(calls: dict, key: tuple) -> dict:
    return calls.setdefault(key, {"name": "", "args": ""})


def _add(slot: dict, name, args) -> None:
    slot["name"] += name if isinstance(name, str) else ""
    slot["args"] += args if isinstance(args, str) else ""


def _event_parts(data, texts: list, calls: dict) -> bool:
    """One decoded streamed event -> its text and tool-call pieces added to texts and calls. -> does it carry any."""
    if not isinstance(data, dict):
        return False
    carries = False
    for ch in data.get("choices") or []:                              # OpenAI chat: tool indexes count from 0 in each choice
        delta = ch.get("delta") or {}
        texts += [t for t in (delta.get("content"), ch.get("text")) if isinstance(t, str)]
        for tc in delta.get("tool_calls") or []:
            fn = tc.get("function") or {}
            _add(_slot(calls, (str(ch.get("index", 0)), str(tc.get("index", 0)))), fn.get("name"), fn.get("arguments"))
            carries = True
        if isinstance(delta.get("function_call"), dict):              # the older form: one call per choice
            fn = delta["function_call"]
            _add(_slot(calls, (str(ch.get("index", 0)), "function_call")), fn.get("name"), fn.get("arguments"))
            carries = True
    if isinstance(data.get("content"), str):
        texts.append(data["content"])
    kind = data.get("type")
    if not isinstance(kind, str):
        return carries
    if kind == "content_block_start" and isinstance(data.get("content_block"), dict):      # Anthropic Messages
        b = data["content_block"]
        if b.get("type") == "tool_use":
            slot = _slot(calls, ("anthropic", str(data.get("index", 0))))
            _add(slot, b.get("name"), json.dumps(b["input"]) if b.get("input") else "")
            return True
        if isinstance(b.get("text"), str):
            texts.append(b["text"])
    elif kind == "content_block_delta" and isinstance(data.get("delta"), dict):
        d = data["delta"]
        if d.get("type") == "input_json_delta":
            _add(_slot(calls, ("anthropic", str(data.get("index", 0)))), "", d.get("partial_json"))
            return True
        if isinstance(d.get("text"), str):
            texts.append(d["text"])
    elif kind == "response.output_text.delta" and isinstance(data.get("delta"), str):      # OpenAI Responses
        texts.append(data["delta"])
    elif kind.startswith("response.function_call_arguments."):
        slot = _slot(calls, ("responses", str(data.get("output_index", data.get("item_id", 0)))))
        if kind.endswith(".done") and isinstance(data.get("arguments"), str):
            slot["args"] = data["arguments"]                        # the whole text replaces the pieces
        else:
            _add(slot, "", data.get("delta"))
        return True
    elif kind in ("response.output_item.added", "response.output_item.done") and isinstance(data.get("item"), dict):
        item = data["item"]
        if item.get("type") == "function_call":
            slot = _slot(calls, ("responses", str(data.get("output_index", item.get("id", 0)))))
            slot["name"] = item.get("name") if isinstance(item.get("name"), str) else slot["name"]
            if isinstance(item.get("arguments"), str) and item["arguments"]:
                slot["args"] = item["arguments"]
            return True
    elif kind == "response.completed" and isinstance(data.get("response"), dict):
        parts = _reply_parts(data["response"])[1]
        if parts and not any(k[0] == "responses" for k in calls):    # the items above were missing: take them from here
            for i, c in enumerate(parts):
                calls[("responses", f"completed{i}")] = c
        return bool(parts)
    return carries


def read_reply(body: bytes, streamed: bool, stopped: bool = False) -> tuple:
    """A reply, JSON or streamed -> (text, [tool calls], unreadable). unreadable: the reply has a tool-call word in
    it (CALL_WORDS) that could not be read as JSON, or is in a shape that could not be walked. Block mode holds and
    refuses such a reply: what cannot be read cannot be shown to be safe.
    stopped: the reply may end anywhere (a user pressed Stop), so a cut end is not called unreadable: the whole JSON
    reply, or a stream's last line when it has no line end."""
    body = body or b""
    texts, calls, unreadable = [], {}, False
    if not streamed:
        try:
            texts, found = _reply_parts(json.loads(body or b"null"))
            calls = dict(enumerate(found))
        except (ValueError, AttributeError, TypeError, RecursionError):
            unreadable = not stopped and _mentions_call(body.decode("utf-8", "replace"))
            texts, calls = [], {}
        return "\n".join(texts), list(calls.values()), unreadable
    lines = _sse_lines(body)
    for n, line in enumerate(lines, 1):
        payload = line[5:].strip() if line.startswith("data:") else "[DONE]"
        if payload == "[DONE]":
            continue
        try:
            _event_parts(json.loads(payload), texts, calls)
        except (ValueError, AttributeError, TypeError, RecursionError):
            unreadable = unreadable or (_mentions_call(payload) and not (stopped and n == len(lines)))
    return "".join(texts), list(calls.values()), unreadable


TOO_LONG = {"id": "too-long", "tool": "", "what": "The reply is longer than the guard can check, so it cannot be shown to be safe"}
TOO_LONG_CALL = {"id": "too-long", "tool": "", "what": "The tool call is too long to check, so it cannot be shown to be safe"}
UNREADABLE = {"id": "unreadable", "tool": "", "what": "The reply has a tool call that cannot be read, so it cannot be shown to be safe"}


def blocked_text(f: dict) -> str:
    """What the guard says about a tool call it stopped (the page's event, and the message the client gets)."""
    tool = f" ({f['tool']})" if f.get("tool") else ""
    return f"The guard blocked a tool call{tool}: {f['what']} (rule {f['id']}). It was not run."


def blocked_reply(findings: list, model: str, streamed: bool) -> bytes:
    """The reply that takes the place of a blocked one, in the form the client asked for: an assistant message that
    says which rule stopped which tool call, with no tool call in it. OpenAI-compatible, so any client shows it."""
    text = " ".join(dict.fromkeys(blocked_text(f) for f in findings))
    head = {"id": "chatcmpl-launchpad-guard", "created": int(time.time()), "model": model}
    if not streamed:
        return json.dumps(dict(head, object="chat.completion", choices=[{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": text}}],
                         usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})).encode("utf-8")
    chunks = [dict(head, object="chat.completion.chunk", choices=[{"index": 0, "finish_reason": None,
                   "delta": {"role": "assistant", "content": text}}]),
              dict(head, object="chat.completion.chunk", choices=[{"index": 0, "finish_reason": "stop", "delta": {}}])]
    return ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode("utf-8")


SSE_END = re.compile(rb"\r?\n\r?\n")        # what ends one server-sent event


def _has_tool_call(event: bytes) -> bool:
    """Does this server-sent event carry (a piece of) a tool call, in any format read above? One that mentions a
    tool-call word (CALL_WORDS) but cannot be read counts as yes: block mode holds what it cannot judge."""
    for line in _sse_lines(event):
        payload = line[5:].strip() if line.startswith("data:") else ""
        if not _mentions_call(payload):
            continue
        try:
            if _event_parts(json.loads(payload), [], {}):
                return True
        except (ValueError, AttributeError, TypeError, RecursionError):
            return True
    return False


def _model_of(request: bytes) -> str:
    """The model name a request asked for ("" when it names none or is not JSON)."""
    try:
        req = json.loads(request or b"{}")
    except (ValueError, RecursionError):
        return ""
    return req["model"] if isinstance(req, dict) and isinstance(req.get("model"), str) else ""


def _lock(f, on: bool) -> None:
    """Take (on) or give back the log for this open file alone, across processes: two setup pages are two
    processes, and reading the chain's tip then appending must be one step. Waits for the other writer; on Windows
    msvcrt gives up after about 10 seconds with OSError (the event then stays on the page only)."""
    if fcntl is not None:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX if on else fcntl.LOCK_UN)
    else:
        f.seek(LOCK_AT)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK if on else msvcrt.LK_UNLCK, 1)


# Windows cannot rename or replace a file that any process has open, this one included; macOS and Linux can. Rotation
# on Windows therefore closes its own handle first and, if another process has the log open, the rename is refused
# (PermissionError) and the rotation is skipped. Not verified on Windows here: tests flip this and inject the refusal.
_RENAME_OPEN_FILES = fcntl is not None


def _rename(src, dst) -> None:
    os.replace(src, dst)


def _remove(path) -> None:
    """Delete one of the log's own files (a rotated one, or a leftover of an interrupted rotation); absent is fine."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _same_file(f, path) -> bool:
    """Is the open file `f` still the file at `path` (not rotated away, not deleted)? A file index of 0 is "unknown"
    (some Windows file systems): then it is taken to be the same."""
    try:
        now, mine = os.stat(path), os.fstat(f.fileno())
    except OSError:
        return False
    if not now.st_ino or not mine.st_ino:
        return True
    return (now.st_dev, now.st_ino) == (mine.st_dev, mine.st_ino)


def _strings(value) -> list:
    """Every string inside decoded JSON, in order."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [s for v in value for s in _strings(v)] if isinstance(value, list) else []


def _call_text(call: dict) -> str:
    """What a tool call asks for, as text the rules can read. Arguments are JSON ({"command": "rm -rf ~"}): their
    string values are checked one per line, so quotes and escapes don't hide where a command ends. Arguments that are
    not JSON are checked as they are."""
    try:
        values = _strings(json.loads(call["args"])) or [call["args"]]
    except (ValueError, RecursionError):
        values = [call["args"]]
    return "\n".join([call["name"], *values])


# Field names for the one line each request leaves in the log follow the OpenTelemetry GenAI semantic conventions
# (gen_ai.operation.name, gen_ai.provider.name, gen_ai.request.model, gen_ai.usage.*). Those conventions are in
# Development status: names may change. prompt_text and reply_text (LP_GUARD_LOG_CONTENT=1) are this project's own
# names, not the spec's structured gen_ai.input.messages / gen_ai.output.messages.
OPERATIONS = {"chat": ("/chat/completions",), "text_completion": ("/completion", "/completions"),
              "embeddings": ("/embedding", "/embeddings"),
              # llama-server's native decision models (POST /v1/systemone): typed answers, no chat and no text
              "decision": ("/systemone",)}


def operation_of(path: str) -> str:
    """The GenAI operation an endpoint stands for ("" for one that is none, such as /tokenize: never guessed)."""
    path = path.partition("?")[0].rstrip("/")
    return next((op for op, ends in OPERATIONS.items() if path.endswith(ends)), "")


def _count(value):
    return value if type(value) is int and value >= 0 else None       # a whole number, not True and not text


def _usage_of(data) -> tuple:
    """(prompt tokens, generated tokens) in one reply object, None for what it does not say. OpenAI replies give
    usage; /completion gives tokens_evaluated and tokens_predicted; llama-server's timings count the same tokens."""
    if not isinstance(data, dict):
        return None, None
    usage, timings = (data[k] if isinstance(data.get(k), dict) else {} for k in ("usage", "timings"))
    pick = lambda *values: next((v for v in values if v is not None), None)         # noqa: E731
    return (pick(_count(usage.get("prompt_tokens")), _count(usage.get("input_tokens")), _count(data.get("tokens_evaluated")),
                 _count(timings.get("prompt_n"))),
            pick(_count(usage.get("completion_tokens")), _count(usage.get("output_tokens")), _count(data.get("tokens_predicted")),
                 _count(timings.get("predicted_n"))))


def parse_usage(body: bytes, streamed: bool) -> tuple:
    """(prompt tokens, generated tokens) a reply reports; a streamed reply reports them in its last chunk that has any."""
    pieces = [line[5:].strip() for line in _sse_lines(body) if line.startswith("data:")] \
        if streamed else [(body or b"").decode("utf-8", "replace")]
    found = (None, None)
    for piece in pieces:
        try:
            got = _usage_of(json.loads(piece))
        except (ValueError, RecursionError):
            continue
        found = tuple(new if new is not None else old for new, old in zip(got, found))
    return found


def parse_speed(body: bytes, streamed: bool):
    """Tokens per second of a reply, as llama-server itself measured it (timings.predicted_per_second; in a streamed
    reply, the last chunk that has it), rounded to one decimal. None when the reply does not say or says something that
    is not a positive finite number: the guard never works a speed out itself."""
    pieces = [line[5:].strip() for line in _sse_lines(body) if line.startswith("data:")] \
        if streamed else [(body or b"").decode("utf-8", "replace")]
    found = None
    for piece in pieces:
        try:
            data = json.loads(piece)
        except (ValueError, RecursionError):
            continue
        timings = data.get("timings") if isinstance(data, dict) else None
        value = timings.get("predicted_per_second") if isinstance(timings, dict) else None
        if type(value) in (int, float) and 0 < value < float("inf"):
            found = round(float(value), 1)
    return found


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mac(key: bytes, text: str) -> str:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


def _key_path(log) -> Path:
    """The key of a log: a file of its own next to it, never written into the log."""
    log = Path(log)
    return log.with_name(log.name + ".key")


def alerts_path(log) -> Path:
    """The copy of every warning and alert, beside the log: request lines never go into it, so a flood of requests
    that rotates the log's files away cannot take an alert with it (ALERTS_MAX_BYTES, one older file kept)."""
    log = Path(log)
    return log.with_name(log.name + ".alerts")


def _tip_path(log) -> Path:
    """The end marker of a log: how many lines it has and the mac of the last one, signed with the key."""
    log = Path(log)
    return log.with_name(log.name + ".tip")


def _load_key(log):
    """-> the log's key (32 bytes) or None when there is no usable key file. Never creates one."""
    try:
        raw = bytes.fromhex(_key_path(log).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None
    return raw if len(raw) == KEY_BYTES else None


def _make_key(log):
    """-> the log's key; made now (mode 0600, owner only, on macOS and Linux) when there is none. Two processes starting
    together: the one that loses the O_EXCL race reads the key the other made. Raises OSError when no key can be had."""
    key = _load_key(log)
    if key is not None:
        return key
    path = _key_path(log)
    new = secrets.token_bytes(KEY_BYTES)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        for _ in range(20):             # the winner may not have written it yet
            key = _load_key(log)
            if key is not None:
                return key
            time.sleep(0.05)
        raise OSError(f"the key file {path} exists but holds no key")
    with os.fdopen(fd, "wb") as f:
        f.write(new.hex().encode("ascii") + b"\n")
    return new


def _tip(tail: bytes) -> str:
    """The hash on the last line of the log's end, or "" (an empty log starts a new chain; so does an unreadable last
    line, but verify_log then reports that line as broken: the chain is never silently restarted)."""
    lines = tail.splitlines()
    try:
        entry = json.loads(lines[-1]) if lines else {}
    except (ValueError, RecursionError):
        return ""
    return entry.get("hash", "") if isinstance(entry, dict) and isinstance(entry.get("hash"), str) else ""


def _tip_tag(key: bytes, lines: int, mac: str) -> str:
    return _mac(key, f"tip {lines} {mac}")


def _read_tip(log, key):
    """-> (lines, mac) from the end marker, or None when it is missing, unreadable or its tag does not fit the key."""
    try:
        data = json.loads(_tip_path(log).read_text(encoding="utf-8"))
        lines, mac, tag = data["lines"], data["mac"], data["tag"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    if type(lines) is not int or lines < 1 or not isinstance(mac, str) or not isinstance(tag, str) or key is None:
        return None
    return (lines, mac) if hmac.compare_digest(tag.encode("utf-8"), _tip_tag(key, lines, mac).encode("ascii")) else None


def _write_tip(log, key: bytes, lines: int, mac: str) -> None:
    """Replace the end marker in one step (a temporary file, then rename), so a reader sees the old one or the new one."""
    path = _tip_path(log)
    tmp = path.with_name(path.name + ".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(tmp, flags, 0o600), "w", encoding="utf-8") as f:
        f.write(json.dumps({"lines": lines, "mac": mac, "tag": _tip_tag(key, lines, mac)}, sort_keys=True) + "\n")
    _rename(tmp, path)


LOG_LIMIT = ("Each line is signed with a key kept in a file beside the log (.key), and a small end marker (.tip) keeps "
             "the number of lines and the last signature. So a line that was changed, added or removed, and lines "
             "cut off the end, show. The page checks the current file every 2 seconds, and all the files against each "
             "other when it loads and on Check now. The key sits in your own account like the log does: a program "
             "running as you can read both and write a log that passes, so this stops edits by anything that can "
             "write the log but not read the key, and makes silent cutting visible. It is not proof against you or "
             "your account. A log written by an older version has no signatures: it is read, and marked as older and "
             "unsigned, not as verified. The log is cut into "
             f"files of at most {LOG_MAX_BYTES // 1048576} MB: the current one and {LOG_KEEP} older files are kept "
             f"({LOG_MAX_BYTES // 1048576 * (LOG_KEEP + 1)} MB at most), and the lines in an older file that was "
             "deleted can no longer be shown. Only a copy kept somewhere else shows what was deleted.")

KIND_TEXT = {"empty": "The log is empty.",
             "keyed": "Every line is signed and the end marker fits.",
             "unkeyed": "Older, unsigned log: it is not marked as changed, but nothing in it can be verified."}


def _is_rotation(entry) -> bool:
    """A log entry that says "this file continues an older one": the only kind of line that may be first in a file and
    have a "prev" that is not empty."""
    return (isinstance(entry, dict) and entry.get("kind") == "rotate" and isinstance(entry.get("continues"), str)
            and isinstance(entry.get("prev"), str))


def verify_log(path, key_log=None) -> tuple:
    """-> (unbroken, lines checked, where it breaks). Each line holds the mac of the line before it ("prev") and its
    own ("hash": HMAC-SHA256 over the rest of the line, with the key in the log's .key file), so editing, adding or
    removing a line breaks the chain from there, and so does a line that is not signed after one that is. The end
    marker (.tip) shows lines cut from the end. A log of lines from before the key existed (a SHA-256 chain with no
    key) is read and passes as unbroken, but is not "keyed": see log_kind. The first line may be a rotation entry
    whose "prev" is the last hash of an older file; this checks that file alone (verify_chain checks the files
    against each other). `key_log`: the log whose key signed these lines, when `path` is a copy of it or one of its
    older files (default: `path` itself)."""
    return _walk(path, _load_key(key_log or path), tip=key_log is None)[:3]


def log_kind(path, key_log=None) -> str:
    """"empty", "keyed" (has signed lines, so verify_log checked them) or "unkeyed" (an older log with none)."""
    return _walk(path, _load_key(key_log or path), tip=False)[6]


def _walk(path, key, tip=True) -> tuple:
    """-> (unbroken, lines checked, where it breaks, the first line's "prev", whether the first line is a rotation
    entry, the last line's hash, kind): verify_log's answer and what verify_chain needs to join files. `tip`: also
    check the end marker (only the current file has one)."""
    try:
        lines = Path(path).read_bytes().decode("utf-8").splitlines()
    except FileNotFoundError:
        why = _tip_problem(path, key, "empty", 0, "", None) if tip else ""
        return not why, 0, why, "", False, "", "empty"
    except (OSError, UnicodeDecodeError) as e:
        return False, 0, f"the log could not be read ({e.__class__.__name__})", "", False, "", "empty"
    prev, first_prev, rotated, keyed = "", "", False, False
    for n, line in enumerate(lines, 1):
        prev, why, is_keyed = _check_line(n, line, prev, key, keyed)
        keyed = keyed or is_keyed
        if why:
            return False, n - 1, why, first_prev, rotated, "", "keyed" if keyed else "unkeyed"
        if n == 1:
            entry = json.loads(line)        # parsed once already by _check_line, so this cannot fail
            rotated = _is_rotation(entry)
            first_prev = entry["prev"] if rotated else ""
    kind = "empty" if not lines else "keyed" if keyed else "unkeyed"
    why = _tip_problem(path, key, kind, len(lines), prev, lambda i: lines[i]) if tip else ""
    if why:
        return False, len(lines), why, first_prev, rotated, "", kind
    return True, len(lines), "", first_prev, rotated, prev, kind


def _tip_problem(path, key, kind: str, total: int, last: str, line_at) -> str:
    """"" when the end marker fits the log (`total` lines, the last one's hash `last`; line_at(i) is line i, counted
    from 0), else what is wrong. A log with signed lines needs its marker; one with none must not have one."""
    exists = _tip_path(path).exists()
    if not exists:
        if kind == "unkeyed" and key is not None:   # the key is made by the first line written, which it signs
            return "the log has no signed lines, but a key lies beside it: it was replaced by an unsigned log"
        return ("the end marker (.tip) is missing, so lines cut off the end could not be shown"
                if kind == "keyed" else "")
    if key is None:
        return "cannot verify: key missing"
    got = _read_tip(path, key)
    if got is None:
        return "the end marker (.tip) was changed or cannot be read"
    count, mac = got
    if kind != "keyed":
        return (f"the log has no signed lines, but its end marker says it had {count}: it was cut off or rewritten")
    if total < count:
        return f"lines were cut off the end of the log: it has {total}, the end marker says at least {count}"
    if count == total:
        seen = last
    else:
        try:
            seen = json.loads(line_at(count - 1)).get("hash")
        except (ValueError, AttributeError, IndexError, TypeError):
            seen = None
    if seen != mac:
        return f"line {count} is not the one the end marker recorded: the end of the log was changed"
    return ""


def _check_line(n: int, line: str, prev: str, key=None, keyed_before: bool = False) -> tuple:
    """-> (this line's hash, "", whether it is signed) if line n is a good link after `prev`, else ("", what is wrong,
    False). One place for the rule, shared by verify_log and LogVerifier. Line 1 may be a rotation entry: its "prev"
    comes from the older file, so it is not compared with `prev` (it is still hashed, and verify_chain compares it
    with the older file). A signed line needs the key ("cannot verify: key missing" without it). An unsigned line
    after a signed one is refused: a line cannot be added by hashing it with the SHA-256 of the one before."""
    try:
        entry = json.loads(line)
        given = entry.pop("hash")
    except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
        return "", f"line {n} is not a guard log entry", False
    if not isinstance(given, str):
        return "", f"line {n} is not a guard log entry", False
    signed = entry.get("keyed") is True
    before = entry.get("prev") if n == 1 and _is_rotation(entry) else prev
    text = json.dumps(entry, sort_keys=True)
    if signed:
        if key is None:
            return "", "cannot verify: key missing", False
        good = hmac.compare_digest(given.encode("utf-8"), _mac(key, text).encode("ascii"))
    elif keyed_before:
        return "", f"line {n} is not signed, but the lines before it are: it was added or rewritten", False
    else:
        good = given == _sha256(text)
    if entry.get("prev") != before or not good:
        return "", f"line {n} was changed, or a line before it was removed", False
    return given, "", signed


def _rotated(path, n: int) -> Path:
    """The n-th older file of a log: .launchpad-guard.log.1 is the newest."""
    path = Path(path)
    return path.with_name(f"{path.name}.{n}")


def _log_files(path, keep: int) -> list:
    """The log's files that exist, oldest first, the current one last."""
    path = Path(path)
    return [p for p in [_rotated(path, n) for n in range(keep, 0, -1)] + [path] if p.exists()]


def verify_chain(path, keep=None, key_log=None) -> tuple:
    """-> (unbroken, lines checked, where it breaks, note): verify_log on each kept file, oldest first, and each
    file's rotation entry against the last hash of the file before it. `keep`: how many older files to look for
    (LOG_KEEP). When the oldest file left starts with a rotation entry, its older file was deleted after LOG_KEEP
    rotations: that is said in `note` (a plain fact, not a break); the chain then starts there. The end marker is
    checked for the current file only. `key_log`: see verify_log."""
    files = _log_files(path, LOG_KEEP if keep is None else keep)
    key = _load_key(key_log or path)
    total, older, last, note = 0, None, "", ""
    for p in files:
        ok, count, why, first_prev, rotated, tip, _kind = _walk(p, key, tip=key_log is None and Path(p) == Path(path))
        total += count
        if not ok:
            return False, total, f"{p.name}: {why}", ""
        if older is None:
            if rotated:
                note = (f"Older files were deleted (the newest {LOG_KEEP if keep is None else keep} are kept), so the "
                        f"chain starts at {p.name}, not at the first line ever written.")
        elif not rotated:
            return False, total, f"{p.name} does not continue {older.name}: it does not start with a rotation entry", ""
        elif first_prev != last:
            return False, total, (f"{p.name} does not continue {older.name}: lines at the end of {older.name} were "
                                  "removed or added, or one of the two files was replaced"), ""
        older, last = p, tip
    if not files and key_log is None:       # no log at all: an end marker left behind says it was deleted
        why = _tip_problem(path, key, "empty", 0, "", None)
        if why:
            return False, 0, why, ""
    return True, total, "", note


class LogVerifier:
    """verify_log() for a page that asks every 2 s: the same answer, but only the lines added since the last good
    check are parsed and checked. Every call still hashes the bytes already checked (one SHA-256 over the file, far
    cheaper than parsing each line), so an edit anywhere is found on the very next call. `kind` is log_kind() of the
    file as of the last call."""

    def __init__(self):
        self.lock = threading.Lock()
        self.point = None       # (path, offset, sha256 of data[:offset], lines in it, hash of the last of them, key id, signed)
        self.parsed = 0         # lines parsed by the last check (for tests)
        self.kind = "empty"     # "empty", "keyed" or "unkeyed" (log_kind)

    def check(self, path) -> tuple:
        """-> exactly what verify_log(path) returns for the file as it is now."""
        with self.lock:
            self.parsed = 0
            key = _load_key(path)
            kid = hashlib.sha256(key).hexdigest() if key else ""
            try:
                data = Path(path).read_bytes()
            except FileNotFoundError:
                self.point, self.kind = None, "empty"
                why = _tip_problem(path, key, "empty", 0, "", None)
                return not why, 0, why
            except OSError as e:
                self.point = None
                return False, 0, f"the log could not be read ({e.__class__.__name__})"
            start, k0, prev, keyed = 0, 0, "", False
            view, h = memoryview(data), hashlib.sha256()     # h: hash of data[:start], so the new checkpoint costs one pass
            p = self.point
            if p and p[0] == str(path) and p[5] == kid and len(data) >= p[1]:
                h.update(view[:p[1]])
                if h.hexdigest() == p[2]:
                    start, k0, prev, keyed = p[1], p[3], p[4], p[6]  # data[:start] is the bytes already checked, ends at a "\n"
                else:
                    h = hashlib.sha256()
            try:
                lines = data[start:].decode("utf-8").splitlines()
                end = data.rfind(b"\n") + 1             # an unterminated last line (a writer mid-append) is not kept
                # data[start:end] ends with "\n", a hard line break, so the lines of data[start:] are those of
                # data[start:end] followed by those of data[end:]: the kept count is the difference.
                keep = len(lines) - len(data[end:].decode("utf-8").splitlines()) if end > start else 0
            except UnicodeDecodeError as e:
                return False, 0, f"the log could not be read ({e.__class__.__name__})"
            kept_prev, kept_keyed = prev, keyed
            for i, line in enumerate(lines):
                self.parsed += 1
                prev, why, signed = _check_line(k0 + i + 1, line, prev, key, keyed)
                keyed = keyed or signed
                if why:
                    self.point = None
                    return False, k0 + i, why
                if i + 1 == keep:
                    kept_prev, kept_keyed = prev, keyed
            if end > start:
                h.update(view[start:end])
                self.point = (str(path), end, h.hexdigest(), k0 + keep, kept_prev, kid, kept_keyed)
            total = k0 + len(lines)
            self.kind = "empty" if not total else "keyed" if keyed else "unkeyed"
            why = _tip_problem(path, key, self.kind, total, prev,
                               lambda i: data.decode("utf-8", "replace").splitlines()[i])
            return not why, total, why


def log_summary(path, keep=None) -> str:
    """One plain line about the log, for a terminal: whether it checks out, and if not, where it breaks. Reads the
    files and writes nothing. A log with no file yet is not a problem."""
    ok, lines, why, _note = verify_chain(path, keep)
    if not ok:
        return f"Guard log: PROBLEM: {why}. Someone may have changed the log: see the Guard page (docs/guides/security.md)."
    kind = log_kind(path)
    if not lines:
        return "Guard log: new, nothing to check yet."
    if kind == "unkeyed":
        return (f"Guard log: older log, {lines} lines with no signatures: read, not verified. "
                "New lines are signed.")
    return f"Guard log: ok, {lines} lines checked, signed, and the end marker fits."


GUARD_OFF_TEXT = "guard turned off for this run (LP_GUARD=0)"


def record_guard_off(path=None) -> None:
    """Leave a warn entry in the log that a run was started with the guard off, so the log shows the gap. Never raises:
    a log that cannot be written is reported by Guard.log_error and must not stop the run."""
    try:
        Guard(path or log_path(), writer="serve").record("warn", "session", GUARD_OFF_TEXT)
    except OSError:
        pass


# --- The guard ---------------------------------------------------------------------------------------------------
class Guard:
    """What the guard has seen. All state lives here and status() is safe to call at any time."""

    def __init__(self, log_file=None, rules=None, system="", which=None, run=None, mode=None, writer="",
                 max_bytes=None, keep=None, clock=time.monotonic):
        self.clock = clock                  # seconds, for saw_get's GET_EVERY (a test gives its own)
        self.gets = {}                      # {(path, status): [when its last line was written, GETs since, client]}
        self.writer = writer                # "guard_run" for the terminal's guard: stamped on every line it writes
        self.max_bytes = LOG_MAX_BYTES if max_bytes is None else max_bytes   # the log is cut before it passes this
        self.keep = max(1, LOG_KEEP if keep is None else keep)               # older files kept: .1 (newest) .. .keep
        self.rotate_error = ""              # set while a write could not rotate; shown as log_error
        self.log_file = Path(log_file) if log_file else log_path()
        self.rot_lock_file = self.log_file.with_name(self.log_file.name + ".lock")   # see _rotation_lock
        self.mode = mode if mode in MODES else guard_mode()      # "log" or "block" (LP_GUARD_MODE)
        self.log_content = os.environ.get("LP_GUARD_LOG_CONTENT") == "1"   # keep the start of prompts and replies too
        self.rules = load_rules() if rules is None else rules
        self._system, self.which, self.run = system, which, run
        self.app_keys = {}                  # {key: app name} of installed external apps; names a client only
        self.lock = threading.Lock()
        self.key = None                     # the log's HMAC key, loaded or made at the first write (_make_key)
        self.verifier = LogVerifier()       # the log page's check of the chain, which only reads new lines
        self.events = collections.deque(maxlen=MAX_EVENTS)
        self.activity = collections.deque(maxlen=MAX_ACTIVITY)
        self.counts = {s: 0 for s in SEVERITIES}
        self.seen = set()                   # what was already reported, so a lasting problem is one event
        self.network, self.model, self.log_error = {}, {}, ""
        self.exporter = None                # TraceExporter (start_traces): each exchange as a trace for MLflow

    @property
    def system(self) -> str:
        return self._system() if callable(self._system) else self._system

    def record(self, severity: str, kind: str, text: str, **detail) -> dict:
        """Keep the event for the page and append it to the log. Under an OS lock on the log, the tip of the chain
        is read from the file itself and the line appended, so two setup pages sharing one log (the second fell
        forward to another port) keep a single chain."""
        event = {"time": time.time(), "severity": severity, "kind": kind, "text": text, **detail}
        with self.lock:
            self.events.append(event)
            self.counts[severity] += 1
            self._write(event)
            if severity in ("alert", "warn"):
                self._copy_alert(event)
        return event

    def _copy_alert(self, event: dict) -> None:
        """Append a warning or an alert to alerts_path (the caller holds self.lock). A copy for reading, not a second
        chain: the signed log stays the record. A failure here never touches the log."""
        path = alerts_path(self.log_file)
        line = (json.dumps(dict(event, writer_pid=os.getpid()), sort_keys=True, default=str) + "\n").encode("utf-8")
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
        try:
            if path.exists() and path.stat().st_size + len(line) > ALERTS_MAX_BYTES:
                _rename(path, alerts_path(self.log_file).with_name(path.name + ".1"))
            with os.fdopen(os.open(path, flags, 0o600), "ab") as f:
                f.write(line)
        except OSError:
            pass

    def _write(self, event: dict) -> None:
        """Append one line to the log (the caller holds self.lock). The line gets the writer's process id as
        "writer_pid" ("pid" in an event is the watched llama-server's), and a Guard made with writer="guard_run" adds
        "writer": "guard_run", so the Guard page can tell its own lines (and an older setup page's, whose process id
        is gone) from those of a model started in a terminal (elsewhere()). A line that would take the log past its
        cap goes into a new file (_rotate), whose first line chains to the old file's last."""
        self.rotate_error = ""
        try:
            if self.log_file == ROOT / "logs" / LOG_NAME:
                self.log_file.parent.mkdir(mode=0o700, exist_ok=True)
            try:
                self.key = _make_key(self.log_file)
            except OSError as e:        # no key: the line is written unsigned, and verify_log says so from there on
                self.key = None
                self.rotate_error = f"The guard log key {_key_path(self.log_file)} could not be made ({e}); lines are not signed."
            f = self._open_locked()
            try:
                f.seek(0, os.SEEK_END)
                if not f.tell() and self.log_file.with_name(self.log_file.name + ".rotating").exists():
                    # An empty log while `.rotating` exists: another process has renamed the log away and not yet opened
                    # its new one. Let it finish (it writes the rotation entry first), then write after it.
                    f.close()
                    try:
                        self._rotation_lock().close()
                    except OSError:
                        pass
                    f = self._open_locked()
                rotate = True
                while True:
                    size, tip, line = self._end_of(f, event)
                    if rotate and self._full(size, line):
                        rotate = False                  # once per write: a refused rotation is tried again next time
                        f, done = self._rotate(f, event)
                        if done:
                            self._anchor(f, "", None)
                            break
                        continue                        # the file may be another one now: read its end again
                    f.write(line)
                    f.flush()
                    self._anchor(f, tip, line)
                    break
            finally:
                f.close()
            self.log_error = self.rotate_error
        except OSError as e:
            self.log_error = f"The guard log {self.log_file} could not be written ({e}); events are kept on the page only."

    def _anchor(self, f, prev: str, line) -> None:
        """Write the end marker (.tip) for the log `f` (open and locked, `line` just appended after the line whose hash
        was `prev`; line None: the file is a new one, count it). In the usual case the marker is read, found to end at
        `prev`, and moved on by one line. When it does not (it is missing, or the log is not what it recorded), the
        file is counted, and the marker is only replaced where that is no cover-up: the log is new or was unsigned
        before this line, or it is longer than the marker says and still holds the line the marker recorded. A log
        that was cut stays cut in the marker, so the next check still shows it."""
        key = self.key
        if key is None:
            return
        try:
            got = _read_tip(self.log_file, key)
            if line is not None and got and got[1] == prev:
                count, mac = got[0] + 1, json.loads(line.strip().splitlines()[-1])["hash"]
            else:
                if line is None:        # a rotation: `f` is the full file just rotated away; the new one is read by name
                    lines = self.log_file.read_bytes().decode("utf-8", "replace").splitlines()
                else:
                    f.seek(0)
                    lines = f.read().decode("utf-8", "replace").splitlines()
                count, mac = len(lines), json.loads(lines[-1])["hash"]
                if line is not None:
                    if got is None:
                        fresh = count < 2 or json.loads(lines[-2]).get("keyed") is not True
                    else:
                        fresh = got[0] <= count and json.loads(lines[got[0] - 1]).get("hash") == got[1]
                    if not fresh:
                        return
            _write_tip(self.log_file, key, count, mac)
        except (OSError, ValueError, KeyError, IndexError, AttributeError, RecursionError) as e:
            self.rotate_error = self.rotate_error or f"The guard log's end marker could not be written ({e})."

    def _end_of(self, f, event: dict) -> tuple:
        """-> (size of the open log, the hash its last line carries, the bytes that would be appended for `event`)."""
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - TIP_BYTES))
        tail = f.read()
        # A last line that cannot be read (cut short, damaged) has no hash to chain to: the new line starts a chain of
        # its own ("" in prev) and goes on a line of its own, so verify_log still reports the damage at the unreadable
        # line instead of the chain looking whole again.
        tip = _tip(tail)
        return size, tip, (b"" if tail[-1:] in (b"", b"\n") else b"\n") + self._line(event, tip)

    def _full(self, size: int, line: bytes) -> bool:
        """Would appending `line` take the log past its cap? Not before the file is half full: a line longer than the
        cap must not rotate on every write."""
        return size >= self.max_bytes // 2 and size + len(line) > self.max_bytes

    def _line(self, event: dict, prev: str) -> bytes:
        """One log line (with its newline) for `event`, chained to the line whose hash is `prev`."""
        entry = dict(event, writer_pid=os.getpid(), prev=prev, **({"writer": self.writer} if self.writer else {}))
        key = getattr(self, "key", None)
        if key is not None:
            entry["keyed"] = True               # inside the signed text: an unsigned line cannot pass for a signed one
            entry["hash"] = _mac(key, json.dumps(entry, sort_keys=True))
        else:
            entry["hash"] = _sha256(json.dumps(entry, sort_keys=True))
        return (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")

    def _open_locked(self):
        """The log, opened for appending and locked, and known to be the file at log_file now. Another process may
        have rotated the log while this one waited for the lock: the open file is then an older file, so it is
        closed and the log opened again (a line must never go to a file that has been rotated away)."""
        flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
        for _ in range(OPEN_TRIES):
            f = os.fdopen(os.open(self.log_file, flags, 0o600), "ab+")     # a new log: owner only
            try:
                _lock(f, True)
                if _same_file(f, self.log_file):
                    return f
            except BaseException:
                f.close()
                raise
            f.close()
        raise OSError(f"the log was replaced {OPEN_TRIES} times in a row while waiting for it")

    def _rotation_line(self, tip: str) -> bytes:
        name = _rotated(self.log_file, 1).name
        return self._line({"time": time.time(), "severity": "info", "kind": "rotate", "continues": name,
                           "text": f"The log reached {self.max_bytes:,} bytes and was cut here: this file continues "
                                   f"{name} (the number goes up as newer files are made)."}, tip)

    def _rotation_lock(self):
        """The lock every rotation is done under, in a file of its own beside the log (`.lock`, never renamed or
        deleted: the log's own lock goes with the file when it is renamed, and the Windows variant gives it up before
        renaming). Lock order, always: rotation lock first, then a log lock, never the reverse. A writer that finds the
        log full therefore closes the log (giving up its lock) before asking for this one, and looks again at the
        file it opens once it has it. Nobody holding a log lock waits for this lock, so the two cannot deadlock."""
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
        r = os.fdopen(os.open(self.rot_lock_file, flags, 0o600), "ab+")
        try:
            _lock(r, True)
        except BaseException:
            r.close()
            raise
        return r

    def _rotate(self, f, event: dict) -> tuple:
        """The log (open and locked as `f`) is full: make a new file whose first line is a "rotate" entry chained to
        the full file's last hash, followed by `event`, and keep the full file as `.1` (older ones move up to `.keep`,
        the one after that is deleted). -> (the file to go on with, whether `event` is already written). All of it,
        finishing an interrupted rotation included, happens under the rotation lock, and only if the file that is the
        log once the lock is held is still full (another process may have rotated while this one waited). If the rename
        is refused (Windows: another process has the log open), or the lock cannot be had, nothing changes: the caller
        appends to the full log, and the next write tries again."""
        f.close()
        try:
            r = self._rotation_lock()
        except OSError as e:
            self._refused(e)
            return self._open_locked(), False
        try:
            f = self._open_locked()
            size, tip, line = self._end_of(f, event)
            if not self._full(size, line):
                return f, False
            if _RENAME_OPEN_FILES:
                done = self._rotate_in_place(event, tip)
                if done is not None:
                    return f, done
            return self._rotate_closed(f, event)    # also where a hard link cannot be made (FAT, some network shares)
        finally:
            r.close()

    def _rotate_in_place(self, event: dict, tip: str):
        """-> True or False (written or refused), or None when no hard link can be made. macOS and Linux. The new file
        is written whole under a temporary name, the full file gets a second name
        (a hard link), then the new file takes the log's name in one step: at no moment is there no file at log_file,
        so a process that opens the log meanwhile gets either the old file (and, finding it rotated when it has the
        lock, opens the new one) or the new one, never a third. The caller holds the old file's lock throughout, and
        this holds the new file's lock from before it gets its name until the older files have been renamed: nobody
        can write to the new file, let alone rotate it, while the numbers are being shifted (two rotations shifting at
        once lost a file in a stress run)."""
        rot = self.log_file.with_name(self.log_file.name + ".rotating")
        new = self.log_file.with_name(self.log_file.name + ".new")
        if rot.exists():                    # a rotation that was interrupted: finish it first
            self._shift(rot)
            if rot.exists():
                return False
        g, linked = None, False
        try:
            _remove(new)
            first = self._rotation_line(tip)
            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_APPEND | getattr(os, "O_BINARY", 0)
            g = os.fdopen(os.open(new, flags, 0o600), "ab+")
            _lock(g, True)
            g.write(first + self._line(event, json.loads(first)["hash"]))
            g.flush()
            try:
                os.link(self.log_file, rot)
            except OSError:                 # no hard links here (FAT, exFAT, some network shares): use the other way
                g.close()
                _remove(new)
                return None
            linked = True
            _rename(new, self.log_file)
        except OSError as e:
            if g is not None:
                g.close()
            for p in (new, rot) if linked else (new,):
                try:
                    _remove(p)
                except OSError:
                    pass
            self._refused(e)
            return False
        try:
            self._shift(rot)
        finally:
            g.close()
        return True

    def _rotate_closed(self, f, event: dict) -> tuple:
        """Windows: a process cannot rename a file it has open itself, so this one closes the log (giving up its lock)
        and renames it. That works only when no other process has it open; if one has, the rename is refused and the
        log is opened again. Having renamed it, nobody can append to it, so its last hash is read now (a line written
        between the close and the rename is in it). If another process creates the new file first, this one's line
        goes there without a rotation entry, and verify_chain says that file does not continue the older one."""
        rot = self.log_file.with_name(self.log_file.name + ".rotating")
        if rot.exists():                    # a rotation that was interrupted: finish it first
            self._shift(rot)
            if rot.exists():
                return f, False
        f.close()
        try:
            _rename(self.log_file, rot)
        except OSError as e:
            self._refused(e)
            return self._open_locked(), False
        f = self._open_locked()             # the new file, locked until the older files are renamed (see above)
        try:
            with rot.open("rb") as old:
                old.seek(0, os.SEEK_END)
                old.seek(max(0, old.tell() - TIP_BYTES))
                tip = _tip(old.read())
        except OSError:
            tip = ""
        f.seek(0, os.SEEK_END)
        done = not f.tell()
        if done:
            first = self._rotation_line(tip)
            f.write(first + self._line(event, json.loads(first)["hash"]))
            f.flush()
        self._shift(rot)
        return f, done

    def _shift(self, rot) -> None:
        """Make `rot`, the file just rotated away, `.1`: older files move up one number and the one past `keep` goes."""
        if not rot.exists():                # another process finished this rotation already (an interrupted one)
            return
        try:
            _remove(_rotated(self.log_file, self.keep))
            for n in range(self.keep - 1, 0, -1):
                if _rotated(self.log_file, n).exists():
                    _rename(_rotated(self.log_file, n), _rotated(self.log_file, n + 1))
            _rename(rot, _rotated(self.log_file, 1))
        except OSError as e:
            self.rotate_error = (f"The guard log was cut, but its older files could not be renamed ({e}); the newest "
                                 f"older one is {rot}.")

    def _refused(self, e: OSError) -> None:
        self.rotate_error = (f"The guard log is over its size limit ({self.max_bytes:,} bytes) and could not be rotated "
                             f"({e}); lines are still added to it, and rotating is tried again on the next write.")

    def elsewhere(self, limit: int = ELSEWHERE) -> list:
        """The last `limit` lines of the log that guard_run.py processes wrote (a model started with launchpad serve or
        serve runs its own guard), oldest first, without the chain's bookkeeping and without the prompt and reply
        text (the page shows neither). Lines of other writers, such as an earlier setup page, are not listed. Only the
        end of the log is read (ELSEWHERE_BYTES), so a big log costs nothing; a line that is not a log entry is
        skipped, and so is a "get" line: polling must not push the requests out of the list."""
        try:
            with self.log_file.open("rb") as f:
                f.seek(0, os.SEEK_END)
                start = max(0, f.tell() - ELSEWHERE_BYTES)
                f.seek(start)
                tail = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            return []
        found = []
        for line in tail[1:] if start else tail:           # the first line of a cut read is a piece
            try:
                entry = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if (isinstance(entry, dict) and entry.get("writer") == "guard_run" and type(entry.get("writer_pid")) is int
                    and entry["writer_pid"] != os.getpid() and entry.get("kind") != "get"):
                found.append({k: v for k, v in entry.items() if k not in ("prev", "hash", "keyed", "prompt_text", "reply_text")})
        return found[-limit:]

    def _once(self, key, severity: str, kind: str, text: str, **detail) -> None:
        with self.lock:
            fresh = key not in self.seen
            self.seen.add(key)
        if fresh:
            self.record(severity, kind, text, **detail)

    def check_network(self, pid: int, program: str = "llama-server") -> dict:
        """Judge every socket of process pid. program names it in the words and on each finding (default llama-server,
        whose messages stay as they were). Only llama-server's snapshot is the one status() shows as "network"."""
        conns, looked = connections(pid, self.system, self.which, self.run)
        snap = {"pid": pid, "checked": time.time(), "connections": None, "looked": looked}
        if program != "llama-server":
            snap["program"] = program
        extra = {} if program == "llama-server" else {"program": program}
        if conns is None:
            self._once(("unchecked", pid), "warn", "network",
                       f"Could not list {program}'s network connections, so they are not being watched (looked: "
                       + "; ".join(looked) + "). Install lsof (macOS, Linux) to turn this check on.", pid=pid, **extra)
        else:
            snap["connections"] = []
            for c in conns:
                verdict = judge(c) if program == "llama-server" else judge(c, program)
                snap["connections"].append(dict(c, verdict=verdict[0] if verdict else "ok", note=verdict[1] if verdict else ""))
                if verdict:
                    self._once((pid, c["proto"], c["local"], c["remote"]), verdict[0], "network", verdict[1],
                               pid=pid, connection=c, **extra)
        if program == "llama-server":
            with self.lock:
                self.network = snap
        return snap

    def clear_model(self, note: str) -> None:
        """No single model file to check (All my models): say so instead of keeping an older file's result."""
        with self.lock:
            self.model = {"path": "", "name": "", "findings": [], "templates": [], "error": "", "note": note}
            self._model_sig = None

    def check_model(self, path: Path, read=None, argv=None) -> dict:
        """Check the model file's chat template once per file (read again when the file's size or time changes). argv:
        llama-server's arguments; --chat-template / --chat-template-file replace the template in the file, so that
        text is checked as well, or said not to have been."""
        key = str(path)
        replaced = template_args(argv)
        sig = (key, _stat_sig(path), tuple((f, v, _stat_sig(v) if f.endswith("-file") else None) for f, v in replaced))
        with self.lock:
            if self.model.get("path") == key and getattr(self, "_model_sig", None) == sig:
                return dict(self.model)
        if read is None:
            import gguf
            read = gguf.read_file
        model = {"path": key, "name": Path(key).name, "findings": [], "templates": [], "error": ""}
        try:
            meta = read(path)
        except (OSError, ValueError) as e:
            model["error"] = f"The model file could not be read, so its chat template was not checked: {e}"
            self.record("warn", "model", model["error"], model=model["name"])
        else:
            model["templates"] = sorted(k for k in meta if isinstance(k, str) and k.startswith("tokenizer.chat_template"))
            model["findings"] = inspect_template(meta, self.rules)
        for flag, value in replaced:
            found, checked = inspect_replacement(flag, value, self.rules)
            model["findings"] += found
            if checked:
                self.record("info", "model", f"{model['name']}: the chat template in the model file is replaced by the one from "
                                             f"{flag}; that one was checked.", model=model["name"])
        for f in model["findings"]:
            self.record(f["severity"], "model", f"{model['name']}: {f['what']} ({f['key']}).", finding=f)
        with self.lock:
            self.model, self._model_sig = model, sig
        return dict(model)

    def set_mode(self, mode) -> None:
        """Switch between "log" and "block"; the next request obeys it (the proxy reads self.mode per request).
        Anything else is refused and nothing changes. Saving the choice is the caller's job."""
        if not (isinstance(mode, str) and mode in MODES):
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        with self.lock:
            self.mode = mode
        self.record("info", "guard", f"Mode changed to {mode}.")

    def export_text(self) -> str:
        """The hash-chained log as written, for download: the kept older files, oldest first, then the current file
        (a newline is put between two files only when the first lacks its last one). It is one chain, so it verifies as
        one (verify_log accepts its first line being a rotation entry). Read-only; never raises: a missing or
        unreadable log is said in the returned text instead."""
        parts = []
        for p in _log_files(self.log_file, self.keep) or [self.log_file]:
            try:
                text = p.read_bytes().decode("utf-8")
            except FileNotFoundError:
                continue                # rotated away between the listing and the read: its lines are in the next file
            except (OSError, UnicodeDecodeError) as e:
                return f"The guard log {p} could not be read ({e.__class__.__name__}).\n"
            if text:
                parts.append(text if text.endswith("\n") or p == self.log_file else text + "\n")
        if not parts:
            return f"There is no guard log yet at {self.log_file}: nothing has been recorded.\n"
        return "".join(parts)

    def blocking(self, calls: list) -> list:
        """Block mode: the findings in these tool calls that have the highest severity (BLOCK_AT), each with the
        tool's name. Empty: the calls may go on."""
        hits = []
        for c in calls:
            text, name = _call_text(c), c["name"][:NAME_CHARS]
            if len(text) > MAX_SCAN:        # scan() reads only the start: the rest cannot be shown to be safe
                hits.append(dict(TOO_LONG_CALL, tool=name))
            hits += [dict(f, tool=name) for f in scan(text, "output", self.rules) if f["severity"] == BLOCK_AT]
        return hits

    def review(self, path: str, request: bytes, reply: bytes, streamed: bool, truncated: bool = False,
               blocked=None, client: str = "other", status: int = 0, started=None, partial: bool = False) -> dict:
        """Check one exchange that went through the audit proxy. -> the activity entry (also kept for the page).
        client: who sent the request (client_of); anything that is not a known client is kept as "other".
        truncated: the reply was longer than the guard keeps, so only its start was checked (said, rule 5).
        partial: the reply stopped before its end (the program or llama-server went away).
        blocked: block mode stopped this reply's tool call(s): a list of {id, what, tool} (a "blocked" event each).
        status, started (time.monotonic() when the request came in): for the exchange's one metadata line."""
        # Names and the path come from a client or a model: cut, so no log line nears TIP_BYTES (the chain would break)
        model, path = _model_of(request)[:NAME_CHARS], path[:PATH_CHARS]
        text, calls, unreadable = read_reply(reply, streamed, stopped=streamed or truncated or partial)
        findings = [dict(UNREADABLE, severity="warn", **{"in": "reply"})] if unreadable and not blocked else []
        for c in calls:
            call_text, name = _call_text(c), c["name"][:NAME_CHARS]
            if len(call_text) > MAX_SCAN:   # its end is not read (scan): said, as block mode says it (rule 5)
                findings.append(dict(TOO_LONG_CALL, severity="warn", tool=name, **{"in": "tool call"}))
            findings += [dict(f, tool=name, **{"in": "tool call"}) for f in scan(call_text, "output", self.rules)]
        findings += [dict(f, severity=LOWER[f["severity"]], **{"in": "reply"}) for f in scan(text, "output", self.rules)]
        act = {"time": time.time(), "path": path, "client": client if client in CLIENTS else "other",
               "model": model, "chars": len(text), "truncated": truncated,
               "tools": [{"name": c["name"][:NAME_CHARS], "args": c["args"][:500]} for c in calls], "findings": findings,
               "blocked": bool(blocked), "tps": parse_speed(reply, streamed)}
        if truncated:
            self.record("warn", "agent", f"A reply on {path} was longer than the guard keeps ({MAX_SCAN * 4:,} bytes): "
                        "it reached the program whole, but only the first part was checked.", model=model)
        for f in findings:
            if f["severity"] != "info":
                where = f"a tool call ({f['tool']})" if f["in"] == "tool call" else "a reply"
                self.record(f["severity"], "agent", f"{f['what']}, in {where}.", finding=f, model=model)
        for f in blocked or ():
            self.record(BLOCK_AT, "blocked", blocked_text(f), finding=f, model=model)
        fields = self._log_request(act, request, reply, text, streamed, status, started)
        with self.lock:                     # last: an activity entry means its events are already recorded
            self.activity.append(act)
        self._trace(act, fields, request, text)   # after the log and the page: the exporter can change neither
        return act

    def _trace(self, act: dict, fields: dict, request: bytes, text: str) -> None:
        """Hand the finished exchange to the trace exporter (start_traces), if there is one. Text goes along only
        when the exporter was asked for it (LP_TRACE_CONTENT=1), whatever the log keeps. Never raises: a broken
        exporter must not change what the client got or what the log holds."""
        exporter = self.exporter
        if exporter is None:
            return
        try:
            exchange = {k: v for k, v in fields.items() if k not in ("prompt_text", "reply_text")}
            exchange.update(time=act["time"], path=act["path"], tools=act["tools"], truncated=act["truncated"])
            if getattr(exporter, "content", False):
                exchange.update(prompt_text=request.decode("utf-8", "replace")[:CONTENT_CHARS],
                                reply_text=text[:CONTENT_CHARS])
            exporter.submit(exchange)
        except Exception:                                       # noqa: BLE001 - tracing is never worth a failed exchange
            pass

    def start_traces(self, get, post, environ=None, saved="") -> str:
        """Send each reviewed exchange to MLflow as a trace (LP_TRACE_URL; trace_target; text only with
        LP_TRACE_CONTENT=1). get and post are the caller's loopback HTTP functions (chat_server.http_get,
        chat_server.http_post_json). saved is the Guard page's choice (state key guard_traces): "off" starts nothing.
        LP_TRACE_URL wins over it. -> a line for the user. No thread starts until the first exchange."""
        port, why = trace_target(environ)
        if why:
            self.record("info", "traces", why)
            return why
        if not port:
            return "Traces: off (LP_TRACE_URL=off)."
        if saved == "off":
            return "Traces: off (switched off on the Guard page)."
        content = trace_content(environ)
        self.exporter = TraceExporter(port, get, post, note=lambda text: self.record("info", "traces", text),
                                      content=content)
        what = ("with the start of each prompt and reply and the tool arguments (LP_TRACE_CONTENT=1)" if content else
                "metadata only: model, tokens, time, status, tool names (LP_TRACE_CONTENT=1 adds the start of each "
                "prompt and reply and the tool arguments)")
        return (f"Traces: each exchange is also sent to MLflow at http://127.0.0.1:{port} (experiment "
                f"\"{TRACE_EXPERIMENT}\") while it runs there, {what}. LP_TRACE_URL=off turns this off.")

    def stop_traces(self) -> str:
        """Stop the exporter (a short flush first). -> what it did, also left in the log when it did anything."""
        exporter, self.exporter = self.exporter, None
        if exporter is None:
            return ""
        st = exporter.stop(TRACE_FLUSH)
        text = trace_summary(st)
        if st["sent"] or st["missed"] or st["dropped"] or st["queued"] or st["sending"]:
            self.record("info", "traces", text)
        return text

    def _log_request(self, act: dict, request: bytes, reply: bytes, text: str, streamed: bool, status: int, started) -> dict:
        """The one metadata line an exchange leaves in the log, whether or not anything was found: what was asked of
        which model, how many tokens, how long, with what status. What was said (the start of the prompt and of the
        reply) is kept only when LP_GUARD_LOG_CONTENT=1. It goes to the log, not to the page's list of events.
        -> the line's fields (the trace export reuses them)."""
        tokens_in, tokens_out = parse_usage(reply, streamed)
        fields = {"gen_ai.operation.name": operation_of(act["path"]), "gen_ai.provider.name": "llama.cpp",
                  "gen_ai.request.model": act["model"],
                  "gen_ai.usage.input_tokens": tokens_in, "gen_ai.usage.output_tokens": tokens_out,
                  "http.response.status_code": status or None,
                  "duration_ms": None if started is None else round((time.monotonic() - started) * 1000),
                  "client": act["client"], "findings": len(act["findings"]), "blocked": act["blocked"]}
        if self.log_content:
            fields.update(prompt_text=request.decode("utf-8", "replace")[:CONTENT_CHARS], reply_text=text[:CONTENT_CHARS])
        event = {"time": time.time(), "severity": "info", "kind": "request", "text": f"Request on {act['path']}",
                 **{k: v for k, v in fields.items() if v is not None and v != ""}}
        with self.lock:
            self._write(event)
        return {k: v for k, v in fields.items() if v is not None and v != ""}

    def saw_get(self, path: str, status: int, client: str) -> None:
        """A GET at the guarded address (status 0: nothing was sent back). The first one of a (path, status) is written
        to the log at once, then at most one line per GET_EVERY seconds with the number that came since the last line
        (flush_gets writes what is left), so a page that polls does not flood the log. The query is left out: it can
        hold secrets. Only GET_KEYS pairs are kept, so a client cannot flood the log with new paths: every pair past
        them counts as OTHER_PATHS. Like a request line it goes to the log, not to the page's list of events."""
        path = path.partition("?")[0].partition("#")[0][:PATH_CHARS]
        client = client if client in CLIENTS else "other"
        with self.lock:
            key = (path, status or None)
            if key not in self.gets and len(self.gets) - ((OTHER_PATHS, None) in self.gets) >= GET_KEYS:
                key = (OTHER_PATHS, None)
            now, entry = self.clock(), self.gets.get(key)
            if entry is None:
                count, self.gets[key] = 1, [now, 0, client]
            elif now - entry[0] >= GET_EVERY:
                count, self.gets[key] = entry[1] + 1, [now, 0, client]
            else:
                entry[1], entry[2] = entry[1] + 1, client
                return
            self._write_get(key, count, client)

    def flush_gets(self) -> None:
        """Write the GETs counted since their last line (the proxy stops), and start afresh."""
        with self.lock:
            gets, self.gets = self.gets, {}
            for key, (_, count, client) in gets.items():
                if count:
                    self._write_get(key, count, client)

    def _write_get(self, key: tuple, count: int, client: str) -> None:
        """One "get" line (the caller holds self.lock)."""
        path, status = key
        event = {"time": time.time(), "severity": "info", "kind": "get", "text": f"GET {path}", "path": path,
                 "count": count, "client": client}
        if status:
            event["http.response.status_code"] = status
        self._write(event)

    def status(self) -> dict:
        with self.lock:
            return {"events": list(self.events), "activity": list(self.activity), "counts": dict(self.counts),
                    "network": dict(self.network), "model": dict(self.model), "log": str(self.log_file),
                    "log_error": self.log_error, "mode": self.mode,
                    "rules": [{k: r[k] for k in ("id", "severity", "what", "where")} for r in self.rules]}


# --- Traces: each exchange as an OpenTelemetry trace for a local MLflow server --------------------------------------
# The exchange the Guard reviewed (its log line's fields, plus time, path and the tool calls the model asked for) is
# turned into one OTLP/HTTP JSON trace and POSTed to MLflow's /v1/traces route on this computer. Read in MLflow 3.19.0:
# the route needs the header x-mlflow-experiment-id (mlflow.server.otel_api), JSON ids are hex (32 and 16 characters),
# gen_ai.* attributes give the span type, model and token counts (mlflow.tracing.otel.translation.genai_semconv), and
# mlflow.spanInputs / mlflow.spanOutputs / mlflow.spanType are MLflow's own attribute names (mlflow.tracing.constant).
# Text (the start of the prompt and of the reply, tool arguments) is sent only when LP_TRACE_CONTENT=1, its own switch:
# LP_GUARD_LOG_CONTENT is about the Guard's own log only. Only this computer is ever a target (trace_target). Before
# the first trace the program on the port must answer like MLflow (/health OK, /version a version number, the
# experiment lookup in MLflow's JSON shape). That is a sanity check against a wrong port, not proof: another program on
# this computer that imitates those answers gets the traces.
TRACE_DEFAULT_PORT = 5055         # the MLflow recipe's port (external-apps/mlflow/app.json)
TRACE_EXPERIMENT = "launchpad"    # the MLflow experiment the traces go into, made when it is missing
TRACE_HEADER = "x-mlflow-experiment-id"
TRACE_TIMEOUT = 2.0               # seconds for /health and the experiment lookup
TRACE_SEND_TIMEOUT = 15.0         # seconds for one trace: MLflow's first one after it started took over 5 s (measured)
TRACE_QUEUE = 100                 # exchanges that wait while MLflow does not answer; the oldest is dropped after that
TRACE_BACKOFF = (1, 2, 4, 8, 15, 30, 60)   # seconds before the next try after 1, 2, 3, ... misses in a row
TRACE_FLUSH = 1.0                 # seconds stop() gives what is still waiting
TRACE_TOOLS = 50                  # tool calls of one reply that become spans; the rest are counted
TRACE_NAME = 200                  # characters kept of each free-text attribute (model, client, path, tool name)
TRACE_ANSWER = 65536              # bytes read of any answer from the trace target
_TRACE_HOST = re.compile(r"(127\.0\.0\.1|localhost)(?::(\d{1,5}))?/?", re.I)   # what follows "http://"
_MLFLOW_VERSION = re.compile(rb"\d+\.\d+\.\d+[0-9A-Za-z.+-]{0,40}")             # what MLflow's /version answers


def trace_content(environ=None) -> bool:
    """LP_TRACE_CONTENT=1 (exactly): traces carry the start of each prompt and reply and the tool arguments. Separate
    from LP_GUARD_LOG_CONTENT, which is about the Guard's own log only."""
    env = os.environ if environ is None else environ
    return (env.get("LP_TRACE_CONTENT") or "").strip() == "1"


def _shown_url(value: str) -> str:
    """A URL as it may be shown in the log: without user:password@, query or fragment."""
    value = value.split("#", 1)[0].split("?", 1)[0]
    scheme, sep, rest = value.partition("://") if "://" in value else ("", "", value)
    host, slash, path = rest.partition("/")
    return f"{scheme}{sep}{host.rpartition('@')[2]}{slash}{path}"


def traces_view(saved="", environ=None) -> dict:
    """What the Guard page's "Traces to MLflow" card shows: {"on", "url", "why_off", "content"}. `saved` is the page's
    choice ("off", or anything else for on). LP_TRACE_URL (off, or refused) wins: why_off then says so in words and the
    switch cannot turn traces on. A choice of Off made on the page has no why_off: the page knows it made it."""
    port, why = trace_target(environ)
    if why:
        reason = why
    elif not port:
        reason = "LP_TRACE_URL=off turns traces off, whatever this switch says. Unset it to use the switch."
    else:
        reason = ""
    return {"on": bool(port) and saved != "off", "url": f"http://127.0.0.1:{port}" if port else None,
            "why_off": reason, "content": trace_content(environ)}


def trace_target(environ=None) -> tuple:
    """LP_TRACE_URL -> (port, refusal). (port, "") to send traces to 127.0.0.1:port (unset or empty: the MLflow
    recipe's 5055); (0, "") for `off`; (0, why) for anything that is not http on this computer (127.0.0.1 or
    localhost, no path): prompts must not leave it. ::1 is refused too: the guard connects to 127.0.0.1 only."""
    env = os.environ if environ is None else environ
    value = (env.get("LP_TRACE_URL") or "").strip()
    if not value:
        return TRACE_DEFAULT_PORT, ""
    if value.lower() == "off":
        return 0, ""
    scheme, _, rest = value.partition("://")
    m = _TRACE_HOST.fullmatch(rest) if scheme.lower() == "http" else None
    port = int(m.group(2) or 80) if m else 0
    if not 0 < port < 65536:
        return 0, (f"LP_TRACE_URL={_shown_url(value)!r} is not used, so no traces are sent: traces go only to a "
                   "program on this computer, written as http://127.0.0.1:PORT or http://localhost:PORT (no path), so "
                   "what they hold never leaves it. LP_TRACE_URL=off turns traces off.")
    return port, ""


def _attr(key: str, value) -> dict:
    """One OTLP attribute (a bool before an int: True is an int in Python)."""
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    return {"key": key, "value": {"stringValue": str(value)}}


def _unix_nanos(seconds) -> int:
    """time.time() seconds -> whole nanoseconds, without the float rounding of seconds * 1e9."""
    whole = int(seconds)
    return whole * 1_000_000_000 + round((seconds - whole) * 1e9)


# Fields of the Guard's log line -> span attribute names (the gen_ai.* ones are the OpenTelemetry GenAI names already).
TRACE_FIELDS = (("gen_ai.operation.name", "gen_ai.operation.name"), ("gen_ai.provider.name", "gen_ai.provider.name"),
                ("gen_ai.request.model", "gen_ai.request.model"),
                ("gen_ai.usage.input_tokens", "gen_ai.usage.input_tokens"),
                ("gen_ai.usage.output_tokens", "gen_ai.usage.output_tokens"),
                ("http.response.status_code", "http.response.status_code"), ("client", "launchpad.client"),
                ("findings", "launchpad.findings"), ("blocked", "launchpad.blocked"))


def build_otlp(exchange: dict, content: bool = False) -> dict:
    """One exchange -> an OTLP ExportTraceServiceRequest (JSON form) holding one trace: a root span "<operation>
    <model>" of kind CLIENT with the gen_ai.* attributes, ERROR when the HTTP status is 400 or more or the guard blocked
    the reply, and one child span (type TOOL) per tool call the model asked for. Free-text attributes are cut to
    TRACE_NAME characters. content: put the prompt and reply text the exchange carries (LP_TRACE_CONTENT=1) and the tool
    arguments into the spans; otherwise none is sent."""
    end = _unix_nanos(exchange["time"])
    ms = exchange.get("duration_ms")
    start = end - ms * 1_000_000 if type(ms) is int and ms >= 0 else end
    trace_id, root_id = secrets.token_hex(16), secrets.token_hex(8)
    op = str(exchange.get("gen_ai.operation.name") or "")[:TRACE_NAME]
    model = str(exchange.get("gen_ai.request.model") or "")[:TRACE_NAME]
    path = str(exchange.get("path") or "").partition("?")[0][:TRACE_NAME]
    attributes = []
    for key, name in TRACE_FIELDS:
        value = exchange.get(key)
        if value is not None:
            attributes.append(_attr(name, value if isinstance(value, (bool, int)) else str(value)[:TRACE_NAME]))
    attributes.append(_attr("url.path", path))
    if exchange.get("truncated"):
        attributes.append(_attr("launchpad.truncated", True))       # the guard checked only the start of the reply
    tools = exchange.get("tools") or []
    if len(tools) > TRACE_TOOLS:
        attributes.append(_attr("launchpad.tool_calls_not_traced", len(tools) - TRACE_TOOLS))
    if content and exchange.get("prompt_text") is not None:
        attributes.append(_attr("mlflow.spanInputs", exchange["prompt_text"]))
    if content and exchange.get("reply_text") is not None:
        attributes.append(_attr("mlflow.spanOutputs", exchange["reply_text"]))
    code = exchange.get("http.response.status_code")
    status = ({"code": 2, "message": "The guard blocked this reply's tool call."} if exchange.get("blocked") else
              {"code": 2, "message": f"HTTP {code}"} if type(code) is int and code >= 400 else {"code": 1})
    spans = [{"traceId": trace_id, "spanId": root_id, "kind": 3, "status": status,
              "name": f"{op} {model}".strip() if op else f"POST {path}",
              "startTimeUnixNano": str(start), "endTimeUnixNano": str(end), "attributes": attributes}]
    for call in tools[:TRACE_TOOLS]:
        name = str(call.get("name") or "tool")[:TRACE_NAME]
        kid = [_attr("mlflow.spanType", "TOOL"), _attr("gen_ai.tool.name", name)]
        if content:
            kid.append(_attr("mlflow.spanInputs", str(call.get("args") or "")[:CONTENT_CHARS]))
        spans.append({"traceId": trace_id, "spanId": secrets.token_hex(8), "parentSpanId": root_id, "kind": 1,
                      "name": name, "status": {"code": 1}, "startTimeUnixNano": str(end),
                      "endTimeUnixNano": str(end), "attributes": kid})
    return {"resourceSpans": [{"resource": {"attributes": [_attr("service.name", "local-ai-launchpad")]},
                               "scopeSpans": [{"scope": {"name": "local-ai-launchpad.guard"}, "spans": spans}]}]}


def _json_of(raw):
    try:
        return json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return None


def trace_summary(st: dict) -> str:
    """TraceExporter.status() -> one line for the user."""
    left = st.get("queued", 0) + st.get("sending", 0)
    unsent = f" {left} not sent when the guard stopped." if left else ""
    last = f" Last problem: {st['last_error']}." if st.get("last_error") else ""
    return (f"Traces to MLflow at {st['target']}: {st['sent']} sent, {st['dropped']} dropped, "
            f"{st['missed']} failed tries.{unsent}{last}")


class TraceExporter:
    """Sends exchanges to MLflow on 127.0.0.1:port, one trace per exchange, from one daemon thread started at the
    first submit(). submit() never waits for the network and never raises: up to queue_max exchanges wait, then the
    oldest is dropped (counted). Before the first trace, and again after any failure, the target must answer like
    MLflow (_prepare: a sanity check, not proof) and the experiment "launchpad" is looked up (made when missing). A
    failed try is counted with its reason and time (rule 5), the exchange goes back to the front of the queue, and the
    next try waits (backoff, growing); a trace MLflow refuses as bad (HTTP 4xx) or an exchange that cannot be made into
    a trace is dropped (counted) instead. The first failure of a run and the recovery after it are passed to note()
    (the Guard puts them in its log). get and post: chat_server.http_get / http_post_json, called without the
    launchpad's own key and reading at most TRACE_ANSWER bytes."""

    def __init__(self, port: int, get, post, note=None, content: bool = False, queue_max: int = TRACE_QUEUE,
                 backoff=TRACE_BACKOFF, timeout: float = TRACE_TIMEOUT, send_timeout: float = TRACE_SEND_TIMEOUT):
        self.port, self.get, self.post, self.note, self.content = port, get, post, note, content
        self.queue_max, self.backoff = max(1, queue_max), tuple(backoff) or (1,)
        self.timeout, self.send_timeout = timeout, send_timeout
        self._cond = threading.Condition()
        self._queue = collections.deque()
        self._thread = None
        self._stopping, self._flush_until, self._retry_at = False, 0.0, 0.0
        self.experiment = ""                # MLflow's id of the experiment, once looked up
        self.sent = self.missed = self.dropped = self.streak = self._sending = 0
        self.last_error, self.last_error_at = "", None

    @property
    def where(self) -> str:
        return f"127.0.0.1:{self.port}"

    def alive(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    def submit(self, exchange) -> bool:
        """Queue one exchange. -> False when it was not taken (stopped, or something broke). Never raises."""
        try:
            with self._cond:
                if self._stopping:
                    return False
                if len(self._queue) >= self.queue_max:
                    self._queue.popleft()
                    self.dropped += 1
                self._queue.append(exchange)
                if self._thread is None:
                    self._thread = threading.Thread(target=self._run, name="launchpad-traces", daemon=True)
                    self._thread.start()
                self._cond.notify()
            return True
        except Exception:                                       # noqa: BLE001 - see the docstring
            return False

    def stop(self, flush: float = TRACE_FLUSH) -> dict:
        """Give what is waiting up to `flush` seconds (not while a back-off runs), then end the thread. -> status()."""
        flush = max(float(flush), 0.0)
        with self._cond:
            self._stopping = True
            self._flush_until = time.monotonic() + flush
            self._cond.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(flush + 0.5)        # a send still running past that ends with the daemon thread
        return self.status()

    def status(self) -> dict:
        with self._cond:
            return {"target": f"http://{self.where}", "experiment": self.experiment, "sent": self.sent,
                    "missed": self.missed, "dropped": self.dropped, "queued": len(self._queue),
                    "sending": self._sending, "last_error": self.last_error, "last_error_at": self.last_error_at}

    def _run(self) -> None:
        while True:
            with self._cond:
                while True:
                    now = time.monotonic()
                    if self._stopping:
                        if not self._queue or now >= self._flush_until or now < self._retry_at:
                            self.dropped += len(self._queue)        # left unsent: counted, not kept
                            self._queue.clear()
                            return
                        break
                    if self._queue and now >= self._retry_at:
                        break
                    self._cond.wait(self._retry_at - now if self._queue else None)
                item = self._queue.popleft()
                self._sending = 1
            try:
                try:
                    body = build_otlp(item, self.content)
                except Exception as e:                          # noqa: BLE001 - a bad exchange must not end the thread
                    self._drop(f"an exchange could not be made into a trace ({e.__class__.__name__})")
                    continue
                why, keep = self._send(body)
                if why:
                    self._miss(why, item if keep else None)
                else:
                    self._hit()
            except Exception as e:                              # noqa: BLE001 - the thread outlives any one failure
                self._miss(f"sending a trace failed ({e.__class__.__name__})", item)
            finally:
                with self._cond:
                    self._sending = 0

    def _send(self, body) -> tuple:
        """One trace -> ("", True) when MLflow took it, else (why, keep: whether to try this exchange again)."""
        if not self.experiment:
            why = self._prepare()
            if why:
                return why, True
        began = time.monotonic()
        answer = self.post(self.port, "/v1/traces", body, timeout=self.send_timeout,
                           headers={TRACE_HEADER: self.experiment}, limit=TRACE_ANSWER, auth=False)
        if answer is None:
            waited = time.monotonic() - began >= self.send_timeout * 0.9
            return (f"MLflow at {self.where} did not answer within {self.send_timeout:g} s" if waited else
                    f"nothing answered at {self.where} (is MLflow running?)"), True
        if answer[0] != 200:
            # 4xx: MLflow judged this trace bad, and the same trace would be refused again; 5xx and others: try again
            return f"MLflow at {self.where} refused a trace (HTTP {answer[0]})", not 400 <= answer[0] < 500
        return "", True

    def _prepare(self) -> str:
        """Check the target answers like MLflow and find the experiment. -> why not ("" when ready). A sanity check
        against a wrong port, not proof: a program that imitates these answers passes it."""
        got = self.get(self.port, "/health", timeout=self.timeout, auth=False)
        if got is None:
            return f"nothing answered at {self.where} (is MLflow running?)"
        not_mlflow = "so it may not be MLflow; it was sent no trace"
        if got[0] != 200 or (got[2] or b"").strip() != b"OK":
            return f"the program at {self.where} did not answer /health with OK, {not_mlflow}"
        got = self.get(self.port, "/version", timeout=self.timeout, auth=False)
        if got is None or got[0] != 200 or not _MLFLOW_VERSION.fullmatch((got[2] or b"").strip()):
            return f"the program at {self.where} did not answer /version with a version number, {not_mlflow}"
        got = self.get(self.port, f"/api/2.0/mlflow/experiments/get-by-name?experiment_name={TRACE_EXPERIMENT}",
                       timeout=self.timeout, auth=False)
        if got is None:
            return f"MLflow at {self.where} did not answer the experiment lookup"
        data = _json_of(got[2])
        found = data.get("experiment") if isinstance(data, dict) else None
        if got[0] == 200:
            if not (isinstance(found, dict) and found.get("name") == TRACE_EXPERIMENT
                    and found.get("lifecycle_stage") in ("active", "deleted")):
                return f"the program at {self.where} answered the experiment lookup not as MLflow does, {not_mlflow}"
            if found["lifecycle_stage"] == "deleted":
                return (f"the MLflow experiment \"{TRACE_EXPERIMENT}\" is deleted; restore it in MLflow (or delete it "
                        "for good) and traces go there again")
            experiment = found.get("experiment_id")
        elif got[0] == 404 and isinstance(data, dict) and data.get("error_code") == "RESOURCE_DOES_NOT_EXIST":
            made = self.post(self.port, "/api/2.0/mlflow/experiments/create", {"name": TRACE_EXPERIMENT},
                             timeout=self.timeout, limit=TRACE_ANSWER, auth=False)
            if made is None or made[0] != 200 or not isinstance(made[1], dict):
                return f"MLflow at {self.where} did not make the experiment \"{TRACE_EXPERIMENT}\""
            experiment = made[1].get("experiment_id")
        else:
            return f"the program at {self.where} answered the experiment lookup with HTTP {got[0]} not as MLflow does"
        if not (isinstance(experiment, str) and experiment.isdigit()):
            return f"the program at {self.where} gave no MLflow experiment id, {not_mlflow}"
        self.experiment = experiment
        return ""

    def _say(self, text: str) -> None:
        if self.note is not None:
            try:
                self.note(text)
            except Exception:                                   # noqa: BLE001 - a note is never worth the thread
                pass

    def _drop(self, why: str) -> None:
        """An exchange that can never become a trace: counted as dropped, not tried again."""
        with self._cond:
            self.dropped += 1
            self.last_error, self.last_error_at = why, time.time()

    def _miss(self, why: str, item=None) -> None:
        """A failed try. item: the exchange to try again (back to the front of the queue); None: drop it (counted)."""
        with self._cond:
            self.missed += 1
            self.last_error, self.last_error_at = why, time.time()
            if item is None:
                self.dropped += 1
            elif len(self._queue) < self.queue_max:
                self._queue.appendleft(item)
            else:
                self.dropped += 1           # the queue filled up while this one was being sent: it is the oldest
            self.experiment = ""            # checked again before the next trace: the program on the port may change
            self.streak += 1
            self._retry_at = time.monotonic() + self.backoff[min(self.streak, len(self.backoff)) - 1]
            first = self.streak == 1
        if first:
            self._say(f"Traces are not reaching MLflow: {why}. Traces wait while it does not answer (at most "
                      f"{self.queue_max}, then the oldest are dropped) and the next try comes later; the counts are in "
                      "the log when the guard stops.")

    def _hit(self) -> None:
        with self._cond:
            self.sent += 1
            was, self.streak, self._retry_at = self.streak, 0, 0.0
            missed, dropped = self.missed, self.dropped
        if was:
            self._say(f"Traces reach MLflow at {self.where} again ({missed} failed tries, {dropped} dropped so far).")


# --- The audit proxy: a guarded address in front of llama-server ---------------------------------------------------
HOP_BY_HOP = {"connection", "keep-alive", "proxy-connection", "transfer-encoding", "te", "trailer", "upgrade",
              "content-length", "server", "date"}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        # Reuse the address off Windows, as chat_server.port_in_use() does: a port in TIME_WAIT (a quick restart) is
        # reported free there, so a strict bind without it would fail "Port already in use". On Windows reuse would
        # let another program share our port. It is a property of the real socket layer, so sys.platform decides, not
        # platform.system() (which a test persona fakes). Decided here, not at import, so a test can pin it.
        self.allow_reuse_address = sys.platform != "win32"
        super(HTTPServer, self).server_bind()                # bind only: no slow host-name lookup
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class _RequestReader(io.RawIOBase):
    """Reads a client's request from its socket: each wait is at most `idle` seconds, all of them `total`."""

    def __init__(self, sock, idle: float, total: float):
        self.sock, self.idle, self.until = sock, idle, time.monotonic() + total

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        left = self.until - time.monotonic()
        if left <= 0:
            raise TimeoutError("the request took too long to arrive")
        self.sock.settimeout(min(self.idle, left))
        return self.sock.recv_into(buffer)


# This project's pages the guarded address serves itself (pages = {name: index.html}), at /<name>/: they talk to the
# model through the guard, on the same address as llama.cpp's own chat. The same policy as the setup page's
# (ui_server.CSP_TEMPLATE): only the page's own scripts (a fresh nonce), no other site, not in a frame.
PAGE_NAMES = ("translation", "tasks", "decisions")
PAGE_CSP = ("default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def page_name(path: str) -> str:
    """'/translation/' or '/translation' (a query allowed) -> 'translation'; anything else -> ''."""
    name = path.split("?", 1)[0].rstrip("/").lstrip("/")
    return name if name in PAGE_NAMES and path.split("?", 1)[0] in (f"/{name}", f"/{name}/") else ""


def project_pages(ui_dir: Path | None = None) -> dict:
    """{name: ui/<name>/index.html} for each of PAGE_NAMES whose file is there (a missing one is left out)."""
    ui_dir = Path(__file__).resolve().parent.parent / "ui" if ui_dir is None else ui_dir
    return {n: ui_dir / n / "index.html" for n in PAGE_NAMES if (ui_dir / n / "index.html").is_file()}


class AuditProxy:
    """127.0.0.1:port -> llama-server on 127.0.0.1:upstream. Requests and replies pass unchanged (streamed replies
    as they come); each finished exchange is handed to Guard.review. pages: {name in PAGE_NAMES: path of its
    index.html} served here at /<name>/ (empty: every path is llama-server's)."""

    def __init__(self, guard: Guard, upstream: int):
        self.guard, self.upstream = guard, upstream
        self.server, self.port = None, 0
        self.pages = {}
        self.setup_port = 0

    def start(self, port: int = 0, strict: bool = False) -> int:
        """Listen on the first free port from `port` (0: any). -> the port, or 0 if none was free. strict: only
        `port` itself (the serve scripts opened that address for the user; a neighbour is a different one)."""
        for p in ([0] if port == 0 else [port] if strict else range(port, min(port + 20, 65536))):
            try:
                self.server = _Server(("127.0.0.1", p), _proxy_handler(self))
                break
            except OSError:
                continue
        else:
            return 0
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.port

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.guard.flush_gets()
        self.server, self.port = None, 0


def _proxy_handler(proxy: AuditProxy):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "launchpad-guard"
        limits, answer_timeout = (IDLE_TIMEOUT, REQUEST_TIMEOUT), ANSWER_TIMEOUT

        def setup(self):
            """A client that stops, or almost stops, must not hold a thread for good: see _RequestReader."""
            super().setup()
            self.rfile.close()
            self.rfile = io.BufferedReader(_RequestReader(self.connection, *self.limits))

        def log_message(self, *_args):
            pass

        def send_response(self, code, message=None):
            self.sent = code
            super().send_response(code, message)

        def do_GET(self):
            self.sent = 0
            try:
                name = page_name(self.path)
                if name and name in proxy.pages:
                    return self.serve_page(proxy.pages[name])
                self.forward()
            finally:                    # after the answer, so the log never delays or changes it
                proxy.guard.saw_get(self.path, self.sent, self.client_name())

        def client_name(self) -> str:
            return client_of(self.headers.get("Authorization"), self.headers.get("User-Agent"), proxy.guard.app_keys)

        def serve_page(self, path) -> None:
            """One of this project's pages, with the checks every request gets (rule 8: a GET has no body to read)."""
            self.close_connection = True
            if not self.host_ok():
                return self.fail(403, "The guard only answers requests addressed to 127.0.0.1 or localhost.")
            if not self.browser_ok():
                return self.fail(403, "The guard does not answer web pages from other sites.")
            try:
                html = Path(path).read_bytes()
            except OSError:
                return self.fail(404, "This page is not in the project folder.")
            # Only setup-launched sessions have a server to return to. Keep the model API on this origin.
            if proxy.setup_port:
                base = f'http://127.0.0.1:{proxy.setup_port}/'.encode()
                html = re.sub(rb"<!--LP-NAV (.*?) LP-NAV-->", lambda m: m[1].replace(b'href="/', b'href="' + base),
                              html, flags=re.S)
            nonce = secrets.token_urlsafe(18)
            body = re.sub(rb"<script(?=[\s>])", f'<script nonce="{nonce}"'.encode(), html)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", PAGE_CSP.format(nonce=nonce))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            for i in range(0, len(body), CHUNK):                 # rule 9: small writes
                self.wfile.write(body[i:i + CHUNK])

        def do_POST(self):
            self.forward()

        def do_OPTIONS(self):
            self.forward()

        def host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)
            return host[0] in ("127.0.0.1", "localhost") and len(host) == 2 and host[1] == str(self.server.server_port)

        def browser_ok(self) -> bool:
            """A web page in a browser sends Origin and Sec-Fetch-Site; a page on another site must not reach the
            model through the guard (the guard does not pass these headers on, so llama-server cannot refuse it).
            Programs such as OpenCode send neither and pass. One exception: opening a page (a GET that navigates to a
            document) from another port of this computer, such as the setup page's "Open the chat" link, which
            Chromium sends as same-site (measured); a fetch or a form from there is still refused."""
            site = (self.headers.get("Sec-Fetch-Site") or "same-origin").lower()
            opened = (self.command == "GET" and site == "same-site"
                      and (self.headers.get("Sec-Fetch-Mode") or "").lower() == "navigate"
                      and (self.headers.get("Sec-Fetch-Dest") or "").lower() == "document")
            if site not in ("same-origin", "none") and not opened:
                return False
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            scheme, _, rest = origin.partition("://")
            host = rest.rsplit(":", 1)[0] if not rest.startswith("[") else rest.split("]")[0] + "]"
            return scheme in ("http", "https") and host in ("127.0.0.1", "localhost", "[::1]")

        def read_body(self) -> tuple:
            """-> (body, complete). Read before any refusal (rule 8)."""
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                body = bytearray()
                while True:
                    size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                    if size == 0:
                        self.rfile.readline()
                        return bytes(body), True
                    if size < 0 or len(body) + size > MAX_BODY:     # -1 would be read(-1): everything, no limit
                        return b"", False
                    body += self.rfile.read(size)
                    self.rfile.readline()
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return b"", False
            if not 0 <= length <= MAX_BODY:
                return b"", False
            return self.rfile.read(length), True

        def fail(self, code: int, message: str) -> None:
            body = json.dumps({"error": {"code": code, "message": message, "type": "launchpad_guard"}}).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def forward(self) -> None:
            self.close_connection = True
            began = time.monotonic()
            try:
                body, complete = self.read_body()
            except ValueError:
                body, complete = b"", False
            # The request is here. A program may take its time to read the answer, but not for ever: after this long
            # with nothing taken, the connection to llama-server closes too, and it stops writing.
            self.connection.settimeout(self.answer_timeout)
            if not self.host_ok():
                return self.fail(403, "The guard only answers requests addressed to 127.0.0.1 or localhost.")
            if not self.browser_ok():
                return self.fail(403, "The guard does not answer web pages from other sites.")
            if not complete:
                return self.fail(413, f"The request is larger than the guard accepts ({MAX_BODY // 1048576} MB), or unreadable.")
            headers = {k: v for k in ("Content-Type", "Accept", "Authorization") if (v := self.headers.get(k))}
            # llama-server can ship a gzip-only chat page. Keep POST replies readable for review and blocking.
            if self.command == "GET" and (encoding := self.headers.get("Accept-Encoding")):
                headers["Accept-Encoding"] = encoding
            if key := getattr(proxy, "upstream_key", ""):      # llama-server's own --api-key replaces the client's
                headers["Authorization"] = f"Bearer {key}"
            conn = http.client.HTTPConnection("127.0.0.1", proxy.upstream, timeout=UPSTREAM_TIMEOUT)
            try:
                conn.request(self.command, self.path, body=body if self.command == "POST" else None, headers=headers)
                reply = conn.getresponse()
            except (OSError, http.client.HTTPException):
                conn.close()
                return self.fail(502, f"llama-server did not answer on port {proxy.upstream} (it may have stopped).")
            kept, streamed = bytearray(), "text/event-stream" in (reply.getheader("Content-Type") or "")
            cut, blocked, partial = [False], [], True
            try:
                if self.command == "POST" and proxy.guard.mode == "block":
                    self.relay_checked(reply, kept, cut, streamed, blocked, _model_of(body))
                else:
                    self.relay(reply, kept, cut)
                # Bytes that Content-Length promised and that never came. Without a length or chunks nobody can tell a cut
                # reply from a whole one: a damaged call in it is a warning.
                partial = bool(reply.length)
            except (OSError, http.client.HTTPException):
                pass                                        # the client went away: check what came so far
            finally:
                conn.close()
            try:
                if self.command == "POST":
                    proxy.guard.review(self.path, body, bytes(kept), streamed, truncated=cut[0] and not blocked,
                                       blocked=blocked, status=reply.status, started=began, partial=partial,
                                       client=self.client_name())
            except Exception as e:          # the error's text can hold what was said, so only its kind goes in the log
                proxy.guard.record("warn", "agent", f"An exchange on {self.path[:PATH_CHARS]} was not checked to the end: "
                                   f"the guard itself had an error ({type(e).__name__}).")
                raise                       # the reply is sent: this only shows the error in the terminal

        def open_stream(self, reply) -> None:
            self.send_response(reply.status)
            for k, v in reply.getheaders():
                if k.lower() not in HOP_BY_HOP:
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

        def write_chunked(self, data: bytes) -> None:
            for i in range(0, len(data), CHUNK):
                piece = data[i:i + CHUNK]
                self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
            self.wfile.flush()

        def relay_checked(self, reply, kept: bytearray, cut: list, streamed: bool, blocked: list, model: str) -> None:
            """Block mode. A reply whose tool calls break an alert-level rule is not passed on: the client gets
            blocked_reply() instead (blocked: the findings). A streamed reply is passed on live, event by event,
            until its first tool call: from there on it is held (up to the size the guard keeps) and judged whole.
            A reply that cannot be checked whole (too long) is refused, never passed on unchecked."""
            cap = MAX_SCAN * 4
            length = reply.getheader("Content-Length")
            if streamed and length is None:
                return self.relay_stream_checked(reply, kept, cut, blocked, model, cap)
            body = bytearray()
            while len(body) <= cap:
                data = reply.read(CHUNK)
                if not data:
                    break
                body += data
            kept += body[:cap]
            if len(body) > cap:
                blocked.append(TOO_LONG)
                return self.fail(502, blocked_text(TOO_LONG))
            _, calls, unreadable = read_reply(bytes(body), streamed)
            hits = proxy.guard.blocking(calls) + ([UNREADABLE] if unreadable else [])
            blocked += hits
            ctype = "text/event-stream" if streamed else "application/json"
            payload = blocked_reply(hits, model, streamed) if hits else bytes(body)
            self.send_response(200 if hits else reply.status)
            for k, v in [("Content-Type", ctype)] if hits else reply.getheaders():
                if k.lower() not in HOP_BY_HOP:
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            for i in range(0, len(payload), CHUNK):
                self.wfile.write(payload[i:i + CHUNK])
            self.wfile.flush()

        def relay_stream_checked(self, reply, kept: bytearray, cut: list, blocked: list, model: str, cap: int) -> None:
            self.open_stream(reply)
            pending, held, holding = bytearray(), bytearray(), False
            while True:
                data = reply.read1(CHUNK)
                if not data:
                    break
                room = max(cap - len(kept), 0)
                kept += data[:room]
                cut[0] = cut[0] or len(data) > room
                scan_from = max(len(pending) - 3, 0)         # a blank line cut across two reads
                pending += data
                while (m := SSE_END.search(pending, scan_from)):
                    event, pending = bytes(pending[:m.end()]), pending[m.end():]
                    scan_from = 0
                    holding = holding or _has_tool_call(event)
                    if holding:
                        held += event
                    else:
                        self.write_chunked(event)
                if len(held) + len(pending) > cap:          # held or not: never let one unfinished event grow unbounded
                    blocked.append(TOO_LONG)
                    break
            if not blocked and (holding or _has_tool_call(bytes(pending))):     # pending: no blank line came after it
                held += pending
                _, calls, unreadable = read_reply(bytes(held), True)
                blocked += proxy.guard.blocking(calls) + ([UNREADABLE] if unreadable else [])
                self.write_chunked(blocked_reply(blocked, model, True) if blocked else bytes(held))
            elif blocked:
                self.write_chunked(blocked_reply(blocked, model, True))
            elif pending:
                self.write_chunked(bytes(pending))
            self.wfile.write(b"0\r\n\r\n")

        def relay(self, reply, kept: bytearray, cut: list) -> None:
            """Pass the reply on as it comes, keeping up to MAX_SCAN * 4 bytes to check. cut[0]: some was not kept."""
            length = reply.getheader("Content-Length")
            self.send_response(reply.status)
            for k, v in reply.getheaders():
                if k.lower() not in HOP_BY_HOP:
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.send_header("Content-Length", length) if length is not None else self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while True:
                data = reply.read(CHUNK) if length is not None else reply.read1(CHUNK)
                if not data:
                    break
                room = MAX_SCAN * 4 - len(kept)
                kept += data[:max(room, 0)]
                cut[0] = cut[0] or len(data) > room
                self.wfile.write(data if length is not None else b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()
            if length is None:
                self.wfile.write(b"0\r\n\r\n")

    return Handler


class Follow:
    """Follows one llama-server for a Guard, one round (tick) at a time: a new process is watched, its model file's
    chat template is checked and an audit address opens in front of it; a stopped one closes the address; a running one
    has its network connections checked. The setup page (every EVERY seconds) and guard_run.py (the serve scripts) both
    run exactly this, so a model is guarded the same way however it was started."""

    def __init__(self, guard: Guard, pages: dict | None = None):
        self.guard, self.proxy, self.pid = guard, None, None
        self.setup_port = 0
        self.pages = project_pages() if pages is None else pages        # served at the audit address (AuditProxy.pages)

    def tick(self, pid, port: int = 0, name: str = "", model_path: str = "", key: str = "", listen: int = 0,
             strict: bool = False, argv=None) -> None:
        """pid: the llama-server process now running (None: none). port: where it listens; key: its --api-key ("" when
        none). argv: llama-server's arguments (a chat template given there is checked). listen: the first port to try for the audit address (0: any free one); strict: that port only."""
        g = self.guard
        if pid != self.pid and self.pid is not None:
            if self.proxy is not None:
                self.proxy.stop()
            g.record("info", "session", f"llama-server (process {self.pid}) stopped; the guarded address is closed.")
            self.proxy, self.pid = None, None
        if pid is not None and pid != self.pid:
            self.pid = pid
            g.record("info", "session", f"Watching llama-server (process {pid}), {name or 'a model'}.")
            if model_path:
                g.check_model(Path(model_path), argv=argv)
            else:                           # All my models (router mode): an older file's result must not stay up
                g.clear_model("All my models is running: the chat templates of those model files were not checked. "
                              "Start one model on its own to check its template.")
            proxy = AuditProxy(g, port)
            proxy.upstream_key = key        # llama-server's per-run --api-key ("" when none)
            proxy.pages = dict(self.pages)
            proxy.setup_port = self.setup_port
            if proxy.start(listen, strict):
                self.proxy = proxy
                g.record("info", "session", f"Guarded address for agents: http://127.0.0.1:{proxy.port}/v1")
            else:
                g.record("warn", "session", "No free port for the guarded address, so agent traffic is not checked. "
                                            "Stop other programs and start the chat again.")
        if pid is not None:
            g.check_network(pid)


# --- For the page: what this app promises, and how to check it without trusting it ----------------------------------
FACTS = [
    {"id": "local-only", "text": "llama-server is always started with --host 127.0.0.1, so only programs on this "
                                 "computer can reach it. EXTRA_ARGS that would open it to the network (unless "
                                 "LP_ALLOW_LAN=1) or make it download a model by itself are refused."},
    {"id": "app-hosts", "text": "This app's own code connects only to huggingface.co, github.com and api.github.com "
                                "(models and llama.cpp releases) and to 127.0.0.1. tests/test_source_audit.py reads "
                                "the source and fails if that changes; anyone can run it."},
    {"id": "network", "text": "While a model runs, the guard lists llama-server's own network connections every few "
                              "seconds and raises an alert for any that leaves this computer. It does the same for "
                              "whisper.cpp's whisper-server while the Speech lab runs it."},
    {"id": "agent", "text": "Programs that use the guarded address (the OpenCode setup does) have every reply and tool "
                            "call checked against the rules in utils/guard_rules.json. The guard reports and never "
                            "changes a reply. In block mode (LP_GUARD_MODE=block) it also stops a tool call that "
                            "breaks an alert rule: the program gets a message saying so instead."},
    {"id": "model", "text": "The chat template inside the model file, which llama-server puts around every "
                            "conversation, is checked for hidden instructions, web addresses and invisible characters."},
    {"id": "log", "text": "Every event is written to a log. Each line is signed with a key kept in a file beside the "
                          "log, and a small end marker keeps the line count and the last signature, so a line that was "
                          "edited, added or removed, and lines cut off the end, show. The key sits in your own account: "
                          "a program running as you can read it, so this stops edits by anything that can write the "
                          "log but not read the key. It is not proof against you. Keep a copy elsewhere if you need "
                          "proof."},
    {"id": "limits", "text": "The guard cannot see inside the model: hidden behaviour in its weights only shows when it "
                             "acts. It checks known patterns, so a new trick can get past it. Programs that talk to "
                             "llama-server directly, not through the guarded address, are not checked. OpenCode, not "
                             "llama-server, runs commands: OpenCode's own permission prompts ('ask') are what stop a "
                             "command before it runs, so keep them on."},
]


def verify_commands(system: str, pid: int) -> list:
    """Commands that show llama-server's connections with the OS's own tools, so nobody has to trust this page."""
    if system == "Windows":
        return [{"label": "TCP connections (PowerShell)", "cmd": f"Get-NetTCPConnection -OwningProcess {pid}"},
                {"label": "UDP sockets (PowerShell)", "cmd": f"Get-NetUDPEndpoint -OwningProcess {pid}"}]
    if system == "Darwin":
        return [{"label": "Network connections (Terminal)", "cmd": f"lsof -nP -a -p {pid} -i"},
                {"label": "Live traffic per connection (Terminal)", "cmd": f"nettop -p {pid}"}]
    return [{"label": "Network connections (terminal)", "cmd": f'ss -tunap | grep "pid={pid},"'},
            {"label": "The same with lsof (terminal)", "cmd": f"lsof -nP -a -p {pid} -i"}]
