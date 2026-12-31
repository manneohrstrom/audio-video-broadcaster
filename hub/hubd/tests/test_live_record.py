"""LIVE recorded too (live_record.py). The rule behind every test: LIVE goes on."""
import sys
import os
import tempfile
import unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hubd  # noqa: E402
from working_mic import WorkingMic  # noqa: E402
import live_record  # noqa: E402
from test_hubd import FakeRig  # noqa: E402


class LiveRig(FakeRig):
    """FakeRig whose cameras can record their live stream (camnode's /live/record/...)."""

    def __init__(self, names):
        super().__init__(names)
        self.refuse_record, self.refuse_once, self.fail_stop = {}, set(), set()

    def post(self, n, path, body=None, timeout=None, raw=False):
        s = self.st[n]
        if path == "/live/record/start":
            self.calls.append((n, path, None))
            self.bodies.append((n, path, body))
            if n in self.refuse_once:
                self.refuse_once.discard(n)
                raise hubd.NodeError("%s: timed out" % n)
            if n in self.refuse_record:
                raise hubd.NodeError("%s: %s" % (n, self.refuse_record[n]))
            assert s["mode"] == "live"
            s["take"] = {"take_id": body["take_id"], "role": "live", "on_air": True}
            return {"state": "recording"}
        if path == "/live/record/stop":
            self.calls.append((n, path, None))
            if n in self.fail_stop:
                raise hubd.NodeError("%s: no answer" % n)
            last = s.get("last_take") or {}
            s["take"] = None
            return {"take_id": body["take_id"], "frames": 900, "duration_s": 30.0, "dropped_frames": 0, "exit_code": 0,
                    "pts_source": "live-stream", "sync_role": "live", "first_frame_wallclock_ns": 10**9,
                    "on_air": True, "ended_early": last.get("ended_early")}
        if path == "/live/stop":
            s["take"] = None                    # camnode ends its recording itself
        return super().post(n, path, body, timeout, raw)

    def stops_recording(self, n, why):
        self.st[n].update(take=None, last_take={"take_id": self.st[n]["take"]["take_id"], "ended_early": why})


