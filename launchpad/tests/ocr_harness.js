// Runs the real <script> of ui/ocr/index.html against the fake DOM and a fake OCR engine (GET /health,
// POST /v1/ocr), printing one JSON line per scenario: {"name", "ok", "detail"}.
// Driven by tests/test_engine_ocria.py (TestOcrPage). Usage: node tests/ocr_harness.js ui/ocr/index.html
"use strict";
const fs = require("fs");
const path = require("path");
const fake = require(path.join(__dirname, "fake_dom.js"));

const HEALTHY = { status: "ok", engine: "ocria", model: "ocria-nano", model_installed: true };
const ONE_PAGE = { text: "# Invoice\n\nTotal: 42", pages: [{ page: 1, markdown: "# Invoice\n\nTotal: 42", text: "INVOICE 7\nTotal: 42" }] };

function answer(status, body) {
  return { ok: status < 400, status, json: async () => { if (typeof body === "string") throw new SyntaxError("not json"); return body; } };
}

// health: a body, or an Error for an engine that does not answer. ocr: (opts) -> answer, or "hang" (until Stop).
function load(htmlPath, { health = HEALTHY, ocr = () => answer(200, ONE_PAGE) } = {}) {
  const html = fs.readFileSync(htmlPath, "utf8");
  const doc = fake.makeDocument(html);
  const sent = [], copied = [], saved = [];
  const fetch = async (url, opts = {}) => {
    if (url === "/health") {
      if (health instanceof Error) throw new TypeError("Failed to fetch");
      return answer(200, health);
    }
    if (url === "/v1/ocr") {
      sent.push(opts);
      const out = ocr(opts);
      if (out !== "hang") return out;
      return new Promise((resolve, reject) => {
        opts.signal.addEventListener("abort", () => { const e = new Error("aborted"); e.name = "AbortError"; reject(e); });
      });
    }
    throw new Error("unexpected fetch " + url);
  };
  const URLfake = { createObjectURL: (blob) => { saved.push(blob); return "blob:x"; }, revokeObjectURL() {} };
  const ctx = {
    document: doc,
    window: { addEventListener() {}, URL: URLfake },
    URL: URLfake,
    Blob: class { constructor(parts, opts) { this.parts = parts; this.type = opts && opts.type; } },
    navigator: { clipboard: { writeText: async (t) => { copied.push(t); } } },
    localStorage: { getItem() { return null; }, setItem() {} },
    AbortController: global.AbortController,
    performance: { now: (() => { let t = 0; return () => (t += 1500); })() },
    setTimeout: fake.fakeTimers().setTimeout,
    fetch,
    console,
  };
  fake.runScript(html, ctx, htmlPath);
  const el = (id) => doc.getElementById(id);
  const choose = (file) => el("file").handlers.change[0].call({ files: [file], value: file.name });
  const drop = (files) => el("drop").handlers.drop[0]({
    dataTransfer: { types: ["Files"], files }, preventDefault() {}, stopPropagation() {} });
  const view = (name) => doc.querySelectorAll("#views button").find((b) => b.getAttribute("data-view") === name).click();
  return { el, sent, copied, saved, choose, drop, view, doc };
}

const png = (name = "scan.png", size = 2048, type = "image/png") => ({ name, size, type });

