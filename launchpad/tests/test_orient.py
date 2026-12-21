"""tools/orient.py: the first command of a session. It prints, in a few lines, where the work stands: the branch, the
test record, the active spec's next criterion, the last log lines and the wiki pages for the changed files. A Claude
Code session runs it at start (a SessionStart hook), so it must never fail: a part it cannot read says so."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_wiki import FILES, PAGE, load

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

    def test_it_points_at_the_wiki_page_for_a_changed_file(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed, so no branch can be read")

        def git(*args):
            return subprocess.run(["git", "-C", str(self.root), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                                  capture_output=True, text=True, check=True).stdout

        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-qm", "one")
        git("checkout", "-qb", "work")
        (self.root / "launchpad/utils/guard.py").write_text("x = 2\n", encoding="utf-8")
        git("commit", "-qam", "change the guard")
        text = "\n".join(orient.orient(self.root, base="main"))
        self.assertIn("work", text)
        self.assertIn("launchpad/utils/guard.py", text)
        self.assertIn("docs/dev/wiki/guard.md", text)
        self.assertIn("B-01", text, "the open backlog row for the changed file")
        self.assertLess(len(text.splitlines()), 40, "orient is a short summary, not a report")
