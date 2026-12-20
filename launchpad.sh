#!/usr/bin/env bash
# local-ai-launchpad: the one launcher for macOS and Linux. Everything goes through it:
#   ./launchpad.sh               open the setup page in your browser (localhost only): llama.cpp, models, chat
#   launchpad.sh serve           pick a model and an interface in the terminal, then serve it
#   launchpad.sh setup           the terminal wizard (what the setup page does, in the terminal)
#   launchpad.sh radar           New models: what is new on Hugging Face, rated for this computer
#   launchpad.sh detect          list the local AI tools found on this computer
#   launchpad.sh app             install, start and list external apps such as Open WebUI
# It runs on the project's own Python (.venv, built from the Python uv installs under .python), never one from the
# system: the bootstrap checks it on every start and sets up only what is missing (launchpad/scripts/lib/bootstrap.sh).
# Started as `sh launchpad.sh` (sh is dash on Debian and Ubuntu): run this file again with bash, which it needs.
if [ -z "${BASH_VERSION:-}" ]; then exec bash "$0" "$@"; fi
# Started through a link (~/bin/launchpad, say): follow it to the real file first (plain readlink: macOS has no -f).
SELF="$0"
while [ -L "$SELF" ]; do
    LINK="$(readlink "$SELF")"
    case "$LINK" in /*) SELF="$LINK" ;; *) SELF="$(dirname "$SELF")/$LINK" ;; esac
done
HERE="$(cd "$(dirname "$SELF")" && pwd)"
# Keep setup diagnostics out of machine-readable command output.
. "$HERE/launchpad/scripts/lib/bootstrap.sh" >&2 || exit 1
case "${1:-}" in
    serve)  shift; TOOL=serve.py ;;
    setup)  shift; TOOL=model_setup.py ;;
    radar)  shift; TOOL=hf_radar.py ;;
    detect) shift; TOOL=detect_tools.py ;;
    app)    shift; TOOL=external_apps.py ;;
    *)      set -- --ui "$@"; TOOL=model_setup.py ;;
esac
exec "$PY" "$HERE/launchpad/utils/$TOOL" "$@"
