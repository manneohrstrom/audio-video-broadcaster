"""The archive's "all done by": forecast.py's arithmetic."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import forecast  # noqa: E402

MB = 1e6
RATE = forecast.UPLOAD_BYTES_PER_S


def render(take, seconds, youtube=False, ready=True, upload_bytes=0.0):
    return {"take": take, "seconds": seconds, "youtube": youtube, "ready": ready, "upload_bytes": upload_bytes}


class SecondsLeftTest(unittest.TestCase):
    def test_nothing_left(self):
        self.assertEqual(forecast.seconds_left(), 0)

    def test_hub_ingest_work_adds_up(self):
        left = forecast.seconds_left(wait_s=100, syncs=2, beats=1, takes=[("a", 1000), ("b", 500)],
                                     renders=[render("a", 300)], caches_s=200)
        self.assertEqual(left, 100 + 2 * forecast.SYNC_S + forecast.BEATS_S + 1000 + 500 + 300 + 200)

    def test_upload_runs_beside_ingest(self):
        # A YouTube video renders first (100 s), then uploads while the take ingests (1000 s).
        left = forecast.seconds_left(takes=[("b", 1000)],
                                     renders=[render("a", 100, youtube=True, upload_bytes=200 * RATE)])
        self.assertEqual(left, 1100)

    def test_a_long_upload_is_the_end(self):
        left = forecast.seconds_left(takes=[("b", 100)],
                                     renders=[render("a", 100, youtube=True, upload_bytes=5000 * RATE)])
        self.assertEqual(left, 100 + 5000)

    def test_a_video_waiting_for_its_take_renders_after_it_and_uploads_after_the_queue(self):
        takes = [("a", 1000), ("b", 1000), ("c", 1000)]
        renders = [render("b", 300, youtube=True, ready=False, upload_bytes=2000 * RATE)]
        # Rendered after take b, at 2300 s, before take c; its upload ends at 4300 s.
        self.assertEqual(forecast.seconds_left(takes=takes, renders=renders), 4300)
        # Behind 3000 s of uploads already queued, its upload starts at 3000 s.
        self.assertEqual(forecast.seconds_left(takes=takes, renders=renders, uploads_bytes=3000 * RATE), 5000)


class RatesTest(unittest.TestCase):
    def test_learn_smooths_and_skips_short_takes(self):
        rates = {}
        forecast.learn(rates, "proxy", 2 + 100 * 0.5, 100)
        self.assertAlmostEqual(rates["proxy"], 0.6 * 0.28 + 0.4 * 0.5)
        forecast.learn(rates, "motion", 500, 10)
        self.assertNotIn("motion", rates)

    def test_render_rates_from_renders_done(self):
        jobs = [{"kind": "edit", "status": "done", "render_s": 5000, "length_s": 500},
                {"kind": "edit", "status": "done", "render_s": 8000, "length_s": 1000},
                {"kind": "edit", "status": "error", "render_s": 1, "length_s": 1000}]
        rates = forecast.render_rates(jobs)
        self.assertEqual(rates["edit"], 9.0)
        self.assertEqual(rates["story"], forecast.DEFAULT_RENDER_RATES["story"])

    def test_video_bytes_per_second_leaves_out_stories(self):
        videos = [{"bytes": 1000 * MB, "length_s": 100}, {"bytes": 1 * MB, "length_s": 100, "format": "story"}]
        self.assertEqual(forecast.video_bytes_per_s(videos), 10 * MB)
        self.assertEqual(forecast.video_bytes_per_s([]), forecast.VIDEO_BYTES_PER_S)


if __name__ == "__main__":
    unittest.main()
