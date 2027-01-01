"""The Hub door: the one module that opens a connection to Hugging Face (and reads the Ollama library page).

Everything that talks to the Hub goes through here: the https-only opener, GET helpers with a size cap, the
model-file download, and the lookups of published SHA-256 checksums. llama_install.py keeps its own GitHub-only
opener; no other module opens a network connection (tests/test_source_audit.py checks both).

Lower layer: the standard library and hf_discover (the repo-name pattern) only. It never imports model_setup, the
setup server or any domain module, and it prints nothing but the progress bar of a download on a terminal.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from http.client import HTTPException
from pathlib import Path

import hf_discover

HF_API = os.environ.get("HF_API", "https://huggingface.co/api")
HF_BASE = os.environ.get("HF_BASE", "https://huggingface.co")
COMMIT = re.compile(r"[0-9a-f]{40}")          # a Hugging Face commit id (the catalog's revision)
HF_FILE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,200}(/[A-Za-z0-9_][A-Za-z0-9._-]{0,200}){0,4}")
DISK_RESERVE = 1 << 30            # a download whose size is not listed stops while this much of the disk is still free
# The number is term.VERSION, repeated: this low layer may not import term (test_release keeps them equal).
USER_AGENT = "local-ai-launchpad/0.1.0 (https://github.com/kunalsuri/local-ai-launchpad)"


def hf_name_ok(repo: str, file: str) -> bool:
    """Plain Hugging Face names only. Names come from the Hub (and maybe, later, from MCP tools): no path tricks
    (.., \\, C:, /abs) and no character a shell acts on, since names also go into commands the user pastes."""
    return bool(hf_discover.REPO.fullmatch(repo or "") and HF_FILE.fullmatch(file or ""))


def hf_account_ok(name) -> bool:
    """A plain Hugging Face account name (the same character rule as the first half of a repo name)."""
    return isinstance(name, str) and bool(hf_discover.ACCOUNT.fullmatch(name))


def hf_resolve_url(repo: str, file: str, revision: str = "main") -> str:
    """Where one file of a repo is downloaded from (HF_BASE can point at a mirror). Names are checked by hf_name_ok.
    `revision` is "main" (whatever the owner has there today) or a 40-digit commit id (the catalog's pin: the file
    as it was when the catalog was written)."""
    if revision != "main" and not COMMIT.fullmatch(revision or ""):
        raise ValueError(f"not a Hugging Face commit id: {revision!r}")
    return f"{HF_BASE}/{repo}/resolve/{revision}/{file}"


def redirect_ok(url: str) -> bool:
    return url.lower().startswith("https://")


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not redirect_ok(newurl):
            raise urllib.error.URLError(f"refused a redirect away from https: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTPS = urllib.request.build_opener(_HttpsOnly)


@contextmanager
def broken_answers():
    """Around opening and reading an answer from the internet: one that is cut off or is not HTTP raises an OSError here,
    and JSON nested without end a ValueError. The HTTP library's own errors (IncompleteRead, BadStatusLine, LineTooLong) and
    json's RecursionError are neither, so they went past every `except (OSError, ValueError)` as a traceback."""
    try:
        yield
    except HTTPException as e:
        raise ConnectionError(f"the answer was cut off or is not HTTP: {type(e).__name__}") from e
    except RecursionError as e:
        raise ValueError("the answer is nested too deeply") from e


def urlopen(req, timeout):
    """urllib's urlopen, except that a redirect may not leave https (a model is never fetched over plain http)."""
    return _HTTPS.open(req, timeout=timeout)


JSON_LIMIT = 64 * 1048576       # a JSON answer larger than this is refused (ValueError), never read without bound


