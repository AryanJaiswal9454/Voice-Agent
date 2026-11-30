import { useEffect, useRef, useState } from "react";
import ScreenPanel from "./components/ScreenPanel.jsx";
import Settings from "./components/Settings.jsx";
import { useLive } from "./lib/live.js";
import { useScreen } from "./lib/screen.js";
import { UI } from "./lib/ui.js";
import { getHealth, uploadFile } from "./lib/engine.js";
import { applyPrefs, DEFAULTS, loadPrefs, savePrefs } from "./lib/prefs.js";
import { ChangeDetector, WatchPolicy } from "./lib/watch.js";
import { SHARE_NOTE } from "./lib/live.js";
import { clearMsgs } from "./lib/memory.js";

const fmt = (s, o) => s.replace(/\{(\w+)\}/g, (_, k) => o[k]);
// Phones cannot share their screen from a browser; they use the camera or a photo instead.
const canScreen = !!navigator.mediaDevices?.getDisplayMedia && !/Android|iPhone|iPad|iPod/i.test(navigator.userAgent);

export default function App() {
  const [prefs, setPrefs] = useState(loadPrefs);
  const prefsRef = useRef(prefs); prefsRef.current = prefs;
  const screen = useScreen();
  const screenRef = useRef(screen); screenRef.current = screen;
  const live = useLive(() => prefsRef.current, () => (screenRef.current.on ? screenRef.current.capture() : null));
  const [needTap, setNeedTap] = useState(false);
  const [input, setInput] = useState("");
  const [ai, setAi] = useState(null);
  const [fileBusy, setFileBusy] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const msgsRef = useRef(null), fileRef = useRef(null);

  const connKey = `${prefs.voice}|${prefs.pace}|${prefs.language}|${prefs.speed}`;   // settings that need a new voice connection
  const connRef = useRef(connKey);
  const lastUser = [...live.msgs].reverse().find((m) => m.who === "user" && m.text);
  const hindi = !!lastUser && /[\u0900-\u097F]/.test(lastUser.text);
  const U = UI[hindi ? "hi" : "en"];   // labels follow the person's language
  const liveOn = live.status === "live";

  const update = (patch) => {
    const n = { ...prefsRef.current, ...patch };
    prefsRef.current = n; setPrefs(n); savePrefs(n);
    if (patch.memory === false) clearMsgs();
  };
  const closeSettings = () => {
    setShowSettings(false);
    if (liveOn && connRef.current !== connKey) { connRef.current = connKey; live.reconnect(); }   // new voice / pace / language
  };

  useEffect(() => {
    getHealth().then(setAi);
    // Wake up and start talking at once if allowed and the browser permits audio; otherwise one tap on the start screen.
    const t = new (window.AudioContext || window.webkitAudioContext)();
    const id = setTimeout(() => {
      const ok = t.state === "running"; t.close().catch(() => {});
      if (ok && prefsRef.current.autoStart) live.connect(); else setNeedTap(true);
    }, 300);
    return () => clearTimeout(id);
  }, []);
  useEffect(() => { applyPrefs(prefs); }, [prefs]);
  useEffect(() => { if (liveOn) connRef.current = connKey; }, [liveOn]);
  useEffect(() => { const el = msgsRef.current; if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" }); }, [live.msgs]);   // scroll the chat only, never the whole page
  useEffect(() => {   // while a screen or camera is shared, Sahayak sees a fresh picture every second
    if (!liveOn || !screen.on) return;
    const id = setInterval(() => { const f = screen.capture(); if (f) live.sendFrame(f); }, 10000);   // a slow heartbeat; a fresh picture is also sent whenever the person starts talking
    return () => clearInterval(id);
  }, [liveOn, screen.on]);
  useEffect(() => {   // walk the person through a task: when their shared screen changes and settles, Sahayak looks again and continues
    if (!liveOn || !screen.on || screen.kind !== "screen" || !prefs.watch) return;
    const det = new ChangeDetector(10, 28, 4), pol = new WatchPolicy({ minGapMs: 5000 });
    const id = setInterval(() => {
      const g = screenRef.current.sample(); if (!g) return;   // RGBA pixels
      const now = Date.now();
      if (det.changed(g)) pol.onChange(now);
      if (pol.tick(now, { busy: live.isBusy() })) { const f = screenRef.current.capture(); if (f) live.screenUpdate(f); }
    }, 500);
    return () => clearInterval(id);
  }, [liveOn, screen.on, screen.kind, prefs.watch]);
  useEffect(() => {   // keep the phone screen awake during a conversation
    if (!liveOn || !prefs.keepAwake || !navigator.wakeLock) return;
    let lock; navigator.wakeLock.request("screen").then((l) => { lock = l; }).catch(() => {});
    return () => { lock?.release().catch(() => {}); };
  }, [liveOn, prefs.keepAwake]);

  const startTalk = () => { setNeedTap(false); live.connect(live.msgs.length > 0); };   // after a pause the conversation continues
  const endCall = () => { live.end(); screen.stop(); setNeedTap(true); };
  const firstFrame = async () => {   // wait for the first picture to be ready
    for (let i = 0; i < 14; i++) { const f = screenRef.current.capture(); if (f) return f; await new Promise((r) => setTimeout(r, 150)); }
    return null;
  };
  const share = async (kind) => {
    if (!(await screen.start(kind))) return;
    const f = await firstFrame(); if (f) live.sendFrame(f);   // the first picture goes before the question, so she can see it at once
    live.note(kind === "camera"
      ? "(The person turned on their camera. Look at what it shows, say in one short sentence what you see, then ask what they want to do.)"
      : SHARE_NOTE);
  };
  const onFile = async (e) => {
    const f = e.target.files?.[0]; e.target.value = ""; if (!f) return;
    setFileBusy(true); live.addLocal("user", `📎 ${f.name}`);
    const r = await uploadFile(f); setFileBusy(false);
    if (r?.summary) live.note(`(The person shared a file called "${f.name}". Its content: ${r.summary}) Tell them in one or two short sentences what it is, then ask what they want to do with it.`);
    else live.addLocal("bot", `${U.file_err}${r?.detail ? ` (${String(r.detail).slice(0, 220)})` : ""}`);
  };
  const send = (e) => { e.preventDefault(); const v = input.trim(); if (!v || !liveOn) return; setInput(""); live.sendText(v); };

  const [nowT, setNowT] = useState(0);
  useEffect(() => { if (!live.thinkingAt) return; const id = setInterval(() => setNowT(performance.now()), 200); return () => clearInterval(id); }, [live.thinkingAt]);
  const waited = live.thinkingAt && nowT ? Math.max(0, (nowT - live.thinkingAt) / 1000) : 0;
  const thinking = liveOn && !live.muted && !!live.thinkingAt && waited < 20;   // after 20 s assume it was only a noise
  const state = live.status === "connecting" ? "connecting" : !liveOn ? "idle" : live.muted ? "muted" : live.talk;
  const pill = thinking ? `${U.thinking} ${waited.toFixed(1)} s${waited > 8 ? ` · ${U.still}` : ""}` : { connecting: U.connecting, idle: U.paused, muted: U.mic_is_off, listening: U.listening, speaking: U.speaking }[state];
  const errText = live.error === "mic" ? U.err_mic : live.error === "paused" ? U.err_paused : live.error === "closed" ? `${U.err_closed}${live.diag.notice ? ` (${live.diag.notice})` : ""}` : live.error;
  const showStart = live.status === "idle" && (needTap || !!live.error);

  return (
    <div className="app">
      <input ref={fileRef} type="file" accept="image/*,application/pdf,text/plain" hidden onChange={onFile} />
      {showStart && (
        <div className="start">
          <div className="startbox">
            <span className="logo big">स</span>
            <h2>सहायक से बात करें<br />Talk to Sahayak</h2>
            {errText && <p className="warn">{errText}</p>}
            <button className="go" onClick={startTalk}>🎙 {U.start}</button>
            <p>{U.start_sub}</p>
            <button className="linkbtn" onClick={() => setShowSettings(true)}>⚙ {U.settings}</button>
          </div>
        </div>
      )}
      <header>
        <div className="brand"><span className="logo">स</span><div><h1>Sahayak <small>सहायक</small></h1>
          <p>{ai?.ai_configured ? U.ai_on : U.ai_off}{prefs.memory ? ` · ${fmt(U.mem_chip, { n: live.msgs.length })}` : ""}</p></div></div>
        <div className="tools">
          {live.diag.stopMs != null && <span className="chip">{fmt(U.last_reply, { s: (live.diag.stopMs / 1000).toFixed(1) })}</span>}
          <span className={`pill ${thinking ? "thinking" : state}`}><span className={`eq ${thinking ? "connecting" : state}`}><i /><i /><i /><i /></span>{pill}</span>
          <button onClick={() => update({ textSize: (prefs.textSize + 1) % 3 })} aria-label="Text size">अ / A+</button>
          <button className="setbtn" onClick={() => setShowSettings(true)}>⚙ {U.settings}</button>
        </div>
      </header>

      {live.warning && liveOn && <p className="warn" role="alert">{U.no_reply}</p>}
      <div className="cols">
        <section className="chat">
          <div className="msgs" aria-live="polite" ref={msgsRef}>
            {live.msgs.length === 0 && <p className="wait">{U.waiting}</p>}
            {live.msgs.map((m, i) => m.kind === "search" ? (
              <div className="msg bot search" key={i}>
                <div className="who">🔎 {U.search_title}: “{m.query}”</div>
                <p>{m.answer}</p>
                {m.ms != null && <p className="hint">{fmt(U.search_time, { s: (m.ms / 1000).toFixed(1) })}</p>}
                {m.sources?.length > 0 && <div className="src">{m.sources.map((s) => <a key={s.uri} href={s.uri} target="_blank" rel="noreferrer">{s.title}</a>)}</div>}
              </div>
            ) : (
              <div className={`msg ${m.who}`} key={i}>{m.who === "bot" && <div className="who">Sahayak</div>}<p>{m.text}</p></div>
            ))}
            {live.interim && <div className="msg user ghost"><p>{live.interim}…</p></div>}
          </div>
          {liveOn && !live.muted && <div className="meter" aria-hidden="true"><div style={{ width: `${Math.round(live.level * 100)}%` }} /></div>}
          <div className="controls">
            <button className={`ctl ${live.muted ? "off" : "on"}`} onClick={live.toggleMute} disabled={!liveOn}>{live.muted ? U.mic_off : U.mic_on}</button>
            {live.talk === "speaking" && liveOn && <button className="ctl" onClick={live.hush}>✋ {U.hush}</button>}
            <button className="ctl quick" onClick={() => share("camera")} disabled={!liveOn}>📷 {U.cam_short}</button>
            <button className="ctl quick" onClick={() => fileRef.current?.click()} disabled={!liveOn || fileBusy} aria-label={U.file_btn}>📎</button>
            <button className="ctl end" onClick={endCall} disabled={live.status === "idle"}>{U.end}</button>
          </div>
          <form className="composer" onSubmit={send}>
            <input value={input} onChange={(e) => setInput(e.target.value)} placeholder={U.placeholder} aria-label={U.placeholder} />
            <button className="send" type="submit" disabled={!liveOn}>{U.send}</button>
          </form>
          <p className="note">{U.safety} {U.honest}</p>
        </section>
        <ScreenPanel U={U} screen={screen} canScreen={canScreen} onShare={share} onPickFile={() => fileRef.current?.click()} fileBusy={fileBusy} />
      </div>

      {showSettings && (
        <Settings U={U} lang={hindi ? "hi" : "en"} prefs={prefs} update={update} onClose={closeSettings}
          onReset={() => update({ ...DEFAULTS })} memCount={live.msgs.length} onClearMemory={live.clearMemory} diag={live.diag} />
      )}
    </div>
  );
}
