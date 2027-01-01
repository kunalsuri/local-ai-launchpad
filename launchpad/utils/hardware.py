#!/usr/bin/env python3
"""local-ai-launchpad: hardware detection.

Reads this machine's RAM, CPU and GPU (and whether your llama.cpp build can use the GPU).
Used by model_setup.py, and by launchpad/scripts/dev-setup.ps1 to write a report file.

Python standard library only. Read-only: it runs nvidia-smi / sysctl / llama-server --list-devices,
reads the OS memory counters, and (when asked) writes one file: <project>/config/.hardware.env.
It records no host name, user name, serial numbers or IP addresses.

Usage:
  hardware.py                 write <project>/config/.hardware.env and print a one-line summary
  hardware.py --out FILE      write the report somewhere else
  hardware.py --print         print the report instead of writing it

Settings (optional environment variables):
  LP_RAM_MB, LP_VRAM_MB   override detected memory (if detection is wrong)
  LP_GPU_USABLE           1/0 = force "the llama.cpp build can use the GPU"
  LLAMA_SERVER            path to llama-server (default: auto-detected)
  WHISPER_SERVER          path to whisper.cpp's whisper-server (default: auto-detected)
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/
REPORT_NAME = ".hardware.env"


class Hw:
    def __init__(self, ram_mb=0, cores=1, gpu_kind="none", gpu_name="", vram_mb=0, gpu_usable=False):
        self.ram_mb, self.cores = ram_mb, cores
        self.gpu_kind, self.gpu_name = gpu_kind, gpu_name        # none | nvidia | apple | gpu
        self.vram_mb, self.gpu_usable = vram_mb, gpu_usable
        self.cuda_version = ""          # newest CUDA the NVIDIA driver runs ("12.4"); not part of sig() or the state
        self.chip = ""                  # Apple chip name ("Apple M2 Pro") for the speed table; not in sig() or the state
        # A non-NVIDIA GPU that llama.cpp's Vulkan build can use (AMD, Intel Arc). It only decides which llama.cpp
        # build to install; recommendations and the saved state ignore it, so they stay as they were.
        self.other_gpu, self.other_gpu_usable = "", False
        self.gpu_looked = []            # where the other-GPU search looked, hits and misses (rule 5)

    def sig(self) -> str:
        return f"{self.ram_mb}-{self.vram_mb}-{self.gpu_kind}-{int(self.gpu_usable)}-{self.cores}"


def gb(mb: int) -> int:
    """Whole gigabytes for a size in MB (rounded, so 15.9 GB of RAM reads as 16)."""
    return (mb + 512) // 1024


def same_hardware(sig_a: str, sig_b: str) -> bool:
    """True when two Hw.sig() values are the same machine. RAM and graphics memory count in whole GB (the OS reads
    them a few MB differently from one run to the next); the other fields must match exactly. Text that is not a
    signature is only the same as itself."""
    if sig_a == sig_b:
        return True
    a, b = str(sig_a).split("-"), str(sig_b).split("-")
    if len(a) != 5 or len(b) != 5:
        return False
    try:
        return (gb(int(a[0])) == gb(int(b[0])) and gb(int(a[1])) == gb(int(b[1])) and a[2:] == b[2:])
    except ValueError:
        return False


def write_atomic(path, text: str, mode: int | None = None) -> None:
    """Write text to path through a temporary file beside it, then rename it over the target: a reader sees the old
    file or the new one, never half of one. On Windows the rename can fail while another program has the file open, so it
    is retried with a short, growing wait (under a second in all); if the write fails the temporary file is removed and
    the old file stays. `mode` (for a secret) is the file's permissions from its creation, the temporary file's too."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")   # one per thread
    try:
        if mode is not None:
            tmp.touch(mode=mode)                                    # private before the text is in it
            tmp.chmod(mode)                                         # a file left by a crash keeps its old mode
        tmp.write_text(text, encoding="utf-8")
        for i in range(20):
            try:
                os.replace(tmp, path)
                return
            except OSError:
                time.sleep(min(0.001 * 2 ** i, 0.05))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def run_cmd(args: list, timeout: int = 20) -> str:
    """Run a program (never through a shell) and return its stdout, or '' on any failure."""
    try:
        # errors="replace": tools such as netstat print bytes the console code page cannot decode; a strict decode
        # crashes subprocess's reader thread and leaves stdout None.
        done = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
        return (done.stdout or "") + (done.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return ""


def find_llama_server() -> str:
    cands = [os.environ.get("LLAMA_SERVER", ""), shutil.which("llama-server") or "",
             str(ROOT / "bin" / "llama-server"), str(ROOT / "bin" / "llama-server.exe"),
             str(Path.home() / "llama.cpp" / "build" / "bin" / "llama-server")]
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return ""


def whisper_server_candidates() -> list:
    """Where whisper-server is looked for, in order -> [(where, path)]. A place with nothing to try has path "".
    The setup page shows these when none is found (rule 5)."""
    exe = "whisper-server.exe" if platform.system() == "Windows" else "whisper-server"
    return [("the WHISPER_SERVER setting", os.environ.get("WHISPER_SERVER", "")),
            ("the PATH", shutil.which("whisper-server") or ""),
            ("the project's bin/whisper folder", str(ROOT / "bin" / "whisper" / exe))]


def whisper_program(path: str) -> bool:
    """Windows reports execute access even for ordinary data files."""
    if not path or (platform.system() == "Windows" and not path.lower().endswith((".exe", ".com", ".cmd", ".bat"))):
        return False
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find_whisper_server() -> str:
    """The first of whisper_server_candidates() that is a file and executable, else ""."""
    for _where, c in whisper_server_candidates():
        if whisper_program(c):
            return c
    return ""


def gpu_usable() -> bool:
    """Does the installed llama.cpp build offer a GPU backend?"""
    srv = find_llama_server()
    if not srv:
        return False
    return bool(re.search(r"CUDA|Vulkan|ROCm|HIP|SYCL|Metal", run_cmd([srv, "--list-devices"]), re.I))


def read_ram_mb() -> int:
    system = platform.system()
    try:
        if system == "Linux":
            path = os.environ.get("MEMINFO_FILE", "/proc/meminfo")
            for line in Path(path).read_text().splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024
        elif system == "Darwin":
            return int(run_cmd(["sysctl", "-n", "hw.memsize"]).strip()) // 1048576
        elif system == "Windows":
            import ctypes

            class MemStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("totpage", ctypes.c_ulonglong), ("availpage", ctypes.c_ulonglong),
                            ("totvirt", ctypes.c_ulonglong), ("availvirt", ctypes.c_ulonglong),
                            ("ext", ctypes.c_ulonglong)]
            st = MemStatus()
            st.length = ctypes.sizeof(MemStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.total) // 1048576
    except (OSError, ValueError, IndexError):
        pass
    return 0


