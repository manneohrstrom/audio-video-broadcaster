"""The editor's strip thumbnails (thumbnails.py), made from a real (tiny) video.

Why (2026-12-08): a phone's video can start in full range (yuvj420p) and switch to limited
range (yuv420p) at its second keyframe. ffmpeg then rebuilt its filter chain and threw away
the sheet that held the first tile, so every tile after it sat one keyframe early against
index.json, and with 501 keyframes it came out a sheet short ("5 sheets for 501 keyframes").
The synthetic video here does the same: one full-range keyframe, then 100 limited-range
ones, every frame a keyframe.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "hub/ingest"))
import thumbnails  # noqa: E402


def encode(path, frames, source, full_range, ts_offset_s=0):
    """`frames` keyframes of a lavfi test source as H.264 in MPEG-TS.

    The range flag is set in the stream's own header (MPEG-TS keeps each part's headers when the
    parts are joined).
    """
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                    "-i", "%s=size=64x36:rate=30" % source, "-frames:v", str(frames),
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-g", "1",
                    "-bsf:v", "h264_metadata=video_full_range_flag=%d" % (1 if full_range else 0),
                    "-output_ts_offset", str(ts_offset_s), "-y", path], check=True)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class RangeSwitchTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        first, rest = os.path.join(self.dir, "first.ts"), os.path.join(self.dir, "rest.ts")
        encode(first, 1, "testsrc", full_range=True)
        encode(rest, 100, "testsrc2", full_range=False, ts_offset_s=1)
        self.video = os.path.join(self.dir, "camera.ts")
        with open(self.video, "wb") as out:
            for part in (first, rest):
                with open(part, "rb") as f:
                    out.write(f.read())

    def test_every_keyframe_gets_a_tile_when_the_range_switches(self):
        out_dir = os.path.join(self.dir, "thumbs")
        index = thumbnails.make_thumbnails(self.video, out_dir)
        self.assertEqual(len(index["times_s"]), 101)
        self.assertEqual(index["sheets"], ["sheet-001.jpg", "sheet-002.jpg"])
        with open(os.path.join(out_dir, "index.json")) as f:
            self.assertEqual(json.load(f), index)


if __name__ == "__main__":
    unittest.main()
