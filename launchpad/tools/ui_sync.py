#!/usr/bin/env python3
"""Copy the shared UI source into each page. A developer tool: standard library only, no build step at runtime.

Every page in ui/ is one self-contained file (AGENTS.md: no build, no CDN, and no static-file route: the setup, barometer,
guard, OCR, Speech and Blind Test pages are served by utils/ui_server.py, the tasks, translation and decisions pages by llama-server from their own
folder). So the CSS, the helper JavaScript and the page header that all nine pages
share cannot be a served file. Instead they live once, in ui/_shared/ (never served), and this tool copies them into every page between markers:

    /* LP-SHARED:design BEGIN */ ... /* LP-SHARED:design END */      ui/designs/*/tokens.css, then ui/_shared/design.css      inside <style>
    // LP-SHARED:core BEGIN ... // LP-SHARED:core END                 ui/_shared/core.js         inside <script>
    // LP-SHARED:history BEGIN ... // LP-SHARED:history END           ui/_shared/history.js      tasks + translation only
    <!-- LP-SHARED:header BEGIN --> ... <!-- LP-SHARED:header END --> ui/_shared/header-*.html   inside <body>

Setup has additional // LP-SETUP:<feature> BEGIN and END blocks copied from ui/setup/src/<feature>.js.
Edit those sources, ui/_shared/ for the common blocks, or ui/designs/<name>/tokens.css for the values of one design.
From launchpad/, run:

    python tools/ui_sync.py            # rewrite every page
    python tools/ui_sync.py --check    # change nothing; exit 1 if a page differs from the masters (CI and tests use this)

tests/test_harness.py fails when a page has drifted from the masters or lacks a marker.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
SHARED = UI / "_shared"
DESIGNS = UI / "designs"                # one folder per design, each with a tokens.css
DEFAULT_DESIGN = "console"              # no data-design on the page means this one

# name -> (opening line, closing line). The text between them is replaced by the master.
MARKERS = {
    "design": ("/* LP-SHARED:design BEGIN */", "/* LP-SHARED:design END */"),
    "core": ("// LP-SHARED:core BEGIN", "// LP-SHARED:core END"),
    "history": ("// LP-SHARED:history BEGIN", "// LP-SHARED:history END"),
    "header": ("<!-- LP-SHARED:header BEGIN -->", "<!-- LP-SHARED:header END -->"),
}
MASTERS = {"design": "design.css", "core": "core.js", "history": "history.js"}

# Setup's feature modules are authored separately for the build and copied into the
# served setup page. Keep them out of the shared UI masters.
SETUP = UI / "setup" / "src"
SETUP_FEATURES = ("home", "recommendations", "operations", "tools", "library")
MARKERS.update({name: (f"// LP-SETUP:{name} BEGIN", f"// LP-SETUP:{name} END") for name in SETUP_FEATURES})

# page folder -> the shared blocks it carries. "header" is header-app.html (the six pages the setup server serves,
# with links to each other) or header-solo.html (the pages the guarded address serves: navigation enabled by the proxy only when setup is running).
PAGES = {
    "setup": ("design", "core", "header:app", *SETUP_FEATURES),
    "barometer": ("design", "core", "header:app"),
    "guard": ("design", "core", "header:app"),
    "tasks": ("design", "core", "history", "header:solo"),
    "translation": ("design", "core", "history", "header:solo"),
    "decisions": ("design", "core", "header:solo"),     # served on the guarded address like tasks and translation; no history: nothing is kept
    "ocr": ("design", "core", "header:app"),             # served by the setup server; it starts and stops the OCR engine and relays files to it
    "speech": ("design", "core", "header:app"),          # served by the setup server; it starts and stops the speech engines and relays the microphone audio to them
    "blind-test": ("design", "core", "header:app"),      # served by the setup server; two models answer, the user votes blind
    "designs": ("design", "core", "header:solo"),        # the component sheet (preview.html): opened from disk, served by nothing
}


def page_path(page: str) -> Path:
    """The file of one page. "designs" is the component sheet, which nothing serves: a person opens it from disk."""
    return UI / page / ("preview.html" if page == "designs" else "index.html")


def read_design(path: Path) -> "tuple[str, str]":
    """(the light and shared values, the dark values) of one token file. It has exactly two blocks, `:root` and
    `:root[data-theme="dark"]`, so a person writes each value once."""
    text = re.sub(r"(?s)/\*.*?\*/\n?", "", path.read_text(encoding="utf-8")).strip()
    m = re.fullmatch(r'(?s):root \{\n?(.*?)\n?\}\s*:root\[data-theme="dark"\] \{\n?(.*?)\n?\}', text)
    if not m or "{" in m.group(1) + m.group(2):
        raise ValueError(f"{path}: needs a `:root {{...}}` block, then a `:root[data-theme=\"dark\"] {{...}}` block, and no more")
    return m.group(1), m.group(2)


def designs_css() -> str:
    """Every design as CSS: the default first, then the others, which win because their selector names the design."""
    out = []
    for path in sorted(DESIGNS.glob("*/tokens.css"), key=lambda p: (p.parent.name != DEFAULT_DESIGN, p.parent.name)):
        name = path.parent.name
        light, dark = read_design(path)
        root = ":root" if name == DEFAULT_DESIGN else f':root[data-design="{name}"]'
        out.append(f"/* Design: {name} (ui/designs/{name}/tokens.css) */\n"
                   f"{root} {{\n  color-scheme: light;\n{light}\n}}\n"
                   f'@media (prefers-color-scheme: dark) {{\n{root}:not([data-theme="light"]) {{\n  color-scheme: dark;\n{dark}\n}}\n}}\n'
                   f'{root}[data-theme="dark"] {{\n  color-scheme: dark;\n{dark}\n}}\n')
    return "".join(out)


def master_text(page: str, block: str) -> str:
    """The text a page must carry for one block (no trailing newline)."""
    if block in SETUP_FEATURES:
        return (SETUP / f"{block}.js").read_text(encoding="utf-8").rstrip("\n")
    if block.startswith("header"):
        text = (SHARED / f"header-{block.split(':')[1]}.html").read_text(encoding="utf-8")
        if block == "header:solo":
            # Keep CLI sessions standalone. The setup server passes its own port to the guard at launch.
            app = (SHARED / "header-app.html").read_text(encoding="utf-8")
            nav = app[app.index("<nav "):app.index("</nav>") + len("</nav>")]
            text = text.replace("<!--LP-NAV-->", f"<!--LP-NAV {nav} LP-NAV-->")
        current_page = "labs" if page in {"ocr", "speech", "blind-test"} else page
        lines = []
        for line in text.rstrip("\n").split("\n"):
            if f'data-page="{current_page}"' in line:               # the page's own link says where you are
                line = line.replace('class="nav"', 'class="nav" aria-current="page"', 1)
            lines.append(line)
        return "\n".join(lines)
    text = (SHARED / MASTERS[block]).read_text(encoding="utf-8").rstrip("\n")
    return designs_css() + text if block == "design" else text


def find_block(text: str, block: str):
    """(start, end) of the text between the two marker lines, or None when a marker is missing or out of order."""
    begin, end = MARKERS[block.split(":")[0]]
    a = text.find(begin)
    if a < 0:
        return None
    start = text.find("\n", a) + 1
    b = text.find(end, start)
    if b < 0 or text.count(begin) != 1 or text.count(end) != 1:
        return None
    return start, text.rfind("\n", start - 1, b) + 1             # up to the start of the END marker's line


def sync_text(page: str, text: str) -> "tuple[str, list]":
    """The page text with every shared block replaced by its master, and the problems found (a missing marker)."""
    problems = []
    for block in PAGES[page]:
        found = find_block(text, block)
        if found is None:
            problems.append(f"ui/{page}/{page_path(page).name} has no (or a broken) {MARKERS[block.split(':')[0]][0]} ... END marker pair")
            continue
        start, end = found
        try:
            source = master_text(page, block)
        except FileNotFoundError as e:
            problems.append(f"Missing UI source: {e.filename}")
            continue
        text = text[:start] + source + "\n" + text[end:]
    return text, problems


def drift() -> list:
    """What differs between the pages and the masters: [] when every page is in sync."""
    out = []
    for page in PAGES:
        path = page_path(page)
        text = path.read_text(encoding="utf-8")
        new, problems = sync_text(page, text)
        out += problems
        if not problems and new != text:
            out.append(f"ui/{page}/{page_path(page).name} differs from its sources: run python tools/ui_sync.py")
    return out


def main(argv: list) -> int:
    check = "--check" in argv
    problems = []
    for page in PAGES:
        path = page_path(page)
        text = path.read_text(encoding="utf-8")
        new, bad = sync_text(page, text)
        problems += bad
        if not bad and new != text:
            if check:
                problems.append(f"ui/{page}/{page_path(page).name} differs from its sources: run python tools/ui_sync.py")
            else:
                path.write_text(new, encoding="utf-8", newline="\n")
                print(f"updated ui/{page}/{path.name}")
    for p in problems:
        print(p, file=sys.stderr)
    if not problems and not check:
        print("every page is in sync with its sources")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
