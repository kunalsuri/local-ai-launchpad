"""Audit tests: they read the source of utils/*.py and fail if it does anything a reviewer would not expect.

The point is that anyone can verify the program: standard library only, no shell, no dynamic code, network only
to Hugging Face (through utils/hub.py, the one door) and GitHub (llama_install.py), and no reads of personal files.
Run: python3 -m unittest discover -s tests -v
"""
import ast
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import urlparse

UTILS = Path(__file__).resolve().parent.parent / "utils"
SOURCES = sorted(UTILS.glob("*.py"))

# Everything the script may import. All of it ships with Python; nothing is installed with pip.
ALLOWED_IMPORTS = {"__future__", "argparse", "contextlib", "csv", "ctypes", "datetime", "io", "json", "os", "platform",
                   "re", "shutil", "subprocess", "sys", "urllib", "pathlib", "winreg",
                   "http", "secrets", "threading", "webbrowser",     # ui_server.py: the localhost-only setup page
                   "glob", "importlib",   # detect_tools.py: file-system globbing and installed-package metadata (read-only)
                   "collections", "functools", "shlex", "time",   # logs, startup wrapper, command display and polling
                   "hashlib", "hmac", "tarfile", "zipfile",  # llama_install.py: SHA-256 check (hmac: guard.py signs its log), unpacking release archives
                   "library", "sqlite3", "contextvars", "logging",  # local catalogue and per-job destination
                   "struct",                         # gguf.py: decoding a model file's binary header
                   "statistics",                     # compare.py: mean speed over the prompts
                   "ipaddress",                      # guard.py: is a socket's address this computer only?
                   "unicodedata",                    # guard.py: fold look-alike letters before reading a chat template
                   "fcntl", "msvcrt",                # guard.py: an OS lock on its log (fcntl on macOS/Linux, msvcrt on Windows)
                   "signal",                         # guard_run.py: Ctrl-C and SIGTERM stop llama-server and the guarded address
                   "tempfile",                       # chat_server.py: a private folder for llama-server's password file
                   "socket",                         # whisper_server.py only, for its private Unix socket (the owner's
                                                     # decision, 2026-12-18; test_no_dynamic_code_or_shell bans it elsewhere)
                   "hardware", "bench", "hf_discover", "ui_server", "detect_tools", "hf_radar", "model_setup", "state", "hub", "downloads", "term",
                   "chat_server", "llama_install", "gguf", "local_models", "compare", "blind_test", "router",
                   "clients", "guard", "guard_run", "one_model",    # one_model.py: may a model be started now
                   "live_stats",                     # ui_server.py: the Guard page's "This computer now" card (reads only)
                   "engines", "ocr_engine", "transcribe_engine", "speech_lab",   # the OCR page: ui_server.py runs the OCR
                                                     # engine through ocr_engine
                   "engine_host",                    # what ocr_engine.py and transcribe_engine.py share; reads the engines registry
                   "whisper_server",                 # the Speech lab's whisper-server (see its audit test)
                   "external_apps",                  # reuses engines.py's name and host rules
                   "termios", "tty", "select",       # serve.py: arrow-key menus on macOS and Linux (msvcrt does it on Windows)
                   "setup_common", "setup_speech", "setup_guard", "setup_chat", "setup_models",   # ui_server.py's parts
                   "barometer"}           # barometer.py: what is new on the Hub, rated for this machine (see its audit test)
LOCAL_MODULES = {p.stem for p in SOURCES}
# 127.0.0.1 = the setup page itself (ui_server.py); api.github.com = the llama.cpp release listing (llama_install.py)
# ollama.com = the barometer's Ollama tab, one GET of its most-pulled library page per refresh (barometer.py only; view only)
# localhost = the address serve.py shows and opens for the model it started on this computer (it connects to 127.0.0.1)
ALLOWED_HOSTS = {"huggingface.co", "github.com", "api.github.com", "127.0.0.1", "ollama.com", "localhost"}
# The only programs the script may start (always as an argument list, never through a shell).
ALLOWED_PROGRAMS = {"nvidia-smi", "sysctl", "--list-devices", "llama-server", "llama-bench"}


def not_get_only(source):
    """Return what in `source` could make an urllib request something other than a plain GET.

    A body or a method can arrive through urlopen(url, data), Request(url, data), Request(..., data=...),
    Request(..., method=...), req.data = ..., req.method = ... or req.add_data(...). The only things allowed are
    the url (first positional argument), headers= on Request, and timeout= on urlopen."""
    allowed = {"Request": {"headers"}, "urlopen": {"timeout"}}
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name in allowed:
                if len(node.args) > 1 or any(isinstance(a, ast.Starred) for a in node.args):
                    found.append(f"line {node.lineno}: {name}() with more than the url as a positional argument")
                for kw in node.keywords:
                    if kw.arg not in allowed[name]:
                        found.append(f"line {node.lineno}: {name}() with {kw.arg or '**'}=")
            if name in ("add_data", "set_method", "get_method"):
                found.append(f"line {node.lineno}: {name}() call")
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and node.attr in ("data", "method"):
            found.append(f"line {node.lineno}: assignment to .{node.attr}")
    return found


WRITE_CALL = re.compile(r"""(\.write_text\([^)]*\)|\.write_bytes\(|(?<![\w.])open\([^)]*['"][^'"]*[wax+][^'"]*['"]\)"""
                        r"""|os\.replace\([^)]*\)|os\.rename\(|shutil\.(?:move|copy\w*|rmtree)\(|os\.remove\(|\.unlink\(|\.rmdir\()""")


def write_calls(text):
    """Every call in `text` that writes, renames or deletes a file (what a reviewer wants listed, in source order)."""
    return [m.group(1) for m in WRITE_CALL.finditer(text)]


def trees():
    for path in SOURCES:
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def code_urls(source: str) -> list:
    """Every http(s):// address in the string constants and f-strings of the code (docstrings are not code: they are
    skipped; an f-string's {name} parts are written as {name})."""
    tree = ast.parse(source)
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body \
                and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
            skip.add(id(node.body[0].value))
        if isinstance(node, ast.JoinedStr):
            skip.update(id(v) for v in node.values)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else "{" + ast.unparse(v.value) + "}" for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            text = node.value
        else:
            continue
        found += re.findall(r"https?://[^\s\"']*", text)
    return found


