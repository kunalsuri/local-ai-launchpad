"""local-ai-launchpad: what to type into other programs to use the llama-server the setup page is running.

Each entry is checked against that program's own documentation (November 2026):
  - any OpenAI-compatible program: base URL http://127.0.0.1:PORT/v1. llama-server checks the key it was started with
    (--api-key; the setup page makes a new one every run, when this build lists that flag), and with one model it ignores
    the "model" field; in router mode the field picks the model (llama.cpp tools/server/README.md)
  - Open WebUI: Admin Panel > Settings > Connections > OpenAI API (as README.md of this project describes)
  - Continue: config.yaml, provider llama.cpp, apiBase without /v1 (Continue docs, model-providers/more/llamacpp)
  - aider: OPENAI_API_BASE, OPENAI_API_KEY and --model openai/<name> (aider docs, llms/openai-compat)
  - AnythingLLM: the "Generic OpenAI" LLM provider: Base URL (with /v1), API Key, Selected Model, Model context window,
    Max Tokens (its source, frontend/src/components/LLMSelection/GenericOpenAiOptions/index.jsx, and its docs,
    setup/llm-configuration/cloud/openai-generic; read December 2026)
  - OpenCode: opencode.json with a provider using @ai-sdk/openai-compatible, options.baseURL / apiKey, a models map,
    and "permission" (the Config types of @opencode-ai/sdk 1.19.6 on npm). The file name, read December 2026 in
    github.com/sst/opencode: OpenCode 1 packages/opencode/src/config/paths.ts (opencode.jsonc, opencode.json, from the
    start folder up to the git root); OpenCode 2 packages/core/src/config/discovery.ts:13, whose
    packages/core/src/config/normalize.ts migrates these OpenCode 1 keys. The Code tile's install commands and the
    switches that stop OpenCode's own update and model-list checks: see OPENCODE_INSTALL and OPENCODE_QUIET below
A command is given only when its program was found (rule 3), written for this OS's shell.

guarded: the port of the guard's audit address (guard.AuditProxy) in front of llama-server, or 0 when it is not
running. Every program gets that address (any key works there, e.g. sk-local: the guard sends llama-server's own key),
so replies and tool calls are checked. The direct address needs llama-server's own key, which is never shown.

Python standard library only. Pure: it builds text and touches nothing.
"""
from __future__ import annotations

KEY = "sk-local"
# OpenCode's permissions: anything that acts asks first; nothing outside the project folder; no web search (a local
# model has no need of one). Reading files is left to OpenCode's default: the model is local, so what it reads only
# leaves this computer through an action, and every action asks.
OPENCODE_PERMISSION = (("edit", "ask"), ("bash", "ask"), ("webfetch", "ask"), ("websearch", "deny"),
                       ("external_directory", "deny"), ("doom_loop", "ask"))


def _js(text: str) -> str:
    """A JSON string literal (clients.py imports nothing, so no json module). Control characters, which JSON does not
    allow raw (a Unix file name may hold a newline), become \\u escapes."""
    text = str(text).replace("\\", "\\\\").replace('"', '\\"')
    return '"' + "".join(c if c >= " " else "\\u%04x" % ord(c) for c in text) + '"'


def _quote(text: str, windows: bool) -> str:
    """One shell word. Plain names (letters, digits, . _ - and /) stay as they are; anything else is single-quoted, so a
    file name with `;`, `$()`, spaces or quotes is data, never a second command. A single quote (and, in PowerShell, each
    typographic one) is doubled in PowerShell and closed, escaped and reopened in POSIX shells. (clients.py imports nothing, so no shlex.)"""
    text = str(text)
    if text and all(c.isascii() and (c.isalnum() or c in "._-/") for c in text):
        return text
    if windows:
        # PowerShell ends a '...' string at the straight quote and at these four typographic ones (U+2018 to U+201B).
        for q in ("'", chr(0x2018), chr(0x2019), chr(0x201A), chr(0x201B)):
            text = text.replace(q, q + q)
        return "'" + text + "'"
    return "'" + text.replace("'", "'" + chr(92) + "''") + "'"


