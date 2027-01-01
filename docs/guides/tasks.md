# Summarize, explain code, rewrite: the Tasks interface

One page for three everyday jobs: **Summarize** a text, **Explain code**, **Rewrite** a draft. The model on your computer
answers. Back to the [documentation home](../README.md).

## Open it

**From the setup page:** press **Start the Model**. When the model runs, press **Tasks**. The page opens in a new tab.

**From a terminal:** start [`serve`](serve.md) and choose *Tasks*, or skip the menu:

```bash
UI=tasks ./launchpad.sh serve            # Linux, macOS
```

```powershell
$env:UI = "tasks"; launchpad.bat serve    # Windows PowerShell
```

The page opens at `http://127.0.0.1:8080` (or your `PORT`). The model's name is at the top right.

## Use it

1. Choose a task: **Summarize**, **Explain code** or **Rewrite**.
2. Paste your text or code into the box.
3. Choose the option next to it:

   | Task | Option | Choices |
   | --- | --- | --- |
   | Summarize | *Length* | *A few bullet points*, *One paragraph*, *Detailed, by section* |
   | Explain code | *For* | *A beginner*, *A developer* |
   | Rewrite | *Tone* | *Plainer and clearer*, *More formal*, *Friendlier*, *Shorter* |

4. Press **Run**, or **Ctrl+Enter** (**⌘+Enter** on a Mac). The answer appears as the model writes it. **Stop** ends it.
5. Press **Copy** to copy the answer. Below it you see the number of tokens, the time and the speed.

**Check an answer before you rely on it.** A small model can leave out a point, add one, or miss a bug.

## Open a file

Press **Open file**, or drag a file onto the box. Your browser reads the file and puts its text into the box. You can edit
the text before you press **Run**.

- The picker shows `.txt`, `.md` and common code files. Any other plain UTF-8 text file opens too.
- For **Explain code**, the file's extension tells the model the language. Pasted code has no such hint.
- A file over **1 MB**, or one that is not text (an image, a program, a zip), is not opened. The page gives the reason and
  keeps your text.
- If you drop several files, only the first is opened.

## History

Below the answer, **History** lists your last 20 finished results.

- Click an item to put its task, option, text and answer back on the page.
- The bin button deletes one item. **Clear history** asks first, then deletes all. You cannot undo it.
- An answer that failed or that you stopped is not saved.
- Text longer than 2,000 characters is saved shortened.

History is only in this browser's storage (`localStorage`). It stays after you close the page. Another browser or computer
does not see it. If the browser does not allow this storage (private mode, for example), the page says so. It then keeps
the items until you close or reload the page.

## What the model is asked

The page sends your text with an instruction (`TASKS` in `launchpad/ui/tasks/index.html`). In short:

- **Summarize**: use only what the text says. Answer in the language of the text.
- **Explain code**: say what the code does, go through it step by step, then list possible bugs and risks. For a beginner,
  avoid jargon and explain every term.
- **Rewrite**: keep the meaning and the language. Add no information.

## Privacy

Your text goes only to the model on this computer. The page loads nothing from the internet.
