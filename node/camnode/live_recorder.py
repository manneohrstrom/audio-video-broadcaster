#!/usr/bin/env python3
"""Records a camera's LIVE stream to its SD card (user, 2026-12-27: "live plus record").

LIVE comes first: MediaMTX owns the camera and streams as always, and this is only
one more viewer, on the same machine, in its own low-priority process. A full card, a slow
card or a crash here ends the recording and never touches the stream. Standard library only.

    live_recorder.py --out <take folder> [--url rtsp://127.0.0.1:8554/cam] [--reserve-gb 2]

Writes what camnode's takes have: video.h264 (Annex B, from a keyframe) and video.pts (each
frame's time in ms), plus recorder.json (first frame's wall clock) and video.marks (every
second: frames and bytes safely handed over, so camnode can cut a recording that broke off
back to a point where both files agree). SIGINT or SIGTERM ends it. One line of JSON per
second on stdout says how it's going; the last has "ended".

Times: RTP timestamps are the sensor's own frame times. RTCP sender reports, every few
seconds, tie them to the wall clock (MediaMTX: sensor time converted to real time, the same
basis as a take's FrameWallClock), so the first frame's wall clock is worked out backwards.

Lost packets (this process too slow, a card that stalls): a video can't be decoded past a
hole, so frames are dropped up to the next keyframe (1 s apart) and show as a gap.
"""
import argparse
import base64
import json
import os
import queue
import shutil
import signal
import socket
import struct
import sys
import threading
import time
import urllib.parse

CLOCK_HZ = 90000
NTP_TO_UNIX_S = 2208988800
START_CODE = b"\x00\x00\x00\x01"
QUEUED_FRAMES = 150             # 5 s of card stalls (about 5 MB)
FRAME_MS = 1000 / 30
CONNECT_FOR_S = 30
MARK_EVERY = 30                 # frames
USUAL_DELAY_MS = 70             # sensor to here, measured on cam1 and cam3 (2026-12-27)
NAL_SLICE_IDR, NAL_SPS, NAL_STAP_A, NAL_FU_A = 5, 7, 24, 28


class StreamEnded(Exception):
    """The live server closed the stream, or stopped answering."""

    pass


# ---------------------------------------------------------------- RTP: packets -> frames

class Depacketizer:
    """H.264 RTP payloads (RFC 6184) to whole frames.

    feed() returns (rtp time, is keyframe, [NAL units]) when a frame is complete, else None. After a
    lost packet nothing comes out until the next keyframe.
    """

    def __init__(self):
        self.seq = None
        self.nals, self.fragment = [], None
        self.waiting_for_key = True
        self.lost_packets = 0

    def skip_to_key(self):
        """Drop what is there and wait for the next key frame."""
        self.nals, self.fragment, self.waiting_for_key = [], None, True

    def feed(self, packet):
        """Take in one RTP packet; returns the picture it completes, if it does."""
        marker, seq, stamp = packet[1] & 0x80, (packet[2] << 8) | packet[3], struct.unpack_from(">I", packet, 4)[0]
        if self.seq is not None and seq != (self.seq + 1) & 0xffff:
            self.lost_packets += (seq - self.seq - 1) & 0xffff
            self.skip_to_key()
        self.seq = seq
        start, end = 12 + 4 * (packet[0] & 0x0f), len(packet)
        if packet[0] & 0x10:                                    # header extension
            start += 4 + 4 * struct.unpack_from(">H", packet, start + 2)[0]
        if packet[0] & 0x20:                                    # padding
            end -= packet[-1]
        if end > start:
            self._payload(packet[start:end])
        if not marker:
            return None
        nals, self.nals = self.nals, []
        key = any(n[0] & 0x1f == NAL_SLICE_IDR for n in nals)
        if not nals or (self.waiting_for_key and not key):
            return None
        self.waiting_for_key = False
        return stamp, key, nals

    def _payload(self, data):
        kind = data[0] & 0x1f
        if kind == NAL_FU_A:
            if data[1] & 0x80:
                self.fragment = [bytes([(data[0] & 0xe0) | (data[1] & 0x1f)])]
            if self.fragment is None:
                return
            self.fragment.append(data[2:])
            if data[1] & 0x40:
                self.nals.append(b"".join(self.fragment))
                self.fragment = None
        elif kind == NAL_STAP_A:
            at = 1
            while at + 2 < len(data):
                size = struct.unpack_from(">H", data, at)[0]
                self.nals.append(data[at + 2:at + 2 + size])
                at += 2 + size
        elif 0 < kind < NAL_STAP_A:
            self.nals.append(data)


