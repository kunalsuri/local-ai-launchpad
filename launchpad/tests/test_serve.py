"""Tests for utils/serve.py: the keys, the menu, the model list and the llama-server arguments.

The whole program (menus on stdin, the stand-in llama-server, the guard) is run end to end by
test_harness.TestServeMenuSplitModels; these are the units, with no process and no terminal."""
import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "utils"))
import compare  # noqa: E402
import model_setup  # noqa: E402
import one_model  # noqa: E402
import serve  # noqa: E402
import state  # noqa: E402


class Keys:
    def __init__(self, *presses):
        self.presses = list(presses)

    def read(self):
        return self.presses.pop(0)


def feed(text):
    """decode_key(first, more): `more` hands out the rest of `text` one character at a time, "" when it runs out."""
    rest = iter(text[1:])
    return serve.decode_key(text[0], lambda: next(rest, ""))


class TestDecodeKey(unittest.TestCase):
    def test_arrows_enter_and_quit_on_a_terminal(self):
        self.assertEqual(feed("\x1b[A"), "up")
        self.assertEqual(feed("\x1b[B"), "down")
        self.assertEqual(feed("\x1bOA"), "up", "application mode")
        self.assertEqual(feed("\r"), "enter")
        self.assertEqual(feed("\n"), "enter")
        self.assertEqual(feed("q"), "quit")
        self.assertEqual(feed("\x1b"), "quit", "a bare Escape")

    def test_arrows_on_a_windows_console(self):
        self.assertEqual(feed("\xe0H"), "up")
        self.assertEqual(feed("\x00P"), "down")
        self.assertEqual(feed("\xe0K"), "", "left is not a key of this menu")

    def test_other_keys_do_nothing(self):
        self.assertEqual(feed("x"), "")
        self.assertEqual(feed("\x1b[C"), "")


class TestMenu(unittest.TestCase):
    def run_menu(self, *presses, items=("a", "b", "c")):
        return serve.menu_select("Pick", list(items), ["1", "2", "3"][:len(items)], Keys(*presses), out=io.StringIO())

    def test_enter_takes_the_highlighted_item(self):
        self.assertEqual(self.run_menu("enter"), 0)
        self.assertEqual(self.run_menu("down", "down", "enter"), 2)

    def test_the_selection_stops_at_both_ends(self):
        self.assertEqual(self.run_menu("up", "enter"), 0)
        self.assertEqual(self.run_menu("down", "down", "down", "down", "enter"), 2)

    def test_quit_chooses_nothing(self):
        self.assertIsNone(self.run_menu("down", "quit"))

    def test_the_menu_collapses_and_gives_the_cursor_back(self):
        out = io.StringIO()
        serve.menu_select("Pick", ["a", "b"], ["", ""], Keys("enter"), out=out)
        text = out.getvalue()
        self.assertIn("\033[?25l", text)
        self.assertTrue(text.endswith("\033[?25h"), repr(text[-20:]))


class TestHost(unittest.TestCase):
    def test_the_last_host_wins_in_both_spellings(self):
        self.assertEqual(serve.serve_host(["-m", "x", "--host", "127.0.0.1", "--port", "8080"]), "127.0.0.1")
        self.assertEqual(serve.serve_host(["--host", "127.0.0.1", "--host=0.0.0.0"]), "0.0.0.0")
        self.assertEqual(serve.serve_host(["--host=0.0.0.0", "--host", "localhost"]), "localhost")
        self.assertEqual(serve.serve_host(["-t", "4"]), "127.0.0.1")