def opencode(base: str, models: list, guarded: bool) -> dict:
    first = models[0] if models else "local"
    entries = ",\n".join(f"        {_js(m)}: {{ \"name\": {_js(m)} }}" for m in (models or [first]))
    perms = ",\n".join(f"    {_js(k)}: {_js(v)}" for k, v in OPENCODE_PERMISSION)
    text = ("{\n  \"provider\": {\n    \"launchpad\": {\n      \"npm\": \"@ai-sdk/openai-compatible\",\n"
            f"      \"name\": {_js('llama.cpp on this computer' + (' (guarded)' if guarded else ''))},\n"
            f"      \"options\": {{ \"baseURL\": {_js(base + '/v1')}, \"apiKey\": {_js(KEY)} }},\n"
            f"      \"models\": {{\n{entries}\n      }}\n    }}\n  }},\n"
            f"  \"model\": {_js('launchpad/' + first)},\n  \"share\": \"disabled\",\n  \"autoupdate\": \"notify\",\n"
            f"  \"permission\": {{\n{perms}\n  }}\n}}\n")
    watched = ("Every reply and tool call goes through the guard: watch them on the Guard page." if guarded else
               "The guard is not running, so this address is not watched: start the chat from the setup page.")
    return {"id": "opencode", "label": "OpenCode (coding agent): opencode.json", "kind": "file", "text": text,
            "note": "Save as opencode.json in your project's folder. " + watched + " OpenCode asks before it edits "
                    "a file, runs a command or fetches a web page, and may not work outside the project folder: "
                    "keep those prompts on, they are what stop a bad command. OpenCode itself may still contact "
                    "its own servers (updates, its list of models); that is OpenCode, not the model."}


# The Code tile installs OpenCode 2, as OpenCode's own install page gives it (services/site/src/docs/content/index.mdx,
# github.com/sst/opencode, branch dev, read December 2026): (program it needs, other programs it needs, command, where).
# "Windows package managers are not supported", says that page, and the script is for bash: neither is offered on Windows.
OPENCODE_INSTALL = (
    ("npm", (), "npm install -g @opencode/cli", "any"),
    ("bun", (), "bun install -g --trust @opencode/cli", "any"),
    ("pnpm", (), "pnpm add -g --allow-build=@opencode/cli @opencode/cli", "any"),
    ("yarn", (), "yarn global add @opencode/cli", "any"),
    ("brew", (), "brew install anomalyco/tap/opencode-v2", "posix"),
    ("mise", (), "mise use -g opencode", "any"),
    ("curl", ("bash",), "curl -fsSL https://opencode.ai/v2/install | bash", "posix"),
)
OPENCODE_INSTALL_NOTE = {"mise": " (mise 2026.10.9 or later; an older mise installs OpenCode 1)",
                         "curl": " (OpenCode's install script; it puts OpenCode in ~/.opencode/bin)"}
# Both lines of OpenCode skip their update check with OPENCODE_DISABLE_AUTOUPDATE (OpenCode 1: cli/upgrade.ts:23,
# OpenCode 2: cli/src/services/updater.ts:607); OpenCode 1 skips fetching its model list from models.opencode.ai with
# OPENCODE_DISABLE_MODELS_FETCH (core/src/models-dev.ts:222, 255). OpenCode 2 refreshes that list in the background
# (packages/core/src/models-dev.ts:867, 1232, branch dev) and no switch for it was found there.
OPENCODE_QUIET = ("OPENCODE_DISABLE_AUTOUPDATE", "OPENCODE_DISABLE_MODELS_FETCH")


