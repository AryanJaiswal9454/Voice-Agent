// Speed test: separates "my connection to the server is slow" from "Gemini is slow" from "neither".
export function speedVerdict({ rttMs, firstAudioMs }) {
  if (rttMs == null || firstAudioMs == null) return "fail";
  if (rttMs > 250) return "net";            // the server is far away, or the connection is poor
  if (firstAudioMs > 3000) return "gemini"; // the voice service itself is slow right now
  return "ok";
}
export async function pingServer(n = 5) {   // median time for a tiny request to the server and back
  const times = [];
  for (let i = 0; i < n; i++) {
    const t0 = performance.now();
    try { const r = await fetch(`/api/health?t=${Date.now()}_${i}`, { cache: "no-store" }); if (!r.ok) return null; times.push(performance.now() - t0); }
    catch { return null; }
  }
  times.sort((a, b) => a - b);
  return Math.round(times[Math.floor(times.length / 2)]);
}
export async function runSpeedTest() {
  const rttMs = await pingServer();
  let firstAudioMs = null;
  try { const d = await (await fetch("/api/live-selftest")).json(); firstAudioMs = d?.probe?.first_audio_ms ?? null; } catch {}
  return { rttMs, firstAudioMs, verdict: speedVerdict({ rttMs, firstAudioMs }) };
}
