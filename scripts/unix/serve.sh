#!/usr/bin/env bash
# local-ai-launchpad: pick a .gguf model and an interface with the arrow keys, then serve it
# with llama.cpp's llama-server and open it in your browser.
#
# Settings (all optional, via environment variables):
#   MODELS_DIR      folder with your .gguf files          (default: <project>/models)
#   LLAMA_SERVER    path to the llama-server binary       (default: auto-detected)
#   PORT            port to serve on                      (default: 8080)
#   UI              default | translation | tasks: skip the interface menu and use this one
#   KILL_EXISTING   1 = stop running llama-server first   (default: 1, set 0 to disable)
#   OPEN_BROWSER    1 = open the web UI when ready        (default: 1, set 0 to disable)
#   EXTRA_ARGS      extra flags passed to llama-server    (e.g. EXTRA_ARGS="-t 8 -c 8192")
#   LP_GUARD        0 = start llama-server without the guard (default: guarded)
#   (serve needs Python 3.14 or newer: it judges EXTRA_ARGS and runs the guard)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"   # project root (scripts/unix -> root)
MODELS_DIR="${MODELS_DIR:-$ROOT_DIR/models}"
PORT="${PORT:-8080}"
KILL_EXISTING="${KILL_EXISTING:-1}"
OPEN_BROWSER="${OPEN_BROWSER:-1}"
UI_CHOICE="$(printf '%s' "${UI:-}" | tr '[:upper:]' '[:lower:]')"

# Colors (disabled when not writing to a terminal)
if [ -t 1 ]; then
  B=$'\e[1m'; D=$'\e[2m'; R=$'\e[0m'
  ORANGE=$'\e[38;5;208m'; GREEN=$'\e[32m'; CYAN=$'\e[36m'; RED=$'\e[31m'
else
  B=; D=; R=; ORANGE=; GREEN=; CYAN=; RED=
fi

trap 'if [ -t 1 ]; then printf "\e[?25h"; fi' EXIT   # restore the cursor; only a terminal gets the escape code (the exit status is kept)

# --- Python 3.14 is required: it judges EXTRA_ARGS, runs the guard, and reads the settings saved on the setup page ---
PY="$(command -v python3.14 || command -v python3 || command -v python)"
if [ -z "$PY" ]; then
  echo "${RED}Not started: serve needs Python 3.14 or newer, and none was found.${R}"
  echo "Install it (uv python install 3.14, or download Python from python.org)."
  exit 1
fi

# --- Guard rails on EXTRA_ARGS: the rules live in one place, utils/chat_server.py unsafe_extra ----------------------
# llama-server always listens on this computer only (--host 127.0.0.1 below). EXTRA_ARGS come last and would win, so a
# network --host (unless LP_ALLOW_LAN=1), flags that make llama-server download a model by itself, and any flag that is
# not on the allowlist (unless LP_ALLOW_ANY_ARGS=1) are refused. `--check-extra-args` prints the accepted flags one per
# line, and those exact tokens are what llama-server gets; a refusal is its reason on stderr and status 2.
extra_list=()
extra_checked="$("$PY" "$ROOT_DIR/utils/model_setup.py" --check-extra-args)" || exit $?
while IFS= read -r a; do
  a="${a%$'\r'}"
  [ -n "$a" ] && extra_list+=("$a")
done <<<"$extra_checked"

# --- Locate llama-server -----------------------------------------------------
find_llama_server() {
  if [ -n "$LLAMA_SERVER" ]; then echo "$LLAMA_SERVER"; return; fi
  local c
  for c in "$(command -v llama-server 2>/dev/null)" \
           "$ROOT_DIR/bin/llama-server" \
           "$HOME/llama.cpp/build/bin/llama-server"; do
    [ -n "$c" ] && [ -x "$c" ] && { echo "$c"; return; }
  done
}
LLAMA_SERVER="$(find_llama_server)"
if [ -z "$LLAMA_SERVER" ] || [ ! -x "$LLAMA_SERVER" ]; then
  echo "${RED}Could not find llama-server.${R}"
  echo "Looked in: \$LLAMA_SERVER, your PATH, $ROOT_DIR/bin, ~/llama.cpp/build/bin"
  echo
  echo "The setup page installs llama.cpp where it can, or shows the steps: run ./scripts/unix/launchpad.sh (it offers an Install llama.cpp button when it can install it here)."
  echo
  echo "Or install llama.cpp yourself, for example:"
  case "$(uname -s)" in
    Darwin) echo "  brew install llama.cpp" ;;
    *)      echo "  download a release from https://github.com/ggml-org/llama.cpp/releases" ;;
  esac
  echo "Then put it on your PATH or in $ROOT_DIR/bin (see README.md), or run:"
  echo "  LLAMA_SERVER=/path/to/llama-server $0"
  exit 1
