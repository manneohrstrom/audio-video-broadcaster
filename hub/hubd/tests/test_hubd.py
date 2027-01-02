"""The hub (hubd.py): REC, STOP and LIVE with fake cameras, the API and the served files."""
import json
import os
import shutil
import sys
import tempfile
import time
import threading
import unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hubd  # noqa: E402
from working_mic import WorkingMic  # noqa: E402

GOOD = {"mode": "idle", "clock_synced": True, "clock_offset_ms": 0.1, "temp_c": 45.0,
        "free_hours": 10.0, "wifi_powersave": False, "throttled": 0x50000}


class FakeRig:
    """Simulates camnode agents: clients record once the server is armed."""
    def __init__(self, names):
        self.st = {n: dict(GOOD) for n in names}
        self.offline, self.no_sync, self.fail_arm = set(), set(), set()
        self.calls, self.bodies = [], []
        self.diff = {}
        self.lock = threading.Lock()

    def still(self, n, body, timeout=None):
        with self.lock:
            self.bodies.append((n, "/snapshot", body))
            if self.st[n]["mode"] != "idle":
                raise hubd.NodeError("%s: camera is %s" % (n, self.st[n]["mode"]))
            meta = {"settings": body["settings"], "AnalogueGain": 12.0, "ColourGains": [1.9, 2.6]}
            return b"\xff\xd8snap " + json.dumps(body).encode(), meta

    def get(self, n, path, timeout=None):
        if n in self.offline:
            raise OSError("timeout")
        with self.lock:
            return dict(self.st[n])

    def post(self, n, path, body=None, timeout=None, raw=False):
        with self.lock:
            self.calls.append((n, path, (body or {}).get("role")))
            self.bodies.append((n, path, body))
            s = self.st[n]

            if path == "/take/arm":
                if n in self.fail_arm:
                    raise hubd.NodeError("%s: camera busy" % n)
                s["mode"], s["role"], s["take_id"] = "armed", body["role"], body["take_id"]
                s["take"] = {"take_id": body["take_id"], "role": body["role"],
                             "sync_difference_us": self.diff.get(n, 2)}
                if body["role"] == "server":
                    for m, o in self.st.items():
                        if o["mode"] == "armed" and m not in self.no_sync:
                            o["mode"] = "recording"
                return {"state": "armed"}
            if path == "/take/stop":
                s["mode"] = "idle"
                s["take"] = None
                return {"take_id": s["take_id"], "frames": 900, "sync_difference_us": self.diff.get(n, 2),
                        "duration_s": 30.0, "dropped_frames": 0,
                        "exit_code": 0, "pts_source": "save-pts", "sync_role": s["role"],
                        "first_frame_wallclock_ns": 1_000_000_000 + (7000 if n == "cam3" else 0)}
            if path == "/live/settings":
                if s["mode"] != "live":
                    raise hubd.NodeError("%s: live mode is off" % n)
                s.setdefault("live_settings", {}).update(body["settings"])
                return {"applied": body["settings"]}
            if path == "/live/start":
                s["mode"] = "live"
                return {"mode": "live"}
            if path == "/live/stop":
                s["mode"] = "idle"
                return {"mode": "idle"}
        raise AssertionError(path)


