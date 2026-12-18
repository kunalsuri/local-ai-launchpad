"""Tests for utils/live_stats.py: this computer now (memory, processor, graphics card), for the Guard page's card.

Every read is handed in (the /proc files, the Windows calls, nvidia-smi and the PATH lookup), so no test depends on the
machine running it (rule 2). What could not be read is said in "looked", never guessed (rule 5).
"""
import ctypes
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import live_stats  # noqa: E402

MEMINFO = "MemTotal:       16303080 kB\nMemFree:         1000000 kB\nMemAvailable:    6303080 kB\n"
STAT_1 = "cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 50 0 50 400 0 0 0 0 0 0\n"
STAT_2 = "cpu  200 0 200 1400 0 0 0 0 0 0\ncpu0 100 0 100 700 0 0 0 0 0 0\n"   # +200 busy, +600 idle: 25 %
GPU = "NVIDIA RTX A2000, 37, 2048, 8192\n"


class FakeWin:
    def __init__(self, memory=(17179869184, 4294967296), times=None):
        self.mem, self.times_list = memory, list(times or [])

    def memory(self):
        return self.mem

    def times(self):
        return self.times_list.pop(0) if self.times_list else None


class FakeMac:
    """MacApi's answer: (page size in bytes, free pages, inactive pages), or None when the call failed."""
    def __init__(self, memory=(16384, 131072, 196608)):
        self.mem = memory

    def memory(self):
        return self.mem


def sampler(system="Linux", files=None, run=None, which=None, win=None, mac=None):
    files = dict(files or {})
    seq = {k: list(v) if isinstance(v, list) else [v] for k, v in files.items()}

    def read_text(path):
        got = seq.get(path)
        if not got:
            return None
        return got.pop(0) if len(got) > 1 else got[0]
    return live_stats.Sampler(system=system, read_text=read_text, run=run or (lambda argv: ""),
                              which=which or (lambda name: None), win=win or FakeWin(),
                              mac=mac or FakeMac())


class TestMemory(unittest.TestCase):
    def test_linux_reads_total_and_available(self):
        got = sampler(files={"/proc/meminfo": MEMINFO}).read()["memory"]
        self.assertEqual(got, {"total_mb": 15920, "used_mb": 9765})      # whole MB, rounded down, as hardware.py does

    def test_windows_asks_the_system(self):
        got = sampler(system="Windows").read()["memory"]
        self.assertEqual(got, {"total_mb": 16384, "used_mb": 12288})

    def test_macos_in_use_is_the_total_less_free_and_inactive_pages(self):
        """16 GB; 128 Ki free and 192 Ki inactive pages of 16 KiB = 5 GiB available, so 11 GiB in use."""
        s = sampler(system="Darwin", run=lambda argv: "17179869184\n" if argv == ["sysctl", "-n", "hw.memsize"] else "")
        out = s.read()
        self.assertEqual(out["memory"], {"total_mb": 16384, "used_mb": 11264})
        self.assertFalse(any("memory" in line for line in out["looked"]), out["looked"])

    def test_macos_says_when_the_use_could_not_be_read(self):
        s = sampler(system="Darwin", run=lambda argv: "17179869184\n", mac=FakeMac(memory=None))
        out = s.read()
        self.assertEqual(out["memory"], {"total_mb": 16384, "used_mb": None})
        self.assertTrue(any("macOS" in line and "host_statistics64" in line for line in out["looked"]), out["looked"])

    def test_macos_without_the_total_says_so(self):
        out = sampler(system="Darwin", run=lambda argv: "").read()
        self.assertIsNone(out["memory"])
        self.assertTrue(any("hw.memsize" in line for line in out["looked"]), out["looked"])

    def test_macos_never_says_less_than_nothing_is_in_use(self):
        s = sampler(system="Darwin", run=lambda argv: "1073741824\n", mac=FakeMac(memory=(16384, 131072, 196608)))
        self.assertEqual(s.read()["memory"], {"total_mb": 1024, "used_mb": 0})


    def test_an_unreadable_source_is_said_not_guessed(self):
        out = sampler(files={}).read()
        self.assertIsNone(out["memory"])
        self.assertTrue(any("/proc/meminfo" in line for line in out["looked"]), out["looked"])