def read_cpu_name() -> str:
    """Marketing name of the CPU, e.g. 'AMD Ryzen 7 5800X'. Empty if unknown."""
    system = platform.system()
    try:
        if system == "Windows":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return " ".join(str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).split())
        if system == "Linux":
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.lower().startswith(("model name", "hardware")):
                    return " ".join(line.partition(":")[2].split())
        if system == "Darwin":
            return run_cmd(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
    except (OSError, ValueError, ImportError):
        pass
    return platform.processor()


DRM_DIR = Path("/sys/class/drm")       # Linux: one card*/device/vendor file per display device
PCI_AMD, PCI_INTEL = "0x1002", "0x8086"
INTEL_IGPU = ("Integrated Intel graphics usually run models no faster than the processor, so the CPU build is used. "
              "An Intel Arc card is recognised by name on Windows.")
DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"   # display adapters


def pick_other_gpu(names: list) -> tuple:
    """Display adapter names (Windows) -> (the one llama.cpp's Vulkan build is worth using on, or "", why)."""
    for n in names:
        if re.search(r"\b(AMD|Radeon)\b", n, re.I):
            return n, f"found {n}"
    for n in names:
        if re.search(r"\bIntel\b", n, re.I) and re.search(r"\bArc\b", n, re.I):
            return n, f"found {n}"
    if any(re.search(r"\bIntel\b", n, re.I) for n in names):
        return "", INTEL_IGPU
    return "", "no AMD or Intel Arc display adapter among: " + (", ".join(names) or "none listed")


def windows_display_adapters() -> list:
    """Names of the display adapters Windows knows (DriverDesc under the display class key). [] elsewhere."""
    try:
        import winreg
    except ImportError:
        return []
    names = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS) as cls:
            for i in range(winreg.QueryInfoKey(cls)[0]):
                sub = winreg.EnumKey(cls, i)
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(cls, sub) as key:
                        names.append(" ".join(str(winreg.QueryValueEx(key, "DriverDesc")[0]).split()))
                except OSError:
                    continue
    except OSError:
        pass
    return names


