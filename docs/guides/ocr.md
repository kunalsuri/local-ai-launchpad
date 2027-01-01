# Read the text of a scan or a photo: the OCR page

Give the page a scanned PDF or a picture. It gives you the text, as Markdown and as plain text. Your computer does the
work, on its processor, with a small OCR model (OCRia-nano, run by LiteParse). Back to the
[documentation home](../README.md).

## Before you start: read the licence

The OCRia-nano model has its own licence. It is free for research, personal use, and commercial use by organisations under
$2M annual revenue and $2M total funding. It limits products that compete with LlamaIndex's. Read
[the engine's page](../../launchpad/engines/ocria/README.md) and the full licence before you use it. The OCR page has a
**Read the licence** link.

## Set it up, once

The setup page cannot install this engine yet. Run these commands once, in the project folder. They need `uv` and the
network ([what they contact](../../launchpad/engines/ocria/README.md#set-it-up-by-hand-until-the-launchers-do-it)). The
OCR page shows the same commands with copy buttons.

On Windows PowerShell:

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

The last line downloads the model (about 64 MB). Then press **Check again** on the OCR page.

## Start the OCR model

1. Open the setup page, then choose **Labs** → **OCR**.
2. Press **Start OCR model**. Wait until the page says *Running*.
3. Press **Stop OCR model** when you finish. If you stop the setup page, this stops too.

The OCR model and the chat model can run at the same time. Both use memory.

## Read a file

1. Drop a file on the box, or press **Choose file**. You can use PDF, PNG, JPEG and TIFF, up to 32 MB, one file at a time.
2. Wait. One page takes a few seconds. A long PDF takes longer, because its pages are read one after another.
3. Read the text in **Markdown** (with headings and tables) or **Plain text** (without layout).
4. Press **Copy**, or **Save .md** / **Save .txt**.

- **Stop** ends only the wait. The engine still finishes this file before it reads the next one.
- In a PDF with several pages, each page starts with `<!-- Page 2 -->` in Markdown, or `--- Page 2 ---` in plain text.
- **Check the plain text when every line matters.** The Markdown can lose a line. In one real run, the title of an invoice
  was only in the plain text.

## What stays on your computer

- The page sends your file only to the setup page, which gives it to the OCR engine. The engine answers only this computer,
  and refuses requests from web pages.
- The engine copies the file to a private temporary folder, and deletes it after it reads the file. The page keeps no
  history.
- The engine needs no network to read a file. It was not checked that it opens no connection. The Guard does not watch the
  OCR engine yet.

## When it fails

| The page says | What to do |
| --- | --- |
| *Not set up*, with commands | Run the commands (see [Set it up, once](#set-it-up-once)), then press **Check again** |
| *The OCR model is not installed on this computer yet* | Run the command shown (it ends in `--pull`), then press **Check again** |
| *The OCR engine stopped before it was ready* | Read *What the OCR engine printed*. Often a package is missing: run the setup commands again. Then press **Start OCR model** |
| *The OCR engine stopped unexpectedly* | Read *What the OCR engine printed*, then press **Start OCR model** again |
| *No free port was found for the OCR engine* | Port 8091 and the hundred ports above it are in use. Stop a program that uses one |
| *The OCR engine is not running. Press Start first.* | Start it again |
| *This page is not signed in* | Start Launchpad again: it prints a new link |
| *The setup page is not answering. Is the launchpad still running?* | Start Launchpad again |
| *was not read: choose a PDF, PNG, JPEG or TIFF file* | Save the document as a PDF or a picture first |
| *the limit is 32 MB*, or *The file is larger than 32 MB.* | Split the PDF, or save the picture at a lower resolution |
| *Could not read ...: Send a PDF, PNG, JPEG or TIFF file.* | The file's name says PDF or picture, but its content is something else |
| *Could not read ...: The engine failed: ...* | The engine cannot read this file, but it still runs. The words after *failed* come from LiteParse |
| *The OCR engine did not answer: ...* | The engine stopped or hung. Look at its state at the top of the page, then start it again |
| *No text was found in this file* | A photo that is blurred, dark or at an angle is hard to read. Try a better picture |
