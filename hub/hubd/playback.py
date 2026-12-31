"""Playing a take on the screens, as if it were LIVE (user, 2026-12-31).

The take's cameras take the place of the live ones: the show cuts between them, fixes a feed to
one and applies the look, without knowing the difference. Nothing is decoded or encoded: the
recordings are H.264 that a browser can show, so the hub only reads the files and sends them on.
There is no sound, as in LIVE. A take loops without a break until it is stopped (user, 2026-12-31).

Every camera has a path of its own on the hub's MediaMTX, which starts playback_feed.py when the
first screen asks for it and ends it a few seconds after the last one leaves. All of them follow
one clock: they start at zero_at and loop after the same length, so they are all at the same
moment of the take, however often it has gone round.

"Full" plays the recordings on the STUDIO drive (about 16 Mbit/s for each screen), "light" the
editor's 540p copies on the hub's SD card (about 2 Mbit/s, and no drive needed).

REC and LIVE stop it at once (hubd.py). Standard library only.
"""
import concurrent.futures
import os
import re
import shlex
import subprocess
import sys
import threading
import time

FEEDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "playback_feed.py")
CAMERA_FILE = re.compile(r"^((?:cam\d+|phone-[a-z0-9]{4,8})(?:-part\d+)?)\.(mov|mp4)$")
PATHS = "take-"                 # what the names of its MediaMTX paths begin with
LEAD_IN_S = 3.0                 # the screens connect before the take's first picture
TOGETHER_S = 10.0               # cameras that stop within this of the last one count as recorded to the end
AT_ONCE_S = 1.0                 # and one that starts within this, as there from the beginning
TAIL_S = 4.0                    # a camera that left the take half way isn't cut to in its last seconds
# How long before a change a screen connects: a picture can only start at a keyframe, 2 s apart in
# the Pis' recordings and 0.5 s in the light copies.
LEAD_S = {"full": 3.5, "light": 2.0}
WATCH_TIMEOUT_S = 8
LEASE_EVERY_S = 30.0            # tell hub-ingest that the drive is being read
DRIVE_GONE_S = 10.0


class PlaybackError(ValueError):
    """A take can't be played; the text says why."""


