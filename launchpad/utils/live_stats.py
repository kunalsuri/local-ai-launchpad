#!/usr/bin/env python3
"""local-ai-launchpad: this computer now (memory, processor, graphics card), for the Guard page's live card.

Python standard library only. Read-only: on Linux it reads /proc/meminfo and /proc/stat; on Windows it asks the system
through ctypes (GlobalMemoryStatusEx, GetSystemTimes); on macOS it reads the total memory with sysctl, the memory in use
through ctypes from libSystem's Mach calls (host_statistics64, host_page_size: see MacApi), and the load average with
os.getloadavg(). It runs nvidia-smi (through hardware.run_cmd) only when that is on the PATH. It writes nothing and opens
no connection.

What it could not read is said in "looked", one line each, never guessed (rule 5): a graphics card that is not NVIDIA,
the processor's use on the first read (a use is the change between two reads), and any call that failed.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import threading
import time

import hardware

GPU_QUERY = ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"]


def _copy(reading: dict) -> dict:
    """A reading's own copy for each caller (the server adds to it): plain JSON data, so a JSON round trip copies it."""
    return json.loads(json.dumps(reading))


def _read_text(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


class WinApi:
    """The two Windows calls, through ctypes. Each returns None when the call fails."""

    def memory(self):
        """(total bytes, available bytes) from GlobalMemoryStatusEx."""
        import ctypes

        class MemStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                        ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                        ("totpage", ctypes.c_ulonglong), ("availpage", ctypes.c_ulonglong),
                        ("totvirt", ctypes.c_ulonglong), ("availvirt", ctypes.c_ulonglong),
                        ("ext", ctypes.c_ulonglong)]
        st = MemStatus()
        st.length = ctypes.sizeof(MemStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return None
        return int(st.total), int(st.avail)

    def times(self):
        """(idle, kernel, user) from GetSystemTimes, in 100 ns units; kernel time includes idle time."""
        import ctypes
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return idle.value, kernel.value, user.value


# macOS: xnu osfmk/mach/host_info.h, "#define HOST_VM_INFO64 4" and HOST_VM_INFO64_COUNT = sizeof(vm_statistics64_data_t)
# / sizeof(integer_t). The structure is osfmk/mach/vm_statistics.h's struct vm_statistics64 (rev2), field for field;
# natural_t is 32 bits, and the 64-bit fields fall on 8-byte boundaries without padding, as aligned(8) asks.
HOST_VM_INFO64 = 4


class VmStatistics64(ctypes.Structure):
    _fields_ = [("free_count", ctypes.c_uint32), ("active_count", ctypes.c_uint32),
                ("inactive_count", ctypes.c_uint32), ("wire_count", ctypes.c_uint32),
                ("zero_fill_count", ctypes.c_uint64), ("reactivations", ctypes.c_uint64),
                ("pageins", ctypes.c_uint64), ("pageouts", ctypes.c_uint64), ("faults", ctypes.c_uint64),
                ("cow_faults", ctypes.c_uint64), ("lookups", ctypes.c_uint64), ("hits", ctypes.c_uint64),
                ("purges", ctypes.c_uint64), ("purgeable_count", ctypes.c_uint32),
                ("speculative_count", ctypes.c_uint32),
                ("decompressions", ctypes.c_uint64), ("compressions", ctypes.c_uint64),
                ("swapins", ctypes.c_uint64), ("swapouts", ctypes.c_uint64),
                ("compressor_page_count", ctypes.c_uint32), ("throttled_count", ctypes.c_uint32),
                ("external_page_count", ctypes.c_uint32), ("internal_page_count", ctypes.c_uint32),
                ("total_uncompressed_pages_in_compressor", ctypes.c_uint64), ("swapped_count", ctypes.c_uint64)]


HOST_VM_INFO64_COUNT = ctypes.sizeof(VmStatistics64) // ctypes.sizeof(ctypes.c_int32)
_NEEDED = (VmStatistics64.inactive_count.offset + 4) // 4      # the fields read below, counted in integer_t


def _libsystem():
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    lib.mach_host_self.restype = ctypes.c_uint32
    lib.mach_host_self.argtypes = []
    lib.host_page_size.restype = ctypes.c_int
    lib.host_page_size.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_size_t)]
    lib.host_statistics64.restype = ctypes.c_int
    lib.host_statistics64.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.POINTER(ctypes.c_int32),
                                      ctypes.POINTER(ctypes.c_uint32)]
    return lib


class MacApi:
    """macOS memory counts from libSystem's Mach calls, as vm_stat reads them (system_cmds vm_stat.c), without running
    vm_stat. memory() -> (page size in bytes, free pages, inactive pages), or None when a call fails (not macOS too).

    The page size is host_page_size(), which libSystem answers with vm_kernel_page_size (xnu libsyscall/mach/
    mach_init.c), the unit vm_stat counts in. The host port is asked for once (mach_host_self), as vm_stat does.
    host_statistics64(host, HOST_VM_INFO64, ...) fills the structure (osfmk/mach/mach_host.defs: count in and out).
    The library is loaded on the first read, and is handed in for tests (rule 2)."""

    def __init__(self, lib=None, load=_libsystem):
        self.lib, self.load, self.host = lib, load, None

    def memory(self):
        try:
            if self.lib is None:
                self.lib = self.load()
            if self.host is None:
                self.host = self.lib.mach_host_self()
            page = ctypes.c_size_t(0)
            if self.lib.host_page_size(self.host, ctypes.pointer(page)) != 0 or not page.value:
                return None
            st = VmStatistics64()
            count = ctypes.c_uint32(HOST_VM_INFO64_COUNT)
            kr = self.lib.host_statistics64(self.host, HOST_VM_INFO64,
                                            ctypes.cast(ctypes.pointer(st), ctypes.POINTER(ctypes.c_int32)),
                                            ctypes.pointer(count))
        except (OSError, AttributeError):
            return None
        if kr != 0 or count.value < _NEEDED:
            return None
        return int(page.value), int(st.free_count), int(st.inactive_count)


