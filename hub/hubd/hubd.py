#!/usr/bin/env python3
"""hubd: studio hub control service.

Polls every camnode, runs REC/STOP/LIVE across the rig, serves the web UI.
Standard library only. Config: /etc/hubd/config.json (rendered by Ansible).
"""
import contextlib
import json
import os
import glob
import re
import shutil
import signal
import subprocess
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audio  # noqa: E402
import budget  # noqa: E402
import ai_cut  # noqa: E402
import checkpoints  # noqa: E402
import camera_tags  # noqa: E402
import gemini  # noqa: E402
import lamp  # noqa: E402
import live_record  # noqa: E402
import names  # noqa: E402
import notify  # noqa: E402
import phones  # noqa: E402
import playback  # noqa: E402
import playback_sound  # noqa: E402
import playlist  # noqa: E402
import relay  # noqa: E402
import request_guard  # noqa: E402
import sharpness  # noqa: E402
import scratch  # noqa: E402
import show  # noqa: E402
import screens_wifi  # noqa: E402
import traffic  # noqa: E402
import editor_projects  # noqa: E402
import health_history  # noqa: E402

VERSION = "0.107.0"
LOOK_TABLE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")         # a colour table's file name
YOUTUBE_CHANNEL_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")   # a channel login's file name
SHOT_LINGER_S = 1.5         # the camera icon stays on this long after a still
HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_CONFIG = {
    "port": 80,
    "bind": "",
    "nodes": ["cam1", "cam2", "cam3", "cam4"],
    "node_port": 8080,
    "sync_server": "cam1",
    "poll_s": 2.0,
    "state_dir": "/var/lib/hubd",
    "ingest_dir": "/var/lib/hubd/ingest",
    # YouTube (hub-upload, hub/ingest/youtube_upload.py): the login and the upload folder.
    # One login per channel, channels/<id>.json (mac/youtube_login.py --channel <id>); a render
    # asked for with the old "youtube": true goes to the default channel.
    "youtube_channels_dir": "/var/lib/hubd/youtube/channels",
    "youtube_default_channel": "brockley-live",
    "youtube_spool_dir": "/var/lib/hubd/youtube/uploads",
    "drive_mount": "/mnt/studio",       # hub-ingest owns mounting; hubd only reads
    "static_dir": os.path.join(HERE, "static"),
    # Phones' picture (docs/colour.md, user 2026-11-28): their own automatic white balance
    # and continuous autofocus; a tripod phone locks its exposure for each take at this shutter,
    # the Pis' (Ansible gives it cam_shutter_us). The phone page does the rest.
    "phone_shutter_us": 30000,
    # The AI cut (ai_cut.py): the AI Studio key (deployed from ai_studio_key on the Mac, never
    # in git) and the price table its costs come from.
    "ai_key_path": "/var/lib/hubd/ai/ai_studio_key",
    "ai_prices_path": os.path.join(HERE, "ai_prices.json"),
    # Phone notifications (notify.py): the ntfy topic, deployed from ntfy_topic on the Mac.
    "ntfy_topic_path": notify.DEFAULT_TOPIC_PATH,
    # Phone cameras (docs/design.md, "Phones as cameras"): footage staged here during a take.
    "phones_dir": None,                 # default: <state_dir>/phones
    # Fixed capture->page delay per phone model (ms), subtracted from first-frame times.
    # Spike 2026-11-15 on a Pixel 3: ~40 ms. One tested phone stands for all.
    "phone_capture_delay_ms": {"default": 40},
    # LIVE's video through the hub (relay.py): its MediaMTX, which takes WebRTC offers and
    # settings from this machine only, and where it gets the Pis' video.
    "webrtc_base": "http://127.0.0.1:8889",
    "mediamtx_api": "http://127.0.0.1:9997",
    "pi_stream_url": "rtsp://%s.local:8554/cam",
    "client_head_start_s": 2.0,
    "sync_timeout_s": 20.0,
    # A camera counts as offline only after this many missed polls in a row (2 s apart).
    # One slow answer (e.g. Wi-Fi busy with ingest pulls) just marks it "slow".
    "offline_after_misses": 3,
    "checks": {"max_offset_ms": 5.0, "max_temp_c": 70.0, "min_free_hours": 1.0},
    # A client can report "Sync achieved" while starting late (S2: up to 969 ms).
    "max_sync_difference_us": 1000,
    # "Red only when in sync": a follower that starts more than this far from the server
    # (2026-11-16: Wi-Fi multicast delivered the server's sync packets 8-21 s late) makes
    # REC stop and start again by itself, up to resync_retries times; then it records
    # anyway, with a warning and a flashing light. 1 frame = 33 333 us.
    "resync_limit_us": 33333,
    "resync_retries": 2,
    "resync_pause_s": 1.0,
    # Record-time limit (budget.py): shown on the page; at zero hubd stops the take.
    # Rates are starting guesses (Pi measured ~8 Mbps, phones ~15); during a take the
    # measured rates take over after a minute.
    "budget": {"hub_reserve_gb": 15.0, "node_reserve_gb": 1.0, "pi_mbps": 10.0, "phone_mbps": 15.0,
               "warn_s": 300, "min_rec_s": 120, "auto_stop": True, "drive_reserve_gb": 0.5},
    # Recording light (lamp.py). type null = no bulb. See lamp.DEFAULT_LAMP.
    "lamp": {"type": None},
    # The access point that makes the Wi-Fi of the screens. type null = none. See screens_wifi.DEFAULT_SCREENS_WIFI.
    "screens_wifi": {"type": None},
    # Bounce uploads and the hub mic recording (audio.py, scratch.py),
    # staged here per take and copied to the drive by hub-ingest. Default <state_dir>/audio.
    "audio_dir": None,
    "scratch": {},          # see scratch.DEFAULT_SCRATCH; device null = first USB mic
}

# vcgencmd get_throttled: bits 0-3 are "now" (under-voltage, freq capped,
# throttled, soft temp limit). Bits 16-19 are "has happened since boot".
THROTTLED_NOW_MASK = 0xF


def _read(path, conv=str):
    try:
        with open(path) as f:
            return conv(f.read().strip())
    except (OSError, ValueError):
        return None


def memory_mb(meminfo="/proc/meminfo"):
    """(total, available, swap used) in MB, or Nones (not on Linux)."""
    values = {}
    try:
        with open(meminfo) as f:
            for line in f:
                name, _, rest = line.partition(":")
                values[name] = int(rest.split()[0]) // 1024
    except (OSError, ValueError, IndexError):
        return None, None, None
    swap_used = values["SwapTotal"] - values["SwapFree"] if "SwapTotal" in values and "SwapFree" in values else None
    return values.get("MemTotal"), values.get("MemAvailable"), swap_used


def hub_health(state_dir, sysfs="/sys", vcgencmd="vcgencmd", meminfo="/proc/meminfo"):
    """The hub's own temperature, fan, clock, throttling, load, memory, swap and SD space.

    Every field is None if its source is missing (e.g. not on a Pi).
    """
    t = _read(os.path.join(sysfs, "class/thermal/thermal_zone0/temp"), int)
    fan = None
    for h in glob.glob(os.path.join(sysfs, "class/hwmon/hwmon*")):
        if _read(os.path.join(h, "name")) == "pwmfan":
            fan = _read(os.path.join(h, "fan1_input"), int)
    mhz = _read(os.path.join(sysfs, "devices/system/cpu/cpu0/cpufreq/scaling_cur_freq"), int)
    try:
        out = subprocess.run([vcgencmd, "get_throttled"], capture_output=True, text=True, timeout=2).stdout
        throttled = int(out.strip().split("=")[1], 16)
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        throttled = None
    try:
        free_gb = round(shutil.disk_usage(state_dir).free / 1e9, 1)
    except OSError:
        free_gb = None
    mem_total, mem_available, swap_used = memory_mb(meminfo)
    return {"temp_c": round(t / 1000, 1) if t is not None else None, "fan_rpm": fan,
            "cpu_mhz": mhz // 1000 if mhz else None, "throttled": throttled,
            "load": round(os.getloadavg()[0], 2), "free_gb": free_gb,
            "mem_total_mb": mem_total, "mem_available_mb": mem_available, "swap_used_mb": swap_used}


