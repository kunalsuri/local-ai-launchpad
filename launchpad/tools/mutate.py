#!/usr/bin/env python3
"""Do the tests notice when the code is wrong? Break one line at a time and run the tests that execute it.

Coverage says that a line ran, not that a test would fail if the line were wrong. This tool changes one small thing
(`<` to `<=`, `and` to `or`, a deleted call, one exception taken out of an `except`), runs the tests and lists the changes
that no test noticed. A developer tool: standard library only, never part of the app or of a test run.

  python launchpad/tools/mutate.py                     the lines of launchpad/utils/ changed since origin/main
  python launchpad/tools/mutate.py --since HEAD~3      ... since another commit
  python launchpad/tools/mutate.py gguf hub            whole modules
  python launchpad/tools/mutate.py guard --sample 60   60 lines picked from the module (the same 60 every time)
  python launchpad/tools/mutate.py guard --seed 2      another pick, and other changes on the same lines

How it stays fast and gives the same answer twice: one change per line, picked by a hash of the line and --seed; only
the test classes that execute the line run, the quickest first, up to the first failure; the code that only prints is
left out. The checkout is never edited: each process works in a copy in a temporary folder.

Reading the result: "survived" is a question, not a verdict. Either a test is missing, or the change means the same
(an equivalent mutant), or the line is not needed. So this is a report and never a gate: exit 0 when it measured,
2 when it could not (bad usage, or tests that already fail without a change). "not run" lines are executed by no test
in the module's own test files (and the two that feed every module, FOR_ALL) in this process: they can still run in a
subprocess or in another module's tests.
"""
from __future__ import annotations

import argparse
import ast
import concurrent.futures
import copy
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
UTILS = "launchpad/utils"
TESTS = "launchpad/tests"
FOR_ALL = ("test_properties", "test_network_faults")        # test files that feed many modules, besides test_<module>*.py
QUIET_CALLS = {"say", "err", "_say", "print", "debug", "flush"}       # words for the user: no change worth a test
COMPARE = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
           ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
ARITHMETIC = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.FloorDiv, ast.FloorDiv: ast.Mult}


# --- The changes ------------------------------------------------------------------------------------------------
def _name(func) -> str:
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def _number(node) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is int


def _texty(node) -> bool:
    return isinstance(node, ast.JoinedStr) or isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))


def variants(node) -> list:
    """The changed copies of one syntax node (none for a node this tool does not change)."""
    out = []

    def changed(edit):
        new = copy.deepcopy(node)
        edit(new)
        out.append(new)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        changed(lambda n: n.ops.__setitem__(0, COMPARE[type(n.ops[0])]()))
    elif isinstance(node, ast.BoolOp):
        changed(lambda n: setattr(n, "op", ast.Or() if isinstance(n.op, ast.And) else ast.And()))
    elif isinstance(node, ast.BinOp) and type(node.op) in ARITHMETIC and not (_texty(node.left) or _texty(node.right)):
        changed(lambda n: setattr(n, "op", ARITHMETIC[type(n.op)]()))
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        out.append(copy.deepcopy(node.operand))
    elif isinstance(node, ast.Constant) and type(node.value) is bool:
        changed(lambda n: setattr(n, "value", not n.value))
    elif _number(node):
        changed(lambda n: setattr(n, "value", n.value + 1))
    elif isinstance(node, ast.Return) and node.value is not None and not (
            isinstance(node.value, ast.Constant) and not node.value.value):      # "" or False to None: the same to a caller
        changed(lambda n: setattr(n, "value", ast.Constant(None)))
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        out.append(ast.Pass())
    elif isinstance(node, ast.If) and isinstance(node.test, (ast.Name, ast.Attribute, ast.Call)):
        out.append((node.test, ast.UnaryOp(ast.Not(), copy.deepcopy(node.test))))
    elif isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Tuple) and len(node.type.elts) > 1:
        for i in range(len(node.type.elts)):
            new = copy.deepcopy(node.type)
            del new.elts[i]
            out.append((node.type, new))
    return [v if isinstance(v, tuple) else (node, v) for v in out]


