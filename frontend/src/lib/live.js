import { useMemo, useRef, useState } from "react";
import { clearMsgs, loadMsgs, saveMsgs, transcriptText } from "./memory.js";
import { LANG_EN } from "./prefs.js";
import { VoiceGate } from "./gate.js";

// Real-time voice over one WebSocket: mic audio goes up continuously, the model's voice comes back as it is generated,
// and the person can interrupt at any moment (the server tells us, and we stop playback at once).
const wsUrl = () => `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/live`;   // same origin: dev proxy, nginx, https tunnels

// The first thing Sahayak says: her name and what the person wants. No lists of example tasks.
export function greetText(code) {
  const lang = LANG_EN[code];
  return lang
    ? `(The person has just opened the app. Welcome them in ${lang}: one short sentence in which you say your name, Sahayak, and one short question asking what they would like you to do. Do not suggest or list any tasks. Then stop and listen.)`
    : "(The person has just opened the app. Give a one-sentence welcome in Hindi and then in English that includes your name, Sahayak, and asks what they would like you to do. Do not suggest or list any tasks. After that, always answer in the language they speak. Then stop and listen.)";
}
const RESUME_SHORT = "(The connection was refreshed. Continue naturally without greeting again; say only one very short sentence, such as that you are back.)";
const resumeWithMemory = (t) => `(The connection was refreshed. This is the conversation so far, for your memory only; do not read it out:\n${t}\n) Say one short sentence that you are back, remind them what you were helping with, and ask if they want to continue.`;
export const AUTO_NOTE = "(The screen changed. This is the newest picture; ignore earlier ones. Tell the person, in one short sentence, what the screen shows now and the single next step to take, such as 'now type your message', 'now press Send', or 'now wait for the answer'. If they just did what you last asked, start with two or three words of praise. If it shows a mistake, say so gently and tell them what to do. Do not repeat advice you already gave for this same screen.)";
export const SHARE_NOTE = "(The person just shared their screen. Look at it. In one short sentence say what it is, then give the single most likely next step, such as 'now type your message in the box'. Then wait.)";
const WATCHDOG_MS = 10000;
const SILENCE = btoa("\0".repeat(1280));   // 40 ms of silence, sent now and then while the mic is muted so Gemini does not time the session out   // how long to wait for the first answer before warning the person

function pcmB64(chunks, rate) {   // Float32 mic chunks -> 16 kHz 16-bit PCM -> base64
  const n = chunks.reduce((a, c) => a + c.length, 0), all = new Float32Array(n);
  let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
  const ratio = rate / 16000, m = Math.floor(n / ratio), out = new Uint8Array(m * 2), dv = new DataView(out.buffer);
  for (let i = 0; i < m; i++) {
    const idx = Math.floor(i * ratio); let s = 0, c = 0;
    for (let k = 0; k < ratio && idx + k < n; k++) { s += all[idx + k]; c++; }
    dv.setInt16(i * 2, Math.max(-1, Math.min(1, s / c)) * 0x7fff, true);
  }
  let bin = ""; for (let i = 0; i < out.length; i++) bin += String.fromCharCode(out[i]);
  return btoa(bin);
}
function pcmToF32(b64) {          // base64 16-bit PCM (24 kHz) -> Float32 for playback
  const bin = atob(b64), n = bin.length >> 1, f = new Float32Array(n);
  for (let i = 0; i < n; i++) { let v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8); if (v & 0x8000) v -= 0x10000; f[i] = v / 32768; }
  return f;
}

