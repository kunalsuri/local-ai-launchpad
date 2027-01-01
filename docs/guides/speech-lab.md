# Compare speech-to-text engines: the Speech lab

Speak once. The Speech lab sends the same audio to each speech engine that you started, and shows their text and speed
side by side. It does not type into other apps: for that, see [dictation](dictation.md). Back to the
[documentation home](../README.md).

The lab has two engines. The point is to see how differently they work:

- **whisper.cpp** has no real streaming, so the lab imitates it. Every half second, it sends the last 5 seconds of audio
  again and shows the text of that part. So the text can change, and the first words go away after 5 seconds.
- **transcribe.cpp** streams. Its text grows. The newest words can still change, and older ones stay. The model is
  Nvidia's Nemotron 3.5 ASR streaming 0.6B ([the engine's page](../../launchpad/engines/transcribe/README.md)).

You can use only one of them. The lab compares the engines that run.

## 1. Install whisper.cpp and download a model

1. On the setup page, open **Labs** and find the **whisper.cpp** card ([what it does](../setup-page.md#labs-labs)).
2. Press **Install whisper.cpp** (Windows and Linux). macOS has no release build of `whisper-server`.
3. Press **Download** for one of the models.

## 2. Set up the transcribe engine

1. Read the licence of the model (OpenMDW-1.1). **Speech lab** shows a summary and a **Read the licence** link.
2. Run the commands that the card shows for your system. You do this once, in the project folder. The last one downloads
   the model. [The engine's README](../../launchpad/engines/transcribe/README.md#set-it-up-by-hand-until-the-launchers-do-it)
   explains them.
3. Press **Check again**.

## 3. Start the engines

1. On the setup page, choose **Labs** → **Speech lab**.
2. In the **whisper.cpp** card, choose a model and press **Start whisper.cpp**.
3. In the **transcribe.cpp** card, press **Start transcribe.cpp**.

Wait until each card says *Running*. If an engine cannot run, its card has no Start button and says what is missing.
**Stop whisper.cpp** and **Stop transcribe.cpp** stop them, and so does stopping the setup page. The Guard watches the
network connections of both programs ([the Guard guide](security.md)).

## 4. Record

1. Press **Record**. The browser asks once for the microphone. Allow it.
2. Speak.
3. Press **Stop recording**. Do this before you stop an engine, or you lose the final text.

- **If you stop an engine during a recording,** the whole recording ends, if that engine is part of it. The other engine
  continues to run, and you can record again with it.
- **If the page says** *The engines are behind*, an engine is slower than your speech, and more than 4 seconds of audio
  wait. No audio is lost: the rest is sent after you stop.
- **The microphone works only on a secure address:** `http://127.0.0.1:<port>/` or `http://localhost:<port>/`. The
  computer's name or network address is not secure, and the page says so.

Your audio goes only to the engines on this computer.

## 5. Read the results

Each engine gets a card:

| On the card | What it means |
| --- | --- |
| The text | What the engine heard. **Copy** copies it. |
| **First word after N ms** | The time from the first audio to the first text of that engine. |
| **Speed: RTF x.xx** | Real-time factor: working time divided by the length of the audio. Below 1 is faster than real time. |
| The state | *Listening* while you record. *Busy* while it works on earlier audio. *Failed*, with the reason. *Done* after **Stop recording** and a last pass. |

## When it fails

| You see | What to do |
| --- | --- |
| *whisper.cpp is not installed* | Open **Labs** on the setup page and press **Install whisper.cpp**. |
| *No whisper model is downloaded* | Press **Download** for a model on the same card, then **Check again**. |
| *The transcribe engine is not set up* | Run the commands that the card shows, then press **Check again**. |
| The licence and a command, no **Start transcribe.cpp** | The model is missing. Read the licence, run the command, then press **Check again**. |
| *This page cannot use the microphone: the browser only allows it on a secure address* | Open the setup page as `http://127.0.0.1:<port>/` or `http://localhost:<port>/`. |
| *The browser did not allow the microphone* | Allow the microphone for this page in the browser's settings, then press **Record** again. |
| *No microphone was found on this computer* | Connect one or turn it on, then press **Record** again. |
| An engine card says *Failed* | Read the reason and the log on the card. Then stop and start that engine. |
| *The setup page is not answering* | Start Launchpad again. |
