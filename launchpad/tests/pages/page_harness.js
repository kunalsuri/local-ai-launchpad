"use strict";
// Runs the real <script> of ui/setup/index.html against the shared fake browser (tests/pages/fake_dom.js: DOM, fetch,
// timers, runner), with this page's own URL history, clipboard and copy fallback. Prints one JSON line per scenario:
// {"name": ..., "ok": true|false, "detail": ...}. Driven by tests/test_ui_server.py (TestPageScript).
// Usage: node tests/pages/page_harness.js ui/setup/index.html
const fs = require("fs");
const assert = require("assert").strict;
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));
const { settle } = fake;

const html = fs.readFileSync(process.argv[2], "utf8");

// A browser's URL history: setting location.hash adds an entry and fires "hashchange" (asynchronously, as browsers
// do); history.pushState adds one silently; history.back() goes to the previous entry and fires "hashchange".
// The token the page kept from an earlier visit (localStorage). visit: see fake.signIn.
const TOKEN = "t";
function makePage({ hash = "", routes, clipboard = "ok", downloads, visit = { token: TOKEN } }) {
  const browser = fake.signIn(visit);
  const doc = fake.makeDocument(html);
  doc.execCommand = () => clipboard === "fallback";
  const timers = fake.fakeTimers();
  const state = { routes, copied: [], get calls() { return fetch.calls.map((c) => c.path); } };
  const fetch = fake.fakeFetch((route, opts, full) => state.routes(route, opts, full));
  const winHandlers = {};
  const fire = (ev) => Promise.resolve().then(() => (winHandlers[ev] || []).forEach((fn) => fn({})));
  const entries = [hash];
  let at = 0, current = hash;
  const location = {
    pathname: "/", search: browser.location.search,
    reload() { state.reloads = (state.reloads || 0) + 1; },
    get hash() { return current; },
    replace(url) { state.replaced = url; },                   // leaves the page: the harness only records where to
    set hash(v) {
      v = v && !v.startsWith("#") ? "#" + v : v;
      if (v === current) return;
      entries.splice(at + 1); entries.push(v); at++; current = v; fire("hashchange");
    },
  };
  const history = {
    replaceState(_s, _t, url) { const u = new URL(url, "http://127.0.0.1"); location.search = u.search; current = entries[at] = u.hash; },
    pushState(_s, _t, url) { const v = (/#.*/.exec(url || "") || [""])[0]; entries.splice(at + 1); entries.push(v); at++; current = v; },
    back() { if (at > 0) { const old = current; current = entries[--at]; if (old !== current) fire("hashchange"); } },
    forward() { if (at < entries.length - 1) { const old = current; current = entries[++at]; if (old !== current) fire("hashchange"); } },
  };
  const ctx = {
    document: doc,
    window: {
      scrollTo() {},
      addEventListener: (ev, fn) => { (winHandlers[ev] = winHandlers[ev] || []).push(fn); },
      isSecureContext: true,
    },
    location,
    history,
    navigator: { clipboard: { writeText: async (t) => { if (clipboard !== "ok") throw new Error("denied"); state.copied.push(t); } } },
    console,
    localStorage: browser.localStorage,
    fetch,
    setTimeout: timers.setTimeout,
    clearTimeout: timers.clearTimeout,
  };
  if (downloads) {
    ctx.Blob = require("buffer").Blob;
    ctx.URL = {
      createObjectURL(blob) {
        if (downloads.fail) throw new Error("private browser detail");
        downloads.blob = blob;
        return "blob:system";
      },
      revokeObjectURL(url) { downloads.revoked = url; },
    };
    const create = doc.createElement;
    doc.createElement = (tag) => {
      const el = create(tag);
      if (el.tagName === "A") el.onclick = () => downloads.links.push(el);
      return el;
    };
  }
  // The n-th button (0-based) with this label, found anywhere under element `id` (buttons that have a click listener).
  const buttonIn = (id, label, n) => {
    const found = [];
    const walk = (e) => {
      if (!(e instanceof fake.El)) return;
      if (e.handlers.click && e.text().includes(label)) found.push(e);
      e.children.forEach(walk);
    };
    walk(doc.getElementById(id));
    return found[n];
  };
  return {
    state,
    location,
    browser,
    doc,
    async back() { history.back(); await settle(); },
    async forward() { history.forward(); await settle(); },
    focused: () => doc.activeElement,
    el: (id) => doc.getElementById(id),
    visible: () => doc.querySelectorAll(".view").filter((v) => !v.hidden).map((v) => v.id).join(","),
    text: (id) => doc.getElementById(id).text(),
    button: (id, label, n = 0) => buttonIn(id, label, n),
    settle,
    async start() { fake.runScript(html, ctx, "setup/index.html"); await settle(); },
    async click(id) { doc.getElementById(id).click(); await settle(); },
    advance: (ms) => timers.advance(ms),
  };
}

const STATE = { ram_gb: 16, gpu: "", vram_gb: 0, mode: "cpu", llama_server: true, serve_cmd: "serve-it", installed: "",
  os: "linux", llama_install: { install: "Download a Linux release and copy llama-server into bin" } };
const RESUME = { kind: "resume", label: "Download or resume it from a terminal", cmd: "RESUME-CMD --download x" };
const MANUAL = { kind: "manual", label: "Or download it by hand with curl (starts from zero)", cmd: "MANUAL-CMD -o x" };
const idle = (extra) => (path, o, full) => {
  if (path === "/api/state") return STATE;
  if (path === "/api/progress") return { state: "idle" };
  return extra ? extra(path, o, full) : {};
};
// A download that is running when the page opens and has finished by the first poll.
const finishing = (st, done) => {
  let polls = 0;
  return (path) => (path === "/api/state" ? st : path === "/api/progress" ? (++polls === 1 ? DOWNLOADING : done) : {});
};
const TOOLS = { tools: [{ id: "ollama", label: "Ollama", status: "installed", version: "0.5.1",
  evidence: [{ kind: "on-PATH", path: "/usr/bin/ollama" }], searched: [], hint: { install: "get it", start: "ollama serve" } },
  { id: "llama-cpp", label: "llama.cpp", status: "installed", version: "", evidence: [{ kind: "python-package", path: "python:llama-cpp-python" }],
    searched: [], hint: { install: "brew install llama.cpp", setup: "llama-server was not found" } },
  { id: "lmstudio", label: "LM Studio", status: "not-found", version: "", evidence: [], searched: [], hint: { install: "Download it from lmstudio.ai" } },
  { id: "unsloth", label: "Unsloth", status: "not-found", version: "", evidence: [], searched: [], hint: { install: "pip install unsloth", install_cmd: "pip install unsloth" } }] };
const DOWNLOADING = { state: "downloading", title: "Qwen", done: 5, total: 10 };

function routes(job) {
  return (path) => {
    if (path === "/api/state") return STATE;
    if (path === "/api/progress") return job.current;
    if (path === "/api/tools") return TOOLS;
    return {};
  };
}

// Start the Model: a finished download of model "o/M-GGUF|m.gguf", and the chat's states as the server reports them.
const PREVIEW = { cmd: "llama-server -m /p/models/m.gguf --port 8080", port: 8080, busy: null };
const IDLE_CHAT = { state: "idle", log: [] };
const mem = (need, where, extra) => Object.assign({ need_mb: need, kv_mb: 512, ctx: 4096, bound: "exact", where, note: "" }, extra);
const PRESET_PREVIEW = { ...PREVIEW, cmd: "CMD-AUTO", preset: "auto", presets: [
  { id: "short", label: "Short chats", text: "About 3,000 words.", available: true, why: "", cmd: "CMD-SHORT", memory: mem(5734, "gpu") },
  { id: "long", label: "Long documents", text: "About 24,000 words.", available: true, why: "", cmd: "CMD-LONG", memory: mem(9000, "cpu") },
  { id: "fast", label: "Fastest replies", text: "All on the card.", available: false, why: "This needs a graphics card that llama.cpp can use, and none was found.", memory: mem(5000, "gpu") },
  { id: "auto", label: "Let llama.cpp decide", text: "llama.cpp picks.", available: true, why: "", cmd: "CMD-AUTO", memory: mem(40000, "no", { note: "whole trained context" }) }] };
// The extras as the server describes them (chat_server.EXTRAS_INFO), and a server that builds each command with them:
// the page must show what the server returned, never add flags itself.
const extrasInfo = (over = {}) => ({
  spec: { label: "Faster replies when the answer repeats the input", text: "Helps when the reply copies from what you gave the model. It does little for open conversation.",
    available: true, why: "", ...over.spec },
  think: { label: "Thinking models: think less, answer sooner", text: "Only for models that think before they answer (other models ignore it).", available: true, why: "",
    options: [{ id: "default", label: "Let the model decide", text: "No limit is set.", available: true, why: "" },
      { id: "short", label: "Think briefly", text: "At most about 1,000 tokens of thinking.", available: true, why: "" },
      { id: "off", label: "Skip thinking", text: "The model answers straight away.", available: true, why: "" }], ...over.think } });
function extrasPreview(full) {
  const q = new URLSearchParams(full.split("?")[1] || "");
  const spec = q.get("spec") === "1", think = ["short", "off"].includes(q.get("think")) ? q.get("think") : "default";
  const suffix = (spec ? "+SPEC" : "") + (think === "default" ? "" : "+THINK-" + think.toUpperCase());
  const presets = PRESET_PREVIEW.presets.map((x) => (x.cmd ? { ...x, cmd: x.cmd + suffix } : x));
  const preset = q.get("preset") || "auto";
  return { ...PRESET_PREVIEW, cmd: ((presets.find((x) => x.id === preset) || {}).cmd) || PRESET_PREVIEW.cmd + suffix, preset, presets,
    spec, think, extras: extrasInfo() };
}
const STARTING = { state: "starting", cmd: PREVIEW.cmd, port: 8080, url: "http://127.0.0.1:8080/", model: "M", log: ["loading"] };
const RUNNING = { ...STARTING, state: "running" };
const STOPPED = { ...STARTING, state: "stopped" };
function chatRoutes({ state = STATE, progress, chats, preview = PREVIEW, posts = [], start = STARTING, stop = STOPPED }) {
  let i = 0;
  const done = progress || { state: "done", id: "o/M-GGUF|m.gguf", title: "M", bench: "ok", tps: 20 };
  let polls = 0;
  return (path, opts, full) => {
    if (path === "/api/state") return state;
    if (path === "/api/progress") return progress ? done : (++polls === 1 ? DOWNLOADING : done);
    if (path === "/api/chat" && opts && opts.method === "POST") return {};
    if (path === "/api/chat") {
      const chat = chats[Math.min(i++, chats.length - 1)];
      return full.includes("id=") ? { chat, preview } : { chat };
    }
    if (path === "/api/chat/start" || path === "/api/chat/stop") {
      posts.push({ path, body: JSON.parse(opts.body) });
      i = Math.max(i, 1);
      return path === "/api/chat/start" ? start : stop;
    }
    return {};
  };
}

// My models: the row whose name button reads exactly `name` (choosing it fills the panel, #model-detail).
const chooseRow = (p, name) => p.el("models-list").querySelectorAll(".model-name").find((b) => b.text() === name);

async function exportPage(state, fresh) {
  const downloads = { links: [] };
  const base = routes({ current: { state: "idle" } });
  const p = makePage({ hash: "#settings", downloads, routes: (path) =>
    path === "/api/state" ? state : path === "/api/hardware/sync" ? fresh : base(path) });
  await p.start();
  const button = p.el("export-system");
  assert.ok(button && button.tagName === "BUTTON" && button.text().includes("Export system JSON"), "missing labelled export button");
  assert.ok(!button.hidden && !button.disabled && button.getAttribute("tabindex") !== "-1");
  async function save() {
    const calls = p.state.calls.length;
    await p.click("export-system");
    assert.equal(p.state.calls.length, calls, "export made a request");
    assert.equal(downloads.links.length, 1);
    const [link] = downloads.links;
    assert.equal(link.download, "launchpad-system.json");
    assert.equal(link.href, "blob:system");
    assert.match(downloads.blob.type, /^application\/json(?:;|$)/);
    assert.equal(downloads.revoked, undefined, "URL revoked too soon");
    await p.advance(60000);
    assert.equal(link.parent, null);
    assert.equal(downloads.revoked, link.href);
    return JSON.parse(await downloads.blob.text());
  }
  return { p, downloads, save };
}

const scenarios = {
  async "a page that could not load starts again once another tab has signed in"() {
    const p = makePage({ visit: {}, routes: (path, opts) => (opts.headers["X-LP-Token"] !== "tok-new" ? { __status: 403, error: "forbidden" }
      : path === "/api/state" ? STATE : {}) });
    await p.start();
    assert.equal(p.doc.querySelectorAll("#lp-signin").length, 1);
    await p.advance(5000);
    assert.equal(p.state.reloads, undefined, "not before there is a token");
    p.browser.store.set("lp_token", "tok-new");       // the second tab opened the terminal's link
    await p.advance(5000);
    assert.equal(p.state.reloads, 1);
  },

  async "the link from the terminal signs the page in and keeps the view named after #"() {
    const sent = [];
    const p = makePage({
      hash: "#labs", visit: { path: "/?code=n1.mac#labs" },
      routes: (path, opts) => {
        sent.push([path, opts.headers["X-LP-Token"]]);
        if (path === "/api/session") return opts.headers["X-LP-Code"] === "n1.mac" ? { token: "tok-new" } : { __status: 403 };
        return path === "/api/state" ? STATE : path === "/api/progress" ? { state: "idle" } : {};
      },
    });
    await p.start();
    assert.equal(sent[0][0], "/api/session");
    assert.ok(sent.slice(1).length && sent.slice(1).every((c) => c[1] === "tok-new"), JSON.stringify(sent));
    assert.equal(p.location.search, "");
    assert.equal(p.location.hash, "#labs");
    assert.equal(p.browser.store.get("lp_token"), "tok-new");
    assert.equal(p.visible(), "v-labs");
  },

  async "without a token the setup page shows the one sign-in notice, not an unreachable server"() {
    const p = makePage({ visit: {}, routes: () => ({ __status: 403, error: "forbidden" }) });
    await p.start();
    const notices = p.doc.querySelectorAll("#lp-signin");
    assert.equal(notices.length, 1);
    assert.ok(notices[0].text().includes("Open the link from the terminal"), notices[0].text());
    assert.ok(!p.visible().includes("v-error"), p.visible());
  },

  async "Settings exports only compatibility readings, with unknowns as null"() {
    const unknown = { os: null, cpu_threads: null, ram_gb: null, vram_gb: null, mode: null, gpu_detected: null, other_gpu_detected: null };
    const privateState = { token: "secret", installed: "/private/path", serve_cmd: "private command", env: { USER: "private" }, id: "private" };
    for (const [state, expected] of [
      [{ ...STATE, os: "windows", cores: 12, mode: "gpu", gpu: "private card", other_gpu: "private adapter", vram_gb: 7.5 },
        { os: "windows", cpu_threads: 12, ram_gb: 16, vram_gb: 7.5, mode: "gpu", gpu_detected: true, other_gpu_detected: true }],
      [{ ...STATE, os: "mac", gpu: "private chip" }, { ...unknown, os: "mac", mode: "cpu", ram_gb: 16, gpu_detected: true }],
      [{ ...STATE, other_gpu: "" }, { ...unknown, os: "linux", mode: "cpu", ram_gb: 16, gpu_detected: false, other_gpu_detected: false }],
      [{}, unknown],
      [{ os: "private", mode: "private", cores: "8", ram_gb: -1, vram_gb: [8], gpu: true, other_gpu: {} }, unknown],
    ]) {
      const { save } = await exportPage({ ...state, ...privateState });
      assert.deepEqual(await save(), expected);
    }
  },

  async "Settings reports an export failure and retries with the synced readings"() {
    const { p, downloads, save } = await exportPage(STATE, { ...STATE, ram_gb: 64 });
    await p.click("sync-machine");
    const syncStatus = p.text("sync-note");
    downloads.fail = true;
    const calls = p.state.calls.length;
    await p.click("export-system");
    assert.equal(p.state.calls.length, calls);
    assert.equal(downloads.links.length, 0);
    assert.equal(p.text("sync-note"), syncStatus, "export erased the hardware sync result");
    assert.equal(p.el("export-note").getAttribute("role"), "status");
    const error = p.text("export-note");
    assert.match(error, /export|download/i);
    assert.doesNotMatch(error, /private/);
    downloads.fail = false;
    assert.equal((await save()).ram_gb, 64);
    assert.notEqual(p.text("export-note"), error);
    assert.equal(p.text("sync-note"), syncStatus);
  },

  async "Library: disconnected storage stays visible without a destructive or launch action"() {
    const models = [{ id: "lib:42", name: "Travel", library: true, path: "/ssd/a.gguf", kind: "model",
      availability: "Storage offline", offline: true, size: 100 }];
    const p = makePage({ hash: "#models", routes: idle(path => path === "/api/models" ? { models } : {}) });
    await p.start();
    if (!p.text("models-list").includes("Storage offline")) return "missing availability";
    if (!p.text("model-detail").includes("Travel")) return "the panel does not show the offline model: " + p.text("model-detail");
    for (const where of ["models-list", "model-detail"])
      if (p.button(where, "Delete") || p.button(where, "Use this model")) return "unsafe action in " + where;
  },
  async "A speed-up draft file says why and offers no Use or Compare button"() {
    // Reported 2026-12-18: a DFlash draft offered "Use this model", and llama-server stopped ("requires ctx_other").
    const why = "This is a DFlash draft file, not a model you can chat with.";
    const models = [{ id: "dflash-Qwen4-35B-A3B-Q8_0.gguf", kind: "model", arch: "dflash", size: 411,
      availability: "Speed-up draft only", draft: why },
      { id: "Real-8B.gguf", kind: "model", size: 500, availability: "Ready to run", draft: "" }];
    const base = chatRoutes({ state: { ...STATE, llama_server: true }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const p = makePage({ hash: "#models", routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
    await p.start();
    if (!p.text("models-list").includes("Speed-up draft only")) return "the row has no status: " + p.text("models-list");
    if (!p.text("model-detail").includes(why)) return "the reason is not shown: " + p.text("model-detail");
    if (p.button("models-list", "Use this model", 1) || p.button("model-detail", "Use this model")) return "the draft offers Use this model";
    if (!p.button("models-list", "Use this model")) return "the real model lost its Use button";
    if (p.button("model-detail", "Pick to compare")) return "the draft can be picked to compare";
    chooseRow(p, "Real-8B").click(); await p.settle();
    if (!p.button("model-detail", "Pick to compare")) return "the real model cannot be picked to compare";
  },
  async "A file with a tensor type llama.cpp does not know says why and offers no Use or Compare button"() {
    // Found 2026-12-19: Ternary-Bonsai-2-2B-PQ2_0.gguf (type 142) offered Use this model; llama-server b13368 then stopped.
    const why = "This file has tensors of type 142, which llama.cpp b13368 does not know.";
    const models = [{ id: "Ternary-Bonsai-2-2B-PQ2_0.gguf", kind: "model", arch: "qwen35", size: 517,
      availability: "Needs another llama.cpp build", draft: "", unknown_why: why },
      { id: "Real-8B.gguf", kind: "model", size: 500, availability: "Ready to run", draft: "", unknown_why: "" }];
    const base = chatRoutes({ state: { ...STATE, llama_server: true }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const p = makePage({ hash: "#models", routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
    await p.start();
    if (!p.text("models-list").includes("Needs another llama.cpp build")) return "the row has no status: " + p.text("models-list");
    if (!p.text("model-detail").includes(why)) return "the reason is not shown: " + p.text("model-detail");
    if (p.button("models-list", "Use this model", 1) || p.button("model-detail", "Use this model")) return "it offers Use this model";
    if (p.button("model-detail", "Pick to compare")) return "it can be picked to compare";
    chooseRow(p, "Real-8B").click(); await p.settle();
    if (!p.button("model-detail", "Pick to compare")) return "the real model cannot be picked to compare";
  },
  async "Home lists all complete models while idle, without a runtime and while running"() {
    const models = Array.from({ length: 8 }, (_, i) => ({ kind: "model", id: "Model-" + i + ".gguf", size: 12345 }));
    models[6].header_error = "invalid";
    for (const [chat, llama_server] of [[IDLE_CHAT, true], [IDLE_CHAT, false], [RUNNING, true]]) {
      const base = chatRoutes({ state: { ...STATE, chat, llama_server }, progress: { state: "idle" }, chats: [chat] });
      const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
      await p.start();
      for (let i = 0; i < 8; i++) if (!p.text("home-model").includes("Model-" + i)) return "missing model " + i;
      const starts = p.el("home-model").all().filter((e) => e.tagName === "BUTTON" && e.textContent.includes("Start"));
      if (starts.length !== (chat === IDLE_CHAT && llama_server ? 7 : 0)) return "wrong action count " + starts.length;
    }
  },

  async "Home shows the first ready model large, and every model keeps exactly one Start and one Configure"() {
    const models = [
      { kind: "model", id: "Alpha-Q4.gguf", name: "Alpha Instruct", quant: "Q4_K_M", params: "7B", size: 4e9, modified: 3 },
      { kind: "model", id: "Beta.gguf", size: 2e9, modified: 2 },
      { kind: "model", id: "Gamma.gguf", size: 1e9, modified: 1 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
    await p.start();
    const heroes = p.el("home-model").all().filter((e) => e.hasClass("console-hero"));
    if (heroes.length !== 1) return "heroes: " + heroes.length;
    const name = heroes[0].all().filter((e) => e.hasClass("console-name"));
    if (name.length !== 1 || name[0].textContent !== "Alpha Instruct") return "hero name: " + JSON.stringify(name.map((e) => e.textContent));
    const meta = heroes[0].all().filter((e) => e.hasClass("console-meta")).map((e) => e.textContent).join("");
    if (!meta.includes("Q4_K_M") || !meta.includes("7B")) return "hero meta lacks quant or params: " + meta;
    const labelled = (prefix, id) => p.el("home-model").all().filter((e) => e.tagName === "BUTTON" && e.getAttribute("aria-label") === prefix + id).length;
    for (const m of models) for (const prefix of ["Start the Model ", "Configure "]) {
      const n = labelled(prefix, m.id);
      if (n !== 1) return prefix + m.id + " appears " + n + " times";
    }
  },
  async "Home falls back to the file name for the hero when the model has no name"() {
    const models = [{ kind: "model", id: "Plain-7B.gguf", size: 1e9 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
    await p.start();
    const name = p.el("home-model").all().filter((e) => e.hasClass("console-name"));
    if (name.length !== 1 || name[0].textContent !== "Plain-7B") return "hero name: " + JSON.stringify(name.map((e) => e.textContent));
  },
  async "Home's hero says 'Ready' only when no start just failed, and sets a long name smaller"() {
    const long = "Qwen3-Coder-Instruct-Super-Long-Model-Name-Without-Any-Spaces";
    const models = [{ kind: "model", id: long + ".gguf", size: 1e9 }, { kind: "model", id: "Short.gguf", size: 1e9 }];
    const FAILED = { state: "failed", error: "out of memory", model: "Short", log: [] };
    for (const [label, chat, want] of [["idle", IDLE_CHAT, "Ready on this computer"], ["after a failed start", FAILED, "Not running"]]) {
      const base = chatRoutes({ state: { ...STATE, chat }, progress: { state: "idle" }, chats: [chat] });
      const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
      await p.start();
      const hero = p.el("home-model").all().filter((e) => e.hasClass("console-hero"));
      if (hero.length !== 1) return label + ": heroes " + hero.length;
      const text = hero[0].all().filter((e) => e.hasClass("console-label")).map((e) => e.textContent).join("");
      if (text !== want) return label + ": label " + JSON.stringify(text) + ", wanted " + JSON.stringify(want);
      const name = hero[0].all().filter((e) => e.hasClass("console-name"))[0];
      if (!name || !name.hasClass("long")) return label + ": a " + long.length + "-character name is not marked long";
    }
    const short = [{ kind: "model", id: "Qwen3 8B.gguf", size: 1e9 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const q = makePage({ routes: (path, ...args) => path === "/api/models" ? { models: short } : base(path, ...args) });
    await q.start();
    const name = q.el("home-model").all().filter((e) => e.hasClass("console-name"))[0];
    if (!name || name.hasClass("long")) return "a short name is marked long";
  },
  async "The running-model card shows the friendly name from the model list, else the chat's title"() {
    const cases = [
      ["library path match", { kind: "model", id: "lib:1", library: true, path: "/ssd/Friendly.gguf", name: "Friendly M", size: 1e9 }, "/ssd/Friendly.gguf", "Friendly M"],
      ["file name match", { kind: "model", id: "Friendly-Q4.gguf", name: "Friendly M", size: 1e9 }, "/p/models/Friendly-Q4.gguf", "Friendly M"],
      ["no match", { kind: "model", id: "Other.gguf", name: "Other Name", size: 1e9 }, "/p/models/Stem-Q4.gguf", "Stem-Q4"],
      ["empty name", { kind: "model", id: "Friendly-Q4.gguf", name: "", size: 1e9 }, "/p/models/Friendly-Q4.gguf", "Stem-Q4"]];
    for (const [label, entry, model_path, want] of cases) {
      const chat = { ...RUNNING, model: "Stem-Q4", model_path };
      const base = chatRoutes({ state: { ...STATE, chat }, progress: { state: "idle" }, chats: [chat] });
      const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models: [entry] } : base(path, ...args) });
      await p.start();
      const heads = p.el("warn").all().filter((e) => e.tagName === "H2").map((e) => e.textContent);
      if (heads.length !== 1 || heads[0] !== want) return label + ": card heading " + JSON.stringify(heads) + ", wanted " + want;
    }
  },
  async "Home has no hero without llama-server, with an unreadable first model, or while a chat runs or starts"() {
    const readable = { kind: "model", id: "Ok.gguf", size: 1e9, modified: 1 };
    const broken = { kind: "model", id: "Bad.gguf", size: 1e9, modified: 9, header_error: "invalid" };
    const cases = [["no llama-server", [readable], IDLE_CHAT, false], ["header error", [broken], IDLE_CHAT, true],
      ["running", [readable], RUNNING, true], ["starting", [readable], STARTING, true]];
    for (const [label, models, chat, llama_server] of cases) {
      const base = chatRoutes({ state: { ...STATE, chat, llama_server }, progress: { state: "idle" }, chats: [chat] });
      const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
      await p.start();
      if (p.el("home-model").all().some((e) => e.hasClass("console-hero"))) return label + ": a hero was shown";
      if (chat !== IDLE_CHAT && (!p.text("warn").includes("Stop") || !p.el("warn").all().some((e) => e.hasClass("launch")))) return label + ": launch panel lost";
    }
  },
  async "Home System panel shows memory, graphics and processor percentages from /api/now"() {
    const now = { memory: { used_mb: 8192, total_mb: 32768 }, cpu: { percent: 41.6 }, gpus: [{ name: "GPU", percent: 7.4 }] };
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const models = [{ kind: "model", id: "A.gguf", size: 1e9 }];
    const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : path === "/api/now" ? now : base(path, ...args) });
    await p.start();
    const panel = p.el("home-model").all().filter((e) => e.hasClass("console-system"));
    if (panel.length !== 1) return "panels: " + panel.length;
    const text = panel[0].textContent;
    for (const want of ["This computer", "Memory", "25%", "GPU", "7%", "CPU", "42%"]) if (!text.includes(want)) return "missing " + want + " in: " + text;
    if (p.state.calls.filter((c) => c === "/api/now").length !== 1) return "/api/now was read " + p.state.calls.filter((c) => c === "/api/now").length + " times";
  },
  async "Home System panel shows the processor load per core, not a percentage, when the reading has no percentage"() {
    const models = [{ kind: "model", id: "A.gguf", size: 1e9 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const meters = async (cpu) => {
      const now = { memory: { used_mb: 8192, total_mb: 32768 }, cpu };
      const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : path === "/api/now" ? now : base(path, ...args) });
      await p.start();
      const panel = p.el("home-model").all().filter((e) => e.hasClass("console-system"));
      if (panel.length !== 1) return { error: "panels: " + panel.length };
      return { all: panel[0].all().filter((e) => e.hasClass("sys-meter")) };
    };
    const loadMeter = async (cpu) => {
      const r = await meters(cpu);
      if (r.error) return r;
      const found = r.all.filter((e) => e.textContent.includes("CPU load"));
      return found.length === 1 ? { meter: found[0] } : { error: "CPU load meters for " + JSON.stringify(cpu) + ": " + found.length };
    };
    for (const [cpu, figure, width] of [[{ load: 0.42 }, "0.42 per core", "width:42%"], [{ load: 2.5 }, "2.5 per core", "width:100%"], [{ load: 0 }, "0 per core", "width:0%"]]) {
      const r = await loadMeter(cpu);
      if (r.error) return r.error;
      const text = r.meter.textContent;
      if (!text.includes(figure)) return JSON.stringify(cpu) + ": missing " + figure + " in: " + text;
      if (text.includes("%")) return JSON.stringify(cpu) + ": a percentage in the load meter: " + text;
      if (!r.meter.textContent.includes("1 is every core busy")) return JSON.stringify(cpu) + ": the meaning of the figure is not visible text: " + text;
      if (r.meter.getAttribute("title") !== null) return JSON.stringify(cpu) + ": the meter has a title, which keyboard and touch users cannot read";
      const bar = r.meter.all().filter((e) => e.hasClass("sys-bar"));
      if (bar.length !== 1 || bar[0].getAttribute("aria-hidden") !== "true") return JSON.stringify(cpu) + ": the bar is not aria-hidden";
      const fill = bar[0].all().filter((e) => e.tagName === "I")[0];
      if (!fill || fill.getAttribute("style") !== width) return JSON.stringify(cpu) + ": bar style " + (fill && fill.getAttribute("style")) + ", want " + width;
    }
    for (const [label, cpu] of [["null load", { load: null }], ["missing load", {}], ["text load", { load: "0.4" }]]) {
      const r = await meters(cpu);
      if (r.error) return r.error;
      if (r.all.some((e) => e.textContent.includes("CPU"))) return label + ": a processor meter was drawn";
    }
    const both = await meters({ percent: 30, load: 2.5 });
    if (both.error) return both.error;
    const pct = both.all.filter((e) => e.textContent.includes("CPU"));
    if (pct.length !== 1 || !pct[0].textContent.includes("30%") || pct[0].textContent.includes("per core")) return "a percentage did not win over the load: " + pct.map((e) => e.textContent).join(" | ");
    if (pct[0].textContent.includes("1 is every core busy")) return "a percentage meter shows the load explanation: " + pct[0].textContent;
  },
  async "Home System panel leaves out any reading it did not get and never shows a made-up 0%"() {
    const models = [{ kind: "model", id: "A.gguf", size: 1e9 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT, ram_gb: 16, cores: 8 }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const panelFor = async (now, state) => {
      const b = state ? chatRoutes({ state, progress: { state: "idle" }, chats: [IDLE_CHAT] }) : base;
      const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : path === "/api/now" ? now : b(path, ...args) });
      await p.start();
      return p.el("home-model").all().filter((e) => e.hasClass("console-system"));
    };
    for (const [label, now] of [["empty answer", {}], ["error answer", { error: "no" }], ["rejected", { __reject: "Failed to fetch" }]]) {
      const panel = await panelFor(now);
      if (panel.length !== 1) return label + ": panel count " + panel.length;
      const text = panel[0].textContent;
      if (text.includes("%") || text.includes("Memory") || text.includes("CPU:")) return label + ": a reading was invented: " + text;
      if (!text.includes("16 GB")) return label + ": the spec line is gone: " + text;
    }
    const partial = await panelFor({ memory: { total_mb: 1000 }, cpu: { percent: 10 } });
    const text = partial[0].textContent;
    if (text.includes("Memory") || !text.includes("10%")) return "memory without used_mb: " + text;
    const none = await panelFor({}, { ...STATE, chat: IDLE_CHAT, ram_gb: 0, cores: 0, gpu: "", other_gpu: "", mode: "" });
    if (none.length) return "an empty panel was drawn";
  },
  async "Home shows the lead model once: the list below holds the others, with their file names, and marks no idle row"() {
    const models = [
      { kind: "model", id: "Alpha-Q4.gguf", name: "Alpha Instruct", quant: "Q4_K_M", params: "7B", size: 4e9, modified: 3 },
      { kind: "model", id: "Beta-Q8.gguf", name: "Beta Chat", size: 2e9, modified: 2 },
      { kind: "model", id: "Gamma.gguf", size: 1e9, modified: 1 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
    await p.start();
    const rows = p.el("home-model").all().filter((e) => e.hasClass("model-row"));
    const titles = rows.map((r) => r.all().filter((e) => e.tagName === "B")[0].textContent);
    if (JSON.stringify(titles) !== JSON.stringify(["Beta Chat", "Gamma"])) return "rows: " + JSON.stringify(titles);
    if (rows.some((r) => r.hasClass("selected") || r.all().some((e) => e.hasClass("row-mark")))) return "an idle row is marked as selected";
    if (!rows[0].textContent.includes("Beta-Q8.gguf")) return "a named model's row lost its file name: " + rows[0].textContent;
    const heads = p.el("home-model").all().filter((e) => e.tagName === "H2" && e.textContent.includes("Launchpad models")).map((e) => e.textContent);
    if (JSON.stringify(heads) !== JSON.stringify(["More Launchpad models2"])) return "list heading: " + JSON.stringify(heads);
    const one = makePage({ routes: (path, ...args) => path === "/api/models" ? { models: models.slice(0, 1) } : base(path, ...args) });
    await one.start();
    if (one.el("home-model").all().some((e) => e.hasClass("model-row"))) return "a single model is listed again under its hero";
    if (!one.el("home-model").all().some((e) => e.hasClass("console-hero"))) return "a single model lost its hero";
  },
  async "Home lists every model under 'Launchpad models' when none is shown large"() {
    const models = [{ kind: "model", id: "Ok.gguf", size: 1e9, modified: 1 }, { kind: "model", id: "Two.gguf", size: 1e9, modified: 0 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT, llama_server: false }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
    await p.start();
    if (p.el("home-model").all().some((e) => e.hasClass("console-hero"))) return "a hero without llama-server";
    const rows = p.el("home-model").all().filter((e) => e.hasClass("model-row"));
    if (rows.length !== 2) return "rows: " + rows.length;
    const heads = p.el("home-model").all().filter((e) => e.tagName === "H2" && e.textContent.includes("Launchpad models")).map((e) => e.textContent);
    if (JSON.stringify(heads) !== JSON.stringify(["Launchpad models2"])) return "list heading: " + JSON.stringify(heads);
  },
  async "Home's load meters follow /api/now every 5 seconds while Home is open, drop a reading that stops coming, and stop when Home is left"() {
    const answers = [
      { memory: { used_mb: 8192, total_mb: 32768 }, cpu: { percent: 10 } },
      { memory: { used_mb: 16384, total_mb: 32768 }, cpu: { percent: 80 } },
      { cpu: { percent: 30 } }];
    let reads = 0;
    const models = [{ kind: "model", id: "A.gguf", size: 1e9 }];
    const base = chatRoutes({ state: { ...STATE, chat: IDLE_CHAT }, progress: { state: "idle" }, chats: [IDLE_CHAT] });
    const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models }
      : path === "/api/now" ? answers[Math.min(reads++, answers.length - 1)] : base(path, ...args) });
    await p.start();
    const panel = () => p.el("home-model").all().filter((e) => e.hasClass("console-system")).map((e) => e.textContent).join("");
    if (!panel().includes("25%") || !panel().includes("10%")) return "first reading: " + panel();
    await p.advance(5000);
    if (!panel().includes("50%") || !panel().includes("80%") || panel().includes("25%")) return "second reading not shown: " + panel();
    await p.advance(5000);
    if (panel().includes("Memory") || !panel().includes("30%")) return "a memory figure stayed after it stopped coming: " + panel();
    p.location.hash = "#settings";
    await p.settle();
    const before = reads;
    await p.advance(20000);
    if (reads !== before) return "/api/now was still read " + (reads - before) + " times after Home was left";
  },
  async "Home System panel names the acceleration mode while a model runs, and says nothing when the mode is unknown"() {
    const models = [{ kind: "model", id: "A.gguf", size: 1e9 }];
    for (const [mode, want, other] of [["gpu", "GPU acceleration", "CPU mode"], ["cpu", "CPU mode", "GPU acceleration"], [undefined, "", ""]]) {
      const state = { ...STATE, chat: RUNNING, ram_gb: 16, cores: 8, mode };
      const base = chatRoutes({ state, progress: { state: "idle" }, chats: [RUNNING] });
      const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
      await p.start();
      const panel = p.el("home-model").all().filter((e) => e.hasClass("console-system"));
      if (panel.length !== 1) return "mode " + mode + ": panel count " + panel.length;
      const text = panel[0].textContent;
      if (want && !text.includes(want)) return "mode " + mode + ": missing " + want + " in: " + text;
      if (other && text.includes(other)) return "mode " + mode + ": wrongly says " + other + " in: " + text;
      if (!want && (text.includes("GPU acceleration") || text.includes("CPU mode"))) return "unknown mode was guessed: " + text;
    }
  },

  async "Labs opens Decisions only when offered by the running model"() {
    const url = "http://127.0.0.1:8081/decisions/";
    for (const chat of [RUNNING, { ...RUNNING, pages: [{ id: "decisions", url }] }]) {
      const p = makePage({ hash: "#labs", routes: chatRoutes({ progress: { state: "idle" }, chats: [chat] }) });
      await p.start();
      const links = p.el("decision-lab").all().filter((e) => e.tagName === "A");
      if (chat.pages ? links.length !== 1 || links[0].getAttribute("href") !== url : links.length) return "bad Decisions destination";
      if (chat.pages && links[0].getAttribute("data-look") === null) return "the link does not carry the design";
    }
  },

  async "Settings syncs the machine and Labs owns speech downloads"() {
    let n = 0;
    const base = routes({ current: { state: "idle" } });
    const p = makePage({ hash: "#settings", routes: (path, ...args) => path === "/api/hardware/sync"
      ? ++n === 1 ? { ...STATE, ram_gb: 64 } : { error: "No memory reading" } : base(path, ...args) });
    await p.start();
    if (p.visible() !== "v-tools" || p.state.calls.includes("/api/whisper")) return "wrong Settings view";
    await p.click("sync-machine");
    if (!p.text("machine-summary").includes("64 GB")) return "stale memory";
    await p.click("sync-machine");
    if (!p.text("sync-note").includes("No memory reading") || !p.text("machine-summary").includes("64 GB")) return "lost sync error or last reading";
    await p.click("labs-btn");
    if (p.visible() !== "v-labs" || !p.state.calls.includes("/api/whisper")) return "missing labs";
  },

  async "opening the tools view during a download is not undone by progress polling"() {
    const job = { current: DOWNLOADING };
    const p = makePage({ routes: routes(job) });
    await p.start();
    if (p.visible() !== "v-install") return "after reload during a download expected v-install, got " + p.visible();
    await p.click("tools-btn");
    if (p.visible() !== "v-tools") return "tools view did not open: " + p.visible();
    await p.advance(3000);
    if (p.visible() !== "v-tools") return "polling switched the view to " + p.visible();
    await p.click("tools-back");
    if (p.visible() !== "v-install") return "Back should restore the running download, got " + p.visible();
  },

  async "a download that finishes while the tools view is open is shown after Back"() {
    const job = { current: DOWNLOADING };
    const p = makePage({ routes: routes(job) });
    await p.start();
    await p.click("tools-btn");
    job.current = { state: "done", title: "Qwen", bench: "ok", tps: 20 };
    await p.advance(2000);
    if (p.visible() !== "v-tools") return "the result replaced the tools view: " + p.visible();
    await p.click("tools-back");
    if (p.visible() !== "v-done") return "Back should show the finished job, got " + p.visible();
    if (!p.text("d-text").includes("Qwen is downloaded")) return "result text missing: " + p.text("d-text");
    await p.click("tools-btn");
    await p.click("home-btn");
    if (p.visible() !== "v-use") return "Home replayed an already seen download result";
  },

  async "a download that fails while the tools view is open is shown after Back"() {
    const job = { current: DOWNLOADING };
    const p = makePage({ routes: routes(job) });
    await p.start();
    await p.click("tools-btn");
    job.current = { state: "error", error: "disk full" };
    await p.advance(2000);
    if (p.visible() !== "v-tools") return "the error replaced the tools view: " + p.visible();
    await p.click("tools-back");
    if (p.visible() !== "v-error" || !p.text("e-text").includes("disk full")) return "Back should show the error, got " + p.visible();
  },

  async "with no job, Back from the tools view returns to the first screen"() {
    const p = makePage({ routes: routes({ current: { state: "idle" } }) });
    await p.start();
    await p.click("tools-btn");
    if (p.visible() !== "v-tools") return "tools view did not open";
    await p.click("tools-back");
    if (p.visible() !== "v-use") return "expected v-use, got " + p.visible();
  },

  async "the /#tools link opens the tools view, even while a download is running"() {
    for (const current of [{ state: "idle" }, DOWNLOADING]) {
      const p = makePage({ hash: "#tools", routes: routes({ current }) });
      await p.start();
      await p.advance(2000);
      if (p.visible() !== "v-tools") return `state ${current.state}: expected v-tools, got ${p.visible()}`;
    }
  },

  async "a finished job that was dismissed does not come back through the tools view"() {
    const job = { current: { state: "done", title: "Qwen", bench: "ok", tps: 20 } };
    const p = makePage({ routes: routes(job) });
    await p.start();
    await p.click("again");                         // user clicked "Get another model"
    if (p.visible() !== "v-use") return "expected v-use after dismissing, got " + p.visible();
    await p.click("tools-btn");
    await p.click("tools-back");
    if (p.visible() !== "v-use") return "old result reappeared: " + p.visible();
  },

  async "each tool card shows a start command, or the missing setup step"() {
    const p = makePage({ routes: routes({ current: { state: "idle" } }) });
    await p.start();
    await p.click("tools-btn");
    const text = p.text("tools-list");
    if (!/Start it with:\s+ollama serve/.test(text)) return "start command missing: " + text;
    if (!text.includes("llama-server was not found")) return "setup step missing: " + text;
    if (/\b(undefined|null)\b/.test(text)) return "undefined or null leaked into the page: " + text;
    if (!text.includes("Download it from lmstudio.ai")) return "install hint missing for a tool that was not found";
    if (!p.button("tools-list", "Copy")) return "no copy button for a runnable install command";
  },
  async "a slow Hub search that finishes after the user chose something else is discarded"() {
    let release;
    const gate = new Promise((r) => (release = r));
    const model = (id, title) => ({ id, title, verdict: "smooth", where: "cpu", size_h: "1 GB", have: false, note: "" });
    const p = makePage({
      routes: (path, _o, full) => {
        if (path === "/api/state") return STATE;
        if (path === "/api/progress") return { state: "idle" };
        if (path === "/api/recommend") return { models: [full.includes("use=chat") ? model("c1", "Chat Model") : model("k1", "Code Model")] };
        if (path === "/api/more") return full.includes("use=chat") ? gate.then(() => ({ models: [model("s1", "Stale Hub Model")] })) : { models: [model("n1", "Fresh Hub Model")] };
        return {};
      },
    });
    await p.start();
    await p.click("tiles");                                    // no-op: the container itself
    p.button("tiles", "General chat").click(); await p.settle();
    if (p.visible() !== "v-pick") return "chat recommendations did not open: " + p.visible();
    await p.click("more-btn");                                 // search starts, answer is held back
    await p.click("back");                                     // "Change"
    p.button("tiles", "Writing code").click(); await p.settle();
    release(); await p.settle();
    if (p.text("others").includes("Stale Hub Model")) return "old search results were added to the new recommendations";
    if (p.el("more-wrap").hidden) return "the new selection lost its search button";
    await p.click("more-btn");
    if (!p.state.calls.some((c) => c.startsWith("/api/more?use=coding"))) return "search was blocked by the old request: " + p.state.calls.join(" ");
    if (!p.text("others").includes("Fresh Hub Model")) return "new search results missing: " + p.text("others");
  },

  async "GET requests that ask the network carry the page token"() {
    const seen = {};
    const p = makePage({
      routes: (path, opts) => {
        seen[path] = opts && opts.headers && opts.headers["X-LP-Token"];
        if (path === "/api/state") return STATE;
        if (path === "/api/progress") return { state: "idle" };
        if (path === "/api/recommend") return { models: [{ id: "c1", title: "Chat Model", verdict: "smooth", where: "cpu", size_h: "1 GB", have: false, note: "" }] };
        if (path === "/api/more") return { models: [] };
        return {};
      },
    });
    await p.start();
    p.button("tiles", "General chat").click(); await p.settle();
    await p.click("more-btn");
    if (seen["/api/more"] !== TOKEN) return "/api/more went without the token: " + JSON.stringify(seen);
  },

  async "a failed Hub search shows a message and can be tried again"() {
    let n = 0;
    const p = makePage({
      routes: (path) => {
        if (path === "/api/state") return STATE;
        if (path === "/api/progress") return { state: "idle" };
        if (path === "/api/recommend") return { models: [{ id: "c1", title: "Chat Model", verdict: "smooth", where: "cpu", size_h: "1 GB", have: false, note: "" }] };
        if (path === "/api/more") return ++n === 1 ? { __reject: "Failed to fetch" } : { models: [{ id: "h1", title: "Hub Model", verdict: "usable", where: "cpu", size_h: "2 GB", have: false, note: "" }] };
        return {};
      },
    });
    await p.start();
    p.button("tiles", "General chat").click(); await p.settle();
    await p.click("more-btn");
    if (p.visible() !== "v-pick") return "a failed search should stay on the picks, got " + p.visible();
    if (!/could not|couldn't|try again/i.test(p.text("others"))) return "no message after the failure: " + p.text("others");
    if (p.el("more-wrap").hidden) return "no way to search again";
    await p.click("more-btn");
    if (n !== 2) return "second search never ran (stuck busy): " + n;
    if (!p.text("others").includes("Hub Model")) return "results missing after retry";
  },

  async "a failed progress request does not stop the progress updates"() {
    for (const failure of [{ __reject: "Failed to fetch" }, { __badjson: true }]) {
      let calls = 0;
      const p = makePage({
        routes: (path) => {
          if (path === "/api/state") return STATE;
          if (path !== "/api/progress") return {};
          calls++;
          if (calls === 2) return failure;                 // 1 = page load, 2 = first poll
          return calls < 5 ? DOWNLOADING : { state: "done", title: "Qwen", bench: "ok", tps: 20 };
        },
      });
      await p.start();
      await p.advance(5000);
      if (p.visible() !== "v-done") return `after ${Object.keys(failure)[0]}: polling stopped, showing ${p.visible()} (${calls} requests)`;
    }
  },

  async "a server that stays unreachable ends in an error, not an endless wait"() {
    let calls = 0;
    const p = makePage({
      routes: (path) => {
        if (path === "/api/state") return STATE;
        if (path !== "/api/progress") return {};
        return ++calls === 1 ? DOWNLOADING : { __reject: "Failed to fetch" };
      },
    });
    await p.start();
    await p.advance(60000);
    if (p.visible() !== "v-error") return "expected v-error, got " + p.visible();
  },

  async "a failed start of the download and a failed page load both show an error"() {
    const rec = { models: [{ id: "c1", title: "Chat Model", verdict: "smooth", where: "cpu", size_h: "1 GB", have: false, note: "" }] };
    const p = makePage({
      routes: (path) => {
        if (path === "/api/state") return STATE;
        if (path === "/api/progress") return { state: "idle" };
        if (path === "/api/recommend") return rec;
        if (path === "/api/install") return { __reject: "Failed to fetch" };
        return {};
      },
    });
    await p.start();
    p.button("tiles", "General chat").click(); await p.settle();
    p.button("top", "Get this model").click(); await p.settle();
    if (p.visible() !== "v-error") return "install failure: expected v-error, got " + p.visible();
    const q = makePage({ routes: (path) => (path === "/api/state" ? { __reject: "Failed to fetch" } : {}) });
    await q.start();
    if (q.visible() !== "v-error") return "page load failure: expected v-error, got " + q.visible();
  },

  // --- Commands: the page shows exactly what the server built for this OS (rule 3), never its own guesses ---
  async "download commands on screen are the server's, during a download and after a failure"() {
    let job = { state: "downloading", title: "Qwen", done: 1, total: 4, source: "terminal", repo: "q/Q-GGUF", file: "q.gguf", commands: [RESUME, MANUAL] };
    const p = makePage({ routes: (path) => (path === "/api/state" ? STATE : path === "/api/progress" ? job : {}) });
    await p.start();
    if (p.visible() !== "v-install") return "expected v-install, got " + p.visible();
    const box = p.text("i-terminal-box");
    if (!box.includes("RESUME-CMD") || !box.includes("MANUAL-CMD")) return "server commands missing: " + box;
    if (/python3|curl -L -C/.test(box)) return "page built its own command: " + box;
    job = { state: "error", error: "Network interrupted", commands: [RESUME] };
    await p.advance(600);
    if (p.visible() !== "v-error") return "expected v-error, got " + p.visible();
    const err = p.text("e-terminal-box");
    if (!err.includes("RESUME-CMD")) return "resume command missing after failure: " + err;
    if (/python3|curl/.test(err)) return "page built its own command: " + err;
  },

  async "Stop waits for cancellation, then Resume requests the same model with the page token"() {
    let download = { ...DOWNLOADING, id: "q/Q-GGUF|q.gguf", commands: [RESUME, MANUAL] };
    const posts = [];
    const p = makePage({ routes: (path, opts) => {
      if (path === "/api/state") return STATE;
      if (path === "/api/progress") return download;
      if (opts.method === "POST") {
        posts.push({ path, token: opts.headers["X-LP-Token"], body: JSON.parse(opts.body) });
        if (path === "/api/install") download = { ...download, state: "downloading" };
        return { ok: true };
      }
      return {};
    } });
    await p.start();
    const stop = p.el("i-stop");
    if (!stop || stop.hidden || stop.disabled) return "no Stop download during a page download";
    await p.click("i-stop");
    if (!stop.disabled || !/Stopping/.test(p.text("install-title"))) return "cancel request was not shown as pending";
    await p.advance(500);
    if (p.visible() !== "v-install") return "the page reported stopped before confirmation";
    download = { ...download, state: "cancelled" };
    await p.advance(500);
    if (p.visible() !== "v-error" || p.text("error-title") !== "Download stopped" || !/kept/i.test(p.text("e-text")))
      return "no stopped result with a partial-file explanation";
    if (p.text("retry") !== "Resume download" || p.el("retry").hidden) return "no Resume action";
    await p.click("retry");
    if (p.visible() !== "v-install" || stop.hidden || stop.disabled) return "resumed job has no live controls";
    const expected = [{ path: "/api/install/cancel", token: TOKEN, body: {} },
      { path: "/api/install", token: TOKEN, body: { id: download.id } }];
    if (JSON.stringify(posts) !== JSON.stringify(expected)) return "wrong stop/resume calls: " + JSON.stringify(posts);
  },

  async "terminal downloads and the speed test have no Stop download action"() {
    const id = "q/Q-GGUF|q.gguf";
    let download = { ...DOWNLOADING, id, source: "terminal", commands: [RESUME] };
    const p = makePage({ routes: (path) => path === "/api/state" ? STATE : path === "/api/progress" ? download : {} });
    await p.start();
    if (!p.el("i-stop") || !p.el("i-stop").hidden || !/terminal/.test(p.text("i-hint"))) return "terminal download had the wrong controls";
    download = { ...DOWNLOADING, id, state: "testing" };
    await p.advance(500);
    if (!p.el("i-stop").hidden || !/speed test/i.test(p.text("install-title")) || !/downloaded/i.test(p.text("i-text")))
      return "testing did not show that the download was finished";
  },

  async "a refused Stop follows progress and leaves a web download stoppable"() {
    const download = { ...DOWNLOADING, id: "q/Q-GGUF|q.gguf" };
    const p = makePage({ routes: (path) => path === "/api/state" ? STATE : path === "/api/progress" ? download
      : path === "/api/install/cancel" ? { ok: false } : {} });
    await p.start();
    await p.click("i-stop");
    if (p.el("i-stop").disabled || !/Downloading/.test(p.text("install-title"))) return "refused Stop left the job stuck in Stopping";
    if (!/could not stop/i.test(p.text("i-stop-error"))) return "no reason to try Stop again";
  },

  async "terminal failures direct the user to the terminal, while web failures can retry the same file"() {
    for (const source of ["terminal", undefined]) {
      const progress = { ...DOWNLOADING, id: "q/Q-GGUF|q.gguf", source, commands: [RESUME] };
      let download = progress;
      const p = makePage({ routes: (path) => path === "/api/state" ? STATE : path === "/api/progress" ? download : {} });
      await p.start();
      download = { ...progress, state: "error", error: "Connection lost" };
      await p.advance(500);
      if (p.visible() !== "v-error" || p.text("error-title") !== "Download failed" || !p.text("e-text").includes("Connection lost"))
        return "download failure was not explained";
      const details = p.el("e-terminal-box").querySelector("details");
      if (!details || details.getAttribute("open") !== null || !details.text().includes(RESUME.cmd)) return "missing collapsed terminal recovery command";
      if (source ? !p.el("retry").hidden || !/terminal/i.test(p.text("e-hint"))
        : p.el("retry").hidden || p.text("retry") !== "Retry download") return "wrong recovery for " + (source || "web") + " download";
    }
  },

  async "download completion says the speed test was skipped for another model"() {
    const model = { state: "done", title: "Qwen", id: "q/Q-GGUF|q.gguf", tps: 0, bench: "busy" };
    const p = makePage({ routes: finishing(STATE, model) });
    await p.start();
    await p.advance(600);
    if (!p.text("d-text").includes("The speed test was skipped because another model was running.")) return "not said: " + p.text("d-text");
    if (/llama-bench|tokens a second/.test(p.text("d-text"))) return "wrong benchmark message: " + p.text("d-text");
  },

  async "download completion distinguishes an unavailable speed test from a failed one"() {
    const model = { state: "done", title: "Qwen", id: "q/Q-GGUF|q.gguf", tps: 0 };
    for (const bench of ["skipped", "failed"]) {
      const p = makePage({ routes: finishing(STATE, { ...model, bench }) });
      await p.start();
      await p.advance(600);
      if (p.text("done-title") !== "Model downloaded" || !p.el("d-badge").hidden) return "download status claimed the model was running";
      const status = p.text("d-text");
      if (bench === "skipped" ? !/llama-bench/.test(status) || /llama\.cpp is not installed/.test(status)
        : !/speed test failed/i.test(status) || /skipped/.test(status)) return "wrong benchmark message: " + status;
      if (p.state.calls.includes("/api/chat/start")) return "completion started the chat";
    }
  },

  async "launch exposes exact command and settings through disclosures, then reports real readiness"() {
    const p = makePage({ routes: chatRoutes({ preview: PRESET_PREVIEW, chats: [IDLE_CHAT, STARTING, RUNNING] }) });
    await p.start();
    await p.advance(600);
    const settings = p.el("chat-settings");
    const command = findEl(p.el("done-next"), (e) => e.tagName === "DETAILS" && e.text().includes("CMD-AUTO"));
    if (!command || command.getAttribute("open") !== null || !settings || settings.getAttribute("open") !== null)
      return "command or settings shown outside closed disclosures";
    settings.setAttribute("open", "");
    const preset = p.button("chat-settings", "Short chats");
    preset.focus(); preset.click(); await p.settle();
    if (p.el("chat-settings").getAttribute("open") === null || p.focused() !== p.button("chat-settings", "Short chats"))
      return "changing settings lost the open disclosure or keyboard focus";
    if (!p.text("done-next").includes("CMD-SHORT")) return "selected preset's exact command is missing";
    p.button("done-next", "Start the Model").click(); await p.settle();
    if (p.text("done-title") !== "Loading the model…" || !p.el("d-badge").hidden) return "a loading model was reported as ready";
    await p.advance(3000);
    if (p.text("done-title") !== "Model running" || p.el("d-badge").hidden) return "running status missing";
    p.button("chat-box", "Stop").click(); await p.settle();
    if (p.text("done-title") !== "Model stopped" || !p.el("d-badge").hidden) return "stopped model still appears ready";
  },

  async "the done screen says to install llama.cpp first when llama-server is missing"() {
    const done = { state: "done", title: "Qwen", bench: "skipped", tps: 0 };
    const missing = { ...STATE, llama_server: false, llama_install: { install: "brew install llama.cpp", install_cmd: "brew install llama.cpp" } };
    const p = makePage({ routes: finishing(missing, done) });
    await p.start();
    await p.advance(600);
    if (p.visible() !== "v-done") return "expected v-done, got " + p.visible();
    const t = p.text("done-next");
    if (!t.includes("brew install llama.cpp")) return "install step missing: " + t;
    if (!/llama\.cpp is not installed|install llama\.cpp/i.test(t)) return "no explanation: " + t;
    const ok = makePage({ routes: finishing(STATE, done) });
    await ok.start();
    await ok.advance(600);
    if (!ok.text("done-next").includes("serve-it")) return "serve command missing when llama-server exists";
    if (ok.text("done-next").includes("Download a Linux release")) return "install step shown although llama-server exists";
  },

  async "with no install text from the server the page names where llama.cpp builds come from, not a README step"() {
    // The README has no install steps, so the page never says "See the README for install steps." when the server sends none.
    const noText = (llama_install) => makePage({ routes: (path) => (path === "/api/state" ? { ...STATE, llama_server: false, llama_install } : { state: "idle" }) });
    for (const li of [{}, { install: "" }]) {
      const p = noText(li);
      await p.start();
      const w = p.text("warn");
      if (/README/.test(w)) return "the warning still sends the user to the README: " + w;
      if (!w.includes("github.com/ggml-org/llama.cpp/releases")) return "the warning does not say where builds come from: " + w;
    }
    // After a model download, with no way to install here (no button): the same words, not a README step.
    const p = makePage({ routes: finishing({ ...STATE, llama_server: false, llama_install: {} }, { state: "done", title: "Qwen", bench: "skipped", tps: 0 }) });
    await p.start();
    await p.advance(600);
    if (p.visible() !== "v-done") return "expected v-done, got " + p.visible();
    const t = p.text("done-next");
    if (/README/.test(t)) return "the done screen sends the user to the README: " + t;
    if (!t.includes("github.com/ggml-org/llama.cpp/releases")) return "the done screen does not say where builds come from: " + t;
  },

  async "the llama.cpp warning gives this computer's install step, with a copy button only for a command"() {
    const text = makePage({ routes: (path) => (path === "/api/state" ? { ...STATE, llama_server: false } : { state: "idle" }) });
    await text.start();
    const w = text.text("warn");
    if (!w.includes("Download a Linux release")) return "OS install step missing: " + w;
    if (w.includes("README")) return "still sends the user to the README: " + w;
    if (text.button("warn", "Copy")) return "copy button for plain text";
    const cmd = makePage({ routes: (path) => (path === "/api/state" ? { ...STATE, llama_server: false, llama_install: { install: "winget install ggml.llamacpp", install_cmd: "winget install ggml.llamacpp" } } : { state: "idle" }) });
    await cmd.start();
    if (!cmd.button("warn", "Copy")) return "no copy button for a runnable install command";
  },

  async "the done screen has no stray text on any OS when llama.cpp is installed"() {
    // Review finding: on Linux the optional double-click tip is undefined and replaceChildren(..., null) printed "null".
    const done = { state: "done", title: "Qwen", bench: "ok", tps: 20 };
    for (const os of ["linux", "mac", "windows"]) {
      const p = makePage({ routes: finishing({ ...STATE, os }, done) });
      await p.start();
      await p.advance(600);
      const t = p.text("done-next");
      if (/\b(null|undefined)\b/.test(t)) return `${os}: stray text on the done screen: ${t}`;
      if (/double-click/.test(t)) return `${os}: a double-click tip names a launcher that no longer exists: ${t}`;
    }
  },

  // --- Navigation: views live in the URL, so browser Back/Forward and bookmarks work ---
  async "browser Back and Forward move between views"() {
    const p = makePage({ routes: idle((path) => (path === "/api/tools" ? TOOLS : path === "/api/models" ? { models: [] } : {})) });
    await p.start();
    await p.click("models-btn");
    if (p.visible() !== "v-models" || p.location.hash !== "#models") return "models: " + p.visible() + " " + p.location.hash;
    await p.click("tools-btn");
    if (p.visible() !== "v-tools" || p.location.hash !== "#settings") return "tools: " + p.visible() + " " + p.location.hash;
    await p.back();
    if (p.visible() !== "v-models") return "Back from tools should show My models, got " + p.visible();
    await p.back();
    if (p.visible() !== "v-use") return "Back again should show the first screen, got " + p.visible();
    await p.forward();
    if (p.visible() !== "v-models") return "Forward should show My models again, got " + p.visible();
  },

  async "one header links to Home, My models, Discover, Labs, Settings and Guard"() {
    const p = makePage({ routes: idle(() => ({})) });
    await p.start();
    const tabs = p.el("page-links").all().filter((e) => e.tagName === "A").map((e) => [e.textContent.trim(), e.getAttribute("href")]);
    if (JSON.stringify(tabs) !== JSON.stringify([["Home", "/"], ["My models", "/#models"], ["Discover", "/barometer"], ["Labs", "/#labs"], ["Settings", "/#settings"], ["Guard", "/guard"]])) return JSON.stringify(tabs);
    if (!p.button("tiles", "General chat") || p.el("steps").hidden) return "a first launch should show the guided chooser";
    if (p.el("radar-btn") || p.el("history-btn") || p.el("v-radar") || p.el("v-history")) return "a radar or What changed view is still on the setup page";
  },

  async "a returning user can start an installed model directly or choose a new one"() {
    const posts = [];
    const models = [{ id: "M.gguf", kind: "model", size: 12345 }, { id: "other.gguf.part", kind: "partial" }];
    const base = chatRoutes({ progress: { state: "idle" }, chats: [IDLE_CHAT], posts });
    const p = makePage({ routes: (path, ...args) => path === "/api/models" ? { models } : base(path, ...args) });
    await p.start();
    if (!p.el("steps").hidden || !p.el("chooser").hidden || !p.text("home-model").includes("M")) return "unexpected home: " + p.text("v-use");
    if (p.text("home-model").includes("other.gguf") || posts.length) return "offered a partial file or started automatically";
    await p.click("choose-model");
    if (p.el("chooser").hidden || !p.button("tiles", "General chat")) return "no way to pick another model";
    await p.click("home-btn");
    p.button("home-model", "Start the Model").click(); await p.settle();
    if (posts.length !== 1 || posts[0].body.id !== "local:M.gguf") return "unexpected start: " + JSON.stringify(posts);
  },

  async "a reloaded browser can recover a failed download by ID without starting it automatically"() {
    const progress = { state: "error", id: "org/example|model.gguf", title: "Test", error: "Connection lost" };
    const p = makePage({ routes: routes({ current: progress }) });
    await p.start();
    if (p.visible() !== "v-error" || p.text("retry") !== "Retry download" || p.state.calls.includes("/api/install")) return "missing retry";
    await p.click("home-btn");
    if (p.visible() !== "v-use") return "failed download stranded Home";
  },

  async "Home Configure opens the presets without starting or showing download steps"() {
    const posts = [];
    const base = chatRoutes({ progress: { state: "idle" }, chats: [IDLE_CHAT], preview: PRESET_PREVIEW, posts });
    const p = makePage({ routes: (path, ...args) => path === "/api/models"
      ? { models: [{ id: "M.gguf", kind: "model", size: 1000 }] } : base(path, ...args) });
    await p.start();
    p.button("home-model", "Configure").click(); await p.settle();
    const settings = p.el("done-next").querySelector("#chat-settings");
    if (!settings || settings.getAttribute("open") == null || !p.el("steps").hidden || posts.length) return "settings not ready or unexpected start";
  },

  async "the recommendation keeps its place and removes actions when another tab stops the model"() {
    const base = chatRoutes({ state: { ...STATE, chat: RUNNING }, progress: { state: "idle" }, chats: [STOPPED] });
    const p = makePage({ routes: (path, ...args) => path === "/api/recommend"
      ? { models: [{ id: "org/F|f.gguf", title: "Another model", repo: "org/F", verdict: "usable" }] }
      : base(path, ...args) });
    await p.start();
    await p.click("choose-model");
    p.button("tiles", "General chat").click(); await p.settle();
    if (!p.button("warn", "Stop")) return "lost the active model while picking";
    await p.advance(3100);
    if (p.visible() !== "v-pick" || !p.text("top").includes("Another model")) return "left the recommendation";
    if (p.button("warn", "Stop") || p.text("warn").includes("Open the chat")) return "still showing stopped model actions";
  },

  async "Home follows delayed start and stop replies after leaving the model screen"() {
    for (const action of ["start", "stop"]) {
      let resolve, current = action === "start" ? IDLE_CHAT : RUNNING;
      const base = chatRoutes({ chats: [current] });
      const p = makePage({ routes: (path, opts, full) => {
        if (path === "/api/chat/" + action) return new Promise((finish) => { resolve = finish; });
        if (path === "/api/chat") return { chat: current, preview: PREVIEW };
        if (path === "/api/models") return { models: [{ id: "M.gguf", kind: "model", size: 23 }] };
        return base(path, opts, full);
      } });
      await p.start(); await p.advance(1000);
      (action === "start" ? p.button("done-next", "Start the Model") : p.button("chat-box", "Stop")).click();
      await p.settle();
      await p.click("home-btn");
      current = action === "start" ? STARTING : STOPPED;
      resolve(current); await p.settle();
      if (p.visible() !== "v-use") return "late " + action + " left Home";
      if (action === "stop") {
        if (!p.button("home-model", "Start the Model") || p.button("warn", "Stop")) return "no way to restart";
      } else {
        if (p.button("home-model", "Start the Model") || !p.button("warn", "Stop")) return "contradictory start controls";
        current = RUNNING;
        await p.advance(1100);
        if (!p.text("warn").includes("Open the chat")) return "late start stopped polling";
      }
    }
  },

  async "an old router status cannot revive links after Stop"() {
    const running = { ...RUNNING, router: ["alpha", "beta"], api_url: "http://127.0.0.1:8083/v1" };
    let reply;
    const p = makePage({ hash: "#models", routes: (path) => {
      if (path === "/api/state") return { ...STATE, chat: running };
      if (path === "/api/chat") return new Promise((resolve) => { reply = resolve; });
      if (path === "/api/chat/stop") return STOPPED;
      if (path === "/api/models") return { models: [] };
      return {};
    } });
    await p.start();
    p.button("router-box", "Stop").click(); await p.settle();
    reply({ chat: running }); await p.settle();
    if (p.button("router-box", "Stop")) return "a stale response revived the stopped router";
  },

  async "Home follows startup, preserves focus during polling, and removes stopped chat links"() {
    const p = makePage({ routes: chatRoutes({ state: { ...STATE, chat: STARTING }, progress: { state: "idle" }, chats: [RUNNING, RUNNING, STOPPED] }) });
    await p.start();
    if (!p.el("steps").hidden || p.text("warn").includes("Open the chat")) return "wizard or premature chat link";
    await p.advance(1500);
    const stop = p.button("warn", "Stop");
    if (!stop || !p.text("warn").includes("Open the chat")) return "still starting: " + p.text("warn");
    await p.advance(3000);
    if (stop !== p.button("warn", "Stop")) return "replaced a focused control during polling";
    await p.advance(3000);
    if (p.text("warn").includes("Open the chat") || p.button("warn", "Stop")) return "stale controls";
  },

  async "Home never links to chat for a decision-only model"() {
    const chat = { ...RUNNING, url: null, decision_only: true, pages: [{ id: "decisions", url: "http://127.0.0.1:8081/decisions/" }] };
    const p = makePage({ routes: chatRoutes({ state: { ...STATE, chat }, progress: { state: "idle" }, chats: [chat] }) });
    await p.start();
    if (!p.text("warn").includes("Open Decisions") || p.text("warn").includes("Open the chat")) return p.text("warn") || "missing actions";
  },

  async "the old /#radar and /#history addresses go to the New models page"() {
    for (const [hash, to] of [["#radar", "/barometer"], ["#history", "/barometer#changes"]]) {
      const p = makePage({ hash, routes: idle(() => ({})) });
      await p.start();
      if (p.state.replaced !== to) return hash + " went to " + p.state.replaced;
    }
    const p = makePage({ routes: idle(() => ({})) });
    await p.start();
    p.location.hash = "#radar";
    await p.settle();
    if (p.state.replaced !== "/barometer") return "a #radar link followed inside the page went to " + p.state.replaced;
    for (const hash of ["#__proto__", "#constructor"]) {
      const q = makePage({ hash, routes: idle(() => ({})) });
      await q.start();
      if (q.state.replaced || q.visible() !== "v-use") return hash + ": " + q.state.replaced + " " + q.visible();
    }
  },

  async "the llama.cpp card on Settings leads to its install and update view, with words that fit its state"() {
    for (const [status, label] of [["installed", "Check for an update"], ["not-found", "Install llama.cpp"]]) {
      const tools = JSON.parse(JSON.stringify(TOOLS));
      tools.tools[1].status = status;
      const p = makePage({ routes: idle((path) => (path === "/api/tools" ? tools : {})) });
      await p.start();
      await p.click("tools-btn");
      const b = p.button("tools-list", label);
      if (!b) return status + ": no " + label + " button: " + p.text("tools-list");
      if (p.button("tools-list", "Install llama.cpp") && status === "installed") return "an installed llama.cpp is offered an install";
      b.click(); await p.settle();
      if (p.location.hash !== "#llama" || p.visible() !== "v-llama") return status + ": " + p.location.hash + " " + p.visible();
    }
    const p = makePage({ routes: idle((path) => (path === "/api/tools" ? TOOLS : {})) });
    await p.start();
    await p.click("tools-btn");
    if (p.button("tools-list", "Check for an update") && p.text("tools-list").split("Check for an update").length !== 2) return "the button is on more than the llama.cpp card";
  },

  async "the in-page Back link goes home and leaves a history entry"() {
    const p = makePage({ routes: idle((path) => (path === "/api/tools" ? TOOLS : {})) });
    await p.start();
    await p.click("tools-btn");
    await p.click("tools-back");
    if (p.visible() !== "v-use" || p.location.hash !== "") return "expected v-use with no hash, got " + p.visible() + " " + p.location.hash;
    await p.back();
    if (p.visible() !== "v-tools") return "browser Back should reopen tools, got " + p.visible();
  },

  async "the open view is marked in the nav and gets keyboard focus"() {
    const p = makePage({ routes: idle((path) => (path === "/api/tools" ? TOOLS : {})) });
    await p.start();
    await p.click("tools-btn");
    if (p.el("tools-btn").getAttribute("aria-current") !== "page") return "tools nav not aria-current";
    if (p.el("models-btn").getAttribute("aria-current") === "page") return "My models still marked current";
    const f = p.focused();
    if (!f || f.id !== "tools-title") return "focus should move to the view heading, got " + (f && f.id);
    await p.click("tools-back");
    if (p.el("tools-btn").getAttribute("aria-current") === "page") return "tools still marked current after going home";
  },

  // --- Honest feedback ---
  async "copying says so when the clipboard is blocked, and falls back when it can"() {
    const done = { state: "done", title: "Qwen", bench: "ok", tps: 20 };
    for (const [mode, want] of [["ok", /copied/i], ["fallback", /copied/i], ["denied", /select|press|ctrl|⌘/i]]) {
      const p = makePage({ clipboard: mode, routes: finishing(STATE, done) });
      await p.start();
      await p.advance(600);
      const btn = p.button("done-next", "Copy");
      if (!btn) return "no Copy button next to the serve command: " + p.text("done-next");
      btn.click(); await p.settle();
      const t = btn.text();
      if (!want.test(t)) return `${mode}: button says ${JSON.stringify(t)}`;
      if (mode === "denied" && /copied/i.test(t)) return "claimed Copied although copying failed";
    }
  },

  async "the progress bar reports its value to assistive technology"() {
    const p = makePage({ routes: (path) => (path === "/api/state" ? STATE : path === "/api/progress" ? { ...DOWNLOADING, commands: [] } : {}) });
    await p.start();
    if (p.el("bar").getAttribute("aria-valuenow") !== "50") return "aria-valuenow is " + p.el("bar").getAttribute("aria-valuenow");
  },

  async "a running chat shows what to type into other programs, with a copy button for each"() {
    const clients = { clients: [
      { id: "openai", label: "Any program that speaks the OpenAI API", kind: "values", text: "Address (base URL): http://127.0.0.1:8080/v1", note: "any name works" },
      { id: "continue", label: "Continue", kind: "file", text: "name: Local llama.cpp\nmodels:\n  - provider: llama.cpp", note: "" },
      { id: "aider", label: "aider", kind: "missing", text: "aider was not found on this computer", note: "" }] };
    const base = chatRoutes({ chats: [IDLE_CHAT, RUNNING] });
    const p = makePage({ routes: (path, opts, full) => (path === "/api/clients" ? clients : base(path, opts, full)) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(1100);
    const t = p.text("chat-box");
    if (!t.includes("Use it from other programs")) return "no panel for other programs: " + t;
    for (const want of ["http://127.0.0.1:8080/v1", "provider: llama.cpp", "aider was not found"])
      if (!t.includes(want)) return `missing "${want}": ` + t;
    const copies = [];
    const walk = (e) => { if (e.handlers && e.handlers.click && e.text().includes("Copy")) copies.push(e); (e.children || []).forEach(walk); };
    walk(p.el("chat-box"));
    if (copies.length < 3) return "expected a copy button for the command, each snippet and the address; found " + copies.length;
  },

  // --- Image support (a vision projector) on the done screen --------------------------------------------------
  async "image support is offered, downloads with progress, then the chat command loads it"() {
    const posts = [];
    let vis = { have: false, flag: true, file: "", available: { file: "mmproj-model-f16.gguf", size: 851443712 }, why: "", job: { state: "idle" } };
    const base = chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW });
    const chatCalls = [];
    const p = makePage({ routes: (path, opts, full) => {
      if (path === "/api/vision") return vis;
      if (path === "/api/vision/get") {
        posts.push(JSON.parse(opts.body));
        vis = { ...vis, job: { state: "downloading", done: 425721856, total: 851443712 } };
        return { ok: true };
      }
      if (path === "/api/chat" && full.includes("id=")) chatCalls.push(full);
      return base(path, opts, full);
    } });
    await p.start();
    await p.advance(1000);
    const btn = p.button("vision-box", "Add image support");
    if (!btn) return "no button to add image support: " + p.text("vision-box");
    if (!p.text("vision-box").includes("812 MB")) return "the download size is not shown: " + p.text("vision-box");
    btn.click(); await p.settle();
    if (posts.length !== 1 || posts[0].id !== "o/M-GGUF|m.gguf") return "the request was not sent: " + JSON.stringify(posts);
    await p.advance(1100);
    if (!p.text("vision-box").includes("50%")) return "no progress: " + p.text("vision-box");
    const before = chatCalls.length;
    vis = { ...vis, have: true, file: "mmproj-model-f16.gguf", available: null, job: { state: "done", file: "mmproj-model-f16.gguf" } };
    await p.advance(1100);
    if (!/Image support is on/.test(p.text("vision-box"))) return "not shown as on: " + p.text("vision-box");
    if (chatCalls.length === before) return "the chat command was not asked for again (it must now include --mmproj)";
    const n = chatCalls.length;
    await p.advance(5000);
    if (chatCalls.length !== n) return "kept polling after the download finished";
  },

  async "a model that does not read images shows no image box"() {
    const vis = { have: false, flag: true, file: "", available: null, why: "This model does not read images.", job: { state: "idle" } };
    const base = chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW });
    const p = makePage({ routes: (path, opts, full) => (path === "/api/vision" ? vis : base(path, opts, full)) });
    await p.start();
    await p.advance(1000);
    if (!p.el("vision-box").hidden) return "a box is shown for a text-only model: " + p.text("vision-box");
  },

  // --- My models: the models folder, and deleting with a second click -------------------------------------------
  async "My models lists the folder and deletes only after a second, explicit click"() {
    const posts = [];
    const list = { dir: "/p/models", total: 3e9, free: 50e9, models: [
      { id: "shape.gguf", kind: "model", size: 2.6e9, repo: "o/Shape-GGUF", files: ["shape.gguf"], arch: "llama", layers: 32, train_ctx: 131072, header_error: "" },
      { id: "x.gguf.part", kind: "partial", size: 4e8, repo: "", files: ["x.gguf.part"], header_error: "" },
      { id: "cut.gguf", kind: "incomplete", size: 1.68e9, need: 25.09e9, repo: "", files: ["cut.gguf"], header_error: "" }] };
    const after = { ...list, models: [list.models[1]], removed: ["shape.gguf"] };
    const p = makePage({ hash: "#models", routes: idle((path, opts) => {
      if (path === "/api/models") return list;
      if (path === "/api/models/delete") { posts.push(JSON.parse(opts.body)); return after; }
      return {};
    }) });
    await p.start();
    if (p.visible() !== "v-models") return "the /#models link did not open My models: " + p.visible();
    const t = p.text("models-list");
    for (const want of ["shape.gguf", "2.4 GB", "llama", "Unfinished download", "x.gguf.part", "cut.gguf"])
      if (!t.includes(want)) return `missing "${want}" in the list: ` + t;
    const d = p.text("model-detail");                    // the first runnable file is chosen when the page opens
    for (const want of ["shape", "o/Shape-GGUF", "2.4 GB", "llama", "Layers 32", "131,072 tokens"])
      if (!d.includes(want)) return `missing "${want}" in the panel: ` + d;
    if (!p.button("model-detail", "Pick to compare")) return "the whole model cannot be picked to compare";
    if (!p.text("models-sum").includes("46.6 GB free")) return "free space not shown: " + p.text("models-sum");
    chooseRow(p, "cut.gguf").click(); await p.settle();
    const c = p.text("model-detail");
    if (!c.includes("Incomplete file: 1.6 GB of 23.4 GB") || !c.includes("cannot load")) return "the cut file does not say why: " + c;
    if (c.includes("Split model")) return "a single file cut short is described as a split model: " + c;
    if (p.button("model-detail", "Pick to compare")) return "only the whole model can be picked to compare";
    chooseRow(p, "x.gguf.part").click(); await p.settle();
    if (p.button("model-detail", "Pick to compare")) return "an unfinished download can be picked to compare";
    chooseRow(p, "shape").click(); await p.settle();
    p.button("model-detail", "Delete").click(); await p.settle();
    if (posts.length) return "deleted on the first click";
    if (!p.text("model-detail").includes("Delete shape.gguf (2.4 GB)?")) return "no confirmation: " + p.text("model-detail");
    p.button("model-detail", "Cancel").click(); await p.settle();
    if (posts.length || p.text("model-detail").includes("Delete shape.gguf (2.4 GB)?")) return "Cancel did not cancel";
    p.button("model-detail", "Delete").click(); await p.settle();
    p.button("model-detail", "Yes, delete").click(); await p.settle();
    if (posts.length !== 1 || posts[0].id !== "shape.gguf") return "the delete was not sent once with the id: " + JSON.stringify(posts);
    if (p.text("models-list").includes("shape.gguf")) return "the list was not refreshed: " + p.text("models-list");
    if (p.text("model-detail").includes("o/Shape-GGUF")) return "the panel still shows the deleted model: " + p.text("model-detail");
  },

  async "My models: an active download does not invite a second download or deletion"() {
    const models = [{ id: "busy.gguf.part", kind: "partial", availability: "Downloading", size: 100, files: ["busy.gguf.part"] }];
    const p = makePage({ hash: "#models", routes: idle(path => path === "/api/models" ? { models, dir: "/p", total: 100 } : {}) });
    await p.start();
    chooseRow(p, "busy.gguf.part").click(); await p.settle();
    const detail = p.text("model-detail");
    if (!detail.includes("Downloading") || /again|missing|unfinished/i.test(detail)) return detail;
    for (const action of ["Use this model", "Pick to compare", "Delete"])
      if (p.button("model-detail", action)) return "active download offers " + action;
  },

  async "My models: a shortcut says it is one and why it cannot start, never incomplete or unfinished"() {
    const why = "This is a shortcut (a symbolic link) to a file in another place. Launchpad does not start a model through a shortcut.";
    const list = { dir: "/p/models", total: 2e9, free: 50e9, models: [
      { id: "a.gguf", kind: "model", size: 2e9, repo: "", files: ["a.gguf"], header_error: "", availability: "Ready to run" },
      { id: "linked.gguf", kind: "link", why, size: 7, repo: "", files: ["linked.gguf"], header_error: "", availability: "Shortcut: cannot start" },
      { id: "old.gguf", kind: "link", why, size: 7, repo: "", files: ["old.gguf"], header_error: "" }] };
    const p = makePage({ hash: "#models", routes: idle((path) => (path === "/api/models" ? list : {})) });
    await p.start();
    for (const id of ["linked.gguf", "old.gguf"]) {
      chooseRow(p, id).click(); await p.settle();
      const d = p.text("model-detail");
      if (!d.includes("Shortcut") || !d.includes(why)) return id + ": the panel does not say it is a shortcut and why: " + d;
      if (/incomplete|missing|unfinished/i.test(d)) return id + ": a shortcut is described as incomplete: " + d;
      if (p.button("model-detail", "Use this model") || p.button("model-detail", "Pick to compare")) return id + ": a shortcut offers a start";
    }
    const unfinished = p.button("models-filter", "Unfinished");
    if (unfinished && !unfinished.textContent.includes("0")) return "a shortcut is counted as unfinished: " + unfinished.textContent;
  },

  async "My models: each filter shows its count and narrows the list to that kind"() {
    const list = { dir: "/p/models", total: 3e9, free: 50e9, models: [
      { id: "a.gguf", kind: "model", size: 2e9, repo: "", files: ["a.gguf"], header_error: "" },
      { id: "b.gguf", kind: "model", size: 1e9, repo: "", files: ["b.gguf"], header_error: "" },
      { id: "mmproj-b.gguf", kind: "projector", size: 6e8, repo: "", files: ["mmproj-b.gguf"], header_error: "" },
      { id: "x.gguf.part", kind: "partial", size: 4e8, repo: "", files: ["x.gguf.part"], header_error: "" },
      { id: "cut.gguf", kind: "incomplete", size: 1e9, need: 2e9, repo: "", files: ["cut.gguf"], header_error: "" }] };
    const p = makePage({ hash: "#models", routes: idle((path) => (path === "/api/models" ? list : {})) });
    await p.start();
    const want = { "All": "5", "Models": "2", "Image support": "1", "Unfinished": "2" };
    for (const [label, n] of Object.entries(want)) {
      const b = p.button("models-filter", label);
      if (!b) return "no " + label + " filter: " + p.text("models-filter");
      if (!b.textContent.includes(n)) return label + " count: " + b.textContent;
    }
    if (p.button("models-filter", "All").getAttribute("aria-pressed") !== "true") return "All is not chosen first";
    p.button("models-filter", "Unfinished").click(); await p.settle();
    const t = p.text("models-list");
    if (!t.includes("x.gguf.part") || !t.includes("cut.gguf") || t.includes("a.gguf") || t.includes("mmproj-b.gguf"))
      return "Unfinished shows: " + t;
    if (p.button("models-filter", "Unfinished").getAttribute("aria-pressed") !== "true") return "Unfinished is not marked chosen";
    p.button("models-filter", "All").click(); await p.settle();
    if (!p.text("models-list").includes("a.gguf")) return "All did not bring everything back: " + p.text("models-list");
  },

  async "My models: a kind with nothing in it says so instead of an empty list"() {
    const list = { dir: "/p/models", total: 1e9, free: 50e9, models: [{ id: "a.gguf", kind: "model", size: 1e9, repo: "", files: ["a.gguf"], header_error: "" }] };
    const p = makePage({ hash: "#models", routes: idle((path) => (path === "/api/models" ? list : {})) });
    await p.start();
    p.button("models-filter", "Unfinished").click(); await p.settle();
    if (!/Nothing here/.test(p.text("models-list"))) return "empty kind: " + p.text("models-list");
  },

  async "My models: runnable files come first with their model names, the primary action on the row and file management in the panel"() {
    const list = { dir: "/p/models", total: 3e9, free: 50e9, models: [
      { id: "interrupted.gguf.part", kind: "partial", size: 2e9, files: ["interrupted.gguf.part"] },
      { id: "example-Q4_K_M.gguf", kind: "model", name: "Example 3B", size: 1e9, files: ["example-Q4_K_M.gguf"] },
    ] };
    const p = makePage({ hash: "#models", routes: idle((path) => (path === "/api/models" ? list : {})) });
    await p.start();
    const first = p.el("models-list").firstChild;
    if (!first.text().includes("Example 3B") || !first.text().includes("example-Q4_K_M.gguf")) return "first row: " + first.text();
    const use = p.button("models-list", "Use this model");
    if (!use || !first.contains(use)) return "the primary action is not on the runnable row";
    if (p.button("models-list", "Delete")) return "a destructive action sits in the list";
    if (!p.text("model-detail").includes("Example 3B") || !p.button("model-detail", "Delete"))
      return "the panel does not hold the chosen model's file management: " + p.text("model-detail");
    chooseRow(p, "interrupted.gguf.part").click(); await p.settle();
    if (!p.text("model-detail").includes("interrupted.gguf.part")) return "choosing a row did not change the panel";
    if (chooseRow(p, "interrupted.gguf.part").getAttribute("aria-pressed") !== "true") return "the chosen row is not marked";
  },
  async "My models: the rail's groups count and narrow the list, and a second click clears the choice"() {
    const list = { dir: "/p/models", total: 3e9, free: 50e9, models: [
      { id: "a.gguf", kind: "model", size: 1e9, arch: "llama", availability: "Ready to run", favourite: true, files: ["a.gguf"] },
      { id: "b.gguf", kind: "model", size: 1e9, arch: "qwen3moe", availability: "Ready to run", files: ["b.gguf"] },
      { id: "c.gguf", kind: "model", size: 1e9, arch: "llama", availability: "Insufficient hardware", files: ["c.gguf"] }] };
    const p = makePage({ hash: "#models", routes: idle((path) => (path === "/api/models" ? list : {})) });
    await p.start();
    const item = (label) => p.button("models-groups", label);
    for (const [label, n] of [["Ready to run", "2"], ["Favourites", "1"], ["llama", "2"], ["qwen3moe", "1"]])
      if (!item(label) || !item(label).textContent.includes(n)) return label + ": " + p.text("models-groups");
    if (item("Possible duplicates")) return "an empty group item is offered";
    item("llama").click(); await p.settle();
    let t = p.text("models-list");
    if (!t.includes("a.gguf") || !t.includes("c.gguf") || t.includes("b.gguf") || t.includes("qwen3moe")) return "Family llama shows: " + t;
    item("Ready to run").click(); await p.settle();
    t = p.text("models-list");
    if (t.includes("Insufficient hardware") || !t.includes("llama")) return "two groups are not combined: " + t;
    if (item("Ready to run").getAttribute("aria-pressed") !== "true") return "the choice is not marked";
    item("Ready to run").click(); await p.settle();
    if (!p.text("models-list").includes("Insufficient hardware")) return "a second click did not clear the choice";
  },

  async "My models: a late folder scan reveals why serving all files is unavailable"() {
    let finish;
    const p = makePage({ hash: "#models", routes: idle((path) => {
      if (path === "/api/models") return new Promise((resolve) => { finish = resolve; });
      if (path === "/api/router") return { available: false, why: "Missing router support" };
      return {};
    }) });
    await p.start();
    finish({ total: 1e9, free: 2e9, models: [{ id: "a.gguf", size: 1e9, kind: "model" }] });
    await p.settle();
    if (!p.text("router-box").includes("Missing router support")) return "lost the explanation when the scan finished";
  },

  async "My models: the running file opens the advertised page for that model"() {
    const list = { dir: "C:\\models", total: 3e9, free: 50e9, models: [
      { id: "example-q4.gguf", kind: "model", name: "Example 3B", size: 2e9, files: ["example-q4.gguf"] },
      { id: "example-q8.gguf", kind: "model", name: "Example 3B", size: 1e9, files: ["example-q8.gguf"] },
    ] };
    const page = { id: "decisions", url: "http://127.0.0.1:8081/decisions/" };
    let chat = { state: "running", model: "Example 3B", model_path: "C:\\models\\example-q8.gguf", pages: [page] };
    const p = makePage({ hash: "#models", routes: idle((path) => {
      if (path === "/api/models") return list;
      if (path === "/api/chat") return { chat };
      return {};
    }) });
    await p.start();
    const links = p.el("models-list").querySelectorAll("a");
    if (links.length !== 1 || links[0].getAttribute("href") !== page.url) return "the running model's Decisions link is missing or duplicated";
    if (!p.el("models-list").lastChild.contains(links[0])) return "the link is on the other file with the same model name";
    if (!p.el("models-list").lastChild.text().includes("Running")) return "the running row has no status";
    await p.advance(3100);
    if (!p.el("models-list").contains(links[0])) return "unchanged polling replaced a focused link";
    chat = { ...chat, model_path: "C:\\models\\example-q4.gguf" };
    await p.advance(3100);
    if (!p.el("models-list").firstChild.text().includes("Running")) return "running link did not move to the new file";
    chat = { state: "stopped" };
    await p.advance(3100);
    if (p.el("models-list").querySelector("a")) return "stopped model still offers a live link";
  },

  async "Compare: pick two models, run, and see their answers side by side with their speed"() {
    const posts = [];
    const two = { dir: "/p/models", total: 2, free: 9, models: ["a.gguf", "b.gguf"].map((id) => ({ id, kind: "model", size: 1e9, repo: "", files: [id], header_error: "" })) };
    const res = (f) => [{ prompt: "Explain", text: "[" + f + "] sky", tps: 40, first_ms: 12, tokens: 7, error: "" }];
    let cmp = { state: "idle", models: [], prompts: [] };
    const p = makePage({ hash: "#models", routes: idle((path, opts) => {
      if (path === "/api/models") return two;
      if (path === "/api/compare/start") {
        posts.push(JSON.parse(opts.body));
        cmp = { state: "running", prompts: ["Explain"], models: [{ file: "a.gguf", title: "a.gguf", state: "loading", results: [] }, { file: "b.gguf", title: "b.gguf", state: "waiting", results: [] }] };
        return cmp;
      }
      if (path === "/api/compare") return cmp;
      return {};
    }) });
    await p.start();
    if (p.button("compare-box", "Compare these")) return "Compare is offered before two models are picked";
    const help = p.el("compare-box").querySelector("details");
    if (!help || help.getAttribute("open") !== null) return "comparison instructions are expanded by default";
    p.button("model-detail", "Pick to compare").click(); await p.settle();     // a.gguf, chosen when the page opens
    if (!p.button("model-detail", "Picked") || !p.text("models-list").includes("Picked for comparison")) return "the pick is not shown";
    chooseRow(p, "b").click(); await p.settle();
    p.button("model-detail", "Pick to compare").click(); await p.settle();
    const go = p.button("compare-box", "Compare these");
    if (!go) return "no Compare button with two picked: " + p.text("compare-box");
    go.click(); await p.settle();
    if (posts.length !== 1 || posts[0].ids.join() !== "a.gguf,b.gguf") return "wrong models sent: " + JSON.stringify(posts);
    if (!/Loading a\.gguf/.test(p.text("compare-box"))) return "no progress: " + p.text("compare-box");
    if (p.el("compare-box").querySelector("details")) return "comparison progress should stay visible without expanding instructions";
    cmp = { state: "done", prompts: ["Explain"], models: [
      { file: "a.gguf", title: "a.gguf", state: "done", load_s: 1.5, tps: 40, results: res("a.gguf") },
      { file: "b.gguf", title: "b.gguf", state: "done", load_s: 2.5, tps: 20, results: res("b.gguf") }] };
    await p.advance(1100);
    const t = p.text("compare-box");
    for (const want of ["[a.gguf] sky", "[b.gguf] sky", "40.0 tokens/s", "20.0 tokens/s", "Explain"])
      if (!t.includes(want)) return `missing "${want}": ` + t;
    const calls = p.state.calls.filter((c) => c === "/api/compare").length;
    await p.advance(5000);
    if (p.state.calls.filter((c) => c === "/api/compare").length !== calls) return "kept polling after the comparison finished";
  },

  async "All my models at one address names the files it leaves out and why"() {
    // Found 2026-12-19: the router offered a PQ2_0 file that llama-server b13368 cannot load ("failed to load").
    const two = { dir: "/p/models", total: 3, free: 9, models: ["alpha.gguf", "beta.gguf"].map((id) => ({ id, kind: "model", size: 1e9, repo: "", files: [id], header_error: "" })) };
    const info = { available: true, why: "", models: ["alpha", "beta"], cmd: "llama-server --models-max 1", url: "http://127.0.0.1:8080/v1",
      left_out: [{ file: "Fork-PQ2_0.gguf", why: "This file has tensors of type 142" }] };
    const p = makePage({ hash: "#models", routes: idle((path) => path === "/api/models" ? two : path === "/api/router" ? info
      : path === "/api/chat" ? { chat: { state: "idle", log: [] } } : {}) });
    await p.start();
    const t = p.text("router-box");
    for (const want of ["Fork-PQ2_0.gguf", "type 142", "Left out"])
      if (!t.includes(want)) return `missing "${want}": ` + t;
  },
  async "All my models at one address: start the router, see the names to ask for, stop it"() {
    const posts = [];
    const two = { dir: "/p/models", total: 2, free: 9, models: ["alpha.gguf", "beta.gguf"].map((id) => ({ id, kind: "model", size: 1e9, repo: "", files: [id], header_error: "" })) };
    const info = { available: true, why: "", models: ["alpha", "beta"], cmd: "llama-server --port 8080 --models-preset X --models-max 1", url: "http://127.0.0.1:8080/v1" };
    let chat = { state: "idle", log: [] };
    const p = makePage({ hash: "#models", routes: idle((path, opts) => {
      if (path === "/api/models") return two;
      if (path === "/api/router") return info;
      if (path === "/api/compare") return { state: "idle", models: [], prompts: [] };
      if (path === "/api/router/start") { posts.push(path); chat = { state: "starting", model: "All my models (2)", router: ["alpha", "beta"], url: "http://127.0.0.1:8080/", port: 8080, log: [] }; return chat; }
      if (path === "/api/chat/stop") { posts.push(path); chat = { ...chat, state: "stopped" }; return chat; }
      if (path === "/api/chat") return { chat };
      return {};
    }) });
    await p.start();
    const t0 = p.text("router-box");
    if (!t0.includes("--models-max 1") || !t0.includes("one at a time")) return "the command or the memory rule is not shown: " + t0;
    const routerHelp = p.el("router-box").querySelector("details");
    if (!routerHelp || routerHelp.getAttribute("open") !== null || !routerHelp.contains(p.button("router-box", "Serve all my models")))
      return "router setup is outside its closed disclosure";
    p.button("router-box", "Serve all my models").click(); await p.settle();
    if (posts[0] !== "/api/router/start") return "not started: " + JSON.stringify(posts);
    if (!/Starting/.test(p.text("router-box"))) return "no starting state: " + p.text("router-box");
    chat = { ...chat, state: "running", api_url: "http://127.0.0.1:8083/v1" };
    await p.advance(1100);
    const t = p.text("router-box");
    for (const want of ["Serving 2 models", "http://127.0.0.1:8083/v1", "alpha", "beta"])
      if (!t.includes(want)) return `missing "${want}": ` + t;
    p.button("router-box", "Stop").click(); await p.settle();
    if (posts[1] !== "/api/chat/stop") return "Stop did not stop: " + JSON.stringify(posts);
    if (p.text("router-box").includes("Serving 2 models")) return "still shown as serving after Stop";
    chat = { state: "running", model_path: "/p/models/alpha.gguf", model: "alpha" };
    await p.advance(3100);
    if (!p.text("models-list").includes("Running")) return "library stopped following models after stopping the router";
    chat = { state: "stopped" };
    await p.advance(3100);
    // Review finding: a router that failed to start went back to the button without saying why.
    p.button("router-box", "Serve all my models").click(); await p.settle();
    chat = { ...chat, state: "failed", error: "llama-server stopped before it was ready (exit code 1).", log: ["error: unknown argument: --models-preset"] };
    await p.advance(1100);
    const f = p.text("router-box");
    if (!f.includes("stopped before it was ready") || !f.includes("unknown argument")) return "the failure is not shown: " + f;
  },

  async "a refused delete says why and keeps the model"() {
    const list = { dir: "/p/models", total: 1, free: 1, models: [{ id: "a.gguf", kind: "model", size: 1e9, repo: "", files: ["a.gguf"], header_error: "" }] };
    const p = makePage({ hash: "#models", routes: idle((path) => (path === "/api/models" ? list
      : path === "/api/models/delete" ? { error: "The chat is using this model. Stop the chat first, then delete it." } : {})) });
    await p.start();
    p.button("model-detail", "Delete").click(); await p.settle();
    p.button("model-detail", "Yes, delete").click(); await p.settle();
    const t = p.text("model-detail");
    if (!t.includes("Stop the chat first") || !p.text("models-list").includes("a.gguf")) return "the reason is not shown: " + t;
  },

  // --- Plain-language explanations next to the choice they affect ----------------------------------------------
  async "recommendations put comparable download, memory, speed and source evidence next to each choice"() {
    const model = { id: "o/Local-GGUF|m.gguf", title: "Local model", repo: "o/Local-GGUF", quant: "Q4_K_M",
      licence: "apache-2.0", licence_url: "https://huggingface.co/o/Local-GGUF", verdict: "usable", where: "cpu",
      need_mb: 3072, ctx: 4096, size_h: "2 GB", tps: 12, tps_source: "measured", have: true, choice_reason: "reuse" };
    const other = { ...model, title: "Download model", repo: "other/Download-GGUF", need_mb: 4096,
      licence_url: "https://huggingface.co/other/Download-GGUF", tps: 20, tps_source: "estimate", size_h: "3 GB", have: false };
    const localAlt = { ...model, id: "o/Alt|a.gguf", title: "Another local model", size_h: "1 GB" };
    const p = makePage({ routes: idle((path) => (path === "/api/recommend" ? { models: [model, other, localAlt] } : {})) });
    await p.start();
    p.button("tiles", "General chat").click(); await p.settle();
    if (p.visible() !== "v-pick") return "the pick view did not open: " + p.visible();
    const top = p.text("top"), alternatives = p.text("others");
    if (!top.includes("downloads 2 GB if") || !alternatives.includes("downloads 1 GB if"))
      return "a failed file check can trigger a download without showing its size";
    for (const [copy, expected] of [[top, ["Local file found", "3.0 GB", "4K context", "12 tokens/s measured", "o/Local-GGUF"]],
      [alternatives, ["3 GB download", "4.0 GB", "4K context", "20 tokens/s estimated", "other/Download-GGUF", "Licence: apache-2.0"]]]) {
      if (expected.some((value) => !copy.includes(value))) return "missing comparisons: " + copy;
    }
    if (top.includes("Best for")) return "the recommendation makes a blanket ranking claim: " + top;
    if (!p.button("top", "Use this model") || !p.button("others", "Get")) return "one of the choices cannot be selected";
  },

  async "a model that is not rated ok is a tight fit and says why, on the pick and in the list"() {
    const note = "Close other programs first, or take a smaller file.";
    const card = (id, title) => ({ id, title, repo: "a/" + title, quant: "Q4_K_M", verdict: "tight", where: "cpu",
      size_h: "2 GB", tps: 9, have: false, note: "", rating_note: note, commands: [] });
    const p = makePage({ routes: idle((path) => (path === "/api/recommend" ? { models: [card("a|m.gguf", "One"), card("b|m.gguf", "Two")] } : {})) });
    await p.start();
    p.button("tiles", "General chat").click(); await p.settle();
    for (const id of ["top", "others"]) {
      const text = p.text(id);
      if (!text.includes("Tight fit") || !text.includes(note)) return id + ": no tight fit with its reason: " + text;
      if (text.includes("may not load")) return id + ": it says it may not load: " + text;
    }
  },

  async "the recommended model explains its quantization, size and speed in plain words"() {
    const rec = (quant, tps) => ({ models: [{ id: "a|m.gguf", title: "Qwen3-4B", repo: "a/Qwen3-4B-GGUF", quant, verdict: "smooth",
      where: "gpu", size: 2.4e9, size_h: "2.4 GB", tps, have: false, note: "", commands: [] }] });
    const texts = {};
    for (const [quant, tps] of [["Q4_K_M", 40], ["Q8_0", 20], ["IQ2_XS", 60], ["Q1_0", 60], ["", 3]]) {
      const p = makePage({ routes: idle((path) => (path === "/api/recommend" ? rec(quant, tps) : {})) });
      await p.start();
      p.button("tiles", "General chat").click(); await p.settle();
      if (p.visible() !== "v-pick") return "the pick view did not open: " + p.visible();
      texts[quant] = p.text("top");
      if (!texts[quant].includes("What do these mean?")) return quant + ": no explanation on the card: " + texts[quant];
    }
    if (!/4-bit/.test(texts.Q4_K_M) || !/balance/.test(texts.Q4_K_M)) return "Q4_K_M is not explained: " + texts.Q4_K_M;
    if (!/8-bit/.test(texts.Q8_0) || !/twice/.test(texts.Q8_0)) return "Q8_0 is not explained: " + texts.Q8_0;
    // The owner's decision: very low-bit models (1-bit Bonsai, 2-bit) are where local inference is going; the card
    // explains the file and does not call it worse. How well one answers depends on how it was made.
    if (!/2-bit/.test(texts.IQ2_XS) || !/smallest/.test(texts.IQ2_XS)) return "a 2-bit model is not explained: " + texts.IQ2_XS;
    if (!/1-bit/.test(texts.Q1_0)) return "a 1-bit model is not explained: " + texts.Q1_0;
    for (const q of ["IQ2_XS", "Q1_0"]) if (/worse|poor|low quality|only when nothing/i.test(texts[q])) return q + " is called worse: " + texts[q];
    if (!/about 30 words a second/.test(texts.Q4_K_M)) return "40 tokens/s is not put in words: " + texts.Q4_K_M;
    if (!/slower than you read/.test(texts[""])) return "3 tokens/s is not compared with reading: " + texts[""];
    if (!/faster than most people read/.test(texts.Q8_0)) return "20 tokens/s is not compared with reading: " + texts.Q8_0;
    if (/\b(null|undefined)\b/.test(texts[""])) return "a model without a quantization shows stray text: " + texts[""];
    const exact = makePage({ routes: idle((path) => (path === "/api/recommend"
      ? { models: [{ ...rec("Q4_K_M", 40).models[0], need_mb: 3584, memory_from: "header" }] } : {})) });
    await exact.start();
    exact.button("tiles", "General chat").click(); await exact.settle();
    if (!/about 3\.5 GB of memory to run \(worked out from the model file itself\)/.test(exact.text("top"))) return "exact memory not explained: " + exact.text("top");
  },

  // --- The licence is shown before Get --------------------------------------------------------------------
  async "the recommended model shows its licence, and asks to read one that is not a common open licence"() {
    const card = (licence, check) => ({ id: "a|m.gguf", title: "M", repo: "o/M-GGUF", quant: "Q4_K_M", verdict: "smooth",
      where: "cpu", size: 1e9, size_h: "1 GB", tps: 30, have: false, note: "", commands: [],
      licence, licence_check: check, licence_url: "https://huggingface.co/o/M-GGUF" });
    const other = { ...card("gemma", true), id: "b|n.gguf", title: "N" };
    const open = makePage({ routes: idle((path) => (path === "/api/recommend" ? { models: [card("apache-2.0", false), other] } : {})) });
    await open.start();
    open.button("tiles", "General chat").click(); await open.settle();
    const top = open.text("top");
    if (!top.includes("Licence: apache-2.0")) return "the licence is not on the card: " + top;
    if (/read it before/i.test(top)) return "an open licence asks to be read first: " + top;
    if (!open.text("others").includes("Licence: gemma")) return "the other models do not show their licence: " + open.text("others");
    const gated = makePage({ routes: idle((path) => (path === "/api/recommend" ? { models: [card("gemma", true)] } : {})) });
    await gated.start();
    gated.button("tiles", "General chat").click(); await gated.settle();
    const g = gated.text("top");
    if (!g.includes("Licence: gemma") || !/read it before you use this model/i.test(g)) return "a non-open licence is not flagged: " + g;
    const link = findEl(gated.el("top"), (e) => e.tagName === "A" && (e.getAttribute("href") || e.href) === "https://huggingface.co/o/M-GGUF");
    if (!link) return "no link to the model's page, where the licence is";
    const none = makePage({ routes: idle((path) => (path === "/api/recommend" ? { models: [card("", true)] } : {})) });
    await none.start();
    none.button("tiles", "General chat").click(); await none.settle();
    if (!/Licence: not shown here/.test(none.text("top")) || !/read it before you use this model/i.test(none.text("top")))
      return "a model without a licence on record does not say so: " + none.text("top");
  },

  // --- A slow speed test explains itself ----------------------------------------------------------------------
  async "a slow speed test shows why it was slow and what to do"() {
    const done = { state: "done", id: "o/M-GGUF|m.gguf", title: "M", bench: "ok", tps: 3,
      speed_notes: [{ code: "gpu_unused", text: "cannot use your graphics card (RTX)", fix: "Get llama.cpp offers a build" }] };
    const state = { ...STATE, llama: { offer: { how: "download", label: "CUDA build" } } };
    const p = makePage({ routes: finishing(state, done) });
    await p.start();
    await p.advance(1000);
    const t = p.text("speed-notes");
    if (!t.includes("Why it is slow") || !t.includes("cannot use your graphics card") || !t.includes("Get llama.cpp offers a build"))
      return "the reasons are not shown: " + t;
    if (!p.button("speed-notes", "Get a build that uses it")) return "no way to act on a graphics card that is not used";
    const fast = makePage({ routes: finishing(state, { ...done, tps: 40, speed_notes: [] }) });
    await fast.start();
    await fast.advance(1000);
    if (fast.text("speed-notes").includes("Why it is slow")) return "a fast run still explains slowness";
    if (!fast.el("speed-notes").hidden) return "an empty reasons box is shown";
  },

  // --- Settings presets on the done screen ----------------------------------------------------------------------
  async "the done screen offers presets with their memory, and Start sends the one picked"() {
    const posts = [];
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW, posts }) });
    await p.start();
    await p.advance(1000);
    const t = p.text("done-next");
    for (const want of ["Short chats", "Long documents", "Needs about 5.6 GB", "fits your graphics card", "too big for this computer"])
      if (!t.includes(want)) return `missing "${want}": ` + t;
    if (!t.includes("CMD-AUTO")) return "the default preset's command is not shown: " + t;
    const long = p.button("done-next", "Long documents");
    if (!long) return "no button for Long documents";
    long.click(); await p.settle();
    if (!p.text("done-next").includes("CMD-LONG")) return "picking a preset did not show its command: " + p.text("done-next");
    if (long.getAttribute("aria-pressed") !== "true" && !findEl(p.el("done-next"), (e) => e.attrs && e.attrs["aria-pressed"] === "true" && e.text().includes("Long documents")))
      return "the picked preset is not marked as pressed";
    p.button("done-next", "Start the Model").click(); await p.settle();
    const start = posts.find((x) => x.path === "/api/chat/start");
    if (!start || start.body.preset !== "long") return "Start did not send the picked preset: " + JSON.stringify(posts);
  },

  async "a preset this llama-server cannot run shows why and cannot be picked"() {
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW }) });
    await p.start();
    await p.advance(1000);
    const t = p.text("done-next");
    if (!t.includes("needs a graphics card")) return "the reason is not shown: " + t;
    if (p.button("done-next", "Fastest replies")) return "an unavailable preset can still be clicked";
  },

  // The done screen is for starting: the button and the command come first, the settings are below (WP-C1).
  async "the done screen puts Start the Model before the settings"() {
    const orderOf = (p) => {
      const kids = p.el("done-next").children;
      return { start: kids.findIndex((k) => findEl(k, (e) => e.handlers && e.handlers.click && e.text().includes("Start the Model"))),
        settings: kids.findIndex((k) => findEl(k, (e) => /\bsettings\b/.test(e.className || ""))) };
    };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW }) });
    await p.start();
    await p.advance(1000);
    let o = orderOf(p);
    if (o.start < 0 || o.settings < 0) return "no Start the Model button or no settings block: " + JSON.stringify(o);
    if (o.start >= o.settings) return "Start the Model comes after the settings: " + JSON.stringify(o);
    const t = p.text("done-next");
    if (t.indexOf("It runs:") < 0 || t.indexOf("It runs:") > t.indexOf("Short chats")) return "the command comes after the presets: " + t;
    if (!t.includes("Settings (change before you start)")) return "the settings block has no heading that says they are for before the start: " + t;
    if (t.includes("while this setup page is open")) return "the text still says it runs only while this page is open: " + t;
    if (!t.includes("It runs until you press Stop here, or stop the setup page (Ctrl+C in its terminal).")) return "the honest run-time text is missing: " + t;
    // Choosing a preset still re-renders the command, and the button stays first.
    p.button("done-next", "Long documents").click(); await p.settle();
    if (!p.text("done-next").includes("CMD-LONG")) return "picking a preset did not show its command: " + p.text("done-next");
    o = orderOf(p);
    if (o.start < 0 || o.start >= o.settings) return "after picking a preset Start the Model is not first: " + JSON.stringify(o);
    // A busy port keeps its Start on port button first too.
    const busy = { ...PRESET_PREVIEW, busy: { port: 8080, used_by: "ollama (process 7)", free_port: 8081, looked: [] } };
    const q = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], preview: busy }) });
    await q.start();
    await q.advance(1000);
    const kids = q.el("done-next").children;
    const alt = kids.findIndex((k) => findEl(k, (e) => e.handlers && e.handlers.click && e.text().includes("Start on port 8081")));
    const set = kids.findIndex((k) => findEl(k, (e) => /\bsettings\b/.test(e.className || "")));
    if (alt < 0 || set < 0 || alt >= set) return "Start on port 8081 is not before the settings: " + JSON.stringify({ alt, set });
  },

  async "the terminal hint names the Translation and Tasks interfaces"() {
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW }) });
    await p.start();
    await p.advance(1000);
    const t = p.text("done-next");
    if (!t.includes("pick the model and an interface (llama.cpp chat, Translation, Tasks)")) return "the terminal hint does not name the interfaces: " + t;
  },

  async "typing a context length asks the server for that command"() {
    const calls = [];
    const routes = chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW });
    const p = makePage({ routes: (path, opts, full) => { if (path === "/api/chat") calls.push(full); return routes(path, opts, full); } });
    await p.start();
    await p.advance(1000);
    const input = findEl(p.el("done-next"), (e) => e.attrs && e.attrs.type === "number");
    if (!input) return "no context length field";
    input.value = "12000";
    const apply = p.button("done-next", "Use this length");
    if (!apply) return "no button to apply the length";
    apply.click(); await p.settle();
    if (!calls.some((c) => /[?&]ctx=12000\b/.test(c))) return "the server was not asked: " + calls.join(" ");
  },

  // --- Extras (n-gram speculation, thinking limit): they combine with every preset; the server builds the command ---
  async "the extras are toggled on the server, keep the picked preset, and Start sends them"() {
    const posts = [], calls = [];
    const base = chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW, posts });
    const p = makePage({ routes: (path, opts, full) => {
      if (path === "/api/chat" && full.includes("id=")) { calls.push(full); return { chat: IDLE_CHAT, preview: extrasPreview(full) }; }
      return base(path, opts, full);
    } });
    await p.start();
    await p.advance(1000);
    const t = p.text("done-next");
    for (const want of ["Faster replies when the answer repeats the input", "Think briefly", "Skip thinking", "only for models that think"])
      if (!t.toLowerCase().includes(want.toLowerCase())) return `missing "${want}": ` + t;
    if (/\b(null|undefined)\b/.test(t)) return "null or undefined on screen: " + t;
    const spec = p.button("done-next", "Faster replies when the answer repeats the input");
    if (!spec) return "no toggle for speculation";
    if (spec.getAttribute("aria-pressed") !== "false") return "the toggle starts pressed";
    if (t.includes("+SPEC")) return "the command has the flag before it was chosen";
    spec.click(); await p.settle();
    if (!/[?&]spec=1\b/.test(calls[calls.length - 1])) return "the server was not asked for the new command: " + calls[calls.length - 1];
    if (!p.text("done-next").includes("CMD-AUTO+SPEC")) return "the command the server built is not shown: " + p.text("done-next");
    p.button("done-next", "Long documents").click(); await p.settle();
    if (!p.text("done-next").includes("CMD-LONG+SPEC")) return "picking a preset dropped the extra: " + p.text("done-next");
    p.button("done-next", "Skip thinking").click(); await p.settle();
    const last = calls[calls.length - 1];
    if (!/[?&]think=off\b/.test(last) || !/[?&]spec=1\b/.test(last) || !/[?&]preset=long\b/.test(last))
      return "a second extra forgot the first or the preset: " + last;
    if (!p.text("done-next").includes("CMD-LONG+SPEC+THINK-OFF")) return "not shown: " + p.text("done-next");
    p.button("done-next", "Start the Model").click(); await p.settle();
    const start = posts.find((x) => x.path === "/api/chat/start");
    if (!start || start.body.preset !== "long" || start.body.spec !== true || start.body.think !== "off")
      return "Start did not send the extras: " + JSON.stringify(posts);
    const again = p.button("done-next", "Faster replies when the answer repeats the input");
    if (again) { again.click(); await p.settle(); }
  },

  async "turning an extra off again, and typing a context length, ask the server with the extras kept"() {
    const calls = [];
    const base = chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW });
    const p = makePage({ routes: (path, opts, full) => {
      if (path === "/api/chat" && full.includes("id=")) { calls.push(full); return { chat: IDLE_CHAT, preview: extrasPreview(full) }; }
      return base(path, opts, full);
    } });
    await p.start();
    await p.advance(1000);
    const label = "Faster replies when the answer repeats the input";
    p.button("done-next", label).click(); await p.settle();
    const input = findEl(p.el("done-next"), (e) => e.attrs && e.attrs.type === "number");
    input.value = "12000";
    p.button("done-next", "Use this length").click(); await p.settle();
    if (!/[?&]ctx=12000\b/.test(calls[calls.length - 1]) || !/[?&]spec=1\b/.test(calls[calls.length - 1]))
      return "a typed context forgot the extra: " + calls[calls.length - 1];
    p.button("done-next", label).click(); await p.settle();
    if (!/[?&]spec=0\b/.test(calls[calls.length - 1])) return "turning it off did not say so: " + calls[calls.length - 1];
    if (p.text("done-next").includes("+SPEC")) return "the flag is still in the command: " + p.text("done-next");
  },

  async "an extra this llama-server cannot run shows why and cannot be picked"() {
    const preview = { ...PRESET_PREVIEW, spec: false, think: "default", extras: extrasInfo({
      spec: { available: false, why: "This llama-server lists --spec-type but not its ngram-mod value (it lists: none, ngram-simple); it may be an old build." },
      think: { available: false, why: "This llama-server does not list --reasoning-budget in its --help (it may be an old build)." } }) };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], preview }) });
    await p.start();
    await p.advance(1000);
    const t = p.text("done-next");
    if (!t.includes("not its ngram-mod value")) return "no reason for the speed-up: " + t;
    if (!t.includes("--reasoning-budget")) return "no reason for the thinking limit: " + t;
    if (p.button("done-next", "Faster replies when the answer repeats the input")) return "an unavailable toggle can be clicked";
    if (p.button("done-next", "Skip thinking") || p.button("done-next", "Think briefly")) return "an unavailable thinking choice can be clicked";
    p.button("done-next", "Start the Model").click(); await p.settle();
  },

  async "extras the server remembers are shown as on and sent again by Start"() {
    const posts = [];
    const preview = { ...PRESET_PREVIEW, ...extrasPreview("/api/chat?id=x&spec=1&think=short") };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], preview, posts }) });
    await p.start();
    await p.advance(1000);
    if (p.button("done-next", "Faster replies when the answer repeats the input").getAttribute("aria-pressed") !== "true")
      return "the remembered toggle is not shown as on";
    if (p.button("done-next", "Think briefly").getAttribute("aria-pressed") !== "true") return "the remembered limit is not shown";
    p.button("done-next", "Start the Model").click(); await p.settle();
    const start = posts.find((x) => x.path === "/api/chat/start");
    if (!start || start.body.spec !== true || start.body.think !== "short") return "Start lost them: " + JSON.stringify(posts);
  },

  async "coming back to the done screen does not carry the extras over from before"() {
    const calls = [];
    const base = chatRoutes({ chats: [IDLE_CHAT], preview: PRESET_PREVIEW });
    const p = makePage({ routes: (path, opts, full) => {
      if (path === "/api/chat" && full.includes("id=")) { calls.push(full); return { chat: IDLE_CHAT, preview: extrasPreview(full) }; }
      return base(path, opts, full);
    } });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Faster replies when the answer repeats the input").click(); await p.settle();
    p.button("done-next", "Think briefly").click(); await p.settle();
    await p.click("tools-btn");
    const before = calls.length;
    await p.back();
    if (p.visible() !== "v-done") return "did not come back to the done screen: " + p.visible();
    const fresh = calls.slice(before);
    if (!fresh.length) return "the done screen did not ask the server again";
    if (/[?&](spec|think)=/.test(fresh[0])) return "extras from before were sent for what may be another model: " + fresh[0];
  },

  // --- Start the Model ------------------------------------------------------------------------------------------
  async "the done screen offers Start the Model and shows the exact command it will run"() {
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT] }) });
    await p.start();
    await p.advance(1000);
    if (p.visible() !== "v-done") return "expected the done screen, got " + p.visible();
    if (!p.button("done-next", "Start the Model")) return "no Start the Model button: " + p.text("done-next");
    if (!p.text("done-next").includes(PREVIEW.cmd)) return "the command it runs is not shown: " + p.text("done-next");
    if (/\b(null|undefined)\b/.test(p.text("done-next"))) return "null or undefined on screen (Linux has no double-click tip): " + p.text("done-next");
    if (!p.state.calls.includes("/api/chat?id=" + encodeURIComponent("o/M-GGUF|m.gguf"))) return "did not ask about this model: " + p.state.calls.join(" ");
  },

  async "without llama-server there is no Start the Model button, only what is missing"() {
    const st = { ...STATE, llama_server: false };
    const p = makePage({ routes: chatRoutes({ state: st, chats: [IDLE_CHAT] }) });
    await p.start();
    await p.advance(1000);
    if (p.button("done-next", "Start the Model")) return "a Start the Model button was shown without llama-server";
    if (!/llama\.cpp is not installed/.test(p.text("done-next"))) return "missing piece not named: " + p.text("done-next");
  },

  async "local chat choice refreshes settings after stopping another model"() {
    let chat = RUNNING;
    const p = makePage({ hash: "#models", routes: idle((path) => {
      if (path === "/api/models") return { models: [{ id: "b.gguf", kind: "model", size: 20, files: ["b.gguf"] }] };
      if (path === "/api/chat") return { chat, preview: PREVIEW };
      if (path === "/api/chat/stop") return chat = STOPPED;
      return {};
    }) });
    await p.start();
    p.button("models-list", "Use this model").click(); await p.settle();
    if (p.button("done-next", "Start the Model")) return "cannot switch before Stop";
    p.button("chat-box", "Stop").click(); await p.settle();
    if (!p.button("done-next", "Start the Model")) return "missing preview after Stop";
  },
  async "local chat choice starts the second model without downloading"() {
    let id;
    const p = makePage({ hash: "#models", routes: idle((path, opts) => {
      if (path === "/api/models") return { models: ["a.gguf", "b.gguf"].map(id => ({ id, kind: "model", size: 20, files: [id] })) };
      if (path === "/api/chat") return { chat: IDLE_CHAT, preview: PREVIEW };
      if (path === "/api/chat/start") { id = JSON.parse(opts.body).id; return STARTING; }
      return {};
    }) });
    await p.start();
    p.button("models-list", "Use this model", 1).click(); await p.settle();
    if (!p.text("d-text").includes("b.gguf") || p.text("d-text").includes("could not load")) return "wrong message";
    p.button("done-next", "Start the Model").click(); await p.settle();
    if (id !== "local:b.gguf") return "wrong model: " + id;
  },
  async "Start the Model goes starting -> running, links to the chat, and Stop stops it"() {
    const posts = [];
    const p = makePage({ routes: chatRoutes({ posts, chats: [IDLE_CHAT, STARTING, STARTING, RUNNING, RUNNING, STOPPED],
      start: STARTING, stop: STOPPED }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    if (posts[0].path !== "/api/chat/start" || posts[0].body.id !== "o/M-GGUF|m.gguf") return "start request: " + JSON.stringify(posts);
    if (!/Starting/.test(p.text("chat-box"))) return "no starting state: " + p.text("chat-box");
    if (!p.button("chat-box", "Stop")) return "no Stop while starting";
    await p.advance(3000);
    const box = p.el("chat-box");
    if (!/running/i.test(p.text("chat-box"))) return "never showed running: " + p.text("chat-box");
    const link = findEl(box, (e) => e.getAttribute && e.getAttribute("href") === RUNNING.url);
    if (!link || !/Open the chat/.test(link.text())) return "no link to the chat at " + RUNNING.url;
    if (link.getAttribute("rel") !== "noopener noreferrer") return "chat link must not get access to this page";
    p.button("chat-box", "Stop").click(); await p.settle();
    if (posts[posts.length - 1].path !== "/api/chat/stop") return "Stop did not ask the server: " + JSON.stringify(posts);
    if (!/stopped/i.test(p.text("chat-box"))) return "not shown as stopped: " + p.text("chat-box");
    if (!p.button("chat-box", "Start the Model")) return "cannot start again after stopping";
  },

  async "a running chat says what to do next: the chat, Translate and Tasks, each on the guarded address"() {
    const base = RUNNING.url;
    const WITH_PAGES = { ...RUNNING, pages: [{ id: "chat", url: base }, { id: "translation", url: base + "translation/" },
      { id: "tasks", url: base + "tasks/" }] };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, WITH_PAGES, WITH_PAGES, WITH_PAGES] }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    const box = p.el("chat-box");
    if (!/What would you like to do/.test(p.text("chat-box"))) return "no next steps: " + p.text("chat-box");
    const want = [["chat", base, /Open the chat/], ["translation", base + "translation/", /Translate/], ["tasks", base + "tasks/", /Tasks/]];
    for (const [id, href, label] of want) {
      const a = findEl(box, (e) => e.getAttribute && e.getAttribute("data-page") === id);
      if (!a) return "no " + id + " tile";
      if (a.getAttribute("href") !== href) return id + " goes to " + a.getAttribute("href") + ", not " + href;
      if (!label.test(a.text())) return id + " tile says " + a.text();
      if (a.getAttribute("rel") !== "noopener noreferrer" || a.getAttribute("target") !== "_blank") return id + " must open a new tab without access to this page";
    }
    if (!p.button("chat-box", "Stop")) return "no Stop";
  },

  async "the start button says it loads the model into llama.cpp, before any chat, translation or task"() {
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT] }) });
    await p.start();
    await p.advance(1000);
    if (!p.button("done-next", "Start the Model")) return "no Start the Model button: " + p.text("done-next");
    if (p.button("done-next", "Start " + "chatting")) return "the old label is still there";
    const t = p.text("done-next");
    if (!/llama\.cpp/.test(t) || !/load/i.test(t)) return "it does not say the model is loaded into llama.cpp first: " + t;
    if (!/Translate/.test(t) || !/Tasks/.test(t)) return "it does not say what comes after loading: " + t;
  },

  async "after picking Translation, Translate is the first thing offered once the model runs"() {
    const base = RUNNING.url;
    const WITH_PAGES = { ...RUNNING, pages: [{ id: "chat", url: base }, { id: "translation", url: base + "translation/" },
      { id: "tasks", url: base + "tasks/" }] };
    const chat = chatRoutes({ progress: { state: "done", id: "o/M-GGUF|m.gguf", title: "M", bench: "ok", tps: 20 },
      chats: [IDLE_CHAT, WITH_PAGES, WITH_PAGES, WITH_PAGES] });
    let installed = false;
    const rec = { models: [{ id: "o/M-GGUF|m.gguf", title: "M", repo: "o/M-GGUF", quant: "Q4_K_M", verdict: "smooth", where: "cpu",
      size: 1e9, size_h: "1 GB", tps: 20, have: false, note: "", commands: [] }] };
    const p = makePage({ routes: (path, o, full) => {
      if (path === "/api/progress") return installed ? chat(path, o, full) : { state: "idle" };
      if (path === "/api/recommend") return rec;
      if (path === "/api/install") { installed = true; return { ok: true }; }
      return chat(path, o, full);
    } });
    await p.start();
    p.button("tiles", "Translation").click(); await p.settle();
    const get = p.button("top", "Get this model") || p.button("top", "Use this model");
    if (!get) return "no way to get the model after picking Translation: " + p.text("top");
    get.click(); await p.settle();
    await p.advance(1000);
    const start = p.button("done-next", "Start the Model");
    if (!start) return "no Start the Model: " + p.text("done-next");
    start.click(); await p.settle();
    await p.advance(3000);
    const tiles = [];
    findEl(p.el("chat-box"), (e) => { if (e.getAttribute && e.getAttribute("data-page")) tiles.push(e.getAttribute("data-page")); return false; });
    if (tiles[0] !== "translation") return "Translate is not first after picking Translation: " + tiles.join(", ");
    if (tiles.length !== 3) return "the other pages must stay: " + tiles.join(", ");
  },

  async "a starting chat offers no pages yet, even if listed"() {
    const EARLY = { ...STARTING, pages: [{ id: "translation", url: RUNNING.url + "translation/" }] };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, EARLY, EARLY, EARLY] }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    if (findEl(p.el("chat-box"), (e) => e.getAttribute && e.getAttribute("data-page"))) return "a page was offered before the model was loaded";
  },

  async "a running chat with no guarded address shows why instead of an Open the chat link"() {
    const why = "The guarded address could not be opened. Stop other programs that use ports near it, then start the chat again.";
    const NOGUARD = { ...RUNNING, url: null, guard_error: why };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, NOGUARD, NOGUARD, NOGUARD] }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    const box = p.el("chat-box");
    if (!/running|loaded/i.test(p.text("chat-box"))) return "never showed running: " + p.text("chat-box");
    if (findEl(box, (e) => e.getAttribute && e.getAttribute("href") && /Open the chat/.test(e.text()))) return "an Open the chat link was offered";
    if (/null|undefined/.test(p.text("chat-box"))) return "a missing address was printed: " + p.text("chat-box");
    if (!p.text("chat-box").includes("start the chat again")) return "the way out is not said: " + p.text("chat-box");
    if (!p.button("chat-box", "Stop")) return "no Stop";
  },

  async "a running decision-only model says it has no chat and offers no chat link"() {
    const note = "This is a decision model: llama-server answers typed questions about a text at /v1/systemone, and it has no chat.";
    const DECISION = { ...RUNNING, url: null, pages: [], decision_only: true, decision_note: note };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, DECISION, DECISION, DECISION] }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    const box = p.el("chat-box");
    if (findEl(box, (e) => e.getAttribute && e.getAttribute("href") && /Open the chat/.test(e.text()))) return "an Open the chat link was offered";
    if (findEl(box, (e) => e.getAttribute && e.getAttribute("data-page"))) return "a page was offered";
    if (!/decision model/i.test(p.text("chat-box")) || !p.text("chat-box").includes("/v1/systemone")) return "not said in words: " + p.text("chat-box");
    if (p.text("chat-box").includes("has no address")) return "the guard-missing message was shown: " + p.text("chat-box");
    if (!p.button("chat-box", "Stop")) return "no Stop";
  },

  async "a running decision-only model is offered Open Decisions and no chat link, and the note stays"() {
    const note = "This is a decision model: llama-server answers typed questions about a text at /v1/systemone, and it has no chat.";
    const base = RUNNING.url;
    const DECISION = { ...RUNNING, url: null, output_modalities: ["decisions"], pages: [{ id: "decisions", url: base + "decisions/" }],
      decision_only: true, decision_note: note };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, DECISION, DECISION, DECISION] }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    const box = p.el("chat-box");
    const link = findEl(box, (e) => e.getAttribute && e.getAttribute("data-page") === "decisions" && /Decisions/.test(e.text()));
    if (!link) return "no Open Decisions link: " + p.text("chat-box");
    if (link.getAttribute("href") !== base + "decisions/") return "goes to " + link.getAttribute("href");
    if (link.getAttribute("rel") !== "noopener noreferrer" || link.getAttribute("target") !== "_blank") return "must open a new tab without access to this page";
    if (!/Open Decisions/.test(p.text("chat-box"))) return "the link does not say Open Decisions: " + p.text("chat-box");
    if (findEl(box, (e) => e.getAttribute && e.getAttribute("href") === base)) return "a link to the chat was offered";
    if (/Open the chat/.test(p.text("chat-box"))) return "Open the chat is offered: " + p.text("chat-box");
    if (!/decision model/i.test(p.text("chat-box")) || !p.text("chat-box").includes("/v1/systemone")) return "the note is gone: " + p.text("chat-box");
    if (!p.button("chat-box", "Stop")) return "no Stop";
  },

  async "a model that writes text and decides shows the chat and Open Decisions; a text model shows no Decisions link"() {
    const base = RUNNING.url;
    const BOTH = { ...RUNNING, output_modalities: ["text", "decisions"], pages: [{ id: "chat", url: base }, { id: "translation", url: base + "translation/" },
      { id: "tasks", url: base + "tasks/" }, { id: "decisions", url: base + "decisions/" }] };
    const TEXT = { ...RUNNING, pages: [{ id: "chat", url: base }, { id: "translation", url: base + "translation/" }, { id: "tasks", url: base + "tasks/" }] };
    for (const [name, chat, wantDecisions] of [["text and decisions", BOTH, true], ["text", TEXT, false]]) {
      const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, chat, chat, chat] }) });
      await p.start();
      await p.advance(1000);
      p.button("done-next", "Start the Model").click(); await p.settle();
      await p.advance(3000);
      const box = p.el("chat-box");
      const dec = findEl(box, (e) => e.getAttribute && e.getAttribute("data-page") === "decisions");
      if (!!dec !== wantDecisions) return name + ": Decisions link " + (dec ? "offered" : "missing");
      if (!findEl(box, (e) => e.getAttribute && e.getAttribute("href") === base && /Open the chat/.test(e.text()))) return name + ": no chat link";
      if (/Decisions/.test(p.text("chat-box")) !== wantDecisions) return name + ": Decisions in the words: " + p.text("chat-box");
    }
  },

  async "a running model that only makes speech says so and offers no chat or page link"() {
    const note = "This model makes speech: it has no chat.";
    const SPEECH = { ...RUNNING, url: null, pages: [], output_modalities: ["audio"], speech_only: true, speech_note: note };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, SPEECH, SPEECH, SPEECH] }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    const box = p.el("chat-box");
    if (findEl(box, (e) => e.getAttribute && e.getAttribute("href") && /Open the chat/.test(e.text()))) return "an Open the chat link was offered";
    if (findEl(box, (e) => e.getAttribute && e.getAttribute("data-page"))) return "a page was offered";
    if (!p.text("chat-box").includes("makes speech")) return "not said in words: " + p.text("chat-box");
    if (p.text("chat-box").includes("has no address")) return "the guard-missing message was shown: " + p.text("chat-box");
    if (!p.button("chat-box", "Stop")) return "no Stop";
  },

  async "a failed start shows why and llama-server's own output"() {
    const failed = { state: "failed", error: "llama-server stopped before it was ready (exit code 1).", cmd: PREVIEW.cmd,
      log: ["fake llama-server args", "error: failed to load model 'm.gguf'"], model: "M" };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, STARTING, failed], start: STARTING }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    const t = p.text("chat-box");
    if (!t.includes("exit code 1")) return "no reason: " + t;
    if (!t.includes("failed to load model")) return "no log: " + t;
    if (!p.button("chat-box", "Try again")) return "no way to try again";
  },

  async "a busy port says what is using it and offers the next free port"() {
    const posts = [];
    const busy = { ...PREVIEW, busy: { port: 8080, used_by: "Docker Desktop.exe (process 5150)", free_port: 8081,
      looked: ["HTTP on 127.0.0.1:8080: no answer over HTTP", "netstat: process 5150 listens on 8080"] } };
    const p = makePage({ routes: chatRoutes({ posts, preview: busy, chats: [IDLE_CHAT, STARTING], start: STARTING }) });
    await p.start();
    await p.advance(1000);
    const t = p.text("done-next");
    if (!t.includes("Port 8080 is in use by Docker Desktop.exe (process 5150)")) return "does not say who uses the port: " + t;
    if (p.button("done-next", "Start the Model")) return "offered to start on the busy port";
    const alt = p.button("done-next", "Start on port 8081");
    if (!alt) return "next free port not offered: " + t;
    alt.click(); await p.settle();
    if (posts[0].body.port !== 8081) return "did not start on 8081: " + JSON.stringify(posts);
  },

  async "a start refused by the server shows its message instead of hanging"() {
    const refused = { error: "Port 8080 is already in use by ollama (process 7). Port 8081 is free.",
      port_busy: { port: 8080, used_by: "ollama (process 7)", free_port: 8081, looked: [] } };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT], start: refused }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    const t = p.text("chat-box");
    if (!t.includes("already in use by ollama")) return "refusal not shown: " + t;
    if (!p.button("chat-box", "Start on port 8081")) return "next free port not offered after refusal: " + t;
  },

  async "leaving the done screen stops asking about the chat"() {
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, STARTING, RUNNING], start: STARTING }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(2000);
    await p.click("tools-btn");
    const before = p.state.calls.filter((c) => c.startsWith("/api/chat")).length;
    await p.advance(20000);
    const after = p.state.calls.filter((c) => c.startsWith("/api/chat")).length;
    if (after !== before) return `kept polling the chat from another view: ${after - before} requests`;
  },

  async "a chat started on the done screen is offered on the first screen after Get another model"() {
    // The done screen updates S.chat, or the first screen would show no Open/Stop.
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, STARTING, RUNNING], start: STARTING }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    if (!/running/i.test(p.text("chat-box"))) return "chat never ran: " + p.text("chat-box");
    await p.click("again");
    if (p.visible() !== "v-use") return "expected the first screen, got " + p.visible();
    const link = findEl(p.el("warn"), (e) => e.getAttribute && e.getAttribute("href") === RUNNING.url);
    if (!link) return "the running chat is not offered on the first screen: " + p.text("warn");
    if (!p.button("warn", "Stop")) return "no Stop on the first screen";
  },

  async "polling a running chat keeps its controls, an opened output panel, and does not repeat the announcement"() {
    // A poll must not rebuild the panel: that would drop keyboard focus on Open/Stop, close the output the user
    // opened, and re-announce "running" to screen readers every 3 seconds.
    const running = { ...RUNNING, log: ["line 1"] };
    const later = { ...RUNNING, log: ["line 1", "line 2"] };
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, STARTING, running, later, later, later], start: STARTING }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(2000);
    const stop = p.button("chat-box", "Stop");
    const details = findEl(p.el("chat-box"), (e) => e.tagName === "DETAILS" && /output/.test(e.text()) && e.children.some((c) => c.className === "log"));
    if (!stop || !details) return "running panel incomplete: " + p.text("chat-box");
    details.setAttribute("open", "");                 // the user opens llama-server's output
    stop.focus();
    const said = [];
    const live = p.el("live");
    let last = live.textContent;
    for (let i = 0; i < 4; i++) { await p.advance(3000); if (live.textContent !== last) { said.push(live.textContent); last = live.textContent; } }
    if (p.button("chat-box", "Stop") !== stop) return "the Stop button was rebuilt by polling (keyboard focus is lost)";
    if (p.focused() !== stop) return "focus moved off Stop";
    if (details.getAttribute("open") === null) return "the opened output was closed by polling";
    if (!p.text("chat-box").includes("line 2")) return "new output was not shown: " + p.text("chat-box");
    if (said.length) return "re-announced on polling: " + said.join(" | ");
  },

  async "a chat that is running when the page opens can be opened or stopped from the first screen"() {
    const posts = [];
    const st = { ...STATE, chat: RUNNING };
    const p = makePage({ routes: chatRoutes({ state: st, progress: { state: "idle" }, posts, chats: [RUNNING], stop: STOPPED }) });
    await p.start();
    if (p.visible() !== "v-use") return "expected the first screen, got " + p.visible();
    const warn = p.el("warn");
    const link = findEl(warn, (e) => e.getAttribute && e.getAttribute("href") === RUNNING.url);
    if (!link) return "no link to the running chat: " + p.text("warn");
    p.button("warn", "Stop").click(); await p.settle();
    if (!posts.some((x) => x.path === "/api/chat/stop")) return "Stop did not ask the server";
    if (findEl(p.el("warn"), (e) => e.getAttribute && e.getAttribute("href") === RUNNING.url)) return "still offers the stopped chat";
  },
};

