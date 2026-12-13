"""What a stranger sees on the project's first day: its name, its licence, and nothing left from before the move.

The project was called llama-cpp-launchpad and was MIT licensed. These tests keep both from creeping back in a
copied file, a badge or a package manifest.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]     # the repository; the code is under launchpad/
REPO = ROOT
NAME = "local-ai-launchpad"
OLD_NAME = "llama-cpp-launchpad"
SKIP_DIRS = {".git", ".venv", "node_modules", ".mypy_cache", ".pytest_cache", "__pycache__", "models", "data",
             "test-results",
             # Filled at run time on one computer and git-ignored (AGENTS.md section 2): installed apps, engines, the
             # project's own Python and llama.cpp. Their files are other projects' and keep their own licences.
             ".external-apps", ".engines", ".python", "bin"}
# Claude Code's git worktrees (git-ignored): each is a whole second checkout of this project, not more of its files.
SKIP_PREFIXES = (".claude/worktrees/",)
SKIP_FILES = {".coverage", ".system.env", ".hardware.env", ".launchpad-state"}     # made on one computer, git-ignored
HISTORY = set()     # files written before the move that may keep the old name: none now (the 2026-12-06 audit was folded into dev/ and deleted)


def project_files(root=ROOT):
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_file() and not (set(rel.parts) & SKIP_DIRS) and path.name not in SKIP_FILES \
                and not rel.as_posix().startswith(SKIP_PREFIXES) \
                and not path.name.startswith(".launchpad-"):
            yield path, rel.as_posix()


def text_of(path):
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None          # a binary fixture (.gguf): nothing to read


class TestProjectFiles(unittest.TestCase):
    def test_another_checkout_inside_this_one_is_not_this_projects_files(self):
        """Claude Code keeps git worktrees in .claude/worktrees/ (git-ignored). Each is a whole second checkout, with
        its own copy of this file and of package-lock.json, so walking into it reported them as this project's files
        (seen when the push hook ran the suite in a checkout that held a worktree). The rest of .claude/ is still read."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in (".claude/worktrees/other/launchpad/tests/test_release.py", ".claude/rules/utils.md",
                        ".claude/skills/pre-push/SKILL.md", "worktrees/notes.md"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("x", encoding="utf-8")
            self.assertEqual([rel for _, rel in project_files(root)],
                             [".claude/rules/utils.md", ".claude/skills/pre-push/SKILL.md", "worktrees/notes.md"])


class TestName(unittest.TestCase):
    def test_every_history_entry_is_a_file_that_exists(self):
        """An entry for a deleted file is a hole the old name can hide in, and it is how a stale allowlist grows."""
        missing = [h for h in sorted(HISTORY) if not (ROOT / h).exists()]
        self.assertEqual(missing, [], "HISTORY names files that are not in the repository")

    def test_the_old_name_is_gone_outside_history(self):
        stale = []
        for path, rel in project_files():
            if any(rel == h or rel.startswith(h + "/") for h in HISTORY) or rel == "launchpad/tests/test_release.py":
                continue
            text = text_of(path)
            if text is not None and OLD_NAME in text:
                stale.append(rel)
        self.assertEqual(stale, [], f"still say {OLD_NAME}: use {NAME}")

    def test_the_new_name_is_where_people_look(self):
        pkg = json.loads((ROOT / "launchpad" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["name"], NAME + "-dev")
        # The README opens with the banner and badges (the owner's layout, no text title): the name must be in that top
        # block, before the first section, which the CI badge's repository link is.
        top = (REPO / "README.md").read_text(encoding="utf-8").split("\n## ", 1)[0]
        self.assertIn(f"github.com/kunalsuri/{NAME}", top)
        for page in ("launchpad/ui/setup/index.html", "launchpad/ui/guard/index.html"):
            self.assertIn(NAME, (ROOT / page).read_text(encoding="utf-8").split("</title>")[0], page)

    def test_the_user_agent_names_the_new_repository(self):
        text = (ROOT / "launchpad" / "utils" / "hub.py").read_text(encoding="utf-8")          # hub.py holds USER_AGENT since A1b
        self.assertIn(f"github.com/kunalsuri/{NAME}", text)


class TestLicence(unittest.TestCase):
    def test_the_licence_file_is_apache_2(self):
        text = (REPO / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("Apache License", text)
        self.assertIn("Version 2.0, January 2004", text)

    def test_nothing_still_says_mit(self):
        """Dependencies in package-lock.json have their own licences; every other file speaks for this project."""
        wrong = []
        for path, rel in project_files():
            if rel in {"launchpad/package-lock.json", "LICENSE", "launchpad/tests/test_release.py"} or rel.startswith("launchpad/tests/fixtures/"):
                continue
            text = text_of(path)
            if text is not None and re.search(r"(?i)\blicense:\s*MIT\b|\"license\":\s*\"MIT\"|license-MIT|\[MIT\]", text):
                wrong.append(rel)
        self.assertEqual(wrong, [], "these still declare the MIT licence")

    def test_the_manifests_and_the_readme_declare_apache(self):
        pkg = json.loads((ROOT / "launchpad" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["license"], "Apache-2.0")
        lock = json.loads((ROOT / "launchpad" / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["packages"][""]["license"], "Apache-2.0")
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("Apache License 2.0", readme)
        self.assertRegex(readme, r"\]\(LICENSE\)")

    def test_the_notice_names_the_copyright_holder(self):
        text = (REPO / "NOTICE").read_text(encoding="utf-8")
        self.assertIn(NAME, text)
        self.assertRegex(text, r"Copyright 20\d\d Kunal Suri")


if __name__ == "__main__":
    unittest.main()
