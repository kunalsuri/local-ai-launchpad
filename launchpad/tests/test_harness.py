"""Tests of the test harness itself: the rules that keep the project test-driven.

  * every module in utils/ has a tests/test_<module>.py
  * every HTTP route the setup page's server exposes is exercised by some test
  * every launcher exists for Windows, macOS and Linux
  * all sources compile without SyntaxWarning / invalid-escape warnings (a bad regex is a bug)
  * the runner (tests/run.py), the CI workflow and the written workflow (tests/README.md) exist and agree
If you add a feature and one of these fails, that is the point: write its tests (first).
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = ROOT.parent      # the repository: launchers, README, .github (ROOT is launchpad/)
UTILS = sorted((ROOT / "utils").glob("*.py"))
TESTS = sorted(HERE.glob("test_*.py"))


def source(path):
    return Path(path).read_text(encoding="utf-8")


class TestAppInstallerCredentials(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("app_install", ROOT / "scripts" / "lib" / "app_install.py")
        self.installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.installer)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "secret"

    def test_creation_is_exclusive_and_owner_only_from_the_start(self):
        with unittest.mock.patch.object(self.installer.os, "open", wraps=os.open) as open_file:
            self.installer.write_once(self.path, "first")
            open_file.assert_called_once_with(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        self.installer.write_once(self.path, "second")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "first\n")

    def test_rejects_unfinished_or_unusable_credentials(self):
        for contents in (b"", b"partial", b"\n", b"first\nsecond\n", b"\xff\n"):
            with self.subTest(contents=contents):
                self.path.write_bytes(contents)
                with self.assertRaisesRegex(OSError, "secret"):
                    self.installer.write_once(self.path, "replacement")
                self.assertEqual(self.path.read_bytes(), contents)

    def test_rejects_directories_as_credentials(self):
        self.path.mkdir()
        with self.assertRaisesRegex(OSError, "secret"):
            self.installer.write_once(self.path, "replacement")


class TestEveryModuleHasTests(unittest.TestCase):
    def test_each_utils_module_has_a_test_file(self):
        for mod in UTILS:
            self.assertTrue((HERE / f"test_{mod.stem}.py").is_file(), f"utils/{mod.name} has no tests/test_{mod.stem}.py")

    def test_each_test_file_really_contains_tests(self):
        for path in TESTS:
            tree = ast.parse(source(path))
            tests = [n for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and
                     any(isinstance(b, (ast.Attribute, ast.Name)) for b in c.bases)
                     for n in c.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
            self.assertTrue(tests, f"{path.name} defines no test methods")

    def test_every_api_route_is_exercised(self):
        routes = set(re.findall(r'"(/api/[a-z_/-]+)"', source(ROOT / "utils" / "ui_server.py")))
        self.assertTrue(routes, "found no routes - did the server change shape?")
        tests = "\n".join(source(p) for p in TESTS if p.name != "test_harness.py")
        for route in sorted(routes):
            self.assertIn(route, tests, f"no test mentions {route}")

    @staticmethod
    def routes_without_token(code):
        """Line numbers of every `Route(...)` call in `code` that does not spell out `token=`."""
        calls = [n for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == "Route"]
        return calls, [c.lineno for c in calls if not any(k.arg == "token" for k in c.keywords)]

    def test_every_route_declares_its_token_rule_explicitly(self):
        """A4: which requests need X-LP-Token is part of each route, never a default and never a separate list."""
        calls, missing = self.routes_without_token(source(ROOT / "utils" / "ui_server.py"))
        self.assertGreaterEqual(len(calls), 30, "found no route table in ui_server.py - did the server change shape?")
        self.assertEqual(missing, [], "these Route(...) calls have no token=")

    def test_a_route_without_token_is_caught(self):
        """Show the check above bites: a route added the old, forgetful way is reported."""
        calls, missing = self.routes_without_token(
            'ROUTES = {("GET", "/api/a"): Route(f, token=True), ("GET", "/api/b"): Route(f)}\n')
        self.assertEqual((len(calls), missing), (2, [1]))

    def test_no_route_that_changes_state_opts_out_of_the_token(self):
        """A4: every POST, and every GET that asks the network or writes a cache (`effects=True`), needs the token
        (True, or a rule on the query). Only a read-only GET may say token=False."""
        sys.path.insert(0, str(ROOT / "utils"))
        try:
            import ui_server
        finally:
            sys.path.remove(str(ROOT / "utils"))
        self.assertTrue(ui_server.ROUTES)
        for (method, path), route in ui_server.ROUTES.items():
            with self.subTest(route=f"{method} {path}"):
                self.assertIn(method, ("GET", "POST"))
                self.assertTrue(isinstance(route.token, bool) or callable(route.token))
                if method == "POST" or route.effects:
                    self.assertIsNot(route.token, False, "changes state or asks the network but needs no token")
                if method == "POST":
                    self.assertIs(route.token, True)

    def test_skips_are_few_and_explained(self):
        skips = []
        for path in TESTS:
            for node in ast.walk(ast.parse(source(path))):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr.startswith("skip") and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "unittest"):
                    reason = node.args[-1] if node.args else None
                    ok = isinstance(reason, ast.Constant) and isinstance(reason.value, str) and len(reason.value) >= 8
                    self.assertTrue(ok, f"{path.name}:{node.lineno} a skip needs a written reason")
                    skips.append((path.name, node.lineno))
        # node missing, POSIX bits, no git checkout, no playwright, plus two whole classes for the bootstrap: the one that
        # needs bash and symlinks (POSIX only) and the one that needs cmd.exe (Windows only). Each runs on the OS that has it.
        self.assertLessEqual(len(skips), 6, skips)


class TestLaunchers(unittest.TestCase):
    def test_every_unix_launcher_has_windows_and_mac_siblings(self):
        stems = {p.stem for ext in (".sh", ".bat", ".command") for p in REPO.glob(f"*{ext}")}
        self.assertEqual(stems, {"launchpad"}, "one launcher per OS; serve, setup, radar, detect and app are words after it")
        for name in ("launchpad.sh", "launchpad.bat", "launchpad.command"):
            self.assertTrue((REPO / name).is_file(), f"{name} missing from the repository root")
        self.assertFalse((ROOT / "scripts" / "win").exists() or (ROOT / "scripts" / "unix").exists(),
                         "launchers live in the repository root; launchpad/scripts holds the bootstrap and dev-setup only")

    def test_the_app_word_runs_external_apps_and_passes_the_rest_on(self):
        """`launchpad app list|install|start ...` runs utils/external_apps.py on the project Python, like the other
        words. Checked on the launcher text, so it holds before and after the module exists."""
        bat = source(REPO / "launchpad.bat")
        # Windows: the batch file hands every argument to scripts/lib/dispatch.py (cmd re-splits %2 .. %9), which maps
        # the word (TestLauncherArguments checks its list against launchpad.sh's).
        self.assertIn('"app": "external_apps.py"', source(ROOT / "scripts" / "lib" / "dispatch.py"))
        for path in (REPO / "launchpad.sh",):
            text = source(path)
            self.assertRegex(text, r"(?m)^\s*app\)\s+shift; TOOL=external_apps\.py ;;\s*$", f"{path.name}: no app word")
        self.assertIn("launchpad.sh app ", source(REPO / "launchpad.sh"), "the header lists the word")
        self.assertIn("launchpad.bat app", bat, "the header lists the word")
        self.assertIn("launchpad.sh", source(REPO / "launchpad.command"), "the mac launcher passes every word on to the unix one")

    def test_mac_launcher_that_pauses_returns_the_tools_exit_status(self):
        """A `read` after the tool would make the launcher return read's status, so a failed --strict check would
        look like success. The mac launcher only execs the unix one (no prompt, so nothing can replace the
        status) and passes every argument on."""
        text = source(REPO / "launchpad.command")
        self.assertNotIn("read ", text)
        self.assertRegex(text, r'(?m)^exec .*launchpad\.sh" "\$@"\s*$')

    @unittest.skipUnless((REPO / ".git").exists() and shutil.which("git"), "not a git checkout: modes live in the index")
    def test_unix_and_mac_launchers_are_executable_in_git(self):
        """A launcher committed as 100644 says "Permission denied" from the shell and does not run when
        double-clicked on macOS. The mode is read from git's index, not the file system, so this holds on Windows
        checkouts too (core.fileMode=false). The skip looks for .git at the repository root (REPO), not in launchpad/
        (ROOT), or this test would skip everywhere and a Windows commit could drop both modes unseen."""
        listing = subprocess.run(["git", "ls-files", "-s", "--", "launchpad.sh", "launchpad.command"], cwd=str(REPO),
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(listing.returncode, 0, listing.stderr)
        modes = {line.split("\t", 1)[1]: line.split()[0] for line in listing.stdout.splitlines()}
        launchers = [p for p in modes if p.endswith((".sh", ".command"))]
        self.assertTrue(launchers)
        for path in launchers:
            self.assertEqual(modes[path], "100755", f"{path} is not executable: git update-index --chmod=+x {path}")

    def test_the_mode_check_runs_in_every_git_checkout(self):
        """In a git checkout the mode check above must run, not skip: its skip once looked for .git in the wrong
        folder and was taken everywhere (CI included), so the check passed by never running."""
        if not ((REPO / ".git").exists() and shutil.which("git")):
            return
        check = TestLaunchers.test_unix_and_mac_launchers_are_executable_in_git
        self.assertFalse(getattr(check, "__unittest_skip__", False), "the launcher mode check skips in a git checkout")

    def test_launchers_only_start_python_utils(self):
        for sh in REPO.glob("*.sh"):
            text = source(sh)
            self.assertTrue(text.startswith("#!/usr/bin/env bash"), sh.name)

    def test_unix_and_mac_launchers_have_lf_line_endings(self):
        for path in sorted(list(REPO.glob("*.sh")) + list(REPO.glob("*.command"))):
            self.assertNotIn(b"\r", path.read_bytes(), f"{path.name} has CRLF line endings")


def code_lines(path):
    """Executable lines of a launcher: no blanks, no comments."""
    out = []
    for line in source(path).replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if s and not s.startswith("#") and not s.lower().startswith(("rem ", "::", "@echo off")):
            out.append(s)
    return out


class TestServeMenuSplitModels(unittest.TestCase):
    """A split model (-00001-of-00003.gguf ...) is ONE model that loads from its first part. The serve menu
    must list it once, and never list its other parts or a set that is missing a part."""

    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.models = self.tmp / "models"
        self.models.mkdir()
        for name in ("a-Q4_K_M-00001-of-00002.gguf", "a-Q4_K_M-00002-of-00002.gguf", "b-Q4_K_M.gguf",
                     "c-Q4_K_M-00001-of-00003.gguf", "c-Q4_K_M-00003-of-00003.gguf", "mmproj-b.gguf"):
            (self.models / name).write_bytes(b"x" * 1000)
        # A stand-in llama-server: --help lists --mmproj and --ctx-size (as real builds do); anything else prints its
        # arguments. The settings file is this test's own, never the developer's .launchpad-state.
        self.state = self.tmp / "state"
        self.write_server()
        # A free port of this test's own, never the default 8080: with the guard on, serve binds PORT, so 8080 held by
        # anything else (a llama-server the developer runs, another suite) failed this class (rule 2).
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]

    def write_server(self, extras=False):
        """The stand-in llama-server. extras: its --help also lists --spec-type (with ngram-mod) and --reasoning-budget."""
        lines = ["-mm,   --mmproj FILE      path to a multimodal projector file",
                 "-c,    --ctx-size N      size of the prompt context"]
        if extras:
            lines += ["--spec-type none,ngram-simple,ngram-mod      types of speculative decoding to use",
                      "--reasoning-budget N      token budget for thinking"]
        if sys.platform == "win32":
            self.server = self.tmp / "llama-server.cmd"
            body = "".join(f"  echo {line}\r\n" for line in lines)
            self.server.write_text('@echo off\r\nif "%~1"=="--help" (\r\n' + body + '  exit /b 0\r\n)\r\necho SERVED %*\r\n',
                                   encoding="utf-8")
        else:
            self.server = self.tmp / "llama-server"
            echoes = "; ".join(f'echo "{line}"' for line in lines)
            self.server.write_text('#!/bin/sh\nif [ "$1" = "--help" ]; then ' + echoes + '; exit 0; fi\necho SERVED "$@"\n',
                                   encoding="utf-8")
            self.server.chmod(0o755)

    def serve(self, choice, ui="default", stdin_extra="", cwd=None, **extra_env):
        cmd = [sys.executable, str(ROOT / "utils" / "serve.py")]     # the launchers only start this
        env = dict(os.environ, MODELS_DIR=str(self.models), LLAMA_SERVER=str(self.server), KILL_EXISTING="0",
                   OPEN_BROWSER="0", CHECK_DAYS="0", UI=ui, EXTRA_ARGS="", STATE_FILE=str(self.state), LP_ALLOW_LAN="",
                   LP_GUARD="0", LP_GUARD_LOG=str(self.tmp / "guard.log"),   # most tests look at the plain command
                   PORT=str(self.port))
        env.update(extra_env)
        return subprocess.run(cmd, input=f"{choice}\n{stdin_extra}", env=env, capture_output=True, text=True,
                              timeout=120, cwd=cwd)

    def served(self, choice, ui="default", stdin_extra="", cwd=None, **extra_env):
        done = self.serve(choice, ui, stdin_extra, cwd, **extra_env)
        return done.returncode, (done.stdout + done.stderr)

    def test_a_vision_projector_is_loaded_with_its_model_and_never_listed_as_one(self):
        """The setup page saves a projector under a repo-prefixed name when the plain name is taken. Both names
        are projectors, never models; the one from the model's own repo (.source) is passed with --mmproj."""
        proj = self.models / "o--R-GGUF--mmproj-model-f16.gguf"
        proj.write_bytes(b"p")
        for f in (proj, self.models / "b-Q4_K_M.gguf"):
            (self.models / (f.name + ".source")).write_text("o/R-GGUF", encoding="utf-8")
        rc, out = self.served(3)
        self.assertIn("Invalid model choice", out, "the prefixed projector must not be listed as a model")
        _, out = self.served(2)
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertIn("--mmproj", served)
        # Compare files, not spellings: PowerShell expands Windows' short temp names (RUNNER~1 -> runneradmin).
        given = served.split("--mmproj", 1)[1].split()[0]
        self.assertTrue(os.path.samefile(given, proj), served)
        _, out = self.served(1)
        self.assertNotIn("--mmproj", next(line for line in out.splitlines() if "SERVED" in line),
                         "a model from another repo does not get this projector")

    def test_the_server_listens_on_this_computer_only(self):
        """Same command as the setup page (chat_server.command): --host 127.0.0.1 is always passed."""
        _, out = self.served(2)
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertIn(f"--host 127.0.0.1 --port {self.port}", served)
        _, out = self.served(2, PORT="")     # no PORT: the documented default (the guard is off, so nothing binds it)
        self.assertIn("--host 127.0.0.1 --port 8080", next(line for line in out.splitlines() if "SERVED" in line))

    def test_unsafe_extra_args_are_refused_with_the_reason(self):
        """Parity with chat_server.unsafe_extra: a network --host (unless LP_ALLOW_LAN=1) and flags that make
        llama-server download by itself stop the launcher before anything starts, with a non-zero status."""
        for extra in ("--host 0.0.0.0", "--host=192.168.1.5", "-hf org/model", "--model-url x",
                      "--model_url x", "--hf_repo=org/model"):      # llama.cpp reads _ as - in long options
            with self.subTest(extra=extra):
                rc, out = self.served(2, EXTRA_ARGS=extra)
                self.assertNotIn("SERVED", out)
                self.assertNotEqual(rc, 0)
                self.assertIn("EXTRA_ARGS", out)
        rc, out = self.served(2, EXTRA_ARGS="--host 0.0.0.0", LP_ALLOW_LAN="1")
        self.assertIn("SERVED", out)
        rc, out = self.served(2, EXTRA_ARGS="-t 4 --host=localhost")
        self.assertTrue(next(line for line in out.splitlines() if "SERVED" in line).rstrip().endswith("-t 4 --host=localhost"))

    def test_extra_args_outside_the_allowlist_are_refused_unless_any_args_is_on(self):
        """Parity with chat_server.unsafe_extra: an allowlist of llama-server flags. LP_ALLOW_ANY_ARGS=1 lifts it, but
        never the download refusal or the --host rule."""
        for extra, flag in (("--path /tmp", "--path"), ("--path=/tmp", "--path"), ("-m other.gguf", "-m"),
                            ("--api-key k", "--api-key"), ("--ssl_key_file k", "--ssl-key-file"),
                            ("--tools all", "--tools"), ("-t 4 --mcp-servers-json x", "--mcp-servers-json"),
                            ("--made-up-flag", "--made-up-flag")):
            with self.subTest(extra=extra):
                rc, out = self.served(2, EXTRA_ARGS=extra)
                self.assertNotIn("SERVED", out)
                self.assertNotEqual(rc, 0)
                self.assertIn("LP_ALLOW_ANY_ARGS=1", out)
                self.assertIn(f"contains {flag}", out)
        for extra in ("-t 4 -c 2048 --temp 0.7 --seed -1 -lm mmap+mlock", "--ctx_size 2048 --flash-attn=on"):
            with self.subTest(extra=extra):
                rc, out = self.served(2, EXTRA_ARGS=extra)
                self.assertIn("SERVED", out)
                self.assertEqual(rc, 0)
        rc, out = self.served(2, EXTRA_ARGS="--path /tmp -t 4", LP_ALLOW_ANY_ARGS="1")
        self.assertTrue(next(line for line in out.splitlines() if "SERVED" in line).rstrip().endswith("--path /tmp -t 4"))
        for extra, env in (("-hf org/model", {}), ("--mmproj-url x", {}), ("--host 0.0.0.0", {})):
            with self.subTest(extra=extra, still_refused=True):
                rc, out = self.served(2, EXTRA_ARGS=extra, LP_ALLOW_ANY_ARGS="1", **env)
                self.assertNotIn("SERVED", out)
                self.assertNotEqual(rc, 0)

    def test_extra_args_are_passed_exactly_as_checked(self):
        """No second expansion at launch: with a file named --host in the folder, "--h*" must not become --host."""
        here = self.models.parent / "cwd"
        here.mkdir()
        (here / "--host").write_text("", encoding="utf-8")
        rc, out = self.served(2, cwd=str(here), EXTRA_ARGS="--h* 0.0.0.0", LP_ALLOW_ANY_ARGS="1")
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertTrue(served.rstrip().endswith("--h* 0.0.0.0"), served)
        rc, out = self.served(2, cwd=str(here), EXTRA_ARGS="-t *")        # an allowed flag with a glob as its value
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertTrue(served.rstrip().endswith("-t *"), served)

    def test_the_settings_saved_for_a_model_are_used_before_extra_args(self):
        """The setup page remembers a model's settings; the serve scripts ask model_setup.py --profile-args for them
        (one argument per line, already checked against this llama-server's --help)."""
        self.state.write_text('chat_profiles={"b-Q4_K_M.gguf": {"preset": "short", "ctx": 6000}}\n', encoding="utf-8")
        _, out = self.served(2)
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertTrue(served.rstrip().endswith(f"--port {self.port} -c 6000"), served)
        _, out = self.served(1)
        self.assertNotIn(" -c ", next(line for line in out.splitlines() if "SERVED" in line), "only for that model")

    def test_the_extras_saved_for_a_model_reach_llama_server_before_extra_args(self):
        """n-gram speculation and the thinking limit are remembered with the preset. The launcher passes them only
        when this llama-server lists the flags; a build that does not still gets the rest (the context length)."""
        self.state.write_text('chat_profiles={"b-Q4_K_M.gguf": {"preset": "short", "ctx": 6000, "spec": true, '
                              '"think": "short"}}\n', encoding="utf-8")
        _, out = self.served(2)
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertTrue(served.rstrip().endswith(f"--port {self.port} -c 6000"), served)
        self.assertNotIn("--spec-type", served, "this stand-in's --help does not list it: not passed (rule 3)")
        self.assertNotIn("--reasoning-budget", served)
        self.write_server(extras=True)
        rc, out = self.served(2)
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertTrue(served.rstrip().endswith(f"--port {self.port} -c 6000 --spec-type ngram-mod --reasoning-budget 1024"), served)
        self.assertEqual(rc, 0)
        _, out = self.served(1)
        self.assertNotIn("--spec-type", out, "only for that model")

    def test_each_interface_serves_its_own_folder(self):
        """UI=tasks / UI=translation serve that page with --path; the default serves llama.cpp's own chat."""
        for ui, folder in (("tasks", "tasks"), ("translation", "translation")):
            with self.subTest(ui=ui):
                _, out = self.served(2, ui)
                served = next(line for line in out.splitlines() if "SERVED" in line)
                self.assertIn("--path", served)
                self.assertTrue(served.rstrip().endswith(str(ROOT / "ui" / folder)) or str(ROOT / "ui" / folder) in served, served)
        _, out = self.served(2)
        self.assertNotIn("--path", next(line for line in out.splitlines() if "SERVED" in line))

    def test_the_model_starts_behind_the_guard_unless_it_is_turned_off(self):
        """Python is there (this test runs on it) and LP_GUARD is not 0: the launcher runs utils/guard_run.py, which
        starts llama-server on a private port of its own. LP_GUARD=0 starts llama-server as before and says the guard
        is off (one line, with the reason)."""
        rc, out = self.served(2, LP_GUARD="1")
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertEqual(rc, 0, out)
        self.assertIn("--host 127.0.0.1 --port ", served)
        self.assertNotIn(f"--port {self.port}", served, "llama-server is on a private port; the guard answers on PORT")
        self.assertIn("-m ", served)
        self.assertNotIn("guard is OFF", out)
        rc, out = self.served(2, LP_GUARD="0")
        self.assertIn(f"--port {self.port}", next(line for line in out.splitlines() if "SERVED" in line))
        self.assertEqual(len([x for x in out.splitlines() if "guard is OFF" in x]), 1, out)
        self.assertIn("LP_GUARD=0", out)

    def test_a_missing_llama_server_points_at_the_setup_page(self):
        """No llama-server anywhere: serve says where it looked and gives the one sentence every program uses
        (the setup page's Install llama.cpp button, started by the launcher), and still exits 1 (rule 7)."""
        if (ROOT / "bin" / "llama-server").exists() or (ROOT / "bin" / "llama-server.exe").exists():
            self.skipTest("this checkout has its own bin/llama-server, so serve would find it")
        empty = self.tmp / "empty-path"
        empty.mkdir()
        home = self.tmp / "home"
        home.mkdir()
        env = dict(os.environ, PATH=str(empty), HOME=str(home), USERPROFILE=str(home), MODELS_DIR=str(self.models),
                   UI="default", LP_GUARD="0", EXTRA_ARGS="", OPEN_BROWSER="0", CHECK_DAYS="0", STATE_FILE=str(self.state))
        env.pop("LLAMA_SERVER", None)
        done = subprocess.run([sys.executable, str(ROOT / "utils" / "serve.py")], input="2\n", env=env,
                              capture_output=True, text=True, timeout=60)
        out = done.stdout + done.stderr
        self.assertEqual(done.returncode, 1, out)
        self.assertIn("Could not find llama-server.", out)
        self.assertIn("Looked in:", out)
        import term
        # serve.py runs in a child process, which a --as persona does not reach: the sentence names the launcher of
        # the OS the child really runs on (sys.platform is never faked), not the persona's platform.system().
        child_os = {"win32": "Windows", "darwin": "Darwin"}.get(sys.platform, "Linux")
        self.assertIn(term.install_llama_line(child_os), out)
        self.assertNotIn("README step", out)

    def test_serve_runs_through_the_launchers_on_the_project_python(self):
        """The launchers hold no logic: they go through the bootstrap and start utils/serve.py. There is no second copy
        of the menu, the projector pairing or the guard rules."""
        dispatch = source(ROOT / "scripts" / "lib" / "dispatch.py")      # launchpad.bat's word -> tool map
        for path in (REPO / "launchpad.sh", REPO / "launchpad.bat"):
            text = source(path)
            with self.subTest(script=path.name):
                self.assertIn("bootstrap.", text)
                self.assertIn("serve.py", text + (dispatch if path.suffix == ".bat" else ""))
                self.assertLess(len(code_lines(path)), 30, "a dispatcher, not a program")
        self.assertFalse((ROOT / "scripts" / "serve.ps1").exists(), "serve.ps1 was the same program written twice")

    def test_a_network_host_runs_without_the_guard_and_says_so(self):
        """LP_ALLOW_LAN=1 with a --host other than this computer: llama-server would listen on the network behind a key
        nobody has while the guard listens on 127.0.0.1 only. The launcher starts llama-server as it was asked and says
        the guard is off, in one line."""
        rc, out = self.served(2, LP_GUARD="1", LP_ALLOW_LAN="1", EXTRA_ARGS="--host 0.0.0.0")
        self.assertIn("SERVED", out)
        served =next(line for line in out.splitlines() if "SERVED" in line)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"--port {self.port}", served, "llama-server is on the port asked for, with no private port")
        self.assertIn("--host 0.0.0.0", served)
        lines = [x for x in out.splitlines() if "guard is OFF" in x]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("The guard is OFF: LP_ALLOW_LAN serves the model to your network directly.", lines[0])
        rc, out = self.served(2, LP_GUARD="1", LP_ALLOW_LAN="1", EXTRA_ARGS="--host=localhost")
        self.assertNotIn("guard is OFF", out, "a loopback host keeps the guard")

    def test_the_interface_menu_offers_tasks(self):
        _, out = self.served(2, ui="", stdin_extra="3\n")
        served = next(line for line in out.splitlines() if "SERVED" in line)
        self.assertIn(str(ROOT / "ui" / "tasks"), served)

    def test_first_part_of_a_complete_set_is_listed_once(self):
        _, out = self.served(1)
        self.assertIn("a-Q4_K_M-00001-of-00002.gguf", out)

    def test_other_parts_and_incomplete_sets_are_not_models(self):
        _, out = self.served(2)
        self.assertIn("b-Q4_K_M.gguf", out, "the second entry is the next real model, not the second part")
        self.assertIn("SERVED", out)
        rc, out = self.served(3)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("Invalid model choice", out)


