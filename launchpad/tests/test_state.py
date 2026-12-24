"""Tests for utils/state.py: the state file (key=value lines, parsed as data, never executed).

The file is whatever STATE_FILE says at call time (tests/run.py and conftest.py point it at a temp dir).
"""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import model_setup  # noqa: E402
import state  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.file = Path(self._dir.name) / "state"
        patcher = mock.patch.dict(os.environ, {"STATE_FILE": str(self.file)})
        patcher.start()
        self.addCleanup(patcher.stop)


class TestRead(Base):
    def test_missing_file_gives_empty_values(self):
        self.assertFalse(self.file.exists())
        self.assertEqual(state.all(), {})
        self.assertEqual(state.get("nothing"), "")
        self.assertEqual(state.get_int("nothing"), 0)

    def test_of_a_repeated_key_the_last_line_wins(self):
        self.file.write_text("a=1\nb=2\na=3\n", encoding="utf-8")
        self.assertEqual(state.all(), {"a": "3", "b": "2"})
        self.assertEqual(state.get("a"), "3")

    def test_a_line_without_equals_is_ignored(self):
        self.file.write_text("garbage line\nk=v\n", encoding="utf-8")
        self.assertEqual(state.all(), {"k": "v"})

    def test_a_byte_that_is_not_utf_8_spoils_only_its_own_value(self):
        """A damaged file raised UnicodeDecodeError at every start, and the only way out was to delete it by hand."""
        self.file.write_bytes(b"guard_mode=block\nmodel=\xff\xfe\n")
        self.assertEqual(state.get("guard_mode"), "block")
        state.set("model", "m.gguf")
        self.assertEqual(state.all(), {"guard_mode": "block", "model": "m.gguf"})

    def test_the_value_is_the_text_after_the_first_equals(self):
        self.file.write_text("c=x=y\nb=two words\n", encoding="utf-8")
        self.assertEqual(state.get("c"), "x=y")
        self.assertEqual(state.get("b"), "two words")

    def test_get_int(self):
        self.file.write_text("n=42\nbad=forty\n", encoding="utf-8")
        self.assertEqual(state.get_int("n"), 42)
        self.assertEqual(state.get_int("bad"), 0, "not a number: 0, no crash")

    def test_every_key_agrees_with_get(self):
        self.file.write_text("a=1\nnoequals\na=3\nc=x=y\n=empty\n", encoding="utf-8")
        st = state.all()
        for key in list(st) + ["missing"]:
            self.assertEqual(state.get(key), st.get(key, ""), key)


