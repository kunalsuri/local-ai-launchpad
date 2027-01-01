# Translate text: the Translation interface

Type a text, choose a language, and the model on your computer translates it. Back to the
[documentation home](../README.md).

## Open it

**From the setup page:** press **Start the Model**. When the model runs, press **Translate**. The page opens in a new tab,
at the guarded address: `http://127.0.0.1:8081/translation/` when the chat is on port 8080. If you choose *Translation* as
the use, the setup page recommends a model for it.

**From a terminal:** start [`serve`](serve.md) and choose *Translation*, or skip the menu:

```bash
UI=translation ./launchpad.sh serve            # Linux, macOS
```

```powershell
$env:UI = "translation"; launchpad.bat serve    # Windows PowerShell
```

The page opens at `http://127.0.0.1:8080` (or your `PORT`).

## Use it

Your text is on the left, and the translation is on the right. On a phone, one is above the other.

1. Choose the languages. *From* can be *Detect language*. *To* is one of 24 languages.
2. Choose the tone (see [Settings](#settings)).
3. Type or paste the text, or press **Try an example**.
4. Press **Translate**, or **Ctrl+Enter** (**⌘+Enter** on a Mac). **Enter** alone starts a new line. While the model works,
   the button says **Stop**.
5. Press **Copy** to copy the translation. Below it you see the number of tokens, the time and the speed.

- **The swap button** exchanges the two languages. After a translation, it also puts the translation into the box, so you
  can translate it back.
- **If you change something** after a translation, the translation turns grey: it is out of date. Press **Translate**
  again.
- **Clear** empties both sides.
- The browser remembers your languages and your tone.

The 24 languages: English, Spanish, French, German, Italian, Portuguese, Dutch, Russian, Ukrainian, Polish, Turkish,
Arabic, Hebrew, Hindi, Bengali, Urdu, Chinese, Japanese, Korean, Vietnamese, Thai, Indonesian, Swedish and Greek.

## Settings

There is one setting, the tone:

| Tone | What the model is asked |
| --- | --- |
| *As written* (the default) | Keep the tone of the original |
| *Formal* | Use a formal, polite tone, with the polite form of address where the language has one (French *vous*, German *Sie*, Spanish *usted*) |
| *Casual* | Use a natural, friendly tone, with the familiar form where the language has one (French *tu*, German *du*, Spanish *tú*) |

The temperature is fixed at 0.2, for steady, literal translations.

## History

**History** lists your last 20 finished translations. Click a line to open it again.

- The bin button deletes one item. **Clear history** asks first, then deletes all. You cannot undo it.
- A translation that failed or that you stopped is not saved.
- Text longer than 2,000 characters is saved shortened.

History is only in this browser's storage (`localStorage`). If the browser does not allow this storage (private mode, for
example), the page says so. It then keeps the items until you close or reload the page.

## How good is it?

That depends on the model. Small models (about 1B parameters) translate roughly. Models of 4B and more do much better. The
page cannot check a translation. If the text is important, ask a person who reads both languages.

## Privacy

Your text goes only to the model on this computer. The page loads nothing from the internet.
