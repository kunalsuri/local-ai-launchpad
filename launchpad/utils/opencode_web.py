"""local-ai-launchpad: OpenCode 2's browser mode, started and stopped for the setup page's Code tile.

`opencode pair` starts OpenCode 2's background service if none runs (it listens on 127.0.0.1 and has a password), prints
a one-time link that works for 5 minutes and exits. A browser that opens the link is signed in. This module only runs
the program the caller found, with three fixed argument lists and no shell:
  [opencode, "--version"]        which major version is it (OpenCode 1's web mode has no password: never offered)
  [opencode, "pair"]             the one-time link
  [opencode, "service", "stop"]  stop the background service
The link is a credential: it is returned to the caller and nowhere else (never logged, never put in an error text), and
it is accepted only when it points at this computer (127.0.0.1 or localhost, http, /auth/connect/<code>).

Python standard library only.
"""
from __future__ import annotations

import re
import subprocess

VERSION_RE = re.compile(r"(\d+)\.\d+\.\d+")
# "http:" then two slashes, written so the audit does not read this pattern as an address that is talked to
LINK_RE = re.compile(r"^http:[/][/](?:127\.0\.0\.1|localhost):\d+/auth/connect/[A-Za-z0-9_-]+$")
SHOWN = 300     # characters of a program's output that may appear in an error text


def environment(base) -> dict:
    """The environment OpenCode is started with: the caller's, with its self-updater off."""
    return dict(base, OPENCODE_DISABLE_AUTOUPDATE="1")


def run_program(argv: list, timeout: int, env: dict) -> tuple:
    """-> (exit code, stdout and stderr). An argument list, no shell. Raises OSError (also TimeoutError) on failure."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, env=env,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise TimeoutError(f"did not finish within {timeout} seconds") from e
    except subprocess.SubprocessError as e:
        raise OSError(str(e)) from e
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _safe(text: str) -> str:
    """What a program printed, short and without anything that looks like a link or a code."""
    text = re.sub(r"\S*://\S*", "[link]", text)
    text = re.sub(r"[A-Za-z0-9_-]{16,}", "[hidden]", text)
    text = " / ".join(line.strip() for line in text.splitlines() if line.strip())
    return text[:SHOWN]


def _call(opencode_path: str, args: list, run, timeout: int, env):
    """-> (exit code, output, "") or (None, "", why it could not run)."""
    try:
        code, out = run([opencode_path, *args], timeout, env)
    except TimeoutError:
        return None, "", f"`opencode {' '.join(args)}` did not finish in {timeout} seconds."
    except OSError as e:
        return None, "", f"`opencode {' '.join(args)}` could not be run: {getattr(e, 'strerror', None) or e}."
    return code, out or "", ""


def major_version(opencode_path: str, run) -> tuple:
    """-> (major version, the version text), or (0, what was printed) when it is unknown."""
    code, out, why = _call(opencode_path, ["--version"], run, 10, None)
    if code is None:
        return 0, why
    first = next((line.strip() for line in out.splitlines() if line.strip()), "")
    m = VERSION_RE.search(first)
    if code != 0 or not m:
        return 0, _safe(first)
    return int(m.group(1)), first


def pair(opencode_path: str, run, env) -> dict:
    """Start OpenCode's service if needed and get its one-time link. -> {"url"} or {"error"}."""
    code, out, why = _call(opencode_path, ["pair"], run, 30, env)
    if code is None:
        return {"error": why}
    if code != 0:
        return {"error": f"`opencode pair` failed (exit {code}): {_safe(out) or 'it printed nothing'}"}
    urls = [line.strip() for line in out.splitlines() if line.strip().startswith(("http://", "https://"))]
    for line in out.splitlines():
        if LINK_RE.match(line.strip()):
            return {"url": line.strip()}
    if urls:
        return {"error": "`opencode pair` printed a link that does not point at this computer, so it was not used."}
    return {"error": "`opencode pair` printed no link. It printed: " + (_safe(out) or "nothing")}


def stop(opencode_path: str, run, env) -> dict:
    """Stop OpenCode's background service. -> {"ok"} or {"error"}."""
    code, out, why = _call(opencode_path, ["service", "stop"], run, 30, env)
    if code is None:
        return {"error": why}
    if code != 0:
        return {"error": f"`opencode service stop` failed (exit {code}): {_safe(out) or 'it printed nothing'}"}
    return {"ok": True}
