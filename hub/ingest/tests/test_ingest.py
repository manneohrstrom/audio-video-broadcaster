"""hub-ingest (ingest.py) against fake cameras and a fake drive: every step, pausing, renders and deletes."""
import hashlib
import json
import subprocess
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import ingest  # noqa: E402
import forecast  # noqa: E402
import youtube_upload  # noqa: E402
import notices  # noqa: E402

TAKE = "20261114-202934"
WC0 = 1794688178_123456789          # some first-frame wall clock (ns)


def sha(b):
    return hashlib.sha256(b).hexdigest()


class FakeRig:
    """Cameras (take folders on disk), hubd status and camnode HTTP."""

    def __init__(self, root):
        self.root = root
        self.busy = False
        self.node_mode = None      # overrides the cameras' mode (e.g. "snapshot")
        self.offline = set()
        self.verified = {}

    def add_take(self, cam, take=TAKE, frames=300, gaps=(), hashed=True, wc0=WC0):
        d = os.path.join(self.root, cam, take)
        os.makedirs(d, exist_ok=True)
        video = (cam + take).encode() * 1000
        with open(os.path.join(d, "video.h264"), "wb") as f:
            f.write(video)
        pts, t = [], 0.0
        for i in range(frames):
            pts.append(t)
            t += 33.32 * (2 if i in gaps else 1)
        with open(os.path.join(d, "video.pts"), "w") as f:
            f.write("# timecode format v2\n" + "".join("%.3f\n" % p for p in pts))
        man = {"camera": cam, "take_id": take, "first_frame_wallclock_ns": wc0, "frames": frames,
               "dropped_frames": len(gaps), "sha256": {"video.h264": sha(video)} if hashed else None}
        with open(os.path.join(d, "manifest.json"), "w") as f:
            json.dump(man, f)
        return man

    # HttpJson interface
    def get(self, url, timeout=None):
        if url.endswith("/api/status"):
            mode = "recording" if self.busy else "idle"
            return {"state": mode, "nodes": {c: {"status": {"mode": self.node_mode or mode}}
                                             for c in os.listdir(self.root)}}
        cam = url.split("//")[1].split(".")[0]
        if cam in self.offline:
            raise OSError("offline")
        out = []
        for take in sorted(os.listdir(os.path.join(self.root, cam))):
            with open(os.path.join(self.root, cam, take, "manifest.json")) as f:
                m = json.load(f)
            if (cam, take) in self.verified:
                m["verified"] = self.verified[(cam, take)]
            out.append(m)
        return out

    def post(self, url, body, timeout=None):
        cam = url.split("//")[1].split(".")[0]
        take = url.split("/takes/")[1].split("/")[0]
        if url.endswith("/delete"):
            if cam in self.offline:
                raise OSError("offline")
            folder = os.path.join(self.root, cam, take)
            gone = os.path.isdir(folder)
            shutil.rmtree(folder, ignore_errors=True)
            return {"deleted": gone}
        self.verified[(cam, take)] = body
        return {"ok": True}


class FakeRunner:
    """Stands in for rsync/mkvmerge/ffmpeg/ffprobe."""

    def __init__(self, rig, ing_ref):
        self.rig, self.ing_ref = rig, ing_ref
        self.calls = []
        self.frames_override = None
        self.pause_on = None          # tool name that finds the rig busy

    def run(self, cmd, pause="kill", nice=19, timeout=None, on_poll=None, busy=None):
        tool = cmd[0]
        self.cmds = getattr(self, "cmds", []) + list(cmd)
        if on_poll:
            on_poll()
        self.calls.append(tool)
        if self.pause_on == tool or (self.rig.busy and tool == "rsync"):
            raise ingest.Paused()
        if tool == "rsync":
            src, dst = cmd[-2], cmd[-1]
            cam, take = src.split(".local:")[0], src.split(":")[1].strip("/")
            for name in ("video.h264", "video.pts", "manifest.json"):
                shutil.copy(os.path.join(self.rig.root, cam, take, name), dst)
            return ""
        if tool == "mkvmerge":
            with open(cmd[cmd.index("-o") + 1], "wb") as f:
                f.write(b"mkv")
            return ""
        if tool == "ffmpeg" and "-f" in cmd and cmd[cmd.index("-f") + 1] == "mov":
            out = cmd[-1]
            with open(out, "wb") as f:
                f.write(b"MOV" + out.encode())
            self.last_tc = cmd[cmd.index("-timecode") + 1]
            return ""
        if tool == "ffmpeg":                       # decode check
            return ""
        if tool == "ffprobe" and "packet=pts_time" in cmd:     # rewrap verify: frame times
            man, pts, residual = self._source(cmd[-1])
            times = [(p + residual / 1e6 + self.time_shift_ms) / 1000 for p in pts]
            if self.frames_override:
                times = times[:self.frames_override]
            return "".join("%.6f\n" % t for t in times)
        if tool == "ffprobe" and "stream_tags=timecode" in cmd:  # rewrap verify: timecode
            man, pts, residual = self._source(cmd[-1])
            return json.dumps({"streams": [{"tags": {"timecode": ingest.grid_origin(
                man["first_frame_wallclock_ns"])[0]}}]})
        if tool == "ffprobe":
            ing = self.ing_ref[0]
            mov = cmd[-1]
            cam = os.path.basename(mov)[:-4]
            take = os.path.basename(os.path.dirname(mov))
            with open(os.path.join(ing.work, take, cam, "manifest.json")) as f:
                man = json.load(f)
            tc, origin, residual = ingest.grid_origin(man["first_frame_wallclock_ns"])
            pts = ingest.read_pts(os.path.join(ing.work, take, cam, "video.pts"))
            n = self.frames_override or ingest.expected_frames(residual, pts[-1])
            return json.dumps({"streams": [{"nb_read_packets": str(n), "avg_frame_rate": "30/1",
                                            "tags": {"timecode": tc}}]})
        raise AssertionError(cmd)

    time_shift_ms = 0.0

    def _source(self, mov):
        ing = self.ing_ref[0]
        cam, take = os.path.basename(mov)[:-4], os.path.basename(os.path.dirname(mov))
        with open(os.path.join(ing.work, take, cam, "manifest.json")) as f:
            man = json.load(f)
        pts = ingest.read_pts(os.path.join(ing.work, take, cam, "video.pts"))
        return man, pts, ingest.grid_origin(man["first_frame_wallclock_ns"])[2]


class FakeDrive:
    def __init__(self, mp):
        self.mp, self.is_present, self.is_mounted, self.ejected, self.clean = mp, True, False, 0, True
        self.uuid = "6AF9-DC1A"

    def filesystem_id(self):
        return self.uuid

    def present(self):
        return self.is_present

    def check(self):
        return self.clean

    def mounted(self):
        return self.is_mounted

    def mode(self):
        return self.mode_ if self.is_mounted else None

    def mount(self, rw=True):
        assert self.is_present
        self.is_mounted, self.mode_ = True, ("rw" if rw else "ro")
        self.mounts = getattr(self, "mounts", []) + [self.mode_]

    def unmount(self):
        self.is_mounted = False

    def eject(self):
        self.is_mounted = False
        self.ejected += 1

    def free_gb(self):
        return 100.0


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.rig = FakeRig(os.path.join(self.tmp, "cams"))
        os.makedirs(self.rig.root)
        for c in ("cam1", "cam2"):
            os.makedirs(os.path.join(self.rig.root, c))
        self.drive = FakeDrive(os.path.join(self.tmp, "studio"))
        os.makedirs(self.drive.mp)
        self.now = [1_000_000.0]
        self.make()

    def make(self):
        cfg = ingest.load_config(None)
        cfg.update(state_dir=os.path.join(self.tmp, "state"), nodes=["cam1", "cam2"],
                   phones_dir=os.path.join(self.tmp, "phones"))
        ref = []
        self.runner = FakeRunner(self.rig, ref)
        self.ing = ingest.Ingest(cfg, runner=self.runner, drive=self.drive, http=self.rig,
                                 clock=lambda: self.now[0])
        self.ing.runner = self.runner
        ref.append(self.ing)

    def folder(self, take=TAKE):
        return os.path.join(self.drive.mp, "takes", "%s-%s-%s_%s" % (take[:4], take[4:6], take[6:8], take))

    def load_take(self):
        with open(os.path.join(self.folder(), "take.json")) as f:
            return json.load(f)

    def command(self, cmd):
        with open(os.path.join(self.ing.cmd_dir, "%f.json" % time.time()), "w") as f:
            json.dump({"cmd": cmd}, f)


