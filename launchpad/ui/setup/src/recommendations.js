let gen = 0;

const VERDICT_TONE = { smooth: "good", usable: "warn", slow: "bad", tight: "bad" };      // the pill colour of each verdict; the words say the same
const VERDICT = {
  smooth: "Runs smoothly", usable: "Usable, replies take a moment",
  slow: "Slow on this computer", tight: "Tight fit, may not load",
};
function where(m) {
  if (m.where === "gpu") return "on your graphics card";
  if (m.where === "partial") return "split between graphics card and processor";
  return "on your processor";
}
function modelSource(m) {
  return h("p", { class: "repo" }, m.licence_url ? h("a", { class: "link", href: m.licence_url, target: "_blank", rel: "noopener noreferrer" }, m.repo) : m.repo,
    m.quant ? " · " + m.quant : null, m.licence_url ? " · " + licenceText(m) : null);
}
function localCheck(m) {
  return "Checks the local file and downloads " + (m.size_h || "a copy") + " if it doesn’t match.";
}
function modelFacts(m) {
  const memory = m.need_mb ? (m.memory_bound === "at_most" ? "Up to " : "About ") + (m.need_mb / 1024).toFixed(1) + " GB memory" : "";
  const context = m.ctx ? " at " + (m.ctx === 4096 ? "4K" : m.ctx.toLocaleString()) + " context" : "";
  return h("ul", { class: "facts" },
    h("li", { class: "pill " + VERDICT_TONE[m.verdict] }, m.rating_note && m.where !== "tight" ? "Tight fit" : VERDICT[m.verdict] || ""),
    h("li", { class: "pill" }, icon(m.where === "gpu" ? "gpu" : "monitor"), where(m)),
    m.size_h ? h("li", { class: "pill" }, icon(m.have ? "check" : "download"), m.have ? "Local file found · " + m.size_h : m.size_h + " download") : null,
    memory ? h("li", { class: "pill" }, memory + context) : null,
    m.tps ? h("li", { class: "pill" }, icon("fast"), m.tps + " tokens/s " + (m.tps_source === "measured" ? "measured" : "estimated")) : null);
}

// The licence a model's Hugging Face repository states. Shown before Get; a licence that is not a common open
// one, or none on record, comes with a request to read it first and a link to the page that has it.
function licenceText(m) {
  return "Licence: " + (m.licence || "not shown here");
}
function licenceNote(m) {
  if (!m.licence_check || !m.licence_url) return null;
  return h("p", { class: "note" }, "Read it before you use this model, especially for commercial use: some licences forbid that or add limits. ",
    h("a", { class: "link", href: m.licence_url, target: "_blank", rel: "noopener noreferrer" }, icon("external"), "The model's page"));
}

// --- Choose -> pick -> download -> done --------------------------------------------------------------------------
function renderUse() {
  const onHome = view === "v-use";
  jobLive = false;
  showChooser(true);
  gen++; moreBusy = false;
  const t = $("#tiles"); t.replaceChildren();
  for (const [id, title, text] of USES)
    t.append(h("button", { class: "tile", onclick: () => pick(id) }, h("span", { class: "tile-icon" }, icon(id)), h("b", {}, title), h("span", {}, text)));
  show("v-use");
  if (onHome && booted) $("#use-title").focus();
  followHome();
}

async function pick(u) {
  use = u;
  const g = ++gen; moreBusy = false;
  $("#wait-text").textContent = "Checking which models fit this computer…";
  show("v-wait");
  let data;
  try { data = await apiSoft("/api/recommend?use=" + u); } catch (e) { data = { error: UNREACHABLE }; }
  if (g !== gen || view !== "v-wait") return;
  if (data.error) return fail(data.error, { title: "Could not check which models fit", retry: () => pick(u) });
  const ms = data.models || [];
  $("#top").replaceChildren(); $("#others").replaceChildren();
  $("#more-wrap").hidden = false; $("#more-btn").textContent = "See other options";
  const label = (USES.find((x) => x[0] === u) || [, "this"])[1].toLowerCase();
  if (ms.length) {
    const m = ms[0];
    const reason = {
      fit: "Fits a short chat. Smaller models generally use less memory.",
      reuse: "This file is already on this computer and should run at a usable speed.",
      speed: "This choice prioritizes generation speed among models that fit.",
      tight: "This option uses most of your memory and may fail to load.",
      slow: "This option may take a while to generate replies.",
    }[m.choice_reason];
    $("#top").append(h("div", { class: "card pick" },
      h("p", { class: "eyebrow" }, u === "fast" ? "Speed-focused suggestion" : "Suggested for " + label),
      h("h2", {}, m.title), modelSource(m), modelFacts(m),
      reason || m.note || m.rating_note ? h("p", { class: "note" }, [reason, m.rating_note, m.note].filter(Boolean).join(" ")) : null,
      licenceNote(m),
      h("div", { class: "actions" },
        h("button", { class: "btn primary", onclick: () => install(m) }, icon(m.have ? "check" : "download"), m.have ? "Use this model" : "Get this model"),
        h("span", { class: "muted" }, m.have ? localCheck(m) : "Downloads into the models folder")),
      explainCard(m),
      terminalDetails(m.commands)));
    if (ms.length > 1) $("#others").append(list("Other catalog options", ms.slice(1)));
  } else {
    $("#top").append(h("div", { class: "card" }, h("h2", {}, "Nothing built in fits well"),
      h("p", { class: "note" }, "Searching Hugging Face for something smaller or newer…")));
  }
  show("v-pick");
  followHome();
  if (!ms.length) more(false);
}

