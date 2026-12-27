"""LIVE from the phones and the OBS setup (live_out.py)."""
import http.server
import os
import sys
import tempfile
import threading
import unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hubd  # noqa: E402
import live_out  # noqa: E402
from test_hubd import FakeRig  # noqa: E402


class LivePhonesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = hubd.load_config(None)
        self.cfg.update(state_dir=tempfile.mkdtemp(), client_head_start_s=0, sync_timeout_s=1)
        self.rig = FakeRig(self.cfg["nodes"])
        self.hub = hubd.Hub(self.cfg, nodes=self.rig, sleep=lambda s: None)

    def poll(self, state="ready"):
        return self.hub.phone_poll({"device": "phone-aaaa", "page": "pageAAAAAAAA", "state": state})

    def test_live_asks_the_phones_too(self):
        self.hub.poll_once()
        self.assertIs(self.poll()["live"], False)
        self.hub.live(True)
        self.assertIs(self.poll()["live"], True)
        self.assertTrue(self.hub.snapshot()["live"])
        self.hub.live(False)
        self.assertIs(self.poll("live")["live"], False)
        self.assertFalse(self.hub.snapshot()["live"])

    def test_rec_takes_a_live_phone_into_the_take(self):
        self.hub.record_too.set(False)          # LIVE isn't saved: REC takes over from it
        self.hub.live(True)
        self.poll("live")
        take = self.hub.rec()
        answer = self.poll("live")
        self.assertEqual((answer["cmd"]["action"], answer["cmd"]["take_id"]), ("rec", take["take_id"]))
        self.assertIs(answer["live"], False)

    def test_phones_go_live_with_every_pi_off(self):
        self.rig.post = lambda *a, **k: (_ for _ in ()).throw(OSError("timeout"))
        self.rig.offline = set(self.cfg["nodes"])
        self.hub.live(True)
        self.assertFalse(self.hub.snapshot()["live"])             # nobody at all
        self.poll()
        self.hub.live(True)
        self.assertTrue(self.hub.rig_busy())                      # ingest and uploads wait
        self.assertEqual(self.hub.lamp_inputs()[0]["live"], True)

    def test_live_for_some_cameras_leaves_the_phones_alone(self):
        self.hub.poll_once()
        self.hub.live(True, ["cam1"])
        self.assertIs(self.poll()["live"], False)

    def test_a_hub_restart_during_live_carries_on(self):
        self.hub.live(True)
        again = hubd.Hub(self.cfg, nodes=self.rig, sleep=lambda s: None)
        body = {"device": "phone-aaaa", "page": "pageAAAAAAAA", "state": "live"}
        self.assertIsNone(again.phone_poll(body)["live"])         # not known yet: the phone keeps streaming
        again.poll_once()
        self.assertIs(again.phone_poll(body)["live"], True)

    def test_addresses_for_obs(self):
        self.hub.names.set("cameras", "cam1", "Piano")
        self.hub.names.set("cameras", "phone-zzzz", "Bass")       # named, not switched on
        self.hub.live(True)
        self.poll("live")
        listed = {c["id"]: c for c in self.hub.live_cameras()}
        self.assertEqual(list(listed), ["cam1", "cam2", "cam3", "cam4", "phone-aaaa", "phone-zzzz"])
        self.assertEqual(listed["cam1"]["url"], "srt://cam1.local:8890?streamid=read:cam&latency=100000")
        self.assertEqual(listed["phone-aaaa"]["url"],
                         "srt://studio-hub.local:8890?streamid=read:phone-aaaa&latency=100000")
        self.assertEqual((listed["phone-aaaa"]["on_air"], listed["phone-zzzz"]["online"]), (True, False))


class SceneFileTest(unittest.TestCase):
    def listed(self, names):
        on = {"online": True, "on_air": False}
        return live_out.cameras({"cam1": on, "cam2": on}, {"phone-aaaa": on}, names, "studio-hub.local")

    def test_a_scene_per_camera_showing_its_own_source(self):
        file = live_out.scene_collection(self.listed({"cam1": "Piano"}))
        self.assertEqual([s["name"] for s in file["scene_order"]], ["Piano", "cam2", "phone-aaaa"])
        media = {s["uuid"]: s for s in file["sources"] if s["id"] == "ffmpeg_source"}
        scenes = {s["name"]: s for s in file["sources"] if s["id"] == "scene"}
        shown = media[scenes["Piano"]["settings"]["items"][0]["source_uuid"]]
        self.assertIn("cam1.local", shown["settings"]["input"])
        self.assertFalse(shown["settings"]["close_when_inactive"])

    def test_the_low_delay_file_shows_each_cameras_page(self):
        file = live_out.scene_collection(self.listed({}), low_delay=True)
        self.assertNotEqual(file["name"], live_out.scene_collection(self.listed({}))["name"])   # both can be imported
        pages = [s["settings"]["url"] for s in file["sources"] if s["id"] == "browser_source"]
        self.assertEqual(pages, ["http://%s/?controls=false&muted=true&autoplay=true" % p for p in
                                 ("cam1.local:8889/cam", "cam2.local:8889/cam", "studio-hub.local:8889/phone-aaaa")])
        self.assertFalse(any(s["id"] == "ffmpeg_source" for s in file["sources"]))

    def test_names_in_obs_are_unique_and_ids_stay_the_same(self):
        listed = self.listed({"cam1": "Drums", "cam2": "drums"})
        self.assertEqual(live_out.scene_names(listed)["cam2"], "drums (cam2)")
        file = live_out.scene_collection(listed)
        self.assertEqual(len({s["name"] for s in file["sources"]}), len(file["sources"]))
        self.assertEqual(file, live_out.scene_collection(listed))


class PublishTest(unittest.TestCase):
    def test_the_offer_goes_to_the_phones_own_path(self):
        seen = []

        class Whip(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, self.headers["Content-Type"],
                             self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(201 if "aaaa" in self.path else 400)
                self.end_headers()
                self.wfile.write(b"answer")

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Whip)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % server.server_port
        self.assertEqual(live_out.publish(base, "phone-aaaa", b"offer"), b"answer")
        self.assertEqual(seen, [("/phone-aaaa/whip", "application/sdp", b"offer")])
        with self.assertRaises(live_out.LiveError):
            live_out.publish(base, "phone-bbbb", b"offer")
        with self.assertRaises(ValueError):
            live_out.publish(base, "../cam1", b"offer")

    def test_no_live_server(self):
        with self.assertRaises(live_out.LiveError):
            live_out.publish("http://127.0.0.1:9", "phone-aaaa", b"offer", timeout=1)


if __name__ == "__main__":
    unittest.main()