class IngestTest(Base):
    # ---- maths
    def test_grid_origin(self):
        tc, origin, residual = ingest.grid_origin(5 * 10**9 + 50_000_000, tz_localtime=time.gmtime)
        self.assertEqual(tc, "00:00:05:01")                     # 50 ms -> frame 1
        self.assertEqual(origin, 5 * 10**9 + 33_333_333)
        self.assertEqual(residual, 50_000_000 - 33_333_333)

    def test_expected_frames_matches_measured(self):
        # Hub test 2026-11-14: 607 input frames, last pts 20192.6 ms -> 608 conformed frames.
        tc, o, r = ingest.grid_origin(1794678660_850000000)     # residual ~ 16.7 ms
        self.assertIn(ingest.expected_frames(r, 20192.6), (607, 608, 609))
        # A 900 ms gap (27 frames) adds frames to the grid, never shifts later ones.
        self.assertEqual(ingest.expected_frames(0, 1000.0 + 900), ingest.expected_frames(0, 1900.0))

    def test_rough_sections(self):
        g = lambda at, missing: {"at_s": at, "gap_ms": 33.3 * (missing + 1), "missing": missing}
        self.assertEqual(ingest.rough_sections([]), [])
        self.assertEqual(ingest.rough_sections([g(5, 1), g(30, 2)]), [])           # sparse: fine
        r = ingest.rough_sections([g(10, 1), g(10.5, 1), g(11.9, 1), g(40, 10)], first_wc_ns=10**18)
        self.assertEqual([(x["start_s"], x["missing"]) for x in r], [(10, 3), (40, 10)])
        self.assertAlmostEqual(r[1]["end_s"], 40.366, places=2)
        self.assertEqual(r[0]["start_wallclock_ns"], 10**18 + 10 * 10**9)
        # a run of drops merges into one section
        run = [g(100 + 0.5 * k, 1) for k in range(20)]
        r = ingest.rough_sections(run)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["missing"], 20)

    # ---- flow
    def test_waits_for_idle_period(self):
        self.rig.add_take("cam1")
        self.ing.last_busy = self.now[0] - 60
        self.assertIn("waiting", self.ing.tick())
        self.now[0] += 31 * 60
        self.assertEqual(self.ing.tick(), "ingested")

    def test_full_take_two_cameras(self):
        self.ing.cfg["video_timing"] = "conform"        # the older path; "real" in RealTimingTest
        self.rig.add_take("cam1")
        self.rig.add_take("cam2", gaps=(10, 200))
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        f = self.folder()
        self.assertEqual(sorted(os.listdir(f)), ["cam1.mov", "cam2.mov", "take.json"])
        doc = self.load_take()
        self.assertEqual(sorted(doc["cameras"]), ["cam1", "cam2"])
        self.assertEqual(doc["cameras"]["cam2"]["dropped"], 2)
        self.assertGreater(doc["cameras"]["cam2"]["repeated"], 0)          # gaps filled
        self.assertEqual(doc["cameras"]["cam1"]["timecode"], doc["cameras"]["cam2"]["timecode"])
        self.assertEqual(set(self.rig.verified), {("cam1", TAKE), ("cam2", TAKE)})
        self.assertFalse(os.path.exists(os.path.join(self.ing.work, TAKE)))           # work cleaned
        self.assertFalse(self.drive.is_mounted)                                       # unmounted after
        self.assertEqual(self.ing.tick(), "nothing to ingest")

    def test_a_sync_asked_for_mid_ingest_runs_before_the_rest(self):
        """Audio takes seconds: it goes before the next camera (user, 2026-12-07 and 2026-12-31)."""
        take2 = "20261116-110000"
        for take in (TAKE, take2):
            self.rig.add_take("cam1", take=take)
            self.rig.add_take("cam2", take=take)
        self.command("start")
        run = self.runner.run

        def run_then_ask(cmd, **kw):                 # the sync arrives while cam1 is worked on
            if cmd[0] != "rsync" and not os.listdir(self.ing.cmd_dir):
                with open(os.path.join(self.ing.cmd_dir, "sync.json"), "w") as f:
                    json.dump({"cmd": "sync", "take": take2, "song": "track-1", "version": 1}, f)
            return run(cmd, **kw)
        self.runner.run = run_then_ask
        done_by_then = []

        def run_syncs():
            for job in (self.ing.state.get("syncs") or {}).values():
                if job["status"] == "queued":
                    job["status"] = "synced"
                    done_by_then.append([len(self.ing.cam_state(TAKE, cam)["done"]) for cam in ("cam1", "cam2")])
        self.ing.run_syncs = run_syncs
        self.assertEqual(self.ing.tick(), "ingested")                             # ingest just goes on afterwards
        self.assertEqual(self.ing.state["syncs"][take2 + "/track-1/v1"]["status"], "synced")
        self.assertGreater(done_by_then[0][0], 1)                                 # after cam1 ...
        self.assertEqual(done_by_then[0][1], 1)                                   # ... and before cam2 (only copied)
        self.assertTrue(all(self.ing.state["takes"][t]["complete"] for t in (TAKE, take2)))

    def test_videos_are_made_before_more_ingest(self):
        """Audio, then videos, then ingest (user, 2026-12-31), for YouTube or not."""
        take2 = "20261116-110000"
        self.rig.add_take("cam1", take=take2)
        self.ing.state["takes"][TAKE] = {"complete": True}
        self.ing.state["renders"] = {
            TAKE + "/song:edit": {"take": TAKE, "song": "song", "version": 1, "kind": "edit", "status": "queued",
                                  "youtube": True},
            TAKE + "/song:story": {"take": TAKE, "song": "song", "version": 1, "kind": "story", "status": "queued",
                                   "youtube": False}}
        order = []
        self.ing.render_edit_job = lambda job: (order.append(job["kind"]), job.update(status="done"))
        ingest_take = self.ing.ingest_take
        self.ing.ingest_take = lambda take_id, cams: (order.append(take_id), ingest_take(take_id, cams))
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(order, ["edit", "story", take2])

    def test_copying_a_camera_makes_way_for_a_video(self):
        """The copy stops (rsync goes on from there) and the next round makes the video first."""
        take2 = "20261116-110000"
        self.rig.add_take("cam1", take=take2)
        self.ing.state["takes"][TAKE] = {"complete": True}
        self.command("start")
        run, order = self.runner.run, []

        def ask_while_copying(cmd, busy=None, **kw):
            if cmd[0] == "rsync" and not order:
                self.assertFalse(busy())
                self.ing.state["renders"] = {TAKE + "/song:edit:x": {"take": TAKE, "song": "song", "version": 1,
                                                                     "kind": "edit", "status": "queued"}}
                self.assertTrue(busy())
                raise ingest.Paused()
            return run(cmd, **kw)
        self.runner.run = ask_while_copying
        self.ing.render_edit_job = lambda job: (order.append("video"), job.update(status="done"))
        ingest_take = self.ing.ingest_take
        self.ing.ingest_take = lambda take_id, cams: (order and order.append(take_id), ingest_take(take_id, cams))
        self.assertEqual(self.ing.tick(), "a request first")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(order, ["video", take2])

    def copies_that_fail(self, failures, others_wait_for):
        """cam1's copy fails `failures` times; cam2's lasts until others_wait_for() is true."""
        for cam in ("cam1", "cam2"):
            self.rig.add_take(cam)
        run, tries = self.runner.run, []

        def copy(cmd, **kw):
            if cmd[0] == "rsync" and cmd[-2].startswith("cam1."):
                tries.append(dict(self.ing.cam_state(TAKE, "cam1")))
                if len(tries) <= failures:
                    raise RuntimeError("rsync failed (255): no route to host")
            elif cmd[0] == "rsync":
                end = time.monotonic() + 10
                while not others_wait_for() and time.monotonic() < end:
                    time.sleep(0.005)
                self.assertTrue(others_wait_for())
            return run(cmd, **kw)
        self.runner.run = copy
        self.command("start")
        return tries

    def test_a_failed_copy_is_shown_at_once_and_tried_again_while_others_copy(self):
        shown = []
        failed = self.ing.pull_failed

        def note(take_id, cam, error):
            failed(take_id, cam, error)
            with open(os.path.join(self.ing.cfg["state_dir"], "state.json")) as f:
                shown.append(json.load(f)["takes"][take_id][cam]["error"])
        self.ing.pull_failed = note
        self.copies_that_fail(2, lambda: "pulled" in self.ing.cam_state(TAKE, "cam1")["done"])
        with mock.patch.object(ingest, "PULL_RETRY_WAITS_S", (0.01, 0.01, 0.01)):
            self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(shown, ["pull: rsync failed (255): no route to host"] * 2)
        self.assertTrue(self.ing.state["takes"][TAKE]["complete"])
        self.assertIsNone(self.ing.cam_state(TAKE, "cam1")["error"])

    def test_a_failed_copy_isnt_waited_for_once_the_others_are_copied(self):
        tries = self.copies_that_fail(99, lambda: self.ing.cam_state(TAKE, "cam1").get("error"))
        start = time.monotonic()
        with mock.patch.object(ingest, "PULL_RETRY_WAITS_S", (60,)):
            self.ing.tick()
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(len(tries), 1)
        self.assertIn("no route to host", self.ing.cam_state(TAKE, "cam1")["error"])
        self.assertIn("marked", self.ing.cam_state(TAKE, "cam2")["done"])

    def test_a_copy_that_keeps_failing_is_left_for_the_next_round(self):
        tries = self.copies_that_fail(99, lambda: len(tries) == 3)
        with mock.patch.object(ingest, "PULL_RETRY_WAITS_S", (0.01, 0.01)):
            self.ing.tick()
        self.assertEqual(len(tries), 3)
        self.assertIn("marked", self.ing.cam_state(TAKE, "cam2")["done"])

    def test_rec_while_a_failed_copy_waits_stops_the_round(self):
        tries = self.copies_that_fail(99, lambda: self.ing.cam_state(TAKE, "cam1").get("error"))
        run = self.runner.run

        def rec_comes(cmd, **kw):
            if cmd[0] == "rsync" and cmd[-2].startswith("cam2."):
                while not tries or not self.ing.cam_state(TAKE, "cam1").get("error"):
                    time.sleep(0.005)
                self.rig.busy = True
                raise ingest.Paused()
            return run(cmd, **kw)
        self.runner.run = rec_comes
        with mock.patch.object(ingest, "PULL_RETRY_WAITS_S", (60,)):
            self.assertEqual(self.ing.tick(), "paused")
        self.assertEqual(len(tries), 1)

    def test_a_youtube_video_waiting_for_its_take_goes_before_the_next_take(self):
        take2 = "20261116-110000"
        for take in (TAKE, take2):
            self.rig.add_take("cam1", take=take)
        self.ing.state["renders"] = {TAKE + "/song:edit": {"take": TAKE, "song": "song", "version": 1, "kind": "edit",
                                                           "status": "queued", "youtube": True}}
        order = []
        self.ing.render_edit_job = lambda job: (order.append("edit"), job.update(status="done"))
        ingest_take = self.ing.ingest_take
        self.ing.ingest_take = lambda take_id, cams: (order.append(take_id), ingest_take(take_id, cams))
        self.command("start")
        self.assertEqual(self.ing.tick(), "a request first")      # its take is in: the video next
        self.assertEqual(order, [TAKE])
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(order, [TAKE, "edit", take2])

    def test_busy_pauses_and_resumes(self):
        self.rig.add_take("cam1")
        self.command("start")
        self.runner.pause_on = "ffmpeg"
        self.assertEqual(self.ing.tick(), "paused")
        self.assertFalse(os.path.exists(os.path.join(self.folder(), "cam1.mov")))
        self.assertIn("pulled", self.ing.cam_state(TAKE, "cam1")["done"])
        self.runner.pause_on = None
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(self.runner.calls.count("rsync"), 1)                # not re-pulled

    def test_rig_busy_blocks_start(self):
        self.rig.add_take("cam1")
        self.rig.busy = True
        self.command("start")
        self.assertEqual(self.ing.tick(), "rig busy")
        self.assertEqual(self.runner.calls, [])

    def test_snapshots_dont_block_ingest(self):
        self.rig.add_take("cam1")
        self.rig.node_mode = "snapshot"          # the cameras view taking a still
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")

    def test_sha_mismatch_repulls(self):
        man = self.rig.add_take("cam1")
        man["sha256"]["video.h264"] = "0" * 64
        with open(os.path.join(self.rig.root, "cam1", TAKE, "manifest.json"), "w") as fh:
            json.dump(man, fh)
        self.command("start")
        self.ing.tick()
        cs = self.ing.cam_state(TAKE, "cam1")
        self.assertIn("mismatch", cs["error"])
        self.assertEqual(cs["done"], [])
        self.assertFalse(os.path.exists(os.path.join(self.folder(), "cam1.mov")))
        self.assertEqual(self.rig.verified, {})

    def test_waits_for_camera_hash(self):
        self.rig.add_take("cam1", hashed=False)
        self.command("start")
        self.ing.tick()
        self.assertIn("hashing", self.ing.cam_state(TAKE, "cam1")["error"])
        self.rig.add_take("cam1", hashed=True)
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertTrue(os.path.exists(os.path.join(self.folder(), "cam1.mov")))

    def test_verify_failure_keeps_take_on_camera(self):
        self.rig.add_take("cam1")
        self.runner.frames_override = 5
        self.command("start")
        self.ing.tick()
        self.assertIn("verify failed", self.ing.cam_state(TAKE, "cam1")["error"])
        self.assertEqual(self.rig.verified, {})
        self.assertFalse(os.path.exists(self.folder()))

    def test_gives_up_after_repeated_verify_failures(self):
        """A source that can never verify is tried GIVE_UP_AFTER times, then left alone.

        (its end lost in a camera reboot) No convert-and-verify every round.
        """
        self.rig.add_take("cam1")
        self.runner.frames_override = 5
        for _ in range(ingest.GIVE_UP_AFTER):
            self.command("start")
            self.ing.tick()
        cs = self.ing.cam_state(TAKE, "cam1")
        self.assertTrue(cs["gave_up"])
        self.assertIn("gave up after 3 tries: verify failed", cs["error"])
        self.assertNotIn(TAKE, self.ing.pending())           # not picked up again
        self.assertEqual(self.rig.verified, {})               # and still kept on the camera

    def test_a_failed_take_is_deleted_with_its_copies_on_the_cameras(self):
        """Delete take on a take ingest gave up on (user, 2026-11-21).

        Nothing is on the drive, so it doesn't need the drive; the cameras delete their unverified
        copies, and one that was offline is asked again when ingest next finds the take on it.
        """
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        self.runner.frames_override = 5
        for _ in range(ingest.GIVE_UP_AFTER):
            self.command("start")
            self.ing.tick()
        self.assertTrue(self.ing.cam_state(TAKE, "cam1")["gave_up"])
        self.assertTrue(os.path.isdir(os.path.join(self.ing.work, TAKE)))
        self.drive.present = lambda: False
        self.rig.offline.add("cam2")
        with open(os.path.join(self.ing.cmd_dir, "%f-delete_take.json" % time.time()), "w") as f:
            json.dump({"cmd": "delete_take", "take": TAKE}, f)
        self.ing.tick()
        self.assertNotIn(TAKE, self.ing.state["takes"])
        self.assertFalse(os.path.exists(os.path.join(self.ing.work, TAKE)))
        self.assertEqual(os.listdir(os.path.join(self.rig.root, "cam1")), [])
        self.assertEqual(self.ing.state["removed_takes"][TAKE]["left_on"], ["cam2"])
        self.rig.offline.clear()                              # back online
        self.assertEqual(self.ing.pending(), {})               # not ingested again, but deleted there
        self.assertEqual(os.listdir(os.path.join(self.rig.root, "cam2")), [])
        self.assertEqual(self.ing.state["removed_takes"][TAKE]["left_on"], [])

    def test_a_success_resets_the_count(self):
        cs = {"done": []}
        self.ing.record_failure(cs, "verified", RuntimeError("verify failed: x"))
        self.ing.record_failure(cs, "verified", RuntimeError("verify failed: x"))
        self.ing.state["takes"][TAKE] = {"cam1": cs}
        self.ing.mark(TAKE, "cam1", "verified")
        self.ing.record_failure(cs, "verified", RuntimeError("verify failed: x"))
        self.assertNotIn("gave_up", cs)                        # 1 in a row, not 3

    def test_transient_failures_never_give_up(self):
        cs = {"done": []}
        for _ in range(5):
            self.ing.record_failure(cs, "written", RuntimeError("drive full"))
        self.assertNotIn("gave_up", cs)

    def test_offline_camera_merged_later(self):
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        self.rig.offline.add("cam2")
        self.command("start")
        self.ing.tick()
        doc = self.load_take()
        self.assertEqual(sorted(doc["cameras"]), ["cam1"])
        self.rig.offline.clear()
        self.command("start")
        self.ing.tick()
        doc = self.load_take()
        self.assertEqual(sorted(doc["cameras"]), ["cam1", "cam2"])

    def test_failing_camera_does_not_hold_back_others(self):
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        self.command("start")
        orig = self.ing.conform

        def conform(take_id, cam, man):
            if cam == "cam2" and fail[0]:
                raise RuntimeError("ffmpeg failed (1): ")
            orig(take_id, cam, man)
        fail = [True]
        self.ing.conform = conform
        self.ing.tick()
        self.assertEqual(set(self.rig.verified), {("cam1", TAKE)})
        self.assertFalse(os.path.exists(os.path.join(self.folder(), "take.json")))   # not complete
        self.assertEqual(set(self.ing.pending()[TAKE]), {"cam2"})
        fail[0] = False                                  # cam2 fixed: take completes later
        self.command("start")
        self.ing.tick()
        doc = self.load_take()
        self.assertEqual(sorted(doc["cameras"]), ["cam1", "cam2"])
        self.assertEqual(doc["manifests"]["cam1"]["camera"], "cam1")      # kept on the hub
        self.assertTrue(self.ing.state["takes"][TAKE]["complete"])
        self.assertFalse(os.path.exists(os.path.join(self.ing.work, TAKE)))

    def test_last_camera_waits_for_take_json(self):
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        self.command("start")
        orig = self.ing.write_take_json

        def broken(take_id, cams):
            raise RuntimeError("drive gone")
        self.ing.write_take_json = broken
        with self.assertRaises(RuntimeError):
            self.ing.tick()
        self.assertEqual(set(self.rig.verified), {("cam1", TAKE)})    # cam2 is last: waits
        self.ing.write_take_json = orig
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(sorted(self.load_take()["cameras"]), ["cam1", "cam2"])
        self.assertEqual(set(self.rig.verified), {("cam1", TAKE), ("cam2", TAKE)})

    def test_no_drive_and_eject(self):
        self.rig.add_take("cam1")
        self.drive.is_present = False
        self.command("start")
        self.assertIn("no STUDIO drive", self.ing.tick())
        self.drive.is_present = True
        self.command("eject")
        self.ing.tick()
        self.assertEqual(self.drive.ejected, 1)

    def test_dirty_drive_not_written(self):
        self.rig.add_take("cam1")
        self.drive.clean = False
        self.command("start")
        self.assertIn("repair", self.ing.tick())
        self.assertFalse(os.path.exists(self.folder()))

    def test_timecode_from_first_frame(self):
        self.rig.add_take("cam1")
        self.command("start")
        self.ing.tick()
        tc, _, _ = ingest.grid_origin(WC0)
        self.assertEqual(self.runner.last_tc, tc)

    def test_state_survives_restart(self):
        self.rig.add_take("cam1")
        self.command("start")
        self.runner.pause_on = "ffmpeg"
        self.ing.tick()
        self.make()                                   # service restarted
        self.assertIn("pulled", self.ing.cam_state(TAKE, "cam1")["done"])


