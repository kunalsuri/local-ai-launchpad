# Open WebUI

[Open WebUI](https://github.com/open-webui/open-webui) is a chat app in your browser with conversation history and
document upload. The launchpad installs version 0.14.0 into `.external-apps/open-webui/`, starts it on
`http://127.0.0.1:3000` and points it at your local model through the Guard. The code is downloaded from PyPI on your
computer; it is not part of this project. The recipe is [app.json](app.json); the rules for recipes are in
[the external apps README](../README.md). The steps for users are in
[Install and run an app](../../../docs/guides/external-apps.md).

## Licence in plain words

Open WebUI uses the **Open WebUI License**: BSD-3-Clause plus a branding clause. You may use, change and share it. You
may not remove or change the "Open WebUI" name and logo unless your deployment has 50 or fewer users in any rolling 30
days, you have written permission, or you hold an enterprise licence. The launchpad never changes its branding. Read the
licence yourself: [LICENSE at v0.14.0](https://github.com/open-webui/open-webui/blob/v0.14.0/LICENSE). Not legal advice.

## Install, start, stop, open

| To | Do |
| --- | --- |
| Install | On the setup page's Open WebUI card (**Settings**, under **Apps you can install**) press **Install** (it shows the licence and the network warning first; pressing it is your consent), or run `launchpad app install open-webui` (it shows the same text and asks y/N) |
| Start | On the page press **Start** (a chat must be running: Open WebUI reaches the model through the guarded address), or `launchpad app start open-webui [--port N]` in a terminal, where N is the guarded address's port (default 8080, where `serve`'s Guard answers). Ctrl+C stops it |
| Stop | **Stop** on the page. There is no `launchpad app stop`: stopping by process id could hit a reused id |
| Open | **Open WebUI** on the page, or `http://127.0.0.1:3000` |

The install is large (it includes a machine-learning stack); size not measured yet. It installs Python 3.12 into
`.python/` (Open WebUI 0.14.0 needs Python 3.11 or 3.12; the project itself runs on 3.14), creates
`.external-apps/open-webui/env` and installs `open-webui==0.14.0`. The install contacts `pypi.org`,
`files.pythonhosted.org` and `github.com` (uv's Python download; unchecked).

## How it is started

The command is `open-webui serve --host 127.0.0.1 --port 3000`. Open WebUI's own default would be `0.0.0.0:8080`: the
whole network, and the port llama-server uses. This was read in the Open WebUI v0.14.0 source (tag `v0.14.0`).

| Environment | Why |
| --- | --- |
| `DATA_DIR=.external-apps/open-webui/data` | Open WebUI otherwise keeps its data inside its package folder. Set from the first start |
| `WEBUI_SECRET_KEY` from a file made at install | Open WebUI would otherwise write `.webui_secret_key` in the current folder |
| `WEBUI_AUTH=True`, `ENABLE_SIGNUP=False` | Login stays on and nobody can sign up. Open WebUI answers every web origin by default (`CORS_ALLOW_ORIGIN` is `*` in its config.py) and does not check the Host header, so with login off any page open in your browser could drive it, admin features that run Python included |
| `WEBUI_ADMIN_EMAIL=you@launchpad.local`, `WEBUI_ADMIN_PASSWORD` from a file made at install (`admin`) | The one account, made by Open WebUI at its first start when it has no user (its main.py). **Copy password** on the card copies it; it is never shown on the page |
| `CORS_ALLOW_ORIGIN=http://127.0.0.1:3000;http://localhost:3000` | Only its own pages may call its API from a browser |
| `ENABLE_PERSISTENT_CONFIG=False` | Settings come from the environment on every start, so a moved guarded address is picked up |
| `ENABLE_OLLAMA_API=False` | No Ollama connection, and no probe of `localhost:11434` |
| `ENABLE_OPENAI_API=True` | The model is reached as an OpenAI-API server |
| `OPENAI_API_BASE_URLS` = the guarded address + `/v1` | Every request goes through the Guard |
| `OPENAI_API_KEYS` = the app's key | The Guard names its requests `open-webui` |
| `ENABLE_VERSION_UPDATE_CHECK=false` | It would call `update.openwebui.com` |
| `ENABLE_COMMUNITY_SHARING=False` | No sharing to Open WebUI's community site |
| `ENABLE_WEB_SEARCH=False` | No web search until you choose to turn it on |

It gets only the basics of your environment (PATH, language, temp folders, proxy and certificate settings), as MLflow
does: no API key or token you set in your shell (`HF_TOKEN`, cloud keys, `CUSTOM_NAME` and `LICENSE_KEY`, which make it
contact `api.openwebui.com`) reaches it. Its home folder is its data folder, so the document-search model it downloads
is kept there too.

**Admin-panel changes do not survive a restart.** Because settings come from the environment on every start
(`ENABLE_PERSISTENT_CONFIG=False`), what you change in Open WebUI's admin panel is lost when it restarts. Your chats and
uploaded documents are kept in `data/`.

## What it may still connect to

- **huggingface.co.** On every start it fetches (the first time) or checks for updates (later) the document-search model
  `sentence-transformers/all-MiniLM-L6-v2`. This cannot be turned off without breaking document search.
- **Services you choose.** Features you turn on in its settings (web search, image generation, speech) contact the services
  you pick there.

## Not checked yet

What the browser side of Open WebUI loads from the internet (for example the Python-in-the-browser code runner, fonts and
icons): not checked. Anything else not listed above is also unchecked, not known to be absent.

## Where the data is, and how to remove it

Chats and settings are in `.external-apps/open-webui/data/`. To remove Open WebUI and everything it stored, stop it and
delete the folder `.external-apps/open-webui/` (or the folder `LP_APPS_DIR` points to). Python 3.12 stays in `.python/`.
