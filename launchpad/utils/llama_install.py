"""local-ai-launchpad: install llama.cpp from the setup page, when no working llama-server was found or the one
found cannot use this computer's GPU.

  Windows, Linux  download the build that fits this machine (CUDA for NVIDIA, Vulkan for another GPU, else CPU) from
                  the official ggml-org/llama.cpp GitHub releases, over HTTPS, and unpack it into the project's bin/
                  folder. No admin rights, nothing system-wide. CUDA builds come with the CUDA runtime archive the
                  release publishes next to them.
  macOS           run `brew install llama.cpp`, only if Homebrew was found. Otherwise the page keeps its instructions.

Checks: the release listing must point at github.com/ggml-org/llama.cpp/releases/download/...; redirects may only go
to GitHub's own download hosts over HTTPS; the size must match the listing; the SHA-256 must match. There is no
install without a SHA-256: with no utils/llama_pin.json the value is the "digest" GitHub lists for the asset (it comes
from the same reply as the file, so it proves the download is intact, not that the release is trustworthy), and an
asset with no digest is refused. With the optional pin file ({"tag", "checked", "assets": {name: sha256}}) that tag
is installed and only the pinned values count; an asset the pin does not list is refused. The unpacked
llama-server must answer `--version` before anything is moved into bin/. Archives that would write outside bin/ are
refused. Work happens in bin/.launchpad-install, which is removed afterwards.

Python standard library plus hub.broken_answers (what a cut-off answer raises).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import hub

REPO = "ggml-org/llama.cpp"
LATEST_RELEASE = f"https://api.github.com/repos/{REPO}/releases/latest"
# llama.cpp publishes binaries in bNNNN releases marked prerelease (release-publish.yml); /releases/latest skips
# those and returns the stable vX.Y release, whose only asset is nightly-tag.txt naming the bNNNN release with the
# binaries (make-release.yml). So: follow that tag, else take the newest listed release that has a build.
RELEASE_BY_TAG = f"https://api.github.com/repos/{REPO}/releases/tags/{{tag}}"
RELEASES_LIST = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
NIGHTLY_TAG_FILE = "nightly-tag.txt"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
# whisper.cpp (the speech lab's whisper-server): its releases are cut by hand and created as prereleases
# (.github/workflows/release.yml, workflow_dispatch, `prerelease: true`), so /releases/latest, which skips prereleases,
# is never used: the newest listed release that has an archive for this machine is.
WHISPER_REPO = "ggml-org/whisper.cpp"
WHISPER_RELEASES_LIST = f"https://api.github.com/repos/{WHISPER_REPO}/releases?per_page=20"
WHISPER_DOWNLOAD_PREFIX = f"https://github.com/{WHISPER_REPO}/releases/download/"
WHISPER_DIR = "whisper"          # bin/whisper/: its own folder, see WhisperInstaller
REDIRECT_HOSTS = ("github.com",)
REDIRECT_SUFFIX = ".githubusercontent.com"
STAGING = ".launchpad-install"
USER_AGENT = "local-ai-launchpad"
BREW_CMD = ["install", "llama.cpp"]
PIN_FILE = Path(__file__).with_name("llama_pin.json")      # optional: see load_pin
KIND_LABEL = {"cuda": "CUDA build for your NVIDIA graphics card", "vulkan": "Vulkan build for your graphics card",
              "cpu": "CPU build"}


# --- Choosing the archive ----------------------------------------------------------------------------
def arch_of(machine: str) -> str:
    m = (machine or "").lower()
    if m in ("x86_64", "amd64", "x64"):
        return "x64"
    if m in ("aarch64", "arm64"):
        return "arm64"
    return ""


def download_url_ok(url: str, prefix: str = DOWNLOAD_PREFIX) -> bool:
    """Only https://github.com/ggml-org/llama.cpp/releases/download/<tag>/<file> (or, with the whisper.cpp prefix,
    the same for whisper.cpp). A llama.cpp link is refused for whisper.cpp and the other way round."""
    return url.startswith(prefix) and urlparse(url).hostname == "github.com" and ".." not in url


def redirect_ok(url: str) -> bool:
    """GitHub sends release downloads on to its own storage hosts; nowhere else, and never over plain HTTP."""
    u = urlparse(url)
    host = u.hostname or ""
    return u.scheme == "https" and (host in REDIRECT_HOSTS or host.endswith(REDIRECT_SUFFIX))


def _version_key(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def _assets(release, prefix: str = "") -> list:
    """The files of a GitHub release answer that have a name and an address in the official project; [] for anything
    that is not a release."""
    listed = release.get("assets") if isinstance(release, dict) else None
    return [a for a in listed if isinstance(a, dict) and isinstance(a.get("name"), str)
            and download_url_ok(str(a.get("browser_download_url", "")), prefix or DOWNLOAD_PREFIX)] if isinstance(listed, list) else []


def plan(release: dict, system: str, machine: str, gpu_kind: str, variant: str = "auto", cuda_max: str = "") -> dict:
    """The archive(s) for this machine -> {"kind", "tag", "assets", "why"} or {"error": text}.
    cuda_max: the newest CUDA the NVIDIA driver runs (nvidia-smi's "CUDA Version"), "" if unknown. A CUDA build newer
    than that would not start, so only builds at or below it are used; unknown keeps the oldest build."""
    arch = arch_of(machine)
    if system not in ("Windows", "Linux"):
        return {"error": "Release downloads are used on Windows and Linux only."}
    if not arch:
        return {"error": f"There is no llama.cpp release build for this processor ({machine})."}
    by_name = {a["name"]: a for a in _assets(release)}
    tag = str(release.get("tag_name") or "")
    plat, ext = ("win", r"\.zip") if system == "Windows" else ("ubuntu", r"\.tar\.gz")
    t = re.escape(tag)

    def one(pattern):
        return next((a for n, a in sorted(by_name.items()) if re.fullmatch(pattern, n)), None)

    wanted = ["cpu"] if variant == "cpu" else {"nvidia": ["cuda", "vulkan", "cpu"], "gpu": ["vulkan", "cpu"]}.get(gpu_kind, ["cpu"])
    notes = []
    for kind in wanted:
        if kind == "cuda":
            builds = {}
            for n in by_name:
                m = re.fullmatch(rf"llama-{t}-bin-{plat}-cuda-(\d+(?:\.\d+)*)-{arch}{ext}", n)
                if m:
                    builds[m.group(1)] = by_name[n]
            limit = _version_key(cuda_max) if re.fullmatch(r"\d+(?:\.\d+)*", cuda_max or "") else None
            too_new = []
            for ver in sorted(builds, key=_version_key):         # oldest CUDA first: it runs on the oldest drivers
                if limit is not None and _version_key(ver) > limit:
                    too_new.append(ver)
                    continue
                rt = (rf"cudart-llama-bin-win-cuda-{re.escape(ver)}-{arch}\.zip" if system == "Windows"
                      else rf"cudart-llama-{t}-bin-ubuntu-cuda-{re.escape(ver)}-{arch}\.tar\.gz")
                runtime = one(rt)
                if runtime:
                    known = (f" (your driver runs CUDA up to {cuda_max})" if limit is not None
                             else " (your driver's CUDA version is not known, so the oldest build was chosen)")
                    return {"kind": "cuda", "tag": tag, "assets": [builds[ver], runtime],
                            "why": f"CUDA {ver} build, for your NVIDIA graphics card{known}."}
            if too_new:
                notes.append(f"Your NVIDIA driver runs CUDA up to {cuda_max}, but this release's CUDA builds need "
                             f"{' or '.join(too_new)}. Update the NVIDIA driver to get the CUDA build.")
            else:
                notes.append("No CUDA build with its CUDA runtime archive was found in this release.")
        elif kind == "vulkan":
            a = one(rf"llama-{t}-bin-{plat}-vulkan-{arch}{ext}")
            if a:
                return {"kind": "vulkan", "tag": tag, "assets": [a], "why": " ".join(notes + ["Vulkan build, for your graphics card."])}
            notes.append("No Vulkan build was found in this release.")
        else:
            cpu = rf"llama-{t}-bin-win-cpu-{arch}\.zip" if system == "Windows" else rf"llama-{t}-bin-ubuntu-{arch}\.tar\.gz"
            a = one(cpu)
            if a:
                return {"kind": "cpu", "tag": tag, "assets": [a], "why": " ".join(notes + ["CPU build."])}
    return {"error": f"The latest llama.cpp release ({tag or 'unknown'}) has no build for {system} {arch}. " + " ".join(notes)}


# --- The optional pin -----------------------------------------------------------------------------------
def load_pin(path=None):
    """The optional pin file -> (pin or None, error). A missing file is (None, ""): the newest build is used and GitHub's
    digest is required. A file that exists but is not {"tag": "bNNNN", "assets": {name: 64 hex}} is an error, never
    ignored: an install must not fall back to less checking because the pin was damaged."""
    path = Path(path or PIN_FILE)
    if not path.is_file():
        return None, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, f"The llama.cpp pin file {path.name} could not be read ({e}). Nothing was installed."
    data = data if isinstance(data, dict) else {}
    assets = data.get("assets")
    if (not isinstance(data.get("tag"), str) or not tag_number(data["tag"]) or not isinstance(assets, dict) or not assets
            or not all(isinstance(k, str) and isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for k, v in assets.items())):
        return None, (f"The llama.cpp pin file {path.name} is not valid (it needs a bNNNN \"tag\" and, for every asset, "
                      "a 64-character lowercase SHA-256). Nothing was installed.")
    return {"tag": data["tag"], "checked": str(data.get("checked") or ""), "assets": dict(assets)}, ""


def expected_sha256(asset: dict, pin) -> tuple:
    """(sha256, source, error) for one asset. Pinned: only the pin counts. Unpinned: GitHub's digest. No value: an error."""
    name = str(asset.get("name"))
    if pin is not None:
        want = pin["assets"].get(name)
        if not want:
            return "", "", (f"{name} is not in the pin file for llama.cpp {pin['tag']}, so there is no SHA-256 to check it "
                            "against. Nothing was installed.")
        return want, "pinned", ""
    digest = str(asset.get("digest") or "")
    if digest.startswith("sha256:") and re.fullmatch(r"[0-9a-fA-F]{64}", digest[7:]):
        return digest[7:].lower(), "verified", ""
    return "", "", (f"{name} has no published SHA-256 on GitHub, so it cannot be checked. Nothing was installed.")


# --- Downloading and checking ------------------------------------------------------------------------
class _GitHubOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not redirect_ok(newurl):
            raise urllib.error.URLError(f"refused a redirect to {urlparse(newurl).hostname or newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


LOOKUP_TIMEOUT = 8      # seconds per request when only asking "is there a newer release?": the page waits for it


def _open(url: str, accept: str = "*/*", timeout: float = 60):
    opener = urllib.request.build_opener(_GitHubOnly)
    return opener.open(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept}), timeout=timeout)


