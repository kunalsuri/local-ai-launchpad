// Runs the real ui/_shared/core.js with the real page header against the fake DOM: the design button, the theme button,
// the ?design= and ?theme= link, a reload, blocked storage. One JSON line per scenario: {"name", "ok", "detail"}.
// Driven by tests/test_ui_server.py (TestPageScript). Usage: node tests/pages/look_harness.js ui/_shared
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));
const { expect } = fake;

const SHARED = process.argv[2];
const read = (name) => fs.readFileSync(path.join(SHARED, name), "utf8");

// One visit of a page. `store` is the browser's storage, kept between visits as a browser keeps it.
function visit(address, { store = new Map(), blocked = false, header = "header-app.html" } = {}) {
  const html = `<html><body>${read(header)}<main id="main"></main><script>${read("core.js")}\ninitLook();\nthis.lookLink = lookLink;</script></body></html>`;
  const document = fake.makeDocument(html);
  const url = new URL(address, "http://127.0.0.1:8765");
  const location = { pathname: url.pathname, search: url.search, hash: url.hash };
  const attrs = new Map(), heard = {};
  Object.assign(location, { origin: url.origin });
  document.addEventListener = (type, f) => { (heard[type] = heard[type] || []).push(f); };
  document.documentElement = { setAttribute: (k, v) => attrs.set(k, v), removeAttribute: (k) => attrs.delete(k) };
  const use = () => { if (blocked) throw new Error("SecurityError"); };
  const asked = [];
  const ctx = {
    document, location, console, setTimeout: fake.fakeTimers().setTimeout,
    navigator: {}, window: {},
    history: { replaceState(_s, _t, to) { const u = new URL(to, url); Object.assign(location, { pathname: u.pathname, search: u.search, hash: u.hash }); } },
    localStorage: { getItem(k) { use(); return store.has(k) ? store.get(k) : null; }, setItem(k, v) { use(); store.set(k, String(v)); } },
    fetch: async (to, opts) => { asked.push([to, opts]); return { ok: true, status: 200, json: async () => ({ token: "T" }) }; },
  };
  fake.runScript(html, ctx, "core.js");
  const el = (id) => document.getElementById(id);
  // A press on a link: `marks` are the selectors it matches. Returns the address the browser then opens.
  const press = (href, marks) => {
    const a = { href, closest: (sel) => (sel.split(",").some((s) => marks.includes(s.trim())) ? a : null) };
    for (const f of heard.click || []) f({ target: a });
    return a.href;
  };
  return { store, press, location, asked, el, lookLink: ctx.lookLink, look: () => [attrs.get("data-design") || "console", attrs.get("data-theme") || "system"].join("/") };
}
const click = (v, id) => v.el(id).onclick();

const SCENARIOS = {
  "a first visit has the default design and follows the system"() {
    const v = visit("/");
    expect(v.look() === "console/system", v.look());
    expect(v.el("design-label").textContent === "Console", v.el("design-label").textContent);
  },
  "the button goes to the other design and back, and says so"() {
    const v = visit("/");
    click(v, "design-btn");
    expect(v.look() === "studio/system", v.look());
    expect(v.el("design-label").textContent === "Studio", "the label");
    expect(/Studio/.test(v.el("design-btn").getAttribute("aria-label")), "the name for a screen reader");
    click(v, "design-btn");
    expect(v.look() === "console/system", v.look());
  },
  "the choice stays on the next page"() {
    const first = visit("/");
    click(first, "design-btn");
    expect(visit("/guard", { store: first.store }).look() === "studio/system", "lost");
  },
  "a link chooses the design and the theme"() {
    const v = visit("/?design=studio&theme=dark");
    expect(v.look() === "studio/dark", v.look());
    expect(v.el("theme-label").textContent === "Dark", "the theme label");
  },
  "the link's choice leaves the address, so the button still wins after a reload"() {
    const v = visit("/?design=studio&x=1#models");
    expect(v.location.search === "?x=1" && v.location.hash === "#models", v.location.search + v.location.hash);
    click(v, "design-btn");
    const again = visit(v.location.pathname + v.location.search, { store: v.store });
    expect(again.look() === "console/system", again.look());
  },
  async "the link works beside the one-time code"() {
    const v = visit("/?code=C.1&design=studio#settings");
    await fake.settle();
    expect(v.look() === "studio/system", v.look());
    expect(v.location.search === "" && v.location.hash === "#settings", v.location.search + v.location.hash);
    expect(v.asked[0][1].headers["X-LP-Code"] === "C.1", "the code is not sent");
  },
  "an unknown design or theme changes nothing"() {
    const store = new Map([["lp_design", "studio"], ["lp_theme", "dark"]]);
    for (const bad of ["neon", "constructor", "%E0%A4%A", ""]) {
      const v = visit(`/?design=${bad}&theme=${bad}`, { store });
      expect(v.look() === "studio/dark", `${bad}: ${v.look()}`);
    }
    expect(visit("/", { store: new Map([["lp_design", "toString"]]) }).look() === "console/system", "a broken stored name");
  },
  "blocked storage still changes the design on this page"() {
    const v = visit("/", { blocked: true });
    click(v, "design-btn");
    expect(v.look() === "studio/system", v.look());
  },
  "the chat pages' header has the switch too"() {
    const v = visit("/", { header: "header-solo.html" });
    click(v, "design-btn");
    expect(v.look() === "studio/system", v.look());
  },
  "a link to a page on another port carries the look"() {
    const v = visit("/?design=studio&theme=dark");
    const to = v.lookLink("http://127.0.0.1:8081/");
    expect(to === "http://127.0.0.1:8081/?design=studio&theme=dark", to);
    expect(v.lookLink("") === "", "no address stays no address");
    expect(v.press("http://127.0.0.1:8081/tasks/", ["a[data-look]"]) === "http://127.0.0.1:8081/tasks/?design=studio&theme=dark", "a marked link");
    expect(v.press("https://huggingface.co/x", []) === "https://huggingface.co/x", "another site's link changes");
  },
  "the top bar of a chat page takes the look back to Launchpad, and keeps the #part"() {
    const v = visit("http://127.0.0.1:8081/tasks/?design=studio&theme=dark");
    const to = v.press("http://127.0.0.1:8765/#models", ["#page-links a"]);
    expect(to === "http://127.0.0.1:8765/?design=studio&theme=dark#models", to);
  },
  "the top bar on the same port keeps its addresses, so a press does not load the page again"() {
    const v = visit("/?design=studio");
    const to = v.press("http://127.0.0.1:8765/#models", ["#page-links a"]);
    expect(to === "http://127.0.0.1:8765/#models", to);
  },
};

(async () => { await fake.runAll(SCENARIOS); fake.finish(); })();