class Sampler:
    """One per server. read() -> {"memory", "cpu", "gpus", "looked"}. It keeps the last processor sample (under a lock:
    the page's polls may overlap), so each read gives the use since the read before.

    fresh: seconds a reading is handed out again instead of reading anew (0: every call reads). The setup server sets
    it, because Home and the Guard page each poll every 5 seconds and a reading may run nvidia-smi (macOS: sysctl);
    within the window every page gets a copy of the same reading."""

    def __init__(self, system=None, read_text=None, run=None, which=None, win=None, mac=None, fresh=0.0, clock=None):
        self.system = system or platform.system()
        self.read_text = read_text or _read_text
        self.run = run or hardware.run_cmd
        self.which = which or shutil.which
        self.win = win or WinApi()
        self.mac = mac or MacApi()
        self.loadavg = getattr(os, "getloadavg", None)
        self.cores = os.cpu_count() or 1
        self.lock = threading.Lock()
        self.last_cpu = None
        self.fresh, self.clock = fresh, clock or time.monotonic
        self.last = None                                    # (when, reading) of the newest reading

    def read(self) -> dict:
        looked = []
        with self.lock:
            now = self.clock()
            if self.fresh > 0 and self.last and now - self.last[0] < self.fresh:
                return _copy(self.last[1])
            out = {"memory": self._memory(looked), "cpu": self._cpu(looked), "gpus": self._gpus(looked), "looked": looked}
            self.last = (now, out)
            return _copy(out)

    def _memory(self, looked: list):
        if self.system == "Windows":
            got = self.win.memory()
            if not got:
                looked.append("Windows did not say how much memory is in use (GlobalMemoryStatusEx failed).")
                return None
            total, avail = got
            return {"total_mb": total // 1048576, "used_mb": (total - avail) // 1048576}
        if self.system == "Darwin":
            out = self.run(["sysctl", "-n", "hw.memsize"]).strip()
            if not out.isdigit():
                looked.append("macOS did not say how much memory there is (sysctl hw.memsize).")
                return None
            total = int(out)
            got = self.mac.memory()
            if not got:
                looked.append("macOS did not say how much memory is in use (host_statistics64 failed).")
                return {"total_mb": total // 1048576, "used_mb": None}
            # In use = total less what can be had at once: free pages (which include the speculative ones, says
            # vm_statistics.h) and inactive pages, the pages macOS takes back first. psutil counts available memory
            # the same way (psutil/arch/osx/mem.c: available = inactive + free). Like Linux's MemAvailable, file
            # cache that can be dropped is not counted as in use.
            page, free, inactive = got
            used = max(0, total - (free + inactive) * page)
            return {"total_mb": total // 1048576, "used_mb": used // 1048576}
        text = self.read_text("/proc/meminfo")
        fields = {}
        for line in (text or "").splitlines():
            name, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                fields[name.strip()] = int(parts[0])
        if "MemTotal" not in fields or "MemAvailable" not in fields:
            looked.append("/proc/meminfo could not be read, or has no MemTotal and MemAvailable.")
            return None
        return {"total_mb": fields["MemTotal"] // 1024, "used_mb": (fields["MemTotal"] - fields["MemAvailable"]) // 1024}

    def _cpu(self, looked: list):
        if self.system == "Darwin":
            if not self.loadavg:
                looked.append("macOS: the load average could not be read.")
                return None
            return {"load": round(self.loadavg()[0] / self.cores, 2)}
        sample = self._cpu_sample()
        if sample is None:
            looked.append("The processor's use could not be read ("
                          + ("GetSystemTimes failed" if self.system == "Windows" else "/proc/stat") + ").")
            return None
        last, self.last_cpu = self.last_cpu, sample
        if last is None:
            looked.append("The processor's use is the change between two reads: this was the first.")
            return {"percent": None}
        total, idle = sample[0] - last[0], sample[1] - last[1]
        return {"percent": round(100 * (total - idle) / total) if total > 0 else 0}

    def _cpu_sample(self):
        """(total, idle) time counters, or None."""
        if self.system == "Windows":
            got = self.win.times()
            if not got:
                return None
            idle, kernel, user = got
            return kernel + user, idle
        first = (self.read_text("/proc/stat") or "").partition("\n")[0].split()
        if len(first) < 5 or first[0] != "cpu" or not all(x.isdigit() for x in first[1:]):
            return None
        values = [int(x) for x in first[1:9]]          # user nice system idle iowait irq softirq steal
        return sum(values), values[3] + values[4]

    def _gpus(self, looked: list) -> list:
        if not self.which("nvidia-smi"):
            looked.append("nvidia-smi was not found on the PATH: no graphics card figures (cards from other makers are "
                          "not read).")
            return []
        out = []
        for line in self.run(GPU_QUERY).splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) != 4 or not all(p.isdigit() for p in parts[1:]):
                if line.strip():
                    looked.append("nvidia-smi: could not read the line " + repr(line.strip()[:80]) + ".")
                continue
            out.append({"name": parts[0], "percent": int(parts[1]), "used_mb": int(parts[2]), "total_mb": int(parts[3])})
        return out
