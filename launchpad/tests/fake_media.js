// A fake microphone for the Node harnesses (use it next to fake_dom.js). It stands in for the browser parts a page
// needs to listen to the microphone: navigator.mediaDevices.getUserMedia, AudioContext, the audio worklet and the
// script-processor fallback. No real audio and no timers: the test pushes seconds of synthetic sound with
// mic.push(seconds) and the page's frame handlers run at once, so a scenario can drive a virtual clock itself.
//
// Exports:
//   makeMedia(opts)        { navigator, AudioContext, AudioWorkletNode, ctx, mic }. Options: sampleRate (the device
//                          rate, 48000), permission ("granted" | "denied" | "no-device" | "insecure"), source (a
//                          function (tSeconds) => sample in [-1, 1], default sine(440)), honourSampleRate (false: a
//                          context keeps the device rate when another is asked, like Chrome may), workletFails (true:
//                          audioWorklet.addModule rejects). `ctx` holds what to merge into a harness's vm context:
//                          navigator, AudioContext, AudioWorkletNode, isSecureContext.
//   mic.push(seconds)      delivers that much audio at the context's rate to the path the page connected: 128-sample
//                          Float32Array frames to the worklet port's onmessage, or bufferSize frames to onaudioprocess.
//                          Only whole frames are delivered; a rest smaller than one frame waits for the next push.
//                          Returns the number of samples delivered. Throws in words when nothing is connected.
//   mic.stats()            what was recorded: constraints, tracks stopped, contexts closed, modules added, frames
//   sine(hz, amp), silence(), speechLike(seed)   sources
//   pcm16Info(bytes, rate) { samples, seconds, peak, rms } of little-endian int16 bytes (peak and rms in 0..1)
//   downsampleReference(float32, fromRate, toRate)   Int16Array by averaging; a REFERENCE for tests to compare
//                          lengths and levels with. It is not the page's algorithm.
//   selfTest()             the scenarios below; `node fake_media.js` runs them (test_speech_media.py does)
//
// Same scenario runner as fake_dom.js: one JSON line per scenario, exit code 0 only if all pass.
"use strict";
const { expect, runAll, finish } = require("./fake_dom.js");

const WORKLET_FRAME = 128;

function sine(hz, amp = 0.3) { return (t) => amp * Math.sin(2 * Math.PI * hz * t); }
function silence() { return () => 0; }

// Deterministic "speech": 0.25 s segments, about two in three carry a tone (150..510 Hz, a soft start and end),
// the others are pauses. The same seed always gives the same sound.
function speechLike(seed = 0) {
  const hash = (n) => {
    let x = (Math.imul(n + 1, 2654435761) ^ Math.imul(seed + 7, 40503)) >>> 0;
    x = Math.imul(x ^ (x >>> 15), 2246822519) >>> 0;
    return (x ^ (x >>> 13)) >>> 0;
  };
  const SEG = 0.25;
  return (t) => {
    const seg = Math.floor(t / SEG);
    const h = hash(seg);
    if (h % 3 === 0) return 0;
    const local = t - seg * SEG;
    const env = Math.min(1, local / 0.02, (SEG - local) / 0.02);
    return 0.4 * env * Math.sin(2 * Math.PI * (150 + (h % 5) * 90) * t);
  };
}

function pcm16Info(bytes, rate = 16000) {
  const u8 = bytes instanceof ArrayBuffer ? new Uint8Array(bytes) : new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const samples = Math.floor(u8.length / 2);
  const view = new DataView(u8.buffer, u8.byteOffset, samples * 2);
  let peak = 0;
  let sum = 0;
  for (let i = 0; i < samples; i++) {
    const v = view.getInt16(i * 2, true) / 32768;
    peak = Math.max(peak, Math.abs(v));
    sum += v * v;
  }
  return { samples, seconds: samples / rate, peak, rms: samples ? Math.sqrt(sum / samples) : 0 };
}

