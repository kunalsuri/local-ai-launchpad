"""Tests for utils/llama_install.py: install llama.cpp from the setup page, into the project's bin/ only.

Asset matching runs against tests/fixtures/llama_release_reconstructed.json. That file is NOT a saved API response:
its asset names follow llama.cpp's own release workflow (release-publish.yml), and its sizes and digests are made up
(see its "_provenance"). Downloads are faked (no network); archives are real zip / tar.gz files built here, so
extraction, checksum and size checks run for real. The machine (OS, chip, GPU, PATH) is always pinned (rule 2).
"""
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import unittest.mock
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import llama_install as li  # noqa: E402

RELEASE = json.loads((HERE / "fixtures" / "llama_release_reconstructed.json").read_text(encoding="utf-8"))
FAKE = str(HERE / "fake_llama_server.py")


def names(p):
    return [a["name"] for a in p["assets"]]


class TestPlan(unittest.TestCase):
    """Which release archive fits this machine: CUDA for NVIDIA, Vulkan for other GPUs, else CPU."""

    CASES = [
        ("Windows", "AMD64", "nvidia", "cuda", ["llama-b7777-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"]),
        ("Windows", "ARM64", "nvidia", "cuda", ["llama-b7777-bin-win-cuda-13.4-arm64.zip", "cudart-llama-bin-win-cuda-13.4-arm64.zip"]),
        ("Windows", "AMD64", "gpu", "vulkan", ["llama-b7777-bin-win-vulkan-x64.zip"]),
        ("Windows", "AMD64", "none", "cpu", ["llama-b7777-bin-win-cpu-x64.zip"]),
        ("Windows", "ARM64", "none", "cpu", ["llama-b7777-bin-win-cpu-arm64.zip"]),
        ("Linux", "x86_64", "nvidia", "cuda", ["llama-b7777-bin-ubuntu-cuda-12.8-x64.tar.gz",
                                               "cudart-llama-b7777-bin-ubuntu-cuda-12.8-x64.tar.gz"]),
        ("Linux", "aarch64", "nvidia", "cuda", ["llama-b7777-bin-ubuntu-cuda-13.4-arm64.tar.gz",
                                                "cudart-llama-b7777-bin-ubuntu-cuda-13.4-arm64.tar.gz"]),
        ("Linux", "x86_64", "gpu", "vulkan", ["llama-b7777-bin-ubuntu-vulkan-x64.tar.gz"]),
        ("Linux", "x86_64", "none", "cpu", ["llama-b7777-bin-ubuntu-x64.tar.gz"]),
        ("Linux", "aarch64", "none", "cpu", ["llama-b7777-bin-ubuntu-arm64.tar.gz"]),
    ]

    def test_each_machine_gets_its_build(self):
        for system, machine, gpu, kind, expect in self.CASES:
            with self.subTest(system=system, machine=machine, gpu=gpu):
                p = li.plan(RELEASE, system, machine, gpu)
                self.assertEqual((p.get("kind"), names(p)), (kind, expect), p)
                self.assertEqual(p["tag"], "b7777")

    def test_oldest_cuda_major_is_preferred_because_it_needs_the_oldest_driver(self):
        p = li.plan(RELEASE, "Windows", "AMD64", "nvidia")
        self.assertIn("cuda-12.4", names(p)[0])

    def test_cuda_build_must_not_be_newer_than_the_driver_supports(self):
        """nvidia-smi reports the newest CUDA the driver runs ("CUDA Version: 12.4"). A newer build would not start."""
        cases = [
            ("Windows", "AMD64", "12.4", "llama-b7777-bin-win-cuda-12.4-x64.zip"),
            ("Windows", "AMD64", "13.0", "llama-b7777-bin-win-cuda-12.4-x64.zip"),     # oldest that fits
            ("Linux", "x86_64", "12.8", "llama-b7777-bin-ubuntu-cuda-12.8-x64.tar.gz"),
            ("Linux", "x86_64", "13.5", "llama-b7777-bin-ubuntu-cuda-12.8-x64.tar.gz"),
        ]
        for system, machine, driver, expect in cases:
            with self.subTest(system=system, driver=driver):
                p = li.plan(RELEASE, system, machine, "nvidia", cuda_max=driver)
                self.assertEqual((p["kind"], names(p)[0]), ("cuda", expect))

    def test_a_driver_too_old_for_every_cuda_build_gets_vulkan_and_is_told_why(self):
        p = li.plan(RELEASE, "Linux", "x86_64", "nvidia", cuda_max="12.4")      # this release's Linux CUDA: 12.8, 13.4
        self.assertEqual((p["kind"], names(p)), ("vulkan", ["llama-b7777-bin-ubuntu-vulkan-x64.tar.gz"]))
        self.assertIn("12.4", p["why"])
        self.assertIn("12.8", p["why"])
        self.assertIn("update", p["why"].lower())
        p = li.plan(RELEASE, "Windows", "ARM64", "nvidia", cuda_max="12.6")      # arm64 has only CUDA 13.4
        self.assertEqual(p["kind"], "vulkan")

    def test_an_unknown_driver_cuda_version_keeps_the_oldest_build_and_says_so(self):
        p = li.plan(RELEASE, "Windows", "AMD64", "nvidia", cuda_max="")
        self.assertEqual(names(p)[0], "llama-b7777-bin-win-cuda-12.4-x64.zip")
        self.assertIn("not known", p["why"])

    def test_installer_passes_the_drivers_cuda_version_on(self):
        rel = json.loads(json.dumps(RELEASE))
        seen = {}
        real = li.plan

        def spy(*a, **kw):
            seen.update(kw)
            return real(*a, **kw)
        inst = li.Installer(bin_dir=Path(tempfile.mkdtemp()), system="Linux", machine="x86_64", gpu_kind=lambda: "nvidia",
                            cuda_max=lambda: "12.4", find=lambda: "", which=lambda n: "", fetch_json=lambda u: rel,
                            fetch_file=lambda *a, **k: None, version=fake_version)
        self.addCleanup(shutil.rmtree, inst.bin, True)
        with unittest.mock.patch.object(li, "plan", spy):
            inst.start()
            for _ in range(200):
                if inst.status()["state"] not in ("checking", "downloading", "verifying", "installing", "idle"):
                    break
                time.sleep(0.01)
        self.assertEqual(seen.get("cuda_max"), "12.4")

    def test_cpu_can_be_asked_for(self):
        self.assertEqual(names(li.plan(RELEASE, "Linux", "x86_64", "nvidia", "cpu")), ["llama-b7777-bin-ubuntu-x64.tar.gz"])

    def test_never_picks_builds_for_other_hardware(self):
        avoid = ("android", "snapdragon", "rocm", "sycl", "openvino", "s390x", "xcframework", "opencl", "-ui.", "macos")
        for system, machine, gpu, _, _ in self.CASES:
            for a in li.plan(RELEASE, system, machine, gpu)["assets"]:
                self.assertFalse(any(x in a["name"] for x in avoid), a["name"])

    def test_cuda_without_its_runtime_archive_falls_back_to_vulkan(self):
        rel = dict(RELEASE, assets=[a for a in RELEASE["assets"] if not a["name"].startswith("cudart-")])
        p = li.plan(rel, "Windows", "AMD64", "nvidia")
        self.assertEqual(p["kind"], "vulkan")
        self.assertIn("CUDA", p["why"])

    def test_mac_and_unknown_chips_get_no_download(self):
        self.assertIn("error", li.plan(RELEASE, "Darwin", "arm64", "apple"))
        p = li.plan(RELEASE, "Linux", "riscv64", "none")
        self.assertIn("riscv64", p["error"])

    def test_a_release_without_a_matching_build_says_so(self):
        p = li.plan({"tag_name": "b1", "assets": []}, "Linux", "x86_64", "none")
        self.assertIn("error", p)

    def test_only_official_https_download_links_are_accepted(self):
        good = "https://github.com/ggml-org/llama.cpp/releases/download/b7777/llama-b7777-bin-ubuntu-x64.tar.gz"
        self.assertTrue(li.download_url_ok(good))
        for bad in (good.replace("https", "http"), good.replace("ggml-org", "evil"), "https://evil.example/x.zip",
                    "https://github.com.evil.example/ggml-org/llama.cpp/releases/download/b1/x.zip",
                    "https://github.com/ggml-org/llama.cpp/archive/x.zip"):
            self.assertFalse(li.download_url_ok(bad), bad)
        rel = {"tag_name": "b1", "assets": [dict(RELEASE["assets"][3], browser_download_url="https://evil.example/x.tar.gz")]}
        self.assertIn("error", li.plan(rel, "Linux", "x86_64", "none"), "a listing pointing elsewhere is not used")

    def test_redirects_may_only_go_to_github_over_https(self):
        self.assertTrue(li.redirect_ok("https://release-assets.githubusercontent.com/github-production-release-asset/1"))
        self.assertTrue(li.redirect_ok("https://objects.githubusercontent.com/x"))
        for bad in ("http://objects.githubusercontent.com/x", "https://evil.example/x", "https://githubusercontent.com.evil.example/x"):
            self.assertFalse(li.redirect_ok(bad), bad)