def _skipped(node) -> bool:
    """Code whose change says nothing about the tests: words for the user, annotations, the message of an error."""
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        return _name(node.value.func) in QUIET_CALLS
    return isinstance(node, (ast.Raise, ast.JoinedStr)) or (
        isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and _name(node.test.left) == "__name__")


def mutants(source: str, lines=None, seed: int = 0) -> list:
    """At most one change per line -> [{line, statement, before, after, source}], in line order. lines: only these.
    statement: the line where the statement around it starts (a table over many lines runs as its first line)."""
    raw = source.encode()
    starts = [0]
    for row in raw.split(b"\n"):
        starts.append(starts[-1] + len(row) + 1)
    found: dict = {}

    def visit(node, statement=0):
        if _skipped(node):
            return
        statement = node.lineno if isinstance(node, ast.stmt) else statement
        for old, new in variants(node):
            if lines is None or old.lineno in lines:
                found.setdefault(old.lineno, []).append((old, new, statement))
        for name, value in ast.iter_fields(node):
            if name in ("annotation", "returns", "decorator_list"):
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    visit(child, statement)
    visit(ast.parse(source))
    out = []
    rows = [row.decode() for row in raw.split(b"\n")]
    for line in sorted(found):
        # Picked by the text of the line, not its number, so an edit above does not change the pick. A number that is one
        # off comes last: it is often the same program (a buffer size, a cap).
        order = sorted(found[line], key=lambda pair: (_number(pair[0]), hashlib.sha256(
            f"{seed}|{rows[line - 1].strip()}|{ast.dump(pair[0])}|{ast.dump(pair[1])}".encode()).hexdigest()))
        for old, new, statement in order:
            a = starts[old.lineno - 1] + old.col_offset
            b = starts[old.end_lineno - 1] + old.end_col_offset
            text = ast.unparse(ast.fix_missing_locations(new))
            if isinstance(new, ast.expr):
                text = f"({text})"
            changed = (raw[:a] + text.encode() + raw[b:]).decode()
            try:
                compile(changed, "<mutant>", "exec", dont_inherit=True)
            except (SyntaxError, ValueError):
                continue
            before = " ".join(raw[a:b].decode().split())
            out.append({"line": line, "statement": statement, "before": before, "after": text, "source": changed})
            break
    return out


# --- What to change ---------------------------------------------------------------------------------------------
def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout


def changed_lines(diff: str) -> dict:
    """{path: lines added or changed} from `git diff --unified=0`."""
    out: dict = {}
    path = None
    for row in diff.splitlines():
        if row.startswith("+++ "):
            path = row[6:] if row.startswith("+++ b/") else None
        m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", row)
        if m and path:
            first, count = int(m.group(1)), int(m.group(2) or 1)
            out.setdefault(path, set()).update(range(first, first + count))
    return {p: rows for p, rows in out.items() if rows}


def test_classes(module: str) -> list:
    """`test_x.Class` for each class with tests in the module's own test files (test_guard.py, test_guard_run.py), then in
    those FOR_ALL; [] for a module with no test file of its own."""
    names = []
    own = sorted((REPO / TESTS).glob(f"test_{module}*.py"))
    for path in own + [p for name in FOR_ALL if own and (p := REPO / TESTS / f"{name}.py").is_file()]:
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef) and any(getattr(n, "name", "").startswith("test") for n in node.body):
                names.append(f"{path.stem}.{node.name}")
    return names


# --- One copy of the checkout per process --------------------------------------------------------------------------
def copy_checkout(dest: Path) -> None:
    """The files git knows, plus new ones that are not ignored, as they are on disk now."""
    for name in git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"):
        if name and (REPO / name).is_file():
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / name, target)


