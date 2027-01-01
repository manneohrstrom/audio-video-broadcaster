"""Checkpoints: states of a song's edit to go back to (hub/hubd/checkpoints.py)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import checkpoint_files  # noqa: E402
import checkpoints  # noqa: E402
import editor_projects as ep  # noqa: E402
from test_editor_projects import FIRST_FRAME, SECOND, TAKE, FakeAudio, take_document  # noqa: E402

SONG = "track-1"


class CheckpointsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.now = 1_798_700_000.0
        self.editor = ep.EditorProjects(FakeAudio(os.path.join(self.tmp, "audio")),
                                        read_take_document=lambda take: take_document(),
                                        edits_dir=os.path.join(self.tmp, "edits"), clock=lambda: self.now)
        self.checkpoints = checkpoints.Checkpoints(os.path.join(self.tmp, "checkpoints"), self.editor,
                                                   clock=lambda: self.now)

    def save(self, start_s=0, look="normal", **more):
        return self.save_with(1, start_s, look, **more)

    def save_with(self, version, start_s=0, look="normal", **more):
        self.now += 60
        edit = dict({"cuts": [{"at_ns": 0, "camera": "cam1"}, {"at_ns": 30 * SECOND, "camera": "cam2"}],
                     "look": {"filter": look}, "trim_ns": [start_s * SECOND, (start_s + 20) * SECOND]}, **more)
        return self.checkpoints.save_edit(TAKE, SONG, version, edit)

    def edit_now(self):
        return self.editor.project(TAKE, SONG)["edit"]

    def kinds(self):
        return [c["kind"] for c in self.checkpoints.list(TAKE, SONG)]

    def test_made_by_hand_with_and_without_a_name(self):
        with self.assertRaises(ep.ProjectError):
            self.checkpoints.make(TAKE, SONG)                      # nothing saved yet
        self.save(5)
        first = self.checkpoints.make(TAKE, SONG)
        self.assertEqual((first["name"], first["start_s"], first["end_s"], first["cuts"]), (None, 5, 25, 2))
        self.assertEqual(first["picture"]["camera"], "cam1")
        self.save(35)
        named = self.checkpoints.make(TAKE, SONG, name="  The   solo ")
        self.assertEqual((named["name"], named["picture"]["camera"]), ("The solo", "cam2"))
        # newest first
        self.assertEqual([c["id"] for c in self.checkpoints.list(TAKE, SONG)], [named["id"], first["id"]])

    def test_the_same_state_isnt_kept_twice(self):
        self.save(5)
        one = self.checkpoints.make(TAKE, SONG, "video")
        self.save(5, story={"framing": {}, "range_ns": None})         # saved again, nothing changed
        self.assertEqual(self.checkpoints.make(TAKE, SONG, "video")["id"], one["id"])
        self.assertEqual(self.checkpoints.make(TAKE, SONG, name="Clip 1")["name"], "Clip 1")   # it takes the name
        self.assertEqual(len(self.checkpoints.list(TAKE, SONG)), 1)
        self.assertNotEqual(self.checkpoints.make(TAKE, SONG, name="Another")["id"], one["id"])

    def test_what_plays_on_the_screens(self):
        """The in and out points and the audio of the edit now, of a checkpoint, and of its story."""
        self.assertEqual([self.editor.part(TAKE, SONG)[point] for point in ("in_ns", "out_ns")], [None, None])
        self.save(5)
        kept = self.checkpoints.make(TAKE, SONG, "video")
        begin = self.edit_now()["range_ns"][0]
        self.save(0, story={"framing": {}, "range_ns": [30 * SECOND, 42 * SECOND]})

        def points(*which):
            part = self.editor.part(TAKE, SONG, *which)
            self.assertEqual(part["audio_start_ns"], self.editor.project(TAKE, SONG)["bounce"]["start_ns"])
            self.assertTrue(part["audio"].startswith(self.editor._version_dir(TAKE, SONG, 1)))
            return [at and (at - begin) / SECOND for at in (part["in_ns"], part["out_ns"])]
        checkpoint = self.checkpoints.get(TAKE, SONG, kept["id"])
        self.assertEqual(points(), [None, 20])
        self.assertEqual(points(None, True), [30, 42])
        self.assertEqual(points(checkpoint), [5, 25])
        self.assertEqual(points(checkpoint, True), [5, 25])                # no story set: 30 s from the video's start
        self.assertEqual(kept["story_s"], [5, 25])
        with self.assertRaises(ep.ProjectError):
            self.editor.part(TAKE, "other")

    def test_two_in_one_second(self):
        self.save(5)
        self.checkpoints.make(TAKE, SONG)
        self.now -= 60
        self.save(6)
        second = self.checkpoints.make(TAKE, SONG)
        self.assertTrue(second["id"].endswith("-2"))
        self.assertEqual(self.checkpoints.list(TAKE, SONG)[0]["id"], second["id"])

    def test_going_back_brings_everything_and_loses_nothing(self):
        self.save(5, "noir", title={"on": True, "text": "One", "lines": [], "colour": "#ffffff", "duration_s": 6})
        one = self.checkpoints.make(TAKE, SONG, "video")
        self.save(40, "golden")
        answer = self.checkpoints.restore(TAKE, SONG, one["id"])
        edit = self.edit_now()
        self.assertEqual((edit["look"], edit["trim_ns"], edit["title"]["text"]),
                         ({"filter": "noir"}, [5 * SECOND, 25 * SECOND], "One"))
        self.assertEqual((answer["version"], answer["saved_at"]), (1, edit["saved_at"]))
        self.assertEqual(answer["kept"]["kind"], "before_restore")
        self.assertEqual(self.kinds(), ["before_restore", "video"])   # one straight line
        self.now += 60
        back = self.checkpoints.restore(TAKE, SONG, answer["kept"]["id"])
        self.assertEqual(self.edit_now()["look"], {"filter": "golden"})
        self.assertIsNone(back["kept"])                               # "One" is in a checkpoint already
        self.assertEqual(len(self.kinds()), 2)

    def test_editing_after_going_back_never_changes_the_checkpoint(self):
        self.save(5)
        one = self.checkpoints.make(TAKE, SONG)
        self.checkpoints.restore(TAKE, SONG, one["id"])
        self.save(50)
        self.assertEqual(self.checkpoints.get(TAKE, SONG, one["id"])["edit"]["trim_ns"], [5 * SECOND, 25 * SECOND])

    def test_a_checkpoint_can_be_looked_at_without_going_back(self):
        self.save(5)
        one = self.checkpoints.make(TAKE, SONG)
        self.save(50)
        project = self.editor.project(TAKE, SONG, checkpoint=self.checkpoints.get(TAKE, SONG, one["id"]))
        self.assertEqual((project["edit_source"], project["edit"]["trim_ns"][0]), ("checkpoint", 5 * SECOND))
        self.assertEqual(self.edit_now()["trim_ns"][0], 50 * SECOND)

    def test_before_a_smart_cut_only_what_isnt_kept_already(self):
        self.assertIsNone(self.checkpoints.keep_current(TAKE, SONG, "before_smart_cut"))
        self.save(5)
        self.assertEqual(self.checkpoints.keep_current(TAKE, SONG, "before_smart_cut")["kind"], "before_smart_cut")
        self.assertIsNone(self.checkpoints.keep_current(TAKE, SONG, "before_smart_cut"))

    def test_another_window_saving_over_it_keeps_what_was_there(self):
        opened = self.save(5)["saved_at"]
        mine = self.save(6, based_on=opened)
        self.assertEqual(self.kinds(), [])                            # one window: nothing to keep
        self.save(50, based_on=opened)                                # the other one still has the first state
        self.assertEqual(self.kinds(), ["before_other_window"])
        self.assertEqual(self.checkpoints.list(TAKE, SONG)[0]["start_s"], 6)
        self.assertNotIn("based_on", mine)
        self.save(51)                                                 # a page from before: saved as always
        self.assertEqual(len(self.kinds()), 1)

    # -- the audio is part of the edit (user, 2026-12-31)
    def audio_now(self):
        project = self.editor.project(TAKE, SONG)
        return project["version"], project["bounce"]["start_ns"] - FIRST_FRAME

    def new_audio(self, start_ns=None):
        version = self.editor.audio.upload(start_ns)
        return self.checkpoints.new_audio(TAKE, SONG, version)

    def test_a_checkpoint_brings_back_its_audio_and_where_it_sat(self):
        self.save(5, bounce_start_ns=FIRST_FRAME - 3 * SECOND, aligned_by_hand=True)
        video = self.checkpoints.make(TAKE, SONG, "video")                       # made with the first audio
        self.assertIsNone(self.new_audio(FIRST_FRAME - 8 * SECOND))              # the video's checkpoint has it already
        self.assertEqual(self.audio_now(), (2, -8 * SECOND))
        self.assertFalse(self.edit_now()["aligned_by_hand"])
        self.assertEqual(self.edit_now()["cuts"][1]["camera"], "cam2")           # the cuts stay
        looked_at = self.editor.project(TAKE, SONG, self.checkpoints.get(TAKE, SONG, video["id"]))
        self.assertEqual((looked_at["version"], looked_at["bounce"]["start_ns"]), (1, FIRST_FRAME - 3 * SECOND))
        self.assertEqual(self.audio_now(), (2, -8 * SECOND))                     # only looked at
        kept = self.checkpoints.restore(TAKE, SONG, video["id"])["kept"]
        self.assertEqual(self.audio_now(), (1, -3 * SECOND))
        self.assertTrue(self.edit_now()["aligned_by_hand"])
        self.checkpoints.restore(TAKE, SONG, kept["id"])                         # and forward again
        self.assertEqual(self.audio_now(), (2, -8 * SECOND))

    def test_new_audio_keeps_the_edit_as_it_was(self):
        self.save(5)
        self.assertEqual(self.new_audio(FIRST_FRAME - 8 * SECOND)["kind"], "before_new_audio")
        self.assertEqual(self.checkpoints.list(TAKE, SONG)[0]["bounce_version"], 1)
        self.assertIsNone(self.checkpoints.new_audio(TAKE, SONG, 2))             # finished twice: nothing more to do

    def test_new_audio_the_hub_couldnt_align_starts_where_the_old_one_did(self):
        self.save(5, bounce_start_ns=FIRST_FRAME + 12 * SECOND)
        self.new_audio()
        self.assertEqual(self.audio_now(), (2, 12 * SECOND))
        self.assertEqual(self.edit_now()["trim_ns"], [5 * SECOND, 25 * SECOND])

    def test_an_older_video_with_the_latest_audio(self):
        # The use case (user, 2026-12-31): a new bounce for videos made before it, uploaded once.
        self.save(5, look="noir")
        first = self.checkpoints.make(TAKE, SONG, "video")
        self.save(30, look="normal")
        second = self.checkpoints.make(TAKE, SONG, "video")
        self.new_audio(FIRST_FRAME - 8 * SECOND)
        self.assertIsNone(self.editor.project(TAKE, SONG)["newer_audio"])
        with self.assertRaises(ep.ProjectError):
            self.checkpoints.use_latest_audio(TAKE, SONG)                         # it has it
        self.now += 60
        self.checkpoints.restore(TAKE, SONG, first["id"])
        self.assertEqual(self.editor.project(TAKE, SONG)["newer_audio"], "mix.wav")
        # the video's checkpoint has it as it was
        self.assertIsNone(self.checkpoints.use_latest_audio(TAKE, SONG))
        self.assertEqual(self.audio_now(), (2, -8 * SECOND))
        edit = self.edit_now()
        self.assertEqual((edit["look"]["filter"], edit["trim_ns"][0], len(edit["cuts"])), ("noir", 5 * SECOND, 2))
        # Put in place by hand once: the next older video gets it there.
        self.save_with(2, 5, bounce_start_ns=FIRST_FRAME - 6 * SECOND, aligned_by_hand=True)
        self.now += 60
        self.checkpoints.restore(TAKE, SONG, second["id"])
        self.assertEqual(self.audio_now(), (1, -5 * SECOND))
        self.checkpoints.use_latest_audio(TAKE, SONG)
        self.assertEqual(self.audio_now(), (2, -6 * SECOND))
        self.assertEqual((self.edit_now()["trim_ns"][0], self.edit_now()["aligned_by_hand"]), (30 * SECOND, True))

    def test_only_moving_the_audio_is_a_change(self):
        self.save(5)
        one = self.checkpoints.make(TAKE, SONG)
        self.save(5, bounce_start_ns=FIRST_FRAME - 4 * SECOND)
        self.assertNotEqual(self.checkpoints.make(TAKE, SONG)["id"], one["id"])

    def test_a_page_with_the_replaced_audio_open_doesnt_bring_it_back(self):
        opened = self.save(5)["saved_at"]
        self.new_audio(FIRST_FRAME - 8 * SECOND)
        # the page still has the first
        saved = self.save(7, bounce_start_ns=FIRST_FRAME - 2 * SECOND, based_on=opened)
        self.assertEqual(self.kinds(), ["before_new_audio"])                     # and nothing else to keep
        self.assertEqual((saved["song_version"], saved["bounce_start_ns"]), (2, None))
        self.assertEqual(self.audio_now(), (2, -8 * SECOND))
        self.assertEqual(self.edit_now()["trim_ns"][0], 7 * SECOND)              # its own changes are kept

    def test_an_edit_from_before_uses_its_newest_audio(self):
        self.save(5)
        old = self.editor._newest_working_copy(TAKE, SONG)
        del old["bounce_start_ns"]
        self.editor.audio.upload(FIRST_FRAME - 8 * SECOND)
        self.editor._write_working_copy(TAKE, SONG, old)
        self.assertEqual(self.audio_now(), (2, -8 * SECOND))
        self.new_audio(FIRST_FRAME - 9 * SECOND)
        self.assertEqual(self.audio_now(), (3, -9 * SECOND))
        self.assertEqual(self.checkpoints.list(TAKE, SONG)[0]["bounce_version"], 2)

    def test_audio_from_elsewhere_in_the_take_keeps_the_look(self):
        self.save(look="noir", trim_ns=None, bounce_start_ns=FIRST_FRAME + 70 * SECOND,
                  cuts=[{"at_ns": 0, "camera": "cam1"}, {"at_ns": 3 * SECOND, "camera": "cam2"}])
        self.new_audio(FIRST_FRAME - 100 * SECOND)                               # only the first 20 s are filmed
        self.assertEqual((self.edit_now()["look"]["filter"], len(self.edit_now()["cuts"])), ("noir", 1))

    def test_names(self):
        self.save(5)
        one = self.checkpoints.make(TAKE, SONG)
        self.assertEqual(self.checkpoints.rename(TAKE, SONG, one["id"], "Reel 1")["name"], "Reel 1")
        self.assertEqual(self.checkpoints.list(TAKE, SONG)[0]["name"], "Reel 1")
        self.assertIsNone(self.checkpoints.rename(TAKE, SONG, one["id"], " ")["name"])
        for bad in ("../../x", "20261231", "20261231-101500"):        # the last: well formed, not there
            with self.assertRaises(ep.ProjectError):
                self.checkpoints.rename(TAKE, SONG, bad, "x")
        with self.assertRaises(ep.ProjectError):
            self.checkpoints.list("../etc", SONG)

    def test_a_damaged_file_doesnt_hide_the_others(self):
        self.save(5)
        self.checkpoints.make(TAKE, SONG)
        folder = checkpoint_files.folder_of(self.checkpoints.root, TAKE, SONG)
        with open(os.path.join(folder, "20270101-000000.json"), "w") as f:
            f.write("{")
        self.assertEqual(len(self.checkpoints.list(TAKE, SONG)), 1)


if __name__ == "__main__":
    unittest.main()
