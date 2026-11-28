"""A phone's uploaded pieces joined by ingest (phone_join.py): the video, the frame times and
the timing that lines the phone up with the Pis. (These were hubd's join tests until
2026-11-28, when the join moved into ingest.)"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import phone_join  # noqa: E402

T0 = 1_794_779_424_000_000_000          # hub ns at page perf 0


def clock_samples(n=10, rtt=8.0, t0=T0):
    return [{"perf_ms": 5000.0 + 1000 * k, "hub_ns": t0 + (5000 + 1000 * k) * 1_000_000, "rtt_ms": rtt + k % 3}
            for k in range(n)]


def stage_pieces(d, n=3, per=60, drop_at=None, cam_offset_ms=-800_000.0, delivery_ms=4.0, delay_ms=40.0, t0=T0,
                 label=None, take_id=None):
    """A part folder as hubd leaves it at finish: the pieces, finish.json and the staged manifest.
    Frame i is captured at perf 6000 + i*33.333 ms, which is hub time t0 + 6 s."""
    os.makedirs(os.path.join(d, "chunks"))
    i = 0
    for s in range(n):
        frames = []
        for _ in range(per):
            if drop_at is not None and i == drop_at:
                i += 2                                   # two frames lost
            capture = 6000 + i * 1000 / 30
            frames.append({"ts_us": round((capture + cam_offset_ms) * 1000), "arr_ms": capture + delivery_ms, "key": not frames})
            i += 1
        with open(os.path.join(d, "chunks", "%06d.h264" % s), "wb") as f:
            f.write(b"\x00\x00\x00\x01" + bytes([s]) * 50)
        with open(os.path.join(d, "chunks", "%06d.json" % s), "w") as f:
            json.dump({"frames": frames}, f)
    phone_join.write_json(os.path.join(d, "finish.json"), {"clock": clock_samples(t0=t0), "chunks": n, "capture_delay_ms": delay_ms})
    phone_join.write_json(os.path.join(d, "manifest.json"), {"source": "phone", "camera": os.path.basename(d), "complete": True,
                                                             "joined": False, "chunks": n, "frames": n * per, "mount": "tripod",
                                                             "label": label, "take_id": take_id})


class PhoneJoinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.d = os.path.join(self.tmp, "phone1")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fit_clock_offset_and_drift(self):
        fn, info = phone_join.fit_clock(clock_samples())
        self.assertEqual(fn(6000.0), T0 + 6_000_000_000)
        self.assertEqual(info["drift_ppm"], 0.0)
        drift = [dict(s, hub_ns=s["hub_ns"] + int(s["perf_ms"] * 10)) for s in clock_samples(200)]   # +10 ppm
        _, info = phone_join.fit_clock(drift)
        self.assertAlmostEqual(info["drift_ppm"], 10.0, delta=0.5)
        with self.assertRaises(phone_join.JoinError):
            phone_join.fit_clock([])

    def test_join_corrects_the_delay_and_finds_gaps(self):
        stage_pieces(self.d, drop_at=100)
        seen = []
        man = phone_join.join(self.d, progress=seen.append)
        self.assertEqual((man["joined"], man["frames"], man["dropped_frames"]), (True, 180, 2))
        self.assertEqual(man["gaps"][0]["after_frame"], 99)
        # first frame captured at perf 6000 ms; the earliest arrival is 4 ms later, and the
        # fixed 40 ms capture delay (stamped by hubd in finish.json) is subtracted on top of that.
        self.assertAlmostEqual(man["first_frame_wallclock_raw_ns"], T0 + 6_004_000_000, delta=1000)   # µs-rounded test frames
        self.assertEqual(man["first_frame_wallclock_raw_ns"] - man["first_frame_wallclock_ns"], 40_000_000)
        self.assertEqual(man["mount"], "tripod")                              # the staged fields are kept
        self.assertEqual(sorted(os.listdir(self.d)), ["finish.json", "manifest.json", "video.h264", "video.pts"])
        with open(os.path.join(self.d, "video.pts")) as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "# timecode format v2")
        self.assertEqual(len([line for line in lines[1:] if line]), 180)
        self.assertEqual(os.path.getsize(os.path.join(self.d, "video.h264")), 3 * 54)
        self.assertEqual(seen[-1], 1.0)
        with open(os.path.join(self.d, "manifest.json")) as f:
            self.assertEqual(json.load(f), man)
        self.assertEqual(phone_join.join(self.d), man)                        # again: already joined

    def test_the_delay_is_the_models(self):
        stage_pieces(self.d, delay_ms=25.0)
        man = phone_join.join(self.d)
        self.assertEqual(man["first_frame_wallclock_raw_ns"] - man["first_frame_wallclock_ns"], 25_000_000)

    def test_a_join_cut_off_runs_again_from_the_pieces(self):
        stage_pieces(self.d)
        with open(os.path.join(self.d, "video.h264.part"), "wb") as f:      # cut off half way
            f.write(b"half")
        self.assertEqual(phone_join.join(self.d)["frames"], 180)
        self.assertEqual(os.path.getsize(os.path.join(self.d, "video.h264")), 3 * 54)

    def test_missing_pieces_are_an_error(self):
        stage_pieces(self.d)
        os.remove(os.path.join(self.d, "chunks", "000001.json"))
        with self.assertRaises(phone_join.JoinError):
            phone_join.join(self.d)
        self.assertTrue(os.path.isdir(os.path.join(self.d, "chunks")))      # kept for another try

    def test_older_staging_is_joined_already(self):
        self.assertTrue(phone_join.is_joined({"complete": True, "frames": 300}))
        self.assertFalse(phone_join.is_joined({"complete": True, "joined": False}))


if __name__ == "__main__":
    unittest.main()
