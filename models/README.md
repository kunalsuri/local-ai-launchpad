# models/

Your `.gguf` model files live in this folder. They are not part of the repository (too large, and git-ignored).

The setup page (`launchpad`) and `model-setup` put models here and check each download against the SHA-256 Hugging Face
publishes. To add one by hand, put any `.gguf` file here; such a file is not checksum-verified.

## Download by hand

Run these from inside this `models/` folder (`curl` is built into Linux, macOS and Windows 10/11; in PowerShell use `curl.exe`).

| Model | Size (approx.) | Command |
|---|---|---|
| Gemma 3 1B (smallest, fastest) | ~0.8 GB | `curl -L -O https://huggingface.co/ggml-org/gemma-3-1b-it-GGUF/resolve/main/gemma-3-1b-it-Q4_K_M.gguf` |
| Qwen3 1.7B | ~1.3 GB | `curl -L -O https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_K_M.gguf` |
| Gemma 3 4B (better answers, more RAM) | ~2.5 GB | `curl -L -O https://huggingface.co/ggml-org/gemma-3-4b-it-GGUF/resolve/main/gemma-3-4b-it-Q4_K_M.gguf` |

## Other models

Any GGUF file works. Browse <https://huggingface.co/ggml-org> or search Hugging Face for "GGUF". `Q4_K_M` is a good
size/quality balance; bigger models need more RAM. Then run the launcher from the project root and pick your model.
