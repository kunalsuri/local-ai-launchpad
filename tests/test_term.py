"""Tests for utils/term.py: the colour switch, the two print helpers and the size text of a download.

model_setup re-exports every name here (same objects), so the wizard and the download code say things in one voice.
"""
import contextlib
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
UTILS = HERE.parent / "utils"
sys.path.insert(0, str(UTILS))
import hub  # noqa: E402
import model_setup as ms  # noqa: E402
import term  # noqa: E402


class TestReExports(unittest.TestCase):
    def test_model_setup_re_exports_the_very_same_objects(self):
        for name in ("Style", "init_style", "say", "err", "human_size"):
            with self.subTest(name):
                self.assertIs(getattr(ms, name), getattr(term, name), f"model_setup.{name} must be term.{name}")

    def test_term_imports_no_local_module(self):
        code = "import sys, term; print(sorted(m for m in sys.modules if m in ('model_setup', 'hub', 'state', 'hardware', 'downloads')))"
        env = dict(os.environ, PYTHONPATH=str(UTILS))
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]")


class TestConsoleColours(unittest.TestCase):
    def setUp(self):
        self.addCleanup(term.init_style, io.StringIO())

    def test_colours_only_on_a_terminal_and_never_with_no_color(self):
        tty = mock.Mock(isatty=lambda: True)
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(term.platform, "system", return_value="Linux"):
            os.environ.pop("NO_COLOR", None)
            term.init_style(tty)
            self.assertTrue(term.Style.on)
            self.assertEqual(term.Style.R, chr(27) + "[0m")
            os.environ["NO_COLOR"] = "1"
            term.init_style(tty)
            self.assertEqual((term.Style.on, term.Style.B), (False, ""))
        term.init_style(io.StringIO())
        self.assertEqual((term.Style.on, term.Style.RED, term.Style.R), (False, "", ""), "a pipe gets plain text")

    def test_windows_console_failure_turns_colours_off(self):
        tty = mock.Mock(isatty=lambda: True)
        with mock.patch.object(term.platform, "system", return_value="Windows"), \
                mock.patch.dict(sys.modules, {"ctypes": mock.Mock(windll=mock.Mock(kernel32=mock.Mock(
                    GetStdHandle=mock.Mock(side_effect=OSError("no console")))))}):
            os.environ.pop("NO_COLOR", None)
            term.init_style(tty)
            self.assertFalse(term.Style.on)


class TestPrinting(unittest.TestCase):
    def test_say_goes_to_stdout_and_err_to_stderr(self):
        out, errs = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errs):
            term.say("hello")
            term.say()
            term.err("problem")
        self.assertEqual((out.getvalue(), errs.getvalue()), ("hello\n\n", "problem\n"))

    def test_human_size_reads_like_the_download_bar_of_hub(self):
        for n in (0, 1, 1048575, 1048576, 123_456_789, 1073741823, 1073741824, 5_368_709_120, 64 * 1073741824):
            self.assertEqual(term.human_size(n), hub._human_size(n), n)
        self.assertEqual((term.human_size(2_000_000_000), term.human_size(900_000_000)), ("1.9 GB", "858 MB"))


class TestInstallLlamaLine(unittest.TestCase):
    """The one sentence for a missing llama.cpp: the OS's own launcher, the button's real label, no README step, and no
    promise of a button where the setup page shows none (rule 3: macOS without Homebrew gets steps, not a button)."""

    def test_the_launcher_is_the_one_of_the_system_asked_for(self):
        win = term.install_llama_line("Windows")
        self.assertIn("run scripts\\win\\launchpad.bat (it offers an Install llama.cpp button when it can install it here).", win)
        for system in ("Linux", "Darwin"):
            self.assertIn("run ./scripts/unix/launchpad.sh (it offers", term.install_llama_line(system))

    def test_the_sentence_never_tells_you_to_press_a_button_it_may_not_show(self):
        """llamaButton() renders only for offer.how download/brew (ui/setup/index.html); llama_install.offer() gives
        'manual' on macOS without Homebrew and on an unknown arch, and the page then shows steps."""
        for system in ("Windows", "Linux", "Darwin"):
            line = term.install_llama_line(system)
            with self.subTest(system=system):
                self.assertNotIn("press the", line)
                self.assertIn("or shows the steps", line)
                self.assertIn("when it can install it here", line)

    def test_term_and_ui_server_spell_the_launchers_alike(self):
        """term cannot import ui_server (layers), so the path rule exists twice; this keeps the copies equal."""
        import ui_server
        for system in ("Windows", "Linux", "Darwin"):
            with self.subTest(system=system):
                self.assertEqual(term.launchpad_launcher(system), ui_server.launcher(system, "launchpad"))

    def test_no_system_given_reads_this_one(self):
        with mock.patch.object(term.platform, "system", return_value="Windows"):
            self.assertEqual(term.install_llama_line(), term.install_llama_line("Windows"))

    def test_the_button_label_is_the_one_on_the_setup_page(self):
        page = (HERE.parent / "ui" / "setup" / "index.html").read_text(encoding="utf-8")
        self.assertIn('llamaButton("Install llama.cpp")', page)


if __name__ == "__main__":
    unittest.main()