class TestInstallPointer(unittest.TestCase):
    """Where a missing llama.cpp is pointed at: one sentence (term.install_llama_line), the same words in the wizard,
    the speed test and both serve launchers. 'README step 1' never existed. serve.ps1 cannot run on every host, so its
    text is checked here and the real run is left to the Windows CI job."""

    def test_no_python_string_in_utils_points_at_a_readme_step(self):
        for path in UTILS:
            for node in ast.walk(ast.parse(source(path))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    with self.subTest(file=path.name, line=node.lineno):
                        self.assertNotIn("README step", node.value)

    def test_serve_says_the_same_sentence_with_the_launcher_of_each_os(self):
        """utils/serve.py builds its message from term.install_llama_line, so it is the same words everywhere."""
        text = source(ROOT / "utils" / "serve.py")
        self.assertIn("term.install_llama_line(", text)
        import term
        self.assertIn("launchpad.bat", term.install_llama_line("Windows"))
        self.assertIn("./launchpad.sh", term.install_llama_line("Linux"))


class TestPowerShellVariables(unittest.TestCase):
    def test_dev_setup_reads_only_variables_it_assigns(self):
        """A misspelt variable ($LmCli for $LmsCli) is $null in PowerShell: LM Studio was reported missing."""
        text = source(ROOT / "scripts" / "dev-setup.ps1")
        assigned = {m.lower() for m in re.findall(r"\$(\w+)\s*(?:\+|-)?=", text)}
        assigned |= {m.lower() for m in re.findall(r"\bforeach\s*\(\s*\$(\w+)", text)}
        assigned |= {m.lower() for m in re.findall(r"\$(\w+)", " ".join(re.findall(r"param\s*\([^)]*\)", text, re.S)))}
        for fn_args in re.findall(r"function\s+\S+\s*\(([^)]*)\)", text):
            assigned |= {m.lower() for m in re.findall(r"\$(\w+)", fn_args)}
        builtin = {"env", "true", "false", "null", "_", "args", "lastexitcode", "matches", "psscriptroot", "pshome",
                   "erroractionpreference", "progresspreference", "home", "host", "input", "error", "pid", "iswindows", "psversiontable"}
        used = {m.lower() for m in re.findall(r"\$(\w+)", re.sub(r"'[^'\n]*'", "''", text))}
        self.assertEqual(sorted(used - assigned - builtin), [])


class TestDevSetupPackages(unittest.TestCase):
    """The package check inside dev-setup.ps1 is Python, so it is taken out of the script and run here on every OS."""

    def audit(self, root):
        script = source(ROOT / "scripts" / "dev-setup.ps1").replace("\r\n", "\n")
        code = script.split("$audit = @'\n", 1)[1].split("\n'@\n", 1)[0]
        done = subprocess.run([sys.executable, "-", str(root)], input=code, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_the_check_reads_requirements_in_and_finds_nothing_missing_here(self):
        """It looked for requirements.in in the repository root, so it called every package missing. It also took the
        project's own modules and an engine's package (its own environment) for packages this file must name."""
        self.assertEqual(self.audit(REPO), {"used": ["coverage", "pytest"], "declared": ["coverage", "pytest"], "missing": []})

    def test_the_check_still_finds_a_package_that_is_not_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "launchpad"
            (app / "utils").mkdir(parents=True)
            (app / "tools").mkdir()
            (app / "tests").mkdir()
            (app / "engines" / "demo").mkdir(parents=True)
            (app / "requirements.in").write_text("pytest>=9\ncoverage>=7\n", encoding="utf-8")
            (app / "engines" / "demo" / "requirements.in").write_text("engine-only==1.0\n", encoding="utf-8")
            (app / "tools" / "own_tool.py").write_text("", encoding="utf-8")
            (app / "utils" / "a.py").write_text("import json, own_tool, lp_not_listed\n", encoding="utf-8")
            (app / "tests" / "test_a.py").write_text("import engine_only\n", encoding="utf-8")
            self.assertEqual(self.audit(tmp)["missing"], ["lp-not-listed"], "a test may fake an engine's package")
            (app / "tools" / "own_tool.py").write_text("import engine_only\n", encoding="utf-8")
            self.assertEqual(self.audit(tmp)["missing"], ["engine-only", "lp-not-listed"], "no other code may use it")

    def test_the_hints_never_use_pip_itself(self):
        """.venv is made by uv and has no pip: `python -m pip` fails there, and a bare `pip` is another Python's."""
        text = source(ROOT / "scripts" / "dev-setup.ps1")
        self.assertIn("uv pip install --python .venv <package-name>", text)
        for line in re.findall(r"(?m)^\s*Hint .*requirements\.in.*$", text):
            self.assertIn("launchpad\\requirements.in", line, "the hint names the folder")
        self.assertNotRegex(text, r"-m pip\b|(?<!uv )\bpip install")


class TestPythonMinimum(unittest.TestCase):
    """One minimum Python (3.14), set once in utils/term.py. The launchers pick the newest python they find; every
    program with a command line refuses an older one in the same words; serve does not start without it
    (it judges EXTRA_ARGS and runs the guard)."""

    def test_the_suite_itself_runs_on_the_minimum(self):
        import term
        self.assertGreaterEqual(sys.version_info[:2], term.MIN_PYTHON)

    def test_an_older_python_is_refused_with_the_version_and_a_way_out(self):
        import term
        term.require_python((3, 14, 0))
        term.require_python((3, 15, 1))
        with self.assertRaises(SystemExit) as ctx:
            term.require_python((3, 13, 9))
        message = str(ctx.exception.code)
        self.assertIn("3.14", message)
        self.assertIn("3.13.9", message)
        self.assertIn("uv python install 3.14", message)

    def test_every_program_with_a_command_line_checks_the_version_first(self):
        """Mechanical: a utils module with `if __name__ == "__main__"` must call term.require_python()."""
        mains = [p for p in UTILS if re.search(r'(?m)^if __name__ == "__main__":', source(p))]
        self.assertGreaterEqual(len(mains), 7, [p.name for p in mains])
        for path in mains:
            self.assertIn("require_python()", source(path), f"{path.name} has a command line but no version check")

    def test_the_launchers_run_on_the_project_python_never_one_from_the_system(self):
        """Every launcher goes through scripts/lib/bootstrap.*, which sets up .venv from the Python uv
        installs under .python. No launcher looks for python, python3 or the py launcher on the PATH."""
        launchers = [REPO / "launchpad.sh", REPO / "launchpad.bat"]
        for path in launchers:
            text = source(path)
            self.assertIn("bootstrap.", text, f"{path.name} does not go through the bootstrap")
            self.assertNotRegex(text, r"command -v python|where \$PATH:py|Get-Command\s+(py|python)\b|\bpy -3\b",
                                f"{path.name} looks for a system Python")
        for path in (ROOT / "scripts" / "lib" / "bootstrap.sh", ROOT / "scripts" / "lib" / "bootstrap.bat"):
            text = source(path)
            for needed in ("--managed-python", "UV_PYTHON_INSTALL_DIR", "--no-bin", "venv_check.py"):
                self.assertIn(needed, text, f"{path.name} lost {needed}")

    def test_nothing_names_an_older_python_as_enough(self):
        """README, docs, scripts and the workflow say 3.14 and only 3.14 (the history under docs/history is exempt).
        One narrow exemption (approved by the owner): a line that names Open WebUI may say which
        older Python that app needs, because the launchpad installs it for the app only, beside its own 3.14."""
        old = re.compile(r"(?i)python(?:\.python)?[ .]?3[ .](?:[0-9]|1[0-3])\b|python-version:\s*[\"']?3\.(?:[0-9]|1[0-3])\b")
        app_line = re.compile(r"Open WebUI")
        files = [REPO / "README.md", REPO / "AGENTS.md", REPO / "CONTRIBUTING.md", REPO / ".github" / "workflows" / "ci.yml"]
        files += sorted((REPO / ".agents").rglob("*.md"))
        files += sorted(p for p in (ROOT / "scripts").rglob("*.*") if p.suffix in (".sh", ".bat", ".ps1", ".py", ".command")) + sorted(REPO.glob("launchpad.*")) + sorted((REPO / "docs").glob("*.md"))
        files += sorted((REPO / "docs" / "guides").glob("*.md")) + sorted((ROOT / "utils").glob("*.py"))
        for path in files:
            for n, line in enumerate(source(path).splitlines(), 1):
                if app_line.search(line) and "3.14" in line:      # the app's Python, said beside the project's own
                    continue
                self.assertIsNone(old.search(line), f"{path.relative_to(REPO)}:{n}: {line.strip()}")

    def test_a_developer_python_pin_exists(self):
        self.assertEqual(source(REPO / ".python-version").strip(), "3.14")

    def test_serve_has_no_second_copy_of_the_extra_args_rules_and_needs_python(self):
        """EXTRA_ARGS is judged once, in Python (chat_server.unsafe_extra, asked through model_setup.py
        --check-extra-args). The launchers hold no allowlist and no download pattern, and without Python they stop
        before anything starts: there is no unjudged, unguarded way to run a model by accident."""
        for path in (REPO / "launchpad.sh", REPO / "launchpad.bat", ROOT / "utils" / "serve.py"):
            text = source(path)
            with self.subTest(script=path.name):
                self.assertNotRegex(text, r"(?i)allowed_?flags\s*=|--embd-gemma|--docker-repo|\bhf-repo")
        self.assertIn("chat_server.unsafe_extra(", source(ROOT / "utils" / "serve.py"), "judged by the one function")


class OwnPythonCase(unittest.TestCase):
    """The project runs on its own Python 3.14 (uv installs it under .python, .venv is built from it), and never on
    one found on the system. A start installs no packages: requirements.txt is in the copy so that a start could
    install it, and the tests see that it does not. These tests run the real bootstrap scripts against a
    copy of the project in a temporary folder, with a fake `uv` that only writes down what it was asked to do, so they
    need no network and do not depend on which Python or uv this machine has."""

    LIB = ROOT / "scripts" / "lib"

    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "project"
        (self.root / "launchpad" / "scripts").mkdir(parents=True)
        shutil.copytree(self.LIB, self.root / "launchpad" / "scripts" / "lib")
        shutil.copy(ROOT / "requirements.txt", self.root / "launchpad" / "requirements.txt")
        self.log = self.tmp / "uv.log"
        self.fakebin = self.tmp / "fakebin"
        self.fakebin.mkdir()

    def venv_check(self):
        spec = importlib.util.spec_from_file_location("venv_check", self.LIB / "venv_check.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module



class TestProjectOwnPython(OwnPythonCase):
    """The check that tells the project's own Python from any other, and the files that wire the bootstrap in."""

    # --- scripts/lib/venv_check.py -------------------------------------------------------------------------------
    def test_the_check_rejects_a_python_that_is_not_the_projects_own(self):
        """The interpreter running this suite is not inside <root>/.venv, so it must be refused (exit 1)."""
        check = self.venv_check()
        self.assertEqual(check.main(["venv_check.py", str(self.root)]), 1)

    def test_the_check_wants_a_venv_built_from_the_python_under_dot_python(self):
        check = self.venv_check()
        root = str(self.root)
        py = self.root / ".python" / "cpython-3.14"
        venv = self.root / ".venv"
        from unittest import mock
        with mock.patch.object(check.sys, "prefix", str(venv)), mock.patch.object(check.sys, "base_prefix", str(py)):
            self.assertEqual(check.main(["x", root]), 0)
        elsewhere = str(self.tmp / "system-python")     # a venv made from a Python the system already had
        with mock.patch.object(check.sys, "prefix", str(venv)), mock.patch.object(check.sys, "base_prefix", elsewhere):
            self.assertEqual(check.main(["x", root]), 1)
        with mock.patch.object(check.sys, "prefix", str(venv)), mock.patch.object(check.sys, "base_prefix", str(py)), \
                mock.patch.object(check.sys, "version_info", (3, 13, 9, "final", 0)):
            self.assertEqual(check.main(["x", root]), 1)
        self.assertEqual(check.main(["x"]), 2, "no project folder given")

    def test_the_check_and_the_programs_agree_on_the_minimum(self):
        import term
        self.assertEqual(self.venv_check().MIN_PYTHON, term.MIN_PYTHON)

    # --- the rest of the wiring ------------------------------------------------------------------------------------
    def test_the_python_folder_is_ignored_by_git_and_ci_installs_uv(self):
        gitignore = source(REPO / ".gitignore")
        for folder in (".python", ".engines", ".external-apps"):
            self.assertRegex(gitignore, rf"(?m)^{re.escape(folder)}/\*$")
            self.assertRegex(gitignore, rf"(?m)^!{re.escape(folder)}/README\.md$")
            self.assertTrue((REPO / folder / "README.md").is_file(), f"{folder}/README.md is missing")
        self.assertRegex(gitignore, r"(?m)^\.venv/$")
        self.assertRegex(gitignore, r"(?m)^\.venv\.lock/$")      # the bootstraps' lock while they set up .venv
        ci = source(REPO / ".github" / "workflows" / "ci.yml")
        self.assertGreaterEqual(ci.count("astral-sh/setup-uv@"), 3, "the jobs that run the launchers need uv")
        for line in ci.splitlines():
            if "astral-sh/setup-uv@" in line:
                self.assertRegex(line, r"@[0-9a-f]{40} # v\d+\.\d+\.\d+")




@unittest.skipIf(sys.platform == "win32", "bash and symlinks: these tests run on the POSIX jobs")
class TestBootstrapSh(OwnPythonCase):
    """scripts/lib/bootstrap.sh against a copy of the project and a fake uv."""

    # --- scripts/lib/bootstrap.sh ----------------------------------------------------------------------------------
    def posix_env(self, with_uv=True):
        if with_uv:
            fake = self.fakebin / "uv"
            fake.write_text(
                '#!/bin/sh\n'
                'echo "$* | INSTALL_DIR=$UV_PYTHON_INSTALL_DIR MANAGED=$UV_MANAGED_PYTHON" >> "$LP_TEST_UV_LOG"\n'
                'if [ "$1" = venv ]; then\n'
                '  for last; do :; done\n'                       # the last argument is the folder to create
                '  rm -rf "$last"\n'                              # --clear: the old venv goes first ...
                '  [ -n "$LP_TEST_VENV_SLEEP" ] && sleep "$LP_TEST_VENV_SLEEP"\n'      # ... and the new one takes a while
                '  mkdir -p "$last/bin"\n'
                '  printf \'#!/bin/sh\\necho 3.14.0\\n\' > "$last/bin/python"; chmod +x "$last/bin/python"\n'
                'fi\n', encoding="utf-8")
            fake.chmod(0o755)
        bare = self.tmp / "bare"
        bare.mkdir(exist_ok=True)
        for tool in ("dirname", "cat", "mkdir", "chmod", "rm", "sleep", "rmdir"):            # what bootstrap.sh and the fake uv run besides builtins
            if not (bare / tool).exists():
                (bare / tool).symlink_to(shutil.which(tool, path="/usr/bin:/bin") or shutil.which(tool))
        path = f"{self.fakebin}{os.pathsep}{bare}" if with_uv else str(bare)
        return dict(os.environ, PATH=path, LP_TEST_UV_LOG=str(self.log))

    def run_bootstrap_sh(self, **kw):
        script = f'. "{self.root / "launchpad" / "scripts" / "lib" / "bootstrap.sh"}" || exit 1\necho "PY=$PY"\n'
        return subprocess.run([shutil.which("bash"), "-c", script], capture_output=True, text=True, timeout=60, **kw)

    def test_sh_without_uv_says_how_to_get_it_and_starts_nothing(self):
        done = self.run_bootstrap_sh(env=self.posix_env(with_uv=False))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("uv is needed", done.stdout)
        self.assertIn("brew install uv", done.stdout)
        self.assertFalse((self.root / ".venv").exists())

    def test_sh_a_normal_start_installs_no_packages(self):
        """The app is standard library only; requirements.txt holds developer tools (pytest, coverage). Neither the
        first start nor a later one installs them, and the start does not say that it did."""
        env = self.posix_env()
        for start in ("first", "second"):
            with self.subTest(start=start):
                done = self.run_bootstrap_sh(env=env)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                calls = self.log.read_text().splitlines()
                self.assertEqual([c for c in calls if c.startswith("pip") or "requirements" in c], [])
                self.assertNotIn("requirements.txt", done.stdout)

    def test_sh_builds_the_project_python_then_only_checks_it(self):
        env = self.posix_env()
        done = self.run_bootstrap_sh(env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = self.log.read_text().splitlines()
        self.assertEqual(len(calls), 2, calls)
        self.assertTrue(calls[0].startswith("python install --no-bin 3.14 |"), calls[0])
        self.assertTrue(calls[1].startswith(f"venv --clear --managed-python --python 3.14 {self.root}/.venv |"), calls[1])
        for call in calls:      # uv may only use, and only put its Python in, the project
            self.assertIn(f"INSTALL_DIR={self.root}/.python MANAGED=1", call)
        self.assertIn(f"PY={self.root}/.venv/bin/python", done.stdout)
        self.log.unlink()
        again = self.run_bootstrap_sh(env=env)     # the fake python answers the check with 0: a good venv
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertFalse(self.log.exists(), "a good .venv is only checked, not rebuilt: uv is not run at all")

    def test_sh_rebuilds_a_venv_that_is_not_the_projects_own(self):
        env = self.posix_env()
        venv_python = self.root / ".venv" / "bin" / "python"
        venv_python.parent.mkdir(parents=True)
        venv_python.write_text("#!/bin/sh\nexit 1\n")      # fails venv_check.py, as a venv from a system Python would
        venv_python.chmod(0o755)
        done = self.run_bootstrap_sh(env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual([c.split(" ")[0] for c in self.log.read_text().splitlines()], ["python", "venv"])


    def start_bootstrap_sh(self, env):
        script = f'. "{self.root / "launchpad" / "scripts" / "lib" / "bootstrap.sh"}" || exit 1\necho "PY=$PY"\n'
        return subprocess.Popen([shutil.which("bash"), "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, env=env)

    def test_sh_two_starts_at_once_set_up_the_project_python_once(self):
        """Two starts in one folder that both find no .venv: the second's `uv venv --clear` could delete the .venv that
        the first has just built and is starting from. The second must wait, and then finds it ready."""
        env = dict(self.posix_env(), LP_TEST_VENV_SLEEP="2")
        first = self.start_bootstrap_sh(env)
        for _ in range(100):                      # the first one is inside `uv venv` once the log says so
            if self.log.exists() and "venv --clear" in self.log.read_text():
                break
            time.sleep(0.05)
        second = self.start_bootstrap_sh(env)
        out1, out2 = first.communicate(timeout=60)[0], second.communicate(timeout=60)[0]
        self.assertEqual((first.returncode, second.returncode), (0, 0), out1 + out2)
        calls = [c.split(" ")[0] for c in self.log.read_text().splitlines()]
        self.assertEqual(calls.count("venv"), 1, calls)
        self.assertIn("Waiting for another start", out2)
        self.assertNotIn("Waiting for another start", out1)
        self.assertFalse((self.root / ".venv.lock").exists(), "the lock is removed when the start ends")

    def test_sh_takes_the_lock_away_when_setup_fails(self):
        env = self.posix_env()
        (self.fakebin / "uv").write_text("#!/bin/sh\nexit 1\n")
        done = self.run_bootstrap_sh(env=env)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertFalse((self.root / ".venv.lock").exists())

    def test_sh_breaks_a_lock_left_by_a_start_that_is_gone(self):
        lock = self.root / ".venv.lock"
        lock.mkdir(parents=True)
        dead = subprocess.Popen(["true"])
        dead.wait()
        (lock / "pid").write_text(f"{dead.pid}\n")
        done = self.run_bootstrap_sh(env=self.posix_env())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("left by a start that is no longer running", done.stdout)
        self.assertFalse(lock.exists())

    def logging_uv(self):
        """posix_env with a uv that only writes down what it was asked: with the bug these tests look for, the folder
        it is given is outside the project (/.venv), and a fake that deletes its folder must never get it."""
        env = self.posix_env()
        (self.fakebin / "uv").write_text('#!/bin/sh\necho "$* | INSTALL_DIR=$UV_PYTHON_INSTALL_DIR" >> "$LP_TEST_UV_LOG"\n',
                                         encoding="utf-8")
        return env

    def test_sh_sourced_by_a_shell_that_is_not_bash_refuses_and_runs_nothing(self):
        """`sh launchpad.sh` on Debian or Ubuntu (sh is dash) has no BASH_SOURCE, so the project folder would come out
        as /, and the bootstrap would run `uv venv --clear //.venv`: outside the project, and as root it would delete
        whatever /.venv held. It must refuse before it works out any folder. dash is used where there is one
        (Debian, Ubuntu, and /bin/dash on macOS, whose own sh is bash); a plain sh that is bash must simply work."""
        sh = self.non_bash_sh()
        script = f'. "{self.root / "launchpad" / "scripts" / "lib" / "bootstrap.sh"}" || exit 1\necho "PY=$PY"\n'
        done = subprocess.run([sh, "-c", script], capture_output=True, text=True, timeout=60, env=self.logging_uv())
        if self.is_bash(sh):
            calls = self.log.read_text().splitlines() if self.log.exists() else []
            self.assertTrue(any(self.root_venv_call(c) for c in calls), done.stdout + done.stderr)
            return
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("needs bash", done.stdout)
        self.assertFalse(self.log.exists(), "uv was not run")

    @staticmethod
    def non_bash_sh() -> str:
        return shutil.which("dash", path="/bin:/usr/bin") or shutil.which("sh", path="/bin:/usr/bin")

    @staticmethod
    def is_bash(shell: str) -> bool:
        out = subprocess.run([shell, "-c", 'echo "${BASH_VERSION:-}"'], capture_output=True, text=True, timeout=10)
        return bool(out.stdout.strip())

    def root_venv_call(self, call: str) -> bool:
        """The uv call that builds .venv in this project (the folder as given, or as pwd resolves it: /var is a link
        to /private/var on macOS)."""
        return any(call.startswith(f"venv --clear --managed-python --python 3.14 {root}/.venv |")
                   for root in {self.root, self.root.resolve()})

    def test_sh_launcher_started_with_sh_runs_itself_again_with_bash(self):
        """`sh launchpad.sh` is what many people type: the launcher starts itself again under bash, and the project
        Python goes into the project's own .venv, never into another folder."""
        launcher = self.root / "launchpad.sh"
        shutil.copy(REPO / "launchpad.sh", launcher)
        env = self.logging_uv()
        bare = Path(env["PATH"].split(os.pathsep)[-1])
        if not (bare / "bash").exists():
            (bare / "bash").symlink_to(shutil.which("bash"))
        done = subprocess.run([self.non_bash_sh(), "launchpad.sh", "detect"], cwd=self.root, capture_output=True,
                              text=True, timeout=60, env=env)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.assertTrue(any(self.root_venv_call(c) for c in calls), done.stdout + done.stderr + "\n" + "\n".join(calls))
        for call in calls:
            self.assertNotIn(" //.venv", call)

    def test_sh_gives_up_on_a_lock_that_stays_and_says_how_to_remove_it(self):
        lock = self.root / ".venv.lock"
        lock.mkdir(parents=True)
        (lock / "pid").write_text(f"{os.getpid()}\n")          # a start that is alive: this test
        done = self.run_bootstrap_sh(env=dict(self.posix_env(), LP_LOCK_TRIES="3"))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("Waiting for another start", done.stdout)
        self.assertIn(f"remove the folder {lock}", done.stdout)
        self.assertTrue(lock.exists(), "a lock that may be a live start is never removed for it")
        self.assertFalse(self.log.exists(), "uv was not run")



@unittest.skipUnless(sys.platform == "win32", "cmd.exe: these tests run on the Windows jobs")
class TestBootstrapBat(OwnPythonCase):
    """scripts/lib/bootstrap.bat against a copy of the project and a fake uv.bat."""

    # --- scripts/lib/bootstrap.bat ---------------------------------------------------------------------------------
    def run_bootstrap_bat(self, with_uv=True, **extra_env):
        if with_uv:
            (self.fakebin / "uv.bat").write_text(
                '@echo off\r\n'
                'echo %* ^| INSTALL_DIR=%UV_PYTHON_INSTALL_DIR% MANAGED=%UV_MANAGED_PYTHON% >> "%LP_TEST_UV_LOG%"\r\n'
                'if "%1"=="venv" (mkdir "%~f6\\Scripts" & copy "%SystemRoot%\\System32\\hostname.exe" "%~f6\\Scripts\\python.exe" >nul)\r\n'
                'exit /b 0\r\n', encoding="ascii")
        system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        path = f"{self.fakebin};{system32}" if with_uv else str(system32)
        env = dict(os.environ, PATH=path, LP_TEST_UV_LOG=str(self.log), **extra_env)
        for name in ("UV_PYTHON", "VIRTUAL_ENV"):
            env.pop(name, None)
        bat = self.root / "launchpad" / "scripts" / "lib" / "bootstrap.bat"
        return subprocess.run(f'cmd /s /c "call "{bat}""', env=env, capture_output=True, text=True, timeout=60)

    def test_bat_without_uv_says_how_to_get_it_and_returns_1(self):
        done = self.run_bootstrap_bat(with_uv=False)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("uv is needed", done.stdout)
        self.assertIn("winget install --id astral-sh.uv", done.stdout)
        self.assertFalse((self.root / ".venv").exists())

    def test_bat_a_normal_start_installs_no_packages(self):
        """The first start. A start with a good .venv: test_bat_with_a_good_venv_only_checks_it."""
        done = self.run_bootstrap_bat()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = self.log.read_text().splitlines()
        self.assertEqual([c for c in calls if c.startswith("pip") or "requirements" in c], [])
        self.assertNotIn("requirements.txt", done.stdout)

    def test_bat_with_a_good_venv_only_checks_it(self):
        """A later start: .venv answers the check, so uv is not run at all. The .venv here is a real one, built from the
        Python that runs this suite, so the copy's venv_check.py is replaced by one that accepts it."""
        (self.root / "launchpad" / "scripts" / "lib" / "venv_check.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(self.root / ".venv")], check=True, timeout=60)
        done = self.run_bootstrap_bat()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(self.log.exists(), "a good .venv is only checked, not rebuilt: uv is not run at all")
        self.assertIn(f"Python {platform.python_version()} (project .venv)", done.stdout)
        self.assertFalse((self.root / ".venv.lock").exists(), "the lock is removed when the start ends")

    def test_bat_installs_only_the_projects_own_managed_python(self):
        self.run_bootstrap_bat()
        calls = self.log.read_text().splitlines()
        self.assertEqual([c.split(" ")[0] for c in calls], ["python", "venv"], calls)
        self.assertTrue(calls[0].startswith("python install --no-bin --no-registry 3.14 "), calls[0])
        self.assertIn("venv --clear --managed-python --python 3.14 ", calls[1])
        for call in calls:      # nothing outside the project: no shim in ~/.local/bin, no registry entry for `py`
            self.assertIn(f"INSTALL_DIR={self.root}\\.python MANAGED=1", call)
        self.assertFalse((self.root / ".venv.lock").exists(), "the lock is removed when the start ends")

    def test_bat_waits_for_a_lock_then_stops_and_says_how_to_remove_it(self):
        """The .bat half of the sh race fix (a real two-starts-at-once run needs a slow fake uv; this checks the wait,
        the limit and that a lock it did not take is left alone). Verified only by the Windows CI jobs."""
        lock = self.root / ".venv.lock"
        lock.mkdir(parents=True)
        done = self.run_bootstrap_bat(LP_LOCK_MAX="2")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("Waiting for another start", done.stdout)
        self.assertIn(f"remove the folder {lock}", done.stdout)
        self.assertTrue(lock.exists())
        self.assertFalse(self.log.exists(), "uv was not run")



class TestRequirementsAreHashLocked(unittest.TestCase):
    """Supply chain: developers and CI install launchpad/requirements.txt, so it holds exact versions with the sha256 of
    every file (uv pip compile --universal --python-version 3.14 --generate-hashes), made from the short human file
    requirements.in, and every command that installs it uses --require-hashes. A normal start never installs it."""

    INSTALL = "uv pip install --python .venv --require-hashes -r launchpad/requirements.txt"

    def lock_problems(self, text, name):
        sys.path.insert(0, str(ROOT / "utils"))
        try:
            import engines
        finally:
            sys.path.remove(str(ROOT / "utils"))
        return engines.lock_problems(text, name)

    def test_requirements_txt_pins_every_package_with_hashes(self):
        text = source(ROOT / "requirements.txt")
        self.assertEqual(self.lock_problems(text, "requirements.txt"), [])
        names = [m.group(1).lower() for m in re.finditer(r"(?m)^([A-Za-z0-9][A-Za-z0-9._-]*)==", text)]
        self.assertIn("pytest", names)
        self.assertIn("coverage", names)
        self.assertGreater(len(names), 2, "the packages pytest needs are locked too")
        self.assertEqual(len(names), len(set(names)), "one version of each package")

    def test_requirements_txt_is_generated_from_requirements_in(self):
        text = source(ROOT / "requirements.txt")
        self.assertIn("uv pip compile --universal --python-version 3.14 --generate-hashes requirements.in", text)
        human = [l.split("#", 1)[0].strip() for l in source(ROOT / "requirements.in").splitlines()]
        wanted = [l for l in human if l]
        self.assertTrue(wanted, "requirements.in names the packages")
        for line in wanted:
            name = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line).group().lower()
            self.assertRegex(text.lower(), rf"(?m)^{re.escape(name)}==", f"{name} is in requirements.in but not locked")

    def test_the_hash_check_catches_an_unhashed_or_loose_line(self):
        self.assertTrue(self.lock_problems("pytest>=9\n", "x"))
        self.assertTrue(self.lock_problems("pytest==9.1.1\n", "x"))
        self.assertTrue(self.lock_problems("pytest==9.1.1 \\\n    --hash=md5:00\n", "x"))
        self.assertEqual(self.lock_problems("pytest==9.1.1 \\\n    --hash=sha256:" + "0" * 64 + "\n", "x"), [])

    def test_no_launcher_or_bootstrap_installs_packages(self):
        """Read on every OS, so a change to the .bat is seen on a Mac or Linux machine too."""
        for path in [ROOT / "scripts" / "lib" / "bootstrap.sh", ROOT / "scripts" / "lib" / "bootstrap.bat",
                     *sorted(REPO.glob("launchpad.*"))]:
            code = [l for l in source(path).splitlines() if not l.lstrip().startswith(("#", "rem "))]
            self.assertEqual([l for l in code if re.search(r"\bpip\b|requirements", l)], [], path.name)

    def test_the_developer_command_is_the_same_everywhere_and_checks_hashes(self):
        """The tests README and the message of `run.py --cov` give the one command; dev-setup.ps1 runs it (with full
        paths, so it works from any folder) after the bootstrap and stops when it fails."""
        self.assertIn(f"\n{self.INSTALL}\n", source(HERE / "README.md"))
        spec = importlib.util.spec_from_file_location("lp_run", HERE / "run.py")
        run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run)
        out = io.StringIO()
        with unittest.mock.patch.dict(sys.modules, {"coverage": None}), contextlib.redirect_stdout(out):
            self.assertEqual(run.run_with_coverage([], 0), 2)
        self.assertIn(self.INSTALL, out.getvalue())
        self.assertNotIn("python -m pip", out.getvalue(), "the project's .venv has no pip")
        lines = [l.strip() for l in source(ROOT / "scripts" / "dev-setup.ps1").splitlines()]
        at = [i for i, l in enumerate(lines) if l.startswith("& uv pip install ")]
        self.assertEqual(len(at), 1, "dev-setup.ps1 installs the developer packages once")
        self.assertEqual(lines[at[0]], "& uv pip install --python $VenvDir --require-hashes -r $LockFile")
        self.assertIn("$LASTEXITCODE -ne 0", lines[at[0] + 1])
        self.assertIn("exit 1", lines[at[0] + 1])
        self.assertLess(next(i for i, l in enumerate(lines) if "lib\\bootstrap.bat')" in l), at[0], "after the bootstrap")


class TestLauncherExitStatus(unittest.TestCase):
    """Rule 7: a launcher returns the tool's exit status. Anything that runs after the tool (a pause, cleanup,
    `if errorlevel`) must not replace it: a `read` before the exit returns `read`'s status, not the tool's."""

    def test_every_launcher_ends_by_returning_a_status(self):
        for path in sorted(list(REPO.glob("*.sh")) + list(REPO.glob("*.command"))):
            last = code_lines(path)[-1]
            self.assertRegex(last, r"^(exec |exit )", f"{path.name}: last line is {last!r}; end with exec or exit")
        for path in sorted(REPO.glob("*.bat")):
            last = code_lines(path)[-1]
            self.assertRegex(last, r"(?i)^exit /b %\w+%$", f"{path.name}: last line is {last!r}; end with exit /b %rc%")

    def test_every_windows_launcher_that_runs_a_bare_command_skips_the_current_folder(self):
        """cmd.exe looks in the current folder before PATH for a bare `py` or `python`, so a planted python.exe
        there would run. NoDefaultCurrentDirectoryInExePath=1 turns that off; every .bat sets it (inside setlocal)."""
        for path in sorted(REPO.glob("*.bat")):
            lines = [line.lower() for line in code_lines(path)]
            self.assertIn("setlocal", lines, f"{path.name}: no setlocal, the setting would leak into the caller")
            self.assertIn('set "nodefaultcurrentdirectoryinexepath=1"', lines, f"{path.name}: current folder not skipped")
            self.assertLess(lines.index('set "nodefaultcurrentdirectoryinexepath=1"'),
                            next(i for i, line in enumerate(lines) if line.startswith(("where ", "powershell ", "call "))),
                            f"{path.name}: the protection must come before the first command")
            for line in lines:   # `where` always looks in the current folder too, unless told to search PATH only
                if line.startswith("where "):
                    self.assertTrue(line.startswith("where $path:"), f"{path.name}: {line!r} also searches the current folder")

    def test_launchers_really_pass_the_status_through(self):
        """Run the launchers that exist for this OS with an option no tool accepts: argparse exits with 2."""
        words = ["", "serve", "setup", "radar", "detect", "app"]    # every word of the one launcher
        if sys.platform == "win32":
            runs = [[str(REPO / "launchpad.bat")] + ([w] if w else []) for w in words]
        else:
            runs = [["bash", str(REPO / "launchpad.sh")] + ([w] if w else []) for w in words]
            runs.append(["bash", str(REPO / "launchpad.command")])
        self.assertTrue(runs)
        for cmd in runs:
            with self.subTest(cmd=" ".join(Path(c).name for c in cmd)):
                done = subprocess.run(cmd + ["--definitely-not-an-option"], stdin=subprocess.DEVNULL,
                                      capture_output=True, text=True, timeout=120)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)


class TestLauncherArguments(unittest.TestCase):
    def test_detect_stdout_is_one_json_document(self):
        cmd = ([str(REPO / "launchpad.bat")] if sys.platform == "win32"
               else ["bash", str(REPO / "launchpad.sh")])
        done = subprocess.run(cmd + ["detect", "--json", "--no-version"], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("tools", json.loads(done.stdout))

    def test_the_words_after_the_first_reach_the_tool_exactly_as_typed(self):
        """Rule 6: launchpad.bat does not pass %2 to %9, which cmd splits again at "=", "," and ";", and which drop
        the tenth word and later. The tool must get every argument as typed, on every OS."""
        args = ["--definitely=not", "a,b", "c;d"] + [f"x{i}" for i in range(1, 10)]
        if sys.platform == "win32":
            cmd = [str(REPO / "launchpad.bat"), "detect"]
        else:
            cmd = ["bash", str(REPO / "launchpad.sh"), "detect"]
        done = subprocess.run(cmd + args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("unrecognized arguments: " + " ".join(args), done.stderr)

    def test_a_launcher_started_through_a_symlink_finds_its_project(self):
        """A link to launchpad.sh (in ~/bin, say) works: the launcher follows the link first, or it would look for
        the project beside the link and fail with "bootstrap.sh: No such file". macOS and Linux only: on
        Windows the check runs nothing (a .bat is not started through a link)."""
        if sys.platform == "win32":
            return
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for name in ("launchpad.sh", "launchpad.command"):
            (tmp / "dir").mkdir(exist_ok=True)
            link = tmp / "dir" / f"lp-{name}"
            link.symlink_to(REPO / name)
            with self.subTest(launcher=name):
                done = subprocess.run(["bash", str(link), "detect", "--definitely-not-an-option"], cwd=tmp,
                                      stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)

    def test_the_windows_dispatcher_knows_the_same_words_as_launchpad_sh(self):
        """launchpad.bat hands %* to scripts/lib/dispatch.py, which picks the tool from the first word: the words and
        tools must be launchpad.sh's, and no word means the setup page."""
        spec = importlib.util.spec_from_file_location("dispatch", ROOT / "scripts" / "lib" / "dispatch.py")
        dispatch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dispatch)
        sh = dict(re.findall(r"(?m)^\s*(\w+)\)\s+shift; TOOL=(\w+\.py) ;;\s*$", source(REPO / "launchpad.sh")))
        self.assertEqual(dispatch.TOOLS, sh)
        self.assertEqual(dispatch.plan(["radar", "--min=85", "a,b"]), ("hf_radar.py", ["--min=85", "a,b"]))
        self.assertEqual(dispatch.plan(["--no-browser"]), ("model_setup.py", ["--ui", "--no-browser"]))
        self.assertEqual(dispatch.plan([]), ("model_setup.py", ["--ui"]))
        self.assertRegex(source(REPO / "launchpad.bat"), r'(?m)^"%LP_PY%" "%~dp0launchpad\\scripts\\lib\\dispatch\.py" %\*\s*$')


class TestLaunchpadLauncher(unittest.TestCase):
    """`launchpad` is the one launcher a new user needs: it opens the setup page, from which everything else
    (getting llama.cpp, a model, and starting the chat) can be done without a terminal."""

    def launch(self):
        if sys.platform == "win32":
            cmd = [str(REPO / "launchpad.bat")]
        else:
            cmd = ["bash", str(REPO / "launchpad.sh")]
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        proc = subprocess.Popen(cmd + ["--no-browser", "--port", "0"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, env=env)

        def stop():
            if proc.poll() is None:
                if sys.platform == "win32":     # the .bat's python child is not killed with cmd.exe: end the tree
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=60)
                else:
                    proc.terminate()
            try:
                proc.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
        self.addCleanup(stop)
        return proc

    def test_launchpad_opens_the_setup_page(self):
        import http.client
        import threading
        proc = self.launch()
        found, seen = {}, []

        def read():
            for line in proc.stdout:
                seen.append(line)
                m = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
                if m:
                    found["port"] = int(m.group(1))
                    return
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        reader.join(60)
        self.assertIn("port", found, "the launcher never printed the page address: " + "".join(seen))
        conn = http.client.HTTPConnection("127.0.0.1", found["port"], timeout=30)
        conn.request("GET", "/")
        page = conn.getresponse().read()
        conn.close()
        self.assertIn(b"What will you use it for?", page)

    def test_there_is_one_launcher_for_the_setup_page(self):
        """launchpad is the only launcher for the setup page: no second one that does the same."""
        for rel in ("scripts/unix/ui.sh", "scripts/win/ui.bat", "scripts/mac/ui.command"):
            self.assertFalse((ROOT / rel).exists(), rel)


class TestPersonas(unittest.TestCase):
    """`tests/run.py --as mac` runs the suite while pretending to be another machine, so host-dependent tests
    (rule 2) fail on any developer's computer instead of only on the CI runner of another OS."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("lp_run_personas", HERE / "run.py")
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)

    def test_personas_are_defined_and_windows_is_not_one_of_them(self):
        self.assertEqual(self.runner.PERSONAS["mac"], ("Darwin", "arm64"))
        self.assertEqual(self.runner.PERSONAS["mac-intel"], ("Darwin", "x86_64"))
        self.assertEqual(self.runner.PERSONAS["linux"], ("Linux", "x86_64"))
        self.assertNotIn("windows", self.runner.PERSONAS, "ctypes.windll / winreg cannot be faked; real Windows CI covers it")

    def test_option_is_parsed_and_passed_on_to_the_coverage_child(self):
        args = self.runner.parse_args(["--as", "mac", "--cov", "-q"])
        self.assertEqual(args.persona, "mac")
        self.assertEqual(self.runner.child_args(args), ["--as", "mac", "--quiet"])
        self.assertIsNone(self.runner.parse_args([]).persona)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            self.runner.parse_args(["--as", "windows"])
        self.assertEqual(cm.exception.code, 2)

    def test_applying_a_persona_changes_the_platform_and_can_be_undone(self):
        real = (platform.system(), platform.machine())
        marker = os.environ.get("LP_TEST_PERSONA")          # set already when this suite itself runs under --as
        undo = self.runner.apply_persona("mac")
        try:
            self.assertEqual((platform.system(), platform.machine()), ("Darwin", "arm64"))
            self.assertEqual(os.environ.get("LP_TEST_PERSONA"), "mac")
        finally:
            undo()
        self.assertEqual((platform.system(), platform.machine()), real)
        self.assertEqual(os.environ.get("LP_TEST_PERSONA"), marker)

    def test_canary_the_platform_matches_the_requested_persona(self):
        """Meaningless on its own; test_runner_applies_the_persona runs it under `--as` to prove it took effect."""
        name = os.environ.get("LP_TEST_PERSONA")
        if name:
            self.assertEqual((platform.system(), platform.machine()), self.runner.PERSONAS[name])

    def test_runner_applies_the_persona(self):
        for name, (system, machine) in (("mac", ("Darwin", "arm64")), ("linux", ("Linux", "x86_64"))):
            with self.subTest(name):
                done = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "--as", name, "-q", "-k", "test_canary_the_platform"],
                                      capture_output=True, text=True, timeout=120)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn(f"pretending to be {system} {machine}", done.stdout)
                self.assertIn("Ran 1 test", done.stderr + done.stdout)

    def test_ci_runs_the_suite_as_each_persona(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        self.assertIn("tests/run.py --quiet --as ${{ matrix.persona }}", text)
        listed = re.search(r"persona: \[([^\]]*)\]", text)
        self.assertTrue(listed, "CI has no persona matrix")
        self.assertEqual(sorted(n.strip() for n in listed.group(1).split(",")), sorted(self.runner.PERSONAS),
                         "the CI persona list must match PERSONAS in tests/run.py")


class TestSourcesCompileCleanly(unittest.TestCase):
    # The engines and the lab are outside the utils/ audit, not outside these two checks.
    ENGINES_AND_LAB = sorted((ROOT / "engines").rglob("*.py")) + sorted(
        p for p in (ROOT / "lab").rglob("*.py") if ".venv" not in p.parts)

    def test_engines_and_lab_are_included(self):
        self.assertIn(ROOT / "engines" / "engine_server.py", self.ENGINES_AND_LAB)

    def test_no_syntax_or_escape_warnings(self):
        for path in UTILS + TESTS + [HERE / "run.py", HERE / "fakes.py"] + self.ENGINES_AND_LAB:
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                try:
                    compile(source(path), str(path), "exec")
                except (SyntaxWarning, DeprecationWarning) as e:
                    self.fail(f"{path.name}: {e}")

    def test_no_stray_control_characters(self):
        for path in UTILS + TESTS + self.ENGINES_AND_LAB:
            bad = [c for c in source(path) if ord(c) < 32 and c not in "\n\r\t"]
            self.assertFalse(bad, f"{path.name} contains control characters {bad!r}")


class TestSuiteLeavesTheProjectAlone(unittest.TestCase):
    """Constructing ui_server.App saves the detected hardware, and New models writes snapshots. A test that does
    not pin STATE_FILE / LP_RADAR_DIR would write .launchpad-state and data/hf_history into the checkout,
    overwriting the developer's own setup. The runner (and conftest.py for pytest) points them at a temp dir."""

    def test_state_models_and_radar_dirs_point_outside_the_project(self):
        for var in ("STATE_FILE", "MODELS_DIR", "LP_RADAR_DIR", "LP_GUARD_LOG", "LP_APPS_DIR"):   # apps
            value = os.environ.get(var)
            self.assertTrue(value, f"{var} is not set: run the tests with tests/run.py or pytest")
            self.assertNotIn(ROOT.resolve(), Path(value).resolve().parents, f"{var}={value} is inside the project")

    def test_runner_isolation_is_undone_afterwards(self):
        import run
        before = {v: os.environ.get(v) for v in run.ISOLATED_VARS}
        undo = run.isolate_user_state()
        self.assertTrue(all(os.environ.get(v) for v in run.ISOLATED_VARS))
        undo()
        self.assertEqual({v: os.environ.get(v) for v in run.ISOLATED_VARS}, before)

    def test_runner_isolation_clears_proxy_vars_and_restores_them(self):
        import run
        with unittest.mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1",
                                                   "HTTPS_PROXY": "http://127.0.0.1:2", "NO_PROXY": ""}):
            undo = run.isolate_user_state()
            try:
                self.assertNotIn("http_proxy", os.environ)
                self.assertNotIn("HTTPS_PROXY", os.environ)
                self.assertIn("127.0.0.1", os.environ.get("NO_PROXY", ""))
                self.assertIn("127.0.0.1", os.environ.get("no_proxy", ""))
            finally:
                undo()
            self.assertEqual(os.environ.get("http_proxy"), "http://127.0.0.1:1")
            self.assertEqual(os.environ.get("HTTPS_PROXY"), "http://127.0.0.1:2")
            self.assertEqual(os.environ.get("NO_PROXY"), "")


class TestRunnerAndWorkflow(unittest.TestCase):
    def test_runner_lists_what_it_would_run(self):
        done = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "--list", "-k", "test_harness"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("test_harness", done.stdout)

    def test_coverage_child_arguments_do_not_depend_on_how_options_were_spelled(self):
        """Rule 6: `--cov --min=85` and `--min 85` both work, because the child command is built from the parsed
        values, not by looking for one spelling in the original arguments."""
        spec = importlib.util.spec_from_file_location("lp_run", HERE / "run.py")
        run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run)
        for spelling in (["--min", "85"], ["--min=85"]):
            args = run.parse_args(["--cov", *spelling, "-k", "ollama", "--repeat=2", "--failfast", "-q"])
            self.assertEqual((args.cov, args.min), (True, 85))
            self.assertEqual(run.child_args(args), ["-k", "ollama", "--repeat", "2", "--failfast", "--quiet"], spelling)
        self.assertEqual(run.child_args(run.parse_args([])), [])
        self.assertEqual(run.child_args(run.parse_args(["--list"])), ["--list"])

    def test_runner_exit_code_reflects_failure(self):
        done = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "-k", "no_such_test_name_xyz"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 2, "running zero tests is an error, not a pass")

    def test_quiet_buffers_stdout_on_passing_tests(self):
        done = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "--quiet", "-k",
                               "test_the_list_is_printed_to_standard_output"], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("Runs on this computer (list from", done.stdout)
        loud = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "-k",
                               "test_the_list_is_printed_to_standard_output"], capture_output=True, text=True, timeout=60)
        self.assertIn("Runs on this computer (list from", loud.stdout, "without --quiet it prints, so the check above is not vacuous")

    def test_coverage_counts_the_lines_a_child_process_runs(self):
        """A stand-in project whose "tests" start one child in another folder. The real run.py measures it: the child's
        lines count, the status and --min hold, and no data file but .coverage stays, nor is an old one read. The test
        jobs of CI have no coverage package: there run_with_coverage must say so and end with 2; CI's coverage job and a
        developer's .venv take the other branch."""
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for folder in ("utils", "tests", "elsewhere"):
            (tmp / folder).mkdir()
        (tmp / "utils" / "mod.py").write_text(
            "def used():\n    return 1\n\n\ndef unused():\n    return 2\n\n\nused()\n", encoding="utf-8")
        (tmp / "tests" / "run.py").write_text(
            "import subprocess, sys\nfrom pathlib import Path\n"
            "tmp = Path(__file__).resolve().parents[1]\n"
            "subprocess.run([sys.executable, str(tmp / 'utils' / 'mod.py')], cwd=tmp / 'elsewhere', check=True)\n"
            "sys.exit(int(sys.argv[1]))\n", encoding="utf-8")
        (tmp / ".coverage.stale").write_bytes(b"left by a run that was killed")
        driver = ("import importlib.util, sys\nfrom pathlib import Path\n"
                  "spec = importlib.util.spec_from_file_location('lp_run_cov', sys.argv[1])\n"
                  "run = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(run)\n"
                  "run.ROOT = Path(sys.argv[2])\nrun.__file__ = str(run.ROOT / 'tests' / 'run.py')\n"
                  "sys.exit(run.run_with_coverage([sys.argv[3]], int(sys.argv[4])))\n")

        def measure(status: int, minimum: int):
            return subprocess.run([sys.executable, "-c", driver, str(HERE / "run.py"), str(tmp), str(status), str(minimum)],
                                  capture_output=True, text=True, timeout=120)

        done = measure(0, 0)
        if importlib.util.find_spec("coverage") is None:
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn("coverage is not installed", done.stdout)
            return
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # 5 statements, and only the body of unused() (line 6) was never run: by the child, the one process that ran any
        self.assertRegex(done.stdout, r"mod\.py +5 +1 +0 +0 +80% +6\b")
        self.assertEqual(measure(1, 0).returncode, 1, "a failing run stays a failure")
        self.assertEqual(measure(0, 80).returncode, 0)
        self.assertEqual(measure(0, 81).returncode, 2, "below --min fails")
        self.assertEqual(sorted(p.name for p in tmp.glob(".coverage*")), [".coverage", ".coverage.stale"])

    def test_fast_mode_parses_passes_to_coverage_and_skips_slow_suites(self):
        spec = importlib.util.spec_from_file_location("lp_run_fast", HERE / "run.py")
        run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run)
        args = run.parse_args(["--fast", "--cov"])
        self.assertTrue(args.fast)
        self.assertEqual(run.child_args(args), ["--fast"])
        done = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "--fast", "--list"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        classes = {line.rsplit(".", 2)[-2] for line in done.stdout.splitlines() if "." in line}
        for slow in ("TestBrowser", "TestPageHistoryAndFiles", "TestServeMenuSplitModels",
                     "TestLauncherExitStatus", "TestLaunchpadLauncher"):
            self.assertNotIn(slow, classes)
        for fast in ("TestSourceAudit", "TestPageScript", "TestEveryModuleHasTests"):
            self.assertIn(fast, classes)

    def test_ci_runs_the_runner_on_all_three_platforms(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        for needle in ("ubuntu-latest", "macos-latest", "windows-latest", "launchpad/tests/run.py"):
            self.assertIn(needle, text)

    def test_readme_covers_every_launcher_and_the_test_command(self):
        readme = source(REPO / "README.md")
        for stem in ("launchpad.sh setup", "launchpad.sh serve", "launchpad detect", "launchpad"):
            self.assertIn(stem, readme, f"README never mentions {stem}")
        for path in ("launchpad.sh", "launchpad.command", "launchpad.bat"):
            self.assertIn(path, readme, f"README never tells users about {path}")
        self.assertIn("python launchpad/tests/run.py", readme)
        self.assertIn("**Settings** (`/#settings`)", readme)
        self.assertIn("**Labs** (`/#labs`)", readme)
        # The owner's README may put an emoji before a heading's words ("## 🧰 Start"): the section is found by its words.
        self.assertRegex(readme, r"(?sm)^## [^\w\n]*Start$.*launchpad.*launchpad\.sh setup.*launchpad\.sh serve",
                         "quick start leads with the one launcher")

    def test_workflow_is_documented(self):
        text = source(HERE / "README.md").lower()
        for needle in ("test first", "red", "green", "tests/run.py", "fakes.py"):
            self.assertIn(needle, text)


class TestMainRuleset(unittest.TestCase):
    """.github/rulesets/main.json is what the owner imports on GitHub to protect main. GitHub waits for a required
    check by its name, so a job renamed in ci.yml alone would block every merge."""

    @staticmethod
    def check_names():
        jobs = source(REPO / ".github" / "workflows" / "ci.yml").split("\njobs:\n")[1]
        names = set()
        for key, body in re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)", jobs):
            given = re.search(r"(?m)^    name: (.+)$", body)
            name = given.group(1).strip() if given else key
            matrix = re.search(r"\$\{\{ matrix\.(\w+) \}\}", name)
            values = re.search(rf"(?m)^        {matrix.group(1)}: \[(.+)\]$", body).group(1) if matrix else ""
            names |= {name.replace(matrix.group(0), v.strip()) for v in values.split(",")} if matrix else {name}
        return names

    def test_the_ruleset_requires_a_pull_request_and_every_ci_job(self):
        ruleset = json.loads(source(REPO / ".github" / "rulesets" / "main.json"))
        rules = {rule["type"]: rule.get("parameters", {}) for rule in ruleset["rules"]}
        self.assertEqual((ruleset["enforcement"], ruleset["bypass_actors"]), ("active", []))
        self.assertEqual(ruleset["conditions"]["ref_name"]["include"], ["~DEFAULT_BRANCH"])
        self.assertEqual(set(rules), {"pull_request", "required_status_checks", "non_fast_forward", "deletion"})
        required = {c["context"] for c in rules["required_status_checks"]["required_status_checks"]}
        self.assertEqual(required, self.check_names())
        self.assertIn("windows-latest / python 3.14", required)


