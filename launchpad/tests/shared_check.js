// The nine pages must look like one product: opens each ui/*/index.html in Chromium (Playwright), every request
// answered by this script, and compares what the shared ui/_shared/ source should make identical: the accent colour,
// the body font, the height of a primary button, the markup of the site header and, with the real keyboard (Tab), the focus ring of a
// primary button, the active tab, a clickable card and the first nav link. Prints one JSON line per check:
// {"name", "ok", "detail"}. Driven by tests/test_browser.py (TestSharedLook).
// Usage: node tests/shared_check.js ui
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const UI = process.argv[2];
const PAGES = ["setup", "barometer", "guard", "tasks", "translation", "decisions", "ocr", "speech", "blind-test"];
const APP = ["setup", "barometer", "guard", "ocr", "speech", "blind-test"];    // the six that carry the Home / My models / Discover / Labs / Settings / Guard links
const results = [];
const check = (name, detail) => results.push({ name, ok: !detail, detail: detail || "" });

async function measure(browser, page, scheme) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: scheme });
  const p = await ctx.newPage();
  p.setDefaultTimeout(3000);
  const html = fs.readFileSync(path.join(UI, page, "index.html"), "utf8");
  await p.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/") return route.fulfill({ contentType: "text/html", body: html });
    return route.fulfill({ status: 404, body: "" });          // no server behind the page: only the shared look is measured
  });
  await p.goto("http://127.0.0.1:8080/");
  const got = await p.evaluate(() => {
    const probe = document.createElement("button");           // a primary button of the shared kind, wherever the page has one
    probe.className = "btn primary";
    probe.textContent = "Probe";
    document.body.append(probe);
    const header = document.querySelector("header.site-header");
    const clone = header ? header.cloneNode(true) : null;
    if (clone) clone.querySelectorAll("[aria-current]").forEach((e) => e.removeAttribute("aria-current"));
    // The Guard pill's words, tone and tooltip are live status (its first poll may or may not have come back yet), like
    // aria-current: compare where it is and where it links, not what it says now. Its states have their own scenarios.
    const pill = clone && clone.querySelector("#guard-pill");
    if (pill) { ["class", "data-level", "title", "aria-label"].forEach((a) => pill.removeAttribute(a)); pill.textContent = ""; }
    const out = {
      accent: getComputedStyle(document.documentElement).getPropertyValue("--accent").trim(),
      font: getComputedStyle(document.body).fontFamily,
      primary: Math.round(probe.getBoundingClientRect().height),
      header: clone ? clone.outerHTML.replace(/\s+/g, " ") : "",
      current: header ? [...header.querySelectorAll("[aria-current]")].map((e) => e.getAttribute("data-page") || e.textContent.trim()) : [],   // which page it is, not its words
      // The page's frame: how wide its content column is, and whether it opens with its title in a card.
      mainWidth: (() => { const m = document.querySelector("main"); return m ? getComputedStyle(m).maxWidth : ""; })(),
      heroCard: (() => { const f = document.querySelector("main > :not([hidden])"); return !!(f && f.matches(".card") && f.querySelector("h1")); })(),
      // An icon at the start of a .link keeps a gap before the words (the licence links once read "↗Open WebUI License").
      linkGap: (() => {
        const a = document.createElement("a"); a.className = "link"; a.href = "#";
        a.innerHTML = '<svg viewBox="0 0 24 24"><path d="M4 4h4"/></svg>words';
        document.body.append(a);
        const range = document.createRange(); range.selectNodeContents(a.lastChild);
        const gap = range.getBoundingClientRect().left - a.querySelector("svg").getBoundingClientRect().right;
        a.remove();
        return Math.round(gap * 10) / 10;
      })(),
    };
    probe.remove();
    return out;
  });
  await ctx.close();
  return got;
}

