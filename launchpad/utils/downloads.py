"""Downloading a model into models/: the one place that checks, fetches, verifies and renames model files.

run(repo, files, ...) is the whole job, for the setup page, the radar's terminal download, model-setup's three
install flows and the image-support (projector) download:
  1. names: every repo and file name is a plain Hugging Face name, or nothing is touched;
  2. the gate: every part still to download has a published SHA-256 (one Hub request per job, the hashes are then
     passed down to each part), else nothing is written to models/;
  3. the parts, in order: a part already in models/ is skipped; the others are checked for disk space, claimed for
     their repo, fetched, size-checked, compared with the published SHA-256 and renamed into place.
The SHA-256 is computed while the bytes arrive (hub.fetch_file hands the digest back), so a finished file is never
read a second time. A failure is a code in Result.error ("" = success), never a module global.

Domain layer: the standard library, hub, state, gguf and term only. It imports neither model_setup, ui_server nor
hf_radar. It writes only inside models_dir() (the claim file, the .part file, the final rename) and the state file
(through state.update); it deletes nothing. tests/test_source_audit.py checks both.
"""
from __future__ import annotations

import collections
import os
import shutil
import time
import urllib.error
from pathlib import Path

import gguf
import hub
import state
from term import Style, err, human_size

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/
PROGRESS_EVERY = 0.5            # seconds between the state-file writes of a download's progress (the page polls at 500 ms)


def models_dir() -> Path:
    return Path(os.environ.get("MODELS_DIR") or ROOT / "models")


class Every:
    """due() is True the first time, then at most once per `seconds`. Used to write download progress to the
    state file twice a second instead of once per 1 MiB chunk (each write rewrites the whole file)."""

    def __init__(self, seconds: float, clock=time.monotonic):
        self.seconds, self.clock, self.last = seconds, clock, None

    def due(self) -> bool:
        now = self.clock()
        if self.last is None or now - self.last >= self.seconds:
            self.last = now
            return True
        return False


class Failed(Exception):
    """A download that did not finish. .code is why: "name", "hub-unreachable", "no-checksum", "disk", "network",
    "size", "checksum" or "cancelled"."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Result(collections.namedtuple("Result", "paths error file why", defaults=("",))):
    """What run() did. paths: the model files in part order (parts that were already there included; on a failure,
    the parts before the one that failed). error: "" on success, else the code of Failed. file: the file it failed on.
    why: for "hub-unreachable", the Hub's failure in words (hub.failure_text: the network, a proxy, a refusal of the
    site), safe to print; "" otherwise."""
    __slots__ = ()

    @property
    def ok(self) -> bool:
        return not self.error


def source_file(path: Path) -> Path:
    return path.with_name(path.name + ".source")


def claim_file(path: Path, repo: str) -> None:
    """Remember which Hugging Face repo a model file (or its partial download) belongs to."""
    source_file(path).write_text(repo, encoding="utf-8")


def local_path(repo: str, file: str, size: int):
    """Where this repo's copy of `file` lives -> (path, already_there). Two repos may both ship `model.gguf`:
    a file is only this repo's if it was downloaded from it (or, with no record, if its size is the expected one).
    Otherwise this repo's copy gets a repo-prefixed name, so neither overwrites or stands in for the other."""
    name = Path(file).name                              # never write outside models/
    plain = models_dir() / name
    prefixed = models_dir() / f"{repo.replace('/', '--')}--{name}"
    shard = gguf.SHARD.match(name)
    if shard and int(shard.group("n")) != 1:
        # llama.cpp finds parts 2..N by part 1's name, so every part follows the name part 1 gets here.
        first = f"{shard.group('stem')}-00001-of-{shard.group('total')}.gguf"
        p = plain if local_path(repo, first, 0)[0].name == first else prefixed
        src = source_file(p)
        owner = src.read_text(encoding="utf-8").strip() if src.is_file() else ""
        return p, p.is_file() and (owner == repo or (not owner and (not size or p.stat().st_size == size)))
    for p in (plain, prefixed):
        src = source_file(p)
        owner = src.read_text(encoding="utf-8").strip() if src.is_file() else ""
        if owner == repo or (not owner and p.is_file() and (not size or p.stat().st_size == size)):
            return p, p.is_file()
    if not plain.exists() and not source_file(plain).exists() and not plain.with_name(name + ".part").exists():
        return plain, False
    return prefixed, False


