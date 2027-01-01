"""The documentation: links that resolve, and pictures and videos that are what they say they are.

Every screenshot, GIF, MP4 and terminal recording under docs/media/ must be listed in docs/media/manifest.json with
the run that made it: date, machine, the llama-server it used and the model. A capture made with the test suite's
fake llama-server is refused, because it shows replies and speeds no real model produced (AGENTS.md rule 3: never
show what did not happen). The checks on one entry live in tools/docs-media/capture.py, so the tool that writes the
manifest and this test agree on what a complete entry is.
"""
import ast
import importlib.util
import json
import os
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent                  # launchpad/: the code and tests
ROOT = APP.parent                  # the repository: the launchers, README, AGENTS.md, models/, .github
DOCS = ROOT / "docs"
DEV_DOCS = DOCS / "dev"
USER_PAGES = sorted(p for p in DOCS.rglob("*.md") if DEV_DOCS not in p.parents)
MEDIA = DOCS / "media"
sys.path.insert(0, str(APP / "tools" / "docs-media"))
import capture  # noqa: E402

PAGES = [ROOT / "README.md", ROOT / "models" / "README.md", APP / "tools" / "docs-media" / "README.md"] + USER_PAGES
# The guides agents and contributors read: their links are checked too, so a moved rule cannot leave a dead link.
GUIDES = ([ROOT / "AGENTS.md", ROOT / "CLAUDE.md", HERE / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md",
           ROOT / "CHANGELOG.md", ROOT / "models" / "README.md", ROOT / "models" / "engines" / "README.md",
           ROOT / ".engines" / "README.md", ROOT / ".external-apps" / "README.md", ROOT / ".python" / "README.md"]
          + sorted(DEV_DOCS.rglob("*.md"))
          + sorted((ROOT / ".agents").rglob("*.md"))
          + sorted((APP / "engines").rglob("README.md")) + [APP / "lab" / "README.md"])
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|<(?:img|video|source|a)\b[^>]*?(?:src|href)=\"([^\"]+)\"")
MEDIA_TYPES = {".png", ".gif", ".mp4", ".webm", ".cast", ".svg", ".jpg", ".jpeg", ".webp"}


def slug(heading):
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"<[^>]+>|[*_`]", "", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(page):
    text = re.sub(r"(?ms)^```.*?^```", "", page.read_text(encoding="utf-8"))
    return {slug(m) for m in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*$", text)}


def links_in(text):
    text = re.sub(r"(?ms)^```.*?^```", "", text)                 # commands in code blocks are not links
    text = re.sub(r"`[^`\n]*`", "", text)
    return [a or b for a, b in LINK.findall(text)]


def links(page):
    return links_in(page.read_text(encoding="utf-8"))


def ignored_folders():
    """The folders .gitignore names with a line ending in / (data/, bin/, node_modules/ ...), and .git: not the
    repository, and some are made at run time (bin/ by the llama.cpp installer, data/ by New models)."""
    ignored = {".git"}
    for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.endswith("/") and not line.startswith(("#", "!")) and not re.search(r"[*?\[]", line):
            ignored.add(line.strip("/"))
    return ignored


def content_ignored_folders(gitignore_path=None):
    """Folders where .gitignore ignores everything inside (`dir/*`) except explicitly un-ignored paths (`!dir/README.md`).
    -> ({folder_posix: {allowed_rel_posix, ...}}, {allowed_rel_posix, ...})."""
    path = gitignore_path or (ROOT / ".gitignore")
    rules, unignored = {}, set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            unignored.add(line[1:].strip("/"))
        elif line.endswith("/*") and not re.search(r"[*?\[]", line[:-2]):
            rules[line[:-2].strip("/")] = set()
    for allowed in unignored:
        for folder in rules:
            if allowed.startswith(folder + "/"):
                rules[folder].add(allowed)
    return rules, unignored


def repo_tree():
    """(files, folders) of the checkout as posix paths relative to ROOT, found by walking, so it needs no git and gives
    the same answer in an exported copy. Folders from ignored_folders() and .claude/worktrees are not entered, and
    folders matching `dir/*` in .gitignore only keep explicitly un-ignored entries (such as README.md)."""
    ignored = ignored_folders()
    content_ignored, _ = content_ignored_folders()
    files, folders = [], []
    for here, dirs, names in os.walk(ROOT):
        rel = Path(here).relative_to(ROOT)
        rel_posix = "" if rel == Path(".") else rel.as_posix()
        if rel_posix in content_ignored:
            allowed = content_ignored[rel_posix]
            dirs[:] = sorted(d for d in dirs if f"{rel_posix}/{d}" in allowed
                             or any(a.startswith(f"{rel_posix}/{d}/") for a in allowed))
            files += [f"{rel_posix}/{n}" for n in sorted(names) if f"{rel_posix}/{n}" in allowed]
            folders += [f"{rel_posix}/{d}" for d in dirs]
            continue
        dirs[:] = sorted(d for d in dirs if d not in ignored and (rel / d).as_posix() != ".claude/worktrees")
        folders += [(rel / d).as_posix() for d in dirs]
        files += [(rel / n).as_posix() for n in sorted(names)]
    return files, folders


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
        for page in USER_PAGES:
            if page.parent == DOCS and page.name == "README.md":
                continue
            rel = page.relative_to(DOCS).as_posix()
            self.assertIn(f"({rel})", home, f"docs/README.md never links to {rel}")

        self.assertIn("(dev/README.md)", home)
        index = (DEV_DOCS / "README.md").read_text(encoding="utf-8")
        for page in [*DEV_DOCS.glob("*.md"), DEV_DOCS / "specs" / "README.md"]:
            if page != DEV_DOCS / "README.md":
                self.assertIn(f"({page.relative_to(DEV_DOCS).as_posix()})", index)
        for old in ("engineering", "specs"):
            self.assertFalse((ROOT / old).exists(), "Keep development notes under docs/dev/")

    def test_readme_points_to_the_documentation_home(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue("(docs/README.md)" in readme, "README.md never links to docs/README.md")


def section(text, start, end):
    """The text from the first `start` to the next `end` after it (to the end when there is none)."""
    i = text.index(start)
    j = text.find(end, i + len(start))
    return text[i:] if j < 0 else text[i:j]


def part(text, start, end):
    """Like section(), but "" when `start` is not there: the test then fails on what it expects in the section."""
    return section(text, start, end) if start in text else ""


# The owner's README (written by hand, kept as it is) opens some headings with an emoji, sometimes with no space after
# it ("## 🧩How a run plays out"). A heading is found by its words, whatever symbol comes before them.
_HEADING = re.compile(r"(?m)^(#{1,6})[ \t]+[^\w\s(*`]*[ \t]*(.+?)[ \t]*$")


def heading_words(line: str) -> str:
    """'## 🧰 Start' -> 'Start'; '## Privacy and safety' -> 'Privacy and safety'; '' when the line is no heading."""
    m = _HEADING.match(line)
    return m.group(2) if m else ""


def md_section(text: str, *names: str) -> str:
    """The level-2 section whose heading words are one of `names` (without the heading line), up to the next level-2
    heading; "" when there is none, so the test fails on what it expects in it."""
    lines, out, inside = text.splitlines(), [], False
    for line in lines:
        if line.startswith("## "):
            if inside:
                break
            inside = heading_words(line) in names
            continue
        if inside:
            out.append(line)
    return "\n".join(out)


SETTING_NAME = re.compile(r"[A-Z][A-Z0-9_]+")
# Read by utils/ but kept out of docs/reference.md on purpose. Every entry must still be read by the code (a stale entry
# fails the test), and every other name the code reads must be a row of the reference table.
TEST_HOOKS = {
    "LP_TODAY": "pins today's date (tests/test_model_setup.py)",
    "MEMINFO_FILE": "replaces /proc/meminfo (tests/test_hardware.py)",
    "LP_ASSUME_TTY": "pretends stdin is a terminal for the weekly prompt (tests/test_model_setup.py)",
}
OS_VARIABLES = {
    "LOCALAPPDATA": "set by Windows, read to find an installed program (utils/detect_tools.py)",
}


def settings_read(source):
    """The upper-case names the code of `source` reads from an environment, by call shape only (a bare string constant
    such as a default regex is not a read): os.environ.get("X"), os.getenv("X"), os.environ["X"], "X" in os.environ,
    and .get("X") / ["X"] / `in` on something called env or environ (a parameter, self.environ, p.env). A name held in
    a module-level constant (OLLAMA_ENV = "LP_BAROMETER_OLLAMA") is followed. -> {name: [line, ...]}."""
    tree = ast.parse(source)
    constants = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
                 and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
                 for t in n.targets if isinstance(t, ast.Name)}

    def text(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        return constants.get(node.id) if isinstance(node, ast.Name) else None

    def is_env(node):       # os.environ, a name env / environ, or an attribute .env / .environ
        return ((isinstance(node, ast.Name) and node.id in ("env", "environ"))
                or (isinstance(node, ast.Attribute) and node.attr in ("env", "environ")))

    found = {}
    for node in ast.walk(tree):
        name = None
        if isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Attribute):
            func = node.func
            if (func.attr == "get" and is_env(func.value)) or (
                    func.attr == "getenv" and isinstance(func.value, ast.Name) and func.value.id == "os"):
                name = text(node.args[0])
        elif isinstance(node, ast.Subscript) and is_env(node.value):
            name = text(node.slice)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)) \
                and is_env(node.comparators[0]):
            name = text(node.left)
        if name and SETTING_NAME.fullmatch(name):
            found.setdefault(name, []).append(node.lineno)
    return found


