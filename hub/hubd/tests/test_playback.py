"""Playing a take on the screens (playback.py) and one camera's file into the live server (playback_feed.py)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hubd  # noqa: E402
import playback  # noqa: E402
import playback_feed  # noqa: E402
from test_hubd import FakeRig  # noqa: E402
from working_mic import WorkingMic  # noqa: E402

TAKE = "20261207-204906"
SPANS = {"cam1": (0.0, 100.0), "cam2": (0.03, 102.5), "phone-aaaa": (30.0, 60.0)}


class FakeRelay:
    def __init__(self):
        self.paths, self.offers = {}, []

    def start_on_demand(self, path, command):
        self.paths[path] = command

    def remove_paths(self, beginning):
        self.paths = {path: command for path, command in self.paths.items() if not path.startswith(beginning)}

    def received_on(self, path):
        return 7 if path in self.paths else None

    def exchange(self, path, offer, timeout, who):
        self.offers.append(path)
        return b"the answer"


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        self.now, self.mounted, self.leases = 1000.0, True, 0
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        self.folder, self.light = os.path.join(root, "drive"), os.path.join(root, "proxies")
        for folder, ending in ((self.folder, ".mov"), (os.path.join(self.light, TAKE), ".mp4")):
            os.makedirs(folder)
            for camera in SPANS:
                open(os.path.join(folder, camera + ending), "w").close()
        for other in ("take.json", "cam1.motion.json", "cam3.mp4.part"):
            open(os.path.join(self.light, TAKE, other), "w").close()
        self.relay = FakeRelay()
        self.playback = playback.Playback(
            self.relay, lambda take: self.folder, self.light, lambda: self.mounted, lambda: self.mounted, self.lease,
            clock=lambda: self.now, probe=lambda path: SPANS[os.path.basename(path).split(".")[0]])

    def lease(self):
        self.leases += 1

    def on_air(self):
        return [camera["id"] for camera in self.playback.cameras() if camera["on_air"]]

    def test_nothing_plays(self):
        self.assertEqual((self.playback.status(), self.playback.cameras(), self.playback.lead(),
                          self.playback.received("cam1"), self.playback.still("cam1")), (None,) * 5)
        self.playback.stop()

    def test_cameras_are_on_air_while_they_have_a_picture(self):
        self.playback.start(TAKE)
        self.assertEqual(self.on_air(), ["cam1", "cam2"])                      # already in the lead-in
        self.now += playback.LEAD_IN_S + 40
        self.assertEqual(self.on_air(), ["cam1", "cam2", "phone-aaaa"])
        self.assertEqual(self.playback.status(), {"take": TAKE, "quality": "full", "length_s": 100.0, "position_s": 40.0, "cameras": 3})
        self.now += 20
        self.assertEqual(self.on_air(), ["cam1", "cam2"])                      # it had left the take
        self.now += 39.9
        self.assertEqual(self.on_air(), ["cam1", "cam2"])                      # to the very end
        self.now += 0.1 + 100 * 7
        self.assertEqual((self.on_air(), self.playback.status()["position_s"]), (["cam1", "cam2"], 0.0))
        self.now += 35
        self.assertEqual(self.on_air(), ["cam1", "cam2", "phone-aaaa"])        # and round again

    def test_every_camera_follows_the_same_clock(self):
        self.playback.start(TAKE)
        self.now += 10
        self.assertEqual(self.playback.watch("cam1", b"an offer"), b"the answer")
        self.now += 25
        self.playback.watch("cam2", b"an offer")
        first, second = self.relay.paths.values()
        self.assertTrue(first.endswith("cam1.mov 1003.000 100.000"), first)
        self.assertTrue(second.endswith("cam2.mov 1003.000 100.000"), second)
        self.assertEqual(self.playback.received("cam1"), 7)
        with self.assertRaises(ValueError):
            self.playback.watch("cam9", b"an offer")

    def test_a_stream_goes_on_from_round_to_round_and_stop_ends_it(self):
        self.playback.start(TAKE)
        self.playback.watch("cam1", b"an offer")
        self.now += playback.LEAD_IN_S + 100 * 3
        self.playback.watch("cam1", b"an offer")
        self.assertEqual((len(set(self.relay.offers)), len(self.relay.paths)), (1, 1))
        self.playback.stop()
        self.assertEqual((self.relay.paths, self.playback.status()), ({}, None))

    def test_another_quality_goes_on_from_the_same_moment(self):
        self.playback.start(TAKE)
        self.now += 43
        self.assertEqual(self.playback.start(TAKE, "light")["position_s"], 40.0)
        self.playback.watch("cam1", b"an offer")
        self.assertIn("cam1.mp4", next(iter(self.relay.paths.values())))
        self.assertEqual(self.playback.start(TAKE, "light")["cameras"], 3)     # only finished copies count

    def test_the_drive(self):
        self.playback.start(TAKE)
        self.now += playback.LEASE_EVERY_S
        self.playback.cameras()
        self.assertEqual(self.leases, 1)
        self.mounted = False
        self.assertIsNotNone(self.playback.cameras())
        self.now += playback.DRIVE_GONE_S
        self.assertIsNone(self.playback.cameras())
        with self.assertRaises(playback.PlaybackError):
            self.playback.start(TAKE)
        self.assertEqual(self.playback.start(TAKE, "light")["quality"], "light")
        with self.assertRaises(playback.PlaybackError):
            self.playback.start("20260101-000000", "light")

    def test_small_pictures_come_from_the_light_copy(self):
        self.playback.start(TAKE)
        self.now += playback.LEAD_IN_S + 5
        self.assertEqual(self.playback.still("cam1")[3:], ["5.000", "-i", os.path.join(self.light, TAKE, "cam1.mp4")])
        self.assertEqual(self.playback.still("phone-aaaa")[3], "30.000")       # before it joined: its first picture


class OnTheHubTest(unittest.TestCase):
    """REC and LIVE come first; the show gets the take's cameras."""

    def setUp(self):
        cfg = hubd.load_config(None)
        cfg.update(state_dir=tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, cfg["state_dir"])
        self.rig = FakeRig(cfg["nodes"])
        self.hub = hubd.Hub(cfg, nodes=self.rig, sleep=lambda s: None, mic=WorkingMic())
        self.hub.relay = self.hub.playback.relay = FakeRelay()
        self.hub.playback.probe = lambda path: (0.0, 100.0)
        folder = os.path.join(cfg["state_dir"], "proxies", TAKE)
        os.makedirs(folder)
        for camera in ("cam1", "cam2"):
            open(os.path.join(folder, camera + ".mp4"), "w").close()
        self.hub.poll_once()

    def test_the_show_gets_the_takes_cameras_until_rec_or_live(self):
        for action in (self.hub.rec, lambda: self.hub.live(True)):
            self.hub.play(TAKE, "light")
            self.assertEqual([(c["id"], c["on_air"]) for c in self.hub.show_cameras()], [("cam1", True), ("cam2", True)])
            self.assertFalse(any(c["on_air"] for c in self.hub.live_cameras()))          # the monitor's map says how it is
            self.assertEqual(self.hub.show.lead(), playback.LEAD_S["light"])
            self.assertEqual(self.hub.watch_live("cam1", b"an offer"), b"the answer")
            self.assertIn("it's playing on the screens: stop it first", self.hub.delete_blockers(TAKE))
            action()
            self.assertIsNone(self.hub.playback.status())
            with self.assertRaises(hubd.Refused):
                self.hub.play(TAKE, "light")
            self.hub.stop_everything()

    def test_a_take_that_isnt_there(self):
        with self.assertRaises(hubd.Refused):
            self.hub.play("20260101-000000", "light")


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class FeedTest(unittest.TestCase):
    """A file that starts 5 s into the take, as a phone's does that joined late."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.file = os.path.join(cls.folder, "phone-aaaa.mov")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=30:duration=8", "-c:v",
                        "libx264", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-bf", "0", "-pix_fmt", "yuv420p",
                        "-output_ts_offset", "5", "-movie_timescale", "90000", cls.file], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)

    def test_when_it_starts_and_ends(self):
        start, end = playback.probe_file(self.file)
        self.assertAlmostEqual(start, 5, delta=0.05)
        self.assertAlmostEqual(end, 13, delta=0.1)
        self.assertIsNone(playback.probe_file(__file__))

    def test_it_starts_at_the_next_keyframe(self):
        times = playback_feed.keyframes(self.file, 7.5)
        at = playback_feed.next_keyframe(times, 7.5)
        self.assertAlmostEqual(at, 9, delta=0.05)
        self.assertAlmostEqual(playback_feed.next_keyframe(playback_feed.keyframes(self.file, -3), -3), 5, delta=0.05)
        self.assertIsNone(playback_feed.next_keyframe(times, 99))

    def test_near_the_end_it_starts_with_the_next_round(self):
        for since, wanted in ((7.5, (9, 9)), (12 * 4 + 5.5, (7, 12 * 4 + 7)), (12 * 4 + 11.5, (5, 12 * 5 + 5))):
            at, shown = playback_feed.where_to_start(self.file, since, 12)
            self.assertAlmostEqual(at, wanted[0], delta=0.05)
            self.assertAlmostEqual(shown, wanted[1], delta=0.05)

    def test_it_loops_without_a_break(self):
        command = playback_feed.ffmpeg_command("-")
        command = [part for part in command[:command.index("-c")] if part != "-re"] + ["-c", "copy", "-f", "framecrc", "-"]
        with mock.patch.object(playback_feed, "LOOPS_FOR_S", 2 * 12):
            rounds = playback_feed.loop_list(self.file, 9.0, 12)
        sent = subprocess.run(command, input=rounds, capture_output=True, text=True, check=True).stdout
        tick = float(next(line for line in sent.splitlines() if line.startswith("#tb 0")).split("/")[1])
        times = [int(line.split(",")[2]) / tick for line in sent.splitlines() if not line.startswith("#")]
        steps = [round(after - before, 2) for before, after in zip(times, times[1:])]
        self.assertAlmostEqual(times[90] - times[0], 3 + 5, delta=0.05)        # this file has no picture for its first 5 s
        self.assertAlmostEqual(times[90 + 210] - times[90], 12, delta=0.05)    # every round is as long as it was told
        self.assertEqual(sorted(steps)[-2:], [5.03, 5.03])


if __name__ == "__main__":
    unittest.main()