def http_json(url: str, timeout: float = 60):
    with hub.broken_answers(), _open(url, "application/vnd.github+json", timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def http_text(url: str, timeout: float = 60) -> str:
    """A small text asset of the official release (nightly-tag.txt): at most 1 KB is read."""
    if not download_url_ok(url):
        raise urllib.error.URLError(f"not an official llama.cpp release download: {url}")
    with hub.broken_answers(), _open(url, timeout=timeout) as r:
        return r.read(1024).decode("utf-8", "replace")


def find_release(fetch_json, fetch_text, system, machine, gpu_kind, variant="auto", cuda_max="", say=None,
                 pin_tag="") -> dict:
    """With pin_tag, only that release is looked at. Otherwise: the release and archive(s) for this machine -> plan(), with "release" naming where it came from.
    1. /releases/latest (has the build only if llama.cpp ever publishes binaries there);
    2. the bNNNN release its nightly-tag.txt names (llama.cpp's current layout);
    3. the newest of the last 20 releases that has a build for this machine, prereleases left out: llama.cpp is always
       the latest stable release (the one packagers such as Homebrew ship), never a daily build (the owner's rule)."""
    say = say or (lambda _msg: None)

    def try_release(rel, label):
        p = plan(rel if isinstance(rel, dict) else {}, system, machine, gpu_kind, variant, cuda_max=cuda_max)
        if "error" not in p:
            p["release"] = label
        return p

    if pin_tag:
        url = RELEASE_BY_TAG.format(tag=pin_tag)
        say(f"The pin file names {pin_tag}: {url}")
        rel = fetch_json(url)
        if not isinstance(rel, dict) or rel.get("tag_name") != pin_tag:
            return {"error": f"GitHub has no llama.cpp release {pin_tag}, the one the pin file names."}
        found = try_release(rel, f"{pin_tag} (pinned)")
        if "error" in found:
            found["error"] = found["error"].replace("The latest llama.cpp release", "The pinned llama.cpp release")
        return found

    say(f"Looking up the latest release: {LATEST_RELEASE}")
    latest = fetch_json(LATEST_RELEASE)
    latest = latest if isinstance(latest, dict) else {}
    first = try_release(latest, str(latest.get("tag_name") or "latest"))
    if "error" not in first:
        return first
    stable = str(latest.get("tag_name") or "")
    tag_asset = None
    for a in _assets(latest):
        if a["name"] == NIGHTLY_TAG_FILE:
            tag_asset = a
    if tag_asset:
        try:
            nightly = fetch_text(tag_asset["browser_download_url"]).strip()
        except (OSError, ValueError):
            nightly = ""
        if re.fullmatch(r"b\d+", nightly):
            say(f"Release {stable} has no binaries itself; its {NIGHTLY_TAG_FILE} names {nightly}")
            try:
                found = try_release(fetch_json(RELEASE_BY_TAG.format(tag=nightly)), f"{nightly} (the binaries of {stable})")
                if "error" not in found:
                    return found
            except (OSError, ValueError):
                pass
        else:
            say(f"{NIGHTLY_TAG_FILE} of {stable} does not name a bNNNN release: ignored")
    say(f"Looking through the latest releases: {RELEASES_LIST}")
    try:
        listing = fetch_json(RELEASES_LIST)
    except (OSError, ValueError):
        listing = []
    for rel in listing if isinstance(listing, list) else []:
        if isinstance(rel, dict) and not rel.get("draft") and not rel.get("prerelease"):
            found = try_release(rel, str(rel.get("tag_name") or "?"))
            if "error" not in found:
                return found
    return {"error": f"No stable llama.cpp release has a build for this computer (daily builds are not installed). "
                     f"{first['error']}"}


# --- whisper.cpp: choosing the archive ----------------------------------------------------------------
def whisper_plan(release: dict, system: str, machine: str, gpu_kind: str, variant: str = "auto", cuda_max: str = "") -> dict:
    """The whisper.cpp archive for this machine -> {"kind", "tag", "assets", "why"} or {"error": text}.
    Names follow whisper.cpp's release workflow: Linux whisper-bin-ubuntu-<arch>.tar.gz (CPU only); Windows x64
    whisper-bin-x64.zip (CPU), whisper-blas-bin-x64.zip (OpenBLAS), whisper-bin-win-cuda-<ver>-x64.zip (the zip has the
    CUDA DLLs inside: one archive); Windows arm64 whisper-bin-win-cpu-arm64.zip (the OpenCL and CUDA arm64 builds are
    never chosen automatically). 32-bit builds are never chosen. There is no macOS server program.
    variant: "auto", "cpu", "blas" or "cuda". cuda_max: as for plan(): the oldest CUDA build at or below it; unknown keeps the oldest build."""
    if system == "Darwin":
        return {"error": "macOS: no whisper-server release build (whisper.cpp publishes only an xcframework for Apple systems)."}
    if system not in ("Windows", "Linux"):
        return {"error": "Release downloads are used on Windows and Linux only."}
    arch = arch_of(machine)
    if not arch:
        return {"error": f"There is no whisper.cpp release build for this processor ({machine})."}
    by_name = {a["name"]: a for a in _assets(release, WHISPER_DOWNLOAD_PREFIX)}
    tag = str(release.get("tag_name") or "")
    win = system == "Windows"
    wanted = {"cpu": ["cpu"], "blas": ["blas", "cpu"], "cuda": ["cuda", "cpu"]}.get(
        variant, ["cuda", "cpu"] if gpu_kind == "nvidia" else ["cpu"])
    notes = []
    for kind in wanted:
        if kind == "cuda":
            if not (win and arch == "x64"):
                notes.append("whisper.cpp publishes a CUDA build for Windows on x64 only.")
                continue
            builds = {}
            for n in by_name:
                m = re.fullmatch(r"whisper-bin-win-cuda-(\d+(?:\.\d+)*)-x64\.zip", n)
                if m:
                    builds[m.group(1)] = by_name[n]
            def key(v):                         # "12.4" and "12.4.0" are the same version
                return (_version_key(v) + (0, 0, 0))[:3]
            limit = key(cuda_max) if re.fullmatch(r"\d+(?:\.\d+)*", cuda_max or "") else None
            ordered = sorted(builds, key=key)
            too_new = [v for v in ordered if limit is not None and key(v) > limit]
            fits = [v for v in ordered if v not in too_new]
            if fits:
                ver = fits[0]                   # the oldest build that fits runs on the most drivers
                known = (f" (your driver runs CUDA up to {cuda_max})" if limit is not None
                         else " (your driver's CUDA version is not known, so the oldest build was chosen)")
                return {"kind": "cuda", "tag": tag, "assets": [builds[ver]],
                        "why": f"CUDA {ver} build, for your NVIDIA graphics card{known}."}
            if too_new:
                notes.append(f"Your NVIDIA driver runs CUDA up to {cuda_max}, but this release's CUDA builds need "
                             f"{' or '.join(too_new)}. Update the NVIDIA driver to get the CUDA build.")
            else:
                notes.append("No CUDA build was found in this release.")
        elif kind == "blas":
            a = by_name.get("whisper-blas-bin-x64.zip") if win and arch == "x64" else None
            if a:
                return {"kind": "blas", "tag": tag, "assets": [a], "why": " ".join(notes + ["OpenBLAS build."])}
            notes.append("No OpenBLAS build was found for this computer.")
        else:
            name = ("whisper-bin-x64.zip" if arch == "x64" else "whisper-bin-win-cpu-arm64.zip") if win \
                else f"whisper-bin-ubuntu-{arch}.tar.gz"
            if name in by_name:
                return {"kind": "cpu", "tag": tag, "assets": [by_name[name]], "why": " ".join(notes + ["CPU build."])}
    return {"error": f"The whisper.cpp release {tag or 'unknown'} has no build for {system} {arch}. " + " ".join(notes)}


def find_whisper_release(fetch_json, system, machine, gpu_kind, variant="auto", cuda_max="", say=None) -> dict:
    """The newest listed whisper.cpp release (not a draft) that has an archive for this machine -> whisper_plan(), with
    "release" naming it. /releases/latest is never asked (whisper.cpp's releases are all prereleases). Each release
    looked at, and why it was passed over, goes to say() (rule 5)."""
    say = say or (lambda _msg: None)
    say(f"Looking through the latest whisper.cpp releases: {WHISPER_RELEASES_LIST}")
    listing = fetch_json(WHISPER_RELEASES_LIST)
    if not isinstance(listing, list) or not listing:
        return {"error": "GitHub's list of whisper.cpp releases is empty."}
    last = ""
    for rel in listing:
        if not isinstance(rel, dict):
            continue
        tag = str(rel.get("tag_name") or "?")
        if rel.get("draft"):
            say(f"{tag}: skipped, it is a draft")
            continue
        found = whisper_plan(rel, system, machine, gpu_kind, variant, cuda_max=cuda_max)
        if "error" in found:
            say(f"{tag}: skipped, {found['error']}")
            last = found["error"]
            continue
        found["release"] = tag
        say(f"{tag}: has {', '.join(a['name'] for a in found['assets'])}")
        return found
    return {"error": "No recent whisper.cpp release has a build for this computer. " + last}


def fetch_file(url: str, dest: Path, on_progress=None, prefix: str = DOWNLOAD_PREFIX) -> None:
    if not download_url_ok(url, prefix):
        what = "whisper.cpp" if prefix == WHISPER_DOWNLOAD_PREFIX else "llama.cpp"
        raise urllib.error.URLError(f"not an official {what} release download: {url}")
    with hub.broken_answers(), _open(url) as r, open(dest, "wb") as out:
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if on_progress:
                on_progress(done)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def program_env(program: str, environ=None) -> dict:
    """The environment to run a downloaded program in: a copy of environ (default os.environ) with the program's own
    folder first in LD_LIBRARY_PATH and DYLD_LIBRARY_PATH, because release builds keep their libraries next to it."""
    env = dict(os.environ if environ is None else environ)
    libdir = str(Path(program).parent)
    for var in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        env[var] = libdir + (os.pathsep + env[var] if env.get(var) else "")
    return env


def _run_program(argv: list, args: list, timeout: float) -> tuple:
    """Run a downloaded program with `args` -> (exit code or None if it could not run, stdout+stderr)."""
    env = program_env(argv[0])
    try:
        done = subprocess.run(list(argv) + list(args), capture_output=True, text=True, timeout=timeout, env=env,
                              encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)
    return done.returncode, (done.stdout + done.stderr).strip()


def server_version(argv: list, timeout: int = 60) -> tuple:
    """Run `llama-server --version` -> (it ran and printed a version, its output)."""
    code, out = _run_program(argv, ["--version"], timeout)
    if code is None:
        return False, out
    return code == 0 and bool(re.search(r"version", out, re.I)), out


WHISPER_PROBE_FLAGS = ("--inference-path", "--port")        # the flags the launchpad starts whisper-server with


def whisper_probe(argv: list, timeout: float = 60) -> tuple:
    """Does this whisper-server start? -> (yes, its output). whisper.cpp's server has no `--version`: `--help` prints
    the usage to stderr and exits 0, and an unknown argument prints an error plus the usage and also exits 0
    (examples/server/server.cpp). So the exit code proves nothing: it passes only if the usage it printed names the
    flags used here. A timeout, a missing library (non-zero exit, error text) or no output fails."""
    code, out = _run_program(argv, ["--help"], timeout)
    if code is None:
        return False, out
    return code == 0 and all(f in out for f in WHISPER_PROBE_FLAGS), out


# --- Is there a newer llama.cpp? -----------------------------------------------------------------------
LATEST_TTL = 3600        # seconds a found release tag is reused: the page polls, GitHub is asked about once an hour
FAIL_TTL = 300           # a failed lookup is retried sooner, but not on every poll
UPGRADE_CMD = {"brew": "brew upgrade llama.cpp", "winget": "winget upgrade ggml.llamacpp"}


def build_number(text: str):
    """`version: 5123 (abc1234)` (old) or `Version: 1.1.0-dev (build 12810, commit ca123ba)` (v1.x) -> the build number.
    None when the output has neither: a version is never guessed (1.1.0 is not a build number)."""
    m = re.search(r"^\s*version:\s*(?:(\d+)\s*\(|[^\n(]*\(\s*build\s+(\d+)\s*[,)])", text or "", re.M | re.I)
    return int(m.group(1) or m.group(2)) if m else None


def tag_number(tag):
    """A llama.cpp release tag, b5123 -> 5123. Stable tags such as v0.8.0 have no build number."""
    m = re.fullmatch(r"b(\d+)", str(tag or ""))
    return int(m.group(1)) if m else None


def _is_timeout(e: BaseException) -> bool:
    return isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError) or "timed out" in str(e).lower()


