#!/usr/bin/env python3
"""The one way to run the tests, on every OS (same command locally and in CI). Standard library only.

  python tests/run.py                  run everything
  python tests/run.py -k ollama        only tests whose name contains 'ollama' (repeatable)
  python tests/run.py --fast           skip slow browser and launcher subprocess suites (fast TDD loop)
  python tests/run.py --repeat 5       run the whole suite 5 times; any failure fails (finds flaky tests)
  python tests/run.py --failfast       stop at the first failure
  python tests/run.py --list           print the tests that would run, run nothing
  python tests/run.py --as mac         pretend to be an Apple Silicon Mac (also: mac-intel, linux, linux-arm)
  python tests/run.py --cov            measure line+branch coverage of utils/ (needs the packages in tests/README.md, Coverage)
  python tests/run.py --cov --min 85   ... and fail if coverage is below 85 %
  python tests/run.py --jobs auto      run the test classes in parallel processes (or --jobs N)

Exit code: 0 all passed, 1 a test failed, 2 nothing ran or bad usage (zero tests is never a pass).
Syntax warnings, invalid escape sequences and FutureWarnings are errors here: they can hide real bugs.
It refuses a Python older than utils/term.py MIN_PYTHON before running anything.

A passing run of the whole suite (or of --fast) on this machine, started and ended on a checkout with nothing
uncommitted or untracked, records the git tree it tested in .git/launchpad-tested.json. The push hook
(.claude/hooks/pre_push_gate.py) reads it and does not run the tests again for that exact tree.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = ROOT.parent
RECORD = "launchpad-tested.json"
# Machines the suite can pretend to be (--as NAME). No Windows persona: ctypes.windll and winreg cannot be faked on
# another OS, and CI already runs the real thing on windows-latest.
PERSONAS = {"mac": ("Darwin", "arm64"), "mac-intel": ("Darwin", "x86_64"),
            "linux": ("Linux", "x86_64"), "linux-arm": ("Linux", "aarch64")}


class TimedResult(unittest.TextTestResult):
    def startTest(self, test):
        self._t0 = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test):
        self.timings = getattr(self, "timings", [])
        self.timings.append((time.perf_counter() - self._t0, test.id()))
        super().stopTest(test)


# Slow end-to-end suites skipped under --fast (still run in default, --repeat, and CI).
SLOW_CLASSES = {"TestBrowser", "TestPageHistoryAndFiles", "TestServeMenuSplitModels",
                "TestLauncherExitStatus", "TestLaunchpadLauncher"}


def collect(patterns: list, fast: bool = False) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    if patterns:
        loader.testNamePatterns = [p if "*" in p else f"*{p}*" for p in patterns]
    suite = loader.discover(str(HERE), pattern="test_*.py", top_level_dir=str(HERE))
    if not fast:
        return suite
    kept = [t for t in flatten(suite) if t.id().rsplit(".", 2)[-2] not in SLOW_CLASSES]
    return unittest.TestSuite(kept)


def flatten(suite) -> list:
    out = []
    for item in suite:
        out.extend(flatten(item) if isinstance(item, unittest.TestSuite) else [item])
    return out


def load_classes(path: str, patterns: list) -> unittest.TestSuite:
    """The test classes named in PATH (one `module.Class` per line), narrowed by -k like collect(). A parallel run
    hands each process such a file."""
    loader = unittest.TestLoader()
    if patterns:
        loader.testNamePatterns = [p if "*" in p else f"*{p}*" for p in patterns]
    names = [line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return loader.loadTestsFromNames(names)


def chunks(ids: list, jobs: int) -> list:
    """Split test ids into lists of whole classes (`module.Class`) for parallel processes. A class stays in one
    process (its setUpClass runs once). The known slow classes come first, each on its own; the rest are spread by
    test count over about three chunks per process, largest first, so a pool of `jobs` stays busy to the end."""
    counts: dict = {}
    for test_id in ids:
        name = test_id.rsplit(".", 1)[0]
        counts[name] = counts.get(name, 0) + 1
    slow = [name for name in counts if name.rsplit(".", 1)[-1] in SLOW_CLASSES]
    rest = sorted((name for name in counts if name not in slow), key=lambda n: -counts[n])
    bins: list = [[] for _ in range(max(1, 3 * jobs))]
    loads = [0] * len(bins)
    for name in rest:
        i = loads.index(min(loads))
        bins[i].append(name)
        loads[i] += counts[name]
    filled = sorted((b for b in bins if b), key=lambda b: -sum(counts[n] for n in b))
    return [[name] for name in slow] + filled


def worst(codes: list) -> int:
    """The exit code of a run made of parts: any failure (1) or empty part (2) is the run's."""
    return max(codes, default=0)


