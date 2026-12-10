#!/usr/bin/env bash
# Thin wrapper: model-setup is implemented once, in Python (utils/model_setup.py), for every OS.
PY="$(command -v python3.14 || command -v python3 || command -v python)"
if [ -z "$PY" ]; then
  echo "model-setup needs Python 3.14 or newer (standard library only, nothing to pip install)."
  echo "Install it:  macOS: brew install python   Linux or any OS: uv python install 3.14   or https://www.python.org/downloads/"
  exit 1
fi
exec "$PY" "$(cd "$(dirname "$0")" && pwd)/../../utils/model_setup.py" "$@"