class TestSourceAudit(unittest.TestCase):
    def test_there_is_something_to_audit(self):
        self.assertTrue(any(p.name == "model_setup.py" for p in SOURCES))
        self.assertTrue(any(p.name == "hub.py" for p in SOURCES))
        self.assertTrue(any(p.name == "downloads.py" for p in SOURCES))

    def test_python_standard_library_only(self):
        stdlib = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else None
        for path, tree in trees():
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""]
                for m in mods:
                    top = m.split(".")[0]
                    self.assertIn(top, ALLOWED_IMPORTS, f"{path.name}: unexpected import '{m}'")
                    if stdlib and top not in LOCAL_MODULES:
                        self.assertIn(top, stdlib, f"{path.name}: '{m}' is not in the standard library")

    def test_no_dynamic_code_or_shell(self):
        banned_builtins = {"eval", "exec", "compile", "__import__"}          # as bare names: dynamic code
        banned_os = {"system", "popen", "startfile", "spawnl", "spawnv", "spawnlp", "spawnvp", "fork", "execv", "execl"}
        for path, tree in trees():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if isinstance(f, ast.Name):
                    self.assertNotIn(f.id, banned_builtins, f"{path.name}:{node.lineno} calls {f.id}()")
                elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os":
                    self.assertNotIn(f.attr, banned_os, f"{path.name}:{node.lineno} calls os.{f.attr}()")
                for kw in node.keywords:
                    self.assertNotEqual(kw.arg, "shell", f"{path.name}:{node.lineno} passes shell=")
            text = path.read_text(encoding="utf-8")
            for banned in ("pickle", "marshal", "base64", "socket", "ftplib", "smtplib", "telnetlib"):
                if banned == "socket" and path.name == "whisper_server.py":
                    continue                # its private Unix socket, and only that: see its own audit test
                self.assertNotRegex(text, rf"(?m)^\s*(import|from)\s+{banned}\b", f"{path.name} imports {banned}")

    def test_subprocess_only_runs_known_programs_as_lists(self):
        for path, tree in trees():
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in ("run", "Popen", "call", "check_output")
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"):
                    self.assertTrue(node.args and not isinstance(node.args[0], ast.Constant),
                                    f"{path.name}:{node.lineno} subprocess must take an argument list, not a string")
        for path in SOURCES:
            text = path.read_text(encoding="utf-8")
            for call in re.findall(r'run_cmd\(\[\s*"([^"]+)"', text):
                self.assertIn(call, ALLOWED_PROGRAMS, f"{path.name}: run_cmd starts unexpected program {call!r}")

    def test_network_hosts_are_only_the_allowed_ones(self):
        for path, tree in trees():
            if path.name == "clients.py":           # text for the user to paste elsewhere; it connects to nothing
                continue                            # (test_clients_only_builds_text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for url in re.findall(r"https?://[^\s\"')]+", node.value):
                        host = urlparse(url).hostname
                        self.assertIn(host, ALLOWED_HOSTS, f"{path.name}:{node.lineno} talks to {host}")

    def test_http_goes_through_one_function_and_sends_no_personal_data(self):
        text = (UTILS / "hub.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"(?<!def )(?<![\w.])urlopen\(", text)), 3,
                         "only http_get, fetch_file and http_open (the first megabytes of a model file) touch the network")
        self.assertNotIn("urllib.request.urlopen(", text, "every request goes through urlopen(), which keeps https")
        setup = (UTILS / "model_setup.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"urlopen\(|urllib\.request|opener\.open\(", setup), [],
                         "model_setup opens no connection: it calls hub.* (re-exports aside)")
        self.assertNotRegex(setup, r"(getpass|gethostname|getlogin|node\(\)|platform\.(node|uname)|os\.environ\.copy)")
        self.assertIn("build_opener(_HttpsOnly)", text, "a redirect may not leave https")
        # the web-page helper reads through http_get (the same opener), capped, and sends nothing new
        self.assertIn("def http_text(", text)
        self.assertEqual(re.findall(r"return (http_get)\(url, ", text), ["http_get"],
                         "http_text is the web-page reader, and it goes through http_get (one urlopen, the same opener)")
        self.assertEqual(re.findall(r"resp\.read\((\w+)\)", text), ["limit"], "the capped read is the only partial read")
        # request headers are limited to a fixed user-agent and (for resume) a Range header
        headers = set(re.findall(r'headers\[?\s*[\"\']?(?:\[)?"(\w[\w-]*)"', text)) | set(re.findall(r'"(User-Agent|Range)"', text))
        self.assertTrue(headers <= {"User-Agent", "Range"}, headers)
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|node\(\)|platform\.(node|uname)|os\.environ\.copy)")
        self.assertNotRegex(text, r"urlopen\([^)]*data=", "no request bodies are sent")

    def test_no_reads_of_personal_files(self):
        for path in SOURCES:
            text = path.read_text(encoding="utf-8")
            for needle in (".ssh", ".aws", ".gnupg", "Cookies", "Login Data", "id_rsa", ".netrc", "keychain", ".bash_history"):
                self.assertNotIn(needle, text, path.name)

    def test_hardware_report_has_no_identity_and_writes_one_file(self):
        text = (UTILS / "hardware.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|node\(\)|platform\.(node|uname)|os\.environ\.copy|getnode|socket)")
        # write_atomic is the one writer in the whole program: a temporary file beside the target, renamed over it
        # (the rename is tried again on Windows), and the only delete is that temporary file.
        self.assertEqual(re.findall(r"(write_text|write_bytes|os\.replace|shutil\.(?:move|copy|rmtree)|unlink|os\.remove)", text),
                         ["write_text", "os.replace", "os.replace", "unlink"], "hardware.py writes only via write_atomic")
        self.assertEqual(re.findall(r"(\w+)\.unlink\(", text), ["tmp"], "only the temporary file is ever deleted")
        self.assertIn("write_atomic(path, render_report(hw))", text, "the report file is written through write_atomic")
        self.assertIn('REPORT_NAME = ".hardware.env"', text)

    def test_one_function_writes_files_and_one_regex_names_shards(self):
        """One home per policy. write_text/os.replace live in hardware.write_atomic (the two other places are the
        model-file sidecar and the finished download, audited below); one shard regex; one resolve-URL builder;
        one HTTP JSON reader (llama_install keeps its own GitHub-only one)."""
        found = {"write_text": [], "os.replace": [], "shard": [], "resolve": [], "http_json": []}
        for path in SOURCES:
            text = path.read_text(encoding="utf-8")
            for key, pattern in (("write_text", r"\.write_text\("), ("os.replace", r"os\.replace\("),
                                 ("shard", r"\\d\{5\}\)-of-"), ("resolve", r"/resolve/"),
                                 ("http_json", r"def http_json\(")):
                if re.search(pattern, text):
                    found[key].append(path.name)
        self.assertEqual(found["write_text"], ["downloads.py", "hardware.py"])
        self.assertEqual(found["os.replace"], ["downloads.py", "guard.py", "hardware.py", "llama_install.py"],
                         "guard.py: renames only its own log files when rotating (audited in the guard test)")
        self.assertEqual(found["shard"], ["gguf.py"], "gguf.SHARD is the one pattern for a part of a split model")
        self.assertEqual([n for n in found["resolve"] if n != "hf_radar.py"], ["hub.py"],
                         "hub.hf_resolve_url is the one place a download address is built (the radar only parses one)")
        self.assertEqual(found["http_json"], ["hub.py", "llama_install.py"])

    def test_only_hub_and_llama_install_open_network_connections(self):
        """A1b: hub.py is the one door to Hugging Face and Ollama, llama_install.py the one to GitHub. No other module
        contains urlopen(, urllib.request or an opener. http.client is for the modules that talk to a server on
        this computer (llama-server, the guard's proxy, and the engines the setup page started: engine_host.py,
        for the OCR page (added on the owner's request) and the Speech lab, and whisper_server.py, the Speech lab's whisper-server), and each connects to 127.0.0.1 only."""
        for path in SOURCES:
            if path.name in ("hub.py", "llama_install.py"):
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(urlopen\(|urllib\.request|from urllib import|build_opener|HTTPSConnection)",
                                f"{path.name} may not open a connection: go through hub.py")
        # hub.py needs the name of http.client's exception to catch it. That line, and only that one, opens nothing.
        with_client = [p.name for p in SOURCES if "http.client" in
                       p.read_text(encoding="utf-8").replace("\nfrom http.client import HTTPException\n", "\n")]
        self.assertEqual(with_client, ["chat_server.py", "engine_host.py", "guard.py", "whisper_server.py"],
                         "loopback servers only, on purpose")
        for name in with_client:
            text = (UTILS / name).read_text(encoding="utf-8")
            self.assertTrue(set(re.findall(r"HTTPConnection\(([^,]*)", text)) <= {'"127.0.0.1"', "HOST"}, name)

    def test_hub_imports_only_the_standard_library_and_hf_discover(self):
        """hub.py is a low layer: it must not import model_setup, the setup server or any domain module, and the one
        file it writes is the download part file it is handed (fetch_file), with no delete, program or socket."""
        tree = ast.parse((UTILS / "hub.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        stdlib = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else None
        local = imported & LOCAL_MODULES
        self.assertEqual(local, {"hf_discover"}, "hub.py may import hf_discover (the repo-name pattern) and no other local module")
        if stdlib:
            self.assertTrue(imported - local <= stdlib, imported - local - stdlib)
        text = (UTILS / "hub.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?<![\w.])open\(([^)]*)\)", text), ['dest_part, "rb"', 'dest_part, "ab" if have else "wb"'],
                         "the one file it opens is the part file of a download: read once to hash a resume's old bytes, then appended")
        self.assertNotRegex(text, r"(write_text|write_bytes|os\.replace|shutil|unlink|os\.remove|rmtree|rmdir|subprocess"
                                  r"|run_cmd|socket|os\.system|HTTPConnection|http\.client(?! import HTTPException\n))")
        self.assertEqual(not_get_only(text), [], "every request is a plain GET: no body, no method override")

    def test_the_write_finder_finds_every_way_to_write_or_delete(self):
        self.assertEqual(write_calls("p.write_text(x)\nq.write_bytes(b)\nopen(a, 'wb')\nopen(a, \"a\")\nos.replace(a, b)\n"),
                         [".write_text(x)", ".write_bytes(", "open(a, 'wb')", 'open(a, "a")', "os.replace(a, b)"])
        for bad in ("os.remove(p)", "p.unlink()", "shutil.rmtree(d)", "shutil.move(a, b)", "shutil.copyfile(a, b)",
                    "d.rmdir()", "os.rename(a, b)", "open(p, 'r+b')", "open(p, mode='wb')"):
            self.assertTrue(write_calls(bad + "\n"), f"{bad!r} was not reported")
        self.assertEqual(write_calls("open(p, 'rb')\nstate.update({})\nPath(x).mkdir()\n"), [])

    def test_writes_stay_in_models_dir_and_state_file(self):
        """model_setup.py writes no file of its own: the state file goes through state.py, model files through
        downloads.py. downloads.py has exactly three write sites, each on a path that local_path() built inside
        models_dir() (the claim note, the emptied .part, the finished rename), and it deletes nothing."""
        self.assertEqual(write_calls((UTILS / "model_setup.py").read_text(encoding="utf-8")), [],
                         "model_setup.py writes through state.py and downloads.py only")
        text = (UTILS / "downloads.py").read_text(encoding="utf-8")
        self.assertEqual(write_calls(text), ['.write_text(repo, encoding="utf-8")', 'open(part, "wb")', "os.replace(part, dest)"])
        self.assertIn('source_file(path).write_text(repo, encoding="utf-8")', text, "the claim note sits beside the model file")
        self.assertIn('part = dest.with_name(dest.name + ".part")', text)
        self.assertEqual(re.findall(r"dest, _ = (local_path\([^)]*\))", text), ["local_path(repo, file, size, prefix=prefix)"],
                         "the destination is only ever what local_path built")
        self.assertEqual(re.findall(r"models_dir\(\) / ([^\n]*)", text), ["name", 'f"{repo.replace(\'/\', \'--\')}--{name}"'],
                         "local_path names both candidates by the base name of the file: nothing leaves models/")
        self.assertEqual(re.findall(r"state\.(\w+)\(", text), ["update"] * len(re.findall(r"state\.\w+\(", text)),
                         "the state file is only written through state.update")
        self.assertNotRegex(text, r"(subprocess|run_cmd|socket|os\.system|urllib\.request|http\.client|urlopen|rmtree|unlink|os\.remove|rmdir)")

    def test_downloads_is_a_domain_module_below_the_apps(self):
        """downloads.py imports the standard library and four local modules, none of them an app: the Hub door, the
        state file, the GGUF part-name pattern and the terminal helpers. Never model_setup, the setup server or the radar."""
        tree = ast.parse((UTILS / "downloads.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertEqual(imported & LOCAL_MODULES, {"gguf", "hub", "state", "term"})
        if hasattr(sys, "stdlib_module_names"):
            self.assertTrue(imported - LOCAL_MODULES <= set(sys.stdlib_module_names))

    def test_only_downloads_fetches_model_files(self):
        """Every model file is fetched by downloads.run, so the gate (a published SHA-256 for every part) cannot be
        skipped: no other module calls hub.fetch_file (llama_install has its own, GitHub-only fetch callback)."""
        callers = [p.name for p in SOURCES if re.search(r"hub\.fetch_file\(", p.read_text(encoding="utf-8"))]
        self.assertEqual(callers, ["downloads.py"])
        text = (UTILS / "downloads.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"hub\.fetch_file\(", text)), 1)
        self.assertNotIn("sha256_file", text, "a finished file is never read back: the digest comes from the fetch")
        self.assertNotRegex(text, r"hashlib", "downloads.py hashes nothing itself: hub.fetch_file hashes while streaming")

    def test_term_prints_and_formats_only(self):
        """term.py is the bottom of the terminal output: standard library only, no local import, nothing written or run."""
        text = (UTILS / "term.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^(?:from|import) (\w+)", text, re.M), ["__future__", "os", "platform", "sys"])
        self.assertEqual(write_calls(text), [])
        self.assertNotRegex(text, r"(subprocess|urllib|socket|run_cmd|os\.system|http)")

    def test_state_py_writes_the_state_file_only_through_write_atomic(self):
        """state.py is the one home of the state file: standard library plus hardware.write_atomic, no network, no
        program, no delete, and its one write is write_atomic(target, ...) (a temporary file renamed over it)."""
        text = (UTILS / "state.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"write_atomic\(([^,]*),", text), ["target"], "the one write goes through write_atomic")
        self.assertEqual(re.findall(r"from hardware import (.*)", text), ["write_atomic"], "its only local import")
        # Persistent empty lock files beside the state file. No truncation or data writes through this fd.
        self.assertIn('lock = target.with_name(target.name + (".download.lock" if transfer else ".lock"))', text)
        # Every lock file there is: the two above and these suffixes, and no other way to build a name.
        tree = ast.parse(text)
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        locks = [c for c in calls if getattr(c.func, "id", "") == "_file_lock"]
        self.assertTrue(all(len(c.args) == 1 and {k.arg for k in c.keywords} <= {"transfer", "suffix"} for c in locks))
        suffixes = {ast.unparse(k.value) for c in locks for k in c.keywords if k.arg == "suffix"}
        suffixes |= {ast.unparse(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign)
                     and any(getattr(t, "id", "") == "suffix" for t in n.targets)}
        self.assertEqual(suffixes - {"suffix"}, {"'.compare.lock'", "f'.serve.{slot}.lock'"})
        self.assertEqual({ast.unparse(c.args[0]) for c in calls if getattr(c.func, "attr", "") == "with_name"},
                         {"target.name + ('.download.lock' if transfer else '.lock')", "target.name + suffix"})
        lock_open = "os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)"
        self.assertEqual(text.count(lock_open), 1)
        self.assertNotRegex(text, r"os\.(write|fdopen|truncate|ftruncate)\(")
        text = text.replace(lock_open, "")
        self.assertNotRegex(text, r"(write_text|write_bytes|\bopen\(|os\.replace|shutil|unlink|os\.remove|rmtree|rmdir"
                                  r"|subprocess|urllib|run_cmd|socket|os\.system)")
        self.assertEqual(re.findall(r"STATE_FILE", text), ["STATE_FILE", "STATE_FILE"],
                         "the location comes from STATE_FILE (docstring and path()) or the checkout's .launchpad-state")

    def test_linux_parent_only_arms_parent_death_and_executes_the_given_argv(self):
        """The Linux launcher helper runs in the same child, with a single inherited status pipe."""
        text = (UTILS.parent / "scripts" / "lib" / "linux_parent.py").read_text(encoding="utf-8")
        tree = ast.parse(text)
        imports = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        self.assertEqual(imports, {"ctypes", "os", "signal", "sys"})
        self.assertFalse(any(isinstance(n, ast.ImportFrom) for n in ast.walk(tree)))
        calls = [ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)]
        self.assertEqual(calls.count("os.execvp"), 1)
        self.assertIn("os.execvp(argv[0], argv)", text)
        self.assertIn("libc.prctl(1, signal.SIGKILL, 0, 0, 0)", text)
        self.assertIn("os.getppid() != parent", text)
        self.assertEqual({name for name in calls if name.startswith("os.")},
                         {"os.set_inheritable", "os.getppid", "os.strerror", "os.write", "os.execvp"})
        self.assertNotRegex(text, r"\b(eval|exec|open|compile|__import__)\(")

    def test_chat_server_runs_only_llama_server_and_port_lookups_and_writes_only_the_key_file(self):
        """chat_server.py starts the llama-server it was given, and asks the OS's own tools who holds a busy port.
        It keeps the server's output in memory. Its one file is llama-server's per-run password (--api-key-file): created
        anonymous on Linux, elsewhere owner-only (0o600) in a folder of its own from tempfile.mkdtemp."""
        text = (UTILS / "chat_server.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'which\("([^"]+)"\)', text)), {"lsof", "ss", "netstat", "tasklist"})
        self.assertEqual(text.count("subprocess.Popen("), 1, "one place starts a process: llama-server")
        writes = re.findall(r"(write_text|write_bytes|\bopen\(|os\.replace|shutil\.(?:move|copy|rmtree)|unlink|os\.remove)", text)
        self.assertEqual(writes, ["open(", "os.remove"], "chat_server.py writes only the password file")
        self.assertEqual(re.findall(r"os\.open\(([^\n]*)\)", text), ["path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, \"O_BINARY\", 0), 0o600"])
        self.assertEqual(text.count("tempfile.mkdtemp("), 1, "a private folder of its own, never the shared temporary one")
        self.assertEqual(re.findall(r"tempfile\.TemporaryFile\(([^\n]*)\)", text), ['mode="w+", encoding="utf-8"'])
        self.assertIn('path = f"/proc/{os.getpid()}/fd/{handle.fileno()}"', text)
        self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1)", "talks only to localhost")

    def test_llama_install_talks_only_to_ggml_org_releases_and_writes_only_into_bin(self):
        """llama_install.py is the one module that installs a program. It may: read the ggml-org/llama.cpp release
        listing, download that release's archives (redirects only to GitHub hosts), unpack them into the project's
        bin/ through a staging folder inside bin/, run `llama-server --version` and `brew install llama.cpp`. It does the
        same for exactly one more repository, ggml-org/whisper.cpp (the Speech lab's whisper-server, installed on a
        click, the same way, into its own folder bin/whisper/ with a staging folder inside it)."""
        text = (UTILS / "llama_install.py").read_text(encoding="utf-8")
        self.assertIn('REPO = "ggml-org/llama.cpp"', text)
        self.assertIn('LATEST_RELEASE = f"https://api.github.com/repos/{REPO}/releases/latest"', text)
        self.assertIn('DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"', text)
        self.assertIn('WHISPER_REPO = "ggml-org/whisper.cpp"', text)
        self.assertIn('WHISPER_RELEASES_LIST = f"https://api.github.com/repos/{WHISPER_REPO}/releases?per_page=20"', text)
        self.assertIn('WHISPER_DOWNLOAD_PREFIX = f"https://github.com/{WHISPER_REPO}/releases/download/"', text)
        allowed = ("https://api.github.com/repos/{REPO}/", "https://api.github.com/repos/{WHISPER_REPO}/",
                   "https://github.com/{REPO}/releases/download/", "https://github.com/{WHISPER_REPO}/releases/download/")
        self.assertEqual([u for u in code_urls(text) if not u.startswith(allowed)], [],
                         "every web address written in the code is a release address of one of the two repositories")
        self.assertEqual(text.count("opener.open("), 1, "one place opens network connections")
        self.assertNotIn("urlopen(", text)
        self.assertIn("build_opener(_GitHubOnly)", text, "every request refuses redirects away from GitHub")
        self.assertIn('BREW_CMD = ["install", "llama.cpp"]', text)
        self.assertEqual(re.findall(r"shutil\.rmtree\(([^,)]*)", text), ["self.staging"] * 4,
                         "the only folders ever deleted are the staging folders inside bin/ and inside bin/whisper/")
        self.assertIn("return self.bin / STAGING", text)
        self.assertIn("return self.dest / STAGING", text)
        self.assertIn("return self.bin / WHISPER_DIR", text, "whisper.cpp has a folder of its own in bin/")
        self.assertEqual(re.findall(r"os\.replace\(([^)]*)\)", text), ["src, target", "src, target"])
        self.assertIn("target = self.bin.joinpath(", text, "llama.cpp files are only moved into bin/")
        self.assertIn("target = self.dest.joinpath(", text, "whisper.cpp files are only moved into bin/whisper/")
        self.assertNotRegex(text, r"(unlink|os\.remove|rmdir|sudo|runas|Program Files|/usr/local)")

    def test_code_urls_finds_an_extra_address_so_the_audit_is_not_vacuous(self):
        text = (UTILS / "llama_install.py").read_text(encoding="utf-8")
        self.assertTrue(code_urls(text), "the real source has addresses to check")
        self.assertIn("https://example.com/x", code_urls(text + '\nEXTRA = "https://example.com/x"\n'))
        self.assertIn("https://example.com/y/{REPO}", code_urls(text + '\nEXTRA = f"https://example.com/y/{REPO}"\n'))
        self.assertNotIn("https://example.com/z", code_urls(text + '\ndef f():\n    """https://example.com/z"""\n'))

    def test_only_listed_modules_start_a_program_and_none_names_uv_docker_or_a_python(self):
        """The programs a module may start are listed here, on purpose. No module names uv, docker, py or a versioned
        Python as a program. The launchpad runs llama.cpp's own binaries; from engine_host.py (the OCR page, the owner's
        request, and the Speech lab) an engine with that engine's own Python from .engines/<name>/, a path
        engines.env_python builds (see TestSharedEngineHost); and from external_apps.py (approved by the owner)
        the external apps' installer (scripts/lib/app_install.py, which runs uv) and each
        app's own program from its own environment (see
        test_external_apps_starts_only_its_installer_and_the_apps_own_program)."""
        for path in SOURCES:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"""["'](uv|docker|py|python3\.\d+)["']""", f"{path.name} names a program it may not start")
        started = {p.name: len(re.findall(r"subprocess\.(?:Popen|run|call|check_output)\(", p.read_text(encoding="utf-8")))
                   for p in SOURCES}
        self.assertEqual({k: v for k, v in started.items() if v},
                         {"bench.py": 1, "chat_server.py": 1, "external_apps.py": 2, "hardware.py": 1,
                          "llama_install.py": 2, "engine_host.py": 1, "serve.py": 1,
                          "whisper_server.py": 1},
                         "a module that starts a program must be listed here, on purpose")
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|node\(\)|platform\.(node|uname)|os\.environ\.copy|getnode)")

    def test_local_models_deletes_only_listed_files_inside_the_models_folder(self):
        """local_models.py is the one module that deletes models. One unlink, of a name scan() listed, after
        _inside() checked it is a direct child of the folder. Nothing else is removed, nothing is run or fetched."""
        text = (UTILS / "local_models.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(\.unlink\(|os\.remove|os\.unlink|rmtree|rmdir|os\.replace|shutil)", text), [".unlink("])
        self.assertIn("if entry is None or not all(_inside(d, f) for f in entry[\"files\"]):", text)
        self.assertIn("(d / name).unlink()", text)
        self.assertNotRegex(text, r"(subprocess|urllib|http\.client|run_cmd|write_text|write_bytes|open\()")

    def test_library_never_deletes_or_runs_models(self):
        text = (UTILS / "library.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(subprocess|urllib|unlink|rmtree|os\.remove|write_text|write_bytes)")
        self.assertEqual(re.findall(r"sqlite3\.connect\((.*?)\)", text), ["self.db", "self.db"])
        self.assertEqual(re.findall(r"\.open\((.*?)\)", text), ['"rb"'])

    def test_engines_registry_only_reads(self):
        """engines.py checks the engines' manifests and builds their command lines; in step 1 it starts
        nothing, writes nothing and opens no connection, and it never imports an engine's own packages."""
        text = (UTILS / "engines.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(subprocess|urllib|http\.client|socket|write_text|write_bytes|unlink|shutil|"
                                  r"open\([^)]*['\"][wax])")
        self.assertNotRegex(text, r"(?m)^\s*(import|from)\s+(liteparse|onnxruntime)")

    def test_external_apps_starts_only_its_installer_and_the_apps_own_program(self):
        """external_apps.py starts three things, each as an argument list with no shell: the installer's
        `--probe` and the installer itself (scripts/lib/app_install.py, run by this Python), and the app's own program
        from <apps>/<name>/env with its recipe's arguments. It writes no file (the installer makes env, data, key and
        secret), deletes nothing, and talks only to 127.0.0.1 (chat_server.http_get and port_in_use)."""
        text = (UTILS / "external_apps.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"subprocess\.run\(([^,]*)", text),
                         ["[python or sys.executable", "install_command(app[\"name\"]"])
        self.assertIn('INSTALLER = Path(__file__).resolve().parent.parent / "scripts" / "lib" / "app_install.py"', text)
        self.assertIn('str(INSTALLER), "--probe"]', text)
        self.assertEqual(text.count("subprocess.Popen"), 1, "Popen only as the Runner's default")
        self.assertIn("self.popen = popen or subprocess.Popen", text)
        self.assertEqual(re.findall(r"self\.popen\((\w+)", text), ["argv"], "one call, inside _spawn")
        self.assertEqual(re.findall(r"self\._spawn\(\"(\w+)\", (\w+)\(", text),
                         [("install", "install_command"), ("app", "start_command")])
        self.assertIn('env / "Scripts" / (app["program"] + ".exe") if windows else env / "bin" / app["program"]', text)
        self.assertNotRegex(text, r"(shell=True|os\.system|os\.popen|write_text|write_bytes|unlink|rmtree|shutil|"
                                  r"urllib|open\([^)]*['\"][wax])")
        # localhost: the app's own address as an allowed web origin (CORS_ALLOW_ORIGIN, start_env)
        self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1[:/]|localhost:)[A-Za-z0-9]", "names no address but this computer's")

    def test_whisper_server_runs_only_the_whisper_server_it_found_and_talks_only_to_it(self):
        """whisper_server.py (the Speech lab) starts one program: the whisper-server hardware.find_whisper_server found, as a
        list, with exactly --host and a private Unix socket, or --host 127.0.0.1 and --port; then -m and --inference-path
        (never --convert, which runs ffmpeg through system(), and never /load). It talks to that program only: over
        http.client to 127.0.0.1, or over the one AF_UNIX socket it made in a folder of its own (tempfile.mkdtemp,
        mode 0700). The only files it removes are that socket and its folder (os.remove, os.rmdir). It fetches a model
        only through downloads.run (the published-SHA-256 gate). The socket is the owner's decision:
        whisper-server has no password and answers every web origin, so on a port any web page could reach it."""
        text = (UTILS / "whisper_server.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("subprocess.Popen("), 1, "one place starts a process: whisper-server")
        self.assertEqual(re.findall(r"subprocess\.Popen\((\w+)", text), ["argv"])
        self.assertEqual(re.findall(r"argv = (\[[^\]]*\])", text), [
            '[program, "--host", sock, "-m", str(model_path), "--inference-path", "/inference"]',
            '[program, "--host", "127.0.0.1", "--port", str(port), "-m", str(model_path), "--inference-path", "/inference"]'])
        self.assertEqual(re.findall(r"hardware\.find_whisper_server\(\)", text).count("hardware.find_whisper_server()"), 2)
        self.assertEqual(write_calls(text), [], "it writes nothing: the program's output is kept in memory")
        self.assertEqual((text.count("os.remove"), text.count("os.rmdir")), (1, 1), "removes only in _remove_socket")
        self.assertEqual(re.findall(r"\(\(os\.remove, (\w+)\), \(os\.rmdir, ([^)]*\))\)", text),
                         [("path", "os.path.dirname(path)")], "the socket, then the folder that holds it")
        self.assertEqual(text.count("tempfile.mkdtemp("), 1, "a private folder of its own, never the shared temporary one")
        self.assertEqual(re.findall(r"socket\.socket\(([^)]*)\)", text), ["socket.AF_UNIX, socket.SOCK_STREAM"],
                         "one socket, a Unix one: never a network socket")
        self.assertEqual(set(re.findall(r"\bsocket\.(\w+)", text)) - {"socket"}, {"AF_UNIX", "SOCK_STREAM"})
        self.assertEqual(set(re.findall(r"HTTPConnection\(([^,]*)", text)), {'"127.0.0.1"'})
        self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1)", "talks only to the program on this computer")
        self.assertNotRegex(text, r"(urllib|run_cmd|os\.system|unlink|rmtree|hub\.fetch_file)")
        code = re.sub(r'"""[\s\S]*?"""', "", text)
        self.assertNotRegex(code, r"--convert|--public|\"/load\"", "no flag or route that runs ffmpeg or loads a path")

    def test_compare_starts_servers_only_through_chat_server_and_talks_only_to_them(self):
        text = (UTILS / "compare.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(subprocess|urllib|run_cmd|write_text|write_bytes|open\(|unlink|shutil)")
        self.assertIn("chat_server.ChatServer(", text)
        self.assertIn('chat_server.http_post_json(port, "/v1/chat/completions"', text)

    def test_blind_test_writes_only_the_votes(self):
        """blind_test.py holds the user's prompts and the answers. One write (the scoreboard's totals) and one delete
        (Clear) are all it does on disk; it prints nothing, starts nothing itself and opens no connection."""
        text = (UTILS / "blind_test.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"write_atomic\((.*)\)", text),
                         ['self.path(), json.dumps({"version": 1, "models": models}, indent=1) + "\\n"'])
        self.assertEqual(re.findall(r"(\S+)\.unlink\(", text), ["self.path()"])
        self.assertNotRegex(text, r"(subprocess|urllib|http\.|https?:|http_|run_cmd|write_text|write_bytes|open\(|shutil|print\(|logging)")

    def test_clients_only_builds_text(self):
        """clients.py holds addresses for other programs (Open WebUI in Docker reaches the host through
        host.docker.internal). It imports nothing, so it can open no connection, file or program."""
        tree = ast.parse((UTILS / "clients.py").read_text(encoding="utf-8"))
        imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual([getattr(n, "module", None) for n in imports], ["__future__"])
        calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertLessEqual(calls, {"which", "len", "str", "bool", "ord", "all", "chr", "_js", "_quote", "opencode", "anythingllm"},
                             "only the which() it is given (to say whether aider was found) and text building")

    def test_guard_runs_nothing_writes_only_its_log_and_talks_only_to_localhost(self):
        """guard.py watches llama-server. It starts no program (which() and run() are handed to it), asks only for
        the OS's socket tools, writes one file (its log, opened for appending), reads the model file through
        gguf.py, and its proxy connects only to llama-server on 127.0.0.1."""
        text = (UTILS / "guard.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(import subprocess|subprocess\.|urllib|run_cmd|os\.system|shutil|os\.remove|rmdir)")
        # Log rotation (P1c) adds renames and one delete, all of the log's own files (<log>, <log>.1 .. .N, and the
        # two temporary names .rotating / .new): each call is counted and its arguments are named.
        self.assertEqual(re.findall(r"os\.unlink\(", text), ["os.unlink("], "one delete, inside _remove()")
        self.assertEqual(sorted(re.findall(r"^\s+_remove\((.*)\)$", text, re.M)),
                         sorted(["new", "new", "p", "_rotated(self.log_file, self.keep)"]), "what rotation may delete")
        self.assertEqual(re.findall(r"os\.replace\(", text), ["os.replace("], "one rename, inside _rename()")
        self.assertEqual(sorted(re.findall(r"^\s+_rename\((.*)\)$", text, re.M)),
                         sorted(["new, self.log_file", "self.log_file, rot", "_rotated(self.log_file, n), _rotated(self.log_file, n + 1)",
                                 "rot, _rotated(self.log_file, 1)", "tmp, path",
                                 'path, alerts_path(self.log_file).with_name(path.name + ".1")']),
                         "what rotation may rename, the end marker (.tip), written under a temporary name, and the "
                         "copy of warnings and alerts (<log>.alerts), which becomes <log>.alerts.1 when full")
        self.assertEqual(re.findall(r"os\.link\(([^)]*)\)", text), ["self.log_file, rot"], "a second name for the full log")
        tools = re.search(r"for name in \((.*)\):", text)
        self.assertIsNotNone(tools, "the one loop that picks the socket tool")
        self.assertEqual(set(re.findall(r'"([a-z]+)"', tools.group(1))), {"lsof", "ss", "netstat"},
                         "the socket tools (OS names are capitalised)")
        self.assertEqual(re.findall(r"which\((\w+)\)", text), ["name"], "which() only for those tools")
        self.assertEqual(re.findall(r"\bopen\(([^)]*)\)", text),
                         ["path, flags, 0o600", "tmp, flags, 0o600", "path, flags, 0o600", "self.log_file, flags, 0o600",
                          "self.rot_lock_file, flags, 0o600", "new, flags, 0o600", '"rb"', '"rb"'],
                         "append only, owner only: it reads the log's end to find the tip of the chain; the new file "
                         "of a rotation is created exclusively under a temporary name next to the log; the two "
                         "read-only opens (\"rb\") read the end of the file just rotated away (Windows variant) and "
                         "the end of the log for the Guard page (elsewhere); the key file (.key) is created exclusively, "
                         "owner only, and the end marker (.tip) is written owner only under a temporary name next to the log")
        self.assertIn("flags = os.O_RDWR | os.O_CREAT | os.O_APPEND |", text)
        self.assertIn('os.fdopen(os.open(self.log_file, flags, 0o600), "ab+")', text)
        self.assertNotRegex(text, r"(write_text|write_bytes)")
        self.assertEqual(re.findall(r"HTTPConnection\(([^,]*)", text), ['"127.0.0.1"'])
        self.assertEqual(set(re.findall(r'_Server\(\("([^"]+)"', text)), {"127.0.0.1"}, "the proxy listens on localhost only")
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|node\(\)|platform\.(node|uname)|os\.environ\.copy|getnode)")

    def test_guard_run_starts_only_llama_server_through_chat_server_and_writes_only_via_the_guard(self):
        """guard_run.py is the program the serve scripts run. It starts no process of its own (llama-server is started
        by chat_server.ChatServer, which already is the one place that does), opens no file (the guard writes its
        log), and listens and connects on 127.0.0.1 only (the guard's proxy)."""
        text = (UTILS / "guard_run.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(subprocess|os\.system|run_cmd\(|write_text|write_bytes|\bopen\(|os\.replace|shutil|unlink|"
                                  r"os\.remove|rmdir|urllib|socket|http\.client|HTTPConnection|_Server\()")
        self.assertEqual(len(re.findall(r"chat_server\.ChatServer\(", text)), 1, "llama-server only through ChatServer")
        self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1)", "talks only to localhost")
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|platform\.(node|uname)|getnode)")

    def test_serve_starts_only_the_llama_server_it_found_and_writes_nothing(self):
        """serve.py is the program `serve` runs. It starts one program, the llama-server hardware.find_llama_server found
        (as an argument list, only when the guard is off or a network --host is allowed: otherwise guard_run starts it),
        opens no file, kills nothing (there is no KILL_EXISTING), and opens a connection only to this computer."""
        text = (UTILS / "serve.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"subprocess\.\w+\(([^)]*)\)", text), ["[server] + args"])
        self.assertNotRegex(text, r"(os\.system|shell|write_text|write_bytes|(?<![\w.])open\(|os\.replace|shutil|unlink|os\.remove|rmdir|"
                                  r"urllib|socket|taskkill|pkill|os\.kill)")
        self.assertEqual(len(re.findall(r"chat_server\.http_get\(", text)), 1, "the one connection is the /health check")
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|platform\.(node|uname)|getnode)")

    def test_router_writes_only_its_preset_file(self):
        """router.py writes one file, the preset INI it is given, only via hardware.write_atomic."""
        text = (UTILS / "router.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(write_text|write_bytes|os\.replace|open\(|unlink|os\.remove|shutil|rmtree)", text), [])
        self.assertEqual(re.findall(r"hardware\.write_atomic\(([^)]*)\)", text), ["path, text"])
        self.assertIn('PRESET_NAME = ".launchpad-models.ini"', text)
        self.assertNotRegex(text, r"(subprocess|urllib|http\.client|run_cmd)")

    def test_gguf_reader_only_reads(self):
        """gguf.py decodes model headers. It opens files for reading only, writes nothing, runs nothing and has no
        network code of its own (model_setup.py fetches remote headers and hands it the stream)."""
        text = (UTILS / "gguf.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"open\(([^)]*)\)", text), ['path, "rb"'])
        self.assertNotRegex(text, r"(write_text|write_bytes|os\.replace|shutil|unlink|os\.remove|rmdir|subprocess"
                                  r"|urllib|http\.client|run_cmd)")

    def test_hf_radar_only_talks_to_hf_and_writes_no_file_itself(self):
        """hf_radar.py (`launchpad radar`) asks huggingface.co for one repo's file list via http_json (GET only, no
        personal data). The list is barometer.py's; the download is downloads.run's. It writes no file itself."""
        text = (UTILS / "hf_radar.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(urlopen|urllib\.request|http\.client)", "hf_radar opens no connection itself")
        self.assertEqual(len(re.findall(r"hub\.http_json\(", text)), 1,
                         "the one Hub request goes through hub.http_json (https-only redirects, capped reply)")
        self.assertNotRegex(text, r"model_setup\.(http_|urlopen|fetch_|HF_API|HF_BASE|hash_|hf_resolve|hf_name|hf_account)",
                            "the Hub is reached through hub, not through model_setup's re-exports")
        self.assertEqual(not_get_only(text), [], "every request is a plain GET: no body, no method override")
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|node\(\)|platform\.(node|uname)|os\.environ\.copy|getnode|socket)")
        self.assertNotRegex(text, r"(subprocess|run_cmd|shutil|unlink|os\.remove|rmdir|rmtree)")
        self.assertEqual(re.findall(r"(?<![\w.])open\(|\.open\(", text), [], "no file is opened")
        self.assertEqual(re.findall(r"\.write_text\(|\.write_bytes\(|write_atomic\(|os\.replace\(", text), [],
                         "no file is written")

    def test_barometer_opens_no_connection_itself_and_hub_requests_go_through_the_given_fetch(self):
        """barometer.py opens no connection itself: every Hub request goes through hub.http_json (huggingface.co, GET
        only), counted against a budget; the one Ollama page is O1 below. It writes one snapshot file, beside it first and then renamed over it, inside
        the radar folder's barometer/ subfolder; the only delete is that temporary file."""
        text = (UTILS / "barometer.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(urlopen|urllib\.request|http\.client|socket|subprocess|run_cmd|shutil|rmtree|os\.remove|rmdir)")
        self.assertNotRegex(text, r"(getpass|gethostname|getlogin|node\(\)|platform\.(node|uname)|os\.environ\.copy|getnode)")
        self.assertEqual(re.findall(r"https?://[^\s\"')]+", text),
                         ["https://ollama.com/library?sort=popular"] + ["https://huggingface.co/{a}"] * 2,
                         "the only addresses written in the file are a maker's Hugging Face page (shown as a link) "
                         "and the Ollama library page the Ollama tab looks at (view only)")
        self.assertEqual(re.findall(r"fetch or hub\.http_json", text), ["fetch or hub.http_json"],
                         "one default fetch, used only when the caller gives none")
        self.assertNotRegex(text, r"model_setup\.(http_|urlopen|fetch_|HF_API|HF_BASE|hash_|hf_resolve|hf_name|hf_account)",
                            "the Hub is reached through hub, not through model_setup's re-exports")
        self.assertEqual(re.findall(r"([a-z_]+)\.write_text\(|os\.replace\(|\.unlink\(", text), [],
                         "it never writes or deletes itself")
        self.assertEqual(re.findall(r"hardware\.write_atomic\(([^,]*),", text), ['folder / "latest.json"'],
                         "the one file written, only via hardware.write_atomic")
        self.assertEqual(re.findall(r"(?<![\w.])open\(", text), [], "no other way to write a file")
        self.assertIn('return Path(os.environ.get("LP_RADAR_DIR") or DEFAULT_DATA_DIR) / "barometer"', text,
                      "snapshots stay inside LP_RADAR_DIR")
        self.assertEqual(re.findall(r"state\.update\(\{(\w+):", text), ["STATE_KEY", "STATE_KEY"],
                         "the only setting written is the list of makers the user added")

    def test_only_barometer_talks_to_ollama_com_and_only_with_get(self):                          # O1
        """Ollama's library page is read by barometer.py alone, once per refresh, as a plain GET through
        hub.http_text (the same https-only opener). ollama.com is allowed for that one reason and no other.
        Only addresses that are requested count: ui_server.py's install hint ("Download it from ollama.com/download")
        is text for the user, with no scheme, and opens no connection."""
        self.assertIn("ollama.com", ALLOWED_HOSTS, "ollama.com is allowed for the barometer's Ollama tab only")
        mentions = [p.name for p in SOURCES if re.search(r"https?://ollama\.com", p.read_text(encoding="utf-8"))]
        self.assertEqual(mentions, ["barometer.py"])
        text = (UTILS / "barometer.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"hub\.http_text", text), ["hub.http_text"],
                         "the Ollama page is fetched through the one GET-text helper, once")
        self.assertEqual(re.findall(r"OLLAMA_LIBRARY = \"([^\"]+)\"", text), ["https://ollama.com/library?sort=popular"])
        self.assertEqual(not_get_only(text), [], "barometer.py sends no request body and no method override")

    def test_get_only_check_catches_bodies_and_method_overrides(self):
        """The GET-only audit must see every way to turn a request into a POST, not only urlopen(data=...)."""
        plain = ("import urllib.request\n"
                 "req = urllib.request.Request(url, headers={'User-Agent': 'x'})\n"
                 "urllib.request.urlopen(req, timeout=5)\n")
        self.assertEqual(not_get_only(plain), [])
        bad = {
            "Request data keyword": "urllib.request.Request(url, data=b'x', headers=h)\n",
            "Request positional body": "urllib.request.Request(url, b'x', h)\n",
            "Request method keyword": "urllib.request.Request(url, headers=h, method='POST')\n",
            "Request **kwargs": "urllib.request.Request(url, **opts)\n",
            "Request *args": "urllib.request.Request(*parts)\n",
            "urlopen data keyword": "urllib.request.urlopen(req, data=b'x', timeout=5)\n",
            "urlopen positional body": "urllib.request.urlopen(req, b'x')\n",
            "bare Request name": "Request(url, data=b'x')\n",
            "data assigned": "req.data = b'x'\n",
            "method assigned": "req.method = 'PUT'\n",
            "add_data": "req.add_data(b'x')\n",
        }
        for label, source in bad.items():
            with self.subTest(label):
                self.assertTrue(not_get_only(source), f"{label} was not reported")

    def test_no_obfuscation(self):
        for path in SOURCES:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"\\x[0-9a-fA-F]{2}\\x[0-9a-fA-F]{2}\\x[0-9a-fA-F]{2}", f"{path.name}: hex-escaped strings")
            self.assertFalse(any(len(line) > 200 for line in text.splitlines()), f"{path.name}: very long line (obfuscation?)")
            self.assertNotIn("\x00", text)


