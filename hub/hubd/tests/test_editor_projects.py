"""Editor projects: cameras on the hub clock, the song's range, the edit's load and save."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import camera_tags  # noqa: E402
import editor_projects as ep  # noqa: E402
import names  # noqa: E402

SECOND = ep.NS_PER_SECOND
TAKE = "20261116-185403"
FIRST_FRAME = 1_794_855_249_168_184_320          # cam1 of the real test take


def take_document():
    def manifest(first, seconds, role="client", **extra):
        return dict({"first_frame_wallclock_ns": first, "last_frame_wallclock_ns": first + seconds * SECOND,
                     "duration_s": seconds, "frames": seconds * 30, "sync_role": role}, **extra)
    return {
        "take_id": TAKE,
        "manifests": {
            "cam2": manifest(FIRST_FRAME + 35_000, 76),
            "cam1": manifest(FIRST_FRAME, 76, role="server"),
            "pixel-9a": manifest(FIRST_FRAME + 2 * SECOND, 60, source="phone", label="Pixel 9a"),
            "cam3": manifest(FIRST_FRAME, 76),             # recorded but never ingested: left out
        },
        "cameras": {
            "cam1": {"timing": "real", "rough": []},
            "cam2": {"timing": "real", "rough": [{"start_wallclock_ns": FIRST_FRAME + 10 * SECOND,
                                                    "end_wallclock_ns": FIRST_FRAME + 11 * SECOND}]},
            "pixel-9a": {"timing": "real", "rough": []},
        },
    }


class FakeAudio:
    def __init__(self, root, synced=True, existing=False):
        self.root = root
        d = os.path.join(root, TAKE, "track-1", "v1")
        os.makedirs(d, exist_ok=existing)
        if synced:
            with open(os.path.join(d, "sync.json"), "w") as f:
                json.dump({"bounce_start_ns": FIRST_FRAME - 5 * SECOND, "anchor": "hub mic: music",
                           "confidence": "high", "drift_ppm": 20}, f)

    def take_dir(self, take):
        return os.path.join(self.root, take)

    def list(self, take):
        return {"songs": [{"id": "track-1", "name": "Track 1", "versions": [
            {"version": 1, "complete": True, "duration_s": 120.0, "filename": "mix.wav"}]}]}


class HelpersTest(unittest.TestCase):
    def test_grid_origin(self):
        self.assertEqual(ep.grid_origin_ns(10 * SECOND + 40_000_000), 10 * SECOND + 33_333_333)
        self.assertEqual(ep.grid_origin_ns(10 * SECOND), 10 * SECOND)

    def test_cameras_pi_first_then_phones_only_ingested(self):
        cams = ep.describe_cameras(take_document())
        self.assertEqual([c["id"] for c in cams], ["cam1", "cam2", "pixel-9a"])
        self.assertTrue(cams[0]["is_sync_server"])
        self.assertEqual(cams[2]["label"], "Pixel 9a")
        self.assertEqual(cams[2]["kind"], "phone")
        self.assertEqual([c["mount"] for c in cams], ["fixed", "fixed", "tripod"])   # no mount recorded: tripod
        self.assertEqual(cams[1]["rough_sections_ns"], [[FIRST_FRAME + 10 * SECOND, FIRST_FRAME + 11 * SECOND]])
        self.assertLessEqual(cams[0]["file_zero_ns"], cams[0]["first_frame_ns"])

    def test_a_stopped_phone_has_a_hole_and_dropped_frames_are_rough(self):
        # As phone-we68 in 20261207-204906: it stopped, then sent one last frame at STOP.
        document = take_document()
        first = FIRST_FRAME + 2 * SECOND
        document["manifests"]["pixel-9a"]["gaps"] = [{"at_s": 10.0, "gap_ms": 133.0, "missing": 3},
                                                     {"at_s": 20.0, "gap_ms": 40000.0, "missing": 1199}]
        document["cameras"]["pixel-9a"]["rough"] = [
            {"start_wallclock_ns": first + 10 * SECOND, "end_wallclock_ns": first + 10 * SECOND + 133_000_000},
            {"start_wallclock_ns": first + 19 * SECOND, "end_wallclock_ns": first + 60 * SECOND}]
        phone = ep.describe_cameras(document)[2]
        self.assertEqual(phone["holes_ns"], [[first + 20 * SECOND, first + 60 * SECOND]])
        self.assertEqual(phone["rough_sections_ns"], [[first + 10 * SECOND, first + 10 * SECOND + 133_000_000],
                                                      [first + 19 * SECOND, first + 20 * SECOND]])
        self.assertEqual(ep.describe_cameras(take_document())[0]["holes_ns"], [])

    def test_range_is_the_overlap(self):
        cams = ep.describe_cameras(take_document())
        start, end = ep.song_range_ns(FIRST_FRAME - 5 * SECOND, 120.0, cams)
        self.assertEqual(start, FIRST_FRAME)                     # the bounce began before the cameras
        self.assertEqual(end, FIRST_FRAME + 35_000 + 76 * SECOND)
        with self.assertRaises(ep.ProjectError):
            ep.song_range_ns(FIRST_FRAME + 500 * SECOND, 60.0, cams)

    def test_validate_cuts(self):
        cuts = ep.validate_cuts([{"at_ns": 5 * SECOND, "camera": "cam2"}, {"at_ns": 3, "camera": "cam1"},
                                 {"at_ns": 6 * SECOND, "camera": "cam2"}], {"cam1", "cam2"}, 60 * SECOND)
        self.assertEqual([(c["at_ns"], c["camera"]) for c in cuts], [(0, "cam1"), (5 * SECOND, "cam2")])
        for bad in ([], [{"at_ns": 0, "camera": "cam9"}], [{"at_ns": 61 * SECOND, "camera": "cam1"}],
                    [{"at_ns": 1.5, "camera": "cam1"}]):
            with self.assertRaises(ep.ProjectError):
                ep.validate_cuts(bad, {"cam1", "cam2"}, 60 * SECOND)


    def test_validate_cuts_keeps_camera_moves(self):
        cuts = ep.validate_cuts([{"at_ns": 0, "camera": "cam1", "move": {"kind": "in", "amount": 0.3}},
                                 {"at_ns": 5 * SECOND, "camera": "cam2", "move": {"kind": "sideways"}},
                                 {"at_ns": 9 * SECOND, "camera": "cam1", "move": {"kind": "left", "amount": 3}}],
                                {"cam1", "cam2"}, 60 * SECOND)
        self.assertEqual([c.get("move") for c in cuts],
                         [{"kind": "in", "amount": 0.3}, None, {"kind": "left", "amount": 1.0}])

    def test_the_hub_and_the_render_agree_on_moves(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "ingest"))
        import camera_move
        self.assertEqual(ep.MOVE_KINDS, camera_move.KINDS)
        self.assertEqual(ep.DEFAULT_MOVE_AMOUNT, camera_move.DEFAULT_AMOUNT)
        for move in ({"kind": "out", "amount": 0.01}, {"kind": "right"}, {"kind": "in", "amount": "x"}, {"kind": "no"}):
            self.assertEqual(ep.clean_move(move), camera_move.clean_move(move))


class RebaseTest(unittest.TestCase):
    def test_cuts_keep_their_hub_time(self):
        cuts = [{"at_ns": 0, "camera": "cam1"}, {"at_ns": 10 * SECOND, "camera": "cam2"}]
        moved = ep.rebase_cuts(cuts, [100 * SECOND, 200 * SECOND], [100 * SECOND + 6_500_000, 199 * SECOND])
        self.assertEqual([c["at_ns"] for c in moved], [0, 10 * SECOND - 6_500_000])

    def test_cuts_before_the_new_start_collapse_and_after_the_end_go(self):
        cuts = [{"at_ns": 0, "camera": "cam1"}, {"at_ns": 2 * SECOND, "camera": "cam2"},
                {"at_ns": 50 * SECOND, "camera": "cam3"}, {"at_ns": 95 * SECOND, "camera": "cam4"}]
        moved = ep.rebase_cuts(cuts, [100 * SECOND, 200 * SECOND], [105 * SECOND, 190 * SECOND])
        self.assertEqual([(c["at_ns"], c["camera"]) for c in moved], [(0, "cam2"), (45 * SECOND, "cam3")])
        self.assertIsNone(ep.rebase_cuts(cuts, [0, SECOND], [5 * SECOND, 9 * SECOND]))

    def test_trim_moves_with_the_range_and_is_clamped(self):
        moved = ep.rebase_trim([10 * SECOND, 80 * SECOND], [100 * SECOND, 200 * SECOND], [105 * SECOND, 170 * SECOND])
        self.assertEqual(moved, [5 * SECOND, 65 * SECOND])                 # the end clamped to the new range
        self.assertIsNone(ep.rebase_trim(None, [0, SECOND], [0, SECOND]))
        self.assertIsNone(ep.rebase_trim([0, 100 * SECOND], [100 * SECOND, 200 * SECOND], [100 * SECOND, 200 * SECOND]))
        self.assertIsNone(ep.rebase_trim([2 * SECOND, 3 * SECOND], [100 * SECOND, 200 * SECOND], [150 * SECOND, 200 * SECOND]))


class ProjectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.projects = ep.EditorProjects(FakeAudio(os.path.join(self.tmp, "audio")),
                                          read_take_document=lambda take: take_document(),
                                          edits_dir=os.path.join(self.tmp, "edits"), clock=lambda: 123.0)

    def test_a_new_song_starts_with_the_first_camera_for_the_whole_song(self):
        # Nothing is cut automatically until the user asks (user, 2026-11-28: the AI cut button).
        p = self.projects.project(TAKE, "track-1", 1)
        self.assertEqual(p["edit_source"], "new")
        self.assertEqual(p["edit"]["made_by"], "first-camera")
        self.assertEqual(p["edit"]["cuts"], [{"at_ns": 0, "camera": "cam1", "by": "user"}])
        self.assertEqual(p["bounce_versions"], [{"version": 1, "file_name": "mix.wav"}])
        self.assertEqual(p["bounce"]["url"], "/media-audio/%s/track-1/v1" % TAKE)
        self.assertEqual(p["cameras"][0]["file_url"], "/media/%s/cam1.mov" % TAKE)
        self.assertEqual(p["bounce"]["sync"]["confidence"], "high")
        self.assertIsNone(p["take_name"])

    def test_cameras_come_with_their_tags_for_the_take(self):
        tags = camera_tags.CameraTags(os.path.join(self.tmp, "camera_tags.json"))
        tags.set_camera("cam1", {"shows": ["whole band"], "shot": "wide"})
        tags.set_camera("cam2", {"shows": ["drums"], "shot": "medium"})
        tags.set_camera("pixel-9a", {"shows": ["tenor sax"], "shot": "close"})
        tags.set_for_take(TAKE, "cam2", {"shows": ["drums", "bass"], "shot": "medium", "note": "bass in the corner"})
        self.projects.tags = tags
        p = self.projects.project(TAKE, "track-1", 1)
        by_id = {c["id"]: c for c in p["cameras"]}
        self.assertEqual((by_id["cam1"]["tags"]["shows"], by_id["cam1"]["tags_from"]), (["whole band"], "current"))
        self.assertEqual((by_id["cam2"]["tags"]["note"], by_id["cam2"]["tags_from"]), ("bass in the corner", "take"))
        self.assertEqual(by_id["pixel-9a"]["tags"]["shot"], "close")
        self.assertEqual(p["tag_vocabulary"]["shots"], ["wide", "medium", "close"])

    def test_the_users_names_for_cameras_and_the_take(self):
        self.projects.names = names.Names(os.path.join(self.tmp, "names.json"))
        self.projects.names.set("cameras", "cam2", "Drum kit")
        self.projects.names.set("takes", TAKE, "Sunday jam")
        p = self.projects.project(TAKE, "track-1", 1)
        self.assertEqual([c["label"] for c in p["cameras"]], ["cam1", "Drum kit", "Pixel 9a"])
        self.assertEqual(p["take_name"], "Sunday jam")

    def test_the_edit_belongs_to_the_song_and_older_per_version_copies_are_read(self):
        older = os.path.join(self.tmp, "edits", TAKE, "track-1", "v1.json")
        os.makedirs(os.path.dirname(older))
        rng = self.projects.project(TAKE, "track-1", 1)["range_ns"]
        with open(older, "w") as f:
            json.dump({"range_ns": rng, "cuts": [{"at_ns": 0, "camera": "cam2"}]}, f)
        self.assertEqual(self.projects.project(TAKE, "track-1", 1)["edit"]["cuts"][0]["camera"], "cam2")
        self.projects.save_edit(TAKE, "track-1", 1, {"cuts": [{"at_ns": 0, "camera": "cam1"}]})
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "edits", TAKE, "track-1.json")))

    def test_save_then_load(self):
        saved = self.projects.save_edit(TAKE, "track-1", 1, {"cuts": [{"at_ns": 0, "camera": "cam2"},
                                                                      {"at_ns": 2 * SECOND, "camera": "pixel-9a"}],
                                                            "dissolve_s": 0.25})
        self.assertEqual(saved["made_by"], "user")
        p = self.projects.project(TAKE, "track-1", 1)
        self.assertEqual(p["edit_source"], "saved")
        self.assertEqual([c["camera"] for c in p["edit"]["cuts"]], ["cam2", "pixel-9a"])
        self.assertEqual(p["edit"]["dissolve_s"], 0.25)

    def test_trim_is_saved_and_checked(self):
        cut = {"cuts": [{"at_ns": 0, "camera": "cam2"}]}
        self.assertIsNone(self.projects.save_edit(TAKE, "track-1", 1, cut)["trim_ns"])
        self.projects.save_edit(TAKE, "track-1", 1, dict(cut, trim_ns=[2 * SECOND, 20 * SECOND]))
        self.assertEqual(self.projects.project(TAKE, "track-1", 1)["edit"]["trim_ns"], [2 * SECOND, 20 * SECOND])
        for bad in ([5 * SECOND, 4 * SECOND], [-1, SECOND], [0, SECOND // 2], [0.5, 2 * SECOND], "2-20", [0, 10**15]):
            with self.assertRaises(ep.ProjectError, msg=bad):
                self.projects.save_edit(TAKE, "track-1", 1, dict(cut, trim_ns=bad))

    def test_the_thumbnail_is_saved_and_checked(self):
        cut = {"cuts": [{"at_ns": 0, "camera": "cam2"}]}
        self.assertNotIn("thumbnail", self.projects.save_edit(TAKE, "track-1", 1, cut))
        self.projects.save_edit(TAKE, "track-1", 1, dict(cut, thumbnail={"at_ns": 3 * SECOND, "darken": 0.25}))
        self.assertEqual(self.projects.project(TAKE, "track-1", 1)["edit"]["thumbnail"], {"at_ns": 3 * SECOND, "darken": 0.25})
        for bad in ({"at_ns": -1}, {"at_ns": 10**15}, {"at_ns": 1.5}, {"at_ns": SECOND, "darken": 0.9},
                    {"at_ns": SECOND, "darken": True}, "3 s"):
            with self.assertRaises(ep.ProjectError, msg=bad):
                self.projects.save_edit(TAKE, "track-1", 1, dict(cut, thumbnail=bad))

    def test_the_thumbnail_moves_with_the_range(self):
        moved = ep.rebase_thumbnail({"at_ns": 10 * SECOND, "darken": 0.3}, [100 * SECOND, 200 * SECOND], [105 * SECOND, 170 * SECOND])
        self.assertEqual(moved, {"at_ns": 5 * SECOND, "darken": 0.3})
        self.assertIsNone(ep.rebase_thumbnail({"at_ns": 2 * SECOND}, [100 * SECOND, 200 * SECOND], [150 * SECOND, 200 * SECOND]))
        self.assertIsNone(ep.rebase_thumbnail(None, [0, SECOND], [0, SECOND]))

    def test_the_songs_youtube_channel_is_kept_with_it(self):
        cut = {"cuts": [{"at_ns": 0, "camera": "cam2"}]}
        self.assertNotIn("youtube_channel", self.projects.save_edit(TAKE, "track-1", 1, cut))   # a page from before channels
        self.projects.save_edit(TAKE, "track-1", 1, dict(cut, youtube_channel="yonks"))
        self.assertEqual(self.projects.project(TAKE, "track-1", 1)["edit"]["youtube_channel"], "yonks")
        self.assertIsNone(self.projects.save_edit(TAKE, "track-1", 1, dict(cut, youtube_channel=None))["youtube_channel"])
        for bad in ("../x", "YONKS", 3, ""):
            with self.assertRaises(ep.ProjectError, msg=bad):
                self.projects.save_edit(TAKE, "track-1", 1, dict(cut, youtube_channel=bad))

    def test_the_story_is_saved_and_checked(self):
        cut = {"cuts": [{"at_ns": 0, "camera": "cam2"}]}
        self.assertNotIn("story", self.projects.save_edit(TAKE, "track-1", 1, cut))
        story = {"range_ns": [2 * SECOND, 20 * SECOND], "framing": {"cam2": 0.25, "gone-camera": 0.5}}
        self.projects.save_edit(TAKE, "track-1", 1, dict(cut, story=story))
        saved = self.projects.project(TAKE, "track-1", 1)["edit"]["story"]
        self.assertEqual(saved, {"range_ns": [2 * SECOND, 20 * SECOND], "framing": {"cam2": 0.25}})
        self.projects.save_edit(TAKE, "track-1", 1, dict(cut, story={"range_ns": None, "framing": {}}))
        self.assertIsNone(self.projects.project(TAKE, "track-1", 1)["edit"]["story"]["range_ns"])
        cuts = {"cuts": [{"at_ns": 0, "camera": "cam2"}, {"at_ns": 5 * SECOND, "camera": "pixel-9a", "story_glide": True}]}
        self.projects.save_edit(TAKE, "track-1", 1, cuts)
        saved_cuts = self.projects.project(TAKE, "track-1", 1)["edit"]["cuts"]
        self.assertEqual([cut.get("story_glide") for cut in saved_cuts], [None, True])
        for bad in ({"framing": {"cam2": 1.5}}, {"framing": {"cam2": True}}, {"framing": []},
                    {"range_ns": [5 * SECOND, 4 * SECOND]}, "left"):
            with self.assertRaises(ep.ProjectError, msg=bad):
                self.projects.save_edit(TAKE, "track-1", 1, dict(cut, story=bad))

    def test_branding_is_saved_and_off_by_default(self):
        cut = {"cuts": [{"at_ns": 0, "camera": "cam2"}]}
        self.assertFalse(self.projects.save_edit(TAKE, "track-1", 1, cut)["branding"])
        self.projects.save_edit(TAKE, "track-1", 1, dict(cut, branding=True))
        self.assertTrue(self.projects.project(TAKE, "track-1", 1)["edit"]["branding"])
        with self.assertRaises(ep.ProjectError):
            self.projects.save_edit(TAKE, "track-1", 1, dict(cut, branding="yes"))
        self.assertEqual(self.projects.project(TAKE, "track-1", 1)["edit"]["branding_colour"], "#ffffff")
        self.assertEqual(self.projects.save_edit(TAKE, "track-1", 1, dict(cut, branding_colour="#C0182A"))["branding_colour"],
                         "#c0182a")
        with self.assertRaises(ep.ProjectError):
            self.projects.save_edit(TAKE, "track-1", 1, dict(cut, branding_colour="red"))

    def test_title_is_saved_and_checked(self):
        cut = {"cuts": [{"at_ns": 0, "camera": "cam2"}]}
        self.assertNotIn("title", self.projects.save_edit(TAKE, "track-1", 1, cut))
        title = {"on": True, "text": "Brockley Live", "lines": ["Anna, piano", ""], "colour": "#F4E7CC",
                 "start_s": 2, "duration_s": 6.5}
        saved = self.projects.save_edit(TAKE, "track-1", 1, dict(cut, title=title))["title"]
        self.assertEqual(saved, dict(title, strip_title="", colour="#f4e7cc", start_s=2.0))
        self.assertEqual(self.projects.project(TAKE, "track-1", 1)["edit"]["title"]["text"], "Brockley Live")
        for bad in ({"on": "yes"}, {"text": "two\nlines"}, {"strip_title": "two\nlines"}, {"strip_title": "x" * 81}, {"text": "x" * 81}, {"lines": ["a"] * 9},
                    {"lines": "Anna"}, {"colour": "white"}, {"start_s": -1}, {"start_s": 10 ** 6},
                    {"duration_s": 0.5}, {"duration_s": 61}, {"duration_s": True}):
            with self.assertRaises(ep.ProjectError, msg=bad):
                self.projects.save_edit(TAKE, "track-1", 1, dict(cut, title=dict(title, **bad)))

    def test_bad_requests(self):
        with self.assertRaises(ep.ProjectError):
            self.projects.project("../etc", "track-1", 1)
        with self.assertRaises(ep.ProjectError):
            self.projects.project(TAKE, "nope", 1)
        with self.assertRaises(ep.ProjectError):
            self.projects.save_edit(TAKE, "track-1", 1, {"cuts": [{"at_ns": 0, "camera": "cam3"}]})

    def test_unsynced_song_is_refused(self):
        projects = ep.EditorProjects(FakeAudio(os.path.join(self.tmp, "audio2"), synced=False),
                                     read_take_document=lambda take: take_document(),
                                     edits_dir=self.tmp)
        with self.assertRaises(ep.ProjectError):
            projects.project(TAKE, "track-1", 1)


class SyncByHandTest(unittest.TestCase):
    """Sync mode (docs/editor-plan.md section 4b): place the bounce by hand, synced or not."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.job = None
        self.make(synced=True)

    def make(self, synced):
        root = os.path.join(self.tmp, "audio-%s" % synced)
        self.projects = ep.EditorProjects(FakeAudio(root, synced=synced),
                                          read_take_document=lambda take: take_document(),
                                          edits_dir=os.path.join(self.tmp, "edits"),
                                          clock=lambda: 200.0, sync_job=lambda *a: self.job)
        self.version_dir = os.path.join(root, TAKE, "track-1", "v1")

    def read(self, name):
        with open(os.path.join(self.version_dir, name)) as f:
            return json.load(f)

    def test_sync_mode_spans_the_take_and_starts_from_the_automatic_sync(self):
        p = self.projects.project(TAKE, "track-1", 1, mode="sync")
        self.assertEqual(p["mode"], "sync")
        self.assertEqual(p["range_ns"], [FIRST_FRAME, FIRST_FRAME + 35_000 + 76 * SECOND])     # the Pi cameras
        self.assertEqual(p["bounce"]["start_ns"], FIRST_FRAME - 5 * SECOND)
        self.assertEqual(p["sync_start"]["source"], "automatic")
        self.assertEqual(p["edit"]["cuts"], [{"at_ns": 0, "camera": "cam1", "by": "user"}])   # the sync server

    def test_save_keeps_the_automatic_result_and_its_drift(self):
        saved = self.projects.save_sync(TAKE, "track-1", 1, FIRST_FRAME - 4 * SECOND)
        self.assertEqual(saved["anchor"], "by hand")
        self.assertEqual(saved["drift_ppm"], 20)
        self.assertEqual(saved["moved_from_automatic_s"], 1.0)
        self.assertEqual(self.read("sync-auto.json")["anchor"], "hub mic: music")
        # Saved again: the automatic result stays the one kept, not the first hand placement.
        self.projects.save_sync(TAKE, "track-1", 1, FIRST_FRAME - 3 * SECOND)
        self.assertEqual(self.read("sync-auto.json")["bounce_start_ns"], FIRST_FRAME - 5 * SECOND)
        p = self.projects.project(TAKE, "track-1", 1, mode="sync")
        self.assertEqual(p["sync_start"]["source"], "by hand")
        self.assertEqual(p["sync_start"]["automatic_start_ns"], FIRST_FRAME - 5 * SECOND)
        # The editor opens the song with the new placement.
        edit = self.projects.project(TAKE, "track-1", 1)
        self.assertEqual(edit["bounce"]["start_ns"], FIRST_FRAME - 3 * SECOND)
        self.assertEqual(edit["bounce"]["sync"]["anchor"], "by hand")

    def test_an_unsynced_bounce_starts_from_the_failed_syncs_best_guess(self):
        self.make(synced=False)
        os.makedirs(os.path.join(self.version_dir, "..", "..", "scratch"))
        with open(os.path.join(self.version_dir, "..", "..", "scratch", "scratch.times.tsv"), "w") as f:
            f.write("0 %d\n4800 %d\n" % (FIRST_FRAME - 10 * SECOND, FIRST_FRAME - 9 * SECOND))
        with open(os.path.join(self.version_dir, "sync_failed.json"), "w") as f:
            json.dump({"reason": "the match isn't clear enough", "details": {"whole": {"offset_s": 3.074}}}, f)
        p = self.projects.project(TAKE, "track-1", 1, mode="sync")
        self.assertEqual(p["sync_start"]["source"], "best guess")
        self.assertEqual(p["bounce"]["start_ns"], FIRST_FRAME - 7 * SECOND)
        self.projects.save_sync(TAKE, "track-1", 1, FIRST_FRAME - 7 * SECOND)
        self.assertEqual(self.read("sync.json")["drift_ppm"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.version_dir, "sync-auto.json")))

    def test_without_any_sync_it_starts_at_the_take(self):
        self.make(synced=False)
        p = self.projects.project(TAKE, "track-1", 1, mode="sync")
        self.assertEqual((p["sync_start"]["source"], p["bounce"]["start_ns"]), ("take start", FIRST_FRAME))

    def test_refused_while_syncing_or_off_the_video(self):
        self.job = {"status": "syncing"}
        with self.assertRaises(ep.ProjectError):
            self.projects.save_sync(TAKE, "track-1", 1, FIRST_FRAME)
        self.job = {"status": "needs sync"}
        with self.assertRaises(ep.ProjectError):
            self.projects.save_sync(TAKE, "track-1", 1, FIRST_FRAME + 500 * SECOND)        # after the take
        with self.assertRaises(ep.ProjectError):
            self.projects.save_sync(TAKE, "track-1", 1, "soon")
        self.assertEqual(self.read("sync.json")["anchor"], "hub mic: music")              # untouched


