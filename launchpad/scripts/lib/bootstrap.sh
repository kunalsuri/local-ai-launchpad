#!/usr/bin/env bash
# local-ai-launchpad bootstrap (macOS and Linux). `source` it: it sets PY to the project's own Python and returns 0, or
# says what is missing and returns 1 (callers write `. bootstrap.sh || exit 1`). It never uses a Python found on the
# system: the interpreter is the one uv installs under <project>/.python, and the packages in launchpad/requirements.txt go into
# <project>/.venv. Every start checks three things and fixes only what is missing:
#   1. uv is on PATH (the one tool that must come from outside the project)
#   2. .venv exists and was built from the project's own Python 3.14 (launchpad/scripts/lib/venv_check.py)
#   3. requirements.txt is installed in it, every package at one version and checked against its hash (--require-hashes;
#      uv pip install is a quick no-op when it already is). requirements.txt is made from requirements.in with uv pip compile.
# Steps 2 and 3 run under a lock, the folder <project>/.venv.lock (mkdir is atomic on every OS): two starts at once in
# one project (two terminals, a test run beside a start) would otherwise run `uv venv --clear` under each other, and one
# would install into a .venv the other had just deleted. A start that finds the lock taken says so and waits, then looks
# again: the other start has usually built it. The lock holds the process id of its owner (the file `pid`). A lock whose
# owner is gone (a crash, kill -9) is removed with a message; one whose owner is alive is waited for up to about ten
# minutes (the first setup downloads Python), then the start stops and says how to remove the folder by hand. It is
# never removed on a guess about a live owner. Portable to macOS bash 3.2: no flock, no wait -n, no mapfile.

# bash only: another shell (dash, which `sh` is on Debian and Ubuntu) has no BASH_SOURCE, and the project folder would
# come out wrong (/), so that uv would build and clear a .venv outside the project. Refuse before any folder is worked out.
if [ -z "${BASH_VERSION:-}" ]; then
  echo "local-ai-launchpad needs bash: start it with  bash launchpad.sh  or  ./launchpad.sh  (not with sh). Nothing was started."
  return 1
fi
LP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
if [ ! -f "$LP_ROOT/launchpad/scripts/lib/bootstrap.sh" ]; then
  echo "local-ai-launchpad could not find its own folder (it worked out $LP_ROOT). Nothing was started."
  return 1
fi
PY="$LP_ROOT/.venv/bin/python"
export UV_PYTHON_INSTALL_DIR="$LP_ROOT/.python" UV_MANAGED_PYTHON=1
unset UV_PYTHON VIRTUAL_ENV

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is needed to set up this project's own Python 3.14 and its packages, and it was not found."
  echo "Install it:  macOS: brew install uv   Linux or any OS: curl -LsSf https://astral.sh/uv/install.sh | sh   (https://docs.astral.sh/uv/getting-started/installation/)"
  echo "Then open a NEW terminal and start this again."
  return 1
fi

_lp_have_lock=""
_lp_unlock() {
  if [ -n "$_lp_have_lock" ]; then
    _lp_have_lock=""
    rm -rf "$LP_ROOT/.venv.lock"
  fi
}

_lp_lock() {
  _lp_lockdir="$LP_ROOT/.venv.lock"
  _lp_tries=0
  _lp_said=""
  while ! mkdir "$_lp_lockdir" 2>/dev/null; do
    _lp_owner="$(cat "$_lp_lockdir/pid" 2>/dev/null)"
    if [ -n "$_lp_owner" ] && ! kill -0 "$_lp_owner" 2>/dev/null; then
      # Take it away only if it is still that same dead owner's, so two waiters do not remove each other's new lock.
      if [ "$(cat "$_lp_lockdir/pid" 2>/dev/null)" = "$_lp_owner" ]; then
        echo "  Removing the lock $_lp_lockdir, left by a start that is no longer running (process $_lp_owner) ..."
        rm -rf "$_lp_lockdir"
      fi
      continue
    fi
    if [ -z "$_lp_said" ]; then
      echo "  Waiting for another start in $LP_ROOT to finish setting up the project's Python (the first one downloads it) ..."
      _lp_said=1
    fi
    _lp_tries=$((_lp_tries + 1))
    if [ "$_lp_tries" -ge "${LP_LOCK_TRIES:-2400}" ]; then
      echo "Another start has held $_lp_lockdir for a long time. If no other start is running, remove the folder $_lp_lockdir and start again. Nothing was started."
      return 1
    fi
    sleep 0.25
  done
  _lp_have_lock=1
  echo "$$" > "$_lp_lockdir/pid"
  trap _lp_unlock EXIT
  trap '_lp_unlock; exit 130' INT
  trap '_lp_unlock; exit 143' TERM
  return 0
}

_lp_setup() {
  if ! { [ -x "$PY" ] && "$PY" "$LP_ROOT/launchpad/scripts/lib/venv_check.py" "$LP_ROOT" >/dev/null 2>&1; }; then
    echo "  Setting up the project's own Python 3.14 in $LP_ROOT (the first start needs the network) ..."
    uv python install --no-bin 3.14 && uv venv --clear --managed-python --python 3.14 "$LP_ROOT/.venv" || {
      echo "Setup of the project's Python failed (see the lines above). Nothing was started."; return 1; }
  fi
  uv pip install --python "$PY" --quiet --require-hashes -r "$LP_ROOT/launchpad/requirements.txt" || {
    echo "Setup of the project's Python failed (see the lines above). Nothing was started."; return 1; }
  return 0
}

_lp_lock || return 1
_lp_setup
_lp_rc=$?
_lp_unlock
trap - EXIT INT TERM
[ "$_lp_rc" -eq 0 ] || return 1
echo "  Python $("$PY" -c 'import sys; print(sys.version.split()[0])') (project .venv), requirements.txt installed"
return 0
