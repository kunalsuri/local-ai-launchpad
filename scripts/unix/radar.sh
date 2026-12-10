#!/usr/bin/env bash
# Hugging Face Model Radar & History launcher.
PY="$(command -v python3.14 || command -v python3 || command -v python)"
if [ -z "$PY" ]; then
  echo "hf-radar needs Python 3.14 or newer (standard library only, nothing to pip install)."
  echo "Install it:  macOS: brew install python   Linux or any OS: uv python install 3.14   or https://www.python.org/downloads/"
  exit 1
fi
exec "$PY" "$(cd "$(dirname "$0")" && pwd)/../../utils/hf_radar.py" "$@"

