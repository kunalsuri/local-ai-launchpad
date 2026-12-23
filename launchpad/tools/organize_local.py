"""One-time upgrade for a stopped Launchpad checkout. Preview by default, pass --apply to move the files."""
import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ".launchpad-guard.log"
STATE = ".launchpad-state"


def plan(root: Path) -> list:
    groups = [
        ("config", [".hardware.env", ".system.env", ".launchpad-models.ini"]),
        ("config", [STATE, STATE + ".lock", STATE + ".download.lock", STATE + ".compare.lock",
                    STATE + ".votes.json", STATE + ".votes.json.lock",
                    *(f"{STATE}.serve.{n}.lock" for n in range(16))]),
        ("logs", [LOG + suffix for suffix in ("", ".key", ".tip", ".lock", ".alerts", ".alerts.1",
                                               ".1", ".2", ".3", ".rotating", ".new", ".tip.tmp")]),
    ]
    moves = []
    for directory, names in groups:
        dest = root / directory
        if dest.is_symlink() or dest.is_junction():
            raise OSError(f"{dest} must be a local directory, not a link.")
        sources = [root / name for name in names if os.path.lexists(root / name)]
        if not sources:
            continue
        if names[0] in (STATE, LOG) and any(os.path.lexists(dest / name) for name in names):
            raise FileExistsError(f"Cannot combine two sets of {names[0]} files. Check {dest} first.")
        for src in sources:
            if src.is_symlink() or not src.is_file():
                raise OSError(f"Expected a regular file at {src}.")
            target = dest / src.name
            if os.path.lexists(target):
                raise FileExistsError(f"Will not overwrite {target}.")
            moves.append((src, target))
    return moves


def move(moves: list) -> None:
    moved = []
    try:
        for src, dst in moves:
            dst.parent.mkdir(mode=0o700, exist_ok=True)
            if os.path.lexists(dst):
                raise FileExistsError(f"Will not overwrite {dst}.")
            src.rename(dst)
            moved.append((src, dst))
    except BaseException:
        for src, dst in reversed(moved):
            if os.path.lexists(src):
                raise FileExistsError(f"Could not roll back. Check {src} and {dst} before restarting.")
            dst.rename(src)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Move files after stopping all launchers and downloads.")
    args = parser.parse_args()
    if os.environ.get("STATE_FILE") or os.environ.get("LP_GUARD_LOG"):
        parser.error("Custom storage is configured. Leave those files at their configured locations.")
    try:
        moves = plan(ROOT)
        if not moves:
            print("No legacy files found.")
            return
        for src, dst in moves:
            print(f"{src.name} -> {dst.relative_to(ROOT)}")
        if args.apply:
            move(moves)
            print("Files moved.")
        else:
            print("Preview only. Stop Launchpad and all downloads before running again with --apply.")
    except OSError as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
