// Shared helpers for all nine pages. MASTER COPY: never served. `python tools/ui_sync.py` copies it into every
// page between the LP-SHARED:core markers; edit it here, never inside a page. Text from a server or a model is only
// ever inserted as text (createTextNode / textContent), never as HTML.
// The page token. The server gives it once for the one-time code in the link from the terminal (?code=, traded at
// /api/session) and it is kept for this address in localStorage, or only in memory when storage is blocked.
function storedToken() { try { return localStorage.getItem("lp_token") || ""; } catch (e) { return ""; } }
const LP = { token: storedToken() };                // lpFetch() and api() send it on every request

// One value of the address (?name=value), taken out of the address bar at once; the rest, the #hash too, stays.
// "" when it is not there, is broken, or the page has no address (a test).
function takeParam(name) {
  let value = "";
  try {
    const parts = location.search.slice(1).split("&"), mine = parts.find((p) => p.startsWith(name + "="));
    if (mine === undefined) return "";
    const rest = parts.filter((p) => !p.startsWith(name + "=")).join("&");
    try { value = decodeURIComponent(mine.slice(name.length + 1)); } catch (e) { /* not valid text: leave it out */ }
    history.replaceState(null, "", location.pathname + (rest ? "?" + rest : "") + location.hash);
  } catch (e) { /* the address stays as it is */ }
  return value;
}

async function signIn() {
  const code = takeParam("code");                   // the code works only once, so it must not stay in the address
  if (!code) return;
  try {
    const r = await fetch("/api/session", { headers: { "X-LP-Code": code } });
    const token = r.ok ? (await r.json()).token : "";
    if (typeof token !== "string" || !token) return;
    LP.token = token;
    try { localStorage.setItem("lp_token", token); } catch (e) { /* kept in memory only */ }
  } catch (e) { /* no answer: the stored token, if any, is used */ }
}
const signedIn = signIn();                          // every request with the token waits for this

// A selector, or just "#id" (the fast path). All pages use "#id" so one helper serves them all.
const $ = (s) => {
  const m = /^#([\w-]+)$/.exec(s);
  return m && document.getElementById ? document.getElementById(m[1]) : document.querySelector(s);
};

// --- Icons: inline SVG, never emoji. Pages add their own with Object.assign(ICONS, {...}). ---
const ICONS = {
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zm0-6v2m0 16v2m8.485-14.485-1.414 1.414m-14.142 14.142-1.414 1.414m17.556-8.485h-2m-16 0h-2m14.485 6.485 1.414 1.414m-14.142-14.142 1.414 1.414",
  moon: "M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z",
  monitor: "M4 6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6zm4 15h8m-4-4v4",
  copy: "M8 4v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V7.242a2 2 0 0 0-.602-1.43L16.083 2.57A2 2 0 0 0 14.685 2H10a2 2 0 0 0-2 2z M16 18v2a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h2",
  check: "M20 6 9 17l-5-5",
  info: "M12 16v-4m0-4h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z",
  alert: "M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z",
  download: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3",
  refresh: "M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8 M3 3v5h5 M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16 M16 16h5v5",
  checkCircle: "M22 11.08V12a10 10 0 1 1-5.93-9.14 M22 4 12 14.01l-3-3",
  xCircle: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M15 9l-6 6 M9 9l6 6",
  hourglass: "M5 22h14 M5 2h14 M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22 M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2",
  key: "m21 2-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0 3 3L22 7l-3-3m-3.5 3.5L19 4",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3 M12 17h.01",
  lock: "M19 11H5a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7a2 2 0 0 0-2-2z M7 11V7a5 5 0 0 1 10 0v4",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
};

const add = (parent, kid) => (parent.append ? parent.append(kid) : parent.appendChild(kid));
const toNodes = (kids) => kids.flat().filter((k) => k != null && k !== false)
  .map((k) => (typeof k === "object" ? k : document.createTextNode(String(k))));

function icon(name, cls) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("aria-hidden", "true");
  if (cls) s.setAttribute("class", cls);
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", ICONS[name] || ICONS.info);
  add(s, p);
  return s;
}

