// --- My models (utils/local_models.py): what is in the models folder; deleting needs a second, explicit click ----
const KIND = { model: "", incomplete: "Split model with parts missing: it cannot load", projector: "Image support file (mmproj) for a model",
  partial: "Unfinished download: Get the model again to continue it" };
let modelsData = null, modelsAsk = "", modelsError = {}, modelsGen = 0;
// The kinds the filter offers: [key, words, which file sets]. An unfinished download and a split model with parts
// missing are one kind to a person: neither can load.
const MODEL_KINDS = [["all", "All", () => true], ["model", "Models", (m) => m.kind === "model"],
  ["projector", "Image support", (m) => m.kind === "projector"], ["unfinished", "Unfinished", (m) => m.kind === "partial" || m.kind === "incomplete"]];
let modelsShow = "all";
function useLocalModel(m) {
  history.pushState(null, "", location.pathname + location.search);
  markNav("");
  done({ local: true, id: m.library ? m.id : "local:" + m.id, title: m.library ? m.name : m.id });
}
function activeLibraryFile() {
  const c = S.chat || {};
  if (!c.model_path || !modelsData.dir || c.router || !["starting", "running"].includes(c.state)) return "";
  const slash = (path) => path.replace(/\\/g, "/");
  const root = slash(modelsData.dir).replace(/\/$/, "") + "/";
  const file = slash(c.model_path);
  return file.startsWith(root) ? file.slice(root.length) : "";
}
// Three parts, as in Lemonade's model manager: filters in the rail (#models-rail), one short row per file set in the
// list (#models-list), and everything about the chosen one in the panel beside it (#model-detail). A row keeps its
// primary action (Use this model, or the running model's page); the panel holds the rest: facts, Favourite, Pick to
// compare and Delete with its second click.
let modelSelected = "";
function modelDetailsChange(id, action) {
  modelSelected = id;
  renderModels();
  const target = $("#model-detail").querySelector(action) || $("#model-detail").querySelector("h2") || $("#models-title");
  if (target) target.focus();
}
function selectModel(id) {
  modelDetailsChange(id, "h2");
  const panel = $("#model-detail");
  if (panel.scrollIntoView && window.matchMedia && window.matchMedia("(max-width: 1099px)").matches) panel.scrollIntoView({ block: "start" });
}
function modelName(m) {
  const complete = m.kind === "model";
  return m.library ? m.name : complete ? m.name || m.id.replace(/(?:-\d{5}-of-\d{5})?\.gguf$/i, "") : m.id;
}
function modelActive(m) {
  return m.kind === "model" && (m.library ? activeChat(S.chat) && S.chat.model_path === m.path : activeLibraryFile() === m.id);
}
function modelPrimary(m, cls) {
  const active = modelActive(m);
  const pages = active ? chatPages(S.chat) : [];
  if (pages.length) return h("a", { class: cls, href: pages[0].url, target: "_blank", rel: "noopener noreferrer", "data-page": pages[0].id, "data-look": pages[0].id !== "chat" },
    icon(NEXT[pages[0].id][0]), NEXT[pages[0].id][1]);
  return m.kind === "model" && S.llama_server && (!m.availability || m.availability === "Ready to run")
    ? h("button", { class: cls, onclick: () => useLocalModel(m) }, icon("chat"), active ? "Manage model" : "Use this model") : null;
}
// A short status for the row and the panel: words always, colour only as a second signal (DESIGN.md rule 10).
function modelStatus(m) {
  if (modelActive(m)) return [S.chat.state === "running" ? "Running" : "Starting", "good"];
  if (m.availability) return [m.availability, m.availability === "Ready to run" ? "good" : "warn"];
  if (m.kind === "model") return [m.header_error ? "Cannot read the file" : "Ready to run", m.header_error ? "warn" : "good"];
  return [{ incomplete: "Missing parts", projector: "Image support", partial: "Unfinished download", link: "Shortcut: cannot start" }[m.kind] || m.kind, m.kind === "projector" ? "" : "warn"];
}
function modelRow(m) {
  const picked = comparePicked.includes(m.id);
  const [status, tone] = modelStatus(m);
  const chosen = m.id === modelSelected;
  return h("article", { class: "model-row" + (modelActive(m) ? " is-active" : "") + (chosen ? " is-selected" : ""), "data-file": m.id },
    h("div", { class: "model-overview" },
      h("div", { class: "model-heading" },
        h("h2", {}, h("button", { type: "button", class: "model-name", "aria-pressed": String(chosen),
          "aria-controls": "model-detail", onclick: () => selectModel(m.id) }, modelName(m))),
        h("p", { class: "model-meta" }, [m.library ? m.path : modelName(m) !== m.id ? m.id : "", fmtSize(m.size),
          m.quant, m.arch, m.favourite ? "Favourite" : "", picked ? "Picked for comparison" : ""].filter(Boolean).join(" · "))),
      h("span", { class: "pill dot" + (tone ? " " + tone : "") }, status),
      modelPrimary(m, "btn small")));                   // the panel holds the one primary button (DESIGN.md rule 2)
}
function libraryFacts(m) {
  const rows = [["File", m.library ? m.path : m.id], ["From", m.repo], ["Maker", m.maker],
    ["Parameters", m.params || (m.parameters ? m.parameters.toLocaleString() : "")], ["Quantization", m.quant],
    ["Family", m.arch], ["Layers", m.layers ? String(m.layers) : ""],
    ["Trained context", m.train_ctx ? m.train_ctx.toLocaleString("en-US") + " tokens" : ""],
    ["Memory at 2,048 tokens", m.memory ? "about " + fmtSize(m.memory * 1048576) : ""],
    ["Storage", m.library ? [m.source, m.external ? "External" : "Internal"].filter(Boolean).join(" · ") : ""]];
  return h("dl", { class: "model-facts" }, ...rows.filter(([, v]) => v).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}
function modelDetail(m) {
  if (!m) return [h("p", { class: "muted" }, "Choose a model to see its details.")];
  const complete = m.kind === "model";
  const asking = modelsAsk === m.id;
  const downloading = m.availability === "Downloading";
  const pages = modelActive(m) ? chatPages(S.chat) : [];
  const picked = comparePicked.includes(m.id);
  const [status, tone] = modelStatus(m);
  const chips = [h("span", { class: "pill dot" + (tone ? " " + tone : "") }, status),
    complete && !m.header_error && !m.draft && !m.unknown_why ? h("span", { class: "pill" }, "llama.cpp") : null,
    complete && !m.header_error && !m.draft && !m.unknown_why ? h("span", { class: "pill" }, m.vision ? "Text and images" : "Text") : null,
    h("span", { class: "pill" }, fmtSize(m.size)), m.duplicate ? h("span", { class: "pill" }, "Possible duplicate") : null];
  const files = (m.files || []).filter((file) => file !== m.id);
  const del = m.library || downloading ? null : asking
    ? h("div", { class: "notice warn", role: "alert" }, icon("alert"), h("div", { class: "notice-body" },
        h("b", {}, "Delete " + m.id + " (" + fmtSize(m.size) + ")?"), " It is removed from this computer; you can download it again later.",
        h("div", { class: "model-controls" }, h("button", { class: "btn small danger", onclick: () => deleteModel(m.id) }, "Yes, delete"),
          h("button", { class: "btn small", onclick: () => { modelsAsk = ""; modelDetailsChange(m.id, ".model-delete"); } }, "Cancel"))))
    : null;
  const shape = complete && m.header_error ? h("p", { class: "model-meta" }, "Could not read the model file: " + m.header_error) : null;
  return [
    h("h2", { tabindex: "-1" }, modelName(m)),
    h("div", { class: "model-chips" }, ...chips.filter(Boolean)),
    h("div", { class: "model-controls" },
      modelPrimary(m, "btn small primary"),
      pages.length ? h("button", { class: "btn small", onclick: () => useLocalModel(m) }, icon("chat"), "Manage model") : null,
      ...pages.slice(1).map((p) => h("a", { class: "btn small", href: p.url, target: "_blank", rel: "noopener noreferrer", "data-page": p.id, "data-look": p.id !== "chat" },
        icon(NEXT[p.id][0]), NEXT[p.id][1])),
      m.availability ? libButton(m.favourite ? "Unfavourite" : "Favourite", () => favourite(m)) : null,
      complete && S.llama_server && !m.draft && !m.unknown_why && !m.library ? h("button", { class: "btn small model-pick", "aria-pressed": String(picked),
        onclick: () => togglePick(m.id) }, picked ? "Picked" : "Pick to compare") : null,
      m.library || asking || downloading ? null : h("button", { class: "btn small model-delete", "aria-label": "Delete " + m.id,
        onclick: () => { modelsAsk = m.id; modelDetailsChange(m.id, ".danger"); } }, "Delete")),
    m.draft ? h("p", { class: "model-draft" }, m.draft) : null,
    m.unknown_why ? h("p", { class: "model-draft" }, m.unknown_why) : null,
    m.kind === "link" && m.why ? h("p", { class: "model-draft" }, m.why) : null,
    downloading ? h("p", {}, "Wait for the download to finish before starting the model.")
      : m.kind === "incomplete" && m.need ? h("p", {}, "Incomplete file: " + fmtSize(m.size) + " of " + fmtSize(m.need) + ". It cannot load: delete it, or get the model again.")
      : KIND[m.kind] ? h("p", {}, KIND[m.kind]) : null,
    modelsError[m.id] ? h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, modelsError[m.id])) : null,
    del,
    h("h3", { class: "rail-label" }, "Details"), libraryFacts(m), shape,
    files.length ? h("h3", { class: "rail-label" }, "Other files") : null,
    files.length ? h("ul", { class: "reasons" }, files.map((file) => h("li", {}, file))) : null];
}
// The rail's groups: [label, [key, words, test]]. A file set is shown when it passes the chosen item of every group.
function modelGroups(models) {
  const unique = (key) => [...new Set(models.map((m) => m[key]).filter(Boolean))].sort();
  const status = [["Ready to run", (m) => m.availability === "Ready to run" || (!m.availability && m.kind === "model" && !m.header_error)],
    ["Favourites", (m) => m.favourite], ["Possible duplicates", (m) => m.duplicate],
    ["Speed-up draft only", (m) => !!m.draft], ["Needs another llama.cpp build", (m) => !!m.unknown_why], ["Storage offline", (m) => m.offline],
    ["Internal storage", (m) => m.availability && !m.external], ["External storage", (m) => m.external]];
  return [["Status", status.filter(([, test]) => models.some(test))],
    ["Family", unique("arch").map((a) => [a, (m) => m.arch === a])],
    ["Application", unique("source").length > 1 ? unique("source").map((s) => [s, (m) => m.source === s]) : []]];
}
let modelsPick = {};                       // group label -> the chosen item's words ("" or missing: any)
function renderRail(d) {
  const shown = MODEL_KINDS.find((k) => k[0] === modelsShow) || MODEL_KINDS[0];
  const filter = $("#models-filter");
  filter.replaceChildren(...MODEL_KINDS.map(([key, label, test], index) => h("button", {
    class: "rail-item", type: "button", "aria-pressed": String(key === shown[0]),
    onclick: () => { modelsShow = key; renderModels(); filter.children[index].focus(); } }, label, h("span", { class: "count" }, String(d.models.filter(test).length)))));
  const groups = modelGroups(d.models).filter(([, items]) => items.length);
  for (const [label] of modelGroups(d.models)) if (!groups.some(([l, items]) => l === label && items.some(([w]) => w === modelsPick[label]))) delete modelsPick[label];
  $("#models-groups").replaceChildren(...groups.map(([label, items]) => h("div", {},
    h("p", { class: "rail-label" }, label),
    h("div", { class: "rail-list", role: "group", "aria-label": label }, ...items.map(([words, test]) => h("button", {
      class: "rail-item", type: "button", "aria-pressed": String(modelsPick[label] === words),
      onclick: (e) => { modelsPick[label] = modelsPick[label] === words ? "" : words; limit = 60; renderModels();
        const again = Array.from($("#models-groups").querySelectorAll("button")).find((b) => b.getAttribute("data-key") === label + "|" + words);
        if (again) again.focus(); }, "data-key": label + "|" + words },
      words, h("span", { class: "count" }, String(d.models.filter(test).length))))))));
  return (m) => shown[2](m) && groups.every(([label, items]) => !modelsPick[label] || items.find(([w]) => w === modelsPick[label])[1](m));
}
function renderModels() {
  const d = modelsData;
  if (!d) return;
  $("#models-sum").textContent = d.models.length
    ? plural(d.models.length, "file set") + " · " + fmtSize(d.total) + " · " + fmtSize(d.free) + " free in Launchpad"
    : "Nothing in the models folder yet. " + fmtSize(d.free) + " free.";
  $("#models-runtime").hidden = S.llama_server || !d.models.some((m) => m.kind === "model");
  const passes = renderRail(d);
  comparePicked = comparePicked.filter((id) => d.models.some((m) => m.id === id && m.kind === "model"));
  const rows = d.models.filter(passes).filter(matchesModel);
  if (sorting) rows.sort((a, b) => sorting === "Name" ? (a.name || a.id).localeCompare(b.name || b.id)
    : sorting === "Size" ? b.size - a.size : b.modified - a.modified);
  const ordered = sorting ? rows : rows.filter((m) => m.kind === "model").concat(rows.filter((m) => m.kind !== "model"));
  const shown = ordered.slice(0, limit);
  if (!shown.some((m) => m.id === modelSelected))
    modelSelected = (shown.find(modelActive) || shown[0] || {}).id || "";
  $("#models-list").replaceChildren(...(ordered.length || !d.models.length ? shown.map(modelRow)
    : [h("p", { class: "muted" }, "Nothing here matches your filters.")]));
  if (ordered.length > limit) $("#models-list").append(libButton("Show more", () => { limit += 60; renderModels(); }));
  $("#model-detail").hidden = !d.models.length;
  $("#model-detail").replaceChildren(...modelDetail(shown.find((m) => m.id === modelSelected)).filter(Boolean));
  renderCompare();
}

