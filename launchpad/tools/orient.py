#!/usr/bin/env python3
"""The first command of a session: where the work stands, in a few lines. Standard library only; a developer tool.

  python launchpad/tools/orient.py

It prints the branch, short commit ID and uncommitted file count, whether the last full test run matches this checkout, each active spec's
next unchecked criterion, free packages and last progress line, the last lines of docs/dev/log.md, the files changed on this branch
with their wiki pages and open backlog rows, and the wiki's lint and stale counts. It reads, never writes.

A Claude Code session runs it at start (the SessionStart hook in .claude/settings.json); any other agent runs it by
hand (AGENTS.md section 0). So it never fails: a part it cannot read says so, and the exit status is always 0. This is
the "get your bearings" step of Anthropic's long-running agent harness (anthropic.com/engineering,
"Effective harnesses for long-running agents", 2025-11-26), made one command so that it costs a few hundred tokens.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MAX_FILES = 8


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wiki = _load("lp_wiki", HERE / "wiki.py")


def run_git(root: Path):
    def git(*args) -> str:
        return wiki.run_git(root, *args)
    return git


def section(text: str, heading: str) -> list:
    """The `- ` lines under a `## heading`, up to the next heading."""
    m = re.search(rf"(?ms)^## {re.escape(heading)}\s*$(.*?)(?=^#|\Z)", text)
    return [l.strip() for l in m.group(1).splitlines() if l.strip().startswith("- ")] if m else []


def finished_on_main(git, base, rel: str) -> bool:
    """True when main holds this spec with every criterion checked: the work is merged, so nothing waits for the owner."""
    for b in [base] if base else ["origin/main", "main"]:
        try:
            rows = wiki.criteria(git("show", f"{b}:{rel}"))
        except (OSError, subprocess.SubprocessError):
            continue
        return bool(rows) and all(c["checked"] for c in rows)
    return False


def specs(root: Path, git=None, base=None) -> list:
    active, completed = [], []
    for spec in sorted((root / "docs/dev/specs").glob("*.md")):
        if spec.name == "README.md":
            continue
        text = spec.read_text(encoding="utf-8")
        rows = wiki.criteria(text)
        todo = next((c for c in rows if not c["checked"]), None)
        done = sum(c["checked"] for c in rows)
        rel = spec.relative_to(root).as_posix()
        lines = completed if rows and todo is None else active
        if lines is completed and git and finished_on_main(git, base, rel):
            lines.append(f"Spec {rel}: finished and on main. Remove this file (Git keeps it).")
            continue
        lines.append(f"Spec {rel}: {done}/{len(rows)} criteria checked")
        if todo:
            what = re.sub(r"^\s*- \[ \] |\s*\(test: [\w.]+\)\s*$", "", text.splitlines()[todo["line"]])
            lines.append(f"  next: {what[:120]}" + (f" (test: {todo['test']})" if todo["test"] else ""))
        plan = wiki.packages(text)
        if plan:
            free = [f"{i} (branch plan/{spec.stem}-{i.lower()})" for i in wiki.free_packages(plan)]
            done = sum(r["state"].startswith("done") for r in plan)
            lines.append(f"  packages: {done}/{len(plan)} done; free: {', '.join(free) or 'none'}"
                         + (". Lock one before you start" if free else ""))
        progress = section(text, "Progress")
        if progress:
            lines.append(f"  last progress: {progress[-1][2:][:150]}")
    return active + completed or ["No active spec in docs/dev/specs/."]


def changed(root: Path, git, base) -> list:
    bases = [base] if base else ["origin/main", "main"]
    for b in bases:
        try:
            files = git("diff", "--name-only", f"{b}...HEAD").splitlines()
            break
        except (OSError, subprocess.SubprocessError):
            continue
    else:
        return ["Changed files: unknown (no main branch to compare with)."]
    for extra in (("diff", "--name-only", "HEAD"), ("ls-files", "--others", "--exclude-standard")):
        try:                                        # uncommitted and new files count as changed too
            files += git(*extra).splitlines()
        except (OSError, subprocess.SubprocessError):
            pass
    files = sorted(set(f for f in files if f))
    if not files:
        return [f"No file changed against {b}."]
    lines = [f"Changed against {b}: {len(files)} file(s)"]
    notes = {}
    for rel in files:
        found = wiki.about(root, rel)
        notes[rel] = [p["path"] for p in found["pages"]] + [r[0] for r in found["backlog"]]
    for rel in sorted(files, key=lambda f: not notes[f])[:MAX_FILES]:     # files the wiki knows come first
        lines.append(f"  {rel}" + (f" -> {', '.join(notes[rel])}" if notes[rel] else ""))
    if len(files) > MAX_FILES:
        lines.append(f"  ... and {len(files) - MAX_FILES} more")
    return lines


def tested(root: Path) -> str:
    runner = _load("lp_run", ROOT / "launchpad" / "tests" / "run.py")
    record = runner.tested(root)
    if record:
        return f"Tests: a {record['mode']} run passed on exactly this checkout ({record.get('when', '?')})."
    return "Tests: no passing full run recorded for this checkout (commit, then run the suite once at the end)."


def orient(root: Path, git=None, base: str | None = None) -> list:
    root = Path(root)
    git = git or run_git(root)
    out = []
    try:
        branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
        dirty = len([l for l in git("status", "--porcelain").splitlines() if l.strip()])
        revision = git("rev-parse", "--short", "HEAD").strip()
        out.append(f"Branch {branch}, commit {revision}, {dirty} uncommitted file(s).")
        out += changed(root, git, base)
    except Exception as e:                          # never stop a session from starting
        out.append(f"Git: could not read the branch or the changes ({type(e).__name__}: {e}).")
    parts = (tested, lambda r: specs(r, git, base),
             lambda r: [f"Log: {l[2:]}" for l in wiki.read(r, "docs/dev/log.md").splitlines()
                        if l.startswith("- [")][-3:] or ["Log: docs/dev/log.md has no entry."],
             lambda r: [f"Wiki: {len(wiki.lint(r))} lint problem(s), "
                        f"{len(wiki.stale(r, lambda _root, *a: git(*a)))} page(s) older than their code or not checkable "
                        "(wiki.py lint, wiki.py stale)."])
    for part in parts:
        try:
            result = part(root)
            out += result if isinstance(result, list) else [result]
        except Exception as e:                      # never stop a session from starting
            out.append(f"Could not read one part: {type(e).__name__}: {e}")
    out.append("Next: read .agents/reference/method.md (how to work, when to stop, what \"Go on\" means) and "
               "docs/dev/index.md; before you edit a file, run wiki.py about <file>.")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        print("\n".join(orient(Path(args.root))))
    except Exception as e:                          # the hook must never fail
        print(f"orient.py could not run: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
