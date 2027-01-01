// The fake browser shared by the Node harnesses (page_harness.js, guard_harness.js, barometer_harness.js,
// subpages_harness.js). A page's real <script> runs in a vm sandbox against a small DOM built from the page's real
// markup, a fake fetch and fake timers. Each harness keeps its own page-specific stubs (clipboard, localStorage,
// history, location) and its own scenarios; everything else lives here.
//
// Exports:
//   El, Text                    the element and text-node classes (the DOM subset the pages use)
//   makeDocument(html, opts)    a document whose tree is the page's markup (scripts and styles skipped)
//   ids(html)                   Map of every element with an id in the markup (the full tree, nested too)
//   scriptOf(html)              the body of the first <script ...> tag (attributes such as a nonce are allowed)
//   runScript(html, ctx, name)  runs that script in the sandbox ctx
//   fakeFetch(routes, opts)     fetch over a route map or a route function; {__status}, {__reject}, {__badjson}
//   fakeTimers()                setTimeout with advance(ms) (virtual clock) and tick() (run what is pending now)
//   settle(n)                   lets pending promises finish
//   check, expect, runAll, finish   the scenario runner: one JSON line per scenario, exit code 0 only if all pass
//
// A scenario fails by throwing (expect) or by returning a non-empty message.
"use strict";
const vm = require("vm");