def child_env() -> dict:
    # No .pyc files: Python takes one for current when the size and the second match, and `==` to `!=` keeps both.
    # Not `run.py --cov`'s request to measure it: coverage would take the sys.monitoring slot that trace() uses.
    env = {k: v for k, v in os.environ.items() if k not in ("COVERAGE_PROCESS_CONFIG", "COVERAGE_PROCESS_START")}
    return dict(env, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")


def run_tests(copy_dir: Path, classes: list, timeout: float) -> int | None:
    """The exit code of the runner for these test classes, or None when they took too long."""
    names = copy_dir / ".mutate-classes"
    names.write_text("\n".join(classes) + "\n", encoding="utf-8")
    cmd = [sys.executable, str(copy_dir / TESTS / "run.py"), "--quiet", "--failfast", "--classes", str(names)]
    try:
        return subprocess.run(cmd, cwd=str(copy_dir), env=child_env(), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        return None


def trace(target: str, classes: list) -> dict:
    """Runs inside a copy: which lines of `target` each test class executes, and how long it takes.
    -> {"import": [lines run while importing], "classes": {name: [seconds, passed, [lines]]}}"""
    import unittest
    here = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(here / TESTS), str(here / UTILS)]
    import run
    wanted = os.path.normcase(str(here / target))
    seen: set = set()
    mon, tool = sys.monitoring, sys.monitoring.COVERAGE_ID

    def on_line(code, line):
        if os.path.normcase(code.co_filename) == wanted:
            seen.add(line)
        return mon.DISABLE                                  # once per line until restart_events(): almost no cost
    mon.use_tool_id(tool, "mutate")
    mon.register_callback(tool, mon.events.LINE, on_line)
    mon.set_events(tool, mon.events.LINE)
    undo = run.isolate_user_state()
    try:
        loader = unittest.TestLoader()
        suites = {name: loader.loadTestsFromName(name) for name in classes}
        out = {"import": sorted(seen), "classes": {}}
        for name, suite in suites.items():
            seen.clear()
            mon.restart_events()
            t0 = time.perf_counter()
            result = unittest.TextTestRunner(verbosity=0, buffer=True, stream=open(os.devnull, "w")).run(suite)
            out["classes"][name] = [time.perf_counter() - t0, result.wasSuccessful(), sorted(seen)]
    finally:
        undo()
    return out


def measure(module: str, copies: "queue.Queue", pool, picked: list) -> dict:
    """Run every change of one module -> {killed, survived, unseen} lists of changes, or {"error": why}."""
    target = f"{UTILS}/{module}.py"
    classes = test_classes(module)
    if not classes:
        return {"error": f"no {TESTS}/test_{module}.py"}

    def tracing(names):
        box = copies.get()
        try:
            done = subprocess.run([sys.executable, str(box / "launchpad/tools/mutate.py"), "--trace", target, *names],
                                  cwd=str(box), env=child_env(), capture_output=True, text=True, encoding="utf-8")
            return json.loads(done.stdout.splitlines()[-1]) if done.returncode == 0 else {"error": done.stderr[-800:]}
        finally:
            copies.put(box)
    size = copies.maxsize
    facts = list(pool.map(tracing, [part for i in range(size) if (part := classes[i::size])]))
    broken = [f["error"] for f in facts if "error" in f]
    ran = {k: v for f in facts for k, v in f.get("classes", {}).items()}
    broken += [f"{name} fails without any change" for name, (_, ok, _) in ran.items() if not ok]
    if broken:
        return {"error": broken[0]}
    at_import = set(facts[0]["import"])
    lines_of = {name: set(rows) for name, (_, _, rows) in ran.items()}

    def one(m):
        for line in (m["line"], m["statement"]):
            # Run while importing: a constant or a table, so any test can depend on it.
            chosen = list(ran) if line in at_import else [name for name in ran if line in lines_of[name]]
            if chosen:
                break
        if not chosen:
            return "unseen", m
        chosen.sort(key=lambda name: ran[name][0])
        limit = 20 + 4 * sum(ran[name][0] for name in chosen)
        box = copies.get()
        try:
            path = box / target
            original = path.read_bytes()
            try:
                path.write_bytes(m["source"].encode())
                rc = run_tests(box, chosen, limit)
            finally:
                path.write_bytes(original)
        finally:
            copies.put(box)
        return "survived" if rc == 0 else "killed", m       # a hang (None) is noticed too
    out: dict = {"killed": [], "survived": [], "unseen": []}
    for kind, m in pool.map(one, picked):
        out[kind].append(m)
    return out


def pick(found: list, sample: int, seed: int) -> list:
    """`sample` changes, the same ones for the same code and seed, in line order."""
    if sample <= 0 or len(found) <= sample:
        return found
    order = sorted(found, key=lambda m: hashlib.sha256(f"{seed}|{m['line']}|{m['before']}".encode()).hexdigest())
    return sorted(order[:sample], key=lambda m: m["line"])


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description="Change one line at a time and list the changes no test notices.")
    ap.add_argument("modules", nargs="*", help="modules of launchpad/utils/ (default: the lines changed since --since)")
    ap.add_argument("--since", default="origin/main", metavar="REF", help="with no module: compare with this commit")
    ap.add_argument("--sample", type=int, default=0, metavar="N", help="at most N changes per module")
    ap.add_argument("--seed", type=int, default=0, metavar="N", help="another pick of changes")
    ap.add_argument("--jobs", type=int, default=min(os.cpu_count() or 1, 8), metavar="N")
    ap.add_argument("--trace", default="", help=argparse.SUPPRESS)          # inside a copy: modules are test classes
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")       # a line may hold a character this terminal cannot show
    if args.trace:
        print(json.dumps(trace(args.trace, args.modules)))
        return 0
    if args.jobs < 1:
        ap.error("--jobs must be at least 1")
    if args.modules:
        wanted = {name.removesuffix(".py"): None for name in args.modules}
    else:
        try:
            diff = git("diff", "--unified=0", "--no-color", "--no-ext-diff", args.since, "--", UTILS)
        except subprocess.CalledProcessError as e:
            print(f"git could not compare with {args.since}: {e.stderr.strip()}")
            return 2
        wanted = {Path(p).stem: rows for p, rows in changed_lines(diff).items() if p.endswith(".py")}
    missing = [name for name in wanted if not (REPO / UTILS / f"{name}.py").is_file()]
    if missing:
        print(f"no such module in {UTILS}: {', '.join(missing)}")
        return 2
    if not wanted:
        print(f"No line of {UTILS} changed since {args.since}: nothing to measure.")
        return 0
    failed = False
    tmp = Path(tempfile.mkdtemp(prefix="launchpad-mutate-"))
    try:
        copies: queue.Queue = queue.Queue(maxsize=args.jobs)
        for i in range(args.jobs):
            copy_checkout(tmp / str(i))
            copies.put(tmp / str(i))
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for module, lines in wanted.items():
                source = (REPO / UTILS / f"{module}.py").read_text(encoding="utf-8")
                picked = pick(mutants(source, lines, args.seed), args.sample, args.seed)
                t0 = time.perf_counter()
                got = measure(module, copies, pool, picked) if picked else {"killed": [], "survived": [], "unseen": []}
                if "error" in got:
                    failed = True
                    print(f"{module}: not measured: {got['error']}")
                    continue
                for word, kind in (("survived", "survived"), ("not run", "unseen")):
                    for m in got[kind]:
                        print(f"  {word}  {UTILS}/{module}.py:{m['line']}  {m['before'][:90]}  ->  {m['after'][:90]}")
                tried = len(got["killed"]) + len(got["survived"])
                print(f"{module}: {len(got['killed'])} of {tried} changes noticed, {len(got['unseen'])} not run "
                      f"({time.perf_counter() - t0:.0f}s)", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
