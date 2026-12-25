---
sources: [launchpad/utils/ui_server.py, launchpad/utils/setup_common.py, launchpad/utils/setup_speech.py, launchpad/utils/setup_guard.py, launchpad/utils/setup_chat.py, launchpad/utils/setup_models.py, launchpad/utils/engine_host.py]
tests: [launchpad/tests/test_ui_server.py, launchpad/tests/test_engine_host.py, launchpad/tests/test_source_audit.py]
decisions: [D-20]
checked_at: a808aea
---
# The setup server

Answers the setup page and the Guard, New models, OCR, Speech lab and Blind Test pages on 127.0.0.1. Full text: the
module docstring of `launchpad/utils/ui_server.py`. User view: [the setup page guide](../../setup-page.md).

## Where to look
- `ui_server.py`: `ROUTES` (every URL), `make_handler` (Host, Origin and token checks), `serve` (one page per port), and
  class `App`: its state, what is busy, the llama.cpp install, `state()` and `tools()`.
- `App` gets the rest from one class per topic: `setup_speech.py` (OCR and Speech lab), `setup_guard.py` (the Guard, other
  programs, external apps), `setup_chat.py` (the chat, its settings, image support, all models at one address, Compare,
  Blind Test), `setup_models.py` (My models, deleting, New models, downloads).
- `setup_common.py`: what they share, such as `Job`, the `CONFLICTS` table and the launcher commands.
- `engine_host.py`: starts, watches and stops one engine. `ocr_engine.py` and `transcribe_engine.py` only add what differs.

## What must stay true
- Every `Route` says `token=`. Only `/api/instance` and `/api/session` are open.
- The browser sends the id of an offer (`App.offered`), never a repo or a file name.
- What may not start beside something else is in `CONFLICTS` only. An action asks `why_busy` and starts under `run_lock`.
- Where `self.lock` is needed too, `run_lock` is taken first, never after it.
- A request body is read before a refusal (rule 8).
- A topic never imports `ui_server`, no two classes of `App` define the same method, and each file has a size limit
  (`test_ui_server.TestTopicModules`).
- Only `engine_host.py` starts an engine or connects to it (`test_source_audit.TestSharedEngineHost`).

## Traps
- The topic classes have no `__init__`. They use attributes that `App.__init__` makes, so read that first.
- All methods share one name space. Python takes the first of two equal names and says nothing; the test above does.
- `utils/` stays flat: the source audit reads only `utils/*.py`, so a file in a subfolder would not be checked.
- Some tests read `ROUTES` and `App.state` as text from `ui_server.py`. Do not move them to a topic.
- To replace a name in a test, patch the module that uses it. A name moved to a topic is not looked up in `ui_server`.
