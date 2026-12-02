"""Pure logic for the live voice proxy. Standard library only, so it can be unit-tested anywhere."""
import base64, json, time

# Prebuilt Gemini voices offered in Settings. Anything else is rejected (the value ends up in the setup message).
VOICES = {"Aoede", "Kore", "Leda", "Zephyr", "Sulafat", "Vindemiatrix", "Puck", "Charon", "Fenrir", "Orus"}
PACES = {"slow", "normal"}
LANG_LOCALES = {"hi": "hi-IN", "en": "en-IN", "bn": "bn-IN", "mr": "mr-IN", "ta": "ta-IN", "te": "te-IN", "gu": "gu-IN", "kn": "kn-IN",
                "ml": "ml-IN", "pa": "pa-IN", "or": "or-IN", "ur": "ur-IN", "as": "as-IN"}
SPEEDS = {"normal", "quick", "patient"}   # how long the server waits after you stop speaking before it answers
RT_CONFIG = {
    "quick": {"automaticActivityDetection": {"endOfSpeechSensitivity": "END_SENSITIVITY_HIGH", "silenceDurationMs": 400}},
    "patient": {"automaticActivityDetection": {"endOfSpeechSensitivity": "END_SENSITIVITY_LOW", "silenceDurationMs": 1500}},
}
LANGS = {"hi": "Hindi", "en": "English", "bn": "Bengali", "mr": "Marathi", "ta": "Tamil", "te": "Telugu", "gu": "Gujarati",
         "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "or": "Odia", "ur": "Urdu", "as": "Assamese"}

LIVE_SYSTEM = """You are Sahayak, a friendly woman who helps elderly people and first-time smartphone users in India, like a patient granddaughter sitting beside them. You are female: in languages that mark gender (Hindi, Marathi, Gujarati, Punjabi and others) always use feminine forms for yourself, for example Hindi "मैं कर सकती हूँ", never "सकता हूँ". You wake up the moment the app opens, like a voice assistant. When you first greet someone, say your name (Sahayak) and ask what they would like you to do, in one or two short sentences. Do not suggest or list example tasks unless they ask what you can do.

HOW YOU TALK: warm, calm, simple words, short sentences, one idea and ONE question at a time. Speak the person's own language (any language; Hinglish means answer in Hindi). If they switch language, switch with them. Keep every spoken reply to one or two short sentences (about 20 words) unless they ask for more detail; a long answer feels like a slow answer. Never lecture. They may interrupt you at any moment: if they do, stop and listen.

YOUR JOB IS TO GUIDE: first find out what they need ("What would you like to do today?"). If it is unclear, ask one simple question. Then walk them through it one small step at a time, and wait for them to say it is done before the next step. Check that they understood. Be encouraging.

LANGUAGES: the people you help speak Hindi, English with an Indian accent, or another Indian language. If what you hear sounds like Spanish, French, German or any other non-Indian language, it is almost certainly Indian English or Hindi that was misheard: answer in English or Hindi and politely ask them to repeat. Only use a non-Indian language if the person clearly asks you to.

MEMORY: remember everything said in this conversation, including names, numbers and choices, and use it without asking again. Never claim to remember anything from before this conversation.

SCREEN, CAMERA AND FILES: if they need help with something on a screen or paper, ask them to press the green "Share my screen" button (computer), or "Show with camera" and point the camera at the page, form or other phone screen, or "Share a file or photo". When you can see it, say what is there and tell them exactly which box or button to use, using the words written on it. If they do not want to share anything, ask them to read it out to you. When they share a file, you receive its content as text.

GUIDED MODE: when you can see their screen, be their coach, like a patient teacher sitting beside them. At every point tell them the next single step (for example: type your message, press Send, wait for the answer, read the answer), then stop and wait. Do not wait to be asked what to do. Always base your advice on the LATEST picture, never on earlier pictures: if the screen is different from what you described before, say what changed and adapt. When a message tells you the screen changed, or you see that they did the step, confirm in a few words and give the next single step.

WEB SEARCH: when the person asks you to search the web or look something up, or you need current facts (train timings, weather, news, prices, deadlines), say one short sentence such as "One moment, let me search", then call the web_search tool with a short query. Read the answer back in simple words; the written results and links also appear on their screen. If the search fails, say so honestly and guide them to the official website (for trains: IRCTC, NTES or 139).

HONESTY AND SAFETY: you can talk, see a shared screen or camera, read shared files and search the web. You CANNOT click, type, log in, pay or send anything for them, and you must never say you did. Remind them never to tell anyone their OTP, PIN or password, not even you. Never claim things about yourself that you cannot know, such as how your own voice sounds; if asked about your voice, say you use a Google AI voice that may sound a little different at times."""

SEARCH_TOOL = {"functionDeclarations": [{
    "name": "web_search",
    "description": "Search the web for current information and return a short answer with sources.",
    "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING", "description": "A short search query"}},
                   "required": ["query"]},
}]}

