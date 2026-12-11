---
paths:
  - "launchpad/utils/**"
---

# The program (loaded when you touch utils/)

- Python standard library only (rule 12). `launchpad/tests/test_source_audit.py` is the static security audit; its rules are its
  docstrings, and it names which programs a module may start (`uv`, `docker`, `py` are not among them).
- A new module needs `launchpad/tests/test_<name>.py` and a line in `launchpad/dev/layout.md`. A program with a command line calls
  `term.require_python()` first. Network goes through `hub.py` (Hugging Face, Ollama) or `llama_install.py` (GitHub), not a new opener.
- A setting that `utils/` reads is listed in `launchpad/docs/reference.md#configuration` in the same change (`test_docs.TestClaims`).
- Do not rebuild arguments by guessing how the user typed them (rule 6), and log misses as well as hits (rule 5).
