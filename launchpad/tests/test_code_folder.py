"""Tests for utils/code_folder.py: saving opencode.json into a folder the user typed, and opening a terminal there.

The browser cannot give a real path, so the user types the folder. Everything about that folder is untrusted data:
it is never put through a shell, a file is never overwritten, and nothing real is started in these tests (a fake
Popen and a fake `which`; rule 2).
"""
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import code_folder as cf  # noqa: E402

CONFIG = '{\n  "model": "launchpad/m",\n  "note": "\u00e9\u00e8 \\u2713"\n}\n'
START = "OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1 opencode"
WIN_START = '$env:OPENCODE_DISABLE_AUTOUPDATE="1"; $env:OPENCODE_DISABLE_MODELS_FETCH="1"; opencode'


class Folders(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        self.home = self.tmp / "home"
        self.project = self.tmp / "launchpad-checkout"
        self.work = self.home / "my-project"
        for d in (self.home, self.project, self.work, self.project / "sub"):
            d.mkdir(parents=True)

    def save(self, folder, text=CONFIG):
        return cf.save_config(str(folder), text, str(self.home), str(self.project))


class TestSaveConfig(Folders):
    def test_it_writes_the_text_exactly_as_given(self):
        r = self.save(self.work)
        self.assertEqual(r, {"ok": True, "path": str(self.work / "opencode.json")})
        self.assertEqual((self.work / "opencode.json").read_bytes(), CONFIG.encode("utf-8"))

    def test_it_never_changes_line_endings(self):
        self.save(self.work, "a\nb\n")
        self.assertEqual((self.work / "opencode.json").read_bytes(), b"a\nb\n")

    def test_an_existing_opencode_json_is_never_overwritten(self):
        (self.work / "opencode.json").write_text("mine", encoding="utf-8")
        r = self.save(self.work)
        self.assertNotIn("ok", r)
        self.assertIn("was not changed", r["error"])
        self.assertIn("by hand", r["error"])
        self.assertEqual((self.work / "opencode.json").read_text(encoding="utf-8"), "mine")

    def test_an_existing_opencode_jsonc_blocks_it_too(self):
        (self.work / "opencode.jsonc").write_text("// mine", encoding="utf-8")
        r = self.save(self.work)
        self.assertIn("opencode.jsonc", r["error"])
        self.assertFalse((self.work / "opencode.json").exists())
        self.assertEqual((self.work / "opencode.jsonc").read_text(encoding="utf-8"), "// mine")

    def test_a_file_made_in_a_race_is_not_overwritten(self):
        """The check and the write are two steps; the write is exclusive-create, so a file that appears between them
        (here: right after the check) is left as it is."""
        real = cf._exists_there

        def check_then_appear(folder):
            out = real(folder)
            (folder / "opencode.json").write_text("raced", encoding="utf-8")
            return out
        with unittest.mock.patch.object(cf, "_exists_there", check_then_appear):
            r = self.save(self.work)
        self.assertIn("was not changed", r["error"])
        self.assertEqual((self.work / "opencode.json").read_text(encoding="utf-8"), "raced")

    def test_a_dangling_symlink_named_opencode_json_is_not_written_through(self):
        target = self.tmp / "elsewhere.txt"
        try:
            (self.work / "opencode.json").symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("this computer cannot make symbolic links")
        self.assertIn("was not changed", self.save(self.work)["error"])
        self.assertFalse(target.exists())

    def test_the_folder_must_be_typed_absolute_and_exist(self):
        for bad in ("", "   ", "my-project", "./my-project", "~/my-project", "../x"):
            with self.subTest(folder=bad):
                self.assertIn("error", self.save(bad))
        self.assertIn("error", self.save(self.home / "nope"))
        (self.home / "afile").write_text("x", encoding="utf-8")
        self.assertIn("not a folder", self.save(self.home / "afile")["error"])
        self.assertFalse((self.home / "nope").exists(), "a missing folder is not made")

    def test_a_folder_that_is_not_text_is_refused(self):
        for bad in (None, 5, ["x"], "a\nb", "a\x00b"):
            with self.subTest(folder=bad):
                self.assertIn("error", cf.save_config(bad, CONFIG, str(self.home), str(self.project)))

    def test_the_home_folder_itself_is_refused_but_a_folder_in_it_is_fine(self):
        r = self.save(self.home)
        self.assertIn("home folder", r["error"])
        self.assertIn("project's own folder", r["error"], "it says what to do")
        self.assertFalse((self.home / "opencode.json").exists())
        self.assertIn("ok", self.save(self.work))

    def test_a_filesystem_root_is_refused(self):
        # The host's own root ("/" on macOS and Linux, "C:\\" on Windows): on Windows "/" has no drive, so on the
        # Python 3.14 this project needs it is not absolute (ntpath.isabs) and gets the "type it in full" refusal instead (see the next assertion).
        root = self.tmp.anchor
        r = cf.save_config(root, CONFIG, str(self.home), str(self.project))
        self.assertIn("top of a drive", r["error"])
        other = "C:\\" if root == "/" else "/"
        r = cf.save_config(other, CONFIG, str(self.home), str(self.project))
        self.assertIn("error", r)

    def test_the_launchpad_folder_and_everything_in_it_is_refused(self):
        for folder in (self.project, self.project / "sub"):
            with self.subTest(folder=folder):
                r = self.save(folder)
                self.assertIn("local-ai-launchpad", r["error"])
                self.assertFalse((folder / "opencode.json").exists())

    def test_a_path_that_reaches_the_launchpad_folder_through_dots_is_refused(self):
        r = self.save(str(self.work) + "/../../launchpad-checkout")
        self.assertIn("local-ai-launchpad", r["error"])

    def test_a_link_into_the_launchpad_folder_is_refused(self):
        link = self.work / "link"
        try:
            link.symlink_to(self.project, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("this computer cannot make symbolic links")
        self.assertIn("local-ai-launchpad", self.save(link)["error"])
        self.assertFalse((self.project / "opencode.json").exists())

    def test_an_unwritable_folder_says_so_plainly(self):
        with unittest.mock.patch("builtins.open", side_effect=PermissionError("denied")):
            r = self.save(self.work)
        self.assertIn("Could not write", r["error"])
        self.assertFalse((self.work / "opencode.json").exists())


class TestExampleFolder(unittest.TestCase):
    def test_it_is_made_of_nothing_user_specific(self):
        self.assertEqual(cf.example_folder("Linux"), "/home/you/my-project")
        self.assertEqual(cf.example_folder("Darwin"), "/Users/you/my-project")
        self.assertEqual(cf.example_folder("Windows"), "C:\\Users\\you\\my-project")


def found(*names):
    return lambda n: ("/found/" + n) if n in names else ""


class TestTerminalArgv(unittest.TestCase):
    def test_macos_uses_osascript_and_quotes_for_applescript_and_the_shell(self):
        argv, looked = cf.terminal_argv("Darwin", "/Users/me/my project", START, found("osascript"))
        self.assertEqual(argv[:2], ["/found/osascript", "-e"])
        self.assertEqual(argv[2], 'tell application "Terminal" to do script '
                                  '"cd \'/Users/me/my project\' && ' + START + '"')
        self.assertEqual(argv[3:], ["-e", 'tell application "Terminal" to activate'])
        self.assertEqual(looked, [])

    def test_macos_without_osascript_says_what_it_looked_for(self):
        argv, looked = cf.terminal_argv("Darwin", "/Users/me/p", START, found())
        self.assertIsNone(argv)
        self.assertEqual(looked, ["osascript"])

    def test_macos_hostile_folder_names_stay_data(self):
        for name in ('x"; rm -rf ~; "', "$(id)", "it's", "back\\slash", "`id`"):
            with self.subTest(name=name):
                folder = "/Users/me/" + name
                argv, _ = cf.terminal_argv("Darwin", folder, START, found("osascript"))
                script = argv[2]
                prefix, suffix = 'tell application "Terminal" to do script "', '"'
                self.assertTrue(script.startswith(prefix) and script.endswith(suffix), script)
                inner = script[len(prefix):-len(suffix)]
                # undo AppleScript's string escaping, then the shell sees exactly one quoted word after `cd`
                shell = inner.replace('\\"', '"').replace("\\\\", "\\")
                import shlex
                words = shlex.split(shell.split(" && ")[0])
                self.assertEqual(words, ["cd", folder])
                self.assertTrue(shell.endswith(" && " + START), shell)
                self.assertEqual(len(argv), 5, "the folder is inside the one script text, not another argument")

    def test_linux_picks_the_first_terminal_found_in_a_fixed_order_and_runs_bash(self):
        inner = ["bash", "-lc", f"cd /home/me/p && {START}; exec bash"]
        cases = (("x-terminal-emulator", ["/found/x-terminal-emulator", "-e"]),
                 ("gnome-terminal", ["/found/gnome-terminal", "--"]),
                 ("konsole", ["/found/konsole", "-e"]),
                 ("xfce4-terminal", ["/found/xfce4-terminal", "-x"]),
                 ("xterm", ["/found/xterm", "-e"]))
        for i, (name, head) in enumerate(cases):
            with self.subTest(terminal=name):
                argv, looked = cf.terminal_argv("Linux", "/home/me/p", START, found(name))
                self.assertEqual(argv, head + inner)
                self.assertEqual(looked, [c[0] for c in cases[:i]], "every program it looked for and missed")

    def test_linux_prefers_the_earlier_one_when_several_exist(self):
        argv, looked = cf.terminal_argv("Linux", "/p", START, found("xterm", "konsole"))
        self.assertEqual(argv[0], "/found/konsole")
        self.assertEqual(looked, ["x-terminal-emulator", "gnome-terminal"])

    def test_linux_none_found_lists_them_all(self):
        argv, looked = cf.terminal_argv("Linux", "/p", START, found())
        self.assertIsNone(argv)
        self.assertEqual(looked, ["x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal", "xterm"])

    def test_linux_hostile_folder_names_stay_one_word(self):
        import shlex
        for name in ('x"; rm -rf ~; "', "$(id)", "it's", "a b", "`id`", "-rf"):
            with self.subTest(name=name):
                folder = "/home/me/" + name
                argv, _ = cf.terminal_argv("Linux", folder, START, found("xterm"))
                self.assertEqual(argv[:5], ["/found/xterm", "-e", "bash", "-lc", argv[4]])
                self.assertEqual(len(argv), 5)
                words = shlex.split(argv[4].split(" && ")[0])
                self.assertEqual(words, ["cd", folder])
                self.assertTrue(argv[4].endswith(" && " + START + "; exec bash"), argv[4])

    def test_windows_uses_powershell_found_then_pwsh(self):
        argv, looked = cf.terminal_argv("Windows", "C:\\Users\\me\\p", WIN_START, found("powershell", "pwsh"))
        self.assertEqual(argv, ["/found/powershell", "-NoExit", "-Command",
                                "Set-Location -LiteralPath 'C:\\Users\\me\\p'; " + WIN_START])
        self.assertEqual(looked, [])
        argv, looked = cf.terminal_argv("Windows", "C:\\p", WIN_START, found("pwsh"))
        self.assertEqual(argv[0], "/found/pwsh")
        self.assertEqual(looked, ["powershell"])
        argv, looked = cf.terminal_argv("Windows", "C:\\p", WIN_START, found())
        self.assertIsNone(argv)
        self.assertEqual(looked, ["powershell", "pwsh"])

    def test_windows_quotes_are_doubled_so_the_folder_stays_a_string(self):
        for name, want in (("it's", "'C:\\it''s'"), ("a'; calc; '", "'C:\\a''; calc; '''"),
                           ("\u2018x\u2019", "'C:\\\u2018\u2018x\u2019\u2019'"), ("$(id) `x`", "'C:\\$(id) `x`'")):
            with self.subTest(name=name):
                argv, _ = cf.terminal_argv("Windows", "C:\\" + name, WIN_START, found("powershell"))
                self.assertEqual(argv[3], f"Set-Location -LiteralPath {want}; {WIN_START}")

    def test_the_start_command_is_the_one_given_never_built_from_the_folder(self):
        argv, _ = cf.terminal_argv("Linux", "/p; opencode", START, found("xterm"))
        self.assertEqual(argv[4].count("opencode"), 2, "the folder name, quoted, plus the start command")


class OpenTerminal(Folders):
    def setUp(self):
        super().setUp()
        (self.work / "opencode.json").write_text(CONFIG, encoding="utf-8")
        p = unittest.mock.patch.object(cf.subprocess, "Popen")
        self.popen = p.start()
        self.addCleanup(p.stop)

    def open(self, folder=None, system="Linux", which=None, start=START):
        return cf.open_terminal(system, str(folder or self.work), start, which or found("xterm"),
                                str(self.home), str(self.project))


class TestOpenTerminal(OpenTerminal):
    def test_it_starts_the_terminal_as_a_list_in_the_folder_with_nothing_attached(self):
        r = self.open()
        self.assertEqual((r["ok"], r["program"]), (True, "xterm"))
        self.assertIn(START, r["cmd"])
        (argv,), kw = self.popen.call_args
        self.assertIsInstance(argv, list)
        self.assertEqual(argv[:2], ["/found/xterm", "-e"])
        self.assertEqual(kw["cwd"], str(self.work))
        for k in ("stdin", "stdout", "stderr"):
            self.assertIs(kw[k], cf.subprocess.DEVNULL, k)
        self.assertNotIn("shell", kw)
        self.assertTrue(kw["start_new_session"])
        self.assertNotIn("creationflags", kw)

    def test_on_windows_the_terminal_gets_its_own_console(self):
        with unittest.mock.patch.object(cf.subprocess, "CREATE_NEW_CONSOLE", 16, create=True):
            r = self.open(system="Windows", which=found("powershell"), start=WIN_START)
        self.assertTrue(r["ok"])
        kw = self.popen.call_args.kwargs
        self.assertEqual(kw["creationflags"], 16)
        self.assertNotIn("start_new_session", kw)

    def test_it_needs_opencode_json_there_first(self):
        (self.work / "opencode.json").unlink()
        r = self.open()
        self.assertIn("Save opencode.json there first", r["error"])
        self.popen.assert_not_called()

    def test_opencode_jsonc_counts(self):
        (self.work / "opencode.json").unlink()
        (self.work / "opencode.jsonc").write_text("{}", encoding="utf-8")
        self.assertTrue(self.open()["ok"])

    def test_the_same_folder_rules_apply(self):
        for folder in (self.home, self.project, "relative", "/", self.home / "nope"):
            with self.subTest(folder=str(folder)):
                self.assertIn("error", self.open(folder))
        self.popen.assert_not_called()

    def test_no_terminal_found_starts_nothing_and_says_what_was_looked_for(self):
        r = self.open(which=found())
        self.assertIn("xterm", r["error"])
        self.assertIn("gnome-terminal", r["error"])
        self.popen.assert_not_called()

    def test_a_terminal_that_will_not_start_is_an_error_not_a_crash(self):
        self.popen.side_effect = OSError("no")
        self.assertIn("Could not start", self.open()["error"])

    def test_hostile_folder_names_are_one_argument_and_are_still_data(self):
        # A double quote cannot be in a Windows folder name, so there the shell-breaking name uses a single quote.
        breaker = "x'; Remove-Item -Recurse ~; '" if os.name == "nt" else 'x"; rm -rf ~; "'
        for name in (breaker, "$(id)", "it's"):
            with self.subTest(name=name):
                d = self.home / name
                d.mkdir()
                (d / "opencode.json").write_text("{}", encoding="utf-8")
                self.popen.reset_mock()
                self.assertTrue(self.open(d)["ok"])
                (argv,), kw = self.popen.call_args
                self.assertEqual(len(argv), 5)
                self.assertEqual(kw["cwd"], str(d))

    def test_all_three_systems_start_something(self):
        for system, names, start in (("Darwin", ("osascript",), START), ("Linux", ("konsole",), START),
                                     ("Windows", ("powershell",), WIN_START)):
            with self.subTest(system=system):
                self.popen.reset_mock()
                self.assertTrue(self.open(system=system, which=found(*names), start=start)["ok"])
                self.assertEqual(self.popen.call_count, 1)


class TestTerminalProgram(unittest.TestCase):
    def test_it_names_the_program_or_what_it_looked_for(self):
        self.assertEqual(cf.terminal_program("Linux", found("konsole")), ("konsole", ["x-terminal-emulator", "gnome-terminal"]))
        self.assertEqual(cf.terminal_program("Darwin", found("osascript")), ("Terminal", []))
        self.assertEqual(cf.terminal_program("Windows", found("pwsh")), ("pwsh", ["powershell"]))
        self.assertEqual(cf.terminal_program("Windows", found()), ("", ["powershell", "pwsh"]))


if __name__ == "__main__":
    unittest.main()