class HubTest(unittest.TestCase):
    def setUp(self):
        self.cfg = hubd.load_config(None)
        self.cfg.update(state_dir=tempfile.mkdtemp(), client_head_start_s=0, sync_timeout_s=1)
        self.rig = FakeRig(self.cfg["nodes"])
        self.hub = hubd.Hub(self.cfg, nodes=self.rig, sleep=lambda s: None, mic=WorkingMic())

    def test_a_camera_that_lives_stop_didnt_reach_is_asked_again(self):
        self.hub.spawn = lambda fn, *args: fn(*args)
        now = [5000.0]
        self.hub.clock = lambda: now[0]
        self.hub.live(True)
        post, unreachable = self.rig.post, [True]

        def lossy(n, path, *args, **more):
            if (n, path) == ("cam3", "/live/stop") and unreachable[0]:
                raise hubd.NodeError("cam3: no answer")
            return post(n, path, *args, **more)
        self.rig.post = lossy
        self.assertIn("keeps asking", self.hub.live(False)["errors"]["cam3"])
        self.assertTrue(self.hub.is_live())                     # it does still stream
        self.hub.keep_live()
        self.assertEqual(self.rig.st["cam3"]["mode"], "live")   # asked, in vain
        unreachable[0] = False
        self.hub.keep_live()                                    # not at every poll
        self.assertEqual(self.rig.st["cam3"]["mode"], "live")
        now[0] += self.hub.RESTOP_EVERY_S
        self.hub.keep_live()
        self.hub.poll_once()
        self.assertEqual((self.rig.st["cam3"]["mode"], self.hub.is_live(), self.hub.stop_owed), ("idle", False, set()))

    def test_live_again_forgets_a_stop_that_was_owed(self):
        self.hub.spawn = lambda fn, *args: fn(*args)
        self.hub.live(True)
        self.hub.stop_owed = {"cam3"}
        self.hub.live(True)
        self.hub.keep_live()
        self.assertEqual(self.rig.st["cam3"]["mode"], "live")

    def test_rec_stop_order_and_summary(self):
        t = self.hub.rec()
        self.assertEqual(t["server"], "cam1")
        arms = [(n, r) for n, p, r in self.rig.calls if p == "/take/arm"]
        self.assertEqual(arms[-1], ("cam1", "server"))          # server last
        self.assertEqual(sorted(n for n, r in arms[:-1]), ["cam2", "cam3", "cam4"])
        self.assertEqual(self.hub.snapshot()["state"], "recording")
        s = self.hub.stop()
        self.assertTrue(s["all_clean"])
        self.assertEqual(s["start_spread_us"], 7.0)
        self.assertEqual(s["frame_count_spread"], 0)
        self.assertEqual(self.hub.snapshot()["state"], "idle")
        self.assertEqual(self.hub.read_log()[-1]["take_id"], t["take_id"])

    def test_the_take_keeps_each_cameras_tags_as_they_were_at_rec(self):
        self.hub.tags.set_camera("cam1", {"shows": ["whole band"], "shot": "wide"})
        self.hub.rec()
        self.hub.tags.set_camera("cam1", {"shows": ["keys"], "shot": "close"})       # changed mid-take
        self.hub.tags.set_camera("cam2", {"shows": ["drums"], "shot": "medium"})     # tagged mid-take
        self.hub.stop()
        tags = self.hub.read_log()[-1]["camera_tags"]
        self.assertEqual(tags["cam1"], {"shows": ["whole band"], "shot": "wide", "note": ""})
        self.assertEqual(tags["cam2"]["shows"], ["drums"])  # untagged at REC: as at STOP
        self.assertEqual(self.hub.snapshot()["camera_tags"]["cameras"]["cam1"]["shows"], ["keys"])

    def test_a_full_card_at_stop_doesnt_leave_the_rig_stopping(self):
        take_id = self.hub.rec()["take_id"]
        with mock.patch.object(hubd.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.hub.stop()
        self.assertEqual(self.hub.snapshot()["state"], "idle")
        self.assertIn("No space left", self.hub.snapshot()["message"])
        self.assertEqual(self.hub.read_log()[-1]["take_id"], take_id)            # listed all the same
        self.assertFalse(os.path.exists(self.hub.log_path))
        self.hub.retry_log()                                                    # there is room again
        with open(self.hub.log_path) as f:
            self.assertEqual([e["take_id"] for e in json.load(f)], [take_id])
        self.assertEqual(len(self.hub.read_log()), 1)

    def test_a_stop_that_fails_doesnt_leave_the_rig_stopping(self):
        self.hub.rec()
        with mock.patch.object(hubd, "take_summary", side_effect=KeyError("frames")):
            with self.assertRaises(KeyError):
                self.hub.stop()
        self.assertEqual(self.hub.snapshot()["state"], "idle")
        self.assertIn("STOP went wrong", self.hub.snapshot()["message"])

    def test_a_damaged_take_list_is_put_aside_not_overwritten(self):
        with open(self.hub.log_path, "w") as f:
            f.write('[{"take_id": "20261101-200000"}, {"take')
        take_id = self.hub.rec()["take_id"]
        self.hub.stop()
        self.assertEqual([e["take_id"] for e in self.hub.read_log()], [take_id])
        self.assertIn("damaged", self.hub.snapshot()["message"])
        aside = [n for n in os.listdir(self.cfg["state_dir"]) if n.startswith("takes.json.damaged-")]
        with open(os.path.join(self.cfg["state_dir"], aside[0])) as f:
            self.assertIn("20261101-200000", f.read())

    def test_a_take_list_that_cant_be_read_now_is_left_alone(self):
        with open(self.hub.log_path, "w") as f:
            json.dump([{"take_id": "20261101-200000"}], f)
        with mock.patch.object(self.hub, "_written_log", side_effect=OSError(5, "Input/output error")):
            self.hub.append_log({"take_id": "20261102-200000"})
        self.hub.retry_log()
        self.assertEqual([e["take_id"] for e in self.hub.read_log()], ["20261101-200000", "20261102-200000"])

    def test_a_failure_in_one_part_of_the_polling_doesnt_end_it(self):
        stop, polled = threading.Event(), []
        self.cfg["poll_s"] = 0
        self.hub.check_on_air = mock.Mock(side_effect=TypeError("no take"), __name__="check_on_air")

        def check_budget():
            polled.append(1)
            if len(polled) == 3:
                stop.set()
        self.hub.check_budget = check_budget
        with mock.patch.object(hubd, "log") as log:
            self.hub.poll_forever(stop)
        self.assertEqual(len(polled), 3)
        self.assertEqual(len([c for c in log.call_args_list if "check_on_air" in c[0][0]]), 1)      # said once

    def test_the_auto_stop_never_ends_a_later_take(self):
        self.hub.rec()
        self.hub._auto_stop("20200101-000000", "every camera had stopped recording")
        self.assertEqual(self.hub.snapshot()["state"], "recording")

    def test_rec_skips_offline_cameras(self):
        self.rig.offline.update(["cam2", "cam3", "cam4"])
        t = self.hub.rec()
        self.assertEqual(t["nodes"], ["cam1"])
        self.assertEqual(t["missing"], ["cam2", "cam3", "cam4"])
        arms = [(n, r) for n, p, r in self.rig.calls if p == "/take/arm"]
        self.assertEqual(arms, [("cam1", "server")])
        self.assertIn("cam1 only: cam2, cam3, cam4 offline", self.hub.snapshot()["message"])
        s = self.hub.stop()
        self.assertEqual(s["missing"], ["cam2", "cam3", "cam4"])
        self.assertEqual(self.hub.read_log()[-1]["missing"], ["cam2", "cam3", "cam4"])

    def test_rec_server_falls_back_when_sync_server_offline(self):
        self.rig.offline.add("cam1")
        t = self.hub.rec()
        self.assertEqual(t["server"], "cam2")
        self.assertNotIn("cam1", t["nodes"])

    def test_rec_refused_when_all_offline(self):
        self.rig.offline.update(self.cfg["nodes"])
        with self.assertRaises(hubd.Refused) as cm:
            self.hub.rec()
        self.assertEqual(cm.exception.reasons, ["no cameras online"])
        look, why = self.hub.lamp.light.decide(*self.hub.lamp_inputs())
        self.assertEqual(look, "error")                          # recording light flashes
        self.assertIn("no cameras online", why)

    def test_rec_and_stop_drive_the_scratch_mic(self):
        calls = []

        class Fake:
            def start(f, take_id):
                calls.append(("start", take_id, self.hub.state))

            def stop(f):
                calls.append(("stop", self.hub.state))
                return {"device": "hw:1", "rate": 48000, "channels": 1, "samples": 4800, "problems": [], "command": []}

            def device(f):
                return "hw:1"

            def status(f):
                return {"state": "recording", "error": None}
        self.hub.scratch = Fake()
        t = self.hub.rec()
        self.assertEqual(calls[0], ("start", t["take_id"], "starting"))     # before the cameras arm
        self.hub.stop()
        self.assertEqual(calls[1], ("stop", "stopping"))                    # after the cameras stopped
        self.assertEqual(self.hub.read_log()[-1]["scratch"]["samples"], 4800)
        self.assertNotIn("command", self.hub.read_log()[-1]["scratch"])

    def test_a_mic_that_fails_in_the_take_is_said_once(self):
        self.hub.rec()
        self.hub.check_mic()
        self.assertIsNone(self.hub.snapshot()["message"])
        self.hub.scratch.status = lambda: {"state": "error", "error": "No space left"}
        self.hub.check_mic()
        self.assertIn("The hub mic has stopped recording (No space left)", self.hub.message)
        self.assertEqual(self.hub.state, "recording")
        self.hub.message = None
        self.hub.check_mic()
        self.assertIsNone(self.hub.message)

    def test_rec_needs_a_hub_mic_that_records(self):
        mic = self.hub.scratch
        mic.device = lambda: None
        with self.assertRaisesRegex(hubd.Refused, "no hub mic plugged in"):
            self.hub.rec()
        self.assertEqual(self.hub.snapshot()["state"], "idle")
        self.assertFalse([c for c in self.rig.calls if c[1] == "/take/arm"])          # no camera started
        mic.device = lambda: "hw:1"
        mic.status = lambda: {"state": "recording", "error": "arecord stopped"}         # plugged in, but it fails
        with self.assertRaisesRegex(hubd.NodeError, "hub mic isn't recording: arecord stopped"):
            self.hub.rec()
        self.assertEqual(self.hub.snapshot()["state"], "idle")
        self.assertTrue(all(st["mode"] == "idle" for st in self.rig.st.values()))

    def test_audio_upload_only_for_real_takes_and_waits_during_a_take(self):
        import io
        with self.assertRaises(ValueError):
            self.hub.audio.new_song("20990101-000000")
        t = self.hub.rec()
        self.hub.stop()
        s = self.hub.audio.new_song(t["take_id"], "Song")
        v = self.hub.audio.new_version(t["take_id"], s["id"], "mix.wav", 10)
        self.hub.rec()
        with self.assertRaises(hubd.audio.Busy):
            self.hub.audio.put(t["take_id"], s["id"], v["version"], 0, io.BytesIO(b"x" * 10).read, 10)
        self.hub.stop()
        self.assertEqual(self.hub.ingest_state()["takes"][t["take_id"]]["audio"]["songs"][0]["name"], "Song")

    def test_lamp_follows_rig_state(self):
        decide = lambda: self.hub.lamp.light.decide(*self.hub.lamp_inputs())[0]  # noqa: E731
        self.hub.poll_once()
        self.assertEqual(decide(), "ready")
        self.hub.rec()
        self.assertEqual(decide(), "recording")
        with self.assertRaises(hubd.Refused):
            self.hub.rec()                                       # second press: no alert
        self.assertEqual(decide(), "recording")
        self.hub.stop()
        self.assertEqual(decide(), "ready")
        self.assertFalse(self.hub.snapshot()["lamp"]["enabled"])

    def test_explicit_names_stay_strict(self):
        self.rig.offline.add("cam2")
        with self.assertRaises(hubd.Refused) as cm:
            self.hub.rec(["cam1", "cam2"])
        self.assertIn("cam2 offline", cm.exception.reasons)

    def test_stale_poll_after_stop_does_not_readopt(self):
        # Regression (2026-11-15): a background poll that read "recording" just
        # before STOP finished re-adopted the ended take as "Hub restarted during take".
        self.rig.offline.update(["cam2", "cam3", "cam4"])
        self.hub.rec()
        read, release = threading.Event(), threading.Event()
        orig = self.rig.get

        def stale_get(n, path, timeout=None):
            st = orig(n, path, timeout)      # reads "recording"...
            if n == "cam1" and not read.is_set():
                read.set()
                release.wait(5)              # ...and answers after STOP is done
            return st
        self.rig.get = stale_get
        t = threading.Thread(target=self.hub.poll_once)
        t.start()
        self.assertTrue(read.wait(5))
        self.rig.get = orig          # STOP's own polls see the truth
        self.hub.stop()
        release.set()
        t.join(5)
        snap = self.hub.snapshot()
        self.assertEqual(snap["state"], "idle")
        self.assertIsNone(snap["take"])
        self.assertEqual(len(self.hub.read_log()), 1)

    def test_refused_with_reasons(self):
        self.rig.offline.add("cam2")
        self.rig.st["cam3"]["temp_c"] = 75.0
        self.rig.st["cam4"]["wifi_powersave"] = True
        self.rig.st["cam1"]["clock_offset_ms"] = -9.0
        with self.assertRaises(hubd.Refused) as cm:
            self.hub.rec()
        r = " | ".join(cm.exception.reasons)
        self.assertNotIn("cam2 offline", r)    # offline is skipped, not a blocker
        for want in ("cam3 temperature", "cam4 Wi-Fi power save", "cam1 clock offset"):
            self.assertIn(want, r)
        self.assertFalse(any(p == "/take/arm" for _, p, _ in self.rig.calls))
        self.assertEqual(self.hub.snapshot()["state"], "idle")

    def test_throttle_now_refused_but_history_ok(self):
        self.rig.st["cam2"]["throttled"] = 0x50005
        with self.assertRaises(hubd.Refused) as cm:
            self.hub.rec()
        self.assertEqual(cm.exception.reasons, ["cam2 throttled (0x50005)"])

    def test_live_stopped_before_rec(self):
        self.hub.record_too.set(False)          # LIVE isn't saved: REC takes over from it
        self.hub.live(True)
        self.assertTrue(all(s["mode"] == "live" for s in self.rig.st.values()))
        self.hub.rec()
        paths = [p for _, p, _ in self.rig.calls]
        self.assertLess(max(i for i, p in enumerate(paths) if p == "/live/stop"),
                        paths.index("/take/arm"))

    def test_fallback_server(self):
        self.rig.offline.add("cam1")
        t = self.hub.rec(["cam2", "cam3", "cam4"])
        self.assertEqual(t["server"], "cam2")

    def test_sync_timeout_aborts_and_stops(self):
        self.rig.no_sync.add("cam3")
        with self.assertRaises(hubd.NodeError) as cm:
            self.hub.rec()
        self.assertIn("cam3", str(cm.exception))
        self.assertTrue(all(s["mode"] == "idle" for s in self.rig.st.values()))
        snap = self.hub.snapshot()
        self.assertEqual(snap["state"], "idle")
        self.assertIn("aborted", snap["message"])
        self.assertIn("no sync", self.hub.read_log()[-1]["aborted"])

    def test_arm_failure_aborts(self):
        self.rig.fail_arm.add("cam4")
        with self.assertRaises(hubd.NodeError):
            self.hub.rec()
        self.assertFalse(any(r == "server" for _, p, r in self.rig.calls if p == "/take/arm"))
        self.assertTrue(all(s["mode"] == "idle" for s in self.rig.st.values()))

    def test_double_rec_and_stop_when_idle(self):
        self.hub.rec()
        with self.assertRaises(hubd.Refused):
            self.hub.rec()
        with self.assertRaises(hubd.Refused):
            self.hub.live(True)
        self.hub.stop()
        with self.assertRaises(hubd.Refused):
            self.hub.stop()

    def test_late_client_warns(self):
        self.rig.diff["cam4"] = -183870
        t = self.hub.rec()
        self.assertEqual(t["sync_warnings"], ["cam4 started 183.9 ms late (5.5 frames)"])
        self.assertIn("cam4 started", self.hub.snapshot()["message"])
        s = self.hub.stop()
        self.assertFalse(s["all_clean"])
        self.assertEqual(len(s["sync_warnings"]), 1)

    def test_out_of_sync_start_restarts_by_itself(self):
        self.rig.diff["cam3"] = -8403876            # sync packets 8.4 s late (2026-11-16)
        orig, arms = self.rig.post, []

        def post(n, path, body=None, **kw):
            r = orig(n, path, body, **kw)
            if path == "/take/arm" and body["role"] == "server":
                arms.append(body["take_id"])
                self.rig.diff.pop("cam3", None)      # in sync from the second try on
            return r
        self.rig.post = post
        clock = [1794855195.0]
        self.hub.clock = lambda: clock[0]
        self.hub.sleep = lambda s: clock.__setitem__(0, clock[0] + max(s, 1.0))
        t = self.hub.rec()
        self.assertEqual(len(arms), 2)
        self.assertEqual(t["take_id"], arms[1])
        self.assertNotEqual(arms[0], arms[1])
        self.assertEqual(t["sync_warnings"], [])
        self.assertEqual(len(t["restarts"]), 1)
        self.assertIn("cam3 started 8403.9 ms late", t["restarts"][0]["out_of_sync"][0])
        self.assertIn("Restarted 1×", self.hub.snapshot()["message"])
        self.assertEqual(self.hub.snapshot()["state"], "recording")
        log = self.hub.read_log()
        self.assertEqual(log[-1]["take_id"], arms[0])
        self.assertIn("restarted: out of sync", log[-1]["aborted"])
        self.assertNotIn(arms[0], self.hub.take_ids())         # the thrown-away start is no take
        s = self.hub.stop()
        self.assertTrue(s["all_clean"])
        self.assertEqual(s["take_id"], arms[1])

    def test_still_out_of_sync_records_with_warning_and_light(self):
        self.rig.diff["cam4"] = -21192397
        alerts = []
        self.hub.lamp.alert = alerts.append
        t = self.hub.rec()
        self.assertEqual(len(t["restarts"]), self.cfg["resync_retries"])
        self.assertEqual(self.hub.snapshot()["state"], "recording")
        self.assertIn("Out of sync after 3 tries", self.hub.snapshot()["message"])
        self.assertTrue(alerts and "cam4" in alerts[0])

    def test_small_offsets_dont_restart(self):
        self.rig.diff["cam2"] = -5000                # 5 ms: warned, not restarted
        t = self.hub.rec()
        self.assertEqual(t["restarts"], [])
        self.assertEqual(len(t["sync_warnings"]), 1)

    def test_exit_crash_after_complete_write_is_fine(self):
        self.assertTrue(hubd.exit_ok({"exit_code": -6, "pts_source": "save-pts"}))
        self.assertFalse(hubd.exit_ok({"exit_code": -6, "pts_source": "rebuilt-from-metadata"}))
        self.assertFalse(hubd.exit_ok({"exit_code": 1, "pts_source": "save-pts"}))
        self.assertTrue(hubd.exit_ok({"exit_code": 0}))

    def test_dropped_frames_not_clean(self):
        self.hub.rec()
        orig = self.rig.post

        def post(n, path, body=None, timeout=None):
            r = orig(n, path, body, timeout)
            if path == "/take/stop" and n == "cam1":
                r["dropped_frames"] = 27
            return r
        self.rig.post = post
        s = self.hub.stop()
        self.assertFalse(s["all_clean"])
        self.assertEqual(s["dropped_frames_total"], 27)

    def test_adopts_running_take_after_restart(self):
        self.hub.rec()
        hub2 = hubd.Hub(self.cfg, nodes=self.rig, sleep=lambda s: None, mic=WorkingMic())   # "restarted" hub
        self.assertEqual(hub2.snapshot()["state"], "idle")
        hub2.poll_once()
        snap = hub2.snapshot()
        self.assertEqual(snap["state"], "recording")
        self.assertTrue(snap["take"]["adopted"])
        self.assertEqual(snap["take"]["server"], "cam1")
        self.assertEqual(sorted(snap["take"]["nodes"]), ["cam1", "cam2", "cam3", "cam4"])
        s = hub2.stop()
        self.assertTrue(s["all_clean"])
        self.assertTrue(all(st["mode"] == "idle" for st in self.rig.st.values()))

    def test_ingest_files(self):
        self.cfg["ingest_dir"] = os.path.join(self.cfg["state_dir"], "ingest")
        self.assertIn("not running", self.hub.ingest_state()["status"])
        self.hub.ingest_command("start")
        self.hub.ingest_command("eject")
        cmds = sorted(os.listdir(os.path.join(self.cfg["ingest_dir"], "commands")))
        self.assertEqual([c.split("-", 1)[1] for c in cmds], ["start.json", "eject.json"])

    def _media_server(self, mounted=True):
        import http.client
        self.cfg["ingest_dir"] = os.path.join(self.cfg["state_dir"], "ingest")
        os.makedirs(self.cfg["ingest_dir"], exist_ok=True)
        self.cfg["drive_mount"] = os.path.join(self.cfg["state_dir"], "studio")
        d = os.path.join(self.cfg["drive_mount"], "takes", "2026-11-15_20261115-171313")
        os.makedirs(d)
        self.data = bytes(range(256)) * 40                  # 10240 bytes
        with open(os.path.join(d, "cam1.mov"), "wb") as f:
            f.write(self.data)
        self.hub.drive_mounted = lambda: mounted
        hubd.Handler.hub = self.hub
        srv = hubd.ThreadingHTTPServer(("127.0.0.1", 0), hubd.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)

        def get(path, headers=None, method="GET"):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=15)
            c.request(method, path, headers=headers or {})
            r = c.getresponse()
            try:
                return r.status, dict(r.getheaders()), r.read()
            finally:
                c.close()
        return get

    def test_what_the_signal_map_hears_of_files_and_of_the_page(self):
        get = self._media_server()
        sound = os.path.join(self.cfg["state_dir"], "sound.pcm")
        with open(sound, "wb") as f:
            f.write(b"x" * 1000000)
        self.hub.take_sound.path = lambda name: sound
        get("/api/status")                                     # the hub's own services: nobody is looking
        get("/media/20261115-171313/cam1.mov")
        self.assertFalse(self.hub.screens_wifi.wanted())
        self.assertEqual(self.hub.traffic.counted["out"], 0)
        with mock.patch.object(hubd.Handler, "from_the_network", lambda handler: True):
            get("/api/status")
            self.assertEqual(get("/media/20261115-171313/cam1.mov")[0], 200)
            self.assertEqual(get("/media-playback/20261207-0a.pcm?screen=k-7")[0], 200)
        self.assertTrue(self.hub.screens_wifi.wanted())
        self.assertEqual(self.hub.traffic.counted["out"], 1010240)
        self.assertEqual(self.hub.traffic.pieces_rate(("sound", "k-7")), 1.0)

    def test_the_hub_mic_recording_downloads_once_finished(self):
        get = self._media_server(mounted=False)                # from the SD card: no drive needed
        t = self.hub.rec()
        self.hub.stop()
        d = os.path.join(self.hub.audio.root, t["take_id"], "scratch")
        os.makedirs(d, exist_ok=True)
        for name in os.listdir(d):                             # this test's own recording, if any
            os.remove(os.path.join(d, name))
        url = "/media-scratch/%s" % t["take_id"]
        with open(os.path.join(d, "scratch.wav.part"), "wb") as f:
            f.write(b"RIFF....")
        self.assertEqual(get(url)[0], 404)                     # still recording
        os.replace(os.path.join(d, "scratch.wav.part"), os.path.join(d, "scratch.wav"))
        code, h, body = get(url)
        self.assertEqual((code, h["Content-Type"], body), (200, "audio/wav", b"RIFF...."))
        self.assertEqual(get(url, method="HEAD")[0], 200)
        self.assertEqual(get("/media-scratch/20990101-000000")[0], 404)

    def test_media_full_and_ranges(self):
        get = self._media_server()
        url = "/media/20261115-171313/cam1.mov"
        code, h, body = get(url)
        self.assertEqual((code, body, h["Accept-Ranges"]), (200, self.data, "bytes"))
        code, h, body = get(url, {"Range": "bytes=100-199"})
        self.assertEqual((code, body, h["Content-Range"]), (206, self.data[100:200], "bytes 100-199/10240"))
        code, h, body = get(url, {"Range": "bytes=10000-"})
        self.assertEqual((code, body), (206, self.data[10000:]))
        code, h, body = get(url, {"Range": "bytes=-40"})
        self.assertEqual((code, body), (206, self.data[-40:]))
        code, h, body = get(url, {"Range": "bytes=20000-"})
        self.assertEqual(code, 416)
        code, h, body = get(url, method="HEAD")
        self.assertEqual((code, h["Content-Length"], body), (200, "10240", b""))
        self.assertTrue(os.path.exists(os.path.join(self.cfg["ingest_dir"], "playback.lease")))

    def test_media_missing_and_bad_paths(self):
        get = self._media_server()
        self.assertEqual(get("/media/20261115-171313/cam2.mov")[0], 404)
        self.assertEqual(get("/media/../etc/passwd")[0], 404)
        self.assertEqual(get("/media/20261115-171313/../../x.mov")[0], 404)

    def test_media_serves_rendered_videos_only_from_edits(self):
        get = self._media_server()
        d = os.path.join(self.cfg["drive_mount"], "takes", "2026-11-15_20261115-171313", "edits", "song")
        os.makedirs(d)
        with open(os.path.join(d, "song-video1.mp4"), "wb") as f:
            f.write(b"mp4data")
        self.assertEqual(get("/media/20261115-171313/edits/song/song-video1.mp4")[2], b"mp4data")
        self.assertEqual(get("/media/20261115-171313/edits/../cam1.mov")[0], 404)
        self.assertEqual(get("/media/20261115-171313/take.json")[0], 404)
        self.assertEqual(get("/media/20261115-171313/edits/song/x.json")[0], 404)

    def test_colour_tables_are_listed_by_their_title_and_served(self):
        get = self._media_server()
        folder = os.path.join(self.cfg["state_dir"], "look-tables")
        os.makedirs(folder)
        with open(os.path.join(folder, "process.cube"), "w") as f:
            f.write('TITLE "Process"\nLUT_3D_SIZE 2\n' + "0 0 0\n" * 8)
        with open(os.path.join(folder, "untitled.cube"), "w") as f:
            f.write("LUT_3D_SIZE 2\n" + "0 0 0\n" * 8)
        with open(os.path.join(folder, "notes.txt"), "w") as f:
            f.write("not a table")
        code, _, body = get("/api/look-tables")
        self.assertEqual((code, json.loads(body)["tables"]),
                         (200, [{"id": "process", "name": "Process", "url": "/look-tables/process.cube"},
                                {"id": "untitled", "name": "untitled", "url": "/look-tables/untitled.cube"}]))
        code, headers, body = get("/look-tables/process.cube")
        self.assertEqual((code, headers["Content-Type"]), (200, "text/plain; charset=utf-8"))
        self.assertTrue(body.startswith(b'TITLE "Process"'))
        self.assertEqual(get("/look-tables/missing.cube")[0], 404)
        self.assertEqual(get("/look-tables/../notes.txt")[0], 404)

    def test_media_serves_a_videos_youtube_thumbnail(self):
        get = self._media_server()
        d = os.path.join(self.cfg["drive_mount"], "takes", "2026-11-15_20261115-171313", "edits", "song")
        os.makedirs(d)
        with open(os.path.join(d, "song-video1-thumbnail.jpg"), "wb") as f:
            f.write(b"jpegdata")
        code, h, body = get("/media/20261115-171313/edits/song/song-video1-thumbnail.jpg")
        self.assertEqual((code, h["Content-Type"], body), (200, "image/jpeg", b"jpegdata"))
        self.assertEqual(get("/media/20261115-171313/edits/song/other.jpg")[0], 404)    # thumbnails only

    def test_the_archive_shows_requests_ingest_hasnt_read_yet(self):
        # A story asked for while ingest renders the song's video (user, 2026-11-29: it showed nowhere).
        self.cfg["ingest_dir"] = os.path.join(self.cfg["state_dir"], "ingest")
        t = self.hub.rec()
        self.hub.stop()
        tid = t["take_id"]
        self.hub.audio.new_song(tid, "Song")
        os.makedirs(self.cfg["ingest_dir"], exist_ok=True)
        with open(os.path.join(self.cfg["ingest_dir"], "state.json"), "w") as f:
            json.dump({"renders": {"%s/song:edit" % tid: {"status": "rendering", "progress": 0.2, "version": 1},
                                   "%s/song:story" % tid: {"status": "done", "version": 1}}}, f)
        self.hub.ingest_command("render", take=tid, song="song", version=1, kind="story", youtube=False)
        self.hub.ingest_command("render", take=tid, song="song", version=1, kind="edit", youtube=True)
        self.hub.ingest_command("sync", take=tid, song="song", version=1)
        song = self.hub.ingest_state()["takes"][tid]["audio"]["songs"][0]
        self.assertEqual(song["story_render"]["status"], "queued")
        self.assertEqual(song["story_render"]["status_note"], hubd.UNREAD_NOTE)
        self.assertEqual(song["render"]["status"], "rendering")          # the running one keeps its progress
        self.assertEqual(song["render"]["progress"], 0.2)

    def test_a_videos_name_is_when_it_was_asked_for_until_it_gets_one(self):
        self.cfg["ingest_dir"] = os.path.join(self.cfg["state_dir"], "ingest")
        tid = self.hub.rec()["take_id"]
        self.hub.stop()
        self.hub.audio.new_song(tid, "Song")
        os.makedirs(self.cfg["ingest_dir"], exist_ok=True)

        def made(state=None):
            if state is not None:
                with open(os.path.join(self.cfg["ingest_dir"], "state.json"), "w") as f:
                    json.dump(state, f)
            song = self.hub.ingest_state()["takes"][tid]["audio"]["songs"][0]
            return [(v["key"], v["asked"], v["name"]) for v in song["jobs"] + song["videos"]]
        asked, checkpoint = "20261231-150605", "20261231-150604"
        self.hub.ingest_command("render", take=tid, song="song", version=1, kind="edit", checkpoint=checkpoint,
                                asked=asked)
        key = "video-" + asked
        self.assertEqual(made({}), [(key, asked, None)])                 # not even read by hub-ingest yet
        self.hub.audio.name_video(tid, "song", key, "Long intro")
        job = {"kind": "edit", "status": "rendering", "version": 1, "checkpoint": checkpoint, "asked": asked}
        for name in os.listdir(os.path.join(self.cfg["ingest_dir"], "commands")):
            os.remove(os.path.join(self.cfg["ingest_dir"], "commands", name))
        self.assertEqual(made({"renders": {"%s/song:edit:%s" % (tid, checkpoint): job}}), [(key, asked, "Long intro")])
        videos = [{"number": 1, "format": "video", "checkpoint": checkpoint},       # from before videos knew
                  {"number": 1, "format": "story", "asked": asked},
                  {"number": 2, "format": "video", "checkpoint": checkpoint, "asked": asked}]
        self.assertEqual(made({"videos": {tid: {"song": videos}}}),
                         [("video1", checkpoint, None), ("story-" + asked, asked, None), (key, asked, "Long intro")])

    def test_media_drive_not_mounted(self):
        get = self._media_server(mounted=False)
        orig = self.hub.media_file
        self.hub.media_file = lambda t, c: orig(t, c, wait_s=0.3)
        self.assertEqual(get("/media/20261115-171313/cam1.mov")[0], 503)

    def test_one_missed_poll_is_slow_not_offline(self):
        self.hub.poll_once()
        self.rig.offline.add("cam2")
        self.hub.poll_once()
        n = self.hub.snapshot()["nodes"]["cam2"]
        self.assertTrue(n["online"])
        self.assertTrue(n["slow"])
        self.rig.offline.discard("cam2")
        self.hub.poll_once()
        n = self.hub.snapshot()["nodes"]["cam2"]
        self.assertEqual((n["online"], n["slow"]), (True, False))

    def test_offline_after_three_missed_polls(self):
        self.hub.poll_once()
        self.rig.offline.add("cam2")
        for i in range(3):
            self.hub.poll_once()
            self.assertEqual(self.hub.snapshot()["nodes"]["cam2"]["online"], i < 2)

    def test_rec_keeps_a_camera_that_missed_one_poll(self):
        self.hub.poll_once()
        self.rig.offline.add("cam3")          # misses the poll REC makes...
        orig = self.rig.post

        def post(n, path, body=None, timeout=None):
            self.rig.offline.discard("cam3")  # ...but answers the arm request
            return orig(n, path, body, timeout)
        self.rig.post = post
        t = self.hub.rec()
        self.assertEqual(sorted(t["nodes"]), ["cam1", "cam2", "cam3", "cam4"])
        self.assertEqual(t["missing"], [])

    def test_kept_status_never_readopts_a_take(self):
        self.hub.rec()
        self.hub.poll_once()                  # every camera seen recording
        self.hub.stop()
        self.rig.offline.add("cam1")          # cam1's last kept status says "recording"
        self.hub.status["cam1"] = dict(self.hub.status["cam1"], mode="recording",
                                       take={"take_id": "x", "role": "server"})
        self.hub.poll_once()
        self.assertEqual(self.hub.snapshot()["state"], "idle")

    def test_hub_health_reads_sysfs(self):
        root = tempfile.mkdtemp()

        def put(rel, text):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w") as f:
                f.write(text)
        put("class/thermal/thermal_zone0/temp", "60050\n")
        put("class/hwmon/hwmon2/name", "pwmfan\n")
        put("class/hwmon/hwmon2/fan1_input", "2680\n")
        put("class/hwmon/hwmon0/name", "cpu_thermal\n")
        put("devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "2400000\n")
        h = hubd.hub_health(root, sysfs=root, vcgencmd="/nonexistent/vcgencmd")
        self.assertEqual((h["temp_c"], h["fan_rpm"], h["cpu_mhz"], h["throttled"]), (60.0, 2680, 2400, None))
        self.assertIsNotNone(h["free_gb"])
        empty = hubd.hub_health(root, sysfs=os.path.join(root, "missing"), vcgencmd="/nonexistent/vcgencmd")
        self.assertIsNone(empty["temp_c"])

    def test_ingest_list_includes_takes_only_on_cameras(self):
        self.cfg["ingest_dir"] = os.path.join(self.cfg["state_dir"], "ingest")
        os.makedirs(self.cfg["ingest_dir"])
        with open(os.path.join(self.cfg["ingest_dir"], "state.json"), "w") as f:
            json.dump({"status": "waiting", "takes": {"20261115-100000": {"cam1": {"done": ["pulled"]}}}}, f)
        t = self.hub.rec()
        self.hub.stop()
        st = self.hub.ingest_state()
        self.assertEqual(st["takes"]["20261115-100000"]["cam1"]["done"], ["pulled"])
        rec = st["takes"][t["take_id"]]
        self.assertEqual(sorted(rec), ["recorded"])              # no ingest steps yet
        self.assertEqual(sorted(rec["recorded"]["cameras"]), ["cam1", "cam2", "cam3", "cam4"])
        self.assertEqual(rec["recorded"]["length_s"], 30.0)
        self.assertEqual(rec["recorded"]["cameras"]["cam1"]["frames"], 900)
        self.assertEqual(rec["recorded"]["problems"], [])

    def test_ingest_list_flags_a_take_that_was_not_clean(self):
        self.cfg["ingest_dir"] = os.path.join(self.cfg["state_dir"], "ingest")
        self.hub.append_log({"take_id": "20261115-120000", "all_clean": False, "errors": {"cam3": "stop timed out"},
                             "sync_warnings": ["cam2 started 2 ms late"],
                             "cameras": {"cam1": {"frames": 10, "exit_code": 0},
                                         "cam3": {"frames": 9, "exit_code": -6}}})
        p = self.hub.ingest_state()["takes"]["20261115-120000"]["recorded"]["problems"]
        self.assertEqual(p, ["cam2 started 2 ms late", "cam3: stop timed out", "cam3 exited with code -6"])

    def test_snapshot_shows_problems(self):
        self.rig.offline.add("cam4")
        self.hub.poll_once()
        snap = self.hub.snapshot()
        self.assertFalse(snap["nodes"]["cam4"]["online"])
        self.assertEqual(snap["nodes"]["cam4"]["problems"], ["cam4 offline"])
        self.assertEqual(snap["nodes"]["cam1"]["problems"], [])

    def test_a_still_being_taken_is_no_problem_on_the_page_but_rec_stays_strict(self):
        status = dict(self.rig.st["cam2"], mode="snapshot")
        self.assertEqual([p for p in hubd.arm_problems("cam2", status, self.hub.cfg["checks"], still_is_idle=True)
                          if "snapshot" in p], [])
        self.assertIn("cam2 is snapshot", hubd.arm_problems("cam2", status, self.hub.cfg["checks"]))


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.cfg = hubd.load_config(None)
        self.cfg.update(state_dir=tempfile.mkdtemp(), client_head_start_s=0, sync_timeout_s=1)
        self.rig = FakeRig(self.cfg["nodes"])
        self.hub = hubd.Hub(self.cfg, nodes=self.rig, sleep=lambda s: None, mic=WorkingMic())
        self.hub.poll_once()

    def test_snapshot_uses_hub_settings_and_overrides(self):
        self.hub.set_camera_settings("cam2", {"lens_position": 0.8})
        jpg, info = self.hub.snap("cam2")
        self.assertIn(b'"lens_position": 0.8', jpg)
        self.assertEqual((info["source"], info["settings"]), ("still", {"lens_position": 0.8}))
        jpg, _ = self.hub.snap("cam2", {"lens_position": 1.4})
        self.assertIn(b'"lens_position": 1.4', jpg)
        self.assertEqual(self.hub.cam_settings["cam2"], {"lens_position": 0.8})   # a try isn't saved

    def test_settings_validated_persisted_and_sent_at_arm(self):
        for bad in ({"lens_position": 99}, {"gain": 99}, {"shutter_us": 1}, {"awb_gains": [1.0]}):
            with self.assertRaises(ValueError):
                self.hub.set_camera_settings("cam1", bad)
        with self.assertRaises(ValueError):
            self.hub.set_camera_settings("cam9", {"lens_position": 1})
        self.hub.set_camera_settings("cam1", {"lens_position": 0.5})
        again = hubd.Hub(self.cfg, nodes=self.rig, sleep=lambda s: None, mic=WorkingMic())
        self.assertEqual(again.cam_settings, {"cam1": {"lens_position": 0.5}})
        self.hub.rec()
        arms = {n: b for n, p, b in self.rig.bodies if p == "/take/arm"}
        self.assertEqual(arms["cam1"]["settings"], {"lens_position": 0.5})
        self.assertNotIn("settings", arms["cam2"])
        with self.assertRaises(hubd.Refused):
            self.hub.snap("cam1")                      # never during a take
        self.hub.stop()

    def test_offline_and_unknown_cameras(self):
        with self.assertRaises(ValueError):
            self.hub.snap("cam9")
        self.rig.offline.add("cam3")
        for _ in range(3):
            self.hub.poll_once()
        with self.assertRaises(hubd.Refused):
            self.hub.snap("cam3")

    def test_rec_waits_for_a_snapshot_in_flight(self):
        self.hub.snaps_in_flight = 1
        threading.Timer(0.2, lambda: setattr(self.hub, "snaps_in_flight", 0)).start()
        t0 = __import__("time").monotonic()
        self.hub.rec()
        self.assertGreater(__import__("time").monotonic() - t0, 0.15)
        self.hub.stop()

    def test_no_new_stills_while_rec_or_live_takes_the_cameras(self):
        with self.hub.holding_cameras():
            with self.assertRaises(hubd.Refused):
                self.hub.still("cam1")
        self.hub.still("cam1")                     # free again afterwards

    def test_the_picture_is_the_same_for_every_pi(self):
        """One gain and colour gains for all the Pis, set by eye (docs/colour.md); focus stays each camera's."""
        self.hub.set_camera_settings("cam2", {"lens_position": 1.5, "gain": 3.0})
        self.hub.set_picture({"gain": 8.0, "awb_gains": [1.4, 2.9]})
        for cam in self.cfg["nodes"]:
            self.assertEqual(self.hub.cam_settings[cam]["gain"], 8.0)
            self.assertEqual(self.hub.cam_settings[cam]["awb_gains"], [1.4, 2.9])
        self.assertEqual(self.hub.cam_settings["cam2"]["lens_position"], 1.5)
        with open(self.hub.cam_settings_path) as f:
            self.assertEqual(json.load(f)["cam1"]["gain"], 8.0)

    def test_a_bad_picture_changes_nothing(self):
        self.hub.set_picture({"gain": 8.0})
        for body in ({"gain": 99}, {"awb_gains": [1.0]}, {"lens_position": 1.0}, {}):
            with self.assertRaises(ValueError):
                self.hub.set_picture(body)
        self.assertEqual({s["gain"] for s in self.hub.cam_settings.values()}, {8.0})

    def test_the_picture_stays_fixed_during_a_take(self):
        self.hub.state = "recording"
        with self.assertRaises(hubd.Refused):
            self.hub.set_picture({"gain": 4.0})

    def test_phones_get_the_rigs_shutter(self):
        """A tripod phone locks its exposure for a take at the Pis' shutter (docs/colour.md)."""
        body = {"device": "phone-pp01", "page": "abcdefgh1", "state": "ready"}
        self.assertEqual(self.hub.phone_poll(body)["shutter_us"], 30000)      # the default
        self.cfg["phone_shutter_us"] = 20000
        self.assertEqual(self.hub.phone_poll(body)["shutter_us"], 20000)
        self.assertNotIn("picture", self.hub.phone_poll(body))

    def test_phone_stills(self):
        ph = self.hub.phones
        body = {"device": "phone-pp01", "page": "abcdefgh1", "state": "ready"}
        self.assertFalse(self.hub.phone_poll(body)["snap"])
        ph.want_snaps()
        self.assertTrue(self.hub.phone_poll(body)["snap"])
        with self.assertRaises(ValueError):
            ph.put_snap("phone-pp01", b"not a jpeg")
        ph.put_snap("phone-pp01", b"\xff\xd8x")
        self.assertFalse(self.hub.phone_poll(body)["snap"])     # got it: don't ask again
        self.assertEqual(ph.get_snap("phone-pp01")[0], b"\xff\xd8x")


class SyncRequestTest(unittest.TestCase):
    def test_finished_upload_queues_a_sync(self):
        cfg = hubd.load_config(None)
        tmp = tempfile.mkdtemp()
        cfg.update(state_dir=tmp, ingest_dir=os.path.join(tmp, "ingest"), client_head_start_s=0, sync_timeout_s=1)
        hub = hubd.Hub(cfg, nodes=FakeRig(cfg["nodes"]), sleep=lambda s: None, mic=WorkingMic())
        hub.audio.version_info = lambda t, s, v: {"complete": True}
        hub.request_sync("20261116-185403", "track-1", 1)
        d = os.path.join(tmp, "ingest", "commands")
        cmds = [json.load(open(os.path.join(d, n))) for n in os.listdir(d)]
        self.assertEqual(cmds, [{"cmd": "sync", "take": "20261116-185403", "song": "track-1", "version": 1}])
        hub.audio.version_info = lambda t, s, v: {"complete": False}
        with self.assertRaises(ValueError):
            hub.request_sync("20261116-185403", "track-1", 2)


class YouTubeTest(unittest.TestCase):
    """The editor's YouTube channel for the song: only a channel the hub is signed in to.

    The upload's progress (and its channel) comes back with the render's.
    """

    def setUp(self):
        cfg = hubd.load_config(None)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.channels = os.path.join(self.tmp, "youtube", "channels")
        self.spool = os.path.join(self.tmp, "youtube", "uploads")
        cfg.update(state_dir=self.tmp, ingest_dir=os.path.join(self.tmp, "ingest"), client_head_start_s=0,
                   sync_timeout_s=1, youtube_channels_dir=self.channels, youtube_spool_dir=self.spool)
        self.hub = hubd.Hub(cfg, nodes=FakeRig(cfg["nodes"]), sleep=lambda s: None, mic=WorkingMic())
        self.hub.audio.list = lambda t: {"songs": [{"id": "track-1", "name": "Blue in Green", "versions": [
            {"version": 1, "complete": True, "duration_s": 60.0, "filename": "mix.wav"}]}]}
        self.hub.editor.working_copy_path = lambda t, s, v=1: os.path.join(self.tmp, "edit.json")
        self.change_the_edit()

    def change_the_edit(self, start_s=0):
        with open(os.path.join(self.tmp, "edit.json"), "w") as f:
            json.dump({"cuts": [{"at_ns": 0, "camera": "cam1"}], "range_ns": [0, 60_000_000_000],
                       "trim_ns": [start_s * 1_000_000_000, 60_000_000_000]}, f)

    def commands(self):
        d = os.path.join(self.tmp, "ingest", "commands")
        return [json.load(open(os.path.join(d, n))) for n in sorted(os.listdir(d))]

    def sign_in(self, channel="brockley-live", name="Brockley Live"):
        os.makedirs(self.channels, exist_ok=True)
        with open(os.path.join(self.channels, channel + ".json"), "w") as f:
            json.dump({"name": name, "client_id": "a", "client_secret": "b", "refresh_token": "c"}, f)

    def test_only_to_a_channel_the_hub_is_signed_in_to(self):
        self.assertEqual(self.hub.youtube_status(),
                         {"signed_in": False, "channels": [], "default_channel": "brockley-live"})
        self.hub.request_edit_render("20261117-201741", "track-1", youtube_channel="brockley-live")
        self.sign_in()
        self.sign_in("yonks", "YONKS")
        self.assertEqual(self.hub.youtube_status()["channels"],
                         [{"id": "brockley-live", "name": "Brockley Live"}, {"id": "yonks", "name": "YONKS"}])
        for start_s, channel in ((1, "yonks"), (2, None), (3, "not-signed-in")):
            self.change_the_edit(start_s)
            self.hub.request_edit_render("20261117-201741", "track-1", youtube_channel=channel)
        self.assertEqual([(c["youtube"], c["youtube_channel"], c["song_name"]) for c in self.commands()],
                         [(False, None, "Blue in Green"), (True, "yonks", "Blue in Green"),
                          (False, None, "Blue in Green"), (False, None, "Blue in Green")])
        with self.assertRaises(ValueError):
            self.hub.request_edit_render("20261117-201741", "track-1", youtube_channel="../credentials")

    def test_a_story_is_its_own_render_and_never_uploaded(self):
        self.sign_in()
        self.hub.request_edit_render("20261117-201741", "track-1", youtube_channel="brockley-live", kind="story")
        self.assertEqual([(c["kind"], c["youtube"]) for c in self.commands()], [("story", False)])
        with self.assertRaises(ValueError):
            self.hub.request_edit_render("20261117-201741", "track-1", kind="reel")
        for name in os.listdir(os.path.join(self.tmp, "ingest", "commands")):   # read and removed, as hub-ingest does
            os.remove(os.path.join(self.tmp, "ingest", "commands", name))
        os.makedirs(os.path.join(self.tmp, "ingest"), exist_ok=True)
        with open(os.path.join(self.tmp, "ingest", "state.json"), "w") as f:
            json.dump({"renders": {"20261117-201741/track-1:edit": {"status": "done", "video_number": 4},
                                   "20261117-201741/track-1:story": {"status": "rendering", "progress": 0.5}}}, f)
        self.assertEqual(self.hub.edit_render_status("20261117-201741", "track-1", "story")["status"], "rendering")
        self.assertEqual(self.hub.edit_render_status("20261117-201741", "track-1")["video_number"], 4)
        song = {"id": "track-1", "render": None, "videos": [{"number": 1, "format": "story"}]}
        self.hub.add_youtube("20261117-201741", song, {})
        self.assertIsNone(song["videos"][0]["youtube"])

    def test_a_render_ingest_hasnt_read_yet_shows_as_waiting(self):
        self.sign_in()
        self.assertIsNone(self.hub.edit_render_status("20261117-201741", "track-1").get("status"))
        self.sign_in("yonks", "YONKS")
        self.hub.request_edit_render("20261117-201741", "track-1", youtube_channel="yonks")
        status = self.hub.edit_render_status("20261117-201741", "track-1")
        self.assertEqual((status["status"], status["youtube"], status["youtube_channel"]), ("queued", True, "YONKS"))
        self.assertIsNone(self.hub.edit_render_status("20261117-201741", "track-1", "story").get("status"))
        os.makedirs(os.path.join(self.tmp, "ingest"), exist_ok=True)      # ingest read it and queued the job
        for name in os.listdir(os.path.join(self.tmp, "ingest", "commands")):
            os.remove(os.path.join(self.tmp, "ingest", "commands", name))
        with open(os.path.join(self.tmp, "ingest", "state.json"), "w") as f:
            json.dump({"renders": {"20261117-201741/track-1:edit": {"status": "rendering", "progress": 0.1,
                                                                    "queued_at": time.time()}}}, f)
        self.assertEqual(self.hub.edit_render_status("20261117-201741", "track-1")["status"], "rendering")

    def test_several_of_one_songs_videos_wait_in_the_queue(self):
        # A series of clips from one song (user, 2026-12-31): change the start, ask, and so on.
        take, song = "20261117-201741", "track-1"
        asked = []
        for start_s in (0, 20, 40):
            self.change_the_edit(start_s)
            asked.append(self.hub.request_edit_render(take, song)["checkpoint"]["id"])
        self.assertTrue(self.hub.request_edit_render(take, song)["already"])      # nothing changed: not twice
        self.assertFalse(self.hub.request_edit_render(take, song, kind="story").get("already"))
        self.assertEqual([(c["kind"], c["checkpoint"]) for c in self.commands()],
                         [("edit", asked[0]), ("edit", asked[1]), ("edit", asked[2]), ("story", asked[2])])
        status = self.hub.edit_render_status(take, song)
        self.assertEqual((status["status"], status["checkpoint"], status["waiting"]), ("queued", asked[0], 2))
        with open(os.path.join(self.tmp, "ingest", "state.json"), "w") as f:      # ingest has read the first
            json.dump({"renders": {"%s/%s:edit:%s" % (take, song, asked[0]): {
                "status": "rendering", "progress": 0.5, "checkpoint": asked[0], "queued_at": 1.0}},
                "videos": {take: {song: [{"number": 1, "format": "video", "file": "a.mp4", "checkpoint": asked[1]}]}}},
                      f)
        status = self.hub.edit_render_status(take, song)
        self.assertEqual((status["status"], status["progress"], status["waiting"]), ("rendering", 0.5, 2))
        listed = {c["id"]: c for c in self.hub.checkpoint_list(take, song)["checkpoints"]}
        self.assertEqual([listed[i]["start_s"] for i in asked], [0, 20, 40])
        self.assertTrue(listed[asked[0]]["rendering"])
        self.assertEqual(listed[asked[1]]["videos"], [{"format": "video", "number": 1, "file": "a.mp4"}])

    def test_the_takes_name_goes_with_the_render(self):
        self.hub.request_edit_render("20261117-201741", "track-1")
        self.hub.names.set("takes", "20261117-201741", "Sunday jam")
        self.change_the_edit(1)
        self.hub.request_edit_render("20261117-201741", "track-1")
        self.assertEqual([c["take_name"] for c in self.commands()], [None, "Sunday jam"])
        self.assertEqual(self.hub.snapshot()["names"]["takes"], {"20261117-201741": "Sunday jam"})

    def test_the_upload_comes_back_with_the_render(self):
        os.makedirs(os.path.join(self.tmp, "ingest"))
        with open(os.path.join(self.tmp, "ingest", "state.json"), "w") as f:
            json.dump({"renders": {"20261117-201741/track-1:edit": {
                "status": "done", "video_number": 2, "youtube": True, "upload": "20261117-201741_track-1_video2"}}}, f)
        self.assertIsNone(self.hub.edit_render_status("20261117-201741", "track-1")["upload"])
        os.makedirs(self.spool)
        with open(os.path.join(self.spool, "20261117-201741_track-1_video2.json"), "w") as f:
            json.dump({"status": "uploading", "progress": 0.4, "session_uri": "secret-ish", "video_number": 2}, f)
        upload = self.hub.edit_render_status("20261117-201741", "track-1")["upload"]
        self.assertEqual((upload["status"], upload["progress"]), ("uploading", 0.4))
        self.assertEqual(upload["channel"], "brockley-live")      # a record from before channels, not signed in here
        self.assertNotIn("session_uri", upload)                    # the page doesn't need YouTube's session

    def test_the_archive_shows_the_upload_as_a_step_and_links_finished_videos(self):
        self.sign_in("yonks", "YONKS")
        os.makedirs(self.spool)
        for number, status in ((1, "done"), (2, "uploading")):
            with open(os.path.join(self.spool, "20261117-201741_track-1_video%d.json" % number), "w") as f:
                json.dump({"status": status, "progress": 0.5, "session_uri": "x", "channel": "yonks",
                           "studio_url": "https://studio.youtube.com/video/abc/edit" if status == "done" else None}, f)
        song = {"id": "track-1", "render": {"status": "done"}, "videos": [{"number": 1}, {"number": 2}]}
        self.hub.add_youtube("20261117-201741", song, {"status": "done", "youtube": True, "youtube_channel": "yonks",
                                                       "upload": "20261117-201741_track-1_video2"})
        self.assertTrue(song["render"]["youtube"])
        self.assertEqual((song["render"]["youtube_channel"], song["videos"][0]["youtube"]["channel"]),
                         ("YONKS", "YONKS"))
        self.assertEqual((song["render"]["upload"]["status"], song["render"]["upload"]["progress"]), ("uploading", 0.5))
        self.assertEqual(song["videos"][0]["youtube"]["studio_url"], "https://studio.youtube.com/video/abc/edit")
        self.assertNotIn("session_uri", song["videos"][1]["youtube"])
        quiet = {"id": "track-2", "render": None, "videos": [{"number": 1}]}
        self.hub.add_youtube("20261117-201741", quiet, {})
        self.assertIsNone(quiet["render"])
        self.assertIsNone(quiet["videos"][0]["youtube"])


class DriveViewTest(unittest.TestCase):
    """The take list fitted to the STUDIO drive (docs/design.md, "The drive is the record")."""

    def takes(self):
        return {"20261117-010000": {"complete": True, "drive_id": "STICK"},
                "20261117-020000": {"complete": True, "drive_id": "SSD"},
                "20261117-030000": {"cam1": {"done": ["pulled"]}}}          # in flight

    def test_takes_on_another_drive_become_a_count(self):
        takes = self.takes()
        view = hubd.drive_view(takes, {"drive_id": "SSD", "present": True})
        self.assertEqual(sorted(takes), ["20261117-020000", "20261117-030000"])
        self.assertEqual(view, {"drive_id": "SSD", "present": True, "other_drive_takes": 1})
        self.assertNotIn("drive_absent", takes["20261117-020000"])

    def test_with_the_drive_out_its_takes_are_greyed(self):
        takes = self.takes()
        view = hubd.drive_view(takes, {"drive_id": "SSD", "present": False})
        self.assertFalse(view["present"])
        self.assertTrue(takes["20261117-020000"]["drive_absent"])
        self.assertNotIn("drive_absent", takes["20261117-030000"])      # in flight: still on the cameras

    def test_no_index_yet_lists_everything(self):
        takes = self.takes()
        self.assertEqual(hubd.drive_view(takes, {})["other_drive_takes"], 0)
        self.assertEqual(len(takes), 3)


class DeleteTakeTest(unittest.TestCase):
    """The archive's "delete take": hubd checks, hub-ingest deletes (ingest.run_deletes)."""

    TAKE = "20261119-201500"

    def setUp(self):
        cfg = hubd.load_config(None)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cfg.update(state_dir=self.tmp, ingest_dir=os.path.join(self.tmp, "ingest"), client_head_start_s=0,
                   sync_timeout_s=1, youtube_spool_dir=os.path.join(self.tmp, "uploads"))
        self.hub = hubd.Hub(cfg, nodes=FakeRig(cfg["nodes"]), sleep=lambda s: None, mic=WorkingMic())
        self.state = {"takes": {self.TAKE: {"complete": True, "drive_id": "SSD", "cam1": {"done": ["marked"]}}},
                      "drive_index": {"drive_id": "SSD", "present": True, "takes": {self.TAKE: {}}}}
        self.write_state()

    def write_state(self):
        os.makedirs(self.hub.cfg["ingest_dir"], exist_ok=True)
        with open(os.path.join(self.hub.cfg["ingest_dir"], "state.json"), "w") as f:
            json.dump(self.state, f)

    def test_a_finished_take_on_the_drive_is_handed_to_ingest_and_shows_as_deleting(self):
        self.hub.names.set("takes", self.TAKE, "Sunday jam")
        self.assertEqual(self.hub.request_delete_take(self.TAKE), {"take": self.TAKE, "queued": "delete_take"})
        self.assertTrue(self.hub.ingest_state()["takes"][self.TAKE]["deleting"])
        self.assertEqual(self.hub.snapshot()["names"]["takes"], {})

    def refused(self):
        with self.assertRaises(hubd.Refused) as cm:
            self.hub.request_delete_take(self.TAKE)
        return cm.exception.reasons

    def test_refused_while_anything_runs_for_it(self):
        self.state["renders"] = {self.TAKE + "/track-1:edit": {"status": "rendering"},
                                 "20261118-100000/track-1:edit": {"status": "rendering"}}       # another take's
        self.state["syncs"] = {self.TAKE + "/track-1/v1": {"status": "synced"}}
        self.write_state()
        os.makedirs(self.hub.cfg["youtube_spool_dir"])
        with open(os.path.join(self.hub.cfg["youtube_spool_dir"], self.TAKE + "_track-1_video1.json"), "w") as f:
            json.dump({"status": "uploading"}, f)
        self.assertEqual(self.refused(), ["a video is being made", "a video is still uploading to YouTube"])

    def test_an_edit_is_deleted_by_itself_unless_something_runs_for_it(self):
        for name in ("Track 1", "Track 1 2"):
            self.hub.audio.new_song(self.TAKE, name)
        self.state["renders"] = {self.TAKE + "/track-1:edit:x": {"status": "queued"}}
        self.write_state()
        with self.assertRaises(hubd.Refused) as cm:
            self.hub.request_delete_song(self.TAKE, "track-1")
        self.assertEqual(cm.exception.reasons, ["a video is being made"])
        self.hub.request_delete_song(self.TAKE, "track-1-2")                    # the other one's render is no reason
        self.assertEqual([s["id"] for s in self.hub.audio.list(self.TAKE)["songs"]], ["track-1"])
        # its id is never used again
        self.assertEqual(self.hub.audio.new_song(self.TAKE, "Track 1 2")["id"], "track-1-2-2")
        self.state["renders"], self.state["drive_index"]["present"] = {}, False
        self.write_state()
        with self.assertRaises(hubd.Refused) as cm:
            self.hub.request_delete_song(self.TAKE, "track-1")
        self.assertEqual(cm.exception.reasons, ["its drive isn't plugged in"])

    def test_refused_for_takes_in_flight_or_on_another_drive(self):
        self.state["takes"][self.TAKE]["complete"] = False
        self.state["takes"][self.TAKE]["cam1"] = {"done": ["pulled"], "step": "checked"}
        self.write_state()
        self.assertIn("ingest is working on it", self.refused()[0])
        self.state["takes"][self.TAKE]["complete"] = True
        self.state["takes"][self.TAKE]["cam1"] = {"done": ["marked"]}
        self.state["drive_index"]["present"] = False
        self.write_state()
        self.assertEqual(self.refused(), ["its drive isn't plugged in"])
        with self.assertRaises(ValueError):
            self.hub.request_delete_take("../etc")

    def test_a_failed_take_can_be_deleted_without_the_drive(self):
        """Ingest gave up on every camera (20261117-193321): the drive isn't needed.

        There is nothing on it; hub-ingest also deletes the copies on the cameras.
        """
        self.state = {"takes": {self.TAKE: {"cam1": {"done": ["pulled", "checked", "conformed"], "step": None,
                                                     "gave_up": True, "error": "gave up after 3 tries"}}},
                      "drive_index": {"drive_id": "SSD", "present": False, "takes": {}}}
        self.write_state()
        self.assertEqual(self.hub.request_delete_take(self.TAKE), {"take": self.TAKE, "queued": "delete_take"})
        self.state["takes"][self.TAKE]["cam1"]["done"].append("written")      # part of it on the drive
        self.write_state()
        self.assertEqual(self.refused(), ["its drive isn't plugged in"])


class StaticTypesTest(unittest.TestCase):
    def test_every_shared_vendor_file_has_a_type(self):
        """The hub serves only the types it knows.

        A font of a new kind (2026-11-21: .otf) was a 404, and the editor's preview fell back to
        Times.
        """
        folder = os.path.join(os.path.dirname(HERE), "static", "shared", "vendor")
        for root, _, files in os.walk(folder):
            for name in files:
                if name.startswith("."):
                    continue
                self.assertIn(os.path.splitext(name)[1].lower(), hubd.STATIC_TYPES, os.path.join(root, name))


if __name__ == "__main__":
    unittest.main()
