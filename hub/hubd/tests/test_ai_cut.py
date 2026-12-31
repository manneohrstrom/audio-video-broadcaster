"""The smart cut (ai_cut*.py, gemini.py).

Placing the model's cuts, the prompts and settings, Gemini's errors in words, and a whole run
against a fake Gemini.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ai_cut  # noqa: E402
import ai_cut_place  # noqa: E402
import ai_cut_prompts  # noqa: E402
import gemini  # noqa: E402

S = 1_000_000_000
START = 1_000 * S          # the song range's start on the hub clock


def camera(camera_id, first=START, last=START + 120 * S, rough=(), shot=None, shows=(), holes=()):
    return {"id": camera_id, "label": camera_id, "kind": "pi", "mount": "fixed", "first_frame_ns": first,
            "last_frame_ns": last, "rough_sections_ns": [list(r) for r in rough], "holes_ns": [list(h) for h in holes],
            "tags": {"shows": list(shows), "shot": shot, "note": ""}}


class PlaceCutsTest(unittest.TestCase):
    def setUp(self):
        self.range_ns = [START, START + 120 * S]
        self.to_song = ai_cut_place.bounce_to_song(START - 2 * S, 0.0, START)     # the bounce starts 2 s earlier
        self.beats = {"beats_s": [i * 0.5 for i in range(300)], "downbeats_s": [i * 2.0 for i in range(75)]}
        self.cameras = [camera("cam1", shot="wide", shows=["whole band"]), camera("cam2"),
                        camera("phone-a", first=START + 30 * S),
                        camera("phone-b", rough=[(START + 60 * S, START + 61 * S)])]

    def place(self, decisions):
        return ai_cut_place.place_cuts(decisions, self.cameras, self.range_ns, self.to_song, self.beats)

    def test_times_go_onto_bars_and_the_first_shot_starts_the_song(self):
        cuts, left_out = self.place([{"time_s": 6.4, "camera": "cam2", "why": "head"},       # song 4.4 s: bar at 4
                                     {"time_s": 12.3, "camera": "cam1", "why": "solo starts"}])
        self.assertEqual([(c["at_ns"], c["camera"], c["by"]) for c in cuts],
                         [(0, "cam2", "ai"), (10 * S, "cam1", "ai")])
        self.assertEqual(cuts[0]["note"], "moved -0.4 s onto the bar; starts at the song's start (asked for 4.0 s in)")
        self.assertIn("moved -0.3 s onto the bar", cuts[1]["note"])
        self.assertEqual(cuts[1]["reason"], "solo starts")
        self.assertEqual(left_out, [])

    def test_no_picture_takes_the_wide_camera_and_dropped_frames_are_only_said(self):
        cuts, _ = self.place([{"time_s": 2.0, "camera": "cam2", "why": "a"},
                              {"time_s": 12.0, "camera": "phone-a", "why": "sax"},       # phone-a starts at 30 s
                              {"time_s": 32.0, "camera": "cam2", "why": "b"},
                              {"time_s": 58.0, "camera": "phone-b", "why": "keys"}])
        self.assertEqual(cuts[1]["camera"], "cam1")
        self.assertIn("phone-a has no picture here: cam1 instead", cuts[1]["note"])
        self.assertEqual(cuts[3]["camera"], "phone-b")
        self.assertIn("drops frames", cuts[3]["note"])

    def on_the_drums(self, holes=(), last=START + 120 * S, decisions=None):
        """A drums close-up that stops, and what the hub makes of a shot on it from 10 to 30 s."""
        self.cameras = [camera("cam1", shot="wide", shows=["whole band"]), camera("cam2", shot="close", shows=["keys"]),
                        camera("phone-d", shot="close", shows=["drums"], last=last, holes=holes),
                        camera("phone-e", shot="medium", shows=["drums"])]
        cuts, _ = self.place(decisions or [{"time_s": 2.0, "camera": "cam2", "why": "head"},
                                           {"time_s": 12.0, "camera": "phone-d", "why": "drum solo", "move": "in"},
                                           {"time_s": 32.0, "camera": "cam1", "why": "head out"},
                                           {"time_s": 42.0, "camera": "phone-e", "why": "fill"}])
        return [(c["at_ns"] / S, c["camera"]) for c in cuts], cuts

    def test_a_camera_that_stops_during_its_shot_keeps_the_start_and_the_same_players_follow(self):
        # It stops at 21.1 s and sends one last frame at the end, as the phones of 2026-12-07 did.
        hole = [(START + int(21.1 * S), START + 120 * S)]
        for stopped in ({"holes": hole}, {"last": START + int(21.1 * S)}):
            times, cuts = self.on_the_drums(**stopped)
            self.assertEqual(times, [(0, "cam2"), (10, "phone-d"), (20, "phone-e"), (30, "cam1"), (40, "phone-e")])
            self.assertEqual(cuts[1]["move"]["kind"], "in")
            self.assertNotIn("move", cuts[2])
            self.assertIn("phone-d has no picture from here: phone-e instead", cuts[2]["note"])

    def test_a_shot_inside_a_hole_goes_to_another_camera_whole(self):
        times, cuts = self.on_the_drums(holes=[(START + 11 * S, START + 100 * S)])       # 1 s of it: not worth a shot
        self.assertEqual(times, [(0, "cam2"), (10, "phone-e"), (30, "cam1"), (40, "phone-e")])
        self.assertIn("phone-d has no picture here: phone-e instead", cuts[1]["note"])

    def test_a_camera_the_model_left_out_is_not_brought_in(self):
        # Not using phone-e may be the user's direction: the wide camera, which it did use, stands in.
        times, _ = self.on_the_drums(holes=[(START + 9 * S, START + 100 * S)], decisions=[
            {"time_s": 2.0, "camera": "cam1", "why": "head"}, {"time_s": 7.0, "camera": "cam2", "why": "keys"},
            {"time_s": 12.0, "camera": "phone-d", "why": "drums"}, {"time_s": 32.0, "camera": "cam2", "why": "keys"}])
        self.assertEqual(times, [(0, "cam1"), (4, "cam2"), (10, "cam1"), (30, "cam2")])

    def test_unknown_too_close_outside_and_repeated_cuts_are_left_out(self):
        cuts, left_out = self.place([{"time_s": 2.0, "camera": "cam1", "why": "a"},
                                     {"time_s": 6.0, "camera": "nope", "why": "b"},
                                     {"time_s": 12.0, "camera": "cam2", "why": "c"},
                                     {"time_s": 12.6, "land": "hit", "camera": "cam1", "why": "d"},       # 0.5 s later
                                     {"time_s": 22.0, "camera": "cam2", "why": "e"},       # same camera again
                                     {"time_s": 500.0, "camera": "cam1", "why": "f"}])
        self.assertEqual([c["camera"] for c in cuts], ["cam1", "cam2"])
        self.assertEqual(sorted(entry["left_out"] for entry in left_out),
                         ["after the song's end", "less than 1 s after the cut before", "no such camera",
                          "the same camera as the shot before"])

    def test_camera_moves_go_on_the_cuts(self):
        cuts, _ = self.place([{"time_s": 2.0, "camera": "cam2", "why": "intro", "move": "right"},
                              {"time_s": 12.0, "camera": "phone-a", "why": "sax solo", "move": "in"},   # cam1 stands in
                              {"time_s": 32.0, "camera": "cam2", "why": "keys", "move": "none"},
                              {"time_s": 42.0, "camera": "cam1", "why": "head", "move": "zoom"}])
        self.assertEqual([c["camera"] for c in cuts], ["cam2", "cam1", "cam2", "cam1"])
        self.assertEqual([c.get("move") for c in cuts],
                         [{"kind": "right", "amount": 0.5}, {"kind": "in", "amount": 0.5}, None, None])

    def test_the_edit_schema_asks_for_a_move(self):
        item = ai_cut_prompts.edit_schema(["cam1"])["properties"]["cuts"]["items"]
        self.assertEqual(item["properties"]["move"]["enum"], ["none", "in", "out", "left", "right"])
        self.assertIn("move", item["required"])
        self.assertEqual(item["properties"]["land"]["enum"], ["bar", "hit"])
        for word in ("land", '"in" pushes in', "1 s after", "strength"):
            self.assertIn(word, ai_cut_prompts.EDIT_FIXED)

    def test_a_burst_of_half_bars_is_kept(self):
        cuts, left_out = self.place([{"time_s": 12.0, "camera": "cam1", "why": "a"},
                                     {"time_s": 13.0, "land": "hit", "camera": "cam2", "why": "b"},
                                     {"time_s": 14.0, "camera": "cam1", "why": "c"}])
        self.assertEqual(([c["at_ns"] / S for c in cuts], left_out), ([0, 11, 12], []))

    def test_a_move_is_as_strong_as_the_model_says(self):
        cuts, _ = self.place([{"time_s": 2.0, "camera": "cam1", "why": "a", "move": "in", "strength": "strong"},
                              {"time_s": 12.0, "camera": "cam2", "why": "b", "move": "left", "strength": "subtle"},
                              {"time_s": 22.0, "camera": "cam1", "why": "c", "move": "none", "strength": "strong"}])
        self.assertEqual([c.get("move") for c in cuts], [{"kind": "in", "amount": 1.0},
                                                         {"kind": "left", "amount": 0.35}, None])

    def test_a_cut_on_a_hit_goes_to_the_beat_not_the_bar(self):
        cuts, _ = self.place([{"time_s": 2.0, "camera": "cam1", "why": "a"},
                              # song 11.1; bars at 10, 12
                              {"time_s": 13.1, "land": "hit", "camera": "cam2", "why": "stab"},
                              {"time_s": 23.1, "land": "bar", "camera": "cam1", "why": "phrase"}])
        self.assertEqual([c["at_ns"] / S for c in cuts], [0, 11, 22])

    def test_a_cut_before_the_video_opens_it(self):
        cuts, left_out = self.place([{"time_s": 0.0, "camera": "cam2", "why": "count-in"},     # song -2 s
                                     {"time_s": 0.6, "camera": "cam1", "why": "intro"},        # song -1.4 s
                                     {"time_s": 12.0, "camera": "cam2", "why": "head"}])
        self.assertEqual([(c["at_ns"], c["camera"]) for c in cuts], [(0, "cam1"), (10 * S, "cam2")])
        self.assertIn("before the video starts", cuts[0]["note"])
        self.assertEqual(left_out[0]["left_out"], "before the video starts, and not the last such cut")


class PromptsTest(unittest.TestCase):
    def test_placeholders_are_filled_and_unknown_ones_refused(self):
        settings = ai_cut_prompts.validated_settings(
            {"listen_direction": "Listen to {{song_name}} ({{ song_length }})."})
        prompts = ai_cut_prompts.prompts(settings, {"song_name": "First Light", "song_length": "12:00",
                                                    "bars": "1=0:00.2", "cameras": "| cam1 |"})
        self.assertTrue(prompts["listen"].startswith("Listen to First Light (12:00)."))
        self.assertIn("1=0:00.2", prompts["listen"])
        self.assertIn("| cam1 |", prompts["edit"])
        with self.assertRaisesRegex(ValueError, "unknown placeholder"):
            ai_cut_prompts.validated_settings({"edit_direction": "{{mood}}"})

    def test_thinking_is_a_level_or_a_budget_by_model(self):
        level = ai_cut_prompts.generation_config(ai_cut_prompts.validated_settings({"thinking": "low"}), {})
        self.assertEqual(level["thinkingConfig"], {"thinkingLevel": "low"})
        budget = ai_cut_prompts.generation_config(
            ai_cut_prompts.validated_settings({"model": "gemini-2.5-pro", "thinking": "minimal", "temperature": 0.4}),
            {})
        self.assertEqual((budget["thinkingConfig"], budget["temperature"]), ({"thinkingBudget": 128}, 0.4))
        plain = ai_cut_prompts.generation_config(ai_cut_prompts.validated_settings({}), {"type": "object"})
        self.assertNotIn("thinkingConfig", plain)
        self.assertEqual(plain["responseMimeType"], "application/json")

    def test_bars_and_camera_table(self):
        self.assertEqual(ai_cut_prompts.bar_list([0.2, 2.9, 65.25], per_line=2), "1=0:00.2  2=0:02.9\n3=1:05.2")
        whole = [START, START + 120 * S]
        table = ai_cut_prompts.camera_table([camera("cam1", shot="wide", shows=["whole band"])], whole, START)
        self.assertIn("| cam1 | cam1 | whole band | wide | fixed on the wall | the whole video |  |", table)

    def test_the_fixed_part_says_what_the_editor_has_set(self):
        self.assertEqual(ai_cut_prompts.video_kept(None, [START, START + 120 * S], START - 5 * S), "")
        kept = ai_cut_prompts.video_kept([10 * S, 100 * S], [START, START + 120 * S], START - 5 * S)
        self.assertIn("keeps only 0:15.0 to 1:45.0", kept)
        self.assertIn("0.3 s", ai_cut_prompts.dissolve_text(0.3))
        self.assertIn("hard cut", ai_cut_prompts.dissolve_text(0))

    def test_every_placeholder_the_prompts_use_is_known(self):
        texts = (ai_cut_prompts.DEFAULT_LISTEN_DIRECTION, ai_cut_prompts.DEFAULT_EDIT_DIRECTION,
                 ai_cut_prompts.LISTEN_FIXED, ai_cut_prompts.EDIT_FIXED)
        self.assertLessEqual(set(ai_cut_prompts.PLACEHOLDER.findall(" ".join(texts))), set(ai_cut_prompts.PLACEHOLDERS))

    def test_the_table_says_when_a_camera_has_a_picture(self):
        def times(**camera_like):                          # the bounce starts 5 s before the video
            return ai_cut_prompts.picture_times(camera("x", **camera_like), [START, START + 120 * S], START - 5 * S)
        self.assertEqual(times(last=START + 60 * S), "only 0:05.0-1:05.0")
        # a last frame
        self.assertEqual(times(holes=[(START + 60 * S, START + 119 * S + S // 2)]), "only 0:05.0-1:05.0")
        self.assertEqual(times(holes=[(START + 20 * S, START + 40 * S)]), "only 0:05.0-0:25.0, 0:45.0-2:05.0")
        self.assertEqual(times(rough=[(START + 10 * S, START + 11 * S), (START + 14 * S, START + 15 * S)]),
                         "the whole video; stutters 0:15.0-0:20.0")
        self.assertEqual(times(first=START + 200 * S, last=START + 300 * S), "none")


class ErrorsTest(unittest.TestCase):
    def test_credit_rate_and_key_are_told_apart(self):
        self.assertEqual(gemini.classify(429, "Your prepayment credits are depleted. Please go to AI Studio"), "credit")
        self.assertEqual(gemini.classify(429, "You exceeded your current quota, please check your plan and billing "
                                              "details. Quota exceeded for metric: x, limit: 5. Please retry in 31s."),
                         "rate")
        self.assertEqual(gemini.classify(400, "API key not valid. Please pass a valid API key."), "key")
        self.assertEqual(gemini.classify(404, "models/gemini-9 is not found"), "model")
        self.assertEqual(gemini.classify(503, "The model is overloaded."), "busy")
        self.assertIn("top it up", str(gemini.GeminiError("credit")))


class TimeoutTest(unittest.TestCase):
    def client(self, error):
        def opener(request, timeout):
            raise error
        client = gemini.Gemini("unused", opener=opener)
        client.key = lambda: "k"
        return client

    def test_no_answer_in_time_is_not_blamed_on_the_hubs_connection(self):
        for error, kind in ((TimeoutError("The read operation timed out"), "timeout"),
                            (urllib.error.URLError("No route to host"), "network")):
            with self.assertRaises(gemini.GeminiError) as caught:
                self.client(error).generate("gemini-4-neon", [], {})
            self.assertEqual(caught.exception.kind, kind)


class PricesTest(unittest.TestCase):
    """The price table as shipped (ai_prices.json), and the sums made with it."""
    def setUp(self):
        with open(os.path.join(os.path.dirname(ai_cut.__file__), "ai_prices.json")) as f:
            self.prices = json.load(f)

    def test_every_entry_can_be_priced_and_every_route_leads_to_one(self):
        for model in list(self.prices["models"]) + list(self.prices["routed"]):
            price = ai_cut.price_for(self.prices, model, "2026-12-25")
            self.assertGreater(ai_cut.cost_of(price, {"text": 10, "audio": 10, "output": 10}), 0, model)
        self.assertIsNone(ai_cut.price_for(self.prices, "gemini-9", "2026-12-25"))

    def test_a_price_change_counts_from_its_day(self):
        before, after = [ai_cut.price_for(self.prices, "gemini-3.8-flash", day) for day in ("2026-12-31", "2027-01-01")]
        self.assertEqual((before["output"], after["output"]), (3.75, 7.5))
        self.assertNotIn("changes", before)

    def test_a_retired_model_costs_what_its_replacement_does(self):
        self.assertEqual(ai_cut.price_for(self.prices, "gemini-4-argon", "2026-12-25"),
                         ai_cut.price_for(self.prices, "gemini-4-carbon", "2026-12-25"))

    def test_cached_input_is_cheaper(self):
        # The usage of a real run (20261209-080042, its listening).
        tokens = ai_cut.token_counts({
            "promptTokenCount": 21550, "candidatesTokenCount": 5793, "cachedContentTokenCount": 19493,
            "thoughtsTokenCount": 7782,
            "promptTokensDetails": [{"modality": "TEXT", "tokenCount": 4532},
                                    {"modality": "AUDIO", "tokenCount": 17018}],
            "cacheTokensDetails": [{"modality": "TEXT", "tokenCount": 4101},
                                   {"modality": "AUDIO", "tokenCount": 15392}]})
        self.assertEqual(tokens, {"text": 4532, "audio": 17018, "cached_text": 4101, "cached_audio": 15392,
                                  "output": 13575})
        # (2057 fresh + 19493 cached at 5 %) x 3 + 13575 output x 15, per million
        self.assertAlmostEqual(ai_cut.cost_of(ai_cut.price_for(self.prices, "gemini-4-neon", "2026-12-25"), tokens),
                               0.21272, places=5)


class FakeGemini:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls, self.uploads = [], 0

    def has_key(self):
        return True

    def upload(self, path, mime_type, name):
        self.uploads += 1
        return "https://files/abc"

    def generate(self, model, contents, config):
        self.calls.append((model, contents, config))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        usage = {"promptTokenCount": 25000, "candidatesTokenCount": 1000, "thoughtsTokenCount": 3000,
                 "promptTokensDetails": [{"modality": "AUDIO", "tokenCount": 23000},
                                         {"modality": "TEXT", "tokenCount": 2000}]}
        return json.dumps(answer), usage, "STOP", model


class FakeEditor:
    def __init__(self, folder):
        self.bounce = os.path.join(folder, "mix.wav")
        with open(self.bounce, "wb") as f:
            f.write(b"RIFF....")

    def project(self, take, song):
        return {"version": 1, "song": {"name": "First Light"}, "take_name": None, "range_ns": [START, START + 120 * S],
                "edit": {"trim_ns": [10 * S, 110 * S], "dissolve_s": 0.3},
                "bounce": {"start_ns": START, "duration_s": 120.0, "sync": {"drift_ppm": 0.0}},
                "cameras": [camera("cam1", shot="wide", shows=["whole band"]),
                            camera("cam2", shot="close", shows=["drums"])]}

    def bounce_files(self, take, song, version):
        return self.bounce, {"beats_s": [i * 0.5 for i in range(240)], "downbeats_s": [i * 2.0 for i in range(60)]}


LISTENING = {"instruments": ["drums"], "sections": [{"start": 0, "end": 120, "kind": "head"}],
             "activity": [], "moments": [{"time": 40.0, "what": "drum fill"}]}
EDIT = {"cuts": [{"time_s": 0.0, "camera": "cam1", "why": "head"}, {"time_s": 40.1, "camera": "cam2", "why": "fill"}],
        "summary": "wide, then the fill"}


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        prices = os.path.join(self.tmp, "prices.json")
        with open(prices, "w") as f:
            json.dump({"models": {"gemini-3-flash-preview": {"input": 0.5, "audio": 1.0, "output": 3.0}}}, f)
        self.client = FakeGemini([LISTENING, EDIT, EDIT])
        self.ai = ai_cut.AiCut(self.tmp, self.client, FakeEditor(self.tmp), prices, clock=lambda: 1_795_870_000.0,
                               spawn=lambda fn: fn())
        self.ai.small_bounce = self.small_bounce                       # no ffmpeg in the test

    def small_bounce(self, take_id, song_id, path):
        small = os.path.join(self.ai.audio_dir(take_id, song_id), "small.mp3")
        os.makedirs(os.path.dirname(small), exist_ok=True)
        shutil.copy(path, small)
        return small

    def test_a_run_listens_edits_places_and_prices(self):
        started = self.ai.start("20261127-192905", "track-1")
        run = self.ai.run_document("20261127-192905", "track-1", started["id"])
        self.assertEqual(run["status"], "done", run.get("error"))
        self.assertEqual([(c["at_ns"], c["camera"]) for c in run["cuts"]], [(0, "cam1"), (40 * S, "cam2")])
        # 2000 text x 0.5 + 23000 audio x 1.0 + 4000 output x 3.0 per million, twice
        self.assertAlmostEqual(run["cost_usd"], 2 * (0.001 + 0.023 + 0.012), places=6)
        conversation = self.client.calls[1][1]
        self.assertEqual([turn["role"] for turn in conversation], ["user", "model", "user"])
        self.assertEqual(self.client.calls[1][2]["responseJsonSchema"]["properties"]["cuts"]["items"]
                         ["properties"]["camera"]["enum"], ["cam1", "cam2"])
        self.assertEqual(self.ai.runs("20261127-192905", "track-1")[0]["cuts"], 2)
        # Everything to look into it by hand: the config with the schema as sent, the audio file.
        self.assertEqual(run["editing"]["config"]["responseJsonSchema"]["required"], ["cuts", "summary"])
        sent = self.ai.run_audio("20261127-192905", "track-1", run["id"])
        self.assertTrue(sent.endswith("/audio/20261127-192905/track-1/small.mp3"))
        preview = self.ai.preview("20261127-192905", "track-1")
        self.assertEqual(preview["configs"]["listen"]["responseMimeType"], "application/json")
        self.assertIn("There is video from 0:00.0 to 2:00.0", preview["prompts"]["edit"])
        self.assertIn("keeps only 0:10.0 to 1:50.0", preview["prompts"]["edit"])
        self.assertNotIn("{{", preview["prompts"]["listen"] + preview["prompts"]["edit"])
        self.assertLess(0, preview["estimate"]["edit_cost_usd"])
        self.assertLess(preview["estimate"]["edit_cost_usd"], preview["estimate"]["cost_usd"])

    def test_the_listening_is_reused_when_nothing_it_depends_on_changed(self):
        self.ai.start("20261127-192905", "track-1")
        self.ai.clock = lambda: 1_795_870_100.0
        second = self.ai.start("20261127-192905", "track-1")
        run = self.ai.run_document("20261127-192905", "track-1", second["id"])
        self.assertEqual(run["status"], "done", run.get("error"))
        self.assertTrue(run["listening"]["reused_from"])
        self.assertEqual(len(self.client.calls), 3)                    # listen, edit, edit
        self.assertEqual(self.client.uploads, 1)                        # the upload is reused too
        self.client.answers = [LISTENING, EDIT]
        self.ai.clock = lambda: 1_795_870_200.0
        third = self.ai.start("20261127-192905", "track-1", listen_again=True)
        self.assertNotIn("reused_from", self.ai.run_document("20261127-192905", "track-1", third["id"])["listening"])

    def test_a_run_cut_off_by_a_restart_says_so(self):
        self.ai.spawn = lambda fn: None                                # hubd stops before the run does
        started = self.ai.start("20261127-192905", "track-1")
        again = ai_cut.AiCut(self.tmp, self.client, self.ai.editor, self.ai.prices_path)
        run = again.run_document("20261127-192905", "track-1", started["id"])
        self.assertEqual((run["status"], run["error"]["message"]),
                         ("error", "cut off: the hub restarted during the run"))

    def test_a_runs_own_direction_goes_into_the_edit_prompt_only(self):
        self.ai.start("20261127-192905", "track-1")
        self.ai.clock = lambda: 1_795_870_100.0
        second = self.ai.start("20261127-192905", "track-1",
                               extra="An even spread over the cameras, for {{song_name}}.")
        run = self.ai.run_document("20261127-192905", "track-1", second["id"])
        self.assertIn("THE NOTE FOR THIS CUT:\nAn even spread over the cameras, for First Light.",
                      run["prompts"]["edit"])
        self.assertLess(run["prompts"]["edit"].index("THE NOTE FOR THIS CUT:"), run["prompts"]["edit"].index("---"))
        self.assertNotIn("even spread", run["prompts"]["listen"])
        self.assertTrue(run["listening"]["reused_from"])               # the listening still fits
        self.assertEqual(self.ai.runs("20261127-192905", "track-1")[0]["extra"],
                         "An even spread over the cameras, for {{song_name}}.")

    def test_the_phone_hears_when_a_run_is_done_or_failed(self):
        sent = []
        self.ai.notifier = type("FakeNotifier", (), {"send": lambda _, title, message,
                                                     **kw: sent.append((title, message))})()
        self.ai.start("20261127-192905", "track-1")
        self.assertEqual(sent[0][0], "Smart cut done: First Light")
        self.assertIn("2 cuts", sent[0][1])
        self.client.answers = [gemini.GeminiError("credit", "429: Your prepayment credits are depleted")]
        self.ai.clock = lambda: 1_795_870_100.0
        self.ai.start("20261127-192905", "track-1", listen_again=True)
        self.assertEqual(sent[1][0], "Smart cut failed: First Light")
        self.assertIn("top it up", sent[1][1])

    def test_a_failure_is_kept_with_its_explanation(self):
        self.client.answers = [gemini.GeminiError("credit", "429: Your prepayment credits are depleted")]
        started = self.ai.start("20261127-192905", "track-1")
        run = self.ai.run_document("20261127-192905", "track-1", started["id"])
        self.assertEqual((run["status"], run["error"]["kind"]), ("error", "credit"))
        self.assertIn("top it up", run["error"]["message"])
        self.assertIsNone(self.ai.running)


if __name__ == "__main__":
    unittest.main()