def find_other_gpu(hw: Hw) -> None:
    """No NVIDIA GPU: is there an AMD or Intel Arc one for the Vulkan build? Sets hw.other_gpu, logs every look."""
    if platform.system() == "Windows":
        name, why = pick_other_gpu(windows_display_adapters())
        hw.gpu_looked.append(f"Windows display adapters: {why}")
    elif platform.system() == "Linux":
        name, why, vendors = "", "", {}
        for vendor in sorted(DRM_DIR.glob("card*/device/vendor")):
            try:
                vendors[vendor.parent.parent.name] = vendor.read_text().strip().lower()
            except OSError:
                continue
        amd = [card for card, v in vendors.items() if v == PCI_AMD]
        if amd:
            name, why = "AMD graphics", f"AMD display device ({PCI_AMD}) at {DRM_DIR / amd[0]}"
        elif PCI_INTEL in vendors.values():
            why = INTEL_IGPU
        else:
            why = f"no AMD or Intel display device in {DRM_DIR}" + (f" (vendors: {', '.join(sorted(set(vendors.values())))})"
                                                                      if vendors else "")
        hw.gpu_looked.append(why)
    else:
        return
    if name:
        hw.other_gpu, hw.other_gpu_usable = name, gpu_usable()


def detect_hw() -> Hw:
    hw = Hw(ram_mb=read_ram_mb(), cores=os.cpu_count() or 1)
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        hw.gpu_kind, hw.gpu_name, hw.gpu_usable = "apple", "Apple Silicon (unified memory)", True
        name = read_cpu_name()
        hw.chip = name if name.startswith("Apple ") else ""     # a failed sysctl can answer with its error text
    else:
        out = run_cmd(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
        line = out.strip().splitlines()[0] if out.strip() else ""
        name, _, vram = line.rpartition(", ")
        if name and vram.strip().isdigit() and int(vram) > 0:
            hw.gpu_kind, hw.gpu_name, hw.vram_mb = "nvidia", name, int(vram)
            m = re.search(r"CUDA Version:\s*(\d+\.\d+)", run_cmd(["nvidia-smi"]))     # in the plain banner only
            hw.cuda_version = m.group(1) if m else ""
            forced = os.environ.get("LP_GPU_USABLE")
            hw.gpu_usable = (forced == "1") if forced is not None else gpu_usable()
        else:
            find_other_gpu(hw)
    if os.environ.get("LP_RAM_MB", "").isdigit():
        hw.ram_mb = int(os.environ["LP_RAM_MB"])
    if os.environ.get("LP_VRAM_MB", "").isdigit():
        hw.vram_mb = int(os.environ["LP_VRAM_MB"])
        if hw.gpu_kind == "none":
            hw.gpu_kind, hw.gpu_name, hw.gpu_usable = "gpu", "GPU (set by you)", True
    return hw


# --- Report file -------------------------------------------------------------------------------
def report_items(hw: Hw) -> list:
    """(KEY, value) pairs for the report. Hardware facts only: no host name, user name or addresses."""
    server = find_llama_server()
    mode = "gpu" if hw.gpu_usable else "cpu"
    return [
        ("HW_GENERATED_AT", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")),
        ("HW_OS", f"{platform.system()} {platform.release()}"),
        ("HW_ARCH", platform.machine()),
        ("HW_CPU_NAME", read_cpu_name()),
        ("HW_CPU_THREADS", hw.cores),
        ("HW_RAM_MB", hw.ram_mb),
        ("HW_GPU_KIND", hw.gpu_kind),
        ("HW_GPU_NAME", hw.gpu_name),
        ("HW_VRAM_MB", hw.vram_mb),
        ("HW_GPU_USABLE_BY_LLAMACPP", str(hw.gpu_usable).lower()),
        ("HW_LLAMA_SERVER", server),
        ("HW_RECOMMENDED_MODE", mode),
        ("HW_SIGNATURE", hw.sig()),
    ]


def render_report(hw: Hw) -> str:
    lines = ["# Generated by utils/hardware.py (launchpad\\scripts\\dev-setup.ps1 runs it) - do not edit, do not commit."]
    for key, value in report_items(hw):
        text = str(value).replace("\r", " ").replace("\n", " ").replace('"', '\\"')
        lines.append(f'{key}="{text}"')
    return "\n".join(lines) + "\n"


def write_report(path: Path, hw: Hw) -> None:
    write_atomic(path, render_report(hw))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Detect RAM, CPU and GPU and write a report file.")
    ap.add_argument("--out", type=Path, default=ROOT / "config" / REPORT_NAME, help=f"report file (default: <project>/config/{REPORT_NAME})")
    ap.add_argument("--print", action="store_true", dest="show", help="print the report instead of writing it")
    args = ap.parse_args(argv)
    hw = detect_hw()
    if args.show:
        sys.stdout.write(render_report(hw))
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_report(args.out, hw)
    gpu = f"{hw.gpu_name}, {hw.vram_mb // 1024} GB" if hw.gpu_kind in ("nvidia", "gpu") else hw.gpu_name or "no GPU"
    print(f"{gb(hw.ram_mb)} GB RAM, {hw.cores} threads, {gpu} -> {args.out}")
    return 0 if hw.ram_mb else 1


if __name__ == "__main__":
    from term import require_python

    require_python()
    sys.exit(main())
