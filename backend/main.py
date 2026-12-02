"""Sahayak API.
/ws/live  : real-time voice. The browser talks to this server, which talks to Gemini's Live API,
            so the API key never reaches the browser. Web-search tool calls are answered here.
/api/file : reads a shared file or photo and returns a plain-text summary for the voice agent.
"""
import asyncio, json, logging, os, time
from pathlib import Path
import httpx
import websockets
from fastapi import FastAPI, WebSocket
from pydantic import BaseModel

from livecore import VARIANTS as BASE_VARIANTS, AudioBatcher, TurnTimer, audio_fast, audio_of, build_caption_setup, build_setup, caption_event, describe_close, extract_search, new_probe, process_upstream, sanitize_prefs, short_kind, summarize_server_message

for p in (Path(__file__).parent / ".env", Path(__file__).parent.parent / ".env"):
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))

KEY = os.getenv("GEMINI_API_KEY", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
LIVE_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live")
SEARCH_MODEL = os.getenv("GEMINI_SEARCH_MODEL", "gemini-flash-lite-latest")   # a fast model for web search; falls back to GEMINI_MODEL
CAPTION_MODEL = os.getenv("GEMINI_CAPTION_MODEL", "gemini-3.5-transcribe-live")   # streams your words as you speak; empty = off
DEFAULT_VOICE = os.getenv("GEMINI_VOICE", "Aoede")
BASE = os.getenv("GEMINI_REST_BASE", "https://generativelanguage.googleapis.com/v1beta")
WS_URL = os.getenv("GEMINI_WS_URL", "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent") + "?key="
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("sahayak")
RESUME = os.getenv("GEMINI_RESUME", "1") != "0"   # 0 = never use server-side session handles; memory then comes from the transcript only
VARIANTS = BASE_VARIANTS if RESUME else [dict(v, sres=False) for v in BASE_VARIANTS]
FORCE_VARIANT = os.getenv("GEMINI_LIVE_VARIANT", "")   # 0-3: use only that session setup (see /api/live-selftest?v=N)
app = FastAPI(title="Sahayak API")

_models = None   # models this key can use, listed once on demand


async def list_models():
    global _models
    if _models is None:
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.get(f"{BASE}/models?pageSize=200", headers={"x-goog-api-key": KEY})
            _models = [(m["name"].removeprefix("models/"), m.get("supportedGenerationMethods", [])) for m in r.json().get("models", [])]
        except Exception:
            log.exception("model listing failed")
            return []
    return _models


async def live_models():
    return [n for n, ms in await list_models() if "bidiGenerateContent" in ms]


async def flash_models():
    bad = ("tts", "image", "live", "embed", "audio", "robotics", "computer", "learnlm", "gemma", "imagen")
    ok = [n for n, ms in await list_models() if "generateContent" in ms and n.startswith("gemini") and "flash" in n and not any(b in n for b in bad)]
    return sorted(ok, key=lambda n: ("preview" in n or "exp" in n, "lite" in n, n))[:5]


async def rest(body, first=None):
    """generateContent with fallback across models. Returns (response, model_used). A 200 reply with no text counts as a failure:
    thinking models can spend the whole token budget before writing anything. Every attempt is recorded in the error if all fail."""
    queue, tried, extended, attempts = list(dict.fromkeys(([first] if first else []) + [MODEL, "gemini-flash-latest"])), [], False, []
    while queue:
        model = queue.pop(0)
        tried.append(model)
        try:
            async with httpx.AsyncClient(timeout=90) as c:
                r = await c.post(f"{BASE}/models/{model}:generateContent", headers={"x-goog-api-key": KEY}, json=body)
            if r.status_code < 400:
                data = r.json()
                if extract_search(data)[0]:
                    return data, model
                cand = (data.get("candidates") or [{}])[0]
                attempts.append(f"{model}: 200 but no text (finishReason={cand.get('finishReason')})")
            else:
                attempts.append(f"{model}: {r.status_code} {r.text[:160]}")
                if r.status_code in (401, 403):
                    break
        except Exception as e:
            attempts.append(f"{model}: {type(e).__name__} {str(e)[:100]}")
        log.error("%s", attempts[-1])
        if not queue and not extended:
            extended = True
            queue += [m for m in await flash_models() if m not in tried]
    raise RuntimeError(" | ".join(attempts) or "no model available")


async def web_search(query):
    if not query:
        return {"ok": False, "error": "empty query"}
    body = {"contents": [{"role": "user", "parts": [{"text":
            f"Search the web and answer briefly and factually (under 120 words, plain text, no markdown), in the language of the query: {query}"}]}],
            "tools": [{"google_search": {}}], "generationConfig": {"maxOutputTokens": 4096}}
    t0 = time.monotonic()
    try:
        data, used = await rest(body, first=SEARCH_MODEL)
        answer, sources = extract_search(data)
        ms = int((time.monotonic() - t0) * 1000)
        log.info("web search %r answered by %s in %d ms", query, used, ms)
        return {"ok": True, "answer": answer, "sources": sources, "ms": ms} if answer else {"ok": False, "error": "no results"}
    except Exception as e:
        log.exception("web search failed")
        return {"ok": False, "error": str(e)[:200]}


async def open_upstream(prefs, handle=None, force=None, model=None):
    """Open a Live session. Returns (socket, info, errors). A stale resume handle can never block a session, and neither can a
    response-speed setting the API rejects (the same setup is retried without it before any feature is dropped)."""
    pick = FORCE_VARIANT if force is None else str(force)
    variants_all = [VARIANTS[int(pick)]] if pick.isdigit() and int(pick) < len(VARIANTS) else VARIANTS
    errs, plan, first = [], [(model or LIVE_MODEL, variants_all)], model is None   # an explicitly chosen model gets no fallbacks
    while plan:
        mdl, variants = plan.pop(0)
        for base in variants:
            tries = [base]
            if prefs.get("rt", "normal") != "normal" and base.get("rt", True):
                tries.append(dict(base, rt=False))             # the API may not know the speed setting
            if base.get("tr"):
                tries.append(dict(base, rt=False, lc=False))   # or the language hints: never lose features for either
            for v in tries:
                for h in ([handle, None] if handle and base is variants_all[0] and mdl == LIVE_MODEL else [None]):
                    ws = None
                    try:
                        ws = await websockets.connect(WS_URL + KEY, max_size=None)
                        await ws.send(json.dumps(build_setup(mdl, v, prefs, h)))
                        msg = await asyncio.wait_for(ws.recv(), 15)
                        text = msg.decode() if isinstance(msg, bytes) else msg
                        if "setupComplete" in text:
                            return ws, {"model": mdl, "resumed": bool(h), **{k: x for k, x in v.items()}}, errs
                        errs.append(f"{mdl}: {text[:200]}")
                    except Exception as e:
                        errs.append(f"{mdl} ({v['style']}{'' if v.get('rt', True) else ', no speed setting'}{'' if v.get('lc', True) else ', no language hints'}): {str(e)[:220]}")
                    if ws:
                        try:
                            await ws.close()
                        except Exception:
                            pass
        if first:   # the configured model failed: try other live models this key can use
            first = False
            plan += [(m, [variants_all[0], variants_all[-1]]) for m in [x for x in await live_models() if x != LIVE_MODEL][:2]]
    return None, None, errs


async def open_captions(prefs):
    """Best effort: a second, transcription-only session that streams what the person says word by word.
    It can never block or break the main session."""
    ws = None
    try:
        ws = await websockets.connect(WS_URL + KEY, max_size=None)
        await ws.send(json.dumps(build_caption_setup(CAPTION_MODEL, prefs)))
        msg = await asyncio.wait_for(ws.recv(), 8)
        text = msg.decode() if isinstance(msg, bytes) else msg
        if "setupComplete" in text:
            return ws
        log.warning("live captions refused: %s", text[:200])
    except Exception as e:
        log.warning("live captions unavailable: %s", str(e)[:200])
    if ws:
        try:
            await ws.close()
        except Exception:
            pass
    return None


async def _none():
    return None


@app.websocket("/ws/live")
async def live(client: WebSocket):
    await client.accept()
    if not KEY:
        await client.send_json({"proxyError": "AI is not configured. Add GEMINI_API_KEY to the backend."})
        return await client.close()
    q = client.query_params
    prefs = sanitize_prefs(q.get("v"), q.get("pace"), q.get("lang"), DEFAULT_VOICE, rt=q.get("rt"))
    (up, info, errs), cap = await asyncio.gather(open_upstream(prefs, (q.get("h") or None) if RESUME else None),
                                                 open_captions(prefs) if CAPTION_MODEL else _none())
    if not up:
        if cap:
            await cap.close()
        log.error("live setup failed: %s", errs)
        await client.send_json({"proxyError": "Could not start the live voice session. " + " | ".join(errs[-3:])})
        return await client.close()
    log.info("live session started: %s", info)
    info = dict(info, captions=bool(cap))
    await client.send_json({"setupComplete": {}, "info": info})
    batcher = AudioBatcher()
    cap_q = asyncio.Queue(maxsize=30) if cap else None

    async def to_gemini():
        try:
            while True:
                msg = await client.receive_text()
                if msg.lstrip().startswith('{"setup"'):   # the browser may not change the setup
                    continue
                await up.send(msg)
                if cap_q is not None:   # captions get their own queue: they can never hold up the main voice
                    data = audio_fast(msg)
                    piece = batcher.push(data) if data else None
                    if piece:
                        try:
                            cap_q.put_nowait(piece)
                        except asyncio.QueueFull:
                            pass   # captions fall behind: skip a little rather than delay the conversation
        except Exception:
            pass

    async def to_browser():
        why, n, timer = "", 0, TurnTimer()
        try:
            async for raw in up:
                n += 1
                ms = timer.on_message(raw)
                if ms is not None:
                    log.info("turn: first sound %d ms after Gemini decided the person had finished", ms)
                if len(raw) < 4000:   # big messages are audio; they are not logged
                    kind = short_kind(raw)
                    if kind:
                        log.info("gemini -> browser: %s", kind)
                for_browser, for_gemini = await process_upstream(raw, web_search)
                for m in for_browser:
                    await client.send_text(m)
                for m in for_gemini:
                    await up.send(m)
            why = describe_close(up)
        except Exception as e:
            why = describe_close(e)
        if why:   # tell the browser why the voice session ended instead of failing silently
            log.warning("gemini closed the session after %d messages (%s)", n, why)
            try:
                await client.send_json({"proxyNotice": f"Gemini ended the voice session ({why})"})
            except Exception:
                pass

    async def to_captions():
        try:
            while True:
                piece = await cap_q.get()
                await cap.send(json.dumps({"realtimeInput": {"audio": {"data": piece, "mimeType": "audio/pcm;rate=16000"}}}))
        except Exception:
            pass

    async def from_captions():
        try:
            async for raw in cap:
                ev = caption_event(raw)
                if ev:
                    await client.send_text(json.dumps({"caption": ev}, ensure_ascii=False))
        except Exception:
            pass
        try:
            await client.send_text('{"captionsOff": true}')   # the browser then falls back to the main session's own transcript
        except Exception:
            pass

    cap_tasks = [asyncio.create_task(from_captions()), asyncio.create_task(to_captions())] if cap else []
    tasks = [asyncio.create_task(to_gemini()), asyncio.create_task(to_browser())]
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for t in tasks + cap_tasks:
        t.cancel()
    await asyncio.gather(*tasks, *cap_tasks, return_exceptions=True)
    try:
        if cap:
            await cap.close()
        await up.close()
        await client.close()
    except Exception:
        pass


class FileIn(BaseModel):
    name: str
    mime: str
    data: str   # base64


@app.post("/api/file")
async def read_file(b: FileIn):
    if not KEY:
        return {"configured": False}
    prompt = ("Describe this file for a voice assistant that is helping an elderly person. Say what kind of document or page it is, "
              "then list ALL important details: form fields and what each asks for, instructions, names, dates, amounts, deadlines, "
              "warnings. Plain text, no markdown, at most 350 words, in the file's own language.")
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}, {"inline_data": {"mime_type": b.mime, "data": b.data}}]}],
            "generationConfig": {"maxOutputTokens": 8192}}
    try:
        data, model = await rest(body)
        log.info("file %s (%s, %d KB base64) read by %s", b.name, b.mime, len(b.data) // 1024, model)
        return {"configured": True, "summary": extract_search(data)[0]}
    except Exception as e:
        log.error("file %s could not be read: %s", b.name, e)
        return {"configured": True, "error": "file_failed", "detail": str(e)[:400]}


@app.get("/api/file-selftest")
async def file_selftest():
    """Open http://localhost:8000/api/file-selftest : sends a tiny text file through the same path and shows every attempt."""
    import base64
    if not KEY:
        return {"ok": False, "problem": "GEMINI_API_KEY is empty in the backend"}
    body = {"contents": [{"role": "user", "parts": [{"text": "Summarise this file in one sentence."},
            {"inline_data": {"mime_type": "text/plain", "data": base64.b64encode(b"Electricity bill: 1240 rupees, due 5 December.").decode()}}]}],
            "generationConfig": {"maxOutputTokens": 8192}}
    try:
        data, model = await rest(body)
        return {"ok": True, "model_used": model, "summary": extract_search(data)[0]}
    except Exception as e:
        return {"ok": False, "problem": str(e)}


@app.get("/api/health")
def health():
    return {"ok": True, "ai_configured": bool(KEY), "live_model": LIVE_MODEL if KEY else None}


async def probe(ws, text, seconds=20):
    out, t0 = new_probe(), time.monotonic()
    await ws.send(json.dumps({"realtimeInput": {"text": text}}))
    try:
        while not out["turn_complete"]:
            left = seconds - (time.monotonic() - t0)
            if left <= 0:
                out["timeout"] = True
                break
            raw = await asyncio.wait_for(ws.recv(), left)
            summarize_server_message(json.loads(raw), out, int((time.monotonic() - t0) * 1000))
    except asyncio.TimeoutError:
        out["timeout"] = True
    except Exception as e:
        out["closed"] = describe_close(e) or str(e)[:200]
    out["total_ms"] = int((time.monotonic() - t0) * 1000)
    return out


@app.get("/api/live-selftest")
async def live_selftest(v: int = -1):
    """Open http://localhost:8000/api/live-selftest : starts a real voice session, asks Gemini to say hello, and reports
    what came back and how fast. Add ?v=0..3 to test one particular session setup."""
    if not KEY:
        return {"ok": False, "problem": "GEMINI_API_KEY is empty in the backend"}
    ws, info, errs = await open_upstream(sanitize_prefs(default_voice=DEFAULT_VOICE), force=None if v < 0 else v)
    if not ws:
        return {"ok": False, "configured_model": LIVE_MODEL, "errors": errs, "available_live_models": await live_models()}
    try:
        res = await probe(ws, "Say hello in one short sentence.")
    finally:
        await ws.close()
    if res["audio_chunks"]:
        verdict = f"OK: Gemini answered with voice after {res['first_audio_ms']} ms"
    elif res["transcript"]:
        verdict = "Gemini answered with text only (no audio)"
    else:
        verdict = "PROBLEM: session started but Gemini gave no answer. " + (res["closed"] or "It stayed silent (timeout).")
    return {"ok": bool(res["audio_chunks"]), "verdict": verdict, "session": info, "probe": res, "earlier_failures": errs}


@app.get("/api/live-benchmark")
async def live_benchmark(limit: int = 5):
    """Open http://localhost:8000/api/live-benchmark : times the first spoken reply of each live model your key can use,
    so the fastest one can be chosen with data (set it as GEMINI_LIVE_MODEL). Takes up to a minute."""
    if not KEY:
        return {"ok": False, "problem": "GEMINI_API_KEY is empty in the backend"}
    rows = []
    for m in (await live_models())[: max(1, limit)]:
        t0 = time.monotonic()
        ws, info, errs = await open_upstream(sanitize_prefs(default_voice=DEFAULT_VOICE), model=m, force=1)
        if not ws:
            rows.append({"model": m, "ok": False, "problem": (errs[-1] if errs else "could not start")[:200]})
            continue
        try:
            res = await probe(ws, "Say hello in one short sentence.", 15)
        finally:
            await ws.close()
        rows.append({"model": m, "ok": bool(res["audio_chunks"]), "first_audio_ms": res["first_audio_ms"],
                     "setup_ms": int((time.monotonic() - t0) * 1000) - res["total_ms"], "problem": "" if res["audio_chunks"] else (res["closed"] or "no reply")})
    good = sorted([r for r in rows if r["ok"] and r["first_audio_ms"] is not None], key=lambda r: r["first_audio_ms"])
    return {"fastest": good[0]["model"] if good else None, "results": rows,
            "hint": f"Set GEMINI_LIVE_MODEL={good[0]['model']} in .env and restart the backend." if good else "No model answered."}


@app.get("/api/captions-selftest")
async def captions_selftest():
    """Open http://localhost:8000/api/captions-selftest : checks that the live-captions (transcription) session can start."""
    if not KEY:
        return {"ok": False, "problem": "GEMINI_API_KEY is empty in the backend"}
    if not CAPTION_MODEL:
        return {"ok": False, "problem": "GEMINI_CAPTION_MODEL is empty: live captions are switched off"}
    ws = await open_captions(sanitize_prefs(default_voice=DEFAULT_VOICE))
    if ws:
        await ws.close()
    return {"ok": bool(ws), "model": CAPTION_MODEL, "note": "ready: your words appear as you speak" if ws else "could not start; see the backend log line 'live captions'"}


def mount_frontend(application, directory):
    """Single-service deployment: serve the built web app from this same server, so the page, the API and the
    voice WebSocket share one address (no second service to reach, no CORS). Does nothing when there is no build."""
    if not Path(directory).is_dir():
        return False
    from fastapi.staticfiles import StaticFiles
    application.mount("/", StaticFiles(directory=str(directory), html=True), name="web")
    return True


mount_frontend(app, Path(__file__).parent / "static")   # last, so every API and WebSocket route above is matched first