class ProgressTest(Base):
    """Step progress and ETA shown in the UI."""

    def test_ffmpeg_progress_reads_last_out_time(self):
        p = os.path.join(self.tmp, "progress.txt")
        with open(p, "w") as f:
            f.write("frame=10\nout_time_us=N/A\nprogress=continue\n"
                    "frame=300\nout_time_us=10000000\nprogress=continue\n")
        self.assertAlmostEqual(ingest.ffmpeg_progress(p, 40.0), 0.25)
        self.assertIsNone(ingest.ffmpeg_progress(p + ".missing", 40.0))
        self.assertIsNone(ingest.ffmpeg_progress(p, 0))

    def test_queue_listed_with_eta_before_work_starts(self):
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        todo = self.ing.pending()
        self.ing.register(todo)
        self.ing.save()
        cams = self.ing.state["takes"][TAKE]
        self.assertEqual(set(cams), {"cam1", "cam2"})
        self.assertEqual(cams["cam1"]["done"], [])
        self.assertAlmostEqual(cams["cam1"]["duration_s"], 10.0)      # 300 frames, no duration_s
        # Every step at its default rate plus overhead, for both cameras.
        per_cam = sum(ingest.DEFAULT_RATES.values()) * 10.0 + 6 * ingest.STEP_OVERHEAD_S
        self.assertAlmostEqual(self.ing.state["eta_s"], round(2 * per_cam), delta=1)

    def test_eta_uses_progress_of_current_step(self):
        cs = self.ing.cam_state(TAKE, "cam1")
        cs.update(duration_s=600.0, done=["pulled", "checked"])
        self.ing.begin(TAKE, "cam1", "conformed")
        self.now[0] += 100
        self.ing.progress(TAKE, "cam1", 0.25)          # 100 s for 25% -> 300 s left
        later = (ingest.DEFAULT_RATES["verified"] + ingest.DEFAULT_RATES["written"]) * 600 \
            + 3 * ingest.STEP_OVERHEAD_S
        self.assertAlmostEqual(self.ing.cam_eta(cs), 300 + later, delta=1)

    def test_rates_learned_and_skipped_when_rig_was_busy(self):
        cs = self.ing.cam_state(TAKE, "cam1")
        cs["duration_s"] = 100.0
        self.ing.begin(TAKE, "cam1", "conformed")
        self.now[0] += 52                               # 50 s of work + 2 s overhead -> 0.5
        self.ing.mark(TAKE, "cam1", "conformed")
        self.assertAlmostEqual(self.ing.rates()["conformed"], 0.6 * 1.0 + 0.4 * 0.5)
        before = self.ing.rates()["verified"]
        self.ing.begin(TAKE, "cam1", "verified")
        self.now[0] += 500
        self.ing.last_busy = self.now[0] - 1            # paused part-way: don't learn
        self.ing.mark(TAKE, "cam1", "verified")
        self.assertEqual(self.ing.rates()["verified"], before)
        self.assertIsNone(cs.get("step"))

    def test_all_done_counts_the_cameras_and_their_caches(self):
        self.rig.add_take("cam1")
        self.ing.register(self.ing.pending())
        self.ing.save()
        caches = sum(forecast.cache_seconds({}, kind, 10.0) for kind in forecast.DEFAULT_CACHE_RATES)
        self.assertAlmostEqual(self.ing.state["all_done_s"], self.ing.state["eta_s"] + caches, delta=1)

    def test_all_done_adds_ingest_s_idle_wait_and_a_queued_video(self):
        self.ing.state["takes"][TAKE] = {"complete": True}
        self.ing.state["renders"] = {TAKE + "/song:edit": {"take": TAKE, "song": "song", "version": 1, "kind": "edit",
                                                           "status": "queued", "youtube": False, "length_s": 100}}
        self.ing.last_busy = self.now[0] - 600                    # 20 of the 30 min idle to go
        self.assertEqual(self.ing.all_done_s(), 1200 + 100 * forecast.DEFAULT_RENDER_RATES["edit"])
        self.ing.manual = True                                    # asked for: no wait
        self.assertEqual(self.ing.all_done_s(), 100 * forecast.DEFAULT_RENDER_RATES["edit"])

    def test_all_done_counts_hub_upload_s_queue(self):
        spool = os.path.join(self.tmp, "uploads")
        os.makedirs(spool)
        self.ing.cfg["youtube_spool_dir"] = spool
        youtube_upload.write_record(spool, {"key": "v1", "status": "uploading",
                                            "bytes": 1000 * forecast.UPLOAD_BYTES_PER_S,
                                            "progress": 0.25})
        youtube_upload.write_record(spool, {"key": "v0", "status": "done", "bytes": 1e12, "progress": 1.0})
        self.assertEqual(self.ing.all_done_s(), 750)

    def test_nothing_queued_no_all_done(self):
        self.ing.save()
        self.assertIsNone(self.ing.state["all_done_s"])

    def test_cache_rate_learned_when_the_item_is_made(self):
        cs = self.ing.cam_state(TAKE, "cam1")
        cs.update(duration_s=100.0, frames_cam=3000)
        self.ing.cfg["proxies_dir"] = os.path.join(self.tmp, "proxies")
        self.ing.doing("proxy", take=TAKE, camera="cam1")
        self.now[0] += 52
        self.ing.done_doing()                                     # stopped: no file, nothing learned
        self.assertNotIn("proxy", self.ing.state.get("cache_rates") or {})
        self.ing.doing("proxy", take=TAKE, camera="cam1")
        self.now[0] += 52
        os.makedirs(os.path.join(self.tmp, "proxies", TAKE))
        open(os.path.join(self.tmp, "proxies", TAKE, "cam1.mp4"), "w").close()
        self.ing.done_doing()
        self.assertAlmostEqual(self.ing.state["cache_rates"]["proxy"], 0.6 * 0.28 + 0.4 * 0.5)

    def test_full_run_ends_with_no_eta_and_no_current_step(self):
        self.rig.add_take("cam1")
        self.command("start")
        self.ing.tick()
        cs = self.ing.state["takes"][TAKE]["cam1"]
        self.assertIn("marked", cs["done"])
        self.assertIsNone(cs.get("step"))
        self.assertIsNone(self.ing.state["eta_s"])
        self.assertEqual(cs["mov_bytes"], os.path.getsize(cs["path"]))


class AudioCopyTest(Base):
    def setUp(self):
        super().setUp()
        self.ing.cfg["audio_dir"] = self.adir = os.path.join(self.tmp, "audio")
        self.ing.state["takes"][TAKE] = {}

    def put(self, take, rel, data):
        p = os.path.join(self.adir, take, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_finished_files_of_known_takes_are_copied_once(self):
        self.put(TAKE, "songs.json", b'{"songs": []}')
        self.put(TAKE, "track-1/v1/mix.wav", b"RIFF" + b"\x00" * 100)
        self.put(TAKE, "track-1/v2/mix2.wav.part", b"half")              # still uploading
        self.put("20990101-000000", "songs.json", b"{}")                  # aborted / unknown take
        todo = self.ing.audio_pending()
        self.assertEqual(sorted(r for r, _, _ in todo[TAKE]), ["songs.json", "track-1/v1/mix.wav"])
        self.assertNotIn("20990101-000000", todo)
        self.ing.copy_audio(todo)
        dst = os.path.join(self.folder(), "audio", "track-1", "v1", "mix.wav")
        with open(dst, "rb") as f:
            self.assertEqual(f.read(), b"RIFF" + b"\x00" * 100)
        self.assertEqual(self.ing.audio_pending(), {})
        # songs.json changes when a version is added: copied again
        p = self.put(TAKE, "songs.json", b'{"songs": [1]}')
        os.utime(p, ns=(1, 2))
        self.assertEqual([r for r, _, _ in self.ing.audio_pending()[TAKE]], ["songs.json"])

    def test_tick_copies_audio_when_there_is_no_video_to_ingest(self):
        """At once: the 30 minutes of quiet are for ingest (user, 2026-12-31)."""
        self.put(TAKE, "scratch/scratch.wav", b"RIFF" + b"\x01" * 10)
        self.ing.tick()
        self.assertFalse(os.path.exists(self.folder()))                    # nothing of the take on the drive yet
        self.ing.state["takes"][TAKE] = {"complete": True, "drive_id": self.drive.filesystem_id()}
        self.ing.last_busy = self.now[0] - 5
        self.assertEqual(self.ing.tick(), "waiting for 30 min idle")
        self.assertTrue(os.path.exists(os.path.join(self.folder(), "audio", "scratch", "scratch.wav")))
        self.assertFalse(self.drive.is_mounted)                            # unmounted after writing

    def test_no_copy_while_rig_busy(self):
        self.put(TAKE, "songs.json", b"{}")
        self.rig.busy = True
        self.ing.manual = True
        self.ing.state["takes"][TAKE] = {"complete": True}
        self.ing.tick()
        self.assertFalse(os.path.exists(os.path.join(self.folder(), "audio")))

    def test_a_copy_that_fails_says_why_and_holds_nothing_up(self):
        self.put(TAKE, "track-1/v1/mix.wav", b"RIFF")
        self.ing.state["takes"][TAKE] = {"complete": True}
        copy, self.ing.copy_verified = (self.ing.copy_verified,
                                        lambda src, dst: (_ for _ in ()).throw(RuntimeError("drive full")))
        self.ing.do_audio()
        self.assertEqual(self.ing.state["audio_error"], "drive full")
        self.assertFalse(self.ing.audio_work() and self.ing.audio_to_copy())    # not tried again at once
        self.ing.copy_verified, self.ing.audio_retry_at = copy, 0.0             # a minute later, with room
        self.ing.do_audio()
        self.assertIsNone(self.ing.state["audio_error"])
        self.assertEqual(self.ing.audio_pending(), {})

    def test_a_long_job_stops_for_audio_and_goes_on(self):
        """A render asks "must I wait?" all the time: yes once, so its processes are suspended.

        Then the audio is done and it goes on, its place on the page as before.
        """
        self.ing.state["takes"][TAKE] = {"complete": True}
        working_on = {"kind": "proxy", "take": TAKE, "camera": "cam1", "started": self.now[0]}
        self.ing.state.update(activity=working_on, step="proxy cam1")
        must_wait = self.ing.pausing_for_audio(lambda: self.rig.busy)
        self.assertFalse(must_wait())
        self.put(TAKE, "track-1/v1/mix.wav", b"RIFF")
        copied = os.path.join(self.folder(), "audio", "track-1", "v1", "mix.wav")
        self.assertFalse(must_wait())                                           # it looks every 2 s
        self.ing.audio_looked_at = float("-inf")
        self.assertTrue(must_wait())
        self.assertFalse(os.path.exists(copied))                                # only once it's suspended
        self.assertFalse(must_wait())
        self.assertTrue(os.path.exists(copied))
        self.assertEqual((self.ing.state["activity"], self.ing.state["step"]), (working_on, "proxy cam1"))
        self.rig.busy = True
        # a take still stops it for as long as it lasts
        self.assertTrue(must_wait())
        self.assertTrue(must_wait())
        self.rig.busy = False
        self.assertFalse(must_wait())


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class RenderFixture:
    """A take with two 6 s cameras on the drive and a synced 8 s bounce (real ffmpeg)."""
    ORIGIN = 1_794_688_180_200_000_000          # on the 30 fps grid

    def make_take_and_bounce(self):
        self.ing.cfg.update(audio_dir=os.path.join(self.tmp, "audio"))
        folder = self.folder()
        os.makedirs(folder)
        for cam, src in (("cam1", "testsrc2"), ("cam2", "smptehdbars")):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "%s=size=640x360:rate=30" % src,
                            "-t", "6", "-c:v", "libx264", "-preset", "ultrafast", "-g", "60", "-y",
                            os.path.join(folder, cam + ".mov")], check=True)
        man = lambda: {"first_frame_wallclock_ns": self.ORIGIN + 10_000_000,          # noqa: E731
                       "last_frame_wallclock_ns": self.ORIGIN + 5_990_000_000, "gaps": []}
        with open(os.path.join(folder, "take.json"), "w") as f:
            json.dump({"take_id": TAKE, "cameras": {}, "manifests": {"cam1": man(), "cam2": man()}}, f)
        d = os.path.join(self.ing.cfg["audio_dir"], TAKE, "song", "v1")
        os.makedirs(d)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=8", "-ar", "48000",
                        "-y", os.path.join(d, "mix.wav")], check=True)
        with open(os.path.join(d, "version.json"), "w") as f:
            json.dump({"filename": "mix.wav", "duration_s": 8.0, "song": "Song"}, f)
        with open(os.path.join(d, "sync.json"), "w") as f:      # bounce starts 1 s before the cameras
            json.dump({"bounce_start_ns": self.ORIGIN - 1_000_000_000, "anchor": "test"}, f)
        self.ing.state["takes"][TAKE] = {"complete": True}


