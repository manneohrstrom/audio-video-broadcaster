"""Playing a take on the screens, as if it were LIVE (user, 2026-12-31).

What plays is one edit of a take, as it is now or as a checkpoint kept it: the part between its in
and out points, with its audio (user, 2027-01-01). Its cuts and look aren't used: the show has its own.

The take's cameras take the place of the live ones: the show cuts between them, fixes a feed to
one and applies the look, without knowing the difference. Nothing is decoded or encoded: the
recordings are H.264 that a browser can show, so the hub only reads the files and sends them on.
It loops without a break until it is stopped, or gives way to the next one of the playlist
(playlist.py; user, 2026-12-31).

The cameras' files don't begin together: a phone starts up to a few seconds before the Pis.
take.json says when each one did, on the hub's clock. Without an in or out point it is played from
the moment they were all recording, or to the moment the first of them stopped. Second 0 is the same
moment for all.

A camera's picture can only begin at a keyframe. The Pis have theirs at the same moments, 2 s apart
(measured on five takes, 2027-01-01), the phones one a second. So a round begins at the in point or
up to 2 s before it, where most have one (best_begin), and is silent until the in point.

Every camera has a path of its own on the hub's MediaMTX, which starts playback_feed.py when the
first screen asks for it and ends it a few seconds after the last one leaves. All of them, and the
sound (playback_sound.py), follow one clock: they start at zero_at and loop after the same length,
so they are at the same moment of the take, however often it has gone round.

"Full" plays the recordings on the STUDIO drive (about 16 Mbit/s for each screen), "light" the
editor's 540p copies on the hub's SD card (about 2 Mbit/s, and no drive needed).

REC and LIVE stop it at once (hubd.py). Standard library only.
"""
import concurrent.futures
import json
import os
import re
import shlex
import sys
import threading
import time

import playback_feed

FEEDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "playback_feed.py")
CAMERA_FILE = re.compile(r"^((?:cam\d+|phone-[a-z0-9]{4,8})(?:-part\d+)?)\.(mov|mp4)$")
PATHS = "take-"                 # what the names of its MediaMTX paths begin with
DARK_S = 1.5                    # before a take: the last one's picture fades to the logo
LEAD_IN_S = 5.0                 # that included, the screens connect before the take's first picture
TOGETHER_S = 10.0               # cameras that start (stop) within this of the first (last) one belong together
SHORTEST_S = 1.0
TAIL_S = 4.0                    # a camera that left the take half way isn't cut to in its last seconds
FRAME_S = 1 / 30
NS_PER_SECOND = 1_000_000_000
EARLY_COSTS = 0.1               # beginning a second early is as bad as pictures that are this much late
TIMES_FILE = "playback.json"    # beside the light copies: when each camera recorded, for when the drive is out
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

    def __init__(self, relay, take_folder, proxies_dir, read_times, wait_for_drive, drive_mounted, touch_lease,
                 sound=None, started=lambda: None, clock=time.time, keyframes=playback_feed.keyframes_around):
        """relay: relay.Relay, for the paths. sound: playback_sound.Sound. started(): another take is on.

        read_times(take): {camera: [its file's second 0, its first frame, its last]} on the hub's
        clock, in ns, from the drive. The rest: hubd's, for the files and the drive.
        """
        self.relay, self.take_folder, self.proxies_dir, self.read_times = relay, take_folder, proxies_dir, read_times
        self.wait_for_drive, self.drive_mounted, self.touch_lease = wait_for_drive, drive_mounted, touch_lease
        self.sound, self.started, self.clock = sound, started, clock
        self.keyframes = keyframes
        self.lock = threading.RLock()
        self.now_playing = None         # what prepare() gives, plus "started_at"
        self.leased_at = self.drive_seen_at = 0.0

    # -- start and stop

    def prepare(self, part, quality="full"):
        """Everything needed to play this, for play(); PlaybackError when it can't be. Takes a second or two.

        part: what editor_projects.part gives, with "take" and "item", its name in the playlist.
        """
        take_id = part["take"]
        if quality not in LEAD_S:
            raise PlaybackError("bad quality")
        found, missing = self.find_files(take_id, quality)
        times = {camera: spans for camera, spans in self.camera_times(take_id, quality).items() if camera in found}
        if not times:
            raise PlaybackError(missing)
        firsts, lasts = [spans[1] for spans in times.values()], [spans[2] for spans in times.values()]
        sound_from_ns, end_ns = played_span(part, firsts, lasts)
        times = {camera: spans for camera, spans in times.items() if spans[1] < end_ns and spans[2] > sound_from_ns}

        def keyframes_of(camera):
            zero_ns = times[camera][0]
            at_s = max(0.0, (sound_from_ns - zero_ns) / NS_PER_SECOND)
            return [zero_ns + int(at * NS_PER_SECOND) for at in self.keyframes(found[camera], at_s)]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            keyframes = {camera: listed for camera, listed in zip(times, pool.map(keyframes_of, times)) if listed}
        begin_ns = best_begin(sound_from_ns, min(sound_from_ns, common_span(firsts, lasts)[0]),
                              [listed for camera, listed in keyframes.items() if times[camera][1] <= sound_from_ns])
        files = {}
        for camera, listed in keyframes.items():
            zero_ns, first_ns, last_ns = times[camera]
            from_ns = next_picture(listed, max(begin_ns, zero_ns))
            if from_ns is not None:
                files[camera] = {"path": found[camera], "shift_s": (begin_ns - zero_ns) / NS_PER_SECOND,
                                 "from_s": (from_ns - zero_ns) / NS_PER_SECOND,
                                 "start_s": max((first_ns - begin_ns) / NS_PER_SECOND, 0.0),
                                 "end_s": (last_ns - begin_ns) / NS_PER_SECOND + FRAME_S}
        if not files:
            raise PlaybackError(missing)
        return {"item": part["item"], "take": take_id, "part": part, "quality": quality, "files": files,
                "begin_ns": begin_ns, "silent_s": (sound_from_ns - begin_ns) / NS_PER_SECOND,
                "length_s": (end_ns - begin_ns) / NS_PER_SECOND}

    def play(self, prepared):
        """Play this from its beginning, instead of whatever is playing.

        When it's playing already, it goes on from where it is, in this quality.
        """
        with self.lock:
            now, before = self.clock(), self.now_playing
            same = before and before["item"] == prepared["item"]
            self.stop()
            self.leased_at = self.drive_seen_at = now
            self.now_playing = dict(prepared, started_at=before["started_at"] if same else now)
        if not same:
            self.started()

    def stop(self):
        """Stop playing. Fine when nothing is."""
        with self.lock:
            if self.now_playing:
                self.now_playing = None
                self.forget_paths()

    def find_files(self, take_id, quality):
        """({camera: its file}, what to say when none can be played); PlaybackError without the drive."""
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
        return {match.group(1): os.path.join(folder, match.group(0))
                for match in map(CAMERA_FILE.match, names) if match}, missing

    def camera_times(self, take_id, quality):
        """read_times, kept beside the light copies so that those can play without the drive."""
        folder = os.path.join(self.proxies_dir, take_id)
        kept = os.path.join(folder, TIMES_FILE)
        if quality == "light":
            try:
                with open(kept) as f:
                    return json.load(f)
            except (OSError, ValueError):
                pass
        try:
            times = self.read_times(take_id)
        except ValueError as error:
            raise PlaybackError(str(error)) from None
        if os.path.isdir(folder):
            with open(kept + ".tmp", "w") as f:
                json.dump(times, f)
            os.replace(kept + ".tmp", kept)
        return times

    # -- where it is

    def position(self):
        """Seconds into the take; below 0 in the lead-in, before the first round. Call with something playing."""
        since = self.clock() - self.zero_at()
        return since % self.now_playing["length_s"] if since >= 0 else since

    def rounds(self):
        """How many times it has played to the end; None when nothing plays."""
        with self.lock:
            if not self.now_playing:
                return None
            return max(0, int((self.clock() - self.zero_at()) // self.now_playing["length_s"]))

    def zero_at(self):
        """When the first round's second 0 was, or will be."""
        return self.now_playing["started_at"] + LEAD_IN_S

    def status(self):
        """For the pages; None when nothing plays."""
        with self.lock:
            if not self.now_playing:
                return None
            playing = self.now_playing
            return {"item": playing["item"], "take": playing["take"], "quality": playing["quality"],
                    "length_s": round(playing["length_s"], 1), "position_s": round(max(self.position(), 0.0), 1),
                    "cameras": len(playing["files"])}

    def sound_now(self):
        """For the screens that play it: {"url", "zero_at", "length_s"}; None without any, or while it's made."""
        with self.lock:
            playing = self.now_playing
            url = playing and self.sound and self.sound.url(playing["item"])
            return {"url": url, "zero_at": self.zero_at(), "length_s": playing["length_s"]} if url else None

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
            dark = at < DARK_S - LEAD_IN_S
            return [{"id": camera, "starting": False, "on_air": not dark and has_picture(file, at, length_s)}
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
            shown_at = self.zero_at() + file["from_s"] - file["shift_s"]
            self.relay.start_on_demand(path, shlex.join([
                sys.executable, FEEDER, file["path"], "%.4f" % shown_at, "%.4f" % file["from_s"],
                "%.4f" % self.now_playing["length_s"]]))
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
            at = min(max(self.position(), file["start_s"]), file["end_s"] - 1) + file["shift_s"]
            path = light if os.path.isfile(light) else file["path"]
            return ["-seek_timestamp", "1", "-ss", "%.3f" % max(at, 0.0), "-i", path]


def common_span(firsts, lasts):
    """(begin, end) of what is played, in ns: from when all were recording until the first one stopped.

    What plays when there is no in or out point. A camera that joined much later or left much
    earlier doesn't count: it's off air for the rest.
    """
    together = TOGETHER_S * NS_PER_SECOND
    begin = max(first for first in firsts if first <= min(firsts) + together)
    end = min(last for last in lasts if last >= max(lasts) - together) + int(FRAME_S * NS_PER_SECOND)
    return (begin, end) if end - begin >= SHORTEST_S * NS_PER_SECOND else (min(firsts), max(lasts))


def played_span(part, firsts, lasts):
    """(begin, end) of what is heard, in ns: from the edit's in point to its out point, where there is video."""
    begin, end = common_span(firsts, lasts)
    begin = max(part["audio_start_ns"], min(firsts), begin if part["in_ns"] is None else part["in_ns"])
    end = min(part["audio_end_ns"], max(lasts), end if part["out_ns"] is None else part["out_ns"])
    if end - begin < SHORTEST_S * NS_PER_SECOND:
        raise PlaybackError("there is no video between its in and out points")
    return begin, end


def next_picture(keyframes, at_ns):
    """The keyframe a camera begins at when the round begins at this moment, or None."""
    return playback_feed.next_keyframe(keyframes, at_ns - playback_feed.EARLY_S * NS_PER_SECOND)


def best_begin(wanted_ns, earliest_ns, keyframes):
    """When a round should begin: at a keyframe that most cameras share, at most a little before the moment wanted.

    A camera without a keyframe there shows its first picture later, and that much of the end of
    the round before it. keyframes: each camera's, in ns.
    """
    def cost(begin_ns):
        late = [max(0, next_picture(listed, begin_ns) - begin_ns) for listed in keyframes
                if next_picture(listed, begin_ns) is not None]
        return sum(late) / max(1, len(late)) + EARLY_COSTS * (wanted_ns - begin_ns)
    return min([wanted_ns] + [at for listed in keyframes for at in listed if earliest_ns <= at < wanted_ns], key=cost)


def has_picture(file, at, length_s):
    """Has this camera a picture at this moment of the take, and for a while after it?"""
    return (file["start_s"] == 0 or at >= file["start_s"]) and (file["end_s"] >= length_s - FRAME_S
                                                               or at < file["end_s"] - TAIL_S)