class TestRepoCanBeCheckedOutByCi(unittest.TestCase):
    """Rule 13: the repo uses `git init --object-format=sha256`. actions/checkout v4 cannot fetch such a commit
    ("couldn't find remote ref <64 hex>"), so every CI job would stop at checkout and no test would run, while the
    whole suite passes locally."""

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60)

    # actions/checkout commits whose source detects a sha256 repo and runs `git init --object-format=sha256`
    # (read from their src/git-source-provider.ts). v4 (11d5960a...) does not: it fetched a 64-hex commit into a
    # sha1 repo and failed with "couldn't find remote ref".
    SHA256_CAPABLE_CHECKOUTS = {
        "3d3c42e5aac5ba805825da76410c181273ba90b1",  # v7.0.1
        "d23441a48e516b6c34aea4fa41551a30e30af803",  # v6.1.0
    }

    def object_format(self):
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        done = self.git("rev-parse", "--show-object-format")
        if done.returncode != 0:
            self.skipTest("not a git checkout (for example an unpacked archive)")
        return done.stdout.strip()

    def test_a_sha256_repo_is_only_checked_out_by_a_checkout_action_that_supports_it(self):
        if self.object_format() != "sha256":
            self.skipTest("sha1 repo: any checkout version works")
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        pins = re.findall(r"uses:\s*actions/checkout@([0-9a-f]{40})", text)
        self.assertTrue(pins, "the workflow never checks the code out?")
        for sha in pins:
            self.assertIn(sha, self.SHA256_CAPABLE_CHECKOUTS,
                          "this repo uses git's sha256 object format; actions/checkout@" + sha + " cannot fetch it "
                          "(every job would fail at checkout). Use a release whose source handles sha256, add its "
                          "commit to SHA256_CAPABLE_CHECKOUTS after reading src/git-source-provider.ts, or recreate "
                          "the repo with sha1.")

    def test_ci_installs_only_pinned_tools_and_scans_the_locks(self):
        """CI installs nothing unpinned or unhashed, takes no "newest" uv, and checks the pinned packages for published
        vulnerabilities. Every pip install in CI reads a hashed
        file, every setup-uv names its uv version, and a job runs pip-audit over the locks: it fails on the launchpad's
        own and the engines', and reports the external apps' (Open WebUI and MLflow pin those themselves)."""
        ci = source(REPO / ".github" / "workflows" / "ci.yml")
        for line in ci.splitlines():
            if "pip install" in line:
                self.assertIn("--require-hashes", line, line.strip())
        uses = ci.count("astral-sh/setup-uv@")
        self.assertEqual(len(re.findall(r'astral-sh/setup-uv@\S+ # v[\d.]+\n\s+with:\n\s+version: "\d+\.\d+\.\d+"', ci)),
                         uses, "every setup-uv names its uv version")
        self.assertRegex(ci, r"pip-audit==\d+\.\d+\.\d+")
        for lock in ["launchpad/requirements.txt"] + [f"launchpad/{p.relative_to(ROOT).as_posix()}"
                                                       for p in sorted((ROOT / "engines").glob("*/requirements.txt"))]:
            self.assertIn(f"-r {lock}", ci, f"{lock} is not scanned")
        for lock in sorted((ROOT / "external-apps").glob("*/requirements.lock")):
            self.assertIn(f"-r launchpad/{lock.relative_to(ROOT).as_posix()}", ci, f"{lock.name} of {lock.parent.name} is not scanned")

    def test_the_audit_job_lints_with_one_pinned_ruff_and_only_the_f_rules(self):
        """The linter looks for unused and undefined names only; style rules stay off (the owner's choice). It is a step
        of the audit job, because the ruleset for main names the jobs, and the tests README gives the same command."""
        audit = source(REPO / ".github" / "workflows" / "ci.yml").split("\n  audit:\n", 1)[1]
        steps = [step for step in audit.split("\n      - ") if "uvx ruff" in step]
        self.assertEqual(len(steps), 1, "the audit job has one ruff step")
        self.assertNotIn("continue-on-error", steps[0], "a finding fails the job")
        self.assertIn("\n        if: ${{ !cancelled() }}\n", steps[0], "it runs when a new advisory failed a step before it")
        command = steps[0].split("\n        run: ", 1)[1].splitlines()[0]
        self.assertRegex(command, r"^uvx ruff==\d+\.\d+\.\d+ check --isolated --no-cache --target-version py314 --select F \.$")
        self.assertIn(command, source(ROOT / "tests" / "README.md").splitlines())

    def test_dependabot_keeps_the_pinned_actions_current(self):
        """Pins go stale (the old v4 pins warned about the deprecated Node 20 runtime); a scheduled update PR
        surfaces that on its own instead of waiting for someone to notice."""
        text = source(REPO / ".github" / "dependabot.yml")
        self.assertRegex(text, r"package-ecosystem:\s*github-actions")
        self.assertRegex(text, r"interval:\s*(daily|weekly|monthly)")

    def test_every_checkout_in_the_workflow_uses_the_same_pin(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        pins = set(re.findall(r"uses:\s*actions/checkout@(\S+)", text))
        self.assertEqual(len(pins), 1, f"checkout steps disagree: {sorted(pins)}")

    def test_ci_checkout_steps_are_pinned_and_do_not_keep_credentials(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        uses = re.findall(r"uses:\s*(\S+)", text)
        self.assertTrue(uses, "the workflow uses no actions?")
        for ref in uses:
            self.assertRegex(ref, r"@[0-9a-f]{40}$", f"{ref} is not pinned to a full commit")


class TestDesignSpec(unittest.TestCase):
    """DESIGN.md is the written spec of the look (test_designs.py holds it to the token files). Here: a page's own CSS
    uses the tokens, never raw values, and the shared stylesheet names no page."""

    PAGES = sorted(p.parent.name for p in (ROOT / "ui").glob("*/index.html"))   # every page, so a new page is held to the spec too

    def test_the_scan_finds_the_pages(self):
        self.assertGreaterEqual(len(self.PAGES), 9, "found no pages under ui/")

    @staticmethod
    def own_css(page):
        """The page's own CSS declarations: <style> text outside the shared design block, as the list of declaration bodies."""
        text = source(ROOT / "ui" / page / "index.html")
        text = re.sub(r"/\* LP-SHARED:design BEGIN \*/.*?/\* LP-SHARED:design END \*/", "", text, flags=re.S)
        css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", text, re.S))
        return re.findall(r"\{([^{}]*)\}", css)

    def test_the_shared_stylesheet_names_no_page_ids(self):
        """A shared file that names a page's internal IDs breaks silently when that page renames one: classes only."""
        css = re.sub(r"/\*.*?\*/", "", source(ROOT / "ui" / "_shared" / "design.css"), flags=re.S)
        for selector in re.findall(r"([^{}]+)\{", css):
            selector = selector.strip()
            if selector.startswith("@"):
                continue
            self.assertIsNone(re.search(r"#[A-Za-z]", selector),
                              f"design.css selector `{' '.join(selector.split())[:100]}` names a page ID: use a class and put the class on the element")

    def test_a_pages_own_css_has_no_raw_colour(self):
        for page in self.PAGES:
            for body in self.own_css(page):
                self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", body), f"ui/{page}: raw colour in `{body.strip()[:80]}`: use a token")

    def test_a_pages_own_css_has_no_raw_font_size_or_radius(self):
        for page in self.PAGES:
            for body in self.own_css(page):
                for prop in ("font-size", "border-radius"):
                    bad = re.search(prop + r":[^;}]*\b\d+(?:\.\d+)?px", body)
                    self.assertIsNone(bad, f"ui/{page}: raw {prop} in `{body.strip()[:80]}`: use --fs-* / --r-*")

    def test_a_pages_own_css_keeps_headings_and_labels_at_600_or_lighter(self):
        """DESIGN.md rule 5: weight 500-600, never 700-800. The restyle left 650 and 700 in setup and barometer."""
        for page in self.PAGES:
            for body in self.own_css(page):
                bad = re.search(r"font-weight:\s*(bold(er)?|[7-9]\d\d|6[1-9]\d)\b", body)
                self.assertIsNone(bad, f"ui/{page}: `{bad and bad.group(0)}` in `{body.strip()[:80]}`: headings and labels are 500-600")


class TestSharedUiIsInSync(unittest.TestCase):
    """The nine pages share ui/_shared/ by copy (tools/ui_sync.py); a stale copy is a failing test."""

    def test_every_page_folder_is_synced(self):
        """A page folder ui_sync.py does not know would keep an old copy of the look forever, with no test failing."""
        folders = {p.name for p in (ROOT / "ui").iterdir() if p.is_dir() and p.name != "_shared"}
        self.assertEqual(folders, set(self.sync_tool().PAGES))

    @staticmethod
    def sync_tool():
        spec = importlib.util.spec_from_file_location("ui_sync", ROOT / "tools" / "ui_sync.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_every_page_matches_the_shared_masters(self):
        problems = self.sync_tool().drift()
        self.assertEqual(problems, [], "run python tools/ui_sync.py")

    def test_every_page_carries_the_shared_markers(self):
        want = {
            "setup": ["design", "core", "header"], "barometer": ["design", "core", "header"],
            "guard": ["design", "core", "header"], "tasks": ["design", "core", "history", "header"],
            "translation": ["design", "core", "history", "header"],
            "decisions": ["design", "core", "header"], "ocr": ["design", "core", "header"],
            "speech": ["design", "core", "header"], "blind-test": ["design", "core", "header"],
            "designs": ["design", "core", "header"],
        }
        tool = self.sync_tool()
        for page, names in want.items():
            text = source(tool.page_path(page))
            for name in names:
                self.assertIn(f"LP-SHARED:{name} BEGIN", text, f"ui/{page} lacks the {name} block: run python tools/ui_sync.py")
                self.assertIn(f"LP-SHARED:{name} END", text, f"ui/{page} lacks the end of the {name} block")

    def test_setup_feature_markers_are_checked_in_temporary_fixtures(self):
        tool = self.sync_tool()
        with tempfile.TemporaryDirectory() as tmp:
            tool.UI = Path(tmp)
            tool.SETUP = tool.UI / "setup" / "src"
            tool.SETUP.mkdir(parents=True)
            tool.PAGES = {"setup": ("home",)}
            source = tool.SETUP / "home.js"
            source.write_text("source home\n", encoding="utf-8")
            begin, end = tool.MARKERS["home"]
            page = f"{begin}\nold\n{end}\n"
            target = tool.UI / "setup" / "index.html"
            target.write_text(page, encoding="utf-8")
            self.assertTrue(tool.drift())
            expected = f"{begin}\nsource home\n{end}\n"
            self.assertEqual(tool.sync_text("setup", page), (expected, []))
            target.write_text(expected, encoding="utf-8")
            self.assertEqual(tool.drift(), [])
            for broken in (f"{begin}\nno end\n", f"{begin}\n{end}\n{begin}\n", f"{end}\n{begin}\n"):
                self.assertTrue(tool.sync_text("setup", broken)[1])
            source.unlink()
            self.assertIn("home.js", tool.drift()[0])


class TestImportLayers(unittest.TestCase):
    """A5: utils/ has three layers and an import may only go to its own layer or a lower one:
    foundation -> domain -> app. Every import counts, lazy ones inside functions included. A utils module that is
    not in LAYERS is an error, so a new module has to be placed in a layer on purpose. Names in LAYERS that do not
    exist in utils/ are ignored."""

    LAYERS = {
        "foundation": ["hardware", "gguf", "state", "hub", "hf_discover", "term"],
        "domain": ["hf_radar", "barometer", "local_models", "library", "router", "downloads", "llama_install",
                   "chat_server", "guard", "clients", "detect_tools", "compare", "bench", "engines",
                   "blind_test",      # Labs, Blind Test: uses compare for the run and state for its file's place and lock
                   "engine_host",     # what the two engines share: uses engines and chat_server
                   "ocr_engine",      # the OCR page's engine: uses engine_host, used by ui_server
                   "whisper_server",  # the Speech lab's whisper-server: uses chat_server, downloads, hardware and llama_install
                   "transcribe_engine",   # the Speech lab's engine: uses engine_host, used by ui_server
                   "speech_lab",      # the Speech lab's comparison: stdlib only, takes the two hosts as arguments
                   "external_apps",   # uses engines and chat_server, used by ui_server and guard_run
                   "live_stats",      # the Guard page's "This computer now" card: uses hardware, used by ui_server
                   "one_model"],      # may a model start now: serve, compare and the setup test ask it
        "app": ["ui_server", "model_setup", "guard_run", "serve",
                "setup_common", "setup_speech", "setup_guard", "setup_chat", "setup_models"],   # ui_server's parts
    }
    # (module, imported module) -> why it is still an upward import. Each one is a large change, left for later.
    ALLOWED_UPWARD = {
        ("hf_radar", "model_setup"): "`launchpad radar` opens the New models page by handing model_setup to "
                                     "ui_server.serve, which reads the wizard's functions from it; a lazy import from "
                                     "ui_server would be a cycle with model_setup",
        ("hf_radar", "ui_server"): "`launchpad radar` with no option opens the page from hf_radar.py itself "
                                   "(launchpad.sh, launchpad.bat), so moving the entry point changes which file the "
                                   "launchers run",
    }

    @classmethod
    def rank(cls):
        return {mod: (rank, name) for rank, (name, mods) in enumerate(cls.LAYERS.items()) for mod in mods}

    @staticmethod
    def present():
        return {path.stem for path in UTILS}

    @staticmethod
    def imports_of(mod):
        """utils modules that utils/<mod>.py imports, at any depth -> {name: first line number}."""
        found = {}
        for node in ast.walk(ast.parse(source(ROOT / "utils" / f"{mod}.py"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                found.setdefault(name.split(".")[0], node.lineno)
        return {name: line for name, line in found.items() if name in TestImportLayers.present()}

    @staticmethod
    def find_cycle(graph):
        """A simple DFS: the first import cycle found as a list of module names, or None."""
        done, on_path = set(), []

        def visit(node):
            on_path.append(node)
            for nxt in sorted(graph.get(node, ())):
                if nxt in on_path:
                    return on_path[on_path.index(nxt):] + [nxt]
                if nxt not in done:
                    cycle = visit(nxt)
                    if cycle:
                        return cycle
            on_path.pop()
            done.add(node)
            return None

        for start in sorted(graph):
            if start not in done:
                cycle = visit(start)
                if cycle:
                    return cycle
        return None

    def test_every_utils_module_is_placed_in_a_layer(self):
        unplaced = sorted(self.present() - set(self.rank()))
        self.assertEqual(unplaced, [], "add each new utils module to a layer in TestImportLayers.LAYERS")

    def test_imports_only_go_down_the_layers(self):
        rank, found = self.rank(), []
        for mod in sorted(self.present() & set(rank)):
            for dep, line in self.imports_of(mod).items():
                if dep not in rank or rank[dep][0] <= rank[mod][0] or (mod, dep) in self.ALLOWED_UPWARD:
                    continue
                found.append(f"utils/{mod}.py:{line} imports {dep} ({rank[mod][1]} -> {rank[dep][1]})")
        self.assertEqual(found, [], "an import may only go to its own layer or a lower one")

    def test_allowlist_entries_are_still_real_imports(self):
        stale = [f"{mod} -> {dep}" for (mod, dep) in self.ALLOWED_UPWARD if dep not in self.imports_of(mod)]
        self.assertEqual(stale, [], "remove allowlist entries that no longer exist")

    def test_no_import_cycles(self):
        """Checked without the allowlisted upward imports, which are already reported above."""
        graph = {mod: {dep for dep in self.imports_of(mod) if (mod, dep) not in self.ALLOWED_UPWARD}
                 for mod in self.present()}
        cycle = self.find_cycle(graph)
        self.assertIsNone(cycle, "an import cycle: " + " -> ".join(cycle or []))


def load_runner(name="lp_run_gate"):
    spec = importlib.util.spec_from_file_location(name, HERE / "run.py")
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    return run


class TestRunnerRefusesAnOldPython(unittest.TestCase):
    """`python launchpad/tests/run.py` takes whatever `python` is on PATH. Seen: the whole suite passed on a system
    Python 3.13 although 3.14 is the only version the project supports, so a green local run meant nothing. The runner
    now refuses an older Python first, in the same words as every program with a command line (term.require_python)."""

    def test_an_older_python_is_refused_before_anything_runs(self):
        run = load_runner()
        with unittest.mock.patch.object(sys, "version_info", (3, 13, 9, "final", 0)), \
                unittest.mock.patch.object(run, "run_selected") as selected:
            with self.assertRaises(SystemExit) as ctx:
                run.main(["--list"])
        self.assertIn("3.13.9", str(ctx.exception.code))
        self.assertIn("3.14", str(ctx.exception.code))
        selected.assert_not_called()


class TestTestedRecord(unittest.TestCase):
    """A passing run of the whole suite records which code it tested (the git tree, and only when nothing is
    uncommitted or untracked), so the push hook does not test the same code a second time. The record matches that
    exact tree and nothing else: one changed, new or committed file and the hook runs the tests again."""

    def setUp(self):
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        self.repo = Path(tempfile.mkdtemp(prefix="lp-tested-"))
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.git("init", "-q")
        (self.repo / "a.txt").write_text("one\n", encoding="utf-8")
        self.commit()
        self.run_mod = load_runner("lp_run_tested")

    def git(self, *args):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              cwd=self.repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def test_a_clean_checkout_is_recorded_and_found(self):
        self.assertTrue(self.run_mod.record_tested(self.repo, "full"))
        found = self.run_mod.tested(self.repo)
        self.assertEqual(found["mode"], "full")
        self.assertEqual(found["tree"], self.git("rev-parse", "HEAD^{tree}"))

    def test_the_record_is_kept_inside_git_so_it_is_never_committed(self):
        self.assertTrue(self.run_mod.record_tested(self.repo, "full"))
        self.assertEqual(self.git("status", "--porcelain"), "")
        path = self.run_mod.record_path(self.repo)
        self.assertTrue(path.is_file())
        self.assertIn(".git", path.parts)

    def test_a_changed_or_untracked_file_is_neither_recorded_nor_matched(self):
        self.assertTrue(self.run_mod.record_tested(self.repo, "full"))
        (self.repo / "a.txt").write_text("two\n", encoding="utf-8")
        self.assertIsNone(self.run_mod.tested(self.repo), "an uncommitted change was not tested")
        self.assertFalse(self.run_mod.record_tested(self.repo, "full"))
        self.git("checkout", "--", "a.txt")
        self.assertIsNotNone(self.run_mod.tested(self.repo))
        (self.repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        self.assertIsNone(self.run_mod.tested(self.repo), "an untracked file can change what the tests import")

    def test_a_new_commit_does_not_match_the_old_record(self):
        self.assertTrue(self.run_mod.record_tested(self.repo, "full"))
        (self.repo / "a.txt").write_text("two\n", encoding="utf-8")
        self.commit()
        self.assertIsNone(self.run_mod.tested(self.repo))

    def test_the_tree_must_be_the_one_the_run_started_on(self):
        start = self.run_mod.tree_state(self.repo)
        (self.repo / "a.txt").write_text("two\n", encoding="utf-8")
        self.commit()
        self.assertFalse(self.run_mod.record_tested(self.repo, "full", start), "the code changed during the run")

    def test_only_a_whole_run_on_this_machine_is_recorded(self):
        run = self.run_mod
        self.assertEqual(run.record_mode(run.parse_args([])), "full")
        self.assertEqual(run.record_mode(run.parse_args(["--fast", "--quiet", "--jobs", "2"])), "fast")
        for partial in (["-k", "x"], ["--as", "mac"], ["--list"], ["--classes", "f.txt"]):
            self.assertIsNone(run.record_mode(run.parse_args(partial)), partial)


class TestFreePort(unittest.TestCase):
    """fakes.free_port(): a port no other test process is given. CI once failed (409, not 202): a parallel process
    took a port-0 answer before the server started."""

    def test_ports_are_below_the_automatic_ranges_and_never_repeat(self):
        import fakes
        ports = [fakes.free_port() for _ in range(20)]
        self.assertEqual(len(set(ports)), 20)
        for port in ports:
            self.assertTrue(20000 <= port <= 31999, port)

    def test_many_ports_do_not_use_up_the_open_files(self):
        """macOS allows 256 open files by default, and one serial run asks for more ports than that."""
        import fakes
        held = len(fakes._reserved)
        ports = {fakes.free_port() for _ in range(400)}
        self.assertEqual(len(ports), 400)
        self.assertLess(len(fakes._reserved) - held, 10)

    def test_a_second_process_gets_different_ports(self):
        import fakes
        mine = {fakes.free_port() for _ in range(5)}
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import fakes\n"
                "print(*[fakes.free_port() for _ in range(40)])")
        out = subprocess.run([sys.executable, "-c", code, str(HERE)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        theirs = {int(p) for p in out.stdout.split()}
        self.assertEqual(len(theirs), 40)
        self.assertEqual(mine & theirs, set())


class TestParallelRunner(unittest.TestCase):
    """`run.py --jobs N` runs the selected test classes in N processes (measured: 341 s one process, 182 s with four
    on a 4-core Linux machine). A class stays whole in one process (its setUpClass), every selected test runs exactly
    once, and the exit code is the worst of the parts, so a failure anywhere fails the run."""

    IDS = ["m1.TestA.test_1", "m1.TestA.test_2", "m1.TestB.test_1", "m2.TestBrowser.test_1",
           "m2.TestC.test_1", "m2.TestC.test_2", "m2.TestC.test_3", "m3.TestD.test_1"]

    def test_chunks_keep_classes_whole_and_cover_each_class_once(self):
        run = load_runner()
        chunks = run.chunks(self.IDS, 2)
        names = [name for chunk in chunks for name in chunk]
        self.assertEqual(sorted(names), ["m1.TestA", "m1.TestB", "m2.TestBrowser", "m2.TestC", "m3.TestD"])
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(chunks[0], ["m2.TestBrowser"], "a known slow class starts first, on its own")

    def test_jobs_auto_and_the_options_it_cannot_combine_with(self):
        run = load_runner()
        self.assertEqual(run.parse_args([]).jobs, 1)
        for cpus, jobs in ((None, 2), (1, 2), (2, 4), (3, 6), (4, 8), (64, 8)):      # most tests wait: two processes per CPU
            with unittest.mock.patch.object(run.os, "cpu_count", return_value=cpus):
                self.assertEqual(run.parse_args(["--jobs", "auto"]).jobs, jobs, cpus)
        self.assertEqual(run.parse_args(["--jobs=3"]).jobs, 3)
        for bad in (["--jobs", "0"], ["--jobs", "2", "--cov"]):
            with self.subTest(bad=bad), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                run.parse_args(bad)

    def test_a_parallel_run_runs_the_same_tests_and_passes(self):
        select = ["-k", "test_docs.TestDevLedger", "-k", "test_harness.TestPythonMinimum"]
        listed = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "--list", *select],
                                capture_output=True, text=True, timeout=60)
        count = len(listed.stdout.split())
        self.assertGreater(count, 5)
        done = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "--quiet", "--jobs", "2", *select],
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f"PASS: {count} test runs", done.stdout)

    def test_the_worst_exit_code_wins(self):
        run = load_runner()
        self.assertEqual(run.worst([0, 0]), 0)
        self.assertEqual(run.worst([0, 1, 0]), 1)
        self.assertEqual(run.worst([2, 0]), 2)


class TestRunnerNoticesSilentFaults(unittest.TestCase):
    """A test can pass while the program it drives fails out of its sight: in a background thread, in the handler of a
    server, in a request to the internet whose error the code swallows, or in the environment it leaves behind for the next
    test. The runner makes each of these a failure of the test that ran. The tests below run in a process of their own: this
    one is watched too."""
    INNER = '''
import contextlib, os, socket, socketserver, sys, tempfile, threading, unittest

def serve_once(error):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            raise error
    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        socket.create_connection(server.server_address, timeout=10).close()
        server.handle_request()

class Inner(unittest.TestCase):
    def test_quiet(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            socket.create_connection(server.getsockname(), timeout=10).close()
        socket.getaddrinfo("localhost", 80)
        t = threading.Thread(target=sys.exit)                   # how a thread may end itself
        t.start()
        t.join()
        with unittest.mock.patch.dict(os.environ, {"LP_X": "1"}):
            pass
    def test_a_client_that_left(self):
        serve_once(ConnectionResetError("gone"))
        serve_once(TimeoutError("quiet"))
    def test_thread(self):
        t = threading.Thread(target=lambda: {}["lost"], name="worker")
        t.start()
        t.join()
    def test_handler(self):
        serve_once(TypeError("oops"))
    def test_handler_without_its_file(self):
        serve_once(FileNotFoundError("page.html"))              # an OSError too, and no fault of the client
    def test_finalizer(self):
        class Bad:
            def __del__(self):
                raise ValueError("late")
        Bad()
    def test_internet(self):
        with contextlib.suppress(OSError):
            socket.create_connection(("192.0.2.1", 443), timeout=1)
        with contextlib.suppress(OSError):
            socket.getaddrinfo("huggingface.co", 443)
        with contextlib.suppress(OSError):
            socket.gethostbyname("api.github.com")
    def test_environment(self):
        os.environ["LP_LEFT"] = "secret value"
    def test_folder(self):
        os.chdir(os.path.dirname(os.getcwd()))
    def test_folder_that_is_gone(self):                         # Windows removes no folder that is in use
        gone = tempfile.mkdtemp()
        os.chdir(gone)
        os.rmdir(gone) if os.name != "nt" else None
    def test_after_the_folder_changed(self):
        pass

class WholeClass(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = threading.Thread(target=lambda: [][0], name="class-worker")
        t.start()
        t.join()
        os.environ["LP_CLASS_LEFT"] = "1"
    def test_of_a_class_with_a_fault_before_it(self):
        pass
'''

    @classmethod
    def setUpClass(cls):
        code = (f"import sys\nsys.path.insert(0, {str(HERE)!r})\nimport run, unittest, unittest.mock\n{cls.INNER}\n"
                "load = unittest.TestLoader().loadTestsFromTestCase\n"
                "suite = unittest.TestSuite([load(Inner), load(WholeClass)])\n"
                "unittest.TextTestRunner(buffer=True, resultclass=run.WatchedResult).run(suite)\n")
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        cls.output = done.stderr
        cls.said = {}                                           # test name -> what its error says
        for block in done.stderr.split("=" * 70)[1:]:
            cls.said[re.search(r"ERROR: (\w+)", block).group(1)] = block

    def test_only_the_tests_with_a_silent_fault_fail(self):
        self.assertEqual(sorted(self.said), ["test_environment", "test_finalizer", "test_folder", "test_folder_that_is_gone",
                                             "test_handler", "test_handler_without_its_file", "test_internet",
                                             "test_of_a_class_with_a_fault_before_it", "test_thread", "the_end_of_the_run"], self.output)

    def test_the_error_names_the_fault(self):
        for name, words in (("test_thread", ["thread worker raised", "KeyError: 'lost'"]), ("test_handler", ["TypeError: oops"]),
                            ("test_finalizer", ["ValueError: late"]), ("test_internet", ["192.0.2.1", "huggingface.co", "api.github.com"]),
                            ("test_of_a_class_with_a_fault_before_it", ["thread class-worker raised", "or just before it"]),
                            ("the_end_of_the_run", ["LP_CLASS_LEFT"]),
                            ("test_environment", ["LP_LEFT"]), ("test_folder", ["working folder"])):
            for word in words:
                self.assertIn(word, self.said.get(name, ""), name)
        self.assertNotIn("secret value", self.output, "a variable is named, its value is not shown")

    def test_a_test_that_hangs_ends_the_run_and_shows_where_each_thread_is(self):
        """Without this a hang only shows as the CI job's time limit, with no word about where."""
        code = (f"import sys\nsys.path.insert(0, {str(HERE)!r})\nimport run, time, unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_hangs(self): time.sleep(60)\n"
                "run.HANG_SECONDS = 1\n"
                "unittest.TextTestRunner(buffer=True, resultclass=run.WatchedResult).run(T('test_hangs'))\n")
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=50)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("in test_hangs", done.stderr)


    PROGRAM = """
import sys, threading, socketserver
sys.path.insert(0, sys.argv[1])
import faults
faults.watch_program()
class Quit(socketserver.BaseRequestHandler):
    def handle(self): raise {error}("in a handler")
if "{where}" == "main":
    raise {error}("in the program")
if "{where}" == "thread":
    t = threading.Thread(target=lambda: [][0], name="inner-worker")
    t.start(); t.join()
if "{where}" == "handler":
    import socket
    server = socketserver.TCPServer(("127.0.0.1", 0), Quit)         # HTTPServer asks for this computer's name: 35 s on macOS CI
    socket.create_connection(server.server_address, timeout=5)
    server.handle_request()
"""

    def program_run(self, tests: str) -> dict:
        """Run these tests under WatchedResult, with a file of their own for the programs they start."""
        with tempfile.TemporaryDirectory() as tmp:
            code = (f"import sys\nsys.path.insert(0, {str(HERE)!r})\nimport run, subprocess, unittest\n"
                    f"PROGRAM = {self.PROGRAM!r}\n"
                    "def program(where, error='KeyError'):\n"
                    "    code = PROGRAM.replace('{where}', where).replace('{error}', error)\n"
                    f"    return subprocess.run([sys.executable, '-c', code, {str(HERE)!r}], capture_output=True, text=True)\n"
                    f"class T(unittest.TestCase):\n{tests}\n"
                    "unittest.TextTestRunner(buffer=True, resultclass=run.WatchedResult).run("
                    "unittest.TestLoader().loadTestsFromTestCase(T))\n")
            done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, LP_TEST_FAULTS=str(Path(tmp) / "faults")))
        return {re.search(r"ERROR: (\w+)", b).group(1): b for b in done.stderr.split("=" * 70)[1:]} or {"": done.stderr}

    def test_a_fault_in_a_program_that_a_test_starts_fails_that_test(self):
        said = self.program_run("    def test_a_main(self): program('main')\n"
                                "    def test_b_quiet(self): program('nothing')\n"
                                "    def test_c_thread(self): program('thread')\n"
                                "    def test_d_handler(self): program('handler')\n"
                                "    def test_e_client_left(self): program('handler', 'ConnectionResetError')\n"
                                "    def test_f_stopped(self): program('main', 'KeyboardInterrupt')\n"
                                "    def test_g_exit(self): program('main', 'SystemExit')\n"
                                "    @classmethod\n"
                                "    def tearDownClass(cls): program('main', 'OSError')\n")
        self.assertEqual(sorted(said), ["test_a_main", "test_c_thread", "test_d_handler", "the_end_of_the_run"], said)
        self.assertIn("OSError: in the program", said["the_end_of_the_run"], "after the last test")
        for name, words in (("test_a_main", "KeyError: 'in the program'"), ("test_c_thread", "thread inner-worker raised"),
                            ("test_d_handler", "KeyError: 'in a handler'")):
            self.assertIn(words, said[name])
            self.assertIn("a program that a test started", said[name])

    def test_a_stand_in_that_is_ending_finishes_its_last_work_before_it_stops(self):
        """Ctrl-C ends a stand-in, and the Guard sends SIGTERM while it ends. Coverage saves on both, and a second save
        inside the first one breaks the data file ("no such table"). Before it ends, SIGTERM keeps its own handler."""
        code = ("import atexit, signal, sys\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "import faults\n"
                "say = lambda text: print(text, flush=True)\n"
                "signal.signal(signal.SIGTERM, lambda *_: say('handler'))\n"
                "def save():\n"
                "    say('save starts')\n"
                "    signal.raise_signal(signal.SIGTERM)\n"
                "    say('save ends')\n"
                "atexit.register(save)\n"                          # coverage does this before the program starts
                "faults.watch_program()\n"
                "signal.raise_signal(signal.SIGTERM)\n")
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run([sys.executable, "-c", code, str(HERE)], capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, LP_TEST_FAULTS=str(Path(tmp) / "faults")))
        self.assertEqual(done.stdout.split("\n")[:-1], ["handler", "save starts", "save ends"], done.stderr)

    def test_a_program_keeps_printing_its_own_fault(self):
        """Its output is what the app under test shows, so the watch may not take the traceback away."""
        with tempfile.TemporaryDirectory() as tmp:
            for where in ("main", "thread", "handler"):
                code = self.PROGRAM.replace("{where}", where).replace("{error}", "KeyError")
                done = subprocess.run([sys.executable, "-c", code, str(HERE)], capture_output=True, text=True, timeout=60,
                                      env=dict(os.environ, LP_TEST_FAULTS=str(Path(tmp) / "faults")))
                self.assertIn("Traceback", done.stderr, where)

    def test_every_stand_in_server_reports_its_faults(self):
        """Each one is run as the tests run it, as a program, with a server that breaks as soon as it serves."""
        scripts = sorted(p for p in HERE.glob("fake_*.py") if "serve_forever()" in source(p))
        self.assertGreaterEqual(len(scripts), 5)
        code = ("import runpy, socketserver, sys\n"
                "def broken(*a, **k): raise RuntimeError('the stand-in broke')\n"
                "socketserver.BaseServer.serve_forever = broken\n"
                "sys.path.insert(0, sys.argv[1])\nsys.argv = sys.argv[2:]\n"
                "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        for script in scripts:
            with self.subTest(script.name), tempfile.TemporaryDirectory() as tmp:
                faults = Path(tmp) / "faults"
                more = ["-m", "x.gguf"] if "llama" in script.name else []
                done = subprocess.run([sys.executable, "-c", code, str(HERE), str(script), "--port", "0", *more],
                                      capture_output=True, text=True, timeout=60, env=dict(os.environ, LP_TEST_FAULTS=str(faults)))
                self.assertTrue(faults.exists(), done.stdout + done.stderr)
                self.assertIn("the stand-in broke", faults.read_text(encoding="utf-8"))
                self.assertIn(script.name, faults.read_text(encoding="utf-8"))

    def test_a_part_of_a_parallel_run_ends_with_its_process_not_with_the_programs_it_left(self):
        """A server that a hanging test started keeps the part's output open: waiting for the output waited for the server."""
        code = ("import subprocess, sys\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "print(child.pid, flush=True)\nsys.exit(1)\n")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            t0 = time.monotonic()
            status, output = load_runner().run_part([sys.executable, "-c", code], Path(tmp) / "out.txt", dict(os.environ))
            took = time.monotonic() - t0
            os.kill(int(output), signal.SIGTERM)
        self.assertEqual(status, 1)
        self.assertLess(took, 40)


class TestShuffledRuns(unittest.TestCase):
    """--shuffle SEED: another order of the classes, and of the tests in each class, always the same for the same seed. A test
    that only passes after another one is found; a class stays whole, so its setUpClass runs once."""

    def order(self, *args) -> list:
        done = subprocess.run([sys.executable, "-I", str(HERE / "run.py"), "--list", "-k", "test_network_faults.", "-k", "test_state.", *args],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split()

    def test_a_seed_gives_one_order_of_the_same_tests_with_whole_classes(self):
        plain, a, again, b = (self.order(*x) for x in ((), ("--shuffle", "a"), ("--shuffle=a",), ("--shuffle", "b")))
        self.assertEqual(a, again)
        self.assertEqual(sorted(a), sorted(plain))
        self.assertEqual(len({tuple(plain), tuple(a), tuple(b)}), 3)
        classes = [t.rsplit(".", 1)[0] for t in a]
        self.assertEqual(sum(x != y for x, y in zip(classes, classes[1:])) + 1, len(set(classes)))

    def test_every_repeat_has_an_order_of_its_own_and_children_get_the_seed(self):
        run = load_runner()
        self.assertEqual([run.order_seed("s", n) for n in (1, 2, 3)], ["s", "s/2", "s/3"])
        self.assertEqual(run.order_seed("", 2), "")
        self.assertEqual(run.child_args(run.parse_args(["--shuffle=s", "--cov"])), ["--shuffle", "s"])


class TestPushGate(unittest.TestCase):
    """The Claude Code hook in .claude/hooks/ blocks `git push` unless the fast suite passes. The Claude Code hooks
    reference (code.claude.com/docs/en/hooks, "Timeouts", read 2026-12-12) says a PreToolUse hook that times out or
    fails "doesn't block the tool call" unless it sets onFailure "block": without it a slow machine pushed untested
    code. The `if` filter keeps the hook to pushes; the script checks again, because that filter is best-effort."""

    def hook_entry(self):
        settings = json.loads(source(REPO / ".claude" / "settings.json"))
        for group in settings["hooks"]["PreToolUse"]:
            for hook in group["hooks"]:
                if "pre_push_gate.py" in hook.get("command", ""):
                    return group, hook
        self.fail("no PreToolUse hook runs pre_push_gate.py")

    def load_hook(self):
        spec = importlib.util.spec_from_file_location("lp_push_gate", REPO / ".claude" / "hooks" / "pre_push_gate.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        return hook

    def call(self, hook, command):
        stdin = io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}))
        err = io.StringIO()
        with unittest.mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stderr(err):
            return hook.main(), err.getvalue()

    def test_the_hook_fires_only_on_a_push_and_a_timeout_or_crash_blocks(self):
        group, hook = self.hook_entry()
        self.assertEqual(group["matcher"], "Bash")
        self.assertEqual(hook["if"], "Bash(git push *)")
        self.assertEqual(hook["onFailure"], "block", "a timed-out or crashed gate must not let the push through")
        self.assertGreaterEqual(hook["timeout"], 1800, "the fast suite took about 11 minutes on the owner's machine")

    def test_a_command_that_only_mentions_git_push_is_not_a_push(self):
        hook = self.load_hook()
        self.assertFalse(hook.is_push('git commit -m "do not git push yet"'))
        self.assertFalse(hook.is_push("echo git push"))
        for command in ("git push", "git push -u origin main", "git -C repo push", "npm test && git push origin x"):
            self.assertTrue(hook.is_push(command), command)

    def test_code_already_tested_is_pushed_without_a_second_run(self):
        hook = self.load_hook()
        runner = unittest.mock.Mock(tested=lambda root: {"mode": "full", "tree": "abc"})
        with unittest.mock.patch.object(hook, "project_python", return_value=Path(sys.executable)), \
                unittest.mock.patch.object(hook, "load_runner", return_value=runner), \
                unittest.mock.patch.object(hook.subprocess, "run") as ran:
            code, err = self.call(hook, "git push -u origin b")
        self.assertEqual(code, 0)
        ran.assert_not_called()
        self.assertIn("already passed", err)

    def test_untested_code_runs_the_fast_suite_in_parallel_and_a_failure_blocks(self):
        hook = self.load_hook()
        runner = unittest.mock.Mock(tested=lambda root: None)
        failed = subprocess.CompletedProcess([], 1, "FAIL: 3 test runs\n", "")
        with unittest.mock.patch.object(hook, "project_python", return_value=Path(sys.executable)), \
                unittest.mock.patch.object(hook, "load_runner", return_value=runner), \
                unittest.mock.patch.object(hook.subprocess, "run", return_value=failed) as ran:
            code, err = self.call(hook, "git push")
        self.assertEqual(code, 2)
        argv = ran.call_args.args[0]
        self.assertIn("--fast", argv)
        self.assertIn("--jobs", argv)
        self.assertIn("Push blocked", err)

    def test_anything_else_is_left_alone(self):
        hook = self.load_hook()
        with unittest.mock.patch.object(hook.subprocess, "run") as ran:
            self.assertEqual(self.call(hook, "git status")[0], 0)
        ran.assert_not_called()


class TestSessionStartHook(unittest.TestCase):
    """A Claude Code session starts with tools/orient.py: where the work stands, in a few lines (the "get your
    bearings" step of Anthropic's long-running agent harness, done once by a program instead of by many reads).
    Other agents run it by hand (AGENTS.md section 0). It only reads and prints, so it must never block or slow a
    session: no onFailure "block", a short timeout, and orient.py itself always exits 0."""

    def test_a_session_starts_with_orient(self):
        settings = json.loads(source(REPO / ".claude" / "settings.json"))
        hooks = [h for group in settings["hooks"].get("SessionStart", []) for h in group["hooks"]
                 if "launchpad/tools/orient.py" in h.get("command", "")]
        self.assertEqual(len(hooks), 1, "one SessionStart hook runs launchpad/tools/orient.py")
        hook = hooks[0]
        self.assertEqual(hook["type"], "command")
        self.assertNotEqual(hook.get("onFailure"), "block", "orientation is help, never a gate")
        self.assertLessEqual(hook.get("timeout", 600), 60, "a slow orient.py must not hold up the session")
        self.assertTrue((REPO / "launchpad" / "tools" / "orient.py").is_file())


class TestCloudSessionStart(unittest.TestCase):
    """A cloud session (CLAUDE_CODE_REMOTE is "true") starts with the project's Python ready: a second SessionStart hook
    sources the bootstrap. On any other computer it does nothing. The command in settings.json itself is run here."""

    def hook(self):
        settings = json.loads(source(REPO / ".claude" / "settings.json"))
        hooks = [h for group in settings["hooks"].get("SessionStart", []) for h in group["hooks"]
                 if "bootstrap.sh" in h.get("command", "")]
        self.assertEqual(len(hooks), 1, "one SessionStart hook runs the bootstrap")
        return hooks[0]

    @staticmethod
    def bash():
        if sys.platform == "win32":     # Git's bash, as Claude Code uses; `bash` on PATH can be WSL's stub
            return str(Path(shutil.which("git")).parent.parent / "bin" / "bash.exe")
        return shutil.which("bash")

    def test_only_a_cloud_session_runs_the_bootstrap(self):
        command = self.hook()["command"]
        for remote, runs in (("true", True), (None, False), ("false", False)):
            with self.subTest(remote=remote), tempfile.TemporaryDirectory() as folder:
                project = Path(folder) / "a project"
                lib = project / "launchpad" / "scripts" / "lib"
                lib.mkdir(parents=True)
                (lib / "bootstrap.sh").write_bytes(b'[ -n "$BASH_VERSION" ] && : > "$CLAUDE_PROJECT_DIR/ran"\n')
                env = dict(os.environ, CLAUDE_PROJECT_DIR=project.as_posix())
                env.pop("CLAUDE_CODE_REMOTE", None)
                if remote is not None:
                    env["CLAUDE_CODE_REMOTE"] = remote
                done = subprocess.run([self.bash(), "-c", command], env=env, cwd=folder, capture_output=True,
                                      text=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual((project / "ran").exists(), runs)

    def test_the_hook_waits_for_the_first_download_and_never_blocks(self):
        hook = self.hook()
        self.assertEqual(hook["type"], "command")
        self.assertEqual(hook["timeout"], 600)
        self.assertNotIn("onFailure", hook)

    def test_the_project_python_may_run_the_tests(self):
        settings = json.loads(source(REPO / ".claude" / "settings.json"))
        self.assertIn("Bash(.venv/bin/python launchpad/tests/run.py:*)", settings["permissions"]["allow"])


class TestDeniedCommands(unittest.TestCase):
    """.claude/settings.json denies the usual commands that lose work for good or write to main. Claude Code matches the
    text of a command against a rule, where `*` is any text; this test does the same. It is a safety net and not a wall:
    a script or `sh -c` passes it."""
    LOSES_WORK = ("git reset --hard", "git reset --hard HEAD~1", "git clean -fd", "git checkout .", "git checkout -- a.py",
                  "git checkout HEAD -- a.py", "git restore a.py", "git stash drop", "git stash clear",
                  "git push --force", "git push -f origin work", "git push origin work --force", "git push origin +work",
                  "git push origin main", "git push -u origin main", "git push origin HEAD:main",
                  "git push origin main --tags", "git push origin HEAD:main --tags", "git push origin HEAD:refs/heads/main",
                  "git push origin HEAD:refs/heads/main --tags", "git push --all origin", "git push --mirror origin",
                  "git checkout -f", "git checkout -f main", "git checkout --force main", "git checkout main -f",
                  "git checkout main --force", "git checkout HEAD a.py", "git switch -f main", "git switch --force main",
                  "git switch --discard-changes main", "git switch main --discard-changes")
    # A rule has no exceptions, so `git restore --staged a.py` is denied with `git restore a.py`: `git reset a.py` does it.
    DAILY = ("git push origin v0.1.0", "git push origin HEAD:refs/heads/main-page", "git checkout HEAD~1",
             "git checkout -b fix/force-stop origin/main", "git switch -c fix/all-pages", "git switch fix/main-f",
"git push -u origin claude/main-page", "git push origin plan/big-b", "git push origin --delete plan/big-b",
             "git checkout -b plan/big-b origin/main", "git checkout main", "git switch main", "git reset a.py",
             "git stash", "git stash pop", "git commit -m 'Clean the main page'", "git fetch origin main",
             "git merge origin/main", "git status", "git diff origin/main...HEAD")

    def test_the_commands_that_lose_work_are_denied_and_daily_work_is_not(self):
        deny = json.loads(source(REPO / ".claude" / "settings.json"))["permissions"]["deny"]
        rules = [re.escape(r[5:-1]).replace(r"\*", ".*") for r in deny if r.startswith("Bash(")]

        def denied(command):
            return any(re.fullmatch(r, command, re.S) for r in rules)

        self.assertEqual([c for c in self.LOSES_WORK if not denied(c)], [], "not denied")
        self.assertEqual([c for c in self.DAILY if denied(c)], [], "denied, but daily work needs it")


class TestSkillsSync(unittest.TestCase):
    """Claude Code finds skills in .claude/skills/ only. tools/skills_sync.py copies .agents/skills/ there byte for
    byte; a stale, missing or extra copy is a failing test."""

    @staticmethod
    def sync_tool():
        spec = importlib.util.spec_from_file_location("skills_sync", ROOT / "tools" / "skills_sync.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    @staticmethod
    def sources():
        base = REPO / ".agents" / "skills"
        return sorted(p.relative_to(base).as_posix() for p in base.rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts)

    def test_the_copies_equal_the_sources_and_are_real_files(self):
        self.assertEqual(self.sync_tool().drift(), [], "run python launchpad/tools/skills_sync.py")
        copies = REPO / ".claude" / "skills"
        found = sorted(p.relative_to(copies).as_posix() for p in copies.rglob("*") if not p.is_dir())
        self.assertEqual(found, self.sources())
        for rel in found:
            self.assertEqual((copies / rel).read_bytes(), (REPO / ".agents" / "skills" / rel).read_bytes(), rel)
        self.assertEqual([p for p in (copies, *copies.rglob("*")) if p.is_symlink()], [], "no symbolic links")

    def test_drift_is_put_right_and_a_file_with_no_source_is_reported_never_deleted(self):
        """A file with no source can be the user's own git-ignored skill, which nothing could bring back."""
        tool = self.sync_tool()
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder) / "src", Path(folder) / "dst"
            (src / "a").mkdir(parents=True)
            (src / "a" / "SKILL.md").write_bytes(b"one\r\ntwo\n")
            (dst / "mine").mkdir(parents=True)
            (dst / "mine" / "SKILL.md").write_bytes(b"personal")

            def run(*argv):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    return tool.main(list(argv)), err.getvalue()

            with unittest.mock.patch.object(tool, "SOURCE", src), unittest.mock.patch.object(tool, "COPIES", dst):
                code, err = run("--check")
                self.assertEqual(code, 1)
                self.assertIn("a/SKILL.md", err)
                self.assertFalse((dst / "a").exists(), "--check changes nothing")
                code, err = run()
                self.assertEqual(code, 1)
                for words in ("mine/SKILL.md", "remove it by hand", "~/.claude/skills/"):
                    self.assertIn(words, err)
                self.assertEqual((dst / "mine" / "SKILL.md").read_bytes(), b"personal")
                self.assertEqual((dst / "a" / "SKILL.md").read_bytes(), b"one\r\ntwo\n")
                (dst / "a" / "SKILL.md").write_bytes(b"one\ntwo\n")
                self.assertEqual(len(tool.drift()), 2, "a changed copy, even in line endings only")
                (dst / "mine" / "SKILL.md").unlink()
                (dst / "mine").rmdir()
                self.assertEqual(run(), (0, ""))

    def test_a_link_where_a_copy_belongs_is_replaced_and_a_linked_copies_folder_is_left_alone(self):
        tool = self.sync_tool()
        with tempfile.TemporaryDirectory() as folder:
            src, dst, other = (Path(folder) / n for n in ("src", "dst", "other"))
            for name in ("a", "b"):
                (src / name).mkdir(parents=True)
                (src / name / "SKILL.md").write_bytes(b"new")
            (dst / "a").mkdir(parents=True)
            other.mkdir()
            (other / "SKILL.md").write_bytes(b"elsewhere")
            try:
                (dst / "a" / "SKILL.md").symlink_to(other / "SKILL.md")
                (dst / "b").symlink_to(other, target_is_directory=True)
            except OSError:
                return              # Windows without the right to make links: there is no link to meet
            quiet = contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())
            with unittest.mock.patch.object(tool, "SOURCE", src), quiet[0], quiet[1]:
                with unittest.mock.patch.object(tool, "COPIES", dst):
                    self.assertEqual(tool.main([]), 0)
                for name in ("a", "b"):
                    self.assertFalse((dst / name).is_symlink() or (dst / name / "SKILL.md").is_symlink(), name)
                    self.assertEqual((dst / name / "SKILL.md").read_bytes(), b"new")
                linked = Path(folder) / "linked"
                linked.symlink_to(other, target_is_directory=True)
                with unittest.mock.patch.object(tool, "COPIES", linked):
                    self.assertEqual(tool.main([]), 1)
                self.assertTrue(linked.is_symlink())
            self.assertEqual([p.name for p in other.iterdir()], ["SKILL.md"], "nothing was written through a link")
            self.assertEqual((other / "SKILL.md").read_bytes(), b"elsewhere")

    def test_git_takes_only_copies_that_have_a_source(self):
        """.gitignore names each copy, so a personal skill in .claude/skills/ is never committed."""
        want, folders = ["!.claude/skills/", ".claude/skills/*"], []
        for rel in self.sources():
            parts = rel.split("/")
            for depth in range(1, len(parts)):
                folder = ".claude/skills/" + "/".join(parts[:depth])
                if folder not in folders:
                    folders.append(folder)
                    want += [f"!{folder}/", f"{folder}/*"]
            want.append(f"!.claude/skills/{rel}")
        lines = [l for l in source(REPO / ".gitignore").splitlines() if l.lstrip("!").startswith(".claude/skills")]
        self.assertEqual(sorted(lines), sorted(want))

    def test_every_link_in_a_skill_resolves_in_both_places(self):
        for base in (REPO / ".agents" / "skills", REPO / ".claude" / "skills"):
            pages = sorted(base.rglob("*.md"))
            self.assertTrue(pages, base)
            for page in pages:
                for target in re.findall(r"\]\(([^)\s#]+)", source(page)):
                    if "://" not in target:
                        self.assertTrue((page.parent / target).exists(), f"{page.relative_to(REPO)}: {target}")


class TestWorkflowPins(unittest.TestCase):
    """Every workflow file, not only ci.yml: actions pinned to a full commit with the version as a comment, one
    checkout pin that keeps no credentials, a named uv version, a read-only token and a time limit on every job."""

    FOLDER = REPO / ".github" / "workflows"
    REQUIRED = ("ci.yml", "llama-latest.yml")

    @staticmethod
    def problems(text):
        found = []
        text = re.sub(r"(?m)^\s*#.*\n", "", text)
        for line in text.splitlines():
            if re.search(r"\buses:", line) and not re.search(r"\buses:\s*[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*\b", line):
                found.append(f"not a full-commit pin with a version comment: {line.strip()}")
        for step in re.split(r"(?m)^\s+- ", text):
            if "actions/checkout@" in step and not re.search(r"(?m)^\s+persist-credentials: false$", step):
                found.append("a checkout keeps its credentials")
            if "astral-sh/setup-uv@" in step and not re.search(r'(?m)^\s+version: "\d+\.\d+\.\d+"$', step):
                found.append("a setup-uv names no uv version")
        if not re.search(r"(?m)^permissions:\n  contents: read\n(?!  )", text):
            found.append("the top-level permissions are not exactly contents: read")
        if len(re.findall(r"(?m)^\s*permissions:", text)) > 1 or re.search(r":\s*write(-all)?\s*$", text, re.M):
            found.append("a job changes the permissions")
        jobs = re.split(r"(?m)^  (?=[\w-]+:\s*$)", text.partition("\njobs:\n")[2])
        jobs = [j for j in jobs if j.strip()]
        if not jobs:
            found.append("no jobs were found")
        for job in jobs:
            if not re.search(r"(?m)^    timeout-minutes: \d+", job):
                found.append(f"job {job.split(':', 1)[0]} has no time limit")
        return found

    def workflows(self):
        paths = sorted(self.FOLDER.glob("*.yml")) + sorted(self.FOLDER.glob("*.yaml"))
        for name in self.REQUIRED:
            self.assertIn(self.FOLDER / name, paths, f"{name} is missing")
        return paths

    def test_each_workflow_is_pinned_and_limited(self):
        for path in self.workflows():
            with self.subTest(workflow=path.name):
                self.assertEqual(self.problems(source(path)), [])

    def test_all_workflows_share_one_checkout_pin(self):
        pins = {p for path in self.workflows() for p in re.findall(r"actions/checkout@(\S+)", source(path))}
        self.assertEqual(len(pins), 1, f"checkout steps disagree: {sorted(pins)}")

    def test_the_check_catches_each_fault(self):
        sha = "0" * 40
        good = (f"name: x\npermissions:\n  contents: read\njobs:\n  a:\n    timeout-minutes: 5\n    steps:\n"
                f"      - uses: actions/checkout@{sha} # v7.0.1\n        with:\n          persist-credentials: false\n"
                f"      - uses: astral-sh/setup-uv@{sha} # v10.4.2\n        with:\n          version: \"0.11.32\"\n")
        self.assertEqual(self.problems(good), [])
        for old, new in ((f"checkout@{sha}", "checkout@v7"), (" # v10.4.2", ""), ("credentials: false", "credentials: true"),
                         ('version: "0.11.32"', 'version: "latest"'), ("contents: read", "contents: write"),
                         ("  contents: read\n", "  contents: read\n  packages: read\n"),
                         ("    timeout-minutes: 5\n", ""),
                         ("  a:\n", "  b:\n    steps: []\n  a:\n")):
            with self.subTest(new=new):
                self.assertNotEqual(self.problems(good.replace(old, new)), [])


class TestCiSpendsNoTimeOnStaleRuns(unittest.TestCase):
    """A new push to a pull request cancels the run for the push before it, and a hung job stops instead of running
    to GitHub's default limit. Pushes to main are never cancelled: each one is tested."""

    def test_concurrency_cancels_superseded_pull_request_runs(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        self.assertRegex(text, r"(?m)^concurrency:\n  group: .*github\.ref")
        self.assertRegex(text, r"(?m)^  cancel-in-progress: \$\{\{ github\.event_name == 'pull_request' \}\}")

    def test_the_os_matrix_and_the_personas_run_in_parallel_and_coverage_in_one_process(self):
        """Seven jobs are seven full runs: --jobs auto cut a full run from 341 s to about 100 s on a 4-core Linux
        machine. The coverage job stays on one process: run.py measures one process and refuses --cov with --jobs."""
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        self.assertIn("run: python launchpad/tests/run.py --quiet --as ${{ matrix.persona }} --shuffle ${{ matrix.persona }} --jobs auto\n", text)
        self.assertIn("run: python launchpad/tests/run.py --quiet --jobs auto\n", text)
        self.assertIn("run: python launchpad/tests/run.py --quiet --cov --min 90\n", text)

    def test_every_job_has_a_time_limit(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        jobs = text.split("\njobs:\n", 1)[1]
        blocks = re.split(r"(?m)^  (?=[\w-]+:\n)", jobs)
        names = [b.split(":", 1)[0] for b in blocks if b.strip() and not b.startswith("#")]
        self.assertEqual(sorted(names), ["audit", "browser", "coverage", "personas", "test"])
        for block in blocks:
            if block.strip() and not block.startswith("#"):
                self.assertRegex(block, r"\n    timeout-minutes: \d+", block.split(":", 1)[0])


class TestCiAuditsEveryWeek(unittest.TestCase):
    """The advisory audit runs on a weekly schedule as well as on pushes, so a new advisory against a package we already
    pin shows up without anyone pushing. On the schedule only the audit runs: the test jobs cost minutes on three OSes
    and say nothing new when no code changed."""

    def test_external_locks_are_audited_separately(self):
        # The apps share packages. pip-audit rejects duplicate pins in a single invocation.
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        steps = [step for step in text.split("\n      - ") if "launchpad/external-apps/" in step]
        self.assertEqual(len(steps), 2)
        for app in ("mlflow", "open-webui"):
            matches = [s for s in steps if f"launchpad/external-apps/{app}/requirements.lock" in s]
            self.assertEqual(len(matches), 1)
            self.assertIn("continue-on-error: true", matches[0])
            self.assertIn("uvx pip-audit", matches[0])
            self.assertEqual(matches[0].count("requirements.lock"), 1)

    def test_a_weekly_schedule_and_a_manual_start_exist(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        on = text.split("\npermissions:", 1)[0]
        self.assertRegex(on, r"(?m)^  schedule:\n    - cron: '\d{1,2} \d{1,2} \* \* \d'",
                         "one weekly cron line: minute, hour, any day of the month, any month, one weekday")
        self.assertRegex(on, r"(?m)^  workflow_dispatch:", "a person can start the audit by hand")

    def test_only_the_audit_runs_on_the_schedule_and_by_hand(self):
        text = source(REPO / ".github" / "workflows" / "ci.yml")
        jobs = text.split("\njobs:\n", 1)[1]
        blocks = [b for b in re.split(r"(?m)^  (?=[\w-]+:\n)", jobs) if b.strip() and not b.startswith("#")]
        for block in blocks:
            name = block.split(":", 1)[0]
            skipped = "\n    if: github.event_name == 'push' || github.event_name == 'pull_request'\n" in block
            if name == "audit":
                self.assertFalse(skipped, "the audit is the job the schedule exists for")
            else:
                self.assertTrue(skipped, f"{name} would run on the schedule; it is for the audit only")


class TestWaitUntil(unittest.TestCase):
    """fakes.wait_until: the wait the stand-in download tests use. They waited a fixed 5 s (100 polls of 0.05 s); on a
    slow Windows machine a download that finished a moment later failed the test with its state already 'done'."""

    def clocks(self):
        now = [0.0]
        return (lambda: now[0]), (lambda s: now.__setitem__(0, now[0] + s))

    def test_a_job_that_finishes_after_six_seconds_is_still_seen(self):
        from fakes import wait_until
        clock, sleep = self.clocks()
        self.assertEqual(wait_until(lambda: "done" if clock() >= 6 else "downloading", lambda s: s == "done",
                                    clock=clock, sleep=sleep), "done")

    def test_it_returns_at_once_when_the_job_is_already_done(self):
        from fakes import wait_until
        clock, sleep = self.clocks()
        wait_until(lambda: "done", lambda s: s == "done", clock=clock, sleep=sleep)
        self.assertEqual(clock(), 0.0, "no waiting when there is nothing to wait for")

    def test_a_job_that_never_finishes_gives_up_and_returns_the_last_state(self):
        from fakes import wait_until
        clock, sleep = self.clocks()
        self.assertEqual(wait_until(lambda: "downloading", lambda s: s == "done", seconds=3, clock=clock, sleep=sleep),
                         "downloading")
        self.assertGreaterEqual(clock(), 3)
        self.assertLess(clock(), 3.5, "it stops at the limit, not long after")


class TestSparseFile(unittest.TestCase):
    """A stand-in download has the advertised length without the bytes (fakes.make_sparse_file)."""
    GB3 = 3 * 1024 ** 3

    def test_large_download_does_not_zero_fill_the_file(self):
        import fakes
        # Windows FileIO.truncate uses _chsize_s, which writes every new byte.
        # Count that cost without actually writing a multi-GB file on any host.
        size = 8 * 1024 ** 3
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.gguf"
            with path.open("wb") as file:
                # Delegate fileno to the real file for the NTFS sparse control call.
                stream = unittest.mock.MagicMock(wraps=file)
                stream.__enter__.return_value = stream
                stream.truncate.return_value = size
                with unittest.mock.patch.object(fakes, "open", return_value=stream, create=True):
                    fakes.make_sparse_file(path, size)
                stream.truncate.assert_not_called()
                self.assertLessEqual(sum(len(call.args[0]) for call in stream.write.call_args_list), 1)
            self.assertEqual(path.stat().st_size, size)

    def test_empty_download_clears_an_existing_file(self):
        from fakes import make_sparse_file
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.gguf"
            path.write_bytes(b"old")
            make_sparse_file(path, 0)
            self.assertEqual(path.read_bytes(), b"")

    def test_a_3_gb_file_takes_no_disk_and_reads_as_zeros(self):
        sys.path.insert(0, str(HERE))
        from fakes import make_sparse_file
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.gguf"
            make_sparse_file(path, self.GB3)
            info = path.stat()
            self.assertEqual(info.st_size, self.GB3)
            if os.name != "nt":      # st_blocks exists on POSIX only; on Windows only CI can say
                self.assertLess(info.st_blocks * 512, 1024 * 1024)
            with open(path, "rb") as f:
                self.assertEqual(f.read(4096), b"\0" * 4096)
                f.seek(self.GB3 - 4096)
                self.assertEqual(f.read(), b"\0" * 4096)

    def test_an_existing_file_is_cut_to_the_new_size(self):
        sys.path.insert(0, str(HERE))
        from fakes import make_sparse_file
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x"
            path.write_bytes(b"abc" * 100)
            make_sparse_file(path, 10)
            self.assertEqual(path.read_bytes(), b"\0" * 10)


if __name__ == "__main__":
    unittest.main()
