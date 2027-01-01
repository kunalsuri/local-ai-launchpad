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
        self.assertEqual([feed(c) for c in "kKjJ"], ["up", "up", "down", "down"], "the vi keys")
        self.assertEqual(feed("\x03"), "quit", "Ctrl-C read as a character")

    def test_arrows_on_a_windows_console(self):
        self.assertEqual(feed("\xe0H"), "up")
        self.assertEqual(feed("\x00P"), "down")
        self.assertEqual(feed("\xe0K"), "", "left is not a key of this menu")

    def test_other_keys_do_nothing(self):
        self.assertEqual(feed("x"), "")
        self.assertEqual(feed("\x1b[C"), "")


class FakeTerminal:
    """A terminal's input, on any machine: the characters that wait, and stand-ins for termios, tty, select, os.read and
    msvcrt that serve.Keys imports."""
    FD = 987654

    def __init__(self, waiting=""):
        self.waiting, self.mode = list(waiting), "as before"

    def modules(self):
        termios = mock.Mock(TCSADRAIN=1, tcgetattr=lambda fd: self.mode,
                            tcsetattr=lambda fd, when, saved: setattr(self, "mode", saved))
        tty = mock.Mock(setcbreak=lambda fd: setattr(self, "mode", "cbreak"))
        select = mock.Mock(select=lambda r, w, x, wait: (r if self.waiting else [], [], []))
        msvcrt = mock.Mock(kbhit=lambda: bool(self.waiting), getwch=lambda: self.waiting.pop(0))
        return {"termios": termios, "tty": tty, "select": select, "msvcrt": msvcrt}


class TestKeys(unittest.TestCase):
    def keys(self, system, terminal):
        real_read = os.read

        def read(fd, n):
            return terminal.waiting.pop(0).encode() if fd == terminal.FD else real_read(fd, n)
        for patch in (mock.patch.dict(sys.modules, terminal.modules()),
                      mock.patch("serve.platform.system", return_value=system),
                      mock.patch.object(sys, "stdin", mock.Mock(fileno=lambda: terminal.FD)),
                      mock.patch("serve.os.read", read)):
            patch.start()
            self.addCleanup(patch.stop)
        return serve.Keys()

    def test_a_terminal_gives_arrows_and_a_bare_escape_and_gets_its_mode_back(self):
        for system in ("Linux", "Darwin"):
            terminal = FakeTerminal("\x1b[B\x1b")
            with self.subTest(system):
                with self.keys(system, terminal) as keys:
                    self.assertEqual(terminal.mode, "cbreak", "a key arrives without Enter")
                    self.assertEqual([keys.read(), keys.read()], ["down", "quit"])
                self.assertEqual(terminal.mode, "as before")

    def test_ctrl_c_in_a_menu_still_gives_the_terminal_its_mode_back(self):
        terminal = FakeTerminal()
        with self.assertRaises(KeyboardInterrupt), self.keys("Linux", terminal):
            raise KeyboardInterrupt
        self.assertEqual(terminal.mode, "as before")

    def test_a_windows_console_gives_arrows_and_a_bare_escape(self):
        terminal = FakeTerminal("\xe0P\x1b")
        with self.keys("Windows", terminal) as keys, mock.patch("serve.time.sleep"):
            self.assertEqual([keys.read(), keys.read()], ["down", "quit"])
        self.assertEqual(terminal.mode, "as before")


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