// Keyboard focus, as a person without a mouse sees it. A sentinel button comes first, the probes follow, and a real Tab
// key press moves from one to the next, so :focus-visible applies exactly as it does for a user. The probes are the
// shared kinds (.btn.primary, an active .tab in .tabs, a clickable .card) because each page holds some of them only
// after a script has run; the nav link is the page's own.
async function focusRings(browser, page, scheme) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: scheme });
  const p = await ctx.newPage();
  p.setDefaultTimeout(3000);
  const html = fs.readFileSync(path.join(UI, page, "index.html"), "utf8");
  await p.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/") return route.fulfill({ contentType: "text/html", body: html });
    return route.fulfill({ status: 404, body: "" });
  });
  await p.goto("http://127.0.0.1:8080/");
  await p.evaluate(() => {
    const box = document.createElement("div");
    box.id = "focus-probes";
    box.style.cssText = "padding:24px;display:flex;gap:24px;align-items:center;flex-wrap:wrap";
    box.innerHTML = '<button id="fp-sentinel" type="button">sentinel</button>' +
      '<button id="fp-primary" class="btn primary" type="button">Install llama.cpp</button>' +
      '<div class="tabs" id="fp-tabs"><button id="fp-tab" class="tab" type="button" aria-pressed="true">Active tab</button><button class="tab" type="button" aria-pressed="false" tabindex="-1">Other</button></div>' +
      '<div id="fp-card" class="card" tabindex="0">Clickable card</div>' +
      '<button id="fp-tile" class="tile" type="button"><b>Chat</b><span>a use-case card of the setup page (only that page styles .tile)</span></button>';
    document.body.append(box);
  });
  const seen = (sel) => p.evaluate((s) => {
    const el = document.querySelector(s);
    const cs = getComputedStyle(el);
    const probe = document.createElement("i");               // what var(--ring) computes to, to recognise it in box-shadow
    probe.style.boxShadow = "var(--ring)";
    document.body.append(probe);
    const ring = getComputedStyle(probe).boxShadow;
    probe.remove();
    const r = el.getBoundingClientRect();
    const line = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0 && cs.outlineColor !== "rgba(0, 0, 0, 0)";
    const shadow = ring !== "none" && cs.boxShadow.includes(ring);
    const spread = parseFloat((ring.match(/(-?[\d.]+)px(?!.*px)/) || [0, 0])[1]);
    const grow = line ? (parseFloat(cs.outlineOffset) || 0) + (parseFloat(cs.outlineWidth) || 0) : (shadow ? spread : 0);   // how far the ring reaches past the border box
    const within = (box) => r.left - grow >= box.left - 0.5 && r.right + grow <= box.right + 0.5 && r.top - grow >= box.top - 0.5 && r.bottom + grow <= box.bottom + 0.5;
    const nav = el.closest(".site-nav, .tabs");
    return { focused: document.activeElement === el, height: Math.round(r.height), line, shadow, style: cs.outlineStyle, width: cs.outlineWidth, offset: cs.outlineOffset, boxShadow: cs.boxShadow,
      clipped: nav ? !within(nav.getBoundingClientRect()) : false };
  }, sel);
  const out = {};
  await p.focus("#fp-sentinel");
  const primaryBefore = await p.evaluate(() => Math.round(document.querySelector("#fp-primary").getBoundingClientRect().height));
  for (const [name, sel] of [["primary", "#fp-primary"], ["tab", "#fp-tab"], ["card", "#fp-card"], ["tile", "#fp-tile"]]) {
    await p.keyboard.press("Tab");
    out[name] = await seen(sel);
  }
  out.primary.heightBefore = primaryBefore;
  await p.evaluate(() => document.activeElement.blur());
  for (let i = 0; i < 400 && !(await p.evaluate(() => document.activeElement === document.querySelector(".site-nav a"))); i++) await p.keyboard.press("Tab");
  out.nav = (await p.evaluate(() => !!document.querySelector(".site-nav a"))) ? await seen(".site-nav a") : null;
  await ctx.close();
  return out;
}

