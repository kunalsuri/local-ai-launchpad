"""tools/orient.py: the first command of a session. It prints, in a few lines, where the work stands: the branch, the
test record, the active spec's next criterion, the last log lines and the wiki pages for the changed files. A Claude
Code session runs it at start (a SessionStart hook), so it must never fail: a part it cannot read says so."""
import shutil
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
