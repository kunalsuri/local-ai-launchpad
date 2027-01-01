// Runs the real <script> of ui/tasks/index.html and ui/translation/index.html against a minimal fake DOM,
// fake fetch, and fake localStorage, printing one JSON line per scenario: {"name", "ok", "detail"}.
// Driven by tests/test_ui_server.py (TestPageScript). Usage: node tests/pages/subpages_harness.js ui
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));

function sseResponse(pieces) {
  const enc = new TextEncoder();
  const bodyText = pieces.map((p) => `data: ${JSON.stringify({ choices: [{ delta: { content: p } }] })}\n\n`).join("")
    + `data: ${JSON.stringify({ choices: [], usage: { completion_tokens: pieces.length } })}\n\ndata: [DONE]\n\n`;
  let read = false;
  return {
    ok: true,
    status: 200,
    body: {
      getReader() {
        return {
          async read() {
            if (read) return { done: true, value: undefined };
            read = true;
            return { done: false, value: enc.encode(bodyText) };
          },
        };
      },
    },
  };
}

// A non-2xx answer from llama-server: the status and the body text, exactly as the page reads them (res.text()).
function errorResponse(status, bodyText) {
  return { ok: false, status, text: async () => bodyText, json: async () => JSON.parse(bodyText) };
}

function loadSubpage(htmlPath, { modelsBody = { data: [{ id: "/models/Qwen3-4B-Q4_K_M.gguf" }] }, replyPieces = ["OK."], blockStorage = false, replyError = null, seed = {} } = {}) {
  const html = fs.readFileSync(htmlPath, "utf8");
  // The markup of the page (its tab buttons included) is the tree; these pages set innerHTML for static icons.
  const doc = fake.makeDocument(html, { allowInnerHTML: true });
  const store = new Map(Object.entries(seed));         // seed: localStorage as an earlier visit left it
  const sent = [];
  const localStorage = {
    getItem(k) { if (blockStorage) throw new Error("SecurityError"); return store.has(k) ? store.get(k) : null; },
    setItem(k, v) { if (blockStorage) throw new Error("SecurityError"); store.set(k, String(v)); },
  };
  const fetchFake = fake.fakeFetch({ "/v1/models": modelsBody }, { missing: "404" });
  const ctx = {
    document: doc,
    window: { addEventListener() {}, innerHeight: 900 },
    navigator: { clipboard: { writeText: async () => {} } },
    localStorage,
    AbortController: global.AbortController,
    TextDecoder: global.TextDecoder,
    performance: { now: () => 1000 },
    FileReader: function () {},
    setTimeout: fake.fakeTimers().setTimeout,
    fetch: async (url, opts) => {
      if (url === "/v1/chat/completions") {
        sent.push(JSON.parse(opts.body));
        if (replyError) return errorResponse(replyError.status, replyError.body);
        return sseResponse(replyPieces);
      }
      return fetchFake(url, opts);
    },
    console,
  };
  fake.runScript(html, ctx, htmlPath);
  return {
    els: { get: (id) => doc.getElementById(id) }, sent, store, calls: fetchFake.calls, doc,
    tasksGroup: doc.getElementById("tasks"), toneGroup: doc.getElementById("tone"),
    settle: fake.settle, docHandlers: doc.listeners,
  };
}

const { check } = fake;

