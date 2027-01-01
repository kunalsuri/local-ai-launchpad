let installPending = false, downloadJob = null, stopRequested = false;
let stopAttempt = 0, watchGen = 0, timer = null, lastTermKey = "", doneGen = 0;

async function install(m) {
  if (installPending) return;
  installPending = true;
  if (AWAY.includes(view)) {                    // started away from the wizard: show the download, not a silent poll
    try { history.pushState(null, "", location.pathname + location.search); } catch (e) {}
    markNav("");
  }
  clearTimeout(timer);
  watchGen++;
  renderDownload({ state: "preparing", title: m.title, commands: m.commands });
  show("v-install");
  let r;
  try { r = await apiSoft("/api/install", { id: m.id }); } catch (e) { r = { error: UNREACHABLE }; }
  finally { installPending = false; }
  if (r.error) {
    if (view === "v-install") fail(r.error, { title: "Could not start the download", model: m, retry: () => retryInstall(m) });
    return;
  }
  watch();
}

async function retryInstall(m) {
  try {
    const j = await apiSoft("/api/progress");
    if (view !== "v-error") return;
    if (["downloading", "testing"].includes(j.state) || (j.state === "done" && j.id === m.id)) return watch(j);
  } catch (e) { if (view !== "v-error") return; }
  return install(m);
}

function renderDownload(j) {
  downloadJob = j;
  const downloading = j.state === "downloading";
  const canStop = downloading && j.source !== "terminal";
  if (!canStop) {
    stopAttempt++;
    stopRequested = false;
    $("#i-stop-error").hidden = true;
  }
  const title = j.title ? " " + j.title : " the model";
  const heading = j.state === "preparing" ? "Preparing" + title + "…" : j.state === "testing" ? "Running the speed test…"
    : stopRequested ? "Stopping the download…" : "Downloading" + title;
  if ($("#i-title").textContent !== heading) { $("#i-title").textContent = heading; if (view === "v-install") say(heading); }
  const pct = downloading && j.total > 0 ? Math.min(100, j.done * 100 / j.total) : null;
  $("#bar").classList.toggle("busy", pct === null);
  if (pct === null) $("#bar").removeAttribute("aria-valuenow");
  else $("#bar").setAttribute("aria-valuenow", String(Math.floor(pct)));
  $("#bar-i").style.width = pct === null ? "" : pct + "%";
  $("#i-pct").textContent = pct === null ? "" : Math.floor(pct) + "%";
  $("#i-text").textContent = downloading ? fmtSize(j.done) + (pct === null ? " downloaded" : " of " + fmtSize(j.total))
    : j.state === "testing" ? (j.title || "The model") + " is downloaded. Measuring how fast it writes on this computer." : "";
  $("#i-hint").textContent = !downloading ? "" : j.source === "terminal" ? "Started in a terminal. To stop it, use that terminal."
    : stopRequested ? "Waiting for the download to stop. Any partial download is kept so you can resume."
    : "The download continues if you close this tab. You can stop it here and resume later.";
  $("#i-actions").hidden = $("#i-stop").hidden = !canStop;
  $("#i-stop").disabled = stopRequested;
  const cmds = j.commands || [];
  const key = JSON.stringify(cmds);
  if (key !== lastTermKey) {
    lastTermKey = key;
    fill("#i-terminal-box", terminalDetails(cmds));
  }
}

async function stopDownload() {
  if (!downloadJob || downloadJob.state !== "downloading" || downloadJob.source === "terminal" || stopRequested) return;
  const attempt = ++stopAttempt;
  stopRequested = true;
  $("#i-stop-error").hidden = true;
  renderDownload(downloadJob);
  let r;
  try { r = await apiSoft("/api/install/cancel", {}); } catch (e) { r = {}; }
  if (attempt !== stopAttempt || r.ok) return;
  stopRequested = false;
  renderDownload(downloadJob);
  $("#i-stop-error").textContent = r.error || "Could not stop the download. Check its progress and try again.";
  $("#i-stop-error").hidden = false;
  watch();
}