def load_config(path):
    """The defaults with the config file's values over them."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if path and os.path.exists(path):
        with open(path) as f:
            user = json.load(f)
        checks = dict(cfg["checks"], **user.pop("checks", {}))
        bud = dict(cfg["budget"], **user.pop("budget", {}))
        cfg.update(user)
        cfg["checks"], cfg["budget"] = checks, bud
    cfg["lamp"] = lamp.merge_config(cfg.get("lamp"))
    return cfg


class HttpNodes:
    """Talks to camnode agents over HTTP. Swapped for a fake in tests."""

    def __init__(self, port):
        self.port = port

    def _url(self, node, path):
        return "http://%s.local:%d%s" % (node, self.port, path)

    def get(self, node, path, timeout=1.5):
        """GET from a camera's camnode; returns its JSON."""
        with urllib.request.urlopen(self._url(node, path), timeout=timeout) as r:
            return json.load(r)

    def post(self, node, path, body=None, timeout=10, raw=False):
        """POST to a camera's camnode; returns its JSON, or the bytes with raw."""
        req = urllib.request.Request(self._url(node, path), method="POST",
                                     data=json.dumps(body or {}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read() if raw else json.load(r)
        except urllib.error.HTTPError as e:
            try:
                msg = json.load(e).get("error", str(e))
            except Exception:  # noqa: BLE001
                msg = str(e)
            raise NodeError("%s: %s" % (node, msg)) from None
        except OSError as e:
            raise NodeError("%s: %s" % (node, e)) from None


def _still(self, node, body, timeout=15):
    """POST /snapshot: (jpeg, metadata) from a camera."""
    req = urllib.request.Request(self._url(node, "/snapshot"), method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), json.loads(r.headers.get("X-Metadata") or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", str(e))
        except Exception:  # noqa: BLE001
            msg = str(e)
        raise NodeError("%s: %s" % (node, msg)) from None
    except OSError as e:
        raise NodeError("%s: %s" % (node, e)) from None


HttpNodes.still = _still


class NodeError(Exception):
    """A camera refused a request or couldn't do it."""

    pass


class Refused(Exception):
    """REC, STOP or LIVE can't go ahead; carries the problems to show."""

    def __init__(self, reasons):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def log(msg):
    """One line to the journal (stderr)."""
    sys.stderr.write(msg + "\n")


def arm_problems(name, st, checks, still_is_idle=False):
    """Reasons a node may not start a take.

    st is its last /status or None. still_is_idle: a still being taken ("snapshot": the cameras
    view, every 5 s while it is open) is no problem. True for the status the page shows (it made the
    cards grow and shrink); REC itself stays strict, after waiting for stills to end.
    """
    if st is None:
        return ["%s offline" % name]
    p = []
    ready = ("idle", "live", "snapshot") if still_is_idle else ("idle", "live")
    if st.get("mode") not in ready:              # switching/armed/recording/stopping
        p.append("%s is %s" % (name, st.get("mode")))
    if not st.get("clock_synced"):
        p.append("%s clock not synced to hub" % name)
    off = st.get("clock_offset_ms")
    if off is None or abs(off) > checks["max_offset_ms"]:
        p.append("%s clock offset %s ms" % (name, off))
    t = st.get("temp_c")
    if t is None or t >= checks["max_temp_c"]:
        p.append("%s temperature %s °C" % (name, t))
    fh = st.get("free_hours")
    if fh is None or fh < checks["min_free_hours"]:
        p.append("%s only %s h of space" % (name, fh))
    if st.get("wifi_powersave") is not False:
        p.append("%s Wi-Fi power save is not off" % name)
    if (st.get("throttled") or 0) & THROTTLED_NOW_MASK:
        p.append("%s throttled (0x%x)" % (name, st["throttled"]))
    return p


def sync_warnings(diffs, limit_us):
    """Warnings in words for cameras that started badly synced.

    diffs: {camera: sync_difference_us}.
    """
    out = []
    for n, d in sorted(diffs.items()):
        if d is not None and abs(d) > limit_us:
            frames = abs(d) / (1e6 / 30)
            out.append("%s started %.1f ms %s (%.1f frames)" % (n, abs(d) / 1000, "late" if d < 0 else "early", frames))
    return out


def exit_ok(c):
    """Was the camera's exit fine?

    Code 0, or the known rpicam exit crash (SIGABRT, "malloc_consolidate") after every file was
    written (the PTS file came out complete).
    """
    return c.get("exit_code") in (0, None) or (c.get("exit_code") in (-6, 134) and c.get("pts_source") == "save-pts")


def drive_view(takes, index):
    """Fit the take list to the STUDIO drive (user decisions 2026-11-17).

    Takes ingested to another drive are taken out and counted ("3 takes on another drive"). While
    the indexed drive is out, its takes stay listed, marked drive_absent (greyed: no playback, no
    editing). Takes still in flight are always listed.
    """
    drive_id = index.get("drive_id")
    if not drive_id:
        return {"drive_id": None, "present": None, "other_drive_takes": 0}
    elsewhere = [take_id for take_id, take in takes.items()
                 if take.get("complete") and take.get("drive_id") and take["drive_id"] != drive_id]
    for take_id in elsewhere:
        del takes[take_id]
    present = bool(index.get("present"))
    if not present:
        for take in takes.values():
            if take.get("complete"):
                take["drive_absent"] = True
    return {"drive_id": drive_id, "present": present, "other_drive_takes": len(elsewhere)}


def take_summary(take_id, manifests, errors, limit_us=1000):
    """What the page says about a finished take, from the cameras' manifests."""
    cams = {}
    wcs = []
    for name, m in sorted(manifests.items()):
        cams[name] = {k: m.get(k) for k in ("frames", "duration_s", "dropped_frames", "exit_code",
                                            "pts_source", "sync_role", "first_frame_wallclock_ns",
                                            "sync_difference_us", "ended_early")}
        cams[name]["bytes"] = (m.get("files") or {}).get("video.h264")
        if m.get("first_frame_wallclock_ns"):
            wcs.append(m["first_frame_wallclock_ns"])
    frames = [c["frames"] for c in cams.values() if c["frames"] is not None]
    warn = sync_warnings({n: c["sync_difference_us"] for n, c in cams.items()}, limit_us)
    return {
        "sync_warnings": warn,
        "take_id": take_id,
        "cameras": cams,
        "errors": errors,
        "start_spread_us": round((max(wcs) - min(wcs)) / 1e3, 1) if len(wcs) > 1 else None,
        "frame_count_spread": (max(frames) - min(frames)) if frames else None,
        "dropped_frames_total": sum(c["dropped_frames"] or 0 for c in cams.values()),
        "all_clean": (not errors and not warn
                      and all(exit_ok(c) and not c["dropped_frames"] and not c["ended_early"] for c in cams.values())),
    }


ACTIVE_JOB = ("queued", "rendering", "paused", "checking", "writing", "syncing")
UNREAD_NOTE = "the hub starts it after its current step"


def unread_ingest_jobs(cfg):
    """Render and sync requests hub-ingest hasn't read yet, as queued jobs.

    Render and sync requests still waiting in hub-ingest's commands folder (it reads them
    only between its steps, so during a long render a new request waits there unseen), as
    queued jobs keyed the way hub-ingest keys them in state.json:
    {"renders": {"<take>/<song>:edit|story:<checkpoint>": job},
     "syncs": {"<take>/<song>/v<N>": job}}.
    """
    out = {"renders": {}, "syncs": {}}
    folder = os.path.join(cfg["ingest_dir"], "commands")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for name in names:
        cmd = name[:-len(".json")].split("-", 1)[-1] if name.endswith(".json") else None
        if cmd not in ("render", "sync"):
            continue
        try:
            with open(os.path.join(folder, name)) as f:
                request = json.load(f)
            queued_at = int(name.split("-")[0]) / 1e9
        except (OSError, ValueError):
            continue                          # read and removed by ingest meanwhile
        take, song, version = request.get("take"), request.get("song"), request.get("version")
        if not (isinstance(take, str) and isinstance(song, str) and isinstance(version, int)):
            continue
        kind = request.get("kind")
        if cmd == "sync":
            key, group = "%s/%s/v%d" % (take, song, version), "syncs"
        elif kind not in ("edit", "story"):
            continue
        else:
            key, group = "%s/%s:%s" % (take, song, kind), "renders"
            if request.get("checkpoint"):
                key += ":" + str(request["checkpoint"])
        if key in out[group]:
            continue                          # asked twice: ingest takes the first
        out[group][key] = {"take": take, "song": song, "version": version, "status": "queued",
                           "kind": kind, "checkpoint": request.get("checkpoint"),
                           "queued_at": queued_at, "asked": request.get("asked"),
                           "status_note": UNREAD_NOTE, "progress": None, "error": None,
                           "youtube": kind == "edit" and request.get("youtube") is True,
                           "youtube_channel": request.get("youtube_channel") if kind == "edit" else None}
    return out


def with_unread_jobs(jobs, unread):
    """hub-ingest's jobs with the requests it hasn't read yet.

    An unread request shows as queued unless ingest already has that job running or queued (it then
    ignores the request).
    """
    merged = dict(jobs)
    for key, job in unread.items():
        if (merged.get(key) or {}).get("status") not in ACTIVE_JOB:
            merged[key] = job
    return merged


def song_jobs(jobs, take, song, kind):
    """The song's renders of one kind ("edit" or "story"), in the order they were asked for."""
    key = "%s/%s:%s" % (take, song, kind)
    return sorted((job for k, job in jobs.items() if k == key or k.startswith(key + ":")),
                  key=lambda job: job.get("queued_at") or 0)


def shown_job(jobs):
    """The one job to show of these, or None without any.

    The one being made, else the next in the queue, else the newest finished or failed one.
    """
    running = [job for job in jobs if job.get("status") in ACTIVE_JOB and job["status"] != "queued"]
    queued = [job for job in jobs if job.get("status") == "queued"]
    ended = sorted((job for job in jobs if job.get("status") not in ACTIVE_JOB),
                   key=lambda job: job.get("finished") or job.get("queued_at") or 0)
    return next(iter(running + queued + ended[::-1]), None)


class Hub:
    """The rig as one thing: the cameras' state, REC, STOP and LIVE, and what the pages ask for."""

    def __init__(self, cfg, nodes=None, clock=time.time, sleep=time.sleep, mic=None):
        self.cfg = cfg
        self.nodes = nodes or HttpNodes(cfg["node_port"])
        self.clock, self.sleep = clock, sleep
        self.lock = threading.RLock()
        self.op_lock = threading.Lock()     # one REC/STOP/LIVE at a time
        self.status = {n: None for n in cfg["nodes"]}
        self.seen = {n: None for n in cfg["nodes"]}
        self.misses = {n: 0 for n in cfg["nodes"]}
        self.health = {}
        self._state = "idle"                # idle | starting | recording | stopping
        self.gen = 0                        # bumped on every state change (see poll_once)
        self.take = None
        self.message = None
        self.mic_said = None                # the take whose failed mic has been said (check_mic)
        self.pool = ThreadPoolExecutor(max_workers=max(4, 2 * len(cfg["nodes"])))
        os.makedirs(cfg["state_dir"], exist_ok=True)
        self.log_path = os.path.join(cfg["state_dir"], "takes.json")
        self.log_lock = threading.RLock()
        self.unlogged = []                  # takes that couldn't be written to it yet (a full card)
        self.failing = set()                # the polling's parts that failed last time (said once)
        self.phones = phones.Phones(cfg, clock=clock)
        # The ready phones stream too while this is on. None until the cameras have
        # answered once: after a hubd restart during LIVE it's taken over from them.
        self.phones_live = None
        # The Pis that should be on air: one that restarts during LIVE is put back (keep_live).
        # None until the first poll, like phones_live.
        self.nodes_live, self.relive_at = None, {}
        self.stop_owed = set()      # Pis that LIVE's end didn't reach: asked again until they stop
        self.restop_at = {}
        self.record_too = live_record.Switch(os.path.join(cfg["state_dir"], "live_record.json"))
        self.names = names.Names(os.path.join(cfg["state_dir"], "names.json"))   # user's names: cameras, takes
        # What each camera shows (docs/smart-cut.md): current ones, and per take.
        self.tags = camera_tags.CameraTags(os.path.join(cfg["state_dir"], "camera_tags.json"))
        self.budget = budget.limits(None, 0, {}, {})
        self.relay = relay.Relay(cfg)
        # An edit on the screens instead of LIVE, with its sound, and the list of them
        self.take_sound = playback_sound.Sound(os.path.join(cfg["state_dir"], "playback"), log)
        self.playback = playback.Playback(self.relay, self.take_folder, os.path.join(cfg["state_dir"], "proxies"),
                                          self.camera_times, self.wait_for_drive, self.drive_mounted, self.touch_lease,
                                          sound=self.take_sound, started=lambda: self.show.start_over(), clock=clock)
        self.playlist = playlist.Playlist(
            os.path.join(cfg["state_dir"], "playlist.json"), self.playback, self.take_sound, self.part_to_play,
            allowed=lambda: not self.rig_busy(), log=log, spawn=lambda work: self.spawn(work))
        self.live_stills = relay.Stills(cfg, self.phones, playing=self.playback.still)
        self.show = show.Show(os.path.join(cfg["state_dir"], "show.json"), self.show_cameras, self.video_received,
                              lead=lambda: self.playback.lead() or show.LEAD_S, sound=self.playback.sound_now)
        self.page_seen_at = float("-inf")   # when somebody's hub page last asked for the status
        self.screens_wifi = screens_wifi.ScreensWifi(
            cfg["screens_wifi"], os.path.join(cfg["state_dir"], "screens_wifi", "password"),
            wanted=lambda: time.monotonic() - self.page_seen_at < 10, log=log)
        self.traffic = traffic.Traffic(lambda what: self.relay.api("GET", what), self.live_cameras,
                                       wifi_sent=lambda n: (self.status.get(n) or {}).get("wifi_sent"),
                                       playing=lambda: self.playback.status() is not None,
                                       screens_wifi=self.screens_wifi, uploading=self.is_uploading)
        self.sharpness_lock = threading.Lock()   # one at a time: OpenCV on a full-HD still uses ~50 MB
        self.snaps_in_flight = 0            # camera snapshots running (REC waits for them)
        # The camera icon on the page: the hub starts every still itself, so it says when a
        # camera is taking one. The camera's own "snapshot" mode is over too quickly for the
        # 2 s node poll to catch (user 2026-11-17: the icon never showed).
        self.shooting = {n: 0 for n in cfg["nodes"]}       # stills/frame grabs in flight
        self.shot_at = {n: 0.0 for n in cfg["nodes"]}      # when the last one ended
        self.hold = 0                       # >0 while REC/LIVE takes the cameras: no new stills
        self.cam_locks = {n: threading.Lock() for n in cfg["nodes"]}   # one still per camera at a time
        self.cam_settings_path = os.path.join(cfg["state_dir"], "camera_settings.json")
        try:
            with open(self.cam_settings_path) as f:
                self.cam_settings = json.load(f)
        except (OSError, ValueError):
            self.cam_settings = {}
        self.phones.given_name = self.names.camera
        # Background work started from the poll loop (tests run it inline).
        self.spawn = lambda fn, *a: threading.Thread(target=fn, args=a, daemon=True).start()
        self.lamp = lamp.Lamp(cfg.get("lamp"), self.lamp_inputs, log)
        adir = cfg.get("audio_dir") or os.path.join(cfg["state_dir"], "audio")
        self.audio = audio.Audio(adir, takes=self.take_ids, busy=self.rig_busy, log=log)
        self.history = health_history.HealthHistory()           # the page's sparklines
        # The editor (docs/editor.md): one song version at a time.
        self.editor = editor_projects.EditorProjects(
            self.audio, read_take_document=self.read_take_document,
            edits_dir=os.path.join(cfg["state_dir"], "edits"),
            thumbs_dir=os.path.join(cfg["state_dir"], "thumbs"),
            waveforms_dir=os.path.join(cfg["state_dir"], "waveforms"),
            proxies_dir=os.path.join(cfg["state_dir"], "proxies"),
            request_thumbnails=lambda take_id: self.ingest_command("thumbs", take=take_id),
            read_drive_edit=self.read_drive_edit, sync_job=self.sync_job, names=self.names, tags=self.tags)
        self.checkpoints = checkpoints.Checkpoints(os.path.join(cfg["state_dir"], "checkpoints"), self.editor,
                                                   clock=clock)
        self.scratch = mic or scratch.Scratch(cfg.get("scratch"), adir, log)
        # The AI cut (docs/smart-cut.md): only when the user presses the editor's AI cut.
        self.notifier = notify.from_config(cfg)
        self.ai_cut = ai_cut.AiCut(cfg["state_dir"], gemini.Gemini(cfg["ai_key_path"]), self.editor,
                                   cfg["ai_prices_path"], clock=clock, notifier=self.notifier)

    @property
    def state(self):
        """idle, starting, recording or stopping."""
        return self._state

    @state.setter
    def state(self, value):
        self._state = value
        self.gen += 1
        if getattr(self, "lamp", None):
            self.lamp.poke()

    # -- polling
    def poll_once(self):
        """Fetch every node's /status.

        If REC/STOP changed the rig state while the fetch was in flight, the answers are stale (e.g.
        "recording" read just before a STOP finished) and are dropped: storing them would make
        _adopt take over a take that has already ended.
        """
        with self.lock:
            gen = self.gen

        def one(n):
            try:
                return n, self.nodes.get(n, "/status")
            except Exception:  # noqa: BLE001 - offline is a state, not an error
                return n, None
        results = list(self.pool.map(one, self.cfg["nodes"]))
        with self.lock:
            if self.gen != gen:
                return
            for n, st in results:
                self._record(n, st)
            if self.phones_live is None:
                self.nodes_live = {n for n, st in self.status.items() if (st or {}).get("mode") == "live"}
                self.phones_live = bool(self.nodes_live)
            self._adopt()

    def _record(self, n, st):
        """Store one poll answer.

        A missed answer keeps the last good status until offline_after_misses polls in a row have
        failed. Changes are logged.
        """
        if st is not None:
            if self.status[n] is None or self.misses[n]:
                log("%s online%s" % (n, " again after %d missed polls" % self.misses[n] if self.misses[n] else ""))
            self.status[n], self.misses[n], self.seen[n] = st, 0, self.clock()
            return
        self.misses[n] += 1
        if self.status[n] is None:
            return
        if self.misses[n] >= self.cfg["offline_after_misses"]:
            log("%s offline (%d missed polls)" % (n, self.misses[n]))
            self.status[n] = None
        elif self.misses[n] == 1:
            log("%s slow: no answer within the poll timeout" % n)

    def _adopt(self):
        """After a hubd restart, take over a take the cameras are still recording."""
        with self.lock:
            if self.state != "idle":
                return
            # Fresh answers only: a status kept through missed polls may predate a STOP.
            active = {n: st["take"] for n, st in self.status.items()
                      if st and not self.misses[n] and st.get("take")
                      and (st.get("mode") in ("armed", "recording") or st["take"].get("on_air"))}
            if not active:
                return
            take_id = max(t["take_id"] for t in active.values())
            names = [n for n in self.cfg["nodes"] if n in active and active[n]["take_id"] == take_id]
            on_air = any(active[n].get("on_air") for n in names)
            server = None if on_air else next((n for n in names if active[n].get("role") == "server"), names[0])
            wc = [active[n].get("first_frame_wallclock_ns") for n in names]
            wc = [w for w in wc if w]
            self.take = {"take_id": take_id, "nodes": names, "server": server, "started_at": None,
                         "recording_at": min(wc) / 1e9 if wc else self.clock(),
                         "sync_warnings": [], "adopted": True, "on_air": on_air}
            self.state = "recording"
            self.message = "Hub restarted during take %s; it is still recording." % take_id
            self.scratch.start(take_id)         # late: from now on only

    def take_ids(self):
        """Takes recorded here, plus takes that came in on the drive (adopted by hub-ingest)."""
        recorded = {e.get("take_id") for e in self.read_log() if e.get("take_id") and not e.get("aborted")}
        return recorded | set(self.read_ingest_file().get("takes") or {})

    def read_ingest_file(self):
        """hub-ingest's state.json, or {} when it can't be read."""
        try:
            with open(os.path.join(self.cfg["ingest_dir"], "state.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def rig_busy(self):
        """A take or live session is running (uploads wait, like ingest)."""
        with self.lock:
            return self.state != "idle" or self.is_live()

    def is_live(self):
        """LIVE is on: a Pi camera streams, or the phones are asked to."""
        return bool(self.phones_live) or any((st or {}).get("mode") in ("live", "live-starting")
                                             for st in self.status.values())

    def lamp_inputs(self):
        """What the recording light needs: (rig, hub-ingest state). Cheap; called often."""
        with self.lock:
            rig = {"state": self.state, "take_id": (self.take or {}).get("take_id"),
                   "nodes": dict(self.status), "live": self.is_live()}
        return rig, lamp.read_ingest_state(os.path.join(self.cfg["ingest_dir"], "state.json"))

    def poll_forever(self, stop):
        """Look at the cameras, the hub and what is on air, over and over, until stop is set."""
        while not stop.is_set():
            t = time.monotonic()
            for part in (self.poll_once, self.check_health, self.check_mic, self.keep_live, self.check_on_air,
                         self.check_budget, self.retry_log):
                self._poll_part(part)
            stop.wait(max(0.1, self.cfg["poll_s"] - (time.monotonic() - t)))

    def _poll_part(self, part):
        """One part of the polling. A failure is logged once and never ends the polling."""
        try:
            part()
            self.failing.discard(part.__name__)
        except Exception as e:  # noqa: BLE001 - without polling the hub sees no camera and never stops a full one
            if part.__name__ not in self.failing:
                self.failing.add(part.__name__)
                log("polling: %s failed: %r" % (part.__name__, e))

    def check_health(self):
        """Every poll: the hub's own health, and a point for the monitor's charts now and then."""
        self.health = hub_health(self.cfg["state_dir"])
        with self.lock:
            statuses = dict(self.status)
        self.history.maybe_record(dict(self.health, **self.traffic.totals()), statuses)

    def check_mic(self):
        """Every poll: say once per take when the hub mic fails in the middle of it."""
        with self.lock:
            take_id = (self.take or {}).get("take_id") if self.state == "recording" or self.is_live() else None
        if not take_id or take_id == self.mic_said:
            return
        mic = self.scratch.status()
        if mic["state"] != "error":
            return
        with self.lock:
            self.mic_said = take_id
            self.message = "The hub mic has stopped recording (%s). The cameras go on." % mic["error"]
        log("take %s: %s" % (take_id, self.message))

    def snapshot(self):
        """The whole rig's state for the hub page (/api/status)."""
        with self.lock:
            return {"hub_version": VERSION, "state": self.state, "live": self.is_live(),
                    "record_too": self.record_too.on, "take": self.take, "hub": self.health,
                    "message": self.message, "sync_server": self.cfg["sync_server"],
                    "nodes": {n: {"online": self.status[n] is not None, "status": self.status[n],
                                  "last_seen": self.seen[n], "shooting": self.is_shooting(n),
                                  "slow": self.status[n] is not None and self.misses[n] > 0,
                                  "problems": arm_problems(n, self.status[n], self.cfg["checks"],
                                                           still_is_idle=True)}
                              for n in self.cfg["nodes"]},
                    "phones": self.phones.snapshot(self.health.get("free_gb")),
                    "budget": self.budget, "camera_settings": self.cam_settings,
                    "lamp": self.lamp.status(),
                    "scratch": self.scratch.status(), "names": self.names.all(),
                    "camera_tags": dict(self.tags.vocabulary(), cameras=self.tags.current()),
                    "last_take": self.last_take(), "traffic": self.traffic.snapshot(self.show.screen_names()),
                    "playback": self.playback.status(), "playlist": self.playlist.status()}

    # -- phones
    def phone_poll(self, body, address=None):
        """Answer a phone page's poll: what the rig is doing, and what the phone should do."""
        with self.lock:
            live = self.phones_live
            rig = {"state": self.state, "take_id": (self.take or {}).get("take_id"), "live": bool(live)}
        answer = self.phones.poll(body, rig)
        self.traffic.seen_at(answer["id"], address)
        answer["name"] = self.names.camera(answer["id"])     # given on the hub page, or None
        answer["shutter_us"] = self.cfg["phone_shutter_us"]  # a tripod phone's exposure during a take
        answer["live"] = live                                # stream; None: not known yet, carry on
        return answer

    def show_cameras(self):
        """The cameras for the show: those of the take that plays, or the live ones."""
        playing = self.playback.cameras()
        if playing is None:
            return self.live_cameras()
        names_given = self.names.all()["cameras"]
        return [dict(camera, name=names_given.get(camera["id"])) for camera in playing]

    def live_cameras(self):
        """The Pis, then the phones that are connected.

        "starting": a Pi whose stream (re)starts, as every Pi's does when LIVE starts and it gets
        its picture settings (push_live).
        """
        with self.lock:
            modes = {n: (st or {}).get("mode") for n, st in self.status.items()}
        listed = [{"id": n, "on_air": mode == "live", "starting": mode == "live-starting"} for n, mode in modes.items()]
        listed += [{"id": n, "on_air": phone["online"] and phones.on_air(phone["status"]), "starting": False}
                   for n, phone in sorted(self.phones.snapshot(None).items())]
        names_given = self.names.all()["cameras"]
        return [dict(camera, name=names_given.get(camera["id"])) for camera in listed]

    def watch_live(self, camera, offer):
        """A screen's WebRTC offer for a camera (relay.py); the show hears when it can't be had."""
        try:
            answer = (self.playback if self.playback.status() else self.relay).watch(camera, offer)
        except relay.LiveError:
            self.show.failed(camera)
            raise
        self.show.fetched(camera)
        return answer

    def video_received(self, camera):
        """Bytes of video from this camera so far, live or from the take that plays; None while nobody watches."""
        return (self.playback if self.playback.status() else self.relay).received(camera)

    # -- take log
    def read_log(self):
        """The take log, oldest first, with the takes that couldn't be written to it yet."""
        with self.log_lock:
            try:
                written = self._written_log()
            except (OSError, ValueError):
                written = []
            return written + self.unlogged

    def _written_log(self):
        """takes.json's list, [] when there is none yet. Raises when it can't be read or is damaged."""
        try:
            with open(self.log_path) as f:
                written = json.load(f)
        except FileNotFoundError:
            return []
        if not isinstance(written, list):
            raise ValueError("not a list of takes")
        return written

    def append_log(self, entry):
        """Add a take to the take log. Returns a problem to show, or None.

        Never fails on the card: a take that can't be written now is kept and tried again (retry_log).
        """
        with self.log_lock:
            self.unlogged.append(entry)
            try:
                return self._write_log()
            except OSError as e:
                log("take log not written: %s" % e)
                return "The take is recorded, but the hub couldn't write it to its list (%s). It keeps trying." % e

    def _write_log(self):
        """Write takes.json with the takes still missing from it. Returns a problem to show, or None.

        A damaged file is put aside, never overwritten.
        """
        problem = None
        try:
            written = self._written_log()
        except ValueError as e:
            aside = "%s.damaged-%s" % (self.log_path, time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock())))
            os.replace(self.log_path, aside)
            problem = "The hub's list of takes was damaged. It's kept as %s, and a new list is started." % aside
            log("%s (%s)" % (problem, e))
            written = []
        tmp = self.log_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(written + self.unlogged, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.log_path)
        self.unlogged = []
        return problem

    def retry_log(self):
        """Every poll: write the takes that couldn't be written to the take log before."""
        with self.log_lock:
            problem = self._write_log() if self.unlogged else None
        if problem:
            with self.lock:
                self.message = problem

    def last_take(self):
        """The newest take in the log, or None."""
        log = self.read_log()
        return log[-1] if log else None

    # -- helpers
    def _parallel(self, names, fn):
        """Run fn(name) on each node in parallel; return ({name: result}, {name: error})."""
        futs = {n: self.pool.submit(fn, n) for n in names}
        ok, err = {}, {}
        for n, f in futs.items():
            try:
                ok[n] = f.result()
            except Exception as e:  # noqa: BLE001
                err[n] = str(e)
        return ok, err

    def _wait_modes(self, names, want, timeout):
        end = self.clock() + timeout
        while True:
            self.poll_once()
            with self.lock:
                left = [n for n in names if (self.status[n] or {}).get("mode") != want]
            if not left or self.clock() >= end:
                return left
            self.sleep(0.3)

    def pick_server(self, names):
        """The camera that is the sync server: the configured one if it takes part, else the first."""
        return self.cfg["sync_server"] if self.cfg["sync_server"] in names else names[0]

    # -- record-time limit (budget.py)
    def compute_budget(self, names=None, phone_names=None):
        """How long the current (or next) take can run.

        Before REC: the online cameras and the ready phones; during a take: its cameras and its
        phones.
        """
        b = self.cfg["budget"]
        hub_free = self.health.get("free_gb")
        with self.lock:
            take = dict(self.take or {}) if self.state == "recording" else None
            status = dict(self.status)
        elapsed = max(0.0, self.clock() - take["recording_at"]) if take else 0.0
        on_air = bool((take or {}).get("on_air"))
        if names is None:
            names = ([n for n in take["nodes"] if n not in take.get("stopped_early", {})] if take
                     else [n for n in self.cfg["nodes"] if status[n] is not None])
        if phone_names is None:
            phone_names = set(self.phones.ready())
            if take:
                phone_names |= set(self.phones.phones_in(take["take_id"]))
        start_free = (take or {}).get("node_free_gb", {})
        pis = {}
        for n in names:
            free = (status.get(n) or {}).get("free_gb")
            written = (start_free[n] - free) * 1e9 if free is not None and start_free.get(n) is not None else None
            rate = budget.measured_rate(written, elapsed, b["pi_mbps"] * budget.MBPS)
            pis[n] = (free * 1e9 if free is not None else None, rate)
        ph = {}
        if phone_names:
            up = self.phones.uploaded.get(take["take_id"]) if take and not on_air else None
            total = budget.measured_rate(up, elapsed, len(phone_names) * b["phone_mbps"] * budget.MBPS)
            ph = {n: total / len(phone_names) for n in phone_names}
        r = budget.limits(hub_free * 1e9 if hub_free is not None else None, b["hub_reserve_gb"] * 1e9,
                          pis, ph, elapsed, b["node_reserve_gb"] * 1e9, uploads_later=on_air)
        r.update(cameras=len(pis), phones=len(ph),
                 warn=r["remaining_s"] is not None and r["remaining_s"] <= b["warn_s"])
        drive_free, waiting = self.drive_waiting((take or {}).get("take_id"))
        r["drive"] = budget.drive_fit(drive_free, waiting,
                                      sum(rt for _, rt in pis.values()) + sum(ph.values()),
                                      elapsed, b["drive_reserve_gb"] * 1e9)
        return r

    def drive_waiting(self, current_take=None):
        """(STUDIO drive free bytes or None, bytes of earlier takes not on it yet).

        Waiting footage is estimated from its length at the default rates; refreshed at most every
        30 s (it reads the take log and the phone manifests).
        """
        now = self.clock()
        c = getattr(self, "_drive_cache", None)
        if c and now - c[0] < 30 and c[1] == current_take:
            return c[2], c[3]
        st = self.ingest_state(limit=10 ** 6)
        free = st.get("drive_free_gb")
        b = self.cfg["budget"]
        waiting = 0.0
        takes = st.get("takes", {})
        # Takes ingest has registered (per-camera steps), and newer ones it hasn't
        # reached yet. An older unregistered take is gone from the cameras (deleted
        # before ingest existed) and will never reach the drive.
        known = {tid for tid, t in takes.items()
                 if any(isinstance(v, dict) and "done" in v for v in t.values())}
        newest = max(known, default="")
        for tid, t in takes.items():
            if tid == current_take or t.get("complete") or (tid not in known and tid < newest):
                continue
            for cam, info in ((t.get("recorded") or {}).get("cameras") or {}).items():
                if "written" in ((t.get(cam) or {}).get("done") or []):
                    continue
                secs = (info.get("frames") or 0) / 30.0 or (t["recorded"].get("length_s") or 0)
                waiting += secs * (b["phone_mbps"] if info.get("phone") else b["pi_mbps"]) * budget.MBPS
        self._drive_cache = (now, current_take, free * 1e9 if free is not None else None, waiting)
        return self._drive_cache[2], waiting

    def check_budget(self):
        """Every poll: refresh the estimate; stop the take when it runs out."""
        try:
            self.budget = r = self.compute_budget()
        except Exception as e:  # noqa: BLE001 - an estimate must never break polling
            log("record-time estimate failed: %s" % e)
            return
        with self.lock:
            out = (live_record.out_of_room(r, self.clock() - self.take["recording_at"])
                   if (self.take or {}).get("on_air")
                   else r["remaining_s"] is not None and r["remaining_s"] <= 0)
            due = self.state == "recording" and self.cfg["budget"]["auto_stop"] and out
            take_id = (self.take or {}).get("take_id")
        if due:
            by = "hub" if (self.take or {}).get("on_air") else r["limited_by"]
            log("take %s: storage limit reached (%s), stopping" % (take_id, by))
            self.spawn(self._auto_stop, take_id, "%s was out of recording space" % ("the hub" if by == "hub" else by))

    def check_on_air(self):
        """Every poll: an on-air take that no camera records any more ends; LIVE goes on."""
        try:
            over = live_record.check(self)
        except Exception as e:  # noqa: BLE001 - never breaks polling, and LIVE doesn't depend on it
            log("on-air take check failed: %s" % e)
            return
        with self.lock:
            take_id = (self.take or {}).get("take_id")          # None: STOP came first
        if over and take_id:
            self.spawn(self._auto_stop, take_id, "every camera had stopped recording")

    def _auto_stop(self, take_id, why):
        with self.lock:
            on_air = (self.take or {}).get("on_air")
        try:
            self.stop(take_id)
        except Refused:
            return          # already stopping or stopped, or another take by now
        with self.lock:
            self.message = "Take %s stopped automatically: %s.%s" % (take_id, why, " LIVE goes on." if on_air else "")

    # -- per-camera settings kept on the hub, sent with every arm and snapshot
    # The IMX708's analogue gain stops at 16; above that the camera makes up the rest with
    # digital gain (checked on cam4, 2026-11-19). Up to 2x digital for the dim studio (user,
    # 2026-11-19): more noise, and lamps in the picture clip sooner, so no further.
    MAX_GAIN = 32.0
    SETTING_RANGES = {"lens_position": (0.0, 15.0), "gain": (1.0, MAX_GAIN), "awb_gains": (0.3, 10.0)}

    def set_camera_settings(self, cam, body):
        """Check and keep a camera's own settings; raises ValueError for a bad one."""
        if cam not in self.cfg["nodes"]:
            raise ValueError("unknown camera %s" % cam)
        new = {}
        for k, v in (body or {}).items():
            if k not in self.SETTING_RANGES:
                raise ValueError("unknown setting %s" % k)
            lo, hi = self.SETTING_RANGES[k]
            vals = v if k == "awb_gains" else [v]
            if k == "awb_gains" and (not isinstance(v, list) or len(v) != 2):
                raise ValueError("awb_gains must be [red, blue]")
            vals = [float(x) for x in vals]
            if not all(lo <= x <= hi for x in vals):
                raise ValueError("%s must be %g to %g" % (k, lo, hi))
            new[k] = [round(x, 3) for x in vals] if k == "awb_gains" else round(vals[0], 3)
        with self.lock:
            self.cam_settings[cam] = dict(self.cam_settings.get(cam, {}), **new)
            tmp = self.cam_settings_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.cam_settings, f, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.cam_settings_path)
            out = dict(self.cam_settings)
            live = (self.status.get(cam) or {}).get("mode") == "live"
        if live:            # a live stream takes the change at once (spike B-S1: no gap)
            try:
                self.push_live(cam)
            except NodeError as e:
                log("live settings for %s not applied: %s" % (cam, e))
        return out

    # The Pis' picture (docs/colour.md, user 2026-11-28): one gain and one pair of colour
    # gains for all of them, set by eye on the cameras view against the phones (which keep
    # their automatic picture). No card, no calibration: the four Pis are the same camera in
    # the same light, so one setting fits them all.
    PICTURE_KEYS = ("gain", "awb_gains")

    def set_picture(self, body):
        """Give every Pi the same gain and/or colour gains; their focus stays their own."""
        new = dict(body or {})
        if not new or set(new) - set(self.PICTURE_KEYS):
            raise ValueError("the picture is gain and awb_gains")
        with self.lock:
            if self.state != "idle":
                raise Refused(["rig is %s: the picture stays fixed during a take" % self.state])
        out = {}
        for cam in self.cfg["nodes"]:      # checked on the first: a bad value changes nothing
            out = self.set_camera_settings(cam, new)
        return out

    LIVE_KEYS = ("gain", "awb_gains", "lens_position")

    def push_live(self, cam, settings=None):
        """Send settings (default: the hub's for this camera) to its running live stream."""
        with self.lock:
            s = {k: v for k, v in (settings or self.cam_settings.get(cam, {})).items() if k in self.LIVE_KEYS}
        if s:
            self.nodes.post(cam, "/live/settings", {"settings": s}, timeout=10)
        return s

    # -- snapshot page
    def snap(self, cam, overrides=None):
        """(jpeg, info) from one camera.

        Idle: a still with the take settings (plus overrides, e.g. a focus being tried). Live: one
        frame from its stream. Never during a take.
        """
        if cam not in self.cfg["nodes"]:
            raise ValueError("unknown camera %s" % cam)
        with self.lock:
            st = self.status[cam]
        t0 = time.monotonic()
        if st and st.get("mode") in ("live", "live-starting"):
            jpg, source, settings = self.grab_live(cam), "live", {}
        else:
            jpg, meta = self.still(cam, overrides)
            source, settings = "still", meta.get("settings", {})
        info = {"camera": cam, "source": source, "ms": round((time.monotonic() - t0) * 1000), "settings": settings}
        try:
            with self.sharpness_lock:
                info["sharpness"] = sharpness.sharpness(jpg)
        except Exception as e:  # noqa: BLE001 - the picture still helps without the number
            info["sharpness_error"] = str(e)
        return jpg, info

    def still(self, cam, settings=None):
        """(jpeg, metadata) from an idle camera: the hub's settings for it plus `settings`.

        One per camera at a time; REC waits for any in flight.
        """
        if cam not in self.cfg["nodes"]:
            raise ValueError("unknown camera %s" % cam)
        with self.lock:
            if self.state != "idle":
                raise Refused(["rig is %s: no snapshots during a take" % self.state])
            if self.hold:
                raise Refused(["rig is starting REC or LIVE"])
            if self.status[cam] is None:
                raise Refused(["%s is offline" % cam])
            self.snaps_in_flight += 1
            body = {"settings": dict(self.cam_settings.get(cam, {}), **(settings or {})), "auto": False}
        try:
            with self.cam_locks[cam], self.taking_still(cam):
                return self.nodes.still(cam, body)
        finally:
            with self.lock:
                self.snaps_in_flight -= 1

    @contextlib.contextmanager
    def taking_still(self, cam):
        """Context: this camera is busy with a still, so that the page can say so."""
        with self.lock:
            self.shooting[cam] += 1
        try:
            yield
        finally:
            with self.lock:
                self.shooting[cam] -= 1
                self.shot_at[cam] = self.clock()

    def is_shooting(self, cam):
        """Taking a still now, or just did (kept SHOT_LINGER_S so a 1 s page poll sees it)."""
        return self.shooting[cam] > 0 or self.clock() - self.shot_at[cam] < SHOT_LINGER_S

    def grab_live(self, cam):
        """One frame (JPEG) from the camera's live stream."""
        url = "rtsp://%s.local:8554/cam" % cam
        with self.taking_still(cam):
            r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-rtsp_transport", "tcp", "-i", url,
                                "-frames:v", "1", "-q:v", "3", "-f", "image2", "-c:v", "mjpeg", "-"],
                               capture_output=True, timeout=15)
        if r.returncode != 0 or not r.stdout:
            raise NodeError("%s: no frame from the live stream (%s)" % (cam, r.stderr.decode(errors="replace")[-200:]))
        return r.stdout

    def arm_body(self, cam, take_id, role):
        """What arm sends to one camera: the take, its sync role and port, and its own settings."""
        # Every take (and every restart) syncs on its own UDP port: a late multicast packet
        # from an earlier start can't be mistaken for this one. MMSS of the take id: unique
        # within the hour, and a restart always gets a new take id.
        b = {"take_id": take_id, "role": role, "sync_port": 20000 + int(take_id[-4:])}
        with self.lock:
            if self.cam_settings.get(cam):
                b["settings"] = dict(self.cam_settings[cam])
        return b

    def holding_cameras(self):
        """Context: stop new stills and wait for the ones in flight.

        So REC and LIVE find every camera free (the stills are the cameras view's).
        """
        hub = self

        class Hold:
            def __enter__(self):
                with hub.lock:
                    hub.hold += 1
                hub.wait_for_snapshots()

            def __exit__(self, *exc):
                with hub.lock:
                    hub.hold -= 1
        return Hold()

    def wait_for_snapshots(self, timeout=5.0):
        """Wait until no still is being taken, at most timeout seconds."""
        end = time.monotonic() + timeout
        while self.snaps_in_flight and time.monotonic() < end:
            time.sleep(0.05)

    # -- REC
    def rec(self, names=None):
        """The REC key: start a take, or record what is on air when LIVE is on and the switch is too."""
        if not self.op_lock.acquire(blocking=False):
            raise Refused(["another operation is in progress"])
        self.playback.stop()
        try:
            if names is None and self.record_too.on and self.is_live():
                return self._rec_live()
            with self.holding_cameras():
                return self._rec(names)
        except (Refused, NodeError) as e:
            if self.state == "idle":    # not a second press during a take
                self.lamp.alert("REC failed: %s" % e)
            raise
        finally:
            self.op_lock.release()

    def _rec_live(self):
        try:
            return live_record.start(self)
        except ValueError as e:
            raise Refused(["LIVE isn't recorded: %s" % e])

    def _rec(self, names, attempt=1, missing_before=None, restarts=None):
        """names=None (the REC button): every camera that is online; offline ones are skipped with a warning.

        An explicit list is strict: all must be ready. Either way, an online camera that isn't ready
        blocks the take. attempt > 1: a restart after a follower started out of sync
        (resync_limit_us).
        """
        with self.lock:
            if self.state != ("starting" if attempt > 1 else "idle"):
                raise Refused(["rig is %s" % self.state])
        self.poll_once()
        missing = []
        with self.lock:
            if names is None:
                names = [n for n in self.cfg["nodes"] if self.status[n] is not None]
                missing = [n for n in self.cfg["nodes"] if self.status[n] is None]
                if not names:
                    raise Refused(["no cameras online"])
            problems = [p for n in names for p in arm_problems(n, self.status[n], self.cfg["checks"])]
            live = [n for n in names if self.status[n]["mode"] == "live"] if not problems else []
        if not self.scratch.device():               # the setup needs it (user, 2026-12-31): every take has its sound
            problems.append("no hub mic plugged in")
        if problems:
            raise Refused(problems)
        bud = self.compute_budget(names)
        if bud["total_s"] is not None and bud["total_s"] < self.cfg["budget"]["min_rec_s"]:
            raise Refused(["only %d s of recording space (%s)" % (bud["total_s"], bud["limited_by"])])
        if missing_before is not None:
            missing = missing_before
        take_id = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock()))
        restarts = list(restarts or [])
        if restarts and take_id <= restarts[-1]["take_id"]:     # same second as the aborted one
            self.sleep(1.0)
            take_id = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock()))
        server = self.pick_server(names)
        clients = [n for n in names if n != server]
        with self.lock:
            self.state = "starting"
            self.phones_live = False                # the phones record this take instead
            self.nodes_live = set()
            self.take = {"take_id": take_id, "nodes": names, "server": server,
                         "started_at": self.clock(), "missing": missing,
                         "limit_s": bud["total_s"],
                         # Each camera's role as it was at REC (camera_tags.py); the take keeps it.
                         "camera_tags": self.tags.current()}
            self.message = None
        self.scratch.start(take_id)             # before arming, so it covers the first frames
        try:
            if live:
                _, err = self._parallel(live, lambda n: self.nodes.post(n, "/live/stop", timeout=25))
                if err:
                    raise NodeError("live stop failed: %s" % err)
                left = self._wait_modes(live, "idle", 10)
                if left:
                    raise NodeError("still live: %s" % ", ".join(left))
            # Clients first (they wait for the server's sync broadcast), then the server.
            _, err = self._parallel(clients, lambda n: self.nodes.post(
                n, "/take/arm", self.arm_body(n, take_id, "client")))
            if err:
                raise NodeError("arm failed: %s" % err)
            self.sleep(self.cfg["client_head_start_s"])
            self.nodes.post(server, "/take/arm", self.arm_body(server, take_id, "server"))
            left = self._wait_modes(names, "recording", self.cfg["sync_timeout_s"])
            if left:
                raise NodeError("no sync within %ds: %s" % (self.cfg["sync_timeout_s"], ", ".join(left)))
            mic = self.scratch.status()
            if mic["state"] != "recording" or mic["error"]:
                raise NodeError("the hub mic isn't recording: %s" % (mic["error"] or mic["state"]))
        except Exception as e:  # noqa: BLE001
            # Abort: stop anything that did start, keep whatever they recorded.
            self._stop_all(names, aborted=str(e))
            raise
        with self.lock:
            diffs = {n: ((self.status[n] or {}).get("take") or {}).get("sync_difference_us") for n in names}
        warn = sync_warnings(diffs, self.cfg["max_sync_difference_us"])
        off = sync_warnings({n: d for n, d in diffs.items() if n != server}, self.cfg["resync_limit_us"])
        if off and attempt <= self.cfg["resync_retries"]:
            # Out of sync: throw this start away and start again (the light stays amber).
            log("take %s: %s; restarting (attempt %d)" % (take_id, "; ".join(off), attempt + 1))
            with self.lock:
                self.state = "starting"
            self._stop_all(names, aborted="restarted: out of sync (%s)" % "; ".join(off), keep_state=True)
            restarts.append({"take_id": take_id, "out_of_sync": off})
            self.sleep(self.cfg["resync_pause_s"])
            return self._rec(names, attempt + 1, missing, restarts)
        with self.lock:
            self.state = "recording"
            self.take["restarts"] = restarts
            self.take["recording_at"] = self.clock()
            # After arming: a camera may have freed space since the reading before REC, so this,
            # not the value before REC, is the baseline for its measured rate.
            self.take["node_free_gb"] = {n: (self.status[n] or {}).get("free_gb") for n in names}
            self.take["sync_warnings"] = warn
            notes = []
            if missing:
                notes.append("Recording %s only: %s offline." % (", ".join(names), ", ".join(missing)))
            if off:
                notes.append("Out of sync after %d tries: %s. Recording anyway; STOP and REC again, "
                             "and check the cameras' Wi-Fi." % (attempt, "; ".join(off)))
            elif warn:
                notes.append("Sync warning: %s. Consider STOP and REC again." % "; ".join(warn))
            if restarts and not off:
                notes.append("Restarted %d× to get every camera in sync." % len(restarts))
            self.message = " ".join(notes) or None
            result = dict(self.take)
        if off:
            self.lamp.alert("out of sync: %s" % "; ".join(off))
        return result

    RELIVE_EVERY_S = 30
    RESTOP_EVERY_S = 4.0        # a Pi that LIVE's end didn't reach is asked again this often

    def keep_live(self):
        """Every poll: a Pi that restarted during LIVE (power, a crash) goes back on air.

        Its recording doesn't start again: LIVE is what matters (user, 2026-12-27).
        """
        with self.lock:
            now = self.clock()
            for n in sorted(self.nodes_live or ()):
                st = self.status[n]
                if (st and not self.misses[n] and st.get("mode") == "idle"
                        and now - self.relive_at.get(n, 0) >= self.RELIVE_EVERY_S):
                    self.relive_at[n] = now
                    self.spawn(self._relive, n)
            for n in sorted(self.stop_owed):
                st = self.status[n]
                if st and not self.misses[n] and st.get("mode") == "idle":
                    self.stop_owed.discard(n)
                elif st and not self.misses[n] and now - self.restop_at.get(n, 0) >= self.RESTOP_EVERY_S:
                    self.restop_at[n] = now
                    self.spawn(self._stop_late, n)

    def _relive(self, n):
        if not self.op_lock.acquire(blocking=False):
            return                                  # REC, STOP or LIVE is at it: next time
        try:
            if n not in self.nodes_live:            # LIVE went off meanwhile
                return
            log("%s fell off air: putting it back" % n)
            self.nodes.post(n, "/live/start", timeout=25)
            self.push_live(n)
        except Exception as e:  # noqa: BLE001 - tried again
            log("%s not back on air: %s" % (n, e))
        finally:
            self.op_lock.release()

    def _stop_late(self, n):
        """LIVE is off, but the request to stop didn't reach this Pi (2027-01-02: it streamed on until STOP was pressed again)."""
        if not self.op_lock.acquire(blocking=False):
            return                                  # REC, STOP or LIVE is at it: next time
        try:
            if n not in self.stop_owed or self.state != "idle":
                return
            log("%s didn't get LIVE's stop: asking again" % n)
            self.nodes.post(n, "/live/stop", timeout=25)
            self.stop_owed.discard(n)
        except Exception as e:  # noqa: BLE001 - tried again
            log("%s still not stopped: %s" % (n, e))
        finally:
            self.op_lock.release()

    def _end_on_air_take(self, take):
        """Before LIVE goes off. Whatever happens, LIVE can be switched off."""
        try:
            self._stop_all(take["nodes"])
        except Exception as e:  # noqa: BLE001
            log("take %s: STOP before LIVE off failed: %s" % (take["take_id"], e))
            with self.lock:
                self.state, self.take = "idle", None

    # -- STOP
    def stop_everything(self):
        """The STOP key ends whatever is running: a take, or LIVE and its recording.

        (user, 2026-12-27: you start with LIVE or REC, and you stop with STOP)
        """
        with self.lock:
            on_air = ((self.take or {}).get("on_air") if self.state == "recording"
                      else self.state == "idle" and self.is_live())
        return self.live(False) if on_air else self.stop()

    def stop(self, take_id=None):
        """End the take only (with take_id: only if it's that one).

        LIVE goes on when it's a recording of LIVE (out of room, all cameras stopped).
        """
        if not self.op_lock.acquire(timeout=60):
            raise Refused(["another operation is in progress"])
        try:
            with self.lock:
                if self.state != "recording":
                    raise Refused(["not recording (rig is %s)" % self.state])
                if take_id and self.take["take_id"] != take_id:
                    raise Refused(["take %s has ended" % take_id])
                names = self.take["nodes"]
            return self._stop_all(names)
        finally:
            self.op_lock.release()

    def _stop_all(self, names, aborted=None, keep_state=False):
        """Stop the cameras and the mic, and log the take. Whatever fails, the rig isn't left "stopping"."""
        with self.lock:
            self.state = "starting" if keep_state else "stopping"
            take = dict(self.take or {})
        try:
            return self._stop_and_log(names, take, aborted, keep_state)
        except Exception as e:
            log("take %s: STOP failed: %r" % (take.get("take_id"), e))
            with self.lock:
                self.state, self.take = "idle", None
                self.message = "STOP went wrong: %s. Check that the cameras have stopped." % e
            raise

    def _stop_and_log(self, names, take, aborted, keep_state):
        # Only nodes that are mid-take; a node that never armed has nothing to stop.
        self.poll_once()
        with self.lock:
            on_air = bool(take.get("on_air"))
            # An on-air take: also the ones that stopped by themselves, for their manifests.
            active = [n for n in names if self.status[n] is not None] if on_air else [
                n for n in names if (self.status[n] or {}).get("mode") in ("armed", "recording")]
        manifests, errors = self._parallel(active, (
            lambda n: self.nodes.post(n, "/live/record/stop", {"take_id": take["take_id"]}, timeout=40)) if on_air
            else lambda n: self.nodes.post(n, "/take/stop", timeout=40))
        summary = take_summary(take.get("take_id"), manifests, errors, self.cfg["max_sync_difference_us"])
        summary.update(phones=self.phones.phones_in(take.get("take_id")),
                       server=take.get("server"), missing=take.get("missing", []),
                       started_at=take.get("started_at"),
                       stopped_at=self.clock(), aborted=aborted, on_air=on_air)
        sc = self.scratch.stop()
        summary["scratch"] = ({k: sc.get(k) for k in ("device", "rate", "channels", "samples", "problems")}
                              if sc else None)
        summary["restarts"] = take.get("restarts") or []
        summary["camera_tags"] = self.take_camera_tags(take, summary)
        problem = self.append_log(summary)
        with self.lock:
            if keep_state:              # a restart: REC goes on, the rig isn't idle
                self.take = None
                return summary
            self.state, self.take = "idle", None
            said = ["take aborted: %s" % aborted] if aborted else []
            self.message = ". ".join(said + ([problem] if problem else [])) or None
        return summary

    # -- ingest (separate service; files only)
    def ingest_state(self, limit=50):
        """hub-ingest's state, merged with the take log.

        So takes still only on the cameras are listed too (with recorded=..., and no ingest steps
        yet).
        """
        st = self.read_ingest_file() or {"status": "ingest service not running", "takes": {}}
        takes = st.setdefault("takes", {})
        removed = st.get("removed_takes") or {}     # deleted from the drive by the user: not listed
        index = st.pop("drive_index", None) or {}   # what's on the drive
        # Takes that came in on the drive have their take-log record in take.json; the hub's
        # own log comes after, so it wins for takes recorded here.
        from_drive = [t["recording"] for t in (index.get("takes") or {}).values() if t.get("recording")]
        for e in from_drive + self.read_log():      # later entries win (adopted duplicates)
            tid = e.get("take_id")
            if not tid or e.get("aborted") or tid in removed:
                continue
            cams = e.get("cameras") or {}
            if not cams and "recorded" in takes.get(tid, {}):
                continue                            # an empty duplicate never hides real data
            wc = [c.get("first_frame_wallclock_ns") for c in cams.values() if c.get("first_frame_wallclock_ns")]
            problems = list(e.get("sync_warnings") or [])
            problems += ["%s: %s" % (n, err) for n, err in sorted((e.get("errors") or {}).items())]
            problems += ["%s exited with code %s" % (n, c.get("exit_code")) for n, c in sorted(cams.items())
                         if not exit_ok(c)]
            problems += ["%s stopped recording early: %s" % (n, c["ended_early"]) for n, c in sorted(cams.items())
                         if c.get("ended_early")]
            # Dropped frames are shown with each camera's frame count, not repeated here.
            takes.setdefault(tid, {})["recorded"] = {
                "problems": problems,
                "started_at": min(wc) / 1e9 if wc else e.get("started_at"),
                "length_s": max([c.get("duration_s") or 0 for c in cams.values()] or [0]),
                "cameras": {n: {"frames": c.get("frames"), "dropped": c.get("dropped_frames") or 0,
                                "bytes": c.get("bytes")}
                            for n, c in sorted(cams.items())},
            }
            for part, m in self.phones.manifests(tid).items():
                done = bool(m and m.get("complete"))            # every piece on the hub (ingest joins them)
                takes[tid]["recorded"]["cameras"][part] = {
                    "label": (m or {}).get("label"), "frames": m.get("frames") if done else None,
                    "dropped": (m.get("dropped_frames") or 0) if done else 0, "phone": True, "uploading": not done,
                    "bytes": m.get("bytes") if done else None}
                if not done:
                    takes[tid]["recorded"]["cameras"][part].update(self.phones.sending(tid, part))
                if done:
                    takes[tid]["recorded"]["length_s"] = max(takes[tid]["recorded"]["length_s"],
                                                             m.get("duration_s") or 0)
        for tid in self.deletes_asked():
            if tid in takes:
                takes[tid].update(deleting=True, delete_error=None)
        st["drive_view"] = drive_view(takes, index)
        st["takes"] = dict(sorted(takes.items())[-limit:])
        copied = st.get("audio") or {}
        unread = unread_ingest_jobs(self.cfg)       # asked for during a long step: show them as queued too
        jobs = with_unread_jobs(st.get("renders") or {}, unread["renders"])
        syncs = with_unread_jobs(st.get("syncs") or {}, unread["syncs"])
        videos = st.get("videos") or {}
        for tid, t in st["takes"].items():
            of_take = {k.split("/", 1)[1]: j for k, j in jobs.items() if k.startswith(tid + "/")}
            # one to show of each kind
            for song_kind in {k.rsplit(":", 1)[0] for k in of_take if k.count(":") == 2}:
                song_id, kind = song_kind.split(":")
                of_take[song_kind] = shown_job(song_jobs(jobs, tid, song_id, kind))
            a = self.audio.summary(tid, set(copied.get(tid) or {}),
                                   of_take,
                                   {k.split("/", 1)[1]: j for k, j in syncs.items() if k.startswith(tid + "/")},
                                   videos.get(tid) or {})
            for song in a.get("songs") or []:
                made = song_jobs(jobs, tid, song["id"], "edit")
                self.add_youtube(tid, song, shown_job(made) or {})
                # The archive's table: every render waiting, running or failed, and the checkpoints.
                song["jobs"] = [self.job_in_the_table(job) for job in made + song_jobs(jobs, tid, song["id"], "story")
                                if job.get("status") != "done"]
                self.add_video_names(song)
                song["checkpoints"] = self.checkpoints.list(tid, song["id"])
                song["audio"] = self.editor.current_audio(tid, song)
            if a:
                t["audio"] = a
        return st

    def add_video_names(self, song):
        """Put the user's names with the song's videos, finished and being made.

        Each gets "key" (audio.video_key), "asked" (when Generate was pressed: its name until it gets
        another) and "name" (the user's, or None).
        """
        given = song.pop("video_names", {})
        for made in song["videos"] + song["jobs"]:
            kind = "story" if "story" in (made.get("format"), made.get("kind")) else "video"
            key = audio.video_key(kind, made.get("asked"), made.get("number"))
            asked = made.get("asked") or (made.get("checkpoint") or "")[:15]      # an older one: about then
            if not asked and (made.get("made_at") or made.get("queued_at")):
                asked = time.strftime("%Y%m%d-%H%M%S", time.localtime(made.get("made_at") or made["queued_at"]))
            made.update(key=key, asked=asked or None, name=given.get(key))

    def job_in_the_table(self, job):
        """The parts of a render job that the archive's table shows."""
        out = {k: job.get(k) for k in ("kind", "status", "progress", "eta_s", "error", "status_note", "version",
                                       "checkpoint", "queued_at", "asked", "finished", "youtube")}
        out["youtube_channel"] = self.youtube_channel_name(job.get("youtube_channel")) if job.get("youtube") else None
        return out

    def add_youtube(self, take, song, job):
        """Put the YouTube upload with the song's video render and with every finished video.

        A fourth step after Write to drive for the render, a link in YouTube Studio for a video.
        """
        if song.get("render") is not None:
            song["render"].update(youtube=job.get("youtube"), upload_error=job.get("upload_error"),
                                  youtube_channel=self.youtube_channel_name(job.get("youtube_channel"))
                                  if job.get("youtube") else None,
                                  upload=self.youtube_upload(job.get("upload")))
        song["videos"] = [dict(v, youtube=None if v.get("format") == "story"       # stories never go to YouTube
                               else self.youtube_upload("%s_%s_video%s" % (take, song["id"], v.get("number"))))
                          for v in song.get("videos") or []]

    def is_uploading(self):
        """Is hub-upload sending a video to YouTube now?"""
        try:
            names_there = os.listdir(self.cfg["youtube_spool_dir"])
        except OSError:
            return False
        return any((self.youtube_upload(name[:-len(".json")]) or {}).get("status") == "uploading"
                   for name in names_there if name.endswith(".json"))

    # -- playback from the STUDIO drive (read-only mount, managed by hub-ingest)
    def touch_lease(self):
        """Ask hub-ingest to keep the drive mounted read-only (see Ingest.viewing)."""
        p = os.path.join(self.cfg["ingest_dir"], "playback.lease")
        with open(p, "a"):
            pass
        os.utime(p)

    def drive_mounted(self):
        """Is the STUDIO drive mounted now?"""
        try:
            with open("/proc/mounts") as f:
                return any(line.split()[1] == self.cfg["drive_mount"] for line in f)
        except OSError:
            return False

    def take_folder(self, take_id):
        """The take's folder on the STUDIO drive (mounted or not)."""
        return os.path.join(self.cfg["drive_mount"], "takes",
                            "%s-%s-%s_%s" % (take_id[:4], take_id[4:6], take_id[6:8], take_id))

    def wait_for_drive(self, wait_s=8.0):
        """Ask hub-ingest to mount the drive read-only and wait for it. False if it doesn't come."""
        self.touch_lease()
        deadline = time.monotonic() + wait_s
        while not self.drive_mounted():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.25)
        return True

    def read_take_document(self, take_id):
        """The take's take.json (written by ingest) from the drive."""
        if not self.wait_for_drive():
            raise editor_projects.ProjectError("the STUDIO drive isn't plugged in")
        try:
            with open(os.path.join(self.take_folder(take_id), "take.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            raise editor_projects.ProjectError("take %s isn't on the drive yet (ingest)" % take_id) from None

    def part_to_play(self, item):
        """What an item of the playlist plays, for playback.py; ValueError when it's gone."""
        take, song, checkpoint, story = playlist.parts_of(item)
        kept = self.checkpoints.get(take, song, checkpoint) if checkpoint else None
        return dict(self.editor.part(take, song, kept, story), item=item, take=take)

    def camera_times(self, take_id):
        """When each camera of a take recorded, for playback.py."""
        return {camera["id"]: [camera["file_zero_ns"], camera["first_frame_ns"], camera["last_frame_ns"]]
                for camera in editor_projects.describe_cameras(self.read_take_document(take_id))}

    def read_drive_edit(self, take_id, song_id):
        """The working cut in the take's folder on the drive (copied there by hub-ingest), or None."""
        if not self.drive_mounted():
            return None                              # read_take_document has just waited for it
        path = os.path.join(self.take_folder(take_id), "edits", song_id, "working-edit.json")
        try:
            with open(path) as f:
                edit = json.load(f)
        except (OSError, ValueError):
            return None
        return edit if isinstance(edit, dict) else None

    def media_file(self, take_id, rel, wait_s=8.0):
        """(path, None) or (None, http_code).

        rel: "cam1.mov", "edits/<song>/<name>.mp4" or "edits/<song>/<name>-thumbnail.jpg" (already
        checked by the route's pattern). Waits for hub-ingest to mount the drive.
        """
        self.touch_lease()
        if not rel.endswith((".mov", ".mp4", ".jpg")):
            rel += ".mov"
        p = os.path.join(self.cfg["drive_mount"], "takes",
                         "%s-%s-%s_%s" % (take_id[:4], take_id[4:6], take_id[6:8], take_id), rel)
        deadline = time.monotonic() + wait_s
        while not self.drive_mounted():
            if time.monotonic() > deadline:
                return None, 503
            time.sleep(0.25)
        return (p, None) if os.path.isfile(p) else (None, 404)

    def delete_blockers(self, take_id):
        """Why the take can't be deleted now ([] if it can).

        Ingested takes and ones whose ingest failed or stopped half way (user, 2026-11-21: "should
        operate also on faulty data"); hub-ingest also deletes the copies left on the cameras. Not
        while ingest is working on the take, and the drive must be plugged in when part of the take
        is on it.
        """
        if self.rig_busy():
            return ["not while a take or live session is running"]
        if (self.playback.status() or {}).get("take") == take_id:
            return ["it's playing on the screens: stop it first"]
        st = self.read_ingest_file()
        take = (st.get("takes") or {}).get(take_id)
        if take is None:
            return ["the hub doesn't have this take (not ingested yet?)"]
        cameras = [c for c in take.values() if isinstance(c, dict)]
        if st.get("current") == take_id or any(c.get("step") for c in cameras):
            return ["ingest is working on it right now: try again when it's done or paused"]
        index = st.get("drive_index") or {}
        on_drive = (take.get("complete") or take.get("drive_id") or take_id in (index.get("takes") or {})
                    or any("written" in (c.get("done") or []) for c in cameras))
        if on_drive and not index.get("present") or take.get("complete") and take_id not in (index.get("takes") or {}):
            return ["its drive isn't plugged in"]
        reasons = self.unfinished_work(st, take_id)
        try:
            songs = self.audio.list(take_id).get("songs") or []
        except ValueError:                           # not in the take log (adopted from a drive): no uploads here
            songs = []
        if any(not v.get("complete") for song in songs for v in song["versions"]):
            reasons.append("a bounce is still uploading")
        return reasons

    def unfinished_work(self, st, take_id, song=None):
        """What is being made or sent right now for a take, or for one song of it."""
        owner = "%s/%s" % (take_id, song) if song else take_id
        uploads = "%s_%s_" % (take_id, song) if song else take_id + "_"
        reasons = []
        for jobs, what in ((st.get("renders") or {}, "a video is being made"),
                           (st.get("syncs") or {}, "a bounce is syncing")):
            if any(k.startswith((owner + "/", owner + ":")) and j.get("status") in ("queued", "rendering", "paused",
                                                                                    "checking",
                                                                                    "writing", "syncing")
                   for k, j in jobs.items()):
                reasons.append(what)
        spool = self.cfg["youtube_spool_dir"]
        for name in sorted(os.listdir(spool)) if os.path.isdir(spool) else []:
            if name.startswith(uploads) and name.endswith(".json"):
                record = self.youtube_upload(name[:-len(".json")]) or {}
                if record.get("status") not in (None, "done", "error"):
                    reasons.append("a video is still uploading to YouTube")
                    break
        return reasons

    def request_delete_song(self, take_id, song):
        """The hub page's "delete edit": one song with its audio, cut, checkpoints and videos.

        It leaves the page at once; hub-ingest removes the files (ingest.clean_deleted_songs).
        Videos already on YouTube stay there.
        """
        if self.rig_busy():
            raise Refused(["not while a take or live session is running"])
        st = self.read_ingest_file()
        index = st.get("drive_index") or {}
        take = (st.get("takes") or {}).get(take_id) or {}
        reasons = []
        if take.get("complete") and not (index.get("present") and take_id in (index.get("takes") or {})):
            reasons.append("its drive isn't plugged in")
        unread = unread_ingest_jobs(self.cfg)
        jobs = {"renders": with_unread_jobs(st.get("renders") or {}, unread["renders"]),
                "syncs": with_unread_jobs(st.get("syncs") or {}, unread["syncs"])}
        reasons += self.unfinished_work(jobs, take_id, song)
        cutting = self.ai_cut.running
        if cutting and (cutting["take"], cutting["song"]) == (take_id, song):
            reasons.append("a smart cut is running")
        if (self.playlist.playing() or "").startswith("%s/%s/" % (take_id, song)):
            reasons.append("it's playing on the screens: stop it first")
        if reasons:
            raise Refused(reasons)
        self.playlist.forget(take_id, song)
        return self.audio.delete_song(take_id, song)

    def take_camera_tags(self, take, summary):
        """The take record's camera_tags: each of its cameras' role, as copied at REC.

        A camera without tags then (a phone that joined later, one tagged during the take) gets its
        tags as they are at STOP.
        """
        at_rec = take.get("camera_tags") or {}
        now = self.tags.current()
        cameras = list(take.get("nodes") or []) + [names.base_camera(p) for p in summary.get("phones") or []]
        return {c: at_rec.get(c) or now[c] for c in cameras if at_rec.get(c) or now.get(c)}

    def request_delete_take(self, take_id):
        """Ask hub-ingest to delete a take: the hub page's "delete take".

        The hub page's "delete take": the take's folder on the drive (cameras, bounces, videos,
        edits) and everything the hub keeps for it. Done by hub-ingest, which mounts the drive
        read-write (ingest.run_deletes). Videos already on YouTube stay there.
        """
        if not audio.TAKE.match(take_id or ""):
            raise ValueError("bad take id")
        reasons = self.delete_blockers(take_id)
        if reasons:
            raise Refused(reasons)
        self.names.set("takes", take_id, "")
        self.tags.forget_take(take_id)
        self.playlist.forget(take_id)
        return self.ingest_command("delete_take", take=take_id)

    def deletes_asked(self):
        """Takes with a delete command hub-ingest hasn't picked up yet (shown as deleting at once)."""
        folder = os.path.join(self.cfg["ingest_dir"], "commands")
        out = set()
        for name in os.listdir(folder) if os.path.isdir(folder) else []:
            if name.endswith("-delete_take.json"):
                try:
                    with open(os.path.join(folder, name)) as f:
                        out.add(json.load(f).get("take"))
                except (OSError, ValueError):
                    pass
        return out

    def ingest_command(self, cmd, **fields):
        """Leave a command for hub-ingest in its commands folder."""
        d = os.path.join(self.cfg["ingest_dir"], "commands")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "%d-%s.json" % (time.time_ns(), cmd))
        with open(p + ".tmp", "w") as f:
            json.dump(dict(fields, cmd=cmd), f)
        os.replace(p + ".tmp", p)
        return dict(fields, queued=cmd)

    def film_overlays(self):
        """The film overlays added with hub/tools/add_overlay.py, for the editor's Effects."""
        folder = os.path.join(self.cfg["state_dir"], "overlays")
        out = []
        for overlay_id in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            try:
                with open(os.path.join(folder, overlay_id, "overlay.json")) as f:
                    info = json.load(f)
            except (OSError, ValueError):
                continue
            info["preview_url"] = "/media-overlay/%s/preview.mp4" % overlay_id
            out.append(info)
        return {"overlays": out}

    def look_tables(self):
        """The colour tables the editor offers as filters.

        The colour tables the editor offers as filters (user, 2026-12-01: macOS's Photo Effect
        Process): <id>.cube files made on the Mac by mac/make_look_table.swift and copied by the
        deploy to <state_dir>/look-tables; named by their TITLE line.
        """
        folder = os.path.join(self.cfg["state_dir"], "look-tables")
        out = []
        for file_name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            table_id = file_name[:-len(".cube")]
            if not (file_name.endswith(".cube") and LOOK_TABLE_ID.match(table_id)):
                continue
            name = table_id
            try:
                with open(os.path.join(folder, file_name)) as f:
                    for line in f:
                        if line.startswith("TITLE"):
                            name = line[len("TITLE"):].strip().strip('"')[:60] or table_id
                            break
                        if line[:1].isdigit():
                            break
            except OSError:
                continue
            out.append({"id": table_id, "name": name, "url": "/look-tables/%s.cube" % table_id})
        return {"tables": out}

    def youtube_channels(self):
        """The channels the hub has a login for: [{id, name}].

        (mac/youtube_login.py makes a login; the deploy copies it to channels/<id>.json)
        """
        folder = self.cfg["youtube_channels_dir"]
        out = []
        for file_name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            channel = file_name[:-len(".json")]
            if not (file_name.endswith(".json") and YOUTUBE_CHANNEL_ID.match(channel)):
                continue
            try:
                with open(os.path.join(folder, file_name)) as f:
                    login = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(login, dict) and all(login.get(k) for k in ("client_id", "client_secret", "refresh_token")):
                out.append({"id": channel, "name": str(login.get("name") or channel)[:100]})
        return out

    def youtube_channel_name(self, channel):
        """The channel's name as the pages show it (None: the default channel)."""
        channel = channel or self.cfg["youtube_default_channel"]
        return next((c["name"] for c in self.youtube_channels() if c["id"] == channel), channel)

    def youtube_status(self):
        """The channels the hub can upload to, and the one old requests go to."""
        channels = self.youtube_channels()
        return {"signed_in": bool(channels), "channels": channels,
                "default_channel": self.cfg["youtube_default_channel"]}

    def youtube_upload(self, key):
        """hub-upload's record of one upload, as the editor shows it, or None."""
        if not key or "/" in key:
            return None
        try:
            with open(os.path.join(self.cfg["youtube_spool_dir"], key + ".json")) as f:
                record = json.load(f)
        except (OSError, ValueError):
            return None
        out = {k: record.get(k) for k in ("status", "progress", "url", "studio_url", "note", "error", "video_number",
                                          "thumbnail", "thumbnail_error", "finished_at", "queued_at")}
        out["channel"] = self.youtube_channel_name(record.get("channel"))
        return out

    def request_edit_render(self, take, song, youtube_channel=None, kind="edit"):
        """The editor's edit as the finished video (hub-ingest's edit_render.py), when idle.

        youtube_channel: then upload it (private) to that channel, when the hub is signed in to it
        (the song's choice in the editor; None: no upload). kind "story": its Instagram story
        instead (story_render.py; never uploaded). The render is made from a checkpoint of the edit
        as it is now (checkpoints.py), so several can wait in the queue while the edit goes on
        changing (user, 2026-12-31).
        """
        if kind not in ("edit", "story"):
            raise ValueError("kind must be edit or story")
        path = self.editor.working_copy_path(take, song)
        if not os.path.exists(path):
            older = self.editor._older_per_version_copy(take, song)
            if not older:
                raise ValueError("nothing to render yet: make a cut in the editor first")
            shutil.copyfile(older, path)                 # edits saved per bounce version before 2026-11-17
        if youtube_channel is not None and not YOUTUBE_CHANNEL_ID.match(str(youtube_channel)):
            raise ValueError("bad YouTube channel")
        signed_in = {c["id"] for c in self.youtube_channels()}
        if kind != "edit" or youtube_channel not in signed_in:
            youtube_channel = None
        try:
            song_name = next(s["name"] for s in self.audio.list(take)["songs"] if s["id"] == song) or song
        except (ValueError, OSError, KeyError, StopIteration):
            song_name = song
        checkpoint = self.checkpoints.make(take, song, "story" if kind == "story" else "video")
        jobs = song_jobs(self.render_jobs(), take, song, kind)
        if any(job.get("checkpoint") == checkpoint["id"] and job.get("status") in ACTIVE_JOB for job in jobs):
            return {"already": True, "checkpoint": checkpoint}
        self.ingest_command("render", take=take, song=song, version=checkpoint["bounce_version"], kind=kind,
                            checkpoint=checkpoint["id"], asked=time.strftime("%Y%m%d-%H%M%S"),
                            youtube=youtube_channel is not None, youtube_channel=youtube_channel,
                            song_name=song_name, take_name=self.names.take(take))
        return {"queued": "render", "checkpoint": checkpoint}

    def render_jobs(self):
        """hub-ingest's renders, with the requests it hasn't read yet."""
        try:
            with open(os.path.join(self.cfg["ingest_dir"], "state.json")) as f:
                jobs = json.load(f).get("renders") or {}
        except (OSError, ValueError):
            jobs = {}
        return with_unread_jobs(jobs, unread_ingest_jobs(self.cfg)["renders"])

    def edit_render_status(self, take, song, kind="edit"):
        """The render to show for this song's edit (kind "story": for its story).

        The render to show for this song's edit (kind "story": for its story): the one being made,
        the next one, or the newest finished (or {}); and how many more are waiting.
        """
        jobs = song_jobs(self.render_jobs(), take, song, "story" if kind == "story" else "edit")
        job = shown_job(jobs) or {}
        status = {k: job.get(k) for k in ("status", "progress", "eta_s", "error", "file", "status_note", "length_s",
                                          "render_s", "version", "video_number", "youtube", "upload_error",
                                          "thumbnail_error", "checkpoint")}
        status["waiting"] = sum(1 for other in jobs if other.get("status") == "queued" and other is not job)
        status["upload"] = self.youtube_upload(job.get("upload"))
        status["youtube_channel"] = (self.youtube_channel_name(job.get("youtube_channel")) if job.get("youtube")
                                     else None)
        return status

    def checkpoint_list(self, take, song):
        """The song's checkpoints, newest first, each with the videos made from it."""
        videos = (((self.read_ingest_file() or {}).get("videos") or {}).get(take) or {}).get(song) or []
        active = [job for kind in ("edit", "story") for job in song_jobs(self.render_jobs(), take, song, kind)
                  if job.get("status") in ACTIVE_JOB]
        out = self.checkpoints.list(take, song)
        for found in out:
            found["videos"] = [{"format": v.get("format") or "video", "number": v.get("number"), "file": v.get("file")}
                               for v in videos if v.get("checkpoint") == found["id"]]
            found["rendering"] = any(job.get("checkpoint") == found["id"] for job in active)
        return {"checkpoints": out}

    def checkpoint_project(self, take, song, checkpoint_id):
        """The song opened at an older state, to look at and perhaps go back to."""
        document = self.checkpoints.get(take, song, checkpoint_id)
        project = self.editor.project(take, song, checkpoint=document)
        project["checkpoint"] = checkpoints.summary(document)
        return project

    def sync_job(self, take, song, version):
        """hub-ingest's automatic sync job for this bounce version (also one it hasn't read yet), or None."""
        jobs = with_unread_jobs((self.read_ingest_file() or {}).get("syncs") or {},
                                unread_ingest_jobs(self.cfg)["syncs"])
        return jobs.get("%s/%s/v%d" % (take, song, version))

    def request_sync(self, take, song, version):
        """hub-ingest syncs the bounce to the take from the hub mic (audiosync.py)."""
        v = self.audio.version_info(take, song, int(version))
        if not v.get("complete"):
            raise ValueError("that version isn't finished uploading")
        return self.ingest_command("sync", take=take, song=song, version=int(version))

    # -- LIVE
    def live(self, on, names=None):
        """Switch LIVE on or off, for all cameras or the named ones."""
        if not self.op_lock.acquire(blocking=False):
            raise Refused(["another operation is in progress"])
        self.playback.stop()
        try:
            with self.lock:
                on_air_take = self.take if self.state == "recording" and (self.take or {}).get("on_air") else None
                if self.state != "idle" and (on or names or not on_air_take):
                    raise Refused(["rig is %s" % self.state])
            if on_air_take:                         # LIVE off: its recording ends first
                self._end_on_air_take(on_air_take)
            if not names:                           # LIVE on or off: what was said about before is over
                with self.lock:
                    self.message = None
            everyone = not names                    # the LIVE key: every Pi, and the phones
            names = names or list(self.cfg["nodes"])
            path = "/live/start" if on else "/live/stop"
            if not on:
                self.nodes_live = (self.nodes_live or set()) - set(names)
            if everyone and not on:
                self.phones_live = False
            with self.holding_cameras():
                ok, err = self._parallel(names, lambda n: self.nodes.post(n, path, timeout=25))
            self.stop_owed -= set(names)
            if not on:
                self.stop_owed |= set(err)
                for n, e in sorted(err.items()):
                    log("%s: LIVE's stop failed: %s" % (n, e))
                err = {n: "%s. It may still be live; the hub keeps asking it to stop." % e for n, e in err.items()}
            if on:
                self.nodes_live = (self.nodes_live or set()) | set(ok)
                # MediaMTX starts from mediamtx.yml: give each stream the hub's settings
                # (picture, focus), which it otherwise forgets on every restart.
                _, err2 = self._parallel(sorted(ok), self.push_live)
                err.update({n: "settings: %s" % e for n, e in err2.items()})
                if everyone:                        # with no Pi up, the phones can still go live
                    self.phones_live = bool(ok or self.phones.ready())
            self.poll_once()
            if everyone and not on:
                self.record_too.back_on()
            if on and everyone and self.record_too.on:
                try:
                    live_record.start(self)
                except Exception as e:  # noqa: BLE001 - LIVE is up, and that's what counts
                    log("LIVE isn't recorded: %s" % e)
                    with self.lock:
                        self.message = "LIVE is on, but it isn't recorded: %s." % e
            return {"ok": sorted(ok), "errors": err}
        finally:
            self.op_lock.release()


# ---------------------------------------------------------------- HTTP

STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json",
                ".css": "text/css", ".svg": "image/svg+xml", ".ico": "image/x-icon",
                ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",       # editor fonts
                ".txt": "text/plain; charset=utf-8",                                     # and their licences
                ".png": "image/png",                                           # the brand frame
                ".webmanifest": "application/manifest+json"}                   # the tripod page on the home screen


