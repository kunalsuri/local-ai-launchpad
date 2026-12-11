// Runs the real <script> of ui/barometer/index.html against a minimal fake DOM, fake fetch, fake timers and a fake
// location/history, and prints one JSON line per scenario: {"name", "ok", "detail"}.
// Driven by tests/test_ui_server.py (TestPageScript.test_barometer_page_scenarios). The snapshot comes from the real
// barometer.assemble() (tests/barometer_fixture.py).
// Usage: node tests/barometer_harness.js ui/barometer/index.html view.json
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));
const { check, expect, settle } = fake;

// The page's script against the page's markup, with a fake location and history (the page's tabs use the hash).
function load(html, routes, hash = "") {
  const doc = fake.makeDocument(html);
  const timers = fake.fakeTimers();
  const fetch = fake.fakeFetch(routes);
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
    location, setTimeout: timers.setTimeout,
  };
  fake.runScript(html, ctx, "barometer/index.html");
  const TABS = ["overview", "makers", "sources", "ollama", "europe", "mine"];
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
    tick: timers.tick,
  };
}

const clone = (o) => JSON.parse(JSON.stringify(o));

const html = fs.readFileSync(process.argv[2], "utf8");
const BASE = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const STATE = { token: "tok-1", ram_gb: 32, gpu: "", vram_gb: 0 };
const EMPTY = { snapshot: null, age_s: null, age_text: "never", refresh: { state: "idle", message: "" }, budget: 30,
  makers: BASE.makers, extra_accounts: [] };

// The view as the server sends it: every downloadable row carries the id of its offer (utils/ui_server.py barometer_view).
function view(edit) {
  const v = clone(BASE);
  for (const [key, row] of Object.entries(v.snapshot.rows)) if (row.downloadable) row.offer = "offer-" + key;
  if (edit) edit(v);
  return v;
}
const routes = (v, more = {}) => Object.assign({ "/api/barometer": v, "/api/state": STATE }, more);
const FORBIDDEN = /\b(null|undefined|NaN|\[object Object\])\b/;
const first = (v, label) => Object.entries(v.snapshot.rows).find(([, r]) => r.label === label && (label !== "ok" || r.downloadable));

