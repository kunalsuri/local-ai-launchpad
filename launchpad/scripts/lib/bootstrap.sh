#!/usr/bin/env bash
# local-ai-launchpad bootstrap (macOS and Linux). `source` it: it sets PY to the project's own Python and returns 0, or
# says what is missing and returns 1 (callers write `. bootstrap.sh || exit 1`). It never uses a Python found on the
# system: the interpreter is the one uv installs under <project>/.python, and the packages in launchpad/requirements.txt go into
# <project>/.venv. Every start checks three things and fixes only what is missing:
#   1. uv is on PATH (the one tool that must come from outside the project)
#   2. .venv exists and was built from the project's own Python 3.14 (launchpad/scripts/lib/venv_check.py)
#   3. requirements.txt is installed in it, every package at one version and checked against its hash (--require-hashes;
#      uv pip install is a quick no-op when it already is). requirements.txt is made from requirements.in with uv pip compile.

LP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PY="$LP_ROOT/.venv/bin/python"
export UV_PYTHON_INSTALL_DIR="$LP_ROOT/.python" UV_MANAGED_PYTHON=1
unset UV_PYTHON VIRTUAL_ENV

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is needed to set up this project's own Python 3.14 and its packages, and it was not found."
  echo "Install it:  macOS: brew install uv   Linux or any OS: curl -LsSf https://astral.sh/uv/install.sh | sh   (https://docs.astral.sh/uv/getting-started/installation/)"
  echo "Then open a NEW terminal and start this again."
  return 1
fi

if ! { [ -x "$PY" ] && "$PY" "$LP_ROOT/launchpad/scripts/lib/venv_check.py" "$LP_ROOT" >/dev/null 2>&1; }; then
  echo "  Setting up the project's own Python 3.14 in $LP_ROOT (the first start needs the network) ..."
  uv python install --no-bin 3.14 && uv venv --clear --managed-python --python 3.14 "$LP_ROOT/.venv" || {
    echo "Setup of the project's Python failed (see the lines above). Nothing was started."; return 1; }
fi

uv pip install --python "$PY" --quiet --require-hashes -r "$LP_ROOT/launchpad/requirements.txt" || {
  echo "Setup of the project's Python failed (see the lines above). Nothing was started."; return 1; }
echo "  Python $("$PY" -c 'import sys; print(sys.version.split()[0])') (project .venv), requirements.txt installed"
return 0