class Handler(BaseHTTPRequestHandler):
    """The hub's HTTP API, its pages and its media files."""

    hub = None
    server_version = "hubd/" + VERSION

    def log_message(self, fmt, *args):
        if not self.path.startswith(self.QUIET):
            sys.stderr.write("%s %s\n" % (self.command, fmt % args))

    def _send(self, code, body, ctype="application/json", headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else {}

    # A camera's .mov, or a rendered video: /media/<take>/edits/<song>/<name>.mp4, or its
    # YouTube thumbnail: /media/<take>/edits/<song>/<name>-thumbnail.jpg
    MEDIA = re.compile(r"^/media/(\d{8}-\d{6})/((?:[a-z0-9](?:[a-z0-9-]{0,40}[a-z0-9])?\.mov)"
                       r"|(?:edits/[a-z0-9-]{1,41}/[a-z0-9-]{1,60}\.mp4)"
                       r"|(?:edits/[a-z0-9-]{1,41}/[a-z0-9-]{1,60}-thumbnail\.jpg))$")
    P_CHUNK = re.compile(r"^/api/phone/chunk/([^/]+)/([^/]+)/(\d{1,6})\.(h264|json)$")
    P_HAVE = re.compile(r"^/api/phone/have/([^/]+)/([^/]+)$")
    P_FINISH = re.compile(r"^/api/phone/finish/([^/]+)/([^/]+)$")
    P_LOG = re.compile(r"^/api/phone/log/([^/]+)$")
    P_SNAP = re.compile(r"^/api/snap/(cam\d+)\.jpg$")
    P_PHONE_SNAP = re.compile(r"^/api/snap/phone/([^/]+)\.jpg$")
    P_PHONE_SNAP_PUT = re.compile(r"^/api/phone/snap/([^/]+)$")
    P_CAM_SETTINGS = re.compile(r"^/api/camera/(cam\d+)/settings$")
    P_PHONE_DO = re.compile(r"^/api/phone/([^/]+)/(identify|reload)$")
    P_PHONE_LIVE = re.compile(r"^/api/phone/live/([^/]+)$")
    P_WATCH = re.compile(r"^/api/live/watch/([^/]+)$")
    P_SHOW_STILL = re.compile(r"^/api/show/still/([a-z0-9-]+)\.jpg$")
    P_PHONE_ME = re.compile(r"^/api/phone/me/([^/]+)$")
    P_AUDIO = re.compile(r"^/api/audio/(\d{8}-\d{6})$")
    P_TAKE_DELETE = re.compile(r"^/api/takes/(\d{8}-\d{6})/delete$")
    P_EDITOR = re.compile(r"^/api/editor/(\d{8}-\d{6})/([a-z0-9-]{1,41})$")
    # The AI cut: a song version's preview and run; a song's runs.
    P_AI_SONG = re.compile(r"^/api/ai-cut/(\d{8}-\d{6})/([a-z0-9-]{1,41})/(preview|run|audio)$")
    P_AI_RUNS = re.compile(r"^/api/ai-cut/(\d{8}-\d{6})/([a-z0-9-]{1,41})/runs(?:/([0-9-]{15,24})(/audio)?)?$")
    P_LATEST_AUDIO = re.compile(r"^/api/editor/(\d{8}-\d{6})/([a-z0-9-]{1,41})/latest-audio$")
    P_CHECKPOINTS = re.compile(r"^/api/editor/(\d{8}-\d{6})/([a-z0-9-]{1,41})/checkpoints$")
    P_CHECKPOINT = re.compile(r"^/api/editor/(\d{8}-\d{6})/([a-z0-9-]{1,41})/checkpoints/(\d{8}-\d{6}(?:-\d{1,3})?)$")
    P_CHECKPOINT_RESTORE = re.compile(r"^/api/editor/(\d{8}-\d{6})/([a-z0-9-]{1,41})"
                                      r"/checkpoints/(\d{8}-\d{6}(?:-\d{1,3})?)/restore$")
    P_EDITOR_RENDER = re.compile(r"^/api/editor/(\d{8}-\d{6})/([a-z0-9-]{1,41})/render$")
    P_EDITOR_WAVEFORM = re.compile(r"^/api/editor/(\d{8}-\d{6})/([a-z0-9-]{1,41})/v(\d{1,4})/waveform$")
    # Strip thumbnails (hub-ingest's thumbnails.py): index.json and sheet-NNN.jpg per camera.
    # Film overlays (hub/tools/add_overlay.py): /media-overlay/<id>/clip.mp4 or preview.mp4
    LOOK_TABLE = re.compile(r"^/look-tables/([a-z0-9][a-z0-9-]{0,39})\.cube$")
    MEDIA_OVERLAY = re.compile(r"^/media-overlay/([a-z0-9][a-z0-9-]{0,40})/(clip|preview)\.mp4$")
    MEDIA_PROXY = re.compile(r"^/media-proxy/(\d{8}-\d{6})/([a-z0-9][a-z0-9-]{0,40})\.mp4$")
    MEDIA_THUMBS = re.compile(r"^/media-thumbs/(\d{8}-\d{6})/([a-z0-9][a-z0-9-]{0,40})/(index\.json|sheet-\d{3}\.jpg)$")
    P_AUDIO_SONGS = re.compile(r"^/api/audio/(\d{8}-\d{6})/songs$")
    P_AUDIO_VERSIONS = re.compile(r"^/api/audio/(\d{8}-\d{6})/([a-z0-9-]+)/versions$")
    P_AUDIO_PIECE = re.compile(r"^/api/audio/(\d{8}-\d{6})/([a-z0-9-]+)/v(\d+)\?offset=(\d+)$")
    P_AUDIO_FINISH = re.compile(r"^/api/audio/(\d{8}-\d{6})/([a-z0-9-]+)/v(\d+)/finish$")
    P_AUDIO_NAME = re.compile(r"^/api/audio/(\d{8}-\d{6})/([a-z0-9-]+)/name$")
    P_VIDEO_NAME = re.compile(r"^/api/audio/(\d{8}-\d{6})/([a-z0-9-]+)/video-name$")
    P_AUDIO_DELETE = re.compile(r"^/api/audio/(\d{8}-\d{6})/([a-z0-9-]+)/delete$")
    P_AUDIO_CHOOSE = re.compile(r"^/api/audio/(\d{8}-\d{6})/([a-z0-9-]+)/choose$")
    QUIET = ("/api/status", "/api/time", "/api/phone/poll", "/api/phone/chunk", "/api/phone/log",
             "/api/snap/", "/api/phone/snap/", "/api/show/screen")

    def from_the_network(self):
        """Does somebody else ask, not a program on the hub itself?"""
        return self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def parse_request(self):
        """Every method passes the request guard before its do_ method runs."""
        if not super().parse_request():
            return False
        reason = request_guard.refusal(self.headers)
        if reason:
            self.close_connection = True        # the body, if any, isn't read
            self._send(403, {"error": reason})
            return False
        return True

    def do_HEAD(self):
        """The headers of a media file, so that a player can ask for its size."""
        if self.MEDIA.match(self.path.split("?")[0]):
            return self._media(head=True)
        if self.MEDIA_AUDIO.match(self.path.split("?")[0]):
            return self._media_audio(head=True)
        if self.MEDIA_SCRATCH.match(self.path.split("?")[0]):
            return self._media_scratch(head=True)
        if self.MEDIA_PROXY.match(self.path.split("?")[0]):
            return self._media_proxy(head=True)
        if self.MEDIA_OVERLAY.match(self.path.split("?")[0]):
            return self._media_overlay(head=True)
        self.send_response(405)
        self.end_headers()

    # A song version's bounce, from the hub's own audio folder (no drive needed).
    MEDIA_AUDIO = re.compile(r"^/media-audio/(\d{8}-\d{6})/([a-z0-9-]{1,41})/v(\d{1,4})$")
    AUDIO_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".flac": "audio/flac", ".m4a": "audio/mp4",
                   ".aif": "audio/aiff", ".aiff": "audio/aiff", ".ogg": "audio/ogg"}

    def _media_overlay(self, head=False):
        overlay_id, kind = self.MEDIA_OVERLAY.match(self.path.split("?")[0]).groups()
        path = os.path.join(self.hub.cfg["state_dir"], "overlays", overlay_id, kind + ".mp4")
        if not os.path.isfile(path):
            return self._send(404, {"error": "no such overlay"})
        return self._serve_file(path, "video/mp4", head)

    def _media_proxy(self, head=False):
        """An editing proxy (hub-ingest's proxies.py), from the hub's SD card."""
        take_id, camera_id = self.MEDIA_PROXY.match(self.path.split("?")[0]).groups()
        path = os.path.join(self.hub.cfg["state_dir"], "proxies", take_id, camera_id + ".mp4")
        if not os.path.isfile(path):
            return self._send(404, {"error": "no editing proxy yet"})
        return self._serve_file(path, "video/mp4", head)

    def _media_audio(self, head=False):
        take_id, song_id, version = self.MEDIA_AUDIO.match(self.path.split("?")[0]).groups()
        try:
            info = self.hub.audio.version_info(take_id, song_id, int(version))
        except ValueError as e:
            return self._send(404, {"error": str(e)})
        if not info.get("complete"):
            return self._send(404, {"error": "that version isn't finished uploading"})
        path = os.path.join(self.hub.audio.take_dir(take_id), song_id, "v%s" % version, info["filename"])
        content_type = self.AUDIO_TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
        return self._serve_file(path, content_type, head)

    # The hub mic's recording of a take (scratch.py), finished, from the hub's SD card.
    MEDIA_SCRATCH = re.compile(r"^/media-scratch/(\d{8}-\d{6})$")

    def _media_scratch(self, head=False):
        take_id = self.MEDIA_SCRATCH.match(self.path.split("?")[0]).group(1)
        try:
            path = os.path.join(self.hub.audio.take_dir(take_id), "scratch", "scratch.wav")
        except ValueError as e:
            return self._send(404, {"error": str(e)})
        if not os.path.isfile(path):          # still scratch.wav.part while the take records
            return self._send(404, {"error": "no finished hub mic recording for this take"})
        return self._serve_file(path, "audio/wav", head)

    # The sound of a take that plays on the screens (playback_sound.py): they ask for one piece at a time.
    MEDIA_PLAYBACK = re.compile(r"^/media-playback/([0-9a-f.pcm-]{1,60})(?:\?screen=([\w-]{1,40}))?$")

    def _media_playback(self):
        name, screen = self.MEDIA_PLAYBACK.match(self.path).groups()
        path = self.hub.take_sound.path(name)
        if not path:
            return self._send(404, {"error": "no such sound"})
        return self._serve_file(path, "application/octet-stream", whose=("sound", screen))

    def _media(self, head=False):
        """Serve a take's .mov from the drive, with Range support (seeking)."""
        take_id, rel = self.MEDIA.match(self.path.split("?")[0]).groups()
        path, err = self.hub.media_file(take_id, rel)
        if err:
            msg = {503: "STUDIO drive not available", 404: "not on the drive"}[err]
            return self._send(err, {"error": msg})
        # H.264 in .mov; browsers play it as mp4. Long reads keep the drive mounted.
        content_type = "image/jpeg" if rel.endswith(".jpg") else "video/mp4"
        return self._serve_file(path, content_type, head, keep_drive_alive=True)

    def _serve_file(self, path, content_type, head=False, keep_drive_alive=False, whose=None):
        """Send a file with HTTP Range support (seeking in players and WebCodecs readers).

        whose: for the signal map (Traffic.count); None: somebody watching a take.
        """
        whose = whose or ("archive", self.client_address[0])
        counts = self.from_the_network()
        size = os.path.getsize(path)
        start, end, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if head:
            return
        touched = time.monotonic()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    b = f.read(min(1 << 18, left))
                    if not b:
                        break
                    self.wfile.write(b)
                    if counts:
                        self.hub.traffic.count(whose, len(b))
                    left -= len(b)
                    if keep_drive_alive and time.monotonic() - touched > 30:   # long reads keep the mount alive
                        self.hub.touch_lease()
                        touched = time.monotonic()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass          # viewer seeked/closed, or the drive was ejected mid-read

    def _ai_cut(self, method, body):
        """The AI cut's routes; Gemini's failures are explained in words (gemini.EXPLAINED)."""
        try:
            return self._send(*_ai_cut_route(self, method, body))
        except gemini.GeminiError as e:
            return self._send(502, {"error": str(e), "kind": e.kind})
        except ValueError as e:
            return self._send(400, {"error": str(e)})

    def do_GET(self):
        """Serve the pages, their files, the media and everything that is only read."""
        h = self.hub
        if self.MEDIA.match(self.path.split("?")[0]):
            return self._media()
        if self.MEDIA_AUDIO.match(self.path.split("?")[0]):
            return self._media_audio()
        if self.MEDIA_SCRATCH.match(self.path.split("?")[0]):
            return self._media_scratch()
        if self.MEDIA_PLAYBACK.match(self.path):
            return self._media_playback()
        if self.MEDIA_PROXY.match(self.path.split("?")[0]):
            return self._media_proxy()
        if self.MEDIA_OVERLAY.match(self.path.split("?")[0]):
            return self._media_overlay()
        path, _, query = self.path.partition("?")
        if path == "/api/show":                    # answers when it's news to the page (show.py)
            asked = urllib.parse.parse_qs(query)
            version = asked.get("after", [""])[0]
            feed = asked.get("feed", [""])[0]
            return self._send(200, h.show.wait(int(version) if version.isdigit() else None,
                                               asked.get("screen", [""])[0][:40],
                                               feed=int(feed) if feed.isdigit() else None,
                                               device=asked.get("device", [""])[0][:show.NAME_LENGTH]))
        m = self.P_SHOW_STILL.match(path)
        if m:
            jpeg = h.live_stills.get(m.group(1))
            return self._send(200, jpeg, "image/jpeg") if jpeg else self._send(404, {"error": "no picture yet"})
        if path == "/screen":                      # short, to type on any computer in the room
            return self._app_static("show", "screen.html")
        if self.path.split("?")[0] == "/api/youtube":
            return self._send(200, h.youtube_status())
        if self.path.split("?")[0] == "/api/overlays":
            return self._send(200, h.film_overlays())
        if self.path.split("?")[0] == "/api/look-tables":
            return self._send(200, h.look_tables())
        m = self.LOOK_TABLE.match(self.path.split("?")[0])
        if m:
            path = os.path.join(h.cfg["state_dir"], "look-tables", m.group(1) + ".cube")
            if not os.path.isfile(path):
                return self._send(404, {"error": "no such colour table"})
            return self._serve_file(path, "text/plain; charset=utf-8")
        m = self.MEDIA_THUMBS.match(self.path.split("?")[0])
        if m:
            path = os.path.join(h.cfg["state_dir"], "thumbs", *m.groups())
            if not os.path.isfile(path):
                return self._send(404, {"error": "no thumbnails yet"})
            with open(path, "rb") as f:
                return self._send(200, f.read(), "application/json" if path.endswith(".json") else "image/jpeg")
        m = self.P_EDITOR_RENDER.match(self.path.split("?")[0])
        if m:
            kind = "story" if "kind=story" in self.path else "edit"
            return self._send(200, h.edit_render_status(m.group(1), m.group(2), kind))
        m = self.P_CHECKPOINTS.match(path)
        if m:
            return self._send(200, h.checkpoint_list(*m.groups()))
        m = self.P_EDITOR_WAVEFORM.match(self.path.split("?")[0])
        if m:
            try:
                return self._send(200, h.editor.waveform(m.group(1), m.group(2), int(m.group(3))))
            except (ValueError, subprocess.CalledProcessError) as e:
                return self._send(400, {"error": str(e)})
        if self.path.startswith("/api/ai-cut/"):
            return self._ai_cut("GET", None)
        m = self.P_EDITOR.match(self.path.split("?")[0])
        if m:
            try:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                if query.get("checkpoint"):                                   # an older state of the edit, to look at
                    return self._send(200, h.checkpoint_project(m.group(1), m.group(2), query["checkpoint"][0]))
                return self._send(200, h.editor.project(m.group(1), m.group(2)))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
        if path in ("/show", "/show/"):            # a view of the hub page now; its first address
            return self._send(302, b"", "text/plain", {"Location": "/#show"})
        for app in self.STATIC_APPS:              # the hub page, the editor and what they share
            if self.path.split("?")[0] in ("/" + app, "/" + app + "/") or self.path.startswith("/" + app + "/"):
                return self._app_static(app)
        if self.path.split("?")[0] == "/api/status":
            if self.from_the_network():                 # not the hub's own services, which ask too
                h.page_seen_at = time.monotonic()
            return self._send(200, h.snapshot())
        if self.path == "/api/history":                 # sparklines: the last hour, one point per 10 s
            return self._send(200, h.history.as_dict())
        if self.path == "/api/takes":
            return self._send(200, h.read_log())
        if self.path == "/api/ingest":
            return self._send(200, h.ingest_state())
        if self.path == "/api/lamp":
            return self._send(200, h.lamp.status())
        m = self.P_AUDIO.match(self.path)
        if m:
            try:
                return self._send(200, h.audio.list(m.group(1)))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
        if self.path == "/api/time":
            return self._send(200, {"hub_ns": time.time_ns()})
        m = self.P_HAVE.match(self.path)
        if m:
            try:
                return self._send(200, h.phones.have(*m.groups()))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
        m = self.P_PHONE_ME.match(self.path)
        if m:                                      # a phone page before its camera starts: its name
            try:
                return self._send(200, dict(h.phones.me(m.group(1)), name=h.names.camera(m.group(1))))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
        path, _, query = self.path.partition("?")
        m = self.P_SNAP.match(path)
        if m:
            try:
                q = urllib.parse.parse_qs(query)
                over = {"lens_position": float(q["lens"][0])} if "lens" in q else None
                jpg, info = h.snap(m.group(1), over)
                return self._send(200, jpg, "image/jpeg", {"X-Snap-Info": json.dumps(info)})
            except Refused as e:
                return self._send(409, {"error": str(e)})
            except NodeError as e:
                return self._send(502, {"error": str(e)})
            except ValueError as e:
                return self._send(400, {"error": str(e)})
        m = self.P_PHONE_SNAP.match(path)
        if m:
            got = h.phones.get_snap(m.group(1))
            if not got:
                return self._send(404, {"error": "no picture from this phone yet"})
            return self._send(200, got[0], "image/jpeg",
                              {"X-Snap-Info": json.dumps({"age_s": round(time.time() - got[1], 1)})})
        # the hub page (static/hub, Preact like the editor); /snap opens its focus view
        if path in ("/", "/index.html", "/snap"):
            return self._app_static("hub", "index.html")
        if path in ("/phone", "/phone/tripod"):
            return self._send(200, h.phones.page.html(), STATIC_TYPES[".html"])
        name = path.lstrip("/")
        if "/" in name or name.startswith("."):
            return self._send(404, {"error": "not found"})
        p = os.path.join(h.cfg["static_dir"], name)
        ext = os.path.splitext(name)[1]
        if ext in STATIC_TYPES and os.path.isfile(p):
            with open(p, "rb") as f:
                return self._send(200, f.read(), STATIC_TYPES[ext])
        self._send(404, {"error": "not found"})

    # Folders under static/ served as apps at /<name>/: their pages, modules, styles and fonts.
    STATIC_APPS = ("hub", "editor", "show", "shared")

    def _app_static(self, app, relative=None):
        """A file of an app folder (static/<app>/<path>), nothing outside it."""
        if relative is None:
            relative = self.path.split("?")[0][len("/" + app):].lstrip("/") or "index.html"
        root = os.path.realpath(os.path.join(self.hub.cfg["static_dir"], app))
        path = os.path.realpath(os.path.join(root, relative))
        content_type = STATIC_TYPES.get(os.path.splitext(path)[1])
        if not path.startswith(root + os.sep) or not content_type or not os.path.isfile(path):
            return self._send(404, {"error": "not found"})
        with open(path, "rb") as f:
            return self._send(200, f.read(), content_type)

    def do_PUT(self):
        """Take in an edit, or a piece of an audio upload."""
        m = self.P_EDITOR.match(self.path)
        if m:
            try:
                edit = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                return self._send(200, self.hub.checkpoints.save_edit(
                    m.group(1), m.group(2), edit.get("song_version"), edit))
            except ValueError as e:
                return self._send(400, {"error": str(e)})
        m = self.P_AUDIO_PIECE.match(self.path)
        if m:
            take, song, v, off = m.groups()
            try:
                n = int(self.headers.get("Content-Length") or 0)
                read = self.hub.traffic.counting(("audio", self.client_address[0]), self.rfile.read)
                return self._send(200, self.hub.audio.put(take, song, int(v), int(off), read, n))
            except audio.Busy as e:
                self.close_connection = True        # the body wasn't read
                return self._send(409, {"error": str(e), "busy": True})
            except ValueError as e:
                self.close_connection = True
                return self._send(400, {"error": str(e)})
            except OSError as e:
                return self._send(507, {"error": "hub storage: %s" % e})
        m = self.P_CHUNK.match(self.path)
        if not m:
            return self._send(404, {"error": "not found"})
        take, part, seq, ext = m.groups()
        try:
            n = int(self.headers.get("Content-Length") or 0)
            read = self.hub.traffic.counting(phones.device_of(part), self.rfile.read)
            return self._send(200, self.hub.phones.put_chunk(take, part, int(seq), ext, read, n))
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except OSError as e:
            return self._send(507, {"error": "hub storage: %s" % e})

    def do_POST(self):
        """Take in what phones send, and do what the pages' buttons ask for."""
        h = self.hub
        try:
            m = self.P_PHONE_SNAP_PUT.match(self.path)
            if m:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 4 << 20:
                    raise ValueError("picture too large")
                return self._send(200, h.phones.put_snap(m.group(1), self.rfile.read(n)))
            m = self.P_PHONE_LIVE.match(self.path) or self.P_WATCH.match(self.path)
            if m:                                  # a WebRTC offer, from a phone or a screen; the answer connects it
                n = int(self.headers.get("Content-Length") or 0)
                if n > 256 << 10:
                    raise ValueError("offer too large")
                try:
                    offer = self.rfile.read(n)
                    answer = (h.watch_live(m.group(1), offer) if m.re is self.P_WATCH
                              else h.relay.publish(m.group(1), offer))
                except relay.LiveError as error:
                    return self._send(502, {"error": str(error)})
                return self._send(200, answer, "application/sdp")
            b = self._body()
            if self.path.startswith("/api/ai-cut/"):
                return self._ai_cut("POST", b)
            if self.path == "/api/phone/poll":
                return self._send(200, h.phone_poll(b, self.client_address[0]))
            if self.path == "/api/phone/bye":      # sendBeacon from a page going away
                return self._send(200, h.phones.bye(b))
            m = self.P_FINISH.match(self.path)
            if m:
                return self._send(200, h.phones.finish(m.group(1), m.group(2), b))
            m = self.P_LOG.match(self.path)
            if m:
                h.phones.log(m.group(1), b)
                return self._send(200, {"ok": True})
            if self.path == "/api/snap/phones":
                h.phones.want_snaps()
                return self._send(200, {"ok": True})
            m = self.P_CAM_SETTINGS.match(self.path)
            if m:
                return self._send(200, h.set_camera_settings(m.group(1), b))
            if self.path == "/api/show":
                return self._send(200, h.show.change(b))
            if self.path == "/api/playlist":       # the edits for the screens (playlist.py)
                return self._send(200, h.playlist.change(b))
            if self.path == "/api/show/screen":    # what a screen gets and shows (traffic.py)
                return self._send(200, h.traffic.report(b, self.client_address[0]) or {})
            if self.path == "/api/picture":        # {"gain", "awb_gains"}: the same for every Pi
                return self._send(200, h.set_picture(b))
            m = self.P_PHONE_DO.match(self.path)
            if m:                                  # from the hub page: flash its screen, or reload its page
                return self._send(200, getattr(h.phones, m.group(2))(m.group(1)))
            m = self.P_AUDIO_SONGS.match(self.path)
            if m:
                return self._send(200, h.audio.new_song(m.group(1), b.get("name")))
            m = self.P_AUDIO_VERSIONS.match(self.path)
            if m:
                return self._send(200, h.audio.new_version(m.group(1), m.group(2), b.get("filename"), b.get("bytes")))
            m = self.P_AUDIO_FINISH.match(self.path)
            if m:
                was_there = h.audio.version_info(m.group(1), m.group(2), int(m.group(3))).get("complete")
                v = h.audio.finish(m.group(1), m.group(2), int(m.group(3)))
                if v.get("complete"):
                    if not was_there:              # it's the edit's audio from now on
                        h.checkpoints.new_audio(m.group(1), m.group(2), int(m.group(3)))
                    h.request_sync(m.group(1), m.group(2), int(m.group(3)))    # automatic sync
                return self._send(200, v)
            m = self.P_LATEST_AUDIO.match(self.path)
            if m:
                return self._send(200, {"kept": h.checkpoints.use_latest_audio(*m.groups())})
            m = self.P_CHECKPOINTS.match(self.path)
            if m:                                  # {"name", "kind"}: keep the edit as it is now
                kind = b.get("kind") if b.get("kind") in checkpoints.FROM_THE_PAGE else "manual"
                make = h.checkpoints.make if kind == "manual" else h.checkpoints.keep_current
                more = {"name": b.get("name")} if kind == "manual" else {}
                return self._send(200, {"checkpoint": make(*m.groups(), kind=kind, **more)})
            m = self.P_CHECKPOINT.match(self.path)
            if m:                                  # {"name"}: "" shows its time again
                return self._send(200, {"checkpoint": h.checkpoints.rename(*m.groups(), b.get("name"))})
            m = self.P_CHECKPOINT_RESTORE.match(self.path)
            if m:
                return self._send(200, h.checkpoints.restore(*m.groups()))
            m = self.P_EDITOR_RENDER.match(self.path)
            if m:                                  # "Make video" / "Make story" in the editor
                # {"youtube_channel": id or null}; an older page's {"youtube": true}: the default channel
                channel = b.get("youtube_channel") if "youtube_channel" in b else (
                    h.cfg["youtube_default_channel"] if b.get("youtube") is True else None)
                return self._send(200, h.request_edit_render(m.group(1), m.group(2),
                                                             youtube_channel=channel,
                                                             kind="story" if b.get("kind") == "story" else "edit"))
            if self.path == "/api/sync":           # {"take", "song", "version"}: sync again
                return self._send(200, h.request_sync(b.get("take"), b.get("song"), int(b.get("version") or 0)))
            m = self.P_AUDIO_NAME.match(self.path)
            if m:                                  # {"name"}: the song's name, on every page and in new videos
                return self._send(200, h.audio.rename_song(m.group(1), m.group(2), b.get("name")))
            m = self.P_VIDEO_NAME.match(self.path)
            if m:                                  # {"key", "name"}: a video's own name; "" goes back to its time
                return self._send(200, h.audio.name_video(*m.groups(), b.get("key"), b.get("name")))
            m = self.P_AUDIO_DELETE.match(self.path)
            if m:
                return self._send(200, h.request_delete_song(m.group(1), m.group(2)))
            m = self.P_AUDIO_CHOOSE.match(self.path)
            if m:
                v = b.get("version")
                return self._send(200, h.audio.choose(m.group(1), m.group(2), int(v) if v is not None else None))
            m = self.P_TAKE_DELETE.match(self.path)
            if m:                                  # the archive's "delete take"
                return self._send(200, h.request_delete_take(m.group(1)))
            # {"id", "tags": {"shows", "shot", "note"}}: the camera's current role
            if self.path == "/api/camera-tags":
                return self._send(200, h.tags.set_camera(b.get("id"), b.get("tags")))
            if self.path == "/api/camera-tags/instrument":   # {"name"}: a new instrument to pick from
                return self._send(200, h.tags.add_instrument(b.get("name")))
            if self.path == "/api/camera-tags/take":   # {"take", "id", "tags"}: one take's (the editor)
                return self._send(200, h.tags.set_for_take(b.get("take"), b.get("id"), b.get("tags")))
            if self.path == "/api/names":          # {"kind": "cameras" | "takes", "id", "name"}
                return self._send(200, h.names.set(b.get("kind"), b.get("id"), b.get("name")))
            if self.path == "/api/rec":
                return self._send(200, h.rec(b.get("nodes")))
            if self.path == "/api/stop":
                return self._send(200, h.stop_everything())
            if self.path == "/api/live":
                return self._send(200, h.live(bool(b.get("on")), b.get("nodes")))
            if self.path == "/api/live/record-too":    # {"on": true}: LIVE is also a take
                return self._send(200, h.record_too.set(b.get("on") is True))
            if self.path == "/api/ingest/start":
                return self._send(200, h.ingest_command("start"))
            if self.path == "/api/drive/eject":
                h.playback.stop()                  # it reads the drive
                return self._send(200, h.ingest_command("eject"))
            if self.path == "/api/lamp/preview":       # {"look": "recording", "seconds": 5}
                return self._send(200, h.lamp.preview(b.get("look"), b.get("seconds", 5)))
        except Refused as e:
            return self._send(409, {"error": str(e), "reasons": e.reasons})
        except NodeError as e:
            return self._send(502, {"error": str(e)})
        except (ValueError, json.JSONDecodeError) as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            return self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})
        self._send(404, {"error": "not found"})