class TestClaims(unittest.TestCase):
    """What the docs say about the Guard matches what the code does (AGENTS.md rule 14)."""

    def test_the_scan_for_settings_follows_the_call_shape_not_any_upper_case_string(self):
        found = settings_read(
            'import os\n'
            'ENV = "LP_VIA_CONSTANT"\n'
            'DEFAULT_RE = "LP_BARE_CONSTANT"\n'
            'a = os.environ.get("LP_A", "1")\n'
            'b = os.getenv("LP_B")\n'
            'c = os.environ["LP_C"]\n'
            'd = "LP_D" in os.environ\n'
            'def f(env, environ, p):\n'
            '    return env.get("LP_E"), environ.get(ENV), p.env.get("LP_F"), self.environ.get("LP_G"), env.get(var)\n'
            'x = {"LP_NOT_A_READ": 1}.get("LP_DICT")\n'
            'y = re.compile(os.environ.get("LP_H", DEFAULT_RE))\n')
        self.assertEqual(sorted(found), ["LP_A", "LP_B", "LP_C", "LP_D", "LP_E", "LP_F", "LP_G", "LP_H", "LP_VIA_CONSTANT"])

    def test_every_setting_read_by_utils_is_in_the_reference(self):
        """A variable the code reads and the user can set belongs in the table of docs/reference.md (Configuration), with
        its default and what it does. Test hooks and OS variables are listed above with the reason they are not."""
        read = {}
        for source in sorted((APP / "utils").glob("*.py")):
            for name, lines in settings_read(source.read_text(encoding="utf-8")).items():
                read.setdefault(name, []).append(f"{source.name}:{lines[0]}")
        table = section((DOCS / "reference.md").read_text(encoding="utf-8"), "\n## Configuration\n", "\n## ")
        documented = set(re.findall(r"`([A-Z][A-Z0-9_]+)`", "\n".join(l for l in table.splitlines() if l.startswith("|"))))
        missing = sorted(f"{name} ({', '.join(where)})" for name, where in read.items()
                         if name not in documented and name not in TEST_HOOKS and name not in OS_VARIABLES)
        self.assertEqual(missing, [], "read by utils/ but not a row of docs/reference.md's Configuration table")
        stale = sorted((set(TEST_HOOKS) | set(OS_VARIABLES)) - set(read))
        self.assertEqual(stale, [], "listed as a hook or OS variable, but nothing reads it any more")

    def test_the_allow_any_args_row_says_what_the_refusal_message_promises(self):
        """chat_server.unsafe_extra tells the user 'set LP_ALLOW_ANY_ARGS=1 to pass any flag (downloads and a network
        --host stay refused)'; the row must say the same, and a network --host is lifted only by LP_ALLOW_LAN."""
        table = (DOCS / "reference.md").read_text(encoding="utf-8")
        row = next((l for l in table.splitlines() if l.startswith("| `LP_ALLOW_ANY_ARGS`")), "")
        self.assertTrue(row, "reference.md has no LP_ALLOW_ANY_ARGS row")
        self.assertRegex(row, r"(?i)allowlist")
        self.assertRegex(row, r"(?i)download")
        self.assertRegex(row, r"--host")
        self.assertIn("LP_ALLOW_LAN", row)
        self.assertRegex(row, r"--api-key", "chat_server.key_refusal still refuses --api-key / --api-key-file "
                                            "when the launcher gives llama-server its own key, even with this set")

    def test_no_doc_promises_a_log_line_for_every_request(self):
        """guard.forward() reviews and logs only a POST that llama-server answers; a GET, a refused request and an
        unanswered one leave no line, so 'one metadata line per request' is false (README and the security guide)."""
        for name in ("README.md", "docs/guides/security.md"):
            text = read(name)
            self.assertNotRegex(text, r"(?i)one metadata line per request", name)

    def test_security_guide_says_serve_prints_guard_alerts(self):
        """guard_run.Announcer prints `Guard alert: ...` / `Guard warning: ...` once per distinct text; the guide's
        terminal section and its Limits must say so, and must not promise that every alert is printed."""
        text = (DOCS / "guides" / "security.md").read_text(encoding="utf-8")
        self.assertIn("Guard alert:", text)
        self.assertIn("Guard warning:", text)
        self.assertRegex(text, r"(?i)once per run|first time it is seen")
        self.assertNotRegex(text, r"(?i)every alert is printed")

    def test_readme_names_the_setup_pages_guarded_address(self):
        """The setup page's chat is llama-server on DEFAULT_PORT with a hidden key; agents use the guarded address
        the page shows, the next port up (setup_guard.GuardTopic.guard_tick: listen=port + 1)."""
        sys.path.insert(0, str(APP / "utils"))
        try:
            import chat_server
        finally:
            sys.path.pop(0)
        start = md_section((ROOT / "README.md").read_text(encoding="utf-8"), "Start")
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
        clients = " ".join((APP / "utils" / "clients.py").read_text(encoding="utf-8").split())
        for name, text in (("README.md", readme), ("security.md", guide), ("clients.py", clients)):
            with self.subTest(file=name):
                self.assertNotRegex(text, r"(?i)only the guard knows")
        bullet = section(readme, "**The Guard watches**", "**A hash-chained log**")
        self.assertRegex(bullet, r"--api-key-file", "the file is promised only for builds that take --api-key-file")
        self.assertRegex(bullet, r"(?i)otherwise|command line", "and says what happens without it")
        start = section(readme, "It opens the setup page", "**From a terminal instead**")
        self.assertRegex(start, r"(?i)--api-key|current llama-server|when your llama-server",
                         "'needs a hidden key' and 'goes to the guarded address' hold only for a build with --api-key")
        key = section(guide, "**Where the key is kept.**", "\n\n")
        self.assertRegex(key, r"--api-key-file", "a key file only your user can read: when llama-server takes --api-key-file")

    def test_the_security_guide_does_not_vouch_for_another_users_or_a_containers_isolation(self):
        """Nothing in the code or the tests shows that an agent run as another user, in a container or in a virtual
        machine cannot read the key (root can, a mounted temp folder can, a build without --api-key-file has it in
        argv, and nobody checked the Windows ACL): the guide may say it is the reader's own set-up, not that it works."""
        guide = " ".join((DOCS / "guides" / "security.md").read_text(encoding="utf-8").split())
        self.assertNotRegex(guide, r"would not have your key file")
        text = section(guide, "**What a program running as you can do.**", "\n\n")
        self.assertRegex(text, r"(?i)not checked|nothing here checks|does not check")

    def test_the_two_dated_audits_are_gone_and_nothing_points_at_them(self):
        """The goals audit and the 2026-12-06 security audit were deleted (git history keeps them): no page
        may link to a file that is not there."""
        for name in ("goals-audit.md", "security-audit.md"):
            self.assertFalse((DOCS / name).exists(), f"docs/{name} was folded into the ledger and deleted")
        pages = [p for p in ROOT.rglob("*.md") if not {".git", "node_modules", ".claude"} & set(p.relative_to(ROOT).parts)]
        stale = [p.relative_to(ROOT).as_posix() for p in pages
                 if re.search(r"(?i)goals-audit|security-audit", p.read_text(encoding="utf-8"))]
        self.assertEqual(stale, [], "these still name a deleted audit")

    def test_no_document_cites_a_line_number(self):
        """`file.py:123` rots with the next edit (the old goals audit cited a commit that is gone and most of its places
        had moved). A document names a function or a heading. The Where column of docs/dev/backlog.md has the same rule."""
        problems = []
        for page in ([ROOT / "README.md", ROOT / "SECURITY.md", ROOT / "CONTRIBUTING.md", ROOT / "AGENTS.md",
                      ROOT / "models" / "README.md"] + USER_PAGES + sorted(DEV_DOCS.glob("*.md"))
                     + sorted((ROOT / ".agents").rglob("*.md"))):
            for hit in re.findall(r"\b[\w/.-]+\.(?:py|js|md|sh|ps1|bat|html|json|css|command|catalog):\d+", page.read_text(encoding="utf-8")):
                problems.append(f"{page.relative_to(ROOT)}: {hit}")
        self.assertEqual(problems, [])

    def test_nothing_in_the_launchers_or_the_programs_says_only_the_guard_holds_the_key(self):
        """A program running as the same user can read the key file, and a build without --api-key-file has the key on
        llama-server's command line (docs/guides/security.md, "What a program running as you can do"), so no program
        message and no launcher comment may say the key is held by the guard alone."""
        files = (sorted((APP / "utils").glob("*.py")) + sorted((APP / "scripts").rglob("*.sh"))
                 + sorted((APP / "scripts").rglob("*.ps1")) + sorted((APP / "scripts").rglob("*.bat")))
        for path in files:
            with self.subTest(file=path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?i)only (it|the guard) (holds|knows)")

    def test_no_program_says_everything_sent_to_the_port_leaves_one_line_in_the_log(self):
        """guard.forward() logs only a POST that llama-server answers (docs/guides/security.md,
        "The log"): a GET, a refused request and an unanswered one leave no line. utils/guard_run.py once said
        "Everything a person or a program sends to PORT is ... left as one line in the guard log"."""
        for path in sorted((APP / "utils").glob("*.py")):
            with self.subTest(file=path.name):
                text = " ".join(path.read_text(encoding="utf-8").split())
                self.assertNotRegex(text, r"(?i)\beverything\b.{0,300}?\bone line in the (guard )?log")

    def test_package_json_names_the_python_the_app_needs(self):
        """The app needs Python term.MIN_PYTHON (3.14), not "Python 3" (AGENTS.md section 1)."""
        major, minor = re.search(r"(?m)^MIN_PYTHON = \((\d+), (\d+)\)", (APP / "utils" / "term.py").read_text(encoding="utf-8")).groups()
        description = json.loads((APP / "package.json").read_text(encoding="utf-8"))["description"]
        self.assertIn(f"Python {major}.{minor}", description)
        self.assertNotRegex(description, rf"Python {major}\b(?!\.)")

    def test_the_setup_pages_token_is_said_to_stop_web_pages_and_other_accounts_not_your_own_programs(self):
        """Every GET /api/ route but /api/instance and /api/session needs the token, and the state carries none
        (utils/ui_server.py). A program running as the user can still get it. The security guide, the setup page's doc
        and the README say both, and that the guarded address asks for no key."""
        source = (APP / "utils" / "ui_server.py").read_text(encoding="utf-8")
        gets = re.findall(r'\("GET", "(/api/[^"]*)"\): Route\(', source)
        flags = dict(re.findall(r'\("GET", "(/api/[^"]*)"\): Route\((?:(?!\("(?:GET|POST)",).)*?token=(\w+)[,)]',
                                source, re.S))
        self.assertIn("/api/state", gets)
        self.assertEqual(sorted(flags), sorted(gets), "every GET /api/ route says token=")
        self.assertEqual(sorted(path for path, flag in flags.items() if flag != "True"),
                         ["/api/instance", "/api/session"], "the facts the docs rest on")
        state = section(source, "    def state(self) -> dict:", "\n    # --- ")
        self.assertNotIn("token", state, "the state answer carries no token")
        for action in ("/api/guard/mode", "/api/chat/start", "/api/chat/stop", "/api/models/delete", "/api/install"):
            self.assertRegex(source, rf'\("POST", "{action}"\): Route\(.*?token=True\)', action)
        guide = " ".join((DOCS / "guides" / "security.md").read_text(encoding="utf-8").split())
        page = " ".join((DOCS / "setup-page.md").read_text(encoding="utf-8").split())
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        texts = {"security.md": part(guide, "## The setup page's token", " ## "),
                 "setup-page.md": part(page, "Everything that changes something", "## "),
                 "README.md": part(readme, "- **The setup page**", "- **Network")}
        for name, text in texts.items():
            with self.subTest(file=name):
                self.assertRegex(text, r"(?i)stops other web pages in your browser")
                self.assertRegex(text, r"(?i)other user accounts")
                self.assertRegex(text, r"(?i)connect(ing)? to its port")
                self.assertRegex(text, r"(?i)on a shared computer")
                self.assertNotRegex(text, r"(?i)no longer (read|drive)")
                self.assertRegex(text, r"(?i)not a barrier against (a program|programs) running as you")
        token = texts["security.md"]
        for needle in ("GET /api/instance", "GET /api/session", "the log export", "works once", "launchpad-open-",
                       "0600", "home folder protect", "terminal output", "start Launchpad again"):
            self.assertIn(needle, token)
        self.assertRegex(token, r"(?i)switch(ing)? the Guard to log")
        self.assertRegex(token, r"(?i)guarded address[^#]*asks for no key[^.]*other accounts can use")
        self.assertRegex(token, r"(?i)checks and logs")
        shared = section(token, "**What stays open on a shared computer.**", "**What it does not stop.**")
        for needle in ("another account can put its own page on the port", "service worker", "cached page",
                       "take the token", "This is not fixed", "launcher or the printed link",
                       "while Launchpad is stopped", "Close old tabs"):
            self.assertIn(needle, shared)
        for name in ("setup-page.md", "README.md"):
            with self.subTest(file=name, single_source=True):
                self.assertIn("security.md#the-setup-pages-token", texts[name], "one sentence plus the link")
                self.assertNotIn("GET /api/", texts[name], "said once, in the guide")

    def test_serve_guide_says_the_guard_answers_on_port_and_llama_server_is_on_a_private_port(self):
        """serve.sh / serve.ps1 run utils/guard_run.py by default: PORT is the guard's address, llama-server is on a
        private port with the key kept by the launcher, and LP_GUARD=0 (or a network --host with LP_ALLOW_LAN=1) starts
        it directly on PORT. The lines serve prints are the ones guard_run.py and guard.py really print."""
        guide = " ".join((DOCS / "guides" / "serve.md").read_text(encoding="utf-8").split())
        run_py = (APP / "utils" / "guard_run.py").read_text(encoding="utf-8")
        guard_py = (APP / "utils" / "guard.py").read_text(encoding="utf-8")
        sh = (APP / "utils" / "serve.py").read_text(encoding="utf-8")
        for printed in ("Guard on:", "llama-server runs on private port"):
            self.assertIn(printed, run_py)
        self.assertIn('"Guard mode: ', guard_py)
        self.assertIn('f"Guard {label}: {text}"', run_py)
        self.assertIn('guard_run.main(["--port", port,', sh)
        self.assertIn('environ.get("LP_GUARD", "1")', sh)
        self.assertNotRegex(guide, r"(?i)starts `llama-server` on `http://localhost:8080`")
        text = part(guide, "## The Guard on `PORT`", "\n## ")
        for needle in ("Guard on:", "Guard mode:", "Guard alert:", "Guard warning:", "private port", "LP_GUARD=0",
                       "LP_ALLOW_LAN=1", "--api-key-file", "security.md#models-started-from-the-terminal"):
            self.assertIn(needle, text)
        self.assertRegex(text, r"(?i)answers on `PORT`")
        self.assertRegex(guide, r"llama-server --api-key-file KEYFILE .*--port PRIVATE_PORT")
        self.assertNotRegex(guide, r"(?<!PRIVATE_)(?<!--api-key-file KEYFILE )llama-server -m MODELS_DIR/MODEL --port PORT \[--path",
                            "the plain command is shown only as the LP_GUARD=0 one")

    def test_the_security_guide_says_which_requests_the_guard_logs_and_where_its_alerts_come(self):
        """guard.py's proxy reviews a request, and leaves its request line, only when it is a POST that llama-server
        answered (`if self.command == "POST": proxy.guard.review(`): an OPTIONS, a POST refused for its Host, Origin or
        size, and one llama-server did not answer leave no line. A GET is not checked, but do_GET logs it (saw_get),
        refused or not, with a limit per path. The template alert comes after the start-up lines
        (Guard on, Guard mode, the private-port line), not right after the Guard mode line."""
        guard_py = " ".join((APP / "utils" / "guard.py").read_text(encoding="utf-8").split())
        self.assertRegex(guard_py, r'if self\.command == "POST": proxy\.guard\.review\(')
        self.assertRegex(guard_py, r"def do_GET\(self\):(?:(?!def ).)*proxy\.guard\.saw_get\(")
        guide = " ".join((DOCS / "guides" / "security.md").read_text(encoding="utf-8").split())
        text = part(guide, "## Models started from the terminal", "\n## ")
        self.assertNotRegex(text, r"Everything sent to `PORT`[^.]*one line in the log")
        self.assertRegex(text, r"(?i)every POST that llama-server answers[^.]*one line")
        self.assertRegex(text, r"(?i)\bGET\b[^.]*not checked[^.]*is logged, with a limit per path")
        self.assertRegex(text, r"(?i)\bGET the guard refused is logged")
        self.assertRegex(text, r"(?i)\bPOST the guard refused[^.]*not logged")
        self.assertRegex(text, r"(?i)refused[^.]*not logged|not logged[^.]*refused")
        self.assertNotIn("right after the `Guard mode:` line", text)
        self.assertRegex(text, r"(?i)after the start-up lines")

    def test_the_security_guide_names_the_two_same_user_gaps(self):
        """The Guard does not defend against an agent running as you (it can read the proxy key), and such a program can
        also get the setup page's token. Both are documented, not fixed: the guide's sections that say so exist."""
        guide = (DOCS / "guides" / "security.md").read_text(encoding="utf-8")
        self.assertIn("**What a program running as you can do.**", guide)
        self.assertIn("## The setup page's token", guide)
        same_user = " ".join(section(guide, "**What a program running as you can do.**", "\n\n").split())
        token = " ".join(section(guide, "## The setup page's token", "\n## ").split())
        self.assertRegex(same_user, r"(?i)(running as you|same user)[^.]*(key|llama-server)|(key|llama-server)[^.]*(running as you|same user)")
        self.assertRegex(token, r"(?i)program running as you[^.]*\.[^.]*browser file, the browser's storage or the record")

    def test_the_security_guide_keeps_the_anchors_other_pages_link_to(self):
        """README, the setup-page doc and the guides link to these sections; each is the single source for its claim."""
        guide = (DOCS / "guides" / "security.md").read_text(encoding="utf-8")
        have = anchors(DOCS / "guides" / "security.md")
        for anchor in ("the-setup-pages-token", "which-hosts-the-launchpad-contacts", "models-started-from-the-terminal",
                       "use-opencode-through-the-guard", "block-mode-stop-a-dangerous-tool-call"):
            self.assertIn(anchor, have, f"security.md lost the heading #{anchor}")
        hosts = " ".join(part(guide, "## Which hosts the launchpad contacts", "\n## ").split())
        allowed = re.search(r"ALLOWED_HOSTS = \{([^}]*)\}", (HERE / "test_source_audit.py").read_text(encoding="utf-8")).group(1)
        for host in re.findall(r'"([^"]+)"', allowed):
            self.assertIn(host, hosts, f"the source audit allows {host}; the guide's host list must name it")
        self.assertIn("LP_BAROMETER_OLLAMA=0", hosts)
        self.assertIn("tests/test_source_audit.py", hosts)

    def test_the_security_guide_says_what_the_watch_misses_and_what_to_do_with_an_untrusted_model(self):
        """guard.connections() asks about one process id (lsof -p PID -i, ss -tunap) every guard.EVERY seconds: a
        connection that opens and closes between two checks, one made by a child process, and a Unix-domain socket are
        not seen. The README's advice for a model you do not trust (isolated or offline machine) is in the guide too."""
        cannot = " ".join(part((DOCS / "guides" / "security.md").read_text(encoding="utf-8"),
                               "## What the guard cannot do", "\n## ").split())
        self.assertRegex(cannot, r"(?i)between two checks|shorter than")
        self.assertRegex(cannot, r"(?i)child process")
        self.assertRegex(cannot, r"(?i)isolated or offline machine")
        self.assertRegex(cannot, r"(?i)does not (stop|contain|sandbox)|not part of the launchpad")

    def test_the_security_guide_is_short(self):
        """'Ask before running' is not built: the guide says so in two lines. The log's Size paragraph is the behaviour, not the lock internals (guard.py's docstrings)."""
        guide = (DOCS / "guides" / "security.md").read_text(encoding="utf-8")
        planned = part(guide, "### Planned, not built: ask before running", "\n## ").strip().splitlines()[1:]
        self.assertLessEqual(len([l for l in planned if l.strip()]), 3, "two lines, not a design note")
        self.assertIn("LP_GUARD_MODE=ask", " ".join(planned))
        size = " ".join(section(guide, "**Size.**", "\n\n").split())
        self.assertLessEqual(len(size.split()), 120, "about four lines: the behaviour and the limits, not the internals")
        for word in ("16 MB", "64 MB", "Export the log", "chain", "deleted"):
            self.assertIn(word, size)

    # Backticked names the repository does not hold, on purpose: files other programs read or the program writes.
    NOT_IN_THE_REPOSITORY = {
        "launchpad-system.json": "the browser download from Settings, checked by browser_check.js",
        "opencode.json": "the file the setup page writes for OpenCode, in the user's own project",
        "utils/_http.py": "a file of the huggingface_hub package",
        "release-publish.yml": "a workflow file of the llama.cpp repository (tests/README.md, fixtures)",
    }
    # (page, name) pairs that are known mistakes in a page this change does not own. Each is a wrong claim, not a
    # style choice: delete the pair when the page is fixed (the test also fails when a pair is no longer a mistake).
    KNOWN_WRONG_NAMES = set()

    def test_every_file_and_folder_named_in_the_docs_exists(self):
        """A backticked name with a file extension (.py .js .json .html .sh .bat .ps1 .command .yml .catalog .md) or a
        trailing slash must be in the repository. A name with a slash is a path from the repository root, so
        `utils/wrong_dir/x.py` fails; a bare name may be in any folder (`serve.sh`). It once checked only *.py by bare
        name, and missed `ui.bat`, a launcher that does not exist."""
        files, folders = repo_tree()
        ignored = ignored_folders()
        content_ignored, unignored = content_ignored_folders()
        by_name = {Path(f).name for f in files}
        folder_names = {Path(f).name for f in folders}
        token = re.compile(r"`([\w.][\w./-]*(?:\.(?:py|js|json|html|sh|bat|ps1|command|yml|catalog|md)|/))(?=[\s`:,)])")
        markdown = [f for f in files if f.endswith(".md")]
        problems, used = [], set()
        for rel in markdown:
            text = re.sub(r"(?ms)^```.*?^```", "", (ROOT / rel).read_text(encoding="utf-8"))
            for name in sorted(set(token.findall(text))):
                bare = name.rstrip("/")
                in_content_ignored = any(bare.startswith(d + "/") for d in content_ignored) and bare not in unignored
                if name in self.NOT_IN_THE_REPOSITORY or "..." in name or bare.split("/")[0] in ignored or in_content_ignored:
                    continue                                # a placeholder, or a folder .gitignore says is made at run time
                if "/" in bare:
                    found = (ROOT / bare).exists()
                else:
                    found = bare in by_name or bare in folder_names
                if (rel, name) in self.KNOWN_WRONG_NAMES:
                    used.add((rel, name))
                    self.assertFalse(found, f"{rel}: {name} exists now: remove the pair from KNOWN_WRONG_NAMES")
                elif not found:
                    problems.append(f"{rel} names {name}, which is not in the repository")
        self.assertFalse(problems, "\n" + "\n".join(problems))
        self.assertEqual(self.KNOWN_WRONG_NAMES - used, set(), "a KNOWN_WRONG_NAMES pair is not in any page any more")

    # Pages that still cite file:line. Empty: none do.
    HISTORY_WITH_LINE_NUMBERS = set()

    def test_no_page_outside_dev_cites_a_line_number(self):
        """A `file.py:123` citation rots with the next edit (it did, within one change: docs/goals-audit.md). Name a
        function or a heading instead. docs/dev/ has its own check (TestDevLedger) for its Where column."""
        files, _ = repo_tree()
        cite = re.compile(r"[\w/-]+\.(?:py|js|json|html|css|md|sh|ps1|bat|yml):\d+")
        problems, seen = [], set()
        for rel in (f for f in files if f.endswith(".md") and not f.startswith("docs/dev/")):
            found = cite.findall((ROOT / rel).read_text(encoding="utf-8"))
            if rel in self.HISTORY_WITH_LINE_NUMBERS:
                seen.add(rel)
            elif found:
                problems.append(f"{rel}: {found[:3]}")
        self.assertFalse(problems, "\n" + "\n".join(problems))
        self.assertEqual(self.HISTORY_WITH_LINE_NUMBERS - seen, set(), "an allowlisted page is gone: empty the allowlist")

    def test_the_could_not_find_row_names_the_mac_button_too(self):
        """On a Mac the Get llama.cpp view's button is Install with Homebrew (ui/setup/index.html, the install view's
        branch for how == "brew", which llama_install.py's offer() returns when brew is found); Install llama.cpp (with
        the offer's label) is the Windows and Linux button in the same view."""
        for name in ("reference.md", "guides/serve.md"):
            rows = [line for line in (DOCS / name).read_text(encoding="utf-8").splitlines()
                    if "Could not find llama-server" in line]
            self.assertTrue(rows, f"{name} has no 'Could not find llama-server' row")
            for row in rows:
                with self.subTest(file=name):
                    self.assertRegex(row, r"Install llama\.cpp\*\*.*Install with Homebrew")


