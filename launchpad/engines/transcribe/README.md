# Transcribe: speech to text as you speak

Turns speech into text on this computer, while you talk. Audio goes in a little at a time and the text grows: the
newest words are tentative and become committed as more audio arrives. The model is Nvidia's
[Nemotron 3.5 ASR streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b), as a GGUF file made
by [handy-computer](https://huggingface.co/handy-computer/nemotron-3.5-asr-streaming-0.6b-gguf). It is run by
[transcribe.cpp](https://github.com/handy-computer/transcribe.cpp), through its `transcribe-cpp` Python package. It is
not a llama.cpp model, so it runs as an engine ([the engines contract](../README.md)).

## Licence

transcribe.cpp is MIT. The model is under OpenMDW-1.1. The text of that licence was read from the LICENSE file in the
model's Hugging Face repository at the pinned revision (the page https://openmdw.ai/license/1-1/ could not be
reached from where this was written). In plain words, it says:

- You may use, modify and share the model without restriction and without a fee.
- If you share any part of it, keep a copy of the licence and the notices of origin.
- If you start or join a patent or copyright lawsuit saying the model infringes, your rights end (unless you were
  answering a lawsuit brought against you first).
- It comes as it is, with no warranty. You are responsible for clearing other people's rights.
- It puts no restriction on what the model outputs.

This is a summary, not legal advice: read [the licence](https://openmdw.ai/license/1-1/) before you rely on it. The
GGUF files are a conversion of Nvidia's weights, not retrained (the repository's NOTICE says so). `--pull` prints the
licence name and address before it downloads anything.

## Set it up (by hand, until the launchers do it)

It needs `uv` (the launchers already need it) and, once, the network. It contacts pypi.org and files.pythonhosted.org
(the packages), huggingface.co (the model file, pinned to one revision) and the file host Hugging Face redirects the
download to, seen as us.aws.cdn.hf.co (the host can differ by region; if the download is refused for a host, add that
host to `hosts` in `engine.json`). The file's size and SHA-256 are checked before it is kept. Nothing else is
contacted, and serving contacts nothing.

From the repository root, on Windows PowerShell:

```powershell
$env:UV_PYTHON_INSTALL_DIR = "$PWD\.python"; $env:UV_MANAGED_PYTHON = "1"
uv venv --managed-python --python 3.14 .engines\transcribe
uv pip install --python .engines\transcribe\Scripts\python.exe --require-hashes -r launchpad\engines\transcribe\requirements.txt
.engines\transcribe\Scripts\python.exe launchpad\engines\transcribe\server.py --pull
.engines\transcribe\Scripts\python.exe launchpad\engines\transcribe\server.py --port 8092
```

On Linux:

```bash
export UV_PYTHON_INSTALL_DIR="$PWD/.python" UV_MANAGED_PYTHON=1
uv venv --managed-python --python 3.14 .engines/transcribe
uv pip install --python .engines/transcribe/bin/python --require-hashes -r launchpad/engines/transcribe/requirements.txt
.engines/transcribe/bin/python launchpad/engines/transcribe/server.py --pull
.engines/transcribe/bin/python launchpad/engines/transcribe/server.py --port 8092
```

macOS is not covered yet. The package has native builds for macOS, and the lock file lists their hashes, but this
engine was not tried there.

`--pull` downloads `nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf` (about 496 MB) into `models/engines/transcribe/`.
For the larger, more exact `Q8_0` file (about 751 MB) add `--quant Q8_0`. The engine serves the Q4_K_M file when it is
there, otherwise the Q8_0 one. The model is loaded at the first stream, not at start-up, so the first one takes longer.

## Use it

The engine listens on `http://127.0.0.1:8092` (`--port` changes it) and answers JSON. A request from another web page
or another host name gets 403. It runs one stream at a time, because the model allows one: a second start gets 409.
A stream nobody has sent audio to for two minutes is given up, so a closed browser tab cannot lock the model.

| Request | Answer |
| --- | --- |
| `GET /health` | `{"status": "ok", "engine": "transcribe", "model_installed": true, "model": "nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf"}` |
| `POST /v1/stream/start`, no body, or `{"language": "en"}` | `{"stream": "..."}`. 409 when a stream is open, 503 when the model is not installed |
| `POST /v1/stream/feed?stream=ID`, the audio as the body | The text so far (below). 400 for an odd number of bytes or no audio, 404 for an unknown stream |
| `POST /v1/stream/finish?stream=ID` | The final text, with `is_final` true. The stream is closed and a new one may start |

The audio is raw PCM16: signed 16-bit little-endian samples, mono, 16 kHz, which is what a browser's audio worklet
gives after conversion. Send it in parts of a fraction of a second to a second (a request may hold up to 4 MB). The
engine turns each part into float32 samples (divided by 32768) before the model sees it. The reply to a feed or a
finish:

```json
{"committed": "hello wor", "tentative": "ld", "display": "hello world", "is_final": false, "revision": 4,
 "input_received_ms": 1500, "audio_committed_ms": 1000, "ms": 38.2}
```

`display` is `committed` plus `tentative`: show that. Committed text does not change; tentative text may. `ms` is the
time the call took. If the model fails, the call answers 500 with its words and the stream is closed.

Try it with a recorded file converted to raw PCM16 (for example `ffmpeg -i in.wav -f s16le -ar 16000 -ac 1 in.pcm`):

```bash
ID=$(curl -s -X POST http://127.0.0.1:8092/v1/stream/start | python -c "import sys,json;print(json.load(sys.stdin)['stream'])")
curl -s --data-binary @in.pcm "http://127.0.0.1:8092/v1/stream/feed?stream=$ID"
curl -s -X POST "http://127.0.0.1:8092/v1/stream/finish?stream=$ID"
```

## Not checked yet

The tests use a fake transcribe.cpp that follows its source (read at commit fcdf11c). This engine has not been run with
the real package and model: how fast a feed is on a CPU, how good the text is, and whether the model needs the audio
in parts of a certain length are unchecked. So is macOS.