// --- Installing llama.cpp ----------------------------------------------------------------------------------------
const OFFER = { how: "download", kind: "cpu", label: "CPU build", into: "/p/proj/bin" };
const NEED = { found: "", works: false, version: "", need: "missing", offer: OFFER, job: { state: "idle", log: [] } };
function llamaRoutes({ infos, posts = [], state, start = { state: "checking", log: [] } }) {
  let i = 0;
  return (path, opts) => {
    if (path === "/api/state") return state || { ...STATE, llama_server: false, llama: infos[0] };
    if (path === "/api/progress") return { state: "idle" };
    if (path === "/api/llama") return infos[Math.min(i++, infos.length - 1)];
    if (path === "/api/llama/install") { posts.push(JSON.parse(opts.body)); i = Math.max(i, 1); return start; }
    return {};
  };
}
const job = (j) => ({ ...NEED, job: { log: [], ...j } });

Object.assign(scenarios, {
  async "the llama.cpp notice offers to install it, and the install view says from where and to where"() {
    const p = makePage({ routes: llamaRoutes({ infos: [NEED] }) });
    await p.start();
    const b = p.button("warn", "Install llama.cpp");
    if (!b) return "no install button in the notice: " + p.text("warn");
    b.click(); await p.settle();
    if (p.visible() !== "v-llama") return "install view did not open: " + p.visible();
    if (p.location.hash !== "#llama") return "the install view has no address: " + p.location.hash;
    const t = p.text("llama-body");
    if (!t.includes("github.com/ggml-org/llama.cpp") || !t.includes("/p/proj/bin")) return "does not say from where and to where: " + t;
    if (!/no admin/i.test(t)) return "does not say it needs no admin rights: " + t;
    if (!p.button("llama-body", "Install llama.cpp (CPU build)")) return "no install button in the view: " + t;
  },

  async "installing shows progress, then the version, how it was checked, and a copy that shadows it"() {
    const posts = [];
    const done = job({ state: "done", path: "/usr/bin/llama-server", version: "version: 4242 (abc1234)", checksum: "verified",
      shadowed: "Another llama-server comes first: /usr/bin/llama-server." });
    const p = makePage({ hash: "#llama", routes: llamaRoutes({ posts, infos: [NEED,
      job({ state: "downloading", done: 50, total: 100, kind: "cpu", why: "CPU build." }),
      job({ state: "verifying", done: 100, total: 100 }), done, { ...done, found: "/usr/bin/llama-server", works: true, need: "" }] }) });
    await p.start();
    p.button("llama-body", "Install llama.cpp").click(); await p.settle();
    if (JSON.stringify(posts) !== "[{\"variant\":\"auto\"}]") return "install request: " + JSON.stringify(posts);
    const bar = findEl(p.el("llama-body"), (e) => e.getAttribute && e.getAttribute("role") === "progressbar");
    if (!bar || bar.getAttribute("aria-valuenow") !== "50") return "no progress at 50%: " + p.text("llama-body");
    await p.advance(3000);
    const t = p.text("llama-body");
    if (!t.includes("4242")) return "version not shown: " + t;
    if (!/SHA-256/.test(t)) return "does not say it was checked against the published checksum: " + t;
    if (!t.includes("Another llama-server comes first")) return "shadowing copy not named: " + t;
  },

  async "an install against the pin file says the checksum came from the pin"() {
    const p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [job({ state: "done", path: "/p/proj/bin/llama-server",
      version: "version: 1", checksum: "pinned", shadowed: "" })] }) });
    await p.start();
    if (!/pinned/i.test(p.text("llama-body"))) return "no pin note: " + p.text("llama-body");
    if (/size was checked|could not be verified|WARNING/.test(p.text("llama-body"))) return "a size-only note is still shown: " + p.text("llama-body");
  },

  async "an install of a build GitHub publishes no checksum for is refused, and the page says nothing was installed"() {
    const error = "llama-b7777-bin-ubuntu-x64.tar.gz has no published SHA-256 on GitHub, so it cannot be checked. Nothing was installed.";
    const p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [job({ state: "failed", error, log: [] })] }) });
    await p.start();
    const t = p.text("llama-body");
    if (!/no published SHA-256/.test(t) || !/Nothing was installed/.test(t)) return "refusal not shown: " + t;
  },

  async "a failed install shows why, llama-server's output, and offers the CPU build"() {
    const posts = [];
    const failed = job({ state: "failed", error: "The downloaded Vulkan build did not start.", cpu_fallback: true,
      log: ["error while loading shared libraries: libvulkan.so.1"] });
    const p = makePage({ hash: "#llama", routes: llamaRoutes({ posts, infos: [failed] }) });
    await p.start();
    const t = p.text("llama-body");
    if (!t.includes("did not start") || !t.includes("libvulkan.so.1")) return "error or log missing: " + t;
    const cpu = p.button("llama-body", "Install the CPU build instead");
    if (!cpu) return "CPU build not offered: " + t;
    cpu.click(); await p.settle();
    if (posts[0].variant !== "cpu") return "did not ask for the CPU build: " + JSON.stringify(posts);
  },

  async "macOS with Homebrew shows the brew command; without it, only the instructions and no button"() {
    const brew = { ...NEED, offer: { how: "brew", cmd: "brew install llama.cpp" } };
    let p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [brew] }) });
    await p.start();
    if (!p.button("llama-body", "Install with Homebrew")) return "no Homebrew button: " + p.text("llama-body");
    if (!p.text("llama-body").includes("brew install llama.cpp")) return "brew command not shown";
    const manual = { ...NEED, offer: { how: "manual" } };
    p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [manual], state: { ...STATE, llama_server: false, llama: manual,
      llama_install: { install: "Install Homebrew (see brew.sh), then run: brew install llama.cpp" } } }) });
    await p.start();
    if (p.button("llama-body", "Install")) return "an install button without a way to install";
    if (!p.text("llama-body").includes("Install Homebrew")) return "instructions missing: " + p.text("llama-body");
  },

  async "a build that cannot use the GPU is explained, with a way to get one that can"() {
    const nogpu = { ...NEED, found: "/usr/bin/llama-server", works: true, version: "version: 1", need: "no-gpu",
      offer: { how: "download", kind: "cuda", label: "CUDA build for your NVIDIA graphics card", into: "/p/proj/bin" } };
    const st = { ...STATE, llama_server: true, gpu_unused: true, llama: nogpu };
    const p = makePage({ routes: llamaRoutes({ infos: [nogpu], state: st }) });
    await p.start();
    const b = p.button("warn", "Get a build that uses it");
    if (!b) return "no way to get a GPU build: " + p.text("warn");
    b.click(); await p.settle();
    const t = p.text("llama-body");
    if (!t.includes("/usr/bin/llama-server") || !/cannot use your graphics card/.test(t)) return "the reason is not explained: " + t;
    if (!p.button("llama-body", "Install llama.cpp (CUDA build")) return "no CUDA install button: " + t;
  },

  async "a newer llama.cpp release is announced with both builds, and the update runs the existing install"() {
    const posts = [];
    const bin = { ...NEED, found: "/p/proj/bin/llama-server", works: true, version: "version: 4242 (abc1234)", need: "",
      update: { status: "update", installed: 4242, latest: 7777, latest_tag: "b7777", reason: "", how: "download", cmd: "" } };
    const p = makePage({ hash: "#llama", routes: llamaRoutes({ posts, infos: [bin,
      job({ state: "downloading", done: 1, total: 100, found: bin.found, works: true, need: "", update: bin.update })] }) });
    await p.start();
    const t = p.text("llama-body");
    if (!t.includes("Update available: b4242 → b7777")) return "update not announced with both builds: " + t;
    const b = p.button("llama-body", "Update llama.cpp");
    if (!b) return "no update button: " + t;
    b.click(); await p.settle();
    if (JSON.stringify(posts) !== "[{\"variant\":\"auto\"}]") return "the update did not use the install request: " + JSON.stringify(posts);
    if (/Update available/.test(p.text("llama-body"))) return "update still offered while it installs: " + p.text("llama-body");
  },

  async "an update for a Homebrew or winget copy shows its command, and no button, only when that tool was found"() {
    const base = { ...NEED, found: "/opt/homebrew/Cellar/llama.cpp/4242/bin/llama-server", works: true, version: "version: 4242 (abc1234)",
      need: "", offer: { how: "manual" } };
    const upd = (how, cmd) => ({ status: "update", installed: 4242, latest: 7777, latest_tag: "b7777", latest_is: "newest", reason: "", how, cmd });
    let p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [{ ...base, update: upd("brew", "brew upgrade llama.cpp") }] }) });
    await p.start();
    let t = p.text("llama-body");
    if (!t.includes("Update available: b4242 → b7777") || !t.includes("brew upgrade llama.cpp")) return "brew update missing: " + t;
    if (!t.includes("newest release")) return "the newest tag is not labelled as the newest release: " + t;
    if (p.button("llama-body", "Update")) return "a button for a command this page does not run";
    p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [{ ...base, update: upd("winget", "winget upgrade ggml.llamacpp") }] }) });
    await p.start();
    t = p.text("llama-body");
    if (!t.includes("winget upgrade ggml.llamacpp")) return "winget command missing: " + t;
    p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [{ ...base, update: upd("other", "") }] }) });
    await p.start();
    t = p.text("llama-body");
    if (!t.includes("Update available: b4242 → b7777")) return "versions missing: " + t;
    if (/brew upgrade|winget upgrade/.test(t) || p.button("llama-body", "Update")) return "a command or button without the tool found: " + t;
  },

  async "up to date and unknown are stated plainly, and unknown gives its reason"() {
    const ok = { ...NEED, found: "/p/proj/bin/llama-server", works: true, version: "version: 7777 (abc1234)", need: "" };
    let p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [{ ...ok, update: { status: "up-to-date", installed: 7777, latest: 7777,
      latest_tag: "b7777", reason: "", how: "download", cmd: "" } }] }) });
    await p.start();
    let t = p.text("llama-body");
    if (!/Up to date/.test(t) || /Update available/.test(t) || p.button("llama-body", "Update")) return "up to date not plain: " + t;
    p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [{ ...ok, update: { status: "unknown", installed: 7777, latest: null,
      latest_tag: "", reason: "The release list could not be reached (no answer from api.github.com).", how: "download", cmd: "" } }] }) });
    await p.start();
    t = p.text("llama-body");
    if (!t.includes("could not be reached") || /Update available|Up to date/.test(t) || p.button("llama-body", "Update")) return "unknown not honest: " + t;
  },

  async "when an install is already offered, an update does not add a second install button"() {
    const nogpu = { ...NEED, found: "/p/proj/bin/llama-server", works: true, version: "version: 4242 (abc1234)", need: "no-gpu",
      update: { status: "update", installed: 4242, latest: 7777, latest_tag: "b7777", reason: "", how: "download", cmd: "" } };
    const p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [nogpu] }) });
    await p.start();
    const t = p.text("llama-body");
    if (!t.includes("Update available: b4242 → b7777")) return "versions missing: " + t;
    const buttons = []; findEl(p.el("llama-body"), (e) => { if (e.handlers && e.handlers.click) buttons.push(e); return false; });
    if (buttons.length !== 1) return "expected one install button, got " + buttons.length + ": " + t;
  },

  async "leaving the install view stops asking about the install"() {
    const p = makePage({ hash: "#llama", routes: llamaRoutes({ infos: [job({ state: "downloading", done: 1, total: 100 })] }) });
    await p.start();
    await p.click("tools-btn");
    const before = p.state.calls.filter((c) => c === "/api/llama").length;
    await p.advance(20000);
    const after = p.state.calls.filter((c) => c === "/api/llama").length;
    if (after !== before) return `kept polling from another view: ${after - before} requests`;
  },

  async "a running chat says once when llama.cpp did not use the graphics card"() {
    const note = "llama.cpp did not use your graphics card for this model.";
    const p = makePage({ routes: chatRoutes({ chats: [IDLE_CHAT, STARTING, { ...RUNNING, note }], start: STARTING }) });
    await p.start();
    await p.advance(1000);
    p.button("done-next", "Start the Model").click(); await p.settle();
    await p.advance(3000);
    if (!/running/i.test(p.text("chat-box"))) return "never showed running: " + p.text("chat-box");
    if (p.text("chat-box").split(note).length !== 2) return "the note is not shown exactly once: " + p.text("chat-box");
  },

  // --- Apps the launchpad installs and starts: one card per app on the Settings screen -----------------
  async "an app that is not installed shows its licence and internet warning, in the open, before Install"() {
    const p = appsPage(app());
    await p.start(); await p.click("tools-btn");
    const card = p.el("apps-list"), t = p.text("apps-list");
    for (const want of ["Open WebUI", "A chat page for local models", "Open WebUI License", "Keep the name Open WebUI",
      "This app may connect to the internet:", "version checks — api.openwebui.com", "Installing downloads from:", "pypi.org"])
      if (!t.includes(want)) return `missing "${want}": ` + t;
    if (findEl(card, (e) => e.tagName === "DETAILS")) return "the licence or warning is hidden in a collapsed block: " + t;
    const lic = findEl(card, (e) => e.tagName === "A" && e.getAttribute("href") === "https://licence.example/ow");
    if (!lic || lic.getAttribute("target") !== "_blank" || !/noopener/.test(lic.getAttribute("rel") || "")) return "the licence link is not an external noopener link";
    if (!p.button("apps-list", "Install")) return "no Install button: " + t;
    if (p.button("apps-list", "Start") || findEl(card, (e) => e.tagName === "A" && e.text().includes("Open") && e.getAttribute("href") === "http://127.0.0.1:3000")) return "Start or Open offered before it is installed";
  },

  async "app card versions are labelled as install targets"() {
    const version = "9.8.7";
    for (const [state, label] of [["installed", "Installed"], ["running", "Running"], ["not_installed", "Not installed"]]) {
      const p = appsPage(app({ state, version }));
      await p.start(); await p.click("tools-btn");
      const title = findEl(p.el("apps-list"), (e) => e.className === "tool-head");
      if (!title || !title.text().includes(label)) return `missing ${label} status: ` + p.text("apps-list");
      if (title.text().includes(version)) return `install target shown in ${label} heading: ` + title.text();
      if (!p.text("apps-list").includes("Version to install: " + version)) return `missing install version label for ${label}: ` + p.text("apps-list");
    }
  },

  async "an app whose prerequisite is missing says so and offers no Install button"() {
    const p = appsPage(app({ state: "missing", missing: "uv was not found on your PATH, so Open WebUI cannot be installed." }));
    await p.start(); await p.click("tools-btn");
    const t = p.text("apps-list");
    if (!t.includes("uv was not found on your PATH")) return "the missing text is not shown: " + t;
    if (p.button("apps-list", "Install")) return "an Install button is shown although the program it needs was not found";
    if (!t.includes("Open WebUI License")) return "the licence should still be readable: " + t;
  },

  async "Install posts the app name with the page token, shows progress and log, then Start when it is installed"() {
    const p = appsPage(app());
    await p.start(); await p.click("tools-btn");
    p.onPost = { state: "installing", log: ["Collecting open-webui", "Downloading wheel"] };
    p.button("apps-list", "Install").click(); await p.settle();
    const post = p.posts[0];
    if (!post || post.path !== "/api/apps/install" || post.body.name !== "open-webui") return "wrong install request: " + JSON.stringify(p.posts);
    if (post.token !== TOKEN) return "the install request went without the page token: " + post.token;
    await p.advance(1100);
    let t = p.text("apps-list");
    if (!t.includes("Downloading wheel") || !/installing/i.test(t)) return "no progress or log while installing: " + t;
    if (p.button("apps-list", "Install") || p.button("apps-list", "Start")) return "a button is offered while installing";
    p.set({ state: "installed", log: [] });
    await p.advance(1100);
    t = p.text("apps-list");
    if (!p.button("apps-list", "Start")) return "no Start button once installed: " + t;
    if (p.button("apps-list", "Install")) return "Install is still offered once installed";
  },

  async "Start is replaced by the blocked text when the app cannot start now"() {
    const blocked = "Start a chat first: Open WebUI reaches the model through the guarded address.";
    const p = appsPage(app({ state: "installed", blocked }));
    await p.start(); await p.click("tools-btn");
    if (p.button("apps-list", "Start")) return "Start is offered although the app cannot start";
    if (!p.text("apps-list").includes(blocked)) return "the blocked text is missing: " + p.text("apps-list");
    const off = findEl(p.el("apps-list"), (e) => e.tagName === "BUTTON" && e.disabled);
    if (off) return "a disabled button stands in for the reason: " + off.text();
    p.set({ blocked: "" });
    await p.click("tools-recheck");
    await p.click("tools-btn");
    if (!p.button("apps-list", "Start")) return "Start did not appear once nothing blocks it: " + p.text("apps-list");
  },

  async "Start posts the app name with the token, shows starting, then Open and Stop when it runs"() {
    const p = appsPage(app({ state: "installed" }));
    await p.start(); await p.click("tools-btn");
    p.onPost = { state: "starting", log: ["INFO Waiting for startup"] };
    p.button("apps-list", "Start").click(); await p.settle();
    const post = p.posts[0];
    if (!post || post.path !== "/api/apps/start" || post.body.name !== "open-webui" || post.token !== TOKEN) return "wrong start request: " + JSON.stringify(p.posts);
    if (!/starting/i.test(p.text("apps-list")) || !p.text("apps-list").includes("Waiting for startup")) return "no starting state with log: " + p.text("apps-list");
    p.set({ state: "running" });
    await p.advance(1100);
    const open = findEl(p.el("apps-list"), (e) => e.tagName === "A" && e.text().trim() === "Open WebUI" && e.getAttribute("href") === "http://127.0.0.1:3000");
    if (!open) return "no Open link to the app's address: " + p.text("apps-list");
    if (open.getAttribute("target") !== "_blank" || !/noopener/.test(open.getAttribute("rel") || "")) return "the Open link does not open a new tab with noopener";
    if (p.button("apps-list", "Start")) return "Start is offered while running";
    p.button("apps-list", "Stop").click(); await p.settle();
    const stop = p.posts[1];
    if (!stop || stop.path !== "/api/apps/stop" || stop.body.name !== "open-webui" || stop.token !== TOKEN) return "wrong stop request: " + JSON.stringify(p.posts);
  },

  async "an installed app says who to sign in as, and Copy password fetches it with the token without showing it"() {
    for (const state of ["installed", "running"]) {
      const p = appsPage(app({ state, sign_in: "you@launchpad.local" }));
      await p.start(); await p.click("tools-btn");
      if (!p.text("apps-list").includes("you@launchpad.local")) return state + ": the sign-in name is not shown: " + p.text("apps-list");
      const btn = p.button("apps-list", "Copy password");
      if (!btn) return state + ": no Copy password button";
      btn.click(); await p.settle();
      const post = p.posts[p.posts.length - 1];
      if (!post || post.path !== "/api/apps/credentials" || post.body.name !== "open-webui" || post.token !== TOKEN) return "wrong credentials request: " + JSON.stringify(p.posts);
      if (p.state.copied[0] !== "pw-secret-9") return "the password was not copied: " + JSON.stringify(p.state.copied);
      if (p.text("apps-list").includes("pw-secret-9") || p.text("apps-list").includes("pw-secret")) return "the password is shown on the page";
    }
    const q = appsPage(app());
    await q.start(); await q.click("tools-btn");
    if (q.button("apps-list", "Copy password")) return "Copy password offered before the install";
  },

  async "a failed app shows what went wrong and its log, and can be installed again"() {
    const p = appsPage(app({ state: "failed", error: "pip exited with status 1", log: ["ERROR: no matching distribution"] }));
    await p.start(); await p.click("tools-btn");
    const t = p.text("apps-list");
    if (!t.includes("pip exited with status 1") || !t.includes("no matching distribution")) return "error or log missing: " + t;
    if (!p.button("apps-list", "Install")) return "no way to try again: " + t;
  },

  async "MLflow has its own card next to Open WebUI: Install, Start with no chat, Open in a new tab, Stop, no password"() {
    // MLflow does not use the model: the server sends no `blocked` and no `sign_in` for it even with no chat running,
    // while Open WebUI on the same screen still waits for a chat. Each button acts on its own card's app only.
    const mlflow = { name: "mlflow", title: "MLflow", version: "3.19.0", summary: "A local trace server for your agents.",
      licence: { name: "Apache License 2.0", url: "https://licence.example/mlflow", summary: "Free to use, change and share.", branding: "Shown as MLflow." },
      network: [{ what: "The Assistant panel, if you use it", host: "the services you choose" }], install_hosts: ["pypi.org", "files.pythonhosted.org"],
      state: "not_installed", missing: "", blocked: "", sign_in: "", url: "http://127.0.0.1:5055", log: [], error: "" };
    let apps = { "open-webui": app({ state: "installed", blocked: "Start a chat first.", sign_in: "you@launchpad.local" }), mlflow };
    const posts = [];
    let next = {};
    const p = makePage({ routes: (path, opts) => {
      if (path === "/api/state") return STATE;
      if (path === "/api/progress") return { state: "idle" };
      if (path === "/api/tools") return TOOLS;
      if (path === "/api/apps" && !(opts && opts.method === "POST")) return { apps: [apps["open-webui"], apps.mlflow] };
      if (path.startsWith("/api/apps/")) {
        const body = JSON.parse(opts.body);
        posts.push({ path, body, token: opts.headers["X-LP-Token"] });
        apps = { ...apps, [body.name]: { ...apps[body.name], ...next } };
        return { ok: true };
      }
      return {};
    } });
    const card = (title) => (p.el("apps-list").children || []).find((c) => c.className && c.className.includes("card") && c.text().includes(title));
    const btnIn = (c, label) => findEl(c, (e) => e.tagName === "BUTTON" && e.text().trim() === label);
    const openIn = (c) => findEl(c, (e) => e.tagName === "A" && e.text().trim() === "Open MLflow" && e.getAttribute("href") === "http://127.0.0.1:5055");
    await p.start(); await p.click("tools-btn");
    let m = card("MLflow"), o = card("Open WebUI");
    if (!m || !o) return "one card per app is expected: " + p.text("apps-list");
    const heading = findEl(p.el("apps-list"), (e) => e.tagName === "H2");
    if (!heading || heading.text().trim() !== "Apps you can install") return "the apps section is not headed Apps you can install: " + p.text("apps-list");
    for (const want of ["Apache License 2.0", "This app may connect to the internet:", "the services you choose"])
      if (!m.text().includes(want)) return `the MLflow card misses "${want}": ` + m.text();
    if (!o.text().includes("Start a chat first.") || btnIn(o, "Start")) return "Open WebUI should still wait for a chat: " + o.text();
    next = { state: "installing", log: ["Installing mlflow==3.19.0"] };
    btnIn(m, "Install").click(); await p.settle();
    if (!posts[0] || posts[0].path !== "/api/apps/install" || posts[0].body.name !== "mlflow" || posts[0].token !== TOKEN) return "wrong install request: " + JSON.stringify(posts);
    apps.mlflow = { ...apps.mlflow, state: "installed", log: [] };
    await p.advance(1100);
    m = card("MLflow");
    if (!btnIn(m, "Start")) return "MLflow offers no Start without a chat: " + m.text();
    if (btnIn(m, "Copy password") || m.text().includes("Sign in")) return "MLflow has no login, yet a sign-in is offered: " + m.text();
    next = { state: "starting", log: ["Uvicorn running"] };
    btnIn(m, "Start").click(); await p.settle();
    if (posts[1].path !== "/api/apps/start" || posts[1].body.name !== "mlflow" || posts[1].token !== TOKEN) return "wrong start request: " + JSON.stringify(posts);
    if (openIn(card("MLflow"))) return "Open is offered before MLflow answers";
    apps.mlflow = { ...apps.mlflow, state: "running" };
    await p.advance(1100);
    m = card("MLflow");
    const open = openIn(m);
    if (!open) return "no Open link to MLflow's address: " + m.text();
    if (open.getAttribute("target") !== "_blank" || !/noopener/.test(open.getAttribute("rel") || "")) return "Open does not open a new tab with noopener";
    if (openIn(card("Open WebUI"))) return "the MLflow link landed on the Open WebUI card";
    next = { state: "installed" };
    btnIn(m, "Stop").click(); await p.settle();
    if (posts[2].path !== "/api/apps/stop" || posts[2].body.name !== "mlflow" || posts[2].token !== TOKEN) return "wrong stop request: " + JSON.stringify(posts);
    if (posts.some((x) => x.body.name !== "mlflow")) return "a button acted on the other app: " + JSON.stringify(posts);
  },

  async "an older installed app shows both versions and Update, with what to copy first"() {
    const p = appsPage(app({ state: "installed", version: "0.14.3", installed_version: "0.14.0", update: "0.14.3",
      data_folder: ".external-apps/open-webui/data", blocked: "Start a chat first." }));
    await p.start(); await p.click("tools-btn");
    const t = p.text("apps-list");
    if (!t.includes("Installed version: 0.14.0")) return "the installed version is missing: " + t;
    for (const want of ["is kept", "Copy the folder .external-apps/open-webui/data first", "may not read"])
      if (!t.includes(want)) return `the update warning misses "${want}": ` + t;
    if (!p.button("apps-list", "Update to 0.14.3")) return "no update button, although nothing has to run for it: " + t;
    p.onPost = { state: "installing" };
    p.button("apps-list", "Update to 0.14.3").click(); await p.settle();
    const post = p.posts[0];
    if (!post || post.path !== "/api/apps/install" || post.body.name !== "open-webui" || post.token !== TOKEN) return "wrong update request: " + JSON.stringify(p.posts);
    if (p.button("apps-list", "Update to 0.14.3")) return "Update is offered while installing";
    p.set({ state: "installed", installed_version: "0.14.3", update: "" });
    await p.advance(1100);
    const after = p.text("apps-list");
    if (!after.includes("Installed version: 0.14.3") || p.button("apps-list", "Update to 0.14.3") || after.includes("may not read")) return "the update is still offered: " + after;
  },

  async "a running app with an update says to stop it first and offers no update button"() {
    const p = appsPage(app({ state: "running", installed_version: "0.14.0", update: "0.14.3", data_folder: "x/data" }));
    await p.start(); await p.click("tools-btn");
    const t = p.text("apps-list");
    if (!t.includes("Stop Open WebUI first")) return "does not say to stop it: " + t;
    if (p.button("apps-list", "Update to 0.14.3")) return "an update button while it runs";
  },

  async "Home says once that an app has an update and links to its card"() {
    const p = appsPage(app({ state: "installed", installed_version: "0.14.0", update: "0.14.3" }));
    await p.start();
    const t = p.text("home-updates");
    for (const want of ["Open WebUI 0.14.3", "0.14.0"]) if (!t.includes(want)) return `the notice misses "${want}": ` + t;
    const link = findEl(p.el("home-updates"), (e) => e.tagName === "A" && e.getAttribute("href") === "#settings");
    if (!link) return "no link to Settings: " + t;
    link.click(); await p.click("tools-btn");
    if (!findEl(p.el("apps-list"), (e) => (e.id || (e.getAttribute && e.getAttribute("id"))) === "app-open-webui")) return "the card has no address to go to";
    const q = appsPage(app({ state: "installed", installed_version: "0.14.3", update: "" }));
    await q.start();
    if (q.text("home-updates").trim()) return "a notice without an update: " + q.text("home-updates");
  },

  async "an error answer to an app action is shown on the card, and the apps list failing does not break the screen"() {
    const p = appsPage(app(), { refuse: "Another app job is running." });
    await p.start(); await p.click("tools-btn");
    p.button("apps-list", "Install").click(); await p.settle();
    if (!p.text("apps-list").includes("Another app job is running.")) return "the refusal is not shown: " + p.text("apps-list");
    const q = makePage({ routes: (path) => (path === "/api/state" ? STATE : path === "/api/progress" ? { state: "idle" } : path === "/api/tools" ? TOOLS : path === "/api/apps" ? { __reject: "Failed to fetch" } : {}) });
    await q.start(); await q.click("tools-btn");
    if (!q.text("tools-list").includes("Ollama")) return "the tools list broke when /api/apps failed";
    if (/\b(undefined|null)\b/.test(q.text("apps-list"))) return "undefined or null leaked: " + q.text("apps-list");
  },
});

