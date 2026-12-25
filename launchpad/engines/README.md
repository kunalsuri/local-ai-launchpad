# Engines: models that llama.cpp does not run

An **engine** is a small program that runs one kind of model the launchpad cannot run through `llama-server`, such as
an OCR pipeline or a speech model. It works the way `llama-server` already does: the launchpad did not write it, keeps its
code out of `launchpad/utils/`, and talks to it over HTTP on 127.0.0.1. The entry point for agents is [AGENTS.md](../../AGENTS.md).

A vision model that llama.cpp runs (a `.gguf` with its `mmproj` projector) is **not** an engine: it stays on the
`llama-server` path, which already loads the projector.

## What is here

| Path | What it is |
| --- | --- |
| [engine_server.py](engine_server.py) | The server code every engine shares: 127.0.0.1 only, Host and Origin checks, a size cap, JSON replies. Standard library only |
| [_template/](_template/README.md) | Copy this folder to add an engine |
| [ocria/](ocria/README.md) | OCRia-nano: local OCR of PDFs and pictures, run by LiteParse |
| [transcribe/](transcribe/README.md) | Nemotron 3.5 ASR streaming: speech to text as you speak, run by transcribe.cpp |

`python launchpad/utils/engines.py --list` lists the engines, their licences, the hosts their setup contacts and whether
each is set up; `--check` fails when one breaks the contract below.

## The contract

Each engine is a folder `launchpad/engines/<name>/` (lower-case letters, digits, dashes) with:

| File | Rule |
| --- | --- |
| `engine.json` | `name` (the folder's), `title`, `kind` (`ocr`, `speech`, `embedding`, `image`, `other`), `summary`, `entry`, `requirements`, `setup` (the options of the setup step), `hosts` (every host setup contacts, bare names), `licence` (`name`, an `https://` `url`, a plain-words `summary`), `api` (`health` and `routes`; `page` when it serves one) |
| `requirements.in`, `requirements.txt` | `requirements.in` names the packages. `requirements.txt` is made from it with `uv pip compile --universal --python-version 3.14 --generate-hashes`: every package, the ones they need too, is pinned to one version (`name==version`) with its sha256 hashes. Install it with `--require-hashes` |
| `server.py` | Started with `--port N` it serves on 127.0.0.1 through `engine_server.make_server`; with `--listen-socket` (the launcher adds it) it serves on the port the launcher already holds, passed to `make_server` as `sock=engine_server.listen_socket(...)`, so no other program can take that port first; with the `setup` options it downloads what it needs, once. It imports its own packages only inside functions |
| `README.md` | What it does, its licence in plain words, how to set it up |

And outside the folder:

- **Tests:** `launchpad/tests/test_engine_<name>.py`, which runs on the project's Python without the engine's packages
  (a fake stands in for the model). `test_engines.py` fails if it is missing.
- **Environment:** the engine's packages go into `.engines/<name>/` (git-ignored), built from the project's own
  Python 3.14, never into `.venv`.
- **Files it downloads** go under `models/engines/` (git-ignored), never into the repository.
- **The ledger:** `docs/dev/layout.md` names the folder and its files.

Serving needs no network: anything to download happens in the setup step, and `hosts` says where it goes.

**A page for an engine** belongs to the setup page, not to the engine. The OCR engine's page is `/ocr` on the setup
page ([the OCR page](../../docs/guides/ocr.md)): `launchpad/utils/ocr_engine.py` (on `engine_host.py`) starts and stops the engine with its own
Python and forwards each file to it on 127.0.0.1, so the browser talks only to the setup page (with its token) and the
engine keeps refusing every web page.

## Add one

1. Copy `_template/` to `<name>/`, set `name` in `engine.json` to the folder name, fill in the rest.
2. Write `launchpad/tests/test_engine_<name>.py` first (see `test_engine_ocria.py`): the inputs you accept and refuse,
   the reply shape, a failure said in words.
3. Put the model call in `server.py`, importing the packages inside the function.
4. Run `python launchpad/utils/engines.py --check` and `python launchpad/tests/run.py -k engine`.
5. Try it for real in its own environment ([ocria/README.md](ocria/README.md) shows the commands).

Something you only want to try goes to [launchpad/lab/](../lab/README.md) first.

## Not built yet

The launchers do not set up engines yet: set one up by hand, as its README says. The setup server starts and stops the
OCR engine (the OCR tab) and the transcribe engine (`launchpad/utils/transcribe_engine.py`, through `/api/transcribe*`
with the page token). What the two share is in `launchpad/utils/engine_host.py`. The Guard is not in front of the engines (they run no tools), but it watches the transcribe
engine's network: any connection beyond this computer is reported as "transcribe engine". The Guard does not watch
the OCR engine. The measure of the OCR engine's quality on real scans is still open.
