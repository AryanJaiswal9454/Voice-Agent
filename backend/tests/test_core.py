import asyncio, json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from livecore import VARIANTS, VOICES, build_setup, build_system, extract_search, process_upstream, sanitize_prefs


class Prefs(unittest.TestCase):
    def test_rejects_unknown_values(self):
        p = sanitize_prefs('x"}, "evil": {', "warp", "klingon")
        self.assertEqual(p, {"voice": "Aoede", "pace": "normal", "lang": "auto", "rt": "normal"})

    def test_accepts_valid_values(self):
        self.assertEqual(sanitize_prefs("Puck", "slow", "bn", rt="quick"), {"voice": "Puck", "pace": "slow", "lang": "bn", "rt": "quick"})
        self.assertEqual(sanitize_prefs(rt="<x>")["rt"], "normal")

    def test_every_offered_voice_is_accepted(self):
        for v in VOICES:
            self.assertEqual(sanitize_prefs(v)["voice"], v)

    def test_system_prompt_reflects_prefs(self):
        s = build_system({"voice": "Aoede", "pace": "slow", "lang": "ta", "rt": "normal"})
        self.assertIn("slowly", s)
        self.assertIn("Tamil", s)
        self.assertNotIn("LANGUAGE PREFERENCE", build_system({"voice": "Aoede", "pace": "normal", "lang": "auto", "rt": "normal"}))