function watch(initial) {
  clearTimeout(timer);
  jobLive = true;
  const g = ++watchGen;
  let misses = 0;
  const tick = async (j) => {
    try { j = j || await apiSoft("/api/progress"); misses = 0; } catch (e) {
      if (g !== watchGen) return;
      if (++misses >= 20) {
        if (!AWAY.includes(view)) fail(UNREACHABLE, { title: "Could not check the download", retry: () => watch() });
        return;
      }
      timer = setTimeout(tick, 500);
      return;
    }
    if (g !== watchGen) return;
    const away = AWAY.includes(view);
    if (["downloading", "testing"].includes(j.state)) {
      renderDownload(j);
      if (!away) show("v-install");
      timer = setTimeout(tick, 500);
      return;
    }
    downloadJob = null;
    stopAttempt++;
    stopRequested = false;
    if (away) return;
    jobLive = false;
    if (j.state === "done") return done(j);
    if (["error", "cancelled"].includes(j.state)) return fail(j);
    if (j.state === "idle" && ["v-install", "v-error"].includes(view)) return renderUse();
  };
  return tick(initial);
}

async function done(j, quick = false) {
  const g = ++doneGen;
  const current = () => g === doneGen && view === "v-done";
  const title = j.title || "The model";
  const heading = j.local ? "Model selected" : "Model downloaded";
  let text = j.local ? "Selected " + title + "." : title + " is downloaded.";
  if (!j.local && j.bench === "ok") {
    text += " This computer writes about " + j.tps + " tokens a second.";
    if (j.tps < 5) text += " A smaller model would reply faster.";
  } else if (!j.local && j.bench === "skipped") text += " The speed test was skipped because llama-bench was not found.";
  else if (!j.local && j.bench === "busy") text += " The speed test was skipped because another model was running.";
  else if (!j.local && j.bench === "failed") text += " The speed test failed to measure a speed. If the model won’t load, try a smaller one.";
  $("#done-title").textContent = heading;
  $("#d-badge").hidden = true;
  if (j.local && j.id.startsWith("lib:")) text += " Keep storage connected until you stop the model. It may still need its files.";
  $("#d-text").textContent = text;
  renderSpeedNotes(!j.local && j.bench === "ok" ? j.speed_notes : []);
  const next = $("#done-next");
  fill(next, h("p", {}, "Checking how to start the model…"));
  $("#chat-box").replaceChildren();
  $("#vision-box").hidden = true;
  $("#vision-box").replaceChildren();
  chatGen++; visionGen++;
  chatKey = ""; chatPre = null; chatPv = null; chatPreset = ""; chatCtx = null; chatSpec = null; chatThink = null;
  chatModel = j.id || "";
  lastDone = j;
  show("v-done");
  say(heading + ". " + text);
  let fresh;
  try { fresh = await apiSoft("/api/state"); } catch (e) {}    // llama.cpp may have been installed since startup
  if (!current()) return;
  if (fresh && fresh.os) S = fresh;
  if (!S.llama_server) {
    const li = S.llama_install || {};
    const button = llamaButton("Install llama.cpp");
    const broken = S.llama && S.llama.need === "broken";
    fill(next,
      h("p", {}, h("b", {}, broken ? "llama-server could not start. " : "llama.cpp is not installed. "),
        broken ? "Install a working llama.cpp build to run the model." : "Install it to run the model."),
      button ? h("div", { class: "actions" }, button)
        : li.install_cmd ? cmdRow(li.install_cmd) : h("p", { class: "note", style: "margin:0" }, li.install || LLAMA_BUILDS),
      !button && S.serve_cmd ? terminalDetails([{ label: "After installing llama.cpp, start the model with:", cmd: S.serve_cmd }]) : null);
  } else {
    let d = null;
    if (chatModel) try { d = await apiSoft("/api/chat?id=" + encodeURIComponent(chatModel)); } catch (e) {}
    if (!current()) return;
    const active = d && d.chat && ["starting", "running"].includes(d.chat.state);
    if (j.local && active)
      next.replaceChildren(h("p", {}, "Stop the current server below before starting " + j.title + "."));
    else if (j.local && !(d && d.preview))
      next.replaceChildren(h("p", {}, "Cannot preview this model. Reopen My models to check the file."));
    else renderChatStart(next, d && d.preview);
    if (active) { renderChat(d.chat); pollChat(); }
    const pv = d && d.preview;
    if (pv && !pv.missing) {
      loadVision();
      const preset = presetPicked(pv);
      const risk = preset && preset.memory && ["tight", "no"].includes(preset.memory.where);
      if (quick && fresh && fresh.llama_server && d.chat && ["idle", "stopped", "failed"].includes(d.chat.state)
        && pv.cmd && !pv.refused && !pv.busy && !pv.why && !risk)
        return startChat();
    }
  }
}

