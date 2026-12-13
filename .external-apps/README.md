# External apps

Installed external apps (programs that use your local model, such as Open WebUI) go here on demand, one folder per app
(for example `.external-apps/open-webui/`). Each holds its own Python `env`, `data` for chats and settings, Guard
`key`, session `secret`, and sign-in `admin` password. Everything in this folder except this `README.md` is git-ignored
and stays strictly local to your computer (never uploaded).

See [launchpad/external-apps/README.md](../launchpad/external-apps/README.md) for how recipes work, and `LP_APPS_DIR` in
[launchpad/docs/reference.md](../launchpad/docs/reference.md#configuration) to change where apps are installed.