def http_get(url: str, timeout: int = 25, limit: int | None = None) -> str:
    """A GET answer as text. With a limit, at most that many bytes are read (a cut character becomes U+FFFD).
    Without one, an answer over JSON_LIMIT bytes raises ValueError instead of filling memory."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with broken_answers(), urlopen(req, timeout=timeout) as resp:
        if limit is None:
            body = resp.read(JSON_LIMIT + 1)
            if len(body) > JSON_LIMIT:
                raise ValueError(f"answer from {url} is larger than {JSON_LIMIT} bytes")
            return body.decode("utf-8")
        return resp.read(limit).decode("utf-8", errors="replace")


_NETWORK_DETAIL = ((ConnectionRefusedError, "connection refused"), (TimeoutError, "timed out"),
                   (ConnectionResetError, "connection reset"))


DETAIL_SHOWN = 160


def _shown(text, fallback: str = "") -> str:
    """Text taken from an exception (a proxy's reason phrase, an OS error message), made safe to print: one line of
    printable ASCII (0x20-0x7E), every other run of characters (escape and control characters, line breaks, other
    scripts) collapsed to one space, cut at DETAIL_SHOWN characters. A proxy, or anyone on the plain-HTTP link to
    it, chooses these words; they must not be able to write to the terminal. `fallback` stands in for words that
    are all removed."""
    kept = " ".join(re.sub(r"[^\x20-\x7e]+", " ", str(text)).split()) or fallback
    return kept if len(kept) <= DETAIL_SHOWN else kept[:DETAIL_SHOWN - 3] + "..."


def _network_detail(exc) -> str:
    """The short reason of a request that got no answer: "connection refused", "timed out", the proxy's own words
    ("Tunnel connection failed: 403 Forbidden") or whatever the error says, always safe to print (see _shown)."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    for kind, text in _NETWORK_DETAIL:
        if isinstance(reason, kind):
            return text
    return _shown(reason, type(reason).__name__)


def failure_text(exc, host: str) -> str:
    """Why a request to `host` failed, in words the user can act on. Pure: no I/O. The words taken from the
    exception are made safe to print (_shown): they can come from a proxy.
    - No answer at all (connection refused, timeout, DNS, TLS, a proxy that refuses the tunnel) is the network.
      urllib raises a proxy's "403 Forbidden" to a CONNECT as URLError(OSError("Tunnel connection failed: 403 ...")),
      not as HTTPError, so that case lands here and is never called "gated".
    - HTTPError 404 and 401: not found, or private or gated. Hugging Face answers an unauthenticated 401 for a
      private or gated repository AND for one that does not exist, and huggingface_hub 2.7.0
      (src/huggingface_hub/utils/_http.py, lines 953-963) treats both as RepositoryNotFound. This launcher never
      sends a token, so a 401 says no more than a 404 does.
    - HTTPError 403 from the site itself: refused, private or gated; any other code is said as it is.
    - A ValueError (answer too large, not JSON) is an answer that could not be read, not a network failure."""
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        if code == 404:
            return f"{host} says: not found (misspelled, private or gated). Check the name."
        if code == 401:
            return (f"{host} refused the request (HTTP 401): the repository was not found, or is private or gated "
                    "(Hugging Face answers the same for both). Check the name.")
        if code == 403:
            return f"{host} refused the request (HTTP {code}): the repository is private or gated."
        return f"{host} answered with an error (HTTP {code}). Try again later."
    if isinstance(exc, ValueError):
        return f"{host} sent an answer that could not be read ({_shown(exc, type(exc).__name__)})."
    return (f"No answer from {host} (network, firewall or proxy: {_network_detail(exc)}). If this computer blocks "
            "that site (firewall, proxy), models cannot be fetched; try again on another network.")


_failure = threading.local()    # .text: why the last http_json / http_text on this thread got no answer ("" after one that did)


def last_failure(host: str = "huggingface.co") -> str:
    """The failure_text of the last http_json / http_text call on this thread that returned None. Read it right after
    such a call. With no failure on record (or after an answer: the Hub may have sent something that was not what
    was asked for) it says only that nothing usable came back, and does not name a cause."""
    return getattr(_failure, "text", "") or (
        f"No usable answer from {host}. If this computer blocks that site (firewall, proxy), models cannot be "
        "fetched; try again on another network.")


def _note_failure(exc, url: str) -> None:
    _failure.text = failure_text(exc, urllib.parse.urlparse(url).hostname or "the Hub")


def http_json(url: str):
    """The JSON answer, or None when there is none (the reason is then in last_failure())."""
    _failure.text = ""
    try:
        with broken_answers():
            return json.loads(http_get(url, int(os.environ.get("LP_HTTP_TIMEOUT", "25"))))
    except (urllib.error.URLError, OSError, ValueError) as e:
        _note_failure(e, url)
        return None


HUB_WORKERS = 4                 # at most this many requests to the Hub at once; kept small on purpose, the Hub's
                                # anonymous rate limits are not documented here


def fetch_many(fetch, items: list, workers: int | None = None, on_done=None) -> list:
    """[fetch(item) for item in items], same results in the same order, but up to `workers` calls at once (default
    HUB_WORKERS, read at call time) in plain threads, all joined before returning. One worker or one item runs in the
    calling thread. If a call raises, the exception of the lowest index is re-raised once every thread has finished
    (what a plain loop would have raised first); the items after it may or may not have been fetched.
    on_done(count) runs on a worker thread, under a lock, once per finished item: count is 1..n, in order."""
    workers = HUB_WORKERS if workers is None else workers
    results, done = [None] * len(items), [0]
    if workers <= 1 or len(items) <= 1:
        for i, item in enumerate(items):
            results[i] = fetch(item)
            if on_done:
                on_done(i + 1)
        return results
    lock, errors, nxt = threading.Lock(), {}, [0]

    def work():
        while True:
            with lock:
                i = nxt[0]
                nxt[0] += 1
            if i >= len(items):
                return
            try:
                value, err = fetch(items[i]), None
            except BaseException as e:              # re-raised in the caller, lowest index first
                value, err = None, e
            with lock:
                if err is not None:
                    errors[i] = err
                else:
                    results[i] = value
                done[0] += 1
                if on_done:
                    on_done(done[0])
    threads = [threading.Thread(target=work, daemon=True) for _ in range(min(workers, len(items)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[min(errors)]
    return results


TEXT_LIMIT = 2 * 1048576       # a web page is read up to this many bytes (viewing a list, never a model file)


def http_text(url: str, limit: int = TEXT_LIMIT):
    """A GET answer as text, read up to `limit` bytes -> str, or None when there was no answer. For web pages only."""
    _failure.text = ""
    try:
        return http_get(url, int(os.environ.get("LP_HTTP_TIMEOUT", "25")), limit)
    except (urllib.error.URLError, OSError, ValueError) as e:
        _note_failure(e, url)
        return None


HEADER_BYTES = 8 * 1048576      # a model's metadata, read before its vocabulary, fits well inside this


def http_open(url: str, headers: dict):
    """An open binary response (a context manager). Used to read the first megabytes of a model file. The caller reads
    it inside broken_answers()."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Range": headers.get("Range", "")})
    return urlopen(req, timeout=int(os.environ.get("LP_HTTP_TIMEOUT", "25")))


def _human_size(n: int) -> str:
    """The size text of the download bar. The same rule as model_setup.human_size (a lower layer cannot import it;
    tests/test_hub.py checks that the two agree)."""
    return f"{n / 1073741824:.1f} GB" if n >= 1073741824 else f"{n // 1048576} MB"


_digests = {}
_digest_lock = threading.Lock()


def _identity(path):
    stat = path.stat()
    return (path.absolute(), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _cache_digest(identity, digest):
    with _digest_lock:
        if len(_digests) >= 256:
            _digests.pop(next(iter(_digests)))
        _digests[identity] = digest


def remember_digest(path: Path, digest: str) -> None:
    """Keep the streaming checksum after rename so launching the model does not read it all again."""
    _cache_digest(_identity(path), digest)


def local_digest(path: Path) -> str:
    """Cache catalog checks only while the same file and timestamps remain in place."""
    identity = _identity(path)
    with _digest_lock:
        cached = _digests.get(identity)
    if cached:
        return cached
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if identity != _identity(path):
        raise OSError("Model file changed during verification.")
    _cache_digest(identity, digest)
    return digest


def fetch_file(url: str, dest_part: Path, size: int, on_progress=None, free_bytes=None) -> str:
    """Download with resume (HTTP Range) and a progress bar on stderr. on_progress(done_bytes) is optional.
    Returns the SHA-256 (hex) of the whole .part file, taken while the bytes arrive: no second reading of a big file.
    A resume hashes the bytes already there once, before the request; if the server ignores Range and sends the file
    from the start, the old bytes and their hash are dropped together. A file with a listed size never grows past it;
    one with no listed size (0) stops, emptied, before it would leave less than DISK_RESERVE free: free_bytes() says
    how much is free (downloads.py passes it; this module does not measure the disk). Without it, such a file is
    refused at its first chunk rather than fetched without a bound."""
    have = dest_part.stat().st_size if dest_part.exists() else 0
    if size and have == size:
        return local_digest(dest_part)
    if size and have > size:
        have = 0
    digest = hashlib.sha256()
    headers = {"User-Agent": USER_AGENT}
    if have:
        headers["Range"] = f"bytes={have}-"
        with open(dest_part, "rb") as old:
            left = have
            while left > 0:
                block = old.read(min(1 << 20, left))
                if not block:
                    break
                digest.update(block)
                left -= len(block)
    with broken_answers(), urlopen(urllib.request.Request(url, headers=headers), timeout=60) as resp:
        if have and resp.status != 206:      # server ignored Range: start over
            have, digest = 0, hashlib.sha256()
        with open(dest_part, "ab" if have else "wb") as out:
            done = have
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                if size and done + len(chunk) > size:       # never past the listed size: a server must not fill the disk
                    raise OSError(f"the server sent more than the {size} bytes Hugging Face lists for this file")
                if not size and (free_bytes is None or free_bytes() - len(chunk) < DISK_RESERVE):
                    out.truncate(0)                         # no listed size: stop before the disk is full, keep nothing
                    why = ("no way to check the free disk space was given" if free_bytes is None else
                           f"it would leave less than {_human_size(DISK_RESERVE)} free on the disk")
                    raise OSError(f"the file has no listed size and {why}, so the download was stopped and the "
                                  "partial file emptied")
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done)
                if size and sys.stderr.isatty():
                    sys.stderr.write(f"\r  {done * 100 // size:3d}%  {_human_size(done)} / {_human_size(size)}")
                    sys.stderr.flush()
    if sys.stderr.isatty():
        sys.stderr.write("\n")
    return digest.hexdigest()


_hash_memo = threading.local()  # .memo is a {repo: hashes} dict while this thread is inside a hash_session, else absent/None


class hash_session:
    """One checksum lookup per download job: inside `with hash_session():` published_hashes() remembers each repo's
    answer, so the gate and every part of a split model share one Hub request. The hashes are read once at the start
    of the job and used for its parts: same source, same request, just not repeated. Per thread; sessions nest (the
    inner one reuses the outer memo) and the memo is dropped when the outermost one exits. Outside a session nothing
    is remembered."""

    def __enter__(self):
        self.outer = getattr(_hash_memo, "memo", None) is not None
        if not self.outer:
            _hash_memo.memo = {}
        return self

    def __exit__(self, *exc):
        if not self.outer:
            _hash_memo.memo = None
        return False


def published_hashes(repo: str):
    """{file name: SHA-256} that Hugging Face publishes for a repo's files: GET /api/models/REPO?blobs=true ->
    siblings[].lfs.sha256 (the key huggingface_hub's client reads). None when the Hub gave no answer (not the
    same as {}: an answer that lists no checksums). Inside a hash_session a dict answer is remembered per repo;
    None never is, so a later call asks again."""
    memo = getattr(_hash_memo, "memo", None)
    if memo is not None and repo in memo:
        return memo[repo]
    data = http_json(f"{HF_API}/models/{repo}?blobs=true")
    hashes = None if data is None else hashes_of(data)
    if memo is not None and isinstance(hashes, dict):
        memo[repo] = hashes
    return hashes


def hashes_of(data) -> dict:
    """{file name: SHA-256} in a Hub model answer that was fetched with ?blobs=true (siblings[].lfs.sha256).
    Anything that is not a 64-digit hex string is left out, so a file is only listed when it can be checked."""
    siblings = data.get("siblings") if isinstance(data, dict) else None
    out = {}
    for s in siblings if isinstance(siblings, list) else []:
        if not isinstance(s, dict) or not isinstance(s.get("rfilename"), str):
            continue
        lfs = s.get("lfs")
        sha = str(lfs.get("sha256") or "").lower() if isinstance(lfs, dict) else ""
        if re.fullmatch(r"[0-9a-f]{64}", sha):
            out[s["rfilename"]] = sha
    return out


def published_sha256(repo: str, file: str):
    """The SHA-256 Hugging Face publishes for a file, "" when there is none (not an LFS file), None when the Hub
    could not be reached."""
    hashes = published_hashes(repo)
    return None if hashes is None else hashes.get(file, "")


def files_without_checksum(repo: str, files: list):
    """The names in `files` that Hugging Face publishes no SHA-256 for, or None when the Hub could not be reached.
    Every part of a split model needs its own, so a split model is refused when any part is in this list.
    One Hub request for all of them."""
    hashes = published_hashes(repo)
    return None if hashes is None else [f for f in files if f not in hashes]