// Form fields (input, select, textarea) on keyboard focus. In normal mode they keep the soft ring (a box-shadow); in
// Windows High Contrast (forced colours) box-shadow is dropped, so a field must show a real outline instead.
// Probes are injected so every page is measured the same way, whether or not it has a field of that kind at load time.
async function fieldFocus(browser, page, scheme, forced) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: scheme, forcedColors: forced ? "active" : "none" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(3000);
  const html = fs.readFileSync(path.join(UI, page, "index.html"), "utf8");
  await p.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/") return route.fulfill({ contentType: "text/html", body: html });
    return route.fulfill({ status: 404, body: "" });
  });
  await p.goto("http://127.0.0.1:8080/");
  await p.evaluate(() => {
    const box = document.createElement("div");
    box.style.cssText = "padding:24px;display:flex;gap:24px;align-items:center;flex-wrap:wrap";
    box.innerHTML = '<button id="ff-sentinel" type="button">sentinel</button>' +
      '<input id="ff-input" type="text" aria-label="probe input">' +
      '<select id="ff-select" aria-label="probe select"><option>one</option></select>' +
      '<textarea id="ff-textarea" aria-label="probe textarea"></textarea>';
    document.body.prepend(box);
  });
  const out = {};
  await p.focus("#ff-sentinel");
  for (const [name, sel] of [["input", "#ff-input"], ["select", "#ff-select"], ["textarea", "#ff-textarea"]]) {
    await p.keyboard.press("Tab");
    out[name] = await p.evaluate((s) => {
      const el = document.querySelector(s);
      const cs = getComputedStyle(el);
      return { focused: document.activeElement === el, style: cs.outlineStyle, width: parseFloat(cs.outlineWidth) || 0, boxShadow: cs.boxShadow,
        forced: matchMedia("(forced-colors: active)").matches };
    }, sel);
  }
  await ctx.close();
  return out;
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const scheme of ["light", "dark"]) {
      const all = {};
      for (const page of PAGES) all[page] = await measure(browser, page, scheme);
      for (const key of ["accent", "font"]) {
        const seen = new Set(PAGES.map((p) => all[p][key]));
        check(`${scheme}: all nine pages share the same ${key}`, seen.size === 1 && !seen.has("") ? "" : JSON.stringify(PAGES.map((p) => [p, all[p][key]])));
      }
      const heights = PAGES.map((p) => [p, all[p].primary]);
      check(`${scheme}: .btn.primary is 40px high on every page`, heights.every(([, h]) => h === 40) ? "" : JSON.stringify(heights));
      const appHeaders = new Set(APP.map((p) => all[p].header));
      check(`${scheme}: setup, barometer, guard, ocr and speech have the same header markup`, appHeaders.size === 1 && !appHeaders.has("") ? "" : "the headers differ");
      const soloHeaders = new Set(["tasks", "translation", "decisions"].map((p) => all[p].header));
      check(`${scheme}: tasks, translation and decisions have the same header markup`, soloHeaders.size === 1 && !soloHeaders.has("") ? "" : "the headers differ");
      for (const page of PAGES) {
        const rings = await focusRings(browser, page, scheme);
        for (const [name, label] of [["primary", ".btn.primary"], ["tab", "the active .tab"], ["card", "a clickable .card"], ...(page === "setup" ? [["tile", "a use-case .tile"]] : []), ["nav", "the first nav link"]]) {
          const f = rings[name];
          if (!f) { if (name !== "nav" || APP.includes(page)) check(`${scheme}: ${page}: ${label} shows a focus ring on keyboard focus`, "no such element"); continue; }   // tasks and translation have no nav links
          check(`${scheme}: ${page}: ${label} shows a focus ring on keyboard focus`, f.focused && (f.line || f.shadow) ? "" : JSON.stringify(f));
        }
        check(`${scheme}: ${page}: focusing .btn.primary keeps it 40px high`, rings.primary.height === 40 && rings.primary.heightBefore === 40 ? "" : JSON.stringify([rings.primary.heightBefore, rings.primary.height]));
        if (rings.nav) check(`${scheme}: ${page}: the focus ring of the first nav link is not clipped by the nav`, rings.nav.clipped ? JSON.stringify(rings.nav) : "");
        check(`${scheme}: ${page}: the focus ring of a tab is not clipped by its .tabs`, rings.tab.clipped ? JSON.stringify(rings.tab) : "");
      }
      for (const page of PAGES) {
        const fields = await fieldFocus(browser, page, scheme, false);
        for (const [name, f] of Object.entries(fields)) check(`${scheme}: ${page}: a focused ${name} keeps the soft ring (box-shadow)`, f.focused && !f.forced && f.boxShadow !== "none" ? "" : JSON.stringify(f));
      }
      if (scheme === "light") for (const page of PAGES) {
        const fields = await fieldFocus(browser, page, scheme, true);
        for (const [name, f] of Object.entries(fields)) check(`forced colours: ${page}: a focused ${name} shows an outline of at least 2px`, f.focused && f.forced && f.style !== "none" && f.width >= 2 ? "" : JSON.stringify(f));
      }
      const SUB = ["barometer", "guard", "ocr", "speech", "blind-test"];            // the pages beside the setup wizard share one frame
      const widths = new Set(SUB.map((p) => all[p].mainWidth));
      check(`${scheme}: barometer, guard, ocr and speech share one content width`, widths.size === 1 && !widths.has("") && !widths.has("none") ? "" : JSON.stringify(SUB.map((p) => [p, all[p].mainWidth])));
      for (const page of SUB) check(`${scheme}: ${page} opens with its title in a card`, all[page].heroCard ? "" : "the first thing in <main> is not a .card holding the <h1>");
      for (const page of PAGES) check(`${scheme}: ${page}: an icon in a .link keeps a gap before its words`, all[page].linkGap >= 3 ? "" : `gap ${all[page].linkGap}px`);
      for (const page of APP) check(`${scheme}: ${page} marks the active section`, all[page].current.length === 1 && all[page].current[0] === (["speech", "ocr", "blind-test"].includes(page) ? "labs" : page) ? "" : JSON.stringify(all[page].current));
    }
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})().catch((e) => { console.log(JSON.stringify({ name: "shared_check crashed", ok: false, detail: String(e) })); process.exit(1); });
