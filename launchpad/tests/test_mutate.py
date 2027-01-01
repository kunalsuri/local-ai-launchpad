"""Tests for tools/mutate.py, the developer tool that breaks one line at a time to see whether a test notices.

A measuring tool that is wrong misleads quietly: these tests check that it finds a missing test, that it does not blame a
line that is tested, that it gives the same answer twice, and that it never edits the checkout.
"""
import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("lp_mutate", HERE.parent / "tools" / "mutate.py")
mutate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mutate)


def changes(source: str, **more) -> list:
    return [(m["line"], m["before"], m["after"]) for m in mutate.mutants(textwrap.dedent(source), **more)]


class TestTheChanges(unittest.TestCase):
    def test_each_kind_of_change(self):
        for before, after in (("a < b", "(a <= b)"), ("a in b", "(a not in b)"), ("a and b", "(a or b)"), ("not a", "(a)"),
                              ("a + b", "(a - b)"), ("True", "(False)"), ("return a", "return None")):
            with self.subTest(before):
                source = f"def f(a, b):\n    {before if before.startswith('return') else 'x = ' + before}\n"
                self.assertEqual(changes(source), [(2, before, after)])
        self.assertEqual(changes("def f():\n    g()\n"), [(2, "g()", "pass")])

    def test_one_exception_is_taken_out_of_an_except(self):
        got = changes("try:\n    x\nexcept (OSError, ValueError):\n    pass\n")
        self.assertEqual(len(got), 1)
        self.assertIn(got[0][2], ("((ValueError,))", "((OSError,))"))

    def test_a_number_is_changed_only_when_nothing_else_on_the_line_can_be(self):
        """A limit that is one off is often no fault at all, so it would hide the better question about the same line."""
        for seed in range(6):
            self.assertEqual(changes("x = a < 5\n", seed=seed), [(1, "a < 5", "(a <= 5)")])
        self.assertEqual(changes("x = 5\n"), [(1, "5", "(6)")])

    def test_words_for_the_user_annotations_and_error_messages_are_left_alone(self):
        self.assertEqual(changes('''
            def f(a: int = None) -> bool:
                print(a + 1)
                raise ValueError(f"{a + 1}")
            if __name__ == "__main__":
                pass
            '''), [])

    def test_the_change_is_put_where_it_was_also_after_characters_of_more_than_one_byte(self):
        got = mutate.mutants('x = "é\u2028"; y = a < b\n')
        self.assertEqual([m["source"] for m in got], ['x = "é\u2028"; y = (a <= b)\n'])

    def test_the_same_code_gives_the_same_pick_and_an_edit_above_does_not_change_it(self):
        source = "".join(f"x{i} = a < b and c + {i}\n" for i in range(40))
        whole = mutate.mutants(source)
        self.assertEqual(whole, mutate.mutants(source))
        self.assertNotEqual([m["after"] for m in whole], [m["after"] for m in mutate.mutants(source, seed=1)])
        self.assertEqual([m["after"] for m in whole], [m["after"] for m in mutate.mutants("import os\n" + source)])
        self.assertEqual(len(mutate.pick(whole, 7, 0)), 7)
        self.assertEqual(mutate.pick(whole, 7, 0), mutate.pick(whole, 7, 0))


class TestChangedLines(unittest.TestCase):
    def test_only_added_or_changed_lines_count(self):
        diff = ("diff --git a/u/a.py b/u/a.py\n--- a/u/a.py\n+++ b/u/a.py\n@@ -3,2 +3 @@ def f\n-x\n-y\n+z\n@@ -9 +8,0 @@\n-gone\n"
                "@@ -20,0 +19,2 @@\n+p\n+q\n--- a/u/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")
        self.assertEqual(mutate.changed_lines(diff), {"u/a.py": {3, 19, 20}})


class TestChildEnvironment(unittest.TestCase):
    def test_a_copy_is_not_measured_by_a_coverage_run_around_it(self):
        """`run.py --cov` asks every Python below it to start coverage. In a copy that takes sys.monitoring's coverage
        slot, which trace() needs."""
        asked = {"COVERAGE_PROCESS_CONFIG": "x", "COVERAGE_PROCESS_START": "y"}
        with mock.patch.dict(os.environ, asked):
            self.assertEqual(set(asked) & set(mutate.child_env()), set())


class TestMeasuring(unittest.TestCase):
    """The whole tool on a tiny checkout: one line is tested, one is only executed, one never runs."""
    APP = '''\
        def tested(a):
            return a > 3
        def only_run(a):
            return a > 3
        def never(a):
            return a > 3
        TABLE = (
            1,
            2,
        )
        '''
    TEST = '''\
        import sys, unittest
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
        import tiny
        class TestTiny(unittest.TestCase):
            def test_it(self):
                self.assertIs(tiny.tested(4), True)
                self.assertIs(tiny.tested(3), False)
                self.assertEqual(tiny.TABLE, (1, 2))
                tiny.only_run(4)
        '''

    def setUp(self):
        if not mutate.shutil.which("git"):
            self.skipTest("git is not installed")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        for name, text in (("utils/tiny.py", self.APP), ("tests/test_tiny.py", self.TEST),
                           ("utils/term.py", (HERE.parent / "utils" / "term.py").read_text(encoding="utf-8")),
                           ("tests/run.py", (HERE / "run.py").read_text(encoding="utf-8")),
                           ("tests/faults.py", (HERE / "faults.py").read_text(encoding="utf-8")),
                           ("tools/mutate.py", Path(mutate.__file__).read_text(encoding="utf-8"))):
            path = self.repo / "launchpad" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(text), encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")
        self.enterContext(mock.patch.object(mutate, "REPO", self.repo))

    def git(self, *args):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=self.repo,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def measure(self, *args) -> tuple:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = mutate.main([*args, "--jobs", "2"])
        return code, out.getvalue()

    def test_it_names_the_line_no_test_checks_and_leaves_the_checkout_alone(self):
        code, said = self.measure("tiny")
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"survived  launchpad/utils/tiny\.py:4 ")
        self.assertRegex(said, r"not run  launchpad/utils/tiny\.py:6 ")
        self.assertNotIn("tiny.py:2 ", said)
        self.assertNotRegex(said, r"tiny\.py:(8|9) ", "Python reports no event for a line inside a table: it is run with the table")
        self.assertIn("tiny: 3 of 4 changes noticed, 1 not run", said)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_with_no_module_only_changed_lines_are_measured(self):
        self.assertIn("nothing to measure", self.measure("--since", "HEAD")[1])
        path = self.repo / "launchpad/utils/tiny.py"
        path.write_text(path.read_text(encoding="utf-8") + "def new(a):\n    return a < 9\n", encoding="utf-8")
        code, said = self.measure("--since", "HEAD")
        self.assertEqual(code, 0)
        self.assertRegex(said, r"not run  launchpad/utils/tiny\.py:12 ")
        self.assertIn("tiny: 0 of 0 changes noticed, 1 not run", said)

    def test_tests_that_fail_without_a_change_are_no_measurement(self):
        path = self.repo / "launchpad/tests/test_tiny.py"
        path.write_text(path.read_text(encoding="utf-8").replace("tested(4), True", "tested(4), False"), encoding="utf-8")
        code, said = self.measure("tiny")
        self.assertEqual(code, 2)
        self.assertIn("TestTiny fails without any change", said)
        self.assertEqual(self.measure("no_such_module")[0], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
