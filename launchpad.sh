#!/usr/bin/env bash
# local-ai-launchpad: the one launcher for macOS and Linux (D-09). Everything goes through it:
#   ./launchpad.sh               open the setup page in your browser (localhost only): llama.cpp, models, chat
#   launchpad.sh serve           pick a model and an interface in the terminal, then serve it
#   launchpad.sh setup           the terminal wizard (what the setup page does, in the terminal)
#   launchpad.sh radar           Model Radar: what is new on Hugging Face, and its history
#   launchpad.sh detect          list the local AI tools found on this computer
#   launchpad.sh app             install, start and list external apps such as Open WebUI (D-12)
# It runs on the project's own Python (.venv, built from the Python uv installs under .python), never one from the
# system: the bootstrap checks it on every start and sets up only what is missing (launchpad/scripts/lib/bootstrap.sh).
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/launchpad/scripts/lib/bootstrap.sh" || exit 1
case "${1:-}" in
    serve)  shift; TOOL=serve.py ;;
    setup)  shift; TOOL=model_setup.py ;;
    radar)  shift; TOOL=hf_radar.py ;;
    detect) shift; TOOL=detect_tools.py ;;
    app)    shift; TOOL=external_apps.py ;;
    *)      set -- --ui "$@"; TOOL=model_setup.py ;;
esac
exec "$PY" "$HERE/launchpad/utils/$TOOL" "$@"