class TestPullRequestTemplate(unittest.TestCase):
    """GitHub fills every new pull request's description from .github/pull_request_template.md. A pull request can grow
    to many commits while its title and description still describe only the first, so the template
    asks for the whole change, what was checked and what was not run, and the pre-push skill says to rewrite the title
    and description after each push to an open pull request."""
    TEMPLATE = ROOT / ".github" / "pull_request_template.md"
    SKILL = ROOT / ".agents" / "skills" / "pre-push" / "SKILL.md"

    def test_the_template_asks_for_what_a_reviewer_needs(self):
        self.assertTrue(self.TEMPLATE.is_file(), ".github/pull_request_template.md is missing")
        text = self.TEMPLATE.read_text(encoding="utf-8")
        heads = re.findall(r"(?m)^## (.+?)\s*$", text)
        self.assertEqual(heads, ["What changes", "Why", "How it was checked", "Ledger and documentation", "Findings",
                                 "Before asking for review"])
        self.assertRegex(text, r"(?i)title and this description cover every commit")
        self.assertRegex(text, r"(?m)^- Not run:")
        self.assertRegex(text, r"(?i)rewrite the title")

    def test_the_template_has_no_link_a_pull_request_cannot_follow_and_no_ledger_id(self):
        """Its text is copied into each pull request's description, where a relative link points nowhere; and nothing
        outside docs/dev/ cites a ledger ID (AGENTS.md rule 16)."""
        text = self.TEMPLATE.read_text(encoding="utf-8")
        relative = [t for t in links_in(text) if not re.match(r"[a-z]+:", t)]
        self.assertEqual(relative, [], "a relative link does not resolve in a pull request's description")
        self.assertNotRegex(text, r"\b[BD]-\d+\b")

    def test_the_pre_push_skill_keeps_the_title_and_description_current(self):
        flat = " ".join(self.SKILL.read_text(encoding="utf-8").split())
        self.assertIn(".github/pull_request_template.md", flat)
        self.assertRegex(flat, r"(?i)rewrite its title and description[^.]*every commit")


