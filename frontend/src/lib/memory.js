// Memory for the CURRENT session only. It lives in sessionStorage (gone when the tab closes) and is wiped when the person ends the chat.
const KEY = "sahayak.session";
const MAX = 80;

export function loadMsgs() {
  try {
    const a = JSON.parse(sessionStorage.getItem(KEY));
    return Array.isArray(a) ? a.filter((m) => m && (m.who === "user" || m.who === "bot")).slice(-MAX) : [];
  } catch { return []; }
}
export function saveMsgs(msgs) { try { sessionStorage.setItem(KEY, JSON.stringify(msgs.slice(-MAX))); } catch {} }
export function clearMsgs() { try { sessionStorage.removeItem(KEY); } catch {} }

const clip = (s, n) => (s && s.length > n ? s.slice(0, n) + "…" : s || "");
// Plain-text transcript given to the voice model again whenever a connection has to be restarted.
export function transcriptText(msgs, maxChars = 5000) {
  const lines = msgs.map((m) => m.kind === "search"
    ? `Sahayak searched the web for "${m.query}" and found: ${clip(m.answer, 300)}`
    : `${m.who === "user" ? "Person" : "Sahayak"}: ${m.text}`);
  let out = lines.join("\n");
  if (out.length > maxChars) { out = out.slice(out.length - maxChars); out = out.slice(out.indexOf("\n") + 1); }
  return out;
}
