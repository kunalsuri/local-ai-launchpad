// The five pages must look like one product: opens each ui/*/index.html in Chromium (Playwright), every request
// answered by this script, and compares what the shared ui/_shared/ source should make identical: the accent colour,
// the body font, the height of a primary button and the markup of the site header. Prints one JSON line per check:
// {"name", "ok", "detail"}. Driven by tests/test_browser.py (TestSharedLook).
// Usage: node tests/shared_check.js ui
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const UI = process.argv[2];
const PAGES = ["setup", "barometer", "guard", "tasks", "translation"];
const APP = ["setup", "barometer", "guard"];          // the three that carry the Setup / Barometer / Guard links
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
    const out = {
      accent: getComputedStyle(document.documentElement).getPropertyValue("--accent").trim(),
      font: getComputedStyle(document.body).fontFamily,
      primary: Math.round(probe.getBoundingClientRect().height),
      header: clone ? clone.outerHTML.replace(/\s+/g, " ") : "",
      current: header ? [...header.querySelectorAll("[aria-current]")].map((e) => e.textContent.trim()) : [],
    };
    probe.remove();
    return out;
  });
  await ctx.close();
  return got;
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const scheme of ["light", "dark"]) {
      const all = {};
      for (const page of PAGES) all[page] = await measure(browser, page, scheme);
      for (const key of ["accent", "font"]) {
        const seen = new Set(PAGES.map((p) => all[p][key]));
        check(`${scheme}: all five pages share the same ${key}`, seen.size === 1 && !seen.has("") ? "" : JSON.stringify(PAGES.map((p) => [p, all[p][key]])));
      }
      const heights = PAGES.map((p) => [p, all[p].primary]);
      check(`${scheme}: .btn.primary is 42px high on every page`, heights.every(([, h]) => h === 42) ? "" : JSON.stringify(heights));
      const appHeaders = new Set(APP.map((p) => all[p].header));
      check(`${scheme}: setup, barometer and guard have the same header markup`, appHeaders.size === 1 && !appHeaders.has("") ? "" : "the headers differ");
      const soloHeaders = new Set(["tasks", "translation"].map((p) => all[p].header));
      check(`${scheme}: tasks and translation have the same header markup`, soloHeaders.size === 1 && !soloHeaders.has("") ? "" : "the headers differ");
      for (const page of APP) check(`${scheme}: ${page} marks its own link as the current page`, all[page].current.length === 1 && all[page].current[0].toLowerCase().includes(page) ? "" : JSON.stringify(all[page].current));
    }
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})().catch((e) => { console.log(JSON.stringify({ name: "shared_check crashed", ok: false, detail: String(e) })); process.exit(1); });
