# Local dictation on your computer

Your computer may already turn speech into text. This guide says which tools keep your voice on your computer, and which
setting makes sure of it. Launchpad itself does not type into other apps. macOS is not covered yet. Back to the
[documentation home](../README.md).

| Tool | Does your voice stay on your computer? |
| --- | --- |
| Windows voice typing | **No.** It goes to Microsoft |
| Windows Voice access | Not confirmed. Test it yourself (below) |
| VS Code desktop | **Yes.** To keep the text there too, turn off one setting (below) |
| VS Code for the Web | **No.** It goes to Microsoft |
| Dictation in a web page | Often no, and you cannot see it |

## Windows voice typing

Press **Windows logo key + H** to start voice typing.

Microsoft's privacy page
[Speech, voice activation, inking, typing, and privacy](https://support.microsoft.com/en-us/windows/speech-voice-activation-inking-typing-and-privacy-149e0e60-7c42-6b9b-c3b3-4d1d6f6db0ba)
says that voice typing uses online speech recognition. Your audio goes to Microsoft.

The setting is *Online speech recognition*. It is in *Settings* > *Privacy & security* > *Speech*.

With this setting on, voice typing sends your voice to Microsoft. Do not use voice typing for private text.

## Windows Voice access

We could not confirm from Microsoft's own pages whether Voice access sends audio online. You can check it yourself:

1. Turn off *Online speech recognition* (the path is above).
2. Disconnect the computer from the network.
3. Start Voice access and dictate a sentence.

If text still appears, the recognition ran on your computer.

## Visual Studio Code dictation

VS Code has built-in dictation on Windows and Linux. The facts below come from the VS Code page
[Voice](https://code.visualstudio.com/docs/configure/accessibility/voice), checked on 2026-12-15.

- VS Code desktop uses an on-device speech recognition model by default. On first use, it downloads the model
  `nemotron-3.5-asr-streaming-0.6b`. After the download, speech recognition works locally and offline.
- The on-device model runs on Windows x64 and Arm64. It also runs on Linux x64 and Arm64 with glibc 2.34 or later.
- VS Code for the Web, in a browser, has no on-device model. There, dictation streams your audio to the Microsoft AI
  voice service. Use the desktop app.
- The setting `dictation.experimental.llmCleanup` is on by default (`true`). When it is on, VS Code sends the transcript
  text, not the audio, to a Copilot language model. The model cleans up punctuation and formatting. To keep the text on
  your computer, turn it off. In *Settings*, search for `dictation.experimental.llmCleanup` and clear it. Or add
  `"dictation.experimental.llmCleanup": false` to `settings.json`.

To start and stop dictation in the editor, open the Command Palette and run **Voice: Start Dictation in Editor** and
**Voice: Stop Dictation in Editor**. In chat, press the microphone button in the chat input.

To choose a microphone, run **Chat: Dictate: Select Microphone**.

Where built-in dictation is not available, the VS Code page points to the VS Code Speech extension, ID
`ms-vscode.vscode-speech`. This happens on 32-bit and Arm32 systems, and on Linux with musl, such as Alpine.

Text dictated in VS Code stays in VS Code. To use it elsewhere, copy it.

## Dictation in a web page

Some web pages offer dictation. The page uses the browser's speech recognition. The MDN page
[SpeechRecognition](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition) says that on some browsers,
speech recognition uses a server-based engine by default. Your audio goes to a web service. Recognition does not work
offline, unless the page requires on-device recognition with `processLocally`.

With `processLocally` set to `true`, recognition must run on your device. With `false`, which is the default, the
browser chooses.

A web page that offers dictation may send your voice to a server. You cannot see from the page which server it uses.

## Linux desktop

This guide has not checked a dictation tool built into a Linux desktop. On Linux, VS Code's built-in dictation (above)
keeps the voice on the computer, if `dictation.experimental.llmCleanup` is off.

## Compare the speech models yourself

The launchpad's **Speech lab** under **Labs** sends the same microphone audio to several local speech engines and shows their text
and speed side by side. How to use it: [Compare speech-to-text engines](speech-lab.md).

## If it does not work

- VS Code for the Web has no on-device model. Use the VS Code desktop app.
- The first VS Code dictation needs the network once, to download the model.
- On Linux, the built-in model needs glibc 2.34 or later.
- If Voice access types nothing with the network off, it may need the network. Then it is not proven to keep your voice on
  your computer.
