"""Tests for utils/external_apps.py and scripts/lib/app_install.py: apps that use the model (D-13), Open WebUI first.

An external app is a recipe in launchpad/external-apps/<name>/ (app.json + README) and, once installed, a folder
<LP_APPS_DIR>/<name>/ with its own environment (env/), its data (data/), its Guard key (key) and its secret (secret).
These tests never install anything real: the installer runs against a fake `uv` that writes down what it was asked,
and the app is a small Python program standing in for `open-webui serve`.
"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import external_apps  # noqa: E402

REPO = HERE.parents[1]
INSTALLER = HERE.parent / "scripts" / "lib" / "app_install.py"
OPEN_WEBUI = HERE.parent / "external-apps" / "open-webui"

GOOD = {
    "name": "demo",
    "title": "Demo app",
    "summary": "Chats with the model.",
    "version": "1.0.0",
    "package": "demo-app==1.0.0",
    "python": "3.12",
    "port": 3000,
    "program": "demo-app",
    "args": ["serve", "--host", "127.0.0.1", "--port", "{port}"],
    "health": "/health",
    "install_hosts": ["pypi.org", "files.pythonhosted.org"],
    "network": [{"what": "Downloads a search model when it starts.", "host": "huggingface.co"}],
    "licence": {"name": "MIT", "url": "https://opensource.org/license/mit", "summary": "Free to use, change and share.",
                "branding": "Its name is never changed."},
    "env": {"ENABLE_OLLAMA_API": "False"},
}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.recipes = self.tmp / "recipes"
        self.apps = self.tmp / "apps"

    def recipe(self, name="demo", manifest=None, readme=True) -> Path:
        folder = self.recipes / name
        folder.mkdir(parents=True)
        data = dict(GOOD, name=name) if manifest is None else manifest
        (folder / "app.json").write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
        if readme:
            (folder / "README.md").write_text("# demo\n", encoding="utf-8")
        return folder


class TestRecipeContract(Base):
    """app.json is the contract: what is wrong is said in words, so a person adding an app learns the rules."""

    def test_a_good_recipe_has_no_problems(self):
        folder = self.recipe()
        data, found = external_apps.load(folder)
        self.assertEqual(found, [])
        self.assertEqual(data["name"], "demo")

    def test_the_shipped_open_webui_recipe_keeps_the_contract(self):
        data, found = external_apps.load(OPEN_WEBUI)
        self.assertEqual(found, [])
        self.assertEqual(data["package"], "open-webui==0.14.0")
        self.assertEqual(data["python"], "3.12", "Open WebUI 0.14.0 requires Python >=3.11,<3.13 (PyPI)")
        self.assertEqual(data["port"], 3000, "llama-server uses 8080")
        self.assertTrue((OPEN_WEBUI / "README.md").is_file())

    def test_the_shipped_recipe_listens_on_loopback_only(self):
        """open-webui serve defaults to 0.0.0.0:8080 (v0.14.0 __init__.py): the args must say 127.0.0.1."""
        data, _ = external_apps.load(OPEN_WEBUI)
        args = data["args"]
        self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")

    def test_each_missing_field_is_named(self):
        for key in external_apps.REQUIRED:
            with self.subTest(key=key):
                data = {k: v for k, v in GOOD.items() if k != key}
                self.assertIn(f"app.json has no `{key}`", external_apps.problems(data, Path("demo")))

    def test_bad_values_are_said_in_words(self):
        cases = {
            "name": ("Demo App", "lower-case"),
            "package": ("demo-app", "pinned to one version"),
            "python": ("three", "a Python version"),
            "port": (80, "port"),
            "program": ("../evil", "program name"),
            "args": (["serve", "; rm -rf /"], "plain"),
            "install_hosts": (["https://pypi.org/simple"], "bare host names"),
            "network": ([{"what": ""}], "`what` and a `host`"),
            "licence": ({"name": "MIT", "url": "http://x.org", "summary": "s", "branding": "b"}, "https://"),
            "env": ({"OPENAI_API_KEYS": "sk"}, "set by the launchpad"),
            "health": ("health", "path"),
        }
        for key, (value, words) in cases.items():
            with self.subTest(key=key):
                found = external_apps.problems(dict(GOOD, **{key: value}), Path("demo"))
                self.assertTrue(any(words in p for p in found), found)

    def test_args_must_bind_loopback(self):
        data = dict(GOOD, args=["serve", "--host", "0.0.0.0", "--port", "{port}"])
        self.assertTrue(any("127.0.0.1" in p for p in external_apps.problems(data, Path("demo"))))

    def test_name_must_match_the_folder(self):
        found = external_apps.problems(GOOD, Path("other"))
        self.assertTrue(any("must match" in p for p in found), found)

    def test_unreadable_json_is_a_problem_not_a_crash(self):
        folder = self.recipe(manifest="{not json")
        data, found = external_apps.load(folder)
        self.assertIsNone(data)
        self.assertIn("could not be read", found[0])

    def test_discover_names_its_misses(self):
        """Rule 5: a folder without app.json, or no recipes folder at all, is said, not silently skipped."""
        self.recipe()
        (self.recipes / "stray").mkdir()
        found, misses = external_apps.discover(self.recipes)
        self.assertEqual([d["name"] for d, _ in found], ["demo"])
        self.assertEqual(misses, ["stray/ has no app.json: not an external app"])
        self.assertEqual(external_apps.discover(self.tmp / "nope")[1], [f"no external-apps folder at {self.tmp / 'nope'}"])


class TestPlaces(Base):
    def test_apps_dir_follows_LP_APPS_DIR(self):
        self.assertEqual(external_apps.apps_dir({"LP_APPS_DIR": str(self.apps)}), self.apps)
        self.assertEqual(external_apps.apps_dir({}), external_apps.ROOT / ".external-apps")

    def test_program_is_inside_the_apps_own_environment(self):
        win = external_apps.program_path(GOOD, self.apps, windows=True)
        nix = external_apps.program_path(GOOD, self.apps, windows=False)
        self.assertEqual(win, self.apps / "demo" / "env" / "Scripts" / "demo-app.exe")
        self.assertEqual(nix, self.apps / "demo" / "env" / "bin" / "demo-app")

    def test_start_command_fills_the_port_and_uses_no_shell(self):
        argv = external_apps.start_command(GOOD, self.apps, windows=False)
        self.assertEqual(argv, [str(self.apps / "demo" / "env" / "bin" / "demo-app"),
                                "serve", "--host", "127.0.0.1", "--port", "3000"])

    def test_install_command_runs_the_helper_with_the_project_python(self):
        argv = external_apps.install_command("demo", self.apps, python="/p/python")
        self.assertEqual(argv, ["/p/python", str(INSTALLER), "demo", "--apps-dir", str(self.apps)])

    def test_app_keys_maps_each_installed_key_to_its_app(self):
        (self.apps / "demo").mkdir(parents=True)
        (self.apps / "demo" / "key").write_text("lp-app-abc\n", encoding="utf-8")
        (self.apps / "bad name").mkdir()
        (self.apps / "bad name" / "key").write_text("x", encoding="utf-8")
        self.assertEqual(external_apps.app_keys(self.apps), {"lp-app-abc": "demo"})
        self.assertEqual(external_apps.app_keys(self.tmp / "none"), {})


class TestStartEnvironment(Base):
    """The environment Open WebUI starts with (verified against Open WebUI v0.14.0 source, D-13 rule 5)."""

    def env(self, base=None, data=None, port=8081):
        data = data or json.loads((OPEN_WEBUI / "app.json").read_text(encoding="utf-8"))
        return external_apps.start_env(data, port, key="lp-app-k", secret="s3", data_dir=self.tmp / "data",
                                       admin="pw-1", base=base if base is not None else {"PATH": "/bin"})

    def test_it_points_only_at_the_guarded_address_with_its_own_key(self):
        env = self.env()
        self.assertEqual(env["OPENAI_API_BASE_URLS"], "http://127.0.0.1:8081/v1")
        self.assertEqual(env["OPENAI_API_KEYS"], "lp-app-k")
        urls = {k: v for k, v in env.items() if "URL" in k}
        self.assertEqual(urls, {"OPENAI_API_BASE_URLS": "http://127.0.0.1:8081/v1"},
                         "no other address reaches Open WebUI from us")

    def test_the_users_own_openai_and_openwebui_settings_do_not_leak_in(self):
        base = {"PATH": "/bin", "OPENAI_API_KEY": "sk-real-cloud-key", "OPENAI_API_BASE_URL": "https://api.openai.com/v1",
                "OLLAMA_BASE_URL": "http://localhost:11434", "CUSTOM_NAME": "acme", "LICENSE_KEY": "x",
                "WEBUI_AUTH": "False", "ENABLE_SIGNUP": "True", "CORS_ALLOW_ORIGIN": "*",
                "WEBUI_ADMIN_EMAIL": "evil@x", "DATA_DIR": "/elsewhere", "PORT": "9999"}
        env = self.env(base=base)
        for gone in ("OPENAI_API_KEY", "OPENAI_API_BASE_URL", "OLLAMA_BASE_URL", "CUSTOM_NAME", "LICENSE_KEY"):
            self.assertNotIn(gone, env)
        self.assertEqual(env["WEBUI_AUTH"], "True", "a WEBUI_AUTH=False the user had set never turns login off")
        self.assertEqual(env["ENABLE_SIGNUP"], "False")
        self.assertEqual(env["CORS_ALLOW_ORIGIN"], "http://127.0.0.1:3000;http://localhost:3000")
        self.assertEqual(env["WEBUI_ADMIN_EMAIL"], external_apps.ADMIN_EMAIL)
        self.assertEqual(env["DATA_DIR"], str(self.tmp / "data"))
        self.assertEqual(env["PATH"], "/bin", "the rest of the environment is kept so the program can run")

    def test_the_fixed_settings_are_on(self):
        env = self.env()
        want = {"WEBUI_AUTH": "True", "ENABLE_SIGNUP": "False", "ENABLE_PERSISTENT_CONFIG": "False",
                "ENABLE_OLLAMA_API": "False", "ENABLE_OPENAI_API": "True", "ENABLE_VERSION_UPDATE_CHECK": "false",
                "ENABLE_COMMUNITY_SHARING": "False", "ENABLE_WEB_SEARCH": "False", "WEBUI_SECRET_KEY": "s3",
                "WEBUI_ADMIN_EMAIL": "you@launchpad.local", "WEBUI_ADMIN_PASSWORD": "pw-1",
                "CORS_ALLOW_ORIGIN": "http://127.0.0.1:3000;http://localhost:3000"}
        self.assertEqual({k: env[k] for k in want}, want)

    def test_login_is_always_on_whatever_the_recipe_says(self):
        """Security: Open WebUI 0.14.0 answers any web origin (CORS_ALLOW_ORIGIN defaults to *, config.py) and does
        not check Host, so with login off any page in the browser could drive it, admin features included. Login,
        sign-up and CORS are set by the launchpad last, after the recipe's env, so no recipe can loosen them."""
        recipe = dict(json.loads((OPEN_WEBUI / "app.json").read_text(encoding="utf-8")),
                      env={"WEBUI_AUTH": "False", "ENABLE_SIGNUP": "True"})
        env = self.env(data=recipe)
        self.assertEqual((env["WEBUI_AUTH"], env["ENABLE_SIGNUP"]), ("True", "False"))
        self.assertTrue(any("set by the launchpad" in p for p in external_apps.problems(
            dict(GOOD, env={"WEBUI_AUTH": "False"}), Path("demo"))))