class TestSharedEngineHost(unittest.TestCase):
    """The setup server's two engines share one host. engine_host.py is the only one of the three that starts a
    program or opens a connection; ocr_engine.py and transcribe_engine.py only say what differs."""

    ENGINES = (("ocr_engine.py", "OcrEngine"), ("transcribe_engine.py", "TranscribeEngine"))
    NO_ENGINE_PACKAGES = r"(?m)^\s*(import|from)\s+(liteparse|onnxruntime|transcribe_cpp|socket)"
    NO_OTHER_DOORS = r"(urllib|run_cmd|os\.system|unlink|rmtree|os\.remove)"

    def test_the_host_runs_only_the_engine_with_its_own_python_and_talks_only_to_it(self):
        """engine_host.py starts one program: the engine's server.py with the engine's own Python
        (engines.serve_command, .engines/<name>/), as a list, or the command a test gives. It writes no file, never
        imports an engine's packages, and talks over HTTP to 127.0.0.1 only (the engine)."""
        text = (UTILS / "engine_host.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("subprocess.Popen("), 1, "one place starts a process: the engine")
        self.assertEqual(re.findall(r"subprocess\.Popen\((\w+)", text), ["argv"])
        self.assertNotRegex(text, r"subprocess\.(run|call|check_output)\(|shell=True")
        self.assertIn("argv = self.argv(port)", text)
        self.assertIn("return engines.serve_command(manifest, self.folder, port, self.env_root, self.windows)", text)
        self.assertEqual(write_calls(text), [], "it writes nothing: the engine's output is kept in memory")
        self.assertEqual(set(re.findall(r"HTTPConnection\(([^,]*)", text)), {'"127.0.0.1"'})
        self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1)", "talks only to the engine on this computer")
        self.assertNotRegex(text, self.NO_ENGINE_PACKAGES)
        self.assertNotRegex(text, self.NO_OTHER_DOORS)

    def test_the_engines_start_nothing_connect_to_nothing_and_write_nothing(self):
        for name, cls in self.ENGINES:
            with self.subTest(name):
                text = (UTILS / name).read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(subprocess|Popen|os\.popen|os\.spawn|os\.exec|shell=True)")
                self.assertNotRegex(text, r"(http\.client|HTTPConnection)")
                self.assertEqual(write_calls(text), [])
                self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1)")
                self.assertNotRegex(text, self.NO_ENGINE_PACKAGES)
                self.assertNotRegex(text, self.NO_OTHER_DOORS)
                classes = {n.name: n for n in ast.parse(text).body if isinstance(n, ast.ClassDef)}
                self.assertEqual([ast.unparse(b) for b in classes[cls].bases], ["EngineHost"])
                # the host's audited path cannot be swapped out from a subclass
                own = {n.name for n in classes[cls].body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
                self.assertEqual(own & {"argv", "python", "child_env", "start", "stop", "_stop", "_read", "_watch",
                                        "_forward"}, set())


if __name__ == "__main__":
    unittest.main()
