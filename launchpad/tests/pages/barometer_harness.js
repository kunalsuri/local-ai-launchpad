// Runs the real <script> of ui/barometer/index.html against a minimal fake DOM, fake fetch, fake timers and a fake
// location/history, and prints one JSON line per scenario: {"name", "ok", "detail"}.
// Driven by tests/test_ui_server.py (TestPageScript.test_barometer_page_scenarios). The snapshot comes from the real
// barometer.assemble() (tests/barometer_fixture.py).
// Usage: node tests/pages/barometer_harness.js ui/barometer/index.html view.json [parity.json]
// parity.json: [{variant, view, filter, keys}], the keys barometer.select (Python) gives for each case (F9).
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));
const { check, expect, settle } = fake;

// The page's script against the page's markup, with a fake location and history (the page's tabs use the hash).
function load(html, routes, hash = "") {
  const doc = fake.makeDocument(html);
  // The top-bar Guard pill polls /api/guard on its own clock (fake.splitTimers); `calls` and `timers` stay the page's.
  const clocks = fake.splitTimers(), timers = clocks.page;
  const pageFetch = fake.fakeFetch(routes), pillFetch = fake.fakeFetch(routes);
  const fetch = (url, opts) => (url.split("?")[0] === "/api/guard" ? pillFetch : pageFetch)(url, opts);
  fetch.calls = pageFetch.calls;
  const listeners = {};
  const history = { stack: [hash], index: 0 };
  const location = {
    href: "http://127.0.0.1:8765/barometer" + hash,
    get hash() { return history.stack[history.index]; },
    set hash(v) {
      v = v.startsWith("#") ? v : "#" + v;
      if (v === history.stack[history.index]) return;
      history.stack.splice(history.index + 1);
      history.stack.push(v);
      history.index++;
      (listeners.hashchange || []).forEach((fn) => fn());
    },
  };
  const move = (d) => { history.index += d; (listeners.hashchange || []).forEach((fn) => fn()); };
  const ctx = {
    document: doc, fetch, console, JSON,
    window: { addEventListener: (n, fn) => { (listeners[n] = listeners[n] || []).push(fn); } },
    location, setTimeout: clocks.setTimeout,
    localStorage: fake.signIn({ token: "tok-1" }).localStorage,   // kept from an earlier visit
  };
  fake.runScript(html, ctx, "barometer/index.html");
  const TABS = ["runs", "makers", "trending", "europe", "ollama", "changes"];
  return {
    created: doc.created, calls: fetch.calls, timers: timers.list, location, history, doc,
    el: (id) => doc.getElementById(id), text: (id) => doc.getElementById(id).textContent,
    back: () => move(-1), forward: () => move(1),
    items: (id) => doc.getElementById(id).all().filter((e) => e.tagName === "LI" && e.hasClass("item")),
    buttons: (id) => doc.getElementById(id).all().filter((e) => e.tagName === "BUTTON"),
    button: (id, label) => doc.getElementById(id).all().find((e) => e.tagName === "BUTTON" && e.textContent.includes(label)),
    tabs: () => TABS.map((t) => doc.getElementById("tab-" + t)),
    everything: () => ["hw", "last", "progress", "banner", "legend", ...TABS.map((t) => "panel-" + t)]
      .map((id) => doc.getElementById(id).textContent).join(" | "),
    // Run the timers that are pending now (a poll), then let the promises they started finish.
    tick: async () => { await timers.tick(); await clocks.pill.tick(); },
  };
}

const clone = (o) => JSON.parse(JSON.stringify(o));

const html = fs.readFileSync(process.argv[2], "utf8");
const BASE = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const PARITY = process.argv[4] ? JSON.parse(fs.readFileSync(process.argv[4], "utf8")) : [];
const STATE = { ram_gb: 32, gpu: "", vram_gb: 0 };
const EMPTY = { snapshot: null, age_s: null, age_text: "never", refresh: { state: "idle", message: "" }, budget: 30,
  makers: BASE.makers, extra_accounts: [] };

// The view as the server sends it: every downloadable row carries the id of its offer (utils/setup_models.py barometer_view).
function view(edit) {
  const v = clone(BASE);
  for (const [key, row] of Object.entries(v.snapshot.rows)) if (row.downloadable) row.offer = "offer-" + key;
  if (edit) edit(v);
  return v;
}
const routes = (v, more = {}) => Object.assign({ "/api/barometer": v, "/api/state": STATE }, more);
const FORBIDDEN = /\b(null|undefined|NaN|\[object Object\])\b/;
const first = (v, label) => Object.entries(v.snapshot.rows).find(([, r]) => r.label === label && (label !== "ok" || r.downloadable));

// The "same-day" variant of F9: every row made the same day, so the popularity tie-break decides the order.
const sameDay = (x) => { for (const r of Object.values(x.snapshot.rows)) r.created = "2026-12-01"; };
const countOf = (p, t) => {
  const c = p.el("tab-" + t).all().find((e) => e.hasClass && e.hasClass("count"));
  return c ? c.textContent : null;
};
const nameOf = (li) => { const n = li.all().find((e) => e.hasClass && e.hasClass("name")); return n ? n.textContent : ""; };
const namesIn = (p, id) => p.items(id).map(nameOf);
const keyByName = (v) => Object.fromEntries(Object.entries(v.snapshot.rows).map(([k, r]) => [r.name, k]));
const pressed = (p, group) => p.el(group).all().filter((e) => e.tagName === "BUTTON" && e.getAttribute("aria-pressed") === "true").map((e) => e.getAttribute("data-value"));
// The filter bar, used the way a person uses it.
function setFilter(p, f) {
  if (!p.el("f-clear").hidden) p.el("f-clear").click();
  if (f.family) p.el("family").all().find((e) => e.getAttribute("data-value") === f.family).click();
  if (f.good_for) p.el("kind").all().find((e) => e.getAttribute("data-value") === f.good_for).click();
  if (f.moe) p.el("f-moe").click();
  if (f.search) { p.el("q").value = f.search; p.el("q").oninput(); }
  if (f.sort && f.sort !== "list") { p.el("sort").value = f.sort; p.el("sort").onchange(); }
}

