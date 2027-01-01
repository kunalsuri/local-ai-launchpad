// Opens the real setup page in a real browser (Chromium via Playwright) and checks what the fake-DOM harness cannot:
// layout, rendering and real DOM behaviour. Prints one JSON line per check: {"name", "ok", "detail"}.
// Driven by tests/test_browser.py, which starts the real server with a fake computer and no network.
// Usage: node tests/browser/browser_check.js PORT
//
// Why: the page once rendered 835 px wide on a 390 px phone (the header could not wrap) and printed the word "null"
// in tool cards. Both passed every fake-DOM scenario. Each check below names the rule it protects.
"use strict";
const { chromium } = require("playwright");
const { keepToken } = require("../pages/fake_dom.js");
const { readFile } = require("node:fs/promises");

const BASE = `http://127.0.0.1:${process.argv[2]}/`;
const WIDTHS = [[360, 740, "phone"], [768, 1024, "tablet"], [1280, 900, "desktop"]];
const VIEWS = { "": "#tiles .tile:visible, #choose-model:visible", "#settings": "#tools-list .tool", "#labs": "#whisper-card .tool",
  "#llama": "#llama-body .btn, #llama-body .note", "#models": "#models-list .tool, #models-sum" };
const BAROMETER_TABS = ["runs", "makers", "trending", "europe", "ollama", "changes"];
const results = [];
const check = (name, detail) => results.push({ name, ok: !detail, detail: detail || "" });

