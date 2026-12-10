# Security & Source Audit Rules

This rule summarizes the security invariants enforced by [tests/test_source_audit.py](../../tests/test_source_audit.py).
Any modification to `utils/*.py` is subjected to static AST and source checks during test runs.
Violations cause immediate test failures.

---

## 1. Import Constraints

- **Rule**: All runtime code in `utils/*.py` must use Python Standard Library modules only.
- **Allowed Stdlib Imports**:
  `__future__`, `argparse`, `collections`, `csv`, `ctypes`, `datetime`, `glob`, `hashlib`, `http`, `importlib`, `io`, `json`, `os`, `pathlib`, `platform`, `re`, `secrets`, `shlex`, `shutil`, `statistics`, `struct`, `subprocess`, `sys`, `tarfile`, `threading`, `time`, `urllib`, `webbrowser`, `winreg`, `zipfile`.
- **Allowed Local Modules**:
  `bench`, `chat_server`, `clients`, `compare`, `detect_tools`, `downloads`, `gguf`, `hardware`, `barometer`, `hf_discover`, `hf_radar`, `hub`, `llama_install`, `local_models`, `model_setup`, `openwebui`, `router`, `state`, `term`, `ui_server`.
- **Prohibited Modules**:
  Do **NOT** import `requests`, `numpy`, `torch`, `huggingface_hub`, `psutil`, `aiohttp`, `fastapi`, `pydantic`, or any third-party package.
  Do **NOT** import banned stdlib modules: `pickle`, `marshal`, `base64`, `socket`, `ftplib`, `smtplib`, `telnetlib`.

---

## 2. Dynamic Code & Shell Execution Constraints

- **Banned Built-ins**:
  Never call `eval()`, `exec()`, `compile()`, or `__import__()`.
- **Banned OS Execution**:
  Never call `os.system()`, `os.popen()`, `os.startfile()`, `os.spawn*()`, `os.fork()`, `os.exec*()`.
- **Subprocess Invocation**:
  - Never pass `shell=...` as a keyword argument to any function.
  - Subprocess calls (`run`, `Popen`, `call`, `check_output`) must take an argument list, **never** a string literal.
  - Programs executed via `run_cmd` must be in `ALLOWED_PROGRAMS`:
    `{"nvidia-smi", "sysctl", "--list-devices", "llama-server", "llama-bench"}`.
  - `chat_server.py` may only start `llama-server` (one `subprocess.Popen`) and query port ownership (`lsof`, `ss`, `netstat`, `tasklist`).
  - `llama_install.py` may run `llama-server --version` and `brew install llama.cpp`.
  - `openwebui.py` is the only module that may name `uv`, `docker`, `py` or `python3.11`/`python3.12` (checked: no other
    `utils/*.py` contains those quoted names). It has exactly two program-starting call sites: one `subprocess.Popen(argv, ...)`
    (the `open-webui` program from `.openwebui/venv`, always `serve --host 127.0.0.1 --port N`) and one `subprocess.run(argv, ...)`
    (install steps as argument lists for `uv` or Python 3.11/3.12, `py -3.x --version`, and the port-lookup tools `chat_server.who_uses`
    names). `docker` is only looked up (`which`) to explain why it is, or is not, offered; it is never started. No `shell=`, no `sudo`.
    Every module that starts a program is listed, with its call count, in `test_openwebui_is_the_only_module_that_starts_uv_docker_or_a_python_launcher`;
    adding another is a deliberate edit to that list.

---

## 3. Network & Host Restrictions

- **Permitted Network Hosts**:
  Only `huggingface.co`, `github.com`, `api.github.com`, and `127.0.0.1`, plus `ollama.com` for the barometer's Ollama tab alone (one plain GET of its library page per refresh, through `hub.http_text`; nothing is ever downloaded from it) (`clients.py` is exempt from URL host scans because it imports only `__future__` and only builds config text).
- **HTTP Transport Rules**:
  - `hub.py` is the one door to Hugging Face and Ollama: exactly 3 `urlopen(` calls (`http_get`, `fetch_file`, `http_open`), all through one opener that refuses redirects away from https; headers restricted to `User-Agent` and `Range`; `data=` forbidden. It imports only the standard library and `hf_discover`. `model_setup.py` has no `urlopen(` and no `urllib.request` (it re-exports the `hub` names). No module other than `hub.py` and `llama_install.py` contains `urlopen(` or `urllib.request`; `http.client` appears only in `chat_server.py`, `guard.py` and `openwebui.py`, which connect to `127.0.0.1` only.
  - `hf_radar.py`: opens no connection itself; exactly 2 `hub.http_json(` calls; GET only (`data=` forbidden).
  - `barometer.py`: opens no connection itself. Hub requests go through `hub.http_json` (huggingface.co, GET only) and are counted against a request budget; the one Ollama library page goes through `hub.http_text` (ollama.com, GET only, size-capped, once per refresh, view only).
  - `llama_install.py`: uses `build_opener(_GitHubOnly)` (`opener.open` once) refusing redirects off GitHub hosts.