// --- Start the Model: the setup page runs llama-server for this model (utils/chat_server.py) ---------------------
let chatModel = "", chatTimer = null, chatGen = 0;

function serveFromTerminal() {
  return S.serve_cmd ? terminalDetails([{ label: "Use the launcher menu to pick the model and an interface (llama.cpp chat, Translation, Tasks).", cmd: S.serve_cmd }]) : null;
}

function busyText(b) {
  return "Port " + b.port + " is in use by " + (b.used_by || "another program (it could not be identified)") + ".";
}
function lookedDetails(b) {
  if (!b.looked || !b.looked.length) return null;
  return h("details", { class: "terminal" }, h("summary", {}, icon("info"), "Where it looked"),
    h("ul", { class: "looked" }, b.looked.map((l) => h("li", {}, l))));
}

// --- Image support: the model's vision projector (mmproj), offered when its repository has one -----------------
let visionTimer = null, visionGen = 0;
function renderVision(v) {
  const box = $("#vision-box");
  const job = v.job || {};
  let kids = [];
  if (job.state === "downloading") {
    const pct = job.total ? Math.floor((job.done * 100) / job.total) : 0;
    kids = [h("p", {}, h("b", {}, "Downloading image support… "), pct + "% of " + fmtSize(job.total)),
      h("div", { class: "progress" }, h("i", { style: "width:" + pct + "%" }))];
  } else if (v.have && v.flag) {
    kids = [h("p", {}, h("b", {}, "Image support is on. "), "The chat can read pictures you attach (" + v.file + ")."),
      h("p", { class: "muted" }, "If a chat is running, stop it and start it again to load image support.")];
  } else if (v.have) {
    kids = [h("p", { class: "note" }, v.why)];
  } else if (v.available) {
    kids = [h("p", {}, h("b", {}, "This model can also read images. "), "It needs one more file from the same repository."),
      job.state === "error" ? h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, job.error)) : null,
      h("div", { class: "actions" }, h("button", { class: "btn small", onclick: getVision }, icon("download"),
        "Add image support (" + fmtSize(v.available.size) + ")"))];
  } else if (job.state === "error") {
    kids = [h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, job.error))];
  }
  box.hidden = !kids.length;
  box.replaceChildren(...kids.filter(Boolean));
}
async function loadVision(wasDownloading) {
  clearTimeout(visionTimer);
  const g = ++visionGen;
  let v = null;
  try { v = await apiSoft("/api/vision?id=" + encodeURIComponent(chatModel)); } catch (e) {}
  if (g !== visionGen || view !== "v-done" || !v || v.error) return;
  renderVision(v);
  const state = (v.job || {}).state;
  if (state === "downloading") visionTimer = setTimeout(() => loadVision(true), 1000);
  else if (wasDownloading && state === "done") {        // the command now loads the projector: show it
    let d = null;
    try { d = await apiSoft(chatUrl()); } catch (e) {}
    if (d && d.preview && !(S.chat && ["starting", "running"].includes(S.chat.state))) renderChatStart($("#done-next"), d.preview);
  }
}
async function getVision() {
  let r;
  try { r = await apiSoft("/api/vision/get", { id: chatModel }); } catch (e) { r = { error: UNREACHABLE }; }
  if (r.error) { say(r.error); renderVision({ available: null, job: { state: "error", error: r.error } }); return; }
  loadVision(true);
}

