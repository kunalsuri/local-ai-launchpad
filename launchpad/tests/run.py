#!/usr/bin/env python3
"""The one way to run the tests, on every OS (same command locally and in CI). Standard library only.

  python tests/run.py                  run everything
  python tests/run.py -k ollama        only tests whose name contains 'ollama' (repeatable)
  python tests/run.py --fast           skip slow browser and launcher subprocess suites (fast TDD loop)
  python tests/run.py --repeat 5       run the whole suite 5 times; any failure fails (finds flaky tests)
  python tests/run.py --shuffle SEED   run in another order, the same for the same SEED (finds tests that need each other)
  python tests/run.py --failfast       stop at the first failure
  python tests/run.py --list           print the tests that would run, run nothing
  python tests/run.py --as mac         pretend to be an Apple Silicon Mac (also: mac-intel, linux, linux-arm)
  python tests/run.py --cov            measure line+branch coverage of utils/ (needs the packages in tests/README.md, Coverage)
  python tests/run.py --cov --min 90   ... and fail if coverage is below 90 %
  python tests/run.py --jobs auto      run the test classes in parallel processes (or --jobs N)

Exit code: 0 all passed, 1 a test failed, 2 nothing ran or bad usage (zero tests is never a pass).
Syntax warnings, invalid escape sequences and FutureWarnings are errors here: they can hide real bugs.
A test also fails for what it did not see (WatchedResult): an exception in a background thread or in a server's handler, a
way out to the internet, a changed environment variable. One that hangs ends the run and shows every thread.
It refuses a Python older than utils/term.py MIN_PYTHON before running anything.

A passing run of the whole suite (or of --fast) on this machine, started and ended on a checkout with nothing
uncommitted or untracked, records the git tree it tested in .git/launchpad-tested.json. The push hook
(.claude/hooks/pre_push_gate.py) reads it and does not run the tests again for that exact tree.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import faulthandler
import json
import os
import platform
import random
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:                                   # python -I and the push hook leave it out
    sys.path.insert(0, str(HERE))
import faults  # noqa: E402
ROOT = HERE.parent
REPO = ROOT.parent
RECORD = "launchpad-tested.json"
# Machines the suite can pretend to be (--as NAME). No Windows persona: ctypes.windll and winreg cannot be faked on
# another OS, and CI already runs the real thing on windows-latest.
PERSONAS = {"mac": ("Darwin", "arm64"), "mac-intel": ("Darwin", "x86_64"),
            "linux": ("Linux", "x86_64"), "linux-arm": ("Linux", "aarch64")}


# What went wrong out of a test's sight since it started. The hooks below write here; WatchedResult reads it.
_silent: list = []
HANG_SECONDS = 300      # one test: the slowest took 51 s on CI (a real browser), and a CI job may take 20 or 30 minutes


def _no_internet(event: str, args: tuple) -> None:
    """An audit hook: a TCP connection or a name lookup that leaves this computer is refused, and noted, because code
    under test may swallow the error. A UDP connect sends nothing (it asks the system for a route)."""
    if event == "socket.connect":
        sock, address = args
        host = address[0] if isinstance(address, tuple) and sock.type != socket.SOCK_DGRAM else ""
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        host = args[0].decode("ascii", "replace") if isinstance(args[0], bytes) else args[0] or ""
    else:
        return
    if host and host not in ("localhost", "::1", "0.0.0.0", "::", socket.gethostname()) and not host.startswith("127."):
        _silent.append(f"tried to reach {host}: a test may not leave this computer")
        raise OSError(f"tests may not reach {host}")


class WatchedResult(unittest.TextTestResult):
    """Times each test, and fails it for what it did not see: an exception in a background thread, in a server's handler or
    in a finalizer, a way out to the internet, a changed environment variable or working folder. A test that hangs ends
    the process with a traceback of every thread. The stand-in servers a test starts report their own faults through a file
    (faults.watch_program); no other program is watched.

    A fault between two tests (setUpClass, a thread or a finalizer that is late) is put on the next one, whose message says
    that it can come from before it. What a class leaves in the environment is known only at the end of the run."""

    def startTestRun(self):
        super().startTestRun()
        self.timings = []
        self._at_start = dict(os.environ)
        _silent.clear()
        self._programs = os.environ.get(faults.VARIABLE)
        self._read_to = os.path.getsize(self._programs) if self._programs and os.path.exists(self._programs) else 0
        self._limit_time()
        if not getattr(sys, "_lp_no_internet", False):          # an audit hook cannot be removed: one per process
            sys.addaudithook(_no_internet)
            sys._lp_no_internet = True
        self._unwatch = faults.watch(_silent.append)

    def stopTestRun(self):
        faulthandler.cancel_dump_traceback_later()
        if left := self._changed(self._at_start):
            _silent.append(f"a test class left these environment variables changed: {left}")
        self._read_programs()
        if _silent:
            self._setupStdout()                                 # as unittest does for a setUpClass that fails (--quiet)
            self._fail(unittest.suite._ErrorHolder("the_end_of_the_run"))
            self._restoreStdout()
        self._unwatch()
        super().stopTestRun()

    def _read_programs(self) -> None:
        """What the stand-in servers wrote since the last look. The file is only read on: one of them can be writing."""
        try:
            with open(self._programs or "", "rb") as f:
                f.seek(self._read_to)
                new = f.read()
        except FileNotFoundError:                               # no fault yet
            return
        self._read_to += len(new)
        if new:
            _silent.append("a program that a test started had a fault: " + new.decode("utf-8", "replace"))

    @staticmethod
    def _limit_time() -> None:
        """Start the count again: at the start of the run and of each test, and after each test (for the next setUpClass)."""
        faulthandler.dump_traceback_later(HANG_SECONDS, exit=True, file=sys.__stderr__)

    @staticmethod
    def _changed(before: dict) -> str:
        """The names only: a value can be a secret."""
        return ", ".join(sorted(k for k in before.keys() | os.environ.keys() if before.get(k) != os.environ.get(k)))

    def _fail(self, test) -> None:
        said = "not seen by the test itself, in it or just before it:\n" + "\n".join(_silent)
        _silent.clear()
        self.addError(test, (AssertionError, AssertionError(said), None))

    def startTest(self, test):
        self._before = dict(os.environ), os.getcwd()
        self._limit_time()
        super().startTest(test)
        self._t0 = time.perf_counter()

    def stopTest(self, test):
        self.timings.append((time.perf_counter() - self._t0, test.id()))
        self._limit_time()
        env, folder = self._before
        if left := self._changed(env):
            _silent.append(f"left these environment variables changed for the next test: {left}")
            os.environ.clear()
            os.environ.update(env)
        try:
            moved = os.getcwd() != folder
        except OSError:                                         # the folder it went to is deleted
            moved = True
        if moved:
            _silent.append("left another working folder for the next test")
            os.chdir(folder)
        self._read_programs()
        if _silent:
            self._fail(test)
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


def shuffled(suite, seed: str) -> unittest.TestSuite:
    """The tests in the order this seed gives (no seed: as they are): the classes, and the tests in each. A class stays
    whole, so its setUpClass runs once."""
    if not seed:
        return suite
    classes: dict = {}
    for test in flatten(suite):
        classes.setdefault(test.id().rsplit(".", 1)[0], []).append(test)
    rng, names = random.Random(seed), sorted(classes)
    rng.shuffle(names)
    for name in names:
        classes[name].sort(key=lambda t: t.id())
        rng.shuffle(classes[name])
    return unittest.TestSuite(test for name in names for test in classes[name])


def order_seed(seed: str, run: int) -> str:
    """Each run of --repeat has an order of its own; `--shuffle SEED/3` gives that of the third one again."""
    return f"{seed}/{run}" if seed and run > 1 else seed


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


def run_part(cmd: list, output: Path, env: dict) -> tuple:
    """-> (exit code, what it printed). Into a file, not a pipe: a server that a hanging test left behind holds the pipe
    open, and waiting for its end is waiting for that server."""
    with open(output, "wb") as out:
        status = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, env=env).returncode
    return status, output.read_text(encoding="utf-8", errors="replace")


def run_parallel(args: argparse.Namespace, seed: str = "") -> tuple:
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
    base += (["--quiet"] if args.quiet else []) + (["--shuffle", seed] if seed else [])
    env = dict(os.environ, PYTHONUTF8="1")

    def one(i: int) -> tuple:
        path = tmp / f"part{i}.txt"
        path.write_text("\n".join(parts[i]) + "\n", encoding="utf-8")
        t0 = time.perf_counter()
        status, output = run_part(base + ["--classes", str(path)], tmp / f"part{i}.out", env)
        return status, output, time.perf_counter() - t0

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


def run_once(patterns: list, failfast: bool, quiet: bool, fast: bool = False, classes: str = "", seed: str = "") -> tuple:
    suite = shuffled(load_classes(classes, patterns) if classes else collect(patterns, fast=fast), seed)
    count = suite.countTestCases()
    if count == 0:
        return 2, 0
    runner = unittest.TextTestRunner(verbosity=1 if quiet else 2, failfast=failfast, buffer=quiet,
                                     resultclass=WatchedResult, stream=sys.stdout)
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
    # not those of a coverage run that started this one: they would make the children below report to it
    env = {k: v for k, v in os.environ.items() if k not in ("COVERAGE_PROCESS_CONFIG", "COVERAGE_PROCESS_START")}
    # The child processes a test starts (serve.py, the guard) write a data file each. All of them, the config too, go in a
    # folder of this run only, so none is left in the checkout and a killed run leaves nothing for the next one to read.
    with tempfile.TemporaryDirectory(prefix="launchpad-cov-", ignore_cleanup_errors=True) as tmp:
        rcfile = f"--rcfile={Path(tmp) / 'coveragerc'}"
        # subprocess: measure Python children that inherit the environment. sigterm: one stopped with SIGTERM saves too.
        (Path(tmp) / "coveragerc").write_text("[run]\npatch = subprocess\nsigterm = true\n", encoding="utf-8")
        env["COVERAGE_FILE"] = str(Path(tmp) / ".coverage")
        rc = subprocess.run(base + ["run", rcfile, "--branch", f"--source={ROOT / 'utils'}",
                                    str(Path(__file__).resolve())] + argv, cwd=str(ROOT), env=env).returncode
        env["COVERAGE_FILE"] = str(ROOT / ".coverage")
        combined = subprocess.run(base + ["combine", rcfile, "--quiet", tmp], cwd=str(ROOT), env=env).returncode
        if combined:                                            # no data: an older .coverage must not be reported
            return rc or combined
        report = subprocess.run(base + ["report", rcfile, "-m"] + ([f"--fail-under={minimum}"] if minimum else []),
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
    ap.add_argument("--shuffle", default="", metavar="SEED",
                    help="run the tests in the order this seed gives (finds a test that needs another one to run first)")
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
    """auto: two processes per CPU, at most 8. Most tests wait for a server or a browser: on a 4-core Linux
    container the full run took 102 s with eight processes and 203 s with four, and the CPU was about 61 % busy with eight."""
    return min(2 * (os.cpu_count() or 1), 8) if text == "auto" else int(text)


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
    if args.shuffle:
        out += ["--shuffle", args.shuffle]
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
                 "LP_TRACE_CONTENT", faults.VARIABLE)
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
                       faults.VARIABLE: str(tmp / "faults"),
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
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")       # a failure may name a character this terminal cannot show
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
        names = [t.id() for t in flatten(shuffled(collect(args.k, fast=args.fast), args.shuffle))]
        print("\n".join(names))
        return 0 if names else 2
    worst, total = 0, 0
    for n in range(1, args.repeat + 1):
        if args.repeat > 1:
            print(f"\n=== run {n} of {args.repeat} ===")
        seed = order_seed(args.shuffle, n)
        if args.jobs > 1 and not args.classes:
            rc, count = run_parallel(args, seed)
        else:
            rc, count = run_once(args.k, args.failfast, args.quiet, fast=args.fast, classes=args.classes, seed=seed)
        total += count
        worst = max(worst, rc)
        if rc and args.failfast:
            break
    print(f"\n{'PASS' if worst == 0 else 'FAIL'}: {total} test runs ({args.repeat} x suite)")
    return worst


if __name__ == "__main__":
    sys.exit(main())
