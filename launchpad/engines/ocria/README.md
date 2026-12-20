# OCRia-nano: local OCR of PDFs and pictures

Reads the text, tables and layout of scanned pages and photos on this computer, on the CPU, and returns Markdown.
[OCRia-nano](https://huggingface.co/llamaindex/OCRia-nano) is a set of small ONNX models (a line detector, a script
router, four text recognisers and a layout network, 32M parameters in all), run by LlamaIndex's
[LiteParse](https://github.com/run-llama/liteparse). It is not a llama.cpp model, so it runs as an engine
([the engines contract](../README.md)).

## Licence

LiteParse's code is Apache-2.0. **OCRia-nano's weights are not**: they are under the OCRia-nano Model License, based on
Open RAIL-M. It is free for research, personal use, and commercial use by organisations under $2M annual revenue and
$2M total funding. Larger organisations, and any OCR or document-parsing product that competes with LlamaParse or
LlamaCloud, need a commercial licence from LlamaIndex. Read [the full licence](https://huggingface.co/llamaindex/OCRia-nano/blob/main/LICENSE)
before you use it; this summary is not legal advice. The LICENSE that `--pull` saves comes from the v1.5.0 tag and is
titled "OCRia-nano-1"; the one on `main` (2026-12-10) says it covers every version, 1.5 included, with the same terms.

`--pull` gets the version LiteParse pins (2.23.3 pins OCRia-nano v1.5.0, the newest release on 2026-12-11; the
weights on `main` are the same files). A newer model needs a newer `liteparse==` pin in `requirements.txt`.

## Set it up (by hand, until the launchers do it)

It needs `uv` (the launchers already need it) and, once, the network. It contacts pypi.org and files.pythonhosted.org
(LiteParse), huggingface.co (the model, pinned to v1.5.0, each file checked against its SHA-256 by LiteParse), and
api.nuget.org or github.com (ONNX Runtime 1.31.1; whether LiteParse checks that archive's checksum is unverified). If you
have a Hugging Face token set (`HF_TOKEN`) or saved, LiteParse sends it to huggingface.co.

From the repository root, on Windows PowerShell:

```powershell
$env:UV_PYTHON_INSTALL_DIR = "$PWD\.python"; $env:UV_MANAGED_PYTHON = "1"
uv venv --managed-python --python 3.14 .engines\ocria
uv pip install --python .engines\ocria\Scripts\python.exe --require-hashes -r launchpad\engines\ocria\requirements.txt
.engines\ocria\Scripts\python.exe launchpad\engines\ocria\server.py --pull
```

On macOS or Linux:

```bash
export UV_PYTHON_INSTALL_DIR="$PWD/.python" UV_MANAGED_PYTHON=1
uv venv --managed-python --python 3.14 .engines/ocria
uv pip install --python .engines/ocria/bin/python --require-hashes -r launchpad/engines/ocria/requirements.txt
.engines/ocria/bin/python launchpad/engines/ocria/server.py --pull
```

The model and ONNX Runtime go into an `ocria-nano` folder inside `models/engines/` (about 64 MB of model files plus the
runtime). To put them elsewhere, set `LITEPARSE_MODEL_DIR` before `--pull` and before starting the engine.

## Use it

**From the setup page.** Open the **OCR** tab of the setup page, press **Start OCR model**, then drop a PDF or a
picture: you get its Markdown and plain text. The setup page starts this engine and passes each file to it.
[The OCR page guide](../../../docs/guides/ocr.md) says how to use it. The commands in "Set it up" above are also what that
page shows when the engine is not set up (`launchpad/utils/ocr_engine.py` reads them from this file).

Read one file and print its Markdown:

```powershell
.engines\ocria\Scripts\python.exe launchpad\engines\ocria\server.py --file scan.png
```

Or start it as a server on `http://127.0.0.1:8091` (`--port` changes the port) and send it a file:

```powershell
.engines\ocria\Scripts\python.exe launchpad\engines\ocria\server.py
curl.exe --data-binary "@scan.pdf" http://127.0.0.1:8091/v1/ocr
```

| Request | Answer |
| --- | --- |
| `GET /health` | `{"status": "ok", "engine": "ocria", "model": "ocria-nano", "model_installed": true}` |
| `POST /v1/ocr`, the file as the body (PDF, PNG, JPEG or TIFF, up to 32 MB) | `{"text": "...", "pages": [{"page": 1, "markdown": "...", "text": "..."}]}` |

Each page has its Markdown and its plain text. Use the text when every line matters: LiteParse's Markdown can drop a
line the model read (an invoice's title, in the run below).

The file's type is read from its first bytes, not its name. Anything else gets 415; a request from another web page
or another host name gets 403. The file is copied to a private temporary folder for LiteParse and deleted afterwards.

## Checked on a real run

On 2026-12-11, Windows x64, the project's Python 3.14.4: LiteParse 2.23.3 installed from its abi3 wheel, `--pull`
installed OCRia-nano 1.5.0 and ONNX Runtime 1.31.1 into `models/engines/`, and a rendered invoice (a title, two lines,
a ruled four-row table, a total) was read from a PNG, a JPEG and a PDF holding only that picture, in about 2.5 seconds
each on the CPU. Every line, number and table cell was right in all three, and the table came out as a Markdown
table, except that the Markdown left out the title (the plain text has it). Over HTTP, a PDF was read, a text file got
415, and another web page's Origin or another host name got 403.

## Not checked yet

Whether LiteParse checks ONNX Runtime's checksum, whether it is safe across threads (the engine sends one file at a time),
that it opens no connection while reading a file, its default DPI (its README says 250, its source 300), and how well it
reads real scans, photos and other scripts. The tests use a fake parser. The OCR page has been checked in Chromium
against the setup page with a stand-in engine, not yet with LiteParse and the real model. Record what you find in
[the backlog](../../../engineering/backlog.md).