class Clock:
    """RTP times (32 bits, wrapping) to ms since the first frame, and the first frame's wall clock."""

    def __init__(self):
        self.first = self.last = None       # unwrapped RTP times
        self.offsets_ns = []                # wall clock of the first frame, from each sender report
        self.fastest_ns = None              # the same, from the quickest frame to arrive

    def ms(self, stamp):
        """The RTP timestamp in ms since the first one, its wrap-around undone."""
        if self.last is None:
            self.first = self.last = stamp
        else:
            step = (stamp - self.last) & 0xffffffff
            self.last += step - (1 << 32) if step > 1 << 31 else step
        return (self.last - self.first) * 1000 / CLOCK_HZ

    def arrived(self, ms, now_ns):
        """Note when a picture came in: the fastest one bounds the clock until a report comes."""
        base = now_ns - int(ms * 1e6)
        self.fastest_ns = base if self.fastest_ns is None else min(self.fastest_ns, base)

    def report(self, ntp_seconds, ntp_fraction, stamp):
        """Take in an RTCP sender report: the wall clock time of an RTP timestamp."""
        if self.last is None:
            return
        step = (stamp - self.last) & 0xffffffff
        at = self.last + (step - (1 << 32) if step > 1 << 31 else step)
        wall = (ntp_seconds - NTP_TO_UNIX_S) * 10**9 + (ntp_fraction * 10**9 >> 32)
        self.offsets_ns.append(wall - (at - self.first) * 10**9 // CLOCK_HZ)

    def first_wallclock_ns(self):
        """From the first sender report: closest to the start, so clock drift doesn't count."""
        return self.offsets_ns[0] if self.offsets_ns else None

    def delay_ms(self):
        """Sensor to here, for the quickest frame: steady unless the wall clock tie is off."""
        if not self.offsets_ns or self.fastest_ns is None:
            return None
        return (self.fastest_ns - self.offsets_ns[0]) / 1e6


# ---------------------------------------------------------------- RTSP (TCP, one H.264 track)

class Rtsp:
    """A small RTSP client that receives over the same TCP connection."""

    def __init__(self, url, timeout=5):
        self.url = url
        host = urllib.parse.urlsplit(url)
        self.sock = socket.create_connection((host.hostname, host.port or 554), timeout)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        self.file = self.sock.makefile("rb", 1 << 18)
        self.cseq, self.session = 0, None

    def request(self, method, url=None, **headers):
        """Send a request; returns its number."""
        self.cseq += 1
        lines = ["%s %s RTSP/1.0" % (method, url or self.url), "CSeq: %d" % self.cseq]
        if self.session:
            lines.append("Session: " + self.session)
        lines += ["%s: %s" % (k, v) for k, v in headers.items()]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        return self.cseq

    def answer(self):
        """Read the answer to a request."""
        status = self.file.readline().split()
        head = {}
        while (line := self.file.readline().strip()):
            name, _, value = line.decode().partition(":")
            head[name.lower()] = value.strip()
        body = self.file.read(int(head.get("content-length", 0)))
        if len(status) < 2 or status[1] != b"200":
            raise StreamEnded("the live server said %s" % b" ".join(status[1:]).decode(errors="replace"))
        return head, body.decode()

    def play(self):
        """Start the stream; returns its parameter sets (SPS, PPS) from the description."""
        self.request("DESCRIBE", Accept="application/sdp")
        head, sdp = self.answer()
        control, params, video = None, [], False
        for line in sdp.splitlines():
            if line.startswith("m="):
                video = line.startswith("m=video")
            elif video and line.startswith("a=control:"):
                control = line[len("a=control:"):].strip()
            elif video and "sprop-parameter-sets=" in line:
                sets = line.split("sprop-parameter-sets=")[1].split(";")[0]
                params = [base64.b64decode(p) for p in sets.split(",") if p]
        if control is None:
            raise StreamEnded("no video in the live stream")
        base = head.get("content-base", self.url + "/")
        self.request("SETUP", control if "://" in control else base.rstrip("/") + "/" + control,
                     Transport="RTP/AVP/TCP;unicast;interleaved=0-1")
        self.session = self.answer()[0]["session"].split(";")[0]
        self.request("PLAY", Range="npt=0-")
        self.answer()
        return params

    def packets(self):
        """(channel, data) for ever; channel 0 is video, 1 its RTCP."""
        while True:
            first = self.file.read(1)
            if not first:
                raise StreamEnded("the live stream ended")
            if first != b"$":                   # an answer to our keep-alive
                self.file.readline()
                size = 0
                while (line := self.file.readline().strip()):
                    if line.lower().startswith(b"content-length:"):
                        size = int(line.split(b":")[1])
                self.file.read(size)
                continue
            head = self.file.read(3)
            size = (head[1] << 8) | head[2] if len(head) == 3 else 0
            data = self.file.read(size)
            if len(data) < size or not size:
                raise StreamEnded("the live stream ended")
            yield head[0], data


# ---------------------------------------------------------------- recording

class Recorder:
    """Writes the live stream to a take's files, as a viewer of the stream."""

    def __init__(self, out, url, reserve_gb):
        self.out, self.url, self.reserve_b = out, url, reserve_gb * 1e9
        self.frames = self.dropped = self.gaps = self.bytes = 0
        self.last_ms = None
        self.clock = Clock()
        self.queue = queue.Queue(QUEUED_FRAMES)
        self.ended = None               # why, once it's over: stop | card-full | card-error | stream-ended
        self.detail = None
        self.stopping = threading.Event()

    def end(self, why, detail=None):
        """End the recording; the first reason given is the one kept."""
        if self.ended is None:
            self.ended, self.detail = why, detail
        self.stopping.set()

    def write(self, params):
        """The card's own thread: a stall here doesn't hold up reading the stream."""
        try:
            with open(os.path.join(self.out, "video.h264"), "wb", 1 << 20) as video, \
                    open(os.path.join(self.out, "video.pts"), "w") as times, \
                    open(os.path.join(self.out, "video.marks"), "w", 1) as marks:
                times.write("# timecode format v2\n")
                while (frame := self.queue.get()) is not None:
                    ms, nals = frame
                    if self.frames == 0 and not any(n[0] & 0x1f == NAL_SPS for n in nals):
                        nals = params + nals
                    data = b"".join(START_CODE + n for n in nals)
                    video.write(data)
                    times.write("%.3f\n" % ms)
                    self.count(ms, len(data))
                    if self.frames % MARK_EVERY == 0:
                        video.flush()
                        times.flush()
                        marks.write("%d %d\n" % (self.frames, self.bytes))
        except OSError as error:
            self.end("card-full" if error.errno == 28 else "card-error", str(error))
            while self.queue.get() is not None:     # let the reader finish
                pass

    def count(self, ms, size):
        """Count a picture, and the ones missing before it."""
        if self.last_ms is not None and ms - self.last_ms > 1.5 * FRAME_MS:
            self.gaps += 1
            self.dropped += round((ms - self.last_ms) / FRAME_MS) - 1
        self.last_ms = ms
        self.frames += 1
        self.bytes += size

    def report(self):
        """How the recording is going, for camnode."""
        return {"frames": self.frames, "dropped": self.dropped, "gaps": self.gaps, "bytes": self.bytes,
                "first_frame_wallclock_ns": self.first_wallclock_ns(), "delay_ms": self.clock.delay_ms(),
                "ended": self.ended, "detail": self.detail}

    def first_wallclock_ns(self):
        """When the first picture was taken, as well as is known by now; or None."""
        known = self.clock.first_wallclock_ns()
        if known is not None or self.clock.fastest_ns is None:
            return known
        return self.clock.fastest_ns - int(USUAL_DELAY_MS * 1e6)    # stopped before the first report

    def save(self):
        """Write recorder.json, from which camnode makes the manifest."""
        path = os.path.join(self.out, "recorder.json")
        with open(path + ".tmp", "w") as f:
            json.dump(dict(self.report(), reports_ns=self.clock.offsets_ns[:200]), f)
        os.replace(path + ".tmp", path)

    def every_second(self, rtsp):
        """Progress for camnode, the space left on the card, and the RTSP keep-alive."""
        ticks, saved = 0, None
        while not self.stopping.wait(1):
            ticks += 1
            print(json.dumps(self.report()), flush=True)
            if shutil.disk_usage(self.out).free < self.reserve_b:
                self.end("card-full", "only %.1f GB left" % (shutil.disk_usage(self.out).free / 1e9))
            try:
                known = "exact" if self.clock.offsets_ns else "estimate" if self.frames else None
                if known != saved:                           # a crash later doesn't lose it
                    self.save()
                    saved = known
                if ticks % 20 == 0:
                    rtsp.request("OPTIONS")
            except OSError:
                pass
        try:
            rtsp.sock.shutdown(socket.SHUT_RDWR)             # wakes the reader
        except OSError:
            pass

    def connect(self):
        """Connect to the live server's stream, asking again until it is there.

        LIVE may only just be starting: the live server answers a moment before the camera's stream
        is there (cam1 and cam4 recorded nothing, 2026-12-27), so keep asking.
        """
        until = time.monotonic() + CONNECT_FOR_S
        while not self.stopping.is_set():
            try:
                rtsp = Rtsp(self.url)
                return rtsp, rtsp.play()
            except (StreamEnded, OSError) as error:
                if time.monotonic() > until:
                    raise StreamEnded("no live stream: %s" % error)
            self.stopping.wait(0.5)
        return None, None

    def run(self):
        """Record until the stream ends, the card is full or camnode says stop."""
        rtsp, params = self.connect()
        if rtsp is None:
            print(json.dumps(self.report()), flush=True)
            return
        rtsp.sock.settimeout(10)                             # LIVE stuck: the recording ends, camnode says so
        writer = threading.Thread(target=self.write, args=(params,))
        writer.start()
        threading.Thread(target=self.every_second, args=(rtsp,), daemon=True).start()
        frames = Depacketizer()
        try:
            for channel, data in rtsp.packets():
                if self.stopping.is_set():
                    break
                if channel == 1:
                    if len(data) >= 20 and data[1] == 200:   # sender report
                        self.clock.report(*struct.unpack_from(">III", data, 8))
                    continue
                frame = frames.feed(data)
                if frame is None:
                    continue
                stamp, _, nals = frame
                ms = self.clock.ms(stamp)
                self.clock.arrived(ms, time.time_ns())
                try:
                    self.queue.put_nowait((ms, nals))
                except queue.Full:                           # the card can't keep up
                    frames.skip_to_key()
        except (StreamEnded, OSError, ValueError) as error:
            self.end("stream-ended", str(error))
        self.end("stop")
        self.queue.put(None)
        writer.join()
        try:
            self.save()
        except OSError:
            pass                                             # a full card: camnode has the last line
        print(json.dumps(self.report()), flush=True)


def main():
    """Record the stream named on the command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--url", default="rtsp://127.0.0.1:8554/cam")
    parser.add_argument("--reserve-gb", type=float, default=2.0)
    args = parser.parse_args()
    try:                                                     # LIVE first: for the CPU, and when memory runs out
        os.nice(10)
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("800")
    except OSError:
        pass
    recorder = Recorder(args.out, args.url, args.reserve_gb)
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: recorder.end("stop"))
    try:
        recorder.run()
    except (StreamEnded, OSError) as error:                  # never got going
        recorder.end("stream-ended", str(error))
        print(json.dumps(recorder.report()), flush=True)
    return 0 if recorder.ended == "stop" else 3


if __name__ == "__main__":
    sys.exit(main())
