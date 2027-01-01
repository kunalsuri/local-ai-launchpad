"""tools/wiki.py: the agent wiki in docs/dev/. It answers "what is known about this file?" in a few lines, and it finds
pages that are broken (lint) or older than their code (stale). Each test builds a small repository in a temporary
folder, so the real docs/dev/ can change without breaking these tests; test_docs.TestDevWiki checks the real one."""
import importlib.util
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(f"lp_{name}", TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wiki = load("wiki")

# Rule 2: a test's git must not depend on this machine's git configuration (commit signing, a hooks path, a template).
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def git_in(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True, env=GIT_ENV, timeout=60).stdout

PAGE = """\
---
sources: [launchpad/utils/guard.py]
tests: [launchpad/tests/test_guard.py]
decisions: [D-1]
checked_at: {sha}
---
# The Guard

Checks what the model does. See [the index](../index.md).
"""

FILES = {
    "launchpad/utils/guard.py": "x = 1\n",
    "launchpad/utils/serve.py": "y = 1\n",
    "launchpad/tests/test_guard.py": "# tests\n",
    "docs/dev/README.md": "# Rules\n",
    "docs/dev/index.md": textwrap.dedent("""\
        # Index
        - [The Guard](wiki/guard.md): what the Guard checks
        - [Decisions](decisions.md)
        - [Backlog](backlog.md)
        - [Log](log.md)
        - [Rules](README.md)
        - [Specs](specs/README.md)
        """),
    "docs/dev/decisions.md": textwrap.dedent("""\
        # Decisions

        ## D-1: The Guard logs by default
        Status: accepted
        Decided: 2026-12-15
        Why: `launchpad/utils/guard.py` must not block a user who did not ask.

        ## D-2: Serve prints the address
        Status: accepted
        Decided: 2026-12-16
        Why: `launchpad/utils/serve.py` prints it once.
        """),
    "docs/dev/backlog.md": textwrap.dedent("""\
        # Backlog

        | ID | Status | Area | What | Where | Found by | Ref |
        | --- | --- | --- | --- | --- | --- | --- |
        | B-1 | open | guard | Drops a header | `launchpad/utils/guard.py` HOP_BY_HOP | review, 2026-12-15 | |
        | B-2 | open | serve | Prints twice | `launchpad/utils/serve.py` main | review, 2026-12-15 | |
        """),
    "docs/dev/log.md": "# Log\n\n- [2026-12-21] restructure | the wiki starts\n",
    "docs/dev/specs/README.md": "# Template\n",
}


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lp-wiki-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for rel, text in FILES.items():
            self.write(rel, text)
        self.write("docs/dev/wiki/guard.md", PAGE.format(sha="abc1234"))

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class TestFrontMatter(unittest.TestCase):
    def test_lists_and_values_are_read_and_the_body_is_kept(self):
        meta, body = wiki.front_matter(PAGE.format(sha="abc1234"))
        self.assertEqual(meta["sources"], ["launchpad/utils/guard.py"])
        self.assertEqual(meta["decisions"], ["D-1"])
        self.assertEqual(meta["checked_at"], "abc1234")
        self.assertTrue(body.startswith("# The Guard"))

    def test_an_empty_list_and_no_front_matter(self):
        self.assertEqual(wiki.front_matter("---\ndecisions: []\n---\nx")[0], {"decisions": []})
        self.assertEqual(wiki.front_matter("# no front matter\n"), ({}, "# no front matter\n"))


class TestAbout(RepoCase):
    def test_a_path_finds_its_page_decision_backlog_row_and_tests(self):
        found = wiki.about(self.root, "launchpad/utils/guard.py")
        self.assertEqual([p["path"] for p in found["pages"]], ["docs/dev/wiki/guard.md"])
        self.assertEqual([d["id"] for d in found["decisions"]], ["D-1"])
        self.assertEqual([r[0] for r in found["backlog"]], ["B-1"])
        self.assertIn("launchpad/tests/test_guard.py", found["tests"])
        text = wiki.format_about(found)
        self.assertIn("docs/dev/wiki/guard.md", text)
        self.assertNotIn("B-2", text, "a row about another file is not shown")

    def test_a_word_finds_the_page_by_name_and_a_folder_finds_the_files_in_it(self):
        self.assertEqual([p["path"] for p in wiki.about(self.root, "guard")["pages"]], ["docs/dev/wiki/guard.md"])
        found = wiki.about(self.root, "launchpad/utils")
        self.assertEqual([p["path"] for p in found["pages"]], ["docs/dev/wiki/guard.md"])
        self.assertEqual(sorted(r[0] for r in found["backlog"]), ["B-1", "B-2"])

    def test_a_bare_file_name_finds_its_page_and_a_prefix_is_not_a_folder(self):
        self.assertEqual([p["path"] for p in wiki.about(self.root, "guard.py")["pages"]], ["docs/dev/wiki/guard.md"])
        found = wiki.about(self.root, "launchpad/utils/gua")
        self.assertEqual((found["pages"], found["decisions"], found["backlog"]), ([], [], []),
                         "part of a name is not the folder that holds the file")

    def test_a_target_with_no_word_matches_nothing(self):
        """`.` or `/` is a substring of every path: it would list the whole ledger."""
        for target in (".", "/", "", "  "):
            found = wiki.about(self.root, target)
            self.assertEqual((found["pages"], found["decisions"], found["backlog"], found["specs"]), ([], [], [], []),
                             repr(target))

    def test_a_miss_says_so(self):
        """Rule 5: a search that finds nothing says where it looked."""
        text = wiki.format_about(wiki.about(self.root, "launchpad/utils/nothing.py"))
        self.assertIn("nothing", text.lower())
        self.assertIn("docs/dev", text)


class TestLint(RepoCase):
    def test_a_clean_wiki_has_no_problem(self):
        self.assertEqual(wiki.lint(self.root), [])

    def test_each_kind_of_problem_is_reported(self):
        self.write("docs/dev/wiki/lost.md", PAGE.format(sha="abc1234")
                   .replace("launchpad/utils/guard.py", "launchpad/utils/gone.py").replace("D-1", "D-9"))
        problems = "\n".join(wiki.lint(self.root))
        self.assertIn("launchpad/utils/gone.py", problems)
        self.assertIn("D-9", problems)
        self.assertIn("docs/dev/wiki/lost.md is not linked from docs/dev/index.md", problems)

    def test_a_page_needs_every_field_and_a_commit(self):
        self.write("docs/dev/wiki/guard.md", "---\nsources: []\n---\n# The Guard\n")
        problems = "\n".join(wiki.lint(self.root))
        for field in ("sources", "tests", "decisions", "checked_at"):
            self.assertIn(field, problems)

    def test_a_log_line_must_have_a_date_and_a_kind(self):
        self.write("docs/dev/log.md", "# Log\n\n- did some things\n")
        self.assertIn("log.md", "\n".join(wiki.lint(self.root)))


class TestStale(RepoCase):
    def git(self, *args):
        return git_in(self.root, *args)

    def setUp(self):
        super().setUp()
        if not shutil.which("git"):
            self.skipTest("git is not installed, so no history can be read")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "one")
        sha = self.git("rev-parse", "--short", "HEAD").strip()
        self.write("docs/dev/wiki/guard.md", PAGE.format(sha=sha))
        self.git("commit", "-qam", "page checked")

    def test_a_page_is_fresh_until_its_source_changes_then_stale(self):
        self.assertEqual(wiki.stale(self.root), [])
        self.write("launchpad/utils/serve.py", "y = 2\n")
        self.git("commit", "-qam", "other file")
        self.assertEqual(wiki.stale(self.root), [], "a change to a file the page does not list leaves it fresh")

    def test_a_page_is_stale_after_its_source_changes(self):
        self.write("launchpad/utils/guard.py", "x = 2\n")
        self.git("commit", "-qam", "guard changed")
        stale = wiki.stale(self.root)
        self.assertEqual([s["path"] for s in stale], ["docs/dev/wiki/guard.md"])
        self.assertEqual(len(stale[0]["commits"]), 1)

    def test_an_unknown_commit_is_reported_not_hidden(self):
        """A shallow clone (CI) may not hold checked_at: the page is listed as unknown, never as fresh."""
        self.write("docs/dev/wiki/guard.md", PAGE.format(sha="0000000"))
        stale = wiki.stale(self.root)
        self.assertEqual(stale[0]["commits"], None)
        self.assertIn("unknown", wiki.format_stale(stale))


