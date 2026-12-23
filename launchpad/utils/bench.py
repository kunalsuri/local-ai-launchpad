"""local-ai-launchpad: the speed test, the speed estimates and the hardware-change notes.

Domain layer: the standard library, hardware, hf_discover, state and term only. The setup wizard (model_setup.py), the
radar command (hf_radar.py) and the barometer (barometer.py) all use these, so none of them has to import the wizard for them.
The one program this file runs is llama-bench, with a fixed argument list (run_bench). It contacts nothing on the network.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

import hf_discover
import state
from hardware import Hw, find_llama_server, gb, same_hardware
from term import Style, install_llama_line, say

ROOT = Path(__file__).resolve().parents[2]   # the repository (models, bin, state), not launchpad/


# --- Hardware: what was saved last, and what changed ---------------------------------------
def save_hw(hw: Hw) -> None:
    state.update({
        "hw_ram_mb": hw.ram_mb,
        "hw_vram_mb": hw.vram_mb,
        "hw_kind": hw.gpu_kind,
        "hw_usable": int(hw.gpu_usable),
        "hw_cores": hw.cores,
        "hw_sig": hw.sig(),
    })


def _as_int(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        return 0


def _hardware_notes(old: dict, hw: Hw) -> list:
    """Plain-words notes for each part of the hardware that differs from the saved values (text from the state file)."""
    notes = []
    if gb(_as_int(old["hw_ram_mb"])) != gb(hw.ram_mb):            # whole GB: the OS reads RAM a few MB differently
        notes.append(f"Memory {gb(_as_int(old['hw_ram_mb']))} GB -> {gb(hw.ram_mb)} GB")
    if _as_int(old["hw_cores"]) != hw.cores:
        notes.append(f"CPU cores {_as_int(old['hw_cores'])} -> {hw.cores}")
    was_usable = old["hw_usable"] == "1"
    if was_usable and not hw.gpu_usable:
        notes.append("Graphics card no longer usable")
    elif hw.gpu_usable and not was_usable:
        notes.append("Graphics card now usable")
    elif old["hw_kind"] != hw.gpu_kind:
        notes.append("Graphics card changed")
    if gb(_as_int(old["hw_vram_mb"])) != gb(hw.vram_mb):
        notes.append(f"Graphics memory {gb(_as_int(old['hw_vram_mb']))} GB -> {gb(hw.vram_mb)} GB")
    return notes


def hardware_change(hw: Hw) -> str:
    """What changed since the hardware saved last, in plain words ("" when nothing did, or nothing was saved yet).
    Saves the new hardware. A change clears the speed measured on the old machine. Nothing here touches the network."""
    old_sig = state.get("hw_sig")
    if not old_sig or same_hardware(old_sig, hw.sig()):
        save_hw(hw)
        return ""
    keys = ("hw_ram_mb", "hw_vram_mb", "hw_kind", "hw_usable", "hw_cores")
    old = {k: state.get(k) for k in keys}
    save_hw(hw)
    if not all(old.values()):
        state.set("eff_bw", "")
        return "The saved hardware details were missing"
    notes = _hardware_notes(old, hw)
    if notes:                                   # nothing to say (a few MB of RAM read differently) is no change
        state.set("eff_bw", "")
    return ", ".join(notes)


# --- Speed estimates (this machine's table, from the state file when a speed was measured here) ----
def est_tps(size_bytes: int, mode: str, hw: Hw) -> int:
    """Estimated tokens/s. Generation is memory-bandwidth bound, so speed ~ bandwidth / model size.
    A speed measured on this machine replaces the default bandwidth."""
    size_mb = max(size_bytes // 1048576, 1)
    eff = state.get_int("eff_bw")
    if eff > 0 and mode == (state.get("eff_mode") or "cpu"):
        return eff // size_mb
    return default_tps(size_bytes, mode, hw)


def tps_fn(hw: Hw):
    """This machine's speed table as the function the shared engine takes: tps_fn(hw)(size_bytes, mode) -> tokens/s."""
    return lambda size_bytes, mode: est_tps(size_bytes, mode, hw)


