#!/usr/bin/env python3
"""hub-ingest: pull takes from the cameras, make .mov files, verify them, write them to the drive.

It also does everything else that is slow, one thing at a time: syncs, renders, thumbnails,
preview copies and deletes.

Runs as its own service so nothing it does can disturb a take. Standard library only;
external tools: rsync (restricted read-only key), mkvmerge, ffmpeg/ffprobe, mount.

Rules (CLAUDE.md, docs/design.md):
- Works only while the rig is idle; REC or LIVE pauses it at once
  (rsync is killed and resumes from partial files; ffmpeg is SIGSTOPped).
- Sync first: frames are placed by their real timestamps onto an exact 30.000 fps
  grid anchored to time of day (Path B); gaps and the 30.011 fps rate become repeats.
  With video_timing "real" it rewraps with -c copy instead: every
  frame keeps its real time, a gap becomes one long frame, and the render conforms.
- Writes only to a drive labelled STUDIO, to *.part names, then fsync + rename.
- Deletes from the drive only what the user deletes on the hub page (a take, an edit).
- Marks each camera's take verified on that camera as soon as its own .mov is verified on
  the drive (not held back by other cameras); the camera then deletes its copy.
  take.json is still written last; the last camera written is marked only after it, so a
  failed take.json leaves the take pending and it is retried.

Talks to hubd via files in state_dir: state.json (read by hubd/UI) and commands/*.json.
"""
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# notify.py is hubd's; Ansible copies it here too. In the repo it's next door, in hub/hubd.
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hubd"))
import render  # noqa: E402
import thumbnails  # noqa: E402
import proxies  # noqa: E402
import edit_render  # noqa: E402
import story_render  # noqa: E402
import title_render  # noqa: E402
import video_thumbnail  # noqa: E402
import youtube_upload  # noqa: E402
import drive_records  # noqa: E402
import motion  # noqa: E402
import phone_join  # noqa: E402
import forecast  # noqa: E402
import checkpoint_files  # noqa: E402
import notify  # noqa: E402
import notices  # noqa: E402

VERSION = "0.58.0"
FPS = 30
TIMESCALE = 90000            # mov track and movie timescale for rewrapped (real-timing) files
TIME_TOLERANCE_MS = 1.0      # rewrap verify: each frame's time against the manifest (spike E1)

# ETA model: seconds of work per second of video, per step. Starting values from the
# rig (2026-11-15: conform about 1x real time); learned as takes go through.
DEFAULT_RATES = {"pulled": 1.0, "checked": 0.01, "conformed": 1.0, "verified": 0.25,
                 "written": 0.05, "marked": 0.0}
STEP_OVERHEAD_S = 2.0
# Convert and verify give the same answer every time on the same files: after this many
# failures in a row a camera-take is given up on (kept, shown as needing attention, not
# tried again) instead of being converted and verified every round (user, 2026-11-17: a
# take whose end was lost in a camera reboot failed verify over and over).
GIVE_UP_AFTER = 3
GIVE_UP_STEPS = ("conformed", "verified")
# A camera whose copy failed is tried again after these waits, one after another, for as long as
# another camera of the take is still being copied. After the last one it waits for the next round,
# so that cameras which are off can't keep each other trying and hold up the rest of the take.
PULL_RETRY_WAITS_S = (5, 10, 20, 40, 60, 60, 60, 60)


RSYNC_TEMP_RE = re.compile(r"^\.(.+)\.[A-Za-z0-9]{6}$")    # ".video.h264.zEmXtj" -> "video.h264"


def pulled_bytes(folder):
    """How much of a camera's files rsync has in `folder`, for the pull's progress.

    rsync writes each file to a hidden temporary (".video.h264.zEmXtj") and renames it at
    the end. On a resumed pull (a pull stopped when the rig got busy: --partial kept what
    had arrived as video.h264) rsync builds a whole new temporary from that partial copy
    plus the rest, so the folder holds both. Counting both reached 100 % at about a third
    of the way through a 20 min take (2026-11-17). So where a temporary exists, it counts
    instead of the file it will replace.
    """
    finished, temporary = {}, {}
    for entry in os.scandir(folder):
        if not entry.is_file() or entry.name == "ts.mkv":
            continue
        match = RSYNC_TEMP_RE.match(entry.name)
        if match:
            temporary[match.group(1)] = entry.stat().st_size
        else:
            finished[entry.name] = entry.stat().st_size
    return sum(temporary.get(name, finished.get(name, 0)) for name in set(finished) | set(temporary))


