import { useEffect, useRef, useState } from "react";
import { runSpeedTest } from "../lib/speed.js";
import { ACCENTS, LANGS, THEMES, VOICES } from "../lib/prefs.js";

const fmt = (s, o) => s.replace(/\{(\w+)\}/g, (_, k) => o[k]);

export default function Settings({ U, lang, prefs, update, onClose, onReset, memCount, onClearMemory, diag }) {
  const ref = useRef(null);
  const [test, setTest] = useState(null), [testing, setTesting] = useState(false);
  const runTest = async () => { setTesting(true); setTest(null); setTest(await runSpeedTest()); setTesting(false); };
  useEffect(() => {
    ref.current?.focus();
    const h = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  }, []);
  const opt = (on, onClick, label, key) => <button type="button" key={key} className="opt" aria-pressed={on} onClick={onClick}>{label}</button>;
  const toggle = (k, label) => (
    <label className="tog"><input type="checkbox" checked={prefs[k]} onChange={(e) => update({ [k]: e.target.checked })} /><span>{label}</span></label>
  );
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="set-title" tabIndex={-1} ref={ref}>
        <div className="modal-head"><h2 id="set-title">⚙ {U.settings}</h2><button className="done" onClick={onClose}>{U.close}</button></div>

        <section className="sgroup"><h3>{U.s_voice}</h3><p className="hint">{U.s_voice_note}</p>
          {["f", "m"].map((g) => (
            <div key={g}><h4>{g === "f" ? U.female : U.male}</h4>
              <div className="opts">{VOICES.filter((v) => v.g === g).map((v) => opt(prefs.voice === v.id, () => update({ voice: v.id }), `${v.id} · ${v.note[lang]}`, v.id))}</div></div>
          ))}
          <h4>{U.s_pace}</h4>
          <div className="opts">{["slow", "normal"].map((p) => opt(prefs.pace === p, () => update({ pace: p }), U["pace_" + p], p))}</div>
          <h4>{U.s_speed}</h4>
          <div className="opts">{["normal", "quick", "patient"].map((p) => opt(prefs.speed === p, () => update({ speed: p }), U["speed_" + p], p))}</div>
          <p className="hint">{U.speed_note}</p>
          <h4>{U.s_lang}</h4>
          <select value={prefs.language} onChange={(e) => update({ language: e.target.value })} aria-label={U.s_lang}>
            {LANGS.map(([c, n]) => <option key={c} value={c}>{c === "auto" ? U.lang_auto : n}</option>)}
          </select>
        </section>

        <section className="sgroup"><h3>{U.s_look}</h3>
          <div className="opts">{THEMES.map((t) => opt(prefs.theme === t, () => update({ theme: t }), U["theme_" + t], t))}</div>
          <h4>{U.s_accent}</h4>
          <div className="opts">{Object.keys(ACCENTS).map((a) => (
            <button type="button" key={a} className="sw" aria-pressed={prefs.accent === a} aria-label={U["acc_" + a]} title={U["acc_" + a]}
              style={{ background: ACCENTS[a][0] }} onClick={() => update({ accent: a })}>{prefs.accent === a ? "✓" : ""}</button>
          ))}</div>
          <h4>{U.s_text}</h4>
          <div className="opts">{[0, 1, 2].map((n) => opt(prefs.textSize === n, () => update({ textSize: n }), U["text_" + n], n))}</div>
        </section>

        <section className="sgroup"><h3>{U.s_behave}</h3>
          {toggle("autoStart", U.b_auto)}
          {toggle("keepAwake", U.b_awake)}
          {toggle("memory", U.b_memory)}
          {toggle("noiseGate", U.b_gate)}
          {toggle("watch", U.b_watch)}
          <p className="hint">{U.memory_note}</p>
          <div className="memrow"><span>{fmt(U.mem_count, { n: memCount })}</span>
            <button type="button" className="opt" onClick={onClearMemory} disabled={!memCount}>{U.mem_clear}</button></div>
        </section>

        <details className="diag"><summary>{U.diag_title}</summary>
          <dl>
            <dt>{U.d_model}</dt><dd>{diag.model || U.d_none}</dd>
            <dt>{U.d_setup}</dt><dd>{diag.setup || U.d_none}</dd>
            <dt>{U.d_reply}</dt><dd>{diag.replyMs == null ? U.d_none : `${(diag.replyMs / 1000).toFixed(1)} s`}</dd>
            <dt>{U.d_caps}</dt><dd>{diag.captions == null ? U.d_none : diag.captions ? U.caps_on : U.caps_off}</dd>
            <dt>{U.d_vad}</dt><dd>{diag.vad || U.d_none}</dd>
            <dt>{U.d_auto}</dt><dd>{diag.auto}</dd>
            <dt>{U.d_stop}</dt><dd>{diag.stopMs == null ? U.d_none : `${(diag.stopMs / 1000).toFixed(1)} s`}</dd>
            <dt>{U.d_events}</dt><dd>{diag.events}</dd>
            <dt>{U.d_notice}</dt><dd>{diag.notice || U.d_none}</dd>
          </dl>
          <button type="button" className="opt" onClick={runTest} disabled={testing}>{testing ? U.testing : U.speed_test}</button>
          {test && (
            <div className="test">
              <p>{U.t_net}: <b>{test.rttMs == null ? "-" : `${test.rttMs} ms`}</b> · {U.t_gemini}: <b>{test.firstAudioMs == null ? "-" : `${(test.firstAudioMs / 1000).toFixed(1)} s`}</b></p>
              <p className="hint">{U["v_" + test.verdict]}</p>
            </div>
          )}
        </details>

        <div className="modal-foot"><button type="button" className="opt" onClick={onReset}>{U.reset}</button><button className="done" onClick={onClose}>{U.close}</button></div>
      </div>
    </div>
  );
}
