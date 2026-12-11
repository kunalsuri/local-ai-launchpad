# Read the text of a scan or a photo: the OCR page

The **OCR** tab of the setup page. Start the OCR model, drop a scanned PDF or a picture, and get its text back, as
Markdown and as plain text. The reading is done on your computer, on the CPU, by the OCR engine (OCRia-nano, run by
LiteParse). It is not a llama.cpp model: the setup page starts it as its own small program, next to the chat model if
one is running, and stops it when you press **Stop OCR model** or close the setup page. Back to the
[documentation home](../README.md).

## Before you start: read the licence

OCRia-nano's model files are under their own licence, not the project's. It is free for research, personal use and
commercial use by organisations under $2M annual revenue and $2M total funding, with limits on products that compete
with LlamaIndex's. The OCR page shows this summary and a **Read the licence** link until the model is started. Read
[the engine's page](../../engines/ocria/README.md) and the full licence before you use it.

## Set it up, once

The setup page cannot build the engine's own Python yet ([backlog row B-80](../../dev/backlog.md)): you run these
commands once, from the repository root. They need `uv` (the launchers already need it) and the network, once. The
full list of what they contact is in
[the engine's page](../../engines/ocria/README.md#set-it-up-by-hand-until-the-launchers-do-it). The OCR page shows the
same commands for your system, each with a copy button, while the engine is not set up.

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

The last line downloads the model. Then press **Check again** on the OCR page.

## Start the OCR model

1. Open the setup page (`./launchpad.sh`, or `launchpad.bat` / `launchpad.command`) and press the **OCR** tab at the top.
2. Press **Start OCR model**. The page says *Starting the OCR model...*, then *Running*. The setup page picks a free
   port on 127.0.0.1 for the engine (8091 or the next free one); you never need it.
3. **Stop OCR model** stops it. Closing the setup page (**Ctrl+C** in its window) stops it too.

The OCR model and the chat model are separate: starting one does not stop the other. Both use memory; the OCR model is
small (about 64 MB of model files).

## Read a file

1. Drop a file on the box, or press **Choose file**. PDF, PNG, JPEG and TIFF are read, up to 32 MB. If you drop several,
   only the first is read, and the page says so. Until the model is running, the box says why it is off.
2. The button becomes **Stop** while the engine reads. A page takes a few seconds on the CPU; a long PDF takes longer,
   because its pages are read one after another. **Stop** stops the page from waiting: the engine still finishes that
   file before it reads the next one.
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

The page sends your file only to the setup page, on this computer, with the page's token. The setup page passes it to
the OCR engine on 127.0.0.1, which answers no other computer and refuses requests sent by any web page. The engine
copies the file to a private temporary folder for the reader and deletes it once the file is read. The page keeps no
history. The engine needs no network to read a file (only the setup step downloads); that it opens no connection while
reading is not checked yet ([backlog row B-83](../../dev/backlog.md)). The Guard does not watch the OCR engine yet
([backlog row B-81](../../dev/backlog.md)).

## When it fails

| The page says | What to do |
| --- | --- |
| *Not set up*, with commands | Run the commands (see "Set it up, once"), then press **Check again** |
| *The OCR model is not installed on this computer yet* | Run the command shown (it ends in `--pull`), then press **Check again** |
| *Failed*, with *The OCR engine stopped before it was ready* and its output | Read the output under *What the OCR engine printed*: it is the engine's own error (often a missing package: run the setup commands again). Then press **Start OCR model** |
| *The OCR engine stopped unexpectedly* | The engine quit while running; its output is under *What the OCR engine printed*. Press **Start OCR model** again |
| *No free port was found for the OCR engine* | Ports 8091 and the hundred above it are all taken: stop a program that uses one |
| *The OCR engine is not running. Press Start first.* | The engine was stopped (by you, or it quit) before the file was sent: start it again |
| *The setup page is not answering. Is the launchpad still running?* | The setup page's window was closed: start the launcher again |
| *was not read: choose a PDF, PNG, JPEG or TIFF file* | Save the document as a PDF or a picture first |
| *the limit is 32 MB*, or *The file is larger than 32 MB.* | Split the PDF, or save the picture at a lower resolution |
| *Could not read ...: Send a PDF, PNG, JPEG or TIFF file.* | The file's name says picture or PDF, but its content is not one: the engine reads the type from the file's first bytes |
| *Could not read ...: The engine failed: ...* | The reader itself failed on this file; the engine keeps running. The words after *failed* are LiteParse's |
| *The OCR engine did not answer: ...* | The engine quit or hung while reading. Look at its state at the top of the page, then start it again |
| *No text was found in this file* | The model found no text. A photo that is blurred, dark or at an angle reads badly |
