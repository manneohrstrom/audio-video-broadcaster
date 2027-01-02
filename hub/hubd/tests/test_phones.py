"""Phones as cameras (phones.py): polls, uploads in pieces, finishing and rejoining."""
import io
import json
import os
import sys
import tempfile
import unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hubd  # noqa: E402
from working_mic import WorkingMic  # noqa: E402
import phones  # noqa: E402
from test_hubd import FakeRig  # noqa: E402

T0 = 1_794_779_424_000_000_000          # hub ns at page perf 0


def clock_samples(n=10, rtt=8.0):
    return [{"perf_ms": 5000.0 + 1000 * k, "hub_ns": T0 + (5000 + 1000 * k) * 1_000_000, "rtt_ms": rtt + k % 3}
            for k in range(n)]


def chunks(ph, take, part, n=3, per=60, drop_at=None, cam_offset_ms=-800_000.0, delivery_ms=4.0):
    """Upload n chunks; frame i captured at perf 6000 + i*33.333 ms."""
    i = 0
    for s in range(n):
        fr = []
        for _ in range(per):
            if drop_at is not None and i == drop_at:
                i += 2                                   # two frames lost
            cap = 6000 + i * 1000 / 30
            fr.append({"ts_us": round((cap + cam_offset_ms) * 1000), "arr_ms": cap + delivery_ms, "key": not fr})
            i += 1
        h = b"\x00\x00\x00\x01" + bytes([s]) * 50
        ph.put_chunk(take, part, s, "h264", io.BytesIO(h).read, len(h))
        j = json.dumps({"frames": fr}).encode()
        ph.put_chunk(take, part, s, "json", io.BytesIO(j).read, len(j))