// Everything that can be judged from one rendered view.
async function inspect(page, phone) {
  return page.evaluate(async (phone) => {
    // A CSS transition still running (a button growing into its hover/focus state) makes the height depend on timing.
    await Promise.all(document.getAnimations().filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => {})));
    const problems = [];
    const doc = document.documentElement;
    if (doc.scrollWidth > doc.clientWidth + 1) {
      const wide = [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > doc.clientWidth + 1 && e.offsetParent !== null);
      const culprit = wide.find((e) => ![...e.children].some((c) => wide.includes(c))) || wide[0];
      // Content that spills out of its own box (a label that cannot wrap) leaves the box narrow: name it too.
      // Scrollers (the nav) are skipped: their overflow is meant to scroll.
      const spill = [...document.querySelectorAll("body *")].filter((e) => e.offsetParent !== null && e.scrollWidth > e.clientWidth + 1
        && e.clientWidth > 0 && !["auto", "scroll", "hidden"].includes(getComputedStyle(e).overflowX) && !e.closest("nav"));
      const leaf = spill.find((e) => ![...e.children].some((c) => spill.includes(c)));
      problems.push(`page scrolls sideways: ${doc.scrollWidth}px wide in a ${doc.clientWidth}px window` +
        (culprit ? ` (widest: <${culprit.tagName.toLowerCase()} class="${culprit.className}">)` : "") +
        (leaf ? ` (content spills out of <${leaf.tagName.toLowerCase()} class="${leaf.className}">: "${(leaf.innerText || "").slice(0, 40)}")` : ""));
    }
    // The decorative waveform sits behind the model's name, details and buttons: on a phone it must not be drawn at all,
    // and on Home's idle hero it is grey, because the accent there would say something runs when nothing does.
    for (const w of document.querySelectorAll(".console-wave")) {
      const shown = getComputedStyle(w).display !== "none" && w.getClientRects().length > 0;
      if (phone && shown) problems.push(`the waveform is drawn behind the words on a phone (in .${w.parentElement.className})`);
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim();
      const probe = document.createElement("i");
      probe.style.color = accent;
      document.body.append(probe);
      const accentRgb = getComputedStyle(probe).color;
      probe.remove();
      if (shown && w.closest(".console-hero") && getComputedStyle(w).color === accentRgb) problems.push("the idle hero's waveform wears the accent");
    }
    const text = document.body.innerText;
    const leaked =text.match(/\b((?:null)+|undefined|NaN|\[object Object\])\b/);
    if (leaked) problems.push(`"${leaked[0]}" is shown on the page`);
    // Chromium can give content inside closed details an offsetParent even when only the summary is visible.
    const visible = (e) => e.checkVisibility({ visibilityProperty: true });
    // ui/DESIGN.md, held in the rendered page (the merged restyle left the Open WebUI card with a browser-blue licence
    // link, a monospace warning list and 700-weight labels, and no test saw it):
    // a link in the content wears a shared style (rule 1: greys build the UI, so no browser-default blue) ...
    for (const a of document.querySelectorAll("main a[href]")) {
      if (visible(a) && !a.matches(".btn, .nav, .link, .tab, .tile, .copy-btn, .icon-btn")) problems.push(`a link without the shared .link style: "${a.innerText.trim().slice(0, 60)}"`);
    }
    // ... headings and labels are weight 500-600, never the browser's 700 bold (rule 5) ...
    for (const e of document.querySelectorAll("main h1, main h2, main h3, main h4, main b, main strong")) {
      if (visible(e) && Number(getComputedStyle(e).fontWeight) > 600) problems.push(`<${e.tagName.toLowerCase()}> is weight ${getComputedStyle(e).fontWeight} (DESIGN.md: 500-600): "${e.innerText.trim().slice(0, 40)}"`);
    }
    // ... and a sentence in a notice is set in the body font: monospace is for commands, paths and logs.
    for (const e of document.querySelectorAll("main .notice li, main .notice p")) {
      if (visible(e) && !e.closest("pre, code, .cmd") && /mono/i.test(getComputedStyle(e).fontFamily)) problems.push(`a sentence in a notice is monospace: "${e.innerText.trim().slice(0, 40)}"`);
    }
    for (const b of document.querySelectorAll("button, a[href], select, input")) {
      if (!visible(b)) continue;
      const name = (b.getAttribute("aria-label") || b.innerText || b.value || b.placeholder || b.title || "").trim()
        || (b.labels && b.labels[0] && b.labels[0].innerText.trim());
      if (!name) problems.push(`a <${b.tagName.toLowerCase()}> has no accessible name: ${b.outerHTML.slice(0, 80)}`);
      if (phone && b.matches(".btn, .nav, .tab, .copy-btn, .theme-btn, .tile")) {
        const r = b.getBoundingClientRect();
        if (r.height < 32) {
          const chain = []; for (let p = b.parentElement; p && chain.length < 4; p = p.parentElement) chain.push(p.tagName.toLowerCase() + (p.className ? "." + String(p.className).trim().split(/\s+/).join(".") : ""));
          problems.push(`tap target ${Math.round(r.height)}px high (exactly ${r.height.toFixed(2)}px, devicePixelRatio ${window.devicePixelRatio}, inside ${chain.join(" < ")}): "${name}"`);
        }
      }
    }
    return problems;
  }, phone);
}

async function openView(page, hash) {
  await page.goto("about:blank");
  await page.goto(BASE + hash);
  await page.waitForSelector(VIEWS[hash], { state: "visible", timeout: 15000 });
  await page.waitForLoadState("networkidle");
}