fi

# --- Stop any running server -------------------------------------------------
if [ "$KILL_EXISTING" = "1" ] && pgrep -x llama-server >/dev/null 2>&1; then
  printf "%s●%s Stopping running llama-server... " "$ORANGE" "$R"
  pkill -x llama-server
  for _ in $(seq 1 50); do pgrep -x llama-server >/dev/null 2>&1 || break; sleep 0.1; done
  echo "done"
fi

# --- Weekly nudge: offer to check for new models that fit this machine ------------
# (silent unless interactive, set up before, and the check is due; CHECK_DAYS=0 disables)
"$PY" "$ROOT_DIR/utils/model_setup.py" --weekly-prompt

# --- Collect models (skip multimodal projector files) ------------------------
# A split model (name-00001-of-00003.gguf ...) is one model: list its first part once, sized as the whole set,
# and leave out the other parts and any set that is missing a part (llama-server must start from part 1).
models=(); sizes=()
shard_re='^(.*)-([0-9]{5})-of-([0-9]{5})\.gguf$'
for f in "$MODELS_DIR"/*.gguf; do
  [ -f "$f" ] || continue
  base="$(basename "$f")"
  # vision projectors (mmproj), also when saved under a repo-prefixed name: loaded with a model, not models
  case "$(printf '%s' "$base" | tr '[:upper:]' '[:lower:]')" in *mmproj*) continue ;; esac
  parts=("$f")
  if [[ $base =~ $shard_re ]]; then
    stem="${BASH_REMATCH[1]}"; n=$((10#${BASH_REMATCH[2]})); total=$((10#${BASH_REMATCH[3]}))
    [ "$n" -eq 1 ] || continue
    parts=()
    for ((i = 1; i <= total; i++)); do
      part="$MODELS_DIR/$(printf '%s-%05d-of-%05d.gguf' "$stem" "$i" "$total")"
      [ -f "$part" ] && parts+=("$part")
    done
    [ "${#parts[@]}" -eq "$total" ] || continue
  fi
  models+=("$base")
  sizes+=("$(du -ch "${parts[@]}" | tail -n 1 | cut -f1)")
done
if [ ${#models[@]} -eq 0 ]; then
  echo "${RED}No .gguf models found in $MODELS_DIR${R}"
  echo "Not sure which model suits your machine? ${B}model-setup${R} picks one for you:"
  echo "  ./scripts/unix/model-setup.sh"
  if [ -t 0 ]; then
    printf 'Run it now? %s[Y/n]%s ' "$D" "$R"; read -r ans
    case "$ans" in n|N|no) ;; *) exec "$PY" "$ROOT_DIR/utils/model_setup.py" ;; esac
  fi
  exit 1
fi

# --- Arrow-key menu ----------------------------------------------------------
# Usage: set M_ITEMS and M_NOTES (same length), call menu_select "Heading"; the chosen index is in M_SEL.
draw_items() {
  local i
  for i in "${!M_ITEMS[@]}"; do
    if [ "$i" -eq "$sel" ]; then
      printf "  %s❯ %-42s%s %s%8s%s\e[K\n" "$ORANGE$B" "${M_ITEMS[$i]}" "$R" "$CYAN" "${M_NOTES[$i]}" "$R"
    else
      printf "    %s%-42s %8s%s\e[K\n" "$D" "${M_ITEMS[$i]}" "${M_NOTES[$i]}" "$R"
    fi
  done
}

menu_select() {
  local title="$1" n=${#M_ITEMS[@]} sel=0 key rest last=$(( ${#M_ITEMS[@]} - 1 ))
  echo "  ${B}${title}${R}  ${D}↑/↓ move · enter select · q quit${R}"
  echo
  printf "\e[?25l"
  draw_items
  while true; do
    IFS= read -rsn1 key
    if [[ $key == $'\e' ]]; then
      read -rsn2 -t 1 rest
      case "$rest" in
        '[A') [ "$sel" -gt 0 ] && sel=$((sel - 1)) ;;
        '[B') [ "$sel" -lt "$last" ] && sel=$((sel + 1)) ;;
      esac
    elif [[ $key == "" ]]; then
      break
    elif [[ $key == k ]]; then [ "$sel" -gt 0 ] && sel=$((sel - 1))
    elif [[ $key == j ]]; then [ "$sel" -lt "$last" ] && sel=$((sel + 1))
    elif [[ $key == q ]]; then printf "\e[?25h\n"; exit 0
    fi
    printf "\e[%dA" "$n"
    draw_items
  done
  # Collapse the menu (items + blank line + heading) so the next step starts clean
  printf "\e[%dA\e[J\e[?25h" "$((n + 2))"
  M_SEL=$sel
}

interactive=0
[ -t 0 ] && [ -t 1 ] && interactive=1

# --- Step 1: model -----------------------------------------------------------
if [ "$interactive" = 1 ]; then
  echo
  echo "  ${ORANGE}${B}✻ local-ai-launchpad${R}  ${D}local model server${R}"
  echo "  ${D}$MODELS_DIR${R}"
  echo
  M_ITEMS=("${models[@]}"); M_NOTES=("${sizes[@]}")
  menu_select "Choose a model"
  model_idx=$M_SEL
else
  read -r n; model_idx=$((n - 1))
  [ "$model_idx" -ge 0 ] && [ "$model_idx" -lt ${#models[@]} ] || { echo "Invalid model choice"; exit 1; }
fi
name="${models[$model_idx]}"

# --- Step 2: interface -------------------------------------------------------
UI_NAMES=("llama.cpp Default" "Translation" "Tasks")
UI_KEYS=("default" "translation" "tasks")
ui_idx=-1
for i in "${!UI_KEYS[@]}"; do [ "$UI_CHOICE" = "${UI_KEYS[$i]}" ] && ui_idx=$i; done
[ "$interactive" = 1 ] && echo "  ${GREEN}✔${R} ${D}Model${R}      ${B}$name${R}"
if [ "$ui_idx" -lt 0 ]; then
  if [ "$interactive" = 1 ]; then
    echo
    M_ITEMS=("${UI_NAMES[@]}"); M_NOTES=("built-in chat" "translator" "summarize, explain code, rewrite")
    menu_select "Choose an interface"
    ui_idx=$M_SEL
  else
    read -r u || u=1
    ui_idx=$(( ${u:-1} - 1 ))
    [ "$ui_idx" -ge 0 ] && [ "$ui_idx" -lt ${#UI_KEYS[@]} ] || { echo "Invalid interface choice"; exit 1; }
  fi
fi
echo "  ${GREEN}✔${R} ${D}Interface${R}  ${B}${UI_NAMES[$ui_idx]}${R}"
UI_MODE="${UI_KEYS[$ui_idx]}"

# --- Serve -------------------------------------------------------------------
URL="http://localhost:$PORT"
echo
echo "  ${GREEN}●${R} Loading ${B}$name${R}"
echo "  ${D}Serving at${R} ${CYAN}$URL${R}  ${D}(Ctrl+C to stop)${R}"
echo

# Open the browser once the server is up
if [ "$OPEN_BROWSER" = "1" ]; then
  opener="$(command -v xdg-open || command -v open)"
  if [ -n "$opener" ]; then
    (
      for _ in $(seq 1 120); do
        # -f: the guard's 502 before llama-server is up is not "ready"
        if curl -sf -o /dev/null "$URL/health"; then "$opener" "$URL" >/dev/null 2>&1; exit 0; fi
        sleep 1
      done
    ) &
  fi
fi

ui_args=()
if [ "$UI_MODE" != "default" ]; then             # translation, tasks: a page of this project, served with --path
  if [ -f "$ROOT_DIR/ui/$UI_MODE/index.html" ]; then
    ui_args=(--path "$ROOT_DIR/ui/$UI_MODE")
  else
    echo "${RED}${UI_NAMES[$ui_idx]} UI not found at $ROOT_DIR/ui/$UI_MODE, using the default.${R}"
  fi
fi

# --- Image support: the projector downloaded from the same repo as the model (both carry a .source record) ----
# Passed only when this llama-server lists --mmproj in its --help (an old build would refuse to start).
mmproj_args=()
if [ -f "$MODELS_DIR/$name.source" ]; then
  repo="$(cat "$MODELS_DIR/$name.source")"
  for f in "$MODELS_DIR"/*.gguf; do
    case "$(basename "$f" | tr '[:upper:]' '[:lower:]')" in *mmproj*) ;; *) continue ;; esac
    [ -f "$f.source" ] && [ "$(cat "$f.source")" = "$repo" ] || continue
    if "$LLAMA_SERVER" --help 2>&1 | grep -qE -- '(^|[[:space:],])--mmproj([[:space:],]|$)'; then
      mmproj_args=(--mmproj "$f")
      echo "  ${D}Image support${R} $(basename "$f")"
    else
      echo "  ${D}Image support file found, but this llama-server has no --mmproj: not loaded${R}"
    fi
    break
  done
fi

# --- Settings saved for this model on the setup page (model_setup.py --profile-args: one argument per line, already
# checked against this llama-server's --help). They go before EXTRA_ARGS, so flags set there still win.
profile_args=()
while IFS= read -r a; do
  a="${a%$'\r'}"
  [ -n "$a" ] && profile_args+=("$a")
done < <(LLAMA_SERVER="$LLAMA_SERVER" "$PY" "$ROOT_DIR/utils/model_setup.py" --profile-args "$name" 2>/dev/null)
[ ${#profile_args[@]} -gt 0 ] && echo "  ${D}Settings saved on the setup page:${R} ${profile_args[*]}"

server_args=(-m "$MODELS_DIR/$name" --host 127.0.0.1 --port "$PORT" ${ui_args[@]+"${ui_args[@]}"} ${mmproj_args[@]+"${mmproj_args[@]}"} ${profile_args[@]+"${profile_args[@]}"} ${extra_list[@]+"${extra_list[@]}"})

# --- The guard (utils/guard.py): llama-server runs on a private port with a key of its own (in a private file when this
# llama-server takes --api-key-file, else on its command line; a program running as you can read it either way), and the
# guard answers on PORT: replies are checked, and each POST that llama-server answers leaves one line in the guard log.
# LP_GUARD=0 skips it. docs/guides/security.md#models-started-from-the-terminal has the details and the limits.
serve_host=127.0.0.1                             # the --host llama-server gets: the last one given
for ((i = 0; i < ${#server_args[@]}; i++)); do
  case "${server_args[$i]}" in
    --host) serve_host="${server_args[$((i + 1))]:-}" ;;
    --host=*) serve_host="${server_args[$i]#--host=}" ;;
  esac
done
if [ "${LP_GUARD:-1}" = "0" ]; then
  echo "  ${RED}The guard is OFF${R}${D} (LP_GUARD=0): requests are not checked or logged.${R}"
elif [ "$serve_host" != 127.0.0.1 ] && [ "$serve_host" != localhost ] && [ "$serve_host" != ::1 ]; then
  # LP_ALLOW_LAN: llama-server listens on the network. The guard listens on this computer only, and llama-server's
  # key would be one nobody has, so it is not used.
  echo "  ${RED}The guard is OFF: LP_ALLOW_LAN serves the model to your network directly.${R}"
else
  exec "$PY" "$ROOT_DIR/utils/guard_run.py" --port "$PORT" --model "$MODELS_DIR/$name" --server "$LLAMA_SERVER" -- "${server_args[@]}"
fi
exec "$LLAMA_SERVER" "${server_args[@]}"