class LiveRecordTest(unittest.TestCase):
    def setUp(self):
        self.cfg = hubd.load_config(None)
        self.cfg.update(state_dir=tempfile.mkdtemp(), client_head_start_s=0, sync_timeout_s=1)
        self.rig = LiveRig(self.cfg["nodes"])
        self.now = 1_800_000_000.0
        self.hub = self.make()
        self.hub.record_too.set(True)

    def make(self):
        hub = hubd.Hub(self.cfg, nodes=self.rig, clock=lambda: self.now, sleep=lambda s: None, mic=WorkingMic())
        hub.spawn = lambda fn, *a: fn(*a)
        return hub

    def later(self, seconds=20):
        self.now += seconds
        self.hub.poll_once()
        self.hub.check_on_air()
        self.hub.check_budget()

    def assertLive(self):
        self.assertEqual({s["mode"] for s in self.rig.st.values()}, {"live"})
        self.assertNotIn("/live/stop", [p for _, p, _ in self.rig.calls])
        self.assertTrue(self.hub.snapshot()["live"])

    def phone(self, state="live", **more):
        return self.hub.phone_poll(dict({"device": "phone-a1b2", "page": "p" * 12, "state": state}, **more))

    def test_the_stop_key_ends_live_and_its_recording(self):
        self.hub.live(True)
        self.hub.stop_everything()
        self.assertEqual((self.hub.state, self.hub.snapshot()["live"]), ("idle", False))
        self.assertEqual(len(self.hub.read_log()), 1)

    def test_the_stop_key_ends_live_that_is_not_recorded(self):
        self.hub.record_too.set(False)
        self.hub.live(True)
        self.hub.stop_everything()
        self.assertEqual((self.hub.state, self.hub.snapshot()["live"]), ("idle", False))

    def test_the_stop_key_ends_a_plain_take(self):
        self.hub.rec()
        self.assertFalse(self.hub.stop_everything()["on_air"])
        self.assertEqual(self.hub.state, "idle")

    def test_the_stop_key_with_nothing_running(self):
        with self.assertRaises(hubd.Refused):
            self.hub.stop_everything()

    def test_live_starts_a_take_and_ending_the_take_leaves_live_on(self):
        self.assertEqual(self.hub.live(True)["errors"], {})
        snap = self.hub.snapshot()
        self.assertEqual((snap["state"], snap["live"], snap["take"]["on_air"]), ("recording", True, True))
        summary = self.hub.stop()
        self.assertEqual((sorted(summary["cameras"]), summary["on_air"], summary["errors"]),
                         (self.cfg["nodes"], True, {}))
        self.assertEqual(self.hub.state, "idle")
        self.assertLive()

    def test_rec_while_live_starts_another_take(self):
        self.hub.live(True)
        self.hub.stop()
        self.now += 5
        self.assertTrue(self.hub.rec()["on_air"])
        self.assertLive()

    def test_switched_off_live_is_as_before(self):
        self.hub.record_too.set(False)
        self.hub.live(True)
        self.assertEqual(self.hub.state, "idle")
        self.assertNotIn("on_air", self.hub.rec())
        self.assertIn("/live/stop", [p for _, p, _ in self.rig.calls])

    def test_the_switch_is_on_by_default(self):
        os.remove(self.hub.record_too.path)
        self.assertTrue(self.make().record_too.on)

    def test_the_switch_is_kept(self):
        self.hub.record_too.set(False)
        self.assertFalse(self.make().record_too.on)

    def test_switched_off_counts_for_one_live_session(self):
        self.hub.record_too.set(False)
        self.hub.live(True)
        self.assertEqual((self.hub.state, self.hub.record_too.on), ("idle", False))
        self.hub.stop_everything()
        self.assertTrue(self.make().record_too.on)
        self.hub.live(True)
        self.assertEqual(self.hub.state, "recording")

    def test_live_goes_off_when_the_switch_cannot_be_kept(self):
        self.hub.record_too.set(False)
        self.hub.live(True)
        self.hub.record_too.path = "/nowhere/live_record.json"
        self.hub.stop_everything()
        self.assertEqual((self.hub.snapshot()["live"], self.hub.record_too.on), (False, True))

    def test_live_off_ends_the_recording_first(self):
        self.hub.live(True)
        self.hub.live(False)
        paths = [p for _, p, _ in self.rig.calls]
        self.assertLess(max(i for i, p in enumerate(paths) if p == "/live/record/stop"), paths.index("/live/stop"))
        self.assertEqual((self.hub.state, self.hub.snapshot()["live"]), ("idle", False))
        self.assertEqual(len(self.hub.read_log()), 1)

    def test_live_goes_off_even_if_the_recording_cannot_be_ended(self):
        self.hub.live(True)
        self.rig.fail_stop = set(self.cfg["nodes"])
        self.hub.append_log = lambda entry: 1 / 0
        self.hub.live(False)
        self.assertEqual((self.hub.state, {s["mode"] for s in self.rig.st.values()}), ("idle", {"idle"}))

    def test_cameras_that_answer_late_are_recorded_too(self):
        """Right after LIVE starts a Pi can miss a poll, or still say it's starting."""
        get, late = self.rig.get, {"cam1": "live-starting"}

        def slow(n, path, timeout=None):
            if n == "cam2":
                raise OSError("timeout")
            return dict(get(n, path, timeout), **({"mode": late[n]} if n in late else {}))
        self.hub.poll_once()
        self.rig.get = slow
        self.rig.refuse_once = {"cam4"}
        self.hub.live(True)
        self.assertEqual((self.hub.take["nodes"], self.hub.message), (self.cfg["nodes"], None))

    def test_a_camera_that_cannot_record_stays_live(self):
        self.rig.refuse_record["cam2"] = "only 1.0 GB free"
        self.hub.live(True)
        self.assertNotIn("cam2", self.hub.take["nodes"])
        self.assertIn("LIVE goes on", self.hub.message)
        self.assertLive()

    def test_live_starts_when_nothing_can_be_recorded(self):
        self.rig.refuse_record = {n: "card failed" for n in self.cfg["nodes"]}
        self.assertEqual(self.hub.live(True)["ok"], self.cfg["nodes"])
        self.assertEqual(self.hub.state, "idle")
        self.assertIn("isn't recorded", self.hub.message)
        self.assertLive()

    def test_no_room_on_the_hub_live_starts_anyway(self):
        self.hub.health = {"free_gb": 15.0}                 # all of it the reserve
        self.hub.live(True)
        self.assertEqual(self.hub.state, "idle")
        self.assertLive()

    def test_a_full_camera_leaves_the_others_recording(self):
        self.hub.live(True)
        self.rig.stops_recording("cam3", "its card is full")
        self.later()
        self.assertEqual(self.hub.state, "recording")
        self.assertIn("cam3 stopped recording (its card is full)", self.hub.message)
        self.assertLive()
        self.hub.stop()
        self.assertIn("cam3 stopped recording early: its card is full",
                      self.hub.ingest_state()["takes"][self.hub.last_take()["take_id"]]["recorded"]["problems"])

    def test_the_take_ends_when_no_camera_records_any_more(self):
        self.hub.live(True)
        for n in self.cfg["nodes"]:
            self.rig.stops_recording(n, "its card is full")
        self.later()
        self.assertEqual(self.hub.state, "idle")
        self.assertIn("LIVE goes on", self.hub.message)
        self.assertLive()

    def test_what_was_said_about_live_ends_with_live(self):
        self.hub.live(True)
        for n in self.cfg["nodes"]:
            self.rig.stops_recording(n, "its card is full")
        self.later()
        self.hub.live(False)
        self.assertIsNone(self.hub.message)

    def test_a_full_hub_ends_the_take_not_live(self):
        self.hub.health = {"free_gb": 100.0}
        self.hub.live(True)
        self.later()
        self.assertEqual(self.hub.state, "recording")
        self.hub.health = {"free_gb": 14.0}
        self.later()
        self.assertEqual(self.hub.state, "idle")
        self.assertIn("LIVE goes on", self.hub.message)
        self.assertLive()

    def test_stop_pressed_as_the_recording_is_seen_to_have_ended(self):
        with mock.patch.object(hubd.live_record, "check", return_value=True):
            self.hub.check_on_air()                 # STOP has cleared the take meanwhile: nothing to stop
        self.assertEqual(self.hub.snapshot()["state"], "idle")

    def test_an_offline_camera_is_not_taken_for_stopped(self):
        self.hub.live(True)
        self.rig.offline = set(self.cfg["nodes"])
        for _ in range(5):
            self.later()
        self.assertEqual(self.hub.state, "recording")

    def test_a_restarted_hubd_takes_the_recording_over(self):
        self.hub.live(True)
        take_id = self.hub.take["take_id"]
        self.hub = self.make()
        self.hub.poll_once()
        self.assertEqual((self.hub.state, self.hub.take["take_id"], self.hub.take["on_air"]),
                         ("recording", take_id, True))
        self.hub.stop()
        self.assertLive()

    def restarts(self, n):
        self.rig.st[n].update(mode="idle", take=None)
        self.now += 60
        self.hub.poll_once()
        self.hub.keep_live()
        self.hub.poll_once()

    def test_a_camera_that_restarts_goes_back_on_air(self):
        self.hub.live(True)
        self.restarts("cam1")
        self.assertLive()
        self.hub.stop()
        self.restarts("cam2")                       # also with nothing recording
        self.assertLive()

    def test_live_off_and_rec_stay_off(self):
        self.hub.live(True)
        self.hub.live(False)
        self.restarts("cam1")
        self.assertEqual(self.rig.st["cam1"]["mode"], "idle")
        self.hub.record_too.set(False)
        self.hub.live(True)
        self.hub.rec()                              # a plain take ends LIVE
        self.hub.stop()
        self.restarts("cam1")
        self.assertEqual(self.rig.st["cam1"]["mode"], "idle")

    def test_a_restarted_hubd_knows_who_is_on_air(self):
        self.hub.live(True)
        self.hub = self.make()
        self.hub.poll_once()
        self.restarts("cam3")
        self.assertLive()

    def test_a_phone_records_beside_its_stream(self):
        self.phone("ready")
        self.hub.live(True)
        answer = self.phone()
        self.assertEqual((answer["live"], answer["cmd"]["action"]), (True, "rec"))
        self.hub.stop()
        answer = self.phone("recording", on_air=True, take=self.hub.last_take()["take_id"],
                            done_cmd=answer["cmd"]["id"])
        self.assertEqual((answer["live"], answer["cmd"]["action"]), (True, "stop"))

    def test_a_phone_that_gave_up_recording_is_not_asked_again(self):
        self.hub.live(True)
        self.assertIsNone(self.phone(gave_up=self.hub.take["take_id"])["cmd"])

    def test_a_recording_phone_counts_as_on_air(self):
        self.phone("recording", on_air=True)
        phone = next(c for c in self.hub.show_cameras() if c["id"] == "phone-a1b2")
        self.assertTrue(phone["on_air"])


class Parts(unittest.TestCase):
    def test_out_of_room_follows_the_hubs_card_only(self):
        self.assertFalse(live_record.out_of_room({"per": {"cam1": 5, "hub": 100}}, 50))
        self.assertTrue(live_record.out_of_room({"per": {"cam1": 500, "hub": 100}}, 100))
        self.assertFalse(live_record.out_of_room({"per": {"cam1": 5}}, 50))


if __name__ == "__main__":
    unittest.main()
