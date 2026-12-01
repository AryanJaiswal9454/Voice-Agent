"""Drives main.live() end to end with stand-in fastapi/httpx/websockets objects (they are not needed to run this test)."""
import asyncio, base64, importlib, json, os, sys, types, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["GEMINI_API_KEY"] = "test-key"

for name in ("fastapi", "httpx", "websockets", "pydantic"):
    try:
        importlib.import_module(name)
    except ImportError:
        mod = types.ModuleType(name); sys.modules[name] = mod
        if name == "fastapi":
            class FastAPI:
                def __init__(self, *a, **k): pass
                def _d(self, *a, **k): return lambda f: f
                get = post = websocket = _d
            mod.FastAPI, mod.WebSocket = FastAPI, object
        if name == "pydantic":
            mod.BaseModel = object
        if name == "websockets":
            mod.connect = None

import main  # noqa: E402
REAL_OPEN, REAL_SEARCH = main.open_upstream, main.web_search
main.CAPTION_MODEL = ""   # captions are tested separately below   # other tests replace these; Setup puts the real one back


class FakeClient:
    def __init__(self, query):
        self.query_params, self.sent, self.closed = query, [], False
        self._in = asyncio.Queue()
    async def accept(self): pass
    async def send_json(self, o): self.sent.append(json.dumps(o))
    async def send_text(self, t): self.sent.append(t)
    async def receive_text(self):
        item = await self._in.get()
        if item is None: raise RuntimeError("disconnect")
        return item
    async def close(self): self.closed = True


class FakeUp:
    def __init__(self, scripted):
        self.scripted, self.sent, self.closed = scripted, [], False
        self.done = asyncio.Event()
    async def send(self, m): self.sent.append(m)
    async def close(self): self.closed = True; self.done.set()
    def __aiter__(self): return self._gen()
    async def _gen(self):
        for m in self.scripted:
            await asyncio.sleep(0.01); yield m
        await self.done.wait()