// A slow speed test: the reasons model_setup.diagnose_speed found on this computer, each with what to do.
function renderSpeedNotes(notes) {
  const box = $("#speed-notes");
  notes = notes || [];
  box.hidden = !notes.length;
  box.replaceChildren(...(notes.length ? [h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" },
    h("b", {}, "Why it is slow"),
    h("ul", { class: "reasons" }, notes.map((n) => h("li", {}, n.text + " ", h("span", { class: "muted" }, n.fix)))),
    notes.some((n) => n.code === "gpu_unused") ? llamaButton("Get a build that uses it") : null))] : []));
}

// --- Settings presets: the server says which ones this llama-server can run, their exact command and memory -----
let chatPreset = "", chatCtx = null, chatPv = null;
let chatSpec = null, chatThink = null;     // the extras as the server last showed them; null = not asked yet (the server uses what it remembers)
// One place builds the request, so every control (preset, context length, extras, image support) asks for the same thing.
function chatUrl() {
  return "/api/chat?id=" + encodeURIComponent(chatModel) + (chatPreset ? "&preset=" + chatPreset : "") + (chatCtx ? "&ctx=" + chatCtx : "") +
    (chatSpec === null ? "" : "&spec=" + (chatSpec ? 1 : 0)) + (chatThink ? "&think=" + chatThink : "");
}
async function applyExtras(spec, think) {
  chatSpec = spec; chatThink = think;
  let d = null;
  try { d = await apiSoft(chatUrl()); } catch (e) {}
  if (d && d.preview) renderChatStart($("#done-next"), d.preview);
}
const WHERE_FITS = { gpu: "fits your graphics card", partial: "split between graphics card and main memory",
  cpu: "runs from main memory", tight: "a tight fit: it may not load", no: "too big for this computer" };
function memText(m) {
  if (!m) return "";
  return "Needs " + ({ at_most: "at most ", at_least: "at least " }[m.bound] || "about ") + (m.need_mb / 1024).toFixed(1) + " GB · " +
    (WHERE_FITS[m.where] || "") + " · " + m.ctx.toLocaleString("en-US") + " tokens of context";
}
function presetPicked(pv) {
  const list = (pv && pv.presets) || [];
  return list.find((x) => x.id === chatPreset && x.available) || list.find((x) => x.id === pv.preset) || null;
}
function settingsPanel(pv, open, contextOpen) {
  if (!pv.presets || !pv.presets.length) return null;
  const picked = presetPicked(pv);
  const rows = pv.presets.map((x) => {
    const on = picked && picked.id === x.id;
    const body = [h("b", {}, x.label), h("span", {}, x.text),
      x.memory ? h("span", { class: "mem " + x.memory.where }, memText(x.memory)) : null,
      x.memory && x.memory.note ? h("span", { class: "muted" }, x.memory.note) : null,
      x.available ? null : h("span", { class: "why" }, x.why)];
    return x.available
      ? h("button", { class: "preset", "aria-pressed": on ? "true" : "false", onclick: () => { chatPreset = x.id; renderChatStart($("#done-next"), pv); } }, ...body)
      : h("div", { class: "preset off", "aria-disabled": "true" }, ...body);
  });
  const first = pv.presets.find((x) => x.memory_error);
  const ctxIn = h("input", { type: "number", min: "256", max: "1048576", step: "256", inputmode: "numeric", "aria-label": "Context length in tokens", value: chatCtx || "" });
  return h("details", { class: "terminal settings", id: "chat-settings", open },
    h("summary", {}, "Settings (change before you start)"),
    h("div", { class: "terminal-body" },
      h("div", { class: "presets", role: "group", "aria-label": "How will you use it?" }, ...rows),
      extrasPanel(pv),
      first && !pv.presets.some((x) => x.memory) ? h("p", { class: "muted" }, "Memory needed: could not read the model file (" + first.memory_error + ").") : null,
      h("details", { class: "explain", id: "chat-context", open: contextOpen }, h("summary", {}, icon("info"), "Set the context length yourself"),
        h("div", { class: "terminal-body" },
          h("p", { class: "muted", style: "margin:0 0 8px" }, "The context is how much of the conversation the model can see at once, in tokens (a token is about 3/4 of a word). More context needs more memory."),
          h("div", { class: "actions" }, ctxIn, h("button", { class: "btn small", onclick: () => applyCtx(ctxIn.value) }, "Use this length"))))));
}
// Extras that go with any preset above. Whether each is offered, and why not, is the server's call (rule 3): it knows what
// this llama-server lists. The command shown is always the one the server built with the extras included.
function extrasPanel(pv) {
  const e = pv.extras;
  if (!e) return null;
  const spec = e.spec, think = e.think;
  const specCard = spec.available
    ? h("button", { class: "preset", "aria-pressed": pv.spec ? "true" : "false", onclick: () => applyExtras(!pv.spec, pv.think) }, h("b", {}, spec.label), h("span", {}, spec.text))
    : h("div", { class: "preset off", "aria-disabled": "true" }, h("b", {}, spec.label), h("span", {}, spec.text), h("span", { class: "why" }, spec.why));
  const thinkBody = [h("b", {}, think.label), h("span", {}, think.text)];
  let choices = null;
  if (think.available) {
    choices = h("div", { class: "presets", role: "group", "aria-label": "Thinking limit" }, ...think.options.map((o) =>
      h("button", { class: "preset", "aria-pressed": pv.think === o.id ? "true" : "false", onclick: () => applyExtras(pv.spec, o.id) }, h("b", {}, o.label), h("span", {}, o.text))));
  } else thinkBody.push(h("span", { class: "why" }, think.why));
  return h("div", { class: "extras" },
    h("p", { class: "rows-title" }, "Extras (optional)"),
    h("div", { class: "presets one" }, specCard),
    h("div", { class: think.available ? "extras-think" : "preset off", ...(think.available ? {} : { "aria-disabled": "true" }) }, ...thinkBody),
    choices);
}
async function applyCtx(value) {
  const n = parseInt(value, 10);
  chatCtx = n >= 256 && n <= 1048576 ? n : null;
  let d = null;
  try { d = await apiSoft(chatUrl()); } catch (e) {}
  if (d && d.preview) renderChatStart($("#done-next"), d.preview);
}

