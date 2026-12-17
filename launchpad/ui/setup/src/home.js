// --- Views and the URL: every top-level view has an address, so browser Back/Forward and bookmarks work -------
const NAV = { "": "home-btn", "#models": "models-btn", "#labs": "labs-btn", "#settings": "tools-btn" };
// Addresses of views that moved to the New models page (/barometer): old bookmarks and links still land there.
const MOVED = { "#radar": "/barometer", "#history": "/barometer#changes" };
const WIZARD = { "v-use": 1, "v-wait": 1, "v-pick": 1, "v-install": 2, "v-done": 3, "v-error": 2 };
const AWAY = ["v-labs", "v-tools", "v-llama", "v-models"];
let view = "", jobLive = false, homeTimer, homeVersion = 0;
let returnModel = null;
const activeChat = (c) => c && ["starting", "running"].includes(c.state);
function chatViewKey(c = {}) {
  return JSON.stringify([c.state, c.model, c.model_path, c.url, c.api_url, c.pages, c.router,
    c.guard_error, c.decision_only, c.decision_note, c.error]);
}

function show(id) {
  const changed = id !== view;
  if (!AWAY.includes(view) && AWAY.includes(id)) returnModel = view === "v-done" ? lastDone : null;
  view = id;
  if (id !== "v-use") { clearTimeout(homeTimer); homeVersion++; }
  const home = id === "v-use" && $("#chooser").hidden;
  $("#home-title").hidden = !home;
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== id));
  $("#warn").hidden = !["v-use", "v-pick"].includes(id);       // where it changes the decision; tools/done say it too
  renderSteps(home || (id === "v-done" && lastDone && lastDone.local) ? 0 : WIZARD[id] || 0);
  if (!changed) return;
  window.scrollTo(0, 0);
  if (booted) { const t = home ? $("#home-title") : $("#" + id.slice(2) + "-title"); if (t && t.focus) t.focus(); }   // tells screen readers the view changed
}

function renderSteps(n) {
  const el = $("#steps");
  el.hidden = !n;
  if (!n) return;
  el.replaceChildren(...["Choose", "Download", "Run"].map((label, i) =>
    h("li", { class: i + 1 < n ? "past" : "", "aria-current": i + 1 === n ? "step" : null },
      h("span", { class: "n" }, i + 1 < n ? icon("check") : String(i + 1)), h("span", { class: "label" }, label))));
}

function markNav(hash) {
  for (const [hh, id] of Object.entries(NAV)) {
    const b = $("#" + id);
    if (hh === hash) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  }
}

function navigate(hash) {
  if ((location.hash || "") === hash) return route();
  if (hash) { location.hash = hash; return; }                         // the "hashchange" event calls route()
  try { history.pushState(null, "", location.pathname + location.search); } catch (e) {}
  return route();
}

function route(fromHistory = false) {
  const hash = location.hash === "#tools" ? "#settings" : location.hash || "";
  if (Object.hasOwn(MOVED, hash)) return location.replace(MOVED[hash]);
  const open = { "#labs": openLabs, "#settings": openTools, "#llama": openLlama, "#models": openModels }[hash];
  markNav(hash === "#llama" ? "#settings" : open ? hash : "");
  return open ? open() : goHome(fromHistory);
}
window.addEventListener("hashchange", () => route(true));

async function goHome(fromHistory) {
  if (view === "v-done" || view === "v-error") jobLive = false;
  const request = ++homeVersion;
  let j = { state: "idle" };
  try { j = await apiSoft("/api/progress"); } catch (e) {}
  if (request !== homeVersion) return;
  if (["downloading", "testing"].includes(j.state) || (jobLive && ["done", "error", "cancelled"].includes(j.state))) {
    view = ""; watch(); return;
  }
  // Browser Back restores the model settings. An explicit Home click opens the launcher.
  if (fromHistory && returnModel && AWAY.includes(view)) return done(returnModel);
  await loadHome();
}

function renderMachine() {
  const gpu = S.gpu ? S.gpu + (S.vram_gb ? ", " + S.vram_gb + " GB" : "") : S.other_gpu || "";
  const summary = S.ram_gb + " GB memory · " + (gpu || (S.mode === "gpu" ? "GPU" : "CPU"));
  $("#use-sub").textContent = "We’ll check which models fit this computer.";
  setKids($("#machine-summary"), icon(gpu ? "gpu" : "monitor"), summary);
  $("#machine-detail").textContent = [S.cores ? S.cores + " CPU threads" : "",
    S.mode === "gpu" ? "GPU acceleration" : "CPU mode"].filter(Boolean).join(" · ");
}

