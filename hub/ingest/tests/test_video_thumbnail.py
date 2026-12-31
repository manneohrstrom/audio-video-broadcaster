"""The YouTube thumbnail (video_thumbnail.py).

Which frame, the text, and a real one made from a synthetic video with the real font (where
Pillow and ffmpeg are installed).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(REPO, "hub/ingest"))
import video_thumbnail  # noqa: E402

FONTS = os.path.join(REPO, "hub/hubd/static/shared/vendor/fonts")
SECOND = 1_000_000_000
try:
    from PIL import Image
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False


class FrameAndTextTest(unittest.TestCase):
    def test_the_frame_counts_from_the_videos_start(self):
        self.assertEqual(video_thumbnail.frame_time_s({"at_ns": 12 * SECOND}, None, 60), 12)
        self.assertEqual(video_thumbnail.frame_time_s({"at_ns": 12 * SECOND}, [2 * SECOND, 50 * SECOND], 48), 10)

    def test_a_frame_outside_the_video_is_the_nearest(self):
        self.assertEqual(video_thumbnail.frame_time_s({"at_ns": SECOND}, [2 * SECOND, 50 * SECOND], 48), 0)
        self.assertAlmostEqual(video_thumbnail.frame_time_s({"at_ns": 70 * SECOND}, None, 60), 60 - 1 / 30)

    def test_the_text_is_the_title_card_else_the_songs_name(self):
        self.assertEqual(video_thumbnail.title_for({"on": True, "text": " Blue in green "}, "track-1"), "BLUE IN GREEN")
        self.assertEqual(video_thumbnail.title_for({"text": ""}, "Autumn Leaves"), "AUTUMN LEAVES")
        self.assertEqual(video_thumbnail.title_for(None, "Autumn Leaves"), "AUTUMN LEAVES")

    def test_no_thumbnail_in_the_edit_makes_none(self):
        self.assertIsNone(video_thumbnail.make("video.mp4", {}, "Song", 10, FONTS, "out.jpg"))


@unittest.skipUnless(HAS_PILLOW and shutil.which("ffmpeg"), "needs Pillow and ffmpeg")
class RealThumbnailTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        # 4 s: grey for 2 s, then white, so the frame picked shows which second it came from.
        self.video = os.path.join(self.folder, "video.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x808080:s=1920x1080:r=30:d=2",
                        "-f", "lavfi", "-i", "color=c=white:s=1920x1080:r=30:d=2", "-filter_complex",
                        "[0][1]concat=n=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", self.video], check=True)

    def make(self, at_s, darken, title):
        out = os.path.join(self.folder, "thumb.jpg")
        edit = {"thumbnail": {"at_ns": int(at_s * SECOND), "darken": darken}, "title": title}
        self.assertEqual(video_thumbnail.make(self.video, edit, "Song", 4, FONTS, out), out)
        self.assertFalse(os.path.exists(out + ".frame.png"))           # nothing left behind
        return Image.open(out)

    def test_youtube_size_frame_darkened_and_title_in_its_colour(self):
        image = self.make(3.0, 0.5, {"on": True, "text": "Blue", "colour": "#c0182a"})
        self.assertEqual((image.format, image.size), ("JPEG", (1280, 720)))
        corner = image.getpixel((20, 20))
        self.assertTrue(all(118 <= c <= 138 for c in corner), corner)   # white at 50 %: from the white second
        reds = sum(1 for r, g, b in image.getdata() if r > 150 and g < 60 and b < 70)
        self.assertGreater(reds, 2000)                                  # the title, in red, in the middle
        middle_row = [image.getpixel((x, 360)) for x in range(1280)]
        red_x = [x for x, (r, g, b) in enumerate(middle_row) if r > 150 and g < 60]
        self.assertAlmostEqual((min(red_x) + max(red_x)) / 2, 640, delta=40)   # centred

    def test_the_frame_is_the_one_picked(self):
        image = self.make(1.0, 0, {"on": True, "text": ""})
        self.assertTrue(all(120 <= c <= 136 for c in image.getpixel((20, 20))))   # the grey second, not darkened

    def test_a_long_title_still_fits(self):
        image = self.make(3.0, 0.3, {"on": True, "text": "A very long name for a jazz improvisation",
                                     "colour": "#c0182a"})
        for x in (5, 1274):                                             # nothing red at the edges
            column = [image.getpixel((x, y)) for y in range(720)]
            self.assertFalse(any(r > 150 and g < 60 for r, g, b in column))


if __name__ == "__main__":
    unittest.main()
