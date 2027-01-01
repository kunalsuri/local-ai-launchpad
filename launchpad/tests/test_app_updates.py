"""tools/app_updates.py: CI's audit job says when an optional app's pin is behind PyPI (Dependabot does not read
requirements.lock). The answers here are fakes: no test reaches the internet."""
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from test_wiki import load

app_updates = load("app_updates")

FILE = [{"yanked": False}]


def releases(*versions, yanked=(), empty=()):
    return {"releases": {v: [] if v in empty else [{"yanked": v in yanked}] for v in versions}}


class TestAppUpdates(unittest.TestCase):
    def setUp(self):
        self.apps = Path(tempfile.mkdtemp(prefix="lp-apps-"))
        self.addCleanup(shutil.rmtree, self.apps, ignore_errors=True)

    def app(self, folder, package):
        (self.apps / folder).mkdir()
        (self.apps / folder / "app.json").write_text(json.dumps({"package": package}), encoding="utf-8")

    def run_it(self, answers):
        def fetch(name):
            if isinstance(answers[name], Exception):
                raise answers[name]
            return answers[name]

        out = io.StringIO()
        with redirect_stdout(out):
            code = app_updates.main(self.apps, fetch=fetch)
        return code, out.getvalue().splitlines()

    def test_a_newer_version_is_a_warning_and_exit_0(self):
        self.app("a", "open-webui==0.14.3")
        code, lines = self.run_it({"open-webui": releases("0.14.3", "0.14.10", "0.14.9")})
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("::warning::"), lines[0])
        self.assertIn("0.14.3", lines[0])
        self.assertIn("0.14.10", lines[0])

    def test_pre_releases_yanked_and_fileless_releases_are_not_newer(self):
        self.app("a", "mlflow==3.18.1")
        answer = releases("3.18.1", "3.19.0rc1", "3.19.0.dev0", "3.20.0", "3.21.0", yanked=("3.20.0",), empty=("3.21.0",))
        code, lines = self.run_it({"mlflow": answer})
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1)
        self.assertNotIn("::warning::", lines[0])
        self.assertIn("3.18.1", lines[0])

    def test_versions_compare_as_numbers(self):
        key = app_updates.version_key
        self.assertGreater(key("0.14.10"), key("0.14.3"))
        self.assertGreater(key("1.0.post1"), key("1.0"))
        self.assertEqual(key("1.0"), key("1.0.0"))
        self.assertIsNone(key("2.0b1"))

    def test_a_failed_lookup_is_a_warning_and_exit_1_and_the_other_apps_are_still_checked(self):
        self.app("a", "gone==1.0")
        self.app("b", "empty==1.0")
        self.app("c", "fine==1.0")
        self.app("d", "unpinned>=1.0")
        code, lines = self.run_it({"gone": OSError("no network"), "empty": {"releases": {}}, "fine": releases("1.0")})
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 4)
        self.assertEqual([line.startswith("::warning::") for line in lines], [True, True, False, True])
        self.assertIn("no network", lines[0])

    def test_no_app_found_is_not_a_pass(self):
        code, lines = self.run_it({})
        self.assertEqual(code, 1)
        self.assertIn("::warning::", lines[0])


if __name__ == "__main__":
    unittest.main()
