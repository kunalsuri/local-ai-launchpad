// Runs the real <script> of ui/ocr/index.html (an app page of the setup server) against the fake DOM, fake timers and a
// fake setup server (GET /api/state, GET /api/ocr, POST /api/ocr/start|stop|read), printing one JSON line per scenario:
// {"name", "ok", "detail"}. Every state of the engine panel and every failure message the page can show has a scenario.
// Driven by tests/test_ui_server.py (TestPageScript.test_ocr_page_scenarios). Usage: node tests/ocr_harness.js ui/ocr/index.html
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));

const NOT_ANSWERING = "The setup page is not answering. Is the launchpad still running?";
const LICENCE = { name: "Example Community Licence 1.0", url: "https://example.org/licence", summary: "Free for personal use. Read it before any commercial use." };
const BASE = {
  engine: "ocria", title: "OCRia-nano", licence: LICENCE, set_up: true, setup_steps: ["python launchpad/engines/ocria/setup.py --install"],
  model_installed: true, pull_command: "python launchpad/engines/ocria/server.py --pull", state: "idle", port: null, log: [],
};
const ONE_PAGE = { text: "# Invoice\n\nTotal: 42", pages: [{ page: 1, markdown: "# Invoice\n\nTotal: 42", text: "INVOICE 7\nTotal: 42" }] };

function answer(status, body) {
  return { ok: status < 400, status, json: async () => { if (typeof body === "string") throw new SyntaxError("not json"); return JSON.parse(JSON.stringify(body)); } };
}

// cfg.status: fields over BASE. cfg.read / cfg.start / cfg.stop: (opts) -> [status, body] | "hang" | an Error (a request that fails).
// srv.status is what GET /api/ocr answers now; a scenario changes it to move the engine along.
function load(htmlPath, cfg = {}) {
  const html = fs.readFileSync(htmlPath, "utf8");
  const doc = fake.makeDocument(html);
  // The top-bar Guard pill polls /api/guard on its own clock (fake.splitTimers): `timers` and `srv.calls` stay the page's.
  const clocks = fake.splitTimers(), timers = clocks.page;
  const srv = { status: { ...BASE, ...(cfg.status || {}) }, calls: [], getFails: !!cfg.getFails, stateFails: !!cfg.stateFails };
  const copied = [], saved = [];
  const call = (url, opts) => srv.calls.find((c) => c.url === url && c.method === (opts.method || "GET"));
  const reply = (out) => {
    if (out instanceof Error) throw new TypeError("Failed to fetch");
    return answer(out[0], out[1]);
  };
  const hang = (opts) => new Promise((resolve, reject) => {
    opts.signal.addEventListener("abort", () => { const e = new Error("aborted"); e.name = "AbortError"; reject(e); });
  });
  const fetch = async (url, opts = {}) => {
    if (url === "/api/guard") return answer(200, { chat: { state: "idle" }, guard: { counts: {}, network: {} } });
    srv.calls.push({ url, method: opts.method || "GET", headers: opts.headers || {}, body: opts.body, signal: opts.signal });
    if (url === "/api/state") {
      if (srv.stateFails) throw new TypeError("Failed to fetch");
      return answer(200, { token: cfg.token === undefined ? "tok-7" : cfg.token });
    }
    if (url === "/api/ocr") {
      if (srv.getFails) throw new TypeError("Failed to fetch");
      return answer(200, srv.status);
    }
    if (url === "/api/ocr/start") {
      const out = cfg.start ? cfg.start(opts, srv) : (srv.status = { ...srv.status, state: "starting" }, [202, srv.status]);
      return out === "hang" ? hang(opts) : reply(out);
    }
    if (url === "/api/ocr/stop") {
      const out = cfg.stop ? cfg.stop(opts, srv) : (srv.status = { ...srv.status, state: "stopping" }, [200, srv.status]);
      return out === "hang" ? hang(opts) : reply(out);
    }
    if (url === "/api/ocr/read") {
      const out = cfg.read ? cfg.read(opts, srv) : [200, ONE_PAGE];
      return out === "hang" ? hang(opts) : reply(out);
    }
    throw new Error("unexpected fetch " + url);
  };
  const URLfake = { createObjectURL: (blob) => { saved.push(blob); return "blob:x"; }, revokeObjectURL() {} };
  const ctx = {
    document: doc,
    window: { addEventListener() {}, URL: URLfake },
    URL: URLfake,
    Blob: class { constructor(parts, opts) { this.parts = parts; this.type = opts && opts.type; } },
    navigator: { clipboard: { writeText: async (t) => { copied.push(t); } }, platform: "Linux" },
    localStorage: { getItem() { return null; }, setItem() {} },
    AbortController: global.AbortController,
    performance: { now: (() => { let t = 0; return () => (t += 1500); })() },
    setTimeout: clocks.setTimeout,
    clearTimeout: clocks.clearTimeout,
    fetch,
    console,
  };
  fake.runScript(html, ctx, htmlPath);
  const el = (id) => doc.getElementById(id);
  const choose = (file) => el("file").handlers.change[0].call({ files: [file], value: file.name });
  const drop = (files) => el("drop").handlers.drop[0]({ dataTransfer: { types: ["Files"], files }, preventDefault() {}, stopPropagation() {} });
  const view = (name) => doc.querySelectorAll("#views button").find((b) => b.getAttribute("data-view") === name).click();
  const gets = () => srv.calls.filter((c) => c.url === "/api/ocr" && c.method === "GET").length;
  const posts = (url) => srv.calls.filter((c) => c.url === url && c.method === "POST");
  const everything = () => doc.body.text();
  return { el, srv, timers, copied, saved, choose, drop, view, doc, gets, posts, call, everything };
}

