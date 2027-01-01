// Runs the real <script> of ui/blind-test/index.html against the fake DOM, fake timers and a fake setup server that keeps
// the rules of utils/blind_test.py (names only after the vote, one vote per prompt). One JSON line per scenario:
// {"name", "ok", "detail"}. Driven by tests/test_blind_test.py (TestPage). Usage: node tests/pages/blind_test_harness.js PAGE
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));
const { check, expect, settle } = fake;

const PAGE = process.argv[2];
const NAMES = ["alpha.gguf", "beta.gguf"];
const row = (name, wins, losses, ties, bad, few = true) => ({ name, wins, losses, ties, bad, votes: wins + losses + ties + bad, few });
const EMPTY = { models: [], error: "", few_votes: 30 };
const IDLE = { state: "idle", models: [], prompts: [] };
const open = (text) => ({ text, state: "open", a: { text: "from B<b>eta</b>", cut: false }, b: { text: "from Alpha", cut: true } });
const running = (progress, id = "t1") => ({ state: "running", id, models: NAMES, max_tokens: 512, error: "", log: [], prompts: [{ text: "p1", state: "waiting" }, { text: "p2", state: "waiting" }],
  progress: { model: 1, of: 2, name: NAMES[0], step: "loading", answered: 0, total: 2, ...progress } });
const done = (...prompts) => ({ state: "done", id: "t1", models: NAMES, max_tokens: 512, error: "", log: [], progress: null, prompts });
const LOCAL = [{ id: "alpha.gguf", kind: "model" }, { id: "beta.gguf", kind: "model" }, { id: "gamma.gguf", kind: "model" },
  { id: "mmproj-x.gguf", kind: "projector" }, { id: "draft.gguf", kind: "model", draft: "a draft model" },
  { id: "odd.gguf", kind: "model", unknown_why: "?" }, { id: "cut.gguf", kind: "model", header_error: "?" }];

// cfg.test: what GET /api/blind answers first. cfg.on: { path: (body, srv) => [status, body] | Error } replaces an answer.
async function load(cfg = {}) {
  const html = fs.readFileSync(PAGE, "utf8");
  const doc = fake.makeDocument(html);
  const clocks = fake.splitTimers();
  const srv = { test: cfg.test || IDLE, board: cfg.board || EMPTY, models: cfg.models || LOCAL, token: "tok-1", down: false, kept: "tok-1", calls: [], stored: [], on: cfg.on || {} };
  const view = () => ({ ...srv.test, board: srv.board });
  const routes = {
    "/api/models": () => [200, { models: srv.models }],
    "/api/blind": () => [200, view()],
    "/api/blind/start": () => { srv.test = running({}, "t" + srv.calls.length); return [202, view()]; },
    "/api/blind/stop": () => { srv.test = { ...srv.test, state: "stopped", progress: null }; return [200, view()]; },
    "/api/blind/clear": () => { srv.board = EMPTY; return [200, view()]; },
    "/api/blind/vote": (body) => {
      const p = srv.test.prompts[body.prompt];
      if (p.state !== "open") return [409, { error: "You already voted on this prompt." }];
      const prompts = srv.test.prompts.slice();
      prompts[body.prompt] = { ...p, state: "voted", vote: body.vote, names: { a: "beta.gguf", b: "alpha.gguf" }, speeds: { a: 20, b: 50 } };
      srv.test = { ...srv.test, prompts };
      srv.board = { ...EMPTY, models: [row("beta.gguf", 1, 0, 0, 0), row("alpha.gguf", 0, 1, 0, 0)] };
      return [200, view()];
    },
  };
  const fetch = async (url, opts = {}) => {
    const answer = (status, body) => ({ ok: status < 400, status, json: async () => JSON.parse(JSON.stringify(body)) });
    if (url === "/api/guard") return answer(200, { chat: { state: "idle" }, guard: { counts: {}, network: {} } });
    const body = opts.body ? JSON.parse(opts.body) : null, token = (opts.headers || {})["X-LP-Token"];
    srv.calls.push({ url, body, token, method: opts.method || "GET" });
    if (srv.down) throw new TypeError("Failed to fetch");
    if (url !== "/api/models" && token !== srv.token) return answer(403, { error: "forbidden" });
    const out = await (srv.on[url] || routes[url])(body, srv);
    if (out instanceof Error) throw out;
    return answer(out[0], out[1]);
  };
  const store = { getItem: (k) => (k === "lp_token" ? srv.kept : null), setItem: (k, v) => srv.stored.push(k + "=" + v) };
  fake.runScript(html, { document: doc, window: { addEventListener() {} }, navigator: { platform: "Linux" }, localStorage: store, sessionStorage: store,
    setTimeout: clocks.setTimeout, clearTimeout: clocks.clearTimeout, fetch, console }, PAGE);
  await settle();
  const el = (id) => doc.getElementById(id);
  const shown = (id) => { for (let e = el(id); e; e = e.parent) if (e.hidden) return false; return true; };
  const click = async (id) => { expect(shown(id), id + " is not on the screen"); expect(!el(id).disabled, id + " is disabled"); el(id).click(); await settle(); };
  const type = (text) => { el("prompts").value = text; el("prompts").handlers.input[0]({}); };
  const posts = (url) => srv.calls.filter((c) => c.url === url && c.method === "POST");
  const visible = () => (function walk(e) { return e.hidden ? "" : e.children.map((c) => (c.children ? walk(c) : c.textContent)).join(" "); })(el("main"));
  return { el, shown, click, type, posts, srv, doc, timers: clocks.page, visible, tick: () => clocks.page.tick() };
}
const has = (text, ...words) => { for (const w of words) expect(text.includes(w), `"${w}" is missing in: ${text.replace(/\s+/g, " ").slice(0, 600)}`); };
const hasNot = (text, ...words) => { for (const w of words) expect(!text.includes(w), `"${w}" must not be in: ${text.replace(/\s+/g, " ").slice(0, 600)}`); };