# Memory bandwidth of Apple chips in GB/s, by the chip's name without "Apple ". Read on Apple's pages on 2026-12-23;
# where Apple gives several numbers for one chip name (by GPU cores or memory size), the lowest is used.
# The pages are https://support.apple.com/en-us/<id> with the id beside each entry, except where a full address is given.
# The plain M1 is not here: Apple's pages state no number for it, so it keeps the value for an unknown chip.
APPLE_GBS = {
    "M1 Pro": 200, "M1 Max": 400,                  # 111901
    "M1 Ultra": 800,                               # 111900
    "M2": 100,                                     # 111869
    "M2 Pro": 200, "M2 Max": 400,                  # 111838
    "M2 Ultra": 800,                               # 111835
    "M3": 100,                                     # 117735
    "M3 Pro": 150, "M3 Max": 300,                  # 117736 (M3 Max: 400 with the 40-core GPU)
    "M3 Ultra": 819,                               # 122211
    "M4": 120,                                     # 121552
    "M4 Pro": 273, "M4 Max": 410,                  # 121553 (M4 Max: 546 with the 40-core GPU)
    "M5": 153,                                     # 125405
    "M5 Pro": 307, "M5 Max": 460,                  # 126318 (M5 Max: 614 with the 40-core GPU)
    "M5 Ultra": 1200,                              # 128107 ("1.2TB/s")
    "M6": 153,                                     # 148300 (170 with 24 GB or 32 GB of memory)
    "A18 Pro": 60,                                 # https://www.apple.com/macbook-neo/specs/
}
UNKNOWN_APPLE_GBS = 100


def apple_gbs(chip: str) -> int:
    """The bandwidth for this chip name. Only the whole name matches ("M4 Max" is not "M4")."""
    return APPLE_GBS.get(" ".join(chip.split()).removeprefix("Apple "), UNKNOWN_APPLE_GBS)


def default_tps(size_bytes: int, mode: str, hw: Hw) -> int:
    """What this kind of computer usually manages (typical memory bandwidth / model size), ignoring any speed
    measured here before."""
    gpu_bw10 = apple_gbs(hw.chip) * 10 if hw.gpu_kind == "apple" else 2500
    bw10 = {"gpu": gpu_bw10, "cpu": 150, "tight": 50}.get(mode, 150)
    return bw10 * 102 // max(size_bytes // 1048576, 1)


def diagnose_speed(measured: int, size: int, hw: Hw) -> list:
    """Why a speed test was slow, from facts this computer can check -> [{code, text, fix}]. Empty when the
    speed is smooth (15+ tokens/s) or as fast as this kind of computer usually is."""
    if measured >= 15:
        return []
    notes, mode = [], hf_discover.fit(size, hw)
    need_mb = hf_discover.assess(size, hw, lambda s, m: 1)["need_mb"]
    other = getattr(hw, "other_gpu", "")
    if (hw.gpu_kind in ("nvidia", "gpu") and not hw.gpu_usable) or (other and not getattr(hw, "other_gpu_usable", False)):
        notes.append({"code": "gpu_unused",
                      "text": f"The llama.cpp on this computer cannot use your graphics card ({hw.gpu_name or other}), "
                              "so the model runs on the processor.",
                      "fix": "Get llama.cpp on the setup page offers a build that uses it where it can install one here, or shows the steps; then run the speed test again."})
    elif hw.gpu_kind in ("nvidia", "gpu") and hw.gpu_usable and mode != "gpu":
        notes.append({"code": "not_on_gpu",
                      "text": f"The model needs about {gb(need_mb)} GB but your graphics card has {gb(hw.vram_mb)} GB, so it "
                              "runs on the processor, which is much slower.",
                      "fix": "A smaller model, or a smaller quantization of this one (Q4_K_M or below), would fit the card."})
    if mode in ("tight", "no"):
        notes.append({"code": "tight",
                      "text": f"The model takes most of this computer's memory ({gb(hw.ram_mb)} GB), so the system may be "
                              "moving memory to disk while it runs.",
                      "fix": "Close other programs, or pick a smaller model."})
    if not notes:
        expected = default_tps(size, mode if mode in ("gpu", "cpu") else "cpu", hw)
        if measured * 2 < expected:
            notes.append({"code": "below_estimate",
                          "text": f"It ran at {measured} tokens/s; computers like this one usually manage about {expected}.",
                          "fix": "Other programs may be busy, or a power-saving mode may be slowing the computer down. "
                                 "Close them and run the speed test again."})
    return notes


def verdict(tps: int) -> str:
    return "smooth" if tps >= 15 else "usable" if tps >= 5 else "slow"


def verdict_label(v: str) -> str:
    S = Style
    return {"smooth": f"{S.GREEN}✔ smooth{S.R}", "usable": f"{S.YELLOW}● usable{S.R}",
            "tight": f"{S.YELLOW}▲ tight fit{S.R}"}.get(v, f"{S.RED}✖ slow{S.R}")


# --- Speed test (llama-bench) ----------------------------------------------------------------
BENCH_ARGS = ("-p", "32", "-n", "24", "-r", "1", "-o", "csv")