def tar_bytes(top, files, links=(), mode=0o755):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.size, info.mode = len(data), mode
            tf.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.type, info.linkname = tarfile.SYMTYPE, target
            tf.addfile(info)
    return buf.getvalue()


def zip_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def fake_version(argv, timeout=60):
    """Stands in for running `llama-server --version`: a file starting FAKE-OK works, anything else does not."""
    try:
        data = Path(argv[0]).read_bytes()
    except OSError as e:
        return False, str(e)
    if data.startswith(b"FAKE-OK"):
        return True, "version: 4242 (abc1234)\nbuilt with fake-cc"
    return False, "error while loading shared libraries: libvulkan.so.1: cannot open shared object file"


class InstallBase(unittest.TestCase):
    system, machine, gpu = "Linux", "x86_64", "none"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project = self.tmp / "proj"
        (self.project / "models").mkdir(parents=True)
        (self.project / "models" / "keep.gguf").write_bytes(b"model")
        self.bin = self.project / "bin"
        self.archives = {}               # url -> bytes served by the fake download
        self.release = json.loads(json.dumps(RELEASE))
        self.found = ""                  # what find_llama_server() returns after the install
        self.paths = {}                  # PATH: name -> path
        self.ran = []
        self.inst = self.make()

    def make(self, **kw):
        args = dict(bin_dir=self.bin, system=self.system, machine=self.machine, gpu_kind=lambda: self.gpu,
                    find=self.find, which=lambda n: self.paths.get(n, ""), fetch_json=self.fetch_json,
                    fetch_text=self.fetch_text, fetch_file=self.fetch_file, version=fake_version, run=self.run_brew)
        args.update(kw)
        return li.Installer(**args)

    # The real shape (llama.cpp's make-release.yml / release-publish.yml): /releases/latest is the stable vX.Y release,
    # whose only asset is nightly-tag.txt naming the bNNNN release that holds the binaries. bNNNN releases are
    # prereleases, so /releases/latest never returns them.
    STABLE = {"tag_name": "v0.8.0", "prerelease": False, "assets": [{
        "name": "nightly-tag.txt", "size": 6, "digest": None, "content_type": "text/plain",
        "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/v0.8.0/nightly-tag.txt"}]}

    def stable_points_to(self, tag="b7777"):
        self.api = {li.LATEST_RELEASE: self.STABLE, li.RELEASE_BY_TAG.format(tag="b7777"): self.release}
        self.texts = {self.STABLE["assets"][0]["browser_download_url"]: tag + "\n"}

    def find(self):
        """As hardware.find_llama_server: a copy found earlier in the lookup order (LLAMA_SERVER, PATH) wins over bin/."""
        if self.found:
            return self.found
        exe = self.bin / ("llama-server.exe" if self.system == "Windows" else "llama-server")
        return str(exe) if exe.is_file() else ""

    api = None                           # url -> JSON; None: /releases/latest is self.release (the old shape)
    texts = {}

    def fetch_json(self, url):
        self.asked = getattr(self, "asked", []) + [url]
        if self.api is None:
            self.assertEqual(url, li.LATEST_RELEASE)
            return self.release
        if url not in self.api:
            raise OSError(f"404 {url}")
        return self.api[url]

    def fetch_text(self, url):
        self.asked = getattr(self, "asked", []) + [url]
        return self.texts[url]

    def fetch_file(self, url, dest, on_progress=None):
        data = self.archives[url]
        for i in range(0, len(data), 1000):
            if on_progress:
                on_progress(i)
        Path(dest).write_bytes(data)

    def run_brew(self, argv, on_line):
        self.ran.append(list(argv))
        for line in ("==> Downloading llama.cpp", "==> Pouring llama.cpp"):
            on_line(line)
        return 0

    def serve(self, name, data, digest="auto"):
        """Put archive bytes behind the fixture asset `name` (and give it a matching size and digest)."""
        for a in self.release["assets"]:
            if a["name"] == name:
                a["size"] = len(data)
                a["digest"] = ("sha256:" + hashlib.sha256(data).hexdigest()) if digest == "auto" else digest
                self.archives[a["browser_download_url"]] = data
                return a
        raise KeyError(name)

    def wait(self, *states):
        for _ in range(400):
            s = self.inst.status()
            if s["state"] in states:
                return s
            time.sleep(0.02)
        self.fail(f"install never reached {states}: {self.inst.status()}")

    def snapshot(self):
        return {str(p.relative_to(self.project)) for p in self.project.rglob("*")}