// getParams() returns the current settings: { voice, pace, language, memory }
export function useLive(getParams, getFrame) {   // getFrame() returns a base64 JPEG of the shared screen or camera, or null
  const gp = useRef(getParams); gp.current = getParams;
  const gf = useRef(getFrame); gf.current = getFrame;
  const R = useRef(null);
  if (!R.current) R.current = { muted: false, next: 0, sources: new Set(), drop: false, tries: 0, handle: null, gotContent: false, replying: false, lastInputAt: 0, lastVoiceAt: 0, lastFrameAt: 0, replyStart: 0, userSpeaking: false, sentSec: 0, auto: 0, captions: false, events: 0, notice: "", msgs: getParams().memory ? loadMsgs() : [] };
  const [status, setStatus] = useState("idle");    // idle | connecting | live
  const [talk, setTalk] = useState("listening");   // listening | speaking
  const [level, setLevel] = useState(0);
  const [msgs, setMsgs] = useState(R.current.msgs); // chat: {who, text, done} or a search card {who:"bot", kind:"search", query, answer, sources}
  const [error, setError] = useState("");
  const [warning, setWarning] = useState("");      // "no_reply" when Gemini stays silent
  const [diag, setDiag] = useState({ model: "", setup: "", replyMs: null, stopMs: null, vad: "", auto: 0, captions: null, events: 0, notice: "" });
  const [muted, setMuted] = useState(false);
  const [interim, setInterim] = useState("");           // what the person is saying right now, shown while they speak
  const [thinkingAt, setThinkingAt] = useState(0);       // when the person stopped speaking, until the first sound of the answer

  const api = useMemo(() => {
    const r = R.current;
    const send = (o) => { if (r.ws && r.ws.readyState === 1) r.ws.send(JSON.stringify(o)); };
    const patchDiag = (p) => setDiag((d) => ({ ...d, ...p }));
    const update = (fn) => { r.msgs = fn(r.msgs); setMsgs(r.msgs); if (gp.current().memory) saveMsgs(r.msgs); };
    const add = (who, text) => update((l) => {
      const last = l[l.length - 1];
      return last && last.who === who && !last.done && !last.kind ? [...l.slice(0, -1), { ...last, text: last.text + text }] : [...l, { who, text, done: false }];
    });
    const insertUser = (t) => update((l) => {   // words from the live captions; they go in before an answer that has already started
      const last = l[l.length - 1];
      if (last && last.who === "user" && !last.done && !last.kind) return [...l.slice(0, -1), { ...last, text: `${last.text} ${t}` }];
      if (last && last.who === "bot" && !last.done && !last.kind) return [...l.slice(0, -1), { who: "user", text: t, done: false }, last];
      return [...l, { who: "user", text: t, done: false }];
    });
    const doneLast = () => update((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, done: true } : x)));
    const flush = () => {   // stop talking immediately
      r.sources.forEach((s) => { try { s.stop(); } catch {} }); r.sources.clear(); r.next = 0; setTalk("listening");
    };
    const enqueue = (b64) => {
      if (!r.play) return;
      const f = pcmToF32(b64), ab = r.play.createBuffer(1, f.length, 24000);
      ab.copyToChannel(f, 0);
      const s = r.play.createBufferSource(); s.buffer = ab; s.connect(r.play.destination);
      const t = Math.max(r.play.currentTime + 0.03, r.next); s.start(t); r.next = t + ab.duration;
      r.sources.add(s); setTalk("speaking");
      s.onended = () => { r.sources.delete(s); if (!r.sources.size) setTalk("listening"); };
    };
    const cleanup = () => {
      clearTimeout(r.watch); clearInterval(r.keep); flush(); try { r.node?.disconnect(); } catch {}
      r.stream?.getTracks().forEach((t) => t.stop());
      r.cap?.close().catch(() => {}); r.play?.close().catch(() => {});
      r.ws = r.node = r.stream = r.cap = r.play = null; setLevel(0); setInterim(""); setThinkingAt(0); r.thinkingAt = 0;
    };
    const armWatchdog = () => {   // if nothing comes back, say so instead of waiting in silence
      clearTimeout(r.watch);
      r.watch = setTimeout(() => { if (!r.gotContent && r.ws) setWarning("no_reply"); }, WATCHDOG_MS);
    };
    async function startCapture() {
      const cap = r.cap, stream = r.stream;   // keep our own references: the connection may close while the microphone starts
      if (!cap) return;
      const code = `class P extends AudioWorkletProcessor{process(i){const c=i[0][0];if(c)this.port.postMessage(c.slice(0));return true}}registerProcessor("pcm-cap",P)`;
      try { await cap.audioWorklet.addModule(URL.createObjectURL(new Blob([code], { type: "application/javascript" }))); } catch { return; }
      if (r.cap !== cap) return;   // the connection ended in the meantime
      const src = cap.createMediaStreamSource(stream), node = new AudioWorkletNode(cap, "pcm-cap"), quiet = cap.createGain();
      quiet.gain.value = 0; src.connect(node); node.connect(quiet); quiet.connect(cap.destination);
      let buf = [], n = 0, lastLvl = 0; const need = cap.sampleRate * 0.04;   // 40 ms chunks keep the delay small
      const gate = new VoiceGate(), pre = [];
      const sendPcm = (data) => { r.sentSec += 0.04; send({ realtimeInput: { audio: { data, mimeType: "audio/pcm;rate=16000" } } }); };
      node.port.onmessage = (e) => {
        const f = e.data, now = performance.now();
        if (now - lastLvl > 80) { let s = 0; for (let i = 0; i < f.length; i++) s += f[i] * f[i]; setLevel(r.muted ? 0 : Math.min(1, Math.sqrt(s / f.length) * 12)); lastLvl = now; }
        if (r.muted) return;
        buf.push(f); n += f.length;
        if (n < need) return;
        const chunk = buf; buf = []; n = 0;
        let s = 0, c = 0; for (const fr of chunk) for (let i = 0; i < fr.length; i++) { s += fr[i] * fr[i]; c++; }
        const g = gate.update(Math.sqrt(s / c));
        r.userSpeaking = gate.speaking;
        if (g.speechEnd) { r.thinkingAt = now; setThinkingAt(now); }               // she has not answered yet: show the waiting time
        if (g.speechStart && r.thinkingAt) { r.thinkingAt = 0; setThinkingAt(0); }
        if (g.loud) r.lastVoiceAt = now;
        if (g.speechStart && now - r.lastFrameAt > 3000) {   // the person starts talking: give Sahayak a fresh look at what they are showing
          const fr = gf.current?.(); if (fr) { send({ realtimeInput: { video: { data: fr, mimeType: "image/jpeg" } } }); r.lastFrameAt = now; }
        }
        const pass = !gp.current().noiseGate || g.open;
        const data = pcmB64(chunk, cap.sampleRate);
        if (pass) { while (pre.length) sendPcm(pre.shift()); sendPcm(data); }   // speech (with 120 ms before it) goes through
        else { pre.push(data); if (pre.length > 3) pre.shift(); sendPcm(SILENCE); }   // noise goes as silence
      };
      r.node = node; setStatus("live"); setTalk("listening");
      clearInterval(r.keep);
      r.keep = setInterval(() => { if (r.muted) send({ realtimeInput: { audio: { data: SILENCE, mimeType: "audio/pcm;rate=16000" } } }); }, 8000);
      // What to say first: greet a new session; after a refresh say so and, if the server lost the context, give it the transcript again.
      const p = gp.current();
      r.lastInputAt = performance.now();
      send({ realtimeInput: { text: r.resume && r.resumed ? RESUME_SHORT
        : p.memory && r.msgs.length ? resumeWithMemory(transcriptText(r.msgs)) : r.resume ? RESUME_SHORT : greetText(p.language) } });
      armWatchdog();
    }
    const onMsg = (ev) => {
      let m; try { m = JSON.parse(ev.data); } catch { return; }
      if (m.proxyError) { r.fatal = true; setError(m.proxyError); return; }
      if (m.proxyNotice) { r.notice = m.proxyNotice; patchDiag({ notice: m.proxyNotice }); return; }
      if (m.setupComplete) {
        r.resumed = !!m.info?.resumed; r.gotContent = false;
        const i = m.info || {};
        r.captions = !!i.captions;
        patchDiag({ captions: r.captions, model: i.model || "", setup: [i.style, i.tools && `tools:${i.tools}`, i.resumed && "resumed"].filter(Boolean).join(" · ") });
        startCapture(); return;
      }
      if (m.caption) {   // the transcription session: words appear as the person speaks
        const c = m.caption;
        if (c.final) { setInterim(""); r.lastInputAt = performance.now(); insertUser(c.text); } else setInterim(c.text);
        return;
      }
      if (m.captionsOff) { r.captions = false; setInterim(""); patchDiag({ captions: false }); return; }   // fall back to the main session's own transcript
      if (m.voiceActivity) {   // the server's own speech detection: how long after the event did it tell us?
        const v = m.voiceActivity, o = v.audioOffset, off = o == null ? null : typeof o === "number" ? o : typeof o === "string" ? parseFloat(o) : Number(o.seconds || 0) + Number(o.nanos || 0) / 1e9;
        const lag = off == null ? null : Math.round((r.sentSec - off) * 1000);
        patchDiag({ vad: `${String(v.type || "").replace(/^ACTIVITY_/, "").toLowerCase()} · ${lag != null && lag >= 0 && lag < 30000 ? `${lag} ms` : `offset ${off}`}` });
        return;
      }
      if (m.sessionResumptionUpdate) { const u = m.sessionResumptionUpdate; if (u.resumable !== false && u.newHandle) r.handle = u.newHandle; return; }
      if (m.serverContent || m.toolCall || m.searchResults) {   // the model is really answering: the session is healthy
        if (!r.gotContent) { r.gotContent = true; clearTimeout(r.watch); setWarning(""); }
        if (++r.events % 10 === 0) patchDiag({ events: r.events });
      }
      if (m.searchResults) {
        const s = m.searchResults;
        update((l) => [...l, { who: "bot", kind: "search", query: s.query, answer: s.answer, sources: s.sources || [], ms: s.ms, done: true }]);
        return;
      }
      const sc = m.serverContent; if (!sc) return;
      if (sc.interrupted) { flush(); r.drop = false; r.replying = false; doneLast(); }   // the person spoke over Sahayak
      const parts = sc.modelTurn?.parts || [];
      if (sc.inputTranscription?.text) r.lastInputAt = performance.now();
      if (!r.replying && (parts.some((p) => p.inlineData?.data) || sc.outputTranscription?.text)) {   // first sound of a reply: how long did it take?
        r.replying = true; r.replyStart = performance.now(); setInterim(""); r.thinkingAt = 0; setThinkingAt(0);
        const now = performance.now(), p = { events: r.events };
        if (r.lastInputAt) p.replyMs = Math.round(now - r.lastInputAt);
        if (r.lastVoiceAt && now - r.lastVoiceAt < 20000) p.stopMs = Math.round(now - r.lastVoiceAt);   // what the person feels: from their last word to her first sound
        patchDiag(p); r.lastInputAt = 0; r.lastVoiceAt = 0;
      }
      for (const p of parts) if (p.inlineData?.data && !r.drop) enqueue(p.inlineData.data);
      if (sc.inputTranscription?.text && !r.captions) add("user", sc.inputTranscription.text);   // the captions session writes the person's words when it is on
      if (!r.captions && sc.interimInputTranscription?.text) setInterim(sc.interimInputTranscription.text);
      if (sc.outputTranscription?.text && !r.drop) add("bot", sc.outputTranscription.text);
      if (sc.turnComplete) { r.drop = false; r.replying = false; setInterim(""); doneLast(); patchDiag({ events: r.events }); }
    };
    async function connect(resume = false) {
      if (r.ws) return;
      r.ended = false; r.fatal = false; r.resume = resume; r.gotContent = false; r.notice = ""; r.events = 0; r.sentSec = 0;
      setStatus("connecting"); setError(""); setWarning("");
      try {
        r.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
      } catch { setStatus("idle"); setError("mic"); return; }
      r.cap = new AudioContext(); r.play = new AudioContext({ sampleRate: 24000 });
      r.cap.resume(); r.play.resume(); r.next = 0;
      const p = gp.current(), q = new URLSearchParams({ v: p.voice, pace: p.pace, lang: p.language, rt: p.speed });
      if (r.handle) q.set("h", r.handle);
      const ws = new WebSocket(`${wsUrl()}?${q}`); r.ws = ws;
      ws.onmessage = onMsg;
      ws.onclose = () => {
        if (r.ws !== ws) return;   // an older connection closing late
        const healthy = r.gotContent;   // it had been answering, so a drop is normal and the retry counter starts again
        cleanup();
        if (healthy) r.tries = 0;
        if (r.restart) { r.restart = false; setStatus("connecting"); setTimeout(() => connect(true), 300); }
        else if (!r.ended && !r.fatal && /inactiv/i.test(r.notice)) { setStatus("idle"); setError("paused"); }   // Gemini timed the quiet session out: pause quietly, keep the memory
        else if (!r.ended && !r.fatal && r.tries < 3) { r.tries++; setStatus("connecting"); setTimeout(() => connect(true), 1000); }
        else { setStatus("idle"); if (!r.ended && !r.fatal) setError("closed"); }   // three quick failures in a row: stop and show the reason
      };
    }
    return {
      connect,
      end() {   // the session is over: forget everything so the next conversation starts fresh
        r.ended = true; r.handle = null; r.tries = 0; r.msgs = []; setMsgs([]); clearMsgs(); setWarning("");
        if (r.ws) r.ws.close(); else setStatus("idle");
      },
      reconnect() { if (r.ws) { r.handle = null; r.restart = true; r.ws.close(); } },   // apply new voice settings; memory is re-sent from the transcript
      clearMemory() { r.handle = null; r.msgs = []; setMsgs([]); clearMsgs(); },
      hush() { flush(); r.drop = true; },
      toggleMute() { r.muted = !r.muted; setMuted(r.muted); if (r.muted) send({ realtimeInput: { audioStreamEnd: true } }); },
      sendText(t) { flush(); r.drop = false; add("user", t); doneLast(); r.lastInputAt = performance.now(); send({ realtimeInput: { text: t } }); },
      note(t) { r.lastInputAt = performance.now(); send({ realtimeInput: { text: t } }); },
      isBusy() {   // true while someone is talking or an answer is on its way: the moment to stay quiet
        const now = performance.now();
        return !r.ws || r.sources.size > 0 || (r.replying && now - r.replyStart < 30000) || r.userSpeaking || now - r.lastVoiceAt < 2500 || now - r.lastInputAt < 4000;
      },
      screenUpdate(b64) {   // show the new picture and ask her to carry on with the task
        const now = performance.now();
        send({ realtimeInput: { video: { data: b64, mimeType: "image/jpeg" } } });
        r.lastFrameAt = now; r.lastInputAt = now; send({ realtimeInput: { text: AUTO_NOTE } });
        patchDiag({ auto: ++r.auto });
      },
      sendFrame(b64) { send({ realtimeInput: { video: { data: b64, mimeType: "image/jpeg" } } }); },
      addLocal(who, text) { update((l) => [...l, { who, text, done: true }]); },
    };
  }, []);

  return { status, talk, level, msgs, interim, thinkingAt, error, warning, diag, muted, ...api };
}
