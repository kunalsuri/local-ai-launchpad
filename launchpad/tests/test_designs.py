"""The designs the pages can wear (ui/designs/<name>/tokens.css) and the switch between them (ui/_shared/core.js).

A design is a set of values; the components in ui/_shared/design.css use only the names. These tests keep that border:
every design defines every name, in light and in dark, with readable colours, and its DESIGN.md says the same values.
They also hold the border between the pages and the server: a page calls only addresses the server has.
The switch itself runs in test_ui_server.TestPageScript.test_the_design_and_theme_switch_scenarios.
"""
import importlib.util
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = ROOT.parent
UI = ROOT / "ui"
DESIGNS = UI / "designs"
sys.path.insert(0, str(ROOT / "utils"))

COLOURS = {"bg", "surface", "surface-2", "surface-3", "border", "border-strong", "text", "text-2", "text-3", "accent",
           "accent-hover", "accent-soft", "accent-text", "on-accent", "good", "good-soft", "warn", "warn-soft", "bad",
           "bad-soft", "shadow-1", "shadow-2", "ring"}


def sync_tool():
    spec = importlib.util.spec_from_file_location("ui_sync", ROOT / "tools" / "ui_sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tokens(name: str) -> dict:
    """{"light": {token: value}, "dark": {...}} of one design, read from its token file."""
    light, dark = sync_tool().read_design(DESIGNS / name / "tokens.css")
    pairs = lambda text: {k: " ".join(v.split()) for k, v in re.findall(r"--([\w-]+):\s*([^;]+);", text)}
    return {"light": pairs(light), "dark": pairs(dark)}


def names() -> list:
    return sorted(p.parent.name for p in DESIGNS.glob("*/tokens.css"))


def ratio(a: str, b: str) -> float:
    """The WCAG contrast ratio of two #rrggbb colours."""
    def luminance(value):
        out = []
        for i in (1, 3, 5):
            c = int(value[i:i + 2], 16) / 255
            out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class TestTokens(unittest.TestCase):
    def test_there_are_two_designs_and_the_first_is_the_default(self):
        self.assertEqual(names(), ["console", "studio"])
        self.assertEqual(sync_tool().DEFAULT_DESIGN, "console")

    def test_every_design_defines_every_token_in_light_and_every_colour_in_dark(self):
        """A token missing in one design would silently keep the default design's value."""
        want = set(tokens("console")["light"])
        self.assertLessEqual(COLOURS, want)
        for name in names():
            with self.subTest(design=name):
                found = tokens(name)
                self.assertEqual(set(found["light"]), want)
                self.assertEqual(set(found["dark"]), COLOURS, "dark changes the colours and nothing else")

    def test_every_token_the_pages_use_is_defined_and_every_defined_one_is_used(self):
        """A component names a token; a misspelled one is dropped by the browser without a word."""
        pages = "\n".join(p.read_text(encoding="utf-8") for p in UI.glob("*/index.html"))
        used = set(re.findall(r"var\(--([\w-]+)", pages))
        local = set(re.findall(r"--([\w-]+):", re.sub(r"(?s)/\* LP-SHARED:design BEGIN \*/.*?/\* LP-SHARED:design END \*/", "", pages)))
        defined = set(tokens("console")["light"])
        self.assertEqual(sorted(used - defined - local), [], "used, never defined")
        self.assertEqual(sorted(defined - used), [], "defined, never used")

    def test_the_components_hold_no_raw_colour_and_name_no_design(self):
        css = re.sub(r"(?s)/\*.*?\*/", "", (UI / "_shared" / "design.css").read_text(encoding="utf-8"))
        css = re.sub(r'url\("data:[^"]*"\)', "", css)                 # the select's arrow: a picture cannot read a token
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgba?\([^)]*\)", css), [], "a colour belongs in a token file")
        for name in names():
            self.assertNotIn(f'"{name}"', css, "a component must not know which design is on")

    def test_a_third_design_is_one_folder(self):
        """The join reads the folders, so a new design needs no change in a component."""
        tool = sync_tool()
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(DESIGNS, Path(tmp) / "designs")
            extra = Path(tmp) / "designs" / "third"
            extra.mkdir()
            (extra / "tokens.css").write_text(":root {\n  --bg: #123456;\n}\n:root[data-theme=\"dark\"] {\n  --bg: #654321;\n}\n", encoding="utf-8")
            tool.DESIGNS = Path(tmp) / "designs"
            css = tool.designs_css()
        self.assertIn(':root[data-design="third"] {\n  color-scheme: light;\n  --bg: #123456;', css)
        self.assertIn(':root[data-design="third"][data-theme="dark"] {\n  color-scheme: dark;\n  --bg: #654321;', css)
        self.assertIn(':root[data-design="third"]:not([data-theme="light"]) {\n  color-scheme: dark;\n  --bg: #654321;', css)
        self.assertLess(css.index(":root {"), css.index('data-design="studio"'), "the default comes first, the others override it")

    def test_a_token_file_without_its_two_blocks_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "tokens.css"
            bad.write_text(":root { --bg: #123456; }\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "dark"):
                sync_tool().read_design(bad)


class TestContrast(unittest.TestCase):
    """WCAG AA: 4.5:1 for text, 3:1 for the edge of a control that carries meaning."""

    def test_text_accent_and_status_colours_are_readable_in_every_design_and_theme(self):
        surfaces = ("bg", "surface", "surface-2", "surface-3")
        pairs = [(fg, bg) for fg in ("text", "text-2", "text-3", "good", "warn", "bad") for bg in surfaces]
        pairs += [(tone, f"{tone}-soft") for tone in ("good", "warn", "bad")]
        pairs += [("on-accent", "accent"), ("on-accent", "accent-hover"), ("accent-text", "accent-soft"), ("on-accent", "bad")]
        pairs += [("accent-text", bg) for bg in surfaces]
        pairs += [("bg", "text")]                                     # a chosen chip is the text colour, its words the background's
        pairs += [("text", f"{tone}-soft") for tone in ("good", "warn", "bad")]
        for name in names():
            for theme, values in tokens(name).items():
                for fg, bg in pairs:
                    with self.subTest(design=name, theme=theme, pair=f"{fg} on {bg}"):
                        self.assertGreaterEqual(round(ratio(values[fg], values[bg]), 2), 4.5)

    def test_the_focus_ring_shows_on_every_surface(self):
        for name in names():
            for theme, values in tokens(name).items():
                for bg in ("bg", "surface", "surface-2"):
                    with self.subTest(design=name, theme=theme, bg=bg):
                        self.assertGreaterEqual(ratio(values["accent"], values[bg]), 3)


class TestDesignFiles(unittest.TestCase):
    """DESIGN.md is what a coding agent reads before it makes a page: front matter with tokens, then fixed sections (the
    format of google-labs-code/design.md, as used in VoltAgent/awesome-design-md). The token files win; these must agree."""

    FILES = {"console": REPO / "DESIGN.md", "studio": DESIGNS / "studio" / "DESIGN.md"}
    SECTIONS = ["Overview", "Colors", "Typography", "Layout", "Elevation & Depth", "Shapes", "Components", "Do's and Don'ts"]

    @staticmethod
    def front(path):
        m = re.match(r"(?s)\A---\n(.*?)\n---\n(.*)\Z", path.read_text(encoding="utf-8"))
        return (m.group(1), m.group(2)) if m else ("", "")

    def test_every_design_has_one_and_it_opens_in_the_standard_order(self):
        self.assertEqual(sorted(self.FILES), names())
        for name, path in self.FILES.items():
            with self.subTest(design=name):
                self.assertTrue(path.is_file(), f"write {path.relative_to(REPO)}")
                front, body = self.front(path)
                self.assertRegex(front, r"(?m)^name: \S")
                self.assertRegex(front, r"(?m)^description: \S")
                found = [h for h in re.findall(r"(?m)^## (.+)$", body) if h in self.SECTIONS]
                self.assertEqual(found, self.SECTIONS)

    def test_the_colours_and_corners_are_the_token_files(self):
        for name, path in self.FILES.items():
            front, _ = self.front(path)
            light = tokens(name)["light"]
            dark = tokens(name)["dark"]
            colours = dict(re.findall(r'(?m)^  ([\w-]+): "(#[0-9a-fA-F]{6})"$', front))
            for token in sorted(COLOURS - {"shadow-1", "shadow-2", "ring"}):
                key = "primary" if token == "accent" else "on-primary" if token == "on-accent" else token
                with self.subTest(design=name, token=token):
                    self.assertEqual(colours.get(key), light[token])
                    self.assertEqual(colours.get(f"dark-{key}"), dark[token])
            corners = dict(re.findall(r"(?m)^  (r[\w-]*): (\d+px)$", front))
            for token in ("r-sm", "r", "r-lg", "r-2xl", "r-3xl", "r-full"):
                with self.subTest(design=name, token=token):
                    self.assertEqual(corners.get(token), light[token])

    def test_the_type_spacing_and_heights_are_the_token_files(self):
        plain = lambda text: " ".join(text.replace('"', "").replace("'", "").split())
        for name, path in self.FILES.items():
            front, _ = self.front(path)
            light = tokens(name)["light"]
            value = lambda token: light[light[token][6:-1]] if light[token].startswith("var(--") else light[token]
            part = lambda key: re.search(rf"(?ms)^{key}:\n(.*?)(?=^\S|\Z)", front).group(1)
            kinds = dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  \S|\Z)", part("typography")))
            for role, size, font in (("display", "fs-display", "font-heading"), ("heading", "fs-heading", "font-heading"),
                                     ("title", "fs-title", "font"), ("body", "fs-body", "font"), ("ui", "fs-sm", "font"),
                                     ("label", "fs-caption", "font-label"), ("code", "fs-sm", "mono")):
                with self.subTest(design=name, role=role):
                    self.assertEqual(re.search(r"fontSize: (\S+)", kinds[role]).group(1), value(size))
                    self.assertEqual(plain(re.search(r"fontFamily: (.+)", kinds[role]).group(1)), plain(value(font)))
            steps = dict(re.findall(r"(?m)^  (s-\d): (\d+px)$", front))
            self.assertEqual(steps, {k: v for k, v in light.items() if re.fullmatch(r"s-\d", k)}, name)
            parts = dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  \S|\Z)", part("components")))
            heights = {k: m.group(1) for k, v in parts.items() if (m := re.search(r"height: (\S+)", v))}
            self.assertIn("nav-current", heights, name)
            self.assertEqual(heights, {k: light["h-sm" if k.endswith("nav-current") else "h-md"] for k in heights}, name)

    def test_the_old_place_points_nowhere(self):
        self.assertFalse((UI / "DESIGN.md").exists(), "one DESIGN.md, in the root, where agents look for it")