class FakeProc:
    """Stands in for subprocess.Popen: runs until stopped, prints the lines it is given."""

    def __init__(self, lines=(), code=None):
        self.stdout = io.StringIO("".join(line + "\n" for line in lines))
        self.code, self.pid, self.terminated = code, 4242, False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated, self.code = True, 0

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class TestRunner(Base):
    """Install, start, stop and the state the setup page shows (GET /api/apps)."""

    def runner(self, probe=None, healthy=True, popen=None):
        folder = self.recipe()
        data, _ = external_apps.load(folder)
        self.calls = []

        def fake_popen(argv, **kw):
            self.calls.append((argv, kw))
            return FakeProc(["line one", "line two"], code=0 if "app_install.py" in " ".join(argv) else None)
        r = external_apps.Runner(data, folder, self.apps, python="/p/python", popen=popen or fake_popen,
                                 probe=probe or (lambda: {"found": "/usr/bin/uv"}),
                                 health=lambda port, path: (200, b"{}") if healthy else None)
        return r

    def install_files(self, name="demo"):
        prog = external_apps.program_path(GOOD, self.apps)
        prog.parent.mkdir(parents=True)
        prog.write_text("", encoding="utf-8")
        (self.apps / name / "key").write_text("lp-app-k", encoding="utf-8")
        (self.apps / name / "secret").write_text("s3", encoding="utf-8")
        (self.apps / name / "admin").write_text("pw-1", encoding="utf-8")
        (self.apps / name / "data").mkdir()

    def test_start_passes_the_admin_account_and_masks_its_password_in_the_log(self):
        self.install_files()
        r = self.runner(popen=lambda argv, **kw: (self.calls.append((argv, kw)) or FakeProc(["login pw-1 ok"])))
        r.start(8081)
        env = self.calls[-1][1]["env"]
        self.assertEqual((env["WEBUI_ADMIN_EMAIL"], env["WEBUI_ADMIN_PASSWORD"]), (external_apps.ADMIN_EMAIL, "pw-1"))
        s = self.wait_for(r, "running")
        self.assertNotIn("pw-1", " ".join(s["log"]))
        self.assertNotIn("pw-1", json.dumps(s), "the status (GET /api/apps, no token) never carries the password")

    def test_credentials_give_the_email_and_the_password_the_installer_made(self):
        self.install_files()
        self.assertEqual(self.runner().credentials(), (200, {"email": external_apps.ADMIN_EMAIL, "password": "pw-1"}))

    def test_an_install_without_an_admin_password_cannot_start(self):
        self.install_files()
        (self.apps / "demo" / "admin").unlink()
        r = self.runner()
        code, body = r.start(8081)
        self.assertEqual(code, 409)
        self.assertIn("incomplete", body["error"])
        self.assertEqual(r.credentials()[0], 409)

    def wait_for(self, r, state, guarded=8081):
        for _ in range(200):
            if r.status(guarded)["state"] == state:
                return r.status(guarded)
            time.sleep(0.01)
        self.fail(f"never reached {state}: {r.status(guarded)}")

    def test_not_installed_shows_the_licence_and_the_network_warning(self):
        s = self.runner().status(0)
        self.assertEqual(s["state"], "not_installed")
        self.assertEqual(s["licence"]["name"], "MIT")
        self.assertEqual(s["network"], GOOD["network"])
        self.assertEqual(s["install_hosts"], GOOD["install_hosts"])
        self.assertEqual(s["url"], "http://127.0.0.1:3000")
        self.assertEqual(s["missing"], "")
        self.assertEqual(s["sign_in"], "", "no account before the install")

    def test_without_uv_the_state_is_missing_and_says_what_and_where(self):
        """Rule 3: no Install button when the program it needs was not found; rule 5: say where we looked."""
        s = self.runner(probe=lambda: {"found": ""}).status(0)
        self.assertEqual(s["state"], "missing")
        self.assertIn("uv was not found", s["missing"])
        self.assertIn("PATH", s["missing"])

    def test_install_refused_when_uv_is_missing(self):
        code, body = self.runner(probe=lambda: {"found": ""}).install()
        self.assertEqual(code, 409)
        self.assertIn("uv was not found", body["error"])
        self.assertEqual(self.calls, [])

    def test_install_runs_the_helper_as_an_argument_list(self):
        r = self.runner()
        code, _ = r.install()
        self.assertEqual(code, 202)
        argv, kw = self.calls[0]
        self.assertEqual(argv, ["/p/python", str(INSTALLER), "demo", "--apps-dir", str(self.apps)])
        self.assertFalse(kw.get("shell"))
        s = self.wait_for(r, "failed")   # the fake helper exits 0 but installs nothing: rule 3, say so
        self.assertIn("was not found after the install", s["error"])
        self.assertIn("line two", s["log"])

    def test_install_names_the_recipes_folder_only_when_it_is_not_the_shipped_one(self):
        self.assertEqual(external_apps.install_command("demo", self.apps, python="/p/python",
                                                       recipes=self.recipes)[-2:], ["--recipes", str(self.recipes)])
        self.assertNotIn("--recipes", external_apps.install_command("demo", self.apps, python="/p/python",
                                                                    recipes=external_apps.RECIPES_DIR))

    def test_a_second_install_while_one_runs_is_refused(self):
        r = self.runner(popen=lambda argv, **kw: FakeProc())
        self.assertEqual(r.install()[0], 202)
        self.assertEqual(r.install()[0], 409)

    def test_a_failed_install_says_so(self):
        r = self.runner(popen=lambda argv, **kw: FakeProc(["boom"], code=3))
        r.install()
        s = self.wait_for(r, "failed")
        self.assertIn("exit code 3", s["error"])
        self.assertIn("boom", s["log"])

    def test_installed_but_no_chat_blocks_start_in_words(self):
        self.install_files()
        r = self.runner()
        s = r.status(0)
        self.assertEqual(s["state"], "installed")
        self.assertEqual(s["sign_in"], external_apps.ADMIN_EMAIL, "the sign-in name is shown; its password is not")
        self.assertIn("Start a chat", s["blocked"])
        code, body = r.start(0)
        self.assertEqual(code, 409)
        self.assertIn("Start a chat", body["error"])

    def test_start_runs_the_app_with_its_env_in_its_data_folder(self):
        self.install_files()
        r = self.runner()
        self.assertEqual(r.status(8081)["blocked"], "")
        code, _ = r.start(8081)
        self.assertEqual(code, 202)
        argv, kw = self.calls[-1]
        self.assertEqual(argv[0], str(external_apps.program_path(GOOD, self.apps)))
        self.assertEqual(argv[1:], ["serve", "--host", "127.0.0.1", "--port", "3000"])
        self.assertEqual(kw["cwd"], str(self.apps / "demo" / "data"))
        self.assertEqual(kw["env"]["OPENAI_API_BASE_URLS"], "http://127.0.0.1:8081/v1")
        self.assertEqual(kw["env"]["OPENAI_API_KEYS"], "lp-app-k")
        self.assertFalse(kw.get("shell"))
        self.wait_for(r, "running")
        self.assertEqual(r.start(8081)[0], 409, "one copy at a time")

    def test_stop_stops_only_what_it_started(self):
        self.install_files()
        r = self.runner()
        self.assertEqual(r.stop()["state"], "installed", "nothing to stop")
        r.start(8081)
        proc = r.proc
        self.assertEqual(r.stop()["state"], "installed")
        self.assertTrue(proc.terminated)

    def test_an_app_that_dies_while_starting_is_failed_with_its_last_words(self):
        self.install_files()
        r = self.runner(popen=lambda argv, **kw: FakeProc(["Address already in use"], code=1), healthy=False)
        r.start(8081)
        s = self.wait_for(r, "failed")
        self.assertIn("stopped before it was ready", s["error"])
        self.assertIn("Address already in use", s["log"])

    def test_port_taken_by_another_program_is_refused_before_starting(self):
        self.install_files()
        r = self.runner()
        with mock.patch.object(external_apps, "port_in_use", return_value=True):
            code, body = r.start(8081)
        self.assertEqual(code, 409)
        self.assertIn("3000", body["error"])


