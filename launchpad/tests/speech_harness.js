// Runs the real <script> of ui/speech/index.html (the Speech lab, an app page of the setup server) against the fake DOM,
// the fake microphone (fake_media.js), fake timers and a fake setup server: GET /api/state, GET /api/whisper,
// GET /api/transcribe, POST /api/whisper/start|stop, POST /api/transcribe/start|stop and the lab's own POST
// /api/speech/start, /api/speech/feed?session=ID (raw PCM16, 16 kHz, mono) and /api/speech/finish?session=ID.
// Prints one JSON line per scenario: {"name", "ok", "detail"}. Every state of each engine's card, every refusal of the
// microphone and every step of a recording has a scenario.
// Driven by tests/test_ui_server.py (TestPageScript.test_speech_page_scenarios). Usage: node tests/speech_harness.js ui/speech/index.html
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));
const media = require(path.join(__dirname, "fake_media.js"));

const NOT_ANSWERING = "The setup page is not answering. Is the launchpad still running?";
const LICENCE = { name: "OpenMDW-1.1", url: "https://example.org/openmdw", summary: "Open model licence: read it before you use the model." };
const WHISPER = {
  found: "/project/bin/whisper/whisper-server", looked: [], offer: { how: "download", kind: "cpu", into: "/project/bin/whisper" },
  install: { state: "idle" },
  server: { found: "/project/bin/whisper/whisper-server", looked: [], state: "idle", model: "", port: null, pid: null, error: "", log: [] },
  models: [
    { name: "ggml-tiny.en.bin", label: "tiny, English only", size: 77700000, licence: "MIT", repo: "ggerganov/whisper.cpp", local: true },
    { name: "ggml-base.bin", label: "base, many languages", size: 147000000, licence: "MIT", repo: "ggerganov/whisper.cpp", local: false },
    { name: "ggml-small.bin", label: "small, many languages", size: 488000000, licence: "MIT", repo: "ggerganov/whisper.cpp", local: true },
  ],
  refused: [], looked_for_models: [], download: { state: "idle" },
};
const TRANSCRIBE = {
  engine: "transcribe", title: "transcribe.cpp (Nemotron streaming)", licence: LICENCE, set_up: true,
  setup_steps: ["python launchpad/engines/transcribe/setup.py --install"], model_installed: true,
  pull_command: "python launchpad/engines/transcribe/server.py --pull", state: "idle", port: null, log: [],
};
const BOTH = ["whisper.cpp", "transcribe.cpp"];
const PART_BYTES = 16000;

function answer(status, body) {
  return { ok: status < 400, status, json: async () => { if (typeof body === "string") throw new SyntaxError("not json"); return JSON.parse(JSON.stringify(body)); } };
}
const clone = (o) => JSON.parse(JSON.stringify(o));

