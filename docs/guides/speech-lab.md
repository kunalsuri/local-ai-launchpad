# Compare speech-to-text engines: the Speech lab

Open **Labs**, then **Speech lab** to compare local engines. You speak once and the same
microphone audio goes to every speech engine you started on this computer, and the page puts their text side by side
with how fast each one answered. It does not type into other apps. To dictate into any app, use your system's own
dictation. Back to the [documentation home](../README.md).

Two engines are in the lab:

- **whisper.cpp** runs Whisper models with `whisper-server`. `whisper-server` has no streaming, so the lab imitates it
  the way whisper.cpp's own `whisper-stream` example does: every half second it sends the last 5 seconds of audio again
  and shows the text of that window. Its text can change from one half second to the next, and the first words fall
  off the front once you have spoken for more than 5 seconds.
- **transcribe.cpp** streams. Each half second of audio is added to one open stream, and its text grows: the newest
  words are tentative and can still change, older ones are kept. The model is Nvidia's Nemotron 3.5 ASR streaming
  0.6B ([the engine's page](../../launchpad/engines/transcribe/README.md)).

Seeing the two behave differently on the same sentence is the point.

## 1. Install whisper.cpp and download a model

On the setup page, open **Labs** and find the **whisper.cpp** card
([what it does](../setup-page.md#labs-labs)). Press **Install whisper.cpp** (Windows and Linux; macOS has no release
build of `whisper-server`), then **Download** one of the models. A model must be on this computer before **Speech lab**
offers **Start whisper.cpp**.

## 2. Set up the transcribe engine

Follow [the engine's README](../../launchpad/engines/transcribe/README.md#set-it-up-by-hand-until-the-launchers-do-it): three
commands, once, from the repository root. The last one downloads the model. The engine's model is under the
OpenMDW-1.1 licence. Until the download finishes, **Speech lab** shows the licence name, its summary and a **Read the
licence** link above the download command, so you read it first. If the engine is not set up, the card lists the
commands for your system, each with a copy button. Press **Check again** when you have run them.

You can skip either engine: the lab compares the ones that are running.

## 3. Start the engines

1. Open the setup page and choose **Labs** → **Speech lab** (the address is `/speech`).
2. In the **whisper.cpp** card choose a model (only downloaded models are listed) and press **Start whisper.cpp**.
3. In the **transcribe.cpp** card press **Start transcribe.cpp**.

Each card says *Starting...*, then *Running*. A card only offers its Start button when that engine can run: when
whisper.cpp is not installed, or no model is downloaded, or the transcribe engine is not set up or has no model, the
card says which and links to where to fix it, and there is no Start button. **Stop whisper.cpp** and **Stop
transcribe.cpp** stop them; closing the setup page stops them too. The Guard watches the network connections of both
programs ([the Guard guide](security.md)).

## 4. Record

1. Press **Record**. The browser asks once for the microphone; allow it. The page only uses it while you record.
2. Speak. Press **Stop recording** when you are done.

Press **Stop recording** before you stop an engine to get the final text. Stopping an engine during a recording
interrupts the whole recording, even when both engines are listening. The other engine stays on. You can start
a new recording with it. Stopping an engine that is outside the recording leaves the recording alone.

The browser loads the audio processor from `/speech/capture.js` on the same local server. If the browser lacks
AudioWorklet support or cannot load the processor, the page uses the older ScriptProcessor method.

The page sends the audio in parts of half a second to the setup page on this computer, which gives each part to every
running engine. Nothing leaves this computer. If an engine is slower than your speech, the page says *The engines are
behind* once more than 4 seconds of audio are waiting; no audio is dropped, and the rest is sent after you stop.

The microphone only works on a secure address. `http://127.0.0.1:<port>/` (the address the launchers open) and
`http://localhost:<port>/` are secure; the computer's name or its network address is not, and the page says so instead
of recording.

## 5. Read the results

Each engine in the recording gets a card with:

| On the card | What it means |
| --- | --- |
| The text | What the engine heard so far. **Copy** puts it on the clipboard. |
| **First word after N ms** | The time from the first audio part to the first non-empty text from that engine. *No word yet* until there is one. |
| **Speed: RTF x.xx** | Real-time factor: the time the engine spent working divided by the length of the audio it was given. Below 1 is faster than real time. |
| The state | *Listening* while you record, *Busy* when the engine is still working on an earlier part (its text is the last one it gave), *Failed* with its reason, *Done* after **Stop recording**. |

Compare the text as you speak: whisper.cpp rewrites its window, transcribe.cpp adds to its own. After **Stop
recording** each engine does a last pass over what it was given and the cards say *Done*.

## When it fails

| You see | What to do |
| --- | --- |
| *whisper.cpp is not installed* | Press the link to the setup page and use **Install whisper.cpp** on the **Labs** tab. |
| *No whisper model is downloaded* | **Download** a model on the same card, then press **Check again**. |
| *The transcribe engine is not set up* | Run the commands the card shows once, then press **Check again**. |
| The licence and a command, no **Start transcribe.cpp** | The model is not downloaded. Read the licence, run the command, press **Check again**. |
| *This page cannot use the microphone: the browser only allows it on a secure address* | Open the setup page as `http://127.0.0.1:<port>/` or `http://localhost:<port>/`. |
| *The browser did not allow the microphone* | Allow the microphone for this page in the browser's site settings, then press **Record** again. |
| *No microphone was found on this computer* | Plug one in or turn it on, then press **Record** again. |
| An engine card says *Failed* | Its reason is on the card. Stop and start that engine; the log of what it printed is under its card while it starts or after it fails. |
| *The setup page is not answering* | The launchpad is no longer running. Start it again. |
