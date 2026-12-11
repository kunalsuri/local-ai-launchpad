"""The documentation: links that resolve, and pictures and videos that are what they say they are.

Every screenshot, GIF, MP4 and terminal recording under docs/media/ must be listed in docs/media/manifest.json with
the run that made it: date, machine, the llama-server it used and the model. A capture made with the test suite's
fake llama-server is refused, because it shows replies and speeds no real model produced (AGENTS.md rule 3: never
show what did not happen). The checks on one entry live in tools/docs-media/capture.py, so the tool that writes the
manifest and this test agree on what a complete entry is.
"""
import ast
import json
import os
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
GUIDES = ([ROOT / "AGENTS.md", ROOT / "CLAUDE.md", HERE / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md",
           ROOT / "models" / "README.md"]
          + sorted((ROOT / "dev").glob("*.md")) + sorted((ROOT / ".claude" / "skills").rglob("*.md")))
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
    repository, and some are made at run time (bin/ by the llama.cpp installer, data/ by the radar)."""
    ignored = {".git"}
    for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.endswith("/") and not line.startswith(("#", "!")) and not re.search(r"[*?\[]", line):
            ignored.add(line.strip("/"))
    return ignored


def repo_tree():
    """(files, folders) of the checkout as posix paths relative to ROOT, found by walking, so it needs no git and gives
    the same answer in an exported copy. Folders from ignored_folders() and .claude/worktrees are not entered."""
    ignored = ignored_folders()
    files, folders = [], []
    for here, dirs, names in os.walk(ROOT):
        rel = Path(here).relative_to(ROOT)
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


def part(text, start, end):
    """Like section(), but "" when `start` is not there: the test then fails on what it expects in the section."""
    return section(text, start, end) if start in text else ""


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
        for source in sorted((ROOT / "utils").glob("*.py")):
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
        for name in ("README.md", "docs/guides/security.md", "docs/goals-audit.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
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

    def test_nothing_in_the_launchers_or_the_programs_says_only_the_guard_holds_the_key(self):
        """A program running as the same user can read the key file, and a build without --api-key-file has the key on
        llama-server's command line (docs/guides/security.md, "What a program running as you can do"), so no program
        message and no launcher comment may say the key is held by the guard alone."""
        files = (sorted((ROOT / "utils").glob("*.py")) + sorted((ROOT / "scripts").rglob("*.sh"))
                 + sorted((ROOT / "scripts").rglob("*.ps1")) + sorted((ROOT / "scripts").rglob("*.bat")))
        for path in files:
            with self.subTest(file=path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?i)only (it|the guard) (holds|knows)")

    def test_no_program_says_everything_sent_to_the_port_leaves_one_line_in_the_log(self):
        """guard.forward() logs only a POST that llama-server answers (dev/backlog.md B-11; docs/guides/security.md,
        "The log"): a GET, a refused request and an unanswered one leave no line. utils/guard_run.py once said
        "Everything a person or a program sends to PORT is ... left as one line in the guard log"."""
        for path in sorted((ROOT / "utils").glob("*.py")):
            with self.subTest(file=path.name):
                text = " ".join(path.read_text(encoding="utf-8").split())
                self.assertNotRegex(text, r"(?i)\beverything\b.{0,300}?\bone line in the (guard )?log")

    def test_package_json_names_the_python_the_app_needs(self):
        """The app needs Python term.MIN_PYTHON (3.14), not "Python 3" (AGENTS.md section 1)."""
        major, minor = re.search(r"(?m)^MIN_PYTHON = \((\d+), (\d+)\)", (ROOT / "utils" / "term.py").read_text(encoding="utf-8")).groups()
        description = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["description"]
        self.assertIn(f"Python {major}.{minor}", description)
        self.assertNotRegex(description, rf"Python {major}\b(?!\.)")

    def test_the_setup_pages_token_is_said_to_stop_web_pages_not_programs_on_this_computer(self):
        """GET /api/state has token=False and returns the token (utils/ui_server.py), so any program running as the
        user that can reach the page's port reads it and then uses every action of the page, including switching the
        Guard to log. The security guide, the setup page's doc and the README say so and do not present the token as a
        barrier against local programs."""
        source = " ".join((ROOT / "utils" / "ui_server.py").read_text(encoding="utf-8").split())
        self.assertEqual(re.search(r'\("GET", "/api/state"\): Route\(.*?token=(\w+)\)', source).group(1), "False",
                         "the fact the docs rest on")
        self.assertIn('"token": self.token', source, "the state answer carries the token")
        for action in ("/api/guard/mode", "/api/chat/start", "/api/chat/stop", "/api/models/delete", "/api/install"):
            self.assertEqual(re.search(rf'\("POST", "{action}"\): Route\(.*?token=(\w+)\)', source).group(1), "True", action)
        guide = " ".join((DOCS / "guides" / "security.md").read_text(encoding="utf-8").split())
        page = " ".join((DOCS / "setup-page.md").read_text(encoding="utf-8").split())
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        texts = {"security.md": part(guide, "**The setup page's token.**", "\n\n"),
                 "setup-page.md": part(page, "Everything that changes something", "## "),
                 "README.md": part(readme, "- **The setup page**", "- **Network access")}
        for name, text in texts.items():
            with self.subTest(file=name):
                self.assertIn("GET /api/state", text)
                self.assertRegex(text, r"(?i)other web pages")
                self.assertRegex(text, r"(?i)(not|no) (a )?(stop|barrier|protect)[^.]*(program|computer)|"
                                       r"(does not|do not|cannot) (stop|keep out)[^.]*(program|computer)")
        self.assertRegex(texts["security.md"], r"(?i)switch(ing)? the Guard to log")
        self.assertRegex(texts["security.md"], r"(?i)running as you")

    def test_serve_guide_says_the_guard_answers_on_port_and_llama_server_is_on_a_private_port(self):
        """serve.sh / serve.ps1 run utils/guard_run.py by default: PORT is the guard's address, llama-server is on a
        private port with the key kept by the launcher, and LP_GUARD=0 (or a network --host with LP_ALLOW_LAN=1) starts
        it directly on PORT. The lines serve prints are the ones guard_run.py and guard.py really print."""
        guide = " ".join((DOCS / "guides" / "serve.md").read_text(encoding="utf-8").split())
        run_py = (ROOT / "utils" / "guard_run.py").read_text(encoding="utf-8")
        guard_py = (ROOT / "utils" / "guard.py").read_text(encoding="utf-8")
        sh = (ROOT / "scripts" / "unix" / "serve.sh").read_text(encoding="utf-8")
        for printed in ("Guard on:", "llama-server runs on private port"):
            self.assertIn(printed, run_py)
        self.assertIn('"Guard mode: ', guard_py)
        self.assertIn('f"Guard {label}: {text}"', run_py)
        self.assertIn('"$ROOT_DIR/utils/guard_run.py" --port "$PORT"', sh)
        self.assertIn('LP_GUARD:-1', sh)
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
        """guard.py's proxy reviews (and so logs) a request only when it is a POST that llama-server answered
        (`if self.command == "POST": proxy.guard.review(`): a GET, an OPTIONS, a request refused for its Host, Origin
        or size, and one llama-server did not answer leave no line. The template alert comes after the start-up lines
        (Guard on, Guard mode, the private-port line), not right after the Guard mode line."""
        guard_py = " ".join((ROOT / "utils" / "guard.py").read_text(encoding="utf-8").split())
        self.assertRegex(guard_py, r'if self\.command == "POST": proxy\.guard\.review\(')
        guide = " ".join((DOCS / "guides" / "security.md").read_text(encoding="utf-8").split())
        text = part(guide, "## Models started from the terminal", "\n## ")
        self.assertNotRegex(text, r"Everything sent to `PORT`[^.]*one line in the log")
        self.assertRegex(text, r"(?i)every POST that llama-server answers[^.]*one line")
        self.assertRegex(text, r"(?i)GET[^.]*not checked and not logged")
        self.assertRegex(text, r"(?i)refused[^.]*not logged|not logged[^.]*refused")
        self.assertNotIn("right after the `Guard mode:` line", text)
        self.assertRegex(text, r"(?i)after the start-up lines")

    def test_goals_audit_lists_the_same_user_gap_for_the_proxy_key(self):
        text = (DOCS / "goals-audit.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^\| 3\.\d+ \| Medium \|[^\n]*(?i:running as you|same user)[^\n]*key")

    def test_goals_audit_lists_the_page_token_gap_and_dates_its_line_numbers(self):
        """GET /api/state hands the page token to any local program (owner decision: documented, not fixed), so the
        audit must list it like 3.11; and its file:line citations were taken on one commit and move with every edit,
        so the doc must say which commit they refer to instead of letting them pass for current."""
        text = (DOCS / "goals-audit.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^\| 3\.\d+ \|[^\n]*/api/state[^\n]*token")
        self.assertRegex(" ".join(text.split()), r"(?i)line numbers (refer|are) [^.]*b32982b")

    # Backticked names the repository does not hold, on purpose: files other programs read or the program writes.
    NOT_IN_THE_REPOSITORY = {
        "opencode.json": "the file the setup page writes for OpenCode, in the user's own project",
        "utils/_http.py": "a file of the huggingface_hub package, which dev/backlog.md B-22 cites",
        "release-publish.yml": "a workflow file of the llama.cpp repository (tests/README.md, fixtures)",
    }
    # (page, name) pairs that are known mistakes in a page this change does not own. Each is a wrong claim, not a
    # style choice: delete the pair when the page is fixed (the test also fails when a pair is no longer a mistake).
    KNOWN_WRONG_NAMES = {
        ("docs/security-audit.md", "ui.bat"),       # there is no ui launcher (to be deleted by the fold, dev/backlog B-24)
    }

    def test_every_file_and_folder_named_in_the_docs_exists(self):
        """A backticked name with a file extension (.py .js .json .html .sh .bat .ps1 .command .yml .catalog .md) or a
        trailing slash must be in the repository. A name with a slash is a path from the repository root, so
        `utils/wrong_dir/x.py` fails; a bare name may be in any folder (`serve.sh`). It once checked only *.py by bare
        name, and missed `ui.bat`, a launcher that does not exist."""
        files, folders = repo_tree()
        ignored = ignored_folders()
        by_name = {Path(f).name for f in files}
        folder_names = {Path(f).name for f in folders}
        token = re.compile(r"`([\w.][\w./-]*(?:\.(?:py|js|json|html|sh|bat|ps1|command|yml|catalog|md)|/))(?=[\s`:,)])")
        markdown = [f for f in files if f.endswith(".md")]
        problems, used = [], set()
        for rel in markdown:
            text = re.sub(r"(?ms)^```.*?^```", "", (ROOT / rel).read_text(encoding="utf-8"))
            for name in sorted(set(token.findall(text))):
                bare = name.rstrip("/")
                if name in self.NOT_IN_THE_REPOSITORY or "..." in name or bare.split("/")[0] in ignored:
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

    # Pages that still cite file:line, to be deleted by the fold (dev/backlog B-24). Empty once they are gone.
    HISTORY_WITH_LINE_NUMBERS = {"docs/goals-audit.md", "docs/security-audit.md"}

    def test_no_page_outside_dev_cites_a_line_number(self):
        """A `file.py:123` citation rots with the next edit (it did, within one change: docs/goals-audit.md). Name a
        function or a heading instead. dev/ has its own check (TestDevLedger) for its Where column."""
        files, _ = repo_tree()
        cite = re.compile(r"[\w/-]+\.(?:py|js|json|html|css|md|sh|ps1|bat|yml):\d+")
        problems, seen = [], set()
        for rel in (f for f in files if f.endswith(".md") and not f.startswith("dev/")):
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


class TestDevLedger(unittest.TestCase):
    """dev/ is the project's memory between sessions: what was found, what is open, what the owner decided and must
    not be undone. It only works if it stays small, parseable and true, so the format is checked (AGENTS.md rule 16).
    A row names a place by path plus a function or heading, never by line number: line numbers rotted in
    docs/goals-audit.md within one change."""
    DEV = ROOT / "dev"
    STATUSES = {"open", "doing", "done", "wontfix"}
    PATH_LIKE = re.compile(r"/|\.(py|js|md|sh|ps1|html|json|css|yml|catalog|command)$")

    @classmethod
    def rows(cls):
        text = (cls.DEV / "backlog.md").read_text(encoding="utf-8")
        return [[c.strip() for c in line.strip().strip("|").split("|")]
                for line in text.splitlines() if re.match(r"\|\s*B-\d+\s*\|", line)]

    def test_the_three_files_exist(self):
        for name in ("README.md", "backlog.md", "decisions.md"):
            self.assertTrue((self.DEV / name).is_file(), f"dev/{name} is missing")

    def test_backlog_rows_have_the_six_columns_a_valid_status_and_a_unique_id(self):
        rows = self.rows()
        self.assertGreaterEqual(len(rows), 10, "the ledger was seeded with the audit findings; it must not be emptied")
        ids = [r[0] for r in rows]
        self.assertEqual(len(ids), len(set(ids)), "duplicate backlog IDs")
        for r in rows:
            self.assertEqual(len(r), 6, f"{r[0]}: needs ID | Status | What | Where | Found by | Ref")
            self.assertIn(r[1], self.STATUSES, f"{r[0]}: status must be one of {sorted(self.STATUSES)}")
            self.assertTrue(r[2] and r[3] and r[4], f"{r[0]}: What, Where and Found by may not be empty")
            if r[1] in ("done", "wontfix"):
                self.assertTrue(r[5], f"{r[0]}: a {r[1]} row names the commit, PR or decision (Ref)")

    def test_where_names_real_paths_and_no_line_numbers(self):
        for r in self.rows():
            self.assertNotRegex(r[3], r"\.\w+:\d+|:\d+(-\d+)?\b", f"{r[0]}: name a function or heading, not a line number")
            for token in re.findall(r"`([^`]+)`", r[3]):
                if self.PATH_LIKE.search(token) and " " not in token and "*" not in token:
                    self.assertTrue((ROOT / token).exists(), f"{r[0]}: `{token}` is not a path in this repository")

    def test_decisions_have_a_status_a_date_and_unique_ids_and_backlog_refs_resolve(self):
        text = (self.DEV / "decisions.md").read_text(encoding="utf-8")
        heads = re.findall(r"(?m)^## (D-\d+): \S", text)
        self.assertGreaterEqual(len(heads), 4, "the owner's decisions from the UX-simulation fix series are recorded")
        self.assertEqual(len(heads), len(set(heads)), "duplicate decision IDs")
        for block in re.split(r"(?m)^## ", text)[1:]:
            name = block.split(":", 1)[0]
            self.assertRegex(block, r"(?m)^Status: (accepted|superseded)\b", f"{name}: Status: accepted|superseded")
            self.assertRegex(block, r"(?m)^Decided: \d{4}-\d{2}-\d{2}\b", f"{name}: Decided: YYYY-MM-DD")
            self.assertRegex(block, r"(?m)^Why: \S", f"{name}: Why: the reason, so nobody re-opens it unknowingly")
        for r in self.rows():
            for ref in re.findall(r"\bD-\d+\b", r[5]):
                self.assertIn(ref, heads, f"{r[0]} cites {ref}, which decisions.md does not define")

    def test_agents_md_makes_the_ledger_a_rule_and_the_readme_says_how(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertRegex(agents, r"(?m)^16\. \*\*[^\n]*\*\*[^\n]*dev/backlog\.md")
        self.assertIn("dev/decisions.md", agents)
        readme = (self.DEV / "README.md").read_text(encoding="utf-8")
        self.assertLess(len(readme.splitlines()), 30, "dev/README.md is a page, not a manual")
        for word in ("backlog.md", "decisions.md", "Status"):
            self.assertIn(word, readme)
        self.assertIn("(../AGENTS.md)", readme, "dev/README.md says AGENTS.md is the entry point")
        self.assertRegex(readme, r"(?i)rule 16", "the rules live in AGENTS.md rule 16, not in a second copy here")
        self.assertRegex(" ".join(readme.split()), r"(?i)never reused", "an ID is never reused")
        self.assertNotRegex(readme, r"(?m)^\d\. \*\*", "dev/README.md holds no numbered copy of rule 16")


class TestAgentGuide(unittest.TestCase):
    """AGENTS.md is the one entry point for an agent in a new session: a map that must stay true. Without a check the
    layout tree and the "if you change X, update Y" table drift from the files, and the agent that trusts them loops."""
    AGENTS = ROOT / "AGENTS.md"
    # Pages the fold will delete (dev/backlog B-24); AGENTS.md must not name them, so the tree test skips them.
    FOLDED_DOCS = {"docs/goals-audit.md", "docs/security-audit.md"}
    START_HERE_LINKS = ("README.md", "docs/README.md", "docs/reference.md", "docs/guides/security.md",
                        "docs/guides/serve.md", "tests/README.md", ".claude/skills/pre-push/SKILL.md", "dev/backlog.md",
                        "dev/decisions.md")

    def text(self):
        return self.AGENTS.read_text(encoding="utf-8")

    def tree(self):
        """[(path from the repository root, is_folder, comment)] of the fenced tree in "2. Repository Layout". A line's
        depth is the number of 4-character groups before its branch (`├── ` or `└── `); one line may name several
        files ("LICENSE, NOTICE"); a name with a slash (".github/workflows/ci.yml") is a path from its parent."""
        block = section(self.text(), "## 2. Repository Layout", "\n## ")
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

    def test_every_top_level_folder_and_module_page_and_doc_is_in_the_layout_tree(self):
        named = {path for path, _, _ in self.tree()}
        files, folders = repo_tree()
        wanted = {f.split("/")[0] for f in folders}
        wanted |= {f for f in files if re.fullmatch(r"utils/[^/]+\.(py|json)", f)}
        wanted |= {f for f in files if re.fullmatch(r"ui/[^/]+/index\.html", f)}
        wanted |= {f for f in files if re.fullmatch(r"tests/[^/]+\.js", f)}
        wanted |= {f for f in files if re.fullmatch(r"docs/.+\.md", f)} - self.FOLDED_DOCS
        missing = sorted(w for w in wanted if not any(n == w or n.startswith(w + "/") for n in named))
        self.assertFalse(missing, "AGENTS.md section 2 does not list: " + ", ".join(missing))

    def test_agents_is_in_the_link_check_and_its_start_here_links_every_entry_page(self):
        self.assertIn(self.AGENTS, GUIDES, "TestLinks must scan AGENTS.md")
        start = part(self.text(), "## 0. Start here", "\n## ")
        self.assertTrue(start, "AGENTS.md has no '## 0. Start here' section")
        self.assertLessEqual(len(start.splitlines()), 40, "section 0 is a map, not a manual")
        linked = {(ROOT / target.partition("#")[0]).resolve() for target in links_in(start)}
        for want in self.START_HERE_LINKS:
            self.assertIn((ROOT / want).resolve(), linked, f"AGENTS.md section 0 does not link {want}")

    def test_agents_says_who_it_is_for_and_that_contributions_are_not_accepted(self):
        start = part(self.text(), "## 0. Start here", "\n## ")
        self.assertRegex(" ".join(start.split()), r"(?i)AI agents and (people|those) working on a fork")
        self.assertIn("(CONTRIBUTING.md)", start)

    def test_agents_keeps_no_second_list_of_settings_and_no_where_the_rest_lives(self):
        text = self.text()
        self.assertIn("(docs/reference.md#configuration)", text)
        self.assertNotRegex(text, r"(?m)^- `LP_[A-Z_]+`", "docs/reference.md is the one list of settings")
        self.assertNotIn("Where the rest lives", text, "section 0 is the map now")

    def test_claude_md_imports_agents_and_points_at_section_0_and_nothing_else(self):
        lines = [l for l in (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(lines[0], "@AGENTS.md")
        self.assertLessEqual(len(lines), 2)
        self.assertTrue(len(lines) == 1 or "section 0" in lines[1])

    def test_the_tests_readme_names_every_harness_and_check_and_the_test_that_runs_it(self):
        text = (HERE / "README.md").read_text(encoding="utf-8")
        self.assertIn("(../AGENTS.md)", text, "tests/README.md says AGENTS.md is the entry point")
        self.assertIn("pre-push", text)
        for script in sorted(p.name for p in HERE.glob("*.js") if re.search(r"_(harness|check)\.js$", p.name)):
            self.assertIn(script, text, f"tests/README.md does not describe {script}")
        for runner in ("test_ui_server.py", "test_browser.py"):
            self.assertIn(runner, text)
        self.assertRegex(" ".join(text.split()), r"(?i)full test id")
        self.assertRegex(" ".join(text.split()), r"(?i)skipped when (Playwright|node)[^.]*absent|not installed")

    def test_the_coverage_prerequisite_is_written_once_in_the_tests_readme(self):
        install = "pip install -r requirements.txt"
        self.assertIn(install, (HERE / "README.md").read_text(encoding="utf-8"))
        for page in GUIDES:
            text = page.read_text(encoding="utf-8")
            if page != HERE / "README.md":
                self.assertNotIn(install, text, f"{page.relative_to(ROOT)} repeats the install line: link tests/README.md")
            self.assertNotIn("pip install coverage", text, f"{page.relative_to(ROOT)}: the line is -r requirements.txt")

    def test_pre_push_is_the_one_done_checklist(self):
        skill = (ROOT / ".claude" / "skills" / "pre-push" / "SKILL.md").read_text(encoding="utf-8")
        head = skill.split("---")[1]
        self.assertNotRegex(head, r"(?i)repeat", "the body runs no --repeat: AGENTS.md section 4 says only for a flaky test")
        self.assertIn("../../../AGENTS.md", skill, "the skill points back at the entry point")
        self.assertRegex(skill, r"\bnot run\b", "an unrun check is reported as 'not run', never as passed")
        for step in ("--as mac-intel", "--as linux-arm", "--cov --min 85", "git status", "dev/backlog.md", "CI"):
            self.assertIn(step, skill)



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