const png = (name = "scan.png", size = 2048, type = "image/png") => ({ name, size, type });
const RUNNING = { state: "running", port: 8801 };
const has = (text, words) => String(text).includes(words);
// A running page that has been started and polled, ready to read a file.
async function running(page, cfg = {}) {
  const p = load(page, { ...cfg, status: { ...RUNNING, ...(cfg.status || {}) } });
  await fake.settle();
  return p;
}
const timerDelays = (p) => p.timers.list.map((t) => t.ms);

// An error the page throws outside a button press (a poll, a timer) would end this process with no result at all:
// it is reported as a failed scenario instead.
process.on("unhandledRejection", (e) => fake.results.push({ name: "the page threw outside a scenario", ok: false, detail: String((e && e.stack) || e).split("\n").slice(0, 3).join(" | ") }));

(async () => {
  const page = process.argv[2];

  await fake.check("opening the page asks the setup page for its token and for the engine's state", async () => {
    const p = load(page);
    await fake.settle();
    if (!p.call("/api/state", {})) return "/api/state was not asked for";
    if (p.gets() !== 1) return "GET /api/ocr calls: " + p.gets();
    if (p.el("engine").textContent !== "OCRia-nano") return "badge: " + p.el("engine").textContent;
  });

  await fake.check("not set up: no Start button, the steps are copyable commands, the guide is named, the licence is shown", async () => {
    const p = load(page, { status: { set_up: false, model_installed: null } });
    await fake.settle();
    if (!p.el("start").hidden) return "Start is shown for an engine that is not set up";
    if (!p.el("stop").hidden) return "Stop is shown";
    if (p.el("engine-state").textContent !== "Not set up") return "state: " + p.el("engine-state").textContent;
    const box = p.el("engine-setup");
    if (box.hidden) return "the setup steps are hidden";
    if (!has(box.text(), "not set up")) return "words: " + box.text();
    if (!has(box.text(), "launchpad/docs/guides/ocr.md")) return "the guide is not named: " + box.text();
    const codes = box.all().filter((e) => e.tagName === "CODE").map((e) => e.textContent);
    if (codes.length !== 1 || codes[0] !== BASE.setup_steps[0]) return "commands: " + JSON.stringify(codes);
    if (p.timers.list.length) return "a timer keeps polling: " + JSON.stringify(timerDelays(p));
    const copy = box.all().filter((e) => e.hasClass("copy-btn"));
    if (copy.length !== 1) return "copy buttons: " + copy.length;
    copy[0].click();
    await fake.settle();
    if (p.copied[0] !== BASE.setup_steps[0]) return "copied: " + JSON.stringify(p.copied);
    const lic = p.el("engine-licence");
    if (lic.hidden || !has(lic.text(), LICENCE.name) || !has(lic.text(), LICENCE.summary)) return "licence: " + lic.text();
    const link = lic.all().find((e) => e.tagName === "A");
    if (!link || link.getAttribute("href") !== LICENCE.url) return "licence link missing";
    if (!p.el("engine-model").hidden) return "the model message is shown for an engine that is not set up";
    if (!p.el("choose").disabled) return "Choose file is enabled";
    if (!has(p.el("drop-why").textContent, "Set up the OCR engine")) return "why: " + p.el("drop-why").textContent;
  });

  await fake.check("set up and not running: Start is shown, Stop is not, reading is off and says why, the licence comes first", async () => {
    const p = load(page);
    await fake.settle();
    if (p.el("start").hidden || p.el("start").disabled) return "Start is not usable";
    if (p.el("start").textContent.trim() !== "Start OCR model") return "Start label: " + p.el("start").textContent;
    if (!p.el("stop").hidden) return "Stop is shown while nothing runs";
    if (p.el("engine-state").textContent !== "Not running") return "state: " + p.el("engine-state").textContent;
    if (!p.el("engine-setup").hidden) return "setup steps shown for a set-up engine";
    if (p.el("engine-licence").hidden) return "the licence is not shown before the first start";
    if (!p.el("choose").disabled) return "Choose file is enabled";
    if (p.el("drop-why").textContent !== "Start the OCR model to read a file.") return "why: " + p.el("drop-why").textContent;
    if (p.timers.list.length) return "a timer keeps polling an idle engine: " + JSON.stringify(timerDelays(p));
  });

  await fake.check("a stopped engine reads as not running, with Start", async () => {
    const p = load(page, { status: { state: "stopped" } });
    await fake.settle();
    if (p.el("engine-state").textContent !== "Not running" || p.el("start").hidden) return "state: " + p.el("engine-state").textContent;
  });

  await fake.check("Start: one POST with the token, 'Starting the OCR model...', polled every second until it runs", async () => {
    const p = load(page);
    await fake.settle();
    p.el("start").click(); p.el("start").click();   // a double click must start once
    await fake.settle();
    const posts = p.posts("/api/ocr/start");
    if (posts.length !== 1) return "start requests: " + posts.length;
    if (posts[0].headers["X-LP-Token"] !== "tok-7") return "token: " + JSON.stringify(posts[0].headers);
    if (posts[0].body !== "{}") return "body: " + posts[0].body;
    if (p.el("engine-state").textContent !== "Starting the OCR model...") return "state: " + p.el("engine-state").textContent;
    if (!p.el("start").hidden) return "Start still shown while starting";
    if (p.el("stop").hidden) return "Stop is not shown while starting";
    if (!p.el("choose").disabled) return "Choose file is enabled while starting";
    if (!has(p.el("drop-why").textContent, "starting")) return "why: " + p.el("drop-why").textContent;
    if (p.timers.list.length !== 1 || p.timers.list[0].ms > 1500) return "poll timers: " + JSON.stringify(timerDelays(p));
    p.srv.status = { ...p.srv.status, state: "starting", log: ["loading the model", "page 0"] };
    await p.timers.tick();
    if (p.timers.list.length !== 1) return "timers after a poll: " + p.timers.list.length;
    if (!has(p.el("log-text").textContent, "loading the model")) return "log: " + p.el("log-text").textContent;
    p.srv.status = { ...p.srv.status, state: "running", port: 8801 };
    await p.timers.tick();
    if (p.el("engine-state").textContent !== "Running") return "running state: " + p.el("engine-state").textContent;
    if (!has(p.el("engine-title").textContent, "OCRia-nano")) return "title: " + p.el("engine-title").textContent;
    if (p.el("stop").hidden || !p.el("start").hidden) return "buttons while running";
    if (p.el("choose").disabled) return "Choose file stays disabled once running";
    if (p.el("drop-why").textContent !== "") return "why while running: " + p.el("drop-why").textContent;
    if (!p.el("engine-licence").hidden) return "the licence is still in the way while running";
    if (p.timers.list.length !== 1 || p.timers.list[0].ms < 3000) return "poll while running: " + JSON.stringify(timerDelays(p));
  });

  await fake.check("Start refused (409: no free port) is shown in the server's words; Start stays available", async () => {
    const words = "No free port was found for the OCR engine.";
    const p = load(page, { start: () => [409, { ...BASE, error: words }] });
    await fake.settle();
    p.el("start").click();
    await fake.settle();
    if (!has(p.el("engine-msg").text(), words)) return "message: " + p.el("engine-msg").text();
    if (p.el("start").hidden || p.el("start").disabled) return "Start cannot be pressed again";
    if (p.el("engine-state").textContent !== "Not running") return "state: " + p.el("engine-state").textContent;
    if (p.timers.list.length) return "polling after a refused start";
  });

  await fake.check("Start while the engine already runs (409) shows Running and the server's words", async () => {
    const words = "The OCR engine is already running.";
    const p = load(page, { start: () => [409, { ...BASE, ...RUNNING, error: words }] });
    await fake.settle();
    p.el("start").click();
    await fake.settle();
    if (p.el("engine-state").textContent !== "Running") return "state: " + p.el("engine-state").textContent;
    if (!has(p.el("engine-msg").text(), words)) return "message: " + p.el("engine-msg").text();
  });

  await fake.check("Start fails with 500: the server's words are shown", async () => {
    const words = "The OCR engine could not be started: the program was not found.";
    const p = load(page, { start: () => [500, { error: words }] });
    await fake.settle();
    p.el("start").click();
    await fake.settle();
    if (!has(p.el("engine-msg").text(), words)) return "message: " + p.el("engine-msg").text();
    if (p.el("start").hidden || p.el("start").disabled) return "Start cannot be pressed again";
  });

  await fake.check("Start while the setup page is gone: said in words, and it can be pressed again", async () => {
    const p = load(page, { start: () => new Error("down") });
    await fake.settle();
    p.el("start").click();
    await fake.settle();
    if (!has(p.el("engine-msg").text(), NOT_ANSWERING)) return "message: " + p.el("engine-msg").text();
    if (p.el("start").disabled) return "Start stays disabled";
  });

  await fake.check("an answer that is not JSON gives its HTTP status", async () => {
    const p = load(page, { start: () => [502, "<html>"] });
    await fake.settle();
    p.el("start").click();
    await fake.settle();
    if (!has(p.el("engine-msg").text(), "HTTP 502")) return "message: " + p.el("engine-msg").text();
  });

  await fake.check("failed: the error in words, the log lines as text, Start to try again", async () => {
    const log = ["loading <b>model</b>", "Traceback: out of memory", "<img src=x onerror=alert(1)>"];
    const p = load(page, { status: { state: "failed", error: "The OCR engine stopped: it ran out of memory.", log } });
    await fake.settle();
    if (p.el("engine-state").textContent !== "Failed") return "state: " + p.el("engine-state").textContent;
    if (p.el("engine-error").hidden || !has(p.el("engine-error").text(), "The OCR engine stopped: it ran out of memory.")) return "error: " + p.el("engine-error").text();
    if (p.el("log-box").hidden) return "the log is hidden";
    if (p.el("log-text").textContent !== log.join("\n")) return "log: " + JSON.stringify(p.el("log-text").textContent);
    if (p.el("log-text").children.some((c) => c.tagName) || p.doc.created.includes("IMG")) return "log text was made into elements";
    if (p.el("start").hidden) return "no way to try again";
    if (!p.el("stop").hidden) return "Stop shown for a failed engine";
    if (!p.el("choose").disabled) return "Choose file is enabled after a failure";
    if (p.timers.list.length) return "polling a failed engine";
  });

  await fake.check("failed without an error text or a log still says so, with no 'undefined'", async () => {
    const p = load(page, { status: { state: "failed" } });
    await fake.settle();
    if (p.el("engine-error").hidden) return "no message";
    if (!p.el("log-box").hidden) return "an empty log is shown";
    if (/undefined|null/.test(p.everything())) return "the page says undefined or null";
  });

  await fake.check("model not installed: the pull command is copyable, Start is not offered, reading stays off", async () => {
    const p = load(page, { status: { model_installed: false } });
    await fake.settle();
    const box = p.el("engine-model");
    if (box.hidden || !has(box.text(), "model is not installed")) return "words: " + box.text();
    const codes = box.all().filter((e) => e.tagName === "CODE").map((e) => e.textContent);
    if (codes.length !== 1 || codes[0] !== BASE.pull_command) return "commands: " + JSON.stringify(codes);
    box.all().find((e) => e.hasClass("copy-btn")).click();
    await fake.settle();
    if (p.copied[0] !== BASE.pull_command) return "copied: " + JSON.stringify(p.copied);
    if (!p.el("start").hidden) return "Start is offered with no model";
    if (!p.el("choose").disabled) return "Choose file is enabled";
    if (!has(p.el("drop-why").textContent, "Install the OCR model")) return "why: " + p.el("drop-why").textContent;
  });

  await fake.check("running with no model: Stop is shown, reading is off, the pull command is shown", async () => {
    const p = await running(page, { status: { model_installed: false } });
    if (p.el("stop").hidden) return "Stop missing";
    if (!p.el("choose").disabled) return "Choose file is enabled with no model";
    if (p.el("engine-model").hidden) return "no pull command";
    p.drop([png()]);
    await fake.settle();
    if (p.posts("/api/ocr/read").length) return "a file was sent with no model";
    if (!has(p.el("file-status").textContent, "not sent")) return "status: " + p.el("file-status").textContent;
  });

  await fake.check("model status unknown while running: reading stays off and says so", async () => {
    const p = await running(page, { status: { model_installed: null } });
    if (!p.el("choose").disabled) return "Choose file is enabled";
    if (!has(p.el("drop-why").textContent, "cannot tell")) return "why: " + p.el("drop-why").textContent;
  });

  await fake.check("Stop: one POST with the token, 'Stopping...', polled until stopped, then Start is back", async () => {
    const p = await running(page);
    p.el("stop").click(); p.el("stop").click();
    await fake.settle();
    const posts = p.posts("/api/ocr/stop");
    if (posts.length !== 1) return "stop requests: " + posts.length;
    if (posts[0].headers["X-LP-Token"] !== "tok-7") return "token: " + JSON.stringify(posts[0].headers);
    if (p.el("engine-state").textContent !== "Stopping the OCR model...") return "state: " + p.el("engine-state").textContent;
    if (!p.el("start").hidden || !p.el("stop").hidden) return "buttons while stopping";
    if (!p.el("choose").disabled) return "Choose file is enabled while stopping";
    if (p.timers.list.length !== 1 || p.timers.list[0].ms > 1500) return "poll timers: " + JSON.stringify(timerDelays(p));
    p.srv.status = { ...p.srv.status, state: "stopped", port: null };
    await p.timers.tick();
    if (p.el("engine-state").textContent !== "Not running" || p.el("start").hidden) return "after stop: " + p.el("engine-state").textContent;
    if (!p.el("stop").hidden) return "Stop still shown";
    if (!p.el("choose").disabled) return "Choose file is enabled after stop";
    if (p.timers.list.length) return "polling a stopped engine: " + JSON.stringify(timerDelays(p));
  });

  await fake.check("Stop refused or failed: the server's words are shown", async () => {
    const p = await running(page, { stop: () => [500, { error: "The OCR engine did not stop: it is not ours." }] });
    p.el("stop").click();
    await fake.settle();
    if (!has(p.el("engine-msg").text(), "The OCR engine did not stop: it is not ours.")) return "message: " + p.el("engine-msg").text();
    const q = await running(page, { stop: () => new Error("down") });
    q.el("stop").click();
    await fake.settle();
    if (!has(q.el("engine-msg").text(), NOT_ANSWERING)) return "network message: " + q.el("engine-msg").text();
    if (q.el("stop").disabled) return "Stop stays disabled";
  });

  await fake.check("the engine dying while running is noticed by the poll: Failed with its error", async () => {
    const p = await running(page);
    p.srv.status = { ...p.srv.status, state: "failed", error: "The OCR engine exited (code 1).", log: ["boom"] };
    await p.timers.tick();
    if (p.el("engine-state").textContent !== "Failed" || !has(p.el("engine-error").text(), "exited (code 1)")) return "state: " + p.el("engine-state").textContent;
    if (!p.el("choose").disabled) return "Choose file still enabled";
    if (p.timers.list.length) return "polling after the failure";
  });

  await fake.check("the setup page not answering to the state poll is said, retried, and recovers", async () => {
    const p = load(page, { getFails: true });
    await fake.settle();
    if (!has(p.el("engine-msg").text(), NOT_ANSWERING)) return "message: " + p.el("engine-msg").text();
    if (p.el("engine-state").textContent !== "Status unknown") return "state: " + p.el("engine-state").textContent;
    if (!p.el("start").hidden || !p.el("stop").hidden) return "buttons without a known state";
    if (!p.el("choose").disabled) return "Choose file is enabled";
    if (p.timers.list.length !== 1) return "retry timers: " + p.timers.list.length;
    p.srv.getFails = false;
    await p.timers.tick();
    if (p.el("engine-state").textContent !== "Not running" || p.el("start").hidden) return "after recovery: " + p.el("engine-state").textContent;
    if (!p.el("engine-msg").hidden) return "the old message stays: " + p.el("engine-msg").text();
  });

  await fake.check("Check again asks the setup page once more (set up between visits)", async () => {
    const p = load(page, { status: { set_up: false } });
    await fake.settle();
    const before = p.gets();
    p.srv.status = { ...p.srv.status, set_up: true };
    p.el("recheck").click();
    await fake.settle();
    if (p.gets() !== before + 1) return "GET /api/ocr calls: " + before + " -> " + p.gets();
    if (p.el("start").hidden) return "Start did not appear";
  });

  await fake.check("the licence link is only made for http(s) addresses", async () => {
    const p = load(page, { status: { licence: { name: "L", url: "javascript:alert(1)", summary: "S" } } });
    await fake.settle();
    if (p.el("engine-licence").all().some((e) => e.tagName === "A")) return "a javascript: link was made";
    if (!has(p.el("engine-licence").text(), "S")) return "licence: " + p.el("engine-licence").text();
  });

  await fake.check("a minimal status never prints undefined or null", async () => {
    const p = load(page, { status: { title: undefined, licence: undefined, setup_steps: undefined, pull_command: undefined, log: undefined, error: undefined, model_installed: true } });
    await fake.settle();
    if (/undefined|null|NaN|\[object/.test(p.everything())) return p.everything();
    if (p.el("start").hidden) return "Start missing";
  });

  await fake.check("a picture is posted to the setup page as it is, with the token, and its Markdown is shown", async () => {
    const p = await running(page);
    const file = png();
    p.choose(file);
    await fake.settle();
    const posts = p.posts("/api/ocr/read");
    if (posts.length !== 1) return "requests: " + posts.length;
    if (posts[0].body !== file) return "the file itself must be the body";
    if (posts[0].headers["X-LP-Token"] !== "tok-7") return "token: " + JSON.stringify(posts[0].headers);
    if (posts[0].headers["Content-Type"] !== "application/octet-stream") return "content type: " + JSON.stringify(posts[0].headers);
    if (p.el("result").hidden) return "result hidden";
    if (p.el("output").textContent !== "# Invoice\n\nTotal: 42") return "output: " + JSON.stringify(p.el("output").textContent);
    if (!/^1 page · \d+\.\d s$/.test(p.el("stats").textContent)) return "stats: " + p.el("stats").textContent;
    if (p.el("file-status").textContent !== "Read scan.png.") return "status: " + p.el("file-status").textContent;
    if (p.el("choose-text").textContent !== "Choose file") return "button: " + p.el("choose-text").textContent;
  });

  await fake.check("text the engine returns stays text, never markup", async () => {
    const evil = "<img src=x onerror=alert(1)>";
    const p = await running(page, { read: () => [200, { text: evil, pages: [{ page: 1, markdown: evil, text: evil }] }] });
    p.choose(png());
    await fake.settle();
    if (p.el("output").textContent !== evil) return "output: " + p.el("output").textContent;
    if (p.doc.created.includes("IMG")) return "an element was made from the text";
  });

  await fake.check("Plain text shows what the model read, which the Markdown can leave out", async () => {
    const p = await running(page);
    p.choose(png());
    await fake.settle();
    if (!has(p.el("view-note").textContent, "Plain text")) return "markdown note: " + p.el("view-note").textContent;
    p.view("text");
    if (p.el("output").textContent !== "INVOICE 7\nTotal: 42") return "text view: " + JSON.stringify(p.el("output").textContent);
    if (p.el("save-text").textContent !== "Save .txt") return "save label: " + p.el("save-text").textContent;
    p.view("markdown");
    if (p.el("save-text").textContent !== "Save .md") return "save label back: " + p.el("save-text").textContent;
  });

  await fake.check("a PDF of several pages: each page is marked in both views", async () => {
    const pages = [{ page: 1, markdown: "One", text: "one" }, { page: 2, markdown: "Two", text: "two" }];
    const p = await running(page, { read: () => [200, { text: "One\n\nTwo", pages }] });
    p.choose(png("report.pdf", 90000, "application/pdf"));
    await fake.settle();
    if (p.el("output").textContent !== "<!-- Page 1 -->\nOne\n\n<!-- Page 2 -->\nTwo") return "markdown: " + JSON.stringify(p.el("output").textContent);
    p.view("text");
    if (p.el("output").textContent !== "--- Page 1 ---\none\n\n--- Page 2 ---\ntwo") return "text: " + JSON.stringify(p.el("output").textContent);
    if (!p.el("stats").textContent.startsWith("2 pages")) return "stats: " + p.el("stats").textContent;
  });

  await fake.check("Copy and Save take the view on screen", async () => {
    const p = await running(page);
    p.choose(png("invoice.png"));
    await fake.settle();
    p.view("text");
    p.el("copy").click();
    await fake.settle();
    if (p.copied[0] !== "INVOICE 7\nTotal: 42") return "copied: " + JSON.stringify(p.copied);
    p.el("save").click();
    if (!p.saved.length || p.saved[0].parts[0] !== "INVOICE 7\nTotal: 42" || !p.saved[0].type.startsWith("text/plain")) return "saved: " + JSON.stringify(p.saved);
    if (!p.doc.created.includes("A")) return "no download link was made";
  });

  await fake.check("files the page would refuse are not sent, and the reason is said", async () => {
    const p = await running(page);
    const cases = [
      [png("big.pdf", 33 * 1024 * 1024, "application/pdf"), "limit is 32 MB"],
      [png("notes.docx", 1000, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"), "PDF, PNG, JPEG or TIFF"],
      [png("empty.png", 0), "empty"],
    ];
    for (const [file, words] of cases) {
      p.choose(file);
      await fake.settle();
      const s = p.el("file-status");
      if (!has(s.textContent, words) || !has(s.className, "error")) return file.name + ": " + s.textContent;
    }
    if (p.posts("/api/ocr/read").length) return "requests were sent: " + p.posts("/api/ocr/read").length;
  });

  await fake.check("a picture named without an extension is accepted by its type", async () => {
    const p = await running(page);
    p.choose(png("camera-upload", 5000, "image/jpeg"));
    await fake.settle();
    if (p.posts("/api/ocr/read").length !== 1) return "requests: " + p.posts("/api/ocr/read").length;
  });

  await fake.check("each refusal from the setup page or the engine is shown in its own words, without Copy, Save or the views", async () => {
    const cases = [
      [409, "The OCR engine is not running. Press Start first."],
      [413, "The file is larger than 32 MB."],
      [415, "Send a PDF, PNG, JPEG or TIFF file."],
      [400, "The PDF could not be opened: it is damaged."],
      [500, "The engine failed on page 2: out of memory."],
      [502, "The OCR engine did not answer: connection refused"],
    ];
    for (const [status, error] of cases) {
      const p = await running(page, { read: () => [status, { error }] });
      p.choose(png("fake.png"));
      await fake.settle();
      const out = p.el("output");
      if (out.textContent !== "Could not read fake.png: " + error) return status + ": " + out.textContent;
      if (!has(out.className, "error")) return status + " class: " + out.className;
      if (!p.el("copy").hidden || !p.el("save").hidden || !p.el("views").hidden) return status + ": Copy, Save or the views are still shown";
      if (p.el("choose-text").textContent !== "Choose file") return status + ": button stuck on " + p.el("choose-text").textContent;
      if ([409, 502].includes(status) && p.gets() < 2) return status + ": the engine panel was not refreshed";
    }
  });

  await fake.check("a refusal that is not JSON gives its HTTP status", async () => {
    const p = await running(page, { read: () => [502, "<html>"] });
    p.choose(png());
    await fake.settle();
    if (!has(p.el("output").textContent, "HTTP 502")) return "output: " + p.el("output").textContent;
  });

  await fake.check("the setup page gone while reading: said in words, the button is back", async () => {
    const p = await running(page, { read: () => new Error("down") });
    p.choose(png());
    await fake.settle();
    if (!has(p.el("output").textContent, NOT_ANSWERING)) return "output: " + p.el("output").textContent;
    if (p.el("choose-text").textContent !== "Choose file") return "button stuck on: " + p.el("choose-text").textContent;
  });

  await fake.check("Stop waiting gives the button back and says the engine still finishes", async () => {
    const p = await running(page, { read: () => "hang" });
    p.choose(png());
    await fake.settle();
    if (p.el("choose-text").textContent !== "Stop") return "while reading: " + p.el("choose-text").textContent;
    if (p.el("choose").disabled) return "the Stop waiting button is disabled";
    if (!p.el("file-status").textContent.startsWith("Reading scan.png")) return "status: " + p.el("file-status").textContent;
    p.choose(png("second.png"));
    await fake.settle();
    if (p.posts("/api/ocr/read").length !== 1) return "a second file was sent while the first was read";
    p.el("choose").click();
    await fake.settle();
    if (p.el("choose-text").textContent !== "Choose file") return "after Stop: " + p.el("choose-text").textContent;
    if (!has(p.el("output").textContent, "Stopped waiting")) return "output: " + p.el("output").textContent;
  });

  await fake.check("a file with no text says so", async () => {
    const p = await running(page, { read: () => [200, { text: "", pages: [{ page: 1, markdown: "", text: "" }] }] });
    p.choose(png());
    await fake.settle();
    if (!has(p.el("output").textContent, "No text was found")) return "output: " + p.el("output").textContent;
  });

  await fake.check("dropping two files reads the first and says so", async () => {
    const p = await running(page);
    p.drop([png("a.png"), png("b.png")]);
    const status = p.el("file-status").textContent;   // while the first is read
    await fake.settle();
    if (p.posts("/api/ocr/read").length !== 1) return "requests: " + p.posts("/api/ocr/read").length;
    if (!has(status, "Only the first of 2 files")) return "status while reading: " + status;
  });

  await fake.check("a file dropped while the model is not running is not sent, and the reason is said", async () => {
    const p = load(page);
    await fake.settle();
    p.drop([png()]);
    p.choose(png());
    await fake.settle();
    if (p.posts("/api/ocr/read").length) return "a file was sent to a model that is not running";
    const s = p.el("file-status");
    if (!has(s.textContent, "not sent") || !has(s.textContent, "Start the OCR model") || !has(s.className, "error")) return "status: " + s.textContent;
  });

  await fake.check("the read button follows the engine: enabled when it runs, disabled again when it stops", async () => {
    const p = await running(page);
    if (p.el("choose").disabled) return "disabled while running";
    p.srv.status = { ...p.srv.status, state: "stopped" };
    await p.timers.tick();
    if (!p.el("choose").disabled) return "still enabled after the engine stopped";
    if (p.el("drop-why").textContent !== "Start the OCR model to read a file.") return "why: " + p.el("drop-why").textContent;
  });

  await fake.check("no runaway timers: one poll pending at most, none once the state is steady", async () => {
    const p = load(page);
    await fake.settle();
    p.el("start").click();
    await fake.settle();
    for (let i = 0; i < 5; i++) {
      if (p.timers.list.length !== 1) return "round " + i + ": timers " + p.timers.list.length;
      await p.timers.tick();
    }
    const before = p.gets();
    p.srv.status = { ...p.srv.status, state: "running" };
    await p.timers.tick();
    for (let i = 0; i < 3; i++) {
      if (p.timers.list.length !== 1) return "running, round " + i + ": timers " + p.timers.list.length;
      await p.timers.tick();
    }
    if (p.gets() <= before) return "the running engine is not watched";
    p.srv.status = { ...p.srv.status, state: "stopped" };
    await p.timers.tick();
    if (p.timers.list.length) return "timers pending for a stopped engine: " + JSON.stringify(timerDelays(p));
  });

  fake.finish();
})();