// Reference only: average the input samples that fall into each output sample, then scale to int16.
function downsampleReference(float32, fromRate, toRate = 16000) {
  const n = Math.floor((float32.length * toRate) / fromRate);
  const out = new Int16Array(n);
  const ratio = fromRate / toRate;
  for (let i = 0; i < n; i++) {
    const a = Math.floor(i * ratio);
    const b = Math.max(a + 1, Math.min(float32.length, Math.floor((i + 1) * ratio)));
    let s = 0;
    for (let j = a; j < b; j++) s += float32[j];
    const v = Math.max(-1, Math.min(1, s / (b - a)));
    out[i] = Math.round(v < 0 ? v * 32768 : v * 32767);
  }
  return out;
}

function domError(name, message) {
  const e = new Error(message);
  e.name = name;
  return e;
}

function makeMedia(opts = {}) {
  const { sampleRate = 48000, permission = "granted", honourSampleRate = false, workletFails = false } = opts;
  const source = opts.source || sine(440);
  const rec = {
    constraints: [], tracks: [], streams: 0, contexts: [], modulesAdded: [], workletNodes: [], processors: [],
    framesDelivered: 0, samplesDelivered: 0, posted: [],
  };
  let at = 0;                 // absolute sample index of the next sample to make
  let carry = [];             // samples made but not yet delivered (less than one frame)

  class FakeTrack {
    constructor() { this.kind = "audio"; this.readyState = "live"; this.stopped = false; this.enabled = true; }
    stop() { this.stopped = true; this.readyState = "ended"; }
  }
  class FakeStream {
    constructor() { this.tracks = [new FakeTrack()]; rec.tracks.push(...this.tracks); rec.streams++; }
    getTracks() { return this.tracks.slice(); }
    getAudioTracks() { return this.tracks.slice(); }
  }

  const mediaDevices = {
    getUserMedia(constraints) {
      rec.constraints.push(constraints);
      if (permission === "denied") return Promise.reject(domError("NotAllowedError", "Permission denied"));
      if (permission === "no-device") return Promise.reject(domError("NotFoundError", "Requested device not found"));
      return Promise.resolve(new FakeStream());
    },
  };
  const navigator = { mediaDevices: permission === "insecure" ? undefined : mediaDevices, userAgent: "fake-media" };

  class SourceNode {
    constructor(ctx, stream) { this.context = ctx; this.stream = stream; this.targets = []; }
    connect(node) { this.targets.push(node); node.fedBy = this; return node; }
    disconnect() { for (const n of this.targets) n.fedBy = null; this.targets = []; }
  }

  class AudioContext {
    constructor(options = {}) {
      this.sampleRate = honourSampleRate && options && options.sampleRate ? options.sampleRate : sampleRate;
      this.requestedSampleRate = options && options.sampleRate;
      this.state = "running";
      this.destination = { name: "destination", connect() {}, disconnect() {} };
      this.audioWorklet = {
        addModule: (url) => {
          rec.modulesAdded.push(String(url));
          return workletFails ? Promise.reject(domError("AbortError", "Unable to load a worklet's module")) : Promise.resolve();
        },
      };
      rec.contexts.push(this);
      this.closedCount = 0;
    }
    resume() { if (this.state !== "closed") this.state = "running"; return Promise.resolve(); }
    suspend() { if (this.state !== "closed") this.state = "suspended"; return Promise.resolve(); }
    close() { this.state = "closed"; this.closedCount++; return Promise.resolve(); }
    createMediaStreamSource(stream) { return new SourceNode(this, stream); }
    createScriptProcessor(size, inCh, outCh) {
      const node = {
        context: this, bufferSize: size, inputChannels: inCh, outputChannels: outCh, fedBy: null,
        onaudioprocess: null, connect() {}, disconnect() { node.disconnected = true; },
      };
      rec.processors.push(node);
      return node;
    }
  }

  class AudioWorkletNode {
    constructor(ctx, name, options) {
      this.context = ctx;
      this.name = name;
      this.options = options;
      this.fedBy = null;
      this.port = { onmessage: null, postMessage: (m) => { rec.posted.push(m); } };
      rec.workletNodes.push(this);
    }
    connect() {}
    disconnect() { this.disconnected = true; }
  }

  const lastLive = (list) => { for (let i = list.length - 1; i >= 0; i--) if (!list[i].disconnected) return list[i]; return null; };

  const mic = {
    push(seconds) {
      const ctx = rec.contexts[rec.contexts.length - 1];
      if (!ctx) throw new Error("mic.push: the page has not made an AudioContext yet, so nothing can hear the microphone");
      const node = lastLive(rec.workletNodes);
      const proc = lastLive(rec.processors);
      const target = node && node.fedBy ? node : proc && proc.fedBy ? proc : null;
      if (!target) {
        throw new Error("mic.push: nothing is connected to the microphone: the page must connect createMediaStreamSource(stream) to an AudioWorkletNode or a script processor first");
      }
      const rate = ctx.sampleRate;
      const frame = target === node ? WORKLET_FRAME : target.bufferSize;
      const count = Math.round(seconds * rate);
      for (let i = 0; i < count; i++) carry.push(source((at + i) / rate));
      at += count;
      let delivered = 0;
      while (carry.length >= frame) {
        const data = Float32Array.from(carry.splice(0, frame));
        if (target === node) {
          if (typeof node.port.onmessage === "function") node.port.onmessage({ data });
        } else if (typeof proc.onaudioprocess === "function") {
          proc.onaudioprocess({ inputBuffer: { getChannelData: () => data, sampleRate: rate, length: frame, numberOfChannels: 1 } });
        }
        delivered += frame;
        rec.framesDelivered++;
      }
      rec.samplesDelivered += delivered;
      return delivered;
    },
    stats() {
      return {
        constraints: rec.constraints.slice(),
        tracksStopped: rec.tracks.filter((t) => t.stopped).length,
        tracks: rec.tracks.length,
        contextsClosed: rec.contexts.filter((c) => c.state === "closed").length,
        contexts: rec.contexts.length,
        modulesAdded: rec.modulesAdded.slice(),
        framesDelivered: rec.framesDelivered,
        samplesDelivered: rec.samplesDelivered,
        workletMessagesPosted: rec.posted.slice(),
      };
    },
  };

  return {
    navigator, AudioContext, AudioWorkletNode, mic,
    ctx: { navigator, AudioContext, AudioWorkletNode, isSecureContext: permission !== "insecure" },
  };
}

