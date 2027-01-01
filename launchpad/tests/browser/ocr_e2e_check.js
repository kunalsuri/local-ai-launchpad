// The whole OCR flow in a real browser, with nothing stood in for the page: the real setup server (ui_server.py)
// serves /ocr under its Content-Security-Policy, the page gets its token for the one-time code in the link, and Start runs a real
// process (tests/fake_ocr_engine.py, in place of the OCR engine). Click the OCR tab on the setup page, Start, read a
// picture through /api/ocr/read, Stop. Driven by tests/test_browser.py (TestOcrEndToEnd).
// Prints one JSON line per check: {"name", "ok", "detail"}. Usage: node tests/browser/ocr_e2e_check.js PORT
"use strict";
const { chromium } = require("playwright");

const BASE = `http://127.0.0.1:${process.argv[2]}`;
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(1000)]);
const results = [];
const check = (name, detail) => results.push({ name, ok: !detail, detail: detail || "" });
async function scenario(name, fn) {
  try { check(name, (await fn()) || ""); } catch (e) { check(name, String(e && e.message || e).split("\n")[0]); }
}
const visible = (page, sel) => page.evaluate((s) => { const e = document.querySelector(s); return !!(e && !e.hidden && e.offsetParent); }, sel);

(async () => {
  const browser = await chromium.launch();
  const errors = [];
  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    page.setDefaultTimeout(15000);
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) errors.push(m.text()); });

    await page.goto(BASE + "/?code=" + process.env.LP_PAGE_CODE);      // the link the terminal prints
    await scenario("Labs links to OCR and Speech and stays selected on OCR", async () => {
      await page.click("#labs-btn");
      await page.locator('#v-labs a[href="/speech"]').waitFor();
      await page.click('#v-labs a[href="/ocr"]');
      await page.waitForURL(BASE + "/ocr");
      const current = await page.getAttribute("a.nav[data-page=labs]", "aria-current");
      return current === "page" ? "" : "Labs not marked current: " + current;
    });
    await scenario("before Start, the engine is not running and reading is off", async () => {
      await page.waitForFunction(() => /Not running/.test(document.querySelector("#engine-state").textContent));
      if (!(await visible(page, "#start"))) return "no Start OCR model button";
      return (await page.isDisabled("#choose")) ? "" : "Choose file is enabled before the engine runs";
    });
    await scenario("Start runs the engine and the page shows it running", async () => {
      await page.click("#start");
      await page.waitForFunction(() => /Running/.test(document.querySelector("#engine-state").textContent));
      if (!(await visible(page, "#stop"))) return "no Stop OCR model button while running";
      return (await page.isDisabled("#choose")) ? "Choose file still disabled while running" : "";
    });
    await scenario("a picture goes through the setup server to the engine and its text comes back", async () => {
      await page.setInputFiles("#file", { name: "scan.png", mimeType: "image/png", buffer: PNG });
      await page.waitForFunction(() => !document.querySelector("#result").hidden);
      const out = await page.textContent("#output");
      return out === `fake text of ${PNG.length} bytes` ? "" : "output: " + JSON.stringify(out);
    });
    await scenario("the engine's refusal reaches the page in its words", async () => {
      await page.setInputFiles("#file", { name: "fake.png", mimeType: "image/png", buffer: Buffer.from("not a picture") });
      await page.waitForFunction(() => /fake\.png/.test(document.querySelector("#output").textContent));
      const out = await page.textContent("#output");
      return out.includes("Send a PDF, PNG, JPEG or TIFF file.") ? "" : "output: " + out;
    });
    await scenario("Stop stops the engine and reading is off again", async () => {
      await page.click("#stop");
      await page.waitForFunction(() => /Not running/.test(document.querySelector("#engine-state").textContent));
      return (await page.isDisabled("#choose")) ? "" : "Choose file still enabled after Stop";
    });
    check("no script errors or policy refusals", errors.join("; "));
    await ctx.close();
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})();