def coding(port: int, models: list, system: str, which, found: dict, guarded: int = 0) -> dict:
    """The setup page's Code tile: OpenCode on the running llama-server. `found` is detect_tools.check_tool for OpenCode
    (OpenCode is never run to find out). Install commands only for installers found here (rule 3); when OpenCode is
    missing, where it looked (rule 5); the start command and opencode.json only once it is found."""
    windows = system == "Windows"
    installed = found.get("status") == "installed"
    looked = [(s["check"] + ": " + s["target"]) if s["check"] == "PATH" else s["target"]
              for s in found.get("searched", []) if not s["found"]]
    install, wanted = [], []
    for program, more, cmd, where in OPENCODE_INSTALL:
        if where == "posix" and windows:
            continue
        wanted.append(program)
        at = which(program)
        if installed or not at or [m for m in more if not which(m)]:
            continue
        install.append({"needs": program, "cmd": cmd,
                        "label": f"With {program} (found at {at}){OPENCODE_INSTALL_NOTE.get(program, '')}:"})
    quiet = ("; ".join(f'$env:{k}="1"' for k in OPENCODE_QUIET) + "; opencode" if windows else
             " ".join(f"{k}=1" for k in OPENCODE_QUIET) + " opencode")
    api = f"http://127.0.0.1:{guarded}" if guarded else f"http://127.0.0.1:{port}"
    config = opencode(api, models, bool(guarded))
    return {
        "opencode": {"installed": installed, "looked": [] if installed else looked,
                     "path": found["evidence"][0]["path"] if installed and found.get("evidence") else ""},
        "install": install,
        "install_none": "" if installed or install else
            ("None of the programs OpenCode installs with was found on this computer (looked on your PATH for "
             + ", ".join(wanted) + "). Install Node.js, which brings npm, then press Check again. OpenCode's own "
             "install page: https://opencode.ai/docs"),
        "start": quiet if installed else "",
        "config": config["text"],
        "config_note": "Save this as opencode.json in your project's folder (OpenCode reads opencode.json from the "
                       "folder it starts in, and from the folders above it up to the top of a git repository). "
                       + ("Every reply and tool call goes through the guard: watch them on the Guard page." if guarded
                          else "The guard is not running, so this address is not watched."),
        "network": "OpenCode itself contacts the internet, apart from the model, and the Guard does not see that: when "
                   "it starts it checks for a newer version of itself, and it downloads its list of models from "
                   "models.opencode.ai (OpenCode 2 keeps refreshing that list while it runs). The start command this "
                   "page gives turns off the update check (OPENCODE_DISABLE_AUTOUPDATE), and in OpenCode 1 the list "
                   "too (OPENCODE_DISABLE_MODELS_FETCH); for OpenCode 2 no switch for the list was found. Without "
                   "that command it only tells you about an update, unless your own OpenCode settings say otherwise; "
                   "OpenCode 2 reads that setting only from ~/.config/opencode/opencode.json, where "
                   "\"autoupdate\": false stops the check for good. What else OpenCode 2 contacts was not checked.",
    }


def anythingllm(base: str, model: str, guarded: bool) -> dict:
    """AnythingLLM (desktop app), its "Generic OpenAI" LLM provider: the field labels of its own settings form."""
    watched = ("Its requests go through the guard and show up as AnythingLLM on the Guard page." if guarded else
               "The guard is not running, so this address is not watched: start the chat from the setup page.")
    return {"id": "anythingllm", "label": "AnythingLLM (documents and chat)", "kind": "values",
            "note": "In AnythingLLM's settings, choose the LLM provider Generic OpenAI and fill in these fields. "
                    "Set the context window to the context the model was started with (see How will you use it?). "
                    + watched + " What AnythingLLM does on its own is not the model's traffic and the guard does "
                    "not see it: its built-in embedder downloads a small model the first time you embed a document, "
                    "and it collects anonymous telemetry, which its privacy settings can turn off.",
            "text": f"LLM provider: Generic OpenAI\nBase URL: {base}/v1\nAPI Key: {KEY}\nSelected Model: {model}\n"
                    "Model context window: the context length the model runs with (e.g. 4096)\n"
                    "Max Tokens: 1024 (AnythingLLM's default; the longest answer it asks for)"}