(async () => {
  await check("an idle page shows the choice of models that can run, says opinion, and does not poll", async () => {
    const p = await load();
    expect(p.shown("setup") && !p.shown("run") && !p.shown("match"), "only the setup card");
    expect(p.el("model-1").querySelectorAll("option").map((o) => o.value).join() === "alpha.gguf,beta.gguf,gamma.gguf", "the models: " + p.el("model-1").text());
    expect(p.el("model-1").value === "alpha.gguf" && p.el("model-2").value === "beta.gguf", "two different ones are chosen");
    has(p.visible(), "personal opinion, not a benchmark", "No votes yet", "never written to disk");
    expect(!p.timers.list.length, "an idle page has no timer");
    expect(!p.shown("clear"), "nothing to clear");
  });
  await check("the two sides are always different models", async () => {
    const p = await load();
    p.el("model-1").value = "beta.gguf"; p.el("model-1").onchange();
    expect(p.el("model-2").value === "alpha.gguf", "swapped: " + p.el("model-2").value);
    p.el("model-2").value = "beta.gguf"; p.el("model-2").onchange();
    expect(p.el("model-1").value === "alpha.gguf", "swapped back: " + p.el("model-1").value);
  });
  await check("fewer than two models: the page says so, and Check again finds a new one", async () => {
    const p = await load({ models: LOCAL.slice(0, 1) });
    has(p.visible(), "needs two models", "You have 1");
    expect(!p.shown("start"), "no Start button that cannot work");
    p.srv.models = LOCAL;
    p.el("too-few").querySelectorAll("button")[0].click(); await settle();
    expect(p.shown("start") && !p.shown("too-few"), "the choice is there");
  });
  await check("prompts: 1 to 5 lines, empty lines do not count, 500 characters as people count them", async () => {
    const p = await load(), start = p.el("start");
    expect(start.disabled, "nothing typed");
    p.type("one\n\n  \r\ntwo\n"); expect(!start.disabled, "two prompts"); has(p.el("tally").textContent, "2 prompts of 5");
    p.type("1\n2\n3\n4\n5\n6"); expect(start.disabled, "six"); has(p.el("tally").textContent, "6 prompts", "limit is 5");
    p.type("\u{1F680}".repeat(500)); expect(!start.disabled, "500 emoji: " + p.el("tally").textContent);
    p.type("ok\n" + "\u6f22".repeat(501)); expect(start.disabled, "501"); has(p.el("tally").textContent, "Prompt 2 has 501 characters");
  });
  await check("Start sends the two models and the prompts with the token, and shows the progress", async () => {
    const p = await load();
    p.type(" \u0645\u0631\u062d\u0628\u0627 \nhello");
    await p.click("start");
    const sent = p.posts("/api/blind/start")[0];
    expect(JSON.stringify(sent.body) === JSON.stringify({ ids: NAMES, prompts: ["\u0645\u0631\u062d\u0628\u0627", "hello"] }) && sent.token === "tok-1", JSON.stringify(sent));
    expect(p.shown("run") && !p.shown("setup"), "the run card");
    expect(p.doc.activeElement === p.el("run-h"), "the focus follows");
    has(p.visible(), "alpha", "Loads into memory", "beta", "Waits for its turn");
    p.srv.test = { ...p.srv.test, progress: { model: 2, of: 2, step: "asking", answered: 1, total: 2 } };
    await p.tick();
    has(p.visible(), "Finished", "Answers prompt 2 of 2");
    expect(p.timers.list.length === 1, "one timer, not " + p.timers.list.length);
  });
  await check("two quick clicks start one test", async () => {
    const p = await load(); p.type("x");
    p.el("start").click(); p.el("start").onclick(); await settle();
    expect(p.posts("/api/blind/start").length === 1, "one request");
  });
  await check("a refused start keeps the prompts and says why", async () => {
    const p = await load({ on: { "/api/blind/start": () => [409, { error: "Stop the chat first: it needs the memory." }] } });
    p.type("keep me"); await p.click("start");
    has(p.visible(), "Stop the chat first");
    expect(p.shown("setup") && p.el("prompts").value === "keep me" && !p.el("start").disabled, "it can be tried again");
  });
  await check("Stop ends the test, and the page says that no vote was counted", async () => {
    const p = await load({ test: running({}) });
    await p.click("stop");
    expect(p.shown("setup") && !p.timers.list.length, "back to the setup, no polling");
    has(p.visible(), "You stopped the test. No vote was counted.");
    expect(p.el("prompts").value === "p1\np2", "the prompts are kept for another try");
  });
  await check("a Stop that fails is said, and the page keeps following the run", async () => {
    const p = await load({ test: running({}), on: { "/api/blind/stop": () => new TypeError("Failed to fetch") } });
    await p.click("stop");
    has(p.visible(), "not answering");
    expect(p.timers.list.length === 1 && p.shown("run"), "still polling");
  });
  await check("a failed model: the reason, its output, no answers and no vote buttons", async () => {
    const p = await load({ test: { ...running({}), state: "failed", progress: null, error: "beta.gguf: out of memory", log: ["line one"] } });
    has(p.visible(), "The test failed, and no vote was counted.", "beta.gguf: out of memory", "line one");
    expect(!p.shown("vote-a") && p.shown("start"), "the setup card is back");
    expect(!p.timers.list.length, "no polling");
  });
  await check("the answers are blind: letters, texts and no name, no speed, before the vote", async () => {
    const p = await load({ test: running({ model: 2, step: "asking", answered: 1 }) });
    p.srv.test = done(open("p1"), open("p2"));
    await p.tick();
    expect(p.shown("match") && !p.shown("run"), "the match card");
    expect(p.doc.activeElement === p.el("round-h"), "the focus follows");
    has(p.el("say").textContent, "answers are ready");
    has(p.visible(), "Round 1 of 2", "from B<b>eta</b>", "from Alpha", "Who wrote this?", "at most 512 tokens", "A is better", "B is better", "Tie", "Both are bad");
    hasNot(p.el("match").text(), "alpha", "beta", "tokens/s");
    hasNot(p.el("answers").all().map((e) => JSON.stringify(e.attrs) + e.className + e.id).join(), "alpha", "beta");
    expect(!p.shown("verdict") && !p.shown("final") && !p.timers.list.length, "nothing revealed, no polling");
  });
  for (const [vote, words] of [["a", "You picked beta. The other model was 2.5 times as fast."], ["b", "You picked alpha. It was also 2.5 times as fast."],
    ["tie", "A tie."], ["bad", "Both answers were bad. Nobody gets a win."]]) {
    await check("vote " + vote + ": sent once, then the names and speeds of this prompt only", async () => {
      const p = await load({ test: done(open("p1"), open("p2")) });
      p.el("vote-" + vote).click(); p.el("vote-a").onclick(); await settle();
      const sent = p.posts("/api/blind/vote");
      expect(sent.length === 1 && JSON.stringify(sent[0].body) === JSON.stringify({ id: "t1", prompt: 0, vote }), JSON.stringify(sent));
      const answers = p.el("answers").text();
      has(answers, "beta", "20.0 tokens/s", "alpha", "50.0 tokens/s"); hasNot(answers, "Who wrote this?");
      has(p.visible(), words);
      has(p.el("verdict-text").text(), "A was beta, 20.0 tokens/s.", "B was alpha, 50.0 tokens/s.");
      expect(!p.shown("vote-a") && p.shown("next") && p.doc.activeElement === p.el("next"), "Next round has the focus");
      expect(!p.shown("final"), "one prompt still waits");
      await p.click("next");
      has(p.visible(), "Round 2 of 2", "Who wrote this?"); hasNot(p.el("match").text(), "alpha", "beta", "tokens/s");
    });
  }
  await check("a vote that was not saved is not revealed and can be sent again", async () => {
    let fail = true;
    const p = await load({ test: done(open("p1")) });
    const real = p.srv.on;
    real["/api/blind/vote"] = () => { fail = false; delete real["/api/blind/vote"]; return [500, { error: "The vote was not counted, because it could not be saved: disk full" }]; };
    await p.click("vote-a");
    expect(!fail, "sent"); has(p.visible(), "disk full", "Who wrote this?"); hasNot(p.el("answers").text(), "alpha");
    await p.click("vote-a");
    has(p.el("answers").text(), "alpha"); hasNot(p.visible(), "disk full");
  });
  await check("a vote from another tab: the refusal is said and the page catches up", async () => {
    const p = await load({ test: done(open("p1"), open("p2")) });
    p.srv.test = done({ ...open("p1"), state: "voted", vote: "tie", names: { a: "beta.gguf", b: "alpha.gguf" }, speeds: { a: 1, b: 1 } }, open("p2"));
    await p.click("vote-a");
    has(p.visible(), "You already voted on this prompt.", "beta");
    expect(!p.shown("vote-a"), "no more vote buttons here");
  });
  await check("after the last vote: the final score, and another test keeps the prompts at hand", async () => {
    const p = await load({ test: done(open("p1")) });
    await p.click("vote-a");
    has(p.visible(), "Final score of this test", "Winner of this test", "You like beta more, on 1 prompt.");
    expect(!p.shown("next") && p.doc.activeElement === p.el("verdict-text"), "the focus goes to the names, which stand above the score");
    await p.click("more");
    expect(p.shown("setup") && !p.shown("match") && !p.shown("final"), "the setup card");
    expect(p.el("prompts").value === "p1", "prompts");
    await p.click("back");
    expect(p.shown("match"), "the answers are still there");
  });
  await check("New test with prompts that wait for a vote says what is lost", async () => {
    const p = await load({ test: done(open("p1"), open("p2")) });
    await p.click("again");
    has(p.visible(), "2 prompts still wait for your vote. A new test removes these answers.");
  });
  await check("when no prompt has two answers, the page does not say that answers are ready", async () => {
    const p = await load({ test: running({ model: 2 }) });
    p.srv.test = done({ text: "p1", state: "failed", reason: "beta.gguf: it gave an empty answer." }); await p.tick();
    hasNot(p.el("say").textContent, "are ready"); has(p.el("say").textContent, "no prompt has two answers");
  });
  await check("a prompt without an answer: the reason, no vote, and the way to the next one", async () => {
    const p = await load({ test: done({ text: "p1", state: "failed", reason: "beta.gguf: it gave an empty answer." }, open("p2")) });
    has(p.visible(), "Round 2 of 2");
    p.el("rounds").querySelectorAll("button")[0].click(); await settle();
    has(p.visible(), "no vote on this prompt", "beta.gguf: it gave an empty answer.");
    expect(!p.shown("vote-a") && !p.shown("answers") && p.shown("next"), "only Next round");
  });
  await check("the scoreboard shows every number and says when it is not reliable yet", async () => {
    const p = await load({ board: { ...EMPTY, models: [row("beta.gguf", 31, 4, 5, 6, false), row("alpha.gguf", 1, 2, 3, 4)] } });
    const rows = p.el("board").querySelectorAll("tr").map((r) => r.querySelectorAll("td").map((c) => c.textContent).join());
    expect(rows.slice(1).join("|") === "31,4,5,6,46|1,2,3,4,10", rows.join("|"));
    has(p.el("board").text(), "Not reliable yet.", "fewer than 30 votes", "personal opinion, not a benchmark");
    expect(p.el("board").text().split("Few votes").length === 2, "only the model with few votes is marked");
    const q = await load({ board: { ...EMPTY, models: [row("beta.gguf", 31, 4, 5, 6, false)] } });
    hasNot(q.el("board").text(), "Not reliable yet"); has(q.el("board").text(), "not a benchmark");
  });
  await check("Clear asks first: Keep changes nothing, Delete empties the scoreboard", async () => {
    const p = await load({ board: { ...EMPTY, models: [row("beta.gguf", 1, 0, 0, 0)] } });
    await p.click("clear");
    expect(p.posts("/api/blind/clear").length === 0 && p.shown("confirm"), "it asks");
    has(p.visible(), "Delete all votes on this computer? You cannot undo this.");
    expect(p.doc.activeElement === p.el("clear-no"), "the safe answer has the focus");
    await p.click("clear-no");
    expect(p.posts("/api/blind/clear").length === 0 && !p.shown("confirm") && p.shown("clear"), "nothing was sent");
    await p.click("clear"); await p.click("clear-yes");
    expect(p.posts("/api/blind/clear").length === 1 && !p.shown("confirm"), "cleared");
    has(p.visible(), "No votes yet");
  });
  await check("a damaged scoreboard is said, and Clear is the way out", async () => {
    const p = await load({ board: { ...EMPTY, error: "The scoreboard file cannot be read." } });
    has(p.visible(), "The scoreboard file cannot be read."); hasNot(p.visible(), "No votes yet");
    await p.click("clear"); await p.click("clear-yes");
    hasNot(p.visible(), "cannot be read"); has(p.visible(), "No votes yet");
  });
  await check("the setup page goes away and comes back with a new token, kept by the tab that opened its link", async () => {
    const p = await load({ test: running({}) });
    p.srv.down = true; await p.tick();
    has(p.visible(), "not answering"); expect(p.timers.list.length === 1, "it tries again");
    p.srv.down = false; p.srv.token = p.srv.kept = "tok-2"; p.srv.test = IDLE; await p.tick();
    hasNot(p.visible(), "not answering"); expect(p.shown("setup"), "the setup card");
  });
  await check("prompts and answers are not put into the browser's storage", async () => {
    const p = await load(); p.type("private words"); await p.click("start");
    p.srv.test = done(open("private words")); await p.tick(); await p.click("vote-a");
    expect(p.srv.stored.every((s) => /^(lp_theme=(system|dark|light)|lp_design=(console|studio))$/.test(s)), p.srv.stored.join());
    expect(p.el("prompts").getAttribute("autocomplete") === "off", "the browser is asked not to keep the box");
  });
  fake.finish();
})();