def run_parallel(args: argparse.Namespace) -> tuple:
    """Run the selected tests in args.jobs processes, one chunk of whole classes each (chunks()). Each process isolates
    its own state (main() -> isolate_user_state). A passing part prints one line; a failing one prints its output."""
    ids = [t.id() for t in flatten(collect(args.k, fast=args.fast))]
    if not ids:
        return 2, 0
    parts = chunks(ids, args.jobs)
    tmp = Path(tempfile.mkdtemp(prefix="launchpad-jobs-"))
    base = [sys.executable, str(Path(__file__).resolve())]
    for text in args.k:
        base += ["-k", text]
    base += (["--as", args.persona] if args.persona else []) + (["--failfast"] if args.failfast else [])
    base += ["--quiet"] if args.quiet else []
    env = dict(os.environ, PYTHONUTF8="1")

    def one(i: int) -> tuple:
        path = tmp / f"part{i}.txt"
        path.write_text("\n".join(parts[i]) + "\n", encoding="utf-8")
        t0 = time.perf_counter()
        done = subprocess.run(base + ["--classes", str(path)], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)
        return done.returncode, done.stdout + done.stderr, time.perf_counter() - t0

    codes = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(one, i): i for i in range(len(parts))}
            for future in concurrent.futures.as_completed(futures):
                i = futures[future]
                rc, output, took = future.result()
                codes.append(rc)
                label = parts[i][0] + (f" + {len(parts[i]) - 1} more" if len(parts[i]) > 1 else "")
                if rc or not args.quiet:
                    print(output)
                print(f"part {i + 1}/{len(parts)} {'ok' if rc == 0 else 'FAILED'} in {took:.0f}s: {label}", flush=True)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return worst(codes), len(ids)


def run_once(patterns: list, failfast: bool, quiet: bool, fast: bool = False, classes: str = "") -> tuple:
    suite = load_classes(classes, patterns) if classes else collect(patterns, fast=fast)
    count = suite.countTestCases()
    if count == 0:
        return 2, 0
    runner = unittest.TextTestRunner(verbosity=1 if quiet else 2, failfast=failfast, buffer=quiet,
                                     resultclass=TimedResult, stream=sys.stdout)
    result = runner.run(suite)
    slow = sorted(getattr(result, "timings", []), reverse=True)[:5]
    print("\nslowest: " + ", ".join(f"{t:.1f}s {i.rsplit('.', 2)[-2]}.{i.rsplit('.', 1)[-1]}" for t, i in slow))
    return (0 if result.wasSuccessful() else 1), count


def run_with_coverage(argv: list, minimum: int) -> int:
    try:
        import coverage  # noqa: F401
    except ImportError:
        print("coverage is not installed. Install the developer packages once, from the repository root:\n"
              "  uv pip install --python .venv --require-hashes -r launchpad/requirements.txt")
        return 2
    base = [sys.executable, "-m", "coverage"]
    env = dict(os.environ, COVERAGE_FILE=str(ROOT / ".coverage"))
    rc = subprocess.run(base + ["run", "--branch", f"--source={ROOT / 'utils'}", str(Path(__file__).resolve())] + argv,
                        cwd=str(ROOT), env=env).returncode
    report = subprocess.run(base + ["report", "-m"] + ([f"--fail-under={minimum}"] if minimum else []),
                            cwd=str(ROOT), env=env).returncode
    return rc or report


