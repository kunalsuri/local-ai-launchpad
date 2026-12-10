"""The documentation: links that resolve, and pictures and videos that are what they say they are.

Every screenshot, GIF, MP4 and terminal recording under docs/media/ must be listed in docs/media/manifest.json with
the run that made it: date, machine, the llama-server it used and the model. A capture made with the test suite's
fake llama-server is refused, because it shows replies and speeds no real model produced (AGENTS.md rule 3: never
show what did not happen). The checks on one entry live in tools/docs-media/capture.py, so the tool that writes the
manifest and this test agree on what a complete entry is.
"""
import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DOCS = ROOT / "docs"
MEDIA = DOCS / "media"
sys.path.insert(0, str(ROOT / "tools" / "docs-media"))
import capture  # noqa: E402

PAGES = [ROOT / "README.md"] + sorted(DOCS.rglob("*.md"))
# The guides agents and contributors read: their links are checked too, so a moved rule cannot leave a dead link.
GUIDES = [ROOT / "AGENTS.md", ROOT / "CLAUDE.md", HERE / "README.md"] + sorted((ROOT / ".claude" / "skills").rglob("*.md"))
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|<(?:img|video|source|a)\b[^>]*?(?:src|href)=\"([^\"]+)\"")
MEDIA_TYPES = {".png", ".gif", ".mp4", ".webm", ".cast", ".svg", ".jpg", ".jpeg", ".webp"}


