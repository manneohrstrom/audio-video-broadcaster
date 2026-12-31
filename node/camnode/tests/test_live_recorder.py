"""LIVE recorded too: live_recorder.py on its own, and with camnode, against a small fake RTSP server.

What matters most: whatever happens to the recording, LIVE isn't touched.
"""
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import camnode  # noqa: E402
import live_recorder  # noqa: E402

RECORDER = os.path.join(os.path.dirname(HERE), "live_recorder.py")
SPS, PPS, KEY, DELTA = b"\x67sps", b"\x68pps", b"\x65" + b"k" * 3000, b"\x41" + b"d" * 200
START = b"\x00\x00\x00\x01"
WALL_NS = 1_800_000_000 * 10**9


def packet(seq, stamp, payload, marker=False):
    return struct.pack(">BBHII", 0x80, 96 | (0x80 if marker else 0), seq & 0xffff, stamp & 0xffffffff, 7) + payload


def frame_packets(seq, stamp, key):
    """One frame as MediaMTX sends it: parameter sets together, a big slice in fragments."""
    if not key:
        return [packet(seq, stamp, DELTA, True)]
    sets = b"\x78" + b"".join(struct.pack(">H", len(n)) + n for n in (SPS, PPS))
    body, parts = KEY[1:], []
    for at in range(0, len(body), 1400):
        flags = (0x80 if at == 0 else 0) | (0x40 if at + 1400 >= len(body) else 0)
        parts.append(bytes([0x7c, flags | 5]) + body[at:at + 1400])
    return [packet(seq, stamp, sets)] + [packet(seq + 1 + i, stamp, p, i == len(parts) - 1)
                                         for i, p in enumerate(parts)]