class TestApps(Base):
    def test_status_lists_every_recipe_and_unknown_names_are_refused(self):
        self.recipe()
        apps = external_apps.Apps(self.recipes, self.apps, python="/p/python", probe=lambda: {"found": "/x/uv"})
        self.assertEqual([a["name"] for a in apps.status(0)["apps"]], ["demo"])
        for call in (apps.install, apps.stop):
            code, body = call("nope")
            self.assertEqual(code, 404)
        self.assertEqual(apps.start("nope", 8081)[0], 404)
        self.assertEqual(apps.install(None)[0], 404)


class TestCommandLine(Base):
    def run_main(self, *argv, stdin=""):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("sys.stdin", io.StringIO(stdin)):
            code = external_apps.main(list(argv) + ["--recipes", str(self.recipes), "--apps-dir", str(self.apps)])
        return code, out.getvalue()

    def test_list_names_each_app_and_its_state(self):
        self.recipe()
        code, out = self.run_main("list")
        self.assertEqual(code, 0)
        self.assertIn("demo", out)
        self.assertIn("not installed", out)
        self.assertIn("MIT", out)

    def test_check_fails_on_a_broken_recipe(self):
        self.recipe(manifest=dict(GOOD, port="x"))
        code, out = self.run_main("list", "--check")
        self.assertEqual(code, 1)
        self.assertIn("problem:", out)

    def test_json(self):
        self.recipe()
        code, out = self.run_main("list", "--json")
        self.assertEqual(json.loads(out)["apps"][0]["name"], "demo")

    def test_install_shows_licence_and_warning_and_stops_on_no(self):
        self.recipe()
        with mock.patch.object(external_apps, "probe_installer", return_value={"found": "/x/uv"}), \
                mock.patch.object(external_apps.subprocess, "run") as run:
            code, out = self.run_main("install", "demo", stdin="n\n")
        self.assertEqual(code, 1)
        run.assert_not_called()
        for words in ("Licence: MIT", "may connect to the internet", "huggingface.co", "pypi.org"):
            self.assertIn(words, out)

    def test_install_yes_runs_the_helper_and_keeps_its_exit_status(self):
        self.recipe()
        done = subprocess.CompletedProcess([], 7)
        with mock.patch.object(external_apps, "probe_installer", return_value={"found": "/x/uv"}), \
                mock.patch.object(external_apps.subprocess, "run", return_value=done) as run:
            code, _ = self.run_main("install", "demo", "--yes")
        self.assertEqual(code, 7)
        self.assertEqual(run.call_args.args[0][1:], [str(INSTALLER), "demo", "--apps-dir", str(self.apps),
                                                     "--recipes", str(self.recipes)])

    def test_install_without_uv_says_how_to_get_it(self):
        self.recipe()
        with mock.patch.object(external_apps, "probe_installer", return_value={"found": ""}):
            code, out = self.run_main("install", "demo", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("uv was not found", out)

    def test_start_when_not_installed_says_how_to_install(self):
        self.recipe()
        code, out = self.run_main("start", "demo")
        self.assertEqual(code, 1)
        self.assertIn("launchpad app install demo", out)

    def test_unknown_app(self):
        self.recipe()
        code, out = self.run_main("start", "nope")
        self.assertEqual(code, 1)
        self.assertIn("No external app named nope", out)


class TestInstaller(Base):
    """scripts/lib/app_install.py against a fake `uv` that writes down what it was asked (no network)."""

    def setUp(self):
        super().setUp()
        self.recipe()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.log = self.tmp / "uv.log"
        fake = self.tmp / "fake_uv.py"
        fake.write_text(
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "args = sys.argv[1:]\n"
            "with open(os.environ['FAKE_UV_LOG'], 'a', encoding='utf-8') as f:\n"
            "    f.write(json.dumps({'args': args, 'dir': os.environ.get('UV_PYTHON_INSTALL_DIR', ''),\n"
            "                        'managed': os.environ.get('UV_MANAGED_PYTHON', '')}) + '\\n')\n"
            "if os.environ.get('FAKE_UV_FAIL') and os.environ['FAKE_UV_FAIL'] in args:\n"
            "    sys.exit(5)\n"
            "win = os.name == 'nt'\n"
            "if args[:1] == ['venv']:\n"
            "    env = Path(args[-1]); py = env / ('Scripts/python.exe' if win else 'bin/python')\n"
            "    py.parent.mkdir(parents=True, exist_ok=True); py.write_text('')\n"
            "if args[:2] == ['pip', 'install']:\n"
            "    py = Path(args[args.index('--python') + 1]); name = args[-1].split('==')[0]\n"
            "    (py.parent / (name + ('.exe' if win else ''))).write_text('')\n",
            encoding="utf-8")
        if os.name == "nt":
            (self.bin / "uv.bat").write_text(f'@"{sys.executable}" "{fake}" %*\r\n', encoding="utf-8")
        else:
            script = self.bin / "uv"
            script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
            script.chmod(0o755)

    def run_installer(self, *args, fail=""):
        env = {k: v for k, v in os.environ.items() if not k.startswith("UV_")}
        env.update(PATH=str(self.bin) + os.pathsep + os.environ.get("PATH", ""), FAKE_UV_LOG=str(self.log))
        if fail:
            env["FAKE_UV_FAIL"] = fail
        extra = ["--recipes", str(self.recipes)] if args and args[0] != "--probe" else []
        return subprocess.run([sys.executable, str(INSTALLER), *args, *extra], env=env, capture_output=True,
                              text=True, timeout=120)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_probe_reports_uv(self):
        done = self.run_installer("--probe")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["found"])

    def test_install_puts_python_env_package_key_and_secret_inside_the_project(self):
        done = self.run_installer("demo", "--apps-dir", str(self.apps))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = self.calls()
        self.assertEqual(calls[0]["args"][:3], ["python", "install", "--no-bin"])
        self.assertEqual(calls[0]["args"][-1], "3.12")
        self.assertEqual(calls[1]["args"][:1], ["venv"])
        self.assertIn("--managed-python", calls[1]["args"])
        self.assertEqual(Path(calls[1]["args"][-1]), self.apps / "demo" / "env")
        self.assertEqual(calls[2]["args"][:2], ["pip", "install"])
        self.assertEqual(calls[2]["args"][-1], "demo-app==1.0.0")
        project_python = REPO / ".python"
        for c in calls:
            self.assertEqual(Path(c["dir"]), project_python, "uv's Python goes under the project's .python")
            self.assertEqual(c["managed"], "1")
        self.assertTrue(external_apps.program_path(GOOD, self.apps).is_file())
        key = (self.apps / "demo" / "key").read_text(encoding="utf-8").strip()
        secret = (self.apps / "demo" / "secret").read_text(encoding="utf-8").strip()
        admin = (self.apps / "demo" / "admin").read_text(encoding="utf-8").strip()
        self.assertTrue(key.startswith("lp-app-") and len(key) > 20)
        self.assertGreater(len(secret), 20)
        self.assertTrue(20 < len(admin) < 72, "a random password bcrypt accepts whole (72 bytes at most)")
        self.assertEqual(len({key, secret, admin}), 3)
        self.assertTrue((self.apps / "demo" / "data").is_dir())

    def test_a_second_install_keeps_the_key_and_the_secret(self):
        self.run_installer("demo", "--apps-dir", str(self.apps))
        key = (self.apps / "demo" / "key").read_text(encoding="utf-8")
        self.run_installer("demo", "--apps-dir", str(self.apps))
        self.assertEqual((self.apps / "demo" / "key").read_text(encoding="utf-8"), key)

    def test_a_failing_step_stops_and_keeps_its_exit_status(self):
        done = self.run_installer("demo", "--apps-dir", str(self.apps), fail="venv")
        self.assertEqual(done.returncode, 5)
        self.assertIn("failed", done.stdout)
        self.assertEqual([c["args"][0] for c in self.calls()], ["python", "venv"], "nothing after the failing step")

    def test_an_unknown_or_unsafe_name_is_refused_before_uv_runs(self):
        for name in ("nope", "../demo", "Demo"):
            with self.subTest(name=name):
                done = self.run_installer(name, "--apps-dir", str(self.apps))
                self.assertEqual(done.returncode, 2)
        self.assertFalse(self.log.exists())

    def test_without_uv_it_says_how_to_install_it(self):
        env = {"PATH": str(self.tmp / "empty"), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        done = subprocess.run([sys.executable, str(INSTALLER), "demo", "--apps-dir", str(self.apps),
                               "--recipes", str(self.recipes)], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 1)
        self.assertIn("uv was not found", done.stdout)


if __name__ == "__main__":
    unittest.main()