// --- Compare (utils/compare.py): the same prompts on 2-3 models, one after another; answers side by side ---------
let comparePicked = [], compareData = null, compareTimer = null, compareGen = 0;
function togglePick(id) {
  comparePicked = comparePicked.includes(id) ? comparePicked.filter((x) => x !== id) : comparePicked.concat(id).slice(-3);
  modelDetailsChange(id, ".model-pick");
}
const CMP_STATE = { waiting: "Waiting", loading: "Loading", asking: "Asking", done: "Done", failed: "Failed", stopped: "Stopped" };
function renderCompare() {
  const box = $("#compare-box");
  const c = compareData && Array.isArray(compareData.models) && Array.isArray(compareData.prompts) ? compareData : null;
  const models = (modelsData && modelsData.models.filter((m) => !m.library && m.kind === "model")) || [];
  const kids = [];
  if (c && c.state === "running") {
    kids.push(h("p", {}, h("b", {}, "Comparing… "), "Each model is loaded in turn, so only one is in memory at a time."),
      h("ul", { class: "reasons" }, c.models.map((m) => h("li", {}, (CMP_STATE[m.state] || m.state) + " " + m.file +
        (m.state === "asking" ? " (" + m.results.length + " of " + c.prompts.length + " answers)" : "")))),
      h("div", { class: "actions" }, h("button", { class: "btn small", onclick: stopCompare }, "Stop")));
  } else if (c && c.models.length && ["done", "stopped"].includes(c.state)) {
    kids.push(h("p", {}, h("b", {}, c.state === "done" ? "Comparison finished. " : "Comparison stopped. "),
      "Speeds are measured by llama-server on this computer. Judge the answers yourself: a few prompts cannot rank models."));
    kids.push(h("div", { class: "cmp-grid", style: "--cols:" + c.models.length }, c.models.map((m) => h("div", { class: "cmp-col" },
      h("b", { class: "wrap" }, m.file),
      m.state === "failed" ? h("p", { class: "why" }, "Failed: " + (m.error || "it did not load")) :
        h("p", { class: "muted" }, (m.tps || 0).toFixed(1) + " tokens/s · loaded in " + (m.load_s || 0).toFixed(1) + " s")))));
    c.prompts.forEach((name, k) => kids.push(h("p", { class: "rows-title" }, name),
      h("div", { class: "cmp-grid", style: "--cols:" + c.models.length }, c.models.map((m) => {
        const r = m.results[k];
        return h("div", { class: "cmp-col" }, h("pre", { class: "log" }, r ? (r.error || r.text) : "(no answer)"),
          r && !r.error ? h("span", { class: "muted" }, r.tps.toFixed(1) + " tokens/s · first token after " + Math.round(r.first_ms) + " ms") : null);
      }))));
  }
  if (!(c && c.state === "running") && S.llama_server && models.length >= 2) {
    const help = box.querySelector("#compare-help");
    kids.push(h("details", { class: "library-details", id: "compare-help", open: help && help.getAttribute("open") !== null },
      h("summary", {}, "Compare models"),
      h("p", { class: "muted" }, "Choose a model, then Pick to compare in the panel. Do this for two or three models: they answer the same prompts one after another.")),
      comparePicked.length ? h("p", { class: "muted" }, plural(comparePicked.length, "model") + " picked") : null,
      comparePicked.length >= 2 ? h("div", { class: "actions" }, h("button", { class: "btn small primary", onclick: startCompare }, "Compare these")) : null);
  }
  box.replaceChildren(...kids.filter(Boolean));
}
async function startCompare() {
  let r;
  try { r = await apiSoft("/api/compare/start", { ids: comparePicked }); } catch (e) { r = { error: UNREACHABLE }; }
  if (r.error) { say(r.error); $("#compare-box").prepend(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, r.error))); return; }
  compareData = r; renderCompare(); pollCompare();
}
async function stopCompare() {
  try { compareData = await apiSoft("/api/compare/stop", {}); } catch (e) {}
  renderCompare();
}
function pollCompare() {
  clearTimeout(compareTimer);
  const g = ++compareGen;
  const tick = async () => {
    if (g !== compareGen || view !== "v-models") return;
    try { compareData = await apiSoft("/api/compare"); } catch (e) { compareTimer = setTimeout(tick, 2000); return; }
    if (g !== compareGen || view !== "v-models") return;
    renderCompare();
    if (compareData.state === "running") compareTimer = setTimeout(tick, 1000);
  };
  compareTimer = setTimeout(tick, 1000);
}
async function loadModels(current) {
  const box = $("#models-list"); box.replaceChildren(h("div", { class: "spin", "aria-label": "Loading" }));
  try {
    const data = await apiSoft("/api/models?library=1");
    if (!current()) return;
    if (!data || !Array.isArray(data.models)) throw new Error("Missing file list");
    modelsData = data;
    libraryFilters();
    watchStorage(data);
    modelsAsk = ""; modelsError = {};
    renderModels();
    renderRouter();
    $("#models-folder").replaceChildren(modelsData.dir ? h("details", { class: "library-details" },
      h("summary", {}, "Models folder"), h("p", { class: "muted" }, modelsData.dir)) : "");
  }
  catch (e) {
    if (current()) box.replaceChildren(h("div", { class: "notice warn" }, icon("alert"), h("div", {}, UNREACHABLE)));
  }
}
async function deleteModel(id) {
  let r;
  try { r = await apiSoft("/api/models/delete", { id }); } catch (e) { r = { error: UNREACHABLE }; }
  modelsAsk = "";
  if (r.error && !r.models) { modelsError = { [id]: r.error }; modelDetailsChange(id, ".model-delete"); say(r.error); return; }
  modelsData = r; modelsError = r.error ? { [id]: r.error } : {};
  modelDetailsChange(id, ".model-delete");     // a deleted model is gone from the list: the panel moves to the first one
  say(r.error ? r.error : "Deleted " + id);            // a partial delete says what went wrong
}
// --- All my models at one address (utils/router.py): llama-server's router mode over the models folder ----------
let routerInfo = null, routerTimer = null, routerGen = 0;
function idleText(r) {         // said only when the flag is in the command shown (r.idle_seconds is 0 otherwise)
  return r && r.idle_seconds ? " After " + Math.round(r.idle_seconds / 60) + " minutes without a request llama-server goes to sleep; the next request wakes it." : "";
}
function renderRouter() {
  const box = $("#router-box"), r = routerInfo, c = S.chat || {};
  const kids = [];
  if (c.router && ["starting", "running"].includes(c.state)) {
    const api = c.api_url;
    kids.push(c.state === "starting" ? h("p", {}, h("b", {}, "Starting… "), "llama-server is reading the model list.")
      : !api ? guardMissing(c)
      : h("p", {}, h("b", {}, "Serving " + c.router.length + " models at " + api + ". "),
        "Programs that use the OpenAI API (Open WebUI, Continue, …) ask for one by name; llama.cpp loads it then, one at a time." + idleText(r)),
      h("ul", { class: "reasons" }, c.router.map((n) => h("li", {}, h("code", {}, n)))),
      c.state === "running" && api ? clientsPanel() : null,
      h("div", { class: "actions" }, c.state === "running" ? openChatLink(c, "btn small primary") : null,
        h("button", { class: "btn small", onclick: stopRouter }, "Stop")));
  } else if (r && r.available) {
    if (c.router && c.state === "failed")                 // the last try did not start: say why, with its output
      kids.push(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, c.error || "llama-server stopped.")),
        h("pre", { class: "log" }, (c.log || []).slice(-30).join("\n")));
    kids.push(h("details", { class: "library-details" }, h("summary", {}, "All my models at one address"),
      h("p", {}, "A program asks for a model by name. llama.cpp loads models one at a time, so only one is in memory." + idleText(r)),
      h("div", { class: "actions" }, h("button", { class: "btn small primary", onclick: startRouter }, icon("layers"), "Serve all my models")),
      (r.left_out || []).length ? h("p", {}, "Left out, because llama-server cannot load them on their own:") : null,
      (r.left_out || []).length ? h("ul", { class: "reasons" }, r.left_out.map((x) => h("li", {}, h("code", {}, x.file), " ", x.why))) : null,
      h("p", { class: "cmd-label" }, "It runs"), cmdRow(r.cmd)));
  } else if (r && r.why && modelsData && modelsData.models.some((m) => m.kind === "model")) {
    kids.push(h("details", { class: "library-details" }, h("summary", {}, "All my models at one address"),
      h("p", { class: "muted" }, r.why)));
  }
  box.replaceChildren(...kids.filter(Boolean));
}
async function startRouter() {
  let r;
  try { r = await apiSoft("/api/router/start", {}); } catch (e) { r = { error: UNREACHABLE }; }
  if (r.error) { say(r.error); $("#router-box").prepend(h("div", { class: "notice warn", role: "status" }, icon("alert"), h("div", { class: "notice-body" }, r.error))); return; }
  updateVisibleChat(r);
}
async function stopRouter() {
  let r;
  try { r = await apiSoft("/api/chat/stop", {}); } catch (e) { return; }
  updateVisibleChat(r);
}
function pollRouter() {
  clearTimeout(routerTimer);
  const g = ++routerGen;
  const tick = async () => {
    if (g !== routerGen || view !== "v-models") return;
    let d;
    try { d = await apiSoft("/api/chat"); } catch (e) {
      if (g === routerGen && view === "v-models") routerTimer = setTimeout(tick, 2000);
      return;
    }
    if (g !== routerGen || view !== "v-models") return;
    if (d.chat && chatViewKey(d.chat) !== chatViewKey(S.chat || {})) {
      S.chat = d.chat;
      renderRouter(); renderWarn(); renderModels();
    }
    routerTimer = setTimeout(tick, S.chat && S.chat.state === "starting" ? 1000 : 3000);
  };
  routerTimer = setTimeout(tick, S.chat && S.chat.state === "starting" ? 1000 : 3000);
}

