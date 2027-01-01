// The Speech lab in a real browser, with nothing stood in for the page: the real setup server (ui_server.py) serves
// /speech under its Content-Security-Policy and the page has its token from an earlier visit; the engines are the real
// processes of the test doubles (tests/fake_whisper_server.py behind a whisper-server shim, and
// tests/fake_transcribe_engine.py as the engine). Chromium runs with a fake microphone
// (--use-fake-ui-for-media-stream --use-fake-device-for-media-stream), so getUserMedia answers with a test tone.
// What it settles that the Node harness cannot: is the page's address a secure context, does getUserMedia work there
// (the first check names the values it saw), which audio path (worklet or script processor) the browser took under the
// server's policy, and that both engines' text comes back after a real 2 s recording. Then the layout: no sideways
// scroll at 390, 768 and 1280 px in light and dark, no script errors, no "null"/"undefined", named buttons.
// Driven by tests/test_browser.py (TestSpeechPage). Prints one JSON line per check: {"name", "ok", "detail"}.
// Usage: node tests/browser/speech_check.js PORT
"use strict";
const { chromium } = require("playwright");
const { keepToken } = require("../pages/fake_dom.js");

const BASE = `http://127.0.0.1:${process.argv[2]}`;
const results = [];
const check = (name, detail) => results.push({ name, ok: !detail, detail: detail || "" });
async function scenario(name, fn) {
  try { check(name, (await fn()) || ""); } catch (e) { check(name, String(e && e.message || e).split("\n")[0]); }
}
const text = (page, sel) => page.evaluate((s) => (document.querySelector(s) || {}).textContent || "", sel).then((t) => t.trim());
const visible = (page, sel) => page.evaluate((s) => { const e = document.querySelector(s); return !!(e && !e.hidden && e.offsetParent); }, sel);

// What must hold in every view of the page.
async function inspect(page) {
  return page.evaluate(async () => {
    await Promise.all(document.getAnimations().filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => {})));
    const problems = [];
    const doc = document.documentElement;
    if (doc.scrollWidth > doc.clientWidth + 1) {
      const wide = [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > doc.clientWidth + 1 && e.offsetParent !== null);
      const culprit = wide.find((e) => ![...e.children].some((c) => wide.includes(c))) || wide[0];
      problems.push(`page scrolls sideways: ${doc.scrollWidth}px wide in a ${doc.clientWidth}px window` + (culprit ? ` (widest: <${culprit.tagName.toLowerCase()} id="${culprit.id}" class="${culprit.className}">)` : ""));
    }
    const leaked = document.body.innerText.match(/\b(null|undefined|NaN|\[object Object\])\b/);
    if (leaked) problems.push(`"${leaked[0]}" is shown on the page`);
    for (const b of document.querySelectorAll("button, a[href], input, select")) {
      if (b.offsetParent === null && b.type !== "file") continue;
      const name = (b.getAttribute("aria-label") || b.innerText || b.value || b.title || "").trim();
      if (!name) problems.push(`a <${b.tagName.toLowerCase()}> has no accessible name: ${b.outerHTML.slice(0, 80)}`);
    }
    return problems;
  });
}

async function open(browser, { width = 1280, scheme = "light" } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: scheme, permissions: ["microphone"] });
  const page = await ctx.newPage();
  page.setDefaultTimeout(20000);
  await page.addInitScript(() => {                          // keep every stream the page asks for, to see it released
    window.__streams = [];
    const md = navigator.mediaDevices;
    if (!md) return;
    const ask = md.getUserMedia.bind(md);
    md.getUserMedia = async (c) => { const s = await ask(c); window.__streams.push(s); return s; };
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) errors.push(m.text()); });
  await page.goto(BASE + "/speech");
  await page.waitForFunction(() => !/Checking/.test(document.querySelector("#w-state").textContent) && !/Checking/.test(document.querySelector("#t-state").textContent));
  return { page, ctx, errors };
}
const until = (page, id, words) => page.waitForFunction(([i, w]) => document.querySelector(i).textContent.includes(w), [id, words]);

