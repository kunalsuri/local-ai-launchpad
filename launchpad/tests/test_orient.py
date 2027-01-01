"""tools/orient.py: the first command of a session. It prints, in a few lines, where the work stands: the branch, the
test record, the active spec's next criterion, the last log lines and the wiki pages for the changed files. A Claude
Code session runs it at start (a SessionStart hook), so it must never fail: a part it cannot read says so."""
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_wiki import FILES, PAGE, git_in, load

orient = load("orient")

SPEC = """\
# A feature
## Acceptance criteria
- [x] The first part (test: test_a.TestA.test_one)
- [ ] The second part (test: test_a.TestA.test_two)
## Progress
- [2026-12-20] Started.
- [2026-12-21] First part done. Next: the second part.
"""


class TestOrient(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lp-orient-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for rel, text in dict(FILES, **{"docs/dev/wiki/guard.md": PAGE.format(sha="abc1234"),
                                        "docs/dev/specs/a.md": SPEC}).items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def test_it_names_the_next_criterion_and_survives_without_git(self):
        def no_git(*args):
            raise OSError("git is not installed")

        text = "\n".join(orient.orient(self.root, git=no_git))
        self.assertIn("docs/dev/specs/a.md", text)
        self.assertIn("The second part", text)
        self.assertNotIn("The first part", text, "only the next unchecked criterion is shown")
        self.assertIn("Next: the second part", text, "the last progress line")
        self.assertIn("the wiki starts", text, "the last log line")
        self.assertIn(".agents/reference/method.md", text, "each session starts here, so it must lead to the method")
        self.assertIn("git", text.lower(), "a part it cannot read says so")
        self.assertEqual(orient.main(["--root", str(self.root)]), 0)

    def test_active_first(self):
        folder = self.root / "docs/dev/specs"
        (folder / "a.md").write_text("- [x] Done\n## Progress\n- Await owner approval.\n", encoding="utf-8")
        (folder / "b.md").write_text("# Draft\n", encoding="utf-8")
        (folder / "z.md").write_text(SPEC, encoding="utf-8")
        text = "\n".join(orient.specs(self.root))
        self.assertLess(text.index("b.md"), text.index("z.md"))
        self.assertLess(text.index("The second part"), text.index("a.md"))
        self.assertIn("a.md: 1/1 criteria checked\n  last progress: Await owner approval.", text)

    def test_a_finished_spec_on_main_is_to_be_removed(self):
        """A spec whose work is merged kept its last line, "the owner approves the merge", and misled new sessions."""
        done = "- [x] Done\n## Progress\n- Await owner approval.\n"
        (self.root / "docs/dev/specs/a.md").write_text(done, encoding="utf-8")

        def on_main(text):
            def git(*args):
                self.assertEqual(args, ("show", "main:docs/dev/specs/a.md"))
                if text is None:
                    raise OSError("not on main")
                return text
            return "\n".join(orient.specs(self.root, git, "main"))

        merged = on_main(done)
        self.assertIn("a.md: finished and on main. Remove this file", merged)
        self.assertNotIn("Await owner approval", merged)
        for text in (None, done.replace("[x]", "[ ]")):
            waiting = on_main(text)
            self.assertIn("1/1 criteria checked", waiting)
            self.assertIn("Await owner approval", waiting)

    def test_it_points_at_the_wiki_page_for_a_changed_file(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed, so no branch can be read")

        def git(*args):
            return git_in(self.root, *args)

        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-qm", "one")
        git("checkout", "-qb", "work")
        (self.root / "launchpad/utils/guard.py").write_text("x = 2\n", encoding="utf-8")
        git("commit", "-qam", "change the guard")
        text = "\n".join(orient.orient(self.root, base="main"))
        self.assertIn("Branch work,", text)
        revision = git("rev-parse", "--short", "HEAD").strip()
        self.assertIn(f"commit {revision},", text.splitlines()[0])
        self.assertIn("launchpad/utils/guard.py", text)
        self.assertIn("docs/dev/wiki/guard.md", text)
        self.assertIn("B-1", text, "the open backlog row for the changed file")
        self.assertLess(len(text.splitlines()), 40, "orient is a short summary, not a report")


PLAN = """\
# A plan
## Packages
| Package | Needs | Files | State |
| --- | --- | --- | --- |
| A first part | - | `launchpad/utils/guard.py` | done 2027-01-01 |
| B second part | A | `launchpad/ui/` | waiting |
| C third part | B | `launchpad/ui/index.html` | waiting |
| D other part | A, B | `docs/reference.md` | blocked: no answer |
## Acceptance criteria
- [ ] All of it
"""


class TestPackages(unittest.TestCase):
    """A plan with several packages (.agents/reference/method.md, "Parallel work"). "Go on" is the whole prompt of a new
    session, so the start of the session must say which package is next, and a table that cannot work is an error."""

    def problems(self, text):
        return "\n".join(orient.wiki.package_problems(text))

    def test_the_next_free_package_is_named(self):
        root = Path(tempfile.mkdtemp(prefix="lp-plan-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        spec = root / "docs/dev/specs/big.md"
        spec.parent.mkdir(parents=True)

        def shown(text):
            spec.write_text(text, encoding="utf-8")
            return "\n".join(orient.specs(root))

        text = shown(PLAN)
        self.assertIn("packages: 1/4 done; free: B (branch plan/big-b)", text)
        self.assertNotIn("big-c", text, "C needs B, which is not done")
        self.assertNotIn("big-d", text, "D is blocked")
        self.assertIn("free: none", shown(PLAN.replace("| waiting |", "| blocked: later |")))
        self.assertNotIn("packages:", shown(SPEC), "a spec without a table is as before")

    def test_a_table_that_cannot_work_is_reported(self):
        self.assertEqual(self.problems(PLAN), "")
        self.assertEqual(self.problems(SPEC), "")
        self.assertIn("state", self.problems(PLAN.replace("| waiting |", "| almost |", 1)))
        self.assertIn("state", self.problems(PLAN.replace("done 2027-01-01", "done")), "a done package has its date")
        self.assertIn("needs X", self.problems(PLAN.replace("| A, B |", "| A, X |")))
        self.assertIn("B and C", self.problems(PLAN.replace("| C third part | B |", "| C third part | A |")),
                      "launchpad/ui/ holds index.html, and nothing says which one goes first")
        self.assertIn("circle", self.problems(PLAN.replace("| B second part | A |", "| B second part | C |")))
        self.assertIn("twice", self.problems(PLAN.replace("| D other part |", "| A other part |")))
        self.assertIn("same branch", self.problems(PLAN.replace("| D other part |", "| a other part |")))
        self.assertIn("no `*`", self.problems(PLAN.replace("`docs/reference.md`", "`docs/*.md`")))
        self.assertIn("names no file", self.problems(PLAN.replace("`docs/reference.md`", "the reference")))
        self.assertIn("4 cells", self.problems(PLAN.replace(" | blocked: no answer |", " |")))

    def test_lint_reports_the_table_of_a_spec(self):
        root = Path(tempfile.mkdtemp(prefix="lp-plan-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for rel, text in dict(FILES, **{"docs/dev/wiki/guard.md": PAGE.format(sha="abc1234"),
                                        "docs/dev/specs/big.md": PLAN.replace("| A, B |", "| A, X |")}).items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        self.assertIn("docs/dev/specs/big.md: package D needs X", "\n".join(orient.wiki.lint(root)))

    def test_only_one_of_two_sessions_gets_the_lock(self):
        """The commands are read from the method and run from two clones of one repository. A branch without a commit of
        its own is no lock: Git takes the same commit from both sessions."""
        if not shutil.which("git"):
            self.skipTest("git is not installed, so no lock can be tried")
        method = (Path(orient.ROOT) / ".agents/reference/method.md").read_text(encoding="utf-8")
        block = method.split("### Lock a package", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
        commands = [line for line in block.splitlines() if line.strip()]
        self.assertTrue(any("--allow-empty" in c for c in commands), "the lock is a commit of its own")
        root = Path(tempfile.mkdtemp(prefix="lp-lock-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / "host").mkdir()
        git_in(root / "host", "init", "-q", "--bare", "-b", "main")
        (root / "seed").mkdir()
        git_in(root / "seed", "init", "-q", "-b", "main")
        git_in(root / "seed", "commit", "-q", "--allow-empty", "-m", "start")
        git_in(root / "seed", "push", "-q", str(root / "host"), "main")
        for name in ("one", "two"):
            git_in(root, "clone", "-q", str(root / "host"), name)

        def run(clone, command, session):
            words = shlex.split(command.replace("<spec>-<package>", "big-b").replace("<session>", session))
            self.assertEqual(words[0], "git", command)
            return git_in(root / clone, *words[1:])

        for command in commands[:-1]:               # both sessions looked before either one pushed
            run("one", command, "session one")
            run("two", command, "session two")
        run("one", commands[-1], "session one")
        with self.assertRaises(subprocess.CalledProcessError):
            run("two", commands[-1], "session two")
        self.assertIn("session one", git_in(root / "host", "log", "-1", "--format=%s", "plan/big-b"))

