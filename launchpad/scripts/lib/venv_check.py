"""Exit 0 only when this interpreter is the project's own: Python 3.14 or newer, living in <project>/.venv, built from
the Python that uv installed under <project>/.python (never one found on the system).

Run by the bootstrap with the venv's Python, so there is nothing else to import: standard library only.
Usage: <venv python> scripts/lib/venv_check.py <project root>
"""
import os
import sys

MIN_PYTHON = (3, 14)   # the same minimum as utils/term.py MIN_PYTHON; tests/test_harness.py checks they agree


def inside(path: str, folder: str) -> bool:
    path, folder = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(folder))
    return path == folder or path.startswith(folder + os.sep)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    root = argv[1]
    if sys.version_info[:2] < MIN_PYTHON:
        return 1
    if not inside(sys.prefix, os.path.join(root, ".venv")):
        return 1
    return 0 if inside(sys.base_prefix, os.path.join(root, ".python")) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