def _refuse_unchecked(code: str, first: str, file_wording: bool, why: str = "") -> None:
    """Say, on stderr, why the checksum gate refused (rule 3). `file_wording`: the words of a single-file download,
    which name the file in both messages; a model's gate speaks of "the checksum" and "it". `why`: what the Hub
    lookup failed with (a blocked network, a proxy and a refusal of the site are told apart)."""
    if code == "hub-unreachable":
        err(f"{Style.RED}Not downloaded:{Style.R} could not fetch the checksum"
            f"{f' for {first}' if file_wording else ''} from Hugging Face. {why} Nothing was written to models/.")
    else:
        err(f"{Style.RED}Not downloaded:{Style.R} Hugging Face publishes no SHA-256 checksum for {first}, "
            f"so {'the file' if file_wording else 'it'} cannot be checked. Nothing was written to models/.")


def download_part(repo: str, file: str, size: int, expected: str, on_progress=None, revision: str = "") -> Path:
    """One part into models/ -> its final path, or Failed(code). `expected` is the SHA-256 to match: the one Hugging
    Face publishes for it, or (with `revision`, a catalog model) the one in this app's catalog, fetched from that
    commit and no other. The names were checked by run(). A partial file is kept for resume, except one whose
    checksum is wrong: that one is emptied so the next try starts over."""
    dest, _ = local_path(repo, file, size)
    part = dest.with_name(dest.name + ".part")
    models_dir().mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(models_dir()).free
    if size and free < size * 105 // 100:
        err(f"{Style.RED}Not enough free disk space{Style.R}: need about {human_size(size * 105 // 100)}, "
            f"have {human_size(free)}.")
        raise Failed("disk")
    err(f"{Style.ORANGE}●{Style.R} Downloading {dest.name} ({human_size(size)})")
    claim_file(dest, repo)                              # so a resume, or another repo, knows whose bytes these are
    try:
        digest = hub.fetch_file(hub.hf_resolve_url(repo, file, revision or "main"), part, size, on_progress)
    except (urllib.error.URLError, OSError) as e:
        err(f"{Style.RED}Download failed{Style.R} ({e}). Run the command again to resume.")
        raise Failed("network") from e
    got = part.stat().st_size if part.exists() else 0
    if size and got != size:
        err(f"{Style.RED}Downloaded size ({got}) does not match the expected size ({size}).{Style.R} Run again to resume.")
        raise Failed("size")
    source = "the hash in this app's catalog" if revision else "the SHA-256 Hugging Face publishes"
    err(f"  Checking the file against {source}...")
    matches = "the hash in this app's catalog" if revision else "the checksum Hugging Face publishes"
    differs = "the hash in this app's catalog" if revision else "the one Hugging Face publishes"
    if digest != expected:
        open(part, "wb").close()                        # emptied, not resumed: these bytes are not the expected file
        err(f"{Style.RED}The SHA-256 checksum does not match {differs}.{Style.R} "
            "The file was not kept; run the command again to download it from the start.")
        raise Failed("catalog-checksum" if revision else "checksum")
    err(f"{Style.GREEN}✔{Style.R} SHA-256 matches {matches}.")
    os.replace(part, dest)
    return dest