class TestReadmeShowsEveryDesign(unittest.TestCase):
    """The first page a visitor sees shows each design in both themes, in pictures of the real program, and gives the
    link that opens it. A new design without a picture fails here."""

    def test_the_readme_has_a_picture_of_each_design_and_its_link(self):
        text = (ROOT.parent / "README.md").read_text(encoding="utf-8")
        for name in names():
            for theme in ("light", "dark"):
                with self.subTest(design=name, theme=theme):
                    self.assertIn(f"docs/media/design-{name}-{theme}.png", text)
                    self.assertTrue((ROOT.parent / "docs" / "media" / f"design-{name}-{theme}.png").is_file())
            self.assertIn(f"?design={name}", text)


class TestSwitchList(unittest.TestCase):
    def test_the_script_offers_the_designs_that_exist(self):
        core = (UI / "_shared" / "core.js").read_text(encoding="utf-8")
        listed = re.findall(r"(\w+):", re.search(r"(?m)^const DESIGNS = \{(.*?)\};", core).group(1))
        self.assertEqual(listed[0], sync_tool().DEFAULT_DESIGN)
        self.assertEqual(sorted(listed), names())


class TestPageContract(unittest.TestCase):
    """The pages and the server meet at /api/ addresses only. A route renamed on one side alone fails here."""

    def test_every_address_a_page_calls_is_a_route_of_the_setup_server(self):
        import ui_server
        routes = {path for _, path in ui_server.ROUTES}
        called = {}
        for page in UI.glob("*/index.html"):
            code = re.sub(r"(?m)^\s*//.*$", "", page.read_text(encoding="utf-8"))
            for path in re.findall(r"[\"'`](/api/[\w/-]+)", code):
                called.setdefault(path, set()).add(page.parent.name)
        self.assertGreaterEqual(len(called), 30, "the scan finds too few addresses: it would check nothing")
        lost = {path: sorted(pages) for path, pages in called.items() if not (path in routes or path.endswith("/") and any(r.startswith(path) for r in routes))}
        self.assertEqual(lost, {}, "a page calls an address the server does not have")


if __name__ == "__main__":
    unittest.main()