def snippets(port: int, models: list, system: str, which, guarded: int = 0) -> list:
    """-> [{id, label, kind: values | file | cmd | missing, text, note}] for llama-server on 127.0.0.1:port."""
    base = f"http://127.0.0.1:{port}"
    first = models[0] if models else "local"
    several = len(models) > 1
    names = ", ".join(models) if models else first
    note = ("Every request names the model it wants; llama.cpp loads it when asked." if several else
            "With one model, llama-server answers whatever model name is asked for, so any name works.")
    # llama-server is started with a key of its own (new every run, never shown); the guard adds it to what it passes
    # on. So the guarded address takes any key, and every program is pointed there when the guard is running.
    api = f"http://127.0.0.1:{guarded}" if guarded else base
    if guarded:
        address = (f"Address (base URL): {api}/v1 (the guarded address: every reply is checked by the guard)\n"
                   f"API key: any text, e.g. {KEY} (the guard adds llama-server's own key)\n"
                   f"Not {base}/v1: that address needs llama-server's own key, which is made new every run and is "
                   "not shown.\n")
    else:
        address = (f"Address (base URL): {base}/v1\n"
                   "API key: llama-server has a key of its own, made new every run and not shown, so this address "
                   "needs it. The guarded address (once the guard is running) takes any text, e.g. "
                   f"{KEY}: use that one.\n")
    docker = ("Open WebUI in Docker cannot reach the guarded address (the guard answers only 127.0.0.1 and localhost) "
              "and has no key for llama-server's own address, so run Open WebUI outside Docker." if guarded else
              f"Open WebUI in Docker would use http://host.docker.internal:{port}/v1, which needs llama-server's own "
              "key; start the chat from the setup page so the guarded address exists.")
    out = [
        {"id": "openai", "label": "Any program that speaks the OpenAI API", "kind": "values", "note": note,
         "text": f"{address}Model{'s' if several else ''}: {names}"},
        opencode(api, models, bool(guarded)),
        {"id": "open-webui", "label": "Open WebUI", "kind": "values",
         "note": "Then pick the model in a new chat. To have the launchpad install and start it, already connected, "
                 "use Apps that use the model on the setup page's Tools screen. " + docker,
         "text": f"Admin Panel > Settings > Connections > OpenAI API\nURL: {api}/v1\nAPI key: {KEY}"},
        anythingllm(api, first, bool(guarded)),
        {"id": "continue", "label": "Continue (VS Code, JetBrains): config.yaml", "kind": "file",
         "note": "Add this to Continue's config.yaml (or add the model entry to the models you have).",
         "text": "name: Local llama.cpp\nversion: 0.0.1\nschema: v1\n\nmodels:\n"
                 + "".join(f"  - name: {m}\n    provider: llama.cpp\n    model: {m}\n    apiBase: {api}\n"
                           f"    apiKey: {KEY}\n" for m in (models or [first]))},
    ]
    if which("aider"):
        cmd = (f'$env:OPENAI_API_BASE="{api}/v1"; $env:OPENAI_API_KEY="{KEY}"; aider --model {_quote("openai/" + first, True)}'
               if system == "Windows" else
               f"OPENAI_API_BASE={api}/v1 OPENAI_API_KEY={KEY} aider --model {_quote('openai/' + first, False)}")
        out.append({"id": "aider", "label": "aider (in your project's folder)", "kind": "cmd", "text": cmd,
                    "note": "aider may warn that it does not know this model; that is expected."})
    else:
        out.append({"id": "aider", "label": "aider", "kind": "missing", "note": "",
                    "text": "aider was not found on this computer (looked on your PATH). Install it, then come back "
                            "here for the command."})
    return out
