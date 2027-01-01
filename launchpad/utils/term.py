"""Terminal output: the colour switch (Style), the two print helpers and the size text of a download.

Standard library only, imports nothing local, so a lower layer (downloads.py) can say what it did on the terminal in
the same words and colours as the wizard without importing model_setup. model_setup re-exports every name here.
"""
from __future__ import annotations

import os
import platform
import sys

MIN_PYTHON = (3, 14)   # the one place the minimum is written; every program with a command line checks it
VERSION = "0.1.0"      # the one place the version is written; --version prints it and CHANGELOG.md starts with it


def require_python(version=None) -> None:
    """Exit with the version and a way to get the right one when this Python is older than MIN_PYTHON."""
    version = tuple(version or sys.version_info[:3])
    if version[:2] < MIN_PYTHON:
        need = ".".join(map(str, MIN_PYTHON))
        sys.exit(f"local-ai-launchpad needs Python {need} or newer; this is Python {'.'.join(map(str, version))}.\n"
                 f"Install it:  uv python install {need}   (or download Python from python.org)")


class Style:
    on = False
    B = D = R = ORANGE = GREEN = YELLOW = RED = ""


def init_style(stream=None) -> None:
    stream = stream or sys.stdout
    on = bool(getattr(stream, "isatty", lambda: False)()) and "NO_COLOR" not in os.environ
    if on and platform.system() == "Windows":   # turn on ANSI colours in the Windows console
        try:
            import ctypes
            k = ctypes.windll.kernel32
            h = k.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            k.GetConsoleMode(h, ctypes.byref(mode))
            k.SetConsoleMode(h, mode.value | 0x0004)
        except Exception:
            on = False
    Style.on = on
    Style.B, Style.D, Style.R = ("\033[1m", "\033[2m", "\033[0m") if on else ("", "", "")
    Style.ORANGE, Style.GREEN, Style.YELLOW, Style.RED = (
        ("\033[38;5;208m", "\033[32m", "\033[33m", "\033[31m") if on else ("", "", "", ""))


def say(msg: str = "") -> None:
    print(msg)


def err(msg: str) -> None:
    print(msg, file=sys.stderr)


def launchpad_launcher(system: str, word: str = "") -> str:
    """The one launcher (it opens the setup page), spelled for this OS: macOS and Linux run the .sh, Windows the .bat.
    `word` is what to run instead (serve, setup, radar, detect). setup_common.launcher gives the same words; this module
    cannot import it (layers)."""
    script = "launchpad.bat" if system == "Windows" else "./launchpad.sh"
    return f"{script} {word}" if word else script


def install_llama_line(system: str | None = None) -> str:
    """The one sentence every terminal message and launcher uses when llama.cpp is missing. It claims no more than the
    setup page does: llamaButton() (ui/setup/index.html) renders the Install llama.cpp button only when
    llama_install.offer() says download or brew (macOS without Homebrew, or an unknown chip, gets the steps instead),
    so the sentence never tells you to press it. utils/serve.py uses it."""
    return ("The setup page installs llama.cpp where it can, or shows the steps: run "
            f"{launchpad_launcher(system or platform.system())} "
            "(it offers an Install llama.cpp button when it can install it here).")


def human_size(n: int) -> str:
    return f"{n / 1073741824:.1f} GB" if n >= 1073741824 else f"{n // 1048576} MB"