def parse_args(argv: list | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Run the local-ai-launchpad tests.")
    ap.add_argument("-k", action="append", default=[], metavar="TEXT", help="only tests whose name contains TEXT")
    ap.add_argument("--repeat", type=int, default=1, metavar="N", help="run the suite N times (flaky-test hunt)")
    ap.add_argument("--failfast", action="store_true")
    ap.add_argument("--fast", action="store_true", help="skip slow browser and launcher subprocess suites")
    ap.add_argument("--list", action="store_true", help="list the selected tests and exit")
    ap.add_argument("--quiet", "-q", action="store_true")
    ap.add_argument("--as", dest="persona", choices=sorted(PERSONAS), metavar="NAME",
                    help="pretend to be another machine (%s) so host-dependent tests fail here, not on CI" % ", ".join(sorted(PERSONAS)))
    ap.add_argument("--cov", action="store_true", help="measure coverage of utils/")
    ap.add_argument("--min", type=int, default=0, metavar="PCT", help="with --cov: fail below this percentage")
    ap.add_argument("--jobs", type=jobs_value, default=1, metavar="N",
                    help="run the test classes in N processes; auto: one per CPU, at most 8")
    ap.add_argument("--classes", default="", metavar="FILE", help=argparse.SUPPRESS)  # one part of a --jobs run
    args = ap.parse_args(argv)
    if args.repeat < 1:
        ap.error("--repeat must be at least 1")
    if args.jobs < 1:
        ap.error("--jobs must be at least 1, or auto")
    if args.jobs > 1 and args.cov:
        ap.error("--cov measures one process: run it without --jobs")
    return args


def jobs_value(text: str) -> int:
    return min(os.cpu_count() or 1, 8) if text == "auto" else int(text)


def git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def tree_state(root: Path) -> str | None:
    """The git tree of HEAD when the checkout has nothing uncommitted or untracked (ignored files do not count),
    else None: only then is "the code that was tested" a thing git can name."""
    status = git(root, "status", "--porcelain", "--untracked-files=all")
    if status is None or status:
        return None
    return git(root, "rev-parse", "HEAD^{tree}") or None


def record_path(root: Path) -> Path | None:
    """Inside .git (worktrees included), so the record is never committed and never shows in git status."""
    rel = git(root, "rev-parse", "--git-path", RECORD)
    return (Path(root) / rel) if rel else None


def record_mode(args: argparse.Namespace) -> str | None:
    """'full' or 'fast' for a run of the whole suite on this machine; None for a part of it (-k, --classes),
    another machine (--as), --list or the --cov parent (its child run records instead)."""
    if args.k or args.classes or args.persona or args.list or args.cov:
        return None
    return "fast" if args.fast else "full"


def record_tested(root: Path, mode: str, start: str | None = None) -> bool:
    """Write the record when the checkout is clean and still the tree the run started on."""
    tree = tree_state(root)
    path = record_path(root)
    if not tree or path is None or (start is not None and tree != start):
        return False
    data = {"tree": tree, "mode": mode, "python": platform.python_version(),
            "when": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    return True


def tested(root: Path) -> dict | None:
    """The record, when it names exactly the tree checked out now (clean); None otherwise."""
    tree = tree_state(root)
    path = record_path(root)
    if not tree or path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(data, dict) and data.get("tree") == tree and data.get("mode") in ("full", "fast")
    return data if ok else None


def child_args(args: argparse.Namespace) -> list:
    """The options to hand to the coverage child process, rebuilt from the parsed values so that any spelling
    the user typed (`--min 85`, `--min=85`, `-q`, `--repeat=2`) works. --cov and --min are for the parent."""
    out = ["--as", args.persona] if args.persona else []
    for text in args.k:
        out += ["-k", text]
    if args.repeat != 1:
        out += ["--repeat", str(args.repeat)]
    for flag, on in (("--failfast", args.failfast), ("--fast", args.fast), ("--list", args.list),
                     ("--quiet", args.quiet)):
        if on:
            out.append(flag)
    return out


def apply_persona(name: str):
    """Make platform.system() / platform.machine() report another machine. Returns a function that undoes it.
    LP_TEST_PERSONA is set so a test can tell it is running as a persona. sys.platform is left alone on purpose:
    the standard library (os.path, subprocess) needs the real value."""
    system, machine = PERSONAS[name]
    real = (platform.system, platform.machine, os.environ.get("LP_TEST_PERSONA"))
    platform.system, platform.machine = (lambda: system), (lambda: machine)
    os.environ["LP_TEST_PERSONA"] = name

    def undo() -> None:
        platform.system, platform.machine = real[0], real[1]
        if real[2] is None:
            os.environ.pop("LP_TEST_PERSONA", None)
        else:
            os.environ["LP_TEST_PERSONA"] = real[2]
    return undo


# Files the app writes for the user. A test that forgets to pin one must not overwrite the developer's own setup.
# LP_TRACE_URL is off: a test's chat must never reach the developer's own MLflow on 5055 (a test that wants traces
# points it at its own stand-in), and LP_TRACE_CONTENT is 0: a developer's own setting must not change what a test sees.
ISOLATED_VARS = ("STATE_FILE", "MODELS_DIR", "LP_RADAR_DIR", "LP_GUARD_LOG", "LP_APPS_DIR", "LP_TRACE_URL",
                 "LP_TRACE_CONTENT")
PROXY_VARS = ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
NO_PROXY_VARS = ("no_proxy", "NO_PROXY")


def isolate_user_state():
    """Point the app's state file, models folder and radar folder at a fresh temp dir, and isolate localhost
    from host proxy variables. Returns an undo function. Used here and by conftest.py for pytest."""
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="launchpad-tests-"))
    tracked = ISOLATED_VARS + PROXY_VARS + NO_PROXY_VARS
    before = {v: os.environ.get(v) for v in tracked}
    for var in PROXY_VARS:
        os.environ.pop(var, None)
    os.environ.update({"STATE_FILE": str(tmp / "state"), "MODELS_DIR": str(tmp / "models"),
                       "LP_RADAR_DIR": str(tmp / "radar"), "LP_GUARD_LOG": str(tmp / "guard.log"),
                       "LP_APPS_DIR": str(tmp / "apps"), "LP_TRACE_URL": "off", "LP_TRACE_CONTENT": "0",
                       "no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost"})

    def undo() -> None:
        for var, value in before.items():
            if value is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = value
        shutil.rmtree(tmp, ignore_errors=True)
    return undo


