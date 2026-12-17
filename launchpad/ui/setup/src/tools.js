// --- Installing llama.cpp (utils/llama_install.py): what was found, why to install, how, and the install itself --
let llamaTimer = null, llamaGen = 0, lastDone = null;
const LLAMA_BUSY = ["checking", "downloading", "verifying", "installing"];

function openLlama() {
  show("v-llama");
  $("#llama-body").replaceChildren(h("p", { class: "muted" }, "Checking…"));
  return pollLlama(0);
}

function llamaWhy(L) {
  if (L.need === "missing") return h("p", {}, h("b", {}, "llama.cpp is not installed. "), "Models can be downloaded, but not run or speed-tested, until it is.");
  if (L.need === "broken") return h("p", {}, h("b", {}, "llama-server was found at " + L.found + ", but it does not start. "), "A working copy is needed to chat.");
  if (L.need === "no-gpu") return h("p", {}, h("b", {}, "The llama.cpp found at " + L.found + " cannot use your graphics card, "), "so models run on the processor, which is slower.");
  return h("p", {}, h("b", {}, "llama.cpp is installed: "), (L.version || "") + " at " + L.found);
}

function llamaOffer(L) {
  const o = L.offer || {};
  const go = (variant) => installLlama(variant);
  if (o.how === "download") {
    return [h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => go("auto") }, icon("download"), "Install llama.cpp (" + o.label + ")")),
      h("p", { class: "muted" }, "Downloads the official release from github.com/ggml-org/llama.cpp and unpacks it into " + o.into +
        ". No admin rights needed; nothing outside that folder changes.")];
  }
  if (o.how === "brew") {
    return [h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => go("auto") }, icon("download"), "Install with Homebrew")),
      h("p", { class: "cmd-label" }, "It runs:"), cmdRow(o.cmd)];
  }
  const li = S.llama_install || {};                       // nothing this page can run here: the instructions only
  return [li.install_cmd ? cmdRow(li.install_cmd) : h("p", { class: "note" }, li.install || LLAMA_BUILDS)];
}

// A newer release (utils/llama_install.py update_info). The button is the existing install, only for a copy in bin/; a
// Homebrew or winget copy gets its command only when the server found that tool; any other copy gets the versions only.
function llamaUpdate(L) {
  const u = L.update;
  if (!u || !L.found || !L.works) return [];
  if (u.status === "unknown") return [h("p", { class: "muted" }, "Could not check for a newer version: " + u.reason)];
  if (u.status === "up-to-date") return [h("p", { class: "muted" }, "Up to date: b" + u.installed + ".")];
  const parts = [h("p", {}, h("b", {}, "Update available: b" + u.installed + " → b" + u.latest), u.latest_is === "newest" ? " (newest release)" : "")];
  if (u.how === "download" && !L.need) parts.push(h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => installLlama("auto") }, icon("download"), "Update llama.cpp")));
  else if (u.cmd) parts.push(h("p", { class: "cmd-label" }, "To update, run:"), cmdRow(u.cmd));
  return parts;
}