def run(repo: str, files: list, *, progress=None, cancelled=None, track=None, on_start=None,
        file_wording: bool = False, pin=None) -> Result:
    """Download every part of a model, [(file, size), ...], into models/ -> Result(paths, error, file).
    progress(done_bytes, file): after each chunk and once at the end of each part (done counts all parts so far).
    cancelled(): asked after each chunk and before each part; True stops with error "cancelled" and keeps the .part.
    track: a dict of state-file keys (dl_title, dl_file, dl_total) turns on the dl_* state: dl_active, dl_state,
      dl_done and dl_total are written at the start, dl_done at most every PROGRESS_EVERY seconds and exactly at the
      end of every part, and a failure leaves dl_active 0 and dl_state "error" (or "cancelled"). On success dl_active
      stays 1 and dl_state "downloading": what comes next (the speed test) is the caller's to say.
    on_start(): called once the checks have passed, just before the first part is fetched.
    file_wording: the gate's refusal names the file (what a single-file download says).
    pin: (revision, {file: sha256}) for a catalog model: the file is fetched from that commit and must match the
      catalog's hash. The Hub is still asked; if it lists another hash for the file, the repo changed after the catalog
      was checked and nothing is downloaded ("changed"). A Hub that cannot be reached does not stop a pinned download.
      Without pin (search, New models, radar) the hash Hugging Face publishes today is the one to match."""
    revision, pinned = pin if pin else ("", {})
    tracked = track is not None
    total = sum(size for _, size in files)
    if tracked:
        state.update({"dl_active": "1", "dl_state": "downloading", "dl_repo": repo, "dl_file": files[0][0] if files else "",
                      "dl_done": 0, "dl_total": total, **track})
    paths: list = []

    def stop(code: str, file: str, why: str = "") -> Result:
        if tracked:
            state.update({"dl_active": "0", "dl_state": "cancelled" if code == "cancelled" else "error"})
        return Result(paths, code, file, why)

    try:
        for f, _ in files:
            if not hub.hf_name_ok(repo, f):
                err(f"{Style.RED}Not a plain Hugging Face name{Style.R}: {repo!r} / {f!r}. Nothing was downloaded.")
                return stop("name", f)
        todo = [f for f, size in files if not local_path(repo, f, size)[1]]
        hashes = {}
        if todo and pin:                                # a catalog model: its own hash, the Hub only as a second opinion
            hashes = {f: pinned.get(f) for f in todo}
            if not all(hashes.values()):
                first = next(f for f in todo if not hashes[f])
                err(f"{Style.RED}Not downloaded:{Style.R} this app's catalog has no SHA-256 for {first}. "
                    "Nothing was written to models/.")
                return stop("no-checksum", first)
            live = hub.published_hashes(repo)
            moved = [f for f in todo if isinstance(live, dict) and live.get(f) not in (None, "", hashes[f])]
            if moved:
                err(f"{Style.RED}Not downloaded:{Style.R} Hugging Face now lists a different SHA-256 for {moved[0]} than "
                    "this app's catalog. The repository changed after the catalog was checked. "
                    "Nothing was written to models/.")
                return stop("changed", moved[0])
        elif todo:                                      # one Hub request for the whole job, however many parts
            hashes = hub.published_hashes(repo)
            missing = None if hashes is None else [f for f in todo if not hashes.get(f)]
            if hashes is None or missing:
                code, first = ("hub-unreachable", todo[0]) if hashes is None else ("no-checksum", missing[0])
                why = hub.last_failure() if hashes is None else ""      # read at once: it belongs to this thread's last call
                _refuse_unchecked(code, first, file_wording, why)
                return stop(code, first, why)
        if on_start:
            on_start()
        write_due = Every(PROGRESS_EVERY)               # per-chunk progress reaches the state file twice a second
        base = 0
        for f, size in files:
            if cancelled and cancelled():               # asked to stop between the parts of a split model
                return stop("cancelled", f)
            dest, have = local_path(repo, f, size)

            def on_chunk(done, b=base, fn=f):
                if cancelled and cancelled():
                    raise Failed("cancelled")
                if progress:
                    progress(b + done, fn)
                if tracked and write_due.due():
                    state.update({"dl_done": b + done})
            expected = hashes.get(f)
            if not have and not expected:               # it was here when the gate looked, and is gone: no hash in hand
                return stop("no-checksum", f)
            try:
                paths.append(dest if have else download_part(repo, f, size, expected, on_chunk,
                                                                   **({"revision": revision} if revision else {})))
            except Failed as e:
                return stop(e.code, f)
            base += size
            if tracked:
                state.update({"dl_done": base})         # exact at the end of each part (chunk writes are throttled)
            if progress:
                progress(base, f)
        return Result(paths, "", "")
    except Exception:
        if tracked:
            state.update({"dl_active": "0", "dl_state": "error"})
        raise
