# Use the model from other programs

While a model runs, it answers the OpenAI API on this computer. Any program with an "OpenAI-compatible" address setting
can use it instead of a cloud service. Back to the [documentation home](../README.md).

## The values

Start a chat on the setup page, then open **Use it from other programs**. It shows the values for your computer, ready to
copy.

| Setting | Value |
| --- | --- |
| Address (base URL) | `http://127.0.0.1:GUARDED-PORT/v1` (see below) |
| API key | any text, e.g. `sk-local` |
| Model | the model's name. With one model loaded, any name works. With **Serve all my models**, the name chooses the model |

The address depends on how you started the model. In both cases the Guard answers there and checks the replies:

| You started the model with | Guarded port | Example |
| --- | --- | --- |
| The setup page | the chat's port + 1 | `8081` for a chat on `8080` |
| `serve` | its `PORT` | `8080` |

- On the setup page, the chat's own port needs a key that is never shown. Use the guarded address.
- `serve` with `LP_GUARD=0`, or with `LP_ALLOW_LAN=1` and a network `--host`, has no Guard. Then `llama-server` itself
  answers on `PORT` ([details](security.md#models-started-from-the-terminal)).

To try it with a model that `serve` started:

```bash
curl http://127.0.0.1:8080/v1/chat/completions -H "Content-Type: application/json" \
  -d '{"model": "local", "messages": [{"role": "user", "content": "Say hello in French."}]}'
```

## Open WebUI

[Open WebUI](https://github.com/open-webui/open-webui) is a chat app with conversation history, document upload and web
search.

**The easy way:** Launchpad can install and start it for you, already connected. See
[Install and run an app: Open WebUI](external-apps.md).

**If you install it yourself:**

1. Install and start Open WebUI on port 3000, as its documentation says. Run it directly on your computer, **not in
   Docker**: Docker cannot reach the guarded address, which answers only on `127.0.0.1`.
2. Start a chat on the setup page.
3. Open `http://localhost:3000` and create your local account.
4. Go to **Admin Panel** (or **Settings**) → **Connections** → **OpenAI API**. Set the URL to
   `http://127.0.0.1:GUARDED-PORT/v1` and the key to `sk-local`.
5. Press the verify button. Your model is in the list. Press **Save**, then choose the model in a new chat.

**Web search (optional).** Turn it on under **Settings** → **Web Search** and choose an engine. `duckduckgo` needs no API
key. Open WebUI then gets results from the internet and adds them to the prompt. The model itself does not browse.

These menu names are Open WebUI's, and can change between its releases.

## AnythingLLM (documents and chat)

[AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) (MIT licence) is a desktop app to chat with your documents.
You install it yourself. In its settings, choose the LLM provider **Generic OpenAI** and fill in the fields:

| Field | Value |
| --- | --- |
| Base URL | `http://127.0.0.1:GUARDED-PORT/v1` |
| API Key | `sk-local` (any text) |
| Selected Model | the model's name, as the setup page shows it |
| Model context window | the context length the model was started with, e.g. `4096` |
| Max Tokens | `1024` (AnythingLLM's default: the longest answer it asks for) |

The Guard page shows its requests as **AnythingLLM** under **Who is using the model**.

**What the Guard does not see:** anything that AnythingLLM does by itself. It downloads a small model (all-MiniLM-L6-v2)
the first time you add a document. It also collects anonymous telemetry, which you can turn off in its privacy settings.

The field names were read in December 2026, and can change between its releases.

## Continue (VS Code, JetBrains)

Add this to Continue's `config.yaml`. Here `apiBase` has no `/v1`:

```yaml
name: Local llama.cpp
version: 0.0.1
schema: v1

models:
  - name: "MODEL"
    provider: llama.cpp
    model: "MODEL"
    apiBase: http://127.0.0.1:GUARDED-PORT
    apiKey: sk-local
```

## aider

In your project's folder:

```bash
OPENAI_API_BASE=http://127.0.0.1:GUARDED-PORT/v1 OPENAI_API_KEY=sk-local aider --model openai/MODEL
```

```powershell
$env:OPENAI_API_BASE="http://127.0.0.1:GUARDED-PORT/v1"; $env:OPENAI_API_KEY="sk-local"; aider --model openai/MODEL
```

aider may warn that it does not know this model. That is normal. The setup page shows this command only when it finds
`aider` on your PATH.

## OpenCode (coding agent)

OpenCode reads files, edits code and runs commands because the model asks it to. So its settings go through the Guard, and
it asks you before every edit, command or web fetch.

1. Copy **OpenCode (coding agent): opencode.json** from the setup page.
2. Save it as `opencode.json` in your project's folder, and start OpenCode there.

What each setting does: [Use OpenCode through the guard](security.md#use-opencode-through-the-guard).

## Good to know

- Other computers cannot reach the model. Launchpad refuses a network `--host` in `EXTRA_ARGS`, unless you set
  `LP_ALLOW_LAN=1`.
- The speed is this computer's. Several programs that use the model at the same time share it.