// The first view of the chat controls: what it will run, or why it cannot run yet. The server decides both (rule 3).
function renderChatStart(next, pv) {
  const kids = [];
  const isOpen = (id) => $(id)?.getAttribute("open") != null;
  const settings = $("#chat-settings");
  const focus = document.activeElement;
  const label = (el) => el.getAttribute("aria-label") || (el.querySelector("b") || el).textContent;
  const settingsFocused = focus && settings && settings.contains(focus);
  chatPv = pv;
  if (pv && pv.ctx && chatCtx == null) chatCtx = pv.ctx;     // the context this model last ran with
  if (pv && typeof pv.spec === "boolean") { chatSpec = pv.spec; chatThink = pv.think; }     // what the server says is on, which may be less than was asked
  if (!pv) {                                         // not a model this page offered (e.g. a terminal download)
    kids.push(h("p", {}, "Choose the model from the terminal to start it."), serveFromTerminal());
  } else if (pv.missing || pv.refused) {
    kids.push(h("p", { class: "note" }, pv.missing || pv.refused));
  } else {
    // The way to start comes first, then the settings: on a laptop screen the button must not sit below all of them.
    const picked = presetPicked(pv);
    if (pv.busy) {
      kids.push(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" },
        h("b", {}, busyText(pv.busy)), pv.busy.free_port ? " Port " + pv.busy.free_port + " is free." : " No free port was found near it.")),
        h("div", { class: "actions" }, pv.busy.free_port ? h("button", { class: "btn primary", onclick: () => startChat(pv.busy.free_port) },
          icon("chat"), "Start on port " + pv.busy.free_port) : null),
        lookedDetails(pv.busy));
    } else {
      kids.push(h("p", { class: "muted" }, "llama.cpp answers only once a model is loaded into it. ",
          h("b", {}, "Start the Model"), " loads this model into llama-server; when it is ready, choose Open the chat, Translate or Tasks."),
        h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => startChat() }, icon("chat"), "Start the Model")),
        picked && picked.memory && ["tight", "no"].includes(picked.memory.where) ? h("p", { class: "note" }, picked.label + ". " + memText(picked.memory) + ".") : null,
        h("p", { class: "muted", style: "margin-top:10px" }, "It runs until you press Stop here, or stop the setup page (Ctrl+C in its terminal)."));
    }
    const cmd = (picked && picked.cmd) || pv.cmd;
    if (cmd) kids.push(h("details", { class: "terminal", id: "chat-command", open: isOpen("#chat-command") },
      h("summary", {}, icon("terminal"), "Startup command"),
      h("div", { class: "terminal-body" }, h("p", { class: "cmd-label" }, "It runs:"), cmdRow(cmd))));
    kids.push(settingsPanel(pv, isOpen("#chat-settings"), isOpen("#chat-context")), serveFromTerminal());
  }
  fill(next, kids);
  const updated = $("#chat-settings");
  if (settingsFocused && updated) {
    const match = Array.from(updated.querySelectorAll(focus.tagName.toLowerCase())).find((el) => label(el) === label(focus));
    (match || updated.querySelector("summary")).focus();
  }
}

