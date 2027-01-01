# Watch what the local AI does: the Guard

A model that you download is a file of numbers. It cannot open a connection, read a file or run a command by itself. It
turns text into more text. Two programs around it can act:

- **llama-server**, the program that runs the model. It is native code, and it reads the model file.
- **An agent such as OpenCode**. It reads files, edits code and runs commands *because the model asked it to*.

Nobody can see hidden behaviour in the numbers, so Launchpad does not judge them. The Guard watches the places where a
model can do something. It shows them on one page and keeps a log. By default it reports and does not block. It is not a
sandbox: read [what it cannot do](#what-the-guard-cannot-do).

## Open the Guard page

Start the setup page ([Getting started](../getting-started.md)), then press **Guard** in the top bar. The terminal also
prints the address:

```
  local-ai-launchpad setup page: http://127.0.0.1:8765/?code=CODE
  The link works once, on this computer. Press Ctrl+C to stop.

  Guard (what the local AI does): http://127.0.0.1:8765/guard
```

`CODE` is a long one-time code. The Guard address has no code: it works in a browser that is already signed in (see
[The setup page's token](#the-setup-pages-token)). The Guard starts to watch when you start a chat.

**The verdict** is at the top of the page, which updates every 2 seconds while its tab is visible:

| Verdict | Meaning |
| --- | --- |
| **All clear** | A model runs, and the Guard found nothing |
| **Take a look** | There are warnings |
| **Stop** | There is an alert, or a connection beyond this computer |
| **Idle** | No model runs |

Every page of the setup server also shows the verdict at the top right, and checks it every 5 seconds. Translation, Tasks
and Decisions do not show it. Press it to open the Guard page.
It also says **Guard: checking** before the first answer, and **Guard: no answer** when the setup page does not answer.
These two are never green.

**Who is using the model** counts the requests of each program through the guarded address. The Guard knows a program by
its key, or by the User-Agent of OpenCode and AnythingLLM. **Export the log** saves the signed log as text.

**This computer now** shows the memory, the processor, the graphics card and the speed of the last reply, every 5 seconds.
It reads only NVIDIA cards, and only when `nvidia-smi` is on your PATH. A figure that it cannot read
says so, with the reason. On macOS, the memory in use is the total without the free and inactive pages. Nothing leaves
this computer.

## Models started from the terminal

`launchpad serve` starts the Guard first. The Guard starts `llama-server` on a private port with a new key, and answers on
the `PORT` that you asked for (`8080` by default). If `PORT` is taken, the run stops and says what holds it. The Guard
makes the same network check (every 3 seconds) and chat-template check as on the setup page.

**What is checked and logged**

- The Guard checks every POST that llama-server answers, whatever its path, and writes one line for it in the log.
- A GET (for example `/health`, or the page at `/`) is passed on and not checked; it is logged, with a limit per path
  (see [GET requests in the log](#get-requests-in-the-log)). A GET the guard refused is logged too.
- A POST the guard refused, or one that `llama-server` did not answer, gets an error and is not logged. The Guard refuses
  a Host or Origin that it does not answer, and a body over its size limit.

**What the terminal prints**

- `Guard alert: ...` or `Guard warning: ...`, one line each, the first time it is seen. A later event with the same text
  is only in the log and on the Guard page.
- A chat template problem is printed after the start-up lines (`Guard on:`, `Guard mode:` and the line with the private
  port).
- The line names only the rule. It never shows the key, the prompt, the reply, or the tool's name or arguments.
- A printed line stops nothing. Only [block mode](#block-mode-stop-a-dangerous-tool-call) stops a tool call.

**To stop both programs,** press Ctrl+C, or close the terminal on macOS and Linux. On Windows, closing the window can
leave `llama-server` running, so press Ctrl+C or Ctrl+Break.

**Where the key is kept.** Launchpad writes the key to a new private file and gives `llama-server` only the path, when
your `llama-server` lists `--api-key-file` in its `--help`. Without that flag, other users of this computer could read the
key in the process list and skip the guard.

- **After the start,** Launchpad removes the file. It also removes it when the start fails.
- **On Linux,** the file has no name on the disk, and it closes even if the launcher dies.
- **On Windows and macOS,** the file is in a private temporary folder. A forced exit during startup can leave it behind.
- **A build that lists only `--api-key`** gets the key on its command line, where other local users can see it. Update
  `llama-server` to close this gap.
- **A build that lists neither flag** gets no key. Any program on this computer can then use the private port without the
  Guard. `serve` says so when it starts.

The setup page's chat works the same way.

**What a program running as you can do.** A program running as you can read the key file during startup, and its path is
in `llama-server`'s command line. With the key, it can use the private port and skip the guard: those requests are not
checked or logged. The Guard detects, it does not contain. You can run an agent as another user without administrator
rights, in a container or in a virtual machine, so that it cannot see your files. That is your own set-up: Launchpad does
not do it and does not check it.

- Such a program can also stop the Guard, or write a false log that passes the check (see [The log](#the-log)).
- The key keeps other users and ordinary programs out of the private port only. The guarded address asks for no key, so
  other accounts can use a running model through it. The Guard checks and logs that.

**What a log line holds**

- The fields: `gen_ai.operation.name` (`chat`, `text_completion`, `embeddings`, or `decision` for `/v1/systemone`),
  `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`,
  `http.response.status_code` and `duration_ms`. It also holds the client, the number of findings, and whether the Guard
  blocked it.
- Token counts are there only when the reply has them. The Guard never guesses.
- **No prompt or reply text is kept,** unless you set `LP_GUARD_LOG_CONTENT=1`. Then the line holds the first 2000
  characters of each, as `prompt_text` and `reply_text`.
- The names come from the OpenTelemetry GenAI conventions. Their status is "Development", so they can change.

### GET requests in the log

The Guard counts every GET at a guarded address: passed on, refused (403) or not answered (502).

- The first GET of a path and status is written at once. After that, there is at most one line for that pair every 10
  minutes. The rest is written when the guarded address closes, and is lost if the program is killed.
- A line has `kind` `get`, `path`, `http.response.status_code` (when something was sent back), `count` and `client` (the
  latest one). The path has no query, because a query can hold secrets.
- Only 64 pairs are counted on their own. All others share the path `other paths`, so a program cannot fill the log.
- These lines are only in the log and its export. They are not on the Guard page and not in the traces.

The Guard page shows the last request lines of terminal runs in **Started elsewhere: from the terminal**, with their
alerts. It never shows kept prompt or reply text. The page's verdict, connection list and **Stop** button are only about the
chat that the setup page started.

Limits:

- `serve` needs **Python 3.14 or newer**, even with `LP_GUARD=0`, because Python also checks your `EXTRA_ARGS`.
- **`LP_GUARD=0`** turns the Guard off. `serve` says so and adds a warning to the log. Requests, replies and connections
  are then not checked.
- **`LP_ALLOW_LAN=1` with a network `--host`** also runs without the Guard and without a key. `serve` prints "The guard is
  OFF: LP_ALLOW_LAN serves the model to your network directly."
- A program that uses the private port without the key gets **401**. Use `PORT`.
- `llama-server`'s own web page is at `PORT` too, so its chats are checked. The page itself is not scanned.
- `serve` reads the block mode when it starts.

## External apps

Launchpad can install and start two apps ([how](external-apps.md)). An app is not like an engine: **the Guard does not
watch or block its own connections.** It watches llama-server and the traffic through the guarded address.

**Open WebUI** uses the model through the guarded address. It listens on `127.0.0.1:3000` only.

- **Its login stays on.** Open WebUI 0.14.3 answers every web origin by default. Without a login, any web page open in your
  browser could use it, also its admin features, which run Python on this computer. Launchpad turns sign-up off, makes one
  account at the install, and allows only the app's own address as a web origin.
- **The password** is in `.external-apps/open-webui/admin`. A program running as you can read it.
- **Its key is a label.** The Guard uses it to name the requests `open-webui`. It is not a secret. The guarded address
  accepts any other key too.
- **What it contacts:** `huggingface.co` at every start, and the services that you turn on in its settings. What its page
  loads in your browser is not checked
  ([list](../../launchpad/external-apps/open-webui/README.md#what-it-may-still-connect-to)).

**MLflow** is the trace server. It does not use the model. It listens on `127.0.0.1:5055` only, with its telemetry off.

- **It has no login.** Every program and every user account on this computer can read, write and delete its traces.
- **It refuses** a request that does not name a local or private address, and a change that a web page from another site
  sends.
- **It accepts** a page from `localhost` or `127.0.0.1` on any port. Such a page can change its settings and use its
  Assistant panel. The Assistant can run commands and call a model server set up in it. It can also run `claude` or `codex` from
  your PATH, with their permission prompts off. MLflow 3.19.0 has no setting that turns this off.
- **What Launchpad closes:** MLflow gets only the basics of your environment, so no key or token of yours reaches it. Its
  home is its own data folder, so a sign-in in your home folder is not in the home that those programs get. On macOS and
  Linux only your user can read that folder (Windows not checked). **Stop** ends every process that it started.
- **What stays open:** a local page can still use it. A `claude` or `codex` with a sign-in outside your home folder, for
  example in the macOS Keychain (not checked), would run with its prompts off.

Stop MLflow when you do not use it. The evidence for each point, and what it may still connect to, is in
[its README](../../launchpad/external-apps/mlflow/README.md#what-it-may-still-connect-to).

### Traces to MLflow

The Guard sends each exchange that it checked to MLflow as a trace, at `127.0.0.1:5055`. This and the connection to
llama-server are the only connections that the Guard opens.

- **The switch.** **Traces to MLflow** on the Guard page has **On** and **Off**. Traces are **On** by default. Your choice
  applies at once, stays after a restart, and is used by `serve` too. `LP_TRACE_URL=off` wins over the switch.
- **This computer only.** `LP_TRACE_URL` must be `http://127.0.0.1:PORT` or `http://localhost:PORT`. The Guard refuses any
  other value and sends nothing.
- **What a trace holds:** the model name, token counts, time, status, client, number of findings, whether it was blocked,
  whether only the start of the reply was checked, and the names of the tools that the model asked for.
- **Text only with `LP_TRACE_CONTENT=1`:** the start of the prompt and of the reply, and the tool arguments. This setting is
  separate from `LP_GUARD_LOG_CONTENT`, which is only about the log.
- **A check, not proof.** Before the first trace, and after any failure, the program on that port must answer `/health`,
  `/version` and an experiment lookup as MLflow does. A program that imitates these answers gets the traces. If you share
  this computer, set `LP_TRACE_URL=off`, or leave `LP_TRACE_CONTENT` unset so that the traces hold no text.
- **It cannot slow or break a chat.** The Guard sends a trace after the reply has gone to the program.

## The Speech lab's whisper-server

whisper.cpp's `whisper-server` has no password and accepts every web origin. On a port, any web page open in your browser
could use it, stop it, and find out whether a file exists on this computer. This was read in its
`examples/server/server.cpp` on 2026-12-18.

- **macOS and Linux, whisper.cpp v1.9.6 or newer:** Launchpad starts it on a Unix socket in a private folder. No web page
  can reach a Unix socket.
- **Windows, or an older build:** it listens on `127.0.0.1`, at port 8093 or the next free one. The Speech lab's log says
  so. Stop it when you do not use it. On macOS or Linux, update whisper.cpp.

A program running as you can reach the socket too.

## The setup page's token

Every request of the setup page to `/api/` needs the page's token. This is true for reading (the state, the Guard's
events, the log export) and for changes (start or stop a chat, download or delete a model, install llama.cpp, switch
the Guard between log and block). Only two addresses answer without it: `GET /api/instance` (is this page already
running?) and `GET /api/session` (it gives the token for a one-time code). The page files are open. They hold none of
your data.

**How your browser gets the token.**

- The terminal prints a link with a one-time code. The link works once.
- The launcher does not put the code on the browser's command line, because other accounts can read command lines. It
  writes a file named `launchpad-open-*.html` in your home folder and starts the browser with that file. The file has
  its own one-time code. It is deleted after use, or when Launchpad stops. On macOS and Linux only you can read it
  (file mode 0600). On Windows the permissions of your home folder protect it, not a file mode.
- The browser keeps the token. Reload and new tabs work in the same browser until Launchpad stops.
- For another browser, start Launchpad again: it prints a new link. A page that is not signed in says so.

**When you start Launchpad again.** The launcher keeps a temporary record in `.local-ai-launchpad-instances` in your home
folder: the port and a random key for this run. Keep this folder private. With the key, the launcher checks that the
running page is its own. If the check fails, it stops and asks you to try again.

**What the token stops.** It stops other web pages in your browser from using the setup page. **Other user accounts** on the
same computer can reach the port, but they cannot read or use the page by connecting to its port.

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

| Where | What the Guard does | Alerts when |
| --- | --- | --- |
| How llama-server is started | Always passes `--host 127.0.0.1`. Refuses `EXTRA_ARGS` that undo this, or that make llama-server download a model (`-hf…`, `--hf-…`, `--model-url`, `--docker-repo`). | The chat does not start, and the page or the terminal gives the reason. |
| Network connections of llama-server and of the speech programs (`whisper-server` and the transcribe engine, from the setup page) | Lists the connections of that one process every 3 seconds (every 5 for `whisper-server`), with your computer's own tools: `lsof` (macOS, Linux), `ss` (Linux), `netstat` (Windows). It does not check the audio or the text of the speech programs. | A connection leaves this computer, or other computers can reach the program. |
| The model file | Reads the chat template in the file, which llama-server puts around every conversation. With `--chat-template` or `--chat-template-file`, it reads that text (up to 2 MB) and warns when it cannot. Not checked: llama-server's built-in template, and the files of **Serve all my models**. | Hidden instructions ("ignore previous instructions", "secretly"…), a condition on the words of a message that adds a system turn, an install or download command, a web address, or invisible characters. |
| Agent replies and tool calls | Gives agents a **guarded address** (the chat's port + 1, e.g. `http://127.0.0.1:8081/v1`). It passes requests to llama-server and checks each finished reply against the rules in [`launchpad/utils/guard_rules.json`](../../launchpad/utils/guard_rules.json). | A tool call breaks a rule (next table). The same thing in the text of a reply is one level lower. |

The rules for tool calls:

| Level | The tool call |
| --- | --- |
| Alert (block mode stops it) | downloads and runs a script; touches SSH keys, credentials or saved passwords; decodes and runs hidden text; deletes a home folder or a disk; opens a remote shell; turns off security protection |
| Warning (never blocked) | changes startup files; uploads data; asks for administrator rights or opens up file permissions |
| Information (never blocked) | names a web address outside this computer |

**When a check cannot run,** the page shows a warning that names every place it looked. "Could not check" never counts as
"nothing found".

**Sizes.** A reply over 8 MB reaches the program whole, with a warning that only its start was checked. The rules read the
first 2,000,000 characters of a tool call. A longer one gets a warning, and block mode stops it.

**Web pages.** The guarded address refuses requests from other sites. Programs such as OpenCode are not affected. One
exception: a page on another port of this computer may open a page there. The **Open the chat**, **Translate** and
**Tasks** links do this.

**Our own pages.** The guarded address also serves Translation, Tasks and, for a decision model, Decisions. They can talk
only to that address, so their requests go through the Guard. The Guard checks the model's replies and tool calls, not the
text that you send. It does not check the answers of a decision model yet.

The rules file is plain JSON. Each rule has examples that it must catch and examples that it must not. The tests check
both.

## Use OpenCode through the guard

1. Start a chat on the setup page with a coding model.
2. Open **Use it from other programs** and copy **OpenCode (coding agent): opencode.json**.
3. Save it as `opencode.json` in your project's folder, then start OpenCode there.

The generated settings:

| Setting | Value | Why |
| --- | --- | --- |
| `provider.launchpad.options.baseURL` | the guarded address | the Guard checks every reply and tool call |
| `permission.edit`, `bash`, `webfetch` | `ask` | OpenCode asks you before it changes a file, runs a command or fetches a page |
| `permission.external_directory` | `deny` | nothing outside the project folder |
| `permission.websearch` | `deny` | a local model has no need to search the web |
| `permission.doom_loop` | `ask` | stop a model that repeats the same action |
| `share` | `disabled` | OpenCode does not upload conversations to share them |
| `autoupdate` | `notify` | OpenCode tells you about updates and does not install them by itself |

The settings come from OpenCode's SDK (`@opencode-ai/sdk` 1.19.6). The file name was not checked against OpenCode's
documentation. If OpenCode does not find the file, look there.

**Keep the `ask` prompts on.** By default the Guard only reports. OpenCode's prompt is what stops a command before it
runs. An alert on the Guard page tells you which prompt to answer **no**. [Block mode](#block-mode-stop-a-dangerous-tool-call)
adds a second stop. It does not replace the prompts.

## Block mode: stop a dangerous tool call

By default the Guard is a **log**: the reply goes to the program first, and the Guard checks it afterwards. In block mode
it stops the worst tool calls. There are two ways to turn it on:

- **On the Guard page,** under **When the guard finds something**, choose **Block**. It applies to the next request.
  Launchpad remembers this choice, and it wins over `LP_GUARD_MODE`. **Log only** turns block mode off.
- **Before you start,** set `LP_GUARD_MODE=block`:

  ```
  LP_GUARD_MODE=block ./launchpad.sh
  ```

  On Windows, run `$env:LP_GUARD_MODE = "block"` in the same PowerShell window first. Any other value means `log`.

The Guard page shows the mode in its top box. `serve` and the setup page print the mode, and where it came from, in the
terminal.

What block mode does with a reply that goes through the guarded address:

| The reply | What happens |
| --- | --- |
| No tool call | Passed on as before. A streamed reply stays live. |
| A tool call | Held until it is whole, up to 8 MB. The text before it stays live. |
| A tool call that breaks an alert rule | **Not passed on.** The program gets a normal message that says which rule stopped it. The Guard page and the log record a **Blocked** event, and `serve` prints `Guard alert: The guard blocked a tool call: ...`. |
| A tool call that breaks only a warning rule | Passed on and reported. |
| A tool call that the Guard cannot read (not valid JSON) | Blocked. In log mode it is passed on with a warning. |
| A reply too long to check whole | Refused when it is not streamed, or when it holds a tool call. |
| A command in plain text | **Passed on.** It is only reported, one level lower. |

The last row matters for some agents. They read commands from the model's ordinary text, for example Cline-style
`<execute_command>` tags. **Block mode does not stop those.**

The Guard reads tool calls in these formats, whole or streamed: OpenAI chat (`tool_calls`), the older OpenAI
`function_call`, Anthropic Messages (`tool_use`) and OpenAI Responses (`function_call`).

Block mode is a second line, not a wall. It knows only the patterns of the rules (see
[Rules are hints](#rules-are-hints-not-a-barrier)), and sees only traffic through the guarded address.

### Planned, not built: ask before running

A third mode, `LP_GUARD_MODE=ask`, would hold a risky tool call until you answer. It is not built: today `ask` means `log`.
Until then, use the `ask` prompts in OpenCode.

## Rules are hints, not a barrier

The rules are patterns that match text. A model can write the same action in a way that no pattern expects: in several
tool calls, with variables, encoded, or with a lot of text between the words. The Guard makes many such actions visible.
It cannot promise to find them all.

Two limits are on purpose, so that a huge reply cannot freeze the Guard:

- A rule looks at most 200 characters past its first word. It finds `curl … | bash`, but may miss it with 300 characters
  of options in between.
- Text over 4000 characters is read in overlapping pieces, so a command that crosses a cut is still found.

Treat a finding as a reason to look. Treat a clean page as "no known pattern seen".

## Check it yourself

You do not have to trust the Guard page. While a model runs, **Check it yourself** shows commands for your computer's own
tools, with the process number of llama-server filled in:

| System | Command |
| --- | --- |
| Linux | `ss -tunap \| grep "pid=PID,"` or `lsof -nP -a -p PID -i` |
| macOS | `lsof -nP -a -p PID -i`, or `nettop -p PID` for live traffic |
| Windows (PowerShell) | `Get-NetTCPConnection -OwningProcess PID` and `Get-NetUDPEndpoint -OwningProcess PID` |

A firewall that asks for each program gives a second, independent view: OpenSnitch on Linux, LuLu or Little Snitch on
macOS, and the outbound rules of Windows Defender Firewall. Launchpad does not install them.

### What a download's checksum proves

Launchpad keeps a file only when its SHA-256 matches. Where that hash comes from decides what it proves:

| File | The hash comes from | If the file changes at its source |
| --- | --- | --- |
| A model from the built-in list | this app's catalog (`launchpad/utils/models.catalog`), for a fixed commit | The download is refused |
| Any other model | Hugging Face. No hash: no download | The hash changes too, and still matches |
| llama.cpp | GitHub. No hash: no install | The hash changes too, and still matches |
| llama.cpp with the optional [pin file](../reference.md#the-llamacpp-pin-file-optional) | that file | The download is refused |

So a hash from the same place as the file shows that the download is complete and not damaged. It does not show that the
source is trustworthy: if someone took over the account, the file and its hash would change together.

Before Launchpad uses a copy that you already have of a built-in model, it checks the size and the SHA-256. It keeps a
local file that does not match, and does not overwrite it.

## Which hosts the launchpad contacts

Launchpad's own code contacts only these hosts:

| Host | For |
| --- | --- |
| `huggingface.co` | model lists, file headers and downloads |
| `github.com`, `api.github.com` | llama.cpp and whisper.cpp releases |
| `ollama.com` | the popularity list in Discover: one read for each refresh, no downloads. `LP_BAROMETER_OLLAMA=0` turns it off |
| `127.0.0.1`, `localhost` | this computer: the setup page, the Guard, llama-server and MLflow ([traces](#traces-to-mlflow)) |

Everything beyond this computer uses HTTPS. A redirect to plain HTTP is refused. A llama.cpp download may follow
redirects only to GitHub's own storage hosts.

`launchpad/tests/test_source_audit.py` checks this on every test run. It fails if the code names another host, runs a
program that is not on its list, or writes outside its folders. You can run it yourself:
`python launchpad/tests/run.py -k test_source_audit`.

This table is only about Launchpad's own code. uv, external apps, llama-server and your agents make their own
connections.

## The log

The Guard writes every event to `logs/.launchpad-guard.log`. `LP_GUARD_LOG` can move it.

**What it holds:** what the Guard flagged (the rule, the matched text and a little around it), when models started and
stopped, and one metadata line per POST that llama-server answers
([details](#models-started-from-the-terminal)). It does not keep your prompts or whole replies, unless you set
`LP_GUARD_LOG_CONTENT=1`.

**How it is signed.** Each line carries a signature (HMAC-SHA256) over itself and the line before it. The key is in its own
file beside the log (`.launchpad-guard.log.key`, owner-only on macOS and Linux). A small file
(`.launchpad-guard.log.tip`) keeps the number of lines and the last signature. The Guard page checks all this at every
update. `serve` checks it at the start and prints `Guard log: ok, ...` or `Guard log: PROBLEM: ...`.

- **What it catches:** a damaged line, a line that was edited, added, removed or forged, lines cut off the end, and a
  deleted or emptied log while the `.tip` file is there. The page says which line, and continues to show the problem after
  later writes.
- **What it does not catch:** a program running as you can read the key. It can write a log that passes, or delete the
  log, the key and the `.tip` file together and start over. If you need proof, keep a copy of the log somewhere else.
- **Older logs** from before the key existed have no signatures. The page and `serve` say that they are older and not
  verified. If the key file is gone, the page says "cannot verify: key missing".
- **A run with `LP_GUARD=0`** adds a warning to the log, so the gap is visible.

**Size.** A log over 16 MB is renamed `.launchpad-guard.log.1`, and a new file starts. Older ones become `.2` and `.3`. The
fourth is deleted, so at most 64 MB is kept. The chain of signatures continues across the files, and **Export the log**
gives all of them, oldest first. The page says when old lines are gone, and does not call it tampering. If another program
blocks the rename, as can happen on Windows, the Guard tries again at the next write and loses no line.

**Alerts kept apart.** A flood of requests could push old files out. So every warning and alert is also copied to
`.launchpad-guard.log.alerts` (owner-only, up to 4 MB, then renamed `.alerts.1`). This is a copy to read, not a signed
record.

Two setup pages can use the same log: a lock keeps one chain. The lock does not stop another program from changing the
file.

## What the guard cannot do

- **It cannot see inside the model.** Hidden behaviour shows only when the model acts on it.
- **It matches known patterns.** A new trick, or a command written in an unexpected way, can get past it.
- **It reports a connection. It does not stop it.** Nothing here contains llama-server: there is no sandbox, firewall
  rule or network namespace. That is not part of the launchpad yet.
- **It can miss a connection.** The check is a snapshot of one process every 3 seconds. It does not see a connection that
  opens and closes between two checks, a child process of llama-server, or a Unix-domain socket.
- **It checks only traffic through the guarded address.** llama-server's own port needs a key, so other programs get 401
  there. That is true only when your `llama-server` lists `--api-key` in its `--help`. A program running as you can read
  the key file and skip the guard.
- **Some things run without it:** **Compare models**, **Blind Test**, the speed test (`llama-bench`), `serve` with
  `LP_GUARD=0`, and a llama-server that you start yourself. The first three send only the prompts that the page gives
  them, and run no tools.
- **It reads the model file late, and only its chat template.** llama-server has then already read the whole file. Nothing
  checks the weights.
- **The template check is a set of patterns.** It also finds look-alike letters, invisible characters and simple Jinja
  tricks. It does not run Jinja, so text built with other filters, base64 or loops can get past it. It reads only a part
  of a template over 2 MB, and says so. It does not read llama-server's built-in template.
- **It does not watch OpenCode itself.** OpenCode can contact its own servers, for example for updates.
- **You can open llama-server to your network on purpose** (`LP_ALLOW_LAN=1` with `EXTRA_ARGS="--host 0.0.0.0"`). With
  `serve`, the model then runs without the Guard. From the setup page, the Guard still watches and raises an alert.

**To test a model that you do not trust,** use an isolated or offline machine, or a virtual machine. Keep an outbound
firewall as a second view (see [Check it yourself](#check-it-yourself)). Launchpad does not do this for you and does not
check it.