class Proxy(unittest.TestCase):
    def run_session(self, query, scripted, client_msgs, up=None):
        calls = {}
        async def fake_open(prefs, handle=None):
            calls["prefs"], calls["handle"] = prefs, handle
            return self.up, {"model": "m"}, []
        async def fake_search(q):
            calls.setdefault("searches", []).append(q)
            return {"ok": True, "answer": "Answer for " + q, "sources": [{"title": "T", "uri": "https://t"}]}
        self.up = up or FakeUp(scripted)
        client = FakeClient(query)
        main.open_upstream, main.web_search = fake_open, fake_search
        async def go():
            task = asyncio.create_task(main.live(client))
            for m in client_msgs: await client._in.put(m)
            await asyncio.sleep(0.2)
            await client._in.put(None)
            await asyncio.wait_for(task, 3)
        asyncio.run(go())
        return client, self.up, calls

    def test_relay_tool_call_and_cleanup(self):
        tool = json.dumps({"toolCall": {"functionCalls": [{"id": "z", "name": "web_search", "args": {"query": "weather Pune"}}]}})
        audio = json.dumps({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": "AAAA"}}]}}})
        client, up, calls = self.run_session(
            {"v": "Puck", "pace": "slow", "lang": "hi", "rt": "quick", "h": "H1"}, [audio, tool.encode()],
            ['{"realtimeInput":{"text":"hello"}}', '{"setup":{"model":"evil"}}'])
        self.assertEqual(calls["prefs"], {"voice": "Puck", "pace": "slow", "lang": "hi", "rt": "quick"})
        self.assertEqual(calls["handle"], "H1")
        self.assertEqual(calls["searches"], ["weather Pune"])
        self.assertEqual(json.loads(client.sent[0])["setupComplete"], {})
        self.assertIn(audio, client.sent)                                   # audio relayed untouched
        card = [json.loads(m) for m in client.sent if "searchResults" in m][0]["searchResults"]
        self.assertEqual((card["query"], card["answer"]), ("weather Pune", "Answer for weather Pune"))
        self.assertFalse(any("toolCall" in m for m in client.sent))         # tool call never reaches the browser
        self.assertIn('{"realtimeInput":{"text":"hello"}}', up.sent)        # browser input reaches Gemini
        self.assertFalse(any('"evil"' in m for m in up.sent))               # browser cannot rewrite the setup
        tr = [json.loads(m) for m in up.sent if "toolResponse" in m][0]["toolResponse"]["functionResponses"][0]
        self.assertEqual((tr["id"], tr["name"]), ("z", "web_search"))
        self.assertTrue(up.closed and client.closed)                        # both sides closed after disconnect

    def test_invalid_preferences_fall_back(self):
        _, _, calls = self.run_session({"v": "<script>", "pace": "x", "lang": "zz"}, [], [])
        self.assertEqual(calls["prefs"], {"voice": "Aoede", "pace": "normal", "lang": "auto", "rt": "normal"})
        self.assertIsNone(calls["handle"])

    def test_gemini_hangup_reason_reaches_browser(self):
        class Closing(FakeUp):
            close_code, close_reason = 1007, "invalid field"
            async def _gen(self):
                await asyncio.sleep(0.01)
                return
                yield
        up = Closing([])
        client, _, _ = self.run_session({}, [], [], up=up)
        notes = [json.loads(m)["proxyNotice"] for m in client.sent if "proxyNotice" in m]
        self.assertEqual(len(notes), 1)
        self.assertIn("code 1007: invalid field", notes[0])


class FakeResp:
    def __init__(self, status, body): self.status_code, self._b, self.text = status, body, json.dumps(body)
    def json(self): return self._b


class FakeHTTPX:
    """Replies per model name, so the fallback order can be checked."""
    def __init__(self, replies): self.replies, self.calls = replies, []
    def AsyncClient(self, **k):
        outer = self
        class C:
            async def __aenter__(s): return s
            async def __aexit__(s, *a): return False
            async def post(s, url, headers=None, json=None):
                model = url.split("/models/")[1].split(":")[0]
                outer.calls.append(model)
                return outer.replies[model]
        return C()


def text_reply(t): return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": t}]}}]})
def empty_reply(): return FakeResp(200, {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]})


class Fallback(unittest.TestCase):
    def setUp(self):
        main._models = []          # no model listing in tests
        main.MODEL = "primary"

    def test_empty_200_falls_back_to_next_model(self):
        main.httpx = FakeHTTPX({"primary": empty_reply(), "gemini-flash-latest": text_reply("Electricity bill")})
        data, model = asyncio.run(main.rest({"contents": []}))
        self.assertEqual((model, main.httpx.calls), ("gemini-flash-latest", ["primary", "gemini-flash-latest"]))

    def test_overload_falls_back(self):
        main.httpx = FakeHTTPX({"primary": FakeResp(503, {"error": "busy"}), "gemini-flash-latest": text_reply("ok")})
        self.assertEqual(asyncio.run(main.rest({}))[1], "gemini-flash-latest")

    def test_failure_lists_every_attempt(self):
        main.httpx = FakeHTTPX({"primary": empty_reply(), "gemini-flash-latest": FakeResp(429, {"error": "quota"})})
        with self.assertRaises(RuntimeError) as cm:
            asyncio.run(main.rest({}))
        msg = str(cm.exception)
        self.assertIn("primary: 200 but no text (finishReason=MAX_TOKENS)", msg)
        self.assertIn("gemini-flash-latest: 429", msg)

    def test_preferred_fast_model_is_tried_first(self):
        main.httpx = FakeHTTPX({"lite": text_reply("fast answer"), "primary": text_reply("slow answer")})
        data, model = asyncio.run(main.rest({}, first="lite"))
        self.assertEqual((model, main.httpx.calls), ("lite", ["lite"]))

    def test_bad_key_stops_at_once(self):
        main.httpx = FakeHTTPX({"primary": FakeResp(403, {"error": "key"})})
        with self.assertRaises(RuntimeError):
            asyncio.run(main.rest({}))
        self.assertEqual(main.httpx.calls, ["primary"])


class FakeCap(FakeUp):
    """Stand-in for the transcription session."""
    async def _gen(self):
        for m in self.scripted:
            await asyncio.sleep(0.05); yield m
        await self.done.wait()


class LiveCaptions(unittest.TestCase):
    def test_audio_is_batched_to_the_caption_session_and_captions_reach_the_browser(self):
        cap = FakeCap(['{"serverContent":{"interimInputTranscription":{"text":"my na"}}}', '{"serverContent":{"inputTranscription":{"text":"my name is Asha"}}}', '{"usageMetadata":{}}'])
        piece = base64.b64encode(b"\0" * 1280).decode()
        msg = json.dumps({"realtimeInput": {"audio": {"data": piece, "mimeType": "audio/pcm;rate=16000"}}})
        async def fake_cap(prefs): return cap
        async def fake_open(prefs, handle=None, force=None, model=None): return FakeUp([]), {"model": "m"}, []
        main.CAPTION_MODEL, main.open_captions, main.open_upstream = "x", fake_cap, fake_open
        client = FakeClient({})
        async def go():
            task = asyncio.create_task(main.live(client))
            for _ in range(6): await client._in.put(msg)          # 6 x 40 ms of audio
            await asyncio.sleep(0.4)
            await client._in.put(None)
            await asyncio.wait_for(task, 3)
        asyncio.run(go())
        main.CAPTION_MODEL = ""
        self.assertTrue(json.loads(client.sent[0])["info"]["captions"])
        caps = [json.loads(m)["caption"] for m in client.sent if '"caption"' in m]
        self.assertEqual(caps, [{"text": "my na", "final": False}, {"text": "my name is Asha", "final": True}])
        self.assertEqual(len(cap.sent), 2)                          # 6 chunks became 2 pieces of ~100+ ms
        self.assertTrue(cap.closed)

    def test_session_works_without_captions(self):
        async def fake_cap(prefs): return None
        async def fake_open(prefs, handle=None, force=None, model=None): return FakeUp([]), {"model": "m"}, []
        main.CAPTION_MODEL, main.open_captions, main.open_upstream = "x", fake_cap, fake_open
        client = FakeClient({})
        async def go():
            task = asyncio.create_task(main.live(client)); await asyncio.sleep(0.1); await client._in.put(None); await asyncio.wait_for(task, 3)
        asyncio.run(go())
        main.CAPTION_MODEL = ""
        self.assertFalse(json.loads(client.sent[0])["info"]["captions"])


class FakeSock:
    """Accepts a session setup unless it contains a field named in `reject`."""
    def __init__(self, reject, log): self.reject, self.log, self.sent = reject, log, None
    async def send(self, m): self.sent = m
    async def recv(self):
        if self.reject and self.reject in self.sent: raise RuntimeError("1007 unknown field")
        return '{"setupComplete":{}}'
    async def close(self): pass


class Setup(unittest.TestCase):
    def open(self, prefs, reject):
        log = []
        async def connect(url, **k): log.append(url); return FakeSock(reject, log)
        main.websockets = types.SimpleNamespace(connect=connect)
        main._models = []
        main.open_upstream = REAL_OPEN
        return asyncio.run(main.open_upstream(prefs)), log

    def test_rejected_speed_setting_does_not_cost_features(self):
        prefs = {"voice": "Aoede", "pace": "normal", "lang": "auto", "rt": "quick"}
        (ws, info, errs), log = self.open(prefs, reject="realtimeInputConfig")
        self.assertIsNotNone(ws)
        self.assertEqual((info["tools"], info["rt"]), ("fn", False))      # still the full-feature setup, only without the speed setting
        self.assertEqual(len(errs), 1)
        self.assertEqual(len(log), 2)

    def test_rejected_language_hints_do_not_cost_features(self):
        prefs = {"voice": "Aoede", "pace": "normal", "lang": "auto", "rt": "normal"}
        (ws, info, errs), log = self.open(prefs, reject="languageCodes")
        self.assertIsNotNone(ws)
        self.assertEqual((info["tools"], info["lc"]), ("fn", False))
        self.assertEqual(len(log), 2)

    def test_normal_speed_is_accepted_first_time(self):
        prefs = {"voice": "Aoede", "pace": "normal", "lang": "auto", "rt": "normal"}
        (ws, info, errs), log = self.open(prefs, reject=None)
        self.assertEqual((len(log), errs, info["compress"]), (1, [], "small"))


class Benchmark(unittest.TestCase):
    def test_fastest_model_is_reported(self):
        times = {"slow-live": 2400, "fast-live": 900}
        async def models(): return ["slow-live", "fast-live", "broken-live"]
        async def fake_open(prefs, handle=None, force=None, model=None):
            return (FakeSock(None, []) if model != "broken-live" else None), {"model": model}, ["broken-live: nope"]
        async def fake_probe(ws, text, seconds=20):
            return {"audio_chunks": 3, "first_audio_ms": times[ws.model], "total_ms": 3000, "closed": ""}
        orig = FakeSock.__init__
        main.live_models, main.open_upstream, main.probe = models, fake_open, fake_probe
        class S(FakeSock):
            model = None
        async def fake_open2(prefs, handle=None, force=None, model=None):
            if model == "broken-live": return None, None, ["broken-live: nope"]
            s = S(None, []); s.model = model; return s, {"model": model}, []
        main.open_upstream = fake_open2
        out = asyncio.run(main.live_benchmark(limit=5))
        self.assertEqual(out["fastest"], "fast-live")
        self.assertEqual([r["model"] for r in out["results"]], ["slow-live", "fast-live", "broken-live"])
        self.assertFalse(out["results"][2]["ok"])
        self.assertIn("GEMINI_LIVE_MODEL=fast-live", out["hint"])


class Frontend(unittest.TestCase):
    def test_web_app_is_served_only_when_it_was_built(self):
        import tempfile
        saved = sys.modules.get("fastapi.staticfiles")
        mod = types.ModuleType("fastapi.staticfiles")
        class StaticFiles:
            def __init__(self, directory, html=False): self.directory, self.html = directory, html
        mod.StaticFiles = StaticFiles
        sys.modules["fastapi.staticfiles"] = mod
        class App:
            def __init__(self): self.mounts = []
            def mount(self, path, app, name=None): self.mounts.append((path, app, name))
        try:
            a = App()
            self.assertFalse(main.mount_frontend(a, "/no/such/folder"))
            self.assertEqual(a.mounts, [])
            with tempfile.TemporaryDirectory() as d:
                self.assertTrue(main.mount_frontend(a, d))
            path, files, name = a.mounts[0]
            self.assertEqual((path, files.html, name), ("/", True, "web"))
        finally:
            if saved is None: sys.modules.pop("fastapi.staticfiles", None)
            else: sys.modules["fastapi.staticfiles"] = saved

    def test_it_is_mounted_after_all_routes(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "main.py"), encoding="utf-8").read()
        self.assertGreater(src.rindex("mount_frontend(app"), src.rindex("@app."))


if __name__ == "__main__":
    unittest.main()