function renderChatHeading(state) {
  const heading = { starting: "Loading the model…", running: "Model running", stopping: "Stopping the model…",
    failed: "Model could not start", stopped: "Model stopped" }[state];
  if (heading) $("#done-title").textContent = heading;
  $("#d-badge").hidden = state !== "running";
}

async function startChat(port) {
  const body = { id: chatModel };
  if (port) body.port = port;
  const picked = presetPicked(chatPv);
  if (picked) body.preset = picked.id;
  if (chatCtx) body.ctx = chatCtx;
  if (chatPv && typeof chatPv.spec === "boolean") { body.spec = chatPv.spec; body.think = chatPv.think; }
  const g = ++chatGen;
  const next = $("#done-next"), box = $("#chat-box");
  const focus = next.contains(document.activeElement) || box.contains(document.activeElement);
  fill(next, serveFromTerminal());
  fill(box, h("p", {}, "Starting llama-server…"), h("div", { class: "progress busy" }, h("i", {})));
  renderChatHeading("starting");
  if (focus) $("#done-title").focus();
  say($("#done-title").textContent);
  let r;
  try { r = await apiSoft("/api/chat/start", body); } catch (e) { r = { error: UNREACHABLE }; }
  if (g !== chatGen) return;
  if (view !== "v-done") return updateVisibleChat(r);
  if (r.error) return renderChatRefused(r);
  renderChat(r);
  pollChat();
}

function renderChatRefused(r) {
  const b = r.port_busy;
  renderChatHeading("failed");
  fill("#chat-box", h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, r.error)),
    h("div", { class: "actions" }, b && b.free_port ? h("button", { class: "btn primary", onclick: () => startChat(b.free_port) }, icon("chat"), "Start on port " + b.free_port)
      : h("button", { class: "btn", onclick: () => startChat() }, "Try again")),
    b ? lookedDetails(b) : null);
  say(r.error);
}

let chatKey = "", chatPre = null;       // the panel shown now, and its output element (updated in place by polls)
const logText = (c) => (c.log || []).slice(-60).join("\n");
function chatLog(c, open) {
  chatPre = h("pre", { class: "log" }, logText(c));
  if (!(c.log && c.log.length) && !["starting", "running"].includes(c.state)) return null;
  return h("details", { class: "terminal", open: open ? "" : null }, h("summary", {}, icon("terminal"), "llama-server's output"), chatPre);
}

function stopButton(after) {
  return h("button", { class: "btn", onclick: async () => {
    const g = ++chatGen;
    const box = $("#chat-box");
    const focus = box.contains(document.activeElement);
    fill(box, h("p", {}, "Waiting for llama-server to stop…"));
    renderChatHeading("stopping");
    if (focus) $("#done-title").focus();
    say($("#done-title").textContent);
    let r;
    try { r = await apiSoft("/api/chat/stop", {}); } catch (e) { r = { error: "Could not reach the server to stop the model. Try Stop again." }; }
    if (g !== chatGen) return;
    if (view !== "v-done") return updateVisibleChat(r);
    if (r.error) {
      chatKey = "";
      renderChat(S.chat || {});
      box.prepend(h("p", { role: "status" }, r.error));
      pollChat();
      return;
    }
    after(r);
  } }, "Stop");
}