// One Open WebUI as /api/apps describes it, and a page whose server answers for it (state changes through p.set).
function app(over) {
  return { name: "open-webui", title: "Open WebUI", version: "0.14.3", summary: "A chat page for local models.",
    licence: { name: "Open WebUI License", url: "https://licence.example/ow", summary: "Free to use; changes need a licence.", branding: "Keep the name Open WebUI visible." },
    network: [{ what: "version checks", host: "api.openwebui.com" }], install_hosts: ["pypi.org", "files.pythonhosted.org"],
    state: "not_installed", missing: "", blocked: "", url: "http://127.0.0.1:3000", log: [], error: "", ...over };
}
function appsPage(first, { refuse = "" } = {}) {
  let cur = first;
  const posts = [];
  const p = makePage({ routes: (path, opts) => {
    if (path === "/api/state") return STATE;
    if (path === "/api/progress") return { state: "idle" };
    if (path === "/api/tools") return TOOLS;
    if (path === "/api/apps" && !(opts && opts.method === "POST")) return { apps: [cur] };
    if (path.startsWith("/api/apps/")) {
      posts.push({ path, body: JSON.parse(opts.body), token: opts.headers["X-LP-Token"] });
      if (path === "/api/apps/credentials") return { email: "you@launchpad.local", password: "pw-secret-9" };
      if (!refuse) cur = { ...cur, ...p.onPost };           // the server's state after it accepted the action
      return refuse ? { __status: 409, error: refuse } : { ok: true };
    }
    return {};
  } });
  p.posts = posts; p.onPost = {};
  p.set = (over) => { cur = { ...cur, ...over }; };
  return p;
}