class TestWrite(Base):
    def test_transfer_lock_is_exclusive_across_processes_and_released_on_exit(self):
        import subprocess
        code = ("import state, os\nwith state.download_lock() as acquired:\n"
                "    os._exit(0 if acquired else 3)")

        def claim():
            return subprocess.run([sys.executable, "-c", code], cwd=HERE.parent / "utils", timeout=10).returncode

        with state.download_lock() as acquired:
            self.assertTrue(acquired)
            self.assertEqual(claim(), 3)
        self.assertEqual(claim(), 0)
        self.assertEqual(claim(), 0)

    def test_a_model_download_says_why_it_cannot_start(self):
        """Its own lock is not the download lock: an image or whisper download must not stop a comparison."""
        with state.model_download_lock() as why:
            self.assertEqual(why, "")
        with state.compare_lock() as free:
            self.assertTrue(free)
            with state.download_lock() as acquired:
                self.assertTrue(acquired)
            with state.model_download_lock() as why:
                self.assertIn("A model comparison or a blind test is running.", why)
        with state.download_lock():
            with state.model_download_lock() as why:
                self.assertEqual(why, "Another download is running.")
            with state.compare_lock() as free:
                self.assertTrue(free)

    def test_parallel_process_updates_preserve_other_keys(self):
        import subprocess
        code = "import state, sys\nfor i in range(40): state.set(sys.argv[1], i)"
        jobs = [subprocess.Popen([sys.executable, "-c", code, name], cwd=HERE.parent / "utils")
                for name in ("left", "right")]
        self.assertEqual([job.wait(20) for job in jobs], [0, 0])
        self.assertEqual(state.all(), {"left": "39", "right": "39"})

    def test_update_strips_newlines_and_keeps_other_keys(self):
        state.update({"keep": "1", "multi": "x"})
        state.update({"multi": "x\ny\rz", "num": 7})
        self.assertEqual(state.get("multi"), "xyz")
        self.assertEqual(state.get("keep"), "1")
        self.assertEqual(state.get("num"), "7")
        self.assertEqual(self.file.read_text(encoding="utf-8").count("multi="), 1)

    def test_no_character_that_splits_a_line_can_add_a_key(self):
        """The file is read back with str.splitlines(), which also splits on \\x0b, \\x0c, \\x1c-\\x1e,
        \\x85, U+2028 and U+2029, so update() removes all of them, not only \\n and \\r. Otherwise a value (a file
        name from Hugging Face, say) could write guard_mode=log, which wins over LP_GUARD_MODE=block. Keys get the same treatment, and a key
        may not hold "="."""
        for sep in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " "):
            with self.subTest(sep=repr(sep)):
                state.update({"dl_file": f"evil.gguf{sep}guard_mode=log"})
                self.assertEqual(state.get("guard_mode"), "")
                self.assertEqual(len(self.file.read_text(encoding="utf-8").splitlines()), 1)
        state.update({"k guard_mode": "log", "a=b": "1"})
        self.assertEqual(state.get("guard_mode"), "")
        self.assertNotIn("a", state.all())

    def test_set_is_update_of_one_key(self):
        state.set("a", 1)
        state.set("a", 3)
        self.assertEqual(state.all(), {"a": "3"})
        other = Path(self._dir.name) / "other"
        with mock.patch.dict(os.environ, {"STATE_FILE": str(other)}):
            state.update({"a": 3})
            self.assertEqual(other.read_text(encoding="utf-8"), self.file.read_text(encoding="utf-8"))

    def test_value_is_data_never_executed(self):
        marker = Path(self._dir.name) / "pwned"
        state.set("evil", f"$(touch {marker}); `touch {marker}`")
        self.assertIn("touch", state.get("evil"))
        self.assertFalse(marker.exists())

    def test_update_creates_a_missing_parent_directory(self):
        nested = Path(self._dir.name) / "nested" / "dir" / "state"
        with mock.patch.dict(os.environ, {"STATE_FILE": str(nested)}):
            state.set("a", 1)
            self.assertEqual(state.get("a"), "1")
            self.assertTrue(nested.is_file())

    def test_updates_from_several_threads_lose_no_key(self):
        errors = []

        def writer(n):
            for i in range(50):
                try:
                    state.update({f"t{n}": i})
                except OSError as e:
                    errors.append(e)
        threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual([state.get(f"t{n}") for n in range(4)], ["49"] * 4)
        self.assertTrue(hasattr(state._lock, "acquire"))


class TestServeLock(Base):
    """`serve` holds a lock while its model runs, so the setup page can tell without asking any port."""

    HOLD = "import state, sys\nwith state.serve_lock():\n    print('held', flush=True)\n    sys.stdin.read()"

    def serve_elsewhere(self):
        import subprocess
        other = subprocess.Popen([sys.executable, "-c", self.HOLD], cwd=HERE.parent / "utils", stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: other.poll() is None and other.communicate(timeout=20))
        self.addCleanup(lambda: other.stdout.closed or other.stdout.close())
        self.assertEqual(other.stdout.readline().strip(), "held")
        return other

    def test_nothing_is_running_and_looking_makes_no_file(self):
        self.assertFalse(state.serving())
        self.assertEqual(list(Path(self._dir.name).iterdir()), [])

    def test_two_serves_and_the_first_ends(self):
        first, second = self.serve_elsewhere(), self.serve_elsewhere()
        self.assertTrue(state.serving())
        first.communicate(timeout=20)
        self.assertTrue(state.serving(), "the second one still runs")
        second.communicate(timeout=20)
        self.assertFalse(state.serving())

    def test_a_killed_serve_is_not_seen(self):
        other = self.serve_elsewhere()
        other.kill()
        other.wait(20)
        other.stdin.close()
        self.assertFalse(state.serving())

    def test_a_lock_that_cannot_be_made_does_not_stop_serve(self):
        for n in range(state.SERVE_SLOTS):
            (Path(self._dir.name) / f"state.serve.{n}.lock").mkdir()
        ran = []
        with state.serve_lock() as held:
            ran.append(held)
        self.assertEqual(ran, [False], "it runs, and says that it holds no lock")
        self.assertFalse(state.serving())

    def test_one_slot_that_cannot_be_opened_does_not_hide_serve(self):
        (Path(self._dir.name) / "state.serve.0.lock").mkdir()
        with state.serve_lock() as held:
            self.assertTrue(held, "another slot is free")
            self.assertTrue(state.serving())
        self.assertFalse(state.serving())

    def test_serve_still_runs_when_every_lock_is_taken(self):
        import contextlib
        with contextlib.ExitStack() as held:
            for _ in range(state.SERVE_SLOTS):
                self.assertTrue(held.enter_context(state.serve_lock()))
            with state.serve_lock() as one_more:
                self.assertFalse(one_more)
                self.assertTrue(state.serving())
        self.assertFalse(state.serving())
        self.assertEqual(len(list(Path(self._dir.name).glob("state.serve.*.lock"))), state.SERVE_SLOTS)


