"""Playing an edit on the screens (playback.py) and one camera's file into the live server (playback_feed.py)."""
import array
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hubd  # noqa: E402
import playback  # noqa: E402
import playback_feed  # noqa: E402
import playback_sound  # noqa: E402
import playlist  # noqa: E402
from test_hubd import FakeRig  # noqa: E402
from working_mic import WorkingMic  # noqa: E402

TAKE, OTHER, THIRD = "20261207-204906", "20261207-193313", "20261207-190653"
S = 1_000_000_000
# As in a real take: the phone was recording 3.4 s before the Pis, whose files begin at almost the same
# moment. Another phone joined half way and left early.
RECORDED = {"cam1": (10.0, 110.03), "cam2": (10.03, 112.5), "phone-aaaa": (6.63, 113.0), "phone-bbbb": (40.0, 70.0)}
TIMES = {camera: [int(first * S), int(first * S), int((last - playback.FRAME_S) * S)]
         for camera, (first, last) in RECORDED.items()}


def part(take=TAKE, in_s=None, out_s=None, audio_s=(0, 200), **more):
    """What editor_projects.part gives, with the times in seconds."""
    at = [None if s is None else int(s * S) for s in (*audio_s, in_s, out_s)]
    return dict({"item": take + "/track-1/latest", "take": take, "audio": "mix.mp3"},
                **dict(zip(("audio_start_ns", "audio_end_ns", "in_ns", "out_ns"), at)), **more)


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
        self.now, self.mounted, self.leases, self.changes = 1000.0, True, 0, 0
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        self.folder, self.light = os.path.join(root, "drive"), os.path.join(root, "proxies")
        for folder, ending in ((self.folder, ".mov"), (os.path.join(self.light, TAKE), ".mp4")):
            os.makedirs(folder)
            for camera in RECORDED:
                open(os.path.join(folder, camera + ending), "w").close()
        for other in ("take.json", "cam1.motion.json", "cam3.mp4.part"):
            open(os.path.join(self.light, TAKE, other), "w").close()
        self.relay = FakeRelay()
        self.playback = playback.Playback(
            self.relay, lambda take: self.folder, self.light, self.read_times, lambda: self.mounted,
            lambda: self.mounted, self.lease, started=self.started, clock=lambda: self.now,
            keyframes=lambda path, at_s: self.keyframes(path, at_s))

    def keyframes(self, path, at_s):
        return [math.ceil(at_s) + more for more in range(4)]

    def read_times(self, take):
        if not self.mounted:
            raise ValueError("the STUDIO drive isn't plugged in")
        return TIMES

    def lease(self):
        self.leases += 1

    def started(self):
        self.changes += 1

    def play(self, take=TAKE, quality="full", **points):
        self.playback.play(self.playback.prepare(part(take, **points), quality))
        return self.playback.status()

    def on_air(self):
        return [camera["id"] for camera in self.playback.cameras() if camera["on_air"]]

    def test_nothing_plays(self):
        self.assertEqual((self.playback.status(), self.playback.cameras(), self.playback.lead(), self.playback.rounds(),
                          self.playback.sound_now(), self.playback.received("cam1"), self.playback.still("cam1")),
                         (None,) * 7)
        self.playback.stop()

    def test_cameras_are_on_air_while_they_have_a_picture(self):
        self.play()
        self.assertEqual(self.on_air(), [])                                    # the last take's picture goes away
        self.now += playback.DARK_S
        together = ["cam1", "cam2", "phone-aaaa"]
        self.assertEqual(self.on_air(), together)                              # the screens connect
        self.now += playback.LEAD_IN_S - playback.DARK_S + 40
        self.assertEqual(self.on_air(), together + ["phone-bbbb"])
        self.assertEqual(self.playback.status(), {"item": TAKE + "/track-1/latest", "take": TAKE, "quality": "full", "length_s": 100.0, "position_s": 40.0,
                                                  "cameras": 4})
        self.now += 20
        self.assertEqual(self.on_air(), together)                              # it had left the take
        self.now += 39.9
        self.assertEqual((self.on_air(), self.playback.rounds()), (together, 0))
        self.now += 100 * 7
        self.assertEqual((self.on_air(), self.playback.rounds()), (together, 7))

    def test_every_camera_shows_the_same_moment(self):
        """What each file is at, at one moment of the hub's clock, must have been recorded at one moment."""
        self.play()
        for camera in RECORDED:
            self.playback.watch(camera, b"an offer")
        moments = set()
        for path, command in self.relay.paths.items():
            _, _, file, shown_at, from_s, length_s = command.split()
            camera = os.path.basename(file)[:-len(".mov")]
            self.assertEqual(float(length_s), 100.0, camera)
            at_1050 = float(from_s) + 1050 - float(shown_at)                   # the second of the file shown then
            moments.add(round(TIMES[camera][0] / S + at_1050, 2))
        self.assertEqual(moments, {round(10.03 + 1050 - self.playback.zero_at(), 2)})
        self.assertEqual(self.playback.received("cam1"), 7)
        with self.assertRaises(ValueError):
            self.playback.watch("cam9", b"an offer")

    def test_from_the_in_point_to_the_out_point(self):
        """The Pis have their keyframes together every 2 s, 1.2 s before the in point; the phone has its own."""
        def keyframes(path, at_s):
            first, every = (0.3, 1) if "phone" in path else (0, 2)
            return [at for at in (first + every * n for n in range(99)) if at_s - 2.2 <= at <= at_s + 4]
        self.keyframes = keyframes
        times = dict(TIMES, cam2=[int(10.0 * S), int(10.03 * S), TIMES["cam2"][2]])
        with mock.patch.object(self, "read_times", lambda take: times):
            self.playback.read_times = self.read_times
            status = self.play(in_s=31.2, out_s=39.5)
        playing = self.playback.now_playing
        self.assertEqual((playing["begin_ns"], round(playing["silent_s"], 3), status["length_s"]), (30 * S, 1.2, 9.5))
        self.assertEqual({camera: file["from_s"] for camera, file in playing["files"].items()},
                         {"cam1": 20, "cam2": 20, "phone-aaaa": 23.3})        # the phone that joined later isn't in it
        self.now += playback.LEAD_IN_S + 9.5 * 4 + 1
        self.assertEqual(self.on_air(), ["cam1", "cam2", "phone-aaaa"])

    def test_in_and_out_points_without_video(self):
        for points in ({"in_s": 150, "out_s": 190}, {"audio_s": (300, 400)}, {"in_s": 40, "out_s": 60, "audio_s": (0, 40.5)}):
            with self.assertRaises(playback.PlaybackError):
                self.play(**points)
        self.assertEqual(self.play(out_s=60)["length_s"], 50.0)                # from when all were recording
        self.assertEqual(self.play(OTHER, audio_s=(20, 50))["length_s"], 30.0)

    def test_a_stream_goes_on_from_round_to_round_and_stop_ends_it(self):
        self.play()
        self.playback.watch("cam1", b"an offer")
        self.now += playback.LEAD_IN_S + 100 * 3
        self.playback.watch("cam1", b"an offer")
        self.assertEqual((len(set(self.relay.offers)), len(self.relay.paths)), (1, 1))
        self.playback.stop()
        self.assertEqual((self.relay.paths, self.playback.status()), ({}, None))

    def test_another_quality_goes_on_from_the_same_moment(self):
        self.play()
        self.now += playback.LEAD_IN_S + 40
        self.assertEqual(self.play(quality="light")["position_s"], 40.0)
        self.playback.watch("cam1", b"an offer")
        self.assertIn("cam1.mp4", next(iter(self.relay.paths.values())))
        self.assertEqual((self.playback.status()["cameras"], self.changes), (4, 1))        # only finished copies count

    def test_the_drive(self):
        self.play()
        self.now += playback.LEASE_EVERY_S
        self.playback.cameras()
        self.assertEqual(self.leases, 1)
        self.mounted = False
        self.assertIsNotNone(self.playback.cameras())
        self.now += playback.DRIVE_GONE_S
        self.assertIsNone(self.playback.cameras())
        with self.assertRaises(playback.PlaybackError):
            self.play()
        self.assertEqual(self.play(quality="light")["quality"], "light")       # it was read once, so the hub knows it
        with self.assertRaises(playback.PlaybackError):
            self.play("20260101-000000", "light")

    def test_small_pictures_come_from_the_light_copy(self):
        self.play()
        self.now += playback.LEAD_IN_S + 5
        self.assertEqual(self.playback.still("cam2")[3:], ["5.000", "-i", os.path.join(self.light, TAKE, "cam2.mp4")])
        self.assertEqual(self.playback.still("phone-aaaa")[3], "8.400")        # 3.4 s further into its own file
        self.assertEqual(self.playback.still("phone-bbbb")[3], "0.000")        # before it joined: its first picture


