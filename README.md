# Sahayak: a voice-first helper for people new to smartphones

> Don't make people learn the app. Make the app understandable to them.

Sahayak is a real-time voice assistant for elderly people, first-time smartphone users and anyone who struggles with
English-heavy interfaces. It opens by talking, listens in any Indian language, guides step by step, can look at a shared
screen, camera or document, and searches the web when asked. Built for the Scaler × Wispr Flow "India Runs on Voice" hackathon
(everyday access).

## What it does
| Feature | How |
|---|---|
| Wakes up and speaks first | Short welcome with her name (Sahayak) and one question: what would you like me to do? In your chosen language, or Hindi + English, then follows the language you answer in |
| Natural conversation | One continuous voice stream; interrupt Sahayak at any moment and she stops at once |
| Any language | Language is detected from speech; can also be fixed in Settings (13 Indian languages) |
| Guides, does not just answer | One small step at a time, waits for "done", checks understanding |
| Sees what you see | Screen share (computers), live camera (phones), or a photo/PDF of a page or document |
| Search the web by voice | "Search the web for trains from Banaras to Mumbai": results appear as a card with source links |
| Session memory | Remembers the current conversation (also across reconnects and voice changes). Pressing **End** or closing the page forgets everything |
| Settings | Voice (female and male), pace, language, light / dark / high-contrast theme, accent colour, text size, auto-start, keep-awake, memory |
| Live captions | Your words appear while you are still speaking (a streaming speech-to-text session with Indian-language hints, so Indian English is never mistaken for Spanish or German) |
| Walks you through a task | While your screen is shared she gives one step, watches, and when the screen changes and settles she looks again and tells you the next step (type your message, press Send, wait for the answer) by herself (switch in Settings; at most one update per 7 s, 6 per minute) |
| Phone ready | Installable app (PWA), phone layout, wake lock, camera instead of screen share |

## Architecture
```
Browser (React)  <--WebSocket-->  FastAPI backend  <--WebSocket-->  Gemini Live API (native audio)
 mic -> 16 kHz PCM ----------------> relay ------------------------> speech in, any language
 speaker <- 24 kHz PCM <------------ relay <------------------------ speech out, interruption events
 search card <-- searchResults <---- answers the web_search tool call (Gemini + Google Search grounding)
 camera/screen: 1 JPEG per second -> relay -> model            files: /api/file -> text summary -> model
```
The API key stays on the server. The browser cannot change the model setup (the proxy drops any `setup` message it sends).

## Run it
```
cp .env.example .env        # add GEMINI_API_KEY
cd backend  && pip install -r requirements.txt && python -m uvicorn main:app --reload --port 8000
cd frontend && npm install && npm run dev          # http://localhost:5173 (Chrome or Edge)
```
Docker (one container, the same image Render builds): `docker compose up --build`, open http://localhost:8080.
Check the voice connection at http://localhost:8000/api/live-selftest. It starts a real session, asks Gemini to say hello, and reports
whether Gemini answered and how many milliseconds the first sound took. Add `?v=0` to `?v=4` to test one particular session setup, and set
`GEMINI_LIVE_VARIANT` in `.env` to use only the one that works. If your Live model name differs, set `GEMINI_LIVE_MODEL`.
Captions: http://localhost:8000/api/captions-selftest checks that the live-captions session can start (model `GEMINI_CAPTION_MODEL`, empty = off).
Files: http://localhost:8000/api/file-selftest sends a tiny file through the same path and lists every model attempt.
If the voice sometimes changes character after a reconnect, set `GEMINI_RESUME=0` in `.env` (memory then comes only from the transcript).
In the app, Settings > Diagnostics shows the model, the session setup, the last reply time and any message from the server.

### Deploy on Render (one service)
The root `Dockerfile` builds the web app and the server into one container that serves the page, the API and the voice WebSocket from one address, so there is no second service to reach.
1. Delete any old separate frontend and backend services. The free plan gives 750 hours a month shared by all free services; two always-on services use them up.
2. Render > New > Web Service > connect the GitHub repo > Runtime **Docker** (Dockerfile path `./Dockerfile`, context `.`). Or use New > Blueprint, which reads `render.yaml`.
3. Environment: `GEMINI_API_KEY` (required), optionally `GEMINI_LIVE_MODEL`, `GEMINI_MODEL`, `GEMINI_VOICE`.
4. Advanced > Health Check Path: `/api/health`. Deploy.
5. Check `https://<name>.onrender.com/api/health`, then `/api/live-selftest`, then open the main address.
Free services sleep after 15 minutes without traffic and take about a minute to wake. Open the page two minutes before a demo, ping `/api/health` every 5 minutes with a free uptime monitor, or choose the Starter plan, which never sleeps.

### On a phone
Microphone and camera need https. Run both servers, then `cloudflared tunnel --url http://localhost:5173` (or ngrok) and open the https link.
In Chrome choose *Install app*; it then opens full screen like an app. Browsers on phones cannot share the screen, so Sahayak uses the camera or a photo.

## Speed
Pick the fastest live model for your key with data: open http://localhost:8000/api/live-benchmark (up to a minute). It times the first spoken reply of every live model the key can use and tells you which `GEMINI_LIVE_MODEL` to set.
Typical causes of slow answers, and what Sahayak does about each:
- **Waiting to be sure you finished** — Settings > Response speed (Quick / Balanced / Patient); background noise is sent as silence so Gemini can tell sooner when you stop (Settings > Filter background noise).
- **A long conversation to re-read** — the voice session folds old turns away early; the camera or screen sends one picture when you start talking, not a stream.
- **Web search** — answered by a fast model first (`GEMINI_SEARCH_MODEL`), and the card shows how long it took.
- **Short replies** — Sahayak is told to answer in one or two short sentences; a long answer feels like a slow one.
- **Where the server is** — every spoken word travels browser, then your server, then Gemini, and back. A server on another continent adds a delay to every answer. For users in India create the Render service in the **Singapore** region (the region cannot be changed later; create a new service).
- **Find out where the delay is** — Settings > Diagnostics > *Run speed test* measures the network to your server and the server-to-Gemini time, and says in plain words which one is slow. The server log also prints `turn: first sound N ms after Gemini decided the person had finished` for every turn.
- **Measure it** — Settings > Diagnostics shows the server's own speech detection (how long it waited to decide you had finished) and "Since you stopped speaking": the delay you actually feel.

## Tests
```
cd backend  && python -m unittest discover -s tests     # 50 tests: settings validation, session setup, search tool handling, WebSocket relay
cd frontend && npm test                                  # 24 tests: settings, session memory, transcript, labels, colour contrast, noise gate, screen watcher
```
Also verified in headless Chrome with a fake microphone against a simulated server: auto-start, greeting first, voice/pace/language
reach the server, memory survives a voice change and a page reload, search card, file and camera sharing, End clears memory,
auto-start off, themes, and a 390 px phone layout with no overflow.

## Honest status
- **Implemented and tested here:** everything in the table above, against a simulated Gemini server.
- **Needs your key to confirm:** the live conversation with real Gemini. The Live API is a preview service, so model and field names can change; the backend tries alternatives and `/api/live-selftest` reports what Gemini rejected.
- **Not possible from a web app:** clicking or typing inside other apps, a "Hey Sahayak" wake word while the app is closed (browsers do not allow secret background listening), screen sharing on phones. The next step for these is a native Android app with an accessibility service.
- Voice gender is not labelled by Google; the female / male grouping is how the voices are commonly heard. Listen and choose.
- Never share OTPs, PINs or passwords with anyone; Sahayak says so.