class _Guard:
    """The two fetch functions of one lookup, remembering what failed. After a timeout every later request of the same
    lookup fails at once, so a slow GitHub costs one wait, not one per address."""

    def __init__(self, fetch_json, fetch_text):
        self._json, self._text = fetch_json, fetch_text
        self.failed = self.timed_out = False

    def _call(self, fn, url):
        if self.timed_out:
            raise TimeoutError("timed out (not asked again)")
        try:
            return fn(url)
        except (OSError, ValueError) as e:
            self.failed = True
            self.timed_out = self.timed_out or _is_timeout(e)
            raise

    def fetch_json(self, url):
        return self._call(self._json, url)

    def fetch_text(self, url):
        return self._call(self._text, url)

    def unreachable(self) -> str:
        return "The release list could not be reached (" + ("timed out" if self.timed_out else "no answer from api.github.com") + ")."


class LatestBuild:
    """A llama.cpp release tag looked up on GitHub and remembered (LATEST_TTL, FAIL_TTL). By default the newest bNNNN
    tag; `resolve(fetch_json, fetch_text, say) -> (tag, error)` replaces that lookup (the build the installer would
    install). `key()` names what the answer depends on: a changed key forgets the cached answer. Where it looked, hits
    and misses, is kept in the answer's "looked" list."""

    def __init__(self, fetch_json, fetch_text, clock=time.monotonic, resolve=None, key=lambda: None):
        self.fetch_json, self.fetch_text, self.clock = fetch_json, fetch_text, clock
        self.resolve, self.key = resolve or self._newest, key
        self.lock = threading.Lock()
        self.cached, self.until, self.cached_key = None, 0.0, None

    def get(self) -> dict:
        """-> {"tag", "number", "error", "looked"}; number is None (and error says why) when it could not be found."""
        with self.lock:
            key = self.key()
            if self.cached is None or self.clock() >= self.until or key != self.cached_key:
                looked = []
                guard = _Guard(self.fetch_json, self.fetch_text)
                tag, error = self.resolve(guard, looked.append)
                if not tag_number(tag):
                    tag, error = "", error or "The latest release could not be found."
                    if guard.failed and "could not be reached" not in error:
                        error = guard.unreachable()
                self.cached = {"tag": tag, "number": tag_number(tag), "error": error, "looked": looked}
                self.cached_key = key
                self.until = self.clock() + (LATEST_TTL if tag else FAIL_TTL)
            return dict(self.cached, looked=list(self.cached["looked"]))

    @staticmethod
    def _newest(g, say):
        """The newest bNNNN tag: /releases/latest, else the build its nightly-tag.txt names, else the newest listed."""
        reached = False
        try:
            latest = g.fetch_json(LATEST_RELEASE)
            reached = True
        except (OSError, ValueError) as e:
            say(f"{LATEST_RELEASE}: failed ({e})")
            latest = {}
        latest = latest if isinstance(latest, dict) else {}
        stable = str(latest.get("tag_name") or "")
        if tag_number(stable):
            say(f"{LATEST_RELEASE} names the build: {stable}")
            return stable, ""
        if stable:
            say(f"{LATEST_RELEASE}: {stable} is not a bNNNN build")
        for a in _assets(latest):
            if a["name"] == NIGHTLY_TAG_FILE:
                try:
                    nightly = g.fetch_text(a["browser_download_url"]).strip()
                except (OSError, ValueError) as e:
                    say(f"{NIGHTLY_TAG_FILE} of {stable}: failed ({e})")
                    continue
                if tag_number(nightly):
                    say(f"{NIGHTLY_TAG_FILE} of {stable} names the build: {nightly}")
                    return nightly, ""
                say(f"{NIGHTLY_TAG_FILE} of {stable} does not name a bNNNN release")
        try:
            listing = g.fetch_json(RELEASES_LIST)
            reached = True
        except (OSError, ValueError) as e:
            say(f"{RELEASES_LIST}: failed ({e})")
            listing = []
        tags = [str(r.get("tag_name") or "") for r in listing if isinstance(r, dict) and not r.get("draft")
                and not r.get("prerelease")] if isinstance(listing, list) else []      # stable releases only
        builds = [t for t in tags if tag_number(t)]
        if builds:
            best = max(builds, key=tag_number)
            say(f"the newest of the last {len(tags)} releases: {best}")
            return best, ""
        say(f"{RELEASES_LIST}: no bNNNN release in it")
        return "", ("There is no bNNNN release in GitHub's list of llama.cpp releases." if reached else g.unreachable())