class MainBase(unittest.TestCase):
    """serve.main with the machine pinned: its own folders and environment, a llama-server that is "found", no guard or
    browser started, and stdin and stdout that are a terminal or a pipe as the test says."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {
            "STATE_FILE": str(self.tmp / "state"), "LP_GUARD_LOG": str(self.tmp / "guard.log"),
            "MODELS_DIR": str(self.tmp), "PORT": "8099", "OPEN_BROWSER": "0", "UI": "", "EXTRA_ARGS": "",
            "LP_GUARD": "1", "LP_ALLOW_LAN": "", "PATH": str(self.tmp)})
        env.start()
        self.addCleanup(env.stop)

    def models(self, *names):
        for name in names:
            (self.tmp / name).write_bytes(b"x")

    def main(self, typed="", keys=None):
        """-> (exit status, what was said, the guarded start, the weekly check, the model setup). keys: a terminal on
        which these keys are pressed in the menus; None: `typed` is piped in."""
        tty = keys is not None
        stdin, stdout = io.StringIO(typed), io.StringIO()
        stdin.isatty = stdout.isatty = lambda: tty
        menu = mock.MagicMock()
        menu.read.side_effect = list(keys or ())
        said = []
        with mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", stdout), \
                mock.patch("serve.init_style"), mock.patch("serve.guard_run.safe_output"), \
                mock.patch("serve.say", lambda *a: said.append(" ".join(map(str, a)))), \
                mock.patch("serve.err", lambda text: said.append(text)), mock.patch("serve.Keys", return_value=menu), \
                mock.patch("serve.hardware.find_llama_server", return_value="/x/llama-server"), \
                mock.patch("serve.guard_run.main", return_value=7) as run, \
                mock.patch("serve.model_setup.weekly_prompt") as weekly, \
                mock.patch("serve.model_setup.main", return_value=5) as setup, \
                mock.patch("builtins.input", lambda prompt: stdin.readline().rstrip("\n")):
            rc = serve.main([])
        return rc, "\n".join(said), run, weekly, setup


class TestMenusOnATerminal(MainBase):
    def setUp(self):
        super().setUp()
        self.models("a.gguf", "b.gguf")

    def test_the_model_and_interface_picked_with_the_arrows_are_served(self):
        rc, _, run, weekly, _ = self.main(keys=["down", "enter", "down", "enter"])
        self.assertEqual(rc, 7)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--model") + 1], str(self.tmp / "b.gguf"))
        self.assertEqual(Path(args[args.index("--path") + 1]).name, "translation")
        weekly.assert_called_once_with()

    def test_q_in_either_menu_starts_nothing_and_is_not_an_error(self):
        for keys in (["quit"], ["enter", "quit"]):
            with self.subTest(keys=keys):
                rc, _, run, _, _ = self.main(keys=keys)
                self.assertEqual((rc, run.called), (0, False))

    def test_piped_input_never_runs_the_weekly_check_and_a_wrong_interface_number_starts_nothing(self):
        rc, said, run, weekly, _ = self.main("1\n9\n")
        self.assertEqual((rc, run.called, weekly.called), (1, False, False))
        self.assertIn("Invalid interface choice", said)


class TestNoModels(MainBase):
    def test_on_a_terminal_it_offers_the_setup_and_enter_accepts(self):
        rc, said, run, _, setup = self.main("\n", keys=[])
        self.assertIn("No .gguf models found", said)
        setup.assert_called_once_with([])
        self.assertEqual((rc, run.called), (5, False), "the setup's status is serve's")

    def test_no_to_the_offer_and_piped_input_do_not_run_the_setup(self):
        for typed, keys in (("n\n", []), ("No\n", []), ("", None)):
            with self.subTest(typed=typed, terminal=keys is not None):
                rc, said, run, _, setup = self.main(typed, keys=keys)
                self.assertEqual((rc, run.called, setup.called), (1, False, False))
                self.assertIn("No .gguf models found", said)


class TestPort(MainBase):
    def test_a_PORT_that_is_no_port_is_refused_before_anything_starts(self):
        self.models("a.gguf")
        for port in ("abc", "0", "65536", "-1", "80.5"):
            with self.subTest(port=port), mock.patch.dict(os.environ, {"PORT": port}):
                rc, said, run, _, _ = self.main("1\n1\n")
                self.assertEqual((rc, run.called), (2, False))
                self.assertIn("PORT must be a number", said)


class TestWhatTheServerCannotTake(MainBase):
    def build(self, ui_key, help_text="--mmproj FILE", projector=None):
        said = []
        with mock.patch("serve.say", said.append), mock.patch("serve.server_help", return_value=help_text), \
                mock.patch("serve.local_models.projector_for", return_value=projector), \
                mock.patch("serve.model_setup.profile_args", return_value=[]):
            args = serve.build_args(self.tmp / "a.gguf", "8099", ui_key, self.tmp, "/x/llama-server", [])
        return args, " ".join(said)

    def test_a_missing_interface_page_falls_back_to_the_built_in_one_and_says_so(self):
        with mock.patch.object(serve, "__file__", str(self.tmp / "utils" / "serve.py")):
            args, said = self.build("tasks")
        self.assertNotIn("--path", args)
        self.assertIn("Tasks UI not found", said)

    def test_a_projector_is_left_out_when_this_llama_server_has_no_mmproj(self):
        args, said = self.build("default", help_text="--mmproj-url URL", projector="mmproj-a.gguf")
        self.assertNotIn("--mmproj", args)
        self.assertIn("has no --mmproj", said)


class TestBrowserOpens(unittest.TestCase):
    def open(self, *answers):
        """-> the addresses opened and the number of /health requests, with no waiting and no thread."""
        replies = iter(answers)

        class Now:
            def __init__(self, target, daemon):
                self.start = target
        with mock.patch("serve.threading.Thread", Now), mock.patch("serve.time") as clock, \
                mock.patch("serve.chat_server.http_get", side_effect=lambda *a, **kw: next(replies, None)) as get, \
                mock.patch("serve.webbrowser.open") as browser:
            serve.open_when_ready(8099, "http://127.0.0.1:8099")
        self.assertLessEqual(clock.sleep.call_count, get.call_count)
        return [c.args[0] for c in browser.call_args_list], get.call_count

    def test_it_waits_for_health_and_the_guards_502_is_not_ready(self):
        self.assertEqual(self.open(None, (502, b""), (503, b""), (200, b"ok")), (["http://127.0.0.1:8099"], 4))

    def test_a_server_that_never_gets_ready_opens_nothing_and_the_wait_ends(self):
        self.assertEqual(self.open(), ([], 120))


class TestCtrlCWithoutTheGuard(MainBase):
    def test_ctrl_c_stops_llama_server_forgets_it_and_exits_130(self):
        running = []
        child = mock.MagicMock(pid=4321)
        child.__enter__.return_value = child

        def wait(*a, **kw):
            if not child.kill.called:
                running.append(state.get("serve_pid"))
                raise KeyboardInterrupt
            return -9
        child.wait.side_effect = wait
        child.poll.return_value = -9
        self.models("a.gguf")
        with mock.patch.dict(os.environ, {"LP_GUARD": "0"}), mock.patch("serve.guard.record_guard_off"), \
                mock.patch("serve.subprocess.Popen", return_value=child):
            rc = self.main("1\n1\n")[0]
        self.assertEqual(rc, 130)
        child.kill.assert_called_once_with()
        self.assertEqual((running, state.get("serve_pid")), (["4321"], ""))
