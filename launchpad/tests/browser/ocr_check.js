// Opens ui/ocr/index.html in a real browser (Chromium via Playwright). Every request is answered by this script
// (page.route), like tests/browser/tasks_check.js: the page itself at /ocr, and the setup server's /api/session and /api/ocr*
// (status, start, stop, read). What only a real browser shows: the page's script runs, the engine panel changes with the
// engine's state, the browser's own POST of a File carries the token and the file's bytes, Save downloads a file, the OCR
// tab of the shared header is marked as the current page, and the layout holds at phone, tablet and desktop widths in
// light and dark, in every state of the panel (not set up, idle, running with a result, failed).
// Prints one JSON line per check: {"name", "ok", "detail"}. Usage: node tests/browser/ocr_check.js ui/ocr/index.html
"use strict";
const fs = require("fs");
const { chromium } = require("playwright");

const HTML = fs.readFileSync(process.argv[2], "utf8");
const BASE = "http://127.0.0.1:8080/";
const TOKEN = "tok-browser-9";
const CODE = "one.time";
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(64)]);
const LICENCE = { name: "Example Community Licence 1.0", url: "https://example.org/licence", summary: "Free for personal use. Read it before any commercial use." };
const STATUS = {
  engine: "ocria", title: "OCRia-nano", licence: LICENCE, set_up: true, setup_steps: ["python launchpad/engines/ocria/setup.py --install"],
  model_installed: true, pull_command: "python launchpad/engines/ocria/server.py --pull", state: "idle", port: null, log: [],
};
const MODES = {
  idle: {},
  notSetUp: { set_up: false, model_installed: null },
  noModel: { model_installed: false },
  failed: { state: "failed", error: "The OCR engine stopped: it ran out of memory.", log: ["loading the model", "Traceback (most recent call last):", "MemoryError: " + "x".repeat(200)] },
};
const results = [];
const check = (name, detail) => results.push({ name, ok: !detail, detail: detail || "" });
async function scenario(name, fn) {
  try { check(name, (await fn()) || ""); } catch (e) { check(name, String(e && e.message || e).split("\n")[0]); }
}

// The stand-in for the setup server. Start moves the engine to "starting", and the next status request finds it running;
// Stop moves it to "stopping", and the next status request finds it stopped. A POST without the page token is refused.
async function open(browser, { width = 1280, scheme = "light", mode = "idle", state = "" } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme, acceptDownloads: true });
  const page = await ctx.newPage();
  page.setDefaultTimeout(6000);
  const errors = [], seen = { posts: [], reads: [] };
  const st = { ...STATUS, ...MODES[mode], ...(state ? { state } : {}) };
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) errors.push(m.text()); });
  const json = (status, body) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const p = url.pathname;
    if (p === "/ocr") return route.fulfill({ contentType: "text/html", body: HTML });
    if (p === "/api/session") return req.headers()["x-lp-code"] === CODE ? route.fulfill(json(200, { token: TOKEN })) : route.fulfill(json(403, { error: "forbidden" }));
    if (p === "/api/ocr" && req.method() === "GET") {
      if (st.state === "starting") { st.state = "running"; st.port = 8801; }
      else if (st.state === "stopping") { st.state = "stopped"; st.port = null; }
      return route.fulfill(json(200, st));
    }
    if (p.startsWith("/api/ocr/") && req.method() === "POST") {
      seen.posts.push({ path: p, token: req.headers()["x-lp-token"] });
      if (req.headers()["x-lp-token"] !== TOKEN) return route.fulfill(json(403, { error: "Not allowed: the page token is missing or wrong." }));
      if (p === "/api/ocr/start") { st.state = "starting"; return route.fulfill(json(202, st)); }
      if (p === "/api/ocr/stop") { st.state = "stopping"; return route.fulfill(json(200, st)); }
      if (p === "/api/ocr/read") {
        if (st.state !== "running") return route.fulfill(json(409, { error: "The OCR engine is not running. Press Start first." }));
        const body = req.postDataBuffer() || Buffer.alloc(0);
        seen.reads.push(body.length);
        if (!body.subarray(0, 4).equals(PNG.subarray(0, 4))) return route.fulfill(json(415, { error: "Send a PDF, PNG, JPEG or TIFF file." }));
        return route.fulfill(json(200, { text: "# Invoice\n\nTotal: 42", pages: [{ page: 1, markdown: "# Invoice\n\nTotal: 42", text: "Invoice Total: 42" }] }));
      }
    }
    return route.fulfill({ status: 404, body: "" });
  });
  await page.goto(BASE + "ocr?code=" + CODE);        // as from the terminal's link
  await page.waitForFunction(() => document.querySelector("#engine-state").textContent.trim() !== "Checking the OCR model...");
  return { page, ctx, errors, seen, st };
}