def _ai_cut_route(handler, method, body):
    """The AI cut's routes (ai_cut.py): (status, document[, content type, headers]).

    For looking into it by hand (user, 2026-11-28): a run as a JSON file (?download=1), and the
    bounce exactly as sent to Gemini (a song's now, or a run's).
    """
    ai = handler.hub.ai_cut
    path = handler.path.split("?")[0]
    if path == "/api/ai-cut/settings":
        return 200, (ai.settings_page() if method == "GET" else ai.save_settings(body))
    if path == "/api/ai-cut/models" and method == "GET":
        return 200, {"models": ai.models()}
    m = handler.P_AI_SONG.match(path)
    if m:
        take, song, action = m.groups()
        if action == "preview" and method == "GET":
            return 200, ai.preview(take, song)
        if action == "run" and method == "POST":
            return 200, ai.start(take, song, listen_again=bool((body or {}).get("listen_again")),
                                 extra=(body or {}).get("extra"))
        if action == "audio" and method == "GET":
            return _attachment(ai.audio_for(take, song), "%s-%s-for-gemini.mp3" % (take, song))
    m = handler.P_AI_RUNS.match(path)
    if m and method == "GET":
        if m.group(4):
            return _attachment(ai.run_audio(m.group(1), m.group(2), m.group(3)),
                               "%s-%s-run-%s.mp3" % (m.group(1), m.group(2), m.group(3)))
        if m.group(3):
            run = ai.run_document(m.group(1), m.group(2), m.group(3))
            if "download=1" in handler.path:
                name = "%s-%s-run-%s.json" % (m.group(1), m.group(2), m.group(3))
                return 200, json.dumps(run, indent=1).encode(), "application/json", {
                    "Content-Disposition": 'attachment; filename="%s"' % name}
            return 200, run
        return 200, {"runs": ai.runs(m.group(1), m.group(2))}
    return 404, {"error": "not found"}