(async () => {
  const browser = keepToken(await chromium.launch({ args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"] }));
  try {
    for (const [width, scheme] of [[390, "light"], [390, "dark"], [768, "light"], [768, "dark"], [1280, "light"], [1280, "dark"]]) {
      const { page, ctx, errors } = await open(browser, { width, scheme });
      check(`engines idle at ${width}px (${scheme}): no sideways scroll, no null or undefined on screen, every control named`, (await inspect(page)).join("; "));
      check(`engines idle at ${width}px (${scheme}): no script errors or policy refusals`, errors.join("; "));
      const nav = await page.evaluate(() => { const n = document.querySelector(".site-nav"); return { scroll: n.scrollWidth, shown: n.clientWidth }; });
      check(`engines idle at ${width}px (${scheme}): all six page links fit in the header without scrolling it`, nav.scroll <= nav.shown + 1 ? "" : JSON.stringify(nav));
      await ctx.close();
    }

    const { page, ctx, errors } = await open(browser);
    await scenario("the header has the six page links and marks Labs as the current section", async () => {
      const links = await page.$$eval(".site-nav a", (as) => as.map((a) => [a.textContent.trim(), a.getAttribute("href"), a.getAttribute("aria-current")]));
      const want = JSON.stringify([["Home", "/", null], ["My models", "/#models", null], ["Discover", "/barometer", null], ["Labs", "/#labs", "page"], ["Settings", "/#settings", null], ["Guard", "/guard", null]]);
      return JSON.stringify(links) === want ? "" : JSON.stringify(links);
    });
    await scenario("before Start: both engines are Not running with their Start buttons, and Record is off with its reason", async () => {
      const got = { w: await text(page, "#w-state"), t: await text(page, "#t-state"), ws: await visible(page, "#w-start"), ts: await visible(page, "#t-start"),
        record: await page.isDisabled("#record"), why: await text(page, "#rec-why") };
      return got.w === "Not running" && got.t === "Not running" && got.ws && got.ts && got.record && got.why === "Start at least one engine above to record." ? "" : JSON.stringify(got);
    });

    // A fact the plan asked to be verified, not assumed. The name carries the values the browser gave.
    const facts = await page.evaluate(async () => {
      const out = { href: location.href, secure: window.isSecureContext, hasMediaDevices: !!navigator.mediaDevices, gum: "not tried" };
      if (navigator.mediaDevices) {
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false } });
          out.gum = "ok, tracks: " + stream.getAudioTracks().map((t) => t.readyState).join(",");
          stream.getTracks().forEach((t) => t.stop());
        } catch (e) { out.gum = "failed: " + e.name; }
      }
      return out;
    });
    check(`FACT at ${facts.href}: window.isSecureContext=${facts.secure}, navigator.mediaDevices=${facts.hasMediaDevices}, getUserMedia ${facts.gum}`,
      facts.secure === true && facts.hasMediaDevices && facts.gum.startsWith("ok") ? "" : JSON.stringify(facts));

    await scenario("Start whisper.cpp runs it (a real process), the model choice lists the downloaded model, Stop appears", async () => {
      const options = await page.$$eval("#w-select option", (os) => os.map((o) => o.value));
      if (JSON.stringify(options) !== JSON.stringify(["ggml-tiny.en.bin"])) return "options: " + JSON.stringify(options);
      await page.click("#w-start");
      await until(page, "#w-state", "Running");
      return (await visible(page, "#w-stop")) && !(await visible(page, "#w-start")) ? "" : "Stop whisper.cpp is not shown while it runs";
    });
    await scenario("Start transcribe.cpp runs it (a real process) and Stop appears", async () => {
      await page.click("#t-start");
      await until(page, "#t-state", "Running");
      return (await visible(page, "#t-stop")) && !(await visible(page, "#t-start")) ? "" : "Stop transcribe.cpp is not shown while it runs";
    });
    await scenario("a 2 s recording with the fake microphone gives text from both engines, then Done", async () => {
      await page.click("#record");
      await page.waitForSelector("#stop-record:not([hidden])");
      const path = await page.getAttribute("#rec-status", "data-path");
      check(`FACT audio path taken under the server's policy: ${path}`, path === "worklet" ? "" : "expected worklet, got " + path);
      await page.waitForTimeout(2000);
      await page.click("#stop-record");
      await page.waitForSelector("#record:not([hidden])");
      await until(page, "#r-w-state", "Done");
      await until(page, "#r-t-state", "Done");
      const got = { w: await text(page, "#r-w-text"), t: await text(page, "#r-t-text"), wf: await text(page, "#r-w-first"), tf: await text(page, "#r-t-first"),
        ws: await text(page, "#r-w-speed"), ts: await text(page, "#r-t-speed") };
      if (!got.w || !got.t) return "no text from an engine: " + JSON.stringify(got);
      if (!/^First word after \d+ ms$/.test(got.tf) || !/^Speed: RTF \d+\.\d\d \(below 1 is faster than real time\)$/.test(got.ts)) return "numbers: " + JSON.stringify(got);
      check(`FACT the texts the two engines gave for the 2 s recording: whisper.cpp "${got.w}", transcribe.cpp "${got.t}"`, "");
    });
    await scenario("the recording released the microphone: every stream the page opened has only ended tracks", async () => {
      const got = await page.evaluate(() => window.__streams.map((s) => s.getTracks().map((t) => t.readyState)));
      if (got.length < 2) return "the page opened no stream of its own: " + JSON.stringify(got);
      return got.every((tracks) => tracks.every((t) => t === "ended")) ? "" : "streams: " + JSON.stringify(got);
    });
    check("recording view at 1280px (light): no sideways scroll, no null or undefined on screen, every control named", (await inspect(page)).join("; "));
    check("the whole flow: no script errors or policy refusals", errors.join("; "));
    await ctx.close();

    for (const [width, scheme] of [[390, "light"], [390, "dark"], [768, "light"], [768, "dark"], [1280, "dark"]]) {
      const view = await open(browser, { width, scheme });
      await view.page.click("#record");
      await view.page.waitForSelector("#stop-record:not([hidden])");
      await view.page.waitForTimeout(1200);
      await view.page.click("#stop-record");
      await until(view.page, "#r-w-state", "Done");
      check(`results at ${width}px (${scheme}): no sideways scroll, no null or undefined on screen, every control named`, (await inspect(view.page)).join("; "));
      check(`results at ${width}px (${scheme}): no script errors or policy refusals`, view.errors.join("; "));
      await view.ctx.close();
    }

    await scenario("Stop whisper.cpp and Stop transcribe.cpp end both processes and Record is off again", async () => {
      const { page: last, ctx: lastCtx } = await open(browser);
      await last.click("#w-stop");
      await until(last, "#w-state", "Not running");
      await last.click("#t-stop");
      await until(last, "#t-state", "Not running");
      const off = await last.isDisabled("#record");
      await lastCtx.close();
      return off ? "" : "Record is still on";
    });
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})().catch((e) => { console.log(JSON.stringify({ name: "speech_check crashed", ok: false, detail: String(e) })); process.exit(1); });