// --- Plain words for the numbers on a card, next to the choice they affect -------------------------------------
function quantText(q) {
  q = (q || "").toUpperCase();
  const bits = /^(F32|F16|BF16)$/.test(q) ? 16 : parseInt((/^(?:IQ|TQ|Q)(\d)/.exec(q) || [])[1] || "0", 10);
  if (!q) return "The file name does not say how the model was compressed.";
  if (bits >= 16) return q + " is full precision: the original weights, nothing lost, but the largest file.";
  if (bits === 8) return q + " is 8-bit: practically as good as the original at about half its size, and twice the size of a 4-bit file.";
  if (bits >= 5) return q + " is " + bits + "-bit: very close to the original, a little larger than 4-bit.";
  if (bits === 4) return q + " is 4-bit: about a quarter of the original size, with a small loss in quality. It is the usual balance of size and quality.";
  if (bits === 3) return q + " is 3-bit: smaller again, with a loss in quality you may notice.";
  // Very low-bit files are not called worse: a model made for 1 or 2 bits (such as PrismML's 1-bit Bonsai) is a
  // different thing from a large model rounded down, and how well either answers is for the user to try.
  return q + " is " + (bits || "under 3") + "-bit: among the smallest files, so a larger model fits in less memory. How well it answers depends on how the model was made for so few bits: try it and compare.";
}
function speedText(tps) {
  if (!tps) return "";
  const w = tps * 0.75, words = w < 10 ? Math.max(1, Math.round(w)) : Math.round(w / 5) * 5;   // a token is about 3/4 of a word
  return tps + " tokens a second is about " + words + " words a second. People read about 4 words a second, so this is " +
    (w >= 4 ? "faster than most people read." : "slower than you read: you will wait for each answer.");
}
function explainCard(m) {
  const file = m.have ? "The local file is " + m.size_h : "It downloads " + m.size_h + " once";
  const context = m.ctx ? " at " + m.ctx.toLocaleString() + " tokens of context" : "";
  const speed = m.tps_source === "measured"
    ? "The measured speed comes from a short local speed test. Longer chats can run at a different speed."
    : "The generation speed is an estimate. The local speed test measures generation after you select the model.";
  const rows = [quantText(m.quant),
    "Quantization is how much the model's numbers were rounded to make the file smaller. Fewer bits: a smaller, faster file; how much that changes the answers depends on the model.",
    m.need_mb ? file + " and needs " + (m.memory_bound === "at_most" ? "at most " : "about ") +
      (m.need_mb / 1024).toFixed(1) + " GB of memory to run (" + (m.memory_from === "header" ? "worked out from the model file itself" : "an estimate") + ")" + context + "."
      : m.size_h ? file + ", and needs a bit more than that in memory while it runs." : "",
    speedText(m.tps), m.tps ? speed : ""].filter(Boolean);
  return h("details", { class: "explain" }, h("summary", {}, icon("info"), "What do these mean?"),
    h("ul", { class: "reasons" }, rows.map((r) => h("li", {}, r))));
}

function list(title, ms) {
  const rows = h("div", { class: "rows" });
  for (const m of ms)
    rows.append(h("div", { class: "row" }, h("div", { class: "t" }, h("b", {}, m.title), modelSource(m), modelFacts(m), licenceNote(m),
      m.rating_note ? h("p", { class: "note" }, m.rating_note) : null,
      m.have ? h("p", { class: "muted" }, localCheck(m)) : null),
      h("button", { class: "btn small", "aria-label": (m.have ? "Use " : "Get ") + m.title, onclick: () => install(m) }, m.have ? "Use" : "Get")));
  return h("div", {}, h("p", { class: "rows-title" }, title), rows);
}

let moreBusy = false;
async function more(everything) {
  if (moreBusy) return;
  moreBusy = true;
  const g = gen;
  const b = $("#more-btn"); b.textContent = "Searching Hugging Face… (about 20 seconds)";
  let d, failed = false;
  try { d = await apiSoft("/api/more?use=" + use + "&all=" + (everything ? 1 : 0)); } catch (e) { failed = true; }
  if (g !== gen) return;
  moreBusy = false;
  const o = $("#others"); const old = o.querySelector(".found"); if (old) old.remove();
  const wrap = h("div", { class: "found" });
  if (failed) wrap.append(h("p", { class: "rows-title" }, "Could not search Hugging Face. Check your connection and try again."));
  else if (d.error) wrap.append(h("p", { class: "rows-title" }, d.error));
  else if (!d.models.length) wrap.append(h("p", { class: "rows-title" }, "No more matches."));
  else wrap.append(list(everything ? "From all of Hugging Face" : "From Hugging Face", d.models));
  if (!everything && !failed) wrap.append(h("p", { class: "center" }, h("button", { class: "link", onclick: () => more(true) }, "Include community uploads")));
  o.append(wrap);
  b.textContent = failed ? "Try again" : "Search again"; $("#more-wrap").hidden = !failed;
}