class TestListModels(unittest.TestCase):
    def test_a_split_model_is_listed_once_and_projectors_and_cut_sets_are_not_models(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("Zed-Q4-00001-of-00002.gguf", "Zed-Q4-00002-of-00002.gguf", "alpha-Q4.gguf",
                         "cut-Q4-00001-of-00003.gguf", "mmproj-alpha.gguf"):
                (Path(d) / name).write_bytes(b"x" * 10)
            names = [n for n, _ in serve.list_models(Path(d))]
        self.assertEqual(names, ["alpha-Q4.gguf", "Zed-Q4-00001-of-00002.gguf"], "by name, ignoring case")


class TestChoose(unittest.TestCase):
    def test_numbers_on_stdin_when_there_is_no_terminal(self):
        models = [("a.gguf", 5), ("b.gguf", 5)]
        with mock.patch.object(sys, "stdin", io.StringIO("2\n3\n")), mock.patch("serve.say"):
            self.assertEqual(serve.choose(models, "", False, Path(".")), (1, 2, None))
        with mock.patch.object(sys, "stdin", io.StringIO("9\n")), mock.patch("serve.say") as say:
            self.assertEqual(serve.choose(models, "", False, Path("."))[2], 1)
            say.assert_any_call("Invalid model choice")

    def test_an_empty_interface_line_is_the_default_and_ui_from_the_environment_skips_the_question(self):
        models = [("a.gguf", 5)]
        with mock.patch.object(sys, "stdin", io.StringIO("1\n\n")), mock.patch("serve.say"):
            self.assertEqual(serve.choose(models, "", False, Path(".")), (0, 0, None))
        with mock.patch.object(sys, "stdin", io.StringIO("1\n")), mock.patch("serve.say"):
            self.assertEqual(serve.choose(models, "tasks", False, Path(".")), (0, 2, None))


class TestOneModelInMemory(unittest.TestCase):
    """`serve`, compare.py and `launchpad setup --test` refuse to start a second model."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.model = self.tmp / "m-Q4_K_M.gguf"
        self.model.write_bytes(b"x")
        env = mock.patch.dict(os.environ, {
            "STATE_FILE": str(self.tmp / "state"), "LP_GUARD_LOG": str(self.tmp / "guard.log"),
            "MODELS_DIR": str(self.tmp), "PORT": "8099", "OPEN_BROWSER": "1", "UI": "default", "EXTRA_ARGS": "",
            "LP_GUARD": "1", "LP_ALLOW_LAN": ""})
        env.start()
        self.addCleanup(env.stop)
        self.orphaned = False                       # the OS, pinned: is the recorded port held, and by whom
        for target, value in (("chat_server.port_in_use", lambda port: self.orphaned),
                              ("chat_server.who_uses", lambda *a: ("llama-server (process 4321)", []))):
            patch = mock.patch("one_model." + target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def serve(self):
        """-> (exit status, did a model start, did the browser open, what was said on the error stream)"""
        with mock.patch("serve.say"), mock.patch("serve.err") as err, \
                mock.patch("serve.hardware.find_llama_server", return_value="/x/llama-server"), \
                mock.patch("serve.open_when_ready") as browser, \
                mock.patch("serve.guard_run.main", return_value=7) as run, \
                mock.patch.object(sys, "stdin", io.StringIO("1\n1\n")):
            rc = serve.main([])
        return rc, run.called, browser.called, " ".join(str(c.args[0]) for c in err.call_args_list)

    def compare(self):
        with mock.patch.object(compare.Comparison, "_one", lambda *a: None):
            run = compare.Comparison([("a.gguf", "A"), ("b.gguf", "B")], find_server=lambda: ["llama-server"],
                                     environ={}, system="Linux")
            out = run.start()
            end = time.monotonic() + 30
            while run.busy() and time.monotonic() < end:
                time.sleep(0.01)
        return out.get("error", "")

    def speed_test(self):
        """-> (exit status, was the memory held during the test or None without a test)"""
        held = []

        def check(*a):
            held.append(state.comparing())
            return 0
        with mock.patch("model_setup.check_model_speed", check), mock.patch("model_setup.say"), \
                mock.patch("model_setup.detect_hw"):
            rc = model_setup.test_cmd(str(self.model))
        return rc, held[0] if held else None

    def assert_all_refuse(self, words):
        rc, ran, browser, said = self.serve()
        self.assertEqual((rc, ran, browser), (1, False, False))
        self.assertIn(words, said)
        self.assertIn(words, self.compare())
        self.assertEqual(self.speed_test(), (1, None))
        with state.compare_lock() as free:
            self.assertTrue(free or words == "comparison", "a refusal keeps no lock")

    def test_nothing_else_running_all_three_start(self):
        self.assertEqual(self.serve()[:3], (7, True, True))
        self.assertEqual(self.compare(), "")
        self.assertEqual(self.speed_test(), (0, True))
        self.assertFalse(state.comparing())

    def test_while_a_model_is_served(self):
        with state.serve_lock():
            self.assert_all_refuse("already running")

    def test_while_a_comparison_blind_test_or_speed_test_runs(self):
        with state.compare_lock():
            self.assert_all_refuse("comparison")

    def test_while_an_orphan_runs(self):
        one_model.record(4321, 8099)
        self.orphaned = True
        self.assert_all_refuse("4321")

    def test_serve_is_allowed_while_a_download_is_only_downloading(self):
        with state.model_download_lock():
            state.update({**state.track("m"), "dl_active": "1", "dl_state": "downloading",
                          "dl_part": self.tmp / "n.gguf.part"})
            self.assertEqual(self.serve()[:2], (7, True))
            self.assertEqual(self.speed_test(), (1, None))
            state.update({"dl_active": "0", "dl_state": "testing"})
            self.assertEqual(self.serve()[:2], (1, False))

    def test_an_unguarded_serve_records_its_server_and_clears_it_after_the_exit(self):
        for label, env in (("guard off", {"LP_GUARD": "0"}),
                           ("network", {"LP_ALLOW_LAN": "1", "EXTRA_ARGS": "--host 0.0.0.0"})):
            seen = []
            child = mock.MagicMock(pid=4321)
            child.__enter__.return_value = child
            child.wait.side_effect = lambda *a, **kw: seen.append((state.get("serve_pid"), state.get("serve_port"))) or 7
            with self.subTest(label), mock.patch.dict(os.environ, env), mock.patch("serve.guard.record_guard_off"), \
                    mock.patch("serve.subprocess.Popen", return_value=child):
                self.assertEqual(self.serve()[0], 7)
                self.assertEqual(seen, [("4321", "8099")])
                self.assertEqual(state.get("serve_pid"), "")


class TestServeHoldsItsLock(unittest.TestCase):
    """The setup page must see a model that `serve` runs, on every way serve starts it (guard, no guard, network)."""

    def test_the_lock_is_held_while_the_model_runs_and_the_exit_status_is_kept(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "m-Q4_K_M.gguf").write_bytes(b"x")
        base = {"STATE_FILE": str(tmp / "state"), "LP_GUARD_LOG": str(tmp / "guard.log"), "MODELS_DIR": str(tmp),
                "PORT": "8099", "OPEN_BROWSER": "0", "UI": "default", "EXTRA_ARGS": "", "LP_GUARD": "1",
                "LP_ALLOW_LAN": ""}
        for label, extra, target in (
                ("guard", {}, "serve.guard_run.main"),
                ("guard off", {"LP_GUARD": "0"}, "serve.call_server"),
                ("network", {"LP_ALLOW_LAN": "1", "EXTRA_ARGS": "--host 0.0.0.0"}, "serve.call_server")):
            seen = []

            def run(*a, **kw):
                seen.append(state.serving())
                return 7
            with self.subTest(label), mock.patch.dict(os.environ, {**base, **extra}), mock.patch("serve.say"), \
                    mock.patch("serve.err"), mock.patch("serve.guard.record_guard_off"), \
                    mock.patch("serve.hardware.find_llama_server", return_value="/x/llama-server"), \
                    mock.patch(target, side_effect=run), mock.patch.object(sys, "stdin", io.StringIO("1\n1\n")):
                self.assertFalse(state.serving())
                self.assertEqual(serve.main([]), 7)
                self.assertEqual(seen, [True])
                self.assertFalse(state.serving(), "free when the model has ended")

    def test_a_model_that_cannot_be_marked_as_running_is_said_and_still_served(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "m-Q4_K_M.gguf").write_bytes(b"x")
        env = {"STATE_FILE": str(tmp / "state"), "MODELS_DIR": str(tmp), "PORT": "8099", "OPEN_BROWSER": "0",
               "UI": "default", "EXTRA_ARGS": "", "LP_GUARD": "1", "LP_ALLOW_LAN": "",
               "LP_GUARD_LOG": str(tmp / "guard.log")}
        line = "Could not mark this model as running"
        for slot in range(state.SERVE_SLOTS):
            (tmp / f"state.serve.{slot}.lock").mkdir()
        with mock.patch.dict(os.environ, env), mock.patch("serve.say") as say, mock.patch("serve.err"), \
                mock.patch("serve.hardware.find_llama_server", return_value="/x/llama-server"), \
                mock.patch("serve.guard_run.main", return_value=7), \
                mock.patch.object(sys, "stdin", io.StringIO("1\n1\n")):
            self.assertEqual(serve.main([]), 7)
            self.assertEqual(sum(line in str(c.args[0]) for c in say.call_args_list if c.args), 1)
            shutil.rmtree(tmp / "state.serve.0.lock")
            say.reset_mock()
            sys.stdin = io.StringIO("1\n1\n")
            self.assertEqual(serve.main([]), 7)
            self.assertEqual(sum(line in str(c.args[0]) for c in say.call_args_list if c.args), 0)

if __name__ == "__main__":
    unittest.main()


class TestGuardOffIsRecorded(unittest.TestCase):
    def test_a_run_with_LP_GUARD_0_leaves_a_warning_in_the_guard_log(self):
        """The log must show the gap: a run without the guard writes one warn entry before llama-server starts."""
        import json
        import os
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        (tmp / "m-Q4_K_M.gguf").write_bytes(b"x")
        env = {"LP_GUARD": "0", "LP_GUARD_LOG": str(tmp / "guard.log"), "MODELS_DIR": str(tmp), "PORT": "8099",
               "OPEN_BROWSER": "0", "UI": "default", "EXTRA_ARGS": ""}
        with mock.patch.dict(os.environ, env), mock.patch("serve.say") as say, mock.patch("serve.err"), \
                mock.patch("serve.hardware.find_llama_server", return_value="/x/llama-server"), \
                mock.patch("serve.call_server", return_value=0) as call, \
                mock.patch.object(sys, "stdin", io.StringIO("1\n1\n")):
            self.assertEqual(serve.main([]), 0)
        call.assert_called_once()
        said = " ".join(str(c.args[0]) for c in say.call_args_list if c.args)
        self.assertIn("http://127.0.0.1:8099", said, "the address the guard and llama-server listen on (IPv4)")
        self.assertNotIn("localhost:", said, "localhost can be ::1 first, where another program could listen")
        lines = (tmp / "guard.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual([(json.loads(x)["severity"], json.loads(x)["text"]) for x in lines],
                         [("warn", "guard turned off for this run (LP_GUARD=0)")])
