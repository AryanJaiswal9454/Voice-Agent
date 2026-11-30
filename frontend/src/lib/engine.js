export async function getHealth() {
  try { return await (await fetch("/api/health")).json(); } catch { return { ok: false, ai_configured: false }; }
}
// Reads a shared file or photo (image, PDF, text) and returns { summary } for the voice agent.
export async function uploadFile(file) {
  try {
    const data = await new Promise((res, rej) => { const fr = new FileReader(); fr.onload = () => res(fr.result.split(",")[1]); fr.onerror = rej; fr.readAsDataURL(file); });
    const r = await fetch("/api/file", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: file.name, mime: file.type || "application/octet-stream", data }) });
    return await r.json();
  } catch { return null; }
}