const stateText = (page) => page.evaluate(() => document.querySelector("#engine-state").textContent.trim());
const until = (page, text) => page.waitForFunction((t) => document.querySelector("#engine-state").textContent.trim() === t, text);

// What must hold in every view of the page.
async function inspect(page) {
  return page.evaluate(async () => {
    await Promise.all(document.getAnimations().filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => {})));
    const problems = [];
    const doc = document.documentElement;
    if (doc.scrollWidth > doc.clientWidth + 1) {
      const wide = [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > doc.clientWidth + 1 && e.offsetParent !== null);
      const culprit = wide.find((e) => ![...e.children].some((c) => wide.includes(c))) || wide[0];
      problems.push(`page scrolls sideways: ${doc.scrollWidth}px wide in a ${doc.clientWidth}px window` + (culprit ? ` (widest: <${culprit.tagName.toLowerCase()} class="${culprit.className}">)` : ""));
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

(async () => {
  const browser = await chromium.launch();
  try {
    {
      const { page, ctx, errors, seen, st } = await open(browser);
      await scenario("the header has the six page links and marks Labs as the current section", async () => {
        const links = await page.$$eval(".site-nav a", (as) => as.map((a) => [a.textContent.trim(), a.getAttribute("href"), a.getAttribute("aria-current")]));
        const want = JSON.stringify([["Home", "/", null], ["My models", "/#models", null], ["Discover", "/barometer", null], ["Labs", "/#labs", "page"], ["Settings", "/#settings", null], ["Guard", "/guard", null]]);
        return JSON.stringify(links) === want ? "" : JSON.stringify(links);
      });
      await scenario("idle: Start is the one button, reading is off and says why, the licence is shown", async () => {
        const got = await page.evaluate(() => ({
          start: !document.querySelector("#start").hidden, stop: !document.querySelector("#stop").hidden,
          choose: document.querySelector("#choose").disabled, why: document.querySelector("#drop-why").textContent,
          licence: document.querySelector("#engine-licence").innerText, state: document.querySelector("#engine-state").textContent.trim() }));
        if (!got.start || got.stop) return JSON.stringify(got);
        if (!got.choose || got.why !== "Start the OCR model to read a file.") return JSON.stringify(got);
        return got.licence.includes("Example Community Licence 1.0") && got.state === "Not running" ? "" : JSON.stringify(got);
      });
      check("idle view: no sideways scroll, no null or undefined on screen, every control named", (await inspect(page)).join("; "));
      await scenario("Start shows 'Starting the OCR model...' and then Running, with Stop in its place", async () => {
        await page.click("#start");
        await page.waitForFunction(() => /^(Starting the OCR model\.\.\.|Running)$/.test(document.querySelector("#engine-state").textContent.trim()));
        await until(page, "Running");
        const got = await page.evaluate(() => ({ start: !document.querySelector("#start").hidden, stop: !document.querySelector("#stop").hidden, choose: document.querySelector("#choose").disabled }));
        if (seen.posts[0].path !== "/api/ocr/start" || seen.posts[0].token !== TOKEN) return "start request: " + JSON.stringify(seen.posts);
        return !got.start && got.stop && !got.choose ? "" : JSON.stringify(got);
      });
      await scenario("a chosen picture is read through the setup page and its Markdown shown", async () => {
        await page.setInputFiles("#file", { name: "scan.png", mimeType: "image/png", buffer: PNG });
        await page.waitForFunction(() => !document.querySelector("#result").hidden);
        const out = await page.textContent("#output");
        const read = seen.posts.find((x) => x.path === "/api/ocr/read");
        if (!read || read.token !== TOKEN) return "read request: " + JSON.stringify(seen.posts);
        if (seen.reads[0] !== PNG.length) return "the engine got " + seen.reads[0] + " bytes, not " + PNG.length;
        return out === "# Invoice\n\nTotal: 42" ? "" : "output: " + JSON.stringify(out);
      });
      await scenario("Plain text shows the page's own text", async () => {
        await page.click("[data-view=text]");
        const out = await page.textContent("#output");
        return out === "Invoice Total: 42" ? "" : "output: " + JSON.stringify(out);
      });
      await scenario("Save downloads the view on screen, named after the file", async () => {
        const [download] = await Promise.all([page.waitForEvent("download"), page.click("#save")]);
        const name = download.suggestedFilename();
        const body = fs.readFileSync(await download.path(), "utf8");
        return name === "scan.txt" && body === "Invoice Total: 42" ? "" : name + ": " + JSON.stringify(body);
      });
      await scenario("the refusal of a file that only looks like a picture is shown in the server's words", async () => {
        await page.setInputFiles("#file", { name: "fake.png", mimeType: "image/png", buffer: Buffer.from("just text") });
        await page.waitForFunction(() => document.querySelector("#output").textContent.includes("fake.png"));
        const out = await page.textContent("#output");
        return out === "Could not read fake.png: Send a PDF, PNG, JPEG or TIFF file." ? "" : "output: " + out;
      });
      check("running view: no sideways scroll, no null or undefined on screen, every control named", (await inspect(page)).join("; "));
      await scenario("Stop shows 'Stopping the OCR model...' and then Not running, with Start back and reading off", async () => {
        await page.click("#stop");
        await until(page, "Not running");
        const got = await page.evaluate(() => ({ start: !document.querySelector("#start").hidden, stop: !document.querySelector("#stop").hidden, choose: document.querySelector("#choose").disabled }));
        if (seen.posts.filter((x) => x.path === "/api/ocr/stop").length !== 1) return "stop requests: " + JSON.stringify(seen.posts);
        return got.start && !got.stop && got.choose ? "" : JSON.stringify(got);
      });
      await scenario("a file given to a model that is not running is not sent, and the reason is said", async () => {
        const before = seen.reads.length;
        await page.setInputFiles("#file", { name: "late.png", mimeType: "image/png", buffer: PNG });
        const shown = await page.evaluate(() => document.querySelector("#file-status").textContent);
        return seen.reads.length === before && shown.includes("not sent") && shown.includes("Start the OCR model") ? "" : "file status: " + shown;
      });
      await scenario("every button has a name", async () => {
        const nameless = await page.$$eval("button", (bs) => bs.filter((b) => !b.hidden && b.offsetParent && !(b.getAttribute("aria-label") || b.textContent.trim())).length);
        return nameless ? nameless + " buttons without a name" : "";
      });
      check("no script errors or policy refusals (desktop, light)", errors.join("; "));
      await ctx.close();
    }
    {
      const { page, ctx } = await open(browser, { mode: "notSetUp" });
      await scenario("not set up: no Start button, the steps are shown as commands, the guide is named", async () => {
        const got = await page.evaluate(() => ({ start: !document.querySelector("#start").hidden, steps: [...document.querySelectorAll("#engine-setup code")].map((c) => c.textContent),
          copy: document.querySelectorAll("#engine-setup .copy-btn").length, words: document.querySelector("#engine-setup").innerText, why: document.querySelector("#drop-why").textContent }));
        if (got.start || got.steps.length !== 1 || got.copy !== 1) return JSON.stringify(got);
        return got.words.includes("docs/guides/ocr.md") && got.why === "Set up the OCR engine to read a file." ? "" : JSON.stringify(got);
      });
      await ctx.close();
    }
    {
      const { page, ctx } = await open(browser, { mode: "noModel" });
      await scenario("model not installed: the pull command is shown, Start is not, reading is off", async () => {
        const got = await page.evaluate(() => ({ start: !document.querySelector("#start").hidden, code: document.querySelector("#engine-model code").textContent,
          choose: document.querySelector("#choose").disabled, why: document.querySelector("#drop-why").textContent }));
        return !got.start && got.code.includes("--pull") && got.choose && got.why === "Install the OCR model to read a file." ? "" : JSON.stringify(got);
      });
      await ctx.close();
    }
    {
      const { page, ctx } = await open(browser, { mode: "failed" });
      await scenario("failed: the error in words and the log lines, with Start to try again", async () => {
        const got = await page.evaluate(() => ({ state: document.querySelector("#engine-state").textContent.trim(), error: document.querySelector("#engine-error").innerText,
          log: document.querySelector("#log-text").textContent, open: document.querySelector("#log-box").open, start: !document.querySelector("#start").hidden }));
        return got.state === "Failed" && got.error.includes("ran out of memory") && got.log.includes("MemoryError") && got.open && got.start ? "" : JSON.stringify(got);
      });
      await ctx.close();
    }
    for (const mode of ["idle", "notSetUp", "noModel", "failed"]) {
      for (const [width, scheme] of [[390, "light"], [390, "dark"], [768, "light"], [768, "dark"], [1280, "light"], [1280, "dark"]]) {
        const { page, ctx, errors } = await open(browser, { width, scheme, mode });
        if (mode === "idle") {                              // the longest view: a read result under the running panel
          await page.click("#start");
          await until(page, "Running");
          await page.setInputFiles("#file", { name: "scan.png", mimeType: "image/png", buffer: PNG });
          await page.waitForFunction(() => !document.querySelector("#result").hidden);
        }
        const problems = await inspect(page);
        check(`${mode} at ${width}px (${scheme}): no sideways scroll, no null or undefined on screen, every control named`, problems.join("; "));
        check(`${mode} at ${width}px (${scheme}): no script errors or policy refusals`, errors.join("; "));
        await ctx.close();
      }
    }
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})();
