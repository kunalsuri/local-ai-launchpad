"""Tests for utils/engines.py: the registry of engines, programs that run a model llama.cpp does not.

An engine is a folder launchpad/engines/<name>/ with engine.json, a pinned requirements.txt, a server.py and a README.
The registry only reads: it checks each manifest and says what is wrong in words, so an agent or a person adding an
engine learns the contract from the failure, not from a crash later.
"""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import engines  # noqa: E402

GOOD = {
    "name": "demo",
    "title": "Demo engine",
    "kind": "ocr",
    "summary": "Reads text from a picture.",
    "entry": "server.py",
    "requirements": "requirements.txt",
    "setup": ["--pull"],
    "hosts": ["huggingface.co"],
    "licence": {"name": "Apache-2.0", "url": "https://www.apache.org/licenses/LICENSE-2.0",
                "summary": "Free to use, change and share."},
    "api": {"health": "/health", "routes": ["POST /v1/ocr"]},
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def make(self, name="demo", manifest=None, files=("server.py", "requirements.txt", "README.md"),
             requirements="somepackage==1.2.3 \\\n    --hash=sha256:" + "d" * 64 + "\n"):
        folder = self.tmp / name
        folder.mkdir()
        data = dict(GOOD, name=name.lstrip("_")) if manifest is None else manifest
        (folder / "engine.json").write_text(json.dumps(data), encoding="utf-8")
        for f in files:
            (folder / f).write_text(requirements if f == "requirements.txt" else "x", encoding="utf-8")
        return folder


class TestProblems(Base):
    def test_a_complete_engine_has_no_problems(self):
        engine, problems = engines.load(self.make())
        self.assertEqual(problems, [])
        self.assertEqual(engine["name"], "demo")

    def test_each_missing_field_is_named(self):
        for key in engines.REQUIRED:
            with self.subTest(key=key):
                data = {k: v for k, v in GOOD.items() if k != key}
                problems = engines.problems(data, self.tmp / "demo")
                self.assertTrue(any(f"`{key}`" in p for p in problems), problems)

    def test_the_name_is_the_folder_name_and_safe(self):
        self.assertTrue(any("folder" in p for p in engines.problems(dict(GOOD, name="other"), self.make())))
        folder = self.make("Bad Name", manifest=dict(GOOD, name="Bad Name"))
        self.assertTrue(any("letters" in p for p in engines.load(folder)[1]))

    def test_a_leading_underscore_marks_the_template_and_is_not_part_of_the_name(self):
        self.assertEqual(engines.load(self.make("_template"))[1], [])

    def test_entry_and_requirements_are_files_in_the_engine_folder(self):
        folder = self.make(files=("README.md",))
        problems = engines.load(folder)[1]
        self.assertTrue(any("server.py" in p and "missing" in p for p in problems), problems)
        self.assertTrue(any("requirements.txt" in p and "missing" in p for p in problems), problems)
        for i, bad in enumerate(("../server.py", "sub/server.py", "/abs/server.py", "C:\\x\\server.py")):
            with self.subTest(bad=bad):
                problems = engines.problems(dict(GOOD, entry=bad), self.make(f"e{i}", manifest=dict(GOOD)))
                self.assertTrue(any("inside the engine folder" in p for p in problems), problems)

    def test_every_requirement_is_pinned_to_one_version(self):
        h = "--hash=sha256:" + "c" * 64
        folder = self.make(requirements=f"# comment\n\npinned==1.0 \\\n    {h}\nloose>=2 \\\n    {h}\nbare\n")
        problems = engines.load(folder)[1]
        self.assertTrue(any("loose>=2" in p for p in problems), problems)
        self.assertTrue(any("bare" in p for p in problems), problems)
        self.assertFalse(any("pinned==1.0" in p for p in problems), problems)

    def test_every_requirement_carries_a_sha256_hash(self):
        """A pin without a hash trusts whatever PyPI serves for that version: the file is made with
        `uv pip compile --universal --generate-hashes`."""
        h = "--hash=sha256:" + "c" * 64
        for text, ok in ((f"a==1.0 \\\n    {h} \\\n    {h}\n    # via -r requirements.in\n", True),
                         (f"c==0.4 ; sys_platform == 'win32' \\\n    {h}\n", True),
                         ("a==1.0\n", False), ("a==1.0 \\\n    --hash=sha256:abc\n", False)):
            with self.subTest(text=text):
                self.assertEqual(engines.lock_problems(text) == [], ok, engines.lock_problems(text))
        folder = self.make(requirements="somepackage==1.2.3\n")
        self.assertTrue(any("no sha256 hash" in p for p in engines.load(folder)[1]))

    def test_the_licence_has_a_name_an_https_link_and_a_plain_summary(self):
        for licence in ({}, {"name": "X", "url": "http://x", "summary": "s"}, {"name": "X", "url": "https://x"},
                        "Apache-2.0"):
            with self.subTest(licence=licence):
                self.assertTrue(any("licence" in p for p in engines.problems(dict(GOOD, licence=licence),
                                                                            self.tmp / "demo")))

    def test_hosts_are_bare_host_names(self):
        for hosts in (["https://huggingface.co"], ["huggingface.co/path"], "huggingface.co", [""]):
            with self.subTest(hosts=hosts):
                self.assertTrue(any("hosts" in p for p in engines.problems(dict(GOOD, hosts=hosts), self.tmp / "demo")))
        self.assertEqual([p for p in engines.problems(dict(GOOD, hosts=[]), self.tmp / "demo") if "hosts" in p], [])

    def test_the_kind_is_one_of_the_known_kinds(self):
        self.assertTrue(any("kind" in p for p in engines.problems(dict(GOOD, kind="chat"), self.tmp / "demo")))

    def test_setup_is_a_list_of_plain_arguments(self):
        for setup in ("--pull", [1], ["--pull; rm -rf /"]):
            with self.subTest(setup=setup):
                self.assertTrue(any("setup" in p for p in engines.problems(dict(GOOD, setup=setup), self.tmp / "demo")))

    def test_unreadable_json_is_a_problem_not_a_crash(self):
        folder = self.tmp / "broken"
        folder.mkdir()
        (folder / "engine.json").write_text("{not json", encoding="utf-8")
        engine, problems = engines.load(folder)
        self.assertIsNone(engine)
        self.assertTrue(problems and "engine.json" in problems[0])


class TestDiscover(Base):
    def test_lists_engines_skips_the_template_and_reports_folders_without_a_manifest(self):
        self.make("demo")
        self.make("_template")
        (self.tmp / "empty").mkdir()
        (self.tmp / "README.md").write_text("x", encoding="utf-8")
        found, misses = engines.discover(self.tmp)
        self.assertEqual([e["name"] for e, _ in found], ["demo"])
        self.assertEqual(len(misses), 1)
        self.assertIn("empty", misses[0])
        self.assertIn("engine.json", misses[0])

    def test_a_missing_engines_folder_is_reported_not_a_crash(self):
        found, misses = engines.discover(self.tmp / "nowhere")
        self.assertEqual(found, [])
        self.assertTrue(misses and "nowhere" in misses[0])


class TestEnvironment(Base):
    def test_the_engine_python_lives_in_its_own_environment_per_os(self):
        self.assertEqual(engines.env_python("demo", self.tmp, windows=True),
                         self.tmp / "demo" / "Scripts" / "python.exe")
        self.assertEqual(engines.env_python("demo", self.tmp, windows=False), self.tmp / "demo" / "bin" / "python")

    def test_the_environments_are_outside_the_project_python(self):
        self.assertEqual(engines.ENV_DIR.name, ".engines")
        self.assertNotEqual(engines.ENV_DIR.name, ".venv")

    def test_serve_command_runs_the_entry_with_the_engine_python_on_a_port(self):
        folder = self.make()
        engine = engines.load(folder)[0]
        cmd = engines.serve_command(engine, folder, 8091, self.tmp / "envs", windows=False)
        self.assertEqual(cmd, [str(self.tmp / "envs" / "demo" / "bin" / "python"), str(folder / "server.py"),
                               "--port", "8091"])
        self.assertEqual(engines.setup_command(engine, folder, self.tmp / "envs", windows=False)[2:], ["--pull"])


class TestCommandLine(Base):
    def run_main(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = engines.main(list(args) + ["--dir", str(self.tmp)])
        return code, out.getvalue()

    def test_list_names_each_engine_with_its_licence_and_the_hosts_setup_contacts(self):
        self.make()
        code, text = self.run_main("--list")
        self.assertEqual(code, 0)
        for word in ("demo", "Apache-2.0", "huggingface.co", "not set up"):
            self.assertIn(word, text)

    def test_check_fails_with_the_problem_in_words(self):
        self.make(files=("README.md",))
        code, text = self.run_main("--check")
        self.assertEqual(code, 1)
        self.assertIn("server.py", text)

    def test_json_is_machine_readable(self):
        self.make()
        code, text = self.run_main("--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["engines"][0]["name"], "demo")


class TestTheRealEngines(unittest.TestCase):
    """The engines in this repository keep the contract, and each has its own test file."""

    def test_every_engine_and_the_template_are_valid(self):
        folders = sorted(p for p in engines.ENGINES_DIR.iterdir() if p.is_dir() and p.name != "__pycache__")
        self.assertIn("_template", [p.name for p in folders])
        for folder in folders:
            with self.subTest(engine=folder.name):
                engine, problems = engines.load(folder)
                self.assertEqual(problems, [])
                self.assertTrue((folder / "README.md").is_file(), f"{folder.name} has no README.md")

    def test_every_engine_has_a_test_file_in_the_suite(self):
        found, misses = engines.discover()
        self.assertEqual(misses, [])
        self.assertTrue(found, "no engine found")
        for engine, _ in found:
            self.assertTrue((HERE / f"test_engine_{engine['name']}.py").is_file(),
                            f"engines/{engine['name']} has no tests/test_engine_{engine['name']}.py")

    def test_an_engine_entry_imports_its_packages_only_when_it_runs(self):
        """The suite runs on the project's Python, without any engine's packages: an entry must import them lazily,
        inside a function, so its tests can load it and pass a fake."""
        import ast
        for engine, folder in engines.discover()[0]:
            tree = ast.parse((folder / engine["entry"]).read_text(encoding="utf-8"))
            pinned = {line.split("==")[0].strip().lower()
                      for line in (folder / engine["requirements"]).read_text(encoding="utf-8").splitlines()
                      if "==" in line}
            top = {(a.name if isinstance(n, ast.Import) else n.module or "").split(".")[0].lower()
                   for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            self.assertFalse(top & pinned, f"{engine['name']}: imports {top & pinned} at the top of {engine['entry']}")


if __name__ == "__main__":
    unittest.main()