function renderChat(c) {
  const box = $("#chat-box");
  S.chat = c;                                       // the first screen offers Open / Stop from this too
  const key = [c.state, c.port, c.cmd, c.error, c.model, c.note, (c.pages || []).map((p) => p.url).join(",")].join("|");
  if (key === chatKey && chatPre) {                 // same state: keep the controls (focus) and the open output
    chatPre.replaceChildren(logText(c));
    return;
  }
  chatKey = key;
  renderWarn();
  renderChatHeading(c.state);
  const cmd = c.cmd ? h("details", { class: "terminal" }, h("summary", {}, icon("terminal"), "Command details"),
    h("div", { class: "terminal-body" }, cmdRow(c.cmd))) : null;
  const again = (label) => h("button", { class: "btn primary", onclick: () => startChat(c.port) }, icon("chat"), label);
  const stopped = (r) => {
    chatGen++;
    if (lastDone && lastDone.local && r.state === "stopped") {
      S.chat = r;
      renderWarn();
      return done(lastDone);
    }
    renderChat(r);
  };
  if (c.state === "starting") {
    fill(box, h("p", {}, h("b", {}, "Starting llama-server and loading " + c.model + " into it… "), "This can take a minute; then choose what to do with it."),
      h("div", { class: "progress busy" }, h("i", {})), h("div", { class: "actions" }, stopButton(stopped)), chatLog(c, false), cmd);
  } else if (c.state === "running") {
    fill(box, h("p", {}, h("b", {}, "The model is running. "), c.url ? c.model + " is loaded in llama.cpp and answers at " + c.url : c.model + " is loaded."),
      ...(c.note ? [h("div", { class: "notice" }, h("div", { class: "notice-body" }, c.note))] : []),
      ...(c.decision_only ? [h("div", { class: "notice", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, h("b", {}, "A decision model, not a chat. "), c.decision_note || ""))] : c.speech_only ? [h("div", { class: "notice", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, c.speech_note || ""))] : c.url ? [] : [guardMissing(c)]),
      ...(chatPages(c).length ? [nextSteps(c)] : []),
      h("div", { class: "actions" }, chatPages(c).length ? null : openChatLink(c, "btn primary"), stopButton(stopped)), clientsPanel(), chatLog(c, false), cmd);
  } else if (c.state === "failed") {
    fill(box, h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, c.error || "llama-server stopped.")),
      h("div", { class: "actions" }, again("Try again")), chatLog(c, true), cmd);
  } else if (c.state === "stopped") {
    box.replaceChildren(h("p", {}, "The model is stopped."), h("div", { class: "actions" }, again("Start the Model")));
  } else {
    box.replaceChildren();
  }
  say({ starting: "Starting the chat", running: "The chat is running", failed: c.error || "The chat failed", stopped: "The chat is stopped" }[c.state] || "");
}

function pollChat() {
  clearTimeout(chatTimer);
  const g = ++chatGen;
  const tick = async () => {
    if (g !== chatGen || view !== "v-done") return;             // left the screen, or a newer poll took over
    let d;
    try { d = await apiSoft("/api/chat"); } catch (e) { chatTimer = setTimeout(tick, 2000); return; }
    if (g !== chatGen || view !== "v-done") return;
    const c = d.chat || {};
    renderChat(c);
    if (c.state === "starting" || c.state === "running") chatTimer = setTimeout(tick, c.state === "starting" ? 1000 : 3000);
  };
  chatTimer = setTimeout(tick, 1000);
}

