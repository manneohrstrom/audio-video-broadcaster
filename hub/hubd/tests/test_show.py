"""The show: what the screens show and when (show.py), and their way to the video (relay.py)."""
import http.server
import json
import os
import random
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hubd  # noqa: E402
from working_mic import WorkingMic  # noqa: E402
import feed  # noqa: E402
import relay  # noqa: E402
import show  # noqa: E402
from test_hubd import FakeRig  # noqa: E402


class ShowTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.on_air = {"cam1": True, "cam2": True, "cam3": True, "phone-aaaa": False}
        self.bytes = {}
        self.flowing = self.connected = True
        self.path = os.path.join(tempfile.mkdtemp(), "show.json")
        self.show = self.new()
        self.first = self.show.feeds[0]

    def new(self):
        return show.Show(self.path, self.listed, self.received, clock=lambda: self.now, rng=random.Random(1))

    def state(self, shown=None):
        """The show's state, with the first feed's in it."""
        state = (shown or self.show).state()
        return dict(state, **state["feeds"][0])

    def change(self, wanted):
        self.show.change(wanted)
        return self.state()

    def test_sound_goes_to_the_screens_of_the_feeds_that_have_it(self):
        self.playing = {"url": "/media-playback/x.pcm", "zero_at": 1.0, "length_s": 100}
        self.show.sound = lambda: self.playing
        self.show.wait(None, "a", 0, feed=1, device="Mac")
        self.show.change({"screen": "a", "sound_ms": 120})
        self.show.wait(None, "b", 0, feed=2, device="LG TV")
        self.show.change({"feed": 2, "sound": True})
        self.assertIsNone(self.show.screen_state("a")["sound"])
        self.assertEqual(self.show.screen_state("b")["sound"], self.playing)
        self.show.change({"screen": "b", "sound_ms": -80})
        self.assertEqual([(s["id"], s["feed"], s["sound_ms"]) for s in self.show.state()["screens"]],
                         [("a", 1, 120), ("b", 2, -80)])
        with self.assertRaises(ValueError):
            self.show.change({"screen": "b", "sound_ms": 5000})
        self.assertTrue(self.new().feeds[1].settings["sound"])
        self.go(2)
        before, self.playing = self.show.version, None
        self.go(2)
        self.assertNotEqual(self.show.version, before)                         # the screens hear of it

    def test_the_colour_key_gets_a_second_camera_only_while_it_is_on(self):
        look = {"filter": "normal", "strength": 1.0, "effects": {"key": 0.3}}
        self.show.wait(None, "a", 0, feed=1, device="Mac")
        self.go(3)
        self.assertIsNone(self.show.screen_state("a")["behind"])
        self.show.change({"feed": 1, "look": look})
        first = self.first.program
        self.assertNotIn(self.show.screen_state("a")["behind"], (None, first))
        self.show.change({"feed": 1, "camera": next(c for c in ("cam1", "cam2", "cam3") if c != first)})
        self.go(3)
        self.assertNotEqual(self.first.program, first)
        self.assertEqual(self.show.screen_state("a")["behind"], first)                 # the one before
        self.assertEqual(self.state()["behind"], first)
        self.show.change({"feed": 1, "left_out": [first]})
        self.assertNotIn(self.show.screen_state("a")["behind"], (None, first, self.first.program))
        self.on_air.update(dict.fromkeys(self.on_air, False), **{self.first.program: True})
        self.go(12)
        self.assertIsNone(self.show.screen_state("a")["behind"])

    def test_another_take_starts_from_black(self):
        self.go(3)
        self.assertIsNotNone(self.first.program)
        self.show.start_over()
        self.assertEqual((self.first.program, self.show.state()["cameras"]), (None, []))

    def listed(self):
        return [{"id": c, "name": {"cam1": "Piano"}.get(c), "on_air": on is True, "starting": on == "starting"}
                for c, on in self.on_air.items()]

    def received(self, camera):
        if self.flowing or camera != "cam1":
            self.bytes[camera] = self.bytes.get(camera, 0) + 1000
        return self.bytes.get(camera) if self.connected else None

    def go(self, seconds):
        """Every camera that was on, with when it came on."""
        seen = [(self.now, self.first.program)]
        for _ in range(round(seconds / show.TICK_S)):
            self.now += show.TICK_S
            self.show.tick()
            if self.first.program != seen[-1][1]:
                seen.append((self.now, self.first.program))
        return seen

    def test_the_first_camera_comes_on_by_itself(self):
        self.go(1)
        state = self.state()
        self.assertEqual(state["program"], "cam1")
        self.assertEqual([(c["id"], c["name"]) for c in state["cameras"]],
                         [("cam1", "Piano"), ("cam2", "cam2"), ("cam3", "cam3")])

    def test_auto_cut_says_the_next_camera_ahead_and_keeps_to_the_lengths(self):
        self.change({"shortest": 5, "longest": 9})
        self.go(1)
        planned = self.state()["next"]
        seen = self.go(300)
        self.assertEqual(seen[1][1], planned["camera"])
        self.assertAlmostEqual(seen[1][0], planned["at"], delta=show.TICK_S)
        lengths = [after[0] - before[0] for before, after in zip(seen[1:], seen[2:])]
        self.assertTrue(all(5 <= length <= 9 + 2 * show.TICK_S for length in lengths), lengths)
        self.assertEqual({camera for _, camera in seen}, {"cam1", "cam2", "cam3"})

    def test_by_hand(self):
        self.go(1)
        state = self.change({"camera": "cam3"})
        self.assertEqual((state["program"], state["auto"], state["next"]["camera"]), ("cam1", False, "cam3"))
        self.assertAlmostEqual(state["next"]["at"] - self.now, feed.LEAD_S)
        self.assertEqual([c for _, c in self.go(100)], ["cam1", "cam3"])       # and it stays
        with self.assertRaises(ValueError):
            self.change({"camera": "phone-aaaa"})                         # not on air

    def test_left_out_cameras_are_only_shown_by_hand(self):
        self.change({"left_out": ["cam2"], "shortest": 2, "longest": 3})
        self.assertNotIn("cam2", {c for _, c in self.go(120)})
        self.change({"camera": "cam2"})
        self.go(2)
        self.assertEqual(self.first.program, "cam2")

    def test_leaving_out_the_next_camera_picks_another_for_the_same_moment(self):
        self.go(1)
        planned = self.state()["next"]
        changed = self.change({"left_out": [planned["camera"]]})["next"]
        self.assertNotEqual(changed["camera"], planned["camera"])
        self.assertEqual(changed["at"], planned["at"])

    def test_a_camera_that_goes_off_air_is_replaced(self):
        self.go(1)
        self.change({"camera": "cam1"})
        self.on_air["cam1"] = False
        seen = self.go(8)
        self.assertEqual(len(seen), 2)
        self.assertLess(seen[1][0] - seen[0][0], feed.LOST_FOR_S + feed.LEAD_S + 2)
        self.assertIn("Piano lost its picture", self.state()["message"])

    def test_a_camera_that_stops_sending_is_replaced(self):
        self.go(1)
        self.change({"auto": False})
        self.go(20)
        self.assertEqual(self.first.program, "cam1")
        self.flowing = False
        self.now += 1
        self.show.tick()
        for _ in range(40):
            self.now += show.TICK_S
            self.show.tick()
            if self.first.program != "cam1":
                break
        self.assertNotEqual(self.first.program, "cam1")

    def test_a_camera_that_cant_be_fetched_is_replaced_and_later_used_again(self):
        self.go(1)
        self.change({"auto": False})
        self.connected = False
        self.go(1)
        self.show.failed("cam1")
        self.go(feed.LOST_FOR_S + feed.LEAD_S + 0.5)
        self.assertNotEqual(self.first.program, "cam1")
        self.connected = True
        self.go(show.FAILED_FOR_S)
        self.assertIn("cam1", self.first.taking_part())

    def test_the_only_camera_stays_on_whatever_happens(self):
        self.on_air = {"cam1": True}
        self.go(1)
        self.show.failed("cam1")
        self.go(4)
        self.assertEqual(self.first.program, "cam1")
        self.on_air["cam2"] = True                                             # a second one: the auto-cut starts
        self.go(8)
        self.assertIsNotNone(self.state()["next"])

    def test_the_pis_restart_their_streams_when_live_starts(self):
        self.go(1)
        self.on_air = {"cam1": "starting", "cam2": "starting", "cam3": "starting"}
        self.show.failed("cam1")
        self.go(3)
        self.on_air = {"cam1": "starting", "cam2": True, "cam3": True}         # cam1 is the last one back
        self.go(2)
        self.on_air["cam1"] = True
        self.go(1)
        state = self.state()
        self.assertEqual((state["program"], state["message"], len(state["cameras"])), ("cam1", "", 3))

    def test_a_stream_that_never_comes_back_is_replaced(self):
        self.go(1)
        self.change({"auto": False})
        self.on_air["cam1"] = "starting"
        self.go(feed.RESTART_FOR_S + 3)
        self.assertNotEqual(self.first.program, "cam1")

    def test_live_ends(self):
        self.go(1)
        self.on_air = {camera: False for camera in self.on_air}
        self.go(6)
        state = self.state()
        self.assertEqual((state["program"], state["next"], state["cameras"], state["live"]), (None, None, [], False))

    def test_a_take_ends_whose_phone_isnt_here_any_more(self):
        self.on_air = {"cam1": True, "phone-bbbb": True}
        self.go(1)
        self.on_air = {"cam1": False}
        self.go(6)
        self.assertEqual((self.state()["program"], self.state()["live"]), (None, False))

    def test_settings_survive_a_restart(self):
        look = {"filter": "golden", "strength": 0.5, "effects": {"grain": 0.3}}
        self.change({"look": look, "dissolve": True, "auto": False})
        state = self.state(self.new())
        self.assertEqual((state["look"], state["dissolve"], state["auto"]), (look, True, False))

    def test_bad_choices(self):
        for bad in ({"auto": 1}, {"shortest": 0}, {"longest": True}, {"nonsense": 1}, {"left_out": [1]},
                    {"look": {"filter": "x"}}, {"look": {"filter": "x", "strength": 2, "effects": {}}}):
            with self.assertRaises(ValueError):
                self.change(bad)

    def test_a_page_hears_at_once_and_screens_are_counted(self):
        self.go(1)
        self.show.wait(None, "screen-a", timeout=0, device="Mac")
        version = self.state()["version"]
        heard = []
        waiting = threading.Thread(target=lambda: heard.append(self.show.wait(version, "screen-a", timeout=5)))
        waiting.start()
        self.show.change({"screen": "screen-a", "feed": 2})
        waiting.join(2)
        self.assertEqual(heard and heard[0]["feed"], 2)
        self.go(1)
        here = {"id": "screen-a", "name": "", "label": "Mac", "device": "Mac", "feed": 2, "sound_ms": 0}
        self.assertEqual(self.state()["screens"], [here])
        for one in self.show.feeds:
            self.show.change({"feed": one.number, "auto": False})              # nothing else to tell
        self.go(2)
        version = self.state()["version"]
        self.go(show.SCREEN_SEEN_S + 1)
        self.assertEqual(self.state()["screens"], [])                          # it has closed
        self.assertNotEqual(self.state()["version"], version)                  # and the show view hears of it
        self.assertEqual(self.show.feeds[1].screens(), [])                     # no turn for one that isn't there

    def test_a_screen_keeps_its_name_feed_and_delay_while_its_away(self):
        for screen in ("a", "b"):
            self.show.wait(None, screen, timeout=0, device="Mac")
        self.show.change({"screen": "b", "feed": 3, "name": "Kitchen", "sound_ms": 90})
        self.now += 86400
        for again in (self.show, self.new()):                                  # also when hubd was restarted
            self.now += show.SCREEN_SEEN_S
            self.assertEqual(again.state()["screens"], [])                     # only those that are open are listed
            self.assertEqual(again.wait(None, "b", timeout=0, device="Mac", feed=5)["feed"], 3)
            self.assertEqual([(s["label"], s["name"], s["sound_ms"]) for s in again.state()["screens"]],
                             [("Mac 2", "Kitchen", 90)])
            self.assertEqual(again.screen_names(), {"a": "Mac", "b": "Kitchen"})
        for bad in ({"feed": 6}, {"feed": True}, {"name": 3}, {"name": "x" * 33}, {"seen": 1}, {"look": {}}):
            with self.assertRaises(ValueError):
                self.show.change(dict(bad, screen="b"))

    def test_only_so_many_screens_are_remembered_and_an_odd_device_does_no_harm(self):
        for number in range(show.SCREENS_KEPT + 5):
            self.now += 20
            self.show.wait(None, "screen-%d" % number, timeout=0, device="Mac\n" if number % 2 else "x" * 60)
        known = self.new().screens
        self.assertEqual(len(known), show.SCREENS_KEPT)
        self.assertNotIn("screen-0", known)

    def test_feeds_have_names_and_their_own_dissolve(self):
        self.show.change({"feed": 2, "name": "Garden", "dissolve": True})
        self.assertEqual([self.show.wait(None, str(n), timeout=0, feed=n)["dissolve"] for n in (0, 1, 2)],
                         [False, False, True])
        self.assertEqual([one.label() for one in self.new().feeds][:3], ["feed 1", "Garden", "feed 3"])

    def test_screens_take_turns(self):
        self.change({"shortest": 5, "longest": 9})
        self.go(1)
        delays = [self.show.wait(None, "screen-%d" % i, timeout=0, feed=1)["delay"] for i in range(3)]
        delays = [self.show.wait(None, "screen-%d" % i, timeout=0, feed=1)["delay"] for i in range(3)]
        self.assertEqual(delays, [0, feed.TURN_S, 2 * feed.TURN_S])
        self.assertNotIn("delay", self.show.wait(None, timeout=0))          # the control page has no turn
        planned = self.state()["next"]
        self.go(planned["at"] - self.now + 1)
        # what was announced, not when the hub got to it
        self.assertEqual(self.state()["since"], planned["at"])

    def test_turns_are_shared_when_there_are_more_screens_than_time(self):
        delays = [feed.turn_delay(i, 10, 5, 1.2) for i in range(10)]
        self.assertEqual(delays, sorted(delays))
        self.assertLessEqual(delays[-1] + 1.2, 5)                             # everyone is done before the next cut
        self.assertEqual(max(delays.count(delay) for delay in delays), 3)     # 4 turns: three at a time, not ten
        self.assertEqual([feed.turn_delay(i, 2, 1, 1.2) for i in range(2)], [0, 0])

    def test_every_feed_has_its_own_cutting(self):
        self.go(1)
        self.show.change({"feed": 2, "camera": "cam3"})
        self.show.change({"feed": 3, "left_out": ["cam1"], "shortest": 2, "longest": 3})
        on = {number: set() for number in (1, 2, 3)}
        self.go(5)
        for _ in range(60):
            self.go(1)
            for number in on:
                on[number].add(self.show.feeds[number - 1].program)
        self.assertEqual((on[1], on[2], on[3]), ({"cam1", "cam2", "cam3"}, {"cam3"}, {"cam2", "cam3"}))
        for bad in ({"feed": 0}, {"feed": 6}, {"feed": True}, {"feed": "2"}, {"feed": 2, "camera": "cam9"}):
            with self.assertRaises(ValueError):
                self.show.change(bad)

    def test_each_feed_has_its_own_look(self):
        look = {"filter": "tube-tv", "strength": 1, "effects": {"tube": 0.7, "tvframe": 1}}
        self.show.change({"feed": 2, "look": look})
        looks = [self.show.wait(None, "screen-%d" % number, timeout=0, feed=number)["look"] for number in (0, 1, 2)]
        plain = feed.SETTINGS["look"]
        self.assertEqual(looks, [plain, plain, look])
        self.assertEqual([one.settings["look"] for one in self.new().feeds], [plain, look, plain, plain, plain])

    def test_a_new_screen_is_on_no_feed(self):
        self.go(3)
        shown = self.show.wait(None, "tv", timeout=0, feed=0)
        self.assertEqual((shown["feed"], shown["program"], shown["next"], shown["sound"]), (0, None, None, None))
        self.show.change({"screen": "tv", "feed": 1})
        self.assertEqual(self.show.wait(None, "tv", timeout=0)["program"], self.first.program)
        self.show.change({"screen": "tv", "feed": 0})
        self.assertIsNone(self.show.wait(None, "tv", timeout=0)["program"])
        self.assertEqual(self.first.screens(), [])
        with self.assertRaises(ValueError):
            self.show.change({"feed": 0, "auto": True})

    def test_a_screen_follows_the_feed_it_is_put_on(self):
        self.go(1)
        self.show.change({"feed": 2, "camera": "cam3"})
        self.go(2)
        self.assertEqual(self.show.wait(None, "tv", timeout=0, feed=1)["program"], self.first.program)
        self.show.change({"screen": "tv", "feed": 2})
        shown = self.show.wait(None, "tv", timeout=0, feed=1)
        self.assertEqual((shown["feed"], shown["program"], shown["delay"]), (2, "cam3", 0))
        self.assertEqual(self.new().wait(None, "tv", timeout=0)["feed"], 2)             # also after a restart of hubd
        self.assertEqual(self.show.wait(None, "odd", timeout=0, feed=9)["feed"], 0)
        with self.assertRaises(ValueError):
            self.show.change({"screen": "gone", "feed": 2})

    def test_a_fixed_camera_is_remembered_and_comes_back(self):
        self.go(1)
        self.show.change({"feed": 2, "camera": "cam3"})
        self.show = self.new()
        second = self.show.feeds[1]
        self.on_air["cam3"] = False                                            # the last one up when LIVE starts
        self.go(2)
        self.assertEqual(second.program, "cam1")
        self.on_air["cam3"] = True
        self.go(feed.RETURN_AFTER_S + feed.LEAD_S + 2)
        self.assertEqual(second.program, "cam3")
        self.on_air["cam3"] = False                                            # and when it drops out later
        self.go(8)
        self.assertNotEqual(second.program, "cam3")
        self.on_air["cam3"] = True
        self.go(8)
        self.assertEqual((second.program, second.settings["auto"]), ("cam3", False))
        self.connected = False
        self.show.failed("cam3")                                               # on air, but it can't be fetched
        self.go(60)
        self.assertNotEqual(second.program, "cam3")

    def test_turning_the_auto_cut_off_stays_on_the_camera_showing(self):
        self.go(1)
        self.assertEqual(self.change({"auto": False})["camera"], "cam1")
        self.assertIsNone(self.change({"auto": True})["camera"])

    def test_feeds_keep_out_of_each_others_way(self):
        for number in (1, 2, 3):
            self.show.wait(None, "screen-%d" % number, timeout=0, feed=number)
            self.show.change({"feed": number, "shortest": 10, "longest": 30})
        together = 0
        for _ in range(400):
            self.go(1)
            for number in (1, 2, 3):
                self.show.saw("screen-%d" % number)
            spans = sorted(one.changing(one.next["at"]) for one in self.show.feeds[:3] if one.next)
            together += any(end > start for (_, end), (start, _) in zip(spans, spans[1:]))
        self.assertEqual(together, 0)

    def test_settings_from_before_there_were_feeds(self):
        with open(self.path, "w") as f:
            json.dump({"auto": True, "black": False, "dissolve": True, "shortest": 11, "longest": 12, "left_out": ["cam2"],
                       "look": {"filter": "punch", "strength": 1, "effects": {}}}, f)
        state = self.new().state()
        self.assertEqual({one["dissolve"] for one in state["feeds"]}, {True})
        self.assertEqual({one["look"]["filter"] for one in state["feeds"]}, {"punch"})       # they shared it until then
        self.assertEqual([one["shortest"] for one in state["feeds"]], [11, 8, 8, 8, 8])
        self.assertEqual(state["feeds"][0]["left_out"], ["cam2"])