def _attachment(path, name):
    with open(path, "rb") as f:
        return 200, f.read(), "audio/mpeg", {"Content-Disposition": 'attachment; filename="%s"' % name}


class DualStackServer(ThreadingHTTPServer):
    """Listens on IPv6 and IPv4 at once.

    mDNS advertises the hub's IPv6 link-local address too, and some clients
    (Android Chrome) use it without falling back to IPv4.
    """

    address_family = socket.AF_INET6
    request_queue_size = 64  # default 5 overflows when a phone opens many sockets
    daemon_threads = True

    def server_bind(self):
        """Listen on IPv4 as well as IPv6."""
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def make_server(bind, port):
    """The HTTP server: IPv4 and IPv6 when bind is every address, else that address alone."""
    if bind in ("", "::"):
        return DualStackServer(("::", port), Handler)
    srv = ThreadingHTTPServer((bind, port), Handler)
    srv.daemon_threads = True
    return srv


def main():
    """Run the hub: its background threads, then the HTTP server."""
    cfg = load_config(os.environ.get("HUBD_CONFIG", "/etc/hubd/config.json"))
    hub = Hub(cfg)
    Handler.hub = hub
    stop = threading.Event()
    threading.Thread(target=hub.poll_forever, args=(stop,), daemon=True).start()
    threading.Thread(target=hub.lamp.run, args=(stop,), daemon=True).start()
    threading.Thread(target=hub.show.run, args=(stop, log), daemon=True).start()
    threading.Thread(target=hub.playlist.run, args=(stop,), daemon=True).start()
    threading.Thread(target=hub.traffic.run, args=(stop, log), daemon=True).start()
    threading.Thread(target=hub.screens_wifi.run, args=(stop,), daemon=True).start()
    srv = make_server(cfg["bind"], cfg["port"])

    def shutdown(*_):
        stop.set()
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    sys.stderr.write("hubd %s on :%d, nodes %s\n" % (VERSION, cfg["port"], ", ".join(cfg["nodes"])))
    srv.serve_forever()


if __name__ == "__main__":
    main()