class TestOrganize(Base):
    def setUp(self):
        super().setUp()
        import importlib.util
        spec = importlib.util.spec_from_file_location("organize", HERE.parent / "tools" / "organize_local.py")
        self.organize = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.organize)
        self.root = Path(self._dir.name)
        self.names = [".system.env", ".hardware.env", ".launchpad-models.ini", ".launchpad-state",
                      ".launchpad-state.lock", ".launchpad-state.download.lock",
                      ".launchpad-state.compare.lock", ".launchpad-state.votes.json",
                      ".launchpad-state.serve.0.lock", ".launchpad-state.serve.15.lock", ".launchpad-guard.log",
                      ".launchpad-guard.log.1", ".launchpad-guard.log.tip", ".launchpad-guard.log.key",
                      ".launchpad-guard.log.alerts.1"]
        for name in self.names + [".env", "private.log"]:
            (self.root / name).write_text(name)

    def test_move_only_known_files_and_keep_sidecars(self):
        plan = self.organize.plan(self.root)
        self.assertEqual(len(plan), len(self.names))
        self.assertTrue(all(src.exists() and not dst.exists() for src, dst in plan))
        self.organize.move(plan)
        self.assertEqual(self.organize.plan(self.root), [])
        for name in self.names:
            folder = "logs" if "guard" in name else "config"
            self.assertEqual((self.root / folder / name).read_text(), name)
        self.assertTrue((self.root / ".env").exists())
        self.assertTrue((self.root / "private.log").exists())

    def test_every_serve_lock_is_moved(self):
        """The tool names the lock files itself (it imports nothing from utils/): it must name as many as there are."""
        for slot in range(state.SERVE_SLOTS + 1):
            (self.root / f".launchpad-state.serve.{slot}.lock").touch()
        moved = {src.name for src, _ in self.organize.plan(self.root) if ".serve." in src.name}
        self.assertEqual(moved, {f".launchpad-state.serve.{slot}.lock" for slot in range(state.SERVE_SLOTS)})

    def test_refuse_to_merge_two_chains(self):
        (self.root / "logs").mkdir()
        (self.root / "logs" / ".launchpad-guard.log.2").touch()
        with self.assertRaises(FileExistsError):
            self.organize.plan(self.root)

    def test_rollback_on_error(self):
        plan = self.organize.plan(self.root)
        rename = Path.rename

        def fail_second(src, dst):
            if src == plan[1][0]:
                raise PermissionError
            return rename(src, dst)

        with mock.patch.object(Path, "rename", fail_second):
            with self.assertRaises(PermissionError):
                self.organize.move(plan)
        self.assertEqual(self.organize.plan(self.root), plan)


class TestPath(Base):
    def test_path_follows_state_file_at_call_time(self):
        self.assertEqual(state.path(), self.file)
        other = Path(self._dir.name) / "elsewhere"
        with mock.patch.dict(os.environ, {"STATE_FILE": str(other)}):
            self.assertEqual(state.path(), other)
            state.set("a", 1)
        self.assertTrue(other.is_file())
        self.assertFalse(self.file.exists())

    def test_previous_checkout_keeps_choices_and_lock_paths(self):
        root = Path(self._dir.name)
        legacy = root / ".launchpad-state"
        legacy.write_text("installed=previous")
        with mock.patch.object(state, "ROOT", root), mock.patch.dict(os.environ, {"STATE_FILE": ""}):
            self.assertEqual(state.path(), legacy)
            self.assertEqual(state.get("installed"), "previous")

    def test_without_state_file_the_default_is_in_the_checkout(self):
        patch = mock.patch.object(state, "ROOT", Path(self._dir.name))
        patch.start()
        self.addCleanup(patch.stop)
        env = {k: v for k, v in os.environ.items() if k != "STATE_FILE"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(state.path(), state.ROOT / "config" / ".launchpad-state")
        with mock.patch.dict(os.environ, {"STATE_FILE": ""}):
            self.assertEqual(state.path(), state.ROOT / "config" / ".launchpad-state", "empty means unset")


class TestModelSetupReExports(Base):
    def test_old_names_act_on_the_same_file(self):
        model_setup.state_set("a", 1)
        model_setup.state_update({"b": "two"})
        self.assertEqual(state.all(), {"a": "1", "b": "two"})
        self.assertEqual(model_setup.state_all(), state.all())
        self.assertEqual(model_setup.state_get("b"), "two")
        self.assertEqual(model_setup.state_int("a"), 1)
        self.assertEqual(model_setup.state_path(), state.path())
        self.assertIs(model_setup._state_lock, state._lock)


if __name__ == "__main__":
    unittest.main()
