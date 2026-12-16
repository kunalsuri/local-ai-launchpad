"""local-ai-launchpad: launchpad.bat's dispatcher. Python standard library only.

    launchpad.bat [WORD] [ARGUMENTS...]   ->   .venv's python dispatch.py %*

cmd.exe splits %2 .. %9 again at "=", "," and ";" and has no %10, so launchpad.bat passes every argument whole (%*)
and this picks the tool from the first word, as launchpad.sh does with "$@": TOOLS is launchpad.sh's list (a test keeps
the two the same). No word, or one that is not in TOOLS, opens the setup page with every argument passed on. The tool
runs in this process, so its exit status is the launcher's (rule 7).
"""
import runpy
import sys
from pathlib import Path

TOOLS = {"serve": "serve.py", "setup": "model_setup.py", "radar": "hf_radar.py", "detect": "detect_tools.py",
         "app": "external_apps.py"}
UTILS = Path(__file__).resolve().parent.parent.parent / "utils"


def plan(argv: list) -> tuple:
    """-> (the tool's file name in utils/, its arguments). The word is matched in any case, as cmd's `if /i` did."""
    if argv and argv[0].lower() in TOOLS:
        return TOOLS[argv[0].lower()], list(argv[1:])
    return "model_setup.py", ["--ui"] + list(argv)


def main(argv: list) -> None:
    tool, args = plan(argv)
    script = UTILS / tool
    sys.argv = [str(script)] + args
    sys.path.insert(0, str(UTILS))                   # as `python utils/<tool>` would: its sibling modules import
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1:])