class Setup(unittest.TestCase):
    prefs = {"voice": "Kore", "pace": "normal", "lang": "auto", "rt": "normal"}

    def test_primary_variant(self):
        s = build_setup("m", VARIANTS[0], self.prefs)["setup"]
        self.assertEqual(s["model"], "models/m")
        self.assertEqual(s["generationConfig"]["responseModalities"], ["AUDIO"])
        self.assertEqual(s["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], "Kore")
        self.assertEqual(s["tools"][0]["functionDeclarations"][0]["name"], "web_search")
        self.assertEqual(s["sessionResumption"], {})
        self.assertIn("inputAudioTranscription", s)
        self.assertEqual(s["contextWindowCompression"], {"triggerTokens": 24000, "slidingWindow": {"targetTokens": 12000}})
        self.assertNotIn("realtimeInputConfig", s)

    def test_default_compression_variant(self):
        self.assertEqual(build_setup("m", VARIANTS[1], self.prefs)["setup"]["contextWindowCompression"], {"slidingWindow": {}})

    def test_handle_is_passed_for_resumption(self):
        s = build_setup("m", VARIANTS[0], self.prefs, handle="abc")["setup"]
        self.assertEqual(s["sessionResumption"], {"handle": "abc"})

    def test_top_level_style_variant(self):
        s = build_setup("m", VARIANTS[2], self.prefs)["setup"]
        self.assertEqual(s["responseModalities"], ["AUDIO"])
        self.assertNotIn("generationConfig", s)
        self.assertIn("speechConfig", s)

    def test_builtin_search_variant(self):
        self.assertEqual(build_setup("m", VARIANTS[3], self.prefs)["setup"]["tools"], [{"googleSearch": {}}])

    def test_minimal_variant_has_no_optional_fields(self):
        p = dict(self.prefs, rt="quick")
        s = build_setup("m", VARIANTS[4], p)["setup"]
        for k in ("tools", "inputAudioTranscription", "contextWindowCompression", "sessionResumption", "realtimeInputConfig"):
            self.assertNotIn(k, s)
        self.assertNotIn("speechConfig", s["generationConfig"])

    def test_response_speed_setting(self):
        quick = build_setup("m", VARIANTS[0], dict(self.prefs, rt="quick"))["setup"]["realtimeInputConfig"]["automaticActivityDetection"]
        patient = build_setup("m", VARIANTS[0], dict(self.prefs, rt="patient"))["setup"]["realtimeInputConfig"]["automaticActivityDetection"]
        self.assertEqual((quick["endOfSpeechSensitivity"], quick["silenceDurationMs"]), ("END_SENSITIVITY_HIGH", 400))
        self.assertEqual((patient["endOfSpeechSensitivity"], patient["silenceDurationMs"]), ("END_SENSITIVITY_LOW", 1500))

    def test_json_serialisable(self):
        for v in VARIANTS:
            for rt in ("normal", "quick", "patient"):
                json.dumps(build_setup("m", v, dict(self.prefs, rt=rt), "h"), ensure_ascii=False)


class Search(unittest.TestCase):
    def test_extract_search(self):
        resp = {"candidates": [{"content": {"parts": [{"text": "**Rajdhani** leaves at 5."}]},
                                "groundingMetadata": {"groundingChunks": [
                                    {"web": {"uri": "https://a", "title": "A"}}, {"web": {"uri": "https://a", "title": "dup"}},
                                    {"web": {"uri": "https://b"}}, {"other": 1}]}}]}
        text, src = extract_search(resp)
        self.assertEqual(text, "Rajdhani leaves at 5.")
        self.assertEqual(src, [{"title": "A", "uri": "https://a"}, {"title": "https://b", "uri": "https://b"}])

    def test_extract_search_empty(self):
        self.assertEqual(extract_search({}), ("", []))

    def test_non_tool_message_passes_through(self):
        async def never(_): raise AssertionError("search must not run")
        out, back = asyncio.run(process_upstream(b'{"serverContent":{"turnComplete":true}}', never))
        self.assertEqual(out, ['{"serverContent":{"turnComplete":true}}'])
        self.assertEqual(back, [])

    def test_text_mentioning_toolcall_is_not_a_tool_call(self):
        async def never(_): raise AssertionError
        raw = json.dumps({"serverContent": {"outputTranscription": {"text": "toolCall"}}})
        out, back = asyncio.run(process_upstream(raw, never))
        self.assertEqual((out, back), ([raw], []))

    def test_tool_call_success(self):
        seen = []
        async def search(q):
            seen.append(q)
            return {"ok": True, "answer": "Trains: A, B", "sources": [{"title": "IRCTC", "uri": "https://irctc"}], "ms": 2300}
        raw = json.dumps({"toolCall": {"functionCalls": [{"id": "c1", "name": "web_search", "args": {"query": " trains Varanasi to Mumbai "}}]}})
        out, back = asyncio.run(process_upstream(raw, search))
        self.assertEqual(seen, ["trains Varanasi to Mumbai"])
        card = json.loads(out[0])["searchResults"]
        self.assertEqual(card["query"], "trains Varanasi to Mumbai")
        self.assertEqual(card["sources"][0]["uri"], "https://irctc")
        self.assertEqual(card["ms"], 2300)
        resp = json.loads(back[0])["toolResponse"]["functionResponses"][0]
        self.assertEqual((resp["id"], resp["name"]), ("c1", "web_search"))
        self.assertEqual(resp["response"]["result"]["answer"], "Trains: A, B")

    def test_tool_call_failure_is_reported_honestly(self):
        async def search(q): return {"ok": False, "error": "quota"}
        raw = json.dumps({"toolCall": {"functionCalls": [{"id": "c2", "name": "web_search", "args": {"query": "x"}}]}})
        out, back = asyncio.run(process_upstream(raw, search))
        self.assertEqual(out, [])                       # no card for a failed search
        self.assertEqual(json.loads(back[0])["toolResponse"]["functionResponses"][0]["response"], {"error": "quota"})

    def test_unknown_tool_is_refused(self):
        async def never(_): raise AssertionError
        raw = json.dumps({"toolCall": {"functionCalls": [{"id": "c3", "name": "delete_everything", "args": {}}]}})
        out, back = asyncio.run(process_upstream(raw, never))
        self.assertEqual(json.loads(back[0])["toolResponse"]["functionResponses"][0]["response"], {"error": "unknown tool"})


if __name__ == "__main__":
    unittest.main()


class Diagnostics(unittest.TestCase):
    def test_greeting_rules_have_no_example_tasks(self):
        from livecore import LIVE_SYSTEM
        self.assertNotIn("reading a letter", LIVE_SYSTEM)
        self.assertIn("Do not suggest or list example tasks", LIVE_SYSTEM)

    def test_describe_close_variants(self):
        from livecore import describe_close
        class Rcvd: code, reason = 1007, "bad field"
        class Exc: rcvd = Rcvd()
        class Old: code, reason = 1011, "internal"
        class Sock: close_code, close_reason = 1000, "done"
        self.assertEqual(describe_close(Exc()), "code 1007: bad field")
        self.assertEqual(describe_close(Old()), "code 1011: internal")
        self.assertEqual(describe_close(Sock()), "code 1000: done")
        self.assertEqual(describe_close(ValueError("x")), "")

    def test_probe_summary(self):
        from livecore import new_probe, summarize_server_message
        out = new_probe()
        summarize_server_message({"setupComplete": {}}, out, 10)
        summarize_server_message({"serverContent": {"outputTranscription": {"text": "Hel"}}}, out, 400)
        summarize_server_message({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": "AA"}}]}}}, out, 450)
        summarize_server_message({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": "BB"}}]}, "outputTranscription": {"text": "lo"}, "turnComplete": True}}, out, 900)
        self.assertEqual((out["audio_chunks"], out["first_audio_ms"], out["transcript"], out["turn_complete"]), (2, 450, "Hello", True))
        self.assertEqual(out["kinds"], {"setupComplete": 1, "serverContent": 3})


class Logging(unittest.TestCase):
    def test_short_kind(self):
        from livecore import short_kind
        self.assertEqual(short_kind('{}'), "")
        self.assertEqual(short_kind('{"serverContent":{}}'), "")
        self.assertEqual(short_kind('{"serverContent":{"modelTurn":{},"outputTranscription":{"text":"x"}},"usageMetadata":{"a":1}}'), "serverContent[modelTurn,outputTranscription]")
        self.assertEqual(short_kind('{"sessionResumptionUpdate":{"newHandle":"h"}}'), "sessionResumptionUpdate[newHandle]")

    def test_voice_claims_are_not_made(self):
        from livecore import LIVE_SYSTEM
        self.assertIn("Never claim things about yourself that you cannot know", LIVE_SYSTEM)


class Prompt(unittest.TestCase):
    def test_short_answers_and_latest_picture_rules(self):
        from livecore import LIVE_SYSTEM
        self.assertIn("one or two short sentences (about 20 words)", LIVE_SYSTEM)
        self.assertIn("LATEST picture, never on earlier pictures", LIVE_SYSTEM)
        self.assertIn("next single step", LIVE_SYSTEM)
        self.assertIn("Do not wait to be asked what to do", LIVE_SYSTEM)


class Captions(unittest.TestCase):
    def test_language_rule_blocks_foreign_languages(self):
        from livecore import LIVE_SYSTEM
        self.assertIn("almost certainly Indian English or Hindi that was misheard", LIVE_SYSTEM)

    def test_hints_are_indian_languages_with_the_persons_first(self):
        from livecore import caption_hints
        auto = caption_hints({"lang": "auto"})
        self.assertEqual(auto[:2], ["en-IN", "hi-IN"])
        self.assertTrue(all(c.endswith("-IN") for c in auto))
        self.assertEqual(len(auto), len(set(auto)))
        self.assertEqual(caption_hints({"lang": "ta"})[0], "ta-IN")

    def test_setup_carries_hints_unless_switched_off(self):
        prefs = {"voice": "Kore", "pace": "normal", "lang": "auto", "rt": "normal"}
        on = build_setup("m", VARIANTS[0], prefs)["setup"]["inputAudioTranscription"]
        off = build_setup("m", dict(VARIANTS[0], lc=False), prefs)["setup"]["inputAudioTranscription"]
        self.assertIn("hi-IN", on["languageCodes"])
        self.assertEqual(off, {})

    def test_caption_session_setup(self):
        from livecore import build_caption_setup
        s = build_caption_setup("gemini-3.5-transcribe-live", {"lang": "hi"})["setup"]
        self.assertEqual((s["model"], s["generationConfig"]["responseModalities"]), ("models/gemini-3.5-transcribe-live", ["TEXT"]))
        self.assertEqual(s["inputAudioTranscription"]["languageCodes"][0], "hi-IN")

    def test_audio_batcher_joins_to_100ms(self):
        import base64
        from livecore import AudioBatcher
        b, piece = AudioBatcher(), base64.b64encode(b"\0" * 1280).decode()      # 40 ms each
        out = [b.push(piece) for _ in range(5)]
        self.assertEqual([o is not None for o in out], [False, False, True, False, False])
        self.assertEqual(len(base64.b64decode(out[2])), 3840)
        self.assertIsNone(b.push("!!not base64!!"))

    def test_audio_of(self):
        from livecore import audio_of
        self.assertEqual(audio_of('{"realtimeInput":{"audio":{"data":"AAA","mimeType":"x"}}}'), "AAA")
        self.assertIsNone(audio_of('{"realtimeInput":{"text":"audio"}}'))
        self.assertIsNone(audio_of("{broken"))

    def test_caption_event(self):
        from livecore import caption_event
        self.assertEqual(caption_event('{"serverContent":{"interimInputTranscription":{"text":"my na"}}}'), {"text": "my na", "final": False})
        self.assertEqual(caption_event(b'{"serverContent":{"inputTranscription":{"text":"my name"}}}'), {"text": "my name", "final": True})
        self.assertIsNone(caption_event('{"serverContent":{"turnComplete":true}}'))
        self.assertIsNone(caption_event('{"usageMetadata":{}}'))


class Timing(unittest.TestCase):
    def test_fast_audio_matches_full_parse(self):
        from livecore import audio_fast, audio_of
        good = '{"realtimeInput":{"audio":{"data":"QUJD","mimeType":"audio/pcm;rate=16000"}}}'
        self.assertEqual(audio_fast(good), "QUJD")
        for other in ('{"realtimeInput":{"text":"hi audio"}}', '{"realtimeInput":{"video":{"data":"x"}}}', "{bad", '{"realtimeInput":{"audio":{"mimeType":"m","data":"ZZ"}}}'):
            self.assertEqual(audio_fast(other), audio_of(other))

    def test_turn_timer_measures_end_of_speech_to_first_sound(self):
        from livecore import TurnTimer
        t = [100.0]
        tm = TurnTimer(clock=lambda: t[0])
        self.assertIsNone(tm.on_message('{"voiceActivity":{"type":"ACTIVITY_START","audioOffset":"1s"}}'))
        t[0] = 103.0
        self.assertIsNone(tm.on_message('{"voiceActivity":{"type":"ACTIVITY_END","audioOffset":"3s"}}'))
        t[0] = 103.0
        self.assertIsNone(tm.on_message('{"serverContent":{"inputTranscription":{"text":"hi"}}}'))
        t[0] = 104.2
        audio = '{"serverContent":{"modelTurn":{"parts":[{"inlineData":{"mimeType":"audio/pcm;rate=24000","data":"' + "A" * 30000 + '"}}]}}}'
        self.assertEqual(tm.on_message(audio.encode()), 1200)
        self.assertIsNone(tm.on_message(audio))                      # only the first sound of each turn counts