// cfg.whisper / cfg.transcribe: fields laid over the defaults (whisper's go over its `server`). cfg.media: makeMedia options.
// cfg.contextClass: "no-worklet" (an AudioContext with no audioWorklet). cfg.feed(n, srv, session): [status, body] to answer part n.
// cfg.hold: feed answers wait for srv.release(). srv.whisper / srv.transcribe are what GET answers now.
function load(htmlPath, cfg = {}) {
  const html = fs.readFileSync(htmlPath, "utf8");
  const doc = fake.makeDocument(html);
  const clocks = fake.splitTimers(), timers = clocks.page;
  const w = clone(WHISPER);
  Object.assign(w.server, cfg.whisperServer || {});
  Object.assign(w, cfg.whisper || {});
  const srv = {
    whisper: w, transcribe: { ...clone(TRANSCRIBE), ...(cfg.transcribe || {}) }, calls: [], feeds: [], inflight: 0, maxInflight: 0,
    waiters: [], released: !cfg.hold, finishes: [], starts: [], sessionEngines: [],
  };
  srv.release = () => { srv.released = true; for (const r of srv.waiters.splice(0)) r(); };
  const copied = [];
  const m = media.makeMedia(cfg.media || {});
  const asked = [];                                    // what each AudioContext was asked for
  {
    const Base = m.AudioContext;
    m.ctx.AudioContext = class extends Base {
      constructor(o) { super(o); asked.push(o && o.sampleRate); if (cfg.contextClass === "no-worklet") this.audioWorklet = undefined; }
    };
  }
  srv.asked = asked;
  if (cfg.noWorkletNode) m.ctx.AudioWorkletNode = undefined;

  const report = (n, final) => {
    const engines = {};
    for (const name of srv.sessionEngines) {
      engines[name] = { text: n ? `${name} heard ${n} parts` : "", first_word_ms: n ? 480 : null, audio_ms: n * 500, work_ms: n * 200, rtf: 0.4, state: "ok", error: "" };
    }
    return { session: "sess-1", audio_ms: n * 500, final: !!final, engines };
  };
  srv.report = report;
  const fetch = async (url, opts = {}) => {
    if (url === "/api/guard") return answer(200, { chat: { state: "idle" }, guard: { counts: {}, network: {} } });
    const bodyBytes = opts.body && typeof opts.body !== "string" ? new Uint8Array(opts.body.buffer, opts.body.byteOffset, opts.body.byteLength).slice() : null;
    const call = { url, method: opts.method || "GET", headers: opts.headers || {}, body: opts.body, bytes: bodyBytes };
    srv.calls.push(call);
    const route = url.split("?")[0];
    const token = call.headers["X-LP-Token"];
    if (route === "/api/state") {
      if (cfg.stateFails) throw new TypeError("Failed to fetch");
      return answer(200, { token: "tok-7" });
    }
    if (route === "/api/whisper" && call.method === "GET") {
      if (cfg.getFails) throw new TypeError("Failed to fetch");
      return answer(200, srv.whisper);
    }
    if (route === "/api/transcribe" && call.method === "GET") {
      if (cfg.getFails) throw new TypeError("Failed to fetch");
      return answer(200, srv.transcribe);
    }
    if (route === "/api/whisper/start") {
      const out = cfg.whisperStart ? cfg.whisperStart(opts, srv) : (srv.whisper.server.state = "starting", srv.whisper.server.model = JSON.parse(opts.body).model, [202, srv.whisper.server]);
      return answer(out[0], out[1]);
    }
    if (route === "/api/whisper/stop") { srv.whisper.server.state = "stopping"; return answer(200, srv.whisper.server); }
    if (route === "/api/transcribe/start") {
      const out = cfg.transcribeStart ? cfg.transcribeStart(opts, srv) : (srv.transcribe.state = "starting", [202, srv.transcribe]);
      return answer(out[0], out[1]);
    }
    if (route === "/api/transcribe/stop") { srv.transcribe.state = "stopping"; return answer(200, srv.transcribe); }
    if (route === "/api/speech/start") {
      srv.starts.push({ token, body: JSON.parse(opts.body) });
      if (cfg.speechStart) return answer(...cfg.speechStart(opts, srv));
      srv.sessionEngines = JSON.parse(opts.body).engines;
      return answer(200, report(0, false));
    }
    if (route === "/api/speech/feed") {
      const n = srv.feeds.length + 1;
      if (cfg.feedThrows) throw new TypeError("Failed to fetch");
      srv.feeds.push({ token, url, bytes: bodyBytes, contentType: call.headers["Content-Type"] });
      srv.inflight++; srv.maxInflight = Math.max(srv.maxInflight, srv.inflight);
      try {
        if (!srv.released) await new Promise((r) => srv.waiters.push(r));
        const out = cfg.feed ? cfg.feed(n, srv, url) : [200, report(n, false)];
        return answer(out[0], out[1]);
      } finally { srv.inflight--; }
    }
    if (route === "/api/speech/finish") {
      srv.finishes.push({ token, url });
      const out = cfg.finish ? cfg.finish(srv) : [200, report(srv.feeds.length, true)];
      return answer(out[0], out[1]);
    }
    throw new Error("unexpected fetch " + url);
  };
  const URLfake = { createObjectURL: () => "blob:fake-module", revokeObjectURL() {} };
  const ctx = {
    document: doc,
    window: { addEventListener() {}, URL: URLfake },
    URL: URLfake,
    Blob: class { constructor(parts, opts) { this.parts = parts; this.type = opts && opts.type; } },
    navigator: { ...m.ctx.navigator, clipboard: { writeText: async (t) => { copied.push(t); } }, platform: "Linux" },
    AudioContext: m.ctx.AudioContext,
    AudioWorkletNode: m.ctx.AudioWorkletNode,
    isSecureContext: m.ctx.isSecureContext,
    localStorage: { getItem() { return null; }, setItem() {} },
    Uint8Array, Int16Array, Float32Array, DataView, Math, JSON, Promise, Error, TypeError,
    setTimeout: clocks.setTimeout,
    clearTimeout: clocks.clearTimeout,
    fetch,
    console,
  };
  fake.runScript(html, ctx, htmlPath);
  const el = (id) => doc.getElementById(id);
  const posts = (url) => srv.calls.filter((c) => c.url.split("?")[0] === url && c.method === "POST");
  const gets = (url) => srv.calls.filter((c) => c.url === url && c.method === "GET").length;
  return { el, srv, timers, copied, doc, posts, gets, m, mic: m.mic, everything: () => doc.body.text() };
}

const has = (text, words) => String(text).includes(words);
const RUN_W = { whisperServer: { state: "running", model: "/models/ggml-tiny.en.bin", port: 8801, pid: 11 } };
const RUN_T = { transcribe: { state: "running", port: 8802 } };
// Both engines running, the page loaded and polled.
async function ready(page, cfg = {}) {
  const p = load(page, { ...RUN_W, ...RUN_T, ...cfg });
  await fake.settle();
  return p;
}
async function record(p) { p.el("record").click(); await fake.settle(); }
// Pushes `seconds` of audio in half-second steps, letting the page's requests finish after each.
async function speak(p, seconds) {
  for (let t = 0; t < seconds - 1e-9; t += 0.5) { p.mic.push(Math.min(0.5, seconds - t)); await fake.settle(); }
}
async function stopRecording(p) { p.el("stop-record").click(); await fake.settle(); }
const sizes = (p) => p.srv.feeds.map((f) => f.bytes.length);
const sessionOf = (url) => new URLSearchParams(url.split("?")[1]).get("session");