// Start the Model, end to end against the real server and a fake llama-server: done -> Start -> running -> Stop.
async function chatFlow(browser) {
  for (const [width, height, label] of [WIDTHS[0], WIDTHS[2]]) {
    const name = `${label} ${width}px: start chatting, open the chat, stop it`;
    const context = await browser.newContext({ viewport: { width, height } });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });   // a CSP violation shows up here
    let problems = [];
    try {
      await openView(page, "");
      if (await page.locator("#choose-model").isVisible()) await page.locator("#choose-model").click();
      await page.getByRole("button", { name: /General chat/ }).click();
      await page.waitForSelector("#v-pick:not([hidden]) .pick");
      await page.getByRole("button", { name: /Get this model|Use this model/ }).click();
      await page.waitForSelector("#v-done:not([hidden])", { timeout: 15000 });
      await page.getByRole("button", { name: "Start the Model" }).click();
      const link = page.getByRole("link", { name: "Open the chat" });
      await link.waitFor({ timeout: 30000 });
      problems = problems.concat(await inspect(page, label === "phone"));
      const href = await link.getAttribute("href");
      const health = await page.request.get(href + "health");
      if (health.status() !== 200) problems.push(`the chat link ${href} does not answer: ${health.status()}`);
      // A real click, as a user makes it: Chromium sends Sec-Fetch-Site: same-site from this port to the chat's, which
      // the guard once answered 403 (page.request above sends no such header, so it never saw that).
      for (const [id, title] of [["chat", null], ["translation", /Translation/], ["tasks", /Tasks|Summarize/]]) {
        const tile = page.locator(`#chat-box [data-page="${id}"]`);
        if (!(await tile.count())) { problems.push(`no ${id} link after Start the Model`); continue; }
        const [popup] = await Promise.all([page.waitForEvent("popup"), tile.click()]);
        await popup.waitForLoadState("domcontentloaded");
        const status = await popup.evaluate(() => (performance.getEntriesByType("navigation")[0] || {}).responseStatus);
        // The stand-in llama-server has no web page of its own at / (404): for the chat link, only the guard's refusal counts.
        if (id === "chat" ? status === 403 : status !== 200) problems.push(`clicking ${id} opened ${popup.url()} with HTTP ${status}`);
        if (title && !title.test(await popup.title())) problems.push(`clicking ${id} opened "${await popup.title()}"`);
        if (title) {
          const links = await popup.locator(".site-nav a").evaluateAll((els) => els.map((a) => a.href));
          const expected = ["", "#models", "barometer", "#labs", "#settings", "guard"].map((s) => BASE + s);
          if (JSON.stringify(links) !== JSON.stringify(expected)) problems.push(id + " navigation: " + JSON.stringify(links));
          else {
            await popup.locator("#home-btn").click();
            await popup.locator('#warn [data-page="chat"]').waitFor({ timeout: 5000 });
          }
        }
        await popup.close();
      }
      if (label === "desktop" && process.env.LP_SHOT) await page.locator("#chat-box").screenshot({ path: process.env.LP_SHOT });
      // Reopening Launchpad while the model runs should lead straight back to the same guarded chat.
      const home = await context.newPage();
      home.on("pageerror", (e) => errors.push(String(e)));
      await home.goto(BASE);
      const resume = home.locator('#warn [data-page="chat"]');
      await resume.waitFor({ timeout: 15000 });
      if (await resume.getAttribute("href") !== href) problems.push("Home sent the user to a different chat");
      if (await home.locator("#steps").isVisible()) problems.push("Home showed the wizard while running");
      problems = problems.concat(await inspect(home, label === "phone"));
      await page.locator("#chat-box").getByRole("button", { name: "Stop" }).click();
      await page.locator("#chat-box").getByText("The model is stopped.").waitFor({ timeout: 15000 });
      await resume.waitFor({ state: "hidden", timeout: 15000 });
      await home.close();
      problems = problems.concat(await inspect(page, label === "phone"));
      // Stopped, with the model on disk and llama-server found: Home shows it large and idle. inspect() holds its
      // waveform to the rules (grey, not drawn on a phone).
      const idle = await context.newPage();
      idle.on("pageerror", (e) => errors.push(String(e)));
      await idle.goto(BASE);
      try {
        await idle.locator("#home-model .console-hero").waitFor({ timeout: 15000 });
        const label0 = (await idle.locator("#home-model .console-label").innerText()).trim();
        if (!/ready on this computer/i.test(label0)) problems.push(`the stopped model's hero says "${label0}"`);
        problems = problems.concat(await inspect(idle, label === "phone"));
      } catch (e) {
        problems.push("Home did not show the stopped model ready to run: " + (await idle.locator("#home-model").innerText()).replace(/\s+/g, " ").slice(0, 300));
      }
      await idle.close();
    } catch (e) {
      // Say what the page showed when it broke: the chat panel's state and llama-server's output are in there.
      const seen = await page.evaluate(() => ["#done-next", "#chat-box"].map((s) => {
        const el = document.querySelector(s);
        return s + ": " + (el ? el.innerText.replace(/\s+/g, " ").trim().slice(0, 600) : "(missing)");
      }).join(" | ")).catch(() => "(page not readable)");
      problems.push("flow broke: " + e.message.split("\n")[0] + " -- on screen: " + seen);
    }
    check(name, [...problems, ...errors].join("; "));
    await context.close();
  }
}