class TestInstall(InstallBase):
    def test_linux_cpu_build_is_unpacked_into_bin_and_verified(self):
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz",
                   tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK", "libllama.so.0.0.1": b"lib", "LICENSE": b"MIT"},
                             links=[("libllama.so.0", "libllama.so.0.0.1")]))
        self.found = str(self.bin / "llama-server")
        self.assertEqual(self.inst.start()[0], 202)
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "done", s)
        self.assertTrue((self.bin / "llama-server").is_file())
        self.assertTrue((self.bin / "libllama.so.0.0.1").is_file())
        if os.name != "nt":
            self.assertTrue(os.access(self.bin / "llama-server", os.X_OK))
            self.assertEqual(os.readlink(self.bin / "libllama.so.0"), "libllama.so.0.0.1")
        self.assertIn("4242", s["version"])
        self.assertEqual(s["checksum"], "verified")
        self.assertEqual(s["kind"], "cpu")
        self.assertFalse(s.get("shadowed"))
        self.assertFalse((self.bin / li.STAGING).exists(), "the staging folder is removed")

    def test_the_files_are_replaced_only_while_the_program_is_kept_from_running(self):
        """Windows cannot replace a program that runs, and it could leave a mix of builds. `replacing` is held for the
        moves only: not for the download, and not when the result is reported."""
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        self.found = str(self.bin / "llama-server")
        lock, real, during = threading.Lock(), os.replace, []

        def replace(src, dst):
            during.append(lock.locked())
            return real(src, dst)
        self.inst.replacing = lock
        with unittest.mock.patch.object(li.os, "replace", replace):
            lock.acquire()                              # a --help is running
            self.inst.start()
            self.wait("installing")
            time.sleep(0.2)
            self.assertEqual((during, (self.bin / "llama-server").exists()), ([], False), "it waits")
            lock.release()
            self.assertEqual(self.wait("done", "failed")["state"], "done")
        self.assertEqual(during, [True])
        self.assertFalse(lock.locked())

    def test_windows_cuda_build_brings_its_runtime_dlls(self):
        self.system, self.machine, self.gpu = "Windows", "AMD64", "nvidia"
        self.inst = self.make()
        self.serve("llama-b7777-bin-win-cuda-12.4-x64.zip", zip_bytes({"llama-server.exe": b"FAKE-OK", "ggml-cuda.dll": b"d"}))
        self.serve("cudart-llama-bin-win-cuda-12.4-x64.zip", zip_bytes({"cudart64_12.dll": b"d", "cublas64_12.dll": b"d"}))
        self.found = str(self.bin / "llama-server.exe")
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "done", s)
        self.assertEqual(sorted(p.name for p in self.bin.iterdir()),
                         ["cublas64_12.dll", "cudart64_12.dll", "ggml-cuda.dll", "llama-server.exe"])
        self.assertEqual(s["kind"], "cuda")

    def test_the_stable_release_leads_to_its_binaries(self):
        """/releases/latest is the stable vX.Y release with only nightly-tag.txt; the
        binaries are in the bNNNN prerelease it names. The installer must follow it, not report "no build"."""
        self.stable_points_to("b7777")
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "done", s)
        self.assertEqual(self.asked[:3], [li.LATEST_RELEASE, self.STABLE["assets"][0]["browser_download_url"],
                                          li.RELEASE_BY_TAG.format(tag="b7777")])
        self.assertIn("v0.8.0", "\n".join(s["log"]))

    def test_without_a_usable_nightly_tag_the_newest_release_with_a_build_is_used(self):
        for text in (None, "../../evil\n", ""):
            with self.subTest(nightly=text):
                stable = json.loads(json.dumps(self.STABLE))
                if text is None:
                    stable["assets"] = []
                self.api = {li.LATEST_RELEASE: stable,
                            li.RELEASES_LIST: [{"tag_name": "b9", "draft": True, "assets": self.release["assets"]},
                                               {"tag_name": "v0.8.0", "assets": []}, self.release]}
                self.texts = {self.STABLE["assets"][0]["browser_download_url"]: text or ""}
                self.archives.clear()
                self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
                self.inst = self.make()
                self.inst.start()
                s = self.wait("done", "failed")
                self.assertEqual((s["state"], s["tag"]), ("done", "b7777"), s)
                self.assertNotIn(li.RELEASE_BY_TAG.format(tag="../../evil"), self.asked)

    def test_a_prerelease_build_is_never_installed_only_the_stable_ones(self):
        """The owner's rule: llama.cpp is always the latest stable release, the one packagers such as
        Homebrew ship, never a daily build. When the stable release's nightly-tag.txt does not lead to a build, a
        newer prerelease in the list is not taken: nothing is installed, and the page says so."""
        stable = dict(self.STABLE, assets=[])
        self.api = {li.LATEST_RELEASE: stable, li.RELEASES_LIST: [dict(self.release, prerelease=True)]}
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed", s)
        self.assertIn("stable", s["error"])

    def test_a_download_is_stopped_as_soon_as_it_passes_the_listed_size(self):
        """A server that keeps sending could fill the disk before the size check after the download. The download
        stops at the first byte past the size the release listing gives."""
        self.stable_points_to("b7777")
        a = self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", os.urandom(50_000))
        a["size"] = 2_000
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed", s)
        self.assertIn("more than", s["error"])

    def test_no_release_with_a_build_says_so(self):
        self.api = {li.LATEST_RELEASE: self.STABLE, li.RELEASES_LIST: [self.STABLE]}
        self.texts = {self.STABLE["assets"][0]["browser_download_url"]: "b404\n"}
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed")
        self.assertIn("no build", s["error"])

    def test_it_writes_only_inside_bin(self):
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        before = self.snapshot()
        self.inst.start()
        self.wait("done", "failed")
        added = self.snapshot() - before
        self.assertTrue(added)
        self.assertTrue(all(p == "bin" or p.startswith("bin" + os.sep) for p in added), added)
        self.assertEqual((self.project / "models" / "keep.gguf").read_bytes(), b"model")

    def test_installed_files_are_never_writable_by_other_users(self):
        """Security: archive modes were applied as given, so a 0777 llama-server could be changed by any local user.
        (Windows has no group/other mode bits: there only the install itself is checked.)"""
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}, mode=0o777))
        self.inst.start()
        self.assertEqual(self.wait("done", "failed")["state"], "done")
        if os.name != "nt":
            self.assertEqual((self.bin / "llama-server").stat().st_mode & 0o022, 0)

    def test_a_checksum_mismatch_installs_nothing(self):
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}),
                   digest="sha256:" + "0" * 64)
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed")
        self.assertIn("checksum", s["error"])
        self.assertFalse((self.bin / "llama-server").exists())
        self.assertFalse((self.bin / li.STAGING).exists())

    def test_the_staging_folder_is_gone_before_the_result_is_reported(self):
        """Cleanup comes before "failed" is reported: otherwise a page polling at that moment could see the result
        while bin/.launchpad-install still exists."""
        real = li.shutil.rmtree

        def slow(path, *a, **kw):
            time.sleep(0.3)
            return real(path, *a, **kw)
        for digest in ("sha256:" + "0" * 64, "auto"):                  # a failed install, then a good one
            with self.subTest(digest=digest[:10]), unittest.mock.patch.object(li.shutil, "rmtree", slow):
                self.archives.clear()
                self.release = json.loads(json.dumps(RELEASE))
                self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}), digest=digest)
                self.inst = self.make()
                self.inst.start()
                self.wait("done", "failed")
                self.assertFalse((self.bin / li.STAGING).exists(), "reported before cleaning up")

    def test_without_a_published_checksum_nothing_is_installed(self):
        """No digest in the listing: refused before anything is downloaded, extracted or run (rule 3)."""
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}), digest=None)
        self.fetch_file = lambda *a, **k: self.fail("downloaded an asset that has no SHA-256")
        self.inst = self.make(fetch_file=self.fetch_file, version=lambda *a, **k: self.fail("ran an unchecked build"))
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed")
        for word in ("no published SHA-256", "Nothing was installed"):
            self.assertIn(word, s["error"])
        self.assertFalse((self.bin / "llama-server").exists())
        self.assertFalse((self.bin / li.STAGING).exists())

    def test_with_a_published_checksum_it_installs_and_there_is_no_warning(self):
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual((s["state"], s["checksum"]), ("done", "verified"))
        self.assertNotIn("warning", s)

    def test_a_size_mismatch_installs_nothing(self):
        a = self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        a["size"] += 1
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed")
        self.assertIn("size", s["error"])
        self.assertFalse((self.bin / "llama-server").exists())

    def test_archives_that_reach_outside_bin_are_refused(self):
        for evil in ({"../escape": b"x"}, {"/etc/evil": b"x"}, {"ok/../../escape": b"x"}):
            with self.subTest(evil=list(evil)):
                self.archives.clear()
                self.release = json.loads(json.dumps(RELEASE))
                self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("", {"llama-server": b"FAKE-OK", **evil}))
                self.inst = self.make()
                self.inst.start()
                s = self.wait("done", "failed")
                self.assertEqual(s["state"], "failed")
                self.assertIn("unsafe", s["error"])
                self.assertFalse((self.tmp / "escape").exists())
                self.assertFalse((self.bin / "llama-server").exists())
        links = tar_bytes("", {"llama-server": b"FAKE-OK"}, links=[("libx.so", "/etc/passwd")])
        self.archives.clear()
        self.release = json.loads(json.dumps(RELEASE))
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", links)
        self.inst = self.make()
        self.inst.start()
        self.assertIn("unsafe", self.wait("done", "failed")["error"])

    def test_a_drive_or_stream_name_in_any_part_of_a_path_is_refused(self):
        """`wrapper/D:/escape.txt` is refused, not only a path that starts with a drive: after the top folder is
        stripped, Windows joins `D:/escape.txt` as an absolute path outside bin/. A ':' in a part is
        also an NTFS stream name. Refused on every OS, whatever the host would do with it."""
        for name in ("wrapper/D:/escape.txt", "wrapper/sub/C:escape.txt", "wrapper\\E:\\x.dll", "wrapper/file.txt:stream",
                     "D:/x", "wrapper/../x", "/abs"):
            with self.subTest(name=name):
                with self.assertRaises(li.UnsafeArchive):
                    li._clean(name)
        for name in ("llama-b1/llama-server", "llama-b1/lib/libggml.so.0", "ggml-cuda.dll"):
            self.assertEqual(str(li._clean(name)), name)
        self.archives.clear()
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("wrapper", {"llama-server": b"FAKE-OK", "D:/escape.txt": b"x"}))
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed")
        self.assertIn("unsafe", s["error"])

    def test_a_build_that_does_not_run_is_not_installed_and_the_cpu_build_is_offered(self):
        self.gpu = "gpu"
        self.serve("llama-b7777-bin-ubuntu-vulkan-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"BROKEN"}))
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed")
        self.assertIn("libvulkan.so.1", "\n".join(s["log"]))
        self.assertTrue(s["cpu_fallback"])
        self.assertFalse((self.bin / "llama-server").exists(), "a build that does not start is not left in bin/")
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        self.assertEqual(self.inst.start("cpu")[0], 202)
        s = self.wait("done", "failed")
        self.assertEqual((s["state"], s["kind"]), ("done", "cpu"))

    def test_an_archive_with_a_single_file_is_unpacked_not_dropped(self):
        """A one-file archive (a runtime zip with one DLL) is not a wrapping folder: its file must arrive."""
        self.system, self.machine, self.gpu = "Windows", "AMD64", "nvidia"
        self.inst = self.make()
        self.serve("llama-b7777-bin-win-cuda-12.4-x64.zip", zip_bytes({"llama-server.exe": b"FAKE-OK", "ggml-cuda.dll": b"d"}))
        self.serve("cudart-llama-bin-win-cuda-12.4-x64.zip", zip_bytes({"cudart64_12.dll": b"d"}))
        self.inst.start()
        self.assertEqual(self.wait("done", "failed")["state"], "done")
        self.assertTrue((self.bin / "cudart64_12.dll").is_file())

    def test_a_file_that_cannot_be_replaced_is_reported_honestly(self):
        """Windows: a llama-server.exe started by serve.bat is locked. Say which file, and that bin/ is now mixed."""
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"a.so": b"lib", "llama-server": b"FAKE-OK"}))
        real = os.replace

        def locked(src, dst):
            if Path(dst).name == "llama-server":
                raise PermissionError(13, "The process cannot access the file because it is being used by another process")
            return real(src, dst)
        with unittest.mock.patch.object(li.os, "replace", locked):
            self.inst.start()
            s = self.wait("done", "failed")
        self.assertEqual(s["state"], "failed")
        self.assertIn("llama-server", s["error"])
        self.assertIn("still running", s["error"])
        self.assertNotIn("Nothing was installed", s["error"])
        self.assertIn("1 of 2 files", s["error"])

    def test_a_copy_on_path_that_shadows_bin_is_named(self):
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        other = self.tmp / "usr" / "bin" / "llama-server"     # a working copy on PATH: the serve scripts pick it first
        other.parent.mkdir(parents=True)
        other.write_bytes(b"FAKE-OK")
        self.found = str(other)
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "done", s)
        self.assertIn(str(other), s["shadowed"])
        self.assertIn(str(self.bin), s["shadowed"])

    def test_no_network_is_a_clean_failure(self):
        def offline(url):
            raise OSError("no route to host")
        self.inst = self.make(fetch_json=offline)
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertIn("could not reach GitHub", s["error"])

    def test_one_install_at_a_time(self):
        gate = __import__("threading").Event()

        def slow(url):
            gate.wait(5)
            return self.release
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"}))
        self.inst = self.make(fetch_json=slow)
        self.assertEqual(self.inst.start()[0], 202)
        self.assertEqual(self.inst.start()[0], 409)
        gate.set()
        self.wait("done", "failed")

    def test_progress_is_reported_while_downloading(self):
        seen = []
        self.serve("llama-b7777-bin-ubuntu-x64.tar.gz", tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK" + os.urandom(20000)}))
        real = self.fetch_file

        def watching(url, dest, on_progress=None):
            real(url, dest, lambda n: (on_progress(n), seen.append(self.inst.status()["done"])))
        self.inst = self.make(fetch_file=watching)
        self.inst.start()
        s = self.wait("done", "failed")
        self.assertGreater(len(set(seen)), 2)
        self.assertEqual(s["total"], self.release["assets"][3]["size"])


class TestPin(InstallBase):
    """The optional utils/llama_pin.json: a pinned tag is installed, only pinned SHA-256 values count."""
    NAME = "llama-b7777-bin-ubuntu-x64.tar.gz"

    def setUp(self):
        super().setUp()
        self.pin_path = self.tmp / "llama_pin.json"
        self.data = tar_bytes("llama-b7777", {"llama-server": b"FAKE-OK"})
        self.api = {li.RELEASE_BY_TAG.format(tag="b7777"): self.release}
        self.serve(self.NAME, self.data)

    def pin(self, assets=None, tag="b7777"):
        assets = {self.NAME: hashlib.sha256(self.data).hexdigest()} if assets is None else assets
        self.pin_path.write_text(json.dumps({"tag": tag, "checked": "2026-12-01", "assets": assets}), encoding="utf-8")
        self.inst = self.make(pin_file=self.pin_path)

    def run_install(self):
        self.inst.start()
        return self.wait("done", "failed")

    def test_a_pinned_tag_is_installed_without_asking_for_the_latest_release(self):
        self.pin()
        s = self.run_install()
        self.assertEqual((s["state"], s["checksum"]), ("done", "pinned"))
        self.assertEqual(self.asked, [li.RELEASE_BY_TAG.format(tag="b7777")])

    def test_the_pin_wins_over_the_digest_in_the_listing(self):
        """A listing digest that matches the bytes does not help when the pinned value is another one."""
        self.pin({self.NAME: "0" * 64})
        s = self.run_install()
        self.assertEqual(s["state"], "failed")
        self.assertIn("pinned", s["error"])
        self.assertFalse((self.bin / "llama-server").exists())

    def test_the_pin_is_enough_when_the_listing_has_no_digest(self):
        self.serve(self.NAME, self.data, digest=None)
        self.pin()
        self.assertEqual(self.run_install()["state"], "done")

    def test_an_asset_that_is_not_in_the_pin_is_refused_before_any_download(self):
        self.pin({"some-other-asset.zip": "a" * 64})
        self.inst = self.make(pin_file=self.pin_path, fetch_file=lambda *a, **k: self.fail("downloaded an unpinned asset"))
        s = self.run_install()
        self.assertEqual(s["state"], "failed")
        self.assertIn("not in the pin file", s["error"])
        self.assertFalse((self.bin / li.STAGING).exists())

    def test_a_pin_for_a_release_github_does_not_have_is_refused(self):
        self.pin(tag="b9999")
        s = self.run_install()
        self.assertEqual(s["state"], "failed")
        self.assertIn("b9999", s["error"])

    def test_a_damaged_pin_file_is_refused_not_ignored(self):
        for text in ("not json", "[]", json.dumps({"tag": "b7777", "assets": {}}), json.dumps({"tag": "v1", "assets": {self.NAME: "a" * 64}}),
                     json.dumps({"tag": "b7777", "assets": {self.NAME: "XYZ"}})):
            with self.subTest(text=text[:30]):
                self.pin_path.write_text(text, encoding="utf-8")
                self.inst = self.make(pin_file=self.pin_path)
                s = self.run_install()
                self.assertEqual(s["state"], "failed")
                self.assertIn("pin file", s["error"])

    def test_the_pinned_tag_is_what_the_update_check_calls_installable(self):
        self.pin()
        got = self.inst.latest_installable.get()
        self.assertEqual(got["tag"], "b7777")

    def test_no_pin_file_means_the_newest_build_with_its_digest_required(self):
        self.api = None
        self.inst = self.make(pin_file=self.tmp / "missing.json")
        self.assertEqual(li.load_pin(self.tmp / "missing.json"), (None, ""))
        self.assertEqual(self.run_install()["checksum"], "verified")


class TestMac(InstallBase):
    system, machine, gpu = "Darwin", "arm64", "apple"

    def test_offers_homebrew_only_when_brew_was_found(self):
        self.assertEqual(self.inst.offer()["how"], "manual")
        self.paths["brew"] = "/opt/homebrew/bin/brew"
        offer = self.inst.offer()
        self.assertEqual((offer["how"], offer["cmd"]), ("brew", "brew install llama.cpp"))

    def test_brew_install_runs_brew_and_checks_the_result(self):
        self.paths["brew"] = "/opt/homebrew/bin/brew"
        self.found = "/opt/homebrew/bin/llama-server"
        Path(self.tmp / "llama-server").write_bytes(b"FAKE-OK")
        self.inst = self.make(find=lambda: str(self.tmp / "llama-server"))
        self.assertEqual(self.inst.start()[0], 202)
        s = self.wait("done", "failed")
        self.assertEqual(s["state"], "done", s)
        self.assertEqual(self.ran, [["/opt/homebrew/bin/brew", "install", "llama.cpp"]])
        self.assertIn("Pouring", "\n".join(s["log"]))
        self.assertFalse(self.bin.exists(), "Homebrew installs it; nothing is written into bin/")

    def test_without_brew_nothing_is_run(self):
        self.assertEqual(self.inst.start()[0], 409)
        self.assertEqual(self.ran, [])

    def test_linux_with_brew_still_downloads_the_release(self):
        inst = self.make(system="Linux", machine="x86_64")
        self.paths["brew"] = "/home/linuxbrew/.linuxbrew/bin/brew"
        self.assertEqual(inst.offer()["how"], "download")


class TestVersion(unittest.TestCase):
    """`llama-server --version` decides whether a copy works: run for real against the fake llama-server."""

    def test_a_working_server_reports_its_version(self):
        ok, text = li.server_version([sys.executable, FAKE])
        self.assertTrue(ok)
        self.assertIn("version: 4242", text)

    def test_a_server_that_cannot_start_is_not_working(self):
        with unittest.mock.patch.dict(os.environ, {"FAKE_LLAMA_VERSION_FAIL": "1"}):
            ok, text = li.server_version([sys.executable, FAKE])
        self.assertFalse(ok)
        self.assertIn("libggml", text)
        self.assertEqual(li.server_version([str(Path(tempfile.gettempdir()) / "no-such-llama-server")])[0], False)


class TestBuildNumbers(unittest.TestCase):
    """llama-server prints `version: 5123 (abc1234)`; releases are tagged b5123. Nothing else is a build number."""

    def test_the_build_number_of_a_version_banner(self):
        self.assertEqual(li.build_number("version: 5123 (abc1234)"), 5123)
        self.assertEqual(li.build_number("ggml_vulkan: Found 1 device\nversion: 5123 (abc1234)\nbuilt with cc"), 5123)
        self.assertEqual(li.build_number("version: 4242 (abc1234)\nbuilt with fake-cc for test"), 4242)

    def test_the_build_number_of_a_v1_banner(self):
        """Since llama.cpp v1.0 the banner is `Version: 1.1.0-dev (build 12810, commit ca123ba76)` (real output of b12810)."""
        real = (HERE / "fixtures" / "llama_server_version_b12810.txt").read_text(encoding="utf-8")
        self.assertEqual(li.build_number(real), 12810)
        self.assertEqual(li.build_number("Version: 1.1.0-dev (build 12810, commit ca123ba76)"), 12810)
        self.assertEqual(li.build_number("ggml_vulkan: Found 1 device\n" + real), 12810)
        self.assertEqual(li.build_number("version: 12810 (ca123ba76)"), 12810, "the old banner with a big number")

    def test_a_semver_is_never_a_build_number(self):
        for text in ("Version: 1.1.0-dev", "Version: 1.1.0-dev (commit ca123ba76)", "Version: 1.1.0 (build )",
                     "Version: 1.1.0 (build x12)", "garbage (build 12810) in the middle of a line"):
            with self.subTest(text=text):
                self.assertIsNone(li.build_number(text))

    def test_anything_else_is_not_guessed(self):
        for text in ("", "version: 0.8.0", "version: (unknown)", "error while loading shared libraries", "build: 5123"):
            with self.subTest(text=text):
                self.assertIsNone(li.build_number(text))

    def test_the_number_of_a_release_tag(self):
        self.assertEqual(li.tag_number("b5123"), 5123)
        for tag in ("v0.8.0", "b", "b12x", "", None, "5123"):
            with self.subTest(tag=tag):
                self.assertIsNone(li.tag_number(tag))


class LatestBase(unittest.TestCase):
    """The latest release tag, found without a network: fake listings, a fake clock."""
    STABLE = InstallBase.STABLE
    NIGHTLY_URL = STABLE["assets"][0]["browser_download_url"]

    def setUp(self):
        self.api = {li.LATEST_RELEASE: self.STABLE}
        self.texts = {self.NIGHTLY_URL: "b7777\n"}
        self.asked = []
        self.now = 1000.0

    def fetch_json(self, url):
        self.asked.append(url)
        if url not in self.api:
            raise OSError(f"unreachable {url}")
        return self.api[url]

    def fetch_text(self, url):
        self.asked.append(url)
        return self.texts[url]

    def make(self, **kw):
        return li.LatestBuild(self.fetch_json, self.fetch_text, clock=lambda: self.now, **kw)


class TestLatestBuild(LatestBase):
    def test_the_stable_release_leads_to_the_newest_build_through_nightly_tag(self):
        r = self.make().get()
        self.assertEqual((r["tag"], r["number"], r["error"]), ("b7777", 7777, ""))

    def test_a_bnnnn_tag_on_latest_is_used_directly(self):
        self.api[li.LATEST_RELEASE] = {"tag_name": "b8000", "assets": []}
        self.assertEqual(self.make().get()["number"], 8000)
        self.assertEqual(self.asked, [li.LATEST_RELEASE], "nothing else was needed")

    def test_without_a_usable_nightly_tag_the_newest_listed_build_is_used_and_the_miss_is_logged(self):
        self.texts[self.NIGHTLY_URL] = "not a tag"
        self.api[li.RELEASES_LIST] = [{"tag_name": "v0.8.0"}, {"tag_name": "b7001"}, {"tag_name": "b7003", "draft": True},
                                      {"tag_name": "b7002"}]
        r = self.make().get()
        self.assertEqual(r["number"], 7002, r)
        self.assertTrue(any("nightly-tag.txt" in line and "does not name" in line for line in r["looked"]), r["looked"])

    def test_a_newer_prerelease_is_not_called_the_latest(self):
        """The owner's rule: the update check compares with the latest stable release only."""
        self.texts[self.NIGHTLY_URL] = "not a tag"
        self.api[li.RELEASES_LIST] = [{"tag_name": "b7009", "prerelease": True}, {"tag_name": "b7002"}]
        self.assertEqual(self.make().get()["number"], 7002)

    def test_unreachable_is_an_error_not_a_guess(self):
        self.api = {}
        r = self.make().get()
        self.assertIsNone(r["number"])
        self.assertIn("could not be reached", r["error"])
        self.assertTrue(any(li.LATEST_RELEASE in line for line in r["looked"]), "the miss says where it looked")

    def test_reachable_but_no_bnnnn_release_is_a_different_error(self):
        self.texts[self.NIGHTLY_URL] = "v9"
        self.api[li.RELEASES_LIST] = [{"tag_name": "v0.8.0"}]
        r = self.make().get()
        self.assertIsNone(r["number"])
        self.assertIn("no bNNNN release", r["error"])

    def test_the_lookup_is_cached_so_polling_does_not_ask_github_every_time(self):
        latest = self.make()
        for _ in range(5):
            latest.get()
        self.assertEqual(self.asked, [li.LATEST_RELEASE, self.NIGHTLY_URL])
        self.now += li.LATEST_TTL + 1
        latest.get()
        self.assertEqual(len(self.asked), 4, "asked again once the cache expired")

    def test_a_failed_lookup_is_retried_sooner_but_not_on_every_poll(self):
        self.api = {}
        latest = self.make()
        latest.get()
        latest.get()
        self.assertEqual(len(self.asked), 2, "the second call came from the cache (a miss tries /latest and the list once)")
        self.api = {li.LATEST_RELEASE: self.STABLE}
        self.now += li.FAIL_TTL + 1
        self.assertEqual(latest.get()["number"], 7777)
        self.assertLess(li.FAIL_TTL, li.LATEST_TTL)


class TestUpdateStatus(unittest.TestCase):
    """installed vs latest -> up to date / update available / unknown, with the reason for unknown."""
    LATEST = {"tag": "b7777", "number": 7777, "error": "", "looked": ["x"]}

    def status(self, found="/p/bin/llama-server", works=True, out="version: 7000 (abc1234)", latest=None):
        return li.update_status(found, works, out, latest or self.LATEST)

    def test_older_means_an_update_is_available(self):
        s = self.status()
        self.assertEqual((s["status"], s["installed"], s["latest"], s["latest_tag"]), ("update", 7000, 7777, "b7777"))

    def test_same_or_newer_is_up_to_date(self):
        self.assertEqual(self.status(out="version: 7777 (abc)")["status"], "up-to-date")
        self.assertEqual(self.status(out="version: 7800 (abc)")["status"], "up-to-date", "a newer local build is not outdated")

    def test_a_v1_llama_server_is_compared_with_the_latest_tag(self):
        real = (HERE / "fixtures" / "llama_server_version_b12810.txt").read_text(encoding="utf-8")
        newer = {"tag": "b12900", "number": 12900, "error": "", "looked": []}
        same = {"tag": "b12810", "number": 12810, "error": "", "looked": []}
        s = self.status(out=real, latest=newer)
        self.assertEqual((s["status"], s["installed"], s["latest"], s["latest_tag"]), ("update", 12810, 12900, "b12900"))
        s = self.status(out=real, latest=same)
        self.assertEqual((s["status"], s["installed"]), ("up-to-date", 12810))

    def test_unknown_says_why_and_never_guesses(self):
        cases = [(dict(found=""), "No llama-server"),
                 (dict(works=False, out="error while loading shared libraries"), "--version"),
                 (dict(out="version: 0.8.0"), "build number"),
                 (dict(latest={"tag": "", "number": None, "error": "The release list could not be reached (x).", "looked": []}),
                  "could not be reached")]
        for kw, word in cases:
            with self.subTest(word=word):
                s = self.status(**kw)
                self.assertEqual(s["status"], "unknown")
                self.assertIn(word, s["reason"])

    def test_the_release_list_is_not_asked_when_the_installed_version_is_already_unknown(self):
        asked = []
        s = li.update_status("", False, "", lambda: asked.append(1) or self.LATEST)
        self.assertEqual((s["status"], asked), ("unknown", []))


class TestUpdateHow(unittest.TestCase):
    """How the page may offer the update: only a way that is managed here, and only with the program it needs found."""
    BREW, WINGET = "/opt/homebrew/bin/brew", r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\winget.exe"

    def how(self, found, which=None, offer="download", bin_dir="/p/proj/bin"):
        return li.update_how(found, bin_dir, offer, lambda n: (which or {}).get(n, ""))

    def test_a_copy_in_bin_is_updated_by_the_existing_install(self):
        self.assertEqual(self.how("/p/proj/bin/llama-server")["how"], "download")
        self.assertEqual(self.how(r"C:\p\proj\bin\llama-server.exe", bin_dir=r"C:\p\proj\bin")["how"], "download")

    def test_a_copy_in_bin_on_a_mac_is_not_updated_by_brew_or_a_download(self):
        self.assertEqual(self.how("/p/proj/bin/llama-server", offer="brew", which={"brew": self.BREW})["how"], "other")

    def test_homebrew_command_only_when_brew_was_found(self):
        found = "/opt/homebrew/Cellar/llama.cpp/7000/bin/llama-server"
        self.assertEqual(self.how(found, {"brew": self.BREW}, offer="brew"), {"how": "brew", "cmd": "brew upgrade llama.cpp"})
        self.assertEqual(self.how(found, {}, offer="manual"), {"how": "other", "cmd": ""})
        self.assertEqual(self.how("/home/linuxbrew/.linuxbrew/bin/llama-server", {"brew": "/x/brew"})["how"], "brew")

    def test_winget_command_only_when_winget_was_found(self):
        found = r"C:\Users\me\AppData\Local\Microsoft\WinGet\Packages\ggml.llamacpp_x\llama-server.exe"
        self.assertEqual(self.how(found, {"winget": self.WINGET}, bin_dir=r"C:\p\bin"),
                         {"how": "winget", "cmd": "winget upgrade ggml.llamacpp"})
        self.assertEqual(self.how(found, {}, bin_dir=r"C:\p\bin"), {"how": "other", "cmd": ""})

    def test_any_other_copy_only_gets_the_versions(self):
        self.assertEqual(self.how("/usr/local/bin/llama-server", {"brew": self.BREW, "winget": self.WINGET}),
                         {"how": "other", "cmd": ""})
        self.assertEqual(self.how("")["how"], "other")


class TestInstallerUpdateInfo(InstallBase):
    """Installer.update_info: the answer the page gets, from the server the app would use."""

    def setUp(self):
        super().setUp()
        self.api = {li.LATEST_RELEASE: self.release}        # b7777, with the builds for every machine
        self.found = str(self.bin / "llama-server")

    NEWEST_WITHOUT_BUILDS = {"tag_name": "b8000", "assets": []}      # published, but this machine's archive is not there yet

    def newest_has_no_build(self):
        self.api = {li.LATEST_RELEASE: self.NEWEST_WITHOUT_BUILDS,
                    li.RELEASES_LIST: [self.NEWEST_WITHOUT_BUILDS, self.release]}

    def test_a_copy_in_bin_is_only_told_about_the_build_the_installer_would_install(self):
        self.newest_has_no_build()
        u = self.inst.update_info(self.found, True, "version: 7000 (abc)")
        self.assertEqual((u["status"], u["latest"], u["latest_tag"], u["latest_is"]), ("update", 7777, "b7777", "installable"), u)

    def test_when_the_installable_build_is_not_newer_the_copy_in_bin_is_up_to_date(self):
        self.newest_has_no_build()
        u = self.inst.update_info(self.found, True, "version: 7777 (abc)")
        self.assertEqual((u["status"], u["latest_tag"]), ("up-to-date", "b7777"), "b8000 has nothing to install")

    def test_no_release_with_a_build_for_this_machine_is_unknown_not_an_update(self):
        self.api = {li.LATEST_RELEASE: self.NEWEST_WITHOUT_BUILDS, li.RELEASES_LIST: [self.NEWEST_WITHOUT_BUILDS]}
        u = self.inst.update_info(self.found, True, "version: 7000 (abc)")
        self.assertEqual(u["status"], "unknown")
        self.assertIn("no build", u["reason"].lower())

    def test_the_installable_build_follows_this_machines_gpu(self):
        """b8000 has only the Vulkan build: an update for a GPU machine, not for a CPU-only one (and the cached answer
        for one is not reused for the other when the hardware is detected again)."""
        vulkan = [a for a in self.release["assets"] if a["name"] == "llama-b7777-bin-ubuntu-vulkan-x64.tar.gz"]
        only = {"tag_name": "b8000", "assets": [dict(a, name=a["name"].replace("b7777", "b8000"),
                                                     browser_download_url=a["browser_download_url"].replace("b7777", "b8000"))
                                                for a in vulkan]}
        self.api = {li.LATEST_RELEASE: only, li.RELEASES_LIST: [only, self.release]}
        self.assertEqual(self.inst.update_info(self.found, True, "version: 7000 (abc)")["latest_tag"], "b7777")
        self.gpu = "gpu"
        self.assertEqual(self.inst.update_info(self.found, True, "version: 7000 (abc)")["latest_tag"], "b8000")

    def test_another_copy_gets_the_newest_tag_labelled_as_such(self):
        self.newest_has_no_build()
        u = self.inst.update_info("/usr/local/bin/llama-server", True, "version: 7000 (abc)")
        self.assertEqual((u["status"], u["latest_tag"], u["latest_is"], u["how"]), ("update", "b8000", "newest", "other"), u)

    def test_a_timeout_is_unknown_and_says_so_and_stops_asking(self):
        calls = []

        def hangs(url):
            calls.append(url)
            raise TimeoutError("timed out")
        self.inst.fetch_json = hangs
        u = self.inst.update_info(self.found, True, "version: 7000 (abc)")
        self.assertEqual(u["status"], "unknown")
        self.assertIn("timed out", u["reason"])
        self.assertIn("could not be reached", u["reason"])
        self.assertEqual(len(calls), 1, "after one timeout the other addresses are not tried (no 3 x wait)")

    def test_a_wrapped_timeout_from_urllib_counts_too(self):
        import urllib.error

        def hangs(url):
            raise urllib.error.URLError(TimeoutError("timed out"))
        self.inst.fetch_json = hangs
        self.assertIn("timed out", self.inst.update_info("/usr/local/bin/llama-server", True, "version: 7000 (abc)")["reason"])

    def test_the_default_lookup_uses_a_short_timeout_the_install_keeps_its_own(self):
        seen = []
        inst = li.Installer(bin_dir=self.bin, system="Linux", machine="x86_64", gpu_kind=lambda: "none", find=self.find,
                            which=lambda n: "")
        with unittest.mock.patch.object(li, "_open", lambda url, accept="*/*", timeout=60: seen.append(timeout) or io.BytesIO(
                json.dumps(self.release).encode())):
            inst.update_info(self.found, True, "version: 7000 (abc)")
            li.http_json("https://api.github.com/x")
        self.assertEqual(seen[-1], 60, "the install's own requests keep the long timeout")
        self.assertTrue(seen[:-1] and all(t <= 10 for t in seen[:-1]), seen)

    def test_a_server_that_never_answers_is_given_up_on(self):
        import socket
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        self.addCleanup(srv.close)
        t0 = time.monotonic()
        with self.assertRaises(OSError):
            li.http_json(f"http://127.0.0.1:{srv.getsockname()[1]}/", timeout=0.4)
        self.assertLess(time.monotonic() - t0, 5)

    def test_an_older_copy_in_bin_offers_the_update_through_the_installer(self):
        u = self.inst.update_info(self.found, True, "version: 7000 (abc)")
        self.assertEqual((u["status"], u["installed"], u["latest"], u["how"]), ("update", 7000, 7777, "download"))

    def test_the_lookup_is_cached_across_calls(self):
        for _ in range(4):
            self.inst.update_info(self.found, True, "version: 7000 (abc)")
        self.assertEqual(self.asked, [li.LATEST_RELEASE])

    def test_no_network_is_unknown_with_the_reason_and_where_it_looked(self):
        self.api = {}
        u = self.inst.update_info(self.found, True, "version: 7000 (abc)")
        self.assertEqual(u["status"], "unknown")
        self.assertIn("could not be reached", u["reason"])
        self.assertTrue(any(li.LATEST_RELEASE in line for line in u["looked"]))

    def test_nothing_is_contacted_when_there_is_no_server(self):
        self.inst.update_info("", False, "")
        self.assertFalse(getattr(self, "asked", []))


class TestWhyInstall(unittest.TestCase):
    def hw(self, kind="none", usable=False, other="", other_usable=False):
        return unittest.mock.Mock(gpu_kind=kind, gpu_usable=usable, other_gpu=other, other_gpu_usable=other_usable)

    def test_an_amd_or_arc_gpu_the_build_cannot_use_is_a_reason_to_install(self):
        self.assertEqual(li.why_install("/x/llama-server", True, self.hw(other="AMD Radeon RX 6800")), "no-gpu")
        self.assertEqual(li.why_install("/x/llama-server", True, self.hw(other="AMD Radeon RX 6800", other_usable=True)), "")

    def test_reasons(self):
        self.assertEqual(li.why_install("", False, self.hw()), "missing")
        self.assertEqual(li.why_install("/x/llama-server", False, self.hw()), "broken")
        self.assertEqual(li.why_install("/x/llama-server", True, self.hw("nvidia", False)), "no-gpu")
        self.assertEqual(li.why_install("/x/llama-server", True, self.hw("nvidia", True)), "")
        self.assertEqual(li.why_install("/x/llama-server", True, self.hw("apple", True)), "")
        self.assertEqual(li.why_install("/x/llama-server", True, self.hw()), "")


# --- whisper.cpp ---------------------------------------------------------------------------------------
WHISPER_LISTING = json.loads((HERE / "fixtures" / "whisper_release_reconstructed.json").read_text(encoding="utf-8"))
WHISPER_RELEASE = WHISPER_LISTING[0]
FAKE_WHISPER = str(HERE / "fake_whisper_server.py")


class TestWhisperPlan(unittest.TestCase):
    """Which whisper.cpp archive fits this machine (names from whisper.cpp's release workflow, see the fixture)."""

    def plan(self, system, machine, gpu="none", variant="auto", cuda_max="", release=None):
        return li.whisper_plan(release or WHISPER_RELEASE, system, machine, gpu, variant, cuda_max)

    def test_linux_gets_the_ubuntu_tarball(self):
        for machine, expect in (("x86_64", "whisper-bin-ubuntu-x64.tar.gz"), ("aarch64", "whisper-bin-ubuntu-arm64.tar.gz")):
            p = self.plan("Linux", machine, "nvidia")
            self.assertEqual((p["kind"], names(p), p["tag"]), ("cpu", [expect], "v1.9.6"))

    def test_windows_x64_without_a_gpu_gets_the_cpu_zip(self):
        self.assertEqual(names(self.plan("Windows", "AMD64")), ["whisper-bin-x64.zip"])

    def test_windows_nvidia_gets_the_oldest_cuda_build_the_driver_runs(self):
        """As llama.cpp's plan(): the oldest build at or below the driver's CUDA runs on the most drivers."""
        for driver, expect in (("12.6", "whisper-bin-win-cuda-11.8.0-x64.zip"), ("12.4", "whisper-bin-win-cuda-11.8.0-x64.zip"),
                               ("12.0", "whisper-bin-win-cuda-11.8.0-x64.zip"), ("", "whisper-bin-win-cuda-11.8.0-x64.zip")):
            with self.subTest(driver=driver):
                p = self.plan("Windows", "AMD64", "nvidia", cuda_max=driver)
                self.assertEqual((p["kind"], names(p)), ("cuda", [expect]))
        self.assertIn("not known", self.plan("Windows", "AMD64", "nvidia")["why"])

    def test_a_driver_between_builds_gets_the_one_published_build_it_runs(self):
        only = dict(WHISPER_RELEASE, assets=[a for a in WHISPER_RELEASE["assets"] if "cuda-11.8.0" not in a["name"]])
        for driver in ("12.6", "12.4"):          # "12.4" is the same version as "12.4.0"
            with self.subTest(driver=driver):
                p = self.plan("Windows", "AMD64", "nvidia", cuda_max=driver, release=only)
                self.assertEqual((p["kind"], names(p)), ("cuda", ["whisper-bin-win-cuda-12.4.0-x64.zip"]))
        self.assertEqual(self.plan("Windows", "AMD64", "nvidia", cuda_max="12.0", release=only)["kind"], "cpu")

    def test_a_driver_older_than_every_cuda_build_gets_cpu_and_is_told_why(self):
        p = self.plan("Windows", "AMD64", "nvidia", cuda_max="11.0")
        self.assertEqual((p["kind"], names(p)), ("cpu", ["whisper-bin-x64.zip"]))
        self.assertIn("11.0", p["why"])
        self.assertIn("11.8.0", p["why"])

    def test_the_cuda_zip_is_one_archive_with_its_dlls(self):
        self.assertEqual(len(self.plan("Windows", "AMD64", "nvidia", cuda_max="13.0")["assets"]), 1)

    def test_blas_can_be_asked_for_and_cpu_wins_over_nvidia(self):
        self.assertEqual(names(self.plan("Windows", "AMD64", variant="blas")), ["whisper-blas-bin-x64.zip"])
        self.assertEqual(self.plan("Windows", "AMD64", "nvidia", variant="cpu")["kind"], "cpu")
        p = self.plan("Linux", "x86_64", variant="blas")             # no Linux BLAS build: CPU, and it says so
        self.assertEqual(p["kind"], "cpu")
        self.assertIn("OpenBLAS", p["why"])

    def test_windows_arm64_gets_cpu_never_adreno_or_cuda(self):
        for gpu in ("none", "nvidia"):
            for variant in ("auto", "cuda"):
                p = self.plan("Windows", "ARM64", gpu, variant, cuda_max="13.5")
                self.assertEqual(names(p), ["whisper-bin-win-cpu-arm64.zip"], (gpu, variant))

    def test_32_bit_and_unknown_chips_get_no_download(self):
        for machine in ("x86", "i686", "riscv64", ""):
            self.assertIn("error", self.plan("Windows", machine), machine)
        release = dict(WHISPER_RELEASE, assets=[a for a in WHISPER_RELEASE["assets"] if "Win32" in a["name"]])
        self.assertIn("error", self.plan("Windows", "AMD64", release=release))

    def test_macos_has_no_server_build_and_says_so(self):
        p = self.plan("Darwin", "arm64", "apple")
        self.assertIn("macOS: no whisper-server release build", p["error"])

    def test_a_link_outside_the_whisper_download_prefix_is_ignored(self):
        release = json.loads(json.dumps(WHISPER_RELEASE))
        for a in release["assets"]:
            a["browser_download_url"] = a["browser_download_url"].replace("ggml-org/whisper.cpp", "evil/whisper.cpp")
        self.assertIn("error", self.plan("Linux", "x86_64", release=release))

    def test_each_project_only_accepts_its_own_download_links(self):
        whisper = "https://github.com/ggml-org/whisper.cpp/releases/download/v1.9.6/whisper-bin-x64.zip"
        llama = "https://github.com/ggml-org/llama.cpp/releases/download/b7777/llama-b7777-bin-ubuntu-x64.tar.gz"
        self.assertTrue(li.download_url_ok(whisper, li.WHISPER_DOWNLOAD_PREFIX))
        self.assertFalse(li.download_url_ok(llama, li.WHISPER_DOWNLOAD_PREFIX))
        self.assertFalse(li.download_url_ok(whisper))                       # the llama.cpp default
        self.assertTrue(li.download_url_ok(llama))
        with self.assertRaises(OSError) as raised:
            li.fetch_file(llama, Path(tempfile.gettempdir()) / "never", prefix=li.WHISPER_DOWNLOAD_PREFIX)
        self.assertIn("whisper.cpp", str(raised.exception))


class TestFindWhisperRelease(unittest.TestCase):
    def release(self, tag, **kw):
        rel = json.loads(json.dumps(WHISPER_RELEASE))
        rel.update(tag_name=tag, **kw)
        for a in rel["assets"]:
            a["browser_download_url"] = a["browser_download_url"].replace("v1.9.6", tag)
        return rel

    def find(self, listing, system="Linux", machine="x86_64"):
        asked, said = [], []

        def fetch(url):
            asked.append(url)
            return listing
        found = li.find_whisper_release(fetch, system, machine, "none", say=said.append)
        return found, asked, said

    def test_takes_the_newest_release_though_every_release_is_a_prerelease(self):
        listing = [self.release("v1.9.6", prerelease=True), self.release("v1.9.5", prerelease=True)]
        found, asked, said = self.find(listing)
        self.assertEqual((found["release"], found["tag"]), ("v1.9.6", "v1.9.6"))
        self.assertEqual(asked, [li.WHISPER_RELEASES_LIST], "never /releases/latest, which skips prereleases")
        self.assertNotIn("latest", asked[0].split("?")[0])

    def test_skips_a_draft_and_a_release_without_an_archive_and_logs_each(self):
        bare = self.release("v1.9.5")
        bare["assets"] = [a for a in bare["assets"] if "xcframework" in a["name"]]
        listing = [self.release("v1.9.7", draft=True), bare, self.release("v1.9.4")]
        found, _, said = self.find(listing)
        self.assertEqual(found["release"], "v1.9.4")
        text = "\n".join(said)
        self.assertIn("v1.9.7: skipped, it is a draft", text)
        self.assertIn("v1.9.5: skipped", text)

    def test_no_release_with_a_build_is_an_error_naming_the_reason(self):
        found, _, _ = self.find([self.release("v1.9.6")], system="Darwin", machine="arm64")
        self.assertIn("macOS", found["error"])
        self.assertIn("error", self.find([])[0])


class TestWhisperProbe(unittest.TestCase):
    """whisper-server has no --version; --help and an unknown argument both exit 0 (tests/fake_whisper_server.py)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def shim(self, script, *args):
        from fakes import make_fake_program
        return str(make_fake_program(self.tmp, "whisper-server", script, *args))

    def test_passes_when_the_help_names_the_flags_the_launchpad_uses(self):
        ok, out = li.whisper_probe([self.shim(FAKE_WHISPER)])
        self.assertTrue(ok, out)
        self.assertIn("--inference-path", out)

    def test_exit_code_zero_with_no_usage_fails(self):
        quiet = self.tmp / "quiet.py"
        quiet.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        ok, _ = li.whisper_probe([self.shim(quiet)])
        self.assertFalse(ok)

    def test_a_failing_program_fails_even_if_it_printed_the_flags(self):
        bad = self.tmp / "bad.py"
        bad.write_text("import sys\nprint('--port --inference-path', file=sys.stderr)\nsys.exit(1)\n", encoding="utf-8")
        ok, _ = li.whisper_probe([self.shim(bad)])
        self.assertFalse(ok)

    def test_a_missing_library_fails(self):
        bad = self.tmp / "bad.py"
        bad.write_text("import sys\nprint('error while loading shared libraries: libggml.so', file=sys.stderr)\nsys.exit(127)\n",
                       encoding="utf-8")
        ok, out = li.whisper_probe([self.shim(bad)])
        self.assertFalse(ok)
        self.assertIn("libggml", out)

    def test_a_timeout_fails(self):
        slow = self.tmp / "slow.py"
        # Longer than the timeout, short enough that a host which waits for the program's pipes after the kill (Windows,
        # where the .cmd shim's grandchild keeps them open) is not held up for long.
        slow.write_text("import time\ntime.sleep(3)\n", encoding="utf-8")
        ok, _ = li.whisper_probe([self.shim(slow)], timeout=0.5)
        self.assertFalse(ok)

    def test_a_program_that_cannot_be_started_fails(self):
        self.assertFalse(li.whisper_probe([str(self.tmp / "nothing-here")])[0])


def fake_whisper_probe(argv, timeout=60):
    """Stands in for `whisper-server --help`: a file starting FAKE-OK works, anything else does not."""
    try:
        data = Path(argv[0]).read_bytes()
    except OSError as e:
        return False, str(e)
    if data.startswith(b"FAKE-OK"):
        return True, "usage: whisper-server [options]\n  --port N\n  --inference-path P"
    return False, "error while loading shared libraries: libggml.so: cannot open shared object file"


class WhisperBase(unittest.TestCase):
    system, machine, gpu = "Linux", "x86_64", "none"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project = self.tmp / "proj"
        self.bin = self.project / "bin"
        self.bin.mkdir(parents=True)
        self.archives = {}
        self.listing = json.loads(json.dumps(WHISPER_LISTING))
        self.release = self.listing[0]
        self.asked = []
        self.found = ""                  # a copy found earlier in the lookup order (WHISPER_SERVER, PATH)
        self.inst = self.make()

    def make(self, **kw):
        args = dict(bin_dir=self.bin, system=self.system, machine=self.machine, gpu_kind=lambda: self.gpu, find=self.find,
                    fetch_json=self.fetch_json, fetch_file=self.fetch_file, probe=fake_whisper_probe)
        args.update(kw)
        return li.WhisperInstaller(**args)

    def find(self):
        if self.found:
            return self.found
        exe = self.bin / "whisper" / ("whisper-server.exe" if self.system == "Windows" else "whisper-server")
        return str(exe) if exe.is_file() else ""

    def fetch_json(self, url):
        self.asked.append(url)
        self.assertEqual(url, li.WHISPER_RELEASES_LIST)
        return self.listing

    def fetch_file(self, url, dest, on_progress=None):
        self.downloaded = getattr(self, "downloaded", []) + [url]
        Path(dest).write_bytes(self.archives[url])

    def serve(self, name, data, digest="auto"):
        for a in self.release["assets"]:
            if a["name"] == name:
                a["size"] = len(data)
                a["digest"] = ("sha256:" + hashlib.sha256(data).hexdigest()) if digest == "auto" else digest
                self.archives[a["browser_download_url"]] = data
                return a
        raise KeyError(name)

    def wait(self):
        for _ in range(400):
            s = self.inst.status()
            if s["state"] in ("done", "failed"):
                return s
            time.sleep(0.02)
        self.fail(f"install never ended: {self.inst.status()}")

    def run_install(self):
        self.assertEqual(self.inst.start()[0], 202)
        return self.wait()

    def snapshot(self):
        return {str(p.relative_to(self.project)) for p in self.project.rglob("*")}

    def serve_linux(self, **extra):
        files = {"whisper-server": b"FAKE-OK", "libwhisper.so.1": b"lib", "libggml-cpu.so": b"ggml"}
        files.update(extra)
        return self.serve("whisper-bin-ubuntu-x64.tar.gz", tar_bytes("whisper-bin-ubuntu-x64", files))


class TestWhisperInstaller(WhisperBase):
    def test_installs_into_bin_whisper_and_not_into_bin(self):
        """whisper.cpp's release builds load their ggml-* backend libraries from the program's own folder
        (GGML_BACKEND_DL=ON). llama.cpp's archives, unpacked flat into bin/, ship ggml libraries of another
        version. So whisper.cpp must have a folder of its own: flat in bin/ it would load, or replace, the wrong ones."""
        self.serve_linux()
        s = self.run_install()
        self.assertEqual(s["state"], "done", s)
        self.assertTrue((self.bin / "whisper" / "whisper-server").is_file())
        self.assertTrue((self.bin / "whisper" / "libggml-cpu.so").is_file())
        self.assertEqual([p.name for p in self.bin.iterdir()], ["whisper"], "nothing flat in bin/")
        self.assertFalse((self.bin / "whisper" / li.STAGING).exists())
        if os.name != "nt":
            self.assertTrue(os.access(self.bin / "whisper" / "whisper-server", os.X_OK))
        self.assertEqual((s["kind"], s["checksum"], s["version"], s["tag"]), ("cpu", "verified", "v1.9.6", "v1.9.6"))
        self.assertFalse(s.get("shadowed"))

    def test_windows_zip_is_unpacked_without_its_release_folder(self):
        self.system, self.machine = "Windows", "AMD64"
        self.inst = self.make()
        self.serve("whisper-bin-x64.zip", zip_bytes({"Release/whisper-server.exe": b"FAKE-OK", "Release/ggml.dll": b"d"}))
        s = self.run_install()
        self.assertEqual(s["state"], "done", s)
        self.assertTrue((self.bin / "whisper" / "whisper-server.exe").is_file())
        self.assertTrue((self.bin / "whisper" / "ggml.dll").is_file())

    def test_llama_cpp_files_already_in_bin_are_left_alone(self):
        (self.bin / "llama-server").write_bytes(b"FAKE-OK llama")
        (self.bin / "libggml-cpu.so").write_bytes(b"llama's ggml")
        self.serve_linux()
        s = self.run_install()
        self.assertEqual(s["state"], "done", s)
        self.assertEqual((self.bin / "llama-server").read_bytes(), b"FAKE-OK llama")
        self.assertEqual((self.bin / "libggml-cpu.so").read_bytes(), b"llama's ggml")
        self.assertEqual((self.bin / "whisper" / "libggml-cpu.so").read_bytes(), b"ggml")

    def test_an_asset_without_a_published_digest_is_refused_before_any_download(self):
        self.serve_linux()
        self.serve("whisper-bin-ubuntu-x64.tar.gz", self.archives[next(iter(self.archives))], digest=None)
        s = self.run_install()
        self.assertEqual(s["state"], "failed")
        self.assertIn("no published SHA-256", s["error"])
        self.assertFalse(getattr(self, "downloaded", []), "not one byte was fetched")
        self.assertFalse((self.bin / "whisper").exists())

    def test_a_size_mismatch_installs_nothing(self):
        a = self.serve_linux()
        a["size"] += 5
        s = self.run_install()
        self.assertEqual(s["state"], "failed")
        self.assertIn("does not match the release listing", s["error"])
        self.assertFalse((self.bin / "whisper" / "whisper-server").exists())

    def test_a_sha256_mismatch_installs_nothing(self):
        self.serve_linux()
        self.serve("whisper-bin-ubuntu-x64.tar.gz", self.archives[next(iter(self.archives))], digest="sha256:" + "0" * 64)
        s = self.run_install()
        self.assertEqual(s["state"], "failed")
        self.assertIn("SHA-256", s["error"])
        self.assertFalse((self.bin / "whisper" / "whisper-server").exists())

    def test_an_unsafe_archive_is_refused(self):
        cases = {"outside": tar_bytes("whisper-bin-ubuntu-x64", {"whisper-server": b"FAKE-OK", "../../evil": b"x"}),
                 "absolute": tar_bytes("", {"/etc/evil": b"x", "whisper-server": b"FAKE-OK"}),
                 "link out": tar_bytes("whisper-bin-ubuntu-x64", {"whisper-server": b"FAKE-OK"}, links=[("l", "../../evil")])}
        for label, data in cases.items():
            with self.subTest(label):
                self.serve("whisper-bin-ubuntu-x64.tar.gz", data)
                s = self.run_install()
                self.assertEqual(s["state"], "failed", s)
                self.assertIn("unsafe", s["error"])
                self.assertFalse((self.tmp / "evil").exists())
                self.assertFalse((self.bin / "whisper" / "whisper-server").exists())

    def test_a_program_that_does_not_start_leaves_bin_whisper_untouched(self):
        (self.bin / "whisper").mkdir()
        (self.bin / "whisper" / "whisper-server").write_bytes(b"FAKE-OK old")
        before = self.snapshot()
        self.serve_linux(**{"whisper-server": b"broken"})
        s = self.run_install()
        self.assertEqual(s["state"], "failed")
        self.assertIn("did not start", s["error"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.bin / "whisper" / "whisper-server").read_bytes(), b"FAKE-OK old")

    def test_an_archive_without_whisper_server_is_refused(self):
        self.serve("whisper-bin-ubuntu-x64.tar.gz", tar_bytes("whisper-bin-ubuntu-x64", {"README": b"x"}))
        s = self.run_install()
        self.assertIn("no whisper-server", s["error"])

    def test_a_copy_found_first_is_reported_with_the_setting_that_picks_the_new_one(self):
        other = self.tmp / "elsewhere" / "whisper-server"
        other.parent.mkdir()
        other.write_bytes(b"FAKE-OK other")
        self.found = str(other)
        self.serve_linux()
        s = self.run_install()
        self.assertEqual(s["state"], "done", s)
        self.assertIn(str(other), s["shadowed"])
        self.assertIn("WHISPER_SERVER=" + str(self.bin / "whisper" / "whisper-server"), s["shadowed"])

    def test_a_second_start_while_running_is_a_409(self):
        gate = threading.Event()

        def slow(url):
            gate.wait(5)
            return self.listing
        self.serve_linux()
        self.inst = self.make(fetch_json=slow)
        self.assertEqual(self.inst.start()[0], 202)
        self.assertEqual(self.inst.start()[0], 409)
        gate.set()
        self.wait()

    def test_no_internet_is_said_in_words(self):
        def offline(url):
            raise OSError("no route")
        self.inst = self.make(fetch_json=offline)
        s = self.run_install()
        self.assertIn("could not reach GitHub", s["error"])

    def test_macos_is_not_offered_and_cannot_start(self):
        self.system, self.machine = "Darwin", "arm64"
        self.inst = self.make()
        self.assertEqual(self.inst.offer()["how"], "manual")
        self.assertIn("macOS: no whisper-server release build", self.inst.offer()["reason"])
        self.assertEqual(self.inst.start()[0], 409)

    def test_the_offer_names_the_folder_and_asks_nothing_of_the_network(self):
        o = self.inst.offer()
        self.assertEqual((o["how"], o["into"]), ("download", str(self.bin / "whisper")))
        self.assertEqual(self.asked, [])

    def test_the_llama_installer_still_refuses_whisper_links(self):
        self.assertFalse(li.download_url_ok(self.release["assets"][0]["browser_download_url"]))


if __name__ == "__main__":
    unittest.main()