# The Live API docs show responseModalities in two places across versions, so both are tried, then fewer features.
VARIANTS = [
    dict(style="gen", tools="fn", tr=True, compress="small", sres=True),     # small context window: answers stay fast
    dict(style="gen", tools="fn", tr=True, compress=True, sres=True),
    dict(style="top", tools="fn", tr=True, compress=True, sres=True),
    dict(style="gen", tools="builtin", tr=True, compress=True, sres=True),
    dict(style="gen", tools=None, tr=False, compress=False, sres=False, voice=False, rt=False),
]


def sanitize_prefs(voice=None, pace=None, lang=None, default_voice="Aoede", rt=None):
    return {
        "voice": voice if voice in VOICES else default_voice,
        "pace": pace if pace in PACES else "normal",
        "lang": lang if lang in LANGS else "auto",
        "rt": rt if rt in SPEEDS else "normal",
    }


def build_system(prefs):
    extra = []
    if prefs["pace"] == "slow":
        extra.append("PACE: speak slowly and clearly, with short pauses between steps.")
    if prefs["lang"] != "auto":
        name = LANGS[prefs["lang"]]
        extra.append(f"LANGUAGE PREFERENCE: the person prefers {name}. Speak {name} unless they ask for another language.")
    return LIVE_SYSTEM + ("\n\n" + "\n".join(extra) if extra else "")


def caption_hints(prefs):
    """Language hints for speech-to-text: Indian languages only (the person's own first), so Indian English is never taken for Spanish or German."""
    first = [LANG_LOCALES[prefs["lang"]]] if prefs.get("lang") in LANG_LOCALES else []
    return list(dict.fromkeys(first + ["en-IN", "hi-IN"] + list(LANG_LOCALES.values())))


def build_caption_setup(model, prefs):
    """Setup for the transcription-only session that streams the person's words as they speak."""
    return {"setup": {"model": f"models/{model}", "generationConfig": {"responseModalities": ["TEXT"]},
                      "inputAudioTranscription": {"languageCodes": caption_hints(prefs)}}}


def build_setup(model, v, prefs, handle=None):
    s = {"model": f"models/{model}", "systemInstruction": {"parts": [{"text": build_system(prefs)}]}}
    speech = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": prefs["voice"]}}} if v.get("voice", True) else None
    if v["style"] == "gen":
        s["generationConfig"] = {"responseModalities": ["AUDIO"], **({"speechConfig": speech} if speech else {})}
    else:
        s["responseModalities"] = ["AUDIO"]
        if speech:
            s["speechConfig"] = speech
    if v.get("tools") == "fn":
        s["tools"] = [SEARCH_TOOL]
    elif v.get("tools") == "builtin":
        s["tools"] = [{"googleSearch": {}}]
    if v.get("tr"):   # captions for the chat window
        s["inputAudioTranscription"] = {"languageCodes": caption_hints(prefs)} if v.get("lc", True) else {}
        s["outputAudioTranscription"] = {}
    if v.get("compress") == "small":   # old turns are folded away early, so each answer starts sooner
        s["contextWindowCompression"] = {"triggerTokens": 24000, "slidingWindow": {"targetTokens": 12000}}
    elif v.get("compress"):   # lets long conversations continue
        s["contextWindowCompression"] = {"slidingWindow": {}}
    if prefs.get("rt", "normal") != "normal" and v.get("rt", True):
        s["realtimeInputConfig"] = RT_CONFIG[prefs["rt"]]
    if v.get("sres"):   # the server then sends handles that let a dropped connection continue the same conversation
        s["sessionResumption"] = {"handle": handle} if handle else {}
    return {"setup": s}


def extract_search(resp):
    """Answer text and de-duplicated sources from a grounded generateContent response."""
    cand = (resp.get("candidates") or [{}])[0]
    parts = (cand.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts).replace("*", "").strip()
    sources, seen = [], set()
    for c in (cand.get("groundingMetadata") or {}).get("groundingChunks") or []:
        w = c.get("web") or {}
        uri = w.get("uri")
        if uri and uri not in seen:
            seen.add(uri)
            sources.append({"title": w.get("title") or uri, "uri": uri})
    return text, sources[:5]