function llamaJob(L) {
  const j = L.job || {};
  const log = j.log && j.log.length ? h("details", { class: "terminal", open: j.state === "failed" ? "" : null },
    h("summary", {}, icon("terminal"), "Details"), h("pre", { class: "log" }, j.log.join("\n"))) : null;
  if (LLAMA_BUSY.includes(j.state)) {
    const pct = j.total ? Math.min(100, Math.round((j.done || 0) * 100 / j.total)) : 0;
    const label = { checking: "Finding the release…", downloading: "Downloading " + (j.why || "llama.cpp"),
      verifying: "Checking and unpacking…", installing: j.how === "brew" ? "Homebrew is installing llama.cpp…" : "Installing into bin…" }[j.state];
    const bar = h("div", { class: "progress" + (j.state === "downloading" && j.total ? "" : " busy"), role: "progressbar", "aria-label": label,
      "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": j.state === "downloading" && j.total ? String(pct) : null }, h("i", { style: "width:" + pct + "%" }));
    return [h("p", {}, h("b", {}, label)), bar, j.state === "downloading" && j.total ? h("p", { class: "muted" }, fmtSize(j.done || 0) + " of " + fmtSize(j.total)) : null, log];
  }
  if (j.state === "done") {
    const check = j.checksum === "verified" ? "Checked against the SHA-256 checksum GitHub publishes."
      : j.checksum === "pinned" ? "Checked against the SHA-256 checksum pinned in this program's llama_pin.json." : "";
    return [h("div", { class: "notice info", role: "status" }, icon("check"), h("div", { class: "notice-body" },
        h("b", {}, "llama.cpp is installed. "), (j.version || "") + " at " + (j.path || ""), check ? h("p", { class: "muted", style: "margin:6px 0 0" }, check) : null)),
      j.shadowed ? h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, j.shadowed)) : null,
      h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: llamaContinue }, lastDone ? "Back to your model" : "Continue")), log];
  }
  if (j.state === "failed") {
    return [h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, j.error || "The install failed.")),
      h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => installLlama("auto") }, "Try again"),
        j.cpu_fallback ? h("button", { class: "btn primary", onclick: () => installLlama("cpu") }, "Install the CPU build instead") : null), log];
  }
  return null;
}

function renderLlama(L) {
  const j = L.job || {};
  const parts = [llamaWhy(L)];
  const active = LLAMA_BUSY.includes(j.state) || j.state === "done" || j.state === "failed";
  if (active) parts.push(...[].concat(llamaJob(L)));
  else {
    parts.push(...llamaUpdate(L));
    if (L.need) parts.push(...llamaOffer(L));
  }
  $("#llama-body").replaceChildren(...parts.filter(Boolean));
}

async function installLlama(variant) {
  let r;
  try { r = await apiSoft("/api/llama/install", { variant }); } catch (e) { r = { error: UNREACHABLE }; }
  if (r.error) {
    $("#llama-body").append(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, r.error)));
    return say(r.error);
  }
  pollLlama(0);
}

function pollLlama(delay) {
  clearTimeout(llamaTimer);
  const g = ++llamaGen;
  const tick = async () => {
    if (g !== llamaGen || view !== "v-llama") return;
    let L;
    try { L = await apiSoft("/api/llama"); } catch (e) { llamaTimer = setTimeout(tick, 2000); return; }
    if (g !== llamaGen || view !== "v-llama") return;
    renderLlama(L);
    if (LLAMA_BUSY.includes((L.job || {}).state)) llamaTimer = setTimeout(tick, 700);
    else if ((L.job || {}).state === "done") say("llama.cpp is installed");
  };
  if (delay) llamaTimer = setTimeout(tick, delay); else return tick();
}

async function llamaContinue() {
  try { const fresh = await apiSoft("/api/state"); if (fresh && fresh.token) { S = fresh; LP.token = S.token; } } catch (e) {}
  renderMachine(); renderWarn();
  if (lastDone) { try { history.pushState(null, "", location.pathname + location.search); } catch (e) {} markNav(""); view = ""; return done(lastDone); }
  navigate("");
}

function llamaButton(label) {
  const o = (S.llama && S.llama.offer) || {};
  return o.how === "download" || o.how === "brew" ? h("button", { class: "btn small primary", onclick: () => navigate("#llama") }, icon("download"), label) : null;
}