def main(argv: list | None = None) -> int:
    sys.path.insert(0, str(ROOT / "utils"))
    import term
    term.require_python()   # a pass on an unsupported Python means nothing
    args = parse_args(argv)
    if args.cov:
        return run_with_coverage(child_args(args), args.min)
    mode = record_mode(args)
    start = tree_state(REPO) if mode else None
    undo_state = isolate_user_state()
    undo_persona = lambda: None  # noqa: E731
    if args.persona:
        print(f"pretending to be {PERSONAS[args.persona][0]} {PERSONAS[args.persona][1]}")
        undo_persona = apply_persona(args.persona)
    try:
        rc = run_selected(args)
    finally:
        undo_persona()
        undo_state()
    if rc == 0 and mode and start and record_tested(REPO, mode, start):
        print(f"recorded: a {mode} run of tree {start[:12]} passed (the push hook will not run it again)")
    return rc


def run_selected(args: argparse.Namespace) -> int:
    warnings.simplefilter("default")
    for category in (SyntaxWarning, FutureWarning):
        warnings.simplefilter("error", category)
    warnings.filterwarnings("error", message="invalid escape", category=DeprecationWarning)
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(ROOT / "utils"))

    if args.list:
        names = [t.id() for t in flatten(collect(args.k, fast=args.fast))]
        print("\n".join(names))
        return 0 if names else 2
    worst, total = 0, 0
    for n in range(1, args.repeat + 1):
        if args.repeat > 1:
            print(f"\n=== run {n} of {args.repeat} ===")
        if args.jobs > 1 and not args.classes:
            rc, count = run_parallel(args)
        else:
            rc, count = run_once(args.k, args.failfast, args.quiet, fast=args.fast, classes=args.classes)
        total += count
        worst = max(worst, rc)
        if rc and args.failfast:
            break
    print(f"\n{'PASS' if worst == 0 else 'FAIL'}: {total} test runs ({args.repeat} x suite)")
    return worst


if __name__ == "__main__":
    sys.exit(main())