class TestMacApi(unittest.TestCase):
    """MacApi reads libSystem through ctypes. The library is handed in, so this runs on any OS (rule 2)."""

    def test_the_structure_is_laid_out_as_xnus_vm_statistics64(self):
        """osfmk/mach/vm_statistics.h (struct vm_statistics64, rev2): 4 natural_t, 9 uint64_t, purgeable and
        speculative natural_t, 4 uint64_t, 4 natural_t, 2 uint64_t, aligned(8). HOST_VM_INFO64_COUNT (host_info.h) is
        its size in integer_t."""
        S = live_stats.VmStatistics64
        self.assertEqual(ctypes.sizeof(S), 160)
        self.assertEqual(live_stats.HOST_VM_INFO64_COUNT, 40)
        self.assertEqual(live_stats.HOST_VM_INFO64, 4)
        offsets = {name: getattr(S, name).offset for name in ("free_count", "active_count", "inactive_count",
                   "wire_count", "zero_fill_count", "purgeable_count", "speculative_count", "decompressions",
                   "compressor_page_count", "internal_page_count", "total_uncompressed_pages_in_compressor",
                   "swapped_count")}
        self.assertEqual(offsets, {"free_count": 0, "active_count": 4, "inactive_count": 8, "wire_count": 12,
                                   "zero_fill_count": 16, "purgeable_count": 88, "speculative_count": 92,
                                   "decompressions": 96, "compressor_page_count": 128, "internal_page_count": 140,
                                   "total_uncompressed_pages_in_compressor": 144, "swapped_count": 152})

    def lib(self, kr=0, count=None, page=16384):
        calls = []

        class Lib:
            def mach_host_self(self):
                calls.append("mach_host_self")
                return 259

            def host_page_size(self, host, size_ptr):
                size_ptr.contents.value = page
                return 0

            def host_statistics64(self, host, flavor, info, count_ptr):
                calls.append((host, flavor, count_ptr.contents.value))
                st = ctypes.cast(info, ctypes.POINTER(live_stats.VmStatistics64)).contents
                st.free_count, st.inactive_count, st.speculative_count = 1000, 2000, 300
                if count is not None:
                    count_ptr.contents.value = count
                return kr
        return Lib(), calls

    def test_it_reads_the_page_size_and_the_free_and_inactive_pages(self):
        lib, calls = self.lib()
        api = live_stats.MacApi(lib=lib)
        self.assertEqual(api.memory(), (16384, 1000, 2000))
        self.assertEqual(calls[1], (259, 4, 40), "HOST_VM_INFO64 with the full count")
        api.memory()
        self.assertEqual(calls.count("mach_host_self"), 1, "the host port is asked for once, not on every poll")

    def test_a_failed_call_or_a_short_answer_gives_none(self):
        self.assertIsNone(live_stats.MacApi(lib=self.lib(kr=5)[0]).memory())
        self.assertIsNone(live_stats.MacApi(lib=self.lib(count=2)[0]).memory(), "inactive_count not filled in")
        self.assertIsNone(live_stats.MacApi(lib=self.lib(page=0)[0]).memory())

    def test_no_libsystem_gives_none(self):
        """Not macOS (or a persona on another OS): loading libSystem fails, and that is an answer, not a crash."""
        def load():
            raise OSError("no libSystem here")
        self.assertIsNone(live_stats.MacApi(load=load).memory())


