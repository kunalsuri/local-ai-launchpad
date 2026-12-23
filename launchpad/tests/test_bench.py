"""Tests for utils/bench.py: the speed test (llama-bench), the speed estimates and the hardware-change notes.

Standard library only: python3 -m unittest discover -s tests -v. llama-bench is never started: run_bench is faked at
the one place where check_model_speed looks it up (bench.py). Base (test_model_setup.py) gives fresh temp dirs, a fixed
date and a fake Hugging Face.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import bench  # noqa: E402
import hardware as hwmod  # noqa: E402
import model_setup as ms  # noqa: E402
import state  # noqa: E402
import term  # noqa: E402
import test_model_setup as tms  # noqa: E402

GB = 1073741824


class TestHardwareChange(tms.Base):
    """hardware_change(hw): what changed since the saved hardware, in plain words, and it saves the new hardware."""

    def saved(self, hw):
        bench.save_hw(hw)

    def test_nothing_saved_yet_says_nothing_and_saves_the_hardware(self):
        hw = hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none")
        self.assertEqual(bench.hardware_change(hw), "")
        self.assertEqual(state.get("hw_sig"), hw.sig())

    def test_same_hardware_says_nothing_and_keeps_the_measured_speed(self):
        self.saved(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none"))
        state.set("eff_bw", 9999)
        self.assertEqual(bench.hardware_change(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none")), "")
        self.assertEqual(state.get("eff_bw"), "9999")

    def test_more_memory_is_described_and_the_measured_speed_is_cleared(self):
        self.saved(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none"))
        state.set("eff_bw", 9999)
        new = hwmod.Hw(ram_mb=32768, cores=8, gpu_kind="none")
        self.assertEqual(bench.hardware_change(new), "Memory 16 GB -> 32 GB")
        self.assertEqual(state.get("eff_bw"), "")
        self.assertEqual(state.get("hw_sig"), new.sig())
        self.assertEqual(bench.hardware_change(new), "", "the change is said once")

    def test_memory_that_reads_a_few_megabytes_differently_is_not_a_change(self):
        self.saved(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none"))
        state.set("eff_bw", 9999)
        new = hwmod.Hw(ram_mb=16300, cores=8, gpu_kind="none")       # same 16 GB, read a little differently
        self.assertEqual(bench.hardware_change(new), "", "never 'Memory 16 GB -> 16 GB'")
        self.assertEqual(state.get("eff_bw"), "9999", "the speed measured on this machine still holds")
        self.assertEqual(state.get("hw_sig"), new.sig())

    def test_a_graphics_card_that_stops_being_usable_is_said(self):
        self.saved(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=True))
        new = hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=False)
        self.assertEqual(bench.hardware_change(new), "Graphics card no longer usable")

    def test_a_graphics_card_that_becomes_usable_is_said(self):
        self.saved(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=False))
        new = hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=True)
        self.assertEqual(bench.hardware_change(new), "Graphics card now usable")

    def test_more_cores_and_more_graphics_memory_are_both_said(self):
        self.saved(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=8192, gpu_usable=True))
        new = hwmod.Hw(ram_mb=16384, cores=12, gpu_kind="nvidia", gpu_name="Test GPU", vram_mb=12288, gpu_usable=True)
        self.assertEqual(bench.hardware_change(new), "CPU cores 8 -> 12, Graphics memory 8 GB -> 12 GB")

    def test_a_card_of_another_kind_that_is_not_usable_is_said_as_changed(self):
        self.saved(hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none"))
        new = hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="gpu", gpu_name="Other", vram_mb=0, gpu_usable=False)
        self.assertEqual(bench.hardware_change(new), "Graphics card changed")

    def test_a_saved_signature_without_its_details_is_said_not_guessed(self):
        state.set("hw_sig", "x")
        new = hwmod.Hw(ram_mb=16384, cores=8, gpu_kind="none")
        self.assertEqual(bench.hardware_change(new), "The saved hardware details were missing")
        self.assertEqual(state.get("hw_sig"), new.sig())



class TestBenchRunner(tms.Base):
    """find_bench / run_bench with a fake llama-bench: where it is looked for and what is passed to it."""

    def make_exe(self, name="llama-bench"):
        exe = self.tmp / "bin" / name
        exe.parent.mkdir(exist_ok=True)
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        return exe

    def isolate(self):
        for target, value in (("find_llama_server", lambda: ""), ("ROOT", self.tmp / "no-project")):
            p = mock.patch.object(bench, target, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(bench.shutil, "which", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_find_bench_prefers_the_env_variable(self):
        self.isolate()
        exe = self.make_exe()
        with mock.patch.dict(os.environ, {"LLAMA_BENCH": str(exe)}):
            self.assertEqual(bench.find_bench(), str(exe))

    def test_find_bench_looks_next_to_llama_server(self):
        self.isolate()
        exe = self.make_exe()
        with mock.patch.object(bench, "find_llama_server", lambda: str(exe.parent / "llama-server")):
            self.assertEqual(bench.find_bench(), str(exe))

    def test_find_bench_missing_is_empty_string(self):
        self.isolate()
        with mock.patch.dict(os.environ, {"LLAMA_BENCH": str(self.tmp / "nope")}):
            self.assertEqual(bench.find_bench(), "")

    def test_run_bench_passes_fixed_arguments_and_library_path(self):
        exe = self.make_exe()
        csv_text = "n_prompt,n_gen,avg_ts\n32,0,500.0\n0,24,41.6\n"
        seen = {}

        def fake_run(args, **kw):
            seen.update(args=args, env=kw["env"], timeout=kw["timeout"])
            return mock.Mock(stdout=csv_text, returncode=0)
        with mock.patch.object(bench, "find_bench", lambda: str(exe)), mock.patch.object(bench.subprocess, "run", fake_run),                 mock.patch.dict(os.environ, {"LD_LIBRARY_PATH": "/old"}):
            self.assertEqual(bench.run_bench(Path("m.gguf")), 42)
        self.assertEqual(seen["args"], [str(exe), "-m", "m.gguf", "-p", "32", "-n", "24", "-r", "1", "-o", "csv"])
        self.assertEqual(seen["env"]["LD_LIBRARY_PATH"], str(exe.parent) + os.pathsep + "/old")
        self.assertEqual(seen["timeout"], 300)

    def test_run_bench_returns_none_when_the_program_cannot_run(self):
        exe = self.make_exe()
        for boom in (OSError("exec format error"), subprocess.TimeoutExpired("llama-bench", 300)):
            with mock.patch.object(bench, "find_bench", lambda: str(exe)),                     mock.patch.object(bench.subprocess, "run", side_effect=boom):
                self.assertIsNone(bench.run_bench(Path("m.gguf")), boom)

    def test_parse_bench_csv_ignores_junk_rows(self):
        self.assertIsNone(bench.parse_bench_csv(""))
        self.assertIsNone(bench.parse_bench_csv("n_gen,avg_ts\n0,12.0\n"))
        self.assertEqual(bench.parse_bench_csv("n_gen,avg_ts\nx,y\n24,7.4\n"), 7)


class TestBench(tms.Base):
    def test_run_bench_without_llama_bench(self):
        with mock.patch.object(bench, "find_bench", return_value=""), self.assertRaises(FileNotFoundError):
            bench.run_bench(Path("x.gguf"))

    def test_measured_speed_follows_the_file_hardware_and_benchmark_binary(self):
        model = self.tmp / "m.gguf"
        other = self.tmp / "other.gguf"
        binary = self.tmp / "llama-bench"
        for path in (model, other, binary):
            path.write_bytes(b"first")
        hw = self.hw(kind="nvidia", usable=True, vram=8192)
        with mock.patch.object(bench, "find_bench", return_value=str(binary)), \
                mock.patch.object(bench, "run_bench", return_value=42), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bench.check_model_speed(model, 5, hw), 0)
            self.assertEqual(bench.measured_speed(model, hw), 42)
            self.assertIsNone(bench.measured_speed(other, hw))
            other_hw = self.hw(kind="nvidia", usable=True, vram=8192)
            other_hw.gpu_name = "Different GPU"
            self.assertIsNone(bench.measured_speed(model, other_hw))
            self.assertIsNone(bench.measured_speed(model, self.hw()))
            binary.write_bytes(b"updated binary")
            self.assertIsNone(bench.measured_speed(model, hw))
            self.assertEqual(bench.check_model_speed(model, 5, hw), 0)
            model.write_bytes(b"other file, same path")
            self.assertIsNone(bench.measured_speed(model, hw))

    def test_model_speed_reporting(self):
        h = self.hw()
        size = 2489757856
        for tps, word in ((40, "smooth"), (12, "usable"), (3, "slow")):
            buf = io.StringIO()
            with mock.patch.object(bench, "run_bench", return_value=tps), contextlib.redirect_stdout(buf):
                self.assertEqual(bench.check_model_speed(Path("m.gguf"), size, h), 0)
            self.assertIn(word, buf.getvalue())
        self.assertEqual(state.get("measured_tps"), "3")
        self.assertEqual(state.get("eff_bw"), str(3 * 2374))
        buf = io.StringIO()
        with mock.patch.object(bench, "run_bench", return_value=None), contextlib.redirect_stdout(buf):
            self.assertEqual(bench.check_model_speed(Path("m.gguf"), size, h), 1)
        self.assertIn("did not load", buf.getvalue())
        with mock.patch.object(bench, "run_bench", side_effect=FileNotFoundError), contextlib.redirect_stdout(buf):
            self.assertEqual(bench.check_model_speed(Path("m.gguf"), size, h), 2)


class TestAppleChipSpeed(tms.Base):
    """An Apple chip's estimate follows its own memory bandwidth; anything not in the table stays at 100 GB/s."""
    GB = 1073741824
    BANDWIDTH = {
        "M1 Pro": 200, "M1 Max": 400, "M1 Ultra": 800,
        "M2": 100, "M2 Pro": 200, "M2 Max": 400, "M2 Ultra": 800,
        "M3": 100, "M3 Pro": 150, "M3 Max": 300, "M3 Ultra": 819,
        "M4": 120, "M4 Pro": 273, "M4 Max": 410,
        "M5": 153, "M5 Pro": 307, "M5 Max": 460, "M5 Ultra": 1200,
        "M6": 153, "A18 Pro": 60,
    }

    def apple(self, chip, ram=131072):
        h = self.hw(ram=ram, kind="apple", usable=True)
        h.chip = chip
        return h

    def gpu(self, hw, size=None):
        return bench.default_tps(size or self.GB, "gpu", hw)

    def expected(self, gbs, size=None):
        return gbs * 10 * 102 // ((size or self.GB) // 1048576)

    def test_every_chip_in_the_table_gets_its_own_bandwidth(self):
        for chip, gbs in self.BANDWIDTH.items():
            with self.subTest(chip=chip):
                self.assertEqual(self.gpu(self.apple("Apple " + chip)), self.expected(gbs))

    def test_the_whole_name_must_match(self):
        self.assertEqual(self.gpu(self.apple("  Apple   M4   Max ")), self.expected(410))
        self.assertEqual(self.gpu(self.apple("Apple M4")), self.expected(120))
        for chip in ("Apple M4 Max Turbo", "Apple M7 Max", "M4 Maximum"):
            with self.subTest(chip=chip):
                self.assertEqual(self.gpu(self.apple(chip)), self.expected(100))

    def test_an_unknown_or_missing_chip_keeps_the_old_value(self):
        for chip in ("", "Apple M1", "Apple M7", "Apple Silicon (unified memory)"):
            with self.subTest(chip=chip):
                self.assertEqual(self.gpu(self.apple(chip)), self.expected(100))

    def test_only_an_apple_gpu_run_uses_the_chip(self):
        for mode in ("cpu", "tight"):
            with self.subTest(mode=mode):
                self.assertEqual(bench.default_tps(self.GB, mode, self.apple("Apple M4 Max")),
                                 bench.default_tps(self.GB, mode, self.apple("")))
        card = self.hw(ram=65536, vram=24576, kind="nvidia", usable=True)
        card.chip = "Apple M4 Max"
        self.assertEqual(self.gpu(card), self.expected(250))

    def test_a_speed_measured_here_still_wins(self):
        state.update({"eff_bw": 2048, "eff_mode": "gpu"})
        self.assertEqual(bench.est_tps(self.GB, "gpu", self.apple("Apple M4 Max")), 2)

    def test_a_large_model_is_no_longer_hidden_as_too_slow(self):
        size = 50 * self.GB
        detail = {"gguf": {"architecture": "llama"}, "siblings": [{"rfilename": "big-Q4_K_M.gguf", "size": size}]}
        for chip, hidden in (("Apple M1", True), ("Apple M4 Max", False)):
            hw = self.apple(chip)
            row, why = bench.hf_discover.evaluate_repo("someone/big", detail, hw, bench.tps_fn(hw))
            with self.subTest(chip=chip):
                self.assertEqual((row is None, why), (hidden, "too-slow" if hidden else ""))
                if row:
                    self.assertEqual(row["mode"], "gpu")
                    self.assertGreaterEqual(row["tps"], 3)


