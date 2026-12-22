# local-ai-launchpad documentation

Run a language model on your own computer with [llama.cpp](https://github.com/ggml-org/llama.cpp), from a page in your
browser or from a terminal. These pages explain how, one task at a time. The project's [README](../README.md) is the
one-page summary; this folder goes further.

## Start here

| If you want to… | Read |
| --- | --- |
| Go from nothing to a first reply, on Windows, macOS or Linux | [Getting started](getting-started.md) |
| Know what every screen of the setup page does and checks | [The setup page: full reference](setup-page.md) |
| Look up a command, an environment variable or a fix | [Reference: commands, settings and fixes](reference.md) |

## Guides

Each guide does one thing, from start to finish.

| Guide | What you get |
| --- | --- |
| [Run a model from the terminal](guides/serve.md) | The `serve` menus, what it passes to llama-server, and running it from a script |
| [Summarize, explain code, rewrite](guides/tasks.md) | The **Tasks** interface |
| [Translate text](guides/translation.md) | The **Translation** interface |
| [Ask a decision model typed questions](guides/decision-models.md) | The **Decisions** page: choice, score and true-or-false questions about a text, answered with probabilities |
| [Read the text of a scan or a photo](guides/ocr.md) | **OCR** under **Labs** reads a PDF or picture and returns Markdown and plain text |
| [Find out which model you like more](guides/blind-test.md) | **Blind Test** under **Labs** lets two models answer your prompts, hides their names until you vote, and keeps a scoreboard |
| [Compare speech-to-text engines](guides/speech-lab.md) | **Speech lab** under **Labs** runs whisper.cpp and the transcribe engine on one recording and compares their text, time to first word and speed |
| [Dictate with your voice on your own computer](guides/dictation.md) | Windows voice typing and Voice access, VS Code dictation, dictation in web pages: which keep your voice on the computer and the setting that makes sure of it |
| [Use the model from other programs](guides/other-programs.md) | The values to paste into any OpenAI-API program, Open WebUI, Continue, aider and OpenCode |
| [Install and run an app: Open WebUI and MLflow](guides/external-apps.md) | Install Open WebUI or MLflow (a trace server for your agents) into the project, start, open and stop it, what it may connect to, and how to remove it |
| [Watch what the local AI does](guides/security.md) | The **Guard** page: network, model file and agent checks, OpenCode with permission prompts, and how to check it yourself |

## Pictures and videos

Pictures here are made by a script from the real program, never mocked up:
[the rules and how to make them](../launchpad/tools/docs-media/README.md).

## Learn agentic software development

- [Starter file](learn/starter.md) sets up your own project so that a coding agent can take an approved plan to a tested
  pull request. Give it to any coding agent. This is a first draft for trial use.

## For contributors

- [Run an agent queue](guides/agent-queue.md) covers assignment, correction, review and recovery.

- [Agent workflow review](reports/agent-workflow.md) covers the evidence and experiment design.
- [Session summary experiment](reports/2026-12-21-orient.md) tests a change to the first command an agent runs.
- [Experiment 03](reports/2026-12-21-autonomous-development-experiment-03.md) tests the agent queue and a local system export.
- [Experiment 04](reports/2026-12-21-autonomous-development-experiment-04.md) tests recovery, independent review and CI corrections.
- [Experiment 05](reports/2026-12-22-autonomous-development-experiment-05.md) follows one feature from a single request to green CI and records which check found which defect.

- [Development guide](dev/README.md) covers the project map, decisions, open work and feature plans.
- [AGENTS.md](../AGENTS.md) (referenced by [CLAUDE.md](../CLAUDE.md)): the rules for code in this project, and the map of
  the repository. [launchpad/tests/README.md](../launchpad/tests/README.md): the test workflow.

### Writing these pages

- **Say only what the program does.** Check each claim against the code or by running it, and name the file when a
  reader may want to check too. When behaviour differs by operating system, say which.
- **One task per guide**, in the order a person does it. Start with what is needed; end with what to do when it fails.
- **Name things as the screen names them**: **Start the Model**, **Open the chat**, *General chat*. Buttons in bold,
  menu items and options in italics, commands and files in `code`.
- **Commands for every OS** the step applies to: `launchpad.bat …` for Windows, `./launchpad.sh …` for Linux and macOS.
- **Pictures come from `launchpad/tools/docs-media/capture.py`** only ([rules](../launchpad/tools/docs-media/README.md)), and only files
  listed in [media/manifest.json](media/manifest.json) may appear on a page. `launchpad/tests/test_docs.py` checks this, and that
  every link and `#anchor` in these pages resolves.