class EditRenderYouTubeTest(RenderFixture, Base):
    """The editor's video with "Upload to YouTube"; the render itself is stubbed.

    After the drive has it, hub-ingest's copy goes to the upload folder with a record for
    hub-upload.
    """

    def setUp(self):
        super().setUp()
        self.make_take_and_bounce()
        state = os.path.join(self.tmp, "hubd")
        self.spool = os.path.join(self.tmp, "youtube", "uploads")
        static = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "hubd",
                              "static")
        self.ing.cfg.update(hubd_state_dir=state, youtube_spool_dir=self.spool,
                            looks_path=os.path.join(static, "editor", "looks.json"),
                            fonts_dir=os.path.join(static, "shared", "vendor", "fonts"))
        os.makedirs(os.path.join(state, "edits", TAKE))
        with open(os.path.join(state, "edits", TAKE, "song.json"), "w") as f:
            json.dump({"cuts": [{"at_ns": 0, "camera": "cam1"}],
                       "title": {"on": True, "text": "Blue in Green", "lines": ["Anna, piano"]}}, f)

        class FakeRenderer:
            def __init__(self, *args, **kwargs):
                self.total_frames, self.shots = 30, [None]

            def run(self, out):
                with open(out, "wb") as f:
                    f.write(b"\0" * 5000)
        originals = (ingest.edit_render.EditRenderer, ingest.render.probe_output)
        ingest.edit_render.EditRenderer = FakeRenderer
        ingest.render.probe_output = lambda path: {"frames": 30, "rate": "30/1", "size": (1920, 1080),
                                                   "duration_s": 1.0}
        self.addCleanup(setattr, ingest.edit_render, "EditRenderer", originals[0])
        self.addCleanup(setattr, ingest.render, "probe_output", originals[1])

    def checkpoint(self, name, text):
        """A checkpoint as hubd makes one: the edit with this title."""
        folder = os.path.join(self.tmp, "hubd", "checkpoints", TAKE, "song")
        ingest.checkpoint_files.write(folder, ingest.checkpoint_files.document(
            name, 1.0, "video", {"cuts": [{"at_ns": 0, "camera": "cam1"}], "range_ns": [0, 6_000_000_000],
                                 "title": {"on": True, "text": text, "lines": []}}, 1))
        return name

    def edit_beside(self, number):
        with open(os.path.join(self.folder(), "edits", "song", "song-video%d.json" % number)) as f:
            return json.load(f)

    def test_a_series_from_one_song_is_made_in_order_each_from_its_checkpoint(self):
        # Asked for one after the other while the edit goes on changing (user, 2026-12-31).
        names = [self.checkpoint("20261231-10000%d" % n, "Clip %d" % n) for n in (3, 1, 2)]
        for n, name in enumerate(names, 1):
            self.queue_edit(n == 3, checkpoint=name, order=n)
        self.ing.handle_commands()
        jobs = self.ing.state["renders"]
        self.assertEqual(len(jobs), 3)
        for n, name in enumerate(names):
            jobs["%s/song:edit:%s" % (TAKE, name)]["queued_at"] = 10.0 + n
            jobs["%s/song:edit:%s" % (TAKE, name)]["youtube"] = False
        self.ing.run_renders()
        self.assertEqual([self.edit_beside(n)["title"]["text"] for n in (1, 2, 3)], ["Clip 3", "Clip 1", "Clip 2"])
        videos = self.ing.state["videos"][TAKE]["song"]
        self.assertEqual([(v["number"], v["checkpoint"]) for v in videos], list(zip((1, 2, 3), names)))
        self.assertEqual(list(jobs), ["%s/song:edit:%s" % (TAKE, names[2])])       # the others are in the videos

    def test_a_video_knows_when_it_was_asked_for(self):
        # Its name until the user gives it one (user, 2026-12-31), also on another hub.
        asked, name = "20261231-150605", self.checkpoint("20261231-100001", "Clip")
        self.ing.queue_render({"take": TAKE, "song": "song", "version": 1, "kind": "edit", "checkpoint": name,
                               "asked": asked})
        self.ing.run_renders()
        self.assertEqual(self.ing.state["videos"][TAKE]["song"][0]["asked"], asked)
        on_drive = ingest.drive_records.videos_in(self.folder())["song"][0]
        self.assertEqual((on_drive["asked"], on_drive["checkpoint"]), (asked, name))
        self.ing.queue_render({"take": TAKE, "song": "song", "version": 1, "kind": "story", "asked": "../x"})
        self.assertIsNone(self.ing.state["renders"][TAKE + "/song:story"]["asked"])

    def test_the_audio_sits_where_the_checkpoint_says(self):
        # Also when it was never synced: the position is part of the edit (user, 2026-12-31).
        os.remove(os.path.join(self.ing.cfg["audio_dir"], TAKE, "song", "v1", "sync.json"))
        name = self.checkpoint("20261231-100001", "Clip")
        folder = os.path.join(self.tmp, "hubd", "checkpoints", TAKE, "song")
        document = ingest.checkpoint_files.read(os.path.join(folder, name + ".json"))
        ingest.checkpoint_files.write(folder, dict(document, bounce_start_ns=1234567890))
        self.queue_edit(False, checkpoint=name)
        self.ing.handle_commands()
        self.ing.run_renders()
        self.assertEqual(self.edit_beside(1)["bounce_start_ns"], 1234567890)

    def render_folder(self):
        return os.path.join(self.ing.work, "renders", TAKE)

    def test_rec_during_the_copy_doesnt_cost_the_render(self):
        self.queue_edit(False, checkpoint=self.checkpoint("20261231-100001", "Clip"))
        self.ing.handle_commands()
        renders, copies = [], []
        run, copy = ingest.edit_render.EditRenderer.run, self.ing.copy_verified
        ingest.edit_render.EditRenderer.run = lambda r, out: (renders.append(out), run(r, out))

        def rec_comes(src, dst):
            copies.append(os.path.basename(dst))
            if dst.endswith(".mp4") and len(renders) == 1 and copies.count("song-video1.mp4") == 1:
                raise ingest.Paused()
            return copy(src, dst)
        self.ing.copy_verified = rec_comes
        with self.assertRaises(ingest.Paused):
            self.ing.run_renders()
        self.ing.save()
        again = ingest.Ingest(self.ing.cfg, runner=self.ing.runner, drive=self.ing.drive, http=self.ing.http)
        again.copy_verified = rec_comes                      # hub-ingest restarted meanwhile
        again.rig_busy = lambda: False
        again.run_renders()
        self.assertEqual(len(renders), 1)
        job = list(again.state["renders"].values())[0]
        self.assertEqual((job["status"], job["video_number"]), ("done", 1))
        self.assertNotIn("made", job)
        self.assertEqual(self.edit_beside(1)["title"]["text"], "Clip")
        self.assertEqual(os.listdir(self.render_folder()), [f for f in os.listdir(self.render_folder())
                                                            if not f.startswith("song-")])

    def test_another_file_in_its_place_isnt_taken_for_the_finished_video(self):
        tmp, beside = os.path.join(self.tmp, "a.mp4"), os.path.join(self.tmp, "a.json")
        for path in (tmp, beside):
            with open(path, "w") as f:
                f.write("one")
        found = os.stat(tmp)
        job = {"made": {"bytes": found.st_size, "mtime_ns": found.st_mtime_ns}}
        self.assertTrue(self.ing.still_made(job, tmp, beside))
        self.assertFalse(self.ing.still_made({}, tmp, beside))
        os.utime(tmp, ns=(1, 1))
        self.assertFalse(self.ing.still_made(job, tmp, beside))

    def test_no_render_starts_without_room_for_it(self):
        for where, change in (("the STUDIO drive", lambda: setattr(self.ing.drive, "free_gb", lambda: 0.4)),
                              ("the hub", lambda: setattr(self.ing, "need_space", self.no_room_on_the_hub))):
            self.queue_edit(False, checkpoint=self.checkpoint("20261231-100001", "Clip"))
            self.ing.handle_commands()
            change()
            with mock.patch.object(ingest.edit_render.EditRenderer, "run") as run:
                self.ing.run_renders()
            run.assert_not_called()
            job = list(self.ing.state["renders"].values())[0]
            self.assertEqual(job["status"], "error")
            self.assertIn("not enough space on " + where, job["error"])

    @staticmethod
    def no_room_on_the_hub(where, free, need):
        ingest.Ingest.need_space(where, 1e6 if where == "the hub" else free, need)

    def test_a_failed_render_leaves_no_big_files_on_the_hub(self):
        self.queue_edit(False, checkpoint=self.checkpoint("20261231-100001", "Clip"))
        self.ing.handle_commands()
        self.ing.copy_verified = mock.Mock(side_effect=RuntimeError("did not verify"))
        self.ing.run_renders()
        self.assertEqual(list(self.ing.state["renders"].values())[0]["status"], "error")
        self.assertEqual([f for f in os.listdir(self.render_folder()) if f.startswith("song-")], [])

    def test_a_request_goes_between_two_videos_of_a_long_queue(self):
        for n in (1, 2):
            self.queue_edit(False, checkpoint=self.checkpoint("20261231-10000%d" % n, "Clip"), order=n)
        self.ing.handle_commands()
        make, made = self.ing.render_edit_job, []

        def make_and_ask(job):
            made.append(job["checkpoint"])
            make(job)
            if len(made) == 1:
                self.command("start")
        self.ing.render_edit_job = make_and_ask
        self.ing.run_renders()
        self.assertEqual(len(made), 1)
        self.ing.handle_commands()
        self.ing.run_renders()
        self.assertEqual(len(made), 2)

    def test_a_checkpoint_that_is_gone_fails_only_its_own_video(self):
        self.queue_edit(False, checkpoint="20261231-100009", order=1)
        self.queue_edit(False, checkpoint=self.checkpoint("20261231-100001", "Clip"), order=2)
        self.ing.handle_commands()
        self.ing.run_renders()
        by_status = {j["status"]: j for j in self.ing.state["renders"].values()}
        self.assertIn("checkpoint", by_status["error"]["error"])
        self.assertEqual(by_status["done"]["video_number"], 1)

    def test_checkpoints_go_to_the_drive_and_come_back_with_it(self):
        name = self.checkpoint("20261231-100001", "Clip")
        path = os.path.join(self.tmp, "hubd", "checkpoints", TAKE, "song", name + ".json")
        os.utime(path, (1, 1))
        self.ing.state["drive_index"] = {"drive_id": "X", "present": True, "takes": {TAKE: {}}}
        self.assertEqual([p[:3] for p in self.ing.checkpoints_pending()], [(TAKE, "song", name)])
        self.ing.update_drive_records()
        copy = os.path.join(self.folder(), "edits", "song", "checkpoints", name + ".json")
        self.assertTrue(os.path.exists(copy))
        self.assertEqual(self.ing.checkpoints_pending(), [])
        self.assertEqual(self.ing.checkpoints_pending(), [])                      # known by its time now
        document = ingest.checkpoint_files.read(path)
        document["name"] = "Reel 1"                                               # named later
        ingest.checkpoint_files.write(os.path.dirname(path), document)
        os.utime(path, (2, 2))
        self.ing.update_drive_records()
        self.assertEqual(ingest.checkpoint_files.read(copy)["name"], "Reel 1")
        described = ingest.drive_records.describe_take(self.folder())
        shutil.rmtree(os.path.join(self.tmp, "hubd", "checkpoints"))
        self.ing.restore_checkpoints(TAKE, described)                             # the drive on a fresh hub
        self.assertEqual(ingest.checkpoint_files.read(path)["name"], "Reel 1")
        self.ing.forget_take(TAKE, "test")
        self.assertFalse(os.path.exists(path))

    def test_older_videos_get_a_checkpoint_from_the_edit_beside_them(self):
        self.queue_edit(False)
        self.ing.tick()
        video = self.ing.state["videos"][TAKE]["song"][0]
        del video["checkpoint"]                                                   # made before there were any
        self.assertEqual(self.ing.import_video_edits(), 1)
        folder = os.path.join(self.tmp, "hubd", "checkpoints", TAKE, "song")
        found = ingest.checkpoint_files.read(os.path.join(folder, video["checkpoint"] + ".json"))
        self.assertEqual((found["edit"]["title"]["text"], found["kind"], found["at"]),
                         ("Blue in Green", "video", video["made_at"]))
        self.assertEqual(self.ing.import_video_edits(), 0)

    def queue_edit(self, youtube, take_name=None, channel=None, checkpoint=None, order=1):
        with open(os.path.join(self.ing.cmd_dir, "%d-render.json" % order), "w") as f:
            json.dump({"cmd": "render", "checkpoint": checkpoint, "take": TAKE, "song": "song", "version": 1,
                       "kind": "edit",
                       "youtube": youtube, "youtube_channel": channel, "song_name": "Song name",
                       "take_name": take_name}, f)

    def test_the_description_ends_with_the_studio_and_date(self):
        self.queue_edit(True, take_name="Sunday jam")
        self.ing.tick()
        job = self.ing.state["renders"][TAKE + "/song:edit"]
        with open(os.path.join(self.spool, job["upload"] + ".json")) as f:
            description = json.load(f)["metadata"]["snippet"]["description"]
        self.assertTrue(description.endswith("Recorded at Brockley Live Studios %s-%s-%s."
                                             % (TAKE[:4], TAKE[4:6], TAKE[6:8])), description)

    def test_the_video_goes_to_the_upload_folder(self):
        self.queue_edit(True)
        self.ing.tick()
        job = self.ing.state["renders"][TAKE + "/song:edit"]
        self.assertEqual(job["status"], "done", job.get("error"))
        self.assertEqual(job["upload"], TAKE + "_song_video1")
        self.assertTrue(os.path.exists(os.path.join(self.folder(), "edits", "song", "song-video1.mp4")))
        with open(os.path.join(self.spool, job["upload"] + ".json")) as f:
            record = json.load(f)
        self.assertEqual((record["status"], record["channel"]), ("queued", None))     # None: the default channel
        self.assertEqual(record["metadata"]["snippet"]["title"], "Blue in Green")
        self.assertEqual(record["metadata"]["status"]["privacyStatus"], "private")
        self.assertEqual(record["file"], "edits/song/song-video1.mp4")
        self.assertEqual(os.path.getsize(os.path.join(self.spool, job["upload"] + ".mp4")), 5000)
        self.assertEqual(os.listdir(os.path.join(self.ing.work, "renders", TAKE)), [])     # nothing left behind

    def test_the_upload_is_for_the_songs_channel(self):
        self.queue_edit(True, channel="yonks")
        self.ing.tick()
        job = self.ing.state["renders"][TAKE + "/song:edit"]
        self.assertEqual(job["youtube_channel"], "yonks")
        with open(os.path.join(self.spool, job["upload"] + ".json")) as f:
            self.assertEqual(json.load(f)["channel"], "yonks")

    def with_thumbnail(self, make):
        edit_path = os.path.join(self.tmp, "hubd", "edits", TAKE, "song.json")
        with open(edit_path) as f:
            edit = json.load(f)
        with open(edit_path, "w") as f:
            json.dump(dict(edit, thumbnail={"at_ns": 500_000_000, "darken": 0.3}), f)
        original = ingest.video_thumbnail.make
        ingest.video_thumbnail.make = make
        self.addCleanup(setattr, ingest.video_thumbnail, "make", original)

    def test_the_thumbnail_goes_to_the_drive_and_with_the_upload(self):
        made = []

        def make(video, edit, song_name, length_s, fonts_dir, out):
            made.append((edit["thumbnail"]["at_ns"], song_name, length_s))
            with open(out, "wb") as f:
                f.write(b"jpeg")
            return out
        self.with_thumbnail(make)
        self.queue_edit(True)
        self.ing.tick()
        job = self.ing.state["renders"][TAKE + "/song:edit"]
        self.assertEqual(job["status"], "done", job.get("error"))
        self.assertEqual(made, [(500_000_000, "Song name", 1.0)])
        with open(os.path.join(self.folder(), "edits", "song", "song-video1-thumbnail.jpg"), "rb") as f:
            self.assertEqual(f.read(), b"jpeg")
        self.assertEqual(self.ing.state["videos"][TAKE]["song"][-1]["thumbnail"],
                         "edits/song/song-video1-thumbnail.jpg")
        with open(os.path.join(self.spool, job["upload"] + ".jpg"), "rb") as f:
            self.assertEqual(f.read(), b"jpeg")
        self.assertEqual(youtube_upload.read_record(self.spool, job["upload"])["thumbnail"], "waiting")
        self.assertEqual(os.listdir(os.path.join(self.ing.work, "renders", TAKE)), [])     # nothing left behind

    def test_a_thumbnail_that_fails_never_costs_the_video(self):
        def make(*args):
            raise RuntimeError("no frame at 0.50 s")
        self.with_thumbnail(make)
        self.queue_edit(True)
        self.ing.tick()
        job = self.ing.state["renders"][TAKE + "/song:edit"]
        self.assertEqual(job["status"], "done", job.get("error"))
        self.assertIn("no frame", job["thumbnail_error"])
        self.assertIsNone(self.ing.state["videos"][TAKE]["song"][-1]["thumbnail"])
        self.assertIsNone(youtube_upload.read_record(self.spool, job["upload"])["thumbnail"])

    def test_a_file_on_the_drive_is_never_replaced(self):
        # Like the real drive: its files are out of reach once it's unmounted.
        real_getsize = os.path.getsize

        def getsize(p):
            if p.startswith(self.drive.mp) and not self.drive.is_mounted:
                raise FileNotFoundError(p)
            return real_getsize(p)
        os.path.getsize = getsize
        self.addCleanup(setattr, os.path, "getsize", real_getsize)
        for number in (1, 2):
            self.queue_edit(False)
            self.ing.tick()
            job = self.ing.state["renders"][TAKE + "/song:edit"]
            self.assertEqual((job["status"], job["file"]), ("done", "edits/song/song-video%d.mp4" % number),
                             job.get("error"))
            self.assertFalse(self.drive.is_mounted)

    def test_waits_for_the_take_and_needs_a_known_position(self):
        self.ing.state["takes"][TAKE] = {}
        self.queue_edit(False)
        self.ing.tick()                      # copies the take's audio; the render waits
        self.ing.tick()
        self.assertEqual(self.ing.state["renders"][TAKE + "/song:edit"]["status"], "queued")
        self.assertNotEqual(self.ing.state["status"], "ingesting")   # waiting isn't working
        self.ing.state["takes"][TAKE] = {"complete": True}
        os.remove(os.path.join(self.ing.cfg["audio_dir"], TAKE, "song", "v1", "sync.json"))
        self.ing.tick()
        job = self.ing.state["renders"][TAKE + "/song:edit"]
        self.assertEqual(job["status"], "error")
        self.assertIn("not synced", job["error"])

    def test_without_youtube_nothing_is_queued(self):
        self.queue_edit(False)
        self.ing.tick()
        job = self.ing.state["renders"][TAKE + "/song:edit"]
        self.assertEqual((job["status"], job["upload"]), ("done", None))
        self.assertFalse(os.path.exists(self.spool))