// --- The whisper.cpp card on Labs (utils/whisper_server.py, utils/llama_install.py WhisperInstaller) --------------
const W_LOOKED = [{ where: "the WHISPER_SERVER setting", path: "", found: false },
  { where: "the PATH", path: "", found: false },
  { where: "the project's bin/whisper folder", path: "/p/proj/bin/whisper/whisper-server", found: false }];
const W_MODELS = [["ggml-tiny.en.bin", "tiny, English only, 78 MB", 77704715], ["ggml-tiny.bin", "tiny, many languages, 78 MB", 77691713],
  ["ggml-base.en.bin", "base, English only, 148 MB", 147964211], ["ggml-base.bin", "base, many languages, 148 MB", 147951465],
  ["ggml-small.en.bin", "small, English only, 488 MB", 487614201], ["ggml-small.bin", "small, many languages, 488 MB", 487601967]]
  .map(([name, label, size], i) => ({ name, label, size, licence: "MIT", repo: "ggerganov/whisper.cpp", local: i === 0 }));
const W_NONE = { found: "", looked: W_LOOKED, offer: { how: "download", kind: "cpu", into: "/p/proj/bin/whisper" },
  install: { state: "idle", log: [] }, server: { state: "idle", found: "", looked: W_LOOKED }, models: W_MODELS, refused: [],
  looked_for_models: "Looked for ggml-*.bin files in /p/models: 1 whisper model(s).", download: { state: "idle" } };