async function openModels() {
  const initialRouter = ++routerGen;
  clearTimeout(routerTimer);
  show("v-models");
  $("#add-options").replaceChildren(h("a", { class: "btn small primary", href: "/barometer", "aria-label": "Discover and download models" }, "Discover and download models"),
    libButton("Add an existing model file", () => chooseLocation("file")), libButton("Scan a folder", () => chooseLocation("folder")),
    libButton("Add an external drive", () => chooseLocation("drive")));
  const g = ++modelsGen;
  const current = () => g === modelsGen && view === "v-models";
  modelsData = null;
  routerInfo = null;
  compareData = null;
  renderRouter();
  renderCompare();
  await Promise.allSettled([
    loadModels(current),
    apiSoft("/api/chat").then(({ chat }) => {
      if (!current() || initialRouter !== routerGen) return;
      if (chat) S.chat = chat;
      renderModels();
      renderRouter();
      renderWarn();
    }).finally(() => { if (current() && initialRouter === routerGen) pollRouter(); }),
    apiSoft("/api/router").then((info) => {
      if (current()) { routerInfo = info; renderRouter(); }
    }),
    apiSoft("/api/compare").then((comparison) => {
      if (!current()) return;
      compareData = comparison;
      renderCompare();
      if (compareData && compareData.state === "running") pollCompare();
    }),
  ]);
}
