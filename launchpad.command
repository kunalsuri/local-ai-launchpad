#!/usr/bin/env bash
# Double-click launcher for macOS (opens in Terminal): local-ai-launchpad's setup page, from download to chat.
# Started through a link: follow it to the real file first (plain readlink: macOS has no -f).
SELF="$0"
while [ -L "$SELF" ]; do
    LINK="$(readlink "$SELF")"
    case "$LINK" in /*) SELF="$LINK" ;; *) SELF="$(dirname "$SELF")/$LINK" ;; esac
done
exec "$(cd "$(dirname "$SELF")" && pwd)/launchpad.sh" "$@"