(async () => {
  const page = process.argv[2];

  await fake.check("a healthy engine: its model is named and the file button works", async () => {
    const p = load(page);
    await fake.settle();
    if (p.el("engine").textContent !== "OCRia-nano") return "badge: " + p.el("engine").textContent;
    if (p.el("choose").disabled) return "the Choose file button is disabled";
    if (!p.el("notice").hidden) return "a notice is shown: " + p.el("notice-text").textContent;
  });

  await fake.check("no model installed: says how to get it and sends nothing", async () => {
    const p = load(page, { health: { status: "ok", model: "ocria-nano", model_installed: false } });
    await fake.settle();
    if (p.el("notice").hidden || !p.el("notice-text").textContent.includes("--pull")) return "notice: " + p.el("notice-text").textContent;
    if (!p.el("choose").disabled) return "Choose file stays enabled";
    if (p.el("engine").textContent !== "model not installed") return "badge: " + p.el("engine").textContent;
    p.drop([png()]);
    await fake.settle();
    if (p.sent.length) return "a file was sent to an engine with no model";
    if (!p.el("file-status").textContent.includes("not ready")) return "status: " + p.el("file-status").textContent;
  });

  await fake.check("an engine that does not answer: said in words", async () => {
    const p = load(page, { health: new Error("down") });
    await fake.settle();
    if (p.el("engine").textContent !== "engine not reachable") return "badge: " + p.el("engine").textContent;
    if (p.el("notice").hidden || !p.el("notice-text").textContent.includes("not answering")) return "notice: " + p.el("notice-text").textContent;
    if (!p.el("choose").disabled) return "Choose file stays enabled";
  });

  await fake.check("a picture is posted as it is and its Markdown is shown", async () => {
    const p = load(page);
    await fake.settle();
    const file = png();
    p.choose(file);
    await fake.settle();
    if (p.sent.length !== 1) return "requests: " + p.sent.length;
    if (p.sent[0].method !== "POST" || p.sent[0].body !== file) return "the file itself must be the body";
    if (p.el("result").hidden) return "result hidden";
    if (p.el("output").textContent !== "# Invoice\n\nTotal: 42") return "output: " + JSON.stringify(p.el("output").textContent);
    if (!/^1 page · \d+\.\d s$/.test(p.el("stats").textContent)) return "stats: " + p.el("stats").textContent;
    if (p.el("file-status").textContent !== "Read scan.png.") return "status: " + p.el("file-status").textContent;
    if (p.el("choose-text").textContent !== "Choose file") return "button: " + p.el("choose-text").textContent;
  });

  await fake.check("Plain text shows what the model read, which the Markdown can leave out (B-86)", async () => {
    const p = load(page);
    await fake.settle();
    p.choose(png());
    await fake.settle();
    if (!p.el("view-note").textContent.includes("Plain text")) return "markdown note: " + p.el("view-note").textContent;
    p.view("text");
    if (p.el("output").textContent !== "INVOICE 7\nTotal: 42") return "text view: " + JSON.stringify(p.el("output").textContent);
    if (p.el("save-text").textContent !== "Save .txt") return "save label: " + p.el("save-text").textContent;
    p.view("markdown");
    if (p.el("save-text").textContent !== "Save .md") return "save label back: " + p.el("save-text").textContent;
  });

  await fake.check("a PDF of several pages: each page is marked in both views", async () => {
    const pages = [{ page: 1, markdown: "One", text: "one" }, { page: 2, markdown: "Two", text: "two" }];
    const p = load(page, { ocr: () => answer(200, { text: "One\n\nTwo", pages }) });
    await fake.settle();
    p.choose(png("report.pdf", 90000, "application/pdf"));
    await fake.settle();
    const md = p.el("output").textContent;
    if (md !== "<!-- Page 1 -->\nOne\n\n<!-- Page 2 -->\nTwo") return "markdown: " + JSON.stringify(md);
    p.view("text");
    const tx = p.el("output").textContent;
    if (tx !== "--- Page 1 ---\none\n\n--- Page 2 ---\ntwo") return "text: " + JSON.stringify(tx);
    if (!p.el("stats").textContent.startsWith("2 pages")) return "stats: " + p.el("stats").textContent;
  });

  await fake.check("files the engine would refuse are not sent, and the reason is said", async () => {
    const p = load(page);
    await fake.settle();
    const cases = [
      [png("big.pdf", 33 * 1024 * 1024, "application/pdf"), "limit is 32 MB"],
      [png("notes.docx", 1000, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"), "PDF, PNG, JPEG or TIFF"],
      [png("empty.png", 0), "empty"],
    ];
    for (const [file, words] of cases) {
      p.choose(file);
      await fake.settle();
      const s = p.el("file-status");
      if (!s.textContent.includes(words) || !s.className.includes("error")) return file.name + ": " + s.textContent;
    }
    if (p.sent.length) return "requests were sent: " + p.sent.length;
  });

  await fake.check("a picture named without an extension is accepted by its type", async () => {
    const p = load(page);
    await fake.settle();
    p.choose(png("camera-upload", 5000, "image/jpeg"));
    await fake.settle();
    if (p.sent.length !== 1) return "requests: " + p.sent.length;
  });

  await fake.check("the engine's own refusal is shown in its words, without Copy or Save", async () => {
    const p = load(page, { ocr: () => answer(415, { error: "Send a PDF, PNG, JPEG or TIFF file." }) });
    await fake.settle();
    p.choose(png("fake.png"));
    await fake.settle();
    const out = p.el("output");
    if (!out.textContent.includes("Could not read fake.png: Send a PDF, PNG, JPEG or TIFF file.")) return "output: " + out.textContent;
    if (!out.className.includes("error")) return "class: " + out.className;
    if (!p.el("copy").hidden || !p.el("save").hidden || !p.el("views").hidden) return "Copy, Save or the views are still shown";
  });

  await fake.check("an answer that is not JSON gives its HTTP status", async () => {
    const p = load(page, { ocr: () => answer(502, "<html>") });
    await fake.settle();
    p.choose(png());
    await fake.settle();
    if (!p.el("output").textContent.includes("HTTP 502")) return "output: " + p.el("output").textContent;
  });

  await fake.check("the engine stopping mid-read is said in words", async () => {
    const p = load(page, { ocr: () => { throw new TypeError("Failed to fetch"); } });
    await fake.settle();
    p.choose(png());
    await fake.settle();
    if (!p.el("output").textContent.includes("not answering")) return "output: " + p.el("output").textContent;
    if (p.el("choose-text").textContent !== "Choose file") return "button stuck on: " + p.el("choose-text").textContent;
  });

  await fake.check("Stop gives the button back and says the engine still finishes", async () => {
    const p = load(page, { ocr: () => "hang" });
    await fake.settle();
    p.choose(png());
    await fake.settle();
    if (p.el("choose-text").textContent !== "Stop") return "while reading: " + p.el("choose-text").textContent;
    if (!p.el("file-status").textContent.startsWith("Reading scan.png")) return "status: " + p.el("file-status").textContent;
    p.choose(png("second.png"));
    await fake.settle();
    if (p.sent.length !== 1) return "a second file was sent while the first was read";
    p.el("choose").click();
    await fake.settle();
    if (p.el("choose-text").textContent !== "Choose file") return "after Stop: " + p.el("choose-text").textContent;
    if (!p.el("output").textContent.includes("Stopped waiting")) return "output: " + p.el("output").textContent;
  });

  await fake.check("Copy and Save take the view on screen", async () => {
    const p = load(page);
    await fake.settle();
    p.choose(png("invoice.png"));
    await fake.settle();
    p.view("text");
    p.el("copy").click();
    await fake.settle();
    if (p.copied[0] !== "INVOICE 7\nTotal: 42") return "copied: " + JSON.stringify(p.copied);
    p.el("save").click();
    const link = p.doc.created.includes("A");
    if (!p.saved.length || p.saved[0].parts[0] !== "INVOICE 7\nTotal: 42" || !p.saved[0].type.startsWith("text/plain")) return "saved: " + JSON.stringify(p.saved);
    if (!link) return "no download link was made";
  });

  await fake.check("a file with no text says so", async () => {
    const p = load(page, { ocr: () => answer(200, { text: "", pages: [{ page: 1, markdown: "", text: "" }] }) });
    await fake.settle();
    p.choose(png());
    await fake.settle();
    if (!p.el("output").textContent.includes("No text was found")) return "output: " + p.el("output").textContent;
  });

  await fake.check("dropping two files reads the first and says so", async () => {
    const p = load(page);
    await fake.settle();
    p.drop([png("a.png"), png("b.png")]);
    const status = p.el("file-status").textContent;   // while the first is read
    await fake.settle();
    if (p.sent.length !== 1) return "requests: " + p.sent.length;
    if (!status.includes("Only the first of 2 files")) return "status while reading: " + status;
  });

  fake.finish();
})();