class EjectTest(Base):
    def test_ejected_flag_cleared_when_drive_returns(self):
        self.command("eject")
        self.drive.is_present = False
        self.ing.tick()
        self.assertEqual(self.ing.state["drive"], "ejected")
        self.assertEqual(self.drive.ejected, 1)
        self.drive.is_present = True
        self.ing.tick()
        self.assertIsNone(self.ing.state["drive"])

    def test_free_space_kept_while_drive_unmounted(self):
        """Like the real drive: free space is only readable while mounted."""
        self.drive.free_gb = lambda: 42.0 if self.drive.is_mounted else None
        self.drive.is_mounted = True
        self.assertEqual(self.ing.drive_free(), 42.0)
        self.drive.is_mounted = False
        self.ing.tick()                                  # idle tick: drive unmounted
        self.assertEqual(self.ing.state["drive_free_gb"], 42.0)
        self.drive.is_present = False                    # unplugged: forget it
        self.ing.tick()
        self.assertIsNone(self.ing.state["drive_free_gb"])


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, message, priority=3, tags=None, click=None):
        self.sent.append({"title": title, "message": message, "priority": priority})


class NotificationTest(Base):
    """Phone notifications (notices.py): one summary when a round has done all it can."""
    def make(self):
        super().make()
        self.notifier = self.ing.notifier = FakeNotifier()

    def titles(self):
        return [n["title"] for n in self.notifier.sent]

    def test_one_summary_when_the_takes_are_in(self):
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        self.command("start")
        self.ing.tick()
        self.assertEqual(self.titles(), ["Session ready: 1 take"])
        self.assertIn(TAKE + ": 2 Pis", self.notifier.sent[0]["message"])
        self.ing.tick()                                  # nothing new: no second message
        self.assertEqual(len(self.notifier.sent), 1)

    def test_a_failing_camera_is_said_once(self):
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        orig = self.ing.conform

        def conform(take_id, cam, man):
            if cam == "cam2":
                raise RuntimeError("ffmpeg failed (1): ")
            orig(take_id, cam, man)
        self.ing.conform = conform
        self.command("start")
        self.ing.tick()
        self.assertEqual(self.titles(), ["Ingest needs attention"])
        self.assertIn("cam2: ffmpeg failed", self.notifier.sent[0]["message"])
        self.assertEqual(self.notifier.sent[0]["priority"], 4)
        self.command("start")
        self.ing.tick()                                  # the same failure again: already said
        self.assertEqual(len(self.notifier.sent), 1)

    def test_a_phone_still_holding_part_of_a_take(self):
        folder = os.path.join(self.tmp, "phones", TAKE, "phone-k7q2")
        os.makedirs(folder)
        with open(os.path.join(folder, "manifest.json"), "w") as f:
            json.dump({"source": "phone", "complete": False, "label": "Pixel 7"}, f)
        self.command("start")
        self.ing.tick()
        self.assertEqual(self.titles(), ["Ingest needs attention"])
        self.assertIn("Pixel 7, " + TAKE, self.notifier.sent[0]["message"])

    def test_problems_from_before_notifications_are_not_news(self):
        folder = os.path.join(self.tmp, "phones", TAKE, "phone-k7q2")
        os.makedirs(folder)
        with open(os.path.join(folder, "manifest.json"), "w") as f:
            json.dump({"source": "phone", "complete": False}, f)
        self.ing.state.pop("notify")
        self.ing.save()
        self.make()                                      # the first start with notifications
        self.command("start")
        self.ing.tick()
        self.assertEqual(self.notifier.sent, [])

    def test_the_drive_filling_up_is_said_once(self):
        self.ing.cfg["notify_drive_free_gb"] = 150       # the fake drive has 100 GB free
        self.ing.tick()
        self.ing.tick()
        self.assertEqual(self.titles(), ["STUDIO drive nearly full"])
        self.assertIn("100 GB free", self.notifier.sent[0]["message"])