(async () => {
  const browser = keepToken(await chromium.launch());
  if (process.argv[3] === "details") {
    // Deliberately unnamed controls tell us which parts of the disclosure inspect() actually checks.
    try {
      const page = await browser.newPage();
      await page.setContent('<details><summary>More <button id="summary"></button></summary><button id="body"></button></details>');
      for (const open of [false, true, false, true]) {
        await page.locator("details").evaluate((e, value) => { e.open = value; }, open);
        const problems = await inspect(page, false);
        const missing = problems.filter((p) => p.includes("has no accessible name"));
        if (!missing.some((p) => p.includes('id="summary"')) || missing.some((p) => p.includes('id="body"')) !== open) {
          throw new Error(`details open=${open}: ${JSON.stringify(problems)}`);
        }
      }
    } finally { await browser.close(); }
    return;
  }
  if (process.argv[3] === "library") {
    const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
    page.setDefaultTimeout(15000);
    const button = name => page.getByRole("button", { name, exact: true });
    const shots = process.env.LIBRARY_SCREENSHOTS;
    const capture = async name => {
      if (shots) await page.screenshot({ path: shots + "/" + name + ".png" });
      const problems = await inspect(page, false);
      if (problems.length) throw Error(problems.join(", "));
    };
    try {
      await page.goto(BASE + "#settings");
      await button("Add external drive").click();
      await page.locator("#store-path").fill(process.argv[4]);
      await page.locator("#location-picker button.primary").click();
      await page.locator("#location-list").getByText(/1 file set/).waitFor();
      await capture("locations");
      await page.locator("#models-btn").click();
      await button("Favourite").click();
      await button("Unfavourite").waitFor();
      await page.getByLabel("Search models").fill("Llama");
      await capture("library");
      await page.locator("#home-btn").click();
      await page.locator("#home-model .primary").click();
      // This fixture's full context exceeds the test machine's memory. Quick start pauses for confirmation.
      await page.locator("#done-next").getByRole("button", { name: "Start the Model" }).click();
      await page.locator("#chat-box").getByRole("link", { name: "Open the chat" }).first().waitFor();
      await capture("running");
      await page.locator("#chat-box").getByRole("button", { name: "Stop" }).click();
      await page.locator("#done-next").getByRole("button", { name: "Start the Model" }).waitFor();
      await page.locator("#tools-btn").click();
      await button("Remove from catalogue").click();
      await button("Remove from catalogue").waitFor({ state: "hidden" });
    } catch (e) {
      console.error((await page.locator("body").innerText()).slice(0, 1300));
      throw e;
    } finally { await browser.close(); }
    return;
  }
  if (process.argv[3] === "chat") {
    try { await chatFlow(browser); } finally { await browser.close(); }
    for (const r of results) console.log(JSON.stringify(r));
    process.exit(results.length && results.every((r) => r.ok) ? 0 : 1);
  }
  try {
    for (const [width, height, label] of WIDTHS) {
      for (const scheme of ["light", "dark"]) {
        const page = await browser.newPage({ viewport: { width, height }, colorScheme: scheme });
        const errors = [];
        page.on("pageerror", (e) => errors.push(String(e)));
        page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
        for (const hash of Object.keys(VIEWS)) {
          const name = `${label} ${width}px ${scheme}: ${hash || "#home"}`;
          try {
            await openView(page, hash);
            const problems = await inspect(page, label === "phone");
            check(name, [...problems, ...errors.splice(0)].join("; "));
          } catch (e) { check(name, "did not render: " + e.message.split("\n")[0]); }
        }
        await page.close();
      }
    }

    {
      const page = await browser.newPage();
      const name = "Settings: Enter downloads the system JSON";
      try {
        await openView(page, "#settings");
        const button = page.getByRole("button", { name: "Export system JSON", exact: true }).and(page.locator("#export-system"));
        if (!(await button.isVisible())) throw Error("Export system JSON button missing");
        const [file] = await Promise.all([page.waitForEvent("download", { timeout: 10000 }), button.press("Enter")]);
        if (file.suggestedFilename() !== "launchpad-system.json") throw Error("unexpected download filename");
        const system = JSON.parse(await readFile(await file.path(), "utf8"));
        check(name, system.cpu_threads === 8 && system.ram_gb === 16 ? "" : "CPU or RAM differs from the test computer");
      } catch (e) { check(name, e.message.split("\n")[0]); }
      await page.close();
    }

    // The New models page (/barometer): every view at each width and scheme, from a saved snapshot (no refresh is clicked: that asks the Hub).
    for (const [width, height, label] of WIDTHS) {
      for (const scheme of ["light", "dark"]) {
        const page = await browser.newPage({ viewport: { width, height }, colorScheme: scheme });
        const errors = [];
        page.on("pageerror", (e) => errors.push(String(e)));
        page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
        for (const tab of BAROMETER_TABS) {
          const name = `${label} ${width}px ${scheme}: /barometer#${tab}`;
          try {
            await page.goto("about:blank");
            await page.goto(BASE + "barometer#" + tab);
            await page.waitForSelector(`#panel-${tab} .card, #panel-${tab} p`, { state: "visible", timeout: 15000 });
            await page.waitForLoadState("networkidle");
            const problems = await inspect(page, label === "phone");
            const selected = await page.evaluate(() => [...document.querySelectorAll('[role="tab"][aria-selected="true"]')].map((t) => t.id));
            if (selected.join() !== "tab-" + tab) problems.push(`the open tab is ${selected.join() || "none"}, not tab-${tab}`);
            const shown = await page.evaluate((t) => document.querySelector("#panel-" + t).innerText.trim().length, tab);
            if (!shown) problems.push("the tab is empty");
            const bar = await page.evaluate(() => !document.querySelector("#filters").hidden);
            if (bar !== ["runs", "makers", "trending", "europe"].includes(tab)) problems.push(`the filter bar is ${bar ? "shown" : "hidden"} on ${tab}`);
            check(name, [...problems, ...errors.splice(0)].join("; "));
          } catch (e) { check(name, "did not render: " + e.message.split("\n")[0]); }
        }
        await page.close();
      }
    }
    // Arrow keys and Back/Forward on the New models views, in a real browser.
    {
      const page = await browser.newPage({ viewport: { width: 360, height: 740 } });
      let detail = "";
      try {
        await page.goto(BASE + "barometer");
        await page.waitForSelector("#panel-runs .card", { state: "visible", timeout: 15000 });
        await page.focus("#tab-runs");
        await page.keyboard.press("ArrowRight");
        await page.waitForSelector("#tab-makers[aria-selected=true]", { timeout: 5000 });
        if (!(await page.evaluate(() => document.activeElement.id === "tab-makers"))) detail = "focus did not follow the arrow key";
        await page.keyboard.press("End");
        await page.waitForSelector("#tab-changes[aria-selected=true]", { timeout: 5000 });
        await page.goBack();
        await page.waitForSelector("#tab-makers[aria-selected=true]", { timeout: 5000 });
        await page.goBack();
        await page.waitForSelector("#tab-runs[aria-selected=true]", { timeout: 5000 });
        await page.goForward();
        await page.waitForSelector("#tab-makers[aria-selected=true]", { timeout: 5000 });
      } catch (e) { detail = detail || "New models views did not follow keys or Back/Forward: " + e.message.split("\n")[0]; }
      check("New models views: arrow keys, End, Back and Forward in a real browser", detail);
      await page.close();
    }

    // The whole wizard, at the smallest and largest width: choose -> pick -> copy -> download -> done -> get llama.cpp.
    // (This server has no llama.cpp, so the done screen offers to install it rather than a command to copy.)
    for (const [width, height, label] of [WIDTHS[0], WIDTHS[2]]) {
      const name = `${label} ${width}px: choose, copy a command, download, then go to install llama.cpp and back`;
      const context = await browser.newContext({ viewport: { width, height } });
      await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE.slice(0, -1) });
      const page = await context.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(String(e)));
      page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });   // a CSP violation shows up here
      try {
        await openView(page, "");
        if (await page.locator("#choose-model").isVisible()) await page.locator("#choose-model").click();
        await page.getByRole("button", { name: /General chat/ }).click();
        await page.waitForSelector("#v-pick:not([hidden]) .pick");
        let problems = await inspect(page, label === "phone");
        await page.locator("#top details.terminal summary").click();
        const copy = page.locator("#top .copy-btn").first();
        await copy.click();
        await page.waitForFunction(() => /Copied/.test(document.querySelector("#top .copy-btn").innerText));
        const pasted = await page.evaluate(() => navigator.clipboard.readText());
        const shown = await page.locator("#top code").first().innerText();
        if (pasted !== shown) problems.push(`copied ${JSON.stringify(pasted)} but the page shows ${JSON.stringify(shown)}`);
        await page.getByRole("button", { name: /Get this model|Use this model/ }).click();
        await page.waitForSelector("#v-done:not([hidden])", { timeout: 15000 });
        problems = problems.concat(await inspect(page, label === "phone"));
        await page.locator("#done-next").getByRole("button", { name: "Install llama.cpp" }).click();
        await page.waitForSelector("#v-llama:not([hidden]) #llama-body .btn", { timeout: 15000 });
        problems = problems.concat(await inspect(page, label === "phone"));
        await page.locator("#llama-back").click();
        await page.waitForSelector("#v-done:not([hidden])", { timeout: 5000 });
        check(name, [...problems, ...errors].join("; "));
      } catch (e) { check(name, "flow broke: " + e.message.split("\n")[0]); }
      await context.close();
    }

    // The page was opened with no token, then the terminal's link in a second tab: the first tab starts by itself.
    {
      const context = await browser.newContext({ signedOut: true });
      let detail = "";
      try {
        const page = await context.newPage();
        await page.goto(BASE);
        await page.waitForSelector("#lp-signin", { timeout: 10000 });
        const second = await context.newPage();
        await second.goto(BASE + "?code=" + process.env.LP_PAGE_CODE);
        await second.waitForSelector("#v-use:not([hidden])", { timeout: 15000 });
        await page.waitForSelector("#v-use:not([hidden])", { timeout: 15000 });
        if (await page.locator("#lp-signin").count()) detail = "the sign-in notice stayed";
      } catch (e) { detail = "the first tab did not start: " + e.message.split("\n")[0]; }
      check("a tab left at the sign-in notice starts once another tab has signed in", detail);
      await context.close();
    }

    // Real browser history (the harness models it; this proves the browser agrees).
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      let detail = "";
      try {
        await openView(page, "");
        await page.getByRole("link", { name: "My models", exact: true }).click();
        await page.waitForSelector("#v-models:not([hidden])");
        await page.getByRole("link", { name: "Settings", exact: true }).click();
        await page.waitForSelector("#v-tools:not([hidden])");
        await page.goBack();
        await page.waitForSelector("#v-models:not([hidden])", { timeout: 5000 });
        await page.goBack();
        await page.waitForSelector("#v-use:not([hidden])", { timeout: 5000 });
        await page.goForward();
        await page.waitForSelector("#v-models:not([hidden])", { timeout: 5000 });
        await page.goto(BASE + "#radar");                // an old bookmark goes to the page the radar moved to
        await page.waitForURL(/\/barometer$/, { timeout: 5000 });
      } catch (e) { detail = "browser Back did not move between views: " + e.message.split("\n")[0]; }
      check("browser Back and Forward in a real browser", detail);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  for (const r of results) console.log(JSON.stringify(r));
  process.exit(results.every((r) => r.ok) ? 0 : 1);
})().catch((e) => { console.log(JSON.stringify({ name: "browser check", ok: false, detail: String(e && e.stack || e) })); process.exit(1); });
