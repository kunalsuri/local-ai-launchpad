# Translate text: the Translation interface

A translator answered by the model running on your computer. It is one HTML file (`launchpad/ui/translation/index.html`) that
`llama-server` serves. Back to the [documentation home](../README.md).

## Open it

On the setup page, start a model with **Start the Model**; once it runs, click **Translate**. The page opens in a new tab
and uses that model. The address is the chat's own followed by `/translation/` (`http://127.0.0.1:8080/translation/`
when the chat is on port 8080).

From a terminal, start `serve` and choose *Translation* in the interface menu, or skip the menu:

```bash
UI=translation ./launchpad.sh serve            # Linux, macOS
```

```powershell
$env:UI = "translation"; launchpad.bat serve    # Windows PowerShell
```

It opens at `http://localhost:8080` (or your `PORT`). For the menus and settings see
[Run a model from the terminal](serve.md). On the setup page, *Translation* as the use picks a model suited to it.

## Use it

The page is a translator, not a chat: your text on the left, its translation on the right (one above the other on a
phone), and the languages above both. **Try an example** in the empty right-hand side puts a sample text in the box
and translates it.

1. Choose the languages. *From* can be *Detect language*; *To* is one of 24 languages. The swap button between them
   exchanges the two (from *Detect language*, it sets *From* to the current *To* language and *To* to English, or to
   Spanish when that was English). After a translation, swap also puts the translation in the box, so **Translate**
   translates it back.
2. Choose the tone (see [Settings](#settings)).
3. Type or paste the text. **Enter** starts a new line; **Translate** or **Ctrl+Enter** (**⌘+Enter** on a Mac)
   translates. While it runs, the same button says **Stop**.
4. The translation appears on the right as it is written, then the number of tokens, the time and the speed. **Copy**
   copies it. If you change the text, the languages or the tone afterwards, the translation turns grey and says it is
   out of date until you press **Translate** again. **Clear** empties both sides.

The languages and the tone you chose are remembered in this browser for the next visit.

## History

Under the two sides, **History** lists your last 20 finished translations: the language pair, the time and the start of the
text. Click the line to open it; it shows the text and its translation again and sets the languages back. The bin
button deletes one item; **Clear history** asks first, then deletes them all when you press **Yes, clear** (there is no undo). A request that failed or that you
stopped is not saved, and text longer than 2,000 characters is saved shortened.

History is kept in this browser's own storage (`localStorage`) and nowhere else: not on the server, not in another
browser. If the browser will not store it (private mode, or storage switched off), the page says so and keeps the
items only until you close or reload the page.

The 24 languages: English, Spanish, French, German, Italian, Portuguese, Dutch, Russian, Ukrainian, Polish, Turkish,
Arabic, Hebrew, Hindi, Bengali, Urdu, Chinese, Japanese, Korean, Vietnamese, Thai, Indonesian, Swedish and Greek.

## Settings

There is one: the tone, next to the languages.

| Tone | What the model is asked |
| --- | --- |
| *As written* (the default) | Keep the register of the original: formal stays formal, casual stays casual |
| *Formal* | A formal, polite register, with the polite form of address where the language has one (French *vous*, German *Sie*, Spanish *usted*) |
| *Casual* | A natural, friendly register, with the familiar form of address where the language has one (French *tu*, German *du*, Spanish *tú*) |

The form of address follows the tone for every language, not only French. Whether the model gets it right depends on
the model. The temperature is fixed at 0.2, for steady, literal translations.

An item in History saved by an earlier version of this page with *Formal (vous)* or *Normal (tu)* opens as *Formal* or
*Casual*.

## How good is it?

That depends on the model, not on this page. As a rough guide, small models (around 1B parameters) translate
roughly; 4B and up do much better. The page tells the model to output only the translation, with no notes; it cannot
check that the translation is right. For anything that matters, have it checked by someone who reads both languages.

## Privacy

The text goes only to the `llama-server` that serves the page, on this computer. The page loads nothing from the
internet.