def ffmpeg_progress(path, duration_s):
    """Fraction done from an ffmpeg -progress file (last out_time_us), or None."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4096))
            tail = f.read().decode("ascii", "replace")
    except OSError:
        return None
    vals = re.findall(r"out_time_us=(\d+)", tail)
    if not vals or not duration_s:
        return None
    return max(0.0, min(1.0, int(vals[-1]) / 1e6 / duration_s))


DEFAULT_CONFIG = {
    "nodes": ["cam1", "cam2", "cam3", "cam4"],
    "node_port": 8080,
    "hub_api": "http://127.0.0.1",
    "ssh_key": "/home/studio/.ssh/id_ingest",
    "state_dir": "/var/lib/hubd/ingest",
    "drive_label": "STUDIO",
    "mount_point": "/mnt/studio",
    "idle_minutes": 30,
    "poll_s": 2.0,
    "playback_idle_s": 300,     # read-only mount kept this long after the last playback request
    "x264_preset": "veryfast",
    "x264_crf": "16",
    # "conform": re-encode onto an exact 30.000 fps grid (the first way).
    # "real": -c copy, every frame at its real capture time (docs/design.md, "Ingest");
    # the render conforms the final cut instead. Default since spike E1 passed (2026-11-16).
    "video_timing": "real",
    # Phone cameras (docs/design.md, "Phones as cameras"): hubd stages their uploaded pieces here; a phone's
    # "pull" joins them in place (phone_join.py) and hard-links the result, and its "mark"
    # deletes the staging copy.
    "phones_dir": "/var/lib/hubd/phones",
    # Bounce uploads and hub mic recordings staged by hubd (hub/hubd/audio.py, scratch.py),
    # per take, in the layout they get under STUDIO/takes/<take folder>/audio/.
    "audio_dir": "/var/lib/hubd/audio",
    # Automatic bounce sync (audiosync.py): settings passed through, e.g. {"mic_latency_s": 0.074}.
    "sync": {},
    # Strip thumbnails for the editor's timeline (thumbnails.py), on the hub's SD card.
    "thumbs_dir": "/var/lib/hubd/thumbs",
    # Editing proxies for the editor's video window (proxies.py), on the hub's SD card.
    "proxies_dir": "/var/lib/hubd/proxies",
    # hubd's own state folder: the editor's waveforms and edits of a removed take go too.
    "hubd_state_dir": "/var/lib/hubd",
    "removed_check_s": 600,     # how often to look at the drive: takes deleted, added (index)
    # The editor's working cut goes to the drive this long after its last change.
    "working_edit_delay_s": 120,
    # The editor's looks (filters, effects, adjustments), shared with the editor's preview.
    "looks_path": "/opt/hubd/static/editor/looks.json",
    # The border and logo the editor's "Border & logo" switch puts on top (hub/tools/make_brand_frame.py).
    "brand_dir": "/opt/hubd/static/editor/brand",
    # Outfit, for the video's title sequence (title_render.py); the editor's preview uses the same file.
    "fonts_dir": "/opt/hubd/static/shared/vendor/fonts",
    # Finished videos the editor sends to YouTube wait here for hub-upload (youtube_upload.py).
    "youtube_spool_dir": "/var/lib/hubd/youtube/uploads",
    # Phone notifications (notify.py, notices.py): the ntfy topic file, and the drive's free
    # space below which it says the drive is nearly full.
    "ntfy_topic_path": notify.DEFAULT_TOPIC_PATH,
    "notify_drive_free_gb": 30,
}
TAKE_RE = re.compile(r"^\d{8}-\d{6}$")
AUDIO_RETRY_S = 60                             # after a copy to the drive that failed
RENDER_BYTES_PER_S = 15e6                      # a finished video at most: about 9 GB for 11 minutes, and some room
RENDER_SPARE_BYTES = 1e9                       # left free on the hub and the drive after a render
SONG_RE = re.compile(r"^[a-z0-9-]+$")        # a song's id, its folder's name
HERE = os.path.dirname(os.path.abspath(__file__))


def failure(error):
    """A failed thumbnail or proxy: tried again after the next hub-ingest update, not before."""
    return {"error": str(error)[-300:], "version": VERSION}


def failed_in_this_version(failed, key):
    """Has this already failed with the software as it is now? (after an update it's tried again)"""
    entry = failed.get(key)
    return isinstance(entry, dict) and entry.get("version") == VERSION


def load_config(path):
    """The defaults with the config file's values over them."""
    cfg = dict(DEFAULT_CONFIG)
    if path and os.path.exists(path):
        with open(path) as f:
            cfg.update(json.load(f))
    return cfg


# ------------------------------------------------------------------ timing maths

def grid_origin(wc_ns, tz_localtime=time.localtime):
    """(timecode, origin_ns, residual_ns): the 30 fps time-of-day grid instant at or before the first frame.

    Every camera of a take lands on the same grid.
    """
    sec = wc_ns // 1_000_000_000
    frac = wc_ns - sec * 1_000_000_000
    ff = frac * FPS // 1_000_000_000
    origin = sec * 1_000_000_000 + ff * 1_000_000_000 // FPS
    lt = tz_localtime(sec)
    return "%02d:%02d:%02d:%02d" % (lt.tm_hour, lt.tm_min, lt.tm_sec, ff), origin, wc_ns - origin


def expected_frames(residual_ns, last_pts_ms, period_ms=1000 / 30.0107):
    """Frames the conform should produce: grid slots from origin to the end of the last frame."""
    end_s = residual_ns / 1e9 + last_pts_ms / 1000.0 + period_ms / 1000.0
    return int(round(end_s * FPS))


def rough_sections(gaps, first_wc_ns=None, window_s=2.0, min_missing=3):
    """Stretches of a clip to avoid in an edit (docs/design.md, "Ingest").

    Stretches of a clip to avoid in an edit (docs/design.md, "Ingest"): any window of window_s
    seconds missing at least min_missing frames; overlapping windows merge. gaps: the manifest's
    [{"at_s", "gap_ms", "missing"}]. Times are seconds from the clip's first frame, plus hub wall
    clock (ns) when first_wc_ns is known.
    """
    ev = sorted((g["at_s"], g["at_s"] + g["gap_ms"] / 1000.0, g["missing"]) for g in gaps or [] if g.get("missing"))
    spans = []
    for i, (t0, _, _) in enumerate(ev):
        group = [e for e in ev[i:] if e[0] <= t0 + window_s]
        if sum(e[2] for e in group) >= min_missing:
            spans.append([t0, max(e[1] for e in group)])
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out = []
    for a, b in merged:
        sec = {"start_s": round(a, 3), "end_s": round(b, 3),
               "missing": sum(e[2] for e in ev if a <= e[0] <= b)}
        if first_wc_ns:
            sec["start_wallclock_ns"] = first_wc_ns + int(a * 1e9)
            sec["end_wallclock_ns"] = first_wc_ns + int(b * 1e9)
        out.append(sec)
    return out


def read_pts(path):
    """The frame times (ms) in a camera's video.pts."""
    with open(path) as f:
        return [float(line) for line in f if line.strip() and not line.startswith("#")]


def sha256_file(path, chunk=1 << 20):
    """The file's SHA-256, read in pieces."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ process control

class Paused(Exception):
    """The rig became busy; the current step will be retried later."""


class Runner:
    """Runs external commands; pauses/kills them when the rig gets busy. Fakeable."""

    def __init__(self, busy, poll=0.5, on_pause=None):
        self.busy, self.poll = busy, poll
        self.on_pause = on_pause or (lambda paused: None)   # status for the UI

    def run(self, cmd, pause="kill", nice=19, timeout=None, on_poll=None, busy=None):
        """Run a command to its end, paused or stopped while the rig is busy.

        pause='kill' (rsync: resumable) or 'stop' (ffmpeg: SIGSTOP/SIGCONT). busy(): when to, if not
        only while the rig is. on_poll() is called about every poll interval while it runs
        (progress).
        """
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             preexec_fn=lambda: os.nice(nice))
        stopped = False
        start = time.monotonic()
        while True:
            try:
                out, err = p.communicate(timeout=self.poll)
                if p.returncode:
                    raise RuntimeError("%s failed (%s): %s" % (cmd[0], p.returncode, err.strip()[-500:]))
                return out
            except subprocess.TimeoutExpired:
                pass
            if on_poll:
                try:
                    on_poll()
                except Exception:  # noqa: BLE001 - progress is cosmetic
                    pass
            if timeout and time.monotonic() - start > timeout:
                p.kill()
                p.wait()
                raise RuntimeError("%s timed out" % cmd[0])
            b = (busy or self.busy)()
            if b and pause == "kill":
                p.kill()
                p.wait()
                raise Paused()
            if b and not stopped:
                p.send_signal(signal.SIGSTOP)
                stopped = True
                self.on_pause(True)
            elif not b and stopped:
                p.send_signal(signal.SIGCONT)
                stopped = False
                self.on_pause(False)


# ------------------------------------------------------------------ drive

class Drive:
    """The STUDIO drive: found by label, checked on plug-in.

    Mounted read-write only while writing, read-only while someone plays a file back in the hub UI,
    otherwise unmounted. A read-only mount never marks exFAT dirty, so pulling the drive then is
    harmless.
    """

    def __init__(self, cfg, sh=None):
        self.label, self.mp = cfg["drive_label"], cfg["mount_point"]
        self.sh = sh or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True))
        self.dev_path = "/dev/disk/by-label/" + self.label
        self.checked_dev = None
        self.dirty = False

    def present(self):
        """Is a drive with our label plugged in?"""
        return os.path.exists(self.dev_path)

    def filesystem_id(self):
        """The drive's filesystem UUID (from /dev/disk/by-uuid), or None.

        Tells this drive apart from another one with the same label (e.g. the coming 1 TB drive).
        """
        device = self.device()
        try:
            for name in os.listdir("/dev/disk/by-uuid"):
                if os.path.realpath(os.path.join("/dev/disk/by-uuid", name)) == device:
                    return name
        except OSError:
            pass
        return None

    def device(self):
        """The drive's real device, such as /dev/sda1."""
        return os.path.realpath(self.dev_path)

    def mode(self):
        """'rw', 'ro' or None (not mounted)."""
        try:
            with open("/proc/mounts") as f:
                for line in f:
                    parts = line.split()
                    if parts[1] == self.mp:
                        return "ro" if "ro" in parts[3].split(",") else "rw"
        except OSError:
            pass
        return None

    def mounted(self):
        """Is it mounted, one way or the other?"""
        return self.mode() is not None

    def plug_id(self):
        """Changes on every plug-in: the device node is recreated, with a new ctime."""
        dev = self.device()
        try:
            return dev, os.stat(dev).st_ctime_ns
        except OSError:
            return dev, None

    def check(self):
        """fsck.exfat -n once per plug-in (read-only check). Returns True if clean."""
        pid = self.plug_id()
        if self.checked_dev == pid:
            return not self.dirty
        r = self.sh(["sudo", "-n", "fsck.exfat", "-n", pid[0]])
        self.checked_dev, self.dirty = pid, r.returncode != 0
        return not self.dirty

    def mount(self, rw=True):
        """Mount it read-write or read-only, or change how it's mounted."""
        want, have = ("rw" if rw else "ro"), self.mode()
        if have == want:
            return
        if have:
            if have == "rw":
                subprocess.run(["sync"])
            r = self.sh(["sudo", "-n", "mount", "-o", "remount," + want, self.mp])
        else:
            r = self.sh(["sudo", "-n", "mount", "-t", "exfat", "-o",
                         "%s,uid=%d,gid=%d,umask=022,noatime" % (want, os.getuid(), os.getgid()),
                         self.device(), self.mp])
        if r.returncode:
            raise RuntimeError("mount (%s) failed: %s" % (want, r.stderr.strip()))

    def unmount(self):
        """Write out everything and unmount it."""
        if self.mounted():
            subprocess.run(["sync"])
            r = self.sh(["sudo", "-n", "umount", self.mp])
            if r.returncode:
                raise RuntimeError("umount failed: %s" % r.stderr.strip())

    def eject(self):
        """Unmount it and switch it off, so that it can be unplugged."""
        self.unmount()
        if self.present():
            dev = re.sub(r"\d+$", "", self.device())          # /dev/sda1 -> /dev/sda
            self.sh(["sudo", "-n", "udisksctl", "power-off", "-b", dev])
        self.checked_dev = None

    def free_gb(self):
        """Free space on the drive, or None when it isn't mounted.

        (the bare mount point is on the hub's SD card, so its free space would be misleading)
        """
        if not self.mounted():
            return None
        try:
            return round(shutil.disk_usage(self.mp).free / 1e9, 1)
        except OSError:
            return None


# ------------------------------------------------------------------ ingest

class Ingest:
    """The hub's one queue of work, its state and everything done in it."""

    STEPS = ("pulled", "checked", "conformed", "verified", "written", "marked")

    def __init__(self, cfg, runner=None, drive=None, http=None, clock=time.time, notifier=None):
        self.cfg, self.clock = cfg, clock
        self.notifier = notifier or notify.from_config(cfg)
        self.sd = cfg["state_dir"]
        self.lock = threading.RLock()
        self.work = os.path.join(self.sd, "work")
        self.cmd_dir = os.path.join(self.sd, "commands")
        for d in (self.sd, self.work, self.cmd_dir):
            os.makedirs(d, exist_ok=True)
        self.http = http or HttpJson()
        self.runner = runner or Runner(
            self.rig_busy, on_pause=lambda paused: self.save(status="paused: rig busy" if paused else "ingesting"))
        self.drive = drive or Drive(cfg)
        self.drive_lock = threading.RLock()   # mount changes: ingest writes vs. the keeper thread
        self.writing_n = 0
        self.rendering = False                # a render reads the drive: keep it mounted read-only
        self.lease = os.path.join(self.sd, "playback.lease")   # touched by hubd per media request
        self.state = self._load()
        self.last_removed_check = 0.0
        self.checkpoints_seen = {}            # path -> (mtime, digest) known to be on the drive as it is
        # Nothing is running yet: drop step markers left by a previous run (restart, crash).
        for cams in self.state.get("takes", {}).values():
            for cs in cams.values():
                if isinstance(cs, dict):
                    cs.update(step=None, progress=None, step_started=None)
        self.state["current"] = None
        self.state["activity"] = None
        for job in (self.state.get("renders") or {}).values():      # interrupted by a restart
            if job.get("status") in ("rendering", "checking", "writing", "paused"):
                job.update(status="queued", progress=None)
        self.last_busy = self.state.get("last_busy", 0)
        self.manual = False
        self.audio_looked_at = float("-inf")  # audio_waits: when it last looked (monotonic)
        self.audio_retry_at = 0.0             # after a copy that failed (monotonic)
        self.last_free = self.state.get("drive_free_gb")
        if "notify" not in self.state:
            # The first run with notifications: what's already wrong was there before; only
            # say what happens from now on.
            self.state["notify"] = {"ready": [], "reported": notices.camera_problems(self.state.get("takes")),
                                    "phones_reported": ["%s/%s" % (t, p) for t, p, _ in self.phones_holding()],
                                    "drive_low_sent": False}

    def drive_free(self):
        """The drive's free space.

        It is mounted only while writing or playing back, so keep the last reading while the same
        drive stays plugged in; forget it on eject or unplug.
        """
        if not self.drive.present() or self.state.get("drive") == "ejected":
            self.last_free = None
        else:
            f = self.drive.free_gb()
            if f is not None:
                self.last_free = f
        return self.last_free

    # -- persistent state (also what the UI shows)
    def _load(self):
        try:
            with open(os.path.join(self.sd, "state.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"takes": {}}

    def save(self, **status):
        """Update the state and write state.json, which hubd reads."""
        with self.lock:            # pull threads save concurrently
            self.state.update(status, version=VERSION, updated=self.clock(), last_busy=self.last_busy)
            self.state["eta_s"] = self.eta()
            self.state["all_done_s"] = self.all_done_s()      # a few hundred stats: cheap enough every 2 s
            self._saved_at = time.monotonic()
            tmp = os.path.join(self.sd, "state.json.tmp")
            with open(tmp, "w") as f:
                json.dump(self.state, f, indent=1)
            os.replace(tmp, os.path.join(self.sd, "state.json"))

    def cam_state(self, take_id, cam):
        """The record of one camera in one take, made if it's new."""
        with self.lock:
            return self.state["takes"].setdefault(take_id, {}).setdefault(cam, {"done": []})

    def record_failure(self, cs, step, error):
        """A camera-take's step failed.

        Convert and verify fail the same way every time on the same files: GIVE_UP_AFTER of those in
        a row and it's given up on.
        """
        failures = cs.setdefault("failures", {})
        if step in GIVE_UP_STEPS:
            failures[step] = failures.get(step, 0) + 1
        message = str(error)
        if failures.get(step, 0) >= GIVE_UP_AFTER:
            cs["gave_up"] = True
            message = "gave up after %d tries: %s" % (failures[step], message)
        cs.update(error=message, step=None, progress=None)

    def mark(self, take_id, cam, step, **info):
        """A step is done for this camera: note it, and what else is known now."""
        cs = self.cam_state(take_id, cam)
        (cs.get("failures") or {}).pop(step, None)        # it worked: start counting again
        if step not in cs["done"]:
            cs["done"].append(step)
        self._learn(cs, step)
        cs.update(info, error=None, step=None, progress=None, step_started=None)
        self.save()

    # -- progress and ETA (for the UI)
    def doing(self, kind=None, **fields):
        """Say what hub-ingest is working on besides the camera files themselves.

        What hub-ingest is working on besides the camera files themselves, shown on the archive's
        take cards (user, 2026-11-21: every background job visible): kind is proxy, thumbnails,
        motion, beats or audio, with take, camera, song, index and count as they apply. None:
        nothing (camera ingest, renders and syncs have their own records). Each change also brings
        the cameras' "prep" up to date (the item before is done).
        """
        with self.lock:
            self._learn_cache_rate(self.state.get("activity"))
            self.state["activity"] = (dict(fields, kind=kind, phase=fields.get("phase"), started=self.clock(),
                                           progress=None, eta_s=None) if kind else None)
        self.update_prep()
        self.save()

    CACHE_OUTPUTS = {"thumbnails": lambda self, t,
                     c: thumbnails.have_thumbnails(os.path.join(self.cfg["thumbs_dir"], t, c)),
                     "proxy": lambda self, t, c: os.path.exists(os.path.join(self.cfg["proxies_dir"], t, c + ".mp4")),
                     "motion": lambda self, t, c: os.path.exists(motion.motion_path(self.cfg["proxies_dir"], t, c))}

    def _learn_cache_rate(self, act):
        """Learn how long a camera's thumbnails, preview copy or movement readings take (forecast.py).

        When they are done, unless the rig was busy meanwhile or it didn't finish.
        """
        if not act or act.get("kind") not in self.CACHE_OUTPUTS or self.last_busy > act["started"]:
            return
        take_id, camera_id = act.get("take"), act.get("camera")
        camera = ((self.state.get("takes") or {}).get(take_id) or {}).get(camera_id) or {}
        try:
            finished = self.CACHE_OUTPUTS[act["kind"]](self, take_id, camera_id)
        except (OSError, TypeError):
            return
        if finished:
            forecast.learn(self.state.setdefault("cache_rates", {}), act["kind"],
                           self.clock() - act["started"], camera.get("duration_s") or 0)

    def done_doing(self):
        """The work named by doing() is over."""
        if self.state.get("activity"):
            self.doing(None)

    def doing_progress(self, fraction, phase=None):
        """The current activity's progress (0-1) and time left; saved at most every 2 s."""
        with self.lock:                # called from the encoder's progress thread too
            act = self.state.get("activity")
            if not act:
                return
            if phase:
                act.update(phase=phase, progress=None, eta_s=None)
            else:
                act["progress"] = round(fraction, 3)
                elapsed = self.clock() - act["started"]
                act["eta_s"] = round(elapsed * (1 - fraction) / fraction) if fraction > 0.02 and elapsed > 5 else None
        if phase or time.monotonic() - getattr(self, "_saved_at", 0) >= 2:
            self.save()

    def begin(self, take_id, cam, step):
        """A step starts for this camera."""
        cs = self.cam_state(take_id, cam)
        cs.update(step=step, progress=None, step_started=self.clock(), error=None)
        self.save(current=take_id, step="%s %s" % (cam, step))

    def progress(self, take_id, cam, frac):
        """Fraction of the current step done. Saved at most every 2 s."""
        if frac is None:
            return
        cs = self.cam_state(take_id, cam)
        cs["progress"] = round(frac, 3)
        if time.monotonic() - getattr(self, "_saved_at", 0) >= 2:
            self.save()

    def rates(self):
        """Each step's seconds of work per second of video: the learned ones, else the defaults."""
        r = dict(DEFAULT_RATES)
        r.update(self.state.get("rates") or {})
        return r

    def _learn(self, cs, step):
        """Update the step's seconds-per-video-second from this run.

        Unless the rig was busy meanwhile (paused time would spoil it) or the take is too short to
        tell.
        """
        t0, dur = cs.get("step_started"), cs.get("duration_s") or 0
        if cs.get("step") != step or not t0 or dur < 20 or self.last_busy > t0:
            return
        k = max(0.0, self.clock() - t0 - STEP_OVERHEAD_S) / dur
        rates = self.state.setdefault("rates", {})
        old = rates.get(step, DEFAULT_RATES[step])
        rates[step] = round(0.6 * old + 0.4 * k, 4)

    def cam_eta(self, cs):
        """Seconds left for one camera-take, or None if it has stopped on an error."""
        if cs.get("error") and not cs.get("step"):
            return None
        rates, dur, done = self.rates(), cs.get("duration_s") or 0, cs.get("done", [])
        left = 0.0
        for step in self.STEPS:
            if step in done:
                continue
            est = rates[step] * dur + STEP_OVERHEAD_S
            if step == cs.get("step") and cs.get("step_started"):
                el = max(0.0, self.clock() - cs["step_started"])
                p = cs.get("progress")
                est = el * (1 - p) / p if p and p > 0.03 and el > 5 else max(est - el, 1.0)
            left += est
        return left

    def eta(self):
        """Seconds until the cameras' files still waiting are on the drive, or None."""
        total, any_ = 0.0, False
        for t, cams in self.state.get("takes", {}).items():
            for c, cs in cams.items():
                if not isinstance(cs, dict) or "marked" in cs.get("done", []):
                    continue
                e = self.cam_eta(cs)
                cs["eta_s"] = None if e is None else round(e)
                if e is not None:
                    total, any_ = total + e, True
        return round(total) if any_ else None

    # -- the archive's "all done by" (forecast.py)
    RENDER_ACTIVE = ("queued", "rendering", "paused", "checking")

    def all_done_s(self):
        """Seconds until everything queued is done if the rig is left alone, or None when nothing is left.

        Never stops a save: a problem only leaves the time out.
        """
        try:
            return self._all_done_s()
        except (OSError, ValueError, KeyError, TypeError) as e:
            sys.stderr.write("all done by: %s\n" % e)
            return None

    def _all_done_s(self):
        takes = self.state.get("takes") or {}
        cache_rates = dict(forecast.DEFAULT_CACHE_RATES, **(self.state.get("cache_rates") or {}))

        # The takes still to ingest: their cameras (eta() has each one's time left), then the
        # caches each camera gets once its take is on the drive.
        camera_work, caches_s = [], 0.0
        for take_id, take in sorted(takes.items()):
            cameras = [cs for cs in take.values() if isinstance(cs, dict) and "done" in cs]
            going = [cs for cs in cameras if "marked" not in cs["done"] and cs.get("eta_s") is not None]
            if going:
                camera_work.append((take_id, sum(cs["eta_s"] for cs in going)))
            if not take.get("complete") and self.wants_caches(take):
                for cs in cameras:
                    if cs in going or "marked" in cs["done"]:      # not one ingest gave up on
                        caches_s += sum(forecast.cache_seconds(cache_rates, kind, cs.get("duration_s"))
                                        for kind in forecast.DEFAULT_CACHE_RATES)

        # The takes on the drive: what they're missing, the one being made with its time left.
        activity = self.state.get("activity") or {}

        def cache_s(kind, take_id, camera_id):
            estimate = forecast.cache_seconds(cache_rates, kind,
                                              ((takes.get(take_id) or {}).get(camera_id) or {}).get("duration_s"))
            if (activity.get("kind"), activity.get("take"), activity.get("camera")) == (kind, take_id, camera_id):
                if activity.get("eta_s") is not None:
                    return activity["eta_s"]
                return max(estimate - (self.clock() - activity["started"]), 1.0)
            return estimate
        caches_s += sum(cache_s("thumbnails", t, c) for t, c in self.thumbnails_pending())
        caches_s += sum(cache_s("proxy", t, c) + cache_s("motion", t, c) for t, c in self.proxies_pending())
        caches_s += sum(cache_s("motion", t, c) for t, c in self.motion_pending())

        # Renders: the running one with its own time left; queued ones from their length.
        jobs = self.state.get("renders") or {}
        render_rates = forecast.render_rates(jobs.values())
        video_bytes_per_s = forecast.video_bytes_per_s(
            [video for songs in (self.state.get("videos") or {}).values() for made in songs.values() for video in made])
        renders = []
        for _, job in sorted(jobs.items()):
            if job.get("status") not in self.RENDER_ACTIVE:
                continue
            kind = job["kind"]
            video_s = job.get("length_s") or self.render_video_s(job)
            seconds = render_rates[kind] * video_s
            if job["status"] != "queued":
                seconds = job["eta_s"] if job.get("eta_s") is not None else \
                    max(seconds - (self.clock() - (job.get("started") or self.clock())), 60.0)
            renders.append({"take": job["take"], "seconds": seconds,
                            "ready": bool((takes.get(job["take"]) or {}).get("complete")),
                            "youtube": kind == "edit" and bool(job.get("youtube")),
                            "upload_bytes": video_bytes_per_s * video_s})

        # hub-upload's queue: what's left of each video handed to it.
        spool = self.cfg.get("youtube_spool_dir")
        uploads_bytes = 0.0
        for name in sorted(os.listdir(spool)) if spool and os.path.isdir(spool) else []:
            record = youtube_upload.read_record(spool, name[:-len(".json")]) if name.endswith(".json") else None
            if record and record.get("status") in youtube_upload.WAITING:
                uploads_bytes += (record.get("bytes") or 0) * (1 - (record.get("progress") or 0))

        syncs = sum(1 for job in (self.state.get("syncs") or {}).values() if job.get("status") in ("queued", "syncing"))
        beats = len(self.beats_pending())
        wait_s = 0.0
        if not self.manual and (camera_work or renders or caches_s):     # ingest's idle wait
            wait_s = max(0.0, self.cfg["idle_minutes"] * 60 - (self.clock() - self.last_busy))
        left = forecast.seconds_left(wait_s=wait_s, syncs=syncs, beats=beats, takes=camera_work, renders=renders,
                                     caches_s=caches_s, uploads_bytes=uploads_bytes)
        return round(left) if left > 0 else None

    def edit_of(self, job):
        """What to render: the checkpoint made when the video was asked for.

        The edit may have changed since (user, 2026-12-31). For a request without a checkpoint, the
        edit as it is.
        """
        hubd_state = self.cfg["hubd_state_dir"]
        if job.get("checkpoint"):
            folder = checkpoint_files.folder_of(os.path.join(hubd_state, checkpoint_files.FOLDER), job["take"],
                                                job["song"])
            found = checkpoint_files.read(os.path.join(folder, job["checkpoint"] + ".json"))
            if found is None:
                raise OSError("the checkpoint it was to be made from is gone (%s)" % job["checkpoint"])
            edit = dict(found["edit"], checkpoint=job["checkpoint"], song_version=found["bounce_version"])
            if found.get("bounce_start_ns") is not None:             # where the audio was then
                edit["bounce_start_ns"] = found["bounce_start_ns"]
            return edit
        with open(os.path.join(hubd_state, "edits", job["take"], job["song"] + ".json")) as f:
            return json.load(f)

    def render_video_s(self, job):
        """A queued render's length in seconds of video, before it's planned.

        The edit's video (from its start to its end) or its story; 10 min if it can't be read.
        """
        try:
            edit = self.edit_of(job)
            if job["kind"] == "story":
                start, end = story_render.story_range_ns(edit)
            else:
                start, end = edit.get("trim_ns") or edit["range_ns"]
            return max(0.0, (end - start) / 1e9)
        except (OSError, ValueError, KeyError, TypeError):
            return 600.0

    def register(self, todo):
        """Put every pending camera-take in the state, so the UI can list the queue."""
        for take_id, cams in todo.items():
            for cam, m in cams.items():
                cs = self.cam_state(take_id, cam)
                cs["duration_s"] = m.get("duration_s") or (m.get("frames") or 0) / 30.0
                cs["frames_cam"] = m.get("frames")
                cs["dropped"] = m.get("dropped_frames")
                if m.get("label"):
                    cs["label"] = m["label"]
                cs["rough"] = rough_sections(m.get("gaps"), m.get("first_frame_wallclock_ns"))
                files = m.get("files") or {}
                cs["src_bytes"] = sum(files.get(n, 0) for n in ("video.h264", "video.pts")) or None

    # -- rig
    def rig_status(self):
        """hubd's status, or None when it doesn't answer."""
        try:
            return self.http.get(self.cfg["hub_api"] + "/api/status")
        except Exception:  # noqa: BLE001 - hubd down: be safe, treat as busy
            return None

    def rig_busy(self):
        """Is anything recording or on air? Yes too when hubd can't be asked."""
        st = self.rig_status()
        # live: the phones may be on air alone
        busy = st is None or st.get("state") != "idle" or bool(st.get("live")) or any(
            # "snapshot": a still for the hub's cameras view (focus help, the Pis' picture). It
            # doesn't touch the files ingest pulls, so it mustn't pause ingest.
            (n.get("status") or {}).get("mode") not in (None, "idle", "snapshot") for n in st.get("nodes", {}).values())
        if busy:
            self.last_busy = self.clock()
        return busy

    def should_run(self):
        """May camera ingest run now? (yes or no, and why not)"""
        if self.rig_busy():
            return False, "rig busy"
        if not self.drive.present():
            return False, "no %s drive" % self.cfg["drive_label"]
        if not self.drive.check():
            return False, "drive needs repair (fsck)"
        idle_for = self.clock() - self.last_busy
        if not self.manual and idle_for < self.cfg["idle_minutes"] * 60:
            return False, "waiting for %d min idle" % self.cfg["idle_minutes"]
        return True, "ingesting"

    # -- drive mounting: rw only while writing, ro while someone plays back, else unmounted
    def viewing(self):
        """Has someone played a take back from the drive in the last few minutes?"""
        try:
            return self.clock() - os.path.getmtime(self.lease) < self.cfg["playback_idle_s"]
        except OSError:
            return False

    def settle_drive(self):
        """Outside a write: read-only if a playback lease is fresh, otherwise unmounted."""
        with self.drive_lock:
            if self.writing_n:
                return
            if ((self.viewing() or self.rendering) and self.state.get("drive") != "ejected"
                    and self.drive.present() and self.drive.check()):
                self.drive.mount(rw=False)
            else:
                self.drive.unmount()

    @contextlib.contextmanager
    def writing(self):
        """Context: the drive mounted read-write, once it has been found present and healthy."""
        with self.drive_lock:
            # Re-check here, not only at the start of a round: the drive may have been
            # pulled and plugged back in (possibly damaged) while a long conform ran.
            if not self.drive.present():
                raise RuntimeError("no %s drive" % self.cfg["drive_label"])
            if not self.drive.check():
                raise RuntimeError("drive needs repair (fsck): not writing to it")
            self.writing_n += 1
            try:
                self.drive.mount(rw=True)
            except Exception:
                self.writing_n -= 1
                raise
        try:
            yield
        finally:
            with self.drive_lock:
                self.writing_n -= 1
                try:
                    self.settle_drive()
                except RuntimeError as e:   # e.g. busy; the keeper retries
                    sys.stderr.write("settle drive: %s\n" % e)

    def keep_drive(self, stop, every=1.0):
        """Thread: follows playback leases even while a long conform runs."""
        last = None
        while not stop.is_set():
            try:
                self.settle_drive()
                err = None
            except Exception as e:  # noqa: BLE001
                err = str(e)
            if err != last and err:
                sys.stderr.write("drive keeper: %s\n" % err)
            last = err
            stop.wait(every)

    # -- commands from hubd
    def take_commands(self, syncs=False):
        """hubd's requests, oldest first: the audio syncs (do_audio), or all the others."""
        out = []
        for name in sorted(os.listdir(self.cmd_dir)):
            if name.endswith(".tmp") or name.endswith("sync.json") != syncs:
                continue                      # .tmp: hubd is still writing it
            p = os.path.join(self.cmd_dir, name)
            try:
                with open(p) as f:
                    out.append(json.load(f))
            except (OSError, ValueError):
                pass
            os.remove(p)
        return out

    # -- one thing at a time, by priority (user, 2026-12-31): audio, then videos, then ingest
    #
    # Nothing runs side by side (the hub has 1 GB: a render and a sync don't fit together).
    # Audio takes seconds, so it goes first wherever the work is: long jobs suspend themselves
    # for it (pausing_for_audio) and go on. A video or another request waits for the camera or
    # preview copy being worked on, and comes before the next one (give_way).
    def commands_waiting(self):
        """A request from hubd is waiting (a render, a delete, an eject …), other than a sync."""
        try:
            return any(not name.endswith((".tmp", "sync.json")) for name in os.listdir(self.cmd_dir))
        except OSError:
            return False

    def give_way(self):
        """Between two steps of long work: is there something that goes first?

        Does the audio that came in, and tells whether to stop here for a request or a video, which
        the next round then starts with.
        """
        self.do_audio()
        return self.commands_waiting() or self.renders_ready()

    def something_waits(self):
        """Is there anything to do before ingest?

        (Cameras are copied in threads of their own, which can't do it themselves: they stop, and go
        on from there next round.)
        """
        return self.audio_waits() or self.commands_waiting() or self.renders_ready()

    def audio_waits(self):
        """audio_work() for loops that ask all the time: looks at most every 2 s."""
        if time.monotonic() - self.audio_looked_at < 2:
            return False
        self.audio_looked_at = time.monotonic()
        return self.audio_work()

    def audio_work(self):
        """Is there any audio work that can be done now?"""
        return bool(any(name.endswith("sync.json") for name in os.listdir(self.cmd_dir)) or self.syncs_ready()
                    or self.beats_pending() or self.songs_to_clean() and self.drive_usable() or self.audio_to_copy())

    def drive_usable(self):
        """Is the drive there, not ejected and healthy?"""
        return self.drive.present() and self.state.get("drive") != "ejected" and self.drive.check()

    def do_audio(self):
        """All the audio work there is: syncs, beats, deleted songs, and copies to the drive.

        Needs a quiet rig, not 30 minutes of it. Also called in the middle of other work, whose
        place on the page it gives back.
        """
        for doc in self.take_commands(syncs=True):
            self.queue_sync(doc)
        if self.rig_busy():
            return
        before = self.state.get("activity"), self.state.get("step")
        try:
            self.run_syncs()
            self.run_beat_analyses(self.beats_pending())
            self.clean_deleted_songs()
            self.copy_new_audio()
        finally:
            if (self.state.get("activity"), self.state.get("step")) != before:
                with self.lock:
                    self.state["activity"], self.state["step"] = before
                self.save()

    def pausing_for_audio(self, is_busy):
        """A long job's "must I wait?" that also lets audio go first.

        It answers yes once, so that the job suspends its processes, and does the audio when asked
        again.
        """
        suspended = False

        def must_wait():
            nonlocal suspended
            if is_busy():
                suspended = True
                return True
            if suspended or self.audio_waits():
                if not suspended:
                    suspended = True
                    return True
                self.do_audio()
            suspended = False
            return False
        return must_wait

    def eject_requested(self):
        """An Eject is waiting (checked during a render, which then gives way)."""
        try:
            return any(n.endswith("-eject.json") for n in os.listdir(self.cmd_dir))
        except OSError:
            return False

    def handle_commands(self):
        """Do or queue what hubd asked for in the commands folder."""
        for doc in self.take_commands():
            c = doc.get("cmd")
            if c == "render":
                self.queue_render(doc)
            elif c == "sync":
                self.queue_sync(doc)
            elif c == "delete_take":
                self.queue_delete(doc)
            elif c == "thumbs":              # the editor opened a take without thumbnails: don't wait 30 min
                self.manual = True
                take = (self.state.get("takes") or {}).get(doc.get("take") or "")
                if take is not None and take.get("adopted"):
                    take["caches_wanted"] = True     # a take that came in on the drive: make its caches now
            elif c == "start":
                self.manual = True
            elif c == "eject":
                with self.drive_lock:
                    try:
                        os.remove(self.lease)
                    except OSError:
                        pass
                    self.drive.eject()
                self.manual = False
                self.save(drive="ejected")

    # -- discovery
    def node_url(self, cam, path):
        """The address of a path on a camera's camnode."""
        return "http://%s.local:%d%s" % (cam, self.cfg["node_port"], path)

    def pending(self):
        """{take_id: {cam: manifest}} for takes on cameras that are not verified yet."""
        out = {}
        for cam in self.cfg["nodes"]:
            try:
                takes = self.http.get(self.node_url(cam, "/takes"))
            except Exception:  # noqa: BLE001 - camera offline: skip it this round
                continue
            for m in takes:
                if m.get("verified"):
                    continue
                if self.deleted_on_hub_page(m["take_id"]):
                    self.delete_on_camera(m["take_id"], cam)     # left there: it was offline at the delete
                    continue
                cs = self.state["takes"].get(m["take_id"], {}).get(cam, {})
                if "marked" in cs.get("done", []) or cs.get("gave_up"):
                    continue
                out.setdefault(m["take_id"], {})[cam] = m
        for take_id, part, m in self.phone_takes():
            if "marked" not in self.state["takes"].get(take_id, {}).get(part, {}).get("done", []):
                out.setdefault(take_id, {})[part] = m
        return dict(sorted(out.items()))

    def phone_takes(self):
        """Yields (take_id, part, manifest) for every complete phone recording staged by hubd.

        Every piece is on the hub, joined or not yet. Incomplete ones (pieces still on the phone)
        wait until the phone sends the rest.
        """
        root = self.cfg.get("phones_dir")
        if not root or not os.path.isdir(root):
            return []
        out = []
        for take_id in sorted(os.listdir(root)):
            if not TAKE_RE.match(take_id):
                continue
            for part in sorted(os.listdir(os.path.join(root, take_id))):
                try:
                    with open(os.path.join(root, take_id, part, "manifest.json")) as f:
                        m = json.load(f)
                except (OSError, ValueError):
                    continue
                if m.get("source") == "phone" and m.get("complete") and m.get("frames"):
                    out.append((take_id, part, m))
        return out

    def phone_src(self, take_id, cam):
        """The staging folder if this camera-take is a phone's, else None."""
        root = self.cfg.get("phones_dir")
        d = os.path.join(root, take_id, cam) if root else None
        return d if d and os.path.isfile(os.path.join(d, "manifest.json")) and not cam.startswith("cam") else None

    # -- steps
    def cam_dir(self, take_id, cam):
        """The work folder for one camera's files, made if it's missing."""
        d = os.path.join(self.work, take_id, cam)
        os.makedirs(d, exist_ok=True)
        return d

    def pull(self, take_id, cam):
        """Copy a camera's files to the hub, going on where an earlier try stopped."""
        src = self.phone_src(take_id, cam)
        if src:
            return self.pull_phone(take_id, cam, src)
        ssh = "ssh -i %s -o BatchMode=yes -o ConnectTimeout=10" % self.cfg["ssh_key"]
        # rrsync on the camera roots paths at /var/lib/camnode/takes.
        d = self.cam_dir(take_id, cam)
        want = self.cam_state(take_id, cam).get("src_bytes")

        def poll():
            if want:
                self.progress(take_id, cam, min(1.0, pulled_bytes(d) / want))
        self.runner.run(["rsync", "-a", "--partial", "--timeout=60", "-e", ssh,
                         "--include=video.h264", "--include=video.pts", "--include=manifest.json",
                         "--exclude=*", "%s.local:%s/" % (cam, take_id), d + "/"],
                        pause="kill", on_poll=poll, busy=lambda: self.rig_busy() or self.something_waits())
        self.mark(take_id, cam, "pulled")

    def pull_phone(self, take_id, cam, src):
        """Bring in a phone's recording, which is already on the hub, in pieces.

        Join them in the staging folder (phone_join.py), then hard-link the result into the work
        folder (same filesystem, no copy).
        """
        phone_join.join(src, progress=lambda frac: self.progress(take_id, cam, frac))
        d = self.cam_dir(take_id, cam)
        for n in ("video.h264", "video.pts", "manifest.json"):
            dst = os.path.join(d, n)
            if os.path.exists(dst):
                os.remove(dst)
            try:
                os.link(os.path.join(src, n), dst)
            except OSError:
                shutil.copy2(os.path.join(src, n), dst)
        self.mark(take_id, cam, "pulled")

    def check_source(self, take_id, cam, man):
        """Check the copied video against the camera's checksum (a phone's against its frame count)."""
        if man.get("source") == "phone":
            # No transfer to check: the hub joined these files itself. Check they agree.
            n = len(read_pts(os.path.join(self.cam_dir(take_id, cam), "video.pts")))
            if n != man.get("frames"):
                raise RuntimeError("phone take has %d frame times, manifest says %s" % (n, man.get("frames")))
            return self.mark(take_id, cam, "checked")
        want = (man.get("sha256") or {}).get("video.h264")
        if not want:
            raise RuntimeError("camera has not finished hashing yet")
        got = sha256_file(os.path.join(self.cam_dir(take_id, cam), "video.h264"))
        if got != want:
            # Corrupt or partial copy: drop it so the next pull starts clean.
            os.remove(os.path.join(self.cam_dir(take_id, cam), "video.h264"))
            self.cam_state(take_id, cam)["done"] = []
            raise RuntimeError("sha256 mismatch after pull; will re-pull")
        self.mark(take_id, cam, "checked")

    def out_name(self, take_id, cam):
        """The camera's .mov on the hub, before it goes to the drive."""
        return os.path.join(self.work, take_id, "%s.mov" % cam)

    def conform(self, take_id, cam, man):
        """Make the .mov: rewrapped with real frame times, or re-encoded onto the 30 fps grid."""
        if self.cfg.get("video_timing") == "real":
            return self.rewrap(take_id, cam, man)
        d = self.cam_dir(take_id, cam)
        tc, origin, residual = grid_origin(man["first_frame_wallclock_ns"])
        mkv = os.path.join(d, "ts.mkv")
        self.runner.run(["mkvmerge", "-q", "-o", mkv, "--timestamps", "0:" + os.path.join(d, "video.pts"),
                         os.path.join(d, "video.h264")], pause="stop")
        out = self.out_name(take_id, cam)
        # The residual (first frame's offset from its grid slot) goes on the input with
        # -itsoffset, not as setpts in the filter: on phone footage (uneven frame spacing,
        # nominal rate guessed at 30.49) setpts left ~5% of frames with duplicate times and
        # ffmpeg dropped them (2026-11-15, Pixel 9a: 584 of 612). Pi output is unchanged
        # (bit-identical on take 20261115-231111). mkvmerge's timestamps start at 0.
        vf = "fps=fps=%d:start_time=0:round=near" % FPS
        prog = os.path.join(d, "progress.txt")
        dur = man.get("duration_s") or 0
        self.runner.run(["ffmpeg", "-nostdin", "-v", "error", "-progress", prog, "-y",
                         "-itsoffset", "%.6f" % (residual / 1e9), "-i", mkv, "-map", "0:v", "-vf", vf,
                         "-c:v", "libx264", "-preset", self.cfg["x264_preset"], "-crf", self.cfg["x264_crf"],
                         "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "30000",
                         "-timecode", tc, "-metadata", "title=%s %s" % (take_id, man.get("label") or cam),
                         "-metadata", "comment=studio-multicam %s; conformed to 30.000 fps" % VERSION,
                         "-movflags", "+faststart", "-f", "mov", out + ".tmp"], pause="stop",
                        on_poll=lambda: self.progress(take_id, cam, ffmpeg_progress(prog, dur)))
        os.replace(out + ".tmp", out)
        os.remove(mkv)
        self.mark(take_id, cam, "conformed", timecode=tc, timing="conform")

    def rewrap(self, take_id, cam, man):
        """Rewrap a camera's video into .mov with every frame at its real time, without re-encoding.

        -c copy into .mov with every frame at its real time: video.pts (µs precision) via mkvmerge
        at a 1 µs timestamp scale, then the first frame's offset from its 30 fps timecode slot
        (residual) as -itsoffset. The mov keeps it as an edit list, which is in the movie timescale,
        so that is 90 kHz too (the default 1000 rounds to whole ms). Spike E1 (2026-11-16): every
        frame within 6 µs, gaps included.
        """
        d = self.cam_dir(take_id, cam)
        tc, origin, residual = grid_origin(man["first_frame_wallclock_ns"])
        mkv = os.path.join(d, "ts.mkv")
        self.runner.run(["mkvmerge", "-q", "-o", mkv, "--timestamp-scale", "1000",
                         "--timestamps", "0:" + os.path.join(d, "video.pts"),
                         os.path.join(d, "video.h264")], pause="stop")
        out = self.out_name(take_id, cam)
        self.runner.run(["ffmpeg", "-nostdin", "-v", "error", "-y",
                         "-itsoffset", "%.6f" % (residual / 1e9), "-i", mkv, "-map", "0:v", "-c", "copy",
                         "-video_track_timescale", str(TIMESCALE), "-movie_timescale", str(TIMESCALE),
                         "-timecode", tc, "-metadata", "title=%s %s" % (take_id, man.get("label") or cam),
                         "-metadata", "comment=studio-multicam %s; real frame times (copy)" % VERSION,
                         "-movflags", "+faststart", "-f", "mov", out + ".tmp"], pause="stop")
        os.replace(out + ".tmp", out)
        os.remove(mkv)
        self.mark(take_id, cam, "conformed", timecode=tc, timing="real")

    def verify(self, take_id, cam, man):
        """Check the .mov: its frames, its timecode and that all of it decodes."""
        if self.cam_state(take_id, cam).get("timing") == "real":
            return self.verify_real(take_id, cam, man)
        d = self.cam_dir(take_id, cam)
        out = self.out_name(take_id, cam)
        tc, origin, residual = grid_origin(man["first_frame_wallclock_ns"])
        pts = read_pts(os.path.join(d, "video.pts"))
        # A phone's frame period is its own (measured), not the Pi sensor's.
        fps_in = man.get("fps_measured") if man.get("source") == "phone" else None
        want = expected_frames(residual, pts[-1], 1000 / fps_in) if fps_in else expected_frames(residual, pts[-1])
        info = json.loads(self.runner.run(
            ["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
             "stream=nb_read_packets,avg_frame_rate:stream_tags=timecode", "-of", "json", out], pause="stop"))
        st = info["streams"][0]
        got = int(st["nb_read_packets"])
        problems = []
        # Phones: uneven frame spacing makes the last frame's end fuzzier, so allow ±2
        # (still catches real loss); Pi cameras stay at ±1.
        if abs(got - want) > (2 if man.get("source") == "phone" else 1):
            problems.append("frames %d, expected %d" % (got, want))
        if st.get("avg_frame_rate") != "30/1":
            problems.append("frame rate %s" % st.get("avg_frame_rate"))
        if (st.get("tags") or {}).get("timecode") != tc:
            problems.append("timecode %s, expected %s" % ((st.get("tags") or {}).get("timecode"), tc))
        # Full decode: catches a damaged encode.
        prog = os.path.join(d, "progress.txt")
        dur = man.get("duration_s") or 0
        self.runner.run(["ffmpeg", "-nostdin", "-v", "error", "-progress", prog, "-i", out, "-f", "null", "-"],
                        pause="stop", on_poll=lambda: self.progress(take_id, cam, ffmpeg_progress(prog, dur)))
        if problems:
            raise RuntimeError("verify failed: " + "; ".join(problems))
        repeated = got - len(pts)
        self.mark(take_id, cam, "verified", frames_out=got, frames_in=len(pts), repeated=repeated,
                  dropped=man.get("dropped_frames"), sha256=sha256_file(out))

    def verify_real(self, take_id, cam, man):
        """Check a rewrapped camera: exactly the source's frames, each at its real time.

        That is video.pts plus the residual, within TIME_TOLERANCE_MS; and the take's timecode and a
        full decode.
        """
        d = self.cam_dir(take_id, cam)
        out = self.out_name(take_id, cam)
        tc, origin, residual = grid_origin(man["first_frame_wallclock_ns"])
        pts = read_pts(os.path.join(d, "video.pts"))
        info = json.loads(self.runner.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream_tags=timecode",
             "-of", "json", out], pause="stop"))
        got = sorted(float(t) * 1000 for t in self.runner.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
             "-of", "csv=p=0", out], pause="stop").split())
        problems = []
        if len(got) != len(pts):
            problems.append("frames %d, expected %d" % (len(got), len(pts)))
        off = residual / 1e6
        err = max((abs(g - (p + off)) for g, p in zip(got, pts)), default=0.0)
        if err > TIME_TOLERANCE_MS:
            problems.append("frame times off by up to %.3f ms" % err)
        st = (info.get("streams") or [{}])[0]
        if (st.get("tags") or {}).get("timecode") != tc:
            problems.append("timecode %s, expected %s" % ((st.get("tags") or {}).get("timecode"), tc))
        prog = os.path.join(d, "progress.txt")
        dur = man.get("duration_s") or 0
        self.runner.run(["ffmpeg", "-nostdin", "-v", "error", "-progress", prog, "-i", out, "-f", "null", "-"],
                        pause="stop", on_poll=lambda: self.progress(take_id, cam, ffmpeg_progress(prog, dur)))
        if problems:
            raise RuntimeError("verify failed: " + "; ".join(problems))
        self.mark(take_id, cam, "verified", frames_out=len(got), frames_in=len(pts), repeated=0,
                  max_time_err_ms=round(err, 4), dropped=man.get("dropped_frames"), sha256=sha256_file(out))

    # -- audio: bounce uploads and the hub mic, staged by hubd
    def audio_pending(self):
        """The finished audio files that aren't on the drive yet, or have changed since.

        {take_id: [(relpath, size, mtime_ns)]}: finished files under audio_dir not on the drive yet,
        or changed since (songs.json when a version is added or chosen). Only takes ingest knows (an
        aborted take has no folder to go into).
        """
        root, out = self.cfg.get("audio_dir"), {}
        if not root or not os.path.isdir(root):
            return out
        done = self.state.setdefault("audio", {})
        for take_id in sorted(os.listdir(root)):
            if take_id not in self.state["takes"]:
                continue
            base = os.path.join(root, take_id)
            for d, _, files in os.walk(base):
                for fn in sorted(files):
                    if fn.endswith((".part", ".tmp")):
                        continue
                    p = os.path.join(d, fn)
                    st = os.stat(p)
                    rel = os.path.relpath(p, base)
                    have = done.get(take_id, {}).get(rel)
                    if not have or (have["size"], have["mtime_ns"]) != (st.st_size, st.st_mtime_ns):
                        out.setdefault(take_id, []).append((rel, st.st_size, st.st_mtime_ns))
        return out

    def audio_to_copy(self):
        """audio_pending() for takes whose folder is on the drive that's in now.

        Others wait for their ingest, or their drive.
        """
        if time.monotonic() < self.audio_retry_at or not self.drive_usable():
            return {}
        waiting = self.audio_pending()
        drive_id = self.drive.filesystem_id() if waiting else None
        takes = self.state["takes"]
        return {take_id: files for take_id, files in waiting.items()
                if (takes[take_id].get("complete") or self.on_drive(take_id))
                and takes[take_id].get("drive_id") in (None, drive_id)}

    def copy_new_audio(self):
        """New audio to the drive, right away. "audio_error" tells the page why it can't be."""
        error = None
        try:
            todo = self.audio_to_copy()
            if todo:
                self.copy_audio(todo)
            elif time.monotonic() < self.audio_retry_at:
                return
            elif not self.drive_usable() and self.audio_pending():
                error = "the %s drive isn't in the hub" % self.cfg["drive_label"]
        except Paused:
            return                            # a take or LIVE started: goes on afterwards
        except (RuntimeError, OSError) as e:
            error = str(e)[-300:]
            self.audio_retry_at = time.monotonic() + AUDIO_RETRY_S
            sys.stderr.write("audio not copied: %s\n" % e)
        if self.state.get("audio_error") != error:
            self.save(audio_error=error)

    def copy_audio(self, todo):
        """Copy the waiting audio files to the take folders on the drive."""
        need = sum(size for items in todo.values() for _, size, _ in items) / 1e9 + 0.1
        with self.writing():
            free = self.drive.free_gb()
            if free is not None and free < need:
                raise RuntimeError("drive full: %.1f GB free, need %.1f for audio" % (free, need))
            count, index = sum(len(items) for items in todo.values()), 0
            for take_id, items in todo.items():
                for rel, size, mtime_ns in items:
                    index += 1
                    self.doing("audio", take=take_id, file=os.path.basename(rel), index=index, count=count)
                    self._copy_audio_file(take_id, rel, size, mtime_ns)
        self.state["drive_free_gb"] = self.drive_free()

    def _copy_audio_file(self, take_id, rel, size, mtime_ns):
        src = os.path.join(self.cfg["audio_dir"], take_id, rel)
        dst = os.path.join(self.take_folder(take_id), "audio", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        sha = self.copy_verified(src, dst)
        self.state["audio"].setdefault(take_id, {})[rel] = {
            "size": size, "mtime_ns": mtime_ns, "sha256": sha, "path": dst}
        self.save()

    # -- takes deleted from the drive by the user
    def note_drive_of_takes(self, drive_id):
        """Remember which drive each ingested take is on (only takes whose folder is there)."""
        for take_id, take in (self.state.get("takes") or {}).items():
            if take.get("complete") and not take.get("drive_id") and os.path.isdir(self.take_folder(take_id)):
                take["drive_id"] = drive_id

    def forget_removed_takes(self):
        """Forget the takes whose folder the user deleted from their drive.

        Takes whose folder the user deleted from their drive (e.g. on the Mac) are removed from the
        hub: from the page, the queues and the hub's own copies (thumbnails, proxies, waveforms,
        edits, staged audio). Only takes known to be on the drive that is plugged in now are judged,
        so plugging in another drive removes nothing. The cameras' copies are verified, so ingest
        never pulls them again; the cameras delete them by themselves when they need the space.
        """
        drive_id = self.drive.filesystem_id()
        if not drive_id or not self.drive.mounted():
            return []
        self.note_drive_of_takes(drive_id)
        removed = []
        for take_id, take in sorted((self.state.get("takes") or {}).items()):
            if take.get("drive_id") == drive_id and not os.path.isdir(self.take_folder(take_id)):
                removed.append(take_id)
        for take_id in removed:
            self.forget_take(take_id, "deleted from the drive")
        if removed:
            self.save()
        return removed

    def forget_take(self, take_id, why):
        """Remove a take from the hub: the list, the queues and everything kept for it."""
        if not TAKE_RE.match(take_id):
            return
        take = (self.state.get("takes") or {}).pop(take_id, None) or {}
        self.state.setdefault("removed_takes", {})[take_id] = {
            "at": self.clock(), "why": why, "drive_id": take.get("drive_id")}
        for jobs in (self.state.get("renders") or {}, self.state.get("syncs") or {}):
            for key in [k for k in jobs if k.startswith(take_id + "/")]:
                del jobs[key]
        (self.state.get("audio") or {}).pop(take_id, None)
        (self.state.get("videos") or {}).pop(take_id, None)
        (self.state.get("songs_cleaned") or {}).pop(take_id, None)
        ((self.state.get("drive_index") or {}).get("takes") or {}).pop(take_id, None)
        for kind in ("thumbs", "proxies", "beats", "motion"):        # failures keyed "<take>/<camera or song>"
            failed = self.state.get(kind + "_failed") or {}
            for key in [k for k in failed if k.startswith(take_id + "/")]:
                del failed[key]
        hubd_state = self.cfg["hubd_state_dir"]
        folders = [os.path.join(self.cfg["thumbs_dir"], take_id), os.path.join(self.cfg["proxies_dir"], take_id),
                   os.path.join(hubd_state, "waveforms", take_id), os.path.join(hubd_state, "edits", take_id),
                   os.path.join(hubd_state, checkpoint_files.FOLDER, take_id),
                   os.path.join(self.cfg["audio_dir"], take_id), os.path.join(self.work, take_id),
                   os.path.join(self.work, "renders", take_id),
                   os.path.join(hubd_state, "ai_cut", "runs", take_id),
                   os.path.join(hubd_state, "ai_cut", "audio", take_id)]
        if self.cfg.get("phones_dir"):
            folders.append(os.path.join(self.cfg["phones_dir"], take_id))   # left only if ingest stopped half way
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)
        self.forget_finished_uploads(take_id)
        sys.stderr.write("take %s removed: %s\n" % (take_id, why))

    def forget_finished_uploads(self, take_id, song=None):
        """hub-upload's records of the take's (or one song's) finished (or failed) YouTube uploads.

        The videos stay on the channel; unfinished uploads are left alone (hubd refuses to delete a
        take while one is still going).
        """
        spool = self.cfg.get("youtube_spool_dir")
        prefix = "%s_%s_" % (take_id, song) if song else take_id + "_"
        for name in sorted(os.listdir(spool)) if spool and os.path.isdir(spool) else []:
            if not (name.startswith(prefix) and name.endswith(".json")):
                continue
            record = youtube_upload.read_record(spool, name[:-len(".json")])
            if record and record.get("status") in youtube_upload.WAITING:
                continue
            for leftover in (name, name[:-len(".json")] + ".mp4", name[:-len(".json")] + ".jpg"):
                try:
                    os.remove(os.path.join(spool, leftover))
                except OSError:
                    pass

    # -- takes deleted on the hub page ("delete take")
    def queue_delete(self, doc):
        """hubd has checked the take can go (ingested, on this drive, nothing running for it).

        The delete itself waits for a quiet rig (run_deletes).
        """
        take = (self.state.get("takes") or {}).get(doc.get("take") or "")
        if take is not None and TAKE_RE.match(doc["take"]):
            take.update(deleting=True, delete_error=None)
            self.save()

    def run_deletes(self):
        """Delete the takes asked for on the hub page.

        Delete the takes asked for: their folder on the drive, everything the hub keeps for them
        (forget_take) and the copies left on the cameras (a take whose ingest failed is still
        there). Waits while the rig is busy, and for the drive when part of the take is on it.
        """
        doomed = sorted(t for t, take in (self.state.get("takes") or {}).items() if take.get("deleting"))
        if not doomed or self.rig_busy():
            return []
        drive_in = self.drive.present() and self.state.get("drive") != "ejected"
        deleted = []
        for take_id in doomed:
            if not drive_in and self.on_drive(take_id):
                continue
            try:
                self.delete_take(take_id)
                deleted.append(take_id)
            except (RuntimeError, OSError) as e:
                self.state["takes"][take_id].update(deleting=False, delete_error=str(e)[-300:])
                sys.stderr.write("delete %s: %s\n" % (take_id, e))
        self.save()
        return deleted

    def songs_to_clean(self):
        """The deleted songs whose files are still there: [(take_id, song)].

        (edits on the page; songs.json's "deleted", written by hubd's audio.delete_song)
        """
        cleaned = self.state.get("songs_cleaned") or {}
        out = []
        for take_id in sorted(self.state.get("takes") or {}):
            songs = drive_records.read_json(os.path.join(self.cfg["audio_dir"], take_id, "songs.json"), {})
            out += [(take_id, song) for song in songs.get("deleted") or []
                    if SONG_RE.match(song) and song != "scratch" and song not in cleaned.get(take_id, [])]
        return out

    def clean_deleted_songs(self):
        """Remove the deleted songs' files from the drive and the hub.

        Waits for a quiet rig and the take's own drive; one cut off half way is finished on a later
        round.
        """
        waiting = self.songs_to_clean()
        if not waiting or self.rig_busy() or not self.drive.present() or self.state.get("drive") == "ejected":
            return
        drive_id = self.drive.filesystem_id()
        for take_id, song in waiting:
            if self.state["takes"][take_id].get("drive_id") not in (None, drive_id):
                continue
            try:
                with self.writing():
                    for kind in ("edits", "audio"):
                        folder = os.path.join(self.take_folder(take_id), kind, song)
                        if os.path.isdir(folder):
                            shutil.rmtree(folder)
            except (RuntimeError, OSError) as e:
                sys.stderr.write("song %s/%s not deleted yet: %s\n" % (take_id, song, e))
                continue
            self.forget_song(take_id, song)
            self.state.setdefault("songs_cleaned", {}).setdefault(take_id, []).append(song)
            self.save()
            sys.stderr.write("song %s/%s deleted on the hub page\n" % (take_id, song))

    def forget_song(self, take_id, song):
        """Everything the hub keeps for one song: jobs, records and its own copies."""
        owner = "%s/%s" % (take_id, song)
        for jobs in (self.state.get("renders") or {}, self.state.get("syncs") or {},
                     self.state.get("beats_failed") or {}):
            for key in [k for k in jobs if k.startswith((owner + "/", owner + ":"))]:
                del jobs[key]
        (self.state.get("videos") or {}).get(take_id, {}).pop(song, None)
        copied = (self.state.get("audio") or {}).get(take_id, {})
        for rel in [r for r in copied if r.startswith(song + "/")]:
            del copied[rel]
        described = ((self.state.get("drive_index") or {}).get("takes") or {}).get(take_id) or {}
        for kind in ("videos", "working_edits", "checkpoints"):
            (described.get(kind) or {}).pop(song, None)
        hubd_state = self.cfg["hubd_state_dir"]
        for folder in (os.path.join(self.cfg["audio_dir"], take_id, song),
                       os.path.join(hubd_state, checkpoint_files.FOLDER, take_id, song),
                       os.path.join(hubd_state, "ai_cut", "runs", take_id, song),
                       os.path.join(hubd_state, "ai_cut", "audio", take_id, song)):
            shutil.rmtree(folder, ignore_errors=True)
        waveforms = os.path.join(hubd_state, "waveforms", take_id)
        files = [os.path.join(hubd_state, "edits", take_id, song + ".json")]
        files += [os.path.join(waveforms, name) for name in (os.listdir(waveforms) if os.path.isdir(waveforms) else [])
                  if re.fullmatch(re.escape(song) + r"-v\d+\.json", name)]
        files += [os.path.join(self.work, "renders", take_id, "%s-%s%s" % (song, kind, end))
                  for kind in ("video", "story") for end in (".tmp.mp4", ".json", ".thumbnail.jpg")]
        for path in files:
            with contextlib.suppress(OSError):
                os.remove(path)
        self.forget_finished_uploads(take_id, song)

    def on_drive(self, take_id):
        """Is part of the take on the STUDIO drive (so its delete needs the drive)?"""
        take = self.state["takes"][take_id]
        return bool(take.get("drive_id") or take.get("adopted")
                    or take_id in ((self.state.get("drive_index") or {}).get("takes") or {})
                    or any("written" in (c.get("done") or []) for c in take.values() if isinstance(c, dict)))

    def delete_take(self, take_id):
        """Delete one take's folder on the drive, then forget it and tell the cameras."""
        take = self.state["takes"][take_id]
        if self.drive.present() and self.state.get("drive") != "ejected":
            drive_id = self.drive.filesystem_id()
            if take.get("drive_id") and take["drive_id"] != drive_id:
                raise RuntimeError("the take is on another drive")
            folder = self.take_folder(take_id)
            # Renamed first, so a drive pulled half way leaves no half take that looks real
            # (index_drive only reads folders named like takes); a leftover goes on the next try.
            doomed = os.path.join(os.path.dirname(folder), ".deleting-" + os.path.basename(folder))
            with self.writing():
                if os.path.isdir(folder):
                    os.replace(folder, doomed)
                if os.path.isdir(doomed):
                    shutil.rmtree(doomed)
        self.forget_take(take_id, "deleted on the hub page")
        for cam in self.cfg["nodes"]:
            self.delete_on_camera(take_id, cam)

    def deleted_on_hub_page(self, take_id):
        """Did the user delete this take on the hub page?"""
        return (self.state.get("removed_takes") or {}).get(take_id, {}).get("why") == "deleted on the hub page"

    def delete_on_camera(self, take_id, cam):
        """Ask a camera to delete its copy of a take deleted on the hub page.

        An offline camera stays in the record's left_on and is asked again when ingest next finds
        the take on it (pending).
        """
        record = self.state["removed_takes"][take_id]
        left = set(record.get("left_on") or [])
        try:
            self.http.post(self.node_url(cam, "/takes/%s/delete" % take_id), {})
            left.discard(cam)
        except Exception as e:  # noqa: BLE001 - camera offline (or an old camnode): try again later
            left.add(cam)
            sys.stderr.write("delete %s on %s: %s\n" % (take_id, cam, e))
        record["left_on"] = sorted(left)

    def look_at_drive(self):
        """See which takes are on the drive now, and which have gone or come.

        While the rig is idle, every removed_check_s and whenever a different drive is plugged in:
        mount read-only if needed, forget takes deleted from the drive, index what's on it and adopt
        takes this hub doesn't know.
        """
        index = self.state.get("drive_index") or {}
        present = self.drive.present() and self.state.get("drive") != "ejected"
        if index and index.get("present") != present:
            index["present"] = present              # the page greys the takes out while it's away
            self.save()
        if self.rig_busy() or not present:
            return
        drive_id = self.drive.filesystem_id()
        due = self.clock() - self.last_removed_check >= self.cfg["removed_check_s"]
        if not due and drive_id and drive_id == index.get("drive_id"):
            return
        self.last_removed_check = self.clock()
        try:
            with self.reading_drive():
                self.forget_removed_takes()
                self.index_drive(drive_id)
                self.adopt_drive_takes()
                self.import_video_edits()
        except RuntimeError:
            pass

    def index_drive(self, drive_id):
        """List what is on the drive, for the archive."""
        if not drive_id or not self.drive.mounted():
            return
        index = drive_records.index_drive(self.drive.mp, drive_id, self.clock())
        index["present"] = True
        self.state["drive_index"] = index
        self.save()

    def adopt_drive_takes(self):
        """Put takes on the drive that this hub doesn't know on the list, as ingested.

        Takes on the drive this hub doesn't know (the drive comes from another hub, or the SD card
        was set up again) join the list as ingested. Their bounces and syncs are copied back to the
        SD staging area, so sync and render work as for any take; their thumbnails and proxies wait
        until the editor opens them (wants_caches).
        """
        index = self.state.get("drive_index") or {}
        takes = self.state.setdefault("takes", {})
        adopted = []
        for take_id, described in sorted((index.get("takes") or {}).items()):
            if take_id in takes or not TAKE_RE.match(take_id):
                continue
            takes[take_id] = drive_records.adopted_take_state(described, index["drive_id"])
            (self.state.get("removed_takes") or {}).pop(take_id, None)     # it's back
            if described["videos"]:
                self.state.setdefault("videos", {})[take_id] = described["videos"]
            self.restore_audio(take_id)
            self.restore_checkpoints(take_id, described)
            adopted.append(take_id)
        if adopted:
            sys.stderr.write("adopted from the drive: %s\n" % ", ".join(adopted))
            self.save()
        return adopted

    def restore_audio(self, take_id):
        """Copy the take's audio/ from the drive to the SD staging area, unless the hub has it.

        Recorded as already on the drive, so audio_pending doesn't copy it back.
        """
        source = os.path.join(self.take_folder(take_id), "audio")
        staged = os.path.join(self.cfg["audio_dir"], take_id)
        if not os.path.isdir(source) or os.path.exists(staged):
            return
        shutil.copytree(source, staged + ".part", copy_function=shutil.copy2)
        os.replace(staged + ".part", staged)
        copied = self.state.setdefault("audio", {}).setdefault(take_id, {})
        for folder, _, files in os.walk(staged):
            for name in files:
                path = os.path.join(folder, name)
                info = os.stat(path)
                rel = os.path.relpath(path, staged)
                copied[rel] = {"size": info.st_size, "mtime_ns": info.st_mtime_ns,
                               "path": os.path.join(source, rel)}

    def restore_checkpoints(self, take_id, described):
        """Copy the take's checkpoints from the drive to the hub, where the pages read them."""
        root = os.path.join(self.cfg["hubd_state_dir"], checkpoint_files.FOLDER)
        for song, found in (described.get("checkpoints") or {}).items():
            source = os.path.join(self.take_folder(take_id), "edits", song, checkpoint_files.FOLDER)
            for name in found:
                document = checkpoint_files.read(os.path.join(source, name + ".json"))
                folder = checkpoint_files.folder_of(root, take_id, song)
                if document and not os.path.exists(os.path.join(folder, name + ".json")):
                    checkpoint_files.write(folder, document)

    def reindex_take(self, take_id):
        """Bring one take's index entry up to date (just written), if the index is this drive's."""
        index = self.state.get("drive_index") or {}
        if index.get("drive_id") and index.get("drive_id") == self.drive.filesystem_id():
            described = drive_records.describe_take(self.take_folder(take_id))
            if described:
                index.setdefault("takes", {})[take_id] = described

    @staticmethod
    def wants_caches(take):
        """Should this take have thumbnails and proxies?

        Every take ingested here; a take adopted from the drive only once the editor has opened it
        (an old drive may hold many takes).
        """
        return not take.get("adopted") or take.get("caches_wanted")

    # -- the take's lasting records on the drive
    def take_log(self):
        """hubd's take log."""
        return drive_records.read_take_log(os.path.join(self.cfg["hubd_state_dir"], "takes.json"))

    def drive_records_pending(self):
        """What to write to the drive's take folders: take records and working cuts.

        What to write to the drive's take folders: ([take_id] whose take.json lacks the current
        take-log record, [(take_id, song, path)] working cuts newer than the drive's). Only takes in
        the index of the drive that's plugged in.
        """
        index = self.state.get("drive_index") or {}
        if not index.get("present") or index.get("drive_id") != self.drive.filesystem_id():
            return [], []
        indexed = index.get("takes") or {}
        log = self.take_log()
        records = [take_id for take_id, described in sorted(indexed.items())
                   if (recording := drive_records.recording_for(log, take_id))
                   and drive_records.digest(recording) != drive_records.digest(described.get("recording"))]
        edits = []
        edits_root = os.path.join(self.cfg["hubd_state_dir"], "edits")
        for take_id, described in sorted(indexed.items()):
            folder = os.path.join(edits_root, take_id)
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                continue
            for name in names:
                if not name.endswith(".json"):
                    continue
                path = os.path.join(folder, name)
                song = name[:-len(".json")]
                if self.clock() - os.path.getmtime(path) < self.cfg["working_edit_delay_s"]:
                    continue                     # still being edited: wait for a pause
                edit = drive_records.read_json(path)
                if (isinstance(edit, dict)
                        and drive_records.digest(edit) != (described.get("working_edits") or {}).get(song)):
                    edits.append((take_id, song, path))
        return records, edits

    def checkpoints_pending(self):
        """[(take_id, song, id, document)]: checkpoints made or named since, to copy to the drive.

        Like the cuts they wait for a pause, so an evening's come over a few at a time.
        """
        root = os.path.join(self.cfg["hubd_state_dir"], checkpoint_files.FOLDER)
        out = []
        for take_id, described in sorted(((self.state.get("drive_index") or {}).get("takes") or {}).items()):
            try:
                songs = sorted(os.listdir(os.path.join(root, take_id)))
            except OSError:
                continue
            for song in songs:
                folder = checkpoint_files.folder_of(root, take_id, song)
                on_drive = (described.get("checkpoints") or {}).get(song) or {}
                for name in checkpoint_files.names_in(folder):
                    path = os.path.join(folder, name + ".json")
                    try:
                        changed = os.path.getmtime(path)
                    except OSError:
                        continue
                    seen = self.checkpoints_seen.get(path)
                    if name in on_drive and seen == (changed, on_drive[name]):
                        continue                         # looked at before, and the same as the drive's
                    document = checkpoint_files.read(path)
                    if document is None:
                        continue
                    if on_drive.get(name) == drive_records.digest(document):
                        self.checkpoints_seen[path] = (changed, on_drive[name])
                    elif self.clock() - changed >= self.cfg["working_edit_delay_s"]:
                        out.append((take_id, song, name, document))
        return out

    def import_video_edits(self):
        """Make checkpoints of the edits that lie beside older videos on the drive.

        Videos made before there were checkpoints (or on another hub) have the edit they were made
        from beside them on the drive: it becomes a checkpoint, so that the archive and the editor
        can open it. Needs the drive mounted; each video is looked at once.
        """
        root = os.path.join(self.cfg["hubd_state_dir"], checkpoint_files.FOLDER)
        made = 0
        for take_id, songs in (self.state.get("videos") or {}).items():
            folder = self.take_folder(take_id)
            if not TAKE_RE.match(take_id) or not os.path.isdir(folder):
                continue
            for song, videos in songs.items():
                for video in videos:
                    if "checkpoint" in video:
                        continue
                    path = os.path.join(folder, video["file"])
                    edit = drive_records.read_json(path[:-len(".mp4")] + ".json")
                    video["checkpoint"] = None
                    if not isinstance(edit, dict) or not edit.get("cuts"):
                        continue
                    at = (video.get("made_at") or edit.get("rendered_at") or edit.get("saved_at")
                          or os.path.getmtime(path))
                    here = checkpoint_files.folder_of(root, take_id, song)
                    video["checkpoint"] = checkpoint_files.free_id(here, at)
                    kind = "story" if video.get("format") == "story" else "video"
                    checkpoint_files.write(here, checkpoint_files.document(
                        video["checkpoint"], at, kind, edit,
                        edit.get("song_version") or video.get("bounce_version") or 1, edit.get("bounce_start_ns")))
                    made += 1
        if made:
            sys.stderr.write("made %d checkpoints from the edits beside finished videos\n" % made)
            self.save()
        return made

    def update_drive_records(self):
        """Write pending records and working cuts.

        Small files: needs only a quiet rig and the drive, not ingest's idle wait, like syncs.
        """
        if self.rig_busy() or not self.drive.present() or self.state.get("drive") == "ejected" \
                or not self.drive.check():
            return 0
        records, edits = self.drive_records_pending()
        older = self.checkpoints_pending()
        if not records and not edits and not older:
            return 0
        indexed = self.state["drive_index"]["takes"]
        log = self.take_log()
        with self.writing():
            for take_id in records:
                recording = drive_records.recording_for(log, take_id)
                path = os.path.join(self.take_folder(take_id), "take.json")
                doc = drive_records.read_json(path)
                if not isinstance(doc, dict):
                    continue
                doc["recording"] = recording
                self.write_json_on_drive(path, doc)
                indexed[take_id]["recording"] = recording
            for take_id, song, source in edits:
                edit = drive_records.read_json(source)
                folder = os.path.join(self.take_folder(take_id), "edits", song)
                os.makedirs(folder, exist_ok=True)
                self.write_json_on_drive(os.path.join(folder, drive_records.WORKING_EDIT), edit)
                indexed[take_id].setdefault("working_edits", {})[song] = drive_records.digest(edit)
            for take_id, song, name, document in older:
                folder = os.path.join(self.take_folder(take_id), "edits", song, checkpoint_files.FOLDER)
                os.makedirs(folder, exist_ok=True)
                self.write_json_on_drive(os.path.join(folder, name + ".json"), document)
                indexed[take_id].setdefault("checkpoints", {}).setdefault(song, {})[name] = (
                    drive_records.digest(document))
        self.save()
        return len(records) + len(edits) + len(older)

    @staticmethod
    def write_json_on_drive(path, value):
        """Write a file on the drive in one step (a *.part name, then a rename)."""
        part = path + ".part"
        with open(part, "w") as f:
            json.dump(value, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(part, path)

    # -- strip thumbnails for the editor (thumbnails.py)
    @contextlib.contextmanager
    def reading_drive(self):
        """Keep the drive mounted (read-only unless a write is going on) while reading it."""
        with self.drive_lock:
            if not self.drive.present() or not self.drive.check():
                raise RuntimeError("STUDIO drive not available")
            self.rendering = True                 # the drive keeper leaves it mounted meanwhile
            if not self.writing_n:
                self.drive.mount(rw=False)
        try:
            yield
        finally:
            with self.drive_lock:
                self.rendering = False

    def thumbnails_pending(self):
        """(take, camera) pairs of ingested takes that have no thumbnails yet."""
        failed = self.state.get("thumbs_failed") or {}
        out = []
        for take_id, take in sorted((self.state.get("takes") or {}).items()):
            if not take.get("complete") or not self.wants_caches(take):
                continue
            for camera_id in sorted(k for k, v in take.items() if isinstance(v, dict) and "frames_cam" in v):
                key = "%s/%s" % (take_id, camera_id)
                out_dir = os.path.join(self.cfg["thumbs_dir"], take_id, camera_id)
                if not failed_in_this_version(failed, key) and not thumbnails.have_thumbnails(out_dir):
                    out.append((take_id, camera_id))
        return out

    def make_thumbnails(self, pending):
        """Make thumbnails for each pending camera; pauses (raises) when the rig gets busy."""
        with self.reading_drive():
            for index, (take_id, camera_id) in enumerate(pending):
                if self.rig_busy():
                    raise Paused()
                if self.give_way():
                    return                        # the rest next round, after the request
                self.doing("thumbnails", take=take_id, camera=camera_id, index=index + 1, count=len(pending))
                mov = os.path.join(self.take_folder(take_id), camera_id + ".mov")
                out_dir = os.path.join(self.cfg["thumbs_dir"], take_id, camera_id)
                try:
                    thumbnails.make_thumbnails(mov, out_dir)
                except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as e:
                    self.state.setdefault("thumbs_failed", {})["%s/%s" % (take_id, camera_id)] = failure(e)
                self.save()

    # -- editing proxies for the editor (proxies.py)
    def proxies_pending(self):
        """(take, camera) pairs of ingested takes without an editing proxy yet."""
        failed = self.state.get("proxies_failed") or {}
        out = []
        # Every ingested take, newest first, without waiting for a bounce (user, 2026-11-28:
        # ingest overnight makes them, so the editor is ready as soon as the bounce is synced).
        for take_id, take in sorted((self.state.get("takes") or {}).items(), reverse=True):
            if not take.get("complete") or not self.wants_caches(take):
                continue
            for camera_id in sorted(k for k, v in take.items() if isinstance(v, dict) and "frames_cam" in v):
                path = os.path.join(self.cfg["proxies_dir"], take_id, camera_id + ".mp4")
                if not failed_in_this_version(failed, "%s/%s" % (take_id, camera_id)) and not os.path.exists(path):
                    out.append((take_id, camera_id))
        return out

    def make_proxies(self, pending):
        """Encode each pending proxy.

        The encoder is suspended while the rig is busy (a take or live session gets the CPU) and
        stopped by an Eject (it's made again later).
        """
        def rig_is_busy():
            busy = self.rig_busy()
            self.save(status="paused: rig busy" if busy else "ingesting")
            return busy
        with self.reading_drive():
            for index, (take_id, camera_id) in enumerate(pending):
                if self.give_way():
                    return                        # the rest next round, after the request
                source = os.path.join(self.take_folder(take_id), camera_id + ".mov")
                destination = os.path.join(self.cfg["proxies_dir"], take_id, camera_id + ".mp4")
                self.state["step"] = "proxy %s %s" % (take_id, camera_id)
                self.doing("proxy", take=take_id, camera=camera_id, index=index + 1, count=len(pending),
                           phase="encoding")
                camera = (self.state.get("takes") or {}).get(take_id, {}).get(camera_id) or {}
                try:
                    proxies.make_proxy(source, destination, should_pause=self.pausing_for_audio(rig_is_busy),
                                       should_stop=self.eject_requested,
                                       frames=camera.get("frames_out") or camera.get("frames_cam"),
                                       progress=self.doing_progress,
                                       checking=lambda: self.doing_progress(None, phase="checking"))
                except InterruptedError:
                    return
                except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as e:
                    self.state.setdefault("proxies_failed", {})["%s/%s" % (take_id, camera_id)] = failure(e)
                self.save()

    # -- analysis for the automatic cut (docs/editor.md, "Beats and movement"): beats.py, motion.py
    def beats_pending(self):
        """(key, bounce path, beats.json path) for every staged bounce version not analysed yet.

        Beats depend only on the bounce, so every uploaded version is analysed, synced or not.
        """
        failed = self.state.get("beats_failed") or {}
        out = []
        audio_dir = self.cfg["audio_dir"]
        for take_id in sorted(os.listdir(audio_dir)) if os.path.isdir(audio_dir) else []:
            if not TAKE_RE.match(take_id):
                continue
            take_audio = os.path.join(audio_dir, take_id)
            for song in sorted(os.listdir(take_audio)):
                song_dir = os.path.join(take_audio, song)
                if song == "scratch" or not os.path.isdir(song_dir):
                    continue
                for version in sorted(os.listdir(song_dir)):
                    version_dir = os.path.join(song_dir, version)
                    key = "%s/%s/%s" % (take_id, song, version)
                    if os.path.exists(os.path.join(version_dir, "beats.json")) or failed_in_this_version(failed, key):
                        continue
                    try:
                        with open(os.path.join(version_dir, "version.json")) as f:
                            bounce = os.path.join(version_dir, json.load(f)["filename"])
                    except (OSError, ValueError, KeyError, TypeError):
                        continue                  # still uploading, or not a version folder
                    if os.path.exists(bounce):
                        out.append((key, bounce, os.path.join(version_dir, "beats.json")))
        return out

    def output_unless_busy(self, process, poll):
        """Wait for a helper: its (output, errors), or None when the rig got busy and it was killed.

        Reads while waiting: a helper with more to say than a pipe holds would never end otherwise.
        """
        while True:
            try:
                return process.communicate(timeout=poll)
            except subprocess.TimeoutExpired:
                if self.rig_busy():
                    process.kill()
                    process.wait()
                    return None

    def run_beat_analyses(self, pending, popen=subprocess.Popen, poll=0.5):
        """Analyse each pending bounce, one at a time; stops when the rig gets busy.

        Niced, in a separate process: it holds the decoded song in memory, and hub-ingest itself
        stays small.
        """
        for index, (key, bounce, out_path) in enumerate(pending):
            if self.rig_busy():
                return
            take_id, song, version = key.split("/")
            self.state["step"] = "beats %s" % key
            self.doing("beats", take=take_id, song=song, version=version, index=index + 1, count=len(pending))
            command = ["nice", "-n", "19", sys.executable, os.path.join(HERE, "beats.py"), bounce, out_path]
            process = popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            ended = self.output_unless_busy(process, poll)
            if ended is None:
                return                            # tried again when the rig is quiet
            _, error = ended
            if process.returncode != 0:
                self.state.setdefault("beats_failed", {})[key] = failure(error or "beats.py failed")
            self.save(step=None)

    def motion_pending(self):
        """(take, camera) pairs with an editing proxy but no movement readings yet."""
        failed = self.state.get("motion_failed") or {}
        out = []
        for take_id, camera_id in self.proxied_cameras():
            key = "%s/%s" % (take_id, camera_id)
            if not failed_in_this_version(failed, key) and not os.path.exists(
                    motion.motion_path(self.cfg["proxies_dir"], take_id, camera_id)):
                out.append((take_id, camera_id))
        return out

    def proxied_cameras(self):
        """Yields (take id, camera) for every preview copy there is."""
        proxies_dir = self.cfg["proxies_dir"]
        for take_id in sorted(os.listdir(proxies_dir)) if os.path.isdir(proxies_dir) else []:
            take_dir = os.path.join(proxies_dir, take_id)
            if TAKE_RE.match(take_id) and os.path.isdir(take_dir):
                for name in sorted(os.listdir(take_dir)):
                    if name.endswith(".mp4"):
                        yield take_id, name[:-len(".mp4")]

    def measure_motion(self, pending):
        """Movement readings from each pending proxy's keyframes (cheap: a few seconds per camera-hour).

        Stops when the rig gets busy.
        """
        for index, (take_id, camera_id) in enumerate(pending):
            if self.rig_busy():
                raise Paused()
            if self.give_way():
                return                            # the rest next round, after the request
            proxy = os.path.join(self.cfg["proxies_dir"], take_id, camera_id + ".mp4")
            self.state["step"] = "motion %s %s" % (take_id, camera_id)
            self.doing("motion", take=take_id, camera=camera_id, index=index + 1, count=len(pending))
            try:
                motion.write_json(motion.motion_path(self.cfg["proxies_dir"], take_id, camera_id),
                                  motion.measure(proxy))
            except (OSError, ValueError, subprocess.CalledProcessError) as e:
                self.state.setdefault("motion_failed", {})["%s/%s" % (take_id, camera_id)] = failure(e)
            self.save(step=None)

    # -- the editor's preparation per camera, for the archive's step chips
    def update_prep(self):
        """Bring up to date where each camera of a take stands with what the editor needs.

        Where each camera of an ingested take stands with its thumbnails, preview copy and movement
        readings, as "prep" in its take record (the steps after Mark on camera): done, failed (with
        the error), waiting (made when the hub is idle) or later (an adopted take's caches wait for
        the editor to open it; movement waits for the preview copy).
        """
        failed = {kind: self.state.get(kind + "_failed") or {} for kind in ("thumbs", "proxies", "motion")}

        def step(done, failures, key, ready):
            if done:
                return {"state": "done"}
            if failed_in_this_version(failures, key):
                return {"state": "failed", "error": failures[key].get("error")}
            return {"state": "waiting" if ready else "later"}

        for take_id, take in (self.state.get("takes") or {}).items():
            if not take.get("complete"):
                continue
            wanted = bool(self.wants_caches(take))
            for camera_id, cs in take.items():
                if not (isinstance(cs, dict) and "frames_cam" in cs):
                    continue
                key = "%s/%s" % (take_id, camera_id)
                has_proxy = os.path.exists(os.path.join(self.cfg["proxies_dir"], take_id, camera_id + ".mp4"))
                proxy = step(has_proxy, failed["proxies"], key, wanted)
                cs["prep"] = {
                    "thumbnails": step(thumbnails.have_thumbnails(os.path.join(self.cfg["thumbs_dir"], take_id,
                                                                               camera_id)),
                                       failed["thumbs"], key, wanted),
                    "proxy": proxy,
                    "motion": step(os.path.exists(motion.motion_path(self.cfg["proxies_dir"], take_id, camera_id)),
                                   failed["motion"], key, proxy["state"] in ("done", "waiting")),
                }

    # -- automatic bounce sync (audiosync.py)
    def queue_sync(self, doc):
        """Put a sync asked for by hubd in the queue, unless it's there already."""
        take, song, v = doc.get("take"), doc.get("song"), doc.get("version")
        if not (TAKE_RE.match(take or "") and isinstance(v, int) and re.match(r"^[a-z0-9-]+$", song or "")):
            return
        key = "%s/%s/v%d" % (take, song, v)
        jobs = self.state.setdefault("syncs", {})
        if (jobs.get(key) or {}).get("status") in ("queued", "syncing"):
            return
        jobs[key] = {"take": take, "song": song, "version": v, "status": "queued", "queued_at": self.clock()}
        self.save()

    def run_syncs(self, popen=subprocess.Popen, poll=1.0):
        """Queued syncs, one at a time, niced, in a separate process.

        Doesn't need the drive (the audio is staged on the hub). Stops and goes back to the queue if
        the rig gets busy.
        """
        for key, job in sorted((self.state.get("syncs") or {}).items()):
            if job["status"] != "queued":
                continue
            if self.rig_busy():
                return
            job.update(status="syncing", started=self.clock(), error=None)
            self.save()
            cmd = ["nice", "-n", "19", sys.executable, os.path.join(HERE, "audiosync.py"),
                   os.path.join(self.cfg["audio_dir"], job["take"]), job["song"], str(job["version"]),
                   json.dumps(self.cfg.get("sync") or {})]
            p = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            ended = self.output_unless_busy(p, poll)
            if ended is None:
                job.update(status="queued", note="waits: a take or live session started")
                self.save()
                return
            out, err = ended
            try:
                res = json.loads(out.strip().splitlines()[-1])
            except (ValueError, IndexError):
                job.update(status="error", error=(err or out or "no output")[-400:], finished=self.clock())
                self.save()
                continue
            if res.get("failed"):
                job.update(status="needs sync", reason=res.get("reason"), finished=self.clock())
            else:
                job.update(status="synced", anchor=res.get("anchor"), confidence=res.get("confidence"),
                           finished=self.clock())
            job.pop("note", None)
            self.save()

    def syncs_ready(self):
        """Is a sync waiting?"""
        return any(j["status"] == "queued" for j in (self.state.get("syncs") or {}).values())

    # -- the editor's videos and stories (edit_render.py, story_render.py)
    def queue_render(self, doc):
        """The editor's edit as the finished video (kind "edit"), or as its Instagram story (kind "story")."""
        take, song, v = doc.get("take"), doc.get("song"), doc.get("version")
        if not (TAKE_RE.match(take or "") and isinstance(v, int) and re.match(r"^[a-z0-9-]+$", song or "")):
            return
        kind = doc.get("kind")
        if kind not in ("edit", "story"):
            return
        # A job per checkpoint they're made from, so a song can have several in the queue;
        # `version` is the bounce version that goes into the video.
        checkpoint = doc.get("checkpoint") if checkpoint_files.ID.match(str(doc.get("checkpoint") or "")) else None
        # When Generate was pressed: the video's name until the user gives it one (hubd's audio.video_key).
        asked = doc.get("asked") if TAKE_RE.match(str(doc.get("asked") or "")) else None
        key = "%s/%s:%s" % (take, song, kind)
        if checkpoint:
            key += ":" + checkpoint
        jobs = self.state.setdefault("renders", {})
        if (jobs.get(key) or {}).get("status") in ("queued", "rendering", "checking", "writing"):
            return
        jobs[key] = {"take": take, "song": song, "version": v, "kind": kind, "status": "queued",
                     "checkpoint": checkpoint, "asked": asked,
                     "queued_at": self.clock(), "progress": None, "error": None,
                     # The editor's YouTube channel for the song: the finished video goes on to
                     # hub-upload, for that channel (None: the default one, as before channels).
                     "youtube": kind == "edit" and doc.get("youtube") is True,
                     "youtube_channel": (doc.get("youtube_channel") if kind == "edit" and doc.get("youtube") is True
                                         and youtube_upload.CHANNEL_ID.match(str(doc.get("youtube_channel") or ""))
                                         else None),
                     "song_name": str(doc.get("song_name") or song)[:200], "upload": None,
                     "take_name": str(doc.get("take_name") or "")[:200] or None}     # named on the hub page
        self.manual = True                    # asked for by the user: don't wait for 30 min idle
        self.save()

    ENDED_RENDERS_KEPT = 5

    def forget_ended_renders(self, take, song, kind):
        """Drop finished renders from the jobs: they are in the song's list of videos.

        Only the newest stays as a job too (the editor shows it), with the last few that failed.
        """
        jobs = self.state.get("renders") or {}
        prefix = "%s/%s:%s" % (take, song, kind)
        of_song = [((job.get("finished") or 0, job.get("queued_at") or 0), key, job["status"])
                   for key, job in jobs.items()
                   if key == prefix or key.startswith(prefix + ":")]
        done = sorted(entry for entry in of_song if entry[2] == "done")
        failed = sorted(entry for entry in of_song if entry[2] == "error")
        for _, key, _ in done[:-1] + failed[:-self.ENDED_RENDERS_KEPT]:
            del jobs[key]

    def renders_ready(self):
        """A queued render whose take is on the drive (others wait for its ingest)."""
        return any(j["status"] == "queued" and (self.state["takes"].get(j["take"]) or {}).get("complete")
                   for j in list((self.state.get("renders") or {}).values()))

    def run_renders(self):
        """Queued renders whose take is on the drive, in the order they were asked for.

        A request from the hub page (a delete, an eject) goes between two of them.
        """
        for key, job in sorted((self.state.get("renders") or {}).items(),
                               key=lambda kj: (kj[1].get("queued_at") or 0, kj[0])):
            self.do_audio()
            if self.commands_waiting():
                return
            if job["status"] != "queued":
                continue
            t = self.state["takes"].get(job["take"]) or {}
            if not t.get("complete"):
                job["status_note"] = "waiting for the take's own ingest"
                continue
            try:
                self.render_edit_job(job)
                self.tell(notices.render_finished(job, self.names(), self.channel_name(job)))
                self.forget_ended_renders(job["take"], job["song"], job["kind"])
            except Paused:
                job["status"] = "queued"
                raise
            except render.Aborted:
                job.update(status="queued", progress=None, status_note="stopped for Eject; starts again later")
                self.save()
                return
            except Exception as e:  # noqa: BLE001 - one bad render must not stop ingest
                job.update(status="error", error=str(e)[-500:], progress=None, finished=self.clock())
                self.forget_ended_renders(job["take"], job["song"], job["kind"])
                self.save()
                self.tell(notices.render_failed(job, self.names()))

    def run_ready_renders(self):
        """Do the renders that can be done now, if there are any."""
        if self.renders_ready():
            self.save(status="ingesting", step="render")
            self.run_renders()
            self.save(step=None)

    def _audio_src(self, job, position_known=False):
        """(folder, version.json, sync.json) of the job's audio.

        position_known: the edit says where it sits, so it needn't have been synced (sync.json: {}
        then).
        """
        d = os.path.join(self.cfg["audio_dir"], job["take"], job["song"], "v%d" % job["version"])
        try:
            with open(os.path.join(d, "version.json")) as f:
                ver = json.load(f)
            if position_known:
                return d, ver, {}
            with open(os.path.join(d, "sync.json")) as f:
                sync = json.load(f)
        except (OSError, ValueError) as e:
            raise RuntimeError("song not uploaded or not synced: %s" % e) from None
        return d, ver, sync

    def render_edit_job(self, job):
        """Render the editor's edit as the finished video, or its story.

        The editor's edit as the finished video: <take>/edits/<song>/<song>-video<N>.mp4 plus the
        edit itself (.json) on the drive; never replaces a file. Kind "story": the Instagram story,
        <song>-story<N>.mp4 (story_render.py), never uploaded.
        """
        is_story = job.get("kind") == "story"
        edit = self.edit_of(job)
        audio_dir, version, sync = self._audio_src(job, position_known=edit.get("bounce_start_ns") is not None)
        bounce = os.path.join(audio_dir, sync.get("file") or version["filename"])
        edit["song_version"] = job["version"]                     # the bounce in this video
        edit["bounce_start_ns"] = int(sync.get("bounce_start_ns") or edit["bounce_start_ns"])
        with open(self.cfg["looks_path"]) as f:
            looks = json.load(f)
        out_dir = os.path.join(self.work, "renders", job["take"])
        os.makedirs(out_dir, exist_ok=True)
        base = "%s-%s" % (job["song"], "story" if is_story else "video")
        tmp = os.path.join(out_dir, base + ".tmp.mp4")
        edit_copy = os.path.join(out_dir, base + ".json")
        thumbnail = os.path.join(out_dir, base + ".thumbnail.jpg")
        try:
            if not self.still_made(job, tmp, edit_copy):
                for old in (tmp, edit_copy, thumbnail):
                    with contextlib.suppress(FileNotFoundError):
                        os.remove(old)
                self.make_video(job, edit, bounce, looks, tmp, edit_copy, thumbnail)
            self.deliver_video(job, tmp, edit_copy, thumbnail)
        except (Paused, render.Aborted):
            raise                             # goes on later: with what is made, when it's all made
        except Exception:
            for leftover in (tmp, edit_copy, thumbnail):        # gigabytes, and nothing uses them again
                with contextlib.suppress(OSError):
                    os.remove(leftover)
            raise

    @staticmethod
    def still_made(job, tmp, edit_copy):
        """Is this job's video finished already, only not on the drive yet?

        (REC or LIVE came during the copy, or hub-ingest was restarted)
        """
        made = job.get("made")
        try:
            found = os.stat(tmp)
        except OSError:
            return False
        return bool(made) and made == {"bytes": found.st_size, "mtime_ns": found.st_mtime_ns} \
            and os.path.exists(edit_copy)

    @staticmethod
    def need_space(where, free, need):
        """Raise when a video of `need` bytes doesn't fit."""
        if free is not None and free < need:
            raise RuntimeError("not enough space on %s: %.1f GB free, this video needs about %.1f GB"
                               % (where, free / 1e9, need / 1e9))

    def drive_free_bytes(self):
        """Free space on the mounted drive, or None when it can't be read."""
        free = self.drive.free_gb()
        return None if free is None else free * 1e9

    def make_video(self, job, edit, bounce, looks, tmp, edit_copy, thumbnail):
        """Render the job's video into tmp and check it; its edit and thumbnail go beside it."""
        is_story = job.get("kind") == "story"
        out_dir = os.path.dirname(tmp)
        job.pop("made", None)
        job.update(status="rendering", progress=0.0, error=None, status_note=None, started=self.clock())
        self.save(current_render=job["take"])
        started = time.monotonic()
        with self.reading_drive():
            folder = self.take_folder(job["take"])
            with open(os.path.join(folder, "take.json")) as f:
                take_doc = json.load(f)

            def progress(done, total):
                job["progress"] = round(done / total, 3) if total else None
                elapsed = time.monotonic() - started
                job["eta_s"] = round(elapsed / done * (total - done)) if done else None
                if done % 150 == 0:
                    self.save()

            def busy():
                is_busy = self.rig_busy()
                if is_busy != (job["status"] == "paused"):
                    job["status"] = "paused" if is_busy else "rendering"
                    self.save(status="paused: rig busy" if is_busy else "ingesting")
                return is_busy
            brand_dir = self.cfg["brand_dir"] if edit.get("branding") and not is_story else None
            for name in (edit_render.BRAND_BORDER, edit_render.BRAND_LOGO,
                         edit_render.BRAND_LOGO_BOX) if brand_dir else ():
                if not os.path.exists(os.path.join(brand_dir, name)):
                    raise RuntimeError("the border and logo image is missing: %s" % name)
            if title_render.is_shown(edit.get("title")) and not is_story:
                for font in (title_render.FONT, title_render.PEOPLE_FONT):
                    if not os.path.exists(os.path.join(self.cfg["fonts_dir"], font)):
                        raise RuntimeError("the title's font is missing: %s" % font)
            try:            # the bounce's bars, for the beat pulse (beats.json, next to the bounce)
                with open(os.path.join(os.path.dirname(bounce), "beats.json")) as f:
                    downbeats_s = json.load(f).get("downbeats_s") or []
            except (OSError, ValueError):
                downbeats_s = []
            renderer_class = story_render.StoryRenderer if is_story else edit_render.EditRenderer
            renderer = renderer_class(edit, take_doc, folder, bounce, edit.get("look"), looks, out_dir,
                                      busy=self.pausing_for_audio(busy), should_abort=self.eject_requested,
                                      progress=progress,
                                      brand_dir=brand_dir,
                                      brand_colour=edit.get("branding_colour") or "#ffffff",
                                      downbeats_s=downbeats_s, fonts_dir=self.cfg["fonts_dir"])
            job.update(frames=renderer.total_frames, shots=len(renderer.shots),
                       length_s=round(renderer.total_frames / render.FPS, 1))
            need = renderer.total_frames / render.FPS * RENDER_BYTES_PER_S + RENDER_SPARE_BYTES
            self.need_space("the hub", shutil.disk_usage(out_dir).free, need)
            self.need_space("the %s drive" % self.cfg["drive_label"], self.drive_free_bytes(), need)
            renderer.run(tmp)
        job.update(status="checking", progress=1.0, eta_s=None)
        self.save()
        info = render.probe_output(tmp)
        problems = []
        if info["frames"] != renderer.total_frames:
            problems.append("%d frames, expected %d" % (info["frames"], renderer.total_frames))
        if info["rate"] != "30/1":
            problems.append("frame rate %s" % info["rate"])
        size = (story_render.WIDTH, story_render.HEIGHT) if is_story else (render.W, render.H)
        if tuple(info["size"]) != size:
            problems.append("%dx%d, expected %dx%d" % (tuple(info["size"]) + size))
        job["checked"] = info
        if problems:
            raise RuntimeError("render check failed: " + "; ".join(problems))
        if not is_story and edit.get("thumbnail"):
            # The YouTube thumbnail (video_thumbnail.py): a frame of this video with the title on it.
            # A problem with it never costs the video: it's noted and the video goes on without one.
            try:
                video_thumbnail.make(tmp, edit, job.get("song_name") or job["song"],
                                     renderer.total_frames / render.FPS, self.cfg["fonts_dir"], thumbnail)
            except Exception as e:  # noqa: BLE001
                job["thumbnail_error"] = "couldn't make the thumbnail: %s" % e
        edit["rendered_at"] = self.clock()
        if job.get("asked"):
            edit["asked"] = job["asked"]
        with open(edit_copy, "w") as f:
            json.dump(edit, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        found = os.stat(tmp)
        job.update(made={"bytes": found.st_size, "mtime_ns": found.st_mtime_ns},
                   render_s=round(time.monotonic() - started))

    def deliver_video(self, job, tmp, edit_copy, thumbnail):
        """The finished video to the drive, on to YouTube when asked for, and into the lists."""
        is_story = job.get("kind") == "story"
        base = "%s-%s" % (job["song"], "story" if is_story else "video")
        with open(edit_copy) as f:
            edit = json.load(f)
        if not os.path.exists(thumbnail):
            thumbnail = None
        job.update(status="writing", progress=1.0, eta_s=None, status_note=None)
        self.save(current_render=job["take"])
        with self.writing():
            self.need_space("the %s drive" % self.cfg["drive_label"], self.drive_free_bytes(), os.path.getsize(tmp))
            # Video versions per song: <song>-video1.mp4, -video2.mp4, ... (never replaced),
            # each with its edit (.json, which names the bounce version inside); stories the same
            # way, -story1.mp4, -story2.mp4, ..., numbered on their own.
            destination_dir = os.path.join(self.take_folder(job["take"]), "edits", job["song"])
            os.makedirs(destination_dir, exist_ok=True)
            number = 1
            while os.path.exists(os.path.join(destination_dir, "%s%d.mp4" % (base, number))):
                number += 1
            name = "%s%d" % (base, number)
            mp4 = os.path.join(destination_dir, name + ".mp4")
            # The video last: with it there the number is taken, and a copy cut off by REC starts
            # over under the same number.
            self.copy_verified(edit_copy, os.path.join(destination_dir, name + ".json"))
            thumbnail_file = None
            if thumbnail:
                thumbnail_file = os.path.join(destination_dir, name + "-thumbnail.jpg")
                self.copy_verified(thumbnail, thumbnail_file)
            self.copy_verified(tmp, mp4)
            size = os.path.getsize(mp4)
        job.pop("made", None)
        os.remove(edit_copy)
        upload = None
        if job.get("youtube") and not is_story:
            # Our copy on the SD card goes to hub-upload; the one on the drive is the master.
            upload = "%s_%s_video%d" % (job["take"], job["song"], number)
            try:
                youtube_upload.spool_video(
                    self.cfg["youtube_spool_dir"], tmp, upload,
                    youtube_upload.video_metadata(job.get("song_name") or job["song"], edit.get("title"), job["take"]),
                    {"take": job["take"], "song": job["song"], "video_number": number,
                     "file": os.path.relpath(mp4, self.take_folder(job["take"]))},
                    channel=job.get("youtube_channel"), thumbnail_path=thumbnail, clock=self.clock)
            except OSError as e:          # the video is safe on the drive; only the upload is lost
                upload = None
                job["upload_error"] = "couldn't queue the YouTube upload: %s" % e
        for leftover in (tmp, thumbnail):
            if leftover and os.path.exists(leftover):
                os.remove(leftover)
        job.update(status="done", path=mp4, file=os.path.relpath(mp4, self.take_folder(job["take"])),
                   finished=self.clock(), bytes=size, video_number=number,
                   upload=upload)
        videos = self.state.setdefault("videos", {}).setdefault(job["take"], {}).setdefault(job["song"], [])
        videos.append({"number": number, "file": job["file"], "bounce_version": job["version"],
                       "made_at": self.clock(), "length_s": job.get("length_s"), "bytes": size,
                       "format": "story" if is_story else "video", "checkpoint": job.get("checkpoint"),
                       "asked": job.get("asked"), "upload_error": job.get("upload_error"),
                       "thumbnail": os.path.relpath(thumbnail_file, self.take_folder(job["take"]))
                       if thumbnail_file else None})
        self.state["drive_free_gb"] = self.drive_free()
        self.save(current_render=None)

    def copy_verified(self, src, dst):
        """Copy to dst.part, fsync, compare checksums, rename. Pauses (raises) if the rig gets busy."""
        part, h, checked = dst + ".part", hashlib.sha256(), time.monotonic()
        with open(src, "rb") as fi, open(part, "wb") as fo:
            for b in iter(lambda: fi.read(1 << 22), b""):
                if time.monotonic() - checked > 2:
                    checked = time.monotonic()
                    if self.rig_busy():
                        raise Paused()
                h.update(b)
                fo.write(b)
            fo.flush()
            os.fsync(fo.fileno())
        if sha256_file(part) != h.hexdigest():
            os.remove(part)
            raise RuntimeError("copy of %s did not verify" % os.path.basename(dst))
        os.replace(part, dst)
        return h.hexdigest()

    def take_folder(self, take_id):
        """The take's folder on the drive."""
        day = "%s-%s-%s" % (take_id[0:4], take_id[4:6], take_id[6:8])
        return os.path.join(self.drive.mp, "takes", "%s_%s" % (day, take_id))

    def write(self, take_id, cam):
        """Copy the camera's .mov to the drive."""
        with self.writing():
            self._write(take_id, cam)

    def _write(self, take_id, cam):
        folder = self.take_folder(take_id)
        os.makedirs(folder, exist_ok=True)
        src, dst = self.out_name(take_id, cam), os.path.join(folder, "%s.mov" % cam)
        size = os.path.getsize(src)
        need = size / 1e9 + 0.5
        free = self.drive.free_gb()
        if free is not None and free < need:
            raise RuntimeError("drive full: %.1f GB free, need %.1f" % (free, need))
        part = dst + ".part"
        checked, copied = time.monotonic(), 0
        with open(src, "rb") as fi, open(part, "wb") as fo:
            for b in iter(lambda: fi.read(1 << 22), b""):
                if time.monotonic() - checked > 2:
                    checked = time.monotonic()
                    if self.rig_busy():
                        raise Paused()       # .part stays; next attempt overwrites it
                    self.progress(take_id, cam, copied / size if size else None)
                fo.write(b)
                copied += len(b)
            fo.flush()
            os.fsync(fo.fileno())
        if sha256_file(part) != self.cam_state(take_id, cam)["sha256"]:
            os.remove(part)
            raise RuntimeError("copy to drive did not verify")
        os.replace(part, dst)
        self.state["drive_free_gb"] = self.drive_free()
        self.mark(take_id, cam, "written", path=dst, mov_bytes=size)

    def saved_manifest(self, take_id, cam):
        """Where the hub keeps a camera's manifest once the camera is done."""
        return os.path.join(self.work, take_id, "%s.manifest.json" % cam)

    def manifests(self, take_id, cams):
        """The manifests of every camera in the take, for take.json.

        Manifests of every camera in the take: pending ones from the camera, ones marked in an
        earlier round from the copy kept on the hub. A camera with no kept copy is already in
        take.json from an earlier round (the merge keeps it).
        """
        out = {}
        for c in self.take_cams(take_id, cams):
            if c in cams:
                out[c] = cams[c]
                continue
            try:
                with open(self.saved_manifest(take_id, c)) as f:
                    out[c] = json.load(f)
            except FileNotFoundError:
                pass
        return out

    def take_cams(self, take_id, cams):
        """Cameras in this take: pending this round, plus any written in an earlier one."""
        known = {c for c, cs in self.state["takes"].get(take_id, {}).items()
                 if isinstance(cs, dict) and "written" in cs.get("done", [])}
        return set(cams) | known

    def write_take_json(self, take_id, cams):
        """take.json on the drive; merged, so a camera ingested later adds to it."""
        folder = self.take_folder(take_id)
        path = os.path.join(folder, "take.json")
        try:
            with open(path) as f:
                doc = json.load(f)
        except (OSError, ValueError):
            doc = {"cameras": {}, "manifests": {}}
        doc.update(take_id=take_id, ingest_version=VERSION, fps=FPS)
        recording = drive_records.recording_for(self.take_log(), take_id)
        if recording:
            doc["recording"] = recording
        for c, m in cams.items():
            doc["cameras"][c] = {k: v for k, v in self.cam_state(take_id, c).items() if k != "done"}
            doc["manifests"][c] = m
        part = os.path.join(folder, "take.json.part")
        with open(part, "w") as f:
            json.dump(doc, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(part, path)

    def mark_on_camera(self, take_id, cam, man):
        """Tell the camera that its take is safe on the drive, and free the hub's own copies."""
        cs = self.cam_state(take_id, cam)
        # Once marked, the camera drops out of pending(): keep its manifest for take.json.
        path = self.saved_manifest(take_id, cam)
        with open(path + ".tmp", "w") as f:
            json.dump(man, f)
        os.replace(path + ".tmp", path)
        src = self.phone_src(take_id, cam)
        if src:
            # Safe on the drive: free the hub's SD (the staging copy is the hub's own, not the drive).
            shutil.rmtree(src, ignore_errors=True)
            try:
                os.rmdir(os.path.dirname(src))       # the take folder, once no phone part is left
            except OSError:
                pass
        else:
            self.http.post(self.node_url(cam, "/takes/%s/verified" % take_id),
                           {"mov_sha256": cs["sha256"], "path": cs["path"]})
        self.mark(take_id, cam, "marked")
        shutil.rmtree(os.path.join(self.work, take_id, cam), ignore_errors=True)
        try:
            os.remove(self.out_name(take_id, cam))
        except OSError:
            pass

    # -- one take
    def pull_together(self, take_id, cams):
        """Pull every camera in parallel (Wi-Fi airtime is the limit, S3).

        A failure is logged and shown at once, and that camera is tried again while others are
        still being copied. Returns {camera: error} for those that didn't make it; raises Paused
        if the copying had to stop.
        """
        errors = {}
        copying = set(cams)                 # being copied now, not waiting to try again

        def pull(cam):
            waits = iter(PULL_RETRY_WAITS_S)
            while True:
                try:
                    if "pulled" not in self.cam_state(take_id, cam)["done"]:
                        self.begin(take_id, cam, "pulled")
                        self.pull(take_id, cam)
                    errors.pop(cam, None)
                    return
                except Paused as e:
                    errors[cam] = e
                    return
                except Exception as e:  # noqa: BLE001 - shown, and tried again
                    errors[cam] = e
                    self.pull_failed(take_id, cam, e)
                finally:
                    copying.discard(cam)
                wait_s = next(waits, None)
                if wait_s is None or not self.wait_while(lambda: copying, wait_s):
                    return
                copying.add(cam)
        threads = [threading.Thread(target=pull, args=(cam,)) for cam in cams]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if any(isinstance(e, Paused) for e in errors.values()):
            raise Paused()
        return errors

    def pull_failed(self, take_id, cam, error):
        """Log a failed copy and show it on the hub page."""
        sys.stderr.write("%s %s: copy failed: %s\n" % (take_id, cam, error))
        self.cam_state(take_id, cam).update(error="pull: %s" % error, step=None, progress=None)
        self.save()

    @staticmethod
    def wait_while(condition, seconds, poll=0.5):
        """Wait, but only while the condition holds. True if it held to the end."""
        end = time.monotonic() + seconds
        while condition():
            left = end - time.monotonic()
            if left <= 0:
                return True
            time.sleep(min(poll, left))
        return False

    def ingest_take(self, take_id, cams):
        """Do every step for the take's cameras: pull together, then one camera after another."""
        todo = [c for c in sorted(cams) if "marked" not in self.cam_state(take_id, c)["done"]]
        self.save(current=take_id)
        errs = self.pull_together(take_id, todo)
        for c in todo:                      # a phone's manifest is complete once its pieces are joined
            src = self.phone_src(take_id, c)
            if src and c not in errs:
                with open(os.path.join(src, "manifest.json")) as f:
                    cams[c] = json.load(f)
                self.register({take_id: {c: cams[c]}})
        self.save()
        for c in todo:
            if c in errs:
                continue
            if self.give_way():
                break                       # the rest of the take next round, after the request or video
            m = cams[c]
            cs = self.cam_state(take_id, c)
            try:
                for step, fn in (("checked", lambda: self.check_source(take_id, c, m)),
                                 ("conformed", lambda: self.conform(take_id, c, m)),
                                 ("verified", lambda: self.verify(take_id, c, m)),
                                 ("written", lambda: self.write(take_id, c))):
                    if step not in cs["done"]:
                        self.begin(take_id, c, step)
                        fn()
                # Safe on the drive: let the camera free its copy now, unless this is the
                # last camera written (then it waits for take.json, so a failure there
                # leaves the take pending).
                others = self.take_cams(take_id, cams) - {c}
                if "marked" not in cs["done"] and any(
                        "written" not in self.cam_state(take_id, o)["done"] for o in others):
                    self.begin(take_id, c, "marked")
                    self.mark_on_camera(take_id, c, m)
            except Paused:
                raise
            except Exception as e:  # noqa: BLE001 - record, move on to the next camera
                self.record_failure(cs, cs.get("step"), e)
                self.save()
        members = self.take_cams(take_id, cams)
        if members and all("written" in self.cam_state(take_id, c)["done"] for c in members):
            mans = self.manifests(take_id, cams)
            with self.writing():
                self.write_take_json(take_id, mans)
                self.reindex_take(take_id)
            for c in sorted(mans):
                if "marked" not in self.cam_state(take_id, c)["done"]:
                    self.begin(take_id, c, "marked")
                    self.mark_on_camera(take_id, c, mans[c])
            self.state["takes"][take_id]["complete"] = True
            self.state["notify"]["ready"].append(take_id)      # in the next session summary
            shutil.rmtree(os.path.join(self.work, take_id), ignore_errors=True)
        self.save(current=None, step=None)

    # -- notifications (notify.py: ntfy on the user's phone; notices.py: what they say)
    def tell(self, notice):
        """Send one notice (title, message, priority, tags), if any; never raises."""
        if notice:
            title, message, priority, tags = notice
            self.notifier.send(title, message, priority=priority, tags=tags)

    def names(self):
        """The names given to cameras and takes on the hub page."""
        return notify.read_names(self.cfg["hubd_state_dir"])

    def channel_name(self, job):
        """The YouTube channel's name for a video going there, or None."""
        if not job.get("upload"):
            return None
        channels = youtube_upload.signed_in_channels(os.path.join(os.path.dirname(self.cfg["youtube_spool_dir"]),
                                                                  "channels"))
        wanted = job.get("youtube_channel")
        return next((c["name"] for c in channels if c["id"] == wanted), wanted)

    def phones_holding(self):
        """[(take_id, phone, label)]: phone recordings with pieces still on the phone."""
        root = self.cfg.get("phones_dir")
        out = []
        for take_id in sorted(os.listdir(root)) if root and os.path.isdir(root) else []:
            if not TAKE_RE.match(take_id) or not os.path.isdir(os.path.join(root, take_id)):
                continue
            for phone in sorted(os.listdir(os.path.join(root, take_id))):
                try:
                    with open(os.path.join(root, take_id, phone, "manifest.json")) as f:
                        manifest = json.load(f)
                except (OSError, ValueError):
                    continue
                if manifest.get("source") == "phone" and not manifest.get("complete"):
                    out.append((take_id, phone, manifest.get("label")))
        return out

    def summarise_if_settled(self, todo):
        """Send what's new once a round has done all it can.

        Every camera-take in it is ingested or failed. The summary: the takes ready to edit,
        failures, phones holding part of a take.
        """
        if any(not ("marked" in cs.get("done", []) or cs.get("error") or cs.get("gave_up"))
               for cs in (self.cam_state(t, c) for t, cams in todo.items() for c in cams)):
            return
        record = self.state["notify"]
        problems = notices.camera_problems(self.state["takes"])
        new_problems = {key: error for key, error in problems.items() if record["reported"].get(key) != error}
        holding = self.phones_holding()
        new_holding = [h for h in holding if "%s/%s" % h[:2] not in record["phones_reported"]]
        ready = [t for t in record["ready"] if t in self.state["takes"]]       # not deleted meanwhile
        self.tell(notices.session_summary(ready, self.state["takes"], new_problems, new_holding, self.names()))
        now = {"ready": [], "reported": problems, "phones_reported": ["%s/%s" % h[:2] for h in holding]}
        if any(record.get(key) != value for key, value in now.items()):     # called every idle round
            record.update(now)
            self.save()

    def check_drive_space(self):
        """Say once when the drive's free space drops below the limit (again once it's back up)."""
        free, limit = self.state.get("drive_free_gb"), self.cfg["notify_drive_free_gb"]
        record = self.state["notify"]
        if free is None:
            return
        if free < limit and not record.get("drive_low_sent"):
            record["drive_low_sent"] = True
            self.tell(notices.drive_low(free, self.cfg["drive_label"]))
        elif free >= limit + 5 and record.get("drive_low_sent"):
            record["drive_low_sent"] = False

    # -- main loop
    def tick(self):
        """One scheduling round. Returns a short status string."""
        self.handle_commands()
        if self.state.get("drive") == "ejected" and self.drive.present():
            self.state["drive"] = None           # plugged back in
        self.state["drive_free_gb"] = self.drive_free()
        self.check_drive_space()
        self.run_deletes()                  # quick: a quiet rig and the drive are enough
        self.do_audio()                     # needs a quiet rig, not 30 min of it
        self.look_at_drive()
        try:
            self.update_drive_records()     # small files: a quiet rig and the drive are enough
        except (RuntimeError, OSError) as e:
            sys.stderr.write("drive records: %s\n" % e)
        self.update_prep()                  # where each camera's thumbnails, preview copy and movement stand
        ok, why = self.should_run()
        if not ok:
            self.settle_drive()
            self.save(status=why)
            return why
        try:
            todo = self.pending()
            self.register(todo)
            renders = self.renders_ready()
            thumbs = self.thumbnails_pending()
            proxy_work = self.proxies_pending()
            motion_work = self.motion_pending()
            if not todo and not renders and not thumbs and not proxy_work and not motion_work:
                self.manual = False
                self.settle_drive()
                self.save(status="idle: nothing to ingest")
                self.summarise_if_settled({})
                return "nothing to ingest"
            self.run_ready_renders()            # videos before more ingest
            for take_id, cams in todo.items():
                if self.give_way():
                    return "a request first"
                self.save(status="ingesting")
                self.ingest_take(take_id, cams)
            self.do_audio()                     # takes on the drive just now may have audio
            self.run_ready_renders()            # and videos waiting for them
            thumbs = self.thumbnails_pending()     # takes ingested just now too
            if thumbs:
                self.save(status="ingesting", step="thumbnails")
                self.make_thumbnails(thumbs)
                self.save(step=None)
            proxy_work = self.proxies_pending()
            if proxy_work:
                self.save(status="ingesting", step="proxies")
                self.make_proxies(proxy_work)
                self.save(step=None)
            motion_work = self.motion_pending()     # proxies made just now too
            if motion_work:
                self.save(status="ingesting", step="motion")
                self.measure_motion(motion_work)
                self.save(step=None)
            self.summarise_if_settled(todo)
            return "ingested"
        except Paused:
            if not self.rig_busy() and (self.commands_waiting() or self.renders_ready() or self.audio_work()):
                return "a request first"        # copying cameras made way (something_waits)
            self.save(status="paused: rig busy")
            return "paused"
        finally:
            self.done_doing()
            if not self.state.get("current"):
                try:
                    self.settle_drive()
                except RuntimeError:
                    pass


class HttpJson:
    """JSON over HTTP, for hubd and the cameras."""

    def get(self, url, timeout=10):
        """GET; returns the answer's JSON."""
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.load(r)

    def post(self, url, body, timeout=10):
        """POST the body as JSON; returns the answer's JSON."""
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)


def main():
    """Run hub-ingest: one round of work after another until SIGTERM."""
    cfg = load_config(os.environ.get("INGEST_CONFIG", "/etc/hubd/ingest.json"))
    ing = Ingest(cfg)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    sys.stderr.write("hub-ingest %s, nodes %s\n" % (VERSION, ", ".join(cfg["nodes"])))
    threading.Thread(target=ing.keep_drive, args=(stop,), daemon=True).start()
    last = None
    while not stop.is_set():
        try:
            s = ing.tick()
        except Exception as e:  # noqa: BLE001 - never die; report and retry
            s = "error: %s" % e
            ing.save(status=s)
        if s != last:
            sys.stderr.write(s + "\n")
            last = s
        stop.wait(cfg["poll_s"])


if __name__ == "__main__":
    main()