- **No Personal Identifiers**:
  Never call `getpass()`, `gethostname()`, `getlogin()`, `platform.node()`, `platform.uname()`, `os.environ.copy()`, or `uuid.getnode()`.

---

## 4. Privacy & Filesystem Boundary Invariants

- **Personal Directory Access**:
  Never reference sensitive personal paths:
  `.ssh`, `.aws`, `.gnupg`, `Cookies`, `Login Data`, `id_rsa`, `.netrc`, `keychain`, `.bash_history`.
- **Per-Module Write & Delete Boundaries**:
  - `hub.py`: opens one file, the partial download (`.part`) that `fetch_file` is handed: read once to hash the bytes a resume keeps, then written (the SHA-256 of the whole `.part` is taken while it streams); no other write, no delete, no program or socket.
  - `downloads.py`: the one module that writes model files, and the only caller of `hub.fetch_file` (every model file passes its SHA-256 gate). Exactly three write sites, each on a path `local_path()` built inside `models_dir()`: the claim note (`write_text`), the emptied `.part` of a file whose checksum is wrong (`open(part, "wb")`), the finished rename (`os.replace(part, dest)`); `state.update` for the `dl_*` keys. Imports only the standard library, `gguf`, `hub`, `state`, `term`; never `model_setup`, `ui_server` or `hf_radar`; no delete, program, or `hashlib` (no second reading of a finished file).
  - `term.py`: prints and formats only (`os`, `platform`, `sys`); no local import, no write.
  - `model_setup.py`: writes no file itself: model files through `downloads.py`, `STATE_FILE` (`.launchpad-state`) through `state.py`; `write_calls()` finds none, and `shutil.rmtree`, `os.remove`, `unlink`, `rmdir` are forbidden.
  - `state.py`: writes only the state file, through `hardware.write_atomic` (no `write_text`, `open(`, `os.replace`, deletes, network or programs).
  - `hardware.py`: writes only `.hardware.env` (`write_text` + `os.replace`).
  - `hf_radar.py`: writes only snapshot/history files inside `history_dir()` (`LP_RADAR_DIR` or `data/hf_history`); no deletes or subprocesses.
  - `barometer.py`: writes one file, `latest.json`, in `history_dir()/barometer/` (temporary file, then `os.replace`); the only delete is that temporary file. The one setting it saves is the list of makers the user added (state file key `barometer_accounts`).
  - `llama_install.py`: unpacks releases into `bin/` via staging folder inside `bin/` (`shutil.rmtree` allowed only on `self.staging`).
  - `local_models.py`: the only module that deletes models (one `.unlink()` inside `models/` after `_inside()` verification).
  - `router.py`: writes only `.launchpad-models.ini` (`write_text` + `os.replace`).
  - `chat_server.py`: its one file is llama-server's per-run password (`--api-key-file`): created with `os.open(..., 0o600)` in a `tempfile.mkdtemp` folder and removed with `os.remove`/`os.rmdir` when the run ends.
  - `compare.py`, `detect_tools.py`, `gguf.py`, `hf_discover.py`: write nothing (`gguf.py` opens files `"rb"` only).
  - `openwebui.py`: writes no file itself (no `write_text`/`open(`/`mkdir`/deletes/`shutil` but `shutil.which`); the programs it starts
    create files only under the `.openwebui` folder it is given (`<root>/venv`, `<root>/data`), which is in `.gitignore`.
    Talks only to `127.0.0.1` (`/health` of the Open WebUI it started); no new network hosts.
  - `guard_run.py`: starts no program of its own (llama-server is started by `chat_server.ChatServer`), opens no file (the guard writes its log), listens and connects on `127.0.0.1` only. `tests/test_source_audit.py` checks this.
  - `guard.py`: writes only its log (appends through `os.fdopen(os.open(...), "ab+")`; two read-only `.open("rb")` read the log's end for `elsewhere()` and the file just rotated away); rotation (P1c) also creates, renames (`os.replace`, one hard link) and deletes (`os.unlink`) only the log's own numbered files and two temporary names beside it, each call counted by the audit; starts no program (it is handed `which`/`run`, and asks
    only for `lsof`, `ss`, `netstat`); its audit proxy listens on and connects to `127.0.0.1` only. Its detection patterns live in
    `utils/guard_rules.json` (data, not code), which is why the personal-path needles above may appear there.

## 4b. llama-server Launch Invariants

- `chat_server.ChatServer.command()` always passes `--host 127.0.0.1`; `serve.sh` and `serve.ps1` do the same.
- `chat_server.unsafe_extra()` (and the same checks in both serve scripts) refuse `EXTRA_ARGS` with a non-loopback `--host`
  (unless `LP_ALLOW_LAN=1`) or llama-server's own download flags (`-hf*`, `--hf-*`, `-mu`/`--model-url`, `-dr`/`--docker-repo`).

---

## 5. Code Obfuscation Prevention

- No hex-escaped sequences (`\x..\x..\x..`).
- Maximum line length capped at 200 characters.
- No null bytes (`\x00`) in source files.