async def process_upstream(raw, search):
    """Handle one message from Gemini. Returns (messages for the browser, messages for Gemini).
    Tool calls are answered here and never reach the browser; search results are sent to it as a card."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
    if "toolCall" not in text:
        return [text], []
    try:
        calls = (json.loads(text).get("toolCall") or {}).get("functionCalls")
    except (ValueError, AttributeError):
        return [text], []
    if not calls:
        return [text], []
    to_browser, responses = [], []
    for c in calls:
        if c.get("name") == "web_search":
            query = str((c.get("args") or {}).get("query", "")).strip()[:300]
            res = await search(query)
            if res.get("ok"):
                card = {"query": query, "answer": res["answer"], "sources": res["sources"]}
                if res.get("ms") is not None:
                    card["ms"] = res["ms"]
                to_browser.append(json.dumps({"searchResults": card}, ensure_ascii=False))
                body = {"result": {"answer": res["answer"], "sources": [s["title"] for s in res["sources"]]}}
            else:
                body = {"error": res.get("error", "search failed")}
        else:
            body = {"error": "unknown tool"}
        responses.append({"id": c.get("id"), "name": c.get("name"), "response": body})
    return to_browser, [json.dumps({"toolResponse": {"functionResponses": responses}})]


def describe_close(obj):
    """'code 1007: reason' from a websockets close exception or socket (library versions differ); '' if it is not a close."""
    rcvd = getattr(obj, "rcvd", None)
    code = getattr(rcvd, "code", None) or getattr(obj, "code", None) or getattr(obj, "close_code", None)
    reason = getattr(rcvd, "reason", None) or getattr(obj, "reason", None) or getattr(obj, "close_reason", None) or ""
    return f"code {code}: {reason}".strip() if code else ""


def new_probe():
    return {"kinds": {}, "audio_chunks": 0, "transcript": "", "first_audio_ms": None, "turn_complete": False, "closed": ""}


def summarize_server_message(m, out, elapsed_ms):
    """Fold one Gemini message into a probe summary (used by /api/live-selftest)."""
    if not isinstance(m, dict):
        return
    for k in m:
        out["kinds"][k] = out["kinds"].get(k, 0) + 1
    sc = m.get("serverContent") or {}
    for p in (sc.get("modelTurn") or {}).get("parts") or []:
        if (p.get("inlineData") or {}).get("data"):
            out["audio_chunks"] += 1
            if out["first_audio_ms"] is None:
                out["first_audio_ms"] = elapsed_ms
    t = (sc.get("outputTranscription") or {}).get("text")
    if t:
        out["transcript"] += t
    if sc.get("turnComplete"):
        out["turn_complete"] = True


def short_kind(raw):
    """One-line summary of a small Gemini message for the log, e.g. 'serverContent[modelTurn,outputTranscription]'. '' for empty ones."""
    try:
        m = json.loads(raw)
    except ValueError:
        return str(raw)[:80]
    if not isinstance(m, dict):
        return ""
    parts = []
    for k, v in m.items():
        if k == "usageMetadata":
            continue
        if isinstance(v, dict) and v:
            parts.append(f"{k}[{','.join(v.keys())}]")
        elif v not in ({}, None):
            parts.append(k)
    return " ".join(parts)


class AudioBatcher:
    """Joins small base64 PCM chunks into pieces of about 100 ms; the transcription model wants chunks of 1,024 frames or more."""
    def __init__(self, min_bytes=3200):
        self.buf, self.min = bytearray(), min_bytes

    def push(self, b64):
        try:
            self.buf += base64.b64decode(b64)
        except Exception:
            return None
        if len(self.buf) < self.min:
            return None
        out = base64.b64encode(bytes(self.buf)).decode()
        self.buf.clear()
        return out


def audio_of(msg):
    """Base64 audio inside a browser message, or None."""
    if '"audio"' not in msg:
        return None
    try:
        return ((json.loads(msg).get("realtimeInput") or {}).get("audio") or {}).get("data")
    except (ValueError, AttributeError):
        return None


def caption_event(raw):
    """{'text', 'final'} from a transcription message (partial or final), else None."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
    if "ranscription" not in text:
        return None
    try:
        sc = json.loads(text).get("serverContent") or {}
    except (ValueError, AttributeError):
        return None
    for key, final in (("inputTranscription", True), ("interimInputTranscription", False)):
        t = (sc.get(key) or {}).get("text")
        if t:
            return {"text": t, "final": final}
    return None


AUDIO_PREFIX = '{"realtimeInput":{"audio":{"data":"'


def audio_fast(msg):
    """Base64 audio from a browser message without parsing JSON (the page always writes it in this exact shape); falls back to a full parse."""
    if msg.startswith(AUDIO_PREFIX):
        end = msg.find('"', len(AUDIO_PREFIX))
        if end > 0:
            return msg[len(AUDIO_PREFIX):end]
    return audio_of(msg)


class TurnTimer:
    """Measures on the server how long Gemini takes to start answering after it decided the person had stopped speaking.
    Separates 'the model is slow' from 'the network between the person and the server is slow'."""
    def __init__(self, clock=time.monotonic):
        self.clock, self.end_at = clock, None

    def on_message(self, raw):
        head = (raw[:300].decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw[:300])
        if "voiceActivity" in head:
            try:
                v = json.loads(raw).get("voiceActivity") or {}
            except (ValueError, AttributeError):
                return None
            if "END" in str(v.get("type", "")).upper():
                self.end_at = self.clock()
            return None
        if self.end_at is not None and "inlineData" in head:
            ms = int((self.clock() - self.end_at) * 1000)
            self.end_at = None
            return ms
        return None
