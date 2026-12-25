#!/usr/bin/env python3
"""Copy the agent skills to where Claude Code looks for them. A developer tool: standard library only.

The skills are written once, in .agents/skills/, the folder that tools share. Claude Code reads .claude/skills/ only, so
each file is copied there byte for byte, as a real file (a symbolic link needs extra rights on Windows). A file there
with no source is reported and never deleted: it can be the user's own git-ignored skill. A link in a skill must resolve from both folders: write ../../../.agents/reference/ci.md, not
../../reference/ci.md. From the repository root, run:

    python launchpad/tools/skills_sync.py            # write the copies; exit 1 if something is left to do by hand
    python launchpad/tools/skills_sync.py --check    # change nothing; exit 1 if it differs from the sources

tests/test_harness.py fails when a copy has drifted. .gitignore names each copy: a new skill needs its lines there.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / ".agents" / "skills"
COPIES = REPO / ".claude" / "skills"


def files(base: Path) -> list:
    """The files under base as relative posix paths; a symbolic link counts as a file and is never followed."""
    out = []
    for here, folders, names in base.walk():
        links = [f for f in folders if (here / f).is_symlink()]
        folders[:] = [f for f in folders if f != "__pycache__" and f not in links]
        out += [(here / n).relative_to(base).as_posix() for n in names + links]
    return sorted(out)


def differences() -> "tuple[list, list]":
    """(copies to write, files with no source), as relative paths."""
    wanted = files(SOURCE)
    there = files(COPIES)
    write = [r for r in wanted if r not in there or (COPIES / r).is_symlink()
             or (COPIES / r).read_bytes() != (SOURCE / r).read_bytes()]
    # A linked folder where a copy's folder belongs is not an extra file: writing the copy replaces the link.
    extra = [r for r in there if r not in wanted
             and not ((COPIES / r).is_symlink() and any(w.startswith(r + "/") for w in wanted))]
    return write, extra


def drift() -> list:
    """What differs, one line each: [] when the copies are the sources."""
    if COPIES.is_symlink():
        return [".claude/skills is a symbolic link: nothing is written through it. Remove the link by hand."]
    write, extra = differences()
    out = [f".claude/skills/{r} is missing or differs from .agents/skills/{r}" for r in write]
    out += [f".claude/skills/{r} has no source in .agents/skills/: remove it by hand, or move a personal skill "
            "to ~/.claude/skills/" for r in extra]
    return out


def sync() -> None:
    """Write the missing and changed copies. Nothing is deleted except a link that stands where a copy belongs."""
    if COPIES.is_symlink():
        return
    for rel in differences()[0]:
        path = COPIES
        for part in Path(rel).parts:
            path /= part
            if path.is_symlink():
                path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((SOURCE / rel).read_bytes())
        print(f"updated .claude/skills/{rel}")


def main(argv: list) -> int:
    if "--check" not in argv:
        sync()
    problems = drift()
    for p in problems:
        print(p, file=sys.stderr)
    if problems and "--check" in argv:
        print("run python launchpad/tools/skills_sync.py", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