class FakeSound:
    def __init__(self):
        self.made, self.kept = [], None

    def make(self, prepared):
        self.made.append(prepared["item"])

    def keep(self, items):
        self.kept = list(items)


class FakePlayback:
    """Everything lasts 100 s and starts at once."""

    def __init__(self, clock):
        self.clock, self.now_playing, self.broken, self.played = clock, None, set(), []

    def prepare(self, wanted, quality):
        if wanted["item"] in self.broken:
            raise playback.PlaybackError("this take isn't on the drive")
        return {"item": wanted["item"], "part": wanted, "quality": quality}

    def play(self, prepared):
        self.now_playing = dict(prepared, since=self.clock())
        self.played.append(prepared["item"])

    def stop(self):
        self.now_playing = None

    def rounds(self):
        return self.now_playing and int((self.clock() - self.now_playing["since"]) // 100)

    def status(self):
        return self.now_playing and {"item": self.now_playing["item"], "length_s": 100,
                                     "position_s": (self.clock() - self.now_playing["since"]) % 100}


# Two of the same take: an edit as it is now, and the story of a checkpoint
ONE, TWO, THREE = TAKE + "/track-1/latest", TAKE + "/track-1/20261231-101500-2/story", OTHER + "/track-1/20261231-101500"


class PlaylistTest(unittest.TestCase):
    def setUp(self):
        self.now, self.free, self.gone = 0.0, True, set()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        self.path = os.path.join(folder, "playlist.json")
        self.playback, self.sound = FakePlayback(lambda: self.now), FakeSound()
        self.list = self.new()

    def new(self):
        return playlist.Playlist(self.path, self.playback, self.sound, self.part_of, allowed=lambda: self.free, spawn=lambda work: work())

    def part_of(self, item):
        if item in self.gone:
            raise ValueError("that checkpoint isn't there any more")
        return {"item": item}

    def go(self, seconds):
        for _ in range(int(seconds / 0.25)):
            self.now += 0.25
            self.list.tick()

    def add(self, *items):
        for item in items:
            self.list.change({"add": item})

    def test_the_list_is_kept_and_put_in_order(self):
        self.add(ONE, TWO, TWO, THREE)
        self.list.change({"order": [THREE, ONE]})                             # sent before the page knew of TWO
        self.list.change({"quality": "light"})
        self.assertEqual(self.list.items, [THREE, ONE, TWO])
        again = self.new()
        self.assertEqual((again.items, again.quality), ([THREE, ONE, TWO], "light"))
        self.assertIsNone(self.playback.status())                              # adding doesn't start anything
        for bad in ({"add": TAKE}, {"add": TAKE + "/../latest"}, {"add": ONE + "/story"}, {"order": [ONE, ONE]}, {"play": THREE + "-2"},
                    {"quality": "best"}, {}):
            with self.assertRaises(ValueError):
                self.list.change(bad)

    def test_one_take_after_another_round_and_round(self):
        self.add(ONE, TWO)
        self.list.change({"play": True})
        self.go(350)
        self.assertEqual(self.playback.played, [ONE, TWO, ONE, TWO])
        self.assertEqual(self.sound.made[1], TWO)                    # made before it was needed

    def test_one_alone_loops_by_itself_until_another_is_added(self):
        self.add(ONE)
        self.list.change({"play": True})
        self.go(330)
        self.assertEqual(self.playback.played, [ONE])
        self.add(TWO)
        self.go(60)
        self.assertEqual(self.playback.played, [ONE])                         # to the end of this round
        self.go(15)
        self.assertEqual(self.playback.played, [ONE, TWO])

    def test_a_new_order_shortly_before_the_end(self):
        self.add(ONE, TWO, THREE)
        self.list.change({"play": True})
        self.go(90)
        self.list.change({"order": [ONE, THREE, TWO]})
        self.go(20)
        self.assertEqual(self.playback.played, [ONE, THREE])

    def test_removing_the_one_that_plays(self):
        self.add(ONE, TWO)
        self.list.change({"play": ONE})
        self.list.change({"remove": ONE})
        self.assertEqual((self.playback.played, self.sound.kept), ([ONE, TWO], [TWO]))
        self.list.change({"remove": TWO})
        self.assertIsNone(self.playback.status())

    def test_a_take_that_cant_be_played_is_passed_over(self):
        self.add(ONE, TWO, THREE)
        self.playback.broken = {TWO}
        self.list.change({"play": True})
        self.go(110)
        self.assertEqual((self.playback.played, self.list.message["item"]), ([ONE, THREE], TWO))
        self.playback.broken = {ONE, TWO}
        self.go(200)
        self.assertEqual(self.playback.played, [ONE, THREE])                  # none of the others: it goes round again
        self.playback.broken = set()
        self.go(100)
        self.assertEqual(self.playback.played, [ONE, THREE, ONE])

    def test_a_checkpoint_or_edit_that_is_deleted(self):
        self.add(ONE, TWO, THREE)
        self.list.change({"play": True})
        self.gone = {TWO}
        self.go(110)
        self.assertEqual(self.playback.played, [ONE, THREE])
        self.assertIn("isn't there any more", self.list.message["why"])
        self.list.forget(TAKE, "track")                                        # another edit, whose name begins the same
        self.assertEqual(self.list.items, [ONE, TWO, THREE])
        self.list.forget(TAKE, "track-1")
        self.assertEqual(self.list.items, [THREE])
        self.list.forget(OTHER)
        self.assertEqual((self.list.items, self.playback.status()), ([], None))

    def test_rec_and_live_come_first(self):
        self.add(ONE, TWO)
        self.list.change({"play": True})
        self.go(90)
        self.playback.stop()                                                   # REC
        self.free = False
        self.go(50)
        self.assertEqual(self.playback.played, [ONE])
        with self.assertRaises(playback.PlaybackError):
            self.list.change({"play": True})


class OnTheHubTest(unittest.TestCase):
    """REC and LIVE come first; the show gets the take's cameras."""

    def setUp(self):
        cfg = hubd.load_config(None)
        cfg.update(state_dir=tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, cfg["state_dir"])
        self.rig = FakeRig(cfg["nodes"])
        self.hub = hubd.Hub(cfg, nodes=self.rig, sleep=lambda s: None, mic=WorkingMic())
        self.hub.relay = self.hub.playback.relay = FakeRelay()
        self.hub.playback.keyframes = lambda path, at_s: [0.0]
        self.hub.playback.read_times = lambda take: TIMES
        self.hub.spawn = lambda work, *given: work(*given)
        self.hub.playlist.part_of = lambda item: part(item=item)
        self.hub.playlist.add(ONE)
        self.hub.playlist.change({"quality": "light"})
        folder = os.path.join(cfg["state_dir"], "proxies", TAKE)
        os.makedirs(folder)
        for camera in ("cam1", "cam2"):
            open(os.path.join(folder, camera + ".mp4"), "w").close()
        self.hub.poll_once()

    def test_the_show_gets_the_takes_cameras_until_rec_or_live(self):
        for action in (self.hub.rec, lambda: self.hub.live(True)):
            self.hub.playlist.play(True)
            started_at = self.hub.playback.now_playing["started_at"]
            self.hub.playback.now_playing["started_at"] = started_at - playback.DARK_S
            self.assertEqual([(c["id"], c["on_air"]) for c in self.hub.show_cameras()], [("cam1", True), ("cam2", True)])
            self.assertFalse(any(c["on_air"] for c in self.hub.live_cameras()))          # the monitor's map says how it is
            self.assertEqual(self.hub.show.lead(), playback.LEAD_S["light"])
            self.assertEqual(self.hub.watch_live("cam1", b"an offer"), b"the answer")
            self.assertIn("it's playing on the screens: stop it first", self.hub.delete_blockers(TAKE))
            with self.assertRaisesRegex(hubd.Refused, "playing on the screens"):
                self.hub.request_delete_song(TAKE, "track-1")
            action()
            self.assertIsNone(self.hub.playback.status())
            with self.assertRaises(playback.PlaybackError):
                self.hub.playlist.play(True)
            self.hub.stop_everything()


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class FeedTest(unittest.TestCase):
    """A phone's file, 20 s with a keyframe every second, in a take that begins 3.4 s into it."""
    ODD = 0.027711                      # as in a real one: its frames aren't at round times

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.file = os.path.join(cls.folder, "phone-aaaa.mov")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=30:duration=20", "-c:v",
                        "libx264", "-g", "30", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "0", "-pix_fmt", "yuv420p",
                        "-output_ts_offset", str(cls.ODD), "-movie_timescale", "90000", cls.file], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)

    def test_where_its_loop_begins(self):
        for at_s, wanted in ((3.4, 4), (4.05, 4), (0.0, 0), (15.9, 16)):       # 4.05: to the frame is enough
            listed = [int(at * S) for at in playback_feed.keyframes_around(self.file, at_s)]
            self.assertAlmostEqual(playback.next_picture(listed, at_s * S) / S, wanted + self.ODD, delta=0.01)
            self.assertLessEqual(listed[0], max(at_s - 1, 0.03) * S)       # and the ones shortly before it
        self.assertEqual(playback_feed.keyframes_around(__file__, 0.0), [])

    def test_it_starts_at_the_next_keyframe(self):
        for since, wanted in ((-3, (4, 0)), (2.5, (7, 3)), (12 * 4 + 5.5, (10, 12 * 4 + 6)), (12 * 4 + 11.5, (4, 12 * 5))):
            at, shown = playback_feed.where_to_start(self.file, since, 4 + self.ODD, 12)
            self.assertAlmostEqual(at, wanted[0] + self.ODD, delta=0.01)
            self.assertAlmostEqual(shown, wanted[1], delta=0.01)

    def test_it_loops_without_a_break(self):
        command = playback_feed.ffmpeg_command("-", "-")
        command = command[:command.index("-readrate")] + command[command.index("-protocol_whitelist"):command.index("wav") - 1]
        with mock.patch.object(playback_feed, "LOOPS_FOR_S", 2 * 12):
            rounds = playback_feed.loop_list(self.file, 7 + self.ODD, 4 + self.ODD, 12)
        sent = subprocess.run(command + ["-c", "copy", "-f", "framecrc", "-"], input=rounds, capture_output=True, text=True,
                              check=True).stdout
        tick = float(next(line for line in sent.splitlines() if line.startswith("#tb 0")).split("/")[1])
        times = [int(line.split(",")[2]) / tick for line in sent.splitlines() if not line.startswith("#")]
        self.assertAlmostEqual(times[0], 0, delta=0.01)
        self.assertAlmostEqual(times[-1], 9 + 24, delta=0.05)
        self.assertEqual(len(times), 33 * 30)
        self.assertLess(max(after - before for before, after in zip(times, times[1:])), 0.05)

    def test_the_signal_comes_when_it_should(self):
        at = time.time() + 0.4
        with os.fdopen(playback_feed.signal_at(at), "rb") as waiting:
            self.assertEqual(waiting.read(), playback_feed.SIGNAL)
        os.wait()
        self.assertAlmostEqual(time.time(), at, delta=0.05)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class SoundTest(unittest.TestCase):
    """A mix with one loud click 2 s into it."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.mix = os.path.join(self.root, "a 'mix'.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc='between(t,2,2.01)':d=6:s=44100",
                        self.mix], check=True)
        self.logged = []
        self.folder = os.path.join(self.root, "playback")
        self.sound = playback_sound.Sound(self.folder, self.logged.append)

    def make(self, item=ONE, begin_s=99.25, length_s=5.0, silent_s=0.0, audio=None):
        self.sound.make({"item": item, "take": item[:15], "begin_ns": int(begin_s * S), "length_s": length_s, "silent_s": silent_s,
                         "part": {"audio": audio or self.mix, "audio_start_ns": 100 * S}})
        return self.sound.url(item)

    def click(self, begin_s, silent_s=0.0, length_s=5.0):
        """The second of the round the click is at, None without one."""
        with open(self.sound.path(self.make(ONE, begin_s, length_s, silent_s).rsplit("/", 1)[1]), "rb") as f:
            samples = array.array("h", f.read())
        self.assertEqual(len(samples), round(length_s * playback_sound.RATE) * 2)
        loud = next((number for number, value in enumerate(samples) if abs(value) > 8000), None)
        return loud if loud is None else loud / 2 / playback_sound.RATE

    def test_the_mix_is_where_it_is_in_the_edit(self):
        self.assertAlmostEqual(self.click(99.25), 2.75, delta=0.002)
        self.assertAlmostEqual(self.click(101.5), 0.5, delta=0.002)
        self.assertIsNone(self.click(103))

    def test_nothing_is_heard_before_the_in_point(self):
        self.assertAlmostEqual(self.click(101, silent_s=0.9), 1.0, delta=0.002)
        self.assertIsNone(self.click(101, silent_s=1.2))

    def test_a_file_for_each_item_and_no_more(self):
        first, story = self.make(ONE), self.make(TWO, begin_s=101)
        self.assertEqual((self.make(ONE), len(os.listdir(self.folder))), (first, 2))
        self.assertNotEqual(self.make(ONE, begin_s=100), first)                # the edit was changed
        self.assertEqual((len(os.listdir(self.folder)), self.sound.url(TWO)), (2, story))
        self.sound.keep([TWO])
        self.assertEqual((os.listdir(self.folder), self.sound.url(ONE)), ([story.rsplit("/", 1)[1]], None))
        self.sound.keep([THREE])
        self.assertEqual(os.listdir(self.folder), [])

    def test_sound_that_cant_be_read_is_silence(self):
        self.assertIsNone(self.make(audio=__file__))
        self.assertIsNone(self.make(audio=self.mix + ".gone"))
        self.assertEqual(len(self.logged), 2)
        self.assertIsNone(self.sound.path("../songs.json"))


if __name__ == "__main__":
    unittest.main()