class NoticesTest(unittest.TestCase):
    def test_a_finished_video_going_to_youtube(self):
        job = {"take": TAKE, "song": "track-1", "song_name": "Blue in Green", "kind": "edit", "video_number": 3,
               "length_s": 662, "bytes": 9_100_000_000, "upload": "key"}
        title, message, priority, _ = notices.render_finished(job, {"takes": {TAKE: "Sunday jam"}}, "Brockley Live")
        self.assertEqual(title, "Video ready: Blue in Green")
        self.assertEqual(message,
                         "Sunday jam (%s)\nvideo 3 · 11:02 · 9.1 GB\nUploading to YouTube (Brockley Live) next." % TAKE)

    def test_a_failed_render(self):
        job = {"take": TAKE, "song": "track-1", "kind": "story", "error": "render check failed: 3 frames short"}
        title, message, priority, _ = notices.render_failed(job, {})
        self.assertEqual((title, priority), ("Story failed: track-1", 4))
        self.assertIn("3 frames short", message)


class RunnerTest(unittest.TestCase):
    def test_sigstop_reports_pause_and_resume(self):
        busy, events = [True], []

        def is_busy():
            if len(events) >= 1:
                busy[0] = False          # busy at first, idle after the pause was reported
            return busy[0]
        r = ingest.Runner(is_busy, poll=0.1, on_pause=events.append)
        r.run([sys.executable, "-c", "import time; time.sleep(0.6)"], pause="stop", nice=0)
        self.assertEqual(events, [True, False])


class PlaybackTest(Base):
    """Read-only mount while the hub UI plays a file back."""

    def lease(self, age_s=0):
        with open(self.ing.lease, "w"):
            pass
        os.utime(self.ing.lease, (self.now[0] - age_s, self.now[0] - age_s))

    def test_fresh_lease_mounts_read_only_stale_unmounts(self):
        self.lease()
        self.ing.settle_drive()
        self.assertEqual(self.drive.mode(), "ro")
        self.lease(age_s=self.ing.cfg["playback_idle_s"] + 1)
        self.ing.settle_drive()
        self.assertIsNone(self.drive.mode())

    def test_no_lease_means_never_mounted_when_idle(self):
        self.ing.tick()
        self.assertFalse(self.drive.mounted())

    def test_write_while_viewing_goes_rw_then_back_to_ro(self):
        self.rig.add_take("cam1")
        self.lease()
        self.command("start")
        self.ing.tick()
        self.assertIn("marked", self.ing.state["takes"][TAKE]["cam1"]["done"])
        self.assertIn("rw", self.drive.mounts)
        self.assertEqual(self.drive.mode(), "ro")          # still viewing afterwards

    def test_write_without_viewer_unmounts_afterwards(self):
        self.rig.add_take("cam1")
        self.command("start")
        self.ing.tick()
        self.assertIn("rw", self.drive.mounts)
        self.assertFalse(self.drive.mounted())

    def test_keeper_leaves_drive_alone_during_a_write(self):
        self.lease(age_s=10_000)                            # stale: keeper would unmount
        with self.ing.writing():
            self.ing.settle_drive()
            self.assertEqual(self.drive.mode(), "rw")
        self.assertFalse(self.drive.mounted())

    def test_eject_drops_lease_and_stays_unmounted(self):
        self.lease()
        self.ing.settle_drive()
        self.command("eject")
        self.ing.tick()
        self.assertFalse(os.path.exists(self.ing.lease))
        self.assertFalse(self.drive.mounted())


class ReplugTest(Base):
    def test_drive_damaged_mid_round_is_not_written(self):
        """Pulled mid-write and plugged back in damaged while the next camera converts."""
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        self.command("start")
        orig = self.ing.conform

        def conform(take_id, cam, man):
            orig(take_id, cam, man)
            if cam == "cam2":
                self.drive.clean = False      # replugged, fsck now fails
        self.ing.conform = conform
        self.ing.tick()
        cams = self.ing.state["takes"][TAKE]
        self.assertIn("written", cams["cam1"]["done"])
        self.assertNotIn("written", cams["cam2"]["done"])
        self.assertIn("needs repair", cams["cam2"]["error"])
        self.assertFalse(os.path.exists(os.path.join(self.folder(), "cam2.mov")))
        self.assertNotIn("complete", self.ing.state["takes"][TAKE])
        self.assertIn("marked", cams["cam1"]["done"])       # cam1 is safe: not held back


class RestartTest(Base):
    def test_restart_clears_step_markers_and_retry_clears_error(self):
        cs = self.ing.cam_state(TAKE, "cam1")
        cs.update(done=["pulled", "checked"], error="ffmpeg failed (255): ")
        self.ing.begin(TAKE, "cam2", "checked")      # left behind by a restart
        self.ing.save()
        self.make()                                   # new process, same state dir
        self.assertIsNone(self.ing.cam_state(TAKE, "cam2")["step"])
        self.assertIsNone(self.ing.state["current"])
        self.ing.begin(TAKE, "cam1", "conformed")
        self.assertIsNone(self.ing.cam_state(TAKE, "cam1")["error"])


class DriveTest(unittest.TestCase):
    def test_free_gb_none_when_not_mounted(self):
        # The bare mount point lives on the hub's SD card; its free space must
        # not be shown as the drive's (seen on the rig 2026-11-15: 24.9 GB).
        with tempfile.TemporaryDirectory() as mp:
            d = ingest.Drive({"drive_label": "STUDIO", "mount_point": mp})
            self.assertFalse(d.mounted())
            self.assertIsNone(d.free_gb())

    def test_fsck_reruns_after_replug(self):
        with tempfile.TemporaryDirectory() as tmp:
            dev = os.path.join(tmp, "sda1")
            open(dev, "w").close()
            calls = []
            d = ingest.Drive({"drive_label": "STUDIO", "mount_point": tmp},
                             sh=lambda cmd: calls.append(cmd) or type("R", (), {"returncode": 0})())
            d.dev_path = dev
            self.assertTrue(d.check())
            self.assertTrue(d.check())
            self.assertEqual(len(calls), 1)                 # same plug-in: cached
            os.remove(dev)                                  # unplug, replug: new device node
            time.sleep(0.01)
            open(dev, "w").close()
            self.assertTrue(d.check())
            self.assertEqual(len(calls), 2)


def add_phone(root, part="pauls-pixel", take=TAKE, frames=300, complete=True, wc0=WC0 + 5_000_000, gaps=()):
    """A phone recording as hubd stages it (docs/design.md, "Phones as cameras")."""
    d = os.path.join(root, take, part)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "video.h264"), "wb") as f:
        f.write(part.encode() * 1000)
    pts, t = [], 0.0
    for i in range(frames):
        pts.append(t)
        t += 33.34 * (3 if i in gaps else 1)
    with open(os.path.join(d, "video.pts"), "w") as f:
        f.write("# timecode format v2\n" + "".join("%.3f\n" % p for p in pts))
    man = {"camera": part, "label": "Paul's Pixel", "take_id": take, "source": "phone", "complete": complete,
           "frames": frames if complete else None, "first_frame_wallclock_ns": wc0, "fps_measured": 29.99,
           "duration_s": pts[-1] / 1000, "dropped_frames": 2 * len(gaps), "files": {"video.h264": 1, "video.pts": 1}}
    with open(os.path.join(d, "manifest.json"), "w") as f:
        json.dump(man, f)
    return d


class PhoneIngestTest(Base):
    def test_phone_take_alongside_cameras(self):
        self.rig.add_take("cam1")
        src = add_phone(self.ing.cfg["phones_dir"], gaps=(50,))
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(sorted(os.listdir(self.folder())), ["cam1.mov", "pauls-pixel.mov", "take.json"])
        doc = self.load_take()
        self.assertEqual(doc["cameras"]["pauls-pixel"]["timecode"], doc["cameras"]["cam1"]["timecode"])
        self.assertEqual(doc["manifests"]["pauls-pixel"]["label"], "Paul's Pixel")
        self.assertEqual(doc["cameras"]["pauls-pixel"]["dropped"], 2)
        self.assertEqual(len(doc["cameras"]["pauls-pixel"]["rough"]), 0)              # one 2-frame gap: not rough
        self.assertEqual(self.runner.calls.count("rsync"), 1)                         # cam1 only; the phone is linked
        self.assertEqual(set(self.rig.verified), {("cam1", TAKE)})                    # no HTTP for the phone
        self.assertFalse(os.path.exists(src))                                          # staging copy freed
        self.assertFalse(any("setpts" in c for c in self.runner.cmds if isinstance(c, str)))   # see conform()
        self.assertFalse(os.path.exists(os.path.dirname(src)))
        self.assertEqual(self.ing.tick(), "nothing to ingest")

    def test_ingest_joins_a_phones_pieces(self):
        """The join is ingest's first step for a phone (phone_join.py).

        A phone staged in pieces right after STOP is joined, lined up with the Pis and written in
        the same run.
        """
        from test_phone_join import stage_pieces
        self.rig.add_take("cam1")
        src = os.path.join(self.ing.cfg["phones_dir"], TAKE, "pauls-pixel")
        stage_pieces(src, n=10, per=30, t0=WC0 - 6 * 10**9 + 44_000_000, label="Paul's Pixel", take_id=TAKE)
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertEqual(sorted(os.listdir(self.folder())), ["cam1.mov", "pauls-pixel.mov", "take.json"])
        doc = self.load_take()
        man = doc["manifests"]["pauls-pixel"]
        self.assertEqual((man["joined"], man["frames"]), (True, 300))
        # first frame at WC0 + 44 ms + 4 ms delivery - 40 ms capture delay: 8 ms after cam1's
        self.assertAlmostEqual(man["first_frame_wallclock_ns"] - WC0, 8_000_000, delta=1000)
        self.assertEqual(doc["cameras"]["pauls-pixel"]["timecode"], doc["cameras"]["cam1"]["timecode"])
        self.assertEqual(doc["cameras"]["pauls-pixel"]["frames_cam"], 300)
        self.assertFalse(os.path.exists(src))                                          # staging copy freed

    def test_incomplete_phone_waits(self):
        add_phone(self.ing.cfg["phones_dir"], complete=False)
        self.command("start")
        self.assertEqual(self.ing.tick(), "nothing to ingest")
        add_phone(self.ing.cfg["phones_dir"])                                          # the phone sent the rest
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertIn("pauls-pixel.mov", os.listdir(self.folder()))

    def test_phone_frame_count_mismatch_is_an_error(self):
        d = add_phone(self.ing.cfg["phones_dir"])
        with open(os.path.join(d, "manifest.json")) as f:
            m = json.load(f)
        m["frames"] = 999
        with open(os.path.join(d, "manifest.json"), "w") as f:
            json.dump(m, f)
        self.command("start")
        self.ing.tick()
        cs = self.ing.state["takes"][TAKE]["pauls-pixel"]
        self.assertIn("999", cs["error"])
        self.assertTrue(os.path.exists(d))                                             # kept for another try

    def test_rejoined_parts_are_separate_clips(self):
        add_phone(self.ing.cfg["phones_dir"])
        add_phone(self.ing.cfg["phones_dir"], part="pauls-pixel-part2", wc0=WC0 + 60 * 10**9)
        self.command("start")
        self.ing.tick()
        self.assertEqual(sorted(os.listdir(self.folder())), ["pauls-pixel-part2.mov", "pauls-pixel.mov", "take.json"])


if __name__ == "__main__":
    unittest.main()


class RealTimingTest(Base):
    """video_timing "real" (docs/design.md, "Ingest"): -c copy, frames at their real times."""

    def setUp(self):
        super().setUp()
        self.ing.cfg["video_timing"] = "real"

    def test_rewrap_keeps_every_frame(self):
        self.rig.add_take("cam1", gaps=(10, 200))
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        cs = self.load_take()["cameras"]["cam1"]
        self.assertEqual(cs["timing"], "real")
        self.assertEqual((cs["frames_out"], cs["frames_in"], cs["repeated"]), (300, 300, 0))
        self.assertEqual(cs["timecode"], ingest.grid_origin(WC0)[0])
        self.assertIn("copy", self.runner.cmds)
        self.assertNotIn("libx264", self.runner.cmds)
        self.assertIn("-movie_timescale", self.runner.cmds)     # else the edit list rounds to ms
        i = self.runner.cmds.index("-itsoffset")
        self.assertAlmostEqual(float(self.runner.cmds[i + 1]), ingest.grid_origin(WC0)[2] / 1e9, places=6)
        self.assertIn(("cam1", TAKE), self.rig.verified)

    def test_frame_times_off_fails_verify(self):
        self.rig.add_take("cam1")
        self.runner.time_shift_ms = 1.5
        self.command("start")
        self.ing.tick()
        cs = self.ing.cam_state(TAKE, "cam1")
        self.assertIn("frame times off", cs["error"])
        self.assertNotIn("verified", cs["done"])
        self.assertEqual(self.rig.verified, {})

    def test_missing_frames_fail_verify(self):
        self.rig.add_take("cam1")
        self.runner.frames_override = 299
        self.command("start")
        self.ing.tick()
        self.assertIn("frames 299, expected 300", self.ing.cam_state(TAKE, "cam1")["error"])

    def test_camera_conformed_before_the_switch_verifies_as_conformed(self):
        self.rig.add_take("cam1")
        self.ing.cfg["video_timing"] = "conform"
        self.runner.pause_on = "ffprobe"            # stop after the conform, before verify
        self.command("start")
        self.ing.tick()
        self.assertEqual(self.ing.cam_state(TAKE, "cam1")["timing"], "conform")
        self.ing.cfg["video_timing"] = "real"
        self.runner.pause_on = None
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        cs = self.load_take()["cameras"]["cam1"]
        self.assertEqual(cs["timing"], "conform")
        self.assertNotIn("max_time_err_ms", cs)

    def test_phone_rewrapped(self):
        add_phone(self.ing.cfg["phones_dir"], gaps=(50,))
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        cs = self.load_take()["cameras"]["pauls-pixel"]
        self.assertEqual((cs["timing"], cs["repeated"]), ("real", 0))