class TestProcessor(unittest.TestCase):
    def test_the_first_read_has_no_figure_and_the_next_one_the_use_since(self):
        s = sampler(files={"/proc/stat": [STAT_1, STAT_2]})
        first = s.read()
        self.assertEqual(first["cpu"], {"percent": None})
        self.assertTrue(any("first" in line for line in first["looked"]), first["looked"])
        self.assertEqual(s.read()["cpu"], {"percent": 25})

    def test_windows_uses_idle_kernel_and_user_times(self):
        # kernel time includes idle: busy = (kernel + user) - idle
        s = sampler(system="Windows", win=FakeWin(times=[(800, 900, 100), (1400, 1600, 200)]))
        s.read()
        self.assertEqual(s.read()["cpu"], {"percent": 25})

    def test_macos_gives_the_load_per_core(self):
        s = sampler(system="Darwin")
        s.loadavg, s.cores = (lambda: (3.0, 2.0, 1.0)), 4
        self.assertEqual(s.read()["cpu"], {"load": 0.75})


class TestGraphicsCard(unittest.TestCase):
    def test_nvidia_smi_when_it_is_on_the_path(self):
        asked = []
        s = sampler(run=lambda argv: asked.append(argv) or GPU, which=lambda name: "/usr/bin/nvidia-smi")
        gpus = s.read()["gpus"]
        self.assertEqual(gpus, [{"name": "NVIDIA RTX A2000", "percent": 37, "used_mb": 2048, "total_mb": 8192}])
        self.assertEqual(asked[0][0], "nvidia-smi")

    def test_without_nvidia_smi_it_is_not_run_and_that_is_said(self):
        asked = []
        out = sampler(run=lambda argv: asked.append(argv) or "", which=lambda name: None).read()
        self.assertEqual(out["gpus"], [])
        self.assertEqual(asked, [])
        self.assertTrue(any("nvidia-smi" in line for line in out["looked"]), out["looked"])

    def test_a_line_it_cannot_read_is_skipped_and_said(self):
        s = sampler(run=lambda argv: "garbage\n" + GPU, which=lambda name: "nvidia-smi")
        out = s.read()
        self.assertEqual(len(out["gpus"]), 1)
        self.assertTrue(any("could not read" in line for line in out["looked"]), out["looked"])


class TestSharedReading(unittest.TestCase):
    """Home and the Guard page each poll /api/now every 5 seconds. A reading may run nvidia-smi (macOS: sysctl), so a
    reading younger than the sharing window is handed to the next caller instead of reading again."""

    def setup(self, fresh):
        self.asked, self.t = [], [100.0]
        s = sampler(run=lambda argv: self.asked.append(argv) or GPU, which=lambda name: "/usr/bin/nvidia-smi",
                    files={"/proc/meminfo": MEMINFO, "/proc/stat": [STAT_1, STAT_2]})
        s.fresh, s.clock = fresh, lambda: self.t[0]
        return s

    def test_two_pages_inside_the_window_share_one_reading(self):
        s = self.setup(fresh=2.0)
        first = s.read()
        self.t[0] += 1.9
        self.assertEqual(s.read(), first)
        self.assertEqual(len(self.asked), 1, "nvidia-smi ran again inside the sharing window")
        self.t[0] += 0.2
        second = s.read()
        self.assertEqual(len(self.asked), 2, "a reading older than the window was handed out again")
        self.assertEqual(second["cpu"], {"percent": 25})

    def test_a_caller_that_changes_its_reading_does_not_change_the_next_callers(self):
        s = self.setup(fresh=2.0)
        s.read()["gpus"].clear()
        self.assertEqual(len(s.read()["gpus"]), 1)

    def test_with_no_window_every_call_reads(self):
        s = self.setup(fresh=0)
        s.read()
        s.read()
        self.assertEqual(len(self.asked), 2)


class TestItOnlyReads(unittest.TestCase):
    def test_no_writes_no_network_and_no_program_of_its_own(self):
        """It reads /proc and asks Windows; the one program it runs, nvidia-smi, goes through hardware.run_cmd."""
        text = (HERE.parent / "utils" / "live_stats.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(subprocess|urllib|socket|http\.client|write_text|write_bytes|os\.replace|shutil\.(?!which)"
                                  r"|unlink|os\.remove|rmdir|os\.system|open\([^)]*['\"][wa])")
        self.assertEqual(sorted(re.findall(r'"(nvidia-smi|sysctl)"', text)), ["nvidia-smi", "nvidia-smi", "sysctl"])


if __name__ == "__main__":
    unittest.main()