// Tags that never have children, and tags written as self-closing (<path ... />).
const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"]);
const ATTR = /([^\s"'>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g;

class Text {
  constructor(text) { this.nodeType = 3; this.parent = null; this.data = String(text); }
  get textContent() { return this.data; }
  set textContent(v) { this.data = String(v); }
}

// Like the DOM: assigning textContent throws away every child, and reading it gives all the text below.
// A <select> loses its options, so its value is empty until the next <option> is appended.
class El {
  constructor(tag = "div", doc = null) {
    this.tagName = String(tag).toUpperCase();
    this.nodeType = 1;
    this.doc = doc;
    this.parent = null;
    this.children = [];
    this.id = "";
    this.className = "";
    this.attrs = {};
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.title = "";
    this.placeholder = "";
    this.style = {};
    this.scrollHeight = 40;
    this.scrollTop = 0;
    this.handlers = {};
    this.onclick = null;
    this.onchange = null;
    this.oninput = null;
    this.onkeydown = null;
    this._html = "";
    this.classList = {
      add: (...c) => { this.className = [...new Set([...this.names(), ...c])].join(" "); },
      remove: (...c) => { this.className = this.names().filter((n) => !c.includes(n)).join(" "); },
      toggle: (c, on) => { const want = on === undefined ? !this.names().includes(c) : !!on; (want ? this.classList.add : this.classList.remove)(c); return want; },
      contains: (c) => this.names().includes(c),
    };
  }
  names() { return this.className.split(/\s+/).filter(Boolean); }
  hasClass(c) { return this.names().includes(c); }
  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  set textContent(v) {
    for (const c of this.children) c.parent = null;
    const s = v == null ? "" : String(v);
    this.children = s === "" ? [] : [new Text(s)];
    this.children[0] && (this.children[0].parent = this);
    if (this.tagName === "SELECT") this.value = "";
  }
  get firstChild() { return this.children[0] || null; }
  get lastChild() { return this.children[this.children.length - 1] || null; }
  get childNodes() { return this.children; }
  // Stored only: markup written this way is not parsed. A harness that must not do this sets allowInnerHTML false.
  get innerHTML() { return this._html; }
  set innerHTML(v) {
    if (this.doc && !this.doc.allowInnerHTML) throw new Error("innerHTML is never used for Hub text: " + String(v).slice(0, 40));
    this._html = String(v);
  }
  appendChild(child) {
    const node = toNode(child);
    detach(node);
    node.parent = this;
    this.children.push(node);
    if (this.tagName === "SELECT" && node.tagName === "OPTION" && !this.value) this.value = node.value;
    return node;
  }
  append(...kids) { for (const k of kids) this.appendChild(k); }
  prepend(...kids) { const old = this.children.splice(0); this.append(...kids); this.children.push(...old); }
  replaceChildren(...kids) { for (const c of this.children) c.parent = null; this.children = []; this.append(...kids); }
  remove() { detach(this); }
  contains(target) {
    if (target === this) return true;
    return this.children.some((c) => c instanceof El && c.contains(target));
  }
  setAttribute(k, v) {
    if (k === "class") this.className = String(v);
    else if (k === "id") this.id = String(v);
    else if (k === "hidden") this.hidden = true;
    else this.attrs[k] = String(v);
  }
  getAttribute(k) {
    if (k === "class") return this.className || null;
    if (k === "id") return this.id || null;
    if (k === "hidden") return this.hidden ? "" : null;
    return k in this.attrs ? this.attrs[k] : null;
  }
  removeAttribute(k) {
    if (k === "hidden") this.hidden = false;
    else if (k === "class") this.className = "";
    else delete this.attrs[k];
  }
  addEventListener(ev, fn) { (this.handlers[ev] = this.handlers[ev] || []).push(fn); }
  // A click reaches onclick and every listener added with addEventListener; a disabled control ignores it.
  click() {
    if (this.disabled) return;
    const ev = { type: "click", target: this, currentTarget: this, preventDefault() {}, stopPropagation() {} };
    if (this.onclick) this.onclick(ev);
    for (const fn of this.handlers.click || []) fn(ev);
  }
  // Returns true when a key handler called preventDefault.
  key(k) {
    let stopped = false;
    const ev = { key: k, target: this, preventDefault() { stopped = true; }, stopPropagation() {} };
    if (this.onkeydown) this.onkeydown(ev);
    for (const fn of this.handlers.keydown || []) fn(ev);
    return stopped;
  }
  focus() { if (this.doc) this.doc.activeElement = this; }
  blur() { if (this.doc && this.doc.activeElement === this) this.doc.activeElement = null; }
  select() {}
  scrollIntoView() { if (this.doc) this.doc.scrolled = this; }
  querySelector(sel) { return selectAll(this, sel)[0] || null; }
  querySelectorAll(sel) { return selectAll(this, sel); }
  // Every element below this one, in document order (text nodes are left out).
  all() { return descendants(this); }
  // The text of this element with a space between its pieces, so separate blocks read as separate words
  // ("Start it with: ollama serve"). textContent gives the same text with no spaces.
  text() { return this.children.map((c) => (c instanceof El ? c.text() : c.textContent)).join(" "); }
}

function toNode(x) {
  return x && typeof x === "object" && "nodeType" in x ? x : new Text(String(x));
}
function detach(node) {
  if (node.parent) { node.parent.children = node.parent.children.filter((c) => c !== node); node.parent = null; }
}
function descendants(node) {
  return node.children.flatMap((c) => (c instanceof El ? [c, ...descendants(c)] : []));
}

// One compound selector: an optional tag, then #id and .class parts. Enough for the pages' own queries.
function matches(el, compound) {
  const m = /^([a-zA-Z][\w-]*)?((?:[#.][\w-]+)*)$/.exec(compound);
  if (!m) throw new Error("selector not supported by fake_dom.js: " + compound);
  if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
  for (const part of m[2].match(/[#.][\w-]+/g) || []) {
    if (part[0] === "#" ? el.id !== part.slice(1) : !el.hasClass(part.slice(1))) return false;
  }
  return true;
}
// Descendants of root that match the last compound, with the earlier ones matching ancestors in order ("#tasks button").
function selectAll(root, selector) {
  const parts = String(selector).trim().split(/\s+/);
  const last = parts[parts.length - 1];
  return descendants(root).filter((el) => {
    if (!matches(el, last)) return false;
    let i = parts.length - 2;
    for (let a = el.parent; a && a !== root && i >= 0; a = a.parent) if (matches(a, parts[i])) i--;
    return i < 0;
  });
}

function stripNoise(html) {
  return html
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/(<script\b[^>]*>)[\s\S]*?(<\/script>)/gi, "$1$2")
    .replace(/(<style\b[^>]*>)[\s\S]*?(<\/style>)/gi, "$1$2");
}

function parseInto(markup, root, doc) {
  const stack = [root];
  for (const m of markup.matchAll(/<(\/?)([a-zA-Z][\w-]*)([^>]*)>|([^<]+)/g)) {
    const top = stack[stack.length - 1];
    if (m[4] !== undefined) {
      if (m[4].trim()) top.appendChild(new Text(m[4].replace(/\s+/g, " ")));
      continue;
    }
    const tag = m[2].toLowerCase();
    if (m[1]) {
      for (let i = stack.length - 1; i > 0; i--) if (stack[i].tagName === tag.toUpperCase()) { stack.length = i; break; }
      continue;
    }
    const el = new El(tag, doc);
    for (const a of m[3].matchAll(ATTR)) {
      const value = a[2] ?? a[3] ?? a[4] ?? "";
      if (a[1] === "disabled") el.disabled = true;
      else if (a[1] === "value") el.value = value;
      else el.setAttribute(a[1], value);
    }
    top.appendChild(el);
    if (!VOID.has(tag) && !/\/\s*$/.test(m[3])) stack.push(el);
  }
  return root;
}

// A document whose body holds the markup of html. allowInnerHTML: false (the default) makes innerHTML throw.
// Elements made with createElement are recorded in doc.created (their tag names), so a test can see what was made.
function makeDocument(html = "", { allowInnerHTML = false } = {}) {
  const doc = { activeElement: null, scrolled: null, allowInnerHTML, listeners: {}, created: [] };
  doc.body = new El("body", doc);
  doc.documentElement = new El("html", doc);
  parseInto(stripNoise(html), doc.body, doc);
  doc.getElementById = (id) => descendants(doc.body).find((e) => e.id === id) || null;
  doc.querySelector = (sel) => doc.body.querySelector(sel);
  doc.querySelectorAll = (sel) => doc.body.querySelectorAll(sel);
  doc.createElement = (tag) => { const e = new El(tag, doc); doc.created.push(e.tagName); return e; };
  doc.createElementNS = (_ns, tag) => doc.createElement(tag);
  doc.createTextNode = (t) => new Text(t);
  doc.addEventListener = (ev, fn) => { (doc.listeners[ev] = doc.listeners[ev] || []).push(fn); };
  return doc;
}

function ids(html) {
  const doc = makeDocument(html);
  return new Map(descendants(doc.body).filter((e) => e.id).map((e) => [e.id, e]));
}

// The script of the page: from the first <script ...> tag to the next </script>. Its text is left as it is.
function scriptOf(html) {
  const open = /<script\b[^>]*>/i.exec(html);
  if (!open) throw new Error("the page has no <script>");
  const end = html.indexOf("</script>", open.index + open[0].length);
  if (end < 0) throw new Error("the page's <script> is not closed");
  return html.slice(open.index + open[0].length, end);
}

function runScript(html, ctx, filename = "page.html") {
  vm.createContext(ctx);
  vm.runInContext(scriptOf(html), ctx, { filename });
}

const settle = async (n = 25) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };

// routes: an object keyed by path (or full URL), or a function (path, opts, url). A value may be a function
// (opts, url), a Promise, or a body. An Error or undefined answer is a failed request: thrown, or a 404 when
// missing is "404". {__status} sets the status, {__reject} makes the request fail, {__badjson} makes json() throw.
function fakeFetch(routes, { missing = "throw" } = {}) {
  const calls = [];
  const fetch = async (url, opts = {}) => {
    calls.push({ path: url, opts });
    const path = url.split("?")[0];
    let answer;
    if (typeof routes === "function") answer = routes(path, opts, url);
    else {
      const route = url in routes ? routes[url] : routes[path];
      answer = typeof route === "function" ? route(opts, url) : route;
    }
    answer = await answer;
    if (answer === undefined || answer instanceof Error) {
      if (missing === "404") return { ok: false, status: 404, text: async () => "not found", json: async () => { throw new SyntaxError("not json"); } };
      throw answer || new Error("no route " + url);
    }
    if (answer && answer.__reject) throw new TypeError(answer.__reject);
    const status = (answer && answer.__status) || 200;
    return {
      ok: status < 400,
      status,
      json: async () => {
        if (answer && answer.__badjson) throw new SyntaxError("Unexpected token <");
        return JSON.parse(JSON.stringify(answer));
      },
      text: async () => (answer && "__file" in answer ? answer.__file : JSON.stringify(answer)),
      blob: async () => new (require("buffer").Blob)([answer && "__file" in answer ? answer.__file : JSON.stringify(answer)]),
    };
  };
  fetch.calls = calls;
  return fetch;
}

// A virtual clock. advance(ms) runs the timers due within ms, in order, letting promises finish after each.
// tick() runs the timers pending now (one poll) and lets their promises finish. list holds the pending timers.
function fakeTimers() {
  const list = [];
  let now = 0;
  let nextId = 1;
  return {
    list,
    setTimeout(fn, ms) { const id = nextId++; list.push({ id, fn, ms: ms || 0, at: now + (ms || 0) }); return id; },
    clearTimeout(id) { const i = list.findIndex((t) => t.id === id); if (i >= 0) list.splice(i, 1); },
    async advance(ms) {
      const end = now + ms;
      for (;;) {
        list.sort((a, b) => a.at - b.at);
        if (!list.length || list[0].at > end) break;
        const t = list.shift();
        now = Math.max(now, t.at);
        t.fn();
        await settle();
      }
      now = end;
    },
    async tick() {
      const due = list.splice(0);
      for (const t of due) t.fn();
      await settle();
    },
  };
}

// The Guard pill in the top bar (ui/_shared/core.js initGuardPill) polls on every page the setup server serves. A
// page's own scenarios count the page's timers exactly ("an idle engine is not polled"), so the pill's loop (the
// function named guardPillTick) gets a clock of its own: `page` holds only the page's timers, as before the pill.
// The pill has its own scenarios (barometer_harness.js G1-G5, guard_harness.js). The page alone clears timers.
function splitTimers() {
  const page = fakeTimers(), pill = fakeTimers();
  return {
    page, pill,
    setTimeout: (fn, ms) => (fn && fn.name === "guardPillTick" ? pill : page).setTimeout(fn, ms),
    clearTimeout: page.clearTimeout,
  };
}

// The browser parts of the page's sign-in (ui/_shared/core.js): its address, history.replaceState and localStorage.
// token: what localStorage already holds. blocked: every storage call throws. path: the page's address.
function signIn({ token = "", path = "/", blocked = false } = {}) {
  const url = new URL(path, "http://127.0.0.1");
  const store = new Map(token ? [["lp_token", token]] : []);
  const use = () => { if (blocked) throw new Error("SecurityError"); };
  const location = { pathname: url.pathname, search: url.search, hash: url.hash, reloads: 0, reload() { location.reloads++; } };
  return {
    store, location,
    history: { replaceState(_s, _t, to) { const u = new URL(to, url); Object.assign(location, { pathname: u.pathname, search: u.search, hash: u.hash }); } },
    localStorage: { getItem(k) { use(); return store.has(k) ? store.get(k) : null; }, setItem(k, v) { use(); store.set(k, String(v)); } },
  };
}

// For the real-browser checks against the real setup server: every new context starts as a tab that already opened
// the terminal's link, with the page token (LP_PAGE_TOKEN, from tests/test_browser.py) in localStorage.
function keepToken(browser) {
  const plain = browser.newContext.bind(browser);        // browser.newPage() makes its context with this too
  browser.newContext = async ({ signedOut, ...options } = {}) => {
    const context = await plain(options);
    if (signedOut) return context;
    await context.addInitScript((token) => { try { localStorage.setItem("lp_token", token); } catch (e) { /* about:blank */ } },
      process.env.LP_PAGE_TOKEN || "");
    return context;
  };
  return browser;
}

const results = [];
async function check(name, fn) {
  try {
    const detail = await fn();
    results.push(detail ? { name, ok: false, detail: String(detail) } : { name, ok: true, detail: "" });
  } catch (e) {
    results.push({ name, ok: false, detail: String((e && e.stack) || e) });
  }
}
function expect(cond, msg) { if (!cond) throw new Error(msg); }
// scenarios: an object of name -> async function, run in order (for page_harness.js).
async function runAll(scenarios) {
  for (const [name, fn] of Object.entries(scenarios)) await check(name, fn);
}
function finish() {
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
}

module.exports = {
  El, Text, makeDocument, ids, scriptOf, runScript, fakeFetch, fakeTimers, splitTimers, settle,
  check, expect, runAll, finish, results, signIn, keepToken,
};