class TestDevLedger(unittest.TestCase):
    """docs/dev/ is the project's memory between sessions: what was found, what is open, what the owner decided and must
    not be undone. It only works if it stays small, parseable and true, so the format is checked (AGENTS.md rule 16).
    The ledger starts empty at v0.1, so these checks hold for any number of rows, none included. A row names a place by
    path plus a function or heading, never by line number: line numbers rot within one change."""
    DEV = DEV_DOCS
    STATUSES = {"open", "doing", "done", "wontfix"}
    PATH_LIKE = re.compile(r"/|\.(py|js|md|sh|ps1|html|json|css|yml|catalog|command)$")

    @classmethod
    def rows(cls):
        text = (cls.DEV / "backlog.md").read_text(encoding="utf-8")
        return [[c.strip() for c in line.strip().strip("|").split("|")]
                for line in text.splitlines() if re.match(r"\|\s*B-\d+\s*\|", line)]

    def test_the_three_files_exist(self):
        for name in ("README.md", "backlog.md", "decisions.md"):
            self.assertTrue((self.DEV / name).is_file(), f"docs/dev/{name} is missing")

    # The Area column lets an agent find the rows for the part it works on (wiki.py about, orient.py) without reading
    # the whole file. One word from this list, so a grep for it finds every row.
    AREAS = {"guard", "speech", "ui", "models", "launchers", "tests", "security", "docs", "apps", "ci", "chat"}

    def test_backlog_rows_have_the_seven_columns_a_valid_status_an_area_and_a_unique_id(self):
        rows = self.rows()
        ids = [r[0] for r in rows]
        self.assertEqual(len(ids), len(set(ids)), "duplicate backlog IDs")
        for r in rows:
            self.assertEqual(len(r), 7, f"{r[0]}: needs ID | Status | Area | What | Where | Found by | Ref")
            self.assertIn(r[1], self.STATUSES, f"{r[0]}: status must be one of {sorted(self.STATUSES)}")
            self.assertIn(r[2], self.AREAS, f"{r[0]}: area must be one of {sorted(self.AREAS)}")
            self.assertTrue(r[3] and r[4] and r[5], f"{r[0]}: What, Where and Found by may not be empty")
            if r[1] in ("done", "wontfix"):
                self.assertTrue(r[6], f"{r[0]}: a {r[1]} row names the commit, PR or decision (Ref)")

    def test_where_names_real_paths_and_no_line_numbers(self):
        for r in self.rows():
            self.assertNotRegex(r[4], r"\.\w+:\d+|:\d+(-\d+)?\b", f"{r[0]}: name a function or heading, not a line number")
            for token in re.findall(r"`([^`]+)`", r[4]):
                if self.PATH_LIKE.search(token) and " " not in token and "*" not in token:
                    self.assertTrue((ROOT / token).exists(), f"{r[0]}: `{token}` is not a path in this repository")

    def test_decisions_have_a_status_a_date_and_unique_ids_and_backlog_refs_resolve(self):
        text = (self.DEV / "decisions.md").read_text(encoding="utf-8")
        heads = re.findall(r"(?m)^## (D-\d+): \S", text)
        self.assertEqual(len(heads), len(set(heads)), "duplicate decision IDs")
        for block in re.split(r"(?m)^## ", text)[1:]:
            name = block.split(":", 1)[0]
            self.assertRegex(block, r"(?m)^Status: (accepted|superseded)\b", f"{name}: Status: accepted|superseded")
            self.assertRegex(block, r"(?m)^Decided: \d{4}-\d{2}-\d{2}\b", f"{name}: Decided: YYYY-MM-DD")
            self.assertRegex(block, r"(?m)^Why: \S", f"{name}: Why: the reason, so nobody re-opens it unknowingly")
        for r in self.rows():
            for ref in re.findall(r"\bD-\d+\b", r[6]):
                self.assertIn(ref, heads, f"{r[0]} cites {ref}, which decisions.md does not define")

    def test_agents_md_makes_the_ledger_a_rule_and_the_readme_says_how(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertRegex(agents, r"(?m)^16\. \*\*[^\n]*\*\*[^\n]*docs/dev/README\.md")
        self.assertIn("docs/dev/decisions.md", agents)
        readme = (self.DEV / "README.md").read_text(encoding="utf-8")
        flat = " ".join(readme.split())
        self.assertLess(len(readme.splitlines()), 70, "docs/dev/README.md is a page, not a manual")
        for word in ("backlog.md", "decisions.md", "Status"):
            self.assertIn(word, readme)
        self.assertIn("(../../AGENTS.md)", readme, "docs/dev/README.md says AGENTS.md is the entry point")
        self.assertRegex(readme, r"(?i)rule 16", "the rule lives in AGENTS.md rule 16; this page is the procedure")
        self.assertRegex(flat, r"(?i)never reused", "an ID is never reused")

    def test_the_procedure_writes_nothing_mid_task_and_asks_the_owner_once_at_the_end(self):
        """The ledger is written in one final pass the owner answers with write, edit or skip, never while the work is
        going on (a half-finished change would leave rows that are wrong by the time it lands). Rule 16, the pre-push
        skill and docs/dev/README.md must say the same thing, or an agent follows whichever copy it read first."""
        flat = " ".join((self.DEV / "README.md").read_text(encoding="utf-8").split())
        self.assertRegex(flat, r"(?i)write nothing in `docs/dev/` while you work")
        self.assertRegex(flat, r"(?i)final pass")
        for answer in ("write", "edit", "skip"):
            self.assertIn(f"**{answer}**", flat)
        skill = " ".join((ROOT / ".agents" / "skills" / "pre-push" / "SKILL.md").read_text(encoding="utf-8").split())
        self.assertRegex(skill, r"(?i)ledger pass")
        self.assertIn("docs/dev/README.md", skill)
        agents = " ".join((ROOT / "AGENTS.md").read_text(encoding="utf-8").split())
        self.assertRegex(agents, r"(?i)nothing in `docs/dev/` while you work|write nothing in `docs/dev/`")

    LEDGER_ID = re.compile(r"\b[DBC]-\d{2,3}\b")
    TEXT = {".py", ".md", ".js", ".html", ".sh", ".bat", ".yml", ".txt", ".json", ".css", ".ps1", ".command", ".catalog"}

    def test_nothing_outside_dev_cites_a_ledger_id(self):
        """A D-nn or B-nn in code, a doc or a test ties it to a row that a later session renumbers or deletes (a merge
        can renumber rows). The reason goes in words; the ledger points at the code by path,
        never the other way."""
        files, _ = repo_tree()
        problems = []
        for rel in files:
            if rel.startswith("docs/dev/") or Path(rel).suffix not in self.TEXT:
                continue
            path = ROOT / rel
            if path.stat().st_size > 2_000_000:
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if self.LEDGER_ID.search(line):
                    problems.append(f"{rel}:{n}: {line.strip()[:80]}")
        self.assertEqual(problems, [], "a ledger ID outside docs/dev/: say the reason in words")


class TestDevWiki(unittest.TestCase):
    """docs/dev/ is also a wiki for agents (the "LLM Wiki" pattern, Karpathy, 2026-04-04): index.md is the catalogue an
    agent reads first, log.md the diary, wiki/ one page per part of the program. A page that names a missing file or
    decision, or that nothing links to, misleads the next agent, so tools/wiki.py lint must find nothing. A page older
    than its code (wiki.py stale) is only a warning, so a code change does not fail CI
    because a page was not re-read, and so an agent is not pushed to bump checked_at without reading."""
    STARTER_PAGES = ("guard", "chat-server", "test-harness")

    @staticmethod
    def wiki():
        spec = importlib.util.spec_from_file_location("lp_wiki_docs", APP / "tools" / "wiki.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_wiki_has_no_lint_problem(self):
        self.assertEqual(self.wiki().lint(ROOT), [], "run python launchpad/tools/wiki.py lint")

    def test_no_two_pages_share_a_file_name(self):
        """Two pages with one file name make "read decisions.md" point at two files, and a search finds both. README.md
        and SKILL.md are the only names meant to repeat (one per folder)."""
        seen = {}
        for page in sorted(DOCS.rglob("*.md")) + sorted((ROOT / ".agents").rglob("*.md")):
            if page.name not in ("README.md", "SKILL.md"):
                seen.setdefault(page.name, []).append(page.relative_to(ROOT).as_posix())
        self.assertEqual({n: p for n, p in seen.items() if len(p) > 1}, {}, "give each page its own name")

    def test_the_starter_pages_exist_and_the_index_is_short(self):
        for name in self.STARTER_PAGES:
            self.assertTrue((DEV_DOCS / "wiki" / f"{name}.md").is_file(), f"docs/dev/wiki/{name}.md")
        self.assertLess(len((DEV_DOCS / "index.md").read_text(encoding="utf-8").splitlines()), 60,
                        "index.md is read first by every agent: one line per page")

    def test_the_decisions_index_matches_the_decisions(self):
        """decisions.md opens with a table, one row per decision, so an agent reads the table and opens only the entry
        it needs. The table and the entries must agree, or the table sends it to the wrong one."""
        text = (DEV_DOCS / "decisions.md").read_text(encoding="utf-8")
        heads = {m.group(1): (m.group(3), m.group(2).strip()) for m in re.finditer(
            r"(?ms)^## (D-\d+): ([^\n]+)\n.*?^Status: (accepted|superseded)\b", text)}
        rows = {m.group(1): (m.group(2), m.group(3).strip())
                for m in re.finditer(r"(?m)^\| (D-\d+) \| (\w+) \| (.+?) \|\s*$", text)}
        self.assertTrue(heads, "decisions.md has no entry")
        self.assertEqual(rows, heads, "the index table at the top of decisions.md must list every decision, "
                                      "with the same status and title")


class TestAgentGuide(unittest.TestCase):
    """AGENTS.md is the one entry point for an agent in a new session: a map that must stay true. Without a check the
    layout tree and the "if you change X, update Y" table drift from the files, and the agent that trusts them loops."""
    AGENTS = ROOT / "AGENTS.md"
    # Pages AGENTS.md must not name, so the tree test skips them. Empty: none.
    FOLDED_DOCS = set()

    def test_the_map_names_the_tests_and_functions_a_cold_agent_needs_and_they_exist(self):
        """A cold-start agent needs section 0 to name the test that catches a changed label (and that the label also
        lives in the Node harnesses, the docs-media scenes and program messages), the function that decides where
        llama-server is looked for, and where serve prints Guard alerts. Every name the map gives must be real, so the
        map cannot drift into a wrong answer."""
        start = self.AGENTS.read_text(encoding="utf-8").split("## 1.")[0]
        label_row = next(l for l in start.splitlines() if l.startswith("| A button or a screen label"))
        self.assertNotRegex(label_row, r"\|\s*none\s*\|\s*$", "a test does check the quoted labels")
        self.assertIn("test_every_button_the_guides_name_is_on_a_page", label_row)
        self.assertIn("test_every_button_the_guides_name_is_on_a_page", (HERE / "test_docs.py").read_text(encoding="utf-8"))
        self.assertIn("--exclude-dir=node_modules", label_row, "the search covers tests/*.js, tools and utils too, not docs only")
        for needle, where in (("find_llama_server", "utils/hardware.py"), ("Announcer", "utils/guard_run.py")):
            self.assertIn(needle, start, f"section 0 names {needle}")
            self.assertRegex((APP / where).read_text(encoding="utf-8"), rf"(?m)^(def|class) {needle}\b")
        self.assertIn("-k test_guard", start, "the exact command for the Guard's tests")
        page_row = next(l for l in start.splitlines() if l.startswith("| A documentation page"))
        for needed in ("docs/README.md", "docs/dev/layout.md", "TestAgentGuide"):
            self.assertIn(needed, page_row)
    START_HERE_LINKS = ("README.md", "docs/README.md", "docs/reference.md", "docs/guides/security.md",
                        "docs/guides/serve.md", "launchpad/tests/README.md", ".agents/skills/pre-push/SKILL.md", "docs/dev/backlog.md",
                        "docs/dev/decisions.md")

    def text(self):
        return self.AGENTS.read_text(encoding="utf-8")

    def tree(self):
        """[(path from the repository root, is_folder, comment)] of the fenced tree in docs/dev/layout.md. A line's
        depth is the number of 4-character groups before its branch (`├── ` or `└── `); one line may name several
        files ("LICENSE, NOTICE"); a name with a slash (".github/workflows/ci.yml") is a path from its parent."""
        block = (DEV_DOCS / "layout.md").read_text(encoding="utf-8").split("## Repository layout", 1)[1]
        fence = re.search(r"(?ms)^```[a-z]*\n(.*?)^```", block).group(1)
        entries, stack = [], []
        for line in fence.splitlines():
            m = re.match(r"^((?:│   |    )*)(?:├── |└── )(.*)$", line)
            if not m:
                continue
            depth = len(m.group(1)) // 4
            parts = re.split(r"\s+#\s?", m.group(2), maxsplit=1)
            names, comment = parts[0], (parts[1] if len(parts) > 1 else "")
            del stack[depth:]
            for name in (n.strip() for n in names.split(",")):
                entries.append(("/".join(stack + [name.rstrip("/")]), name.endswith("/"), comment))
                if name.endswith("/"):
                    stack.append(name.rstrip("/"))
        return entries

    def test_every_path_in_the_layout_tree_exists_or_says_it_is_git_ignored(self):
        entries = self.tree()
        self.assertGreater(len(entries), 40, "the layout tree was not read")
        problems = []
        for path, is_folder, comment in entries:
            if "*" in path:
                if not list(ROOT.glob(path)):
                    problems.append(f"{path} matches nothing")
            elif not (ROOT / path).exists():
                if "git-ignored" not in comment.lower():
                    problems.append(f"{path} is not in the repository, and its comment does not say it is git-ignored")
            elif (ROOT / path).is_dir() != is_folder:
                problems.append(f"{path} is a {'file' if is_folder else 'folder'} here, the tree says otherwise")
        self.assertFalse(problems, "\n" + "\n".join(problems))

    def test_repo_tree_keeps_unignored_readmes_and_skips_ignored_contents(self):
        """Folders with `dir/*` and `!dir/README.md` in .gitignore expose only their README.md to doc scans."""
        files, folders = repo_tree()
        for folder in (".python", ".engines", ".external-apps", "models/engines"):
            self.assertIn(folder, folders)
            self.assertIn(f"{folder}/README.md", files)
            extra = [f for f in files if f.startswith(folder + "/") and f != f"{folder}/README.md"]
            self.assertEqual(extra, [], f"{folder} leaked ignored files into repo_tree(): {extra[:3]}")

    def test_every_top_level_folder_and_module_page_and_doc_is_in_the_layout_tree(self):
        named = {path for path, _, _ in self.tree()}
        files, folders = repo_tree()
        wanted = {f.split("/")[0] for f in folders}
        for what, pattern, least in (("modules", r"launchpad/utils/[^/]+\.(py|json)", 30), ("pages", r"launchpad/ui/[^/]+/index\.html", 9),
                                     ("page scripts", r"launchpad/tests/(pages|browser)/[^/]+\.js", 19)):
            found = {f for f in files if re.fullmatch(pattern, f)}
            self.assertGreaterEqual(len(found), least, f"the pattern for {what} finds too few files: it would check nothing")
            wanted |= found
        wanted |= {f for f in files if re.fullmatch(r"docs/.+\.md", f) and not f.startswith("docs/dev/specs/")} - self.FOLDED_DOCS
        wanted.add("docs/dev/specs/README.md")
        missing = sorted(w for w in wanted if not any(n == w or n.startswith(w + "/") for n in named))
        self.assertFalse(missing, "docs/dev/layout.md does not list: " + ", ".join(missing))

    def test_agents_is_in_the_link_check_and_its_start_here_links_every_entry_page(self):
        self.assertIn(self.AGENTS, GUIDES, "TestLinks must scan AGENTS.md")
        start = part(self.text(), "## 0. Start here", "\n## ")
        self.assertTrue(start, "AGENTS.md has no '## 0. Start here' section")
        self.assertLessEqual(len(start.splitlines()), 40, "section 0 is a map, not a manual")
        linked = {(ROOT / target.partition("#")[0]).resolve() for target in links_in(start)}
        for want in self.START_HERE_LINKS:
            self.assertIn((ROOT / want).resolve(), linked, f"AGENTS.md section 0 does not link {want}")

    def test_feature_workflow_covers_branch_approval_and_merge_verification(self):
        workflow = part(self.text(), "## Feature workflow", "\n## ")
        self.assertIn("docs/dev/specs/", workflow)
        for rule in ("one branch", "one PR", "all checks pass", "owner explicitly approves",
                     "delete only the merged branch", "verify CI on the merge commit"):
            self.assertIn(rule, workflow)

    def test_agents_says_who_it_is_for_and_that_contributions_are_not_accepted(self):
        start = part(self.text(), "## 0. Start here", "\n## ")
        self.assertRegex(" ".join(start.split()), r"(?i)AI agents and (people|those) working on a fork")
        self.assertIn("(CONTRIBUTING.md)", start)

    def test_agents_keeps_no_second_list_of_settings_and_no_where_the_rest_lives(self):
        text = self.text()
        self.assertIn("(docs/reference.md#configuration)", text)
        self.assertNotRegex(text, r"(?m)^- `LP_[A-Z_]+`", "docs/reference.md is the one list of settings")
        self.assertNotIn("Where the rest lives", text, "section 0 is the map now")

    # The owner's rule: the owner works on this repository with Claude Code, Antigravity and ChatGPT, so
    # every instruction for an agent is in AGENTS.md or the .agents/ folder, which any tool can read. CLAUDE.md is the
    # one page for Claude Code only (it imports AGENTS.md); .claude/ keeps Claude Code's own configuration (its
    # settings and the push hook they start) and byte-for-byte copies of .agents/skills/ (tools/skills_sync.py), never
    # instructions of its own. AGENTS.md is the short map; detail is in .agents/.
    # .claude/agents/reviewer.md says which tools the reviewer has; its steps are in the review skill (TestAgentMethod).
    CLAUDE_CONFIG = {".claude/settings.json", ".claude/hooks/pre_push_gate.py", ".claude/agents/reviewer.md"} | {
        ".claude/skills/" + p.relative_to(ROOT / ".agents" / "skills").as_posix()
        for p in (ROOT / ".agents" / "skills").rglob("*") if p.is_file()}
    AGENTS_DIR = ROOT / ".agents"
    MAX_AGENTS_LINES = 110

    def test_claude_folder_holds_configuration_and_no_instructions(self):
        files, _ = repo_tree()
        claude = {f for f in files if f.startswith(".claude/") and "__pycache__" not in f}
        self.assertEqual(claude - self.CLAUDE_CONFIG, set(), "instructions go in .agents/; .claude/ takes copies of skills only")

    def test_agents_md_is_a_short_map_and_links_every_page_in_the_agents_folder(self):
        text = self.text()
        self.assertLessEqual(len(text.splitlines()), self.MAX_AGENTS_LINES, "AGENTS.md is the map; detail goes in .agents/")
        linked = {(ROOT / t.partition("#")[0]).resolve() for t in links_in(text)}
        pages = sorted(self.AGENTS_DIR.rglob("*.md"))
        self.assertTrue(pages, ".agents/ holds the detail")
        for page in pages:
            if page.name == "SKILL.md" or page.parent == self.AGENTS_DIR / "skills":
                continue
            self.assertIn(page.resolve(), linked, f"AGENTS.md does not link {page.relative_to(ROOT).as_posix()}")

    def test_every_skill_follows_the_agent_skills_specification(self):
        """agentskills.io's specification (github.com/agentskills/agentskills docs/specification.mdx at 83021e2): a
        skill is a folder with SKILL.md, whose frontmatter has `name` (1-64 characters of a-z, 0-9 and single hyphens,
        not at either end, equal to the folder's name) and `description` (1-1024 characters); keep SKILL.md under 500
        lines. Skills shared between tools live in .agents/skills/ (docs/client-implementation/adding-skills-support.mdx)."""
        skills = sorted((self.AGENTS_DIR / "skills").glob("*/SKILL.md"))
        self.assertIn(self.AGENTS_DIR / "skills" / "pre-push" / "SKILL.md", skills)
        for path in skills:
            text = path.read_text(encoding="utf-8")
            self.assertLess(len(text.splitlines()), 500, path)
            head = re.match(r"---\n(.*?)\n---\n", text, re.S)
            self.assertTrue(head, f"{path}: no frontmatter")
            fields = dict(re.findall(r"(?m)^([a-z-]+):\s*(.*)$", head.group(1)))
            name, description = fields.get("name", ""), fields.get("description", "")
            self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$", path)
            self.assertLessEqual(len(name), 64, path)
            self.assertEqual(name, path.parent.name, f"{path}: name must equal the folder's name")
            self.assertTrue(0 < len(description) <= 1024, f"{path}: description is 1-1024 characters")

    def test_claude_md_imports_agents_and_points_at_section_0_and_nothing_else(self):
        lines = [l for l in (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(lines[0], "@AGENTS.md")
        self.assertLessEqual(len(lines), 2)
        self.assertTrue(len(lines) == 1 or "section 0" in lines[1])

    def test_the_tests_readme_names_every_harness_and_check_and_the_test_that_runs_it(self):
        text = (HERE / "README.md").read_text(encoding="utf-8")
        self.assertIn("(../../AGENTS.md)", text, "tests/README.md says AGENTS.md is the entry point")
        self.assertIn("pre-push", text)
        scripts = sorted(p.name for p in HERE.rglob("*.js") if re.search(r"_(harness|check)\.js$", p.name))
        self.assertGreaterEqual(len(scripts), 17, "the scripts moved: this would check nothing")
        for script in scripts:
            self.assertIn(script, text, f"tests/README.md does not describe {script}")
        for runner in ("test_ui_server.py", "test_browser.py"):
            self.assertIn(runner, text)
        self.assertRegex(" ".join(text.split()), r"(?i)full test id")
        self.assertRegex(" ".join(text.split()), r"(?i)skipped when (Playwright|node)[^.]*absent|not installed")

    def test_the_coverage_prerequisite_is_written_once_in_the_tests_readme(self):
        install = "uv pip install --python .venv --require-hashes -r launchpad/requirements.txt"
        self.assertIn(install, (HERE / "README.md").read_text(encoding="utf-8"))
        for page in GUIDES:
            text = page.read_text(encoding="utf-8")
            if page != HERE / "README.md":
                self.assertNotIn(install, text, f"{page.relative_to(ROOT)} repeats the install line: link tests/README.md")
            self.assertNotIn("pip install -r launchpad/requirements.txt", text, f"{page.relative_to(ROOT)}: no hash check")
            self.assertNotIn("pip install coverage", text, f"{page.relative_to(ROOT)}: the line is -r requirements.txt")

    def test_pre_push_is_the_one_done_checklist(self):
        skill = (ROOT / ".agents" / "skills" / "pre-push" / "SKILL.md").read_text(encoding="utf-8")
        head = skill.split("---")[1]
        self.assertNotRegex(head, r"(?i)repeat", "the body runs no --repeat: AGENTS.md section 4 says only for a flaky test")
        self.assertIn("../../../AGENTS.md", skill, "the skill points back at the entry point")
        self.assertRegex(skill, r"\bnot run\b", "an unrun check is reported as 'not run', never as passed")
        for step in ("python launchpad/tests/run.py --quiet", "mac-intel", "linux-arm", "--cov --min 90", "git status",
                     "docs/dev/README.md", "CI"):
            self.assertIn(step, skill)
        # The owner's rule (AGENTS.md "Spend test time once"): one full run on the host OS; the personas and
        # coverage are each another full run and are left to CI unless the owner asks, so none is a command to type.
        self.assertIn("#spend-test-time-once-the-owners-rule)", skill)
        self.assertNotRegex(skill, r"(?m)^python launchpad/tests/run\.py (--as|--cov)", "personas and coverage are CI's")
        self.assertIn("### Spend test time once (the owner's rule)\n", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))



def read(name):
    """A page by the path it had before the move into launchpad/ (docs/reference.md) or from the repository root."""
    path = ROOT / name
    return (path if path.exists() else APP / name).read_text(encoding="utf-8")


def flat(text):
    return " ".join(text.split())


class TestAgentMethod(unittest.TestCase):
    """How an agent works here is one page, .agents/reference/method.md. An agent follows only what it meets, so the
    entry points must lead there (test_orient checks the start of a session), and the parts that a program can check are checked here, in test_orient.TestPackages
    and in test_harness.TestDeniedCommands."""
    METHOD = ROOT / ".agents" / "reference" / "method.md"

    def test_every_way_in_leads_to_the_method(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        workflow = part(agents, "## Feature workflow", "\n## ")
        self.assertIn("(.agents/reference/method.md)", part(agents, "## 0. Start here", "\n## "))
        self.assertIn("(.agents/reference/method.md", workflow)
        self.assertIn(".agents/reference/method.md", (ROOT / "docs" / "how-it-is-built.md").read_text(encoding="utf-8"))
        method = self.METHOD.read_text(encoding="utf-8")
        for text in (workflow, method):
            self.assertIn('"Go on"', text)
            self.assertRegex(" ".join(text.split()), r"clear request that breaks no decision is the approval")
        for heading in ("## Go on", "## When to stop", "## Four questions", "## Review", "## Parallel work"):
            self.assertIn(heading + "\n", method)

    def test_the_two_diagrams_show_the_decisions_of_the_owner(self):
        blocks = re.findall(r"(?ms)^```mermaid\n(.*?)^```", self.METHOD.read_text(encoding="utf-8"))
        self.assertEqual([b.split()[0] for b in blocks], ["flowchart", "sequenceDiagram"])
        for block in blocks:
            self.assertIn("accTitle:", block, "a screen reader needs the title")
            self.assertIn("accDescr:", block)
            drawn = "\n".join(l for l in block.splitlines() if not l.strip().startswith("acc"))
            for decision in ("Approve the spec", "Approve the merge"):      # a node, or an arrow from the owner
                self.assertRegex(drawn, rf"(?i)Owner(-->>Agent)?: {decision}")

    def test_the_reviewer_cannot_edit_and_follows_the_skill(self):
        text = (ROOT / ".claude" / "agents" / "reviewer.md").read_text(encoding="utf-8")
        _, head, body = text.split("---\n", 2)
        tools = re.search(r"(?m)^tools: (.*)$", head).group(1)
        self.assertEqual({t.strip() for t in tools.split(",")}, {"Read", "Grep", "Glob", "Bash"},
                         "no Edit, Write or Agent; without this line it would have every tool")
        self.assertIn(".agents/skills/review/SKILL.md", body)
        self.assertLess(len(body.split()), 60, "the steps are in the skill, for every tool")
        skill = (ROOT / ".agents" / "skills" / "review" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("docs/dev/decisions.md", skill)
        self.assertRegex(" ".join(skill.split()), r"(?i)changed or removed test")
        self.assertIn("review/SKILL.md", (ROOT / ".agents" / "skills" / "pre-push" / "SKILL.md").read_text(encoding="utf-8"))


class TestReadmeIsTheShortEntry(unittest.TestCase):
    """README.md is the one-page entry for a user. It says what the project is, how to start, and links the rest; the
    map of the code is AGENTS.md's, the commands and settings are docs/reference.md's."""

    def test_headings_are_plain_words_so_every_anchor_is_plain(self):
        """The owner's README may open a heading with one emoji (their hand edits, kept as they are). What must stay
        plain is the heading's words, and no page may link to a README anchor, whose slug an emoji makes fragile."""
        for line in read("README.md").splitlines():
            if line.startswith("#"):
                words = heading_words(line)
                self.assertTrue(words, f"a heading with no words: {line}")
                self.assertTrue(words.isascii(), f"a symbol inside the heading's words: {line}")
        for page in [ROOT / "AGENTS.md"] + USER_PAGES:
            self.assertNotRegex(page.read_text(encoding="utf-8"), r"\]\((?:\.\./)*README\.md#",
                                f"{page.name} links to an anchor of the README; link the page itself")

    def test_there_is_no_contents_line_github_shows_its_own_outline(self):
        self.assertNotRegex(read("README.md"), r"(?m)^#+\s*\S*\s*Contents\b")
        self.assertNotIn("](#", read("README.md").split("## Requirements", 1)[0], "no jump list above the first section")

    def test_the_license_section_separates_this_code_from_what_it_fetches_and_lists_each(self):
        """The owner's code is Apache-2.0; what the launchpad installs, downloads or starts has its own licence, which
        the user must check. The table must name every model the catalog offers and every engine, so adding one
        without its licence fails here (a catalog model, Qwen2.5-Coder-3B, turned out to be research-only)."""
        section = part(read("README.md"), "## License", "\n## ")
        self.assertTrue(section, "README.md has no License section")
        flat_section = flat(section)
        self.assertIn("](LICENSE)", section)
        self.assertRegex(flat_section, r"(?i)this project's own code")
        self.assertRegex(flat_section, r"(?i)you are responsible for checking")
        self.assertRegex(flat_section, r"(?i)not legal advice")
        self.assertRegex(section, r"(?m)^\| Component \|")
        for line in (APP / "utils" / "models.catalog").read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                repo = line.split("|")[1].strip()
                self.assertIn(f"https://huggingface.co/{repo})", section, f"the licence table does not link {repo}")
        for manifest in sorted((APP / "engines").glob("[!_]*/engine.json")):
            engine = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertIn(engine["licence"]["url"], section, f"the licence table does not link {engine['name']}'s licence")

    def test_two_badges_license_and_platforms(self):
        text = read("README.md")
        self.assertIn("license-Apache", text)
        self.assertIn("platform-Linux", text)
        self.assertNotIn("powered%20by", text, "stated in the first paragraph")
        self.assertNotIn("runtime%20dependencies", text, "stated in the first paragraph")

    def test_develop_links_the_map_and_the_ledger_and_has_one_test_command_and_no_folder_sketch(self):
        develop = md_section(read("README.md"), "Develop", "Contributions")
        self.assertIn("](AGENTS.md)", develop)
        self.assertIn("](docs/dev/backlog.md)", develop)
        self.assertIn("](launchpad/tests/README.md)", develop)
        self.assertEqual(len([l for l in develop.splitlines() if "python launchpad/tests/run.py" in l]), 1,
                         "one test command; the others are in tests/README.md")
        self.assertNotRegex(develop, r"(?m)^models/\s+your", "AGENTS.md holds the map of the folders")

    def test_the_limits_are_in_the_security_guide_not_in_a_dated_audit(self):
        text = read("README.md")
        self.assertNotIn("goals-audit", text)
        self.assertNotIn("security-audit", text)
        self.assertRegex(flat(part(text, "A model file is numbers", "\n## ")), r"docs/guides/security\.md")


def ui_and_utils_text():
    """Everything a user can read on a screen or in a message: the pages and the Python that words the messages."""
    files = sorted((APP / "ui").rglob("*.html")) + sorted((APP / "utils").glob("*.py"))
    return flat("\n".join(p.read_text(encoding="utf-8") for p in files))


class TestUserDocsSayWhatTheProgramDoes(unittest.TestCase):
    """Each claim below was wrong once (docs audit at 6421af3, A1-A5, A13, A15, A16) and is pinned to the code."""

    def chat_ports(self):
        sys.path.insert(0, str(APP / "utils"))
        try:
            import chat_server
        finally:
            sys.path.pop(0)
        return chat_server.DEFAULT_PORT, chat_server.DEFAULT_PORT + 1

    def test_the_address_for_other_programs_depends_on_how_the_model_was_started(self):
        """A chat started from the setup page is llama-server itself (its hidden key refuses everything else) and the
        guarded address is the next port up (setup_guard.GuardTopic.guard_tick: listen=port + 1); serve answers on PORT itself
        (guard_run: listen=args.port, strict=True). Every place that gives the address says both."""
        plain, guarded = self.chat_ports()
        places = {"README.md": part(read("README.md"), "\n## Use it from other programs\n", "\n## "),
                  "docs/guides/other-programs.md": part(read("docs/guides/other-programs.md"), "## The values", "\n## "),
                  "docs/reference.md (PORT)": next((l for l in read("docs/reference.md").splitlines()
                                                    if l.startswith("| `PORT`")), "")}
        for name, text in places.items():
            with self.subTest(file=name):
                text = flat(text)
                self.assertRegex(text, r"(?i)setup page", "which way the model was started")
                self.assertRegex(text, r"(?i)\bserve\b|`serve`")
                self.assertRegex(text, rf":{guarded}|next port up|port \+ 1|PORT \+ 1", "the guarded address of the setup page")
                self.assertRegex(text, r"(?i)guard", "who answers there")
        readme = flat(places["README.md"])
        self.assertIn(f"127.0.0.1:{guarded}/v1", readme)
        self.assertIn(f"127.0.0.1:{plain}/v1", readme)
        self.assertNotRegex(readme, rf"(?i)started with `serve` answers at `http://localhost:{plain}/v1` through the Guard",
                            "the old sentence sent a setup-page user to the port that answers 401")

    def test_the_reference_says_who_listens_on_port_and_has_one_default_style(self):
        row = flat(next(l for l in read("docs/reference.md").splitlines() if l.startswith("| `PORT`")))
        self.assertNotRegex(row, r"\| Port for `llama-server` \|$", "wrong for serve, where the Guard answers on PORT")
        self.assertIn("LP_GUARD=0", row)
        guard = flat(next(l for l in read("docs/reference.md").splitlines() if l.startswith("| `LP_GUARD` ")))
        self.assertRegex(guard, r"\| `1` \|", "the default is written as the value, like every other row")

    def test_troubleshooting_names_launchers_that_exist_and_quotes_what_the_program_prints(self):
        text = read("docs/reference.md")
        table = section(text, "\n## Troubleshooting\n", "\n## ")
        scripts = {p.stem for p in list((APP / "scripts").rglob("*.*")) + list(ROOT.glob("launchpad.*")) if p.suffix in (".sh", ".bat", ".command")}
        for name in re.findall(r"(?i)\brun `([\w-]+)`", text):
            self.assertIn(name, scripts, f"reference.md says to run `{name}`, which is no launcher in scripts/")
        for line in table.splitlines():
            cell = line.split("|")[1] if line.startswith("| **") else ""
            for quoted in re.findall(r'"([^"]{6,})"', cell):
                self.assertIn(quoted.lower(), ui_and_utils_text().lower(), f"troubleshooting quotes a message the program never prints: {quoted}")
        self.assertNotIn('"GPU not used"', table)
        self.assertIn("cannot use your graphics card", table)

    def test_new_models_asks_the_hub_only_on_refresh_now(self):
        """The radar was merged into New models (/barometer): one button asks Hugging Face, Refresh now. The radar's
        Sync now, and its fetch on first open, are gone from the README, the pages and the server."""
        bullet = flat(part(read("README.md"), "- **Discover**", "\n- **"))
        self.assertIn("**Refresh now**", bullet)
        self.assertRegex(bullet, r"(?i)only when you press")
        self.assertNotIn("Sync now", bullet)
        pages = flat("\n".join(p.read_text(encoding="utf-8") for p in (APP / "ui").rglob("*.html")))
        self.assertIn("Refresh now", pages)
        self.assertNotIn("Sync now", pages)
        self.assertNotIn("sync_radar", read("utils/ui_server.py"))

    def test_every_button_the_guides_name_is_on_a_page(self):
        pages = flat("\n".join(p.read_text(encoding="utf-8") for p in (APP / "ui").rglob("*.html")))
        for label in ("Install llama.cpp", "Install with Homebrew", "Get a build that uses it", "Install the CPU build instead",
                      "Get llama.cpp", "Update llama.cpp", "Start the Model", "Open the chat", "Translate", "Tasks", "Get this model", "Use this model",
                      "Home", "Discover", "My models", "Labs", "Settings", "Sync hardware", "All makers", "Stop download", "Resume download", "Retry download",
                      "Try again", "Refresh now", "Download & test", "Clear filters", "Check for an update", "Stop"):
            self.assertIn(label, pages, f"{label}: named in the guides, not on any page")

    def test_the_models_folder_page_starts_with_the_checked_way(self):
        text = flat(read("models/README.md"))
        lead = text[:text.index("curl")]
        self.assertRegex(lead, r"(?i)setup page")
        self.assertRegex(lead, r"SHA-256")
        self.assertNotRegex(text.split("curl", 1)[0], r"(?i)so download them yourself")

    def test_the_setup_page_reference_goes_back_to_the_documentation_home_like_every_page(self):
        first = read("docs/setup-page.md").split("\n## ", 1)[0]
        self.assertRegex(first, r"Back to the \[documentation home\]\(README\.md\)")

    def test_a_launcher_table_has_no_empty_cell(self):
        for name in ("README.md", "docs/getting-started.md", "docs/guides/serve.md"):
            for line in read(name).splitlines():
                if re.match(r"\| (Windows|macOS|Linux) \|", line):
                    cells = [c.strip() for c in line.strip().strip("|").split("|")]
                    self.assertTrue(all(cells), f"{name}: an empty cell in {line}")


class TestOneSourcePerFact(unittest.TestCase):
    """A fact said in four places drifts in four ways (PORT and LP_GUARD already had). Each fact below has one home;
    the other pages say a short sentence and link to it."""
    HOSTS = "security.md#which-hosts-the-launchpad-contacts"

    def pages(self):
        return [ROOT / "README.md"] + USER_PAGES

    def test_the_hosts_the_code_contacts_are_listed_once_and_linked_from_the_entry_pages(self):
        privacy = md_section(read("README.md"), "Privacy and safety")
        needs = part(read("docs/getting-started.md"), "\n## What you need\n", "\n## ")
        for name, text in (("README.md privacy", privacy), ("getting-started.md what you need", needs)):
            with self.subTest(where=name):
                self.assertIn(self.HOSTS, text)
                self.assertNotIn("ollama.com", text, "the list of hosts is the security guide's")
        intro = md_section(read("README.md"), "About")
        self.assertTrue(intro, "README.md has an About section")
        self.assertNotIn("ollama.com", intro, "the list of hosts is the security guide's, not the intro's")

    def test_the_environment_variables_are_a_table_only_in_the_reference(self):
        holders = [p.relative_to(ROOT).as_posix() for p in self.pages()
                   if any(l.startswith("| `EXTRA_ARGS`") or l.startswith("| `PORT`") for l in p.read_text(encoding="utf-8").splitlines())]
        self.assertEqual(holders, ["docs/reference.md"])
        serve = flat(read("docs/guides/serve.md"))
        self.assertIn("All settings: [reference](../reference.md#configuration)", serve)
        self.assertIn("PORT=9000 UI=translation", serve, "the guide keeps its example commands")

    def test_the_presets_are_a_table_only_in_the_setup_page_reference(self):
        holders = [p.relative_to(ROOT).as_posix() for p in self.pages() if "| *Short chats* |" in p.read_text(encoding="utf-8")]
        self.assertEqual(holders, ["docs/setup-page.md"])
        start = flat(read("docs/getting-started.md"))
        self.assertIn("setup-page.md#how-will-you-use-it-presets", start)

    def test_the_launcher_table_is_in_the_readme_and_getting_started_and_the_setup_page_links_it(self):
        page = read("docs/setup-page.md")
        self.assertNotRegex(page, r"(?m)^\| (Windows|macOS|Linux) \|")
        self.assertNotIn("launchpad.bat", page)
        self.assertIn("getting-started.md#1-open-the-setup-page", page)
        for name in ("README.md", "docs/getting-started.md"):
            self.assertIn("| macOS | `launchpad.command` |", read(name), name)


class TestDocsHomeAndMedia(unittest.TestCase):
    """The pages promise nothing that does not exist; the rules for making pictures are tool material and live beside
    the tool, the manifest stays where TestMediaManifest reads it."""

    def test_no_page_has_a_not_recorded_yet_banner(self):
        for page in PAGES:
            self.assertNotIn("Screenshots and video", page.read_text(encoding="utf-8"), page.relative_to(ROOT))

    def test_the_picture_rules_live_beside_the_capture_tool(self):
        self.assertFalse((MEDIA / "README.md").exists(), "moved to tools/docs-media/README.md")
        rules = APP / "tools" / "docs-media" / "README.md"
        self.assertTrue(rules.is_file())
        self.assertTrue((MEDIA / "manifest.json").is_file(), "the manifest stays where the tests and the tool read it")
        self.assertIn("(../../../docs/media/manifest.json)", rules.read_text(encoding="utf-8"))
        self.assertIn("(capture.py)", rules.read_text(encoding="utf-8"))
        self.assertIn("](../launchpad/tools/docs-media/README.md)", read("docs/README.md"))

    def test_the_picture_rules_are_checked_for_dead_links_like_the_pages(self):
        self.assertIn(APP / "tools" / "docs-media" / "README.md", PAGES)
        self.assertIn(ROOT / "models" / "README.md", PAGES)

    def test_pictures_and_videos_is_a_line_that_links_the_rules(self):
        text = part(read("docs/README.md"), "\n## Pictures and videos\n", "\n## ")
        self.assertLessEqual(len([l for l in text.splitlines() if l.strip() and not l.startswith("#")]), 2)
        self.assertIn("tools/docs-media/README.md", text)

    def test_for_contributors_points_at_the_ledger_the_rules_and_the_tests_not_at_dated_audits(self):
        text = part(read("docs/README.md"), "\n## For contributors\n", "\n### ")
        for target in ("dev/README.md", "../AGENTS.md", "../launchpad/tests/README.md"):
            self.assertIn(f"]({target})", text)
        self.assertNotIn("goals-audit", text)
        self.assertNotIn("security-audit", text)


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
        listed = {(MEDIA / c["file"]).resolve() for c in self.manifest["captures"]} | TestIllustrations.listed()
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


class TestIllustrations(unittest.TestCase):
    """A drawing (the README's banner) shows no program output, so it cannot have a capture run. It may be shown only
    from .github/assets/, only as SVG (a raster there could be a screenshot without provenance), and only when
    illustrations.json says what it shows and how it was made. A screenshot or video still goes through the manifest."""
    ASSETS = ROOT / ".github" / "assets"

    @classmethod
    def entries(cls):
        return json.loads((cls.ASSETS / "illustrations.json").read_text(encoding="utf-8"))["illustrations"]

    @classmethod
    def listed(cls):
        return {(cls.ASSETS / e["file"]).resolve() for e in cls.entries()}

    def test_every_illustration_is_listed_and_every_listed_one_exists(self):
        on_disk = {p.name for p in self.ASSETS.iterdir() if p.suffix.lower() in MEDIA_TYPES}
        listed = {e["file"] for e in self.entries()}
        self.assertEqual(sorted(on_disk - listed), [], "a picture in .github/assets/ that illustrations.json does not describe")
        self.assertEqual(sorted(listed - on_disk), [], "illustrations.json lists a file that is not there")

    def test_each_is_a_small_svg_that_says_what_it_shows_and_how_it_was_made(self):
        for e in self.entries():
            with self.subTest(file=e["file"]):
                self.assertEqual(Path(e["file"]).suffix.lower(), ".svg", "only drawings: a raster goes through docs/media")
                self.assertEqual(Path(e["file"]).name, e["file"], "a plain file name inside .github/assets/")
                self.assertGreater(len(str(e.get("shows") or "").split()), 5, "say what it shows")
                self.assertRegex(str(e.get("shows") or ""), r"(?i)shows no", "and that it is not a picture of the program")
                self.assertGreater(len(str(e.get("made") or "").split()), 3, "say how it was made")
                self.assertLessEqual((self.ASSETS / e["file"]).stat().st_size, capture.MAX_BYTES[".svg"])

    def test_an_illustration_loads_nothing_from_outside(self):
        """An <img> SVG cannot run scripts, but a reference to another host would still be a request from the reader."""
        for e in self.entries():
            text = (self.ASSETS / e["file"]).read_text(encoding="utf-8")
            self.assertNotIn("<script", text.lower(), e["file"])
            self.assertNotRegex(text, r"(?i)(href|src)\s*=\s*[\"']https?:|url\(\s*[\"']?https?:|@import", e["file"])


if __name__ == "__main__":
    unittest.main()
