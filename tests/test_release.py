"""What a stranger sees on the project's first day: its name, its licence, and nothing left from before the move.

The project was called llama-cpp-launchpad and was MIT licensed. These tests keep both from creeping back in a
copied file, a badge or a package manifest.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "local-ai-launchpad"
OLD_NAME = "llama-cpp-launchpad"
SKIP_DIRS = {".git", ".venv", "node_modules", ".mypy_cache", ".pytest_cache", "__pycache__", "models", "data",
             "test-results", ".openwebui"}
SKIP_FILES = {".coverage", ".system.env", ".hardware.env", ".launchpad-state"}     # made on one computer, git-ignored
HISTORY = {"docs/lessons-learnt", "docs/security-audit.md"}     # written before the move: they keep what was true then


def project_files():
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if path.is_file() and not (set(rel.parts) & SKIP_DIRS) and path.name not in SKIP_FILES \
                and not path.name.startswith(".launchpad-"):
            yield path, rel.as_posix()


def text_of(path):
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None          # a binary fixture (.gguf): nothing to read


class TestName(unittest.TestCase):
    def test_the_old_name_is_gone_outside_history(self):
        stale = []
        for path, rel in project_files():
            if any(rel == h or rel.startswith(h + "/") for h in HISTORY) or rel == "tests/test_release.py":
                continue
            text = text_of(path)
            if text is not None and OLD_NAME in text:
                stale.append(rel)
        self.assertEqual(stale, [], f"still say {OLD_NAME}: use {NAME}")

    def test_the_new_name_is_where_people_look(self):
        pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["name"], NAME + "-dev")
        self.assertIn(NAME, (ROOT / "README.md").read_text(encoding="utf-8").splitlines()[2])      # the title
        for page in ("ui/setup/index.html", "ui/guard/index.html"):
            self.assertIn(NAME, (ROOT / page).read_text(encoding="utf-8").split("</title>")[0], page)

    def test_the_user_agent_names_the_new_repository(self):
        text = (ROOT / "utils" / "hub.py").read_text(encoding="utf-8")          # hub.py holds USER_AGENT since A1b
        self.assertIn(f"github.com/kunalsuri/{NAME}", text)


class TestLicence(unittest.TestCase):
    def test_the_licence_file_is_apache_2(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("Apache License", text)
        self.assertIn("Version 2.0, January 2004", text)

    def test_nothing_still_says_mit(self):
        """Dependencies in package-lock.json have their own licences; every other file speaks for this project."""
        wrong = []
        for path, rel in project_files():
            if rel in {"package-lock.json", "LICENSE", "tests/test_release.py"} or rel.startswith("tests/fixtures/"):
                continue
            text = text_of(path)
            if text is not None and re.search(r"(?i)\blicense:\s*MIT\b|\"license\":\s*\"MIT\"|license-MIT|\[MIT\]", text):
                wrong.append(rel)
        self.assertEqual(wrong, [], "these still declare the MIT licence")

    def test_the_manifests_and_the_readme_declare_apache(self):
        pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["license"], "Apache-2.0")
        lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["packages"][""]["license"], "Apache-2.0")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Apache License 2.0", readme)
        self.assertRegex(readme, r"\]\(LICENSE\)")
        for skill in sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md")):
            m = re.search(r"(?m)^license:\s*(\S+)", skill.read_text(encoding="utf-8"))
            self.assertTrue(m and m.group(1) == "Apache-2.0", f"{skill.parent.name}: {m and m.group(1)}")

    def test_the_notice_names_the_copyright_holder(self):
        text = (ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn(NAME, text)
        self.assertRegex(text, r"Copyright 20\d\d Kunal Suri")


if __name__ == "__main__":
    unittest.main()