// Wire a page's usual path by hand: stream -> source -> node. Used by the scenarios below.
async function listen(m, kind, rate) {
  const stream = await m.navigator.mediaDevices.getUserMedia({ audio: true });
  const ac = new m.AudioContext(rate ? { sampleRate: rate } : undefined);
  const src = ac.createMediaStreamSource(stream);
  const got = [];
  if (kind === "worklet") {
    await ac.audioWorklet.addModule("blob:fake");
    const node = new m.AudioWorkletNode(ac, "capture");
    node.port.onmessage = (e) => got.push(e.data);
    src.connect(node);
  } else {
    const node = ac.createScriptProcessor(4096, 1, 1);
    node.onaudioprocess = (e) => got.push(e.inputBuffer.getChannelData(0));
    src.connect(node);
    node.connect(ac.destination);
  }
  return { stream, ac, got };
}

const rejection = async (p) => { try { await p; } catch (e) { return e; } return null; };
const total = (frames) => frames.reduce((n, f) => n + f.length, 0);

const scenarios = {
  "granted: a stream with one live track, and the constraints are recorded": async () => {
    const m = makeMedia();
    const stream = await m.navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false } });
    expect(stream.getTracks().length === 1 && stream.getAudioTracks()[0].readyState === "live", "one live audio track");
    expect(m.mic.stats().constraints[0].audio.echoCancellation === false, "constraints recorded");
    expect(m.ctx.isSecureContext === true && m.ctx.navigator === m.navigator, "ctx carries navigator and a secure context");
  },
  "denied: NotAllowedError": async () => {
    const m = makeMedia({ permission: "denied" });
    const e = await rejection(m.navigator.mediaDevices.getUserMedia({ audio: true }));
    expect(e && e.name === "NotAllowedError", "name is " + (e && e.name));
    expect(m.mic.stats().constraints.length === 1, "the request is still recorded");
  },
  "no device: NotFoundError": async () => {
    const m = makeMedia({ permission: "no-device" });
    const e = await rejection(m.navigator.mediaDevices.getUserMedia({ audio: true }));
    expect(e && e.name === "NotFoundError", "name is " + (e && e.name));
  },
  "insecure: mediaDevices is undefined and isSecureContext is false": async () => {
    const m = makeMedia({ permission: "insecure" });
    expect(m.navigator.mediaDevices === undefined, "mediaDevices should be undefined");
    expect(m.ctx.isSecureContext === false, "isSecureContext should be false");
  },
  "a context keeps the device rate when 16000 is asked": async () => {
    const m = makeMedia({ sampleRate: 48000 });
    const ac = new m.AudioContext({ sampleRate: 16000 });
    expect(ac.sampleRate === 48000, "rate is " + ac.sampleRate);
    expect(ac.state === "running", "state is " + ac.state);
  },
  "a context honours 16000 when told to": async () => {
    const m = makeMedia({ sampleRate: 48000, honourSampleRate: true });
    expect(new m.AudioContext({ sampleRate: 16000 }).sampleRate === 16000, "should be 16000");
    expect(new m.AudioContext().sampleRate === 48000, "no request keeps the device rate");
  },
  "worklet path: 128-sample Float32Array frames adding up to rate * seconds": async () => {
    const m = makeMedia({ sampleRate: 48000 });
    const { got } = await listen(m, "worklet");
    const n = m.mic.push(1);
    expect(n === 48000 && total(got) === 48000, "samples " + total(got));
    expect(got.every((f) => f instanceof Float32Array && f.length === 128), "every frame is a 128-sample Float32Array");
    expect(m.mic.stats().framesDelivered === got.length, "frames counted");
    expect(m.mic.stats().modulesAdded[0] === "blob:fake", "module url recorded");
  },
  "worklet path at 44100: only whole frames, the rest waits for the next push": async () => {
    const m = makeMedia({ sampleRate: 44100 });
    const { got } = await listen(m, "worklet");
    const a = m.mic.push(1);
    expect(a === 344 * 128, "first push delivered " + a);
    const b = m.mic.push(1);
    expect(a + b === Math.floor(88200 / 128) * 128, "after two pushes " + (a + b));
  },
  "script-processor path: bufferSize frames with sampleRate and length": async () => {
    const m = makeMedia({ sampleRate: 48000 });
    const { got } = await listen(m, "processor");
    let seen = null;
    m.mic.push(0.5);
    expect(got.length === Math.floor(24000 / 4096), "frames " + got.length);
    expect(got.every((f) => f.length === 4096), "all frames 4096 long");
    const proc = m.mic.stats();
    expect(proc.samplesDelivered === got.length * 4096, "samples counted");
    seen = got[0];
    expect(seen instanceof Float32Array, "Float32Array");
  },
  "script-processor event carries inputBuffer.sampleRate and length": async () => {
    const m = makeMedia({ sampleRate: 44100 });
    const stream = await m.navigator.mediaDevices.getUserMedia({ audio: true });
    const ac = new m.AudioContext();
    const node = ac.createScriptProcessor(2048, 1, 1);
    let ev = null;
    node.onaudioprocess = (e) => { ev = ev || e; };
    ac.createMediaStreamSource(stream).connect(node);
    m.mic.push(0.2);
    expect(ev && ev.inputBuffer.sampleRate === 44100 && ev.inputBuffer.length === 2048, "event fields");
  },
  "push before anything is connected throws in words": async () => {
    const m = makeMedia();
    let msg = "";
    try { m.mic.push(1); } catch (e) { msg = e.message; }
    expect(/AudioContext/.test(msg), "no context: " + msg);
    const ac = new m.AudioContext();
    msg = "";
    try { m.mic.push(1); } catch (e) { msg = e.message; }
    expect(/nothing is connected/.test(msg), "no node: " + msg);
    const node = new m.AudioWorkletNode(ac, "capture");
    msg = "";
    try { m.mic.push(1); } catch (e) { msg = e.message; }
    expect(/nothing is connected/.test(msg) && node, "unfed node: " + msg);
  },
  "addModule failure rejects (workletFails)": async () => {
    const m = makeMedia({ workletFails: true });
    const ac = new m.AudioContext();
    const e = await rejection(ac.audioWorklet.addModule("blob:x"));
    expect(e && e.name === "AbortError", "rejects with " + (e && e.name));
    expect(m.mic.stats().modulesAdded.length === 1, "the attempt is recorded");
  },
  "track stop and context close are recorded": async () => {
    const m = makeMedia();
    const { stream, ac } = await listen(m, "worklet");
    expect(m.mic.stats().tracksStopped === 0 && m.mic.stats().contextsClosed === 0, "nothing stopped yet");
    stream.getTracks().forEach((t) => t.stop());
    await ac.close();
    const s = m.mic.stats();
    expect(s.tracksStopped === 1 && stream.getTracks()[0].readyState === "ended", "track stopped and ended");
    expect(s.contextsClosed === 1 && ac.state === "closed", "context closed");
  },
  "silence source gives all zeros": async () => {
    const m = makeMedia({ source: silence() });
    const { got } = await listen(m, "worklet");
    m.mic.push(0.25);
    expect(got.length > 0 && got.every((f) => f.every((v) => v === 0)), "not all zeros");
  },
  "sine peak is about its amplitude": async () => {
    const m = makeMedia({ source: sine(440, 0.5) });
    const { got } = await listen(m, "worklet");
    m.mic.push(0.5);
    let peak = 0;
    for (const f of got) for (const v of f) peak = Math.max(peak, Math.abs(v));
    expect(Math.abs(peak - 0.5) < 0.01, "peak " + peak);
  },
  "speechLike is deterministic, has pauses and bursts, and differs by seed": async () => {
    const a = speechLike(1);
    const b = speechLike(1);
    const c = speechLike(2);
    let same = true;
    let diff = false;
    let zeros = 0;
    let loud = 0;
    for (let i = 0; i < 16000 * 4; i++) {
      const t = i / 16000;
      if (a(t) !== b(t)) same = false;
      if (a(t) !== c(t)) diff = true;
      if (a(t) === 0) zeros++;
      if (Math.abs(a(t)) > 0.2) loud++;
    }
    expect(same && diff, "determinism or seed difference");
    expect(zeros > 8000 && loud > 3000, "pauses " + zeros + ", loud " + loud);
  },
  "pcm16Info on a hand-built 0.5 s buffer": async () => {
    const buf = new Uint8Array(16000);
    const dv = new DataView(buf.buffer);
    for (let i = 0; i < 8000; i++) dv.setInt16(i * 2, i % 2 ? -16384 : 16384, true);
    for (const input of [buf, buf.buffer, Buffer.from(buf)]) {
      const info = pcm16Info(input, 16000);
      expect(info.samples === 8000 && info.seconds === 0.5, "samples " + info.samples + " seconds " + info.seconds);
      expect(Math.abs(info.peak - 0.5) < 1e-6 && Math.abs(info.rms - 0.5) < 1e-6, "peak " + info.peak + " rms " + info.rms);
    }
    expect(pcm16Info(new Uint8Array(0)).samples === 0, "empty");
  },
  "downsampleReference 48000 to 16000 is a third long and keeps the level": async () => {
    const src = Float32Array.from({ length: 48000 }, (_, i) => 0.4 * Math.sin(2 * Math.PI * 200 * i / 48000));
    const out = downsampleReference(src, 48000, 16000);
    expect(Math.abs(out.length - 16000) <= 1, "length " + out.length);
    expect(out instanceof Int16Array, "Int16Array");
    const peak = Math.max(...Array.from(out, Math.abs)) / 32768;
    expect(peak > 0.35 && peak < 0.41, "peak " + peak);
  },
};

async function selfTest() {
  await runAll(scenarios);
}

module.exports = { makeMedia, sine, silence, speechLike, pcm16Info, downsampleReference, selfTest, scenarios };

if (require.main === module) {
  selfTest().then(finish);
}