def update_status(found: str, works: bool, out: str, latest) -> dict:
    """Installed build vs latest -> {"status": "up-to-date" | "update" | "unknown", "installed", "latest", "latest_tag",
    "reason", "looked"}. `latest` is LatestBuild.get()'s answer, or a function returning it (asked only when the
    installed build is known). Unknown is a valid answer and says why."""
    def unknown(reason, got=None):
        got = got or {}
        return {"status": "unknown", "installed": build_number(out) if works else None, "latest": got.get("number"),
                "latest_tag": got.get("tag", ""), "reason": reason, "looked": list(got.get("looked", []))}

    if not found:
        return unknown("No llama-server was found.")
    if not works:
        return unknown(f"`llama-server --version` failed for {found}.")
    installed = build_number(out)
    if installed is None:
        first = (out.strip().splitlines() or [""])[0][:80]
        return unknown(f"llama-server's version output has no build number ({first or 'it printed nothing'}).")
    got = latest() if callable(latest) else latest
    if not got.get("number"):
        return unknown(got.get("error") or "The latest release could not be found.", got)
    state = "update" if got["number"] > installed else "up-to-date"
    return {"status": state, "installed": installed, "latest": got["number"], "latest_tag": got["tag"], "reason": "",
            "looked": list(got.get("looked", []))}