function fail(msgOrJob, recovery = {}) {
  const job = typeof msgOrJob === "object" && msgOrJob ? msgOrJob : null;
  const stopped = job && job.state === "cancelled";
  const terminal = job && job.source === "terminal";
  const model = recovery.model || (job && job.id && !terminal ? job : null);
  const cmds = (job && job.commands) || (model && model.commands) || [];
  const heading = recovery.title || (stopped ? "Download stopped" : job ? "Download failed" : "Setup could not load");
  const text = stopped ? "Any downloaded files and partial files were kept." : job ? (job.error || "The download failed.") : msgOrJob;
  $("#error-title").textContent = heading;
  $("#e-badge").hidden = stopped;
  $("#e-text").textContent = text;
  $("#e-hint").textContent = terminal ? "Check the terminal where you started the download." : stopped && !model
    ? "Select the same model to continue downloading it." : "";
  fill("#e-terminal-box", terminalDetails(cmds, "Continue from a terminal"));
  const retry = $("#retry");
  retry.textContent = stopped ? "Resume download" : model ? "Retry download" : "Try again";
  retry.hidden = Boolean(job && !model);
  retry.onclick = recovery.retry || (model ? () => install(model) : () => location.reload());
  $("#e-home").hidden = !(job || recovery.title);
  show("v-error");
  say(heading + ". " + text);
}

// --- What to type into other programs to use the running llama-server (utils/clients.py) -----------------------
function clientsPanel() {
  const body = h("div", { class: "terminal-body" }, h("p", { class: "muted" }, "Loading…"));
  loadClients(body);
  return h("details", { class: "explain" }, h("summary", {}, icon("layers"), "Use it from other programs"), body);
}
// What to do with the running model. The server lists the pages (c.pages): llama.cpp's own chat, then this project's
// Translation, Tasks and (for a model that reports decisions) Decisions pages, all on the guarded address, so each talks to this model through the guard. Only pages the
// server listed are shown (rule 3): none while the chat starts, or when there is no guarded address.
const NEXT = {
  chat: ["chat", "Open the chat", "Ask anything in llama.cpp's own chat page"],
  translation: ["translation", "Translate", "Between languages, formal or informal"],
  tasks: ["layers", "Tasks", "Summarize, explain code or rewrite; drop a file in"],
  decisions: ["checkCircle", "Open Decisions", "Typed questions about a text, answered with probabilities"],
};
// The use picked on the first screen comes first (Translation -> Translate); the others stay, in the server's order.
const FIRST_FOR_USE = { translation: "translation" };
function chatPages(c) {
  const pages = c.state === "running" ? (c.pages || []).filter((p) => NEXT[p.id]) : [];
  const first = FIRST_FOR_USE[use];
  return first ? pages.filter((p) => p.id === first).concat(pages.filter((p) => p.id !== first)) : pages;
}
function nextSteps(c) {
  const pages = chatPages(c);
  if (!pages.length) return null;
  return h("div", { class: "next-steps", id: "next-steps" },
    h("p", {}, h("b", {}, "What would you like to do? "), "Each opens in a new tab and uses " + c.model + "."),
    h("div", { class: "tiles" }, ...pages.map((p) => h("a", { class: "tile", href: p.url, target: "_blank", rel: "noopener noreferrer", "data-page": p.id, "data-look": p.id !== "chat" },
      h("span", { class: "tile-icon" }, icon(NEXT[p.id][0])), h("b", {}, NEXT[p.id][1]), h("span", {}, NEXT[p.id][2])))));
}

// "Open the chat" goes to the guarded address. When that could not be opened, c.url is null and the way out is said.
function openChatLink(c, cls) {
  return c.url ? h("a", { class: cls, href: c.url, target: "_blank", rel: "noopener noreferrer" }, icon("external"), "Open the chat") : null;
}
function guardMissing(c) {
  return h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, c.guard_error || "The chat has no address to open."));
}
async function loadClients(body) {
  let d = null;
  try { d = await apiSoft("/api/clients"); } catch (e) {}
  if (!d || !Array.isArray(d.clients)) { body.replaceChildren(h("p", { class: "muted" }, (d && d.error) || "Could not get the details.")); return; }
  body.replaceChildren(...d.clients.flatMap((c) => [
    h("p", { class: "cmd-label" }, c.label),
    c.kind === "missing" ? h("p", { class: "note" }, c.text)
      : c.kind === "cmd" ? cmdRow(c.text)
      : h("div", { class: "cmd" }, h("pre", { class: "snippet" }, c.text), copyBtn(c.text)),
    c.note ? h("p", { class: "muted" }, c.note) : null].filter(Boolean)));
}