(async () => {
  await check("P1 never refreshed: an explanation and the Refresh button, and nothing is asked of the Hub", async () => {
    const p = load(html, routes(EMPTY));
    await settle();
    expect(p.text("last") === "Never refreshed", p.text("last"));
    expect(p.text("panel-overview").includes("Not refreshed yet") && p.text("panel-overview").includes("Refresh now"), p.text("panel-overview"));
    expect(p.text("panel-overview").includes("about 30 requests"), "it says what a refresh costs: " + p.text("panel-overview"));
    expect(p.el("refresh-btn").textContent === "Refresh now" && !p.el("refresh-btn").disabled, "the button is there and enabled");
    expect(p.calls.every((c) => ["/api/barometer", "/api/state"].includes(c.path) && !c.opts.method), JSON.stringify(p.calls.map((c) => c.path)));
    expect(p.timers.length === 0, "nothing is scheduled: no automatic refresh and no polling");
    for (const t of ["makers", "sources", "ollama", "europe", "mine"]) expect(p.text("panel-" + t).length > 0, t + " says something instead of staying blank");
    expect(p.text("hw").includes("32 GB"), p.text("hw"));
  });

  await check("P2 refresh: click, the button is disabled with progress, the tabs fill, it says updated just now", async () => {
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
    expect(p.text("last") === "Last refresh: just now" || p.text("last").startsWith("Last refresh:"), p.text("last"));
    expect(p.text("progress").includes("Updated just now"), p.text("progress"));
    expect(p.text("panel-overview").includes("Run well here"), p.text("panel-overview"));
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
    expect(!p.el("refresh-btn").disabled && p.text("panel-overview").includes("Run well here"), p.text("progress"));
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
    expect(!p.el("refresh-btn").disabled && p.text("panel-overview").includes("Run well here"), p.text("progress"));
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

  await check("P3 each tab shows its part of one snapshot", async () => {
    const v = view();
    const p = load(html, routes(v));
    await settle();
    const ov = p.text("panel-overview");
    for (const word of ["New models", "Run well here", "Too big here", "No GGUF yet", "Made in Europe", "Top 5 trending", "Biggest movers"])
      expect(ov.includes(word), word + " missing from the overview: " + ov);
    expect(ov.includes("first refresh"), "movers say why there are none: " + ov);
    // By maker: a pill per maker, one maker's newest models.
    const pills = p.buttons("panel-makers").map((b) => b.textContent);
    for (const m of ["Google", "Mistral AI", "Amazon"]) expect(pills.includes(m), m + " pill: " + pills);
    p.button("panel-makers", "Google").click();
    const g = p.text("panel-makers");
    expect(g.includes("gemma-4-12b-it") && g.includes("gemma-4-e2b-it"), g);
    expect(p.button("panel-makers", "Google").getAttribute("aria-pressed") === "true" && p.button("panel-makers", "Amazon").getAttribute("aria-pressed") === "false", "the chosen maker is pressed");
    expect(!g.includes("mistral-small-4"), "only that maker's rows");
    // The quantizers: one card per source.
    const s = p.text("panel-sources");
    for (const word of ["Unsloth: trending", "LM Studio community: trending", "ggml-org: trending", "Qwen3.5-35B-A3B"]) expect(s.includes(word), word + " missing: " + s);
    // Ollama: not checked yet.
    expect(p.text("panel-ollama").includes("Ollama has not been checked yet"), p.text("panel-ollama"));
    // Europe: only European rows.
    const eu = p.items("panel-europe").map((e) => e.textContent).join(" ");
    expect(eu.includes("Mistral") && !eu.includes("gemma") && !eu.includes("qwen3.5"), eu);
    // Fits my computer: the rows that run well, and the slow ones apart.
    const mine = p.text("panel-mine");
    expect(mine.includes("Runs well on this computer") && mine.includes("gemma-4-12b-it") && mine.includes("Runs, but slowly"), mine);
    const wellItems = p.items("panel-mine").filter((e) => e.all().some((x) => x.getAttribute("data-label") === "ok"));
    expect(wellItems.length === Object.values(v.snapshot.rows).filter((r) => r.label === "ok").length, "one item per row that runs well");
  });

  await check("review 12: the overview says which set the counts cover, above the cards", async () => {
    const p = load(html, routes(view()));
    await settle();
    const ov = p.text("panel-overview");
    expect(ov.includes("Counts: the newest models from the makers you follow"), ov);
    expect(ov.indexOf("Counts: the newest models") < ov.indexOf("New models"), "the subtitle comes before the cards: " + ov);
    expect(ov.includes("Top 5 trending with the quantizers"), "the trending card keeps its title");
  });

  await check("review 7: a maker's country says it was not independently checked, and SmolLM carries its caveat", async () => {
    const p = load(html, routes(view()));
    await settle();
    p.button("panel-makers", "Mistral AI").click();
    expect(p.text("panel-makers").includes("country not independently checked"), p.text("panel-makers"));
    expect(p.text("panel-europe").includes("Country not independently checked"), p.text("panel-europe"));
    const smol = p.buttons("panel-makers").find((b) => b.textContent.includes("SmolLM"));
    expect(smol, "SmolLM pill: " + p.buttons("panel-makers").map((b) => b.textContent));
    smol.click();
    expect(p.text("panel-makers").includes("parts of the SmolLM team are in France") || p.text("panel-makers").includes("Parts of the SmolLM team are in France"), p.text("panel-makers"));
  });

  await check("P3 Ollama tab: rows with pulls, an in-page link to the matching row, never a download", async () => {
    const v = view((x) => {
      x.snapshot.ollama = { status: "ok", note: "Read from the Ollama library page.", looked: "ollama.com/library", rows: [
        { name: "gemma4", pulls: 2700000, pulls_text: "2.7M", hf_key: "google/gemma-4-12b-it" },
        { name: "qwen3.5", pulls: 4100000, pulls_text: "4.1M", hf_key: "qwen/qwen3.5-35b-a3b" },
        { name: "ollama-only", pulls: 310000, pulls_text: "310K", hf_key: null }] };
    });
    const p = load(html, routes(v), "#ollama");
    await settle();
    const t = p.text("panel-ollama");
    for (const w of ["gemma4", "2.7M", "qwen3.5", "4.1M", "ollama-only", "310K", "ollama.com/library", "Not found on Hugging Face"]) expect(t.includes(w), w + ": " + t);
    expect(!p.buttons("panel-ollama").some((b) => /Download/.test(b.textContent)), "no download button on Ollama rows");
    expect(p.buttons("panel-ollama").length === 2, "one link per matched row");
    p.button("panel-ollama", "gemma-4-12b-it").click();               // google is a maker with this row in its newest list
    expect(p.location.hash === "#makers", p.location.hash);
    expect(p.el("tab-makers").getAttribute("aria-selected") === "true" && !p.el("panel-makers").hidden, "it moved to the maker tab");
    const row = p.items("panel-makers").find((e) => e.hasClass("here"));
    expect(row && row.textContent.includes("gemma-4-12b-it"), "the matching row is marked");
    expect(p.doc.scrolled === row, "and scrolled to");
    p.back();
    p.button("panel-ollama", "Qwen3.5-35B-A3B").click();              // only in a quantizer list
    expect(p.location.hash === "#sources" && p.items("panel-sources").some((e) => e.hasClass("here")), "a row only in the quantizers' lists is found there");
  });

  await check("P3 Ollama tab: a page that could not be read says so", async () => {
    for (const status of ["unread", "offline", "off"]) {
      const v = view((x) => { x.snapshot.ollama = { status, note: "NOTE-" + status, looked: "ollama.com/library", rows: [] }; });
      const p = load(html, routes(v), "#ollama");
      await settle();
      expect(p.text("panel-ollama").includes("NOTE-" + status), status + ": " + p.text("panel-ollama"));
      expect(!p.text("panel-ollama").includes("has not been checked yet"), "it was checked: " + status);
    }
  });

  await check("P4 every row has exactly one label, in words as well as an icon", async () => {
    const v = view();
    const p = load(html, routes(v));
    await settle();
    const words = { ok: "Runs well", slow: "Slow", big: "Too big", nogguf: "No GGUF yet" };   // the icon is an SVG next to the words, never an emoji
    let seen = 0;
    const codes = new Set();
    for (const id of ["overview", "makers", "sources", "europe", "mine"]) {
      for (const li of p.items("panel-" + id)) {
        const labs = li.all().filter((e) => e.hasClass("pill") && e.getAttribute("data-label"));
        if (!labs.length) continue;                          // a mover line has no row label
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
    for (const c of ["ok", "slow", "big"]) expect(codes.has(c), "the fixture shows " + c + ": " + [...codes]);
    p.button("panel-makers", "Amazon").click();
    expect(p.text("panel-makers").includes("No GGUF yet"), p.text("panel-makers"));
    const lg = p.text("legend");
    for (const w of ["Runs well here", "Runs, but slowly", "Too big here", "No GGUF yet", "SHA-256", "accept the licence first", "needs a newer llama.cpp", "file size not listed"]) expect(lg.includes(w), "legend " + w);
    expect(!/[\u{1F000}-\u{1FAFF}☀-➿⬀-⯿️]/u.test(html), "no emoji anywhere in the page: the symbols are SVG");
    const gated = Object.values(v.snapshot.rows).find((r) => r.label === "gated");
    expect(gated && p.text("panel-sources").includes("Licence first"), "a gated row says so in words");
  });

  await check("P5 a model that is too big is shown, with what it needs and what you have", async () => {
    const v = view();
    const p = load(html, routes(v));
    await settle();
    const [, row] = first(v, "big");
    const li = p.items("panel-sources").find((e) => e.textContent.includes(row.name));
    expect(li, "the too-big row is on screen");
    expect(li.textContent.includes("Too big") && li.textContent.includes("Needs 22 GB, you have 19 GB"), li.textContent);
    expect(!li.all().some((e) => e.tagName === "BUTTON"), "no button on it");
  });

  await check("P6 Download & test only for a downloadable row that runs; the reason is shown otherwise", async () => {
    const v = view();
    const calls = [];
    const p = load(html, routes(v, { "/api/install": (o) => { calls.push(o); return { ok: true }; } }));
    await settle();
    const [key, row] = first(v, "ok");
    const mine = p.items("panel-mine");
    const li = mine.find((e) => e.textContent.includes(row.name));
    const btn = li.all().find((e) => e.tagName === "BUTTON");
    expect(btn && btn.textContent === "Download & test" && btn.getAttribute("aria-label").includes(row.name), "button on the downloadable row that runs well");
    const plain = mine.find((e) => e.textContent.includes("Ministral-3-8B-Instruct"));
    expect(plain && !plain.all().some((e) => e.tagName === "BUTTON") && plain.textContent.includes("Not offered here"), "no checksum: reason, no button: " + (plain && plain.textContent));
    for (const li2 of [...p.items("panel-sources"), ...p.items("panel-europe")]) {
      const name = li2.textContent;
      const r = Object.values(v.snapshot.rows).find((x) => name.includes(x.name));
      if (r && !(r.downloadable && (r.label === "ok" || r.label === "slow"))) expect(!li2.all().some((e) => e.tagName === "BUTTON"), "button on " + name);
    }
    btn.click();
    await settle();
    expect(calls.length === 1 && calls[0].method === "POST" && JSON.parse(calls[0].body).id === "offer-" + key, JSON.stringify(calls));
    expect(calls[0].headers["X-LP-Token"] === "tok-1", "the page token is sent");
    expect(p.location.href === "/", "it goes to the setup page, where the download runs: " + p.location.href);
    // The server refuses (another download is running): said, and the button is usable again.
    const q = load(html, routes(v, { "/api/install": () => ({ __status: 409, error: "Another download is running." }) }));
    await settle();
    const b2 = q.items("panel-mine").find((e) => e.textContent.includes(row.name)).all().find((e) => e.tagName === "BUTTON");
    b2.click();
    await settle();
    expect(q.text("progress").includes("Another download is running.") && !b2.disabled && q.location.href !== "/", q.text("progress"));
    // Defensive: no offer id, or a label that does not run, means no button even if the flag says downloadable.
    const odd = view((x) => { for (const r of Object.values(x.snapshot.rows)) delete r.offer; const b = x.snapshot.rows["mistralai/ministral-3-8b-instruct"]; b.label = "big"; b.downloadable = true; b.offer = "x"; });
    const o = load(html, routes(odd));
    await settle();
    expect(![...o.items("panel-mine"), ...o.items("panel-europe")].some((e) => e.all().some((b) => b.tagName === "BUTTON" && b.textContent === "Download & test")), "no button without an offer or for a too-big row");
  });

  await check("P7 offline and partial: the banner says what is missing, and the snapshot and its age stay", async () => {
    const v = view((x) => {
      x.age_s = 10800; x.age_text = "3 hours";
      x.refresh = { state: "offline", message: "No answer from Hugging Face. Showing the snapshot from 3 hours ago." };
      x.snapshot.status.lists["maker:Google"] = { ok: false, why: "no answer from Hugging Face", count: 0, stale: true };
      x.snapshot.status.lists["source:unsloth"] = { ok: false, why: "request budget used up", count: 0 };
      x.snapshot.status.details_wanted = 9; x.snapshot.status.details_fetched = 4;
      x.snapshot.status.notes = ["someone/x: tags is not a list, ignored"];
    });
    const p = load(html, routes(v));
    await settle();
    expect(!p.el("banner").hidden, "banner shown");
    const b = p.text("banner");
    for (const w of ["No answer from Hugging Face. Showing the snapshot from 3 hours ago.", "Google: no answer from Hugging Face (showing the earlier answer)",
      "unsloth: request budget used up", "4 of 9", "1 Hub entry skipped", "tags is not a list"]) expect(b.includes(w), w + " missing: " + b);
    expect(p.text("last") === "Last refresh: 3 hours ago", p.text("last"));
    expect(p.text("panel-overview").includes("Run well here"), "the saved snapshot is still shown");
    // Offline with nothing saved yet.
    const none = load(html, routes(Object.assign(clone(EMPTY), { refresh: { state: "offline", message: "No answer from Hugging Face. There is no saved snapshot yet." } })));
    await settle();
    expect(!none.el("banner").hidden && none.text("banner").includes("no saved snapshot yet") && none.text("last") === "Never refreshed", none.text("banner"));
    // A clean snapshot has no banner.
    const clean = load(html, routes(view((x) => { x.snapshot.status.details_wanted = 3; x.snapshot.status.details_fetched = 3; })));
    await settle();
    expect(clean.el("banner").hidden, "no banner when nothing is wrong");
    // The setup page's server is gone.
    const gone = load(html, { "/api/barometer": new Error("down") });
    await settle();
    expect(gone.text("progress").includes("Could not reach the setup page's server"), gone.text("progress"));
    // A refresh that ends offline shows the banner.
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
    // Refresh pressed with nothing saved, and it ends offline.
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
    // The same with a saved snapshot, an error state and a different message.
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
    // A refresh that works still reports its message in the progress line, and the banner is not shown for it.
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

  await check("P7c after a failed first refresh the Overview does not say 'Not refreshed yet' as if nothing was tried", async () => {
    const msg = "No answer from Hugging Face. There is no saved snapshot yet.";
    const p = load(html, routes(Object.assign(clone(EMPTY), { refresh: { state: "offline", message: msg } })));
    await settle();
    const ov = p.text("panel-overview");
    expect(!ov.includes("Not refreshed yet"), "overview: " + ov);
    expect(ov.includes("Refresh now"), "the Overview still points at the button: " + ov);
    expect(p.text("banner").includes(msg), "the banner has the message");
    // Never tried: the first-run wording stays.
    const n = load(html, routes(EMPTY));
    await settle();
    expect(n.text("panel-overview").includes("Not refreshed yet"), n.text("panel-overview"));
  });

  await check("P8 text from the Hub is shown as text, never as markup", async () => {
    const evil = '<img src=x onerror="alert(1)">';
    const script = "</script><script>bad()</script>";
    const v = view((x) => {
      for (const [k, r] of Object.entries(x.snapshot.rows)) {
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
    for (const t of ["makers", "sources", "ollama", "europe", "mine"]) { p.el("tab-" + t).click(); }
    expect(p.text("panel-mine").includes(evil + " model"), "the name is on screen literally: " + p.text("panel-mine"));
    expect(p.text("panel-ollama").includes(evil), "ollama text is literal");
    expect(p.text("banner").includes(evil), "banner text is literal");
    expect(p.text("panel-overview").includes(evil), "movers text is literal");
    const bad = p.created.filter((t) => !["DIV", "SPAN", "UL", "LI", "B", "H2", "H3", "P", "BUTTON", "INPUT", "LABEL", "DETAILS", "SUMMARY", "I", "SECTION", "SVG", "PATH"].includes(t));   // SVG and PATH: the label icons, fixed shapes
    expect(bad.length === 0, "elements made from Hub text: " + bad.join(","));
    // A server error message with markup is shown as text too.
    const q = load(html, routes(EMPTY, { "/api/barometer/refresh": () => ({ __status: 500, error: evil }) }));
    await settle();
    q.el("refresh-btn").click();
    await settle();
    expect(q.text("progress").includes(evil), q.text("progress"));
  });

  await check("P9 tabs: an ARIA tablist, arrow keys, #europe deep link, Back and Forward", async () => {
    const p = load(html, routes(view()), "#europe");
    await settle();
    expect(p.el("tabs").getAttribute("role") === "tablist", "tablist");
    const sel = () => p.tabs().filter((t) => t.getAttribute("aria-selected") === "true").map((t) => t.id);
    for (const t of p.tabs()) {
      expect(t.getAttribute("role") === "tab" && p.el(t.getAttribute("aria-controls")).getAttribute("aria-labelledby") === t.id, "tab/panel pair " + t.id);
      expect(p.el(t.getAttribute("aria-controls")).getAttribute("role") === "tabpanel", "panel role");
    }
    expect(sel().join() === "tab-europe" && !p.el("panel-europe").hidden && p.el("panel-overview").hidden, "deep link opens Europe: " + sel());
    expect(p.el("tab-europe").getAttribute("tabindex") === "0" && p.el("tab-mine").getAttribute("tabindex") === "-1", "one tab stop");
    expect(p.el("tab-europe").key("ArrowRight") && p.location.hash === "#mine" && sel().join() === "tab-mine" && p.doc.activeElement === p.el("tab-mine"), "ArrowRight moves and focuses: " + p.location.hash);
    p.el("tab-mine").key("ArrowRight");
    expect(sel().join() === "tab-overview" && p.location.hash === "#overview", "wraps to the first: " + sel());
    p.el("tab-overview").key("ArrowLeft");
    expect(sel().join() === "tab-mine", "wraps to the last");
    p.el("tab-mine").key("Home");
    expect(sel().join() === "tab-overview", "Home");
    p.el("tab-overview").key("End");
    expect(sel().join() === "tab-mine", "End");
    expect(!p.el("tab-mine").key("a"), "other keys are left alone");
    p.el("tab-ollama").click();
    expect(p.location.hash === "#ollama" && sel().join() === "tab-ollama", "click");
    p.back();
    expect(sel().join() === "tab-mine" && !p.el("panel-mine").hidden && p.el("panel-ollama").hidden, "Back: " + sel() + " " + p.location.hash);
    p.back(); p.back();
    expect(sel().join() === "tab-mine", "Back again: " + sel());
    p.forward();
    expect(sel().join() === "tab-overview", "Forward: " + sel());
    for (const bad of ["#nonsense", "", "#__proto__"]) {
      const q = load(html, routes(view()), bad);
      await settle();
      expect(q.tabs().filter((t) => t.getAttribute("aria-selected") === "true").map((t) => t.id).join() === "tab-overview", "unknown address opens Overview: " + bad);
    }
    // The tab is chosen before the data arrives: a deep link does not flash the overview.
    const slow = load(html, { "/api/barometer": () => new Promise(() => {}) , "/api/state": STATE }, "#mine");
    expect(!slow.el("panel-mine").hidden && slow.el("panel-overview").hidden, "deep link shows its tab at once");
  });

  await check("P12 the licence is shown when the snapshot has one, and nothing is shown (or invented) when it has not", async () => {
    const withLicence = load(html, routes(view((x) => { for (const r of Object.values(x.snapshot.rows)) r.license = "apache-2.0"; })));
    await settle();
    withLicence.el("tab-mine").click();
    expect(withLicence.text("panel-mine").includes("Licence: apache-2.0"), "the licence is on a card: " + withLicence.text("panel-mine").slice(0, 300));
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
      { snapshot: { rows: { a: {}, b: null, c: "text", d: { name: 5, label: 7, best: null, sources: "x", created: 9, downloadable: "yes", text: null } },
        lists: { "source:unsloth": ["a", "b", "c", "d", "zzz", null, 5], "maker:Nobody": "no" }, makers: { Nobody: {}, Odd: { top: ["a", "d", "q"], looked: [null, 3], note: 7, source: null } },
        overview: { new: "many", ok: null }, movers: { available: true, up: [{}, null, { name: null, from: "x", to: undefined }], down: "no", new: [5], gone: [{ list: 4 }] },
        status: { lists: { "maker:A": null, "maker:B": { ok: false }, "source:x": 7 }, details_wanted: "9", details_fetched: null, notes: [null, 5, "ok"] },
        ollama: { status: "ok", rows: [null, 5, { name: null, pulls: "x", hf_key: 4 }, { name: "n", hf_key: "missing/key" }], note: null, looked: null } },
        makers: [null, { name: null }, { name: "Odd" }], extra_accounts: [null, 3, "x"], age_text: null, refresh: null },
      Object.assign(view(), { refresh: { state: "error", message: null } }),
      Object.assign(view((x) => { for (const r of Object.values(x.snapshot.rows)) { r.best = null; r.created = ""; r.sources = []; r.maker = null; r.text = ""; r.europe_text = undefined; r.license = null; } }), { age_text: "" }),
      view((x) => { for (const r of Object.values(x.snapshot.rows)) r.license = 5; }),
    ];
    for (const [i, v] of weird.entries()) {
      for (const hash of ["", "#makers", "#ollama"]) {
        const p = load(html, routes(v), hash);
        await settle();
        for (const t of p.tabs()) t.click();
        const all = p.everything();
        const m = FORBIDDEN.exec(all);
        expect(!m, "case " + i + " " + hash + " shows " + (m && m[0]) + " in: " + (m && all.slice(Math.max(0, m.index - 60), m.index + 40)));
      }
    }
  });

  await check("P11 a list made for other hardware says so once, above the cards; the same list on this machine does not", async () => {
    const line = "This list was made for different hardware. Refresh to update it.";
    const stale = view((x) => { x.stale_hw = true; });
    const p = load(html, routes(stale));
    await settle();
    const over = p.text("panel-overview");
    expect(over.includes(line), "the stale line is on the Overview: " + over.slice(0, 200));
    expect(over.split(line).length === 2, "said once, not once per tab");
    expect(over.indexOf(line) < over.indexOf("New models"), "above the cards");
    const fresh = load(html, routes(view()));
    await settle();
    expect(!fresh.text("panel-overview").includes(line), "no stale line for the same hardware");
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

  fake.finish();
})();