def update_how(found: str, bin_dir, offer_how: str, which) -> dict:
    """The way to update the copy found, if one is managed here -> {"how": "download" | "brew" | "winget" | "other",
    "cmd"}. download: the copy is in bin/ and the page can download releases (the install button). brew / winget: the
    path shows the package manager installed it AND that program was found, so the command can run. Else only versions."""
    p = (found or "").replace("\\", "/").lower()
    b = str(bin_dir).replace("\\", "/").lower().rstrip("/")
    if p and offer_how == "download" and p.startswith(b + "/"):
        return {"how": "download", "cmd": ""}
    if p and any(x in p for x in ("/cellar/", "/homebrew/", "/linuxbrew/")) and which("brew"):
        return {"how": "brew", "cmd": UPGRADE_CMD["brew"]}
    if p and "/winget/" in p and which("winget"):
        return {"how": "winget", "cmd": UPGRADE_CMD["winget"]}
    return {"how": "other", "cmd": ""}


def why_install(found: str, works: bool, hw) -> str:
    """Why the page offers to install llama.cpp: "missing", "broken", "no-gpu", or "" (nothing to do)."""
    if not found:
        return "missing"
    if not works:
        return "broken"
    if hw.gpu_kind in ("nvidia", "gpu") and not hw.gpu_usable:
        return "no-gpu"
    if getattr(hw, "other_gpu", "") and not getattr(hw, "other_gpu_usable", False):     # AMD / Intel Arc
        return "no-gpu"
    return ""


# --- Unpacking ----------------------------------------------------------------------------------------
class UnsafeArchive(Exception):
    pass


def capped_progress(name: str, size: int, report):
    """A download's on_progress that passes the byte count to report(n) and stops the download (UnsafeArchive) at the
    first byte past `size`, the release listing's: a server that keeps sending must not fill the disk first."""
    def on_progress(n: int) -> None:
        if size and n > size:
            raise UnsafeArchive(f"{name}: the server sent more than the {size} bytes the release listing gives")
        report(n)
    return on_progress


def _clean(name: str) -> PurePosixPath:
    name = name.replace("\\", "/")
    p = PurePosixPath(name)
    # Every part is checked, not only the start: after the top folder is stripped, a later "D:" part would be an
    # absolute Windows path, and a ':' anywhere in a part is a drive or an NTFS stream name.
    if not name or name.startswith("/") or ".." in p.parts or any(":" in part for part in p.parts):
        raise UnsafeArchive(f"unsafe path in the archive: {name}")
    return p


def _inside(dest: Path, target: Path) -> Path:
    """Second line of defence: the file must land inside dest on this OS, whatever its path rules are."""
    root = os.path.realpath(dest)
    real = os.path.realpath(target)
    if os.path.commonpath([root, real]) != root:
        raise UnsafeArchive(f"unsafe path in the archive: {target}")
    return target


def _strip_top(paths: list) -> list:
    """Release tarballs wrap everything in one folder (llama-b1234/...): unpack its contents, not the folder."""
    firsts = {p.parts[0] for p in paths if p.parts}
    if len(firsts) == 1 and all(len(p.parts) > 1 for p in paths):     # a lone file at the top is a file, not a folder
        return [PurePosixPath(*p.parts[1:]) for p in paths]
    return paths


def extract(archive: Path, dest: Path) -> None:
    """Unpack a release archive into dest. Refuses absolute paths, '..', and links that point outside the folder."""
    dest.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            rels = _strip_top([_clean(i.filename) for i in infos])
            for info, rel in zip(infos, rels):
                if not rel.parts:
                    continue
                target = _inside(dest, dest.joinpath(*rel.parts))
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                mode = (info.external_attr >> 16) & 0o777
                if os.name != "nt":
                    os.chmod(target, (mode & 0o755) or 0o755)     # never writable by group or others
        return
    with tarfile.open(archive, "r:gz") as tf:
        members = [m for m in tf.getmembers() if not m.isdir()]
        rels = _strip_top([_clean(m.name) for m in members])
        links = []
        for m, rel in zip(members, rels):
            if not rel.parts:
                continue
            if m.issym():
                if "/" in m.linkname or "\\" in m.linkname or m.linkname in ("", ".", ".."):
                    raise UnsafeArchive(f"unsafe link in the archive: {m.name} -> {m.linkname}")
                links.append((rel, m.linkname))
                continue
            if not m.isfile():
                raise UnsafeArchive(f"unsupported entry in the archive: {m.name}")
            target = _inside(dest, dest.joinpath(*rel.parts))
            target.parent.mkdir(parents=True, exist_ok=True)
            with tf.extractfile(m) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            if os.name != "nt":
                os.chmod(target, (m.mode & 0o755) or 0o644)
        for rel, linkname in links:                         # same-folder links (libllama.so.0 -> libllama.so.0.0.1)
            target = _inside(dest, dest.joinpath(*rel.parts))
            source = target.parent / linkname
            try:
                if os.name == "nt":
                    raise OSError("no symlinks")
                os.symlink(linkname, target)
            except OSError:
                if source.is_file():
                    shutil.copyfile(source, target)