class TestGraph(RepoCase):
    def test_edges_join_pages_to_sources_tests_decisions_and_pages(self):
        edges = {tuple(e) for e in wiki.graph(self.root)["edges"]}
        page = "docs/dev/wiki/guard.md"
        self.assertIn((page, "launchpad/utils/guard.py", "source"), edges)
        self.assertIn((page, "launchpad/tests/test_guard.py", "test"), edges)
        self.assertIn((page, "D-1", "decision"), edges)
        self.assertIn((page, "docs/dev/index.md", "link"), edges)


class TestSpec(RepoCase):
    SPEC = textwrap.dedent("""\
        # A feature
        ## Acceptance criteria
        - [ ] It works (test: test_a.TestA.test_works)
        - [x] It still fails (test: test_a.TestA.test_breaks)
        - [ ] Checked by hand
        """)

    def test_criteria_are_read_with_their_tests(self):
        rows = wiki.criteria(self.SPEC)
        self.assertEqual([(r["checked"], r["test"]) for r in rows],
                         [(False, "test_a.TestA.test_works"), (True, "test_a.TestA.test_breaks"), (False, None)])

    def test_a_box_is_ticked_only_when_its_test_passes(self):
        self.write("docs/dev/specs/a.md", self.SPEC)
        ran = []

        def run_test(test_id):
            ran.append(test_id)
            return test_id.endswith("works")

        results = wiki.check_spec(self.root / "docs/dev/specs/a.md", run_test, write=True)
        self.assertEqual(ran, ["test_a.TestA.test_works", "test_a.TestA.test_breaks"])
        self.assertEqual(results, [("test_a.TestA.test_works", True), ("test_a.TestA.test_breaks", False)])
        text = (self.root / "docs/dev/specs/a.md").read_text(encoding="utf-8")
        self.assertIn("- [x] It works", text)
        self.assertIn("- [ ] It still fails", text, "a box whose test fails is unticked")
        self.assertIn("- [ ] Checked by hand", text, "a box with no test is left as it was")

    def test_unique_selectors(self):
        spec = self.root / "docs/dev/specs/a.md"
        self.write("docs/dev/specs/a.md", self.SPEC * 2)
        first, second = "test_a.TestA.test_works", "test_a.TestA.test_breaks"
        for passing in (first, second):
            ran = []

            def run_test(test_id):
                ran.append(test_id)
                return test_id == passing

            results = wiki.check_spec(spec, run_test, write=True)
            self.assertEqual(ran, [first, second])
            self.assertEqual(results, [(first, first == passing), (second, second == passing)])
            rows = wiki.criteria(spec.read_text(encoding="utf-8"))
            self.assertEqual([r["checked"] for r in rows], [first == passing, second == passing, False] * 2)

    def test_changed_spec(self):
        spec = self.root / "docs/dev/specs/a.md"
        self.write("docs/dev/specs/a.md", self.SPEC)
        with self.assertRaisesRegex(RuntimeError, "changed"):
            wiki.check_spec(spec, lambda _: spec.write_text("changed", encoding="utf-8"), write=True)
        self.assertEqual(spec.read_text(encoding="utf-8"), "changed")

    def test_without_write_the_file_is_not_changed(self):
        self.write("docs/dev/specs/a.md", self.SPEC)
        wiki.check_spec(self.root / "docs/dev/specs/a.md", lambda t: True, write=False)
        self.assertEqual((self.root / "docs/dev/specs/a.md").read_text(encoding="utf-8"), self.SPEC)


class TestCommandLine(RepoCase):
    def test_lint_exits_one_on_a_problem_and_stale_never_fails(self):
        self.assertEqual(wiki.main(["--root", str(self.root), "lint"]), 0)
        self.write("docs/dev/wiki/guard.md", "# no front matter\n")
        self.assertEqual(wiki.main(["--root", str(self.root), "lint"]), 1)
        self.assertEqual(wiki.main(["--root", str(self.root), "stale"]), 0)
