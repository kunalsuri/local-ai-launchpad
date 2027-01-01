#!/usr/bin/env python3
"""The agent wiki in docs/dev/: ask it, check it, draw it. Standard library only; a developer tool, not the app.

  python launchpad/tools/wiki.py about launchpad/utils/guard.py   pages, decisions, backlog rows, specs, tests for a path
  python launchpad/tools/wiki.py about guard                      the same for a word
  python launchpad/tools/wiki.py lint                             broken pages: exit 1 if any (a test runs this too)
  python launchpad/tools/wiki.py stale                            pages whose sources changed after checked_at (never fails)
  python launchpad/tools/wiki.py graph                            the graph as JSON (pages, sources, tests, decisions)
  python launchpad/tools/wiki.py spec docs/dev/specs/x.md --write tick each criterion whose test passes, untick the rest

A wiki page is docs/dev/wiki/<name>.md with front matter:

  ---
  sources: [launchpad/utils/guard.py]       the files the page describes (at least one)
  tests: [launchpad/tests/test_guard.py]     the tests that hold those files to what the page says
  decisions: [D-nn]                          decisions in docs/dev/decisions.md the page depends on ([] for none)
  checked_at: 090557d                        the commit the page was last checked against
  ---

The page is a map: what the part does, what must stay true, the traps, where the code is. It points at the code and
never copies a number from it, because a copy drifts. The graph is built from the front matter and the links each time;
it is never saved, so it cannot drift either. This is the "LLM Wiki" pattern (Karpathy, gist 442a6bf, 2026-04-04):
raw sources (the code, never changed by the wiki), the wiki (these pages), the schema (AGENTS.md, docs/dev/README.md),
with three operations: ingest (the ledger-pass skill), query (about), lint (lint and stale).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEV = Path("docs/dev")
FIELDS = ("sources", "tests", "decisions", "checked_at")
SHA = re.compile(r"^[0-9a-f]{7,64}$")
DECISION = re.compile(r"(?m)^## (D-\d+): (.+)$")
LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
LOG_LINE = re.compile(r"^- \[\d{4}-\d{2}-\d{2}\] [a-z-]+ \| \S")
PACKAGE_STATE = re.compile(r"^(waiting|done \d{4}-\d{2}-\d{2}|blocked: \S.*)$")
CRITERION = re.compile(r"^(\s*- \[)([ xX])(\] .*?)(?:\s*\(test: ([\w.]+)\))?\s*$")


def front_matter(text: str) -> tuple:
    """({field: str or [str]}, body). Only `key: value` and `key: [a, b]` lines: a page needs nothing more."""
    m = re.match(r"---\n(.*?)\n---\n?", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            meta[key.strip()] = [v.strip() for v in value[1:-1].split(",") if v.strip()]
        else:
            meta[key.strip()] = value
    return meta, text[m.end():]


def read(root: Path, rel) -> str:
    path = Path(root) / rel
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def pages(root: Path) -> list:
    out = []
    for path in sorted((Path(root) / DEV / "wiki").glob("*.md")):
        meta, body = front_matter(path.read_text(encoding="utf-8"))
        title = next((l[2:].strip() for l in body.splitlines() if l.startswith("# ")), path.stem)
        out.append({"path": path.relative_to(root).as_posix(), "name": path.stem, "title": title, "meta": meta,
                    "body": body})
    return out


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def decisions(root: Path) -> list:
    text = read(root, DEV / "decisions.md")
    heads = list(DECISION.finditer(text))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        block = text[m.start():end]
        status = re.search(r"(?m)^Status: (\w+)", block)
        out.append({"id": m.group(1), "title": m.group(2).strip(), "status": status.group(1) if status else "",
                    "text": block})
    return out


def backlog(root: Path) -> list:
    """The rows as lists of cells: ID, Status, Area, What, Where, Found by, Ref."""
    return [[c.strip() for c in line.strip().strip("|").split("|")]
            for line in read(root, DEV / "backlog.md").splitlines() if re.match(r"\|\s*B-\d+\s*\|", line)]


def links(root: Path, page_rel: str, text: str) -> list:
    """Relative links in a page, as paths from the repository root."""
    base = (Path(root) / page_rel).parent
    out = []
    for target in LINK.findall(text):
        if "://" in target or target.startswith("mailto:"):
            continue
        try:
            out.append((base / target).resolve().relative_to(Path(root).resolve()).as_posix())
        except ValueError:
            continue
    return out


def lint(root: Path) -> list:
    """Every problem in the wiki, as one line each; [] when it is sound."""
    root = Path(root)
    problems = []
    known = {d["id"] for d in decisions(root)}
    index = set(links(root, (DEV / "index.md").as_posix(), read(root, DEV / "index.md")))
    if not (root / DEV / "index.md").is_file():
        problems.append("docs/dev/index.md is missing: it is the catalogue an agent reads first")
    for page in pages(root):
        meta, where = page["meta"], page["path"]
        for field in FIELDS:
            if field not in meta:
                problems.append(f"{where}: no `{field}` in the front matter")
        if "sources" in meta and not as_list(meta["sources"]):
            problems.append(f"{where}: `sources` names no file")
        for field in ("sources", "tests"):
            for rel in as_list(meta.get(field)):
                if not (root / rel).exists():
                    problems.append(f"{where}: {field} names {rel}, which is not in the repository")
        for ref in as_list(meta.get("decisions")):
            if ref not in known:
                problems.append(f"{where}: decision {ref} is not in docs/dev/decisions.md")
        if "checked_at" in meta and not SHA.match(str(meta["checked_at"])):
            problems.append(f"{where}: checked_at is not a commit id")
        if where not in index:
            problems.append(f"{where} is not linked from docs/dev/index.md")
    for path in sorted((root / DEV).rglob("*.md")):
        rel = path.relative_to(root).as_posix()
        is_spec = rel.startswith("docs/dev/specs/") and path.name != "README.md"
        if rel != "docs/dev/index.md" and not is_spec and rel not in index:
            if not rel.startswith("docs/dev/wiki/"):          # wiki pages were reported above
                problems.append(f"{rel} is not linked from docs/dev/index.md")
        if is_spec:
            problems += [f"{rel}: {p}" for p in package_problems(path.read_text(encoding="utf-8"))]
    for n, line in enumerate(read(root, DEV / "log.md").splitlines(), 1):
        if line.startswith("- ") and not LOG_LINE.match(line):
            problems.append(f"docs/dev/log.md line {n}: write `- [YYYY-MM-DD] kind | what happened`")
    return problems


def run_git(root: Path, *args) -> str:
    """git's output as UTF-8 whatever the locale (Windows' code page cannot decode every commit subject)."""
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True, timeout=60).stdout


def stale(root: Path, git=run_git) -> list:
    """Pages whose sources or tests changed after checked_at: [{path, commits}], commits None when the commit is not
    in this clone (a shallow CI checkout) or git cannot run. A fresh page is not listed."""
    out = []
    for page in pages(root):
        meta = page["meta"]
        files = as_list(meta.get("sources")) + as_list(meta.get("tests"))
        sha = str(meta.get("checked_at", ""))
        if not files or not SHA.match(sha):
            continue
        try:
            commits = git(root, "log", "--format=%h %s", f"{sha}..HEAD", "--", *files).splitlines()
        except (OSError, ValueError, subprocess.SubprocessError):
            out.append({"path": page["path"], "commits": None})
            continue
        if commits:
            out.append({"path": page["path"], "commits": commits})
    return out


def format_stale(found: list) -> str:
    if not found:
        return "No wiki page is older than its sources."
    lines = []
    for s in found:
        if s["commits"] is None:
            lines.append(f"{s['path']}: unknown (checked_at is not in this clone, or git could not run)")
        else:
            lines.append(f"{s['path']}: {len(s['commits'])} commit(s) since checked_at, newest: {s['commits'][0]}")
    return "Warning, check these pages against the code, then set checked_at:\n" + "\n".join(lines)


def _is_path(target: str) -> bool:
    return "/" in target or "." in target


def _covers(target: str, rel: str) -> bool:
    """The same file, one is a folder holding the other, or one is a bare file name (`guard.py`) and the other a path
    ending in it. Whole path parts only: `launchpad/utils/gua` is not a folder of `launchpad/utils/guard.py`."""
    target, rel = target.strip("/"), rel.strip("/")
    if not target or not rel:
        return False
    if rel == target or rel.startswith(target + "/") or target.startswith(rel + "/"):
        return True
    return ("/" not in target and rel.endswith("/" + target)) or ("/" not in rel and target.endswith("/" + rel))


PATH_TOKEN = re.compile(r"[\w.-]+(?:/[\w.-]+)*")


def about(root: Path, target: str) -> dict:
    """What the wiki knows about a path or a word: pages, decisions, open backlog rows, specs, tests."""
    root = Path(root)
    target = target.strip().replace("\\", "/")
    found = {"target": target, "pages": [], "decisions": [], "backlog": [], "specs": [], "tests": []}
    if not re.search(r"\w", target):                # `.` or `/` is part of every path: it would list everything
        return found
    path_mode = _is_path(target)
    word = re.compile(rf"(?i)\b{re.escape(target)}\b")

    def mentions(text: str) -> bool:
        if not path_mode:
            return bool(word.search(text))
        return any(_covers(target, t) for t in PATH_TOKEN.findall(text) if "/" in t or "." in t)

    for page in pages(root):
        files = as_list(page["meta"].get("sources")) + as_list(page["meta"].get("tests"))
        if path_mode:
            hit = any(_covers(target, f) for f in files)
        else:
            hit = bool(word.search(page["name"]) or word.search(page["title"]) or any(word.search(f) for f in files))
        if hit:
            found["pages"].append(page)
            found["tests"] += as_list(page["meta"].get("tests"))
    cited = {d for p in found["pages"] for d in as_list(p["meta"].get("decisions"))}
    found["decisions"] = [d for d in decisions(root) if d["id"] in cited or mentions(d["text"])]
    found["backlog"] = [r for r in backlog(root) if len(r) > 1 and r[1] in ("open", "doing")
                        and mentions(" ".join(r))]
    for spec in sorted((root / DEV / "specs").glob("*.md")):
        if spec.name != "README.md" and mentions(spec.read_text(encoding="utf-8")):
            found["specs"].append(spec.relative_to(root).as_posix())
    if path_mode and target.endswith(".py"):
        own = f"launchpad/tests/test_{Path(target).stem}.py"
        if (root / own).is_file():
            found["tests"].append(own)
    found["tests"] = sorted(set(found["tests"]))
    return found


def format_about(found: dict) -> str:
    lines = [f"About {found['target']}:"]
    for p in found["pages"]:
        lines.append(f"  page      {p['path']} ({p['title']})")
    for d in found["decisions"]:
        lines.append(f"  decision  {d['id']} [{d['status']}] {d['title']}")
    for r in found["backlog"]:
        lines.append(f"  backlog   {r[0]} [{r[1]}] {r[3] if len(r) > 3 else ''}"[:160])
    for s in found["specs"]:
        lines.append(f"  spec      {s}")
    for t in found["tests"]:
        lines.append(f"  test      {t}")
    if len(lines) == 1:
        lines.append("  nothing found in docs/dev/wiki, decisions.md, backlog.md (open rows) or specs/. "
                     "Read the code and its module docstring.")
    return "\n".join(lines)


def graph(root: Path) -> dict:
    root = Path(root)
    nodes, edges = set(), []
    for page in pages(root):
        p = page["path"]
        nodes.add(p)
        for kind, field in (("source", "sources"), ("test", "tests"), ("decision", "decisions")):
            for target in as_list(page["meta"].get(field)):
                nodes.add(target)
                edges.append([p, target, kind])
        for target in links(root, p, page["body"]):
            nodes.add(target)
            edges.append([p, target, "link"])
    return {"nodes": sorted(nodes), "edges": edges}


def criteria(text: str) -> list:
    """The checkbox lines of a spec: [{line, checked, test}]; test is None for a criterion checked by hand."""
    out = []
    for n, line in enumerate(text.splitlines()):
        m = CRITERION.match(line)
        if m:
            out.append({"line": n, "checked": m.group(2) != " ", "test": m.group(4)})
    return out


def packages(text: str) -> list:
    """The rows of a plan's "## Packages" table: [{id, needs, files, state, cells}]. [] when the spec has no such table."""
    found = re.search(r"(?ms)^## Packages[ \t]*$(.*?)(?=^## |\Z)", text)
    rows = [l.strip() for l in found.group(1).splitlines() if l.strip().startswith("|")] if found else []
    out = []
    for row in rows[2:]:                                         # after the heading row and the line under it
        cells = [c.strip() for c in row.strip("|").split("|")]
        name, needs, files, state = (cells + [""] * 4)[:4]
        out.append({"id": name.split(" ")[0], "needs": [n for n in re.split(r"[,\s]+", needs) if n.strip("-")],
                    "files": re.findall(r"`([^`]+)`", files), "state": state, "cells": len(cells)})
    return out