def find_bench() -> str:
    srv = find_llama_server()
    cands = [os.environ.get("LLAMA_BENCH", ""),
             str(Path(srv).parent / ("llama-bench.exe" if srv.endswith(".exe") else "llama-bench")) if srv else "",
             shutil.which("llama-bench") or "",
             str(ROOT / "bin" / "llama-bench"), str(ROOT / "bin" / "llama-bench.exe")]
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return ""


def _measurement(path: Path, hw: Hw) -> tuple[str, str] | None:
    """One state key per model path, valid for the same file, machine, runner and test settings."""
    try:
        path = path.resolve(strict=True)
        model = path.stat()
        executable = find_bench()
        if not executable:
            return None
        binary = Path(executable).resolve(strict=True)
        runner = binary.stat()
    except OSError:
        return None
    key = "bench_model_" + hashlib.sha256(os.fsencode(path)).hexdigest()
    files = [(f.st_dev, f.st_ino, f.st_size, f.st_mtime_ns, f.st_ctime_ns) for f in (model, runner)]
    machine = (hw.sig(), hw.gpu_name, platform.system(), platform.machine(), platform.processor(), platform.node())
    signature = json.dumps((files, str(Path(executable).absolute()), str(binary), machine, BENCH_ARGS))
    return key, hashlib.sha256(signature.encode()).hexdigest()


def measured_speed(path: Path, hw: Hw) -> int | None:
    """Generation tokens/s from the short local llama-bench test, when its inputs still match."""
    match = _measurement(path, hw)
    if match is None:
        return None
    key, signature = match
    saved, _, count = state.get(key).partition(" ")
    speed = _as_int(count)
    return speed if saved == signature and speed > 0 else None


def parse_bench_csv(text: str):
    """llama-bench CSV -> generation speed in tokens/s (rounded), or None if there is no generation row."""
    speed = None
    for row in csv.DictReader(io.StringIO(text)):
        try:
            if int(row.get("n_gen") or 0) > 0:
                speed = int(float(row["avg_ts"]) + 0.5)
        except (ValueError, OverflowError, KeyError):
            continue
    return speed


def run_bench(model: Path):
    """Returns tokens/s, None if the model did not load, or raises FileNotFoundError without llama-bench."""
    bench = find_bench()
    if not bench:
        raise FileNotFoundError("llama-bench")
    env = dict(os.environ)
    libdir = str(Path(bench).parent)
    for var in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        env[var] = libdir + (os.pathsep + env[var] if env.get(var) else "")
    try:
        done = subprocess.run([bench, "-m", str(model), *BENCH_ARGS],
                              capture_output=True, text=True, timeout=300, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_bench_csv(done.stdout) if done.returncode == 0 else None


def check_model_speed(path: Path, size: int, hw: Hw) -> int:
    S = Style
    say(f"{S.ORANGE}●{S.R} Testing speed (about 10 seconds)...")
    # A split model needs every shard's identity. Catalog recommendations currently use single files only.
    try:
        match = _measurement(path, hw) if path.stat().st_size == size else None
    except OSError:
        match = None
    try:
        tps = run_bench(path)
    except FileNotFoundError:
        say(f"{S.YELLOW}llama-bench not found, skipping the speed test.{S.R} {install_llama_line()} "
            "After that, run: model-setup --test")
        return 2
    if tps is None:
        if match:
            state.set(match[0], "")
        say(f"{S.RED}The model did not load or the test failed.{S.R} The model may be too big for this machine.")
        return 1
    v = verdict(tps)
    notes = diagnose_speed(tps, size, hw)
    result = {
        "measured_tps": tps,
        "eff_bw": tps * max(size // 1048576, 1),
        "eff_mode": hf_discover.fit(size, hw),
        "speed_notes": json.dumps(notes),
    }
    if match and match == _measurement(path, hw):
        result[match[0]] = f"{match[1]} {tps}"
    state.update(result)
    say(f"{S.GREEN}✔{S.R} Generation speed: {S.B}{tps} t/s{S.R}  {verdict_label(v)}")
    say({"smooth": "  Smooth for chat. You could try a bigger model with --check-updates.",
         "usable": "  Usable. Replies take a moment; a smaller model would feel snappier."}.get(
        v, "  Slow on this machine. Run model-setup again and pick a smaller model."))
    for n in notes:
        say(f"  {S.YELLOW}▲{S.R} {n['text']} {S.D}{n['fix']}{S.R}")
    return 0


def record_installed(name: str, repo: str, size: int) -> None:
    state.update({
        "installed": name,
        "installed_repo": repo,
        "installed_size_mb": size // 1048576,
    })
