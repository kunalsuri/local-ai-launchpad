# local-ai-launchpad documentation

Run a language model on your own computer with [llama.cpp](https://github.com/ggml-org/llama.cpp), from a page in your
browser or from a terminal. These pages explain how, one task at a time. For a short summary, read the project's
[README](../README.md).

## Start here

| If you want to… | Read |
| --- | --- |
| Go from nothing to a first reply, on Windows, macOS or Linux | [Getting started](getting-started.md) |
| Know what every screen of the setup page does and checks | [The setup page: full reference](setup-page.md) |
| Look up a command, an environment variable or a fix | [Reference: commands, settings and fixes](reference.md) |
| See how coding agents build this project, and use the method in yours | [How this project is built](how-it-is-built.md) |

## Guides

Each guide does one thing, from start to finish.

| Guide | What you get |
| --- | --- |
| [Run a model from the terminal](guides/serve.md) | Start a model with `serve`, from its menus or from a script |
| [Summarize, explain code, rewrite](guides/tasks.md) | Three everyday jobs on the **Tasks** page |
| [Translate text](guides/translation.md) | A translator for 24 languages on the **Translation** page |
| [Ask a decision model typed questions](guides/decision-models.md) | Answers with probabilities on the **Decisions** page |
| [Read the text of a scan or a photo](guides/ocr.md) | The text of a PDF or picture, with **OCR** under **Labs** |
| [Find out which model you like more](guides/blind-test.md) | Two models answer your prompts. You vote, then you see their names (**Labs**) |
| [Compare speech-to-text engines](guides/speech-lab.md) | The text and speed of two engines on one recording (**Labs**) |
| [Dictate with your voice on your own computer](guides/dictation.md) | Which dictation tools keep your voice on the computer, and the setting for it |
| [Use the model from other programs](guides/other-programs.md) | The settings for Open WebUI, AnythingLLM, Continue, aider, OpenCode and any OpenAI-API program |
| [Install and run an app: Open WebUI and MLflow](guides/external-apps.md) | A chat app, and a trace server for your agents: install, use, update and remove them |
| [Watch what the local AI does](guides/security.md) | What the **Guard** checks, logs and blocks, and what it cannot do |

## Pictures and videos

Pictures here are made by a script from the real program, never mocked up:
[the rules and how to make them](../launchpad/tools/docs-media/README.md).

## For contributors

- [Development guide](dev/README.md) covers the project map, decisions, open work and feature plans.
- [AGENTS.md](../AGENTS.md) (referenced by [CLAUDE.md](../CLAUDE.md)): the rules for code in this project, and the map of
  the repository. [launchpad/tests/README.md](../launchpad/tests/README.md): the test workflow.

### Writing these pages

- **Say only what the program does.** Check each claim against the code or by running it, and name the file when a
  reader may want to check too. When behaviour differs by operating system, say which.
- **One task per guide**, in the order a person does it. Start with what is needed; end with what to do when it fails.
- **Simple Technical English.** Short, active sentences with one idea each: at most 20 words in a step and 25 elsewhere.
  One name for one thing. Use a list or a table for facts.
- **No test reports.** Say what was not checked, in one line. How a check was done belongs in the pull request.
- **Name things as the screen names them**: **Start the Model**, **Open the chat**, *General chat*. Buttons in bold,
  menu items and options in italics, commands and files in `code`.
- **Commands for every OS** the step applies to: `launchpad.bat …` for Windows, `./launchpad.sh …` for Linux and macOS.
- **Pictures come from `launchpad/tools/docs-media/capture.py`** only ([rules](../launchpad/tools/docs-media/README.md)), and only files
  listed in [media/manifest.json](media/manifest.json) may appear on a page. `launchpad/tests/test_docs.py` checks this, and that
  every link and `#anchor` in these pages resolves.
