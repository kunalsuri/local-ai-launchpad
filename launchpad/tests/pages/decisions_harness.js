// Runs the real <script> of ui/decisions/index.html against a minimal fake DOM and a fake fetch, printing one JSON line
// per scenario: {"name", "ok", "detail"}. Driven by tests/test_ui_server.py (TestPageScript). Usage:
//   node tests/pages/decisions_harness.js ui/decisions/index.html
// The page posts typed questions to POST /v1/systemone (llama.cpp tools/server/README.md at fdbe493, "TypeSafe-compatible
// System One API"); the fake answers with what that README documents, and nothing else.
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));

// The README's example request, word for word (curl example "Customer message ...", llama.cpp fdbe493).
const README_REQUEST = {
  state: "Customer message: I was charged twice for my order last week and nobody has replied.",
  questions: {
    route: { type: "choice", instructions: "Which team should handle this?", criteria: { billing: null, shipping: null, technical: null } },
    angry: { type: "noul", instructions: "Is the customer angry?" },
    urgency: { type: "score", instructions: "How urgent is this?", criteria: ["can wait", "this week", "today", "right now"] },
  },
};
// The README's example response ("values are shortened"), copied from llama.cpp tools/server/README.md at fdbe493.
const README_RESPONSE = {
  model: "openjev",
  answers: {
    route: { type: "choice", choice: "billing", probabilities: { billing: 0.9998, shipping: 0.0001, technical: 0.0001 }, confidence: 0.9997 },
    angry: { type: "noul", noul: 0.6328 },
    urgency: { type: "score", score: 2.0858, legend: { 0: "can wait", 1: "this week", 2: "today", 3: "right now" },
      probabilities: { 0: 0.0023, 1: 0.116, 2: 0.6753, 3: 0.2064 }, confidence: 0.673 },
  },
  usage: { input_tokens: 239, output_tokens: 0 },
};
const LICENCE = "Check this model's licence on its Hugging Face page before you use its answers: several decision models are for non-commercial use only (CC-BY-NC-4.0).";

function load(htmlPath, { reply = { status: 200, body: README_RESPONSE }, reject = null, modelsBody = { data: [{ id: "/models/openjev-Q8_0.gguf" }] } } = {}) {
  const html = fs.readFileSync(htmlPath, "utf8");
  const doc = fake.makeDocument(html, { allowInnerHTML: true });
  const sent = [];
  const fetchFake = fake.fakeFetch({ "/v1/models": modelsBody }, { missing: "404" });
  const ctx = {
    document: doc,
    window: { addEventListener() {}, innerHeight: 900 },
    navigator: { clipboard: { writeText: async () => {} } },
    localStorage: { getItem() { return null; }, setItem() {} },
    AbortController: global.AbortController,
    setTimeout: fake.fakeTimers().setTimeout,
    fetch: async (url, opts) => {
      if (url === "/v1/systemone") {
        sent.push({ method: opts.method, headers: opts.headers, raw: opts.body, body: JSON.parse(opts.body) });
        if (reject) throw new TypeError(reject);
        const text = typeof reply.body === "string" ? reply.body : JSON.stringify(reply.body);
        return { ok: reply.status < 400, status: reply.status, text: async () => text, json: async () => JSON.parse(text) };
      }
      return fetchFake(url, opts);
    },
    console,
  };
  fake.runScript(html, ctx, htmlPath);
  const el = (id) => doc.getElementById(id);
  const type = (id, v) => { const e = el(id); e.value = v; for (const f of e.handlers.input || []) f({ target: e }); };
  const choose = (id, v) => { const e = el(id); e.value = v; for (const f of e.handlers.change || []) f({ target: e }); };
  const kids = () => doc.body.all();
  return {
    doc, sent, el, type, choose, settle: fake.settle,
    click: async (id) => { const e = el(id); if (!e) throw new Error("no #" + id); e.click(); await fake.settle(); },
    text: (id) => (el(id) ? el(id).textContent : ""),
    withClass: (cls, root) => (root || doc.body).all().filter((e) => e.hasClass(cls)),
    pageText: () => doc.body.textContent,
  };
}