# --- The installer ------------------------------------------------------------------------------------
def _run_streaming(argv: list, on_line) -> int:
    """Run a program, passing each output line to on_line. -> exit code."""
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    with proc.stdout:
        for line in proc.stdout:
            on_line(line.rstrip("\r\n"))
    return proc.wait()


class Installer:
    """One install at a time. status() is safe to call from any thread."""

    def __init__(self, bin_dir, system, machine, gpu_kind, find, which, fetch_json=http_json, fetch_file=fetch_file,
                 version=server_version, run=_run_streaming, on_done=None, cuda_max=lambda: "", fetch_text=http_text,
                 clock=time.monotonic, pin_file=None, replacing=None):
        self.pin_file = pin_file                # None: PIN_FILE (utils/llama_pin.json), read at each install
        # bin_dir, system and machine may be values or functions returning them (the setup page passes functions,
        # so they follow the machine description it was given).
        self._bin, self._system, self._machine = bin_dir, system, machine
        self.gpu_kind = gpu_kind                # function: "nvidia" | "gpu" | "apple" | "none"
        self.cuda_max = cuda_max                # function: newest CUDA the NVIDIA driver runs ("12.4"), or ""
        self.find, self.which = find, which     # find(): the llama-server the serve scripts would use, or ""
        self.fetch_json, self.fetch_file, self.version, self.run = fetch_json, fetch_file, version, run
        self.fetch_text = fetch_text
        # Release lookups ("is there a newer one?") use the attributes at call time, so a replaced fetch_json (tests) is
        # followed. With the real downloaders they get a short timeout: the page waits for the answer.
        def ask_json(url):
            return http_json(url, timeout=LOOKUP_TIMEOUT) if self.fetch_json is http_json else self.fetch_json(url)

        def ask_text(url):
            return http_text(url, timeout=LOOKUP_TIMEOUT) if self.fetch_text is http_text else self.fetch_text(url)

        def installable(g, say):
            """The release find_release would install for this machine (its OS, chip, GPU, CUDA), not just the newest."""
            pin, bad = load_pin(self.pin_file)
            if bad:
                return "", bad
            try:
                p = find_release(g.fetch_json, g.fetch_text, self.system, self.machine, self.gpu_kind(), "auto",
                                cuda_max=self.cuda_max(), say=say, pin_tag=pin["tag"] if pin else "")
            except (OSError, ValueError) as e:
                say(f"find_release failed ({e})")
                return "", g.unreachable()
            if "error" in p:
                return "", (g.unreachable() if g.failed else p["error"])
            return p["tag"], ""

        self.latest = LatestBuild(ask_json, ask_text, clock=clock)                       # the newest bNNNN tag
        self.latest_installable = LatestBuild(                                           # what this machine would install
            ask_json, ask_text, clock=clock, resolve=installable,
            key=lambda: (self.system, self.machine, self.gpu_kind(), self.cuda_max(), load_pin(self.pin_file)[0]
                         and load_pin(self.pin_file)[0]["tag"]))
        self.on_done = on_done                  # called after a successful install, before "done" is reported
        # Held while the files are replaced: the lock that a running `llama-server --help` holds too (Windows cannot
        # replace a program that runs). A short `--version` does not take it.
        self.replacing = replacing if replacing is not None else contextlib.nullcontext()
        self.lock = threading.Lock()
        self.job = {"state": "idle"}
        self.log = []

    @staticmethod
    def _value(v):
        return v() if callable(v) else v

    @property
    def bin(self) -> Path:
        return Path(self._value(self._bin))

    @property
    def system(self) -> str:
        return self._value(self._system)

    @property
    def machine(self) -> str:
        return self._value(self._machine)

    @property
    def staging(self) -> Path:
        return self.bin / STAGING

    def offer(self) -> dict:
        """How llama.cpp would be installed here. Nothing is contacted."""
        if self.system == "Darwin":
            if self.which("brew"):
                return {"how": "brew", "cmd": "brew install llama.cpp"}
            return {"how": "manual"}
        if self.system in ("Windows", "Linux") and arch_of(self.machine):
            kind = {"nvidia": "cuda", "gpu": "vulkan"}.get(self.gpu_kind(), "cpu")
            return {"how": "download", "kind": kind, "label": KIND_LABEL[kind], "into": str(self.bin)}
        return {"how": "manual"}

    def update_info(self, found: str, works: bool, out: str) -> dict:
        """Is there a newer llama.cpp than the `found` one (whose `--version` printed `out`), and how could it be
        updated here? The release lookup is cached (LatestBuild) and only made once the installed build is known.
        A copy in bin/ is updated by this installer, so it is compared with the build the installer would install
        for this machine ("latest_is": "installable"); any other copy with the newest release ("newest")."""
        how = update_how(found, self.bin, self.offer()["how"], self.which)
        managed = how["how"] == "download"
        u = update_status(found, works, out, (self.latest_installable if managed else self.latest).get)
        u.update(how, latest_is="installable" if managed else "newest")
        return u

    def status(self) -> dict:
        with self.lock:
            return dict(self.job, log=list(self.log[-80:]))

    def _set(self, **kw) -> None:
        with self.lock:
            self.job.update(kw)

    def _say(self, line: str) -> None:
        with self.lock:
            self.log.append(line)

    def start(self, variant: str = "auto") -> tuple:
        how = self.offer()["how"]
        if how == "manual":
            return 409, {"error": "llama.cpp cannot be installed from this page on this computer. Follow the steps shown."}
        with self.lock:
            if self.job.get("state") in ("checking", "downloading", "verifying", "installing"):
                return 409, {"error": "llama.cpp is already being installed."}
            self.job = {"state": "checking", "how": how}
            self.log = []
        target = self._brew if how == "brew" else self._download
        threading.Thread(target=target, args=(variant,), daemon=True).start()
        return 202, self.status()

    def _fail(self, error: str, **kw) -> None:
        self._say(error)
        self._end(state="failed", error=error, **kw)

    def _end(self, **final) -> None:
        """Report the result, after removing the staging folder: a page that sees the result sees a clean bin/."""
        if self.job.get("how") == "download":
            shutil.rmtree(self.staging, ignore_errors=True)
        self._set(**final)

    # macOS -----------------------------------------------------------------------------------------
    def _brew(self, _variant) -> None:
        brew = self.which("brew")
        argv = [brew] + BREW_CMD
        self._set(state="installing", cmd="brew install llama.cpp")
        self._say("$ brew install llama.cpp")
        try:
            code = self.run(argv, self._say)
        except OSError as e:
            return self._fail(f"Homebrew could not be started: {e}")
        if code != 0:
            return self._fail(f"brew install llama.cpp failed (exit code {code}). Its output is below.")
        self._finish(None, "brew")

    # Windows / Linux -------------------------------------------------------------------------------
    def _download(self, variant) -> None:
        try:
            self._download_and_install(variant)
        except UnsafeArchive as e:
            self._fail(f"The download was refused as unsafe: {e}. Nothing was installed.")
        except Exception as e:                              # noqa: BLE001 - always end in a state the page can show
            self._fail(f"The install stopped: {e}. Nothing was installed.")

    def _download_and_install(self, variant) -> None:
        pin, bad = load_pin(self.pin_file)
        if bad:
            return self._fail(bad)
        try:
            p = find_release(self.fetch_json, self.fetch_text, self.system, self.machine, self.gpu_kind(), variant,
                             cuda_max=self.cuda_max(), say=self._say, pin_tag=pin["tag"] if pin else "")
        except (OSError, ValueError) as e:
            return self._fail(f"The page could not reach GitHub to find the latest llama.cpp release ({e}). "
                              "Check your connection and try again.")
        if "error" in p:
            return self._fail(p["error"])
        self._say(f"Using release {p['release']}")
        wanted = {}
        for a in p["assets"]:                               # every asset needs a SHA-256 before the first byte is fetched
            want, how, err = expected_sha256(a, pin)
            if err:
                return self._fail(err)
            wanted[a["name"]] = (want, how)
        checksum = "pinned" if pin is not None else "verified"
        total = sum(int(a.get("size") or 0) for a in p["assets"])
        self._set(state="downloading", kind=p["kind"], tag=p["tag"], why=p["why"], done=0, total=total,
                  files=[a["name"] for a in p["assets"]])
        shutil.rmtree(self.staging, ignore_errors=True)
        (self.staging / "download").mkdir(parents=True)
        unpacked = self.staging / "files"
        base = 0
        for a in p["assets"]:
            url, name, size = a["browser_download_url"], a["name"], int(a.get("size") or 0)
            dest = self.staging / "download" / Path(name).name
            self._say(f"Downloading {url}")
            self.fetch_file(url, dest, capped_progress(name, size, lambda n, b=base: self._set(done=b + n)))
            got = dest.stat().st_size
            if size and got != size:
                return self._fail(f"{name}: downloaded size {got} does not match the release listing ({size}). "
                                  "Nothing was installed.")
            want, how = wanted[name]
            if sha256_of(dest) != want:
                return self._fail(f"{name}: the SHA-256 checksum does not match the {'pinned' if how == 'pinned' else 'one GitHub publishes'} "
                                  "value. Nothing was installed.")
            self._say(f"{name}: SHA-256 matches the {'pinned value' if how == 'pinned' else 'checksum GitHub publishes'}")
            base += size or got
            self._set(done=base)
            self._set(state="verifying")
            extract(dest, unpacked)
        exe = unpacked / ("llama-server.exe" if self.system == "Windows" else "llama-server")
        if not exe.is_file():
            return self._fail("The archive has no llama-server in it. Nothing was installed.")
        ok, out = self.version([str(exe)])
        for line in out.splitlines()[-20:]:
            self._say(line)
        if not ok:
            return self._fail(f"The downloaded {KIND_LABEL[p['kind']]} did not start (`llama-server --version` failed). "
                              "Nothing was installed. Its output is below.", cpu_fallback=p["kind"] != "cpu")
        self._set(state="installing")
        with self.replacing:
            error = self._replace_files(unpacked)
        if error:
            return self._fail(error)
        self._finish(self.bin / exe.name, checksum)

    def _replace_files(self, unpacked: Path) -> str:
        """Move the unpacked files into bin/ -> "" or why it stopped."""
        files = [s for s in sorted(unpacked.rglob("*")) if s.is_symlink() or not s.is_dir()]
        for n, src in enumerate(files):
            target = self.bin.joinpath(*src.relative_to(unpacked).parts)
            try:
                if target.is_dir() and not target.is_symlink():
                    raise IsADirectoryError(f"{target} is a folder")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, target)
            except OSError as e:
                state = "Nothing in bin/ was changed." if n == 0 else (
                    f"{n} of {len(files)} files in {self.bin} were already replaced, so it now holds a mix of builds: "
                    "run the install again once the file is free.")
                return (f"Could not replace {target.name} ({e}). If llama-server is still running from that "
                        f"folder (for example started by the serve script), close it and try again. {state}")
        return ""

    def _finish(self, installed, checksum) -> None:
        found = self.find()
        if not found:
            return self._fail("The install finished, but llama-server is still not found.")
        ok, out = self.version([found])
        if not ok:
            for line in out.splitlines()[-20:]:
                self._say(line)
            return self._fail(f"llama-server at {found} does not start (`--version` failed). Its output is below.")
        version = next((line for line in out.splitlines() if "version" in line.lower()), out.splitlines()[0] if out else "")
        shadowed = ""
        if installed is not None and os.path.normcase(os.path.abspath(found)) != os.path.normcase(os.path.abspath(installed)):
            shadowed = (f"Another llama-server comes first: {found}. The serve scripts and this page use it, not the "
                        f"one just installed in {self.bin}. Set LLAMA_SERVER={installed}, or remove the other copy "
                        "from your PATH.")
        self._say(f"Installed: {found} ({version})")
        if self.on_done:
            self.on_done()
        self._end(state="done", path=found, version=version, checksum=checksum, shadowed=shadowed)


