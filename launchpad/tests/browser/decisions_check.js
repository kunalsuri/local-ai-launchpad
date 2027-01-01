// Opens ui/decisions/index.html in a real browser (Chromium via Playwright). Every request is answered by this script
// (page.route): the page itself, llama-server's /v1/models and a stand-in for POST /v1/systemone that answers with the
// example response of llama.cpp's tools/server/README.md at fdbe493. Prints one JSON line per check: {"name", "ok", "detail"}.
// Driven by tests/test_browser.py (TestDecisionsPage). Usage: node tests/browser/decisions_check.js ui/decisions/index.html
"use strict";
const fs = require("fs");
const { chromium } = require("playwright");

const HTML = fs.readFileSync(process.argv[2], "utf8");
const BASE = "http://127.0.0.1:8080/";
const results = [];
const check = (name, detail) => results.push({ name, ok: !detail, detail: detail || "" });

// README example response (values shortened there), llama.cpp tools/server/README.md at fdbe493.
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

async function open(browser, { width = 1280, scheme = "light", reply = { status: 200, body: README_RESPONSE } } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme });
  const page = await ctx.newPage();
  page.setDefaultTimeout(3000);
  const sent = [], errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/404|status of/.test(m.text())) errors.push(m.text()); });
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/" || url.pathname === "/index.html") return route.fulfill({ contentType: "text/html", body: HTML });
    if (url.pathname === "/v1/models") return route.fulfill({ contentType: "application/json", body: JSON.stringify({ data: [{ id: "/models/openjev-Q8_0.gguf" }] }) });
    if (url.pathname === "/v1/systemone") {
      sent.push(JSON.parse(route.request().postData() || "{}"));
      return route.fulfill({ status: reply.status, contentType: "application/json", body: JSON.stringify(reply.body) });
    }
    return route.fulfill({ status: 404, body: "" });
  });
  await page.goto(BASE);
  return { page, ctx, sent, errors };
}

async function scenario(name, fn) {
  try { check(name, (await fn()) || ""); } catch (e) { check(name, String(e && e.message || e).split("\n")[0]); }
}

const problems = (page) => page.evaluate(() => {
  const d = document.documentElement, out = [];
  if (d.scrollWidth > d.clientWidth + 1) out.push(`scrolls sideways: ${d.scrollWidth}px in ${d.clientWidth}px`);
  const leaked = document.body.innerText.match(/\b(null|undefined|NaN|\[object Object\])\b/);
  if (leaked) out.push(`"${leaked[0]}" on the page`);
  for (const b of document.querySelectorAll("button, select, textarea, input")) {
    if (b.offsetParent === null) continue;
    if (!(b.getAttribute("aria-label") || b.innerText.trim() || (b.labels && b.labels.length))) out.push("a control without a name: " + b.outerHTML.slice(0, 70));
  }
  const bg = getComputedStyle(document.body).backgroundColor, fg = getComputedStyle(document.body).color;
  if (bg === fg) out.push("text has the background's colour");
  return out.join("; ");
});

(async () => {
  const browser = await chromium.launch();
  try {
    await scenario("the page loads without script errors and says what it is", async () => {
      const { page, ctx, errors } = await open(browser);
      await page.waitForFunction(() => document.querySelector("#model").textContent === "openjev-Q8_0");
      const t = await page.evaluate(() => document.body.innerText);
      for (const s of ["Decisions", "State", "Questions", "Decide", "Add question", "licence", "CC-BY-NC-4.0"]) if (!t.includes(s)) return "the page does not say " + s;
      await ctx.close();
      return errors.join("; ");
    });

    await scenario("Try an example, Decide: the README's answers are drawn with bars", async () => {
      const { page, ctx, sent, errors } = await open(browser);
      await page.click("#example");
      await page.click("#decide");
      await page.waitForSelector(".answer");
      if (sent.length !== 1 || !sent[0].questions || !sent[0].questions.route) return "posted: " + JSON.stringify(sent);
      const info = await page.evaluate(() => ({
        cards: document.querySelectorAll(".answer").length, bars: document.querySelectorAll(".bar-fill").length,
        text: document.querySelector("#results").innerText, usage: document.querySelector("#usage").innerText,
        w: Array.from(document.querySelectorAll(".bar-fill")).map((e) => Math.round(e.getBoundingClientRect().width)),
      }));
      if (info.cards !== 3 || info.bars !== 8) return `cards ${info.cards}, bars ${info.bars}`;
      for (const s of ["billing", "0.9998", "0.6328", "2.0858", "right now"]) if (!info.text.includes(s)) return "answer lacks " + s + ": " + info.text.slice(0, 200);
      if (!info.usage.includes("239")) return "usage: " + info.usage;
      if (!(Math.max(...info.w) > 20)) return "the bars have no width: " + info.w.join(",");
      await ctx.close();
      return errors.join("; ");
    });

    await scenario("an error from llama-server is shown in words", async () => {
      const { page, ctx } = await open(browser, { reply: { status: 501, body: { error: { code: 501, message: "not a decision model" } } } });
      await page.click("#example");
      await page.click("#decide");
      await page.waitForSelector("#error-box:not([hidden])");
      const t = await page.innerText("#error");
      await ctx.close();
      return /not a decision model/.test(t) ? "" : "error: " + t;
    });

    await scenario("Decide is disabled until there is a state and a question", async () => {
      const { page, ctx } = await open(browser);
      if (!(await page.isDisabled("#decide"))) return "enabled with no state";
      await page.fill("#state", "text");
      if (await page.isDisabled("#decide")) return "disabled with a state and a question";
      await page.click("#q1-remove");
      if (!(await page.isDisabled("#decide"))) return "enabled with no question";
      await ctx.close();
    });

    for (const [width, scheme] of [[390, "light"], [390, "dark"], [768, "light"], [768, "dark"], [1280, "light"], [1280, "dark"]]) {
      await scenario(`layout at ${width}px, ${scheme}, empty and with answers`, async () => {
        const { page, ctx, errors } = await open(browser, { width, scheme });
        const first = await problems(page);
        if (first) return "before: " + first;
        await page.click("#example");
        await page.click("#decide");
        await page.waitForSelector(".answer");
        const second = await problems(page);
        if (second) return "with answers: " + second;
        await page.click("#add-q");
        await page.selectOption("#q4-type", "score");
        const third = await problems(page);
        await ctx.close();
        return third || errors.join("; ");
      });
    }
  } catch (e) {
    check("the check script ran to the end", String(e && e.message || e).split("\n")[0]);
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})();