class TestMissingBench(tms.Base):
    def test_a_missing_llama_bench_names_the_setup_page_not_a_readme_step(self):
        for system, launcher in (("Linux", "./launchpad.sh"), ("Windows", "launchpad.bat")):
            buf = io.StringIO()
            with self.subTest(system=system), mock.patch.object(term, "platform", mock.Mock(system=lambda: system)), \
                    mock.patch.object(bench, "run_bench", side_effect=FileNotFoundError), contextlib.redirect_stdout(buf):
                self.assertEqual(bench.check_model_speed(Path("m.gguf"), 2489757856, self.hw()), 2)
            out = buf.getvalue()
            self.assertIn("llama-bench not found, skipping the speed test", out)
            self.assertIn(f"run {launcher} (it offers an Install llama.cpp button when it can install it here)", out)
            self.assertIn("After that, run: model-setup --test", out)
            self.assertNotIn("README step", out)


class TestSpeedDiagnosis(tms.Base):
    """After a slow speed test: say why, from facts this computer can check, never a generic guess."""
    GB = 1073741824

    def codes(self, measured, size, hw):
        return [d["code"] for d in bench.diagnose_speed(measured, size, hw)]

    def test_a_graphics_card_that_llama_cpp_cannot_use(self):
        h = self.hw(ram=32768, vram=8192, kind="nvidia", usable=False)
        notes = bench.diagnose_speed(4, 4 * self.GB, h)
        self.assertEqual([d["code"] for d in notes], ["gpu_unused"])
        self.assertIn("cannot use your graphics card", notes[0]["text"])
        self.assertIn("Get llama.cpp", notes[0]["fix"])
        h = self.hw(ram=32768)
        h.other_gpu = "AMD Radeon RX 7800 XT"
        self.assertIn("gpu_unused", self.codes(4, 4 * self.GB, h), "an AMD card without the Vulkan build counts too")

    def test_a_model_too_big_for_the_graphics_card_runs_on_the_processor(self):
        h = self.hw(ram=65536, vram=4096, kind="nvidia", usable=True)
        notes = bench.diagnose_speed(6, 6 * self.GB, h)
        self.assertEqual([d["code"] for d in notes], ["not_on_gpu"])
        self.assertIn("4 GB", notes[0]["text"])

    def test_a_model_that_barely_fits_memory(self):
        self.assertEqual(self.codes(2, 11 * self.GB, self.hw(ram=16384)), ["tight"])

    def test_slower_than_this_kind_of_computer_usually_is(self):
        h = self.hw(ram=16384)
        expected = bench.default_tps(2 * self.GB, "cpu", h)
        notes = bench.diagnose_speed(expected // 4, 2 * self.GB, h)
        self.assertEqual([d["code"] for d in notes], ["below_estimate"])
        self.assertIn(f"about {expected}", notes[0]["text"])

    def test_nothing_to_say_when_it_runs_as_expected_or_smoothly(self):
        h = self.hw(ram=16384)
        self.assertEqual(bench.diagnose_speed(bench.default_tps(2 * self.GB, "cpu", h), 2 * self.GB, h), [])
        self.assertEqual(bench.diagnose_speed(40, 2 * self.GB, self.hw(ram=32768, vram=8192, kind="nvidia", usable=False)),
                         [], "40 tokens/s is smooth: no need to explain anything")

    def test_the_estimate_ignores_the_speed_measured_last_time(self):
        """The comparison is with what this kind of computer manages, not with the last (possibly slow) test."""
        h = self.hw(ram=16384)
        before = bench.default_tps(2 * self.GB, "cpu", h)
        state.update({"eff_bw": 1, "eff_mode": "cpu"})
        self.assertEqual(bench.default_tps(2 * self.GB, "cpu", h), before)

    def test_the_speed_test_prints_and_saves_the_reasons(self):
        h = self.hw(ram=32768, vram=8192, kind="nvidia", usable=False)
        buf = io.StringIO()
        with mock.patch.object(bench, "run_bench", return_value=3), contextlib.redirect_stdout(buf):
            bench.check_model_speed(Path("m.gguf"), 4 * self.GB, h)
        self.assertIn("cannot use your graphics card", buf.getvalue())
        self.assertEqual([d["code"] for d in json.loads(state.get("speed_notes"))], ["gpu_unused"])
        with mock.patch.object(bench, "run_bench", return_value=60), contextlib.redirect_stdout(io.StringIO()):
            bench.check_model_speed(Path("m.gguf"), 4 * self.GB, h)
        self.assertEqual(json.loads(state.get("speed_notes")), [], "a new test replaces the old reasons")


class TestBenchIsOneModule(tms.Base):
    """bench.py is the one home of these names: model_setup re-exports them (the same objects), and the module imports
    no app module, so the radar and the barometer can use it without the wizard."""

    NAMES = ("save_hw", "hardware_change", "est_tps", "tps_fn", "default_tps", "diagnose_speed", "verdict",
             "verdict_label", "find_bench", "parse_bench_csv", "run_bench", "check_model_speed", "record_installed")

    def test_model_setup_re_exports_the_very_same_objects(self):
        for name in self.NAMES:
            self.assertIs(getattr(ms, name), getattr(bench, name), f"model_setup.{name} must be bench.{name}")

    def test_bench_imports_no_app_module_and_no_domain_module_that_needs_it(self):
        code = "import sys, bench; print(sorted(m for m in ('model_setup', 'ui_server', 'hf_radar', 'barometer') if m in sys.modules))"
        done = subprocess.run([sys.executable, "-c", code], cwd=str(HERE.parent / "utils"), capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), "[]", done.stderr)

    def test_check_model_speed_calls_the_runner_it_is_given(self):
        """A patch of model_setup.run_bench would pass without effect (check_model_speed looks in bench): patch bench,
        and assert that the fake ran."""
        calls = []
        with mock.patch.object(bench, "run_bench", lambda path: calls.append(path) or 33), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ms.check_model_speed(Path("m.gguf"), GB, self.hw()), 0)
        self.assertEqual(calls, [Path("m.gguf")])