// h("div", { class: "x", onclick: fn, hidden: true }, "text", childNode, [more, kids], null) builds an element.
// null, undefined and false are skipped (so `cond && node` works); `true` makes an empty attribute (open, readonly).
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) { if (el.addEventListener) el.addEventListener(k.slice(2), v); else el[k] = v; }
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const kid of toNodes(kids)) add(el, kid);
  return el;
}

// Replace everything inside an element. fill("#id", ...) takes a selector or an element.
function setKids(el, ...kids) {
  const nodes = toNodes(kids);
  if (el.replaceChildren) { el.replaceChildren(...nodes); return el; }
  el.textContent = "";
  for (const n of nodes) add(el, n);
  return el;
}
const fill = (target, ...kids) => setKids(typeof target === "string" ? $(target) : target, ...kids);

const plural = (n, word, many) => n + " " + (n === 1 ? word : many || word + "s");

// Sizes: binary units shown as MB / GB, the way the setup page always has (1 GB here is 1024 MB).
const fmtSize = (n) => (n >= 1073741824 ? (n / 1073741824).toFixed(1) + " GB" : Math.round(n / 1048576) + " MB");

// "today", "3 days ago", "2 weeks ago", "5 months ago" from a date string; "" when it is not a date.
function timeAgo(day) {
  const t = Date.parse(typeof day === "string" ? day : "");
  if (!isFinite(t)) return "";
  const d = Math.floor((Date.now() - t) / 86400000);
  if (d <= 0) return "today";
  if (d < 14) return plural(d, "day") + " ago";
  if (d < 60) return plural(Math.floor(d / 7), "week") + " ago";
  return plural(Math.floor(d / 30), "month") + " ago";
}

// Storage that cannot keep the token: it lives in memory, so another page or a reload needs a new link.
function storageBlocked() { try { localStorage.getItem("lp_token"); localStorage.setItem("lp_probe", ""); return false; } catch (e) { return true; } }
if (document.addEventListener) document.addEventListener("input", () => { LP.typed = true; });   // unsaved input: never reload over it

// One notice on the page while the server refuses the token.
function signInNotice(refused) {
  const old = $("#lp-signin"), main = $("#main");
  if (!refused) {
    // A page refused from the start never loaded, and most of it asks only once: start it again with the kept token.
    // Only for a kept token other than the refused one, so blocked storage or one odd 403 cannot make a loop.
    if (!LP.accepted && LP.refused !== undefined && LP.refused !== LP.token && storedToken() === LP.token) {
      if (!LP.typed) return location.reload();
      if (old) fill(old, icon("key"), h("div", { class: "notice-body" }, h("p", null, h("b", null, "Signed in. "), "Reload this page when you are ready.")));
      return;
    }
    LP.accepted = true;
    if (old) old.remove();
    return;
  }
  LP.refused = LP.token;
  if (old || !main) return;
  main.prepend(h("div", { class: "notice warn", id: "lp-signin", role: "alert" }, icon("key"), h("div", { class: "notice-body" },
    h("p", null, h("b", null, "This page is not signed in. "), "Open the link from the terminal, or start Launchpad again.",
      storageBlocked() ? " This browser blocks storage, so a reload or another page needs a new link." : null))));
}

// fetch() with the page token. It waits for the sign-in. After a 403 it reads the stored token again (another tab may
// have a newer one) and tries once more.
async function lpFetch(path, init = {}) {
  await signedIn;
  const send = () => fetch(path, Object.assign({}, init, { headers: Object.assign({}, init.headers, { "X-LP-Token": LP.token }) }));
  let r = await send();
  const newer = r.status === 403 ? storedToken() : "";
  if (newer && newer !== LP.token) { LP.token = newer; r = await send(); }
  signInNotice(r.status === 403);
  return r;
}

