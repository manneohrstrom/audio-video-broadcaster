"""The signal map's numbers (traffic.py)."""
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import traffic  # noqa: E402


class TrafficTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.port = tempfile.mkdtemp()
        os.mkdir(os.path.join(self.port, "statistics"))
        self.set_port(0, 0)
        self.answers = {"paths": [], "webrtcsessions": []}
        self.asked = []
        self.on_air = True
        self.wifi = {}
        self.traffic = traffic.Traffic(self.live_server, self.cameras, wifi_sent=lambda camera: self.wifi.get(camera),
                                       port=self.port, clock=lambda: self.now)

    def live_server(self, what):
        self.asked.append(what)
        return {"items": self.answers[what.split("/")[0]]}

    def cameras(self):
        return [{"id": "cam1", "on_air": self.on_air, "starting": False},
                {"id": "phone-aaaa", "on_air": self.on_air, "starting": False}]

    def set_port(self, received, sent):
        for name, value in (("speed", 1000), ("statistics/rx_bytes", received), ("statistics/tx_bytes", sent)):
            with open(os.path.join(self.port, name), "w") as f:
                f.write("%d\n" % value)

    def test_rates_per_camera_and_in_total(self):
        def counters(n):
            self.answers["paths"] = [{"name": "cam1", "ready": True, "bytesReceived": n * 1250000},
                                     {"name": "phone-aaaa", "ready": False}]
            self.answers["webrtcsessions"] = [
                {"id": "a", "state": "read", "path": "cam1", "bytesSent": n * 1250000},
                {"id": "b", "state": "read", "path": "cam1", "bytesSent": n * 1250000},
                {"id": "c", "state": "publish", "path": "phone-aaaa", "rtpPacketsReceived": n * 95,
                 "rtpPacketsLost": n * 5}]
            self.set_port(n * 2500000, n * 5000000)
        counters(1)
        self.traffic.sample()
        self.assertIsNone(self.traffic.snapshot()["in_mbps"])              # nothing to compare with yet
        counters(2)
        self.now += 2
        self.traffic.sample()
        seen = self.traffic.snapshot()
        self.assertEqual(seen["cameras"]["cam1"], {"on_air": True, "mbps": 5.0, "sent_mbps": None,
                                                   "recording_mbps": 0.0, "lost_percent": 0.0,
                                                   "on_screens_wifi": None})
        self.assertEqual(seen["cameras"]["phone-aaaa"]["lost_percent"], 5.0)
        self.assertEqual((seen["in_mbps"], seen["out_mbps"], seen["link_mbps"]), (10.0, 20.0, 1000))
        self.assertEqual((seen["video_in_mbps"], seen["video_out_mbps"]), (5.0, 10.0))
        self.assertEqual(self.traffic.totals(), {"net_in_mbps": 10.0, "net_out_mbps": 20.0})
        self.answers["paths"][0]["bytesReceived"] = 10                       # it started again: no nonsense
        self.now += 2
        self.traffic.sample()
        self.assertEqual(self.traffic.snapshot()["cameras"]["cam1"]["mbps"], 0.0)

    def test_the_live_server_is_left_alone_when_nothing_is_on_air(self):
        self.on_air = False
        self.traffic.sample()
        self.assertEqual(self.asked, [])

    def test_screens_report_and_go(self):
        report = {"screen": "a", "device": "Fire TV", "camera": "cam1", "mbps": 5.1, "sent_fps": 30, "shown_fps": 18,
                  "lost_percent": 0}
        self.traffic.report(report)
        self.assertEqual(self.traffic.snapshot()["screens"],
                         [{"id": "a", "name": "Fire TV", "device": "Fire TV", "camera": "cam1", "mbps": 5.1, "sent_fps": 30,
                           "shown_fps": 18, "lost_percent": 0, "height": None, "hidden": False, "silent": False,
                           "on_screens_wifi": None, "sound_mbps": 0.0}])
        self.assertEqual(self.traffic.snapshot({"a": "Kitchen"})["screens"][0]["name"], "Kitchen")
        self.now += traffic.REPORT_SEEN_S + 1
        self.assertTrue(self.traffic.snapshot()["screens"][0]["silent"])
        self.now += traffic.REPORT_KEPT_S
        self.assertEqual(self.traffic.snapshot()["screens"], [])
        for bad in ({}, {"screen": ""}, dict(report, mbps="x"), dict(report, shown_fps=-1),
                    dict(report, mbps=float("nan"))):
            with self.assertRaises(ValueError):
                self.traffic.report(bad)
        for i in range(100):
            self.traffic.report(dict(report, screen="s%d" % i))
        self.assertEqual(len(self.traffic.snapshot()["screens"]), traffic.SCREENS_AT_MOST)

    def test_who_is_on_the_screens_wifi(self):
        class Wifi:
            def name(self):
                return "Screens"

            def has(self, address):
                return {"10.0.0.1": True, "10.0.0.2": False, "10.0.0.3": True}.get(address)

            def others(self, addresses):
                return len({"10.0.0.1", "10.0.0.3", "10.0.0.4"} - set(addresses))
        self.traffic.screens_wifi = Wifi()
        self.traffic.sample()
        self.traffic.seen_at("phone-aaaa", "10.0.0.1")
        self.traffic.report({"screen": "a"}, "10.0.0.2")
        self.traffic.report({"screen": "b"})
        seen = self.traffic.snapshot()
        self.assertEqual(seen["screens_wifi"], "Screens")
        self.assertEqual({name: camera["on_screens_wifi"] for name, camera in seen["cameras"].items()},
                         {"cam1": None, "phone-aaaa": True})
        self.assertEqual([screen["on_screens_wifi"] for screen in seen["screens"]], [False, None])
        self.assertEqual(seen["others_on_screens_wifi"], 2)
        for address in ("10.0.0.1", "10.0.0.3", "10.0.0.2"):                  # three computers with the archive open
            self.traffic.count(("archive", address), 2000000)
        self.traffic.count(("sound", "a"), 1500000)
        self.now += 2
        self.traffic.sample()
        seen = self.traffic.snapshot()
        self.assertEqual(seen["other"]["out"], [{"what": "archive", "on_screens_wifi": True, "mbps": 4.0},
                                                {"what": "archive", "on_screens_wifi": False, "mbps": 2.0}])
        self.assertEqual([screen["sound_mbps"] for screen in seen["screens"]], [1.5, 0.0])
        self.assertEqual(seen["others_on_screens_wifi"], 1)                   # 10.0.0.3 is on the map now

    def test_a_pis_own_count_of_what_it_sends(self):
        def reading(n_bytes, seconds):
            self.wifi["cam1"] = {"bytes": n_bytes, "time_ns": int(seconds * 1e9)}
            self.now += 2
            self.traffic.sample()
            return self.traffic.snapshot()["cameras"]["cam1"]["sent_mbps"]
        self.assertIsNone(reading(0, 100))
        self.assertEqual(reading(1000000, 104), 2.0)
        self.assertEqual(reading(1000000, 104), 2.0)                          # the same reading again: no news
        self.assertIsNone(reading(5, 110))                                    # it restarted

    def test_what_isnt_a_camera_or_a_screen(self):
        self.uploading = False
        self.traffic.uploading = lambda: self.uploading
        sent = [0]

        def later(mbps, archive=0.0, samples=12):
            for _ in range(samples):
                self.now += 1
                if archive:
                    self.traffic.count(("archive", "10.0.0.2"), int(archive * 250000))
                self.now += 1
                sent[0] += int(mbps * 250000)
                self.set_port(0, sent[0])
                self.traffic.sample()
            return [(one["what"], round(one["mbps"])) for one in self.traffic.snapshot()["other"]["out"]]
        self.assertEqual(later(0.5), [])                                      # the pages themselves: nothing to say
        for _ in range(8):                                                    # from its first moment: only what it is
            self.assertEqual([what for what, _ in later(10.8, archive=10, samples=1)], ["archive"])
        self.assertEqual(later(10.8, archive=10), [("archive", 10)])
        self.assertEqual([what for what, _ in later(0.5, samples=3)], ["archive"])      # its average runs out
        self.assertEqual(later(30, samples=2), [])                            # a moment is nothing yet
        self.assertEqual(later(0.5), [])
        self.assertEqual(later(20), [("rest", 20)])
        self.uploading = True
        self.assertEqual(later(20, samples=1), [("youtube", 20)])
        self.assertEqual(later(1.6), [("youtube", 2)])                        # it doesn't come and go around 2
        self.assertEqual(later(0.5), [])
        self.assertEqual(later(1.5), [])

    def test_a_phones_recording_in_pieces(self):
        body = io.BytesIO(b"x" * 4000000)
        read = self.traffic.counting("phone-aaaa", body.read)
        self.assertEqual(sum(len(read(1000000)) for _ in range(4)), 4000000)
        self.traffic.sample()
        cameras = self.traffic.snapshot()["cameras"]
        self.assertEqual((cameras["phone-aaaa"]["recording_mbps"], cameras["cam1"]["recording_mbps"]), (4.0, 0.0))
        self.now += traffic.PIECES_OVER_S + 1
        self.traffic.sample()
        self.assertEqual(self.traffic.snapshot()["cameras"]["phone-aaaa"]["recording_mbps"], 0.0)

    def test_no_port(self):
        self.traffic.port = "/nowhere"
        self.traffic.sample()
        self.assertIsNone(self.traffic.snapshot()["link_mbps"])


if __name__ == "__main__":
    unittest.main()