const wInstall = (j) => ({ ...W_NONE, install: { log: [], ...j } });
function whisperRoutes({ infos, posts = [], post = (path) => ({ ok: true }) }) {
  let i = 0;
  const gets = [];
  const fn = (path, opts) => {
    if (path === "/api/state") return STATE;
    if (path === "/api/progress") return { state: "idle" };
    if (path === "/api/tools") return TOOLS;
    if (path === "/api/whisper" && !(opts && opts.method === "POST")) { gets.push(path); return infos[Math.min(i++, infos.length - 1)]; }
    if (path.startsWith("/api/whisper/")) {
      posts.push({ path, body: JSON.parse(opts.body), token: opts.headers["X-LP-Token"] });
      i = Math.max(i, 1);
      return post(path, opts);
    }
    return {};
  };
  fn.gets = gets;
  return fn;
}
async function whisperPage(routes, hash = "#labs") {
  const p = makePage({ hash, routes });
  await p.start();
  return p;
}

Object.assign(scenarios, {
  async "the whisper.cpp card says when whisper-server is not found, lists every place looked, and offers the install"() {
    const p = await whisperPage(whisperRoutes({ infos: [W_NONE] }));
    const t = p.text("whisper-card");
    if (!t.includes("whisper.cpp") || !/Optional\. Speech to text for the Speech lab\. Runs on this computer\./.test(t)) return "heading or note missing: " + t;
    if (!/Not found\. Looked in:/.test(t)) return "does not say it looked: " + t;
    for (const want of ["the WHISPER_SERVER setting", "the PATH", "the project's bin/whisper folder", "/p/proj/bin/whisper/whisper-server"])
      if (!t.includes(want)) return "place not listed: " + want + " in " + t;
    if (!p.button("whisper-card", "Install whisper.cpp")) return "no install button: " + t;
    if (!t.includes("CPU") || !t.includes("/p/proj/bin/whisper") || !t.includes("github.com/ggml-org/whisper.cpp") || !/SHA-256/.test(t)) return "what it downloads and where is not said: " + t;
  },

  async "a CUDA offer says it downloads the CUDA build"() {
    const p = await whisperPage(whisperRoutes({ infos: [{ ...W_NONE, offer: { how: "download", kind: "cuda", into: "/p/proj/bin/whisper" } }] }));
    if (!p.text("whisper-card").includes("CUDA")) return "CUDA not named: " + p.text("whisper-card");
  },

  async "a manual offer gives the reason and no install button"() {
    const p = await whisperPage(whisperRoutes({ infos: [{ ...W_NONE, offer: { how: "manual", reason: "macOS: no whisper-server release build." } }] }));
    const t = p.text("whisper-card");
    if (!t.includes("macOS: no whisper-server release build.")) return "reason missing: " + t;
    if (p.button("whisper-card", "Install whisper.cpp")) return "an install button without a build to install";
  },

  async "a found whisper-server shows its path and where it was found"() {
    const found = { ...W_NONE, found: "/usr/bin/whisper-server", looked: [W_LOOKED[0], { where: "the PATH", path: "/usr/bin/whisper-server", found: true }, W_LOOKED[2]] };
    const p = await whisperPage(whisperRoutes({ infos: [found] }));
    const t = p.text("whisper-card");
    if (!t.includes("/usr/bin/whisper-server") || !t.includes("on your PATH")) return "path or place missing: " + t;
    if (/Not found\. Looked in/.test(t)) return "says not found: " + t;
    if (p.button("whisper-card", "Install whisper.cpp")) return "an install offered although it is found";
  },

  async "installing sends the page token, polls, shows each state in words, then the path"() {
    const posts = [];
    const done = wInstall({ state: "done", path: "/p/proj/bin/whisper/whisper-server", version: "v1.8.0", log: ["Installed: it"] });
    const doneFound = { ...done, found: "/p/proj/bin/whisper/whisper-server" };
    const routes = whisperRoutes({ posts, infos: [W_NONE, wInstall({ state: "checking", log: ["Looking for the release"] }),
      wInstall({ state: "downloading", done: 50 * 1048576, total: 100 * 1048576, log: ["Downloading u"] }),
      wInstall({ state: "verifying", log: ["a: SHA-256 matches"] }), wInstall({ state: "installing", log: [] }), doneFound] });
    const p = await whisperPage(routes);
    p.button("whisper-card", "Install whisper.cpp").click(); await p.settle();
    if (JSON.stringify(posts) !== JSON.stringify([{ path: "/api/whisper/install", body: { variant: "auto" }, token: "t" }])) return "install request: " + JSON.stringify(posts);
    let t = p.text("whisper-card");
    if (!/Checking/.test(t) || !t.includes("Looking for the release")) return "checking state or log missing: " + t;
    if (p.button("whisper-card", "Install whisper.cpp")) return "install button shown while installing";
    await p.advance(700); t = p.text("whisper-card");
    if (!/Downloading 50 of 100 MB/.test(t) || !t.includes("Downloading u")) return "download progress missing: " + t;
    await p.advance(700); t = p.text("whisper-card");
    if (!/Verifying/.test(t)) return "verifying missing: " + t;
    await p.advance(700); t = p.text("whisper-card");
    if (!/Installing/.test(t)) return "installing missing: " + t;
    await p.advance(700); t = p.text("whisper-card");
    if (!/Installed/.test(t) || !t.includes("/p/proj/bin/whisper/whisper-server")) return "done not shown with the path: " + t;
  },

  async "an install that finished shows the text about a copy that comes first"() {
    const shadowed = "Another whisper-server comes first: /usr/bin/whisper-server. Set WHISPER_SERVER=/p to use the new one.";
    const done = { ...wInstall({ state: "done", path: "/usr/bin/whisper-server", shadowed }), found: "/usr/bin/whisper-server" };
    const p = await whisperPage(whisperRoutes({ infos: [done] }));
    if (!p.text("whisper-card").includes(shadowed)) return "shadowed text missing: " + p.text("whisper-card");
  },

  async "a failed install shows the error and the log, and keeps the button"() {
    const posts = [];
    const failed = wInstall({ state: "failed", error: "The downloaded whisper-server did not start. Nothing was installed.", log: ["error while loading shared libraries: libx.so"] });
    const p = await whisperPage(whisperRoutes({ posts, infos: [failed] }));
    const t = p.text("whisper-card");
    if (!t.includes("did not start") || !t.includes("libx.so")) return "error or log missing: " + t;
    const b = p.button("whisper-card", "Install whisper.cpp");
    if (!b) return "no button to try again: " + t;
    b.click(); await p.settle();
    if (posts.length !== 1 || posts[0].path !== "/api/whisper/install") return "try again did not post: " + JSON.stringify(posts);
  },

  async "a refused install request is shown in words"() {
    const routes = whisperRoutes({ infos: [W_NONE], post: () => ({ __status: 409, error: "A whisper model is downloading. Install whisper.cpp when it has finished." }) });
    const p = await whisperPage(routes);
    p.button("whisper-card", "Install whisper.cpp").click(); await p.settle();
    if (!p.text("whisper-card").includes("A whisper model is downloading")) return "refusal not shown: " + p.text("whisper-card");
  },

  async "polling stops after the install is done, after it failed, and when the Labs view is left"() {
    for (const end of ["done", "failed"]) {
      const last = wInstall({ state: end, error: end === "failed" ? "no" : "", path: "/x/whisper-server", log: [] });
      const routes = whisperRoutes({ infos: [W_NONE, wInstall({ state: "downloading", done: 1, total: 2, log: [] }), last] });
      const p = await whisperPage(routes);
      p.button("whisper-card", "Install whisper.cpp").click(); await p.settle();
      await p.advance(5000);
      const n = routes.gets.length;
      await p.advance(30000);
      if (routes.gets.length !== n) return end + ": still polling after the end (" + n + " -> " + routes.gets.length + ")";
    }
    const routes = whisperRoutes({ infos: [wInstall({ state: "downloading", done: 1, total: 2, log: [] })] });
    const p = await whisperPage(routes);
    await p.click("labs-back");
    await p.advance(1000);
    const n = routes.gets.length;
    await p.advance(30000);
    if (routes.gets.length !== n) return "still polling after leaving the view";
  },

  async "the models list shows size, licence and Downloaded or a Download button for each of the six"() {
    const p = await whisperPage(whisperRoutes({ infos: [W_NONE] }));
    const t = p.text("whisper-card");
    for (const m of W_MODELS) if (!t.includes(m.label)) return "model missing: " + m.label;
    if (!t.includes("148 MB") || !t.includes("488 MB") || !t.includes("MIT")) return "size or licence missing: " + t;
    if (!/Downloaded/.test(t)) return "no Downloaded: " + t;
    let n = 0; while (p.button("whisper-card", "Download", n)) n++;
    if (n !== 5) return "expected 5 Download buttons, found " + n;
    if (!t.includes("huggingface.co/ggerganov/whisper.cpp") || !/SHA-256 Hugging Face publishes/.test(t)) return "source and check not said: " + t;
  },

  async "a Download click sends the model name with the page token, and while one downloads the others are disabled"() {
    const posts = [];
    const dl = { state: "downloading", name: "ggml-base.bin", done: 74 * 1048576, total: 148 * 1048576, error: "" };
    const routes = whisperRoutes({ posts, infos: [W_NONE, { ...W_NONE, download: dl }, { ...W_NONE, download: { ...dl, state: "done" }, models: W_MODELS.map((m) => (m.name === "ggml-base.bin" ? { ...m, local: true } : m)) }] });
    const p = await whisperPage(routes);
    const b = p.button("whisper-card", "Download", 2);                       // the fourth model is ggml-base.bin
    b.click(); await p.settle();
    if (JSON.stringify(posts) !== JSON.stringify([{ path: "/api/whisper/model", body: { name: "ggml-base.bin" }, token: "t" }])) return "model request: " + JSON.stringify(posts);
    const t = p.text("whisper-card");
    if (!/74 of 148 MB/.test(t)) return "progress not shown: " + t;
    const bar = findEl(p.el("whisper-card"), (e) => e.getAttribute && e.getAttribute("role") === "progressbar");
    if (!bar || bar.getAttribute("aria-valuenow") !== "50") return "no progress bar at 50%";
    let n = 0, enabled = 0;
    for (let k = 0; p.button("whisper-card", "Download", k); k++) { n++; if (!p.button("whisper-card", "Download", k).disabled) enabled++; }
    if (enabled) return enabled + " of " + n + " Download buttons are enabled while a model downloads";
    await p.advance(1000);
    const after = p.text("whisper-card");
    if (/74 of 148 MB/.test(after)) return "progress still shown after it finished";
    let m = 0; while (p.button("whisper-card", "Download", m)) m++;
    if (m !== 4) return "expected 4 Download buttons after the download, found " + m;
  },

  async "a failed model download shows its error in words and the button to try again"() {
    const dl = { state: "error", name: "ggml-tiny.bin", done: 0, total: 77691713, error: "The SHA-256 of ggml-tiny.bin does not match the one Hugging Face publishes. The file was removed." };
    const p = await whisperPage(whisperRoutes({ infos: [{ ...W_NONE, download: dl }] }));
    const t = p.text("whisper-card");
    if (!t.includes("does not match the one Hugging Face publishes")) return "error not shown: " + t;
    const b = p.button("whisper-card", "Download", 0);
    if (!b || b.disabled) return "no enabled Download button to try again";
  },

  async "a refused file is listed with its reason"() {
    const refused = [{ name: "ggml-model-q4.gguf.bin", reason: "ggml-model-q4.gguf.bin is a GGUF file. whisper.cpp reads its own ggml .bin files, not GGUF." }];
    const p = await whisperPage(whisperRoutes({ infos: [{ ...W_NONE, refused }] }));
    const t = p.text("whisper-card");
    if (!t.includes("ggml-model-q4.gguf.bin") || !t.includes("is a GGUF file")) return "refused file or reason missing: " + t;
  },

  async "text from the server is shown as text, never as markup"() {
    const evil = "<img src=x onerror=alert(1)>&amp;<b>x</b>";
    const info = { ...W_NONE, refused: [{ name: evil, reason: evil }], looked: [{ where: evil, path: evil, found: false }],
      install: { state: "failed", error: evil, log: [evil] }, download: { state: "error", name: "ggml-tiny.bin", error: evil } };
    const p = await whisperPage(whisperRoutes({ infos: [info] }));
    if (!p.text("whisper-card").includes(evil)) return "the markup characters were not shown as they came: " + p.text("whisper-card");
    if (findEl(p.el("whisper-card"), (e) => e.tagName && ["IMG", "B"].includes(e.tagName.toUpperCase()) && /x/.test(e.text ? e.text() : "") && e.getAttribute("src") === "x")) return "an element was made from server text";
  },
});

function findEl(root, pred) {
  if (!root) return null;
  if (pred(root)) return root;
  for (const c of root.children || []) { const f = findEl(c, pred); if (f) return f; }
  return null;
}

(async () => {
  await fake.runAll(scenarios);
  fake.finish();
})();