process.on("unhandledRejection", (e) => fake.results.push({ name: "the page threw outside a scenario", ok: false, detail: String((e && e.stack) || e).split("\n").slice(0, 3).join(" | ") }));

(async () => {
  const page = process.argv[2];

  await fake.check("opening the page asks for the token and for each engine's state, and says what the lab is", async () => {
    const p = load(page);
    await fake.settle();
    if (!p.srv.calls.find((c) => c.url === "/api/state")) return "/api/state was not asked for";
    if (p.gets("/api/whisper") !== 1 || p.gets("/api/transcribe") !== 1) return "status calls: " + p.gets("/api/whisper") + ", " + p.gets("/api/transcribe");
    const text = p.everything();
    const line = "A lab: the same microphone audio goes to each speech engine on this computer. Compare their text and speed. Nothing leaves this computer.";
    if (!has(text, line)) return "the one-line description is missing";
    if (!has(p.el("w-state").textContent, "Not running") || !has(p.el("t-state").textContent, "Not running")) return "states: " + p.el("w-state").textContent + " / " + p.el("t-state").textContent;
  });

  await fake.check("whisper.cpp not installed: no Start, a link to the setup page's tools, and the words", async () => {
    const p = load(page, { whisper: { found: "", server: { ...WHISPER.server, found: "" } } });
    await fake.settle();
    if (!p.el("w-start").hidden) return "Start whisper.cpp is shown with no whisper-server";
    if (!p.el("w-stop").hidden) return "Stop is shown";
    if (!has(p.el("w-state").textContent, "Not installed")) return "state: " + p.el("w-state").textContent;
    const box = p.el("w-missing");
    if (box.hidden || !has(box.text(), "whisper.cpp is not installed")) return "words: " + box.text();
    const link = box.all().find((e) => e.tagName === "A");
    if (!link || link.getAttribute("href") !== "/#labs" || !has(link.textContent, "Install it on the setup page")) return "link: " + (link && link.getAttribute("href"));
    if (!p.el("w-select").hidden) return "the model choice is shown";
  });

  await fake.check("whisper.cpp installed but no model downloaded: no Start, says to download one on the setup page", async () => {
    const models = clone(WHISPER.models).map((m) => ({ ...m, local: false }));
    const p = load(page, { whisper: { models } });
    await fake.settle();
    if (!p.el("w-start").hidden) return "Start whisper.cpp is shown with no model";
    const box = p.el("w-missing");
    if (box.hidden || !has(box.text(), "No whisper model is downloaded")) return "words: " + box.text();
    if (!box.all().find((e) => e.tagName === "A" && e.getAttribute("href") === "/#labs")) return "no link to the tools";
  });

  await fake.check("whisper.cpp ready: the choice lists only downloaded models; Start posts that name with the token", async () => {
    const p = load(page);
    await fake.settle();
    const sel = p.el("w-select");
    const names = sel.all().filter((e) => e.tagName === "OPTION").map((e) => e.value);
    if (JSON.stringify(names) !== JSON.stringify(["ggml-tiny.en.bin", "ggml-small.bin"])) return "options: " + JSON.stringify(names);
    if (p.el("w-start").hidden || !has(p.el("w-start").textContent, "Start whisper.cpp")) return "Start whisper.cpp is not shown";
    sel.value = "ggml-small.bin";
    (sel.handlers.change || []).forEach((f) => f({ target: sel }));
    p.el("w-start").click();
    await fake.settle();
    const post = p.posts("/api/whisper/start")[0];
    if (!post) return "no POST /api/whisper/start";
    if (post.headers["X-LP-Token"] !== "tok-7") return "token: " + post.headers["X-LP-Token"];
    if (JSON.parse(post.body).model !== "ggml-small.bin") return "body: " + post.body;
    if (!has(p.el("w-state").textContent, "Starting")) return "state after Start: " + p.el("w-state").textContent;
  });

  await fake.check("whisper.cpp running: Stop whisper.cpp shown, Start hidden, Stop posts with the token", async () => {
    const p = load(page, RUN_W);
    await fake.settle();
    if (!p.el("w-start").hidden) return "Start is shown while running";
    if (p.el("w-stop").hidden || !has(p.el("w-stop").textContent, "Stop whisper.cpp")) return "no Stop whisper.cpp";
    if (!has(p.el("w-state").textContent, "Running")) return "state: " + p.el("w-state").textContent;
    p.el("w-stop").click();
    await fake.settle();
    const post = p.posts("/api/whisper/stop")[0];
    if (!post || post.headers["X-LP-Token"] !== "tok-7") return "no Stop post with the token";
  });

  await fake.check("whisper.cpp running on a port: the page says, in words with an icon, that web pages can reach it", async () => {
    const said = "whisper-server listens on 127.0.0.1:8801, because whisper.cpp's server cannot use a private socket on Windows. It has no password, so any web page open in your browser can reach it.";
    const p = load(page, { whisperServer: { ...RUN_W.whisperServer, open_to_pages: said } });
    await fake.settle();
    const box = p.el("w-open");
    if (box.hidden || !has(box.text(), said)) return "the warning is not shown: " + (box.hidden ? "hidden" : box.text());
    if (!box.querySelector("svg")) return "the warning has no icon";
    const quiet = load(page, { whisperServer: { ...RUN_W.whisperServer, socket: "/tmp/lp-whisper-x/whisper.sock", open_to_pages: "" } });
    await fake.settle();
    if (!quiet.el("w-open").hidden) return "a warning is shown on a private socket";
  });

  await fake.check("whisper.cpp failed: the reason is in words with an icon, and Start is offered again", async () => {
    const p = load(page, { whisperServer: { state: "failed", error: "whisper-server stopped at once: out of memory." } });
    await fake.settle();
    const box = p.el("w-error");
    if (box.hidden || !has(box.text(), "out of memory")) return "error: " + box.text();
    if (!box.all().some((e) => e.tagName.toLowerCase() === "svg")) return "no icon in the failure";
    if (!has(p.el("w-state").textContent, "Failed") || !p.el("w-state").all().some((e) => e.tagName.toLowerCase() === "svg")) return "state: " + p.el("w-state").textContent;
    if (p.el("w-start").hidden) return "no Start after a failure";
  });

  await fake.check("transcribe.cpp not set up: no Start, the steps are copyable commands, the README is named", async () => {
    const p = load(page, { transcribe: { set_up: false, model_installed: null } });
    await fake.settle();
    if (!p.el("t-start").hidden) return "Start transcribe.cpp is shown for an engine that is not set up";
    if (!has(p.el("t-state").textContent, "Not set up")) return "state: " + p.el("t-state").textContent;
    const box = p.el("t-setup");
    if (box.hidden || !has(box.text(), "not set up")) return "words: " + box.text();
    if (!has(box.text(), "launchpad/engines/transcribe/README.md")) return "the README is not named: " + box.text();
    const codes = box.all().filter((e) => e.tagName === "CODE").map((e) => e.textContent);
    if (JSON.stringify(codes) !== JSON.stringify(TRANSCRIBE.setup_steps)) return "commands: " + JSON.stringify(codes);
    const copy = box.all().filter((e) => e.hasClass("copy-btn"));
    if (copy.length !== 1) return "copy buttons: " + copy.length;
    copy[0].click();
    await fake.settle();
    if (p.copied[0] !== TRANSCRIBE.setup_steps[0]) return "copied: " + JSON.stringify(p.copied);
    if (p.timers.list.length > 1) return "a poll timer runs for an engine that is not set up: " + JSON.stringify(p.timers.list.map((t) => t.ms));
  });

  await fake.check("transcribe.cpp model missing: the licence (name, summary, link) and the pull command come before any download; no Start", async () => {
    const p = load(page, { transcribe: { model_installed: false } });
    await fake.settle();
    if (!p.el("t-start").hidden) return "Start transcribe.cpp is shown without its model";
    const box = p.el("t-model");
    if (box.hidden) return "the model message is hidden";
    const text = box.text();
    if (!has(text, LICENCE.name) || !has(text, LICENCE.summary)) return "licence words: " + text;
    const link = box.all().find((e) => e.tagName === "A");
    if (!link || link.getAttribute("href") !== LICENCE.url) return "licence link missing";
    const codes = box.all().filter((e) => e.tagName === "CODE").map((e) => e.textContent);
    if (JSON.stringify(codes) !== JSON.stringify([TRANSCRIBE.pull_command])) return "pull command: " + JSON.stringify(codes);
    if (text.indexOf(LICENCE.name) > text.indexOf("server.py --pull")) return "the licence must come before the command";
  });

  await fake.check("transcribe.cpp ready: Start transcribe.cpp posts with the token; running shows Stop transcribe.cpp", async () => {
    const p = load(page);
    await fake.settle();
    if (p.el("t-start").hidden || !has(p.el("t-start").textContent, "Start transcribe.cpp")) return "no Start transcribe.cpp";
    p.el("t-start").click();
    await fake.settle();
    const post = p.posts("/api/transcribe/start")[0];
    if (!post || post.headers["X-LP-Token"] !== "tok-7") return "no Start post with the token";
    p.srv.transcribe.state = "running";
    await p.timers.tick();
    if (!p.el("t-start").hidden || p.el("t-stop").hidden || !has(p.el("t-stop").textContent, "Stop transcribe.cpp")) return "no Stop transcribe.cpp while running";
    p.el("t-stop").click();
    await fake.settle();
    if (!p.posts("/api/transcribe/stop")[0]) return "Stop did not post";
  });

  await fake.check("transcribe.cpp failed: the engine's reason is shown in words with an icon", async () => {
    const p = load(page, { transcribe: { state: "failed", error: "The engine stopped: no memory." } });
    await fake.settle();
    const box = p.el("t-error");
    if (box.hidden || !has(box.text(), "no memory") || !box.all().some((e) => e.tagName.toLowerCase() === "svg")) return "error: " + box.text();
  });

  await fake.check("a refused Start shows the server's words and nothing else changes", async () => {
    const p = load(page, { whisperStart: () => [409, { error: "whisper.cpp is being installed. Start whisper-server when the install has finished." }] });
    await fake.settle();
    p.el("w-start").click();
    await fake.settle();
    if (!has(p.el("w-msg").text(), "being installed")) return "message: " + p.el("w-msg").text();
    if (p.el("w-stop").hidden === false) return "Stop shown for a refused start";
  });

  await fake.check("no engine running: Record is off and says why; nothing is posted", async () => {
    const p = load(page);
    await fake.settle();
    if (!p.el("record").disabled) return "Record is enabled with no engine running";
    if (!has(p.el("rec-why").textContent, "Start at least one engine")) return "why: " + p.el("rec-why").textContent;
    if (!p.el("stop-record").hidden) return "Stop recording is shown";
  });

  await fake.check("Record with both engines: start names both with the token; parts of 16000 bytes, in order, one at a time", async () => {
    const p = await ready(page);
    if (p.el("record").disabled) return "Record is disabled with both engines running";
    await record(p);
    const c = p.m.mic.stats().constraints[0];
    if (JSON.stringify(c) !== JSON.stringify({ audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false } })) return "constraints: " + JSON.stringify(c);
    if (p.srv.starts.length !== 1 || JSON.stringify(p.srv.starts[0].body) !== JSON.stringify({ engines: BOTH })) return "start: " + JSON.stringify(p.srv.starts);
    if (p.srv.starts[0].token !== "tok-7") return "start token: " + p.srv.starts[0].token;
    await speak(p, 3);
    const got = sizes(p);
    if (got.length !== 6 || got.some((n) => n !== PART_BYTES)) return "part sizes: " + JSON.stringify(got);
    if (p.srv.feeds.some((f) => f.token !== "tok-7")) return "a part went without the token";
    if (p.srv.feeds.some((f) => sessionOf(f.url) !== "sess-1")) return "session in the url: " + p.srv.feeds[0].url;
    if (p.srv.maxInflight !== 1) return "requests at once: " + p.srv.maxInflight;
    const info = media.pcm16Info(p.srv.feeds[0].bytes);
    if (info.samples !== 8000 || info.seconds !== 0.5) return "pcm: " + JSON.stringify(info);
    if (info.peak < 0.2 || info.peak > 0.35 || info.rms < 0.15) return "the level is wrong: " + JSON.stringify(info);
    if (p.m.mic.stats().contexts !== 1 || p.m.mic.stats().modulesAdded.length !== 1) return "the worklet was not used: " + JSON.stringify(p.m.mic.stats().modulesAdded);
  });

  await fake.check("the AudioContext is asked for 16000 Hz, and a context that keeps 48000 Hz is downsampled to it", async () => {
    const p = await ready(page, { media: { sampleRate: 48000 } });
    await record(p);
    if (JSON.stringify(p.srv.asked) !== "[16000]") return "asked for: " + JSON.stringify(p.srv.asked);
    await speak(p, 1);
    if (sizes(p).length !== 2) return "parts after 1 s at 48000 Hz: " + sizes(p).length;
  });

  await fake.check("device rate 44100: parts are still 16000 bytes (0.5 s), about 3 s in all after Stop", async () => {
    const p = await ready(page, { media: { sampleRate: 44100 } });
    await record(p);
    await speak(p, 3);
    const first = sizes(p);
    if (first.length !== 5 || first.some((n) => n !== PART_BYTES)) return "parts: " + JSON.stringify(first);
    await stopRecording(p);
    const total = sizes(p).reduce((a, b) => a + b, 0);
    if (total < 95000 || total > 97000) return "total bytes for 3 s: " + total;
    if (sizes(p).slice(0, -1).some((n) => n !== PART_BYTES)) return "a middle part is not 16000 bytes: " + JSON.stringify(sizes(p));
  });

  await fake.check("a context that already runs at 16000 Hz sends the samples as they are", async () => {
    const p = await ready(page, { media: { sampleRate: 48000, honourSampleRate: true } });
    await record(p);
    await speak(p, 1);
    const info = media.pcm16Info(p.srv.feeds[0].bytes);
    if (sizes(p).length < 1 || sizes(p).some((n) => n !== PART_BYTES)) return "parts: " + JSON.stringify(sizes(p));
    if (info.peak < 0.28 || info.peak > 0.31) return "peak of a straight copy: " + info.peak;
  });

  await fake.check("a browser with no audioWorklet uses the script processor and sends the same parts", async () => {
    const p = await ready(page, { contextClass: "no-worklet" });
    await record(p);
    if (p.m.mic.stats().modulesAdded.length) return "addModule was called with no audioWorklet";
    await speak(p, 2);
    if (sizes(p).length < 3 || sizes(p).some((n) => n !== PART_BYTES)) return "parts: " + JSON.stringify(sizes(p));
  });

  await fake.check("addModule failing falls back to the script processor, with no message to the user", async () => {
    const p = await ready(page, { media: { workletFails: true } });
    await record(p);
    if (p.m.mic.stats().modulesAdded.length !== 1) return "addModule was not tried";
    await speak(p, 2);
    if (sizes(p).length < 3 || sizes(p).some((n) => n !== PART_BYTES)) return "parts: " + JSON.stringify(sizes(p));
    if (!p.el("rec-msg").hidden) return "message: " + p.el("rec-msg").text();
    if (p.el("stop-record").hidden) return "recording did not start";
  });

  await fake.check("no microphone permission API (an address that is not secure): the words, and nothing is posted", async () => {
    const p = await ready(page, { media: { permission: "insecure" } });
    await record(p);
    const box = p.el("rec-msg");
    if (box.hidden || !has(box.text(), "secure")) return "message: " + box.text();
    if (p.posts("/api/speech/start").length || p.srv.feeds.length) return "something was posted";
    if (p.m.mic.stats().constraints.length) return "getUserMedia was called";
    if (p.el("record").hidden || !p.el("stop-record").hidden) return "the buttons did not return to Record";
  });

  await fake.check("microphone permission denied: its own words, nothing posted, the page ready to try again", async () => {
    const p = await ready(page, { media: { permission: "denied" } });
    await record(p);
    const box = p.el("rec-msg");
    if (box.hidden || !has(box.text(), "did not allow the microphone")) return "message: " + box.text();
    if (p.posts("/api/speech/start").length) return "a recording was started";
    if (p.el("record").disabled) return "Record stays disabled";
  });

  await fake.check("no microphone on the computer: its own words, nothing posted", async () => {
    const p = await ready(page, { media: { permission: "no-device" } });
    await record(p);
    const box = p.el("rec-msg");
    if (box.hidden || !has(box.text(), "No microphone was found")) return "message: " + box.text();
    if (p.posts("/api/speech/start").length) return "a recording was started";
  });

  await fake.check("the three microphone messages differ from each other", async () => {
    const out = [];
    for (const permission of ["insecure", "denied", "no-device"]) {
      const p = await ready(page, { media: { permission } });
      await record(p);
      out.push(p.el("rec-msg").text());
    }
    return new Set(out).size === 3 ? "" : JSON.stringify(out);
  });

  await fake.check("results: each engine's text (markup shown as text), first word, speed and the one-line lesson", async () => {
    const evil = "<b>hello</b> & <script>alert(1)</script> \"quoted\"";
    const p = await ready(page, {
      feed: (n, srv) => [200, { session: "sess-1", audio_ms: n * 500, final: false, engines: {
        "whisper.cpp": { text: evil, first_word_ms: 1234, audio_ms: 500, work_ms: 700, rtf: 1.4, state: "ok", error: "" },
        "transcribe.cpp": { text: "second engine text", first_word_ms: 310, audio_ms: 500, work_ms: 100, rtf: 0.2, state: "ok", error: "" } } }],
    });
    await record(p);
    await speak(p, 1);
    if (p.el("results").hidden) return "the results are hidden";
    if (p.el("r-w-text").textContent !== evil) return "whisper text: " + p.el("r-w-text").textContent;
    if (p.doc.created.includes("B") || p.doc.created.includes("SCRIPT")) return "markup became elements: " + p.doc.created.join(",");
    if (p.el("r-t-text").textContent !== "second engine text") return "transcribe text: " + p.el("r-t-text").textContent;
    if (p.el("r-w-first").textContent !== "First word after 1234 ms") return "first: " + p.el("r-w-first").textContent;
    if (p.el("r-t-first").textContent !== "First word after 310 ms") return "first: " + p.el("r-t-first").textContent;
    if (p.el("r-w-speed").textContent !== "Speed: RTF 1.40 (below 1 is faster than real time)") return "speed: " + p.el("r-w-speed").textContent;
    if (p.el("r-t-speed").textContent !== "Speed: RTF 0.20 (below 1 is faster than real time)") return "speed: " + p.el("r-t-speed").textContent;
    const all = p.everything();
    if (!has(all, "whisper.cpp has no streaming: it re-reads the last 5 seconds every half second, so its text can change.")) return "the whisper line is missing";
    if (!has(all, "transcribe.cpp streams: it adds to its text as you speak.")) return "the transcribe line is missing";
  });

  await fake.check("no words yet: the first-word line says so, and nothing says null or undefined", async () => {
    const p = await ready(page, { feed: (n) => [200, { session: "sess-1", audio_ms: 500, final: false, engines: {
      "whisper.cpp": { text: "", first_word_ms: null, audio_ms: 500, work_ms: 0, rtf: 0, state: "ok", error: "" },
      "transcribe.cpp": { text: "", first_word_ms: null, audio_ms: 500, work_ms: 0, rtf: 0, state: "ok", error: "" } } }] });
    await record(p);
    await speak(p, 1);
    if (!has(p.el("r-w-first").textContent, "No word yet")) return "first: " + p.el("r-w-first").textContent;
    const all = p.everything();
    if (/\bnull\b|undefined|NaN/.test(all)) return "bad text on the page: " + (all.match(/.{20}(null|undefined|NaN).{20}/) || [""])[0];
  });

  await fake.check("an engine that is busy or failed is said in words with an icon; the other keeps its text", async () => {
    const p = await ready(page, { feed: () => [200, { session: "sess-1", audio_ms: 500, final: false, engines: {
      "whisper.cpp": { text: "old words", first_word_ms: 400, audio_ms: 500, work_ms: 900, rtf: 1.8, state: "busy", error: "" },
      "transcribe.cpp": { text: "kept text", first_word_ms: 300, audio_ms: 500, work_ms: 50, rtf: 0.1, state: "failed", error: "transcribe.cpp: the call failed (broken pipe)" } } }] });
    await record(p);
    await speak(p, 1);
    const w = p.el("r-w-state"), t = p.el("r-t-state");
    if (!has(w.textContent, "Busy") || !w.all().some((e) => e.tagName.toLowerCase() === "svg")) return "whisper state: " + w.textContent;
    if (!has(t.textContent, "Failed") || !t.all().some((e) => e.tagName.toLowerCase() === "svg")) return "transcribe state: " + t.textContent;
    if (!has(p.el("r-t-error").text(), "broken pipe") || p.el("r-t-error").hidden) return "failure words: " + p.el("r-t-error").text();
    if (!p.el("r-w-error").hidden) return "an error is shown for a busy engine";
    if (p.el("r-w-text").textContent !== "old words" || p.el("r-t-text").textContent !== "kept text") return "text was lost";
  });

  await fake.check("only the engines in the session get a result card", async () => {
    const p = load(page, RUN_W);
    await fake.settle();
    await record(p);
    await speak(p, 1);
    if (JSON.stringify(p.srv.starts[0].body.engines) !== JSON.stringify(["whisper.cpp"])) return "engines: " + JSON.stringify(p.srv.starts[0].body);
    if (p.el("r-w").hidden || !p.el("r-t").hidden) return "cards: whisper hidden=" + p.el("r-w").hidden + ", transcribe hidden=" + p.el("r-t").hidden;
  });

  await fake.check("Stop recording sends what is left, calls finish with the token, stops the tracks and closes the context", async () => {
    const p = await ready(page, { media: { sampleRate: 16000, honourSampleRate: true } });
    await record(p);
    await speak(p, 0.75);
    const before = sizes(p);       // 0.75 s = 12000 samples, but the microphone gives whole 128-sample frames: 11904 are heard
    await stopRecording(p);
    const after = sizes(p);
    if (JSON.stringify(before) !== JSON.stringify([PART_BYTES]) ) return "before Stop: " + JSON.stringify(before);
    if (JSON.stringify(after) !== JSON.stringify([PART_BYTES, 7808])) return "after Stop: " + JSON.stringify(after);
    if (p.srv.finishes.length !== 1 || p.srv.finishes[0].token !== "tok-7" || sessionOf(p.srv.finishes[0].url) !== "sess-1") return "finish: " + JSON.stringify(p.srv.finishes);
    const s = p.m.mic.stats();
    if (s.tracksStopped !== s.tracks || s.tracks !== 1) return "tracks stopped: " + s.tracksStopped + "/" + s.tracks;
    if (s.contextsClosed !== 1) return "contexts closed: " + s.contextsClosed;
    if (!p.el("stop-record").hidden || p.el("record").hidden) return "the buttons did not return to Record";
    if (!has(p.el("r-w-state").textContent, "Done")) return "final state: " + p.el("r-w-state").textContent;
    if (p.srv.feeds.length > 2) return "extra parts";
  });

  await fake.check("Stop recording with a part still in flight: the rest is sent after it, then finish, in order", async () => {
    const p = await ready(page, { hold: true, media: { sampleRate: 16000, honourSampleRate: true } });
    await record(p);
    p.mic.push(1);
    await fake.settle();
    p.el("stop-record").click();
    await fake.settle();
    if (p.srv.finishes.length) return "finish came before the parts were taken";
    p.srv.release();
    await fake.settle();
    if (sizes(p).join() !== [PART_BYTES, PART_BYTES].join()) return "parts: " + sizes(p).join();
    if (p.srv.finishes.length !== 1) return "finish calls: " + p.srv.finishes.length;
    if (p.srv.maxInflight !== 1) return "requests at once: " + p.srv.maxInflight;
  });

  await fake.check("the queue grows past 4 s: the page says the engines are behind, and no audio is dropped", async () => {
    const p = await ready(page, { hold: true, media: { sampleRate: 16000, honourSampleRate: true } });
    await record(p);
    p.mic.push(2);
    await fake.settle();
    if (!p.el("rec-warn").hidden) return "a warning at 2 s: " + p.el("rec-warn").text();
    p.mic.push(4);
    await fake.settle();
    const warn = p.el("rec-warn");
    if (warn.hidden || !has(warn.text(), "engines are behind")) return "no warning at 6 s waiting: " + warn.text();
    if (p.srv.feeds.length !== 1) return "requests while held: " + p.srv.feeds.length;
    p.srv.release();
    await fake.settle();
    p.el("stop-record").click();
    await fake.settle();
    const total = sizes(p).reduce((a, b) => a + b, 0);
    if (total !== 6 * 32000) return "bytes sent: " + total + " of " + 6 * 32000;
    if (!p.el("rec-warn").hidden) return "the warning stays after the queue was sent";
    if (p.srv.maxInflight !== 1) return "requests at once: " + p.srv.maxInflight;
  });

  await fake.check("Start of the lab refused (an engine stopped meanwhile): the words, the microphone released, nothing fed", async () => {
    const p = await ready(page, { speechStart: () => [409, { error: "transcribe.cpp is not running. Start it on this page first, then record." }] });
    await record(p);
    if (!has(p.el("rec-msg").text(), "transcribe.cpp is not running")) return "message: " + p.el("rec-msg").text();
    const s = p.m.mic.stats();
    if (s.tracksStopped !== s.tracks || s.contextsClosed !== s.contexts) return "the microphone is still open: " + JSON.stringify(s);
    if (p.el("record").hidden || !p.el("stop-record").hidden) return "the buttons did not return to Record";
    if (p.srv.feeds.length) return "audio was fed";
  });

  await fake.check("a part the setup server refuses ends the recording in words and releases the microphone", async () => {
    const p = await ready(page, { feed: () => [404, { error: "No recording is open with that id: it may have finished or been replaced. Start a new one." }] });
    await record(p);
    p.mic.push(1);
    await fake.settle();
    if (!has(p.el("rec-msg").text(), "No recording is open")) return "message: " + p.el("rec-msg").text();
    const s = p.m.mic.stats();
    if (s.tracksStopped !== s.tracks || s.contextsClosed !== s.contexts) return "the microphone is still open: " + JSON.stringify(s);
    if (p.srv.feeds.length !== 1) return "kept sending after a refusal: " + p.srv.feeds.length;
  });

  await fake.check("a part that cannot reach the setup page ends the recording in words and releases the microphone", async () => {
    const p = await ready(page, { feedThrows: true });
    await record(p);
    await speak(p, 1);
    if (!has(p.el("rec-msg").text(), NOT_ANSWERING)) return "message: " + p.el("rec-msg").text();
    const s = p.m.mic.stats();
    if (s.tracksStopped !== s.tracks || s.contextsClosed !== s.contexts) return "the microphone is still open: " + JSON.stringify(s);
  });

  await fake.check("Copy puts that engine's text on the clipboard; there is no Send to chat button", async () => {
    const p = await ready(page);
    await record(p);
    await speak(p, 1);
    p.el("r-w-copy").click();
    await fake.settle();
    p.el("r-t-copy").click();
    await fake.settle();
    if (JSON.stringify(p.copied) !== JSON.stringify(["whisper.cpp heard 2 parts", "transcribe.cpp heard 2 parts"])) return "copied: " + JSON.stringify(p.copied);
    const buttons = p.doc.querySelectorAll("button").map((b) => b.textContent);
    if (buttons.some((t) => /chat/i.test(t))) return "a chat button exists: " + buttons.join("|");
  });

  await fake.check("Copy is off while an engine has no text yet", async () => {
    const p = await ready(page);
    await record(p);
    if (!p.el("r-w-copy").disabled) return "Copy is enabled with no text";
  });

  await fake.check("while recording the engines cannot be stopped from under the recording", async () => {
    const p = await ready(page);
    await record(p);
    if (!p.el("w-stop").disabled || !p.el("t-stop").disabled) return "an engine's Stop is enabled during a recording";
    await stopRecording(p);
    if (p.el("w-stop").disabled || p.el("t-stop").disabled) return "Stop stays disabled after the recording";
  });

  await fake.check("Record cannot be pressed twice: one session, one microphone request", async () => {
    const p = await ready(page);
    p.el("record").click();
    p.el("record").click();
    await fake.settle();
    if (p.srv.starts.length !== 1 || p.m.mic.stats().constraints.length !== 1) return "starts " + p.srv.starts.length + ", getUserMedia " + p.m.mic.stats().constraints.length;
  });

  await fake.check("polling: nothing running means no timer; starting is fast, running is slow; it follows an engine that stops", async () => {
    const idle = load(page);
    await fake.settle();
    if (idle.timers.list.length) return "an idle page polls: " + JSON.stringify(idle.timers.list.map((t) => t.ms));
    const starting = load(page, { whisperServer: { state: "starting" } });
    await fake.settle();
    if (JSON.stringify(starting.timers.list.map((t) => t.ms)) !== "[1000]") return "starting: " + JSON.stringify(starting.timers.list.map((t) => t.ms));
    const running = await ready(page);
    if (JSON.stringify(running.timers.list.map((t) => t.ms)) !== "[5000]") return "running: " + JSON.stringify(running.timers.list.map((t) => t.ms));
    running.srv.whisper.server.state = "stopped";
    running.srv.transcribe.state = "stopped";
    await running.timers.tick();
    if (running.timers.list.length) return "it keeps polling when nothing runs: " + JSON.stringify(running.timers.list.map((t) => t.ms));
    if (!running.el("record").disabled) return "Record stays enabled after both engines stopped";
  });

  await fake.check("the setup page not answering: the cards say so in words, Start is never shown, and it retries", async () => {
    const p = load(page, { getFails: true });
    await fake.settle();
    if (!p.el("w-start").hidden || !p.el("t-start").hidden) return "a Start button without a known state";
    if (!has(p.everything(), NOT_ANSWERING)) return "no words: " + p.everything().slice(0, 200);
    if (!p.timers.list.length) return "no retry is planned";
    if (/\bnull\b|undefined/.test(p.everything())) return "null or undefined on the page";
  });

  await fake.check("Check again asks both engines again", async () => {
    const p = load(page, { transcribe: { set_up: false, model_installed: null } });
    await fake.settle();
    const before = p.gets("/api/whisper") + p.gets("/api/transcribe");
    if (p.el("recheck").hidden) return "no Check again while something is missing";
    p.el("recheck").click();
    await fake.settle();
    if (p.gets("/api/whisper") + p.gets("/api/transcribe") !== before + 2) return "calls: " + (p.gets("/api/whisper") + p.gets("/api/transcribe") - before);
  });

  fake.finish();
})();