// Talk to the page's own server. The token goes on every request (every /api/ GET needs it too).
// Answers with the JSON. Throws an Error (.status, .body) on a network failure, an answer that is not JSON, or
// an HTTP error. With soft = true an HTTP error whose body is JSON is returned instead, so the caller reads its .error.
async function api(path, body, soft) {
  const opts = { headers: {} };
  if (body) { opts.method = "POST"; opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await lpFetch(path, opts);
  let out = null;
  try { out = await r.json(); } catch (e) { /* not JSON: reported below */ }
  const isObj = out !== null && typeof out === "object";
  if (r.ok === false && !(soft && isObj)) {
    const err = new Error((isObj && typeof out.error === "string" && out.error) || "HTTP " + r.status);
    err.status = r.status; err.body = out;
    throw err;
  }
  if (!isObj) throw new Error("The server's answer was not JSON");
  return out;
}
const apiSoft = (path, body) => api(path, body, true);

// --- Copying: the Clipboard API, then the old execCommand path, and an honest message when both are blocked. ---
function legacyCopy(text) {
  try {
    const ta = h("textarea", { readonly: true, style: "position:fixed;top:-1000px;opacity:0" });
    ta.value = text;
    add(document.body, ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return !!ok;
  } catch (e) { return false; }
}

// Copies `text`; when given a button, shows "Copied" or how to copy by hand for two seconds. opts: { os, say }.
async function copyText(text, btn, opts) {
  opts = opts || {};
  let ok = false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(text); ok = true; }
  } catch (e) { /* blocked: the fallback below */ }
  if (!ok) ok = legacyCopy(text);
  if (!btn) return ok;
  const orig = Array.from(btn.childNodes || btn.children || []), cls = btn.className;
  const mac = opts.os ? opts.os === "mac" : /Mac/.test(navigator.platform || "");
  const msg = ok ? "Copied" : "Select it and press " + (mac ? "⌘C" : "Ctrl+C");
  btn.className = cls + " " + (ok ? "ok" : "no");
  setKids(btn, icon(ok ? "check" : "info"), msg);
  if (opts.say) opts.say(ok ? "Copied to the clipboard" : "Copying was blocked. Select the command and press " + (mac ? "⌘C" : "Ctrl+C"));
  setTimeout(() => { btn.className = cls; setKids(btn, ...orig); }, 2200);
  return ok;
}
function copyButton(text, label = "Copy", opts) {
  return h("button", { class: "copy-btn", type: "button", "aria-label": label + ": " + text, onclick: (e) => copyText(text, e.currentTarget, opts) }, icon("copy"), label);
}

// --- The look: a design (ui/designs/) and a theme (Auto follows the system). Two buttons in the top bar change them,
// or a link does: /?design=studio&theme=dark. Both choices are kept in localStorage. The first design is the default.
// A new folder in ui/designs/ needs its name here; the components need nothing.
const DESIGNS = { console: "Console", studio: "Studio" };
const THEMES = { system: "Auto", dark: "Dark", light: "Light" };
const THEME_ICON = { system: "monitor", dark: "moon", light: "sun" };
const LOOK = { design: "console", theme: "system" };          // what the page shows now

const known = (choices, name) => (Object.hasOwn(choices, name) ? name : "");
const following = (choices, name) => { const all = Object.keys(choices); return all[(all.indexOf(name) + 1) % all.length]; };
function stored(key) { try { return localStorage.getItem(key) || ""; } catch (e) { return ""; } }

// One choice: the link's value, else the kept one, else the first. A name that does not exist is never used.
function initChoice(what, choices, attribute, show) {
  const btn = $("#" + what + "-btn"), key = "lp_" + what, first = Object.keys(choices)[0];
  const apply = (name) => {
    LOOK[what] = name;
    try { localStorage.setItem(key, name); } catch (e) { /* not kept; still applied */ }
    const root = document.documentElement;
    if (root) { if (name === first) root.removeAttribute(attribute); else root.setAttribute(attribute, name); }
    if (btn) show(btn, name);
  };
  if (btn) btn.onclick = () => apply(following(choices, LOOK[what]));
  apply(known(choices, takeParam(what)) || known(choices, stored(key)) || first);
}
function initLook() {
  initChoice("design", DESIGNS, "data-design", (btn, name) => {
    $("#design-label").textContent = DESIGNS[name];
    const words = "Design: " + DESIGNS[name] + ". Change to " + DESIGNS[following(DESIGNS, name)];
    btn.setAttribute("aria-label", words);
    btn.setAttribute("title", words);
  });
  initChoice("theme", THEMES, "data-theme", (btn, name) => {
    $("#theme-path").setAttribute("d", ICONS[THEME_ICON[name]]);
    $("#theme-label").textContent = THEMES[name];
    btn.setAttribute("aria-label", "Theme: " + THEMES[name] + (name === "system" ? " (follows your system)" : "") + ". Change theme");
  });
  // The chat pages are on another port, which has a storage of its own. A link marked data-look takes the look there;
  // the top bar takes it back. On the same port the top bar's addresses stay as they are.
  // It is read at the click, so it is never older than the last press of a button.
  const carry = (e) => {
    const a = e.target && e.target.closest ? e.target.closest("a[data-look], #page-links a") : null;
    if (a && !a.href.startsWith(location.origin + "/")) a.href = lookLink(a.href);
  };
  if (document.addEventListener) for (const press of ["click", "auxclick"]) document.addEventListener(press, carry, true);
}
function lookLink(url) {
  if (!url) return "";
  const [address, part] = url.split("#");
  return address.split("?")[0] + "?design=" + LOOK.design + "&theme=" + LOOK.theme + (part ? "#" + part : "");
}