// --- Tools -------------------------------------------------------------------------------------------
const STATUS = { installed: "Installed", "data-only": "Only leftovers found", "not-found": "Not found" };
function toolCard(t) {
  const card = h("div", { class: "card tool" },
    h("div", { class: "tool-head" }, h("b", {}, t.label), h("span", { class: "pill " + ({ installed: "good", "data-only": "warn" }[t.status] || "") }, STATUS[t.status] || t.status)));
  if (t.version) card.append(h("p", {}, "Version " + t.version));
  const first = t.evidence[0];
  if (first) card.append(h("p", { class: "muted" }, first.path));
  if (t.status === "installed" && t.hint.start) card.append(h("p", {}, "Start it with:"), cmdRow(t.hint.start));
  if (t.status === "installed" && !t.hint.start && t.hint.setup) card.append(h("p", {}, t.hint.setup));
  if (t.id === "llama-cpp") {                    // the program this project runs models with: its own install and update view
    const b = h("button", { class: "btn small" + (t.status === "installed" ? "" : " primary"), type: "button", onclick: () => navigate("#llama") },
      icon(t.status === "installed" ? "refresh" : "download"), t.status === "installed" ? "Check for an update" : "Install llama.cpp");
    card.append(h("div", { class: "actions" }, b));
  } else if (t.status !== "installed" && t.hint.install_cmd) card.append(h("p", {}, "Install it with:"), cmdRow(t.hint.install_cmd));
  else if (t.status !== "installed") card.append(h("p", {}, t.hint.install));
  const rows = (t.searched || []).map((s) => h("li", { class: s.found ? "hit" : "" }, (s.found ? "found  " : "no     ") + s.check + ": " + s.target));
  card.append(h("details", {}, h("summary", {}, "How we checked (" + t.evidence.length + " found, " + rows.length + " places looked at)"),
    h("ul", {}, t.evidence.map((e) => h("li", { class: "hit" }, e.kind + ": " + e.path)), rows)));
  return card;
}

async function loadTools() {
  const box = $("#tools-list"); box.replaceChildren(h("div", { class: "spin", "aria-label": "Checking" }));
  try {
    const d = await apiSoft("/api/tools?verbose=1");
    if (d.error) throw new Error(d.error);
    box.replaceChildren(...d.tools.map(toolCard));
  } catch (e) { box.replaceChildren(h("div", { class: "notice warn" }, icon("alert"), h("div", {}, "Could not check: " + e.message))); }
}
function openTools() { show("v-tools"); loadTools(); loadApps(); }

async function syncMachine() {
  const button = $("#sync-machine"), note = $("#sync-note");
  button.disabled = true;
  note.textContent = "Checking memory, CPU and graphics…";
  try {
    const fresh = await apiSoft("/api/hardware/sync", {});
    if (fresh.error || !fresh.ram_gb) throw new Error(fresh.error || "No hardware reading.");
    // A chat may have started or stopped while the hardware check was in flight.
    S = { ...fresh, chat: S.chat };
    renderMachine();
    renderWarn();
    note.textContent = "Hardware updated at " + new Date().toLocaleTimeString() + ".";
    if (view === "v-tools") { loadTools(); loadApps(); }
  } catch (e) {
    note.textContent = "Sync failed. " + (e.message || UNREACHABLE);
  } finally { button.disabled = false; }
}

let labVersion = 0;
async function openLabs() {
  show("v-labs");
  pollWhisper(0);
  const version = ++labVersion;
  const box = $("#decision-lab");
  box.textContent = "Checking for a decision model…";
  let chat;
  try { chat = (await apiSoft("/api/chat")).chat; } catch (e) {}
  if (view !== "v-labs" || version !== labVersion) return;
  const page = chat && chatPages(chat).find((p) => p.id === "decisions");
  box.replaceChildren(page
    ? h("a", { class: "tile", href: page.url, target: "_blank", rel: "noopener noreferrer" },
        h("b", {}, "Open Decisions"), h("span", {}, "Ask typed questions with " + chat.model))
    : h("div", { class: "card" }, h("b", {}, "System-1 decisions"),
        h("p", { class: "muted" }, chat ? "Start a model that supports decisions to ask typed questions about text." : "Could not check the running model.")));
}

// --- whisper.cpp (utils/whisper_server.py, utils/llama_install.py WhisperInstaller): found or installed, and its models.
// No Start or Stop here: the Speech lab page starts whisper-server. Everything the server says goes in as text.
const WHISPER_BUSY = ["checking", "downloading", "verifying", "installing"];
const WHISPER_WHERE = { "the WHISPER_SERVER setting": "from the WHISPER_SERVER setting", "the PATH": "on your PATH",
  "the project's bin/whisper folder": "in this project's bin/whisper folder" };
let whisperTimer = null, whisperGen = 0, whisperNote = "";