class Playback:
    """Which take is playing, and where in it."""

    def __init__(self, relay, take_folder, proxies_dir, wait_for_drive, drive_mounted, touch_lease,
                 clock=time.time, probe=None):
        """relay: relay.Relay, for the paths. The rest: hubd's, for the files and the drive."""
        self.relay, self.take_folder, self.proxies_dir = relay, take_folder, proxies_dir
        self.wait_for_drive, self.drive_mounted, self.touch_lease = wait_for_drive, drive_mounted, touch_lease
        self.clock, self.probe = clock, probe or probe_file
        self.starting = threading.Lock()
        self.lock = threading.RLock()
        self.now_playing = None         # {"take", "quality", "files": {camera: {"path", "start_s", "end_s"}}, "length_s", "started_at"}
        self.leased_at = self.drive_seen_at = 0.0

    # -- start and stop

    def start(self, take_id, quality="full"):
        """Play this take from its beginning, instead of whatever is playing.

        When it's playing already, it goes on from where it is, in this quality.
        """
        if quality not in LEAD_S:
            raise PlaybackError("bad quality")
        with self.starting:
            files = self.find_files(take_id, quality)
            length_s = loop_length([file["end_s"] for file in files.values()])
            with self.lock:
                now = self.clock()
                same = self.now_playing and self.now_playing["take"] == take_id
                started_at = self.now_playing["started_at"] if same else now
                self.stop()
                self.leased_at = self.drive_seen_at = now
                self.now_playing = {"take": take_id, "quality": quality, "files": files, "length_s": length_s,
                                    "started_at": started_at}
        return self.status()

    def stop(self):
        """Stop playing. Fine when nothing is."""
        with self.lock:
            if self.now_playing:
                self.now_playing = None
                self.forget_paths()

    def find_files(self, take_id, quality):
        """{camera: its file and when it starts and ends in the take}; PlaybackError without any."""
        if quality == "light":
            folder, missing = os.path.join(self.proxies_dir, take_id), "this take has no light copies yet"
        else:
            if not self.wait_for_drive():
                raise PlaybackError("the STUDIO drive isn't plugged in")
            folder, missing = self.take_folder(take_id), "this take isn't on the drive"
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            names = []
        found = {match.group(1): os.path.join(folder, match.group(0)) for match in map(CAMERA_FILE.match, names) if match}
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            spans = list(pool.map(self.probe, found.values()))
        files = {camera: {"path": path, "start_s": span[0], "end_s": span[1]}
                 for (camera, path), span in zip(found.items(), spans) if span}
        if not files:
            raise PlaybackError(missing)
        return files

    # -- where it is

    def position(self):
        """Seconds into the take; below 0 in the lead-in, before the first round. Call with something playing."""
        since = self.clock() - self.zero_at()
        return since % self.now_playing["length_s"] if since >= 0 else since

    def zero_at(self):
        """When the first round's second 0 was, or will be."""
        return self.now_playing["started_at"] + LEAD_IN_S

    def status(self):
        """For the pages; None when nothing plays."""
        with self.lock:
            if not self.now_playing:
                return None
            playing = self.now_playing
            return {"take": playing["take"], "quality": playing["quality"], "length_s": round(playing["length_s"], 1),
                    "position_s": round(max(self.position(), 0.0), 1),
                    "cameras": len(playing["files"])}

    def lead(self):
        """How long before a change a screen has to connect; None when nothing plays."""
        with self.lock:
            return LEAD_S[self.now_playing["quality"]] if self.now_playing else None

    def cameras(self):
        """The take's cameras for the show, as hubd.show_cameras; None when nothing plays.

        Asked every second or so, which also keeps the drive mounted.
        """
        with self.lock:
            if not self.now_playing or not self.drive_is_there():
                return None
            at, length_s = self.position(), self.now_playing["length_s"]
            return [{"id": camera, "starting": False, "on_air": has_picture(file, at, length_s)}
                    for camera, file in self.now_playing["files"].items()]

    def drive_is_there(self):
        """Keep the drive mounted; stop when it has been pulled out."""
        if self.now_playing["quality"] == "light":
            return True
        now = self.clock()
        if now - self.leased_at >= LEASE_EVERY_S:
            self.leased_at = now
            self.touch_lease()
        if self.drive_mounted():
            self.drive_seen_at = now
        elif now - self.drive_seen_at >= DRIVE_GONE_S:
            self.stop()
        return self.now_playing is not None

    # -- its video

    def path_name(self, camera):
        """The camera's MediaMTX path. Another take never gets the same one."""
        return "%s%d-%s" % (PATHS, self.now_playing["started_at"] * 1000, camera)

    def watch(self, camera, offer):
        """Connect a screen to a camera of the take: its WebRTC offer in, MediaMTX's answer out."""
        with self.lock:
            file = self.now_playing and self.now_playing["files"].get(camera)
            if not file:
                raise ValueError("unknown camera")
            path = self.path_name(camera)
            self.relay.start_on_demand(path, shlex.join([sys.executable, FEEDER, file["path"], "%.3f" % self.zero_at(),
                                                         "%.3f" % self.now_playing["length_s"]]))
        return self.relay.exchange(path + "/whep", offer, WATCH_TIMEOUT_S, camera)

    def received(self, camera):
        """Bytes MediaMTX has read from this camera's file so far; None while nobody watches it."""
        with self.lock:
            path = self.now_playing and self.path_name(camera)
        return self.relay.received_on(path) if path else None

    def forget_paths(self):
        """Take the paths away from MediaMTX, which also ends whatever still plays on them."""
        self.relay.remove_paths(PATHS)

    def still(self, camera):
        """What to make a small picture of now: ffmpeg's input options, or None.

        From the light copy when there is one: a picture from the recording takes much longer.
        """
        with self.lock:
            file = self.now_playing and self.now_playing["files"].get(camera)
            if not file:
                return None
            light = os.path.join(self.proxies_dir, self.now_playing["take"], camera + ".mp4")
            at = min(max(self.position(), file["start_s"]), file["end_s"] - 1)
            return ["-seek_timestamp", "1", "-ss", "%.3f" % at, "-i", light if os.path.isfile(light) else file["path"]]


def loop_length(ends):
    """How long one round is: until the first camera stops of those that were recorded to the end."""
    return min(end for end in ends if end >= max(ends) - TOGETHER_S)


def has_picture(file, at, length_s):
    """Has this camera a picture at this moment of the take, and for a while after it?"""
    started = file["start_s"] <= AT_ONCE_S or at >= file["start_s"]
    return started and (file["end_s"] >= length_s or at < file["end_s"] - TAIL_S)


def probe_file(path, ffprobe="ffprobe"):
    """(start, end) of the file's video in the take, in seconds; None when it can't be read."""
    try:
        done = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                               "stream=start_time,duration", "-of", "default=nw=1", path],
                              capture_output=True, text=True, timeout=20)
        found = dict(line.split("=", 1) for line in done.stdout.split())
        start = float(found["start_time"])
        return start, start + float(found["duration"])
    except (OSError, subprocess.TimeoutExpired, KeyError, ValueError):
        return None
