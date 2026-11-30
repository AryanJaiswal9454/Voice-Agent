// User settings (kept on this device) and how they are applied. No React here, so it can be tested on its own.
export const VOICES = [
  { id: "Aoede", g: "f", note: { en: "Breezy", hi: "सहज" } },
  { id: "Kore", g: "f", note: { en: "Firm", hi: "दृढ़" } },
  { id: "Leda", g: "f", note: { en: "Youthful", hi: "युवा" } },
  { id: "Zephyr", g: "f", note: { en: "Bright", hi: "चमकदार" } },
  { id: "Sulafat", g: "f", note: { en: "Warm", hi: "गर्मजोशी भरी" } },
  { id: "Vindemiatrix", g: "f", note: { en: "Gentle", hi: "कोमल" } },
  { id: "Puck", g: "m", note: { en: "Upbeat", hi: "उत्साही" } },
  { id: "Charon", g: "m", note: { en: "Informative", hi: "जानकार" } },
  { id: "Fenrir", g: "m", note: { en: "Energetic", hi: "जोशीली" } },
  { id: "Orus", g: "m", note: { en: "Firm", hi: "मज़बूत" } },
];
export const LANGS = [["auto", ""], ["hi", "हिन्दी"], ["en", "English"], ["bn", "বাংলা"], ["mr", "मराठी"], ["ta", "தமிழ்"], ["te", "తెలుగు"],
  ["gu", "ગુજરાતી"], ["kn", "ಕನ್ನಡ"], ["ml", "മലയാളം"], ["pa", "ਪੰਜਾਬੀ"], ["or", "ଓଡ଼ିଆ"], ["ur", "اردو"], ["as", "অসমীয়া"]];
export const LANG_EN = { hi: "Hindi", en: "English", bn: "Bengali", mr: "Marathi", ta: "Tamil", te: "Telugu", gu: "Gujarati", kn: "Kannada", ml: "Malayalam", pa: "Punjabi", or: "Odia", ur: "Urdu", as: "Assamese" };
export const THEMES = ["light", "dark", "contrast"];
export const ACCENTS = { teal: ["#0E6B66", "#3CC4B8"], indigo: ["#3949AB", "#8C9EFF"], amber: ["#B45309", "#FBBF24"], plum: ["#8E2C6B", "#F28CC6"] };
export const TEXT_SCALES = [1, 1.15, 1.3];

export const DEFAULTS = { voice: "Aoede", pace: "normal", language: "auto", theme: "light", accent: "teal", textSize: 0, autoStart: true, keepAwake: true, memory: true, speed: "normal", noiseGate: true, watch: true };
const KEY = "sahayak.settings";

export function mergePrefs(saved) {   // anything unknown or invalid falls back to the default
  const out = { ...DEFAULTS };
  if (saved && typeof saved === "object") for (const k of Object.keys(DEFAULTS)) if (typeof saved[k] === typeof DEFAULTS[k]) out[k] = saved[k];
  if (!VOICES.some((v) => v.id === out.voice)) out.voice = DEFAULTS.voice;
  if (!["slow", "normal"].includes(out.pace)) out.pace = DEFAULTS.pace;
  if (!["normal", "quick", "patient"].includes(out.speed)) out.speed = DEFAULTS.speed;
  if (!LANGS.some(([c]) => c === out.language)) out.language = DEFAULTS.language;
  if (!THEMES.includes(out.theme)) out.theme = DEFAULTS.theme;
  if (!ACCENTS[out.accent]) out.accent = DEFAULTS.accent;
  if (![0, 1, 2].includes(out.textSize)) out.textSize = DEFAULTS.textSize;
  return out;
}
export function loadPrefs() { try { return mergePrefs(JSON.parse(localStorage.getItem(KEY))); } catch { return { ...DEFAULTS }; } }
export function savePrefs(p) { try { localStorage.setItem(KEY, JSON.stringify(p)); } catch {} }

export function themeVars(p) {
  const [light, dark] = ACCENTS[p.accent];
  return {
    "--pri": p.theme === "contrast" ? "#FFE600" : p.theme === "dark" ? dark : light,
    "--on-pri": p.theme === "light" ? "#FFFFFF" : p.theme === "dark" ? "#08141B" : "#000000",
  };
}
export function applyPrefs(p, root = document.documentElement) {
  root.dataset.theme = p.theme;
  for (const [k, v] of Object.entries(themeVars(p))) root.style.setProperty(k, v);
  root.style.fontSize = 20 * TEXT_SCALES[p.textSize] + "px";
}