def slug(heading):
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"<[^>]+>|[*_`]", "", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(page):
    text = re.sub(r"(?ms)^```.*?^```", "", page.read_text(encoding="utf-8"))
    return {slug(m) for m in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*$", text)}


def links(page):
    text = re.sub(r"(?ms)^```.*?^```", "", page.read_text(encoding="utf-8"))      # commands in code blocks are not links
    text = re.sub(r"`[^`\n]*`", "", text)
    return [a or b for a, b in LINK.findall(text)]


class TestLinks(unittest.TestCase):
    def test_no_link_points_at_one_machine(self):
        """file:// links and drive letters work only on the computer that wrote them, and show that person's paths."""
        problems = [f"{page.relative_to(ROOT)}: {target}" for page in PAGES + GUIDES for target in links(page)
                    if re.match(r"(?i)file:|[a-z]:[\\/]", target)]
        self.assertEqual(problems, [])

    def test_every_relative_link_and_anchor_resolves(self):
        problems = []
        for page in PAGES + GUIDES:
            for target in links(page):
                if re.match(r"[a-z]+:", target) or target.startswith("//"):
                    continue                                   # web addresses are not checked offline
                path, _, anchor = target.partition("#")
                dest = (page.parent / path).resolve() if path else page
                if not dest.exists():
                    problems.append(f"{page.relative_to(ROOT)}: {target} does not exist")
                elif anchor and dest.suffix == ".md" and anchor not in anchors(dest):
                    problems.append(f"{page.relative_to(ROOT)}: {target} has no heading #{anchor}")
        self.assertEqual(problems, [])

    def test_slug_matches_github(self):
        self.assertEqual(slug("Model radar (`/#radar`) and What changed (`/#history`)"),
                         "model-radar-radar-and-what-changed-history")
        self.assertEqual(slug("Use it from other programs"), "use-it-from-other-programs")

    def test_the_documentation_home_lists_every_page(self):
        home = (DOCS / "README.md").read_text(encoding="utf-8")
        for page in sorted(DOCS.rglob("*.md")):
            if page.parent == DOCS and page.name == "README.md":
                continue
            rel = page.relative_to(DOCS).as_posix()
            self.assertIn(f"({rel})", home, f"docs/README.md never links to {rel}")

    def test_readme_points_to_the_documentation_home(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue("(docs/README.md)" in readme, "README.md never links to docs/README.md")


def section(text, start, end):
    """The text from the first `start` to the next `end` after it (to the end when there is none)."""
    i = text.index(start)
    j = text.find(end, i + len(start))
    return text[i:] if j < 0 else text[i:j]


class TestClaims(unittest.TestCase):
    """What the docs say about the Guard matches what the code does (AGENTS.md rule 14)."""

    def test_readme_names_the_setup_pages_guarded_address(self):
        """The setup page's chat is llama-server on DEFAULT_PORT with a hidden key; agents use the guarded address
        the page shows, the next port up (ui_server.guard_tick: listen=port + 1)."""
        sys.path.insert(0, str(ROOT / "utils"))
        try:
            import chat_server
        finally:
            sys.path.pop(0)
        start = section((ROOT / "README.md").read_text(encoding="utf-8"), "\n## Start\n", "\n## ")
        flat = " ".join(start.split())
        self.assertIn(f":{chat_server.DEFAULT_PORT + 1}", flat, "README's Start section never names the guarded port")
        self.assertNotRegex(flat, rf"(?i)localhost:{chat_server.DEFAULT_PORT}[^.]*behind the Guard")
        self.assertIn("**Install llama.cpp**", flat, "the banner button is called Install llama.cpp")
        self.assertNotIn("**Get llama.cpp**", flat)

    def test_security_guide_states_what_a_program_running_as_you_can_do(self):
        """The key file is readable by the same OS user by design (chat_server._write_key_file), so a program running
        as you can read it and skip the Guard. Both the guide and the README must say so."""
        guide = (DOCS / "guides" / "security.md").read_text(encoding="utf-8")
        key = " ".join(section(guide, "**Where the key is kept.**", "\n## ").split())
        self.assertRegex(key, r"(?i)running as you|same user")
        self.assertRegex(key, r"(?i)skip the guard")
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        self.assertRegex(section(readme, "**The Guard watches**", "**A hash-chained log**"),
                         r"(?i)running as you|same user")

    def test_the_key_is_promised_only_where_this_llama_server_can_take_one(self):
        """The key exists only when the build lists --api-key (chat_server.key_wanted) and is kept off the command line
        only when it lists --api-key-file (chat_server.command); otherwise it is in argv or there is none. No text may
        say 'only the Guard knows it' or promise that other users are kept out without that condition."""
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        guide = " ".join((DOCS / "guides" / "security.md").read_text(encoding="utf-8").split())
        audit = " ".join((DOCS / "goals-audit.md").read_text(encoding="utf-8").split())
        clients = " ".join((ROOT / "utils" / "clients.py").read_text(encoding="utf-8").split())
        for name, text in (("README.md", readme), ("security.md", guide), ("clients.py", clients)):
            with self.subTest(file=name):
                self.assertNotRegex(text, r"(?i)only the guard knows")
        bullet = section(readme, "**The Guard watches**", "**A hash-chained log**")
        self.assertRegex(bullet, r"--api-key-file", "the file is promised only for builds that take --api-key-file")
        self.assertRegex(bullet, r"(?i)otherwise|command line", "and says what happens without it")
        start = section(readme, "It opens the setup page", "**From a terminal instead**")
        self.assertRegex(start, r"(?i)--api-key|current llama-server|when your llama-server",
                         "'needs a hidden key' and 'goes to the guarded address' hold only for a build with --api-key")
        row = section(audit, "| 3.11 |", " | `utils/chat_server.py")
        self.assertRegex(row, r"--api-key-file", "a key file only your user can read: when llama-server takes --api-key-file")

    def test_the_security_guide_does_not_vouch_for_another_users_or_a_containers_isolation(self):
        """Nothing in the code or the tests shows that an agent run as another user, in a container or in a virtual
        machine cannot read the key (root can, a mounted temp folder can, a build without --api-key-file has it in
        argv, and nobody checked the Windows ACL): the guide may say it is the reader's own set-up, not that it works."""
        guide = " ".join((DOCS / "guides" / "security.md").read_text(encoding="utf-8").split())
        self.assertNotRegex(guide, r"would not have your key file")
        text = section(guide, "**What a program running as you can do.**", "\n\n")
        self.assertRegex(text, r"(?i)not checked|nothing here checks|does not check")

    def test_the_dated_audit_keeps_its_rows_and_says_in_a_dated_note_what_changed_since(self):
        """docs/security-audit.md is history (tests/test_release.py HISTORY): rows A and E say what was true on the day.
        What changed after is a dated 'since then' note: EXTRA_ARGS is judged once in Python (test_harness forbids a copy
        in serve.sh / serve.ps1), and serve runs behind the guard (scripts/unix/serve.sh runs utils/guard_run.py)."""
        text = " ".join((DOCS / "security-audit.md").read_text(encoding="utf-8").split())
        self.assertRegex(text, r"same in `chat_server.py`, `serve.sh` and `serve.ps1`", "row E keeps its original text")
        note = section(text, "Since then (2026-12-10)", "## ")
        self.assertIn("unsafe_extra", note)
        self.assertIn("c96f3d4", note)
        self.assertIn("guard_run.py", note)
        self.assertRegex(note, r"(?i)row A")
        self.assertRegex(note, r"(?i)row E")

    def test_goals_audit_lists_the_same_user_gap_for_the_proxy_key(self):
        text = (DOCS / "goals-audit.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^\| 3\.\d+ \| Medium \|[^\n]*(?i:running as you|same user)[^\n]*key")

    def test_every_python_file_named_in_the_docs_exists(self):
        """A backticked `name.py` in the docs must be a file that is really in the repository (any folder)."""
        skip = {".git", "node_modules", ".claude"}
        existing = {p.name for p in ROOT.rglob("*.py") if not skip & set(p.relative_to(ROOT).parts)}
        sources = [ROOT / "README.md", ROOT / "AGENTS.md", HERE / "README.md"] + sorted(DOCS.rglob("*.md"))
        problems = []
        for page in sources:
            # A file name opens a code span and may be followed by arguments: `model-setup.py --ui`.
            for name in sorted(set(re.findall(r"`([\w./-]+\.py)(?=[\s`])", page.read_text(encoding="utf-8")))):
                if Path(name).name not in existing:
                    problems.append(f"{page.relative_to(ROOT)} names {name}, which is not in the repository")
        self.assertEqual(problems, [])

    def test_the_could_not_find_row_names_the_mac_button_too(self):
        """On a Mac the Get llama.cpp view's button is Install with Homebrew (ui/setup/index.html:1424, from
        llama_install.py offer(): how brew); Install llama.cpp is the Windows and Linux label (index.html:1419)."""
        for name in ("reference.md", "guides/serve.md"):
            rows = [line for line in (DOCS / name).read_text(encoding="utf-8").splitlines()
                    if "Could not find llama-server" in line]
            self.assertTrue(rows, f"{name} has no 'Could not find llama-server' row")
            for row in rows:
                with self.subTest(file=name):
                    self.assertRegex(row, r"Install llama\.cpp\*\*.*Install with Homebrew")


class TestMediaManifest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((MEDIA / "manifest.json").read_text(encoding="utf-8"))

    def test_every_media_file_is_listed_and_every_listed_file_exists(self):
        on_disk = {p.relative_to(MEDIA).as_posix() for p in MEDIA.rglob("*") if p.suffix.lower() in MEDIA_TYPES}
        listed = {c["file"] for c in self.manifest["captures"]}
        self.assertEqual(sorted(on_disk - listed), [], "media without provenance in docs/media/manifest.json")
        self.assertEqual(sorted(listed - on_disk), [], "manifest entries whose file is missing")

    def test_every_entry_says_how_it_was_made(self):
        problems = []
        for entry in self.manifest["captures"]:
            problems += capture.entry_problems(entry, self.manifest.get("runs", {}))
        self.assertEqual(problems, [])

    def test_pages_show_only_listed_media(self):
        listed = {(MEDIA / c["file"]).resolve() for c in self.manifest["captures"]}
        for page in PAGES:
            for target in links(page):
                dest = (page.parent / target.partition("#")[0]).resolve()
                if dest.suffix.lower() in MEDIA_TYPES and not re.match(r"[a-z]+:", target):
                    self.assertIn(dest, listed, f"{page.relative_to(ROOT)} shows {target}, which has no provenance")

    def test_media_stays_small_enough_to_clone(self):
        # Git keeps every version of a binary for ever: a 30 MB GIF is paid by every clone.
        for p in MEDIA.rglob("*"):
            if p.suffix.lower() in MEDIA_TYPES:
                self.assertLessEqual(p.stat().st_size, capture.MAX_BYTES[p.suffix.lower()], f"{p.name} is too big")


if __name__ == "__main__":
    unittest.main()