# --- whisper.cpp ----------------------------------------------------------------------------------------
def fetch_whisper_file(url: str, dest: Path, on_progress=None) -> None:
    fetch_file(url, dest, on_progress, prefix=WHISPER_DOWNLOAD_PREFIX)


class WhisperInstaller:
    """Installs whisper.cpp's `whisper-server` on a click, with the checks of Installer (every asset needs a published
    SHA-256 before the first byte, size, SHA-256, the safe extractor, the unpacked program must start before anything
    is moved), but into bin/whisper/, never flat into bin/. The release builds load their ggml backend libraries from
    the program's own folder (GGML_BACKEND_DL), and llama.cpp's archives, unpacked flat into bin/, ship ggml libraries
    of another version: sharing the folder would break one of the two programs. Code is duplicated from Installer on
    purpose, so the llama.cpp installer stays exactly as it is. No pin file. States as Installer's: checking,
    downloading, verifying, installing, done, failed. status() is safe to call from any thread."""

    def __init__(self, bin_dir, system, machine, gpu_kind, find, fetch_json=http_json, fetch_file=fetch_whisper_file,
                 probe=whisper_probe, on_done=None, cuda_max=lambda: ""):
        self._bin, self._system, self._machine = bin_dir, system, machine      # values or functions returning them
        self.gpu_kind, self.cuda_max = gpu_kind, cuda_max
        self.find = find                        # find(): the whisper-server the launchpad would use, or ""
        self.fetch_json, self.fetch_file, self.probe = fetch_json, fetch_file, probe
        self.on_done = on_done
        self.lock = threading.Lock()
        self.job = {"state": "idle"}
        self.log = []

    @staticmethod
    def _value(v):
        return v() if callable(v) else v

    @property
    def bin(self) -> Path:
        return Path(self._value(self._bin))

    @property
    def dest(self) -> Path:
        return self.bin / WHISPER_DIR

    @property
    def system(self) -> str:
        return self._value(self._system)

    @property
    def machine(self) -> str:
        return self._value(self._machine)

    @property
    def staging(self) -> Path:
        return self.dest / STAGING

    def offer(self) -> dict:
        """How whisper.cpp would be installed here. Nothing is contacted."""
        if self.system == "Darwin":
            return {"how": "manual", "reason": "macOS: no whisper-server release build."}
        if self.system in ("Windows", "Linux") and arch_of(self.machine):
            kind = "cuda" if self.system == "Windows" and arch_of(self.machine) == "x64" and self.gpu_kind() == "nvidia" else "cpu"
            return {"how": "download", "kind": kind, "into": str(self.dest)}
        return {"how": "manual", "reason": f"There is no whisper.cpp release build for this computer ({self.system} {self.machine})."}

    def status(self) -> dict:
        with self.lock:
            return dict(self.job, log=list(self.log[-80:]))

    def _set(self, **kw) -> None:
        with self.lock:
            self.job.update(kw)

    def _say(self, line: str) -> None:
        with self.lock:
            self.log.append(line)

    def start(self, variant: str = "auto") -> tuple:
        offer = self.offer()
        if offer["how"] == "manual":
            return 409, {"error": offer["reason"]}
        with self.lock:
            if self.job.get("state") in ("checking", "downloading", "verifying", "installing"):
                return 409, {"error": "whisper.cpp is already being installed."}
            self.job = {"state": "checking", "how": "download"}
            self.log = []
        threading.Thread(target=self._download, args=(variant,), daemon=True).start()
        return 202, self.status()

    def _fail(self, error: str, **kw) -> None:
        self._say(error)
        self._end(state="failed", error=error, **kw)

    def _end(self, **final) -> None:
        """Report the result, after removing the staging folder: a page that sees the result sees a clean folder."""
        shutil.rmtree(self.staging, ignore_errors=True)
        self._set(**final)

    def _download(self, variant) -> None:
        try:
            self._download_and_install(variant)
        except UnsafeArchive as e:
            self._fail(f"The download was refused as unsafe: {e}. Nothing was installed.")
        except Exception as e:                              # noqa: BLE001 - always end in a state the page can show
            self._fail(f"The install stopped: {e}. Nothing was installed.")

    def _download_and_install(self, variant) -> None:
        try:
            p = find_whisper_release(self.fetch_json, self.system, self.machine, self.gpu_kind(), variant,
                                     cuda_max=self.cuda_max(), say=self._say)
        except (OSError, ValueError) as e:
            return self._fail(f"The page could not reach GitHub to find the latest whisper.cpp release ({e}). "
                              "Check your connection and try again.")
        if "error" in p:
            return self._fail(p["error"])
        self._say(f"Using release {p['release']}")
        wanted = {}
        for a in p["assets"]:                               # every asset needs a SHA-256 before the first byte is fetched
            want, how, err = expected_sha256(a, None)
            if err:
                return self._fail(err)
            wanted[a["name"]] = want
        total = sum(int(a.get("size") or 0) for a in p["assets"])
        self._set(state="downloading", kind=p["kind"], tag=p["tag"], why=p["why"], done=0, total=total,
                  files=[a["name"] for a in p["assets"]])
        shutil.rmtree(self.staging, ignore_errors=True)
        (self.staging / "download").mkdir(parents=True)
        unpacked = self.staging / "files"
        base = 0
        for a in p["assets"]:
            url, name, size = a["browser_download_url"], a["name"], int(a.get("size") or 0)
            dest = self.staging / "download" / Path(name).name
            self._say(f"Downloading {url}")
            self.fetch_file(url, dest, capped_progress(name, size, lambda n, b=base: self._set(done=b + n)))
            got = dest.stat().st_size
            if size and got != size:
                return self._fail(f"{name}: downloaded size {got} does not match the release listing ({size}). "
                                  "Nothing was installed.")
            if sha256_of(dest) != wanted[name]:
                return self._fail(f"{name}: the SHA-256 checksum does not match the one GitHub publishes. "
                                  "Nothing was installed.")
            self._say(f"{name}: SHA-256 matches the checksum GitHub publishes")
            base += size or got
            self._set(done=base)
            self._set(state="verifying")
            extract(dest, unpacked)
        exe = unpacked / ("whisper-server.exe" if self.system == "Windows" else "whisper-server")
        if not exe.is_file():
            return self._fail("The archive has no whisper-server in it. Nothing was installed.")
        ok, out = self.probe([str(exe)])
        for line in out.splitlines()[-20:]:
            self._say(line)
        if not ok:
            return self._fail("The downloaded whisper-server did not start (`whisper-server --help` did not list its "
                              "options). Nothing was installed. Its output is below.")
        self._set(state="installing")
        files = [s for s in sorted(unpacked.rglob("*")) if s.is_symlink() or not s.is_dir()]
        for n, src in enumerate(files):
            target = self.dest.joinpath(*src.relative_to(unpacked).parts)
            try:
                if target.is_dir() and not target.is_symlink():
                    raise IsADirectoryError(f"{target} is a folder")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, target)
            except OSError as e:
                state = f"Nothing in {self.dest} was changed." if n == 0 else (
                    f"{n} of {len(files)} files in {self.dest} were already replaced, so it now holds a mix of builds: "
                    "run the install again once the file is free.")
                return self._fail(f"Could not replace {target.name} ({e}). If whisper-server is still running from that "
                                  f"folder, close it and try again. {state}")
        self._finish(self.dest / exe.name, p["tag"])

    def _finish(self, installed, tag) -> None:
        found = self.find()
        if not found:
            return self._fail("The install finished, but whisper-server is still not found.")
        ok, out = self.probe([found])
        if not ok:
            for line in out.splitlines()[-20:]:
                self._say(line)
            return self._fail(f"whisper-server at {found} does not start (`--help` did not list its options). Its output is below.")
        shadowed = ""
        if os.path.normcase(os.path.abspath(found)) != os.path.normcase(os.path.abspath(installed)):
            shadowed = (f"Another whisper-server comes first: {found}. This page uses it, not the one just installed "
                        f"in {self.dest}. Set WHISPER_SERVER={installed}, or remove the other copy from your PATH.")
        self._say(f"Installed: {found} (whisper.cpp {tag})")
        if self.on_done:
            self.on_done()
        self._end(state="done", path=found, version=tag, checksum="verified", shadowed=shadowed)