(async () => {
  await check("Discover defaults to ten featured makers and switches scope without another request", async () => {
    const p = load(html, routes(view()), "#trending");
    await settle();
    const before = p.calls.length;
    expect(!p.text("panel-trending").includes("Kimi-Plan"), "unattributed model on first open");
    expect(p.text("panel-trending").includes("Qwen3"), "featured model missing");
    const count = +countOf(p, "trending");
    p.el("scope-all").click();
    expect(p.text("panel-trending").includes("Kimi-Plan") && +countOf(p, "trending") > count, "cannot expand results");
    p.el("scope-featured").click();
    expect(!p.text("panel-trending").includes("Kimi-Plan") && +countOf(p, "trending") === count, "cannot restore defaults");
    expect(p.calls.length === before, "scope fetched data");
  });

  await check("P1 never refreshed: an explanation and the Refresh button, and nothing is asked of the Hub", async () => {
    const p = load(html, routes(EMPTY));
    await settle();
    expect(p.text("last") === "Never refreshed", p.text("last"));
    const runs = p.text("panel-runs");
    expect(runs.includes("Not refreshed yet") && runs.includes("Refresh now") && runs.includes("about 30 requests"), runs);
    expect(p.el("refresh-btn").textContent === "Refresh now" && !p.el("refresh-btn").disabled, "the button is there and enabled");
    expect(p.calls.every((c) => ["/api/barometer", "/api/state"].includes(c.path) && !c.opts.method), JSON.stringify(p.calls.map((c) => c.path)));
    expect(p.timers.length === 0, "nothing is scheduled: no automatic refresh and no polling");
    for (const t of ["makers", "trending", "europe", "ollama", "changes"]) expect(p.text("panel-" + t).includes("Nothing to show yet"), t + " says why it is empty: " + p.text("panel-" + t));
    expect(p.el("filters").hidden, "no filter bar when there is nothing to filter");
    expect(p.text("hw").includes("32 GB"), p.text("hw"));
  });

  await check("P2 refresh: click, the button is disabled with progress, the views fill, it says updated just now", async () => {
    const fresh = view();
    let polls = 0, posted = 0;
    const r = routes(EMPTY, {
      "/api/barometer": () => {
        if (!posted) return EMPTY;
        polls++;
        return polls < 3 ? Object.assign(clone(EMPTY), { refresh: { state: "running", message: "Asking Hugging Face..." } }) : fresh;
      },
      "/api/barometer/refresh": () => { posted++; return { __status: 202, ok: true }; },
    });
    const p = load(html, r);
    await settle();
    p.el("refresh-btn").click();
    p.el("refresh-btn").click();                       // a second click while it runs does nothing
    await settle();
    const post = p.calls.filter((c) => c.path === "/api/barometer/refresh");
    expect(post.length === 1 && post[0].opts.method === "POST", "one POST: " + post.length);
    expect(post[0].opts.headers["X-LP-Token"] === "tok-1", JSON.stringify(post[0].opts.headers));
    expect(p.el("refresh-btn").disabled, "disabled while it runs");
    expect(p.text("progress").includes("Asking Hugging Face"), p.text("progress"));
    expect(p.timers.length === 1 && p.timers[0].ms >= 1000, "it polls, slowly: " + JSON.stringify(p.timers.map((t) => t.ms)));
    await p.tick();
    expect(p.el("refresh-btn").disabled && p.text("progress").includes("Asking Hugging Face"), "still running");
    await p.tick();
    await p.tick();
    expect(!p.el("refresh-btn").disabled, "enabled again");
    expect(p.text("last").startsWith("Last refresh:"), p.text("last"));
    expect(p.text("progress").includes("Updated just now"), p.text("progress"));
    expect(p.text("panel-runs").includes("Runs on this computer") && !p.el("filters").hidden, p.text("panel-runs"));
    expect(p.timers.length === 0, "it stopped polling and never refreshes by itself");
  });

  await check("P2 refresh: a poll that comes before the refresh has started does not end it early", async () => {
    const fresh = view();
    let posted = false, polls = 0;
    const r = routes(EMPTY, {
      "/api/barometer": () => {
        if (!posted) return EMPTY;
        polls++;
        return polls === 1 ? EMPTY : polls === 2 ? Object.assign(clone(EMPTY), { refresh: { state: "running", message: "Asking Hugging Face..." } }) : fresh;
      },
      "/api/barometer/refresh": () => { posted = true; return { __status: 202 }; },
    });
    const p = load(html, r);
    await settle();
    p.el("refresh-btn").click();
    await settle();
    await p.tick();
    expect(p.el("refresh-btn").disabled, "an idle answer with nothing new yet is not the end");
    await p.tick(); await p.tick();
    expect(!p.el("refresh-btn").disabled && p.text("panel-runs").includes("Runs on this computer"), p.text("progress"));
  });

  await check("P2 refresh: a refresh that is already running is followed, not an error", async () => {
    const fresh = view();
    let started = false;
    const r = routes(EMPTY, {
      "/api/barometer": () => (started ? fresh : EMPTY),
      "/api/barometer/refresh": () => { started = true; return { __status: 409, error: "Already refreshing." }; },
    });
    const p = load(html, r);
    await settle();
    p.el("refresh-btn").click();
    await settle();
    expect(p.el("refresh-btn").disabled, "it follows the running refresh");
    await p.tick();
    expect(!p.el("refresh-btn").disabled && p.text("panel-runs").includes("Runs on this computer"), p.text("progress"));
  });

  await check("P2 refresh: a refresh the server refuses is said, and the button comes back", async () => {
    const r = routes(EMPTY, { "/api/barometer/refresh": () => ({ __status: 403, error: "forbidden" }) });
    const p = load(html, r);
    await settle();
    p.el("refresh-btn").click();
    await settle();
    expect(!p.el("refresh-btn").disabled, "enabled again");
    expect(p.text("progress").includes("could not be started") && p.text("progress").includes("forbidden"), p.text("progress"));
  });

  await check("P3 Runs here: what runs well, newest first (same day: the more popular), then what runs slowly; nothing else", async () => {
    const v = view();
    const p = load(html, routes(v));
    await settle();
    expect(p.el("tab-runs").getAttribute("aria-selected") === "true" && !p.el("panel-runs").hidden, "the page opens on Runs here");
    const names = namesIn(p, "panel-runs");
    expect(names.join() === ["google/gemma-4-12b-it", "Qwen/Qwen3-Coder-30B-A3B-Instruct", "mistralai/Ministral-3-8B-Instruct", "google/gemma-4-e2b-it",
      "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", "mistralai/Mistral-Small-4-24B-Instruct"].join(), names.join(" / "));
    const rows = Object.values(v.snapshot.rows);
    expect(names.length === rows.filter((r) => r.label === "ok" || r.label === "slow").length, "every row that runs, once");
    expect(p.text("panel-runs").includes("Speeds are estimates"), "it says the speeds are estimates");
    // The verdict is said once: the pill says "Runs well" or "Slow", the line under it only the speed.
    const gemma = p.items("panel-runs").find((li) => nameOf(li) === "google/gemma-4-12b-it");
    expect(gemma.textContent.includes("about 10 tokens/s (estimate)") && !gemma.textContent.includes("Runs well:"), gemma.textContent);
    const slow = p.items("panel-runs").find((li) => nameOf(li) === "mistralai/Mistral-Small-4-24B-Instruct");
    expect(slow.textContent.includes("about 2 tokens/s (estimate)") && !slow.textContent.includes("Runs, but slowly:"), slow.textContent);
    // The refresh status is in the title card, beside the button it reports on, not a row of its own.
    expect(p.el("progress").parent && p.el("progress").parent.parent && p.el("progress").parent.parent.hasClass("top"), "the status line is in the title card");
  });

  await check("P3 From the makers: one card per maker with its newest models, any size", async () => {
    const p = load(html, routes(view()), "#makers");
    await settle();
    const m = p.text("panel-makers");
    for (const w of ["Google: 2 newest models, any size", "Mistral AI: 2 newest models, any size", "Amazon: 1 newest model, any size", "Meta: nothing new"])
      expect(m.includes(w), w + ": " + m.slice(0, 400));
    expect(namesIn(p, "panel-makers").join() === ["google/gemma-4-12b-it", "google/gemma-4-e2b-it", "mistralai/Mistral-Small-4-24B-Instruct",
      "mistralai/Ministral-3-8B-Instruct", "amazon/Nova-Lite-9B"].join(), namesIn(p, "panel-makers").join(" / "));
    expect(m.includes("No GGUF yet"), "a maker's model with no GGUF is still listed, labelled");
  });

  await check("P3 Trending: the whole Hub's list first, then each quantizer's, each under its own heading", async () => {
    const p = load(html, routes(view()), "#trending");
    await settle();
    const t = p.text("panel-trending");
    const heads = ["Trending GGUF models on Hugging Face", "Unsloth: trending", "LM Studio community: trending", "ggml-org: trending"];
    for (const w of heads) expect(t.includes(w), w + " missing: " + t.slice(0, 300));
    expect(heads.every((w, i) => i === 0 || t.indexOf(heads[i - 1]) < t.indexOf(w)), "in this order");
    expect(namesIn(p, "panel-trending").slice(0, 3).join() === "Qwen/Qwen3-Coder-30B-A3B-Instruct,deepseek-ai/DeepSeek-R1-Distill-Qwen-7B,mistralai/Ministral-3-8B-Instruct",
      namesIn(p, "panel-trending").join(" / "));
  });

  await check("P3 Made in Europe: only European rows, newest first, with where the country comes from", async () => {
    const p = load(html, routes(view()), "#europe");
    await settle();
    expect(namesIn(p, "panel-europe").join() === "mistralai/Mistral-Small-4-24B-Instruct,mistralai/Ministral-3-8B-Instruct", namesIn(p, "panel-europe").join(" / "));
    expect(p.text("panel-europe").includes("Hugging Face does not record a country") && p.text("panel-europe").includes("Country not independently checked"), p.text("panel-europe"));
  });

  await check("P3 What changed: the first refresh says why there is nothing, and movers are listed by kind", async () => {
    const p = load(html, routes(view()), "#changes");
    await settle();
    expect(p.text("panel-changes").includes("first refresh"), p.text("panel-changes"));
    expect(p.el("filters").hidden, "the filter bar is only on the model lists");
    const moved = view((x) => { x.snapshot.movers = { available: true, reason: "",
      up: [{ list: "source:unsloth", key: "google/gemma-4-12b-it", name: "google/gemma-4-12b-it", from: 4, to: 1 }],
      down: [{ list: "trending", key: "k2", name: "down-model", from: 1, to: 3 }],
      new: [{ list: "maker:Google", key: "k3", name: "new-model", to: 2 }], gone: [{ list: "source:ggml-org", key: "k4", name: "gone-model", from: 5 }] }; });
    const q = load(html, routes(moved), "#changes");
    await settle();
    expect(countOf(q, "changes") === "1", "hide unknown makers by default");
    q.el("scope-all").click();
    const c = q.text("panel-changes");
    for (const w of ["New in a list (1)", "new-model", "Google: newest", "new, #2", "Moved up (1)", "Unsloth: trending", "from #4 to #1",
      "Moved down (1)", "Trending on Hugging Face", "from #1 to #3", "Left a list (1)", "ggml-org: trending", "was #5"]) expect(c.includes(w), w + ": " + c);
    expect(countOf(q, "changes") === "4", "the count is the number of changes: " + countOf(q, "changes"));
  });

  await check("review 7: a maker's country says it was not independently checked, and SmolLM carries its caveat", async () => {
    const p = load(html, routes(view()), "#makers");
    await settle();
    const m = p.text("panel-makers");
    expect(m.includes("country not independently checked"), m.slice(0, 300));
    expect(/parts of the SmolLM team are in France/i.test(m), "the SmolLM caveat is shown: " + m.slice(m.indexOf("SmolLM") - 20, m.indexOf("SmolLM") + 300));
  });

  await check("P3 Ollama: rows with pulls, an in-page link to the matching row, never a download", async () => {
    const v = view((x) => {
      x.snapshot.ollama = { status: "ok", note: "Read from the Ollama library page.", looked: "ollama.com/library", rows: [
        { name: "gemma4", pulls: 2700000, pulls_text: "2.7M", hf_key: "google/gemma-4-12b-it" },
        { name: "qwen3.5", pulls: 4100000, pulls_text: "4.1M", hf_key: "qwen/qwen3.5-35b-a3b" },
        { name: "ollama-only", pulls: 310000, pulls_text: "310K", hf_key: null }] };
    });
    const p = load(html, routes(v), "#ollama");
    await settle();
    expect(!p.text("panel-ollama").includes("ollama-only"), "no unmatched Ollama model by default");
    p.el("scope-all").click();
    const t = p.text("panel-ollama");
    for (const w of ["gemma4", "2.7M", "qwen3.5", "4.1M", "ollama-only", "310K", "ollama.com/library", "Not found on Hugging Face"]) expect(t.includes(w), w + ": " + t);
    expect(!p.buttons("panel-ollama").some((b) => /Download/.test(b.textContent)), "no download button on Ollama rows");
    expect(p.buttons("panel-ollama").length === 2, "one link per matched row");
    expect(p.el("filters").hidden, "no filter bar on Ollama");
    p.button("panel-ollama", "gemma-4-12b-it").click();               // google is a maker with this row in its newest list
    expect(p.location.hash === "#makers", p.location.hash);
    expect(p.el("tab-makers").getAttribute("aria-selected") === "true" && !p.el("panel-makers").hidden, "it moved to the makers view");
    const row = p.items("panel-makers").find((e) => e.hasClass("here"));
    expect(row && row.textContent.includes("gemma-4-12b-it"), "the matching row is marked");
    expect(p.doc.scrolled === row, "and scrolled to");
    p.back();
    p.button("panel-ollama", "Qwen3.5-35B-A3B").click();              // in no maker's newest list
    expect(p.location.hash === "#trending" && p.items("panel-trending").some((e) => e.hasClass("here")), "a row in no maker's list is found in Trending");
  });

  await check("P3 Ollama: a page that could not be read says so", async () => {
    for (const status of ["unread", "offline", "off"]) {
      const v = view((x) => { x.snapshot.ollama = { status, note: "NOTE-" + status, looked: "ollama.com/library", rows: [] }; });
      const p = load(html, routes(v), "#ollama");
      await settle();
      expect(p.text("panel-ollama").includes("NOTE-" + status), status + ": " + p.text("panel-ollama"));
      expect(!p.text("panel-ollama").includes("has not been checked yet"), "it was checked: " + status);
    }
    const never = load(html, routes(view()), "#ollama");
    await settle();
    expect(never.text("panel-ollama").includes("Ollama has not been checked yet"), never.text("panel-ollama"));
  });

  await check("a tight fit has its own label, is listed after what runs well, and can be downloaded", async () => {
    const name = "google/gemma-4-12b-it";
    const v = view((x) => {
      const r = Object.values(x.snapshot.rows).find((y) => y.name === name);
      r.label = "tight";
      r.text = "Tight fit: about 10 tokens/s (estimate). Try a smaller model at 4 bits too.";
    });
    const p = load(html, routes(v));
    await settle();
    const names = namesIn(p, "panel-runs");
    const rows = Object.values(v.snapshot.rows), ok = rows.filter((r) => r.label === "ok").length;
    expect(names.indexOf(name) === ok, "after every row that runs well, before the slow: " + names.join(" / "));
    const li = p.items("panel-runs").find((e) => nameOf(e) === name);
    const pill = li.all().find((e) => e.getAttribute("data-label"));
    expect(pill.getAttribute("data-label") === "tight" && pill.textContent === "Tight fit", pill.textContent);
    expect(pill.all().some((e) => e.tagName === "SVG"), "an icon next to the words");
    expect(!li.textContent.includes("Runs well") && !li.textContent.includes("Tight fit: "), li.textContent);
    expect(li.textContent.includes("about 10 tokens/s") && li.textContent.includes("4 bits"), li.textContent);
    expect(li.all().some((e) => e.tagName === "BUTTON" && e.textContent === "Download & test"), "downloadable as a slow one is");
    expect(p.text("legend").includes("Tight fit: almost no memory to spare, or cut to about 2 bits"), p.text("legend"));
  });

  await check("P4 every row has exactly one label, in words as well as an icon", async () => {
    const v = view();
    const p = load(html, routes(v));
    await settle();
    p.el("scope-all").click();
    const words = { ok: "Runs well", slow: "Slow", big: "Too big", nogguf: "No GGUF yet", gated: "Licence first" };   // the icon is an SVG next to the words, never an emoji
    let seen = 0;
    const codes = new Set();
    for (const id of ["runs", "makers", "trending", "europe"]) {
      for (const li of p.items("panel-" + id)) {
        const labs = li.all().filter((e) => e.hasClass("pill") && e.getAttribute("data-label"));
        if (!labs.length) continue;
        expect(labs.length === 1, id + ": " + labs.length + " labels in " + li.textContent);
        const code = labs[0].getAttribute("data-label");
        codes.add(code);
        seen++;
        const t = labs[0].textContent;
        expect(/[A-Za-z]{3,}/.test(t), "label has words, not only a colour or icon: " + t);
        if (words[code]) expect(t.includes(words[code]), t);
        expect(labs[0].all().some((e) => e.tagName === "SVG"), "an icon next to the words: " + t);
      }
    }
    expect(seen >= 8, "labels seen: " + seen);
    for (const c of ["ok", "slow", "big", "nogguf", "gated"]) expect(codes.has(c), "the fixture shows " + c + ": " + [...codes]);
    const lg = p.text("legend");
    for (const w of ["Runs well here", "Runs, but slowly", "Too big here", "No GGUF yet", "SHA-256", "accept the licence first", "a kind of model this llama.cpp may not know", "file size not listed"]) expect(lg.includes(w), "legend " + w);
    expect(!/[\u{1F000}-\u{1FAFF}☀-➿⬀-⯿️]/u.test(html), "no emoji anywhere in the page: the symbols are SVG");
  });

  await check("P5 a model that is too big is shown, with what it needs and what this computer can give a model", async () => {
    const v = view();
    const p = load(html, routes(v));
    await settle();
    const [, row] = first(v, "big");
    const li = p.items("panel-trending").find((e) => e.textContent.includes(row.name));
    expect(li, "the too-big row is on screen");
    expect(li.textContent.includes("Too big") && li.textContent.includes("Needs about 22 GB of memory; this computer can give a model about 19 GB"), li.textContent);
    expect(!li.all().some((e) => e.tagName === "BUTTON"), "no button on it");
    expect(!namesIn(p, "panel-runs").includes(row.name), "and it is not under Runs here");
  });

  await check("P6 Download & test only for a downloadable row that runs; the reason is shown otherwise", async () => {
    const v = view();
    const calls = [];
    const p = load(html, routes(v, { "/api/install": (o) => { calls.push(o); return { ok: true }; } }));
    await settle();
    const [key, row] = first(v, "ok");
    const runs = p.items("panel-runs");
    const li = runs.find((e) => e.textContent.includes(row.name));
    const btn = li.all().find((e) => e.tagName === "BUTTON");
    expect(btn && btn.textContent === "Download & test" && btn.getAttribute("aria-label").includes(row.name), "button on the downloadable row that runs well");
    const plainRow = runs.find((e) => e.textContent.includes("Ministral-3-8B-Instruct"));
    expect(plainRow && !plainRow.all().some((e) => e.tagName === "BUTTON") && plainRow.textContent.includes("Not offered here"), "no checksum: reason, no button: " + (plainRow && plainRow.textContent));
    const retry = plainRow.all().find(e => e.getAttribute("role") === "link" && e.textContent.includes("Search"));
    expect(retry, "missing search link for an unverified listing");
    retry.onclick();
    expect(p.el("hf-q").value.includes("Ministral-3-8B-Instruct"), "search needs the model name");
    for (const li2 of [...p.items("panel-trending"), ...p.items("panel-europe"), ...p.items("panel-makers")]) {
      const r = v.snapshot.rows[keyByName(v)[nameOf(li2)]];
      if (r && !(r.downloadable && (r.label === "ok" || r.label === "slow"))) expect(!li2.all().some((e) => e.tagName === "BUTTON"), "button on " + nameOf(li2));
    }
    btn.click();
    await settle();
    expect(calls.length === 1 && calls[0].method === "POST" && JSON.parse(calls[0].body).id === "offer-" + key, JSON.stringify(calls));
    expect(calls[0].headers["X-LP-Token"] === "tok-1", "the page token is sent");
    expect(p.location.href === "/", "it goes to the setup page, where the download runs: " + p.location.href);
    const q = load(html, routes(v, { "/api/install": () => ({ __status: 409, error: "Another download is running." }) }));
    await settle();
    const b2 = q.items("panel-runs").find((e) => e.textContent.includes(row.name)).all().find((e) => e.tagName === "BUTTON");
    b2.click();
    await settle();
    expect(q.text("progress").includes("Another download is running.") && !b2.disabled && q.location.href !== "/", q.text("progress"));
    // Defensive: no offer id, or a label that does not run, means no button even if the flag says downloadable.
    const odd = view((x) => { for (const r of Object.values(x.snapshot.rows)) delete r.offer; const b = x.snapshot.rows["mistralai/ministral-3-8b-instruct"]; b.label = "big"; b.downloadable = true; b.offer = "x"; });
    const o = load(html, routes(odd));
    await settle();
    expect(!["runs", "makers", "trending", "europe"].some((t) => o.items("panel-" + t).some((e) => e.all().some((b) => b.tagName === "BUTTON" && b.textContent === "Download & test"))), "no button without an offer or for a too-big row");
  });

  await check("P7 offline and partial: the banner says what is missing, and the snapshot and its age stay", async () => {
    const v = view((x) => {
      x.age_s = 10800; x.age_text = "3 hours";
      x.refresh = { state: "offline", message: "No answer from Hugging Face. Showing the snapshot from 3 hours ago." };
      x.snapshot.status.lists["maker:Google"] = { ok: false, why: "no answer from Hugging Face", count: 0, stale: true };
      x.snapshot.status.lists["source:unsloth"] = { ok: false, why: "request budget used up", count: 0 };
      x.snapshot.status.lists.trending = { ok: false, why: "request budget used up", count: 0 };
      x.snapshot.status.details_wanted = 9; x.snapshot.status.details_fetched = 4;
      x.snapshot.status.notes = ["someone/x: tags is not a list, ignored"];
    });
    const p = load(html, routes(v));
    await settle();
    expect(!p.el("banner").hidden, "banner shown");
    const b = p.text("banner");
    for (const w of ["No answer from Hugging Face. Showing the snapshot from 3 hours ago.", "Google: no answer from Hugging Face (showing the earlier answer)",
      "Unsloth: request budget used up", "Trending on Hugging Face: request budget used up", "Real file sizes are known for 4 of 9 models", "1 Hub entry skipped", "tags is not a list"]) expect(b.includes(w), w + " missing: " + b);
    expect(p.text("last") === "Last refresh: 3 hours ago", p.text("last"));
    expect(p.text("panel-runs").includes("Runs on this computer"), "the saved snapshot is still shown");
    const none = load(html, routes(Object.assign(clone(EMPTY), { refresh: { state: "offline", message: "No answer from Hugging Face. There is no saved snapshot yet." } })));
    await settle();
    expect(!none.el("banner").hidden && none.text("banner").includes("no saved snapshot yet") && none.text("last") === "Never refreshed", none.text("banner"));
    const clean = load(html, routes(view((x) => { x.snapshot.status.details_wanted = 3; x.snapshot.status.details_fetched = 3; })));
    await settle();
    expect(clean.el("banner").hidden, "no banner when nothing is wrong");
    const gone = load(html, { "/api/barometer": new Error("down") });
    await settle();
    expect(gone.text("progress").includes("Could not reach the setup page's server"), gone.text("progress"));
    let posted = false;
    const r = routes(EMPTY, { "/api/barometer": () => (posted ? Object.assign(clone(EMPTY), { refresh: { state: "offline", message: "No answer from Hugging Face. There is no saved snapshot yet." } }) : EMPTY),
      "/api/barometer/refresh": () => { posted = true; return { __status: 202 }; } });
    const q = load(html, r);
    await settle();
    q.el("refresh-btn").click();
    await settle();
    await q.tick(); await q.tick(); await q.tick();
    expect(!q.el("refresh-btn").disabled && !q.el("banner").hidden && q.text("banner").includes("no saved snapshot"), q.text("banner") + " / " + q.text("progress"));
  });

  await check("P7b a failed refresh is said once: the banner carries the message, the progress line does not repeat it", async () => {
    const said = (p, msg) => p.everything().split(msg).length - 1;
    const msg = "No answer from Hugging Face. There is no saved snapshot yet.";
    let posted = false;
    const r = routes(EMPTY, { "/api/barometer": () => (posted ? Object.assign(clone(EMPTY), { refresh: { state: "offline", message: msg } }) : EMPTY),
      "/api/barometer/refresh": () => { posted = true; return { __status: 202 }; } });
    const p = load(html, r);
    await settle();
    p.el("refresh-btn").click();
    await settle();
    await p.tick(); await p.tick(); await p.tick();
    expect(!p.el("refresh-btn").disabled && !p.el("banner").hidden, "the refresh ended and the banner is shown");
    expect(said(p, msg) === 1, "the message is on the page " + said(p, msg) + " times: " + p.everything());
    expect(p.text("progress").includes("Refresh finished"), "the progress line says the refresh finished: " + p.text("progress"));
    const msg2 = "The Hub answered with something this page cannot read.";
    let posted2 = false;
    const base = view();
    const r2 = routes(base, { "/api/barometer": () => (posted2 ? Object.assign(clone(base), { refresh: { state: "error", message: msg2 } }) : base),
      "/api/barometer/refresh": () => { posted2 = true; return { __status: 202 }; } });
    const q = load(html, r2);
    await settle();
    q.el("refresh-btn").click();
    await settle();
    await q.tick(); await q.tick(); await q.tick();
    expect(!q.el("refresh-btn").disabled && !q.el("banner").hidden, "the refresh ended and the banner is shown");
    expect(said(q, msg2) === 1, "the message is on the page " + said(q, msg2) + " times: " + q.text("progress") + " | " + q.text("banner"));
    const ok = routes(EMPTY, { "/api/barometer": () => (posted ? view((x) => { x.refresh = { state: "idle", message: "Your hardware changed: Memory 16 GB -> 32 GB" }; x.snapshot.updated_ts = (x.snapshot.updated_ts || 0) + 1; }) : EMPTY),
      "/api/barometer/refresh": () => { posted = true; return { __status: 202 }; } });
    posted = false;
    const g = load(html, ok);
    await settle();
    g.el("refresh-btn").click();
    await settle();
    await g.tick(); await g.tick(); await g.tick();
    expect(g.text("progress").includes("Updated just now") && g.text("progress").includes("Your hardware changed"), g.text("progress"));
  });

  await check("P7c after a failed first refresh the page does not say 'Not refreshed yet' as if nothing was tried", async () => {
    const msg = "No answer from Hugging Face. There is no saved snapshot yet.";
    const p = load(html, routes(Object.assign(clone(EMPTY), { refresh: { state: "offline", message: msg } })));
    await settle();
    const runs = p.text("panel-runs");
    expect(!runs.includes("Not refreshed yet") && runs.includes("No list yet"), "runs: " + runs);
    expect(runs.includes("Refresh now"), "it still points at the button: " + runs);
    expect(p.text("banner").includes(msg), "the banner has the message");
    const n = load(html, routes(EMPTY));
    await settle();
    expect(n.text("panel-runs").includes("Not refreshed yet"), n.text("panel-runs"));
  });

  await check("P8 text from the Hub is shown as text, never as markup", async () => {
    const evil = '<img src=x onerror="alert(1)">';
    const script = "</script><script>bad()</script>";
    const v = view((x) => {
      for (const r of Object.values(x.snapshot.rows)) {
        if (r.label === "ok" && r.downloadable) { r.name = evil + " model"; r.text = "Runs well " + script; r.maker = evil; r.europe_text = evil; r.license = evil; }
        r.sources = (r.sources || []).map((s) => Object.assign(s, { author: evil }));
      }
      x.makers.push({ name: evil, country: "", region: "other", accounts: ["x"], source: "", added: true });
      x.extra_accounts = [evil];
      x.snapshot.status.notes = [evil];
      x.snapshot.status.lists["maker:Google"] = { ok: false, why: evil };
      x.snapshot.ollama = { status: "ok", note: evil, looked: evil, rows: [{ name: evil, pulls: 5, pulls_text: evil, hf_key: null }] };
      x.snapshot.movers = { available: true, reason: "", up: [{ list: "source:unsloth", key: "k", name: evil, from: 3, to: 1 }], down: [], new: [], gone: [] };
    });
    const p = load(html, routes(v));
    await settle();
    p.el("scope-all").click();
    for (const t of ["makers", "trending", "ollama", "europe", "changes", "runs"]) { p.el("tab-" + t).click(); }
    expect(p.text("panel-runs").includes(evil + " model"), "the name is on screen literally: " + p.text("panel-runs"));
    expect(p.text("panel-ollama").includes(evil), "ollama text is literal");
    expect(p.text("banner").includes(evil), "banner text is literal");
    expect(p.text("panel-changes").includes(evil), "movers text is literal");
    expect(p.text("panel-makers").includes(evil), "a maker's name is literal");
    // SVG and PATH: the label icons, fixed shapes. OPTION: the sort menu, made once from the page's own words.
    const bad = p.created.filter((t) => !["DIV", "SPAN", "UL", "LI", "B", "H2", "H3", "P", "BUTTON", "INPUT", "LABEL", "DETAILS", "SUMMARY", "I", "SECTION", "SVG", "PATH", "OPTION"].includes(t));
    expect(bad.length === 0, "elements made from Hub text: " + bad.join(","));
    p.el("q").value = evil; p.el("q").oninput();
    expect(p.text("panel-runs").includes(evil + " model"), "a search for markup finds the row and shows it as text: " + p.text("panel-runs").slice(0, 200));
    const q = load(html, routes(EMPTY, { "/api/barometer/refresh": () => ({ __status: 500, error: evil }) }));
    await settle();
    q.el("refresh-btn").click();
    await settle();
    expect(q.text("progress").includes(evil), q.text("progress"));
  });

  await check("P9 views: an ARIA tablist, arrow keys, #europe deep link, the old addresses, Back and Forward", async () => {
    const p = load(html, routes(view()), "#europe");
    await settle();
    expect(p.el("tabs").getAttribute("role") === "tablist", "tablist");
    const sel = () => p.tabs().filter((t) => t.getAttribute("aria-selected") === "true").map((t) => t.id);
    for (const t of p.tabs()) {
      expect(t.getAttribute("role") === "tab" && p.el(t.getAttribute("aria-controls")).getAttribute("aria-labelledby") === t.id, "tab/panel pair " + t.id);
      expect(p.el(t.getAttribute("aria-controls")).getAttribute("role") === "tabpanel", "panel role");
    }
    expect(sel().join() === "tab-europe" && !p.el("panel-europe").hidden && p.el("panel-runs").hidden, "deep link opens Europe: " + sel());
    expect(p.el("tab-europe").getAttribute("tabindex") === "0" && p.el("tab-changes").getAttribute("tabindex") === "-1", "one tab stop");
    expect(p.el("tab-europe").key("ArrowRight") && p.location.hash === "#ollama" && sel().join() === "tab-ollama" && p.doc.activeElement === p.el("tab-ollama"), "ArrowRight moves and focuses: " + p.location.hash);
    p.el("tab-ollama").key("ArrowRight");
    p.el("tab-changes").key("ArrowRight");
    expect(sel().join() === "tab-runs" && p.location.hash === "#runs", "wraps to the first: " + sel());
    p.el("tab-runs").key("ArrowLeft");
    expect(sel().join() === "tab-changes", "wraps to the last");
    p.el("tab-changes").key("Home");
    expect(sel().join() === "tab-runs", "Home");
    p.el("tab-runs").key("End");
    expect(sel().join() === "tab-changes", "End");
    expect(!p.el("tab-changes").key("a"), "other keys are left alone");
    p.el("tab-ollama").click();
    expect(p.location.hash === "#ollama" && sel().join() === "tab-ollama", "click");
    p.back();
    expect(sel().join() === "tab-changes" && !p.el("panel-changes").hidden && p.el("panel-ollama").hidden, "Back: " + sel() + " " + p.location.hash);
    p.back(); p.back();
    expect(sel().join() === "tab-changes", "Back again: " + sel());
    p.forward();
    expect(sel().join() === "tab-runs", "Forward: " + sel());
    for (const bad of ["#nonsense", "", "#__proto__", "#constructor", "#toString"]) {
      const q = load(html, routes(view()), bad);
      await settle();
      expect(q.tabs().filter((t) => t.getAttribute("aria-selected") === "true").map((t) => t.id).join() === "tab-runs", "unknown address opens Runs here: " + bad);
    }
    // Bookmarks from before the merge still land somewhere that makes sense.
    for (const [old, now] of [["#overview", "runs"], ["#mine", "runs"], ["#sources", "trending"], ["#makers", "makers"]]) {
      const q = load(html, routes(view()), old);
      await settle();
      expect(q.tabs().filter((t) => t.getAttribute("aria-selected") === "true").map((t) => t.id).join() === "tab-" + now, old + " opens " + now);
    }
    // The view is chosen before the data arrives: a deep link does not flash Runs here.
    const slow = load(html, { "/api/barometer": () => new Promise(() => {}), "/api/state": STATE }, "#trending");
    expect(!slow.el("panel-trending").hidden && slow.el("panel-runs").hidden, "deep link shows its view at once");
  });

  await check("P12 the licence is shown when the snapshot has one, and nothing is shown (or invented) when it has not", async () => {
    const withLicence = load(html, routes(view((x) => { for (const r of Object.values(x.snapshot.rows)) r.license = "apache-2.0"; })));
    await settle();
    expect(withLicence.text("panel-runs").includes("Licence: apache-2.0"), "the licence is on a row: " + withLicence.text("panel-runs").slice(0, 300));
    for (const [what, set] of [["an older snapshot without the field", (r) => { delete r.license; }], ["an unknown licence", (r) => { r.license = ""; }]]) {
      const p = load(html, routes(view((x) => { for (const r of Object.values(x.snapshot.rows)) set(r); })));
      await settle();
      for (const t of p.tabs()) t.click();
      expect(!p.everything().includes("Licence:"), what + " shows no licence text");
    }
  });

  await check("P10 empty and missing fields never print null, undefined or NaN", async () => {
    const weird = [
      {},
      { snapshot: {} },
      { snapshot: { rows: {}, lists: {}, makers: {}, overview: {} } },
      { snapshot: { rows: { a: {}, b: null, c: "text", d: { name: 5, label: 7, best: null, sources: "x", created: 9, downloadable: "yes", text: null, families: "q", good_for: [null, 3], moe: "yes", popularity: "x" } },
        lists: { "source:unsloth": ["a", "b", "c", "d", "zzz", null, 5], "maker:Nobody": "no", trending: { a: 1 } }, makers: { Nobody: {}, Odd: { top: ["a", "d", "q"], looked: [null, 3], note: 7, source: null } },
        movers: { available: true, up: [{}, null, { name: null, from: "x", to: undefined }], down: "no", new: [5], gone: [{ list: 4 }] },
        status: { lists: { "maker:A": null, "maker:B": { ok: false }, "source:x": 7 }, details_wanted: "9", details_fetched: null, notes: [null, 5, "ok"] },
        ollama: { status: "ok", rows: [null, 5, { name: null, pulls: "x", hf_key: 4 }, { name: "n", hf_key: "missing/key" }], note: null, looked: null } },
        makers: [null, { name: null }, { name: "Odd" }], extra_accounts: [null, 3, "x"], age_text: null, refresh: null },
      Object.assign(view(), { refresh: { state: "error", message: null } }),
      Object.assign(view((x) => { for (const r of Object.values(x.snapshot.rows)) { r.best = null; r.created = ""; r.sources = []; r.maker = null; r.text = ""; r.europe_text = undefined; r.license = null; delete r.families; delete r.good_for; delete r.popularity; } }), { age_text: "" }),
      view((x) => { for (const r of Object.values(x.snapshot.rows)) r.license = 5; }),
    ];
    for (const [i, v] of weird.entries()) {
      for (const hash of ["", "#makers", "#ollama", "#changes"]) {
        const p = load(html, routes(v), hash);
        await settle();
        for (const t of p.tabs()) t.click();
        for (const f of [{}, { family: "qwen", sort: "fastest" }, { search: "a", sort: "smallest" }, { moe: true, sort: "popular" }]) {
          p.el("tab-trending").click();
          if (!p.el("filters").hidden) setFilter(p, f);
          const all = p.everything();
          const m = FORBIDDEN.exec(all);
          expect(!m, "case " + i + " " + hash + " " + JSON.stringify(f) + " shows " + (m && m[0]) + " in: " + (m && all.slice(Math.max(0, m.index - 60), m.index + 40)));
        }
      }
    }
  });

  await check("P11 a list made for other hardware says so once, above the list; the same list on this machine does not", async () => {
    const line = "This list was made for different hardware. Refresh to update it.";
    const p = load(html, routes(view((x) => { x.stale_hw = true; })));
    await settle();
    const runs = p.text("panel-runs");
    expect(runs.includes(line), "the stale line is on Runs here: " + runs.slice(0, 200));
    expect(p.everything().split(line).length === 2, "said once, not once per view");
    expect(runs.indexOf(line) < runs.indexOf("Runs on this computer"), "above the list");
    const fresh = load(html, routes(view()));
    await settle();
    expect(!fresh.everything().includes(line), "no stale line for the same hardware");
  });

  await check("P11 after a refresh the change note is shown with the result", async () => {
    const fresh = view((x) => { x.snapshot.hw_note = "Memory 16 GB -> 32 GB"; });
    let posted = false;
    const r = routes(EMPTY, {
      "/api/barometer": () => (posted ? Object.assign(clone(fresh), { refresh: { state: "done", message: "Updated with 12 requests to Hugging Face. Your hardware changed: Memory 16 GB -> 32 GB." } }) : EMPTY),
      "/api/barometer/refresh": () => { posted = true; return { __status: 202, ok: true }; },
    });
    const p = load(html, r);
    await settle();
    p.el("refresh-btn").click();
    await settle();
    await p.tick();
    expect(p.text("progress").includes("Your hardware changed: Memory 16 GB -> 32 GB"), p.text("progress"));
  });

  // --- The filter bar: one bar over the four model lists, the same rules as barometer.select (utils/barometer.py,
  // which `launchpad radar` prints). F9 checks the page against Python's answers, case by case. ---
  await check("F1 the filter bar is shown over the model lists only, and starts with nothing chosen", async () => {
    const p = load(html, routes(view()));
    await settle();
    for (const t of ["runs", "makers", "trending", "europe"]) { p.el("tab-" + t).click(); expect(!p.el("filters").hidden, t + " has the filter bar"); }
    for (const t of ["ollama", "changes"]) { p.el("tab-" + t).click(); expect(p.el("filters").hidden, t + " has none"); }
    expect(pressed(p, "family").join() === "" && pressed(p, "kind").join() === "", "Any and Anything are pressed: " + pressed(p, "family") + "/" + pressed(p, "kind"));
    expect(p.el("sort").value === "list" && p.el("f-clear").hidden && p.el("f-moe").getAttribute("aria-pressed") === "false", "suggested order, nothing to clear");
    expect(p.text("f-note").includes("read from each model's name and type, not tested"), "it says where the facts come from: " + p.text("f-note"));
    const opts = p.el("sort").all().filter((e) => e.tagName === "OPTION").map((e) => e.value);
    expect(opts.join() === "list,popular,newest,fastest,smallest,name", "the sorts: " + opts);
  });

  await check("F2 Family: a model counts for every family its name shows (a Qwen distill of DeepSeek is both)", async () => {
    const p = load(html, routes(view()));
    await settle();
    setFilter(p, { family: "qwen" });
    expect(namesIn(p, "panel-runs").join() === "Qwen/Qwen3-Coder-30B-A3B-Instruct,deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", namesIn(p, "panel-runs").join(" / "));
    expect(p.text("panel-runs").includes("2 models that run here match"), p.text("panel-runs").slice(0, 80));
    expect(pressed(p, "family").join() === "qwen" && !p.el("f-clear").hidden, "Qwen is pressed and Clear filters is offered");
    setFilter(p, { family: "deepseek" });
    expect(namesIn(p, "panel-runs").join() === "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", namesIn(p, "panel-runs").join(" / "));
    setFilter(p, { family: "phi" });
    expect(p.items("panel-runs").length === 0 && p.text("panel-runs").includes("Nothing that runs here matches"), p.text("panel-runs"));
  });

  await check("F3 Good for and Mixture of experts filter, and combine with the family", async () => {
    const p = load(html, routes(view()), "#trending");
    await settle();
    setFilter(p, { good_for: "coding" });
    expect(namesIn(p, "panel-trending").join() === "Qwen/Qwen3-Coder-30B-A3B-Instruct", namesIn(p, "panel-trending").join(" / "));
    expect(!p.text("panel-trending").includes("Unsloth: trending"), "filtered: one list, not the sections");
    setFilter(p, { moe: true });
    expect(namesIn(p, "panel-trending").join() === "Qwen/Qwen3-Coder-30B-A3B-Instruct,Qwen/Qwen3.5-35B-A3B", namesIn(p, "panel-trending").join(" / "));
    expect(p.el("f-moe").getAttribute("aria-pressed") === "true", "pressed");
    setFilter(p, { moe: true, good_for: "reasoning" });
    expect(p.items("panel-trending").length === 0 && p.text("panel-trending").includes("Nothing in this view matches"), p.text("panel-trending"));
    p.el("f-moe").click();
    expect(p.el("f-moe").getAttribute("aria-pressed") === "false" && namesIn(p, "panel-trending").join() === "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", "a second press lets go: " + namesIn(p, "panel-trending"));
  });

  await check("F4 Search: every word must be in the name, maker, quantization or a source repo; any case", async () => {
    const p = load(html, routes(view()), "#trending");
    await settle();
    setFilter(p, { search: "MISTRAL lmstudio" });
    expect(namesIn(p, "panel-trending").join() === "mistralai/Ministral-3-8B-Instruct", "words from the name and a source repo: " + namesIn(p, "panel-trending"));
    setFilter(p, { search: "q8_0" });
    expect(namesIn(p, "panel-trending").join() === "google/gemma-4-e2b-it", "a quantization: " + namesIn(p, "panel-trending"));
    setFilter(p, { search: "alibaba" });
    expect(namesIn(p, "panel-trending").join() === "Qwen/Qwen3-Coder-30B-A3B-Instruct,Qwen/Qwen3.5-35B-A3B", "a maker: " + namesIn(p, "panel-trending"));
    setFilter(p, { search: "   " });
    expect(p.el("f-clear").hidden && p.text("panel-trending").includes("Unsloth: trending"), "blank search is no search");
  });

  await check("F5 Sorts: stable, and a row with nothing to compare goes last", async () => {
    const p = load(html, routes(view()), "#trending");
    await settle();
    p.el("scope-all").click();
    setFilter(p, { sort: "smallest" });
    const small = namesIn(p, "panel-trending");
    expect(small[small.length - 1] === "someone/Kimi-Plan", "no file, last: " + small.join(" / "));
    expect(small[0] === "google/gemma-4-e2b-it", "smallest first: " + small[0]);
    setFilter(p, { sort: "fastest" });
    const fast = namesIn(p, "panel-trending");
    expect(fast[0] === "google/gemma-4-e2b-it" && fast[fast.length - 1] === "someone/Kimi-Plan", "fastest first, no file last: " + fast.join(" / "));
    setFilter(p, { sort: "name" });
    const byName = namesIn(p, "panel-trending");
    expect(byName.join() === [...byName].sort((a, b) => (a.toLowerCase() < b.toLowerCase() ? -1 : 1)).join(), "by name, any case: " + byName.join(" / "));
    expect(p.text("panel-trending").includes(byName.length + " models"), "a sorted view says how many: " + p.text("panel-trending").slice(0, 40));
  });

  await check("F6 Clear filters, switching views and the Ollama link keep the filters honest", async () => {
    const v = view((x) => { x.snapshot.ollama = { status: "ok", rows: [{ name: "gemma4", pulls: 5, hf_key: "google/gemma-4-12b-it" }] }; });
    const p = load(html, routes(v));
    await settle();
    setFilter(p, { family: "qwen", sort: "name", search: "coder" });
    p.el("tab-europe").click();
    expect(p.items("panel-europe").length === 0 && p.text("panel-europe").includes("No European model matches"), "a filter stays across views: " + p.text("panel-europe"));
    p.el("f-clear").click();
    expect(p.el("q").value === "" && p.el("sort").value === "list" && pressed(p, "family").join() === "" && p.el("f-clear").hidden, "everything is back to the start");
    expect(p.doc.activeElement === p.el("q"), "and the search field has the focus");
    expect(p.items("panel-europe").length === 2, "the view is whole again");
    setFilter(p, { family: "qwen" });
    p.el("tab-ollama").click();
    p.button("panel-ollama", "gemma-4-12b-it").click();
    expect(pressed(p, "family").join() === "" && p.items("panel-makers").some((e) => e.hasClass("here")), "the link clears the filters so its row is on screen");
  });

  // --- The side panel: a count per view, worked out from the snapshot by the views' own rules (unfiltered). ---
  await check("R1 each view in the side panel says how many models it holds, and the number matches the view", async () => {
    const p = load(html, routes(view()));
    await settle();
    expect(p.el("tabs").getAttribute("aria-orientation") === "vertical", "the tab list is vertical: " + p.el("tabs").getAttribute("aria-orientation"));
    for (const t of ["runs", "makers", "trending", "europe"]) {
      p.el("tab-" + t).click();
      await settle();
      const distinct = new Set(namesIn(p, "panel-" + t)).size;      // Trending's sections can list a model twice; the count is of models
      expect(countOf(p, t) === String(distinct), t + ": count " + countOf(p, t) + ", models shown " + distinct);
    }
    expect(countOf(p, "ollama") === null, "Ollama not checked: no count: " + countOf(p, "ollama"));
    expect(countOf(p, "changes") === null, "nothing to compare: no count: " + countOf(p, "changes"));
    expect(p.text("tab-europe").includes("Made in Europe"), "the words stay: " + p.text("tab-europe"));
  });

  await check("R2 never refreshed: no counts, since there is nothing to count", async () => {
    const p = load(html, routes(EMPTY));
    await settle();
    for (const t of ["runs", "makers", "trending", "europe", "ollama", "changes"]) expect(countOf(p, t) === null, t + " shows " + countOf(p, t));
  });

  await check("R3 the up and down arrows move through the side panel, and wrap", async () => {
    const p = load(html, routes(view()));
    await settle();
    p.el("tab-runs").onkeydown({ key: "ArrowDown" });
    await settle();
    expect(p.location.hash === "#makers", "down from Runs here: " + p.location.hash);
    p.el("tab-makers").onkeydown({ key: "ArrowUp" });
    await settle();
    p.el("tab-runs").onkeydown({ key: "ArrowUp" });
    await settle();
    expect(p.location.hash === "#changes", "up from the first wraps to the last: " + p.location.hash);
  });

  // F9: the page and barometer.select (Python) agree on every case test_ui_server sends: same rows, same order.
  await check("F9 the page's filters and sorts give the rows barometer.select gives, in the same order", async () => {
    expect(PARITY.length >= 40, "cases from Python: " + PARITY.length);
    const pages = {};
    for (const c of PARITY) {
      const v = view(c.variant === "same-day" ? sameDay : undefined);
      const id = c.variant + "/" + c.view;
      if (!pages[id]) {
        pages[id] = load(html, routes(v), "#" + c.view);
        await settle();
        pages[id].el("scope-all").click();  // CLI parity covers the full saved snapshot.
      }
      const p = pages[id];
      setFilter(p, c.filter);
      const byName = keyByName(v);
      const shown = [];
      for (const n of namesIn(p, "panel-" + c.view)) if (!shown.includes(byName[n])) shown.push(byName[n]);   // sections can repeat a row
      expect(shown.join() === c.keys.join(), id + " " + JSON.stringify(c.filter) + "\n  page:   " + shown.join(", ") + "\n  python: " + c.keys.join(", "));
    }
  });


  // --- Search all of Hugging Face: POST /api/barometer/search {q}; the rows are shown by the lists' own renderer. ---
  const searchRow = (name, extra = {}) => Object.assign({ key: "x/" + name, name, maker: "X", label: "ok", icon: "ok", text: "Runs well: about 12 tokens/s (estimate)",
    best: { repo: "x/" + name + "-GGUF", file: name + "-Q1_0.gguf", quant: "Q1_0", size: 1073741824, tps: 12, mode: "gpu", need_mb: 1500,
      quant_note: "A 1-bit file: llama.cpp runs it from April 2026 on. If it does not load, update llama.cpp first." },
    downloadable: true, offer: "offer-search-" + name, sources: [{ repo: "x/" + name + "-GGUF", author: "x", downloads: 5 }], downloads: 5, likes: 1,
    license: "apache-2.0", families: [], good_for: [], moe: false, popularity: 1, created: "2026-12-01", europe: false }, extra);
  const searchOk = (rows, message = "Looked at 3 places.") => ({ state: "done", query: "q", rows, looked: [{ what: "models matching q", found: rows.length, answered: true }], message, requests: 3 });
  const submit = (p) => p.el("hf-form").onsubmit({ preventDefault() {} });
  const search = (p, q) => { p.el("hf-q").value = q; submit(p); };

  await check("S1 a search posts {q} with the token, shows its rows in their own section, and the Download button works", async () => {
    const row = searchRow("Bonsai-8B");
    const installs = [];
    const p = load(html, routes(view(), { "/api/barometer/search": () => searchOk([row], "Found 1 model. Looked at 3 places."),
      "/api/install": (o) => { installs.push(o); return { ok: true }; } }));
    await settle();
    expect(p.el("hf-results").hidden && !p.el("hf-form").hidden, "the form is there, no results yet");
    expect(p.text("hf-form").includes("Search all of Hugging Face") && p.text("hf-btn") === "Search Hugging Face" && p.el("hf-q").placeholder !== undefined, "form wording: " + p.text("hf-form"));
    search(p, "  Bonsai  ");
    expect(p.el("hf-btn").disabled && p.text("hf-busy").includes("Searching Hugging Face…"), "busy while it runs: " + p.text("hf-busy"));
    submit(p);                                          // a second submit while one runs does nothing
    await settle();
    const posts = p.calls.filter((c) => c.path === "/api/barometer/search");
    expect(posts.length === 1 && posts[0].opts.method === "POST", "one POST: " + posts.length);
    expect(JSON.parse(posts[0].opts.body).q === "Bonsai" && posts[0].opts.headers["X-LP-Token"] === "tok-1", posts[0].opts.body + " " + JSON.stringify(posts[0].opts.headers));
    expect(!p.el("hf-btn").disabled && p.text("hf-busy") === "", "enabled again, busy line gone: " + p.text("hf-busy"));
    expect(!p.el("hf-results").hidden && p.text("hf-results").includes("Search results for “Bonsai”") && p.text("hf-results").includes("Found 1 model. Looked at 3 places."), p.text("hf-results"));
    const lis = p.items("hf-results");
    expect(lis.length === 1 && nameOf(lis[0]) === "Bonsai-8B" && lis[0].textContent.includes("Runs well") && lis[0].textContent.includes("Q1_0"), "the row: " + p.text("hf-results"));
    // Where to get it is in the panel beside the list, which shows a new search's first result.
    expect(p.text("detail").includes("Bonsai-8B") && p.text("detail").includes("x/Bonsai-8B-GGUF") && p.text("detail").includes("5 downloads"), "the panel: " + p.text("detail"));
    expect(lis[0].textContent.includes("A 1-bit file: llama.cpp runs it from April 2026 on."), "the quant note is shown: " + lis[0].textContent);
    expect(!FORBIDDEN.test(p.text("hf-results")), p.text("hf-results"));
    const btn = lis[0].all().find((e) => e.tagName === "BUTTON");
    expect(btn && btn.textContent === "Download & test", "the Download button, from the offer");
    btn.click();
    await settle();
    expect(installs.length === 1 && JSON.parse(installs[0].body).id === "offer-search-Bonsai-8B" && p.location.href === "/", JSON.stringify(installs) + " " + p.location.href);
  });

  await check("S2 the quant note shows on a row in a saved list too, and only when there is one", async () => {
    const v = view((x) => { const [, r] = first(x, "ok"); r.best.quant_note = "NOTE-TEXT-ONE"; });
    const p = load(html, routes(v));
    await settle();
    expect(p.text("panel-runs").includes("NOTE-TEXT-ONE") && p.text("panel-runs").split("NOTE-TEXT-ONE").length === 2, "once, on its row");
    const plain = load(html, routes(view((x) => { for (const r of Object.values(x.snapshot.rows)) if (r.best) r.best.quant_note = ""; })));
    await settle();
    expect(plain.items("panel-runs").every((li) => !li.all().some((e) => e.hasClass("qnote"))), "no note line when it is empty");
  });

  await check("S3 offline: the message is shown as a warning, with no rows", async () => {
    const p = load(html, routes(view(), { "/api/barometer/search": () => ({ state: "offline", rows: [], message: "Hugging Face did not answer." }) }));
    await settle();
    search(p, "Qwen3");
    await settle();
    const warn = p.el("hf-results").all().find((e) => e.hasClass("notice") && e.hasClass("warn"));
    expect(warn && warn.textContent.includes("Hugging Face did not answer.") && p.items("hf-results").length === 0, p.text("hf-results"));
    expect(!p.el("hf-btn").disabled, "the button is back");
  });

  await check("S4 a refused query (400) shows the server's error text", async () => {
    const p = load(html, routes(view(), { "/api/barometer/search": () => ({ __status: 400, error: "Type a model name to look for." }) }));
    await settle();
    search(p, "a<b");
    await settle();
    const bad = p.el("hf-results").all().find((e) => e.hasClass("notice") && e.hasClass("bad"));
    expect(bad && bad.textContent.includes("Type a model name to look for."), p.text("hf-results"));
    expect(!p.el("hf-btn").disabled, "the button is back");
    const none = load(html, routes(view()));
    await settle();
    search(none, "   ");
    await settle();
    expect(none.calls.every((c) => c.path !== "/api/barometer/search") && none.el("hf-results").hidden && none.text("hf-busy").includes("Type a model name"), "an empty box asks nothing: " + none.text("hf-busy"));
  });

  await check("S5 no rows: the server's message, which says where it looked, is shown", async () => {
    const msg = "Nothing found for nothingmodel. Looked at: models matching nothingmodel (no answer).";
    const p = load(html, routes(view(), { "/api/barometer/search": () => searchOk([], msg) }));
    await settle();
    search(p, "nothingmodel");
    await settle();
    expect(p.text("hf-results").includes(msg) && p.items("hf-results").length === 0, p.text("hf-results"));
  });

  await check("S6 Clear search removes the section and the lists are as before", async () => {
    const p = load(html, routes(view(), { "/api/barometer/search": () => searchOk([searchRow("Bonsai-8B")]) }));
    await settle();
    const before = p.text("panel-runs");
    search(p, "Bonsai");
    await settle();
    expect(!p.el("hf-results").hidden, "shown");
    p.button("hf-results", "Clear search").click();
    expect(p.el("hf-results").hidden && p.text("hf-results") === "", "the section is gone: " + p.text("hf-results"));
    expect(p.text("panel-runs") === before && !p.el("hf-btn").disabled, "the lists were never touched");
    expect(!p.everything().includes("Bonsai-8B"), "the searched row is not left in a list");
  });

  await check("S7 a stale answer is dropped: Clear search then a new search shows only the latest answer", async () => {
    const waits = [];
    const p = load(html, routes(view(), { "/api/barometer/search": (o) => new Promise((resolve) => waits.push([JSON.parse(o.body).q, resolve])) }));
    await settle();
    search(p, "first");
    await settle();
    expect(waits.length === 1 && p.el("hf-btn").disabled, "the first search is waiting");
    p.button("hf-results", "Clear search").click();      // while it waits
    expect(!p.el("hf-btn").disabled && p.el("hf-results").hidden, "cleared: a new search may start");
    search(p, "second");
    await settle();
    expect(waits.length === 2, "the second search was sent");
    waits[1][1](searchOk([searchRow("Second-Model")], "second answer"));
    await settle();
    waits[0][1](searchOk([searchRow("First-Model")], "first answer"));     // the old one arrives last
    await settle();
    const t = p.text("hf-results");
    expect(t.includes("“second”") && t.includes("Second-Model") && !t.includes("First-Model") && !t.includes("first answer"), "only the latest: " + t);
    expect(!p.el("hf-btn").disabled, "button enabled");
    // The old answer arriving while the new one is still waiting changes nothing either.
    const w2 = [];
    const q = load(html, routes(view(), { "/api/barometer/search": (o) => new Promise((resolve) => w2.push(resolve)) }));
    await settle();
    search(q, "one"); await settle();
    q.button("hf-results", "Clear search").click();
    search(q, "two"); await settle();
    w2[0](searchOk([searchRow("Old-One")]));
    await settle();
    expect(q.el("hf-btn").disabled && q.items("hf-results").length === 0 && q.text("hf-busy").includes("Searching Hugging Face"), "still waiting for the latest: " + q.text("hf-results") + "|" + q.text("hf-busy"));
  });

  await check("S8 Hub text in a search answer is shown as text, never as markup", async () => {
    const evil = '<img src=x onerror="alert(1)">';
    const p = load(html, routes(view(), { "/api/barometer/search": () => searchOk([searchRow(evil, { maker: evil, license: evil })], evil) }));
    await settle();
    search(p, evil);
    await settle();
    expect(p.text("hf-results").includes(evil), p.text("hf-results"));
    const bad = p.created.filter((t) => !["DIV", "SPAN", "UL", "LI", "B", "H2", "H3", "P", "BUTTON", "INPUT", "LABEL", "DETAILS", "SUMMARY", "I", "SECTION", "SVG", "PATH", "OPTION"].includes(t));
    expect(bad.length === 0, "elements made from Hub text: " + bad.join(","));
  });

  // --- The Guard pill in the top bar (ui/_shared/core.js initGuardPill). It is on every page the setup server
  // serves; these scenarios run it on this one. A false "All clear" is the one answer it must never give. ---
  const GUARD_IDLE = { chat: { state: "idle" }, guard: { counts: { alert: 0, warn: 0 }, network: {} } };
  const GUARD_RUNNING = { chat: { state: "running", pid: 7 }, guard: { counts: { alert: 0, warn: 0 }, network: { connections: [] } } };
  const pill = (p) => ({ level: p.el("guard-pill").getAttribute("data-level"), text: p.text("guard-pill"),
    cls: p.el("guard-pill").className });

  await check("G1 the Guard pill says it is checking before the first answer, never all clear", async () => {
    const p = load(html, routes(view()));
    const got = pill(p);
    expect(got.level === "checking" && got.text.includes("Guard: checking"), JSON.stringify(got));
    expect(!/\bgood\b/.test(got.cls), "no green before an answer: " + got.cls);
  });

  await check("G2 a running model with nothing found is the only all clear", async () => {
    const p = load(html, routes(view(), { "/api/guard": GUARD_RUNNING }));
    await settle();
    const got = pill(p);
    expect(got.level === "safe" && got.text.includes("Guard: all clear") && /\bgood\b/.test(got.cls), JSON.stringify(got));
    const idle = load(html, routes(view(), { "/api/guard": GUARD_IDLE }));
    await settle();
    const i = pill(idle);
    expect(i.level === "idle" && i.text.includes("Guard: idle") && !/\bgood\b/.test(i.cls), "no model is idle, not clear: " + JSON.stringify(i));
  });

  await check("G3 alerts, warnings and a connection beyond this computer win over a running model", async () => {
    const cases = [
      [{ chat: { state: "running" }, guard: { counts: { alert: 2, warn: 1 }, network: {} } }, "stop", "Guard: stop", "bad", "2 alerts"],
      [{ chat: { state: "running" }, guard: { counts: { alert: 0, warn: 3 }, network: {} } }, "look", "Guard: take a look", "warn", "3 warnings"],
      [{ chat: { state: "running" }, guard: { counts: {}, network: { connections: [{ verdict: "outside" }] } } }, "stop", "Guard: stop", "bad", "beyond this computer"],
    ];
    for (const [answer, level, words, tone, detail] of cases) {
      const p = load(html, routes(view(), { "/api/guard": answer }));
      await settle();
      const got = pill(p);
      expect(got.level === level && got.text.includes(words) && new RegExp("\\b" + tone + "\\b").test(got.cls), JSON.stringify(got));
      expect((p.el("guard-pill").getAttribute("title") || "").includes(detail), "the detail is in the title: " + p.el("guard-pill").getAttribute("title"));
    }
  });

  await check("G4 a guard that does not answer says so, and an earlier all clear does not stay", async () => {
    let up = true;
    const p = load(html, routes(view(), { "/api/guard": () => (up ? GUARD_RUNNING : { __status: 500, error: "boom" }) }));
    await settle();
    expect(pill(p).level === "safe", JSON.stringify(pill(p)));
    up = false;
    await p.tick();
    const got = pill(p);
    expect(got.level === "lost" && got.text.includes("Guard: no answer") && !/\bgood\b/.test(got.cls), JSON.stringify(got));
  });

  await check("G5 a check still waiting at the next poll is no answer, not the last verdict", async () => {
    let release;
    let first = true;
    const p = load(html, routes(view(), { "/api/guard": () => (first ? (first = false, GUARD_RUNNING) : new Promise((r) => { release = r; })) }));
    await settle();
    expect(pill(p).level === "safe", JSON.stringify(pill(p)));
    await p.tick();                         // the second check starts and hangs
    await p.tick();                         // the poll after it finds it still waiting
    expect(pill(p).level === "lost", "a hung check shows no answer: " + JSON.stringify(pill(p)));
    release(GUARD_IDLE);
    await settle();
    expect(pill(p).level === "idle", "its late answer is shown when it comes: " + JSON.stringify(pill(p)));
  });

  // --- The rail's filters and the panel beside the list (Lemonade's model manager layout, 2026-12-18) ---
  await check("D1 Family and Good for sit in the rail with counts for the open view, and only where the filter bar is", async () => {
    const v = view();
    const p = load(html, routes(v));
    await settle();
    const count = (group, value) => p.el(group).all().find((e) => e.tagName === "BUTTON" && e.getAttribute("data-value") === value).lastChild.textContent;
    const runs = namesIn(p, "panel-runs").length;
    expect(!p.el("rail-filters").hidden && count("family", "") === String(runs), "Any counts the whole view: " + count("family", "") + " of " + runs);
    setFilter(p, { family: "qwen" });
    expect(count("family", "qwen") === String(namesIn(p, "panel-runs").length), "Qwen's count is what choosing it shows");
    expect(count("kind", "") === String(namesIn(p, "panel-runs").length), "Anything counts with the family filter applied");
    for (const t of ["ollama", "changes"]) { p.el("tab-" + t).click(); expect(p.el("rail-filters").hidden, t + " has no rail filters"); }
  });

  await check("D2 choosing a row shows it in the panel: facts, where to get it, and the same download", async () => {
    const v = view();
    const calls = [];
    const p = load(html, routes(v, { "/api/install": (o) => { calls.push(o); return { ok: true }; } }));
    await settle();
    const lis = p.items("panel-runs");
    expect(!p.el("detail").hidden && p.text("detail").includes(nameOf(lis[0])), "the first row is shown when the page opens: " + p.text("detail"));
    const [key, row] = first(v, "ok");
    const li = lis.find((e) => nameOf(e) === row.name);
    const name = li.all().find((e) => e.hasClass && e.hasClass("name"));
    name.onkeydown({ key: "Enter" });
    expect(p.text("detail").includes(row.name) && name.getAttribute("aria-pressed") === "true" && li.hasClass("chosen"), "Enter on the name chooses it");
    expect(lis.filter((e) => e.hasClass("chosen")).length === 1, "one row is marked");
    const repo = ((row.sources || [])[0] || {}).repo || "";
    expect(!repo || p.text("detail").includes(repo), "where to get it: " + p.text("detail"));
    expect(!FORBIDDEN.test(p.text("detail")), p.text("detail"));
    const b = p.el("detail").all().find((e) => e.tagName === "BUTTON" && e.textContent === "Download & test");
    expect(b, "the panel offers the row's download");
    b.click();
    await settle();
    expect(calls.length === 1 && JSON.parse(calls[0].body).id === "offer-" + key, JSON.stringify(calls));
    const big = load(html, routes(view()));
    await settle();
    big.el("tab-trending").click();
    const tooBig = big.items("panel-trending").find((e) => e.textContent.includes("Too big"));
    tooBig.all().find((e) => e.hasClass && e.hasClass("name")).onclick();
    expect(!big.el("detail").all().some((e) => e.tagName === "BUTTON"), "no button in the panel for a row that cannot run");
    big.el("tab-ollama").click();
    expect(big.el("detail").hidden, "Ollama has no panel");
  });

  fake.finish();
})();