class FakeLive:
    """Serves frames at 200 a second of 30 fps time.

    lose: frame numbers never sent (their packet numbers are used up); hang_up_after: closes the
    connection after that many frames.
    """

    def __init__(self, lose=(), hang_up_after=None, ready_in_s=0):
        self.ready_at = time.time() + ready_in_s
        self.lose, self.hang_up_after = lose, hang_up_after
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.url = "rtsp://127.0.0.1:%d/cam" % self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def close(self):
        self.sock.close()

    def serve(self):
        while True:
            try:
                connection, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.client, args=(connection,), daemon=True).start()

    def client(self, connection):
        f = connection.makefile("rb")
        try:
            while True:
                method, cseq = f.readline().split()[0], None
                while (line := f.readline().strip()):
                    if line.lower().startswith(b"cseq:"):
                        cseq = line.split(b":")[1].strip().decode()
                if method == b"DESCRIBE" and time.time() < self.ready_at:
                    connection.sendall(b"RTSP/1.0 404 Not Found\r\nCSeq: 1\r\n\r\n")
                    return
                body = "m=video 0 RTP/AVP 96\r\na=control:trackID=0\r\n" if method == b"DESCRIBE" else ""
                connection.sendall(("RTSP/1.0 200 OK\r\nCSeq: %s\r\nSession: abc;timeout=60\r\n"
                                    "Content-Length: %d\r\n\r\n%s"
                                    % (cseq, len(body), body)).encode())
                if method == b"PLAY":
                    return self.stream(connection)
        except (OSError, IndexError):
            pass
        finally:
            connection.close()

    def stream(self, connection):
        seq, start = 65500, 0xffffff00                      # both wrap early on
        send = lambda channel, data: connection.sendall(b"$" + bytes([channel]) + struct.pack(">H", len(data)) + data)
        try:
            for n in range(100000):
                if n == self.hang_up_after:
                    connection.close()
                    return
                stamp = start + n * 3000
                packets = frame_packets(seq, stamp, n % 30 == 5)        # joined between keyframes
                seq += len(packets)
                if n not in self.lose:
                    for p in packets:
                        send(0, p)
                if n == 20:
                    wall = WALL_NS + n * 10**9 // 30
                    send(1, struct.pack(">BBHIIIIII", 0x80, 200, 6, 7, wall // 10**9 + live_recorder.NTP_TO_UNIX_S,
                                        ((wall % 10**9) << 32) // 10**9, stamp & 0xffffffff, 0, 0))
                time.sleep(0.005)
        except OSError:
            pass


def frames_in(path):
    """The slices in an Annex B file."""
    with open(path, "rb") as f:
        return [n for n in f.read().split(START) if n and n[0] & 0x1f in (1, 5)]


class Parts(unittest.TestCase):
    def test_a_lost_packet_skips_to_the_next_keyframe(self):
        d = live_recorder.Depacketizer()
        packets = [p for n, key in enumerate((True, False, True)) for p in frame_packets(n * 10, n * 3000, key)]
        fed = []
        for i, p in enumerate(packets):
            p = p[:2] + struct.pack(">H", i if i < 4 else i + 1) + p[4:]       # one missing after the first frame
            fed.append(d.feed(p))
        self.assertEqual([f[0] for f in fed if f], [0, 6000])
        self.assertEqual(d.lost_packets, 1)

    def test_the_clock_wraps(self):
        c = live_recorder.Clock()
        self.assertEqual([round(c.ms(s)) for s in (0xfffffff0, (0xfffffff0 + 9000) & 0xffffffff)], [0, 100])


class RecorderTest(unittest.TestCase):
    def record(self, server, seconds=1.5, *more):
        self.addCleanup(server.close)
        out = tempfile.mkdtemp()
        p = subprocess.Popen([sys.executable, RECORDER, "--out", out, "--url", server.url, "--reserve-gb", "0", *more],
                             stdout=subprocess.PIPE, text=True)
        try:
            p.wait(seconds)
        except subprocess.TimeoutExpired:
            p.send_signal(signal.SIGINT)
        text = p.communicate(timeout=10)[0]
        return out, json.loads(text.splitlines()[-1]), p.returncode

    def test_records_from_a_keyframe_with_the_first_frames_wall_clock(self):
        out, report, code = self.record(FakeLive())
        self.assertEqual((report["ended"], code, report["dropped"]), ("stop", 0, 0))
        slices, pts = frames_in(os.path.join(out, "video.h264")), camnode.parse_pts(os.path.join(out, "video.pts"))
        self.assertGreater(len(pts), 50)
        self.assertEqual(len(slices), len(pts))
        self.assertEqual(slices[0], KEY)
        self.assertAlmostEqual(pts[30], 1000, delta=0.01)
        self.assertAlmostEqual((report["first_frame_wallclock_ns"] - WALL_NS) / 1e6, 5 * 1000 / 30, delta=0.05)

    def test_a_lost_frame_is_a_gap_up_to_the_next_keyframe(self):
        out, report, _ = self.record(FakeLive(lose=(50,)))
        gaps = camnode.find_gaps(camnode.parse_pts(os.path.join(out, "video.pts")))
        self.assertEqual([(g["after_frame"], g["missing"]) for g in gaps], [(44, 15)])     # 50..64
        self.assertEqual((report["gaps"], report["dropped"]), (1, 15))

    def test_waits_for_a_stream_that_is_just_starting(self):
        _, report, code = self.record(FakeLive(ready_in_s=1.2), 3.5)
        self.assertEqual((report["ended"], code), ("stop", 0))
        self.assertGreater(report["frames"], 50)

    def test_stop_while_waiting_for_the_stream(self):
        _, report, code = self.record(FakeLive(ready_in_s=60), 1)
        self.assertEqual((report["ended"], report["frames"], code), ("stop", 0, 0))

    def test_keeps_what_it_has_when_the_stream_ends(self):
        out, report, code = self.record(FakeLive(hang_up_after=60), 5)
        self.assertEqual((report["ended"], report["frames"], code), ("stream-ended", 55, 3))
        self.assertEqual(len(frames_in(os.path.join(out, "video.h264"))), 55)

    def test_stops_before_the_card_is_full(self):
        out, report, code = self.record(FakeLive(), 5, "--reserve-gb", "1000000")
        self.assertEqual((report["ended"], code), ("card-full", 3))
        self.assertEqual(len(frames_in(os.path.join(out, "video.h264"))), report["frames"])


class RecordLiveTest(unittest.TestCase):
    """camnode: /live/record/start and stop."""

    def setUp(self):
        self.server = FakeLive()
        self.addCleanup(self.server.close)
        self.cfg = camnode.load_config(None)
        self.takes = os.path.join(tempfile.mkdtemp(), "takes")
        self.cfg.update(takes_dir=self.takes, min_free_gb=0, led_path="", stop_timeout_s=5,
                        live_recorder=[sys.executable, RECORDER, "--url", self.server.url])
        self.live, self.controls, self.patched = True, [], []
        self.agent = self.make()

    def make(self):
        def control(action):
            self.controls.append(action)
            self.live = action == "start"
            return True, ""
        return camnode.Agent(self.cfg, probe=lambda d: {}, live_active=lambda: self.live, live_ctl=control,
                             live_ready=lambda: self.live, live_bitrate=lambda: 5000000,
                             live_patch=self.patched.append)

    def wait(self, true, seconds=8):
        end = time.time() + seconds
        while not true():
            self.assertLess(time.time(), end, "timed out")
            time.sleep(0.02)

    def recording(self):
        self.agent.record_live("t1", {"gain": 3.0})
        self.wait(lambda: self.agent.status()["take"]["frames"] > 60)

    def ended_by_itself(self):
        self.wait(lambda: self.agent.live_take is None)
        self.assertEqual((self.agent.mode(), self.controls), ("live", []))      # LIVE never noticed
        return self.agent.stop_live_recording("t1")                             # what the hub asks at STOP

    def test_a_take_while_live_goes_on(self):
        self.recording()
        st = self.agent.status()
        self.assertEqual((st["mode"], st["take"]["on_air"], st["take"]["take_id"]), ("live", True, "t1"))
        man = self.agent.stop_live_recording("t1")
        self.assertEqual((self.agent.mode(), self.controls), ("live", []))
        self.assertEqual((man["on_air"], man["sync_role"], man["pts_source"], man["exit_code"], man["ended_early"]),
                         (True, "live", "live-stream", 0, None))
        self.assertEqual(man["frames"], len(frames_in(os.path.join(self.takes, "t1", "video.h264"))))
        self.assertTrue(man["first_frame_wallclock_ns"])
        self.assertEqual((man["settings"]["gain"], man["settings"]["bitrate"]), (3.0, 7500000))
        self.assertEqual([p["rpiCameraBitrate"] for p in self.patched], [7500000, 5000000])
        self.assertIsNone(self.agent.status()["take"])

    def test_the_checksum_waits_until_live_is_off(self):
        self.recording()
        self.agent.stop_live_recording("t1")
        time.sleep(0.3)
        self.assertTrue(camnode.needs_hash(os.path.join(self.takes, "t1")))
        self.agent.live(False)
        self.wait(lambda: not camnode.needs_hash(os.path.join(self.takes, "t1")))

    def test_live_off_finishes_the_recording_first(self):
        self.recording()
        self.assertEqual(self.agent.live(False), "idle")
        self.assertEqual(self.agent.last_take["stop_reason"], "stop")

    def test_a_full_card_ends_the_recording_only(self):
        self.agent.free_gb = lambda: 10**9
        self.cfg["min_free_gb"] = 1000000
        self.agent.record_live("t1")
        man = self.ended_by_itself()
        self.assertEqual((man["stop_reason"], man["ended_early"]), ("card-full", "its card is full"))
        self.assertEqual(man["frames"], len(frames_in(os.path.join(self.takes, "t1", "video.h264"))))

    def test_a_killed_recorder_leaves_a_usable_take(self):
        self.recording()
        self.agent.live_proc.kill()
        man = self.ended_by_itself()
        self.assertEqual(man["ended_early"], "the recorder crashed")
        self.assertGreaterEqual(man["frames"], 30)
        self.assertEqual(man["frames"], len(frames_in(os.path.join(self.takes, "t1", "video.h264"))))
        self.assertTrue(man["first_frame_wallclock_ns"])

    def test_a_recording_cut_off_by_a_restart_is_finished(self):
        self.recording()
        d = os.path.join(self.takes, "t1")
        self.agent.live_proc.kill()
        self.wait(lambda: self.agent.live_take is None)
        os.remove(os.path.join(d, "manifest.json"))
        with open(os.path.join(d, "video.h264"), "ab") as f:
            f.write(START + DELTA)                                              # not in video.pts
        man = self.make().last_take
        self.assertEqual(man["ended_early"], "the camera restarted")
        self.assertEqual(man["frames"], len(frames_in(os.path.join(d, "video.h264"))))

    def test_refusals(self):
        self.live = False
        with self.assertRaises(camnode.Busy):
            self.agent.record_live("t1")
        self.live = True
        self.recording()
        with self.assertRaises(camnode.Busy):
            self.agent.record_live("t2")
        with self.assertRaises(camnode.Busy):
            self.agent.delete_take("t1")
        self.agent.stop_live_recording()
        with self.assertRaises(camnode.Busy):
            self.agent.stop_live_recording("t9")

    def test_no_bitrate_change_is_no_reason_not_to_record(self):
        def broken(_):
            raise OSError("no answer")
        self.agent._live_patch = broken
        self.recording()
        self.assertEqual(self.agent.stop_live_recording("t1")["settings"]["bitrate"], 5000000)


if __name__ == "__main__":
    unittest.main()