function showChooser(on) {
  $("#chooser").hidden = !on;
  for (const id of ["home-model", "home-actions"]) $("#" + id).hidden = on;
  $("#home-error").textContent = "";
}

// The file list is authoritative. A previous download may have been removed or replaced.
async function loadHome(refreshChat = booted) {
  const version = ++homeVersion;
  clearTimeout(homeTimer);
  const local = apiSoft("/api/models?inventory=1").catch(() => null);
  if (refreshChat) {
    try {
      const current = await apiSoft("/api/chat");
      if (version !== homeVersion) return;
      if (current.chat) S.chat = current.chat;
    } catch (e) { /* a running model is checked again by followHome */ }
  }
  const data = await local;
  if (version !== homeVersion) return;
  watchStorage(data);
  const models = ((data && data.models) || []).filter((m) => m.kind === "model")
    .sort((a, b) => (b.modified || 0) - (a.modified || 0));
  const other = (data && data.other) || [];
  const readable = models.filter((m) => !m.header_error);
  const c = S.chat || {};
  const name = (c.model_path || "").split(/[\\/]/).pop();
  const model = readable.find((m) => m.path ? m.path === c.model_path : m.id === name)
    || readable.find((m) => m.id === S.installed || m.id === S.installed + ".gguf")
    || readable.find(m => m.availability === "Ready to run") || readable[0] || models[0];
  renderWarn();
  if (!model && !other.length && !activeChat(c) && c.state !== "failed") {
    renderUse();
    if (!data || data.error) $("#home-error").textContent = "Could not check your local models. Open My models to try again.";
    return;
  }
  showChooser(false);
  const box = $("#home-model");
  box.replaceChildren();
  const open = async (selected, quick) => {
    if (version !== homeVersion || activeChat(S.chat)) return;
    ++homeVersion;
    clearTimeout(homeTimer);
    use = "";
    const selection = { local: true, id: selected.library ? selected.id : "local:" + selected.id, title: selected.library ? selected.name : selected.id };
    await done(selection, quick);
    if (!quick && view === "v-done" && lastDone === selection) {
      const settings = $("#done-next").querySelector("#chat-settings");
      if (settings) { settings.setAttribute("open", ""); settings.querySelector("summary").focus(); }
    }
  };
  if (models.length) {
    const ordered = [model, ...models.filter((m) => m !== model)];
    box.append(h("section", { class: "inventory" },
      h("h2", {}, "Launchpad models", h("span", { class: "pill" }, models.length)),
      h("ul", { class: "card model-rows" }, ordered.map((m, i) => {
        const running = activeChat(c) && (m.path ? m.path === c.model_path : m.id === name);
        const ready = S.llama_server && !m.header_error && (!m.availability || m.availability === "Ready to run") && !activeChat(c);
        return h("li", { class: "model-row" },
          h("div", { class: "model-name" },
            h("b", {}, m.name || m.id.replace(/\.gguf$/i, "")),
            h("p", { class: "muted" }, [m.library ? m.path : m.name ? m.id : "", fmtSize(m.size), m.arch, m.availability].filter(Boolean).join(" · ")),
            m.header_error ? h("p", { class: "home-error" }, "Cannot read the model header. Check this file in My models.") : null),
          running ? h("span", { class: "pill" }, c.state === "running" ? "Running" : "Loading") : null,
          ready ? h("div", { class: "row-actions" },
            h("button", { class: "btn small", "aria-label": "Configure " + (m.library ? m.name : m.id), onclick: () => open(m, false) }, "Configure"),
            h("button", { class: "btn small" + (i ? "" : " primary"), "aria-label": "Start the Model " + (m.library ? m.name : m.id), onclick: () => open(m, true) },
              icon("chat"), "Start the Model")) : null);
      }))));
  }
  if (other.length) box.append(h("section", { class: "inventory" },
    h("h2", {}, "Other local models", h("span", { class: "pill" }, other.length)),
    h("ul", { class: "card model-rows" }, other.map((m) => h("li", { class: "model-row" },
      h("b", { class: "model-name" }, m.name),
      m.lab ? h("a", { class: "btn small", href: m.lab }, m.lab === "/ocr" ? "OCR" : "Speech lab")
        : h("span", { class: "pill" }, m.source + " · Managed by another application"))))));
  if (data && data.searched) box.append(h("details", { class: "stores" },
    h("summary", {}, "Where we looked"), h("ul", {}, h("li", {}, data.dir),
      ...data.searched.map((s) => h("li", {}, s.where + " · " + s.count + " found")))));
  if (!data || data.error) $("#home-error").textContent = "Could not check your local models. Open My models to try again.";
  show("v-use");
  followHome();
}

