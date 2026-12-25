# Watch what the local AI does: the Guard

A model you download is a file of numbers. It cannot open a connection, read a file or run a command by itself: it
turns text into more text. Two programs around it can act:

- **llama-server**, the program that runs the model. It is native code and it reads the model file.
- **An agent such as OpenCode**, which reads files, edits code and runs commands *because the model asked it to*.

So the launchpad does not try to judge the model's weights (nothing can see hidden behaviour in them). It watches the
places where a model can do something, shows it on one page in your browser, and keeps a log.

## Open the Guard page

Start the setup page as usual (see [Getting started](../getting-started.md)). The terminal prints two addresses:

```
  local-ai-launchpad setup page: http://127.0.0.1:8765/?code=CODE
  The link works once, on this computer. Press Ctrl+C to stop.

  Guard (what the local AI does): http://127.0.0.1:8765/guard
```

`CODE` is a long one-time code. The Guard address has no code: it works in a browser that is already signed in (see
[The setup page's token](#the-setup-pages-token)).

**Guard** is also in the setup page's top bar. The page updates by itself every 2 seconds while its tab is visible. When you start a chat, the
guard starts watching that llama-server straight away.

Every page the setup server serves also shows the guard's verdict at the top right, and
a click opens this page. It checks every 5 seconds while the tab is open. It says **Guard: all clear** only when the
guard answered, a model is running and nothing was found. It says **Guard: checking** before the first answer and
**Guard: no answer** when the setup page does not answer; neither is ever green.

**This computer now** on the Guard page shows, every 5 seconds, the memory in use, how busy the processor is, an
NVIDIA graphics card's use (when `nvidia-smi` is on your PATH), and how fast the last reply came, in tokens per second
as llama-server measured it. A figure it could not read says so, with the reason, instead of showing zero; graphics
cards from other makers are not read. On macOS the memory in use is the total less the free and inactive pages (the
pages macOS takes back first), asked of the system directly, the way `vm_stat` reads them, without running a program.
It reads only (`launchpad/utils/live_stats.py`); nothing leaves this computer.

The top of the page is the verdict: **All clear**, **Take a look** (warnings) or **Stop** (an alert, or a connection
beyond this computer), or **Idle** when no model runs. Below it, **Who is using the model** counts the requests per
program that went through the guarded address (Open WebUI, OpenCode, AnythingLLM, other programs); the program is told apart by the
key it was given, or by the User-Agent of OpenCode and AnythingLLM. **Export the log** downloads the guard's signed log as text; it needs the page's token.

## Models started from the terminal

`launchpad serve` (and so the launcher's model menu) run `launchpad/utils/serve.py`, which runs `launchpad/utils/guard_run.py` before anything
else. It starts `llama-server` on a private port of its own with a fresh key that is never printed (the output lines
that repeat it are masked), and answers on the `PORT` you asked for (`8080` by default), on that port only: if it is
taken, the run stops and says what holds it, rather than opening a neighbouring port. A request sent to `PORT` is passed
on with the key added. Every POST that llama-server answers, whatever its path, is checked like the setup page's guarded
address and leaves **one line in the log**. A GET (for example `/health`, or the page llama-server serves at `/`) is passed
on and not checked; it is logged, with a limit per path (see [GET requests in the log](#get-requests-in-the-log)). A GET
the guard refused is logged too. A POST the guard refused (a Host or Origin it does not answer, a body over its size
limit), or that llama-server did not answer, gets an error and is not logged. The same
network check (every 3 seconds) and chat-template check run there too. What they find is also printed in the
terminal, one line each, the first time it is seen: `Guard alert: ...` or `Guard warning: ...`. A chat template problem
is printed after the start-up lines (`Guard on:`, `Guard mode:` and the line that names llama-server's private port).
The line is plain ASCII and at most about 240 characters. For a reply or a tool call it names only the rule (its description and id), never the prompt, the reply or the tool's name or
arguments. The key is never printed. Printing changes nothing: the model still starts, and only block mode stops a tool
call. The Guard page and the log keep every event. Ctrl-C, closing the terminal (SIGHUP on macOS
and Linux) and SIGTERM stop both. On Windows Ctrl-Break stops both; closing the console window does not reach the program
as a signal Python can catch, so `llama-server` may be left running there.

**Where the key is kept.** A key on the command line shows in the process list (`ps`, `/proc/PID/cmdline`) to every
other user of the computer, who could then skip the guard. When your `llama-server` lists `--api-key-file` (the setup
page checks its `--help`), Launchpad writes the key to a new file that only you can read and passes only its path.
Launchpad removes the file when the server is ready or startup fails. On Linux, the server reads an anonymous
file through `/proc/PID/fd` during startup. Linux closes the launcher's handle even if the launcher dies.
On Windows and macOS, the file sits in a private temporary folder. Launchpad retries removal on exit, but a
forced exit during startup can leave the file behind on those systems. A build without that
flag gets `--api-key` on the command line instead, where other local users can see it; update `llama-server` to close
that gap. A build that lists neither flag gets no key at all: its private port then answers any program on this
computer without going through the guard, and `guard_run.py` says so when it starts. This applies to the setup page's
chat as well.

**What a program running as you can do.** The key file is closed to other users, not to you: a program running as the
same user can read it during startup. The path appears in `llama-server`'s command line. With the key it
can talk to the private port directly and skip the guard (its requests are not checked or logged there; the socket watch still runs). Such a program can also stop the guard
process or rewrite its log, and write a log that passes the check, because it can read the log's key (see "The log"). The key keeps out other users of the computer and programs that simply use the
address they were given, from the private port only: the guarded address asks for no key, so other accounts on the
computer can use a running model through it (checked and logged). They cannot use the setup page by connecting to its port (see
"The setup page's token", also for what stays open). The key does not contain a program that is already running as you: the guard detects, it does not
contain. That is not built, and nothing here promises it. Running the agent as another user without administrator rights, or in a
container or virtual machine that cannot see your files or processes, would normally keep it from the key file (with a
`llama-server` that takes `--api-key-file`). That is your own set-up: the launchpad neither does it nor checks it, and
it depends on details such as who else can read the temporary folder.

The line for a request holds field names from the OpenTelemetry GenAI conventions (their status is still
"Development", so the names may change): `gen_ai.operation.name` (`chat`, `text_completion`, `embeddings`, `decision` for `/v1/systemone`),
`gen_ai.provider.name` (`llama.cpp`), `gen_ai.request.model`, `gen_ai.usage.input_tokens` and
`gen_ai.usage.output_tokens` (only when the reply says so; never guessed), `http.response.status_code`, `duration_ms`,
the client, how many findings, and whether it was blocked. **No prompt or reply text is kept** unless you set
`LP_GUARD_LOG_CONTENT=1` (then the first 2000 characters of each, as `prompt_text` and `reply_text`: this project's own
names, not the conventions' structured `gen_ai.input.messages` / `gen_ai.output.messages`). These lines go to the log
only, not into the page's list of events.

### GET requests in the log

Every GET at a guarded address (the setup page's or a terminal run's) counts: passed on to `llama-server`, one of this
project's pages, refused (403) or not answered (502). The first GET of a path and status is written at once. After that
there is at most one line for that path and status every 10 minutes, written when the next GET arrives, and the rest is
written when the guarded address closes. If the program is killed, the counts not yet written are lost. A line has
`kind` `get`, `path` (without the query, which can hold secrets; cut at 2048 characters), `http.response.status_code`
(left out when nothing was sent back), `count` (how many GETs since the last line for this pair) and `client` (of the
latest of them). Only 64 pairs of path and status are counted on their own; all others share the path `other paths`,
with no status, so a program cannot fill the log with new paths. These lines go to the log and its export only: not the
page's list of events or **Started elsewhere**, and not the traces.

The Guard page shows the last request lines in **Started elsewhere: from the terminal**, read from the end of the shared
log. Only lines written by a terminal run (`guard_run.py` stamps them `writer: guard_run`) are listed: an earlier setup
page's own lines are not, and the prompt and reply text, if you kept it, stays in the log file and is not sent to the
page. Its verdict, connection list and Stop button are still about the chat the setup page started; the alerts a
terminal run raises appear in the same "elsewhere" list.

Limits:

- It needs **Python 3.14 or newer**. Without it `serve` does not start, not even with `LP_GUARD=0` (Python also judges your `EXTRA_ARGS`, so there is never an unchecked way to run a model by accident).
- **`LP_GUARD=0`** turns it off (the same line is printed).
- The terminal says each distinct warning or alert once per run. A later event with the same text is in the log and on
  the Guard page, not printed again. With `LP_GUARD=0` (or `LP_ALLOW_LAN=1` with a network `--host`) there is no guard,
  so nothing is printed.
- **`LP_ALLOW_LAN=1` with a network `--host`** also runs without the guard: `serve` prints "The guard is OFF: LP_ALLOW_LAN
  serves the model to your network directly." and starts `llama-server` on `PORT` as you asked, with no key. (The guard
  listens on this computer only, and a key nobody has would make the network address unusable.) `guard_run.py` itself
  refuses a `--host` that is not this computer.
- A program that talks to `llama-server`'s private port without the key gets **401**: use `PORT`. The private port is
  printed in the terminal for checking only.
- `llama-server`'s own web page is reached through `PORT` as well, so it is checked too (GET requests pass unchanged; the
  page itself is not scanned).
- The block mode saved on the Guard page (or `LP_GUARD_MODE`) is read when the terminal run starts.

## External apps

An external app such as Open WebUI (installed by the launchpad, see [Install and run an app](external-apps.md)) is a
program that uses the model. The launchpad starts it so that it listens on `127.0.0.1:3000` only, and points it at the
guarded address.

- **Its login stays on.** Open WebUI 0.14.3 answers every web origin by default and does not check the Host header, so
  without a login any web page open in your browser could use it, including its admin features, which run Python on this
  computer. The launchpad therefore keeps its login on, turns sign-up off, makes one account at install (its password is
  in `.external-apps/open-webui/admin`, copied by **Copy password** on its card, which needs the page token), and allows
  only its own address as a web origin. A program running as you can read that password, as it can the Guard's key.
- **Its key is a label.** The launchpad gives the app a key of its own (`.external-apps/open-webui/key`), so the Guard log
  and the Guard page name its requests `open-webui` instead of `other`. The key is not a secret: a program running as you can
  read it. Any other key is still accepted at the guarded address, as before.
- **Its network use is stated, not blocked.** Unlike an engine, an app is not stopped from connecting out. Open WebUI may
  contact `huggingface.co` on every start (its document-search model) and the services you turn on in its settings. What its
  page loads in your browser is not checked. The list is in the
  [recipe's README](../../launchpad/external-apps/open-webui/README.md#what-it-may-still-connect-to).
- **The Guard does not watch the app's own connections.** It watches llama-server and the traffic through the guarded
  address. An outgoing-traffic monitor for apps is not built.

**MLflow** (the trace server, see [its section](external-apps.md#mlflow-a-trace-server-for-your-agents)) does not use the
model: it gets no guarded address, no key and no login, and the Guard does not watch it. The launchpad starts it on
`127.0.0.1:5055` only, with its telemetry off. **It has no login**, so every program running on this computer can read,
write and delete its traces. MLflow 3.19.0 itself refuses a request whose Host header is not a local or private address or a name
ending in `.svc.cluster.local`, and a change sent by a web page from another site (its `mlflow.server.security_utils`
module; both were tried against the running server); pages served from `localhost` or `127.0.0.1` on any port are let through. Other user accounts on this computer
can reach it too.

Such a local page can change MLflow's settings, including its Assistant panel (a settings change sent with the origin
`http://localhost:3000` was accepted), and ask the Assistant to work. The Assistant can run `claude` or `codex` if one
is on the PATH (MLflow starts them with their permission prompts off: `--permission-mode bypassPermissions`,
`--dangerously-bypass-approvals-and-sandbox`, in its `mlflow.assistant.providers` modules), call a model server set up in
it, and run commands through its own tool. MLflow 3.19.0 has no setting that turns the Assistant off or refuses local
pages (its `mlflow.environment_variables` and `mlflow.server.security_utils` modules were read). What the launchpad
closes: MLflow gets only an allow-list of your environment (PATH, language, temp folders, proxy and certificates), so no
key or token of yours reaches it or what it starts; its home is its data folder, so its Assistant settings stay in
`.external-apps/mlflow/data/` and a sign-in kept in your home folder is not in the home those programs get; the data
folder is readable by your user only on macOS and Linux (Windows not checked); and Stop ends every process it started.
What stays open: a local page can still drive it, and `claude` or `codex` on the PATH with a sign-in kept outside the
home folder (for example the macOS Keychain; not checked) would run with prompts off. Stop MLflow when you do not use
it. What it may still connect to is in [its README](../../launchpad/external-apps/mlflow/README.md#what-it-may-still-connect-to).

### Traces to MLflow

The Guard sends each exchange it checked to MLflow as a trace: it connects **out** to `127.0.0.1:5055` (the setting
`LP_TRACE_URL`; `off` turns it off). This is the only connection the Guard opens besides the one to llama-server.

- **A switch on the Guard page.** The card **Traces to MLflow**, next to **When the guard finds something**, has **On**
  and **Off** buttons. Traces are **On** by default. The choice applies at once, is remembered across restarts, and is
  used by `serve` too. `LP_TRACE_URL=off` (or an address that is refused) still wins: the card then says why and its
  buttons are disabled, because the switch cannot turn traces on against that setting.
- **This computer only.** `LP_TRACE_URL` must be `http://127.0.0.1:PORT` or `http://localhost:PORT`; any other value
  is refused with a message and nothing is sent. The Guard connects to `127.0.0.1` in both cases.
- **A check against a wrong port, not proof that it is MLflow.** Before the first trace, and again after any failure,
  the program on that port must answer `/health` with `OK`, `/version` with a version number, and the experiment
  lookup in MLflow's JSON shape. A program that answers differently gets no trace. A program that imitates those
  answers does: on a computer other people or programs share, whatever listens on that port while MLflow does not
  receives the traces. To rule that out, set `LP_TRACE_URL=off`, or at least leave `LP_TRACE_CONTENT` unset so the
  traces hold no text.
- **What a trace holds** without `LP_TRACE_CONTENT`: the model name, token counts, time, status, client, how many
  findings, whether it was blocked, whether the Guard checked only the start of the reply, and the names of the tools
  the model asked for. The start of the prompt and of the reply, and the tool arguments, are sent only with
  `LP_TRACE_CONTENT=1`. That setting is separate from `LP_GUARD_LOG_CONTENT`, which is about the Guard's own log only.
  The Guard sends no key of its own to the trace port. MLflow has no login: anything running on this computer can read
  what it stores.
- **It cannot slow or break a chat.** Traces are sent from a thread of their own after the reply has gone to the
  program; when MLflow does not answer, the reply and the log line are the same as without it.

## The Speech lab's whisper-server

whisper.cpp's `whisper-server` has no password and does not check the Host header. Every answer it sends allows every
web origin (`Access-Control-Allow-Origin: *`), and its `POST /load` takes a file path and stops the server when the
file is not a whisper model (its `examples/server/server.cpp`, read on 2026-12-18). On a port, any web page open in
your browser could stop it, use it, and find out whether a file exists on this computer.

- **macOS and Linux, whisper.cpp v1.9.6 or newer:** the setup page starts it on a Unix socket, in a new folder that only
  your user can open (`lp-whisper-…` in the temporary folder). No web page can reach a Unix socket, and the folder is
  removed when the program stops. The setup page asks the program's own `--help` whether it can do this.
- **Windows, or an older build:** whisper.cpp offers no Unix socket there, so it listens on `127.0.0.1`, at port 8093
  or the next free one. The Speech lab's log says so when it starts. Stop it when you do not use it, or update
  whisper.cpp on macOS or Linux.

A program running as you can reach the socket too, as it can every other part of the launchpad.

## The setup page's token

For repeat launches, the launcher keeps a lock and a temporary record in `.local-ai-launchpad-instances`
in your home folder. Keep this folder private. The record holds the port and a random key for this run.
Before reopening the page, the launcher checks a fresh challenge at `GET /api/instance` on loopback.
The key stays on the computer. If verification fails, the second launcher stops and asks you to retry.
The same key makes the one-time codes of the links.

Every request of the setup page to `/api/` needs the page's token: to read something (the state, the Guard's events,
the log export) and to change something (start or stop a chat, download or delete a model, install llama.cpp, switch
the Guard between log and block). Only two addresses answer without it: `GET /api/instance` (the check above) and
`GET /api/session` (it gives the token for a one-time code). The page files are open; they hold none of your data.

**How your browser gets the token.**

- The terminal prints a link with a one-time code. The link works once.
- The launcher does not put the code on the browser's command line, because other accounts can read command lines. It
  writes a file named `launchpad-open-*.html` in your home folder and starts the browser with that file. The file has
  its own one-time code. It is deleted after use, or when Launchpad stops. On macOS and Linux only you can read it
  (file mode 0600). On Windows the permissions of your home folder protect it, not a file mode.
- The browser keeps the token. Reload and new tabs work in the same browser until Launchpad stops.
- For another browser, start Launchpad again: it prints a new link. A page that is not signed in says so.

**What the token stops.** It stops other web pages in your browser from using the setup page. **Other user accounts** on the
same computer cannot read it or drive it by connecting to its port, although they can reach the port (`127.0.0.1` is
shared by all of them).

**What stays open on a shared computer.** When Launchpad is stopped, or uses another port, another account can put its
own page on the port (normally 8765). If your browser opens that address then (an old tab, a bookmark), that page can
leave a service worker, a cached page or an open tab in your browser. It can then take the token when you use Launchpad
on the same port later. This is not fixed. Open Launchpad only with its launcher or the printed link. Do not open the
address while Launchpad is stopped. Close old tabs.

**What it does not stop.** It is not a barrier against a program running as you. Such a program can read the browser
file, the browser's storage or the record above. Then it can do everything the page can, including switching the Guard
to log and copying an external app's password. Someone who can read your terminal output can use a link that is not
used yet.

**The guarded address is different.** It asks for no key, so other accounts can use a running model through it. The
Guard checks and logs those requests. Stop the model when you do not use it.

## What it checks

The Guard forwards the browser's compression preferences on GET requests for pages and assets.
It requests uncompressed POST replies so it can inspect model output, including streamed tool calls.

| Where | What the guard does | Alerts when |
| --- | --- | --- |
| How llama-server is started | Always passes `--host 127.0.0.1`. Refuses `EXTRA_ARGS` that would undo that, or make llama-server download a model by itself (`-hf…`, `--hf-…`, `--model-url`, `--docker-repo`). Same rule in the setup page and in `serve` (`launchpad/utils/serve.py`). | Before anything starts: the chat does not start, and the reason is shown. |
| llama-server's network connections, and those of the speech programs (whisper.cpp's `whisper-server` and the transcribe engine) while the setup page runs them | Every 3 seconds (every 5 for `whisper-server`), lists the sockets of that one process with your computer's own tools: `lsof` (macOS, Linux), `ss` (Linux), `netstat` (Windows). A speech program is named in what it reports ("whisper-server", "transcribe engine"); only its network is watched, not the audio or the text. | A connection leaves this computer, or a socket listens where other computers can reach it. |
| The model file | Reads the chat template stored inside it (`tokenizer.chat_template…`), which llama-server puts around every conversation. A template given with `--chat-template` or `--chat-template-file` (for example in `EXTRA_ARGS`) replaces the one in the file: the Guard reads that text (a file up to 2 MB) and warns when it cannot. Not checked: llama-server's built-in template (used when the file stores none) and the files served by All my models. | Hidden instructions ("ignore previous instructions" and similar wordings, "secretly"…), a condition on the words of a message that adds a system turn, an install or download command, a web address, or invisible characters (zero-width, text-direction or Unicode tag characters). |
| Agent replies and tool calls | Gives agents a **guarded address** (the chat's port + 1, e.g. `http://127.0.0.1:8081/v1`) that passes everything to llama-server unchanged, streamed replies included, and checks each finished reply against the rules in [`launchpad/utils/guard_rules.json`](../../launchpad/utils/guard_rules.json). It reads tool calls in the OpenAI chat form (`tool_calls`), the older OpenAI `function_call`, Anthropic Messages (`/v1/messages`, `tool_use`) and OpenAI Responses (`/v1/responses`), as a whole reply or as a stream. With `LP_GUARD_MODE=block` it also stops the worst tool calls (see [Block mode](#block-mode-stop-a-dangerous-tool-call)). | A tool call (or, one level lower, a reply) downloads and runs a script, touches SSH keys or saved passwords, changes startup files, decodes and runs hidden text, deletes a home folder or disk, opens a remote shell, uploads data, turns off security tools, asks for administrator rights. |

If a check cannot run, for example because `lsof` is not installed, the page shows a **warning** that names every
place it looked. It never treats "could not check" as "nothing found": a tool that reports no socket at all for
llama-server (which always has its own listening one) counts as a failed check, and the next tool is tried. A reply
longer than the guard keeps (8 MB) still reaches the program whole, with a warning that only its start was checked.
The rules read the first 2,000,000 characters of each tool call; a longer tool call gets a warning that it is too long
to check (block mode stops it). Model and tool names and request paths are cut short before they are logged.
The guarded address refuses web pages from other sites (`Origin`, `Sec-Fetch-Site`); programs such as OpenCode send
neither header and are not affected. One request from another port of this computer is let through: opening a page
there (a `GET` a browser sends as `Sec-Fetch-Mode: navigate`, `Sec-Fetch-Dest: document`), which is what the setup
page's **Open the chat**, **Translate** and **Tasks** links send (Chromium marks them `same-site`: same computer, other
port). A request a page makes from there, or a form it posts, is still refused.

The guarded address also serves this project's Translation and Tasks pages itself, at `/translation/` and `/tasks/`, from
`launchpad/ui/`. They are sent with a policy that runs only their own scripts and lets them talk only to that address,
so everything they send to the model passes the Guard. Every other path goes to `llama-server` unchanged.

The rules file is plain JSON, so you can read it. Each rule lists examples it must catch and near-misses it must not,
and the tests check both.

## Use OpenCode through the guard

1. Start a chat on the setup page with a coding model.
2. Open **Use it from other programs** and copy **OpenCode (coding agent): opencode.json**. While the guard runs, the
   address in it is the guarded one.
3. Save it as `opencode.json` in your project's folder, then start OpenCode there.

The generated settings:

| Setting | Value | Why |
| --- | --- | --- |
| `provider.launchpad.options.baseURL` | the guarded address | every reply and tool call is checked and shown on the Guard page |
| `permission.edit`, `bash`, `webfetch` | `ask` | OpenCode asks you before it changes a file, runs a command or fetches a page |
| `permission.external_directory` | `deny` | nothing outside the project folder |
| `permission.websearch` | `deny` | a local model has no need to search the web |
| `permission.doom_loop` | `ask` | stop a model that repeats the same action |
| `share` | `disabled` | OpenCode does not upload conversations to share them |
| `autoupdate` | `notify` | OpenCode tells you about updates instead of installing them by itself |

These keys and values come from the configuration types published with OpenCode's SDK (`@opencode-ai/sdk` 1.19.6). The
file name `opencode.json` comes from OpenCode's documentation, which could not be fetched when this was written. If
OpenCode does not pick the file up, check its documentation.

**Keep the `ask` prompts on.** By default the guard reports what it sees; it does not edit or block replies. OpenCode's
prompt is what stops a command before it runs. An alert on the Guard page tells you which prompt to answer **no**. The
optional [block mode](#block-mode-stop-a-dangerous-tool-call) adds a second stop, but it is not a replacement for the
prompts.

## Block mode: stop a dangerous tool call

By default the guard is a **log**: the reply reaches the program first, and the guard checks it afterwards. Set
`LP_GUARD_MODE=block` before you start the setup page to make it stop the worst tool calls instead:

```
LP_GUARD_MODE=block ./launchpad.sh
```

On Windows, run `$env:LP_GUARD_MODE = "block"` in the same PowerShell window first. Any other value, including an
empty one, means `log`. The Guard page shows the mode in its top box.

You can also switch on the Guard page itself, under **When the guard finds something**: **Log only** or **Block**. It
applies to the next request, and the choice is remembered: after a restart the page's last choice wins over
`LP_GUARD_MODE`. `serve` and the setup page print the mode in use and where it came from in their terminal, and say so when
`LP_GUARD_MODE` has a value they do not know. With `LP_GUARD=0`, `serve` starts llama-server without the guard and
prints no mode line. When the guard blocks a tool call, `serve` also prints `Guard alert: The guard blocked a tool call:
<rule description> (rule <id>). It was not run.`

What block mode does, for chats that go through the guarded address:

- **A reply without tool calls is passed on as before**, and a streamed one stays live: you see the words as they come.
- **A reply with tool calls is held until it is whole**, up to the size the guard keeps (8 MB). A streamed reply is
  passed on live until its first tool call appears; from there the guard holds the rest and judges it as one piece.
- **All these reply formats are read:** OpenAI chat `tool_calls`, the older OpenAI `function_call`, Anthropic Messages
  (`tool_use`, streamed as `input_json_delta`) and OpenAI Responses (`function_call`, streamed as
  `function_call_arguments`), as one JSON reply or as a stream.
- **A tool call the guard cannot read is blocked.** If a reply or a streamed event has one of those tool-call words but
  is not valid JSON, the guard holds it and refuses it, as a call it cannot show to be safe. Plain text that only
  mentions such a word is passed on. In log mode the reply is passed on and the Guard page shows a warning. The cut end
  of a reply that stopped half-way (you pressed Stop) gives no warning.
- **If a tool call breaks a rule of the highest severity** (`alert` in
  [`launchpad/utils/guard_rules.json`](../../launchpad/utils/guard_rules.json)), the tool call is **not passed on**. The program gets an
  ordinary assistant message in its place, in the form it asked for (one JSON reply, or a stream), saying that the guard
  blocked a tool call and which rule stopped it. The Guard page records a **Blocked** event, and so does the log.
- **A tool call that only matches a `warn` rule is passed on** and reported, as in log mode. So is anything a model
  only *says* in its text: the guard judges what the model asks the program to do.
- **A tool call written as plain text is not blocked.** Some agents read commands out of the model's ordinary reply
  text (Cline-style `<execute_command>` tags, or a call the server could not parse and left in the text) instead of
  the structured tool-call fields above. For those agents block mode only reports such a command (one level lower, as
  a warning); it does not stop it.
- **A reply that is too long to check whole is refused**, not passed on unchecked, when it is not streamed or when a
  streamed one holds a tool call. The Guard page says so.

Block mode is a second line, not a wall. It acts only on the rules' patterns (see [Rules are hints](#rules-are-hints-not-a-barrier)),
and only on traffic through the guarded address.

### Planned, not built: ask before running

A third mode, `LP_GUARD_MODE=ask`, which would hold a risky tool call until you answer on the Guard page, is not built:
today `ask` is treated as `log`. Until then, the `ask` prompts in OpenCode are the way to be asked before a command runs.

## Rules are hints, not a barrier

The rules in `launchpad/utils/guard_rules.json` are patterns that match text. A model, or text it was told to copy, can write the
same action in a way no pattern expects: split across several tool calls, built from variables, encoded, or padded with
more than a rule's search distance. The guard narrows what slips by and makes it visible; it cannot promise that
nothing does.

Two limits are on purpose, so a huge reply cannot freeze the guard:

- A rule looks at most 200 characters past its first word (`curl … | bash` is found; the same command with 300
  characters of options in between may not be).
- Text longer than 4000 characters is read in overlapping pieces of 4000, so a command that crosses the cut is still
  found. A reply of 2 MB made of the word `curl` is checked in about a second and a half on a typical computer
  (`launchpad/tests/test_guard.py` checks that it does not run away).

Treat a finding as a reason to look, and a clean page as "no known pattern seen".

## Check it yourself

You do not have to trust the Guard page. While a model runs, **Check it yourself** shows commands that use your
computer's own tools, filled in with llama-server's process number:

| System | Command |
| --- | --- |
| Linux | `ss -tunap \| grep "pid=PID,"` or `lsof -nP -a -p PID -i` |
| macOS | `lsof -nP -a -p PID -i`, or `nettop -p PID` for live traffic |
| Windows (PowerShell) | `Get-NetTCPConnection -OwningProcess PID` and `Get-NetUDPEndpoint -OwningProcess PID` |

A firewall that asks per program gives a second, independent view: OpenSnitch on Linux, LuLu or Little Snitch on macOS,
and the outbound rules of Windows Defender Firewall. This project does not install them.

### What a download's checksum proves

A model from the built-in list keeps its catalog pin even when found through search or Discover. Before reusing
an existing copy for a catalog install, the launcher checks its size and SHA-256. It remembers the digest in memory
while the file identity, size and timestamps stay the same. A conflicting local file is preserved.
The model is fetched from a fixed Hugging Face commit and kept only when its SHA-256 matches the
hash written in this app's catalog (`launchpad/utils/models.catalog`). If the repository owner replaces the file later,
the download is refused: the hash does not move with the file. Any other model found through search or Discover is downloaded only
when Hugging Face publishes a SHA-256 for every file of it, and the file is kept only when its SHA-256 matches that
hash. A `llama.cpp` release from GitHub is checked against the digest GitHub lists for it, and is refused when GitHub
lists none. If the optional launchpad/utils/llama_pin.json exists, the check uses the value in that file instead, so
a release that changed on GitHub is caught. Without that file, the
checksum comes from the same place as the file. It shows the bytes on your disk are the bytes that source publishes:
nothing was cut short, damaged or changed on the way. It does not show the source itself is trustworthy: if a Hugging
Face account or a GitHub release were taken over, the file and its checksum would change together and still match.

## Which hosts the launchpad contacts

The launchpad's own code connects only to Hugging Face (`huggingface.co`: model lists, file headers and downloads),
GitHub (`github.com`, `api.github.com`: llama.cpp releases), `127.0.0.1` and `localhost` (this computer: the setup page, the guard, llama-server and, for [traces](#traces-to-mlflow), MLflow) and,
for the barometer's popularity list, `ollama.com`. That last one is a single read of its library page per barometer
refresh; nothing is downloaded from it, and `LP_BAROMETER_OLLAMA=0` turns the read off. All of it is over HTTPS: a
redirect to plain HTTP is refused, and a llama.cpp download may follow redirects only to GitHub's own storage hosts.

`launchpad/tests/test_source_audit.py` checks this on every test run. It reads the source and fails if the code names any other
host, runs a program that is not on its list, or writes outside its folders. Anyone can run it:
`python launchpad/tests/run.py -k test_source_audit`. This is about the launchpad's own code: what llama-server and your agents
connect to is what the rest of this page watches.

## The log

Every event is appended to `logs/.launchpad-guard.log` by default (set `LP_GUARD_LOG` to put it elsewhere). Each
line is signed: it carries an HMAC-SHA256 over the line and the signature of the line before it. The key is 32 random
bytes in a file of its own beside the log (`.launchpad-guard.log.key`, owner-only on macOS and Linux, never written into
the log). A second small file (`.launchpad-guard.log.tip`) keeps the number of lines and the last signature, signed
with the same key. The Guard page checks all of it on every update, and `serve` checks the log when a guarded run starts
and prints one line (`Guard log: ok, ...` or `Guard log: PROBLEM: ...` with the line). In plain words:

- **What it catches:** accidental damage (a line cut short by a crash or a full disk), a line that was edited, added or
  removed, a forged line (for example one that claims to be from `guard_run`), and lines cut off the end of the log.
  The page says which line, or that the end was cut. A deleted or emptied log is shown too, while the `.tip` file is
  there. If the last line cannot be read, the guard goes on writing on a fresh line, and the page keeps reporting the log
  as broken at the damaged one. A cut stays shown: a later write does not hide it.
- **What it does not catch:** a program running as you can read the key file, so it can write a log that passes, or
  delete the log, the key and the `.tip` file together and start over. This stops edits by anything that can write the
  log but cannot read the key file, and it makes silent cutting visible. It is not proof against you or your own
  account. If you need proof, keep a copy of the log somewhere else.
- **Older logs.** A log written before the key existed has no signatures. It is still read, and the page and `serve`
  say it is older and not verified, not that it was changed. New lines are signed from the first write. If the key file
  is gone but the log has signed lines, the page says "cannot verify: key missing". A `serve` run with `LP_GUARD=0`
  adds a warning to the log (`guard turned off for this run (LP_GUARD=0)`), so the gap is visible.

**Size.** A log past 16 MB is renamed `.launchpad-guard.log.1` (older ones `.2` and `.3`; the fourth is deleted, so at
most 64 MB is kept), and a new file starts with a `rotate` entry carrying the last hash on. The chain runs across the
files, and **Export the log** gives all of them as one chain, oldest first. Lines in a deleted file can no longer be
shown; the page says so and does not call it tampering. A rotation another program blocks (on Windows, a file another
process has open) is retried on the next write; the line is still written and the page says the log is over its limit.

**Alerts kept apart.** A flood of requests could push old files out, so every warning and alert is also copied to
`.launchpad-guard.log.alerts` (owner-only, up to 4 MB, then renamed `.alerts.1`). Request lines never go there. It is a
copy to read, not a signed record. A log with no signed line while its key file exists is reported as replaced, not as
an older log.

Two setup pages running at once share the default log through an OS lock (`flock` on macOS and Linux,
`msvcrt.locking` on Windows), so they keep one chain. The lock only coordinates the guard's own writers: it does not stop
another program from changing the file.

The log holds what the guard flagged (the rule, the matched text and a little around it), when models started and
stopped, and one metadata line per POST that llama-server answers (see [Models started from the terminal](#models-started-from-the-terminal)).
It does not keep your prompts or whole replies, unless you set `LP_GUARD_LOG_CONTENT=1`, which keeps the first 2000
characters of each in those request lines. Every line also carries the process id of the program that wrote it
(`writer_pid`).

## What the guard cannot do

- **It cannot see inside the model.** Behaviour hidden in the weights only shows when the model acts on it.
- **It matches known patterns.** A new trick, or a harmful command written in a way no rule expects, can get past it.
- **Compare and the speed test run without it.** Compare models (on My models) and the speed test (`llama-bench`)
  start the model themselves, with no guarded address and no network watch. They send only the prompts the page gives
  them and run no tools, but nothing checks or logs what they do.
- **It checks only traffic that goes through the guarded address.** A program that talks to llama-server's own port
  directly is not checked, but when the launcher started it (the setup page's chat or `serve`), that port needs the
  key the launcher made for the guard, so such a program gets 401 instead of an unchecked answer. That holds only when your
  `llama-server` lists `--api-key` in its `--help`; without it there is no key. And a program running as you can read
  the key file and skip the guard (see "Where the key is kept").
- **It can miss a short connection, a child process and some sockets.** The network check is a snapshot of llama-server's
  own process every 3 seconds: a connection that opens and closes between two checks is not seen, a program that
  llama-server starts is not covered, and Unix-domain sockets are not listed (`lsof -i`, `ss -tunap` and `netstat` list
  network sockets).
- **It reads the model file late, and only its chat template.** llama-server (native code) has already read the whole
  file when the guard looks at the template, and nothing checks the weights. The template check is a set of patterns,
  not a parser. It reads the template as written and again with look-alike letters, invisible characters and extra
  blanks removed and with simple Jinja tricks undone (joined strings, comments, `replace`). It does not run Jinja, so
  text built with other filters, base64 or loops can get past it. A template over 2 MB is only read in part, and the
  Guard says so. llama-server's built-in template is not read at all.
- **It watches llama-server, not OpenCode.** OpenCode may contact its own servers (updates, its model list); that is
  OpenCode, not the model.
- **It watches what the launcher started:** the chat from the setup page and models started with `serve` (which needs
  Python 3.14, and `LP_GUARD=0` turns it off). A model comparison (My models) and a llama-server you start yourself, without
  the launcher, are not watched.
- **Opening llama-server to your network on purpose** (`LP_ALLOW_LAN=1` with `EXTRA_ARGS="--host 0.0.0.0"`) is
  allowed. A model started with `serve` then runs without the guard (it says so); one started from the setup page is
  still watched, and the guard raises an alert for that listening socket.

Nothing here contains llama-server: there is no sandbox, firewall rule or network namespace, so an alert reports a
connection and does not stop it. Running llama-server in a container or a sandbox, so that even a bug in it cannot reach
your files, is not part of the launchpad yet. To test a model you do not trust, use an isolated or offline machine (or a
virtual machine) and keep an outbound firewall as a second, independent view (see "Check it yourself"). The launchpad
neither does that nor checks it.