(async () => {
  const uiDir = process.argv[2];
  const tasksPath = path.join(uiDir, "tasks", "index.html");
  const transPath = path.join(uiDir, "translation", "index.html");

  await check("pages at the guarded address ask for no session and show no sign-in notice", async () => {
    for (const page of [tasksPath, transPath]) {
      const p = loadSubpage(page);
      await p.settle();
      const own = p.calls.filter((c) => c.path.startsWith("/api/"));
      if (own.length || p.doc.querySelector("#lp-signin")) return page + ": " + own.map((c) => c.path);
    }
  });

  await check("tasks: loads model name and defaults to summarize", async () => {
    const p = loadSubpage(tasksPath);
    await p.settle();
    if (p.els.get("model").textContent !== "Qwen3-4B-Q4_K_M") return "model badge: " + p.els.get("model").textContent;
    if (p.els.get("option").value !== "short") return "default option: " + p.els.get("option").value;
  });

  await check("tasks: switching to explain sets code mode and builds code prompt", async () => {
    const p = loadSubpage(tasksPath, { replyPieces: ["Explained."] });
    await p.settle();
    p.tasksGroup.children[1].click();
    if (!p.els.get("form").classList.contains("code")) return "form missing code class";
    const sel = p.els.get("option");
    if (sel.children.length !== 2) return "explain should offer 2 options, got " + sel.children.length;
    if (sel.value !== "beginner") return "explain should select beginner, got " + sel.value;
    p.els.get("text").value = "print(1)";
    await p.els.get("form").handlers.submit[0]({ preventDefault() {} });
    await p.settle();
    if (!p.sent.length) return "no completion request sent";
    const userMsg = p.sent[0].messages[1].content;
    if (!p.sent[0].messages[0].content.includes("new to programming")) return "system prompt for beginner: " + p.sent[0].messages[0].content;
    if (!userMsg.includes("Explain this code") || !userMsg.includes("print(1)")) return "user prompt: " + userMsg;
    if (p.els.get("output").textContent !== "Explained.") return "output: " + p.els.get("output").textContent;
    if (!p.store.get("lp.tasks.history.v1")) return "history not saved";
  });

  await check("tasks: rejects files over 1 MB without replacing text", async () => {
    const p = loadSubpage(tasksPath);
    await p.settle();
    p.els.get("text").value = "keep";
    p.els.get("file").handlers.change[0].call({ files: [{ name: "huge.txt", size: 2 * 1024 * 1024 }], value: "huge.txt" });
    if (p.els.get("text").value !== "keep") return "text overwritten";
    if (!p.els.get("file-status").textContent.includes("limit is 1 MB")) return "status: " + p.els.get("file-status").textContent;
  });

  await check("tasks: blocked localStorage warns and still renders output", async () => {
    const p = loadSubpage(tasksPath, { blockStorage: true, replyPieces: ["Done."] });
    await p.settle();
    if (!p.els.get("history-note").textContent.includes("not saving history")) return "note: " + p.els.get("history-note").textContent;
    p.els.get("text").value = "hello";
    await p.els.get("form").handlers.submit[0]({ preventDefault() {} });
    await p.settle();
    if (p.els.get("output").textContent !== "Done.") return "output: " + p.els.get("output").textContent;
  });

  await check("tasks: Copy puts the answer on the clipboard and says Copied", async () => {
    const p = loadSubpage(tasksPath, { replyPieces: ["Answer."] });
    await p.settle();
    p.els.get("text").value = "hello";
    await p.els.get("form").handlers.submit[0]({ preventDefault() {} });
    await p.settle();
    const copy = p.els.get("copy");
    copy.click();
    await p.settle();
    if (!/\bok\b/.test(copy.className)) return "copy button class: " + copy.className;
  });

  const pressed = (group) => group.children.filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.getAttribute("data-tone"));
  const translateNow = async (p, text) => {
    p.els.get("text").value = text;
    await p.els.get("form").handlers.submit[0]({ preventDefault() {} });
    await p.settle();
  };

  await check("translation: loads model name and defaults to English -> French, tone As written, empty box", async () => {
    const p = loadSubpage(transPath);
    await p.settle();
    if (p.els.get("model").textContent !== "Qwen3-4B-Q4_K_M") return "model: " + p.els.get("model").textContent;
    if (p.els.get("from").value !== "English" || p.els.get("to").value !== "French") return "langs mismatch";
    if (JSON.stringify(pressed(p.toneGroup)) !== '[""]') return "tone pressed: " + JSON.stringify(pressed(p.toneGroup));
    if (p.els.get("text").value !== "") return "the box is not empty: " + p.els.get("text").value;
    if (!p.els.get("send").disabled) return "Translate is enabled with nothing to translate";
    if (!p.els.get("copy").hidden) return "Copy shown before any translation";
  });

  await check("translation: Try an example fills the box and translates it", async () => {
    const p = loadSubpage(transPath, { replyPieces: ["Bonjour !"] });
    await p.settle();
    p.els.get("example").click();
    await p.settle();
    if (!p.els.get("text").value.startsWith("Good morning")) return "box: " + p.els.get("text").value;
    if (p.sent.length !== 1) return "requests sent: " + p.sent.length;
    if (p.els.get("output").textContent !== "Bonjour !") return "output: " + p.els.get("output").textContent;
    if (!p.els.get("empty").hidden) return "the empty-state text is still shown";
  });

  await check("translation: swap exchanges languages and handles Detect language", async () => {
    const p = loadSubpage(transPath);
    await p.settle();
    p.els.get("swap").click();
    if (p.els.get("from").value !== "French" || p.els.get("to").value !== "English") return "swap failed";
    p.els.get("from").value = "Detect language";
    p.els.get("to").value = "English";
    p.els.get("swap").click();
    if (p.els.get("from").value !== "English" || p.els.get("to").value !== "Spanish") return "auto swap: " + p.els.get("from").value + "->" + p.els.get("to").value;
  });

  await check("translation: swap after a translation puts the translation in the box, to translate it back", async () => {
    const p = loadSubpage(transPath, { replyPieces: ["Bonjour"] });
    await p.settle();
    await translateNow(p, "Hello");
    p.els.get("swap").click();
    if (p.els.get("text").value !== "Bonjour") return "box after swap: " + p.els.get("text").value;
    if (!p.els.get("output").hidden) return "the old translation is still shown: " + p.els.get("output").textContent;
  });

  await check("translation: Casual into French asks for tu, and saves the tone in history", async () => {
    const p = loadSubpage(transPath, { replyPieces: ["Salut !"] });
    await p.settle();
    p.toneGroup.children[2].click();
    await translateNow(p, "Hi there");
    if (!p.sent.length) return "no request sent";
    const sys = p.sent[0].messages[0].content;
    if (!sys.includes('"tu"')) return "system prompt missing tu: " + sys;
    if (p.sent[0].temperature !== 0.2) return "temperature: " + p.sent[0].temperature;
    const saved = JSON.parse(p.store.get("lp.translation.history.v1") || "[]");
    if (saved.length !== 1 || saved[0].output !== "Salut !" || saved[0].tone !== "casual") return "saved: " + JSON.stringify(saved);
  });

  // The form of address is part of the tone, not a French-only switch, so German gets Sie as well.
  await check("translation: Formal into German asks for the polite form (Sie)", async () => {
    const p = loadSubpage(transPath, { replyPieces: ["Guten Morgen"] });
    await p.settle();
    p.els.get("to").value = "German";
    p.toneGroup.children[1].click();
    await translateNow(p, "Good morning");
    const sys = p.sent[0].messages[0].content, user = p.sent[0].messages[1].content;
    if (!sys.includes('"Sie"') || !/formal/i.test(sys)) return "system prompt: " + sys;
    if (!user.includes("into German")) return "user prompt: " + user;
  });

  await check("translation: languages and tone are remembered for the next visit", async () => {
    const p = loadSubpage(transPath);
    await p.settle();
    p.els.get("to").value = "Japanese";
    p.els.get("to").onchange();
    p.toneGroup.children[1].click();
    const again = loadSubpage(transPath, { seed: Object.fromEntries(p.store) });
    await again.settle();
    if (again.els.get("to").value !== "Japanese") return "to: " + again.els.get("to").value;
    if (JSON.stringify(pressed(again.toneGroup)) !== '["formal"]') return "tone: " + JSON.stringify(pressed(again.toneGroup));
  });

  await check("translation: saved preferences that are not valid fall back to the defaults", async () => {
    const p = loadSubpage(transPath, { seed: { "lp.translation.prefs.v1": '{"from":"Klingon","to":42,"tone":"angry"}' } });
    await p.settle();
    if (p.els.get("from").value !== "English" || p.els.get("to").value !== "French") return p.els.get("from").value + "->" + p.els.get("to").value;
    if (JSON.stringify(pressed(p.toneGroup)) !== '[""]') return "tone: " + JSON.stringify(pressed(p.toneGroup));
  });

  await check("translation: changing the text or a setting after a translation marks it out of date", async () => {
    const p = loadSubpage(transPath, { replyPieces: ["Bonjour"] });
    await p.settle();
    await translateNow(p, "Hello");
    if (p.els.get("result").classList.contains("stale")) return "stale right after translating";
    p.els.get("to").value = "Spanish";
    p.els.get("to").onchange();
    if (!p.els.get("result").classList.contains("stale")) return "not marked after changing To";
    if (!/press Translate/.test(p.els.get("stats").textContent)) return "stats: " + p.els.get("stats").textContent;
    p.els.get("to").value = "French";
    p.els.get("to").onchange();
    if (p.els.get("result").classList.contains("stale")) return "still marked after changing To back";
  });

  // History written before the tone choice has form "vous" / "tu": it still opens, as Formal / Casual.
  await check("translation: an old history entry with vous/tu restores as Formal/Casual", async () => {
    const old = [{ time: 1700000000000, from: "English", to: "French", form: "tu", input: "Hi", output: "Salut" }];
    const p = loadSubpage(transPath, { seed: { "lp.translation.history.v1": JSON.stringify(old) } });
    await p.settle();
    const row = p.els.get("history-list").children[0];
    if (!row) return "the old entry is not listed";
    if (!/Casual/.test(row.textContent)) return "row: " + row.textContent;
    row.children[0].click();
    if (JSON.stringify(pressed(p.toneGroup)) !== '["casual"]') return "tone: " + JSON.stringify(pressed(p.toneGroup));
    if (p.els.get("text").value !== "Hi" || p.els.get("output").textContent !== "Salut") return "restored: " + p.els.get("text").value + " / " + p.els.get("output").textContent;
  });

  await check("translation: blocked localStorage degrades cleanly", async () => {
    const p = loadSubpage(transPath, { blockStorage: true, replyPieces: ["Bonjour"] });
    await p.settle();
    if (!p.els.get("history-note").textContent.includes("not saving history")) return "note: " + p.els.get("history-note").textContent;
    p.els.get("text").value = "Hello";
    await p.els.get("form").handlers.submit[0]({ preventDefault() {} });
    await p.settle();
    if (!p.els.get("history-summary").textContent.includes("(1)")) return "summary: " + p.els.get("history-summary").textContent;
  });

  // A failed chat request: what the user reads must be a sentence, not the server's raw JSON. The error bodies are the
  // shape llama-server's own /health answers while loading (tests/fake_llama_server.py: {"error": {"code", "message"}});
  // whether /v1/chat/completions answers the same while loading is unchecked against a real llama-server.
  const failures = [
    { label: "503 while loading", reply: { status: 503, body: '{"error":{"message":"Loading model","code":503}}' },
      must: ["The model is still loading. Try again in a few seconds."], mustNot: ['{"error"', "Loading model"] },
    { label: "500 with a JSON message", reply: { status: 500, body: '{"error":{"message":"out of memory","code":500,"type":"server_error"}}' },
      must: ["llama-server answered 500: out of memory"], mustNot: ['{"error"', "server_error"] },
    { label: "a body that is not JSON", reply: { status: 502, body: "x".repeat(400) },
      must: ["llama-server answered 502: " + "x".repeat(300)], mustNot: ["x".repeat(301)] },
    // "load" must be a word: "overloaded" and "payload" are not "loading".
    { label: "503 Server overloaded", reply: { status: 503, body: '{"error":{"message":"Server overloaded","code":503}}' },
      must: ["llama-server answered 503: Server overloaded"], mustNot: ["still loading"] },
    { label: "503 payload message", reply: { status: 503, body: '{"error":{"message":"payload rejected","code":503}}' },
      must: ["llama-server answered 503: payload rejected"], mustNot: ["still loading"] },
    { label: "503 with an empty body", reply: { status: 503, body: "" },
      must: ["llama-server is not ready (HTTP 503)."], mustNot: ["503: "] },
    { label: "500 with an empty body", reply: { status: 500, body: "  " },
      must: ["llama-server answered HTTP 500 with no message."], mustNot: ["500: "] },
    { label: "503 with a body that is not JSON", reply: { status: 503, body: "Service Unavailable" },
      must: ["llama-server answered 503: Service Unavailable"], mustNot: ["still loading", "not ready"] },
  ];
  async function failedRequest(htmlPath, replyError, fillAndSend) {
    const p = loadSubpage(htmlPath, { replyError });
    await p.settle();
    await fillAndSend(p);
    await p.settle();
    return p;
  }
  const pages = [
    { name: "tasks", path: tasksPath, read: (p) => p.els.get("output").textContent,
      send: async (p) => { p.els.get("text").value = "hello"; await p.els.get("form").handlers.submit[0]({ preventDefault() {} }); } },
    { name: "translation", path: transPath, read: (p) => p.els.get("output").textContent,
      send: async (p) => { p.els.get("text").value = "Hello"; await p.els.get("form").handlers.submit[0]({ preventDefault() {} }); } },
  ];
  for (const pg of pages) {
    for (const f of failures) {
      await check(pg.name + ": a failed request (" + f.label + ") is readable", async () => {
        const p = await failedRequest(pg.path, f.reply, pg.send);
        if (!p.sent.length) return "no completion request sent";
        const out = pg.read(p);
        for (const s of f.must) if (!out.includes(s)) return "missing " + JSON.stringify(s.slice(0, 80)) + " in: " + out.slice(0, 200);
        for (const s of f.mustNot) if (out.includes(s)) return "shows " + JSON.stringify(s.slice(0, 40)) + " in: " + out.slice(0, 200);
        if (p.store.get(pg.name === "tasks" ? "lp.tasks.history.v1" : "lp.translation.history.v1")) return "a failed request was saved to history";
      });
    }
  }

  fake.finish();
})();