class DriveEditTest(unittest.TestCase):
    """The working cut kept on the drive (docs/stick-db-plan.md, S4)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.on_drive = None
        self.projects = ep.EditorProjects(FakeAudio(os.path.join(self.tmp, "audio")),
                                          read_take_document=lambda take: take_document(),
                                          edits_dir=os.path.join(self.tmp, "edits"), clock=lambda: 100.0,
                                          read_drive_edit=lambda take, song: self.on_drive)
        self.range_ns = self.projects.project(TAKE, "track-1", 1)["range_ns"]

    def drive_copy(self, camera, saved_at):
        return {"range_ns": self.range_ns, "cuts": [{"at_ns": 0, "camera": camera}], "saved_at": saved_at}

    def first_camera(self):
        return self.projects.project(TAKE, "track-1", 1)["edit"]["cuts"][0]["camera"]

    def test_a_hub_without_its_own_copy_opens_the_drives(self):
        self.on_drive = self.drive_copy("cam2", saved_at=50.0)
        self.assertEqual(self.first_camera(), "cam2")
        hub_copy = os.path.join(self.tmp, "edits", TAKE, "track-1.json")
        with open(hub_copy) as f:
            self.assertEqual(json.load(f)["cuts"][0]["camera"], "cam2")   # the render reads this one

    def test_the_newer_copy_wins(self):
        self.projects.save_edit(TAKE, "track-1", 1, {"cuts": [{"at_ns": 0, "camera": "cam1"}]})   # saved_at 100
        self.on_drive = self.drive_copy("cam2", saved_at=50.0)
        self.assertEqual(self.first_camera(), "cam1")
        self.on_drive = self.drive_copy("cam2", saved_at=150.0)
        self.assertEqual(self.first_camera(), "cam2")



class WaveformTest(unittest.TestCase):
    def test_peaks_from_the_bounce_and_cached(self):
        import math
        import struct
        import wave
        tmp = tempfile.mkdtemp()
        audio = FakeAudio(os.path.join(tmp, "audio"))
        path = os.path.join(audio.take_dir(TAKE), "track-1", "v1", "mix.wav")
        with wave.open(path, "wb") as w:                      # 1 s silence, then 1 s loud
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            tone = [int(20000 * math.sin(2 * math.pi * 200 * i / 8000)) for i in range(8000)]   # 200 Hz
            w.writeframes(struct.pack("<8000h", *([0] * 8000)) + struct.pack("<8000h", *tone))
        projects = ep.EditorProjects(audio, read_take_document=lambda t: take_document(),
                                     edits_dir=os.path.join(tmp, "edits"),
                                     waveforms_dir=os.path.join(tmp, "waves"))
        wf = projects.waveform(TAKE, "track-1", 1)
        self.assertEqual(wf["rate"], 100)
        self.assertAlmostEqual(len(wf["peaks"]), 200, delta=2)
        self.assertLess(max(wf["peaks"][:90]), 5)
        self.assertGreater(min(wf["peaks"][110:190]), 100)
        os.remove(path)                                       # cached: no need for the file now
        self.assertEqual(projects.waveform(TAKE, "track-1", 1), wf)


if __name__ == "__main__":
    unittest.main()
