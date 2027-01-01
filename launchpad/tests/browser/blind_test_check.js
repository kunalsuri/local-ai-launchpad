// The whole Blind Test in a real browser, with nothing stood in for the page: the real setup server (ui_server.py) serves
// /blind-test under its Content-Security-Policy, and Start runs real processes (tests/fake_llama_server.py in place of
// llama-server). Labs, choose, type, start, vote, reveal, scoreboard, reload, a stopped test, clear. Every answer of the
// server is kept, so the check also sees what the page was told before each vote. Driven by tests/test_browser.py
// (TestBlindTestEndToEnd), which gives each model its own answer. Prints one JSON line per check: {"name", "ok", "detail"}.
// Usage: node tests/browser/blind_test_check.js PORT
"use strict";
const { chromium } = require("playwright");
const { keepToken } = require("../pages/fake_dom.js");

const BASE = `http://127.0.0.1:${process.argv[2]}`;
const WROTE = { "ANSWER-ONE": "alpha", "ANSWER-TWO": "beta" };
const SPEED = { alpha: "11.5 tokens/s", beta: "22.5 tokens/s" };
const PROMPTS = ["What is the capital of France?", "\u4f60\u597d\uff0c\u4f60\u662f\u8c01\uff1f", "\u0645\u0631\u062d\u0628\u0627 \u{1F680}"];
const results = [];
async function scenario(name, fn) {
  let detail = "";
  try { detail = (await fn()) || ""; } catch (e) { detail = String((e && e.message) || e).split("\n")[0]; }
  results.push({ name, ok: !detail, detail });
}

(async () => {
  const browser = keepToken(await chromium.launch());
  const errors = [], told = [];
  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    page.setDefaultTimeout(20000);
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) errors.push(m.text()); });
    page.on("response", async (r) => { if (r.url().includes("/api/blind")) { try { told.push(await r.json()); } catch (e) { /* the page went away */ } } });
    const text = (sel) => page.innerText(sel);
    const sides = async () => ({ a: (await text(".answer:nth-child(1) pre")).trim(), b: (await text(".answer:nth-child(2) pre")).trim() });
    const board = () => page.$$eval(".board tbody tr", (rows) => Object.fromEntries(rows.map((r) =>
      [r.querySelector(".label").firstChild.textContent, [...r.querySelectorAll("td")].map((c) => +c.textContent)])));
    const want = { alpha: [0, 0, 0, 0, 0], beta: [0, 0, 0, 0, 0] };

    await scenario("Labs links to Blind Test and stays selected there", async () => {
      await page.goto(BASE + "/");
      await page.click("#labs-btn");
      await page.click('#v-labs a[href="/blind-test"]');
      await page.waitForURL(BASE + "/blind-test");
      return (await page.getAttribute("a.nav[data-page=labs]", "aria-current")) === "page" ? "" : "Labs is not the current page";
    });
    await scenario("two models and three prompts in three scripts start the test, and progress is shown", async () => {
      await page.selectOption("#model-1", "alpha.gguf");
      await page.selectOption("#model-2", "beta.gguf");
      await page.fill("#prompts", PROMPTS.join("\n"));
      await page.click("#start");
      await page.waitForSelector("#run:not([hidden])");
      await page.waitForFunction(() => /Answers prompt \d of 3/.test(document.querySelector("#corners").innerText));
      return "";
    });
    await scenario("the answers appear together, without names or speeds, on the page and in every server answer", async () => {
      await page.waitForSelector("#match:not([hidden])");
      const shown = await page.evaluate(() => document.querySelector("#match").outerHTML);
      const bad = ["alpha", "beta", "tokens/s", "11.5", "22.5"].filter((w) => shown.includes(w));
      if (bad.length) return "on the page: " + bad.join();
      const leak = told.flatMap((t) => t.prompts || []).find((p) => Object.keys(p).some((k) => !["text", "state", "a", "b"].includes(k)));
      if (leak) return "the server said " + JSON.stringify(leak);
      const s = await sides();
      return Object.keys(WROTE).sort().join() === [s.a, s.b].sort().join() ? "" : JSON.stringify(s);
    });
    for (const [n, vote] of [[1, "a"], [2, "tie"], [3, "b"]]) {
      await scenario(`round ${n}: the vote "${vote}" reveals the right names and speeds`, async () => {
        if (!(await text("#round-h")).includes(`Round ${n} of 3`)) return await text("#round-h");
        if ((await text("#prompt")) !== PROMPTS[n - 1]) return "prompt: " + (await text("#prompt"));
        const s = await sides();
        await page.click("#vote-" + vote);
        await page.waitForSelector(".answer .name");
        for (const [i, side] of [[1, "a"], [2, "b"]]) {
          const name = WROTE[s[side]], head = await text(`.answer:nth-child(${i}) .answer-head`);
          if (!head.includes(name) || !head.includes(SPEED[name])) return `${side} wrote ${s[side]}, but the page says ${head}`;
          want[name][vote === "tie" ? 2 : vote === side ? 0 : 1]++;
          want[name][4]++;
        }
        if (await page.isVisible("#ballot")) return "the vote buttons are still there";
        if (n < 3) await page.click("#next");
        return "";
      });
    }
    await scenario("the final score and the scoreboard count the three votes, and few votes are not reliable yet", async () => {
      if (!(await page.isVisible("#final"))) return "no final score";
      const got = await board();
      if (JSON.stringify(got, ["alpha", "beta"]) !== JSON.stringify(want, ["alpha", "beta"])) return JSON.stringify([got, want]);
      return /Not reliable yet/.test(await text("#board")) && /personal opinion, not a benchmark/.test(await text("main")) ? "" : "a note is missing";
    });
    await scenario("a reload brings the votes and the scoreboard back, and no vote can be given again", async () => {
      await page.reload();
      await page.waitForSelector(".board");
      return JSON.stringify(await board(), ["alpha", "beta"]) === JSON.stringify(want, ["alpha", "beta"]) && !(await page.isVisible("#ballot")) ? "" : "changed after a reload";
    });
    await scenario("Stop ends another test, and no vote is counted", async () => {
      await page.click("#more");
      await page.click("#start");
      await page.click("#stop");
      await page.waitForSelector("#setup:not([hidden])");
      return /You stopped the test/.test(await text("#last")) && JSON.stringify(await board(), ["alpha", "beta"]) === JSON.stringify(want, ["alpha", "beta"]) ? "" : await text("#last");
    });
    await scenario("Clear asks first, then the scoreboard is empty, also after a reload", async () => {
      await page.click("#clear");
      if (!(await page.isVisible("#confirm")) || !(await page.isVisible(".board"))) return "it did not ask";
      await page.click("#clear-yes");
      await page.waitForFunction(() => /No votes yet/.test(document.querySelector("#board").innerText));
      await page.reload();
      await page.waitForFunction(() => /No votes yet/.test(document.querySelector("#board").innerText));
      return "";
    });
    await scenario("nothing is wider than a phone, and the browser stored no prompt", async () => {
      await page.setViewportSize({ width: 360, height: 780 });
      const wide = await page.evaluate(() => document.documentElement.scrollWidth);
      const kept = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
      return wide > 360 ? "width " + wide : /capital|\u4f60/.test(kept) ? kept : "";
    });
    await scenario("no script error and nothing blocked by the policy", async () => errors.join(" | "));
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(1); });