function whisperInstallPart(W) {
  const j = W.install || {};
  const log = j.log && j.log.length ? h("details", { class: "terminal", open: j.state === "failed" ? "" : null },
    h("summary", {}, icon("terminal"), "Details"), h("pre", { class: "log" }, j.log.join("\n"))) : null;
  if (WHISPER_BUSY.includes(j.state)) {
    const sized = j.state === "downloading" && j.total;
    const pct = sized ? Math.min(100, Math.round((j.done || 0) * 100 / j.total)) : 0;
    const label = { checking: "Checking the release…", downloading: "Downloading" + (sized ? " " + Math.round((j.done || 0) / 1048576) + " of " + Math.round(j.total / 1048576) + " MB" : "…"),
      verifying: "Verifying…", installing: "Installing…" }[j.state];
    return [h("p", {}, h("b", {}, label)),
      h("div", { class: "progress" + (sized ? "" : " busy"), role: "progressbar", "aria-label": label, "aria-valuemin": "0", "aria-valuemax": "100",
        "aria-valuenow": sized ? String(pct) : null }, h("i", { style: "width:" + pct + "%" })), log];
  }
  if (j.state === "done") {
    return [h("div", { class: "notice info", role: "status" }, icon("check"), h("div", { class: "notice-body" },
        h("b", {}, "Installed. "), (j.path || ""))),
      j.shadowed ? h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, j.shadowed)) : null, log];
  }
  if (j.state === "failed") return [h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, j.error || "The install failed.")), log];
  return [];
}

function whisperModels(W) {
  const dl = W.download || {};
  const busy = dl.state === "downloading";
  const rows = (W.models || []).map((m) => {
    const mine = busy && dl.name === m.name;
    const kids = [h("div", { class: "tool-head" }, h("b", {}, m.label), mine ? h("span", { class: "pill accent" }, "Downloading")
      : m.local ? h("span", { class: "pill good" }, icon("check"), "Downloaded") : null),
      h("p", { class: "muted", style: "margin:2px 0 0" }, fmtSize(m.size) + ", licence " + m.licence + " · " + m.name)];
    if (mine) {
      const pct = dl.total ? Math.min(100, Math.round((dl.done || 0) * 100 / dl.total)) : 0;
      kids.push(h("div", { class: "progress", role: "progressbar", "aria-label": "Downloading " + m.name, "aria-valuemin": "0", "aria-valuemax": "100",
        "aria-valuenow": String(pct) }, h("i", { style: "width:" + pct + "%" })),
        h("p", { class: "muted" }, Math.round((dl.done || 0) / 1048576) + " of " + Math.round((dl.total || 0) / 1048576) + " MB"));
    } else if (!m.local) {
      const button = h("button", { class: "btn small", type: "button", onclick: () => downloadWhisperModel(m.name) }, icon("download"), "Download");
      button.disabled = busy;                                  // one whisper model downloads at a time
      kids.push(h("div", { class: "actions" }, button));
      if (dl.state === "error" && dl.name === m.name && dl.error) kids.push(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, dl.error)));
    }
    return h("div", { class: "card" }, ...kids);
  });
  const out = [h("h3", { class: "section-title" }, "Whisper speech models"), ...rows];
  if (dl.state === "error" && dl.error && !(W.models || []).some((m) => m.name === dl.name && !m.local)) out.push(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, dl.error)));
  for (const r of W.refused || []) out.push(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, h("b", {}, r.name + ": "), r.reason)));
  out.push(h("p", { class: "muted" }, "Models come from huggingface.co/ggerganov/whisper.cpp; each file is checked against the SHA-256 Hugging Face publishes."));
  return out;
}

