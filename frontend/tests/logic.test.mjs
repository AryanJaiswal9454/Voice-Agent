import test from "node:test";
import assert from "node:assert/strict";

// minimal browser storage stand-ins
const mem = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
globalThis.sessionStorage = mem(); globalThis.localStorage = mem();

const { DEFAULTS, VOICES, ACCENTS, mergePrefs, loadPrefs, savePrefs, themeVars } = await import("../src/lib/prefs.js");
const { loadMsgs, saveMsgs, clearMsgs, transcriptText } = await import("../src/lib/memory.js");

test("defaults survive garbage input", () => {
  assert.deepEqual(mergePrefs(null), DEFAULTS);
  assert.deepEqual(mergePrefs("x"), DEFAULTS);
  const bad = mergePrefs({ voice: "<script>", pace: "warp", language: "xx", theme: "neon", accent: "pink", textSize: 9, autoStart: "yes", memory: 1, speed: "warp", noiseGate: "yes" });
  assert.deepEqual(bad, DEFAULTS);
});
test("valid saved settings are kept", () => {
  const p = mergePrefs({ voice: "Puck", pace: "slow", language: "bn", theme: "dark", accent: "plum", textSize: 2, autoStart: false, keepAwake: false, memory: false });
  assert.equal(p.voice, "Puck"); assert.equal(p.theme, "dark"); assert.equal(p.textSize, 2); assert.equal(p.memory, false);
});
test("settings persist to storage and reload", () => {
  savePrefs({ ...DEFAULTS, voice: "Kore", theme: "contrast" });
  const p = loadPrefs(); assert.equal(p.voice, "Kore"); assert.equal(p.theme, "contrast");
  localStorage.setItem("sahayak.settings", "{broken"); assert.deepEqual(loadPrefs(), DEFAULTS);
});
test("every voice is female or male and unique", () => {
  assert.equal(new Set(VOICES.map((v) => v.id)).size, VOICES.length);
  assert.ok(VOICES.every((v) => ["f", "m"].includes(v.g) && v.note.en && v.note.hi));
});
test("theme variables give readable text on every accent", () => {
  const lum = (h) => { const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  for (const theme of ["light", "dark", "contrast"]) for (const accent of Object.keys(ACCENTS)) {
    const v = themeVars({ theme, accent });
    assert.ok(ratio(v["--pri"], v["--on-pri"]) >= 4.5, `${theme}/${accent} contrast ${ratio(v["--pri"], v["--on-pri"]).toFixed(2)}`);
  }
});
test("session memory saves, reloads, and clears", () => {
  const msgs = [{ who: "bot", text: "Hello", done: true }, { who: "user", text: "Train to Mumbai", done: true }];
  saveMsgs(msgs); assert.deepEqual(loadMsgs(), msgs);
  clearMsgs(); assert.deepEqual(loadMsgs(), []);
  sessionStorage.setItem("sahayak.session", "{oops"); assert.deepEqual(loadMsgs(), []);
  sessionStorage.setItem("sahayak.session", JSON.stringify([{ who: "evil" }, null, 5, { who: "user", text: "ok" }])); assert.equal(loadMsgs().length, 1);
});
test("memory keeps at most 80 messages", () => {
  saveMsgs(Array.from({ length: 200 }, (_, i) => ({ who: "user", text: String(i) })));
  const l = loadMsgs(); assert.equal(l.length, 80); assert.equal(l[79].text, "199");
});
test("transcript labels speakers and summarises searches", () => {
  const t = transcriptText([{ who: "user", text: "Search trains" }, { who: "bot", kind: "search", query: "trains Varanasi Mumbai", answer: "x".repeat(500), sources: [] }, { who: "bot", text: "Found some." }]);
  assert.match(t, /^Person: Search trains\n/);
  assert.match(t, /Sahayak searched the web for "trains Varanasi Mumbai" and found: x{300}…/);
  assert.match(t, /Sahayak: Found some\.$/);
});
test("long transcripts are trimmed from the start, on a line boundary", () => {
  const msgs = Array.from({ length: 300 }, (_, i) => ({ who: "user", text: `message number ${i}` }));
  const t = transcriptText(msgs, 500);
  assert.ok(t.length <= 500); assert.match(t, /^Person: message number \d+/); assert.match(t, /299$/);
});

import fs from "node:fs";
const { UI } = await import("../src/lib/ui.js");
test("English and Hindi have exactly the same labels", () => {
  assert.deepEqual(Object.keys(UI.en).sort(), Object.keys(UI.hi).sort());
  for (const k of Object.keys(UI.en)) assert.ok(UI.en[k].trim() && UI.hi[k].trim(), "empty label " + k);
});
test("every label used by the screens exists", () => {
  const src = ["App.jsx", "components/Settings.jsx", "components/ScreenPanel.jsx"].map((f) => fs.readFileSync(new URL("../src/" + f, import.meta.url), "utf8")).join("\n");
  const used = new Set([...src.matchAll(/\bU\.([a-z_0-9]+)/g)].map((m) => m[1]));
  for (const t of ["light", "dark", "contrast"]) used.add("theme_" + t);
  for (const a of ["teal", "indigo", "amber", "plum"]) used.add("acc_" + a);
  for (const n of [0, 1, 2]) used.add("text_" + n);
  for (const p of ["slow", "normal"]) used.add("pace_" + p);
  const missing = [...used].filter((k) => !(k in UI.en));
  assert.deepEqual(missing, []);
});

const { VoiceGate } = await import("../src/lib/gate.js");
const run = (gate, levels) => levels.map((r) => gate.update(r));
test("gate: steady background noise is not treated as speech", () => {
  const g = new VoiceGate();
  const out = run(g, Array(300).fill(0.03));                       // 12 s of a fan at a fixed level
  assert.ok(out.slice(50).every((x) => !x.open && !x.loud), "noise should stay gated after the floor is learned");
  assert.equal(out.filter((x) => x.speechStart).length, 0);
});
test("gate: speech over noise opens the gate and signals a start once", () => {
  const g = new VoiceGate(); run(g, Array(100).fill(0.02));
  const out = run(g, Array(25).fill(0.12));                         // 1 s of speech
  assert.equal(out.filter((x) => x.speechStart).length, 1);
  assert.ok(out.slice(4).every((x) => x.open));
});
test("gate: it stays open half a second after speech so word endings and pauses are kept, then closes", () => {
  const g = new VoiceGate(); run(g, Array(50).fill(0.003)); run(g, Array(10).fill(0.1));
  const tail = run(g, Array(30).fill(0.003));
  const openFor = tail.filter((x) => x.open).length * 0.04;
  assert.ok(openFor >= 0.4 && openFor <= 0.6, "open for " + openFor);
  assert.ok(!tail[tail.length - 1].open);
});
test("gate: quiet speakers still get through in a quiet room", () => {
  const g = new VoiceGate(); run(g, Array(50).fill(0.002));
  const out = run(g, Array(10).fill(0.015));                        // soft voice, laptop microphone
  assert.ok(out.slice(3).every((x) => x.open));
});
test("gate: a single click or cough shorter than 0.12 s does not count as speech start", () => {
  const g = new VoiceGate(); run(g, Array(50).fill(0.003));
  const out = run(g, [0.2, 0.2, 0.003, 0.003]);
  assert.equal(out.filter((x) => x.speechStart).length, 0);
});

const { ChangeDetector, WatchPolicy } = await import("../src/lib/watch.js");
const frame = (v, n = 14400) => new Uint8Array(n).fill(v);
test("watch: the first picture is only a baseline", () => {
  assert.equal(new ChangeDetector(12, 28, 1).changed(frame(10)), false);
});
test("watch: a clear change is noticed, noise and tiny flicker are not", () => {
  const d = new ChangeDetector(12, 28, 1); d.changed(frame(100));
  const noisy = frame(100); for (let i = 0; i < 40; i++) noisy[i] = 110;            // small brightness wobble
  assert.equal(d.changed(noisy), false);
  const real = frame(100); for (let i = 0; i < 2000; i++) real[i] = 220;            // a new dialog or page
  assert.equal(d.changed(real), true);
  assert.equal(d.changed(real), false, "an unchanged screen is not a change");
});
test("watch: two colours of the same brightness still count as a change (colour pixels)", () => {
  const rgba = (r, g, b, n = 14400) => { const a = new Uint8ClampedArray(n * 4); for (let i = 0; i < n; i++) a.set([r, g, b, 255], i * 4); return a; };
  const d = new ChangeDetector(); d.changed(rgba(34, 170, 102));              // green page
  assert.equal(d.changed(rgba(221, 51, 51)), true);                           // red page, almost the same grey value
  assert.equal(d.changed(rgba(221, 51, 51)), false);
});
test("watch: sends one update after the screen settles, not while it is still changing", () => {
  const p = new WatchPolicy(); p.onChange(1000);
  assert.equal(p.tick(1500), false); p.onChange(1900);                              // still changing
  assert.equal(p.tick(2500), false);
  assert.equal(p.tick(3200), true);
  assert.equal(p.tick(3300), false, "nothing new to send");
});
test("watch: stays quiet while someone is talking, then sends what it kept", () => {
  const p = new WatchPolicy(); p.onChange(0);
  assert.equal(p.tick(5000, { busy: true }), false);
  assert.equal(p.tick(6000, { busy: true }), false);
  assert.equal(p.tick(6500, { busy: false }), true);
});
test("watch: never chatters (minimum gap, and a per-minute limit)", () => {
  const p = new WatchPolicy(); p.onChange(0); assert.equal(p.tick(2000), true);
  p.onChange(2500); assert.equal(p.tick(4000), false, "too soon after the last update");
  assert.equal(p.tick(9500), true);
  const q = new WatchPolicy({ minGapMs: 1000, maxPerMinute: 3 }); let sent = 0;
  for (let t = 0; t < 20000; t += 1500) { q.onChange(t); if (q.tick(t + 1300)) sent++; }
  assert.equal(sent, 3);
});

test("gate: the end of a real sentence is reported once, a click is not", () => {
  const g = new VoiceGate(); run(g, Array(50).fill(0.003));
  const out = run(g, [...Array(20).fill(0.1), ...Array(30).fill(0.003)]);                // 0.8 s of speech, then quiet
  assert.equal(out.filter((x) => x.speechEnd).length, 1);
  const g2 = new VoiceGate(); run(g2, Array(50).fill(0.003));
  assert.equal(run(g2, [0.2, 0.2, 0.2, 0.2, ...Array(30).fill(0.003)]).filter((x) => x.speechEnd).length, 0);   // 0.16 s click
});

const { speedVerdict } = await import("../src/lib/speed.js");
test("speed test: tells the person where the delay is", () => {
  assert.equal(speedVerdict({ rttMs: 40, firstAudioMs: 1400 }), "ok");
  assert.equal(speedVerdict({ rttMs: 320, firstAudioMs: 1400 }), "net");          // far server: network first
  assert.equal(speedVerdict({ rttMs: 320, firstAudioMs: 5000 }), "net");
  assert.equal(speedVerdict({ rttMs: 60, firstAudioMs: 4200 }), "gemini");
  assert.equal(speedVerdict({ rttMs: null, firstAudioMs: 1000 }), "fail");
  assert.equal(speedVerdict({ rttMs: 50, firstAudioMs: null }), "fail");
});