// --- The Guard's verdict: worked out here once, for the Guard page and for the pill in the top bar of every page the
// setup server serves. "safe" (All clear) needs all three: the guard answered, a model is running, nothing was found.
function guardVerdict(g) {
  const c = (g && g.chat) || {}, gd = (g && g.guard) || {}, counts = gd.counts || {};
  const running = c.state === "running" || c.state === "starting";
  const alerts = counts.alert || 0, warns = counts.warn || 0;
  const netBad = ((gd.network || {}).connections || []).some((x) => x.verdict !== "ok");
  const level = alerts || netBad ? "stop" : warns ? "look" : running ? "safe" : "idle";
  return { level, running, alerts, warns, netBad };
}
function guardDetail(v) {
  return {
    stop: [v.alerts ? plural(v.alerts, "alert") : "", v.netBad ? "a connection beyond this computer" : ""].filter(Boolean).join(" and "),
    look: plural(v.warns, "warning") + ", no alerts",
    safe: "A model is running and the guard has found nothing",
    idle: "No model is running",
  }[v.level];
}

// The pill: "checking" until the first answer, "lost" when an answer fails or is still awaited at the next poll.
// Neither is ever green. Icon plus words in every state (never colour alone); the detail is in the tooltip.
const GUARD_PILL = {
  checking: ["", "shield", "Guard: checking"], idle: ["", "shield", "Guard: idle"], safe: ["good", "checkCircle", "Guard: all clear"],
  look: ["warn", "alert", "Guard: take a look"], stop: ["bad", "xCircle", "Guard: stop"], lost: ["warn", "alert", "Guard: no answer"],
};
function showGuardPill(level, detail) {
  const pill = $("#guard-pill");
  if (!pill || !GUARD_PILL[level]) return;
  const [tone, glyph, words] = GUARD_PILL[level];
  pill.className = "pill guard-pill" + (tone ? " " + tone : "");
  pill.setAttribute("data-level", level);
  pill.setAttribute("title", detail);
  pill.setAttribute("aria-label", words + ". " + detail + ". Open the Guard page");
  setKids(pill, icon(glyph), words);
}
// Every page with the pill but the Guard page calls this; the Guard page polls on its own and calls showGuardPill.
// Every 5 s while the tab is visible: /api/guard asks nothing of the network and its incremental log check is cheap.
function initGuardPill() {
  if (!$("#guard-pill")) return;
  let waiting = false;
  const hidden = () => typeof document.visibilityState === "string" && document.visibilityState === "hidden";
  const check = async () => {
    waiting = true;
    try { const v = guardVerdict(await api("/api/guard")); showGuardPill(v.level, guardDetail(v)); }
    catch (e) {
      showGuardPill("lost", (e.status === 403 ? "This page is not signed in" : "The setup page did not answer (" + e.message + ")")
        + ": what the guard sees is unknown");
    }
    waiting = false;
  };
  const guardPillTick = () => {               // named: the test harnesses keep this timer apart from the page's own
    if (!hidden() && waiting) showGuardPill("lost", "The last check has not been answered yet: the guard may be busy or stopped");
    else if (!hidden()) check();
    setTimeout(guardPillTick, 5000);
  };
  // Back on the tab: check at once, so a verdict from before the tab was hidden is not shown as current.
  if (document.addEventListener) document.addEventListener("visibilitychange", () => { if (!hidden() && !waiting) check(); });
  guardPillTick();
}
