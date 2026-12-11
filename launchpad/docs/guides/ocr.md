# Read the text of a scan or a photo: the OCR page

A page where you drop a scanned PDF or a picture and get its text back, as Markdown and as plain text. The reading is
done on your computer, on the CPU, by the OCR engine (OCRia-nano, run by LiteParse). It is not a llama.cpp model: it
runs as its own small server, and that server shows this page. Back to the [documentation home](../README.md).

## Before you start: read the licence

OCRia-nano's model files are under their own licence, not the project's. It is free for research, personal use and
commercial use by organisations under $2M annual revenue and $2M total funding, with limits on products that compete
with LlamaIndex's. Read [the engine's page](../../engines/ocria/README.md) and the full licence before you use it.

## Set it up, once

The launchers do not do this yet: you run three commands, from the repository root. They need `uv` (the launchers
already need it) and the network, once. The full list of what they contact is in
[the engine's page](../../engines/ocria/README.md#set-it-up-by-hand-until-the-launchers-do-it).

On Windows PowerShell:

```powershell
$env:UV_PYTHON_INSTALL_DIR = "$PWD\.python"; $env:UV_MANAGED_PYTHON = "1"
uv venv --managed-python --python 3.14 .engines\ocria
uv pip install --python .engines\ocria\Scripts\python.exe -r launchpad\engines\ocria\requirements.txt
.engines\ocria\Scripts\python.exe launchpad\engines\ocria\server.py --pull
```

On macOS or Linux:

```bash
export UV_PYTHON_INSTALL_DIR="$PWD/.python" UV_MANAGED_PYTHON=1
uv venv --managed-python --python 3.14 .engines/ocria
uv pip install --python .engines/ocria/bin/python -r launchpad/engines/ocria/requirements.txt
.engines/ocria/bin/python launchpad/engines/ocria/server.py --pull
```

## Open the page

Start the engine (Windows, then macOS or Linux):

```powershell
.engines\ocria\Scripts\python.exe launchpad\engines\ocria\server.py
```

```bash
.engines/ocria/bin/python launchpad/engines/ocria/server.py
```

It prints `OCRia-nano is ready. Open http://127.0.0.1:8091/ in your browser.` Open that address. Keep the window open
while you use the page; **Ctrl+C** in it stops the engine. `--port` changes the port.

The badge at the top right says **OCRia-nano** when the engine has its model. If it says *model not installed*, the
`--pull` step above was not run (or its download failed): stop the engine, run that step, start the engine again and
reload the page.

## Use it

1. Drop a file on the box, or press **Choose file**. PDF, PNG, JPEG and TIFF are read, up to 32 MB. If you drop several,
   only the first is read, and the page says so.
2. The button becomes **Stop** while the engine reads. A page takes a few seconds on the CPU; a long PDF takes
   longer, because its pages are read one after another. **Stop** stops the page from waiting: the engine still finishes
   that file before it reads the next one.
3. The text appears in **Markdown** (headings and tables kept as Markdown). Press **Plain text** for the text as the
   model read it, without layout. Below the text: how many pages and how long it took.
4. **Copy** copies the view on screen. **Save .md** (or **Save .txt** in Plain text) saves it as a file named after
   yours.

In a PDF of several pages, each page starts with a line `<!-- Page 2 -->` in Markdown (a comment, hidden when the
Markdown is shown as a page) or `--- Page 2 ---` in plain text.

**Check the plain text when every line matters.** The step that makes the Markdown can leave out a line the model read:
on a real run, an invoice's title was missing from the Markdown but present in the plain text
([backlog row B-86](../../dev/backlog.md)).

## What stays on your computer

The page talks only to the engine that served it, at `127.0.0.1`: the engine answers no other computer, and refuses
requests sent by any other web page or under another host name. The engine copies your file to a private temporary
folder for the reader and deletes it once the file is read. The page keeps no history. The engine needs no network to
read a file (only the setup step downloads); that it opens no connection while reading is not checked yet
([backlog row B-83](../../dev/backlog.md)).

The Guard does not watch the OCR engine yet ([backlog row B-81](../../dev/backlog.md)).

## When it fails

| The page says | What to do |
| --- | --- |
| *engine not reachable*, or *The OCR engine is not answering* | The engine's window was closed or stopped: start it again, then reload the page |
| *model not installed* | Run the `--pull` step above, start the engine again, reload |
| *was not read: choose a PDF, PNG, JPEG or TIFF file* | Save the document as a PDF or a picture first |
| *was not read: it is ... and the limit is 32 MB* | Split the PDF, or save the picture at a lower resolution |
| *Could not read ...: Send a PDF, PNG, JPEG or TIFF file.* | The file's name says picture or PDF, but its content is not one: the engine reads the type from the file's first bytes |
| *Could not read ...: The engine failed: ...* | The reader itself failed on this file; the engine keeps running. The words after *failed* are LiteParse's |
| *No text was found in this file* | The model found no text. A photo that is blurred, dark or at an angle reads badly |