class RelayTest(unittest.TestCase):
    """Against a stand-in for the hub's MediaMTX: its API and its WebRTC address."""

    def setUp(self):
        self.asked = asked = []
        self.paths = paths = {}

        class MediaMTX(http.server.BaseHTTPRequestHandler):
            def answer(self, status, body=b"{}"):
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                name = self.path.rsplit("/", 1)[1]
                known = paths.get(name)
                self.answer(200 if known else 404, json.dumps(known or {}).encode())

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                asked.append(self.path)
                if self.path.startswith("/v3/"):
                    paths[self.path.rsplit("/", 1)[1]] = dict(json.loads(body), ready=True, bytesReceived=7)
                    return self.answer(200)
                self.answer(404 if b"off air" in body else 201, b"the answer")

            def log_message(self, *args):
                pass

        media = self.serve(http.server.ThreadingHTTPServer(("127.0.0.1", 0), MediaMTX))
        self.cfg = hubd.load_config(None)
        self.cfg.update(state_dir=tempfile.mkdtemp(), webrtc_base=media, mediamtx_api=media)
        self.address = "10.0.0.1"
        self.relay = relay.Relay(self.cfg, resolve=self.resolve)

    def resolve(self, url):
        if not self.address:
            raise OSError("no such host")
        return url.replace("cam1.local", self.address)

    def serve(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d" % server.server_port

    def test_a_pi_gets_its_path_once_and_again_when_its_address_changes(self):
        for _ in range(2):
            self.assertEqual(self.relay.watch("cam1", b"an offer"), b"the answer")
        self.assertEqual(self.asked, ["/v3/config/paths/add/cam1", "/cam1/whep", "/cam1/whep"])
        self.assertEqual(self.paths["cam1"]["source"], "rtsp://10.0.0.1:8554/cam")
        self.address = "10.0.0.2"
        self.relay.watch("cam1", b"an offer")
        self.assertIn("/v3/config/paths/replace/cam1", self.asked)
        self.address = None                            # a failed look-up doesn't interrupt anyone
        self.assertEqual(self.relay.watch("cam1", b"an offer"), b"the answer")

    def test_a_pi_nobody_can_find(self):
        self.address = None
        with self.assertRaises(relay.LiveError):
            self.relay.watch("cam1", b"an offer")

    def test_a_phone_needs_no_path(self):
        self.relay.watch("phone-aaaa", b"an offer")
        self.assertEqual(self.asked, ["/phone-aaaa/whep"])

    def test_bytes(self):
        self.assertIsNone(self.relay.received("cam1"))
        self.relay.watch("cam1", b"an offer")
        self.assertEqual(self.relay.received("cam1"), 7)

    def test_over_http(self):
        hub = hubd.Hub(self.cfg, nodes=FakeRig(self.cfg["nodes"]), sleep=lambda s: None, mic=WorkingMic())
        hub.relay.resolve = self.resolve
        hub.live_stills.grab = lambda source: b"\xff\xd8 " + source[-1].encode()
        base = self.serve(hubd.ThreadingHTTPServer(("127.0.0.1", 0), type("H", (hubd.Handler,), {"hub": hub})))

        def ask(path, body=None):
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, data=body), timeout=5) as response:
                    return response.status, response.read()
            except urllib.error.HTTPError as error:
                return error.code, error.read()
        self.assertEqual(ask("/api/live/watch/cam1", b"an offer"), (200, b"the answer"))
        self.assertEqual(ask("/api/live/watch/cam1", b"off air")[0], 502)
        self.assertIn("cam1", hub.show.failed_at)
        self.assertEqual(ask("/api/live/watch/cam99", b"an offer")[0], 400)
        self.assertEqual(json.loads(ask("/api/show", b'{"dissolve": true}')[1])["feeds"][0]["dissolve"], True)
        self.assertEqual(json.loads(ask("/api/show?after=&screen=a&feed=1")[1])["dissolve"], True)
        self.assertEqual(ask("/api/show", b'{"camera": "cam9"}')[0], 400)
        self.assertIn(b"cam1.local", ask("/api/show/still/cam1.jpg")[1])
        self.assertEqual(ask("/api/show/still/phone-zzzz.jpg")[0], 404)
        self.assertIn(b"Click to fill", ask("/screen")[1])
        self.assertIn(b"/hub/js/main.js", ask("/show/")[1])          # forwarded to the hub page
        piece = urllib.request.Request(base + "/api/phone/chunk/20261229-000000/phone-aaaa-part2/0.h264",
                                       data=b"x" * 1000000, method="PUT")
        # a phone's recording counts as that phone's traffic
        with urllib.request.urlopen(piece, timeout=5) as response:
            self.assertEqual(json.loads(response.read())["bytes"], 1000000)
        self.assertEqual(hub.traffic.pieces_rate("phone-aaaa"), 1.0)


class StillsTest(unittest.TestCase):
    def test_not_taken_more_often_than_every_few_seconds(self):
        now, taken = [0.0], []
        stills = relay.Stills({"nodes": ["cam1"], "pi_stream_url": "rtsp://%s"}, None, clock=lambda: now[0],
                              grab=lambda source: taken.append(source) or (b"one" if len(taken) == 1 else None))
        self.assertEqual([stills.get("cam1"), stills.get("cam1")], [b"one", b"one"])
        self.assertEqual(len(taken), 1)
        now[0] = 5.0
        self.assertEqual(stills.get("cam1"), b"one")   # the camera gave nothing: the last one stays
        self.assertEqual(len(taken), 2)


if __name__ == "__main__":
    unittest.main()
