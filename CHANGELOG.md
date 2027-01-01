# Changelog

What each release gives you. The guides linked here hold the details.

## 0.1.0 (2027-01-01)

### Start and set up
- One command starts the launchpad on Windows, macOS or Linux: `launchpad.bat`, `launchpad.command` or `launchpad.sh`.
- The home page shows your first ready model, with buttons to start, configure and stop it, and a "This computer" panel.
- Get a model: a recommendation for your computer, a download you can resume, checked with SHA-256, and a speed test.
- Two designs, Console and Studio, each light and dark. Change them with a button in the top bar, or with a link for a demo. See [the designs](launchpad/ui/designs/README.md).
- Presets for short chats, long documents or fastest replies, each with the memory it needs.
- Get and update llama.cpp: the latest stable release for your graphics card, verified before it is kept.

### Models
- Discover: new and trending Hugging Face models, rated for your computer. See [the setup page guide](docs/setup-page.md).
- "Tight fit" marks a file that needs almost all the memory a model may use, or that is cut down to 1 or 2 bits.
- My models: the model files on disk, comparison of models on the same prompts, and several models at one address.
- Model library: models from approved locations in one list. GGUF files run where they are.
- Decisions: ask a decision model typed questions about a text. See [the Decisions guide](docs/guides/decision-models.md).

### Using the model
- `serve` in a terminal starts a model with three chat pages: llama.cpp's own, Translation and Tasks.
- `serve`, a model comparison and the speed test do not start while another model is in memory. They say what to stop.
- Values to paste into other programs: OpenAI API clients, Continue, aider and OpenCode. See [other programs](docs/guides/other-programs.md).
- Open WebUI and MLflow are installed when you ask for them. The page offers an update when the installed version is older than the one this release names.

### Labs
- OCR: turn a PDF or a picture into Markdown and plain text. See [the OCR guide](docs/guides/ocr.md).
- whisper.cpp: found on your computer or installed for you, with its models listed.
- Speech lab: one recording to every speech engine, with the text, time to first word and speed side by side.
- Blind Test: two local models answer the same prompts. You vote without the names, and a scoreboard keeps the results.
- Dictation guide: dictate and keep your voice on your computer (Windows, VS Code, web pages).

### Safety
- The Guard checks network use, the model file and agent requests. It logs them, or blocks them in block mode. Its log also lists GET requests, with a limit per path.
- "This computer now" shows the memory, processor and graphics card in use, on the Guard page.
- Traces go to a local MLflow, on by default. A switch on the Guard page turns them off.
- The setup page opens with a link that works once. Other accounts that connect to its port cannot read it or use it. See [the setup page's token](docs/guides/security.md#the-setup-pages-token).

### Known limits
- The Guard cannot see inside a model. It matches known patterns, so a new trick can get past it.
- It checks only what the launchpad starts, and only traffic through the guarded address. Model comparison and the speed test run without it.
- A program running as you can read the key file and skip the Guard. Nothing sandboxes llama-server.
- The network check looks every 3 seconds. It can miss a short connection, and it reports a connection but does not stop it.
- Block mode does not stop a tool call written as plain text.
- The `ask` mode is not built yet; it works like `log`.
- The Guard does not watch the connections of Open WebUI or MLflow.
- On Windows, the access rights of the Open WebUI and MLflow data folders were not checked.
- On a shared computer, other accounts can use a running model through the guarded address. An account that holds the setup page's port while Launchpad is stopped can take its token later.
- See [the full list of limits](docs/guides/security.md#what-the-guard-cannot-do).
