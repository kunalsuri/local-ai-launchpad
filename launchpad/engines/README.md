# Engines: models that llama.cpp does not run

An **engine** is a small program that runs one kind of model the launchpad cannot run through `llama-server`, such as
an OCR pipeline or a speech model. It works the way `llama-server` already does: the launchpad did not write it, keeps its
code out of `launchpad/utils/`, and talks to it over HTTP on 127.0.0.1. The owner's decision is
[D-10](../dev/decisions.md); the entry point for agents is [AGENTS.md](../../AGENTS.md).

A vision model that llama.cpp runs (a `.gguf` with its `mmproj` projector) is **not** an engine: it stays on the
`llama-server` path, which already loads the projector.

## What is here

| Path | What it is |
| --- | --- |
| [engine_server.py](engine_server.py) | The server code every engine shares: 127.0.0.1 only, Host and Origin checks, a size cap, JSON replies, an optional page at `GET /`. Standard library only |
| [_template/](_template/README.md) | Copy this folder to add an engine |
| [ocria/](ocria/README.md) | OCRia-nano: local OCR of PDFs and pictures, run by LiteParse |

`python launchpad/utils/engines.py --list` lists the engines, their licences, the hosts their setup contacts and whether
each is set up; `--check` fails when one breaks the contract below.

## The contract

Each engine is a folder `launchpad/engines/<name>/` (lower-case letters, digits, dashes) with:

| File | Rule |
| --- | --- |
| `engine.json` | `name` (the folder's), `title`, `kind` (`ocr`, `speech`, `embedding`, `image`, `other`), `summary`, `entry`, `requirements`, `setup` (the options of the setup step), `hosts` (every host setup contacts, bare names), `licence` (`name`, an `https://` `url`, a plain-words `summary`), `api` (`health` and `routes`; `page` when it serves one) |
| `requirements.txt` | Every package pinned to one version (`name==version`) |
| `server.py` | Started with `--port N` it serves on 127.0.0.1 through `engine_server.make_server`; with the `setup` options it downloads what it needs, once. It imports its own packages only inside functions |
| `README.md` | What it does, its licence in plain words, how to set it up |

And outside the folder:

- **Tests:** `launchpad/tests/test_engine_<name>.py`, which runs on the project's Python without the engine's packages
  (a fake stands in for the model). `test_engines.py` fails if it is missing.
- **Environment:** the engine's packages go into `.engines/<name>/` (git-ignored), built from the project's own
  Python 3.14, never into `.venv`.
- **Files it downloads** go under `models/engines/` (git-ignored), never into the repository.
- **The ledger:** `launchpad/dev/layout.md` names the folder and its files; `launchpad/dev/changes.md` gets an entry.

Serving needs no network: anything to download happens in the setup step, and `hosts` says where it goes.

**A page of its own.** An engine may give `make_server` a `page`: one single-file page in `launchpad/ui/<page>/`, kept in
step with the shared look by `launchpad/tools/ui_sync.py`. The engine serves it at `GET /` with a policy that runs only
that page's script (a fresh nonce on each answer) and lets it talk to this engine only. Served from the engine's own
address, the page passes the Origin check as it is: the engine still refuses every other web page. The OCR engine does
this ([the OCR page](../docs/guides/ocr.md)); its page is tested by `ocr_harness.js` and, in a real browser against the
real engine server, `ocr_check.js`.

## Add one

1. Copy `_template/` to `<name>/`, set `name` in `engine.json` to the folder name, fill in the rest.
2. Write `launchpad/tests/test_engine_<name>.py` first (see `test_engine_ocria.py`): the inputs you accept and refuse,
   the reply shape, a failure said in words.
3. Put the model call in `server.py`, importing the packages inside the function.
4. Run `python launchpad/utils/engines.py --check` and `python launchpad/tests/run.py -k engine`.
5. Try it for real in its own environment ([ocria/README.md](ocria/README.md) shows the commands).

Something you only want to try goes to [launchpad/lab/](../lab/README.md) first.

## Not built yet

The launchers do not set up or start engines yet, and the Guard is not in front of them: D-10 step 2, rows B-80 and
B-81 in [the backlog](../dev/backlog.md). Until then, set up and start an engine by hand, as its README says. The OCR
engine has its page (D-10 step 3, B-82); the measure of its quality on real scans is still open (B-83).