class FakeSyncProc:
    """Stands in for `nice python3 audiosync.py ...`."""
    def __init__(self, out, polls=1):
        self.out, self.left, self.killed = out, polls, False

    def poll(self):
        if self.killed:
            return -9
        self.left -= 1
        return None if self.left >= 0 else 0

    def kill(self):
        self.killed = True

    def wait(self):
        return -9

    def communicate(self, timeout=None):
        if self.poll() is None:
            raise subprocess.TimeoutExpired("helper", timeout)
        return self.out, ""


class SyncJobTest(Base):
    def queue(self, v=1):
        with open(os.path.join(self.ing.cmd_dir, "%f-sync.json" % time.time()), "w") as f:
            json.dump({"cmd": "sync", "take": TAKE, "song": "track-1", "version": v}, f)
        for doc in self.ing.take_commands(syncs=True):
            self.ing.queue_sync(doc)

    def test_synced(self):
        self.queue()
        cmds = []

        def popen(cmd, **kw):
            cmds.append(cmd)
            return FakeSyncProc(json.dumps({"bounce_start_ns": 1, "anchor": "hub mic: music", "confidence": "high"}))
        self.ing.run_syncs(popen=popen, poll=0)
        job = self.ing.state["syncs"]["%s/track-1/v1" % TAKE]
        self.assertEqual((job["status"], job["anchor"], job["confidence"]), ("synced", "hub mic: music", "high"))
        self.assertEqual(cmds[0][:3], ["nice", "-n", "19"])
        self.assertTrue(cmds[0][4].endswith("audiosync.py"))

    def test_a_helper_with_more_to_say_than_a_pipe_holds(self):
        self.queue()
        says = "import sys; sys.stderr.write('x' * 300000); print('y' * 300000); print('{\"anchor\": \"a\"}')"

        def popen(cmd, **kw):
            process = subprocess.Popen([sys.executable, "-c", says], **kw)
            self.addCleanup(process.kill)
            return process
        waiting = threading.Thread(target=self.ing.run_syncs, kwargs={"popen": popen, "poll": 0.05}, daemon=True)
        waiting.start()
        waiting.join(10)
        self.assertEqual(self.ing.state["syncs"]["%s/track-1/v1" % TAKE]["status"], "synced")

    def test_needs_sync(self):
        self.queue()
        self.ing.run_syncs(popen=lambda cmd,
                           **kw: FakeSyncProc(json.dumps({"failed": True, "reason": "no hub mic recording"})), poll=0)
        job = self.ing.state["syncs"]["%s/track-1/v1" % TAKE]
        self.assertEqual((job["status"], job["reason"]), ("needs sync", "no hub mic recording"))

    def test_rec_stops_the_sync_and_requeues_it(self):
        self.queue()
        procs = []

        def popen(cmd, **kw):
            procs.append(FakeSyncProc("{}", polls=5))
            return procs[-1]
        orig = self.ing.rig_busy
        calls = [0]

        def busy():
            calls[0] += 1
            return calls[0] > 1                    # idle at the start, then REC
        self.ing.rig_busy = busy
        self.ing.run_syncs(popen=popen, poll=0)
        self.assertTrue(procs[0].killed)
        self.assertEqual(self.ing.state["syncs"]["%s/track-1/v1" % TAKE]["status"], "queued")
        self.ing.rig_busy = orig
        self.ing.run_syncs(popen=lambda cmd, **kw: FakeSyncProc(json.dumps({"anchor": "a", "confidence": "high"})),
                           poll=0)
        self.assertEqual(self.ing.state["syncs"]["%s/track-1/v1" % TAKE]["status"], "synced")

    def test_same_sync_not_queued_twice(self):
        self.queue()
        self.queue()
        self.assertEqual(len(self.ing.state["syncs"]), 1)


class ThumbnailStepTest(Base):
    def test_ingested_takes_get_thumbnails_and_failures_are_not_retried(self):
        self.ing.cfg["thumbs_dir"] = os.path.join(self.tmp, "thumbs")
        self.rig.add_take("cam1")
        self.rig.add_take("cam2")
        made = []

        def fake_make(mov, out_dir):
            made.append(os.path.basename(mov))
            if "cam2" in mov:
                raise RuntimeError("no keyframes")
            os.makedirs(out_dir)
            with open(os.path.join(out_dir, "index.json"), "w") as f:
                f.write("{}")
        orig = ingest.thumbnails.make_thumbnails
        ingest.thumbnails.make_thumbnails = fake_make
        try:
            self.command("start")
            self.assertEqual(self.ing.tick(), "ingested")
            self.assertEqual(sorted(made), ["cam1.mov", "cam2.mov"])
            self.assertEqual(self.ing.thumbnails_pending(), [])          # cam2 failed: not retried
            self.assertIn("%s/cam2" % TAKE, self.ing.state["thumbs_failed"])
        finally:
            ingest.thumbnails.make_thumbnails = orig


class ProxyStepTest(Base):
    def test_a_waiting_request_stops_the_round_between_cameras(self):
        self.ing.cfg["proxies_dir"] = os.path.join(self.tmp, "proxies")
        made = []

        def fake_make(source, destination, **kw):
            made.append(os.path.basename(destination))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            open(destination, "w").close()
            if len(made) == 1:
                self.command("render")                       # asked for while the first copy is made
        orig = ingest.proxies.make_proxy
        ingest.proxies.make_proxy = fake_make
        try:
            self.ing.make_proxies([(TAKE, "cam1"), (TAKE, "cam2"), (TAKE, "cam3")])
        finally:
            ingest.proxies.make_proxy = orig
        self.assertEqual(made, ["cam1.mp4"])                 # cam2 and cam3 next round, after the request
        self.assertTrue(self.ing.commands_waiting())

    def test_proxies_dont_wait_for_a_bounce(self):
        self.ing.cfg["audio_dir"] = os.path.join(self.tmp, "no-audio")
        self.ing.cfg["proxies_dir"] = os.path.join(self.tmp, "proxies")
        self.ing.state["takes"] = {TAKE: {"complete": True, "cam1": {"frames_cam": 10}}}
        self.assertEqual(self.ing.proxies_pending(), [(TAKE, "cam1")])

    def test_newest_take_first_and_none_for_takes_still_ingesting(self):
        self.ing.cfg["proxies_dir"] = os.path.join(self.tmp, "proxies")
        self.ing.state["takes"] = {"20261101-120000": {"complete": True, "cam1": {"frames_cam": 10}},
                                   "20261102-120000": {"complete": True, "cam1": {"frames_cam": 10}},
                                   "20261103-120000": {"cam1": {"frames_cam": 10}}}
        self.assertEqual(self.ing.proxies_pending(), [("20261102-120000", "cam1"), ("20261101-120000", "cam1")])

    def test_ingested_takes_get_proxies(self):
        self.ing.cfg["thumbs_dir"] = os.path.join(self.tmp, "thumbs")
        self.ing.cfg["proxies_dir"] = os.path.join(self.tmp, "proxies")
        self.ing.cfg["audio_dir"] = os.path.join(self.tmp, "audio")
        os.makedirs(os.path.join(self.tmp, "audio", TAKE, "song", "v1"))
        open(os.path.join(self.tmp, "audio", TAKE, "song", "v1", "sync.json"), "w").close()   # editable
        self.rig.add_take("cam1")
        made, seen = [], []

        def fake_make(source, destination, **kw):
            made.append(os.path.basename(destination))
            seen.append(dict(self.ing.state["activity"]))            # what the hub page shows meanwhile
            kw["progress"](0.5)
            seen.append(dict(self.ing.state["activity"]))
            kw["checking"]()
            seen.append(dict(self.ing.state["activity"]))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            open(destination, "w").close()
        orig_proxy, orig_thumbs = ingest.proxies.make_proxy, ingest.thumbnails.make_thumbnails
        ingest.proxies.make_proxy = fake_make
        ingest.thumbnails.make_thumbnails = lambda mov, out: (os.makedirs(out),
                                                              open(os.path.join(out, "index.json"), "w").close())
        try:
            self.command("start")
            self.assertEqual(self.ing.tick(), "ingested")
            self.assertEqual(made, ["cam1.mp4"])
            self.assertEqual(self.ing.proxies_pending(), [])
            self.assertEqual({k: seen[0][k] for k in ("kind", "take", "camera", "index", "count", "phase", "progress")},
                             {"kind": "proxy", "take": TAKE, "camera": "cam1", "index": 1, "count": 1,
                              "phase": "encoding", "progress": None})
            self.assertEqual(seen[1]["progress"], 0.5)
            self.assertEqual((seen[2]["phase"], seen[2]["progress"]), ("checking", None))
            self.assertIsNone(self.ing.state["activity"])                   # cleared when the round is done
        finally:
            ingest.proxies.make_proxy, ingest.thumbnails.make_thumbnails = orig_proxy, orig_thumbs
        prep = self.ing.state["takes"][TAKE]["cam1"]["prep"]                 # brought up to date as it goes
        self.assertEqual((prep["thumbnails"], prep["proxy"]), ({"state": "done"}, {"state": "done"}))


class PrepStateTest(Base):
    """Each ingested camera's thumbnails, preview copy and movement, for the archive's step chips."""

    def setUp(self):
        super().setUp()
        for name in ("thumbs", "proxies", "audio"):
            self.ing.cfg[name + "_dir"] = os.path.join(self.tmp, name)
        self.ing.state["takes"] = {TAKE: {"complete": True, "cam1": {"frames_cam": 10}, "cam2": {"frames_cam": 10}},
                                   "20261101-120000": {"cam1": {"frames_cam": 10}}}           # still ingesting

    def prep(self, camera, take=TAKE):
        self.ing.update_prep()
        return {step: value["state"] for step, value in self.ing.state["takes"][take][camera]["prep"].items()}

    def test_preview_copies_are_made_without_a_bounce(self):
        self.assertEqual(self.prep("cam1"), {"thumbnails": "waiting", "proxy": "waiting", "motion": "waiting"})
        self.assertNotIn("prep", self.ing.state["takes"]["20261101-120000"]["cam1"])

    def test_done_and_failed(self):
        os.makedirs(os.path.join(self.tmp, "audio", TAKE, "song", "v1"))
        open(os.path.join(self.tmp, "audio", TAKE, "song", "v1", "sync.json"), "w").close()
        os.makedirs(os.path.join(self.tmp, "thumbs", TAKE, "cam1"))
        open(os.path.join(self.tmp, "thumbs", TAKE, "cam1", "index.json"), "w").close()
        os.makedirs(os.path.join(self.tmp, "proxies", TAKE))
        open(os.path.join(self.tmp, "proxies", TAKE, "cam1.mp4"), "w").close()
        self.ing.state["proxies_failed"] = {"%s/cam2" % TAKE: ingest.failure("proxy has 9 frames, the original 10")}
        self.assertEqual(self.prep("cam1"), {"thumbnails": "done", "proxy": "done", "motion": "waiting"})
        self.assertEqual(self.prep("cam2")["proxy"], "failed")
        self.assertIn("9 frames", self.ing.state["takes"][TAKE]["cam2"]["prep"]["proxy"]["error"])

    def test_an_adopted_take_waits_for_the_editor(self):
        self.ing.state["takes"][TAKE]["adopted"] = True
        self.assertEqual(self.prep("cam1"), {"thumbnails": "later", "proxy": "later", "motion": "later"})
        self.ing.state["takes"][TAKE]["caches_wanted"] = True
        self.assertEqual(self.prep("cam1")["thumbnails"], "waiting")


