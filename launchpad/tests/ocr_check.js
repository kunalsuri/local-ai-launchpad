// Opens the OCR page in a real browser (Chromium via Playwright), served by the real OCR engine server
// (launchpad/engines/ocria/server.py with a fake parser, started by tests/test_browser.py on a free port).
// What only this shows: the page's script runs under the engine's Content-Security-Policy (nonce), the browser's
// own POST of a File passes the engine's Host and Origin checks with a Content-Length, Save downloads a file, and
// the layout holds at phone and desktop widths in light and dark.
// Prints one JSON line per check: {"name", "ok", "detail"}. Usage: node tests/ocr_check.js PORT
"use strict";
const { chromium } = require("playwright");

const BASE = `http://127.0.0.1:${process.argv[2]}/`;
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(64)]);
const results = [];
const check = (name, detail) => results.push({ name, ok: !detail, detail: detail || "" });
async function scenario(name, fn) {
  try { check(name, (await fn()) || ""); } catch (e) { check(name, String(e && e.message || e).split("\n")[0]); }
}

async function open(browser, { width = 1280, scheme = "light" } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme, acceptDownloads: true });
  const page = await ctx.newPage();
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) errors.push(m.text()); });
  await page.goto(BASE);
  await page.waitForFunction(() => document.querySelector("#engine").textContent !== "connecting...");
  return { page, ctx, errors };
}

async function readFile(page, name = "scan.png") {
  await page.setInputFiles("#file", { name, mimeType: "image/png", buffer: PNG });
  await page.waitForFunction(() => !document.querySelector("#result").hidden);
}

(async () => {
  const browser = await chromium.launch();
  try {
    {
      const { page, ctx, errors } = await open(browser);
      await scenario("the script runs under the engine's policy and finds the model", async () => {
        const badge = await page.textContent("#engine");
        return badge === "OCRia-nano" ? "" : "badge: " + badge;
      });
      await readFile(page);
      await scenario("a chosen picture is read through the engine and its Markdown shown", async () => {
        const out = await page.textContent("#output");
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
        const body = require("fs").readFileSync(await download.path(), "utf8");
        return name === "scan.txt" && body === "Invoice Total: 42" ? "" : name + ": " + JSON.stringify(body);
      });
      await scenario("the engine's refusal of a file that only looks like a picture is shown", async () => {
        await page.setInputFiles("#file", { name: "fake.png", mimeType: "image/png", buffer: Buffer.from("just text") });
        await page.waitForFunction(() => document.querySelector("#output").textContent.includes("fake.png"));
        const out = await page.textContent("#output");
        return out.includes("PDF, PNG, JPEG or TIFF") ? "" : "output: " + out;
      });
      await scenario("every button has a name", async () => {
        const nameless = await page.$$eval("button", (bs) => bs.filter((b) => !b.hidden && b.offsetParent && !(b.getAttribute("aria-label") || b.textContent.trim())).length);
        return nameless ? nameless + " buttons without a name" : "";
      });
      check("no script errors or policy refusals (desktop, light)", errors.join("; "));
      await ctx.close();
    }
    for (const [width, scheme] of [[390, "light"], [390, "dark"], [1280, "dark"]]) {
      const { page, ctx, errors } = await open(browser, { width, scheme });
      await readFile(page);
      await scenario(`no sideways scroll at ${width}px (${scheme})`, async () => {
        const s = await page.evaluate(() => ({ doc: document.documentElement.scrollWidth, win: window.innerWidth }));
        return s.doc <= s.win ? "" : JSON.stringify(s);
      });
      check(`no script errors or policy refusals (${width}px, ${scheme})`, errors.join("; "));
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})();
