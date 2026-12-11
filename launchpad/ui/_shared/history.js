// Shared by ui/tasks and ui/translation only (the two pages llama-server serves). MASTER COPY: never served.
// `python tools/ui_sync.py` copies it into those two pages between the LP-SHARED:history markers.
//
// historyList(cfg) keeps the last results in this browser's localStorage (never sent anywhere) and draws them into the
// page's #history-* elements. cfg: { key, valid(entry), label(entry), restore(entry), summary?(count), max?, inMax?, outMax? }.
// A stored entry is kept only if it is an object with a numeric time, string input and output, and valid(entry).
function historyList(cfg) {
  const MAX = cfg.max || 20, IN_MAX = cfg.inMax || 2000, OUT_MAX = cfg.outMax || 20000;
  let items = [], saving = true;                    // saving: false when the browser refuses to store (private mode, full disk)

  function load() {
    try {
      const raw = localStorage.getItem(cfg.key), list = raw ? JSON.parse(raw) : [];
      if (!Array.isArray(list)) return [];
      return list.filter((e) => e && typeof e === "object" && typeof e.input === "string" && typeof e.output === "string"
        && typeof e.time === "number" && cfg.valid(e)).slice(0, MAX);
    } catch (e) { saving = false; return []; }
  }
  function save() {
    try { localStorage.setItem(cfg.key, JSON.stringify(items)); saving = true; } catch (e) { saving = false; }
  }
  function render() {
    const list = $("#history-list");
    list.textContent = "";
    if (cfg.summary) cfg.summary(items.length);
    $("#history-empty").hidden = items.length > 0;
    $("#history-clear").hidden = items.length === 0;
    $("#history-confirm").hidden = true;            // a new list means a new question: ask again
    $("#history-note").textContent = saving
      ? "Saved in this browser only (the last " + MAX + "). It is never sent anywhere."
      : "This browser is not saving history (private mode or storage is off), so these items are kept only until you close or reload this page.";
    items.forEach((e, i) => {
      const li = document.createElement("li");
      const open = document.createElement("button");
      open.type = "button"; open.className = "hist-open"; open.title = "Restore this input and result";
      const what = document.createElement("span");
      what.className = "hist-what";
      what.textContent = [cfg.label(e), new Date(e.time).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })]
        .filter(Boolean).join(" · ");
      const prev = document.createElement("span");
      prev.className = "hist-preview"; prev.textContent = e.input.replace(/\s+/g, " ").slice(0, 100);
      open.appendChild(what); open.appendChild(prev);
      open.onclick = () => cfg.restore(e, i);
      const del = document.createElement("button");
      del.type = "button"; del.className = "hist-del"; del.title = "Delete this item";
      del.setAttribute("aria-label", "Delete this item from history");
      del.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v5M14 11v5"/></svg>';
      del.onclick = () => { items.splice(i, 1); save(); render(); };
      li.appendChild(open); li.appendChild(del); list.appendChild(li);
    });
  }
  // Newest first. `fields` are the page's own (task, option / from, to, form); long text is cut and says so.
  function addEntry(fields, input, output) {
    items.unshift(Object.assign({ time: Date.now() }, fields, { input: input.slice(0, IN_MAX), output: output.slice(0, OUT_MAX),
      cut: input.length > IN_MAX || output.length > OUT_MAX }));
    items = items.slice(0, MAX);
    save(); render();
  }
  function init() {
    // Clear asks first: nothing is removed until "Yes, clear" (there is no undo).
    $("#history-clear").onclick = () => {
      const n = items.length;
      $("#history-confirm-text").textContent = "Clear all " + n + " item" + (n === 1 ? "" : "s") + "? This cannot be undone.";
      $("#history-clear").hidden = true; $("#history-confirm").hidden = false; $("#history-clear-no").focus();
    };
    $("#history-clear-yes").onclick = () => { items = []; save(); render(); };
    $("#history-clear-no").onclick = () => { render(); $("#history-clear").focus(); };
    items = load();
    render();
  }
  return { init, add: addEntry, get count() { return items.length; } };
}

// One sentence for an HTTP error from llama-server. Its error bodies are JSON like {"error":{"message","code"}}; a 503
// whose message is empty or has the word "load", "loading" or "loaded" means the model is still loading (a word match:
// "overloaded" and "payload" are not loading). That llama-server words it "Loading model" is from memory, unverified;
// the fake server in tests uses it for /health. Any other JSON error shows its message. A body that is not JSON (or has
// no message) shows its first 300 characters, and an empty body gets a sentence of its own instead of a bare colon.
function describeChatError(status, bodyText) {
  let msg = "";
  try {
    const j = JSON.parse(bodyText), e = j && j.error;
    msg = typeof e === "string" ? e : (e && typeof e.message === "string" ? e.message : "");
    if (status === 503 && e && (!msg || /\bload(ing|ed)?\b/i.test(msg))) return "The model is still loading. Try again in a few seconds.";
  } catch (ignore) { /* not JSON: the raw text is shown below */ }
  const detail = String(msg || bodyText || "").trim().slice(0, 300);
  if (!detail) return status === 503 ? "llama-server is not ready (HTTP 503)." : "llama-server answered HTTP " + status + " with no message.";
  return "llama-server answered " + status + ": " + detail;
}

// Streams a chat answer from the llama-server that serves this page (OpenAI-style /v1/chat/completions, server-sent
// events). Calls onText(textSoFar) after each read. Returns { text, tokens, secs }; tokens is what the server counted,
// else the number of pieces. Throws on an HTTP error, and an AbortError when `signal` is aborted.
async function streamChat(messages, temperature, signal, onText) {
  const t0 = performance.now();
  const res = await fetch("/v1/chat/completions", {
    method: "POST", headers: { "Content-Type": "application/json" }, signal,
    body: JSON.stringify({ messages, stream: true, stream_options: { include_usage: true }, temperature }),
  });
  if (!res.ok) throw new Error(describeChatError(res.status, await res.text()));
  const reader = res.body.getReader(), dec = new TextDecoder();
  let buf = "", text = "", pieces = 0, usage = null;
  while (true) {
    const r = await reader.read();
    if (r.done) break;
    buf += dec.decode(r.value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop();
    for (const raw of lines) {
      const line = raw.trim();
      if (line.indexOf("data:") !== 0) continue;
      const data = line.slice(5).trim();
      if (data === "[DONE]") continue;
      try {
        const j = JSON.parse(data), d = j.choices && j.choices[0] && j.choices[0].delta;
        if (j.usage) usage = j.usage;
        if (d && d.content) { text += d.content; pieces++; }
      } catch (e) { /* a JSON line split across reads: the next read completes it */ }
    }
    onText(text);
  }
  return { text, tokens: (usage && usage.completion_tokens) || pieces, secs: (performance.now() - t0) / 1000 };
}