class PhonesTest(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        cfg = hubd.load_config(None)
        cfg.update(state_dir=tempfile.mkdtemp())
        self.cfg = cfg
        self.ph = phones.Phones(cfg, clock=lambda: self.now[0])
        self.rig = {"state": "idle", "take_id": None}

    def poll(self, name="phone-aaaa", page="pageAAAAAAAA", **st):
        return self.ph.poll(dict({"device": name, "page": page, "state": "ready"}, **st), self.rig)

    def test_a_phone_with_an_older_page_is_pointed_out(self):
        path = os.path.join(tempfile.mkdtemp(), "phone.html")
        with open(path, "w") as f:
            f.write('const CODE = "__PAGE_CODE__";')
        page = self.ph.page = phones.PhonePage(path)
        self.assertEqual(page.html().decode(), 'const CODE = "%s";' % page.code())

        def old():
            phone = self.ph.snapshot(None)["phone-aaaa"]
            self.assertEqual(phone["old_page"], any("older version" in p for p in phone["problems"]))
            return phone["old_page"]
        self.poll()                                     # a page from before they told their code
        self.assertTrue(old())
        self.poll(code=page.code())
        self.assertFalse(old())
        with open(path, "a") as f:                      # a new page, without a restart of hubd
            f.write("// new")
        self.assertTrue(old())
        self.poll(code=page.code())
        self.assertFalse(old())
        self.now[0] += 30                               # gone: nothing to reload
        self.assertFalse(self.ph.snapshot(None)["phone-aaaa"]["old_page"])

    def test_an_older_tripod_page_is_refreshed_when_nothing_is_going_on(self):
        code = self.ph.page.code()
        tripod = {"mode": "tripod", "code": "older"}
        self.assertFalse(self.poll(mode="handheld", code="older")["reload"])   # it would need a tap to start again
        for busy in ({"state": "recording"}, {"state": "live", "on_air": True}, {"queue": 2}, {"sending": {"left": 1, "total": 3}}):
            self.assertFalse(self.poll(**dict(tripod, **busy))["reload"], busy)
        for rig in ({"state": "recording", "take_id": "20261115-120000"}, {"state": "idle", "take_id": None, "live": True}):
            self.rig = rig
            self.assertFalse(self.poll(**tripod)["reload"], rig)
        self.rig = {"state": "idle", "take_id": None, "live": False}
        self.assertTrue(self.poll(**tripod)["reload"])
        self.assertFalse(self.poll(page="pageBBBBBBBB", **tripod)["reload"])   # still old: not round and round
        self.now[0] += phones.UPDATE_RETRY_S
        self.assertTrue(self.poll(page="pageBBBBBBBB", **tripod)["reload"])
        self.now[0] += phones.UPDATE_RETRY_S
        self.assertFalse(self.poll(page="pageCCCCCCCC", mode="tripod", code=code)["reload"])

    def test_the_real_page_has_a_place_for_its_code(self):
        page = phones.PhonePage(os.path.join(self.cfg["static_dir"], "phone.html"))
        self.assertIn(('const CODE = "%s";' % page.code()).encode(), page.html())
        self.assertNotIn(page.MARK, page.html())

    def test_how_far_a_recording_kept_on_the_phone_has_come(self):
        take = "20261116-100000"
        # recorded on air: nothing sent yet
        self.ph.finish(take, "phone-aaaa", {"clock": clock_samples(), "chunks": 4})
        self.poll(state="live", on_air=True)
        self.assertEqual(self.ph.sending(take, "phone-aaaa"), {"sent": 0, "stuck": False, "held": True, "lost": False,
                                                                "hub_bytes": 0, "phone_bytes": None})
        chunks(self.ph, take, "phone-aaaa", n=3)
        self.poll()
        self.assertEqual(self.ph.sending(take, "phone-aaaa"),
                         {"sent": 75, "stuck": False, "held": False, "lost": False,
                          "hub_bytes": 162, "phone_bytes": 54})
        self.poll(leftovers_checked=True, sending={"left": 1, "total": 4})
        self.assertFalse(self.ph.sending(take, "phone-aaaa")["lost"])
        self.poll(leftovers_checked=True, sending=None)
        self.assertTrue(self.ph.sending(take, "phone-aaaa")["lost"])
        self.now[0] += 60
        self.assertTrue(self.ph.sending(take, "phone-aaaa")["stuck"])

    def test_finish_stages_the_pieces_for_ingest(self):
        """The hub checks every piece is there and answers at once; ingest joins them (phone_join.py)."""
        chunks(self.ph, "20261116-100000", "phone1", drop_at=100)
        man = self.ph.finish("20261116-100000", "phone1", {"clock": clock_samples(), "chunks": 3,
                                                           "info": {"model": "Pixel 3"}})
        self.assertEqual((man["complete"], man["joined"], man["frames"], man["dropped_frames"]), (True, False, 180, 2))
        self.assertEqual((man["chunks"], man["capture_delay_ms"], man["mount"]), (3, 40.0, "tripod"))
        d = self.ph.take_dir("20261116-100000", "phone1")
        self.assertEqual(sorted(os.listdir(d)), ["chunks", "finish.json", "manifest.json"])   # nothing joined
        with open(os.path.join(d, "finish.json")) as f:
            self.assertEqual(json.load(f)["capture_delay_ms"], 40.0)          # for ingest's timing
        self.assertEqual(self.ph.manifest("20261116-100000", "phone1"), man)
        self.assertEqual(self.ph.finish("20261116-100000", "phone1", {}), man)   # a retry from the phone
        self.assertTrue(self.ph.have("20261116-100000", "phone1")["complete"])   # the phone won't resend
        self.assertTrue(self.ph.put_chunk("20261116-100000", "phone1", 0, "h264", None, 10)["already_complete"])

    def test_the_manifest_records_the_page_the_phone_was_on(self):
        self.poll(name="phone-k7q2", mode="handheld")                     # /phone: a handheld phone
        for part in ("phone-k7q2", "phone-k7q2-part2"):                    # a second part after a reload too
            chunks(self.ph, "20261116-100000", part)
            man = self.ph.finish("20261116-100000", part, {"clock": clock_samples(), "chunks": 3})
            self.assertEqual(man["mount"], "handheld")

    def test_delay_per_model(self):
        self.assertEqual(phones.capture_delay_ms({"default": 40, "Pixel 9": 25}, "Pixel 9"), 25)
        self.assertEqual(phones.capture_delay_ms({"default": 40}, None), 40)

    def test_missing_chunks_keep_the_rest_until_complete(self):
        chunks(self.ph, "20261116-100000", "phone1", n=3)
        os.remove(os.path.join(self.ph.take_dir("20261116-100000", "phone1"), "chunks", "000001.json"))
        man = self.ph.finish("20261116-100000", "phone1", {"clock": clock_samples(), "chunks": 3})
        self.assertFalse(man["complete"])
        self.assertEqual(man["missing_chunks"], [1])
        self.assertEqual(self.ph.have("20261116-100000", "phone1"), {"have": [0, 2], "complete": False})
        chunks(self.ph, "20261116-100000", "phone1", n=3)                    # the phone resends
        self.assertTrue(self.ph.finish("20261116-100000", "phone1",
                                       {"clock": clock_samples(), "chunks": 3})["complete"])

    def test_pieces_the_phone_lost_dont_hold_the_take_back(self):
        """A phone that couldn't read pieces back finishes without them.

        (Chrome's blob storage ran out, 2026-12-07) The take is complete, the hole is a gap in the
        frame times.
        """
        chunks(self.ph, "20261116-100000", "phone1", n=4)
        cdir = os.path.join(self.ph.take_dir("20261116-100000", "phone1"), "chunks")
        for n in ("000001.json", "000001.h264", "000003.json", "000003.h264"):
            os.remove(os.path.join(cdir, n))
        man = self.ph.finish("20261116-100000", "phone1", {"clock": clock_samples(), "chunks": 4, "lost": [1]})
        self.assertEqual((man["complete"], man["missing_chunks"]), (False, [3]))   # 3 isn't given up: still wanted
        man = self.ph.finish("20261116-100000", "phone1", {"clock": clock_samples(), "chunks": 4,
                                                           "lost": [1, 3, "x", -1, True]})
        self.assertEqual((man["complete"], man["chunks"], man["lost_chunks"]), (True, 2, [1, 3]))
        self.assertEqual((man["frames"], man["dropped_frames"]), (120, 60))        # chunk 1's 60 frames are a gap

    def test_bad_input(self):
        for take, part in (("../x", "phone1"), ("20261116-100000", "cam1"), ("20261116-100000", "phone1/..")):
            with self.assertRaises(phones.PhoneError):
                self.ph.take_dir(take, part)
        with self.assertRaises(phones.PhoneError):
            self.ph.put_chunk("20261116-100000", "phone1", 0, "h264", None, phones.MAX_CHUNK + 1)
        with self.assertRaises(phones.PhoneError):
            self.ph.put_chunk("20261116-100000", "phone1", 0, "json", io.BytesIO(b"{no").read, 3)
        for bad in ("cam1", "Paul's Pixel", "phone-", "phone-AAAA", "phone-aaaa/..", ""):
            with self.assertRaises(phones.PhoneError):
                self.poll(name=bad)

    def test_reconcile_rec_and_stop(self):
        self.assertIsNone(self.poll()["cmd"])
        self.rig = {"state": "starting", "take_id": "20261116-100000"}
        cmd = self.poll()["cmd"]
        self.assertEqual((cmd["action"], cmd["take_id"], cmd["part"]), ("rec", "20261116-100000", "phone-aaaa"))
        self.assertEqual(self.poll()["cmd"]["id"], cmd["id"])                # same command until acked
        self.assertIsNone(self.poll(state="recording", take="20261116-100000", done_cmd=cmd["id"])["cmd"])
        self.rig = {"state": "idle", "take_id": None}
        stop = self.poll(state="recording", take="20261116-100000", done_cmd=cmd["id"])["cmd"]
        self.assertEqual((stop["action"], stop["take_id"]), ("stop", "20261116-100000"))
        self.assertIsNone(self.poll(state="uploading", take="20261116-100000", done_cmd=stop["id"])["cmd"])
        self.assertEqual(self.ph.phones_in("20261116-100000"), ["phone-aaaa"])

    def test_late_join_and_rejoin_get_their_own_part(self):
        self.rig = {"state": "recording", "take_id": "20261116-100000"}
        c1 = self.poll()["cmd"]
        self.assertEqual(c1["part"], "phone-aaaa")
        self.poll(state="recording", take="20261116-100000", done_cmd=c1["id"])
        # the page reloads mid-take: a new page id, ready again
        self.now[0] += 10
        c2 = self.poll(page="pageBBBBBBBB")["cmd"]
        self.assertEqual((c2["action"], c2["part"]), ("rec", "phone-aaaa-part2"))

    def test_a_phone_is_shown_by_its_id_until_named(self):
        r = self.poll()
        self.assertEqual(r["id"], "phone-aaaa")
        self.assertNotIn("colour", r)
        self.assertEqual(self.ph.snapshot(None)["phone-aaaa"]["label"], "phone-aaaa")

    def test_me_without_joining(self):
        self.assertEqual(self.ph.me("phone-aaaa"), {"id": "phone-aaaa"})
        self.assertEqual(self.ph.snapshot(None), {})                           # not on the hub page yet
        with self.assertRaises(phones.PhoneError):
            self.ph.me("../x")

    def test_the_page_decides_the_mount(self):
        """user, 2026-11-28: /phone/tripod is a tripod phone, /phone a handheld one; it's kept."""
        self.poll(mode="handheld")
        self.assertEqual(self.ph.snapshot(None)["phone-aaaa"]["mount"], "handheld")
        self.now[0] += 10
        self.poll(page="pageBBBBBBBB", mode="tripod", state="off")
        self.assertEqual(self.ph.snapshot(None)["phone-aaaa"]["mount"], "tripod")
        self.assertEqual(self.ph.snapshot(None)["phone-aaaa"]["mode"], "tripod")
        again = phones.Phones(self.cfg, clock=lambda: self.now[0])
        self.assertEqual(again.mounts, {"phone-aaaa": "tripod"})
        self.assertFalse(hasattr(self.ph, "set_mount"))         # no switch on the hub page any more

    def test_page_open_twice(self):
        self.poll()
        with self.assertRaises(phones.PhoneError):
            self.poll(page="pageBBBBBBBB")
        self.now[0] += 10                                                     # the first one went away
        self.poll(page="pageBBBBBBBB")

    def test_bye_lets_the_next_page_in_at_once(self):
        self.poll()
        self.ph.bye({"device": "phone-aaaa", "page": "pageXXXXXXXX"})        # someone else's page: ignored
        with self.assertRaises(phones.PhoneError):
            self.poll(page="pageBBBBBBBB")
        self.ph.bye({"device": "phone-aaaa", "page": "pageAAAAAAAA"})
        self.poll(page="pageBBBBBBBB")
        with self.assertRaises(phones.PhoneError):                           # and the new page holds it again
            self.poll(page="pageCCCCCCCC")

    def test_identify_flashes_for_a_few_seconds(self):
        with self.assertRaises(phones.PhoneError):
            self.ph.identify("phone-aaaa")
        self.assertFalse(self.poll()["identify"])
        self.ph.identify("phone-aaaa")
        self.assertTrue(self.poll()["identify"])
        self.now[0] += phones.IDENTIFY_S + 0.1
        self.assertFalse(self.poll()["identify"])

    def test_reload_only_between_takes(self):
        with self.assertRaises(phones.PhoneError):
            self.ph.reload("phone-aaaa")
        self.poll(state="recording", take="20261116-100000")
        with self.assertRaises(phones.PhoneError):
            self.ph.reload("phone-aaaa")
        self.poll(state="ready", queue=3)
        with self.assertRaises(phones.PhoneError):
            self.ph.reload("phone-aaaa")
        self.poll(state="ready", queue=0)
        self.ph.reload("phone-aaaa")
        self.assertTrue(self.poll()["reload"])
        self.assertFalse(self.poll()["reload"])                              # once
        self.poll(page="pageBBBBBBBB")                                       # the reloaded page takes over at once

    def test_phones_are_never_asked_for_the_card(self):
        """Phones keep their automatic colour (docs/colour.md): no picture mode, no card."""
        self.poll(state="ready")
        snap = self.ph.snapshot(free_gb=100)["phone-aaaa"]
        self.assertNotIn("picture", snap)
        self.assertEqual([p for p in snap["problems"] if "calibrated" in p or "card" in p], [])

    def test_problems_are_warnings(self):
        self.poll(charging=False, battery=30, visible="hidden", rtt_ms=90, storage_free_gb=2)
        p = self.ph.snapshot(free_gb=3.0)["phone-aaaa"]["problems"]
        text = " | ".join(p)
        for want in ("phone-aaaa not charging", "not in front", "Wi-Fi slow", "hub has room for 0.4 h",
                     "phone storage low"):
            self.assertIn(want, text)
        self.ph.given_name = lambda name: "Left wide"
        self.assertIn("Left wide not charging", " | ".join(self.ph.snapshot(free_gb=3.0)["phone-aaaa"]["problems"]))
        self.now[0] += 30
        snap = self.ph.snapshot(free_gb=3.0)["phone-aaaa"]
        self.assertFalse(snap["online"])
        self.assertEqual(snap["problems"], [])


class HubPhonesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = hubd.load_config(None)
        self.cfg.update(state_dir=tempfile.mkdtemp(), client_head_start_s=0, sync_timeout_s=1)
        self.rig = FakeRig(self.cfg["nodes"])
        self.hub = hubd.Hub(self.cfg, nodes=self.rig, sleep=lambda s: None, mic=WorkingMic())

    def test_poll_carries_the_name_given_on_the_hub_page(self):
        body = {"device": "phone-aaaa", "page": "pageAAAAAAAA", "state": "off", "mode": "tripod"}
        self.assertIsNone(self.hub.phone_poll(body)["name"])
        self.hub.names.set("cameras", "phone-aaaa", "Left wide")
        self.assertEqual(self.hub.phone_poll(body)["name"], "Left wide")

    def test_phone_follows_rec_and_stop_and_is_logged(self):
        body = {"device": "phone1", "page": "pageAAAAAAAA", "state": "ready"}
        with self.assertRaises(phones.PhoneError):              # not a device id
            self.hub.phone_poll(body)
        body["device"] = "phone-0001"
        self.assertIsNone(self.hub.phone_poll(body)["cmd"])
        take = self.hub.rec()
        cmd = self.hub.phone_poll(body)["cmd"]
        self.assertEqual((cmd["action"], cmd["take_id"]), ("rec", take["take_id"]))
        summary = self.hub.stop()
        self.assertEqual(summary["phones"], ["phone-0001"])
        self.assertEqual(self.hub.phone_poll(dict(body, state="recording", take=take["take_id"],
                                                  done_cmd=cmd["id"]))["cmd"]["action"], "stop")
        self.assertIn("phone-0001", self.hub.snapshot()["phones"])
        # take list: uploading until the phone finishes, then frames
        cams = self.hub.ingest_state()["takes"][take["take_id"]]["recorded"]["cameras"]
        self.assertTrue(cams["phone-0001"]["uploading"])
        chunks(self.hub.phones, take["take_id"], "phone-0001")
        self.hub.phones.finish(take["take_id"], "phone-0001", {"clock": clock_samples(), "chunks": 3})
        cams = self.hub.ingest_state()["takes"][take["take_id"]]["recorded"]["cameras"]
        self.assertEqual((cams["phone-0001"]["frames"], cams["phone-0001"]["uploading"]), (180, False))
        self.assertIn("cam1", cams)

    def test_take_list_says_how_much_of_a_phones_recording_is_where(self):
        ph, take = self.hub.phones, self.hub.rec()["take_id"]
        self.hub.phone_poll({"device": "phone-0001", "page": "pageAAAAAAAA", "state": "recording", "take": take})
        self.hub.stop()

        def phone():
            told = self.hub.ingest_state()["takes"][take]["recorded"]["cameras"]["phone-0001"]
            return told.get("hub_bytes"), told.get("phone_bytes"), told["bytes"]
        chunks(ph, take, "phone-0001", n=2)                     # 54 bytes each
        self.assertEqual(phone(), (108, None, None))            # the phone hasn't finished: nobody knows yet
        ph.finish(take, "phone-0001", {"clock": clock_samples(), "chunks": 5})
        self.assertEqual(phone(), (108, 162, None))             # an older page: guessed from the pieces
        ph.finish(take, "phone-0001", {"clock": clock_samples(), "chunks": 5, "bytes": 300})
        self.assertEqual(phone(), (108, 192, None))
        chunks(ph, take, "phone-0001", n=5)
        ph.finish(take, "phone-0001", {"clock": clock_samples(), "chunks": 5, "bytes": 270})
        self.assertEqual(phone(), (None, None, 270))

    def test_phones_never_block_rec(self):
        self.hub.phone_poll({"device": "phone-0001", "page": "pageAAAAAAAA", "state": "off", "charging": False})
        self.assertEqual(self.hub.rec()["nodes"], self.cfg["nodes"])


if __name__ == "__main__":
    unittest.main()
