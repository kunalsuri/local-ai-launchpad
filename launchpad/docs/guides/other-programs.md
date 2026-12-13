# Use the model from other programs

While a model runs, `llama-server` answers the OpenAI API on this computer. Any program that lets you set an
"OpenAI-compatible" address can use your local model instead of a cloud service. Back to the
[documentation home](../README.md).

## The values

The setup page shows these, filled in, while a chat it started is running (under **Use it from other programs**).
They come from `launchpad/utils/clients.py`. `PORT` is the port the server runs on: `8080` by default, or the `PORT` you set.
When it is taken, the setup page names the program holding it and offers the next free port; the values it shows
are always for the port the server really uses.

A chat started from the setup page runs `llama-server` with a key of its own, made new every run and never shown. So
programs use the **guarded address** instead: the chat's port + 1 (`8081` for a chat on `8080`). It passes everything
to `llama-server`, checks the replies, and takes any key.

| Setting | Value |
| --- | --- |
| Address (base URL) | `http://127.0.0.1:PORT/v1`. For a chat started from the setup page, the guarded address it shows. For a server you started with `serve`, its `PORT` (`8080`): the guard answers there, on exactly that port, unless `LP_GUARD=0` or `LP_ALLOW_LAN=1` with a network `--host` (then `llama-server` answers there itself, unguarded, and says so) (see [Models started from the terminal](security.md#models-started-from-the-terminal)). |
| API key | any text, e.g. `sk-local`. |
| Model | the model's name. With one model loaded, `llama-server` answers whatever name is asked for. With *Serve all my models* (router mode), the name chooses the model. |

To try it from a terminal (a server started with `serve`; for a chat from the setup page, use its guarded address):

```bash
curl http://127.0.0.1:8080/v1/chat/completions -H "Content-Type: application/json" \
  -d '{"model": "local", "messages": [{"role": "user", "content": "Say hello in French."}]}'
```

## Open WebUI

[Open WebUI](https://github.com/open-webui/open-webui) is a separate project with conversation history, document
upload (RAG) and web search. Your model runs offline either way. Web search, if you turn it on, is done by Open WebUI:
it fetches results from the internet and pastes them into the prompt. The model itself does not browse.

**The easy way:** the launchpad can install and start Open WebUI for you, already connected through the Guard. See
[Install and run an app: Open WebUI](external-apps.md). The steps below are for an Open WebUI you install yourself.

**1. Install and start Open WebUI on port 3000** (the model's server uses `8080`), as its own documentation says.

Run it directly on your computer, not in Docker: Docker cannot reach the guarded address (it answers `127.0.0.1`
only), and the address without the guard needs the key that is never shown.

**2. Connect it.** Start a chat on the setup page, then open `http://localhost:3000`, create your local account and go
to **Admin Panel** (or **Settings**) → **Connections** → **OpenAI API**. Set the URL to the guarded address
(`http://127.0.0.1:PORT/v1`) and the key to `sk-local`. Press the verify button: your running model should be listed.
**Save**, then pick the model in a new chat. The setup page shows these exact values for your machine.

**3. Optional: web search.** **Settings** → **Web Search** → turn it on and pick an engine (`duckduckgo` needs no API
key), then use the search toggle in a chat.

Menu names above are Open WebUI's and change between its releases; check its own documentation if they differ.

## AnythingLLM (documents and chat)

[AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) (MIT licence) is a desktop app for chatting with your
documents (RAG). The launchpad does not install it: you install it yourself, then point it at the guarded address.

In AnythingLLM's settings, choose the LLM provider **Generic OpenAI** and fill in its fields (the setup page shows the
exact values for your machine):

| Field | Value |
| --- | --- |
| Base URL | `http://127.0.0.1:GUARDED-PORT/v1` (the guarded address, with `/v1`) |
| API Key | `sk-local` (any text: the guard adds llama-server's own key) |
| Selected Model | the model's name, as the setup page shows it |
| Model context window | the context length the model was started with, e.g. `4096` |
| Max Tokens | `1024` (AnythingLLM's default: the longest answer it asks for) |

Its requests then show up as **AnythingLLM** under **Who is using the model** on the Guard page: the guard recognises
the `AnythingLLM/<version>` User-Agent its Generic OpenAI provider sends.

**What the guard does not see.** Only what AnythingLLM sends to the model goes through the guard. What AnythingLLM does
on its own does not: its built-in embedder downloads a small model (all-MiniLM-L6-v2) the first time you embed a
document, and it collects anonymous telemetry, which its privacy settings can turn off.

The field names are from AnythingLLM's source and documentation (Generic OpenAI provider, read December 2026); they can
change between its releases.

## Continue (VS Code, JetBrains)

Add to Continue's `config.yaml`. Note that `apiBase` has no `/v1`:

```yaml
name: Local llama.cpp
version: 0.0.1
schema: v1

models:
  - name: MODEL
    provider: llama.cpp
    model: MODEL
    apiBase: http://127.0.0.1:PORT
```

## aider

In your project's folder:

```bash
OPENAI_API_BASE=http://127.0.0.1:PORT/v1 OPENAI_API_KEY=sk-local aider --model openai/MODEL
```

```powershell
$env:OPENAI_API_BASE="http://127.0.0.1:PORT/v1"; $env:OPENAI_API_KEY="sk-local"; aider --model openai/MODEL
```

aider may warn that it does not know this model; that is expected. The setup page shows this command only when it
finds `aider` on your PATH, and says so when it does not.

## OpenCode (coding agent)

The quickest way is the **Code** tile on the setup page, once the model runs: it checks whether OpenCode is installed,
shows how to install it if not, and then gives the settings and the command to start it
([Code with OpenCode](../setup-page.md)).

OpenCode reads files, edits code and runs commands on what the model says, so its settings go through the guard. Copy
**OpenCode (coding agent): opencode.json** and save it as `opencode.json` in your project's folder. While the guard runs,
its address is the guarded one (the chat's port + 1), and OpenCode asks before every edit, command or web fetch. The
settings and why each is set are in [Watch what the local AI does](security.md#use-opencode-through-the-guard).

Any other OpenAI-API program can use the guarded address too: the first box shows it as **Guarded address**.

## Good to know

- `llama-server` listens on this computer only: the launchpad always starts it with `--host 127.0.0.1`, and refuses a
  network `--host` in `EXTRA_ARGS` unless `LP_ALLOW_LAN=1` is set. Other computers cannot reach it.
- Speed is this computer's: the setup page's speed test tells you what to expect. Several programs using the same
  server at once share it.