function renderWhisper(W) {
  const j = W.install || {};
  const busy = WHISPER_BUSY.includes(j.state);
  const o = W.offer || {};
  const kids = [h("div", { class: "tool-head" }, h("b", {}, "whisper.cpp"),
      h("span", { class: "pill " + (W.found ? "good" : "") }, W.found ? "Found" : busy ? "Installing" : "Not found")),
    h("p", { class: "muted" }, "Optional. Speech to text for the Speech lab. Runs on this computer.")];
  if (W.found) {
    const at = (W.looked || []).find((x) => x.found && x.path === W.found);
    kids.push(h("p", {}, icon("check"), " Found: " + W.found + (at ? " (" + (WHISPER_WHERE[at.where] || at.where) + ")" : "")));
  } else if (!busy) {
    kids.push(h("p", {}, icon("xCircle"), " Not found. Looked in:"),
      h("ul", { class: "reasons" }, (W.looked || []).map((x) => h("li", {}, x.where + (x.path ? ": " + x.path : ": nothing to look at")))));
  }
  kids.push(...whisperInstallPart(W));
  if (!W.found && !busy) {
    if (o.how === "download") kids.push(h("div", { class: "actions" }, h("button", { class: "btn small primary", type: "button", onclick: installWhisper }, icon("download"), "Install whisper.cpp")),
      h("p", { class: "muted" }, "Downloads the " + (o.kind === "cuda" ? "CUDA (NVIDIA)" : "CPU") + " build from github.com/ggml-org/whisper.cpp releases into " + o.into +
        ", and checks its SHA-256. Nothing outside that folder changes."));
    else if (o.reason) kids.push(h("p", {}, icon("alert"), " " + o.reason));
  }
  if (whisperNote) kids.push(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, whisperNote)));
  $("#whisper-card").replaceChildren(h("div", { class: "card tool" }, ...kids.filter(Boolean)), ...whisperModels(W));
}

function whisperBusy(W) { return WHISPER_BUSY.includes((W.install || {}).state) || (W.download || {}).state === "downloading"; }

function pollWhisper(delay) {
  clearTimeout(whisperTimer);
  const g = ++whisperGen;
  const tick = async () => {
    if (g !== whisperGen || view !== "v-labs") return;
    let W;
    try { W = await apiSoft("/api/whisper"); } catch (e) { whisperTimer = setTimeout(tick, 2000); return; }
    if (g !== whisperGen || view !== "v-labs") return;
    if (!Array.isArray(W.models)) { $("#whisper-card").replaceChildren(h("div", { class: "notice warn" }, icon("alert"), h("div", {}, "Could not check whisper.cpp: " + (W.error || "no answer")))); return; }
    renderWhisper(W);
    if (whisperBusy(W)) whisperTimer = setTimeout(tick, 700);
  };
  if (delay) whisperTimer = setTimeout(tick, delay); else return tick();
}

async function whisperPost(path, body) {
  whisperNote = "";
  let r;
  try { r = await apiSoft(path, body); } catch (e) { r = { error: UNREACHABLE }; }
  if (r.error) { whisperNote = r.error; say(r.error); }
  return pollWhisper(0);
}
const installWhisper = () => whisperPost("/api/whisper/install", { variant: "auto" });
const downloadWhisperModel = (name) => whisperPost("/api/whisper/model", { name });


// --- Apps the launchpad installs and starts (utils/external_apps.py): Open WebUI first --------------------------
// Pressing Install is the user's consent, so the licence and the internet warning are in the card, never collapsed.
const APP_STATE = { missing: ["Cannot be installed", "warn"], not_installed: ["Not installed", ""], installing: ["Installing", "accent"],
  installed: ["Installed", "good"], starting: ["Starting", "accent"], running: ["Running", "good"], failed: ["Failed", "bad"] };
