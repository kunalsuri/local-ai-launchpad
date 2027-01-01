"""What a stranger sees on the project's first day: its name, its licence, and nothing left from before the move.

The project was called llama-cpp-launchpad and was MIT licensed. These tests keep both from creeping back in a
copied file, a badge or a package manifest.
"""
import importlib.util
import json
import re
import subprocess
import sys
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


class TestVersion(unittest.TestCase):
    UTILS = ROOT / "launchpad" / "utils"

    def version(self):
        found = re.findall(r'(?m)^VERSION = "([^"]*)"', (self.UTILS / "term.py").read_text(encoding="utf-8"))
        self.assertEqual(len(found), 1, "term.py writes VERSION once")
        return found[0]

    def test_the_version_is_three_numbers(self):
        self.assertRegex(self.version(), r"^\d+\.\d+\.\d+$")

    def test_version_prints_one_line_and_starts_no_server(self):
        want = f"{NAME} {self.version()}\n"
        for args in (["--version"], ["--ui", "--version"]):
            with self.subTest(args=args):
                # A server would not exit, so the timeout fails the test if one starts.
                done = subprocess.run([sys.executable, str(self.UTILS / "model_setup.py"), *args],
                                      capture_output=True, text=True, timeout=30)
                self.assertEqual((done.returncode, done.stdout), (0, want), done.stderr)

    def test_the_windows_launcher_reaches_the_same_option(self):
        spec = importlib.util.spec_from_file_location("dispatch", ROOT / "launchpad" / "scripts" / "lib" / "dispatch.py")
        dispatch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dispatch)
        self.assertEqual(dispatch.plan(["--version"]), ("model_setup.py", ["--ui", "--version"]))

    def test_the_newest_changelog_heading_is_this_version(self):
        headings = re.findall(r"(?m)^## (.*)$", (REPO / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertTrue(headings, "CHANGELOG.md has no '## ' heading")
        self.assertRegex(headings[0], rf"^{re.escape(self.version())}(\s|$)")

    def test_the_user_agent_names_this_version(self):
        """hub.py may not import term.py (test_source_audit: a low layer), so it repeats the number and this keeps it true."""
        text = (self.UTILS / "hub.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'(?m)^USER_AGENT = "([^ "]*)', text), [f"{NAME}/{self.version()}"])

    def test_the_version_is_written_once(self):
        assigns = [path.relative_to(self.UTILS).as_posix() for path in sorted(self.UTILS.rglob("*.py"))
                   if re.search(r"(?m)^\s*(VERSION|__version__)\s*(:[^=\n]*)?=(?!=)", path.read_text(encoding="utf-8"))]
        self.assertEqual(assigns, ["term.py"])
        pkg = json.loads((ROOT / "launchpad" / "package.json").read_text(encoding="utf-8"))
        self.assertNotIn("version", pkg)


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

    def test_the_notice_holds_the_licences_of_the_icons(self):
        """The pages hold icon paths of these sets. Their licences ask for the copyright line and the whole text."""
        text = " ".join((REPO / "NOTICE").read_text(encoding="utf-8").split())
        for name, holder in (("Feather", "Copyright (c) 2013-2023 Cole Bemis"), ("Akar Icons", "Copyright (c) 2020 Arturo Wibawa"),
                             ("Lucide", "All other copyright (c) for Lucide are held by Lucide Contributors 2022.")):
            with self.subTest(name):
                self.assertIn(f"{name} (", text)
                self.assertIn(holder, text)
        self.assertIn("Permission is hereby granted, free of charge, to any person obtaining a copy", text)
        self.assertIn("Permission to use, copy, modify, and/or distribute this software for any purpose", text)
        self.assertNotIn("does not include", text)


if __name__ == "__main__":
    unittest.main()