// A Start or Stop request can finish after the user has left the model screen.
function updateVisibleChat(result) {
  if (!result.state) return;
  S.chat = result;
  if (view === "v-use" && $("#chooser").hidden) return loadHome(false);
  renderWarn();
  if (view === "v-models") { renderRouter(); renderModels(); pollRouter(); }
  if (view === "v-use" || view === "v-pick") { ++homeVersion; followHome(); }
}

// Do not replace links or take focus on unchanged polls. Ignore answers from a previous view or run.
function followHome() {
  clearTimeout(homeTimer);
  if (!["v-use", "v-pick"].includes(view) || !activeChat(S.chat)) return;
  const version = homeVersion;
  homeTimer = setTimeout(async () => {
    if (version !== homeVersion) return;
    let next;
    try { next = (await apiSoft("/api/chat")).chat; } catch (e) {}
    if (version !== homeVersion) return;
    if (!next) {
      $("#home-error").textContent = UNREACHABLE;
    } else {
      $("#home-error").textContent = "";
      if (chatViewKey(next) !== chatViewKey(S.chat)) {
        S.chat = next;
        if (view === "v-use" && $("#chooser").hidden) return loadHome(false);
        renderWarn();
      }
    }
    followHome();
  }, S.chat.state === "starting" ? 1000 : 3000);
}

async function stopHome() {
  const version = ++homeVersion;
  clearTimeout(homeTimer);
  let result;
  try { result = await apiSoft("/api/chat/stop", {}); } catch (e) {}
  if (version !== homeVersion) return;
  if (!result || result.error || !result.state) {
    $("#home-error").textContent = (result && result.error) || UNREACHABLE;
    followHome();
    return;
  }
  S.chat = result;
  renderWarn();
  if (view === "v-use" && $("#chooser").hidden) await loadHome(false);
}

function renderWarn() {
  const warn = $("#warn");
  warn.replaceChildren();
  const c = S.chat || {};
  if (activeChat(c)) {
    const running = c.state === "running";
    const pages = chatPages(c);
    const links = pages.map((p, i) => h("a", { class: "btn" + (i ? "" : " primary"), href: p.url,
      target: "_blank", rel: "noopener noreferrer", "data-page": p.id }, icon(NEXT[p.id][0]), NEXT[p.id][1]));
    if (running && !links.length && !c.decision_only && c.url) links.push(openChatLink(c, "btn primary"));
    warn.append(h("div", { class: "card launch" },
      h("span", { class: "pill" + (running ? " good" : ""), role: "status" }, icon(running ? "checkCircle" : "hourglass"),
        running ? "Running locally" : "Loading model…"),
      h("h2", {}, c.model),
      c.model_path && h("p", { class: "muted" }, "Keep storage connected until you stop the model. It may still need its files."),
      c.decision_only && c.decision_note ? h("p", { class: "muted" }, c.decision_note) : null,
      running && !links.length ? guardMissing(c) : null,
      h("div", { class: "actions" }, ...links, h("button", { class: "btn", onclick: stopHome }, "Stop")),
      running && c.api_url ? clientsPanel() : null));
  } else if (c.state === "failed") {
    warn.append(h("div", { class: "notice warn", role: "alert" }, icon("alert"),
      h("div", { class: "notice-body" }, h("b", {}, "Model stopped. "), c.error || "Check the model and its settings before trying again.", chatLog(c, false))));
  }

  if (!S.llama_server) {
    const li = S.llama_install || {};
    const broken = S.llama && S.llama.need === "broken";
    const button = llamaButton("Install llama.cpp");
    warn.append(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" },
      h("b", {}, broken ? "llama-server was found at " + S.llama.found + ", but it does not start. " : "llama.cpp is not installed yet. "),
      "You can download models now; running them and the speed test need llama.cpp. ",
      button ? h("div", { class: "actions" }, button) : li.install_cmd ? ["Install it with:", cmdRow(li.install_cmd)] : li.install || LLAMA_BUILDS)));
  } else if (S.gpu_unused) {
    const button = llamaButton("Get a build that uses it");
    warn.append(h("div", { class: "notice info", role: "status" }, icon("info"), h("div", { class: "notice-body" },
      "This llama.cpp build cannot use your graphics card, so models will run on the processor.",
      button ? h("div", { class: "actions" }, button) : null)));
  }
}