const APP_BUSY = ["installing", "starting"];
let appsTimer = null, appsGen = 0, appsError = {};
function appNotice(text, cls) {
  return h("div", { class: "notice " + (cls || "warn"), role: "status" }, icon("alert"), h("div", { class: "notice-body" }, text));
}
function appCard(a) {
  const [label, tone] = APP_STATE[a.state] || [a.state, ""];
  const lic = a.licence || {}, net = a.network || [], hosts = a.install_hosts || [];
  const kids = [h("div", { class: "tool-head" }, h("b", {}, a.title + (a.version ? " " + a.version : "")), h("span", { class: "pill " + tone }, label)),
    a.summary ? h("p", {}, a.summary) : null];
  if (lic.name) kids.push(h("p", { class: "muted" }, h("b", {}, "Licence: "), lic.url ? h("a", { class: "link", href: lic.url, target: "_blank", rel: "noopener noreferrer" }, icon("external"), lic.name) : lic.name,
    lic.summary ? " " + lic.summary : ""), lic.branding ? h("p", { class: "muted" }, lic.branding) : null);
  if (net.length) kids.push(h("div", { class: "notice warn" }, icon("alert"), h("div", { class: "notice-body" }, h("b", {}, "This app may connect to the internet:"),
    h("ul", { class: "reasons" }, net.map((n) => h("li", {}, n.what + " — " + n.host))))));
  if (hosts.length && ["not_installed", "missing", "failed"].includes(a.state)) kids.push(h("p", { class: "muted" }, "Installing downloads from: " + hosts.join(", ")));
  if (appsError[a.name]) kids.push(appNotice(appsError[a.name]));
  const log = () => (a.log && a.log.length ? h("pre", { class: "log" }, a.log.slice(-30).join("\n")) : null);
  const act = (what, text, primary, ic) => h("button", { class: "btn small" + (primary ? " primary" : ""), onclick: () => appAct(a.name, what) }, icon(ic), text);
  if (a.state === "missing") kids.push(appNotice(a.missing || "A program this app needs was not found."));
  else if (a.state === "not_installed") kids.push(h("div", { class: "actions" }, act("install", "Install", true, "download")));
  else if (APP_BUSY.includes(a.state)) kids.push(h("p", {}, h("b", {}, (a.state === "installing" ? "Installing " : "Starting ") + a.title + "… "), "This can take a few minutes."),
    h("div", { class: "progress busy" }, h("i", {})), log());
  // Login stays on (anyone's web page could drive the app otherwise): one account, made at install. Its password is
  // fetched with the page token and copied, never shown (GET /api/apps, which needs no token, never carries it).
  if (a.sign_in && ["installed", "running"].includes(a.state)) kids.push(h("p", { class: "muted" }, "Sign in as ", h("b", {}, a.sign_in),
    " with the password the launchpad made (if you changed it in the app, use yours). ",
    h("button", { class: "copy-btn", type: "button", onclick: (e) => appPassword(a.name, e.currentTarget) }, icon("copy"), "Copy password")));
  if (a.state === "installed") kids.push(a.blocked ? appNotice(a.blocked, "") : h("div", { class: "actions" }, act("start", "Start", true, "check")));
  else if (a.state === "running") kids.push(h("div", { class: "actions" },
    // "Open MLflow"; an app whose name already starts with "Open" keeps its name ("Open WebUI", not "Open Open WebUI")
    h("a", { class: "btn small primary", href: a.url, target: "_blank", rel: "noopener noreferrer" }, icon("external"),
      /^Open\b/.test(a.title) ? a.title : "Open " + a.title), act("stop", "Stop", false, "xCircle")));
  else if (a.state === "failed") kids.push(appNotice(a.error || "The app stopped."), log(), h("div", { class: "actions" }, act("install", "Install again", true, "download")));
  return h("div", { class: "card tool" }, ...kids.filter(Boolean));
}
function renderApps(apps) {
  $("#apps-list").replaceChildren(...(apps.length ? [h("h2", { class: "section-title" }, "Apps you can install"), ...apps.map(appCard)] : []));
}
async function loadApps() {
  clearTimeout(appsTimer);
  const g = ++appsGen;
  let d;
  try { d = await apiSoft("/api/apps"); } catch (e) { d = null; }
  if (g !== appsGen || view !== "v-tools") return;
  const apps = d && Array.isArray(d.apps) ? d.apps : [];
  renderApps(apps);
  if (apps.some((a) => APP_BUSY.includes(a.state))) appsTimer = setTimeout(loadApps, 1000);
}
async function appPassword(name, btn) {
  let r;
  try { r = await apiSoft("/api/apps/credentials", { name }); } catch (e) { r = { error: UNREACHABLE }; }
  if (r.error || !r.password) { appsError = { [name]: r.error || "The password could not be read." }; say(appsError[name]); loadApps(); return; }
  copy(r.password, btn);
}
async function appAct(name, what) {
  let r;
  try { r = await apiSoft("/api/apps/" + what, { name }); } catch (e) { r = { error: UNREACHABLE }; }
  appsError = r.error ? { [name]: r.error } : {};
  if (r.error) say(r.error);
  loadApps();
}