const { check } = fake;

(async () => {
  const page = process.argv[2];

  await check("the page names the model, says what it does and shows the licence line", async () => {
    const p = load(page);
    await p.settle();
    if (p.text("model") !== "openjev-Q8_0") return "model badge: " + p.text("model");
    if (!p.text("licence").includes(LICENCE)) return "licence line: " + p.text("licence");
    if (!/image/i.test(p.pageText()) || !/text only/i.test(p.pageText())) return "does not say that images are not sent: " + p.pageText().slice(0, 300);
    if (p.sent.length) return "something was posted on load";
  });

  await check("Decide is disabled with no question or an empty state, and enabled with both", async () => {
    const p = load(page);
    await p.settle();
    if (!p.el("decide").disabled) return "enabled with an empty state";
    p.type("state", "Some text");
    if (p.el("decide").disabled) return "disabled with a state and the first question";
    await p.click("q1-remove");
    if (p.el("questions").all().some((e) => e.id === "q1-id")) return "the question is still there after Remove";
    if (!p.el("decide").disabled) return "enabled with no question";
    if (!/question/i.test(p.text("decide-hint"))) return "no reason said: " + p.text("decide-hint");
    await p.click("add-q");
    if (p.el("decide").disabled) return "disabled again after adding a question";
    p.type("state", "   \n ");
    if (!p.el("decide").disabled) return "enabled with a state of spaces only";
  });

  await check("a choice question: id, instructions, options with and without descriptions are posted exactly", async () => {
    const p = load(page);
    await p.settle();
    p.type("state", "I was charged twice.");
    p.type("q1-id", "route");
    p.type("q1-instr", "Which team?");
    p.type("q1-opt0-name", "billing");
    p.type("q1-opt1-name", "shipping");
    p.type("q1-opt1-desc", "Parcels and delivery");
    await p.click("q1-add-opt");
    p.type("q1-opt2-name", "technical");
    await p.click("decide");
    if (p.sent.length !== 1) return "posts: " + p.sent.length;
    const s = p.sent[0];
    if (s.method !== "POST") return "method " + s.method;
    if (s.headers["Content-Type"] !== "application/json") return "content type " + JSON.stringify(s.headers);
    const want = { state: "I was charged twice.", questions: { route: { type: "choice", instructions: "Which team?",
      criteria: { billing: null, shipping: "Parcels and delivery", technical: null } } } };
    if (s.raw !== JSON.stringify(want)) return "body: " + s.raw + " wanted " + JSON.stringify(want);
  });

  await check("a score question: 2 to 10 levels, lowest first, posted as an array", async () => {
    const p = load(page);
    await p.settle();
    p.choose("q1-type", "score");
    if (!p.el("q1-lvl0") || !p.el("q1-lvl1") || p.el("q1-lvl2")) return "a score question starts with 2 levels";
    if (p.el("q1-lvl0-remove") && !p.el("q1-lvl0-remove").disabled) return "can remove below 2 levels";
    for (let i = 2; i < 10; i++) await p.click("q1-add-lvl");
    if (!p.el("q1-lvl9")) return "no 10th level";
    if (!p.el("q1-add-lvl").disabled) return "can add an 11th level";
    await p.click("q1-lvl9-remove");
    if (p.el("q1-lvl9") || !p.el("q1-lvl8")) return "Remove did not take away the last level";
    for (let i = 8; i >= 4; i--) await p.click("q1-lvl" + i + "-remove");
    p.type("state", "Server is down");
    p.type("q1-id", "urgency");
    p.type("q1-instr", "How urgent?");
    ["can wait", "this week", "today", "right now"].forEach((t, i) => p.type("q1-lvl" + i, t));
    await p.click("decide");
    const want = { state: "Server is down", questions: { urgency: { type: "score", instructions: "How urgent?", criteria: ["can wait", "this week", "today", "right now"] } } };
    if (!p.sent.length || p.sent[0].raw !== JSON.stringify(want)) return "body: " + (p.sent[0] && p.sent[0].raw);
  });

  await check("a noul question: the true and false descriptions are optional", async () => {
    const p = load(page);
    await p.settle();
    p.choose("q1-type", "noul");
    p.type("state", "Hello");
    p.type("q1-id", "angry");
    p.type("q1-instr", "Is the customer angry?");
    await p.click("decide");
    let want = { state: "Hello", questions: { angry: { type: "noul", instructions: "Is the customer angry?" } } };
    if (p.sent[0].raw !== JSON.stringify(want)) return "without descriptions: " + p.sent[0].raw;
    p.type("q1-true", "Shouting or threats");
    await p.click("decide");
    want.questions.angry.criteria = { true: "Shouting or threats" };
    if (p.sent[1].raw !== JSON.stringify(want)) return "one description: " + p.sent[1].raw;
    p.type("q1-false", "Calm");
    await p.click("decide");
    want.questions.angry.criteria = { true: "Shouting or threats", false: "Calm" };
    if (p.sent[2].raw !== JSON.stringify(want)) return "both descriptions: " + p.sent[2].raw;
  });

  await check("the README example: Try an example posts the README's request and shows its response", async () => {
    const p = load(page);
    await p.settle();
    await p.click("example");
    if (p.el("state").value !== README_REQUEST.state) return "state not filled: " + p.el("state").value;
    await p.click("decide");
    if (p.sent.length !== 1) return "posts: " + p.sent.length;
    if (p.sent[0].raw !== JSON.stringify(README_REQUEST)) return "body: " + p.sent[0].raw;
    const t = p.text("results");
    for (const s of ["route", "angry", "urgency", "billing", "0.9998", "0.0001", "0.9997", "0.6328", "2.0858", "0.673",
      "can wait", "this week", "today", "right now", "0.0023", "0.116", "0.6753", "0.2064"]) {
      if (!t.includes(s)) return "the answer does not show " + s + ": " + t;
    }
    if (!p.text("usage").includes("239")) return "tokens not shown: " + p.text("usage");
    if (!p.text("usage").includes("openjev")) return "model not shown: " + p.text("usage");
    const fills = p.withClass("bar-fill", p.el("results")).map((e) => e.getAttribute("style"));
    if (fills.length !== 8) return "bars: " + fills.length;
    if (!fills.includes("width:99.98%") || !fills.includes("width:63.28%")) return "bar widths: " + fills.join(", ");
    for (const bad of ["null", "undefined", "NaN", "[object"]) if (t.includes(bad)) return bad + " in " + t;
    if (p.text("error")) return "an error is shown: " + p.text("error");
  });

  await check("a 400 is said in words with llama-server's message, and shows no answers", async () => {
    const body = { error: { code: 400, message: "question 'route' needs criteria", type: "invalid_request_error" } };
    const p = load(page, { reply: { status: 400, body } });
    await p.settle();
    await p.click("example");
    await p.click("decide");
    const t = p.text("error");
    if (!/did not accept/i.test(t) || !t.includes("question 'route' needs criteria")) return "error: " + t;
    if (p.text("results")) return "answers shown with an error: " + p.text("results");
    if (p.el("decide").disabled) return "Decide stays disabled after an error";
  });

  await check("a 501 says the model is not a decision model", async () => {
    const body = { error: { code: 501, message: "This model is not a decision model", type: "not_supported_error" } };
    const p = load(page, { reply: { status: 501, body } });
    await p.settle();
    await p.click("example");
    await p.click("decide");
    const t = p.text("error");
    if (!/not a decision model/i.test(t)) return "error: " + t;
    if (!/setup page/i.test(t)) return "no way out: " + t;
    if (/undefined|null/.test(t)) return "leak: " + t;
  });

  await check("any other HTTP error names the status; an error with no body is still readable", async () => {
    const p = load(page, { reply: { status: 503, body: "" } });
    await p.settle();
    await p.click("example");
    await p.click("decide");
    const t = p.text("error");
    if (!t.includes("503")) return "error: " + t;
    if (/undefined|null/.test(t)) return "leak: " + t;
  });

  await check("a network failure is said in words", async () => {
    const p = load(page, { reject: "Failed to fetch" });
    await p.settle();
    await p.click("example");
    await p.click("decide");
    const t = p.text("error");
    if (!/could not reach llama-server/i.test(t)) return "error: " + t;
    if (p.text("results")) return "answers shown";
  });

  await check("an answer that has no answers is said, not drawn as empty", async () => {
    const p = load(page, { reply: { status: 200, body: { model: "x" } } });
    await p.settle();
    await p.click("example");
    await p.click("decide");
    if (!/no answers/i.test(p.text("error"))) return "error: " + p.text("error");
  });

  await check("markup in an answer is shown as text, never built into the page", async () => {
    const evil = "<img src=x onerror=alert(1)>";
    const body = { model: "<b>m</b>", answers: { "<i>q</i>": { type: "choice", choice: evil, probabilities: { [evil]: 1, other: 0 }, confidence: 1 } }, usage: { input_tokens: 3, output_tokens: 0 } };
    const p = load(page, { reply: { status: 200, body } });
    await p.settle();
    await p.click("example");
    const before = p.doc.created.length;
    await p.click("decide");
    const t = p.text("results") + p.text("usage");
    if (!t.includes(evil) || !t.includes("<i>q</i>") || !t.includes("<b>m</b>")) return "not shown as text: " + t;
    const made = p.doc.created.slice(before).map((x) => x.toLowerCase());
    if (made.includes("img") || made.includes("i") || made.includes("b")) return "markup became elements: " + made.join(",");
  });

  await check("Remove takes a question away; the others keep their words and are renumbered", async () => {
    const p = load(page);
    await p.settle();
    await p.click("add-q");
    p.type("q1-id", "first"); p.type("q1-instr", "One?"); p.type("q1-opt0-name", "a"); p.type("q1-opt1-name", "b");
    p.type("q2-id", "second"); p.type("q2-instr", "Two?"); p.type("q2-opt0-name", "c"); p.type("q2-opt1-name", "d");
    if (!/Question 2/.test(p.text("q2-title"))) return "title: " + p.text("q2-title");
    await p.click("q1-remove");
    if (p.el("q1")) return "question 1 is still there";
    if (!/Question 1/.test(p.text("q2-title"))) return "not renumbered: " + p.text("q2-title");
    p.type("state", "S");
    await p.click("decide");
    const qs = Object.keys(p.sent[0].body.questions);
    if (qs.join() !== "second") return "posted: " + qs.join();
  });

  await check("a request that cannot be built is explained and not posted", async () => {
    const p = load(page);
    await p.settle();
    p.type("state", "S");
    await p.click("decide");                                // the first question is still empty
    if (p.sent.length || !/id/i.test(p.text("error"))) return "empty id: " + p.sent.length + " " + p.text("error");
    p.type("q1-id", "x"); p.type("q1-instr", "Q?"); p.type("q1-opt0-name", "a");
    await p.click("decide");
    if (p.sent.length || !/at least 2 options/i.test(p.text("error"))) return "one option: " + p.sent.length + " " + p.text("error");
    p.type("q1-opt1-name", "a");
    await p.click("decide");
    if (p.sent.length || !/twice|same/i.test(p.text("error"))) return "same option twice: " + p.sent.length + " " + p.text("error");
    p.type("q1-opt1-name", "b");
    await p.click("add-q");
    p.type("q2-id", "x"); p.type("q2-instr", "R?"); p.type("q2-opt0-name", "c"); p.type("q2-opt1-name", "d");
    await p.click("decide");
    if (p.sent.length || !/same id|twice|already/i.test(p.text("error"))) return "same id: " + p.sent.length + " " + p.text("error");
  });

  await check("a new Decide clears the earlier answers and error", async () => {
    const p = load(page);
    await p.settle();
    await p.click("example");
    await p.click("decide");
    if (!p.text("results")) return "no answers";
    p.type("state", "");
    p.type("state", "Another text");
    await p.click("decide");
    if (p.withClass("bar-fill", p.el("results")).length !== 8) return "answers were drawn twice";
  });

  fake.finish();
})();