def _before(rows: list, name: str) -> set:
    """Every package that must be done before this one, directly or through another."""
    needs = {r["id"]: r["needs"] for r in rows}
    seen, todo = set(), list(needs.get(name, []))
    while todo:
        one = todo.pop()
        if one not in seen:
            seen.add(one)
            todo += needs.get(one, [])
    return seen


def package_problems(text: str) -> list:
    """Why the table of a plan cannot work, one line each; [] when it can, or when there is none."""
    rows = packages(text)
    ids = [r["id"] for r in rows]
    problems = [f"package {i} is in the table twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    small = [i.lower() for i in dict.fromkeys(ids)]
    problems += [f"packages with the ID {i} in small and capital letters have the same branch"
                 for i in sorted({i for i in small if small.count(i) > 1})]
    for r in rows:
        if r["cells"] != 4:
            problems.append(f"package {r['id']} must have 4 cells: Package, Needs, Files, State")
            continue
        if not PACKAGE_STATE.match(r["state"]):
            problems.append(f"package {r['id']}: the state is `waiting`, `done YYYY-MM-DD` or `blocked: reason`")
        if not r["files"]:
            problems.append(f"package {r['id']} names no file: write each path in backticks")
        if any("*" in f for f in r["files"]):
            problems.append(f"package {r['id']}: name files or a folder with `/` at the end, no `*`")
        problems += [f"package {r['id']} needs {n}, which is not in the table" for n in r["needs"] if n not in ids]
        if r["id"] in _before(rows, r["id"]):
            problems.append(f"package {r['id']} waits for itself: the needs go in a circle")
    for n, a in enumerate(rows):
        for b in rows[n + 1:]:
            shared = [f for f in a["files"] for g in b["files"] if _covers(f, g) or _covers(g, f)]
            if shared and a["id"] not in _before(rows, b["id"]) and b["id"] not in _before(rows, a["id"]):
                problems.append(f"packages {a['id']} and {b['id']} both change {shared[0]}: give them an order in Needs")
    return problems


def free_packages(rows: list) -> list:
    """The packages that wait for nothing. Only GitHub knows if another session has locked one."""
    done = {r["id"] for r in rows if r["state"].startswith("done")}
    return [r["id"] for r in rows if r["state"] == "waiting" and done.issuperset(r["needs"])]


def run_test(test_id: str) -> bool:
    """One test through the project's runner (exit 0 is a pass; 2, nothing ran, is not)."""
    runner = ROOT / "launchpad" / "tests" / "run.py"
    return subprocess.run([sys.executable, str(runner), "--quiet", "-k", test_id], cwd=ROOT,
                          capture_output=True).returncode == 0


def check_spec(spec: Path, run=run_test, write: bool = False) -> list:
    """Run each distinct test once per call and return [(test, passed)] in first appearance order.
    With write, update every box that names the test. The owner checks boxes with no test."""
    original = Path(spec).read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    results = {}
    for c in criteria("".join(lines)):
        test = c["test"]
        if not test:
            continue
        if test not in results:
            results[test] = bool(run(test))
        ok = results[test]
        line = lines[c["line"]]
        box = len(CRITERION.match(line.rstrip("\r\n")).group(1))      # the position of the mark inside "- [ ]"
        lines[c["line"]] = line[:box] + ("x" if ok else " ") + line[box + 1:]
    if write:
        if Path(spec).read_text(encoding="utf-8") != original:
            raise RuntimeError("Spec changed during verification. Read it again before retrying.")
        Path(spec).write_text("".join(lines), encoding="utf-8")
    return list(results.items())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("about").add_argument("target")
    sub.add_parser("lint")
    sub.add_parser("stale")
    sub.add_parser("graph")
    spec = sub.add_parser("spec")
    spec.add_argument("path")
    spec.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.command == "about":
        print(format_about(about(root, args.target)))
    elif args.command == "lint":
        problems = lint(root)
        print("\n".join(problems) if problems else "The wiki has no problem.")
        return 1 if problems else 0
    elif args.command == "stale":
        print(format_stale(stale(root)))
    elif args.command == "graph":
        print(json.dumps(graph(root), indent=1))
    elif args.command == "spec":
        results = check_spec(Path(args.path), write=args.write)
        for test, ok in results:
            print(f"{'pass' if ok else 'FAIL'}  {test}")
        if not results:
            print("No criterion names a test: write `(test: test_module.TestClass.test_name)` at the end of a line.")
        return 0 if results and all(ok for _, ok in results) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