class AnalysisStepTest(Base):
    """beats.json per bounce version and motion.json per proxied camera, for the automatic cut."""

    def add_version(self, song="song", version="v1", filename="bounce.wav", file_too=True):
        version_dir = os.path.join(self.tmp, "audio", TAKE, song, version)
        os.makedirs(version_dir)
        with open(os.path.join(version_dir, "version.json"), "w") as f:
            json.dump({"filename": filename}, f)
        if file_too:
            open(os.path.join(version_dir, filename), "w").close()
        return version_dir

    def test_every_staged_version_is_analysed_once(self):
        self.ing.cfg["audio_dir"] = os.path.join(self.tmp, "audio")
        done = self.add_version(version="v1")
        open(os.path.join(done, "beats.json"), "w").close()
        waiting = self.add_version(version="v2")
        self.add_version(version="v3", file_too=False)          # still uploading
        os.makedirs(os.path.join(self.tmp, "audio", TAKE, "scratch"))
        pending = self.ing.beats_pending()
        self.assertEqual([key for key, _, _ in pending], ["%s/song/v2" % TAKE])
        self.assertEqual(pending[0][2], os.path.join(waiting, "beats.json"))

    def test_analysis_runs_niced_and_a_failure_is_not_retried(self):
        self.ing.cfg["audio_dir"] = os.path.join(self.tmp, "audio")
        self.add_version()
        commands = []

        def popen(command, **kw):
            commands.append(command)
            process = FakeSyncProc("")
            process.returncode = 1
            process.communicate = lambda timeout=None: ("", "too short to find a tempo")
            return process
        self.ing.run_beat_analyses(self.ing.beats_pending(), popen=popen, poll=0)
        self.assertEqual(commands[0][:3], ["nice", "-n", "19"])
        self.assertTrue(commands[0][4].endswith("beats.py"))
        self.assertIn("too short", self.ing.state["beats_failed"]["%s/song/v1" % TAKE]["error"])
        self.assertEqual(self.ing.beats_pending(), [])

    def test_rec_stops_the_analysis(self):
        self.ing.cfg["audio_dir"] = os.path.join(self.tmp, "audio")
        self.add_version()
        processes = []

        def popen(command, **kw):
            processes.append(FakeSyncProc("", polls=5))
            return processes[-1]
        calls = [0]

        def busy():
            calls[0] += 1
            return calls[0] > 1
        self.ing.rig_busy = busy
        self.ing.run_beat_analyses(self.ing.beats_pending(), popen=popen, poll=0)
        self.assertTrue(processes[0].killed)
        self.assertNotIn("beats_failed", self.ing.state)          # not a failure: tried again later

    def test_proxied_cameras_get_motion_readings(self):
        proxies_dir = os.path.join(self.tmp, "proxies")
        self.ing.cfg["proxies_dir"] = proxies_dir
        os.makedirs(os.path.join(proxies_dir, TAKE))
        for camera in ("cam1", "cam2"):
            open(os.path.join(proxies_dir, TAKE, camera + ".mp4"), "w").close()
        self.assertEqual(self.ing.motion_pending(), [(TAKE, "cam1"), (TAKE, "cam2")])
        original = ingest.motion.measure

        def fake_measure(path):
            if "cam2" in path:
                raise ValueError("too few keyframes")
            return {"version": 1, "times_s": [0.5], "motion": [1.0], "noise_floor": 0.0}
        ingest.motion.measure = fake_measure
        try:
            self.ing.measure_motion(self.ing.motion_pending())
        finally:
            ingest.motion.measure = original
        self.assertTrue(os.path.exists(os.path.join(proxies_dir, TAKE, "cam1.motion.json")))
        self.assertIn("%s/cam2" % TAKE, self.ing.state["motion_failed"])
        self.assertEqual(self.ing.motion_pending(), [])


class RemovedTakesTest(Base):
    def ingest_one(self):
        self.ing.cfg.update(thumbs_dir=os.path.join(self.tmp, "thumbs"), proxies_dir=os.path.join(self.tmp, "proxies"),
                            hubd_state_dir=os.path.join(self.tmp, "hubd"), audio_dir=os.path.join(self.tmp, "audio"))
        self.rig.add_take("cam1")
        self.command("start")
        self.assertEqual(self.ing.tick(), "ingested")
        self.assertTrue(self.ing.state["takes"][TAKE]["complete"])
        for folder in ("thumbs", "proxies", "hubd/edits", "audio"):
            os.makedirs(os.path.join(self.tmp, folder, TAKE), exist_ok=True)

    def look(self):
        self.drive.is_mounted = True
        self.now[0] += 10_000
        return self.ing.forget_removed_takes()

    def test_a_take_deleted_from_its_drive_is_forgotten_everywhere(self):
        self.ingest_one()
        self.assertEqual(self.look(), [])                        # still there: notes the drive
        self.assertEqual(self.ing.state["takes"][TAKE]["drive_id"], "6AF9-DC1A")
        shutil.rmtree(self.folder())                             # the user deletes it on the Mac
        self.assertEqual(self.look(), [TAKE])
        self.assertNotIn(TAKE, self.ing.state["takes"])
        self.assertEqual(self.ing.state["removed_takes"][TAKE]["why"], "deleted from the drive")
        for folder in ("thumbs", "proxies", "hubd/edits", "audio"):
            self.assertFalse(os.path.exists(os.path.join(self.tmp, folder, TAKE)))
        self.assertEqual(self.ing.pending(), {})                 # the camera copy is verified: never pulled again

    def ask_delete(self, take=TAKE):
        with open(os.path.join(self.ing.cmd_dir, "%f-delete_take.json" % time.time()), "w") as f:
            json.dump({"cmd": "delete_take", "take": take}, f)

    def test_delete_take_from_the_hub_page_removes_the_folder_and_the_hubs_copies(self):
        self.ingest_one()
        self.look()                                              # notes the drive the take is on
        hidden = [os.path.join(self.ing.work, "renders", TAKE), os.path.join(self.tmp, "hubd", "ai_cut", "runs", TAKE),
                  os.path.join(self.tmp, "hubd", "ai_cut", "audio", TAKE)]
        for folder in hidden:
            os.makedirs(os.path.join(folder, "track-1"))
        spool = self.ing.cfg["youtube_spool_dir"] = os.path.join(self.tmp, "uploads")
        os.makedirs(spool)
        for key, status in (("%s_track-1_video1" % TAKE, "done"), ("20261231-000000_track-1_video1", "done")):
            youtube_upload.write_record(spool, {"key": key, "status": status})
        self.ask_delete()
        self.rig.busy = True                                     # waits for a quiet rig
        self.ing.tick()
        self.assertTrue(self.ing.state["takes"][TAKE]["deleting"])
        self.assertTrue(os.path.isdir(self.folder()))
        self.rig.busy = False
        self.ing.tick()
        self.assertFalse(os.path.exists(self.folder()))
        self.assertEqual(os.listdir(os.path.dirname(self.folder())), [])     # no .deleting- leftover
        self.assertNotIn(TAKE, self.ing.state["takes"])
        self.assertEqual(self.ing.state["removed_takes"][TAKE]["why"], "deleted on the hub page")
        for folder in ("thumbs", "proxies", "hubd/edits", "audio"):
            self.assertFalse(os.path.exists(os.path.join(self.tmp, folder, TAKE)))
        self.assertEqual([folder for folder in hidden if os.path.exists(folder)], [])
        self.assertEqual(os.listdir(spool), ["20261231-000000_track-1_video1.json"])   # other takes' stay
        self.assertEqual(self.ing.pending(), {})                 # the camera copy is verified: never pulled again

    def test_a_deleted_song_goes_from_the_drive_and_the_hub_and_its_neighbour_stays(self):
        """hubd puts it under "deleted" in songs.json (user, 2026-12-31)."""
        self.ingest_one()
        self.look()
        hub, drive = os.path.join(self.tmp, "hubd"), self.folder()
        audio_dir = os.path.join(self.ing.cfg["audio_dir"], TAKE)
        spool = self.ing.cfg["youtube_spool_dir"] = os.path.join(self.tmp, "uploads")
        os.makedirs(spool)

        def files(song):
            return [os.path.join(drive, "edits", song, song + "-video1.mp4"),
                    os.path.join(drive, "audio", song, "v1", "mix.wav"),
                    os.path.join(audio_dir, song, "v1", "mix.wav"), os.path.join(hub, "edits", TAKE, song + ".json"),
                    os.path.join(hub, "checkpoints", TAKE, song, "20261231-100000.json"),
                    os.path.join(hub, "waveforms", TAKE, song + "-v1.json"),
                    os.path.join(hub, "ai_cut", "runs", TAKE, song, "20261231-100000.json"),
                    os.path.join(hub, "ai_cut", "audio", TAKE, song, "small.mp3"),
                    os.path.join(self.ing.work, "renders", TAKE, song + "-video.tmp.mp4"),
                    os.path.join(spool, "%s_%s_video1.json" % (TAKE, song))]
        others = [os.path.join(drive, "audio", "scratch", "scratch.wav"),
                  os.path.join(audio_dir, "scratch", "scratch.wav")]
        for path in files("track-1") + files("track-1-2") + others:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write('{"status": "done"}')
        for kind in ("renders", "syncs"):
            self.ing.state[kind] = {"%s/%s/v1" % (TAKE, song): {"status": "done", "take": TAKE, "song": song,
                                                                "version": 1}
                                    for song in ("track-1", "track-1-2")}
        self.ing.state["videos"] = {TAKE: {"track-1": [], "track-1-2": []}}
        with open(os.path.join(audio_dir, "songs.json"), "w") as f:
            json.dump({"take_id": TAKE, "songs": [], "deleted": ["track-1", "scratch", "../x"]}, f)

        self.rig.busy = True
        self.ing.clean_deleted_songs()
        self.assertTrue(all(os.path.exists(path) for path in files("track-1")))          # waits for a quiet rig
        self.rig.busy = False
        drive_id, self.ing.state["takes"][TAKE]["drive_id"] = self.ing.state["takes"][TAKE]["drive_id"], "another"
        self.ing.clean_deleted_songs()
        self.assertTrue(all(os.path.exists(path) for path in files("track-1")))          # and for its own drive
        self.ing.state["takes"][TAKE]["drive_id"] = drive_id
        self.ing.clean_deleted_songs()
        self.assertEqual([path for path in files("track-1") if os.path.exists(path)], [])
        self.assertEqual([path for path in files("track-1-2") + others if not os.path.exists(path)], [])
        self.assertEqual(list(self.ing.state["videos"][TAKE]), ["track-1-2"])
        self.assertEqual(list(self.ing.state["syncs"]), [TAKE + "/track-1-2/v1"])
        self.assertEqual(self.ing.songs_to_clean(), [])                                # done once

    def test_a_delete_left_half_way_is_finished_next_time(self):
        self.ingest_one()
        self.look()
        doomed = os.path.join(os.path.dirname(self.folder()), ".deleting-" + os.path.basename(self.folder()))
        os.replace(self.folder(), doomed)                        # renamed, then the drive was pulled
        self.ask_delete()
        self.ing.tick()
        self.assertFalse(os.path.exists(doomed))
        self.assertNotIn(TAKE, self.ing.state["takes"])

    def test_a_take_on_another_drive_is_not_deleted(self):
        self.ingest_one()
        self.look()
        self.drive.uuid = "1TB-NEW-DRIVE"
        self.ask_delete()
        self.ing.handle_commands()
        self.ing.run_deletes()
        take = self.ing.state["takes"][TAKE]
        self.assertFalse(take["deleting"])
        self.assertEqual(take["delete_error"], "the take is on another drive")

    def test_another_drive_removes_nothing(self):
        self.ingest_one()
        self.look()
        shutil.rmtree(self.folder())
        self.drive.uuid = "1TB-NEW-DRIVE"                        # a different drive with the same label
        self.assertEqual(self.look(), [])
        self.assertIn(TAKE, self.ing.state["takes"])


class PulledBytesTest(unittest.TestCase):
    """The pull's progress (ingest.pulled_bytes).

    rsync's temporary replaces, not adds to, a partial file kept from a stopped pull.
    """

    def write(self, name, size):
        with open(os.path.join(self.folder, name), "wb") as f:
            f.write(b"\0" * size)

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)     # videos: /tmp is RAM on the hub

    def test_first_pull_counts_the_temporary(self):
        self.write("manifest.json", 10)
        self.write(".video.h264.Ab12Cd", 300)
        self.assertEqual(ingest.pulled_bytes(self.folder), 310)

    def test_resumed_pull_counts_the_partial_copy_once(self):
        self.write("manifest.json", 10)
        self.write("video.h264", 700)                 # kept from the stopped pull
        self.write(".video.h264.zEmXtj", 400)         # the new copy, built from it and the rest
        self.assertEqual(ingest.pulled_bytes(self.folder), 410)

    def test_finished_files_and_the_mkv_scratch(self):
        self.write("video.h264", 1000)
        self.write("video.pts", 50)
        self.write("ts.mkv", 999)                     # the conform's scratch file, not pulled
        self.assertEqual(ingest.pulled_bytes(self.folder), 1050)
