"""Phone cameras for hubd (docs/design.md, "Phones as cameras").

Standard library only.

A phone is a browser page (/phone) that polls the hub about once a second with its
status and gets back what it should be doing. Phones are driven by reconciling
state on every poll, never by REC/STOP waiting on them:

- rig starting or recording take X, phone ready  -> "rec X"
- phone recording anything else (rig idle, other take) -> "stop"
- LIVE on (hubd's "live" in the answer) -> it streams (relay.py), whatever else it
  does; "rec" with "live" still on: it records beside the stream (live_record.py), and a
  phone that had to give that up for the stream's sake ("gave_up") isn't asked again

So a phone that opens late, reloads, or loses Wi-Fi for a while catches up by
itself, and phones never block or slow REC/STOP.

Two pages, one phone: /phone (handheld, the full page) and /phone/tripod (a dark screen
for a phone left in a bracket, set up from the hub page: name, identify, reload). The page
decides the mode (user, 2026-11-28): it's kept as the phone's mount, which goes into its
take metadata (the smart cut's camera table says "handheld (it shakes)").

Picture (docs/colour.md, user 2026-11-28): every phone keeps its own automatic white
balance (the rig's look: the Pi cameras are set by eye to match it) and continuous
autofocus; a tripod phone locks its exposure for each take at the rig's shutter
(phone_shutter_us, the Pis' cam_shutter_us), a handheld one keeps automatic exposure. The
page does all of it; the hub only tells it the shutter.

Footage: the page uploads ~2 s chunks (H.264 Annex B + frame timestamps) while it
records, to <phones_dir>/<take>/<phone>/chunks/. At finish the hub only checks that every
piece is there and writes finish.json and a staged manifest.json (complete, "joined":
false, frames and length from the pieces' frame lists). Joining the pieces into the Pi
camera layout, with the phone's timing, is ingest's first step for a phone
(hub/ingest/phone_join.py; user, 2026-11-28), as pulling is for a Pi.
"""
import hashlib
import json
import os
import re
import threading
import time

# A phone is known by a device id it makes once and keeps in the browser ("phone-k7q2"),
# like a Pi camera by its hostname (user, 2026-11-21): files are phone-k7q2.mov, and the
# name people see is given on the hub page (names.py); until then it's the id. A rejoin
# mid-take records a new part: phone-k7q2-part2, -part3 …
DEVICE = re.compile(r"^phone-[a-z0-9]{4,8}$")
PART = re.compile(r"^(?!cam\d+$)[a-z0-9](?:[a-z0-9-]{0,22}[a-z0-9])?(-part\d{1,2})?$")
MODES = ("handheld", "tripod")
IDENTIFY_S = 6.0               # "identify" on the hub page flashes the phone's screen this long
TAKE = re.compile(r"^\d{8}-\d{6}$")
PAGE = re.compile(r"^[A-Za-z0-9]{8,40}$")
NOMINAL_MS = 1000 / 30.0
MAX_CHUNK = 64 << 20           # ~2 s at 16 Mbps is ~4 MB; anything this big is a mistake
BYTES_PER_HOUR = 7.2e9         # 16 Mbps cap
UPDATE_RETRY_S = 300.0         # an older tripod page that stays old after a refresh: try again after this
SNAP_WINDOW_S = 10.0           # a snapshot request stays open this long


class PhoneError(ValueError):
    """A phone's request that can't be done."""

    pass


def device_of(part):
    """The phone a recording folder belongs to: phone-k7q2 for "phone-k7q2-part2"."""
    return re.sub(r"-part\d+$", "", part)


def on_air(status):
    """The phone is streaming, recording at the same time or not."""
    return status.get("state") == "live" or status.get("on_air") is True


def find_gaps(pts_ms, nominal=NOMINAL_MS):
    """Same rule as camnode and ingest's phone_join: a frame interval over 1.5 frames is a gap."""
    gaps = []
    for i in range(1, len(pts_ms)):
        d = pts_ms[i] - pts_ms[i - 1]
        if d > 1.5 * nominal:
            gaps.append({"after_frame": i - 1, "at_s": round(pts_ms[i - 1] / 1000, 3),
                         "gap_ms": round(d, 3), "missing": int(round(d / nominal)) - 1})
    return gaps


def write_json(path, obj):
    """Write the file in one step, on the card before it replaces the old one."""
    with open(path + ".part", "w") as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".part", path)


def capture_delay_ms(table, model):
    """The phone's fixed capture->page delay (spike: ~40 ms on a Pixel 3)."""
    if model and model in table:
        return float(table[model])
    return float(table.get("default", 0))


def lost_chunks(meta):
    """The chunk numbers the phone says are gone for good.

    The chunk numbers the phone says are gone for good: it couldn't read them back from its own
    storage, or never saved them there (2026-12-07: Chrome's blob storage ran out and the rest of
    the take was stuck). The take finishes without them; the hole is a gap in the frame times, so
    ingest treats it like dropped frames (a rough section).
    """
    lost = meta.get("lost")
    if not isinstance(lost, list):
        return []
    return sorted({s for s in lost if isinstance(s, int) and not isinstance(s, bool) and s >= 0})


def missing_chunks(d, meta):
    """(chunk numbers on the hub, chunk numbers still missing) for a phone's part folder.

    Pieces the phone has given up on (lost_chunks) aren't missing.
    """
    cdir = os.path.join(d, "chunks")
    seqs = sorted(int(f[:-5]) for f in os.listdir(cdir) if f.endswith(".json")) if os.path.isdir(cdir) else []
    last = meta.get("chunks")
    want = range(last) if isinstance(last, int) and last >= 0 else range(seqs[-1] + 1 if seqs else 0)
    skip = set(seqs) | set(lost_chunks(meta))
    return seqs, [s for s in want if s not in skip]


def staged_bytes(d):
    """How much video of a phone's recording is on the hub: its pieces, or the joined file."""
    total = 0
    for folder in (d, os.path.join(d, "chunks")):
        try:
            with os.scandir(folder) as files:
                total += sum(f.stat().st_size for f in files if f.name.endswith(".h264"))
        except OSError:
            pass
    return total


def quick_summary(d, seqs):
    """What the phone shows when the hub has every piece: frames, length, dropped.

    Read from the chunks' small frame lists without joining the video: ingest joins it.
    """
    frames = []
    for s in seqs:
        with open(os.path.join(d, "chunks", "%06d.json" % s)) as f:
            frames += json.load(f)["frames"]
    if not frames:
        return {"frames": 0, "duration_s": 0, "dropped_frames": 0}
    ts0 = frames[0]["ts_us"]
    pts = [(f["ts_us"] - ts0) / 1000.0 for f in frames]
    return {"frames": len(frames), "duration_s": round(pts[-1] / 1000.0, 3),
            "dropped_frames": sum(g["missing"] for g in find_gaps(pts))}


def stage(d, meta):
    """Write the manifest.json that hands a phone's recording to hub-ingest.

    The staged manifest.json for a phone's part folder d, from what the phone sent at the end (meta,
    also kept as finish.json). complete: every piece is on the hub; then frames, length and dropped
    frames come from the pieces' frame lists, and ingest joins it ("joined": false). Otherwise the
    pieces are kept so the phone can send the rest and finish again.
    """
    seqs, missing = missing_chunks(d, meta)
    man = {"schema": 1, "camera": meta.get("phone"), "label": meta.get("label"), "take_id": meta.get("take_id"),
           "source": "phone",
           "phone_model": (meta.get("info") or {}).get("model"), "complete": not missing, "joined": False,
           "chunks": len(seqs), "missing_chunks": missing, "bytes": staged_bytes(d), "phone_bytes": meta.get("bytes"),
           "lost_chunks": [s for s in lost_chunks(meta) if s not in set(seqs)],
           "mount": meta.get("mount"),     # tripod | handheld: the page the phone was on
           "capture_delay_ms": meta.get("capture_delay_ms"),
           "settings": meta.get("settings"), "encoder": meta.get("encoder"), "phone": meta.get("info"),
           "page_stats": meta.get("stats"), "finished_at": time.time()}
    if missing:
        man.update(frames=None, first_frame_wallclock_ns=None, gaps=[], dropped_frames=None)
    else:
        man.update(quick_summary(d, seqs))
    write_json(os.path.join(d, "manifest.json"), man)
    return man


class PhonePage:
    """The phone page as the hub sends it now, and its code: a short fingerprint of its files.

    A page stays open on a phone for days. Each one reports the code it was sent with, so the hub
    can tell which phones still run an older page. The file can change without a restart of hubd.
    """

    MARK = b"__PAGE_CODE__"

    def __init__(self, path, *scripts):
        self.path = path
        self.files = (path,) + scripts
        self.known = None       # (time and size of each file, the code)

    def code(self):
        """Of the page as it is now, or None if it can't be read."""
        try:
            stamp = [(s.st_mtime_ns, s.st_size) for s in map(os.stat, self.files)]
            if not self.known or self.known[0] != stamp:
                found = hashlib.sha256()
                for path in self.files:
                    with open(path, "rb") as f:
                        found.update(f.read())
                self.known = (stamp, found.hexdigest()[:10])
            return self.known[1]
        except OSError:
            return None

    def html(self):
        """The page, with its code written in."""
        with open(self.path, "rb") as f:
            page = f.read()
        return page.replace(self.MARK, (self.code() or "").encode(), 1)


class Phones:
    """The phones that are cameras: who is there, what they recorded, and their uploads."""

    def __init__(self, cfg, clock=time.time):
        self.dir = cfg.get("phones_dir") or os.path.join(cfg["state_dir"], "phones")
        self.seen_s = cfg.get("phone_seen_s", 6.0)
        self.delay = cfg.get("phone_capture_delay_ms", {"default": 40})
        self.min_hours = cfg["checks"]["min_free_hours"]
        self.clock = clock
        self.lock = threading.Lock()
        self.phones = {}        # device id -> {"page", "seen", "status", "cmd", "mode"}
        self.cmd_id = 0
        self.recorded = {}      # take_id -> set of phone names sent "rec"
        self.uploaded = {}      # take_id -> video bytes received (record-time estimate)
        self.snaps = {}         # name -> (jpeg, time): latest still for the snapshot page
        self.snap_wanted = 0.0  # phones send a still on their next poll until then
        self.given_name = lambda name: None  # set by hubd: the name given on the hub page
        self.mounts_path = os.path.join(self.dir, "mounts.json")
        try:
            with open(self.mounts_path) as f:
                self.mounts = json.load(f)  # name -> "tripod" | "handheld": the page it was last on
        except (OSError, ValueError):
            self.mounts = {}
        self.page = PhonePage(*(os.path.join(cfg.get("static_dir") or "", name) for name in ("phone.html", "phone-sent.js")))
        self.updated = {}      # (phone, the page's code) -> when its older page was told to refresh by itself
        self.identify_until = {}    # device id -> time: flash its screen until then
        os.makedirs(self.dir, exist_ok=True)

    # -- registry
    def _online(self, p, now):
        return now - p["seen"] < self.seen_s

    def poll(self, body, rig):
        """One poll from a phone page.

        rig: {"state", "take_id"} from the hub. Returns {"cmd": {...} or None, "rig": rig, "hub_ns":
        now}.
        """
        name, page = body.get("device") or "", body.get("page", "")
        if not DEVICE.match(name):
            raise PhoneError("bad device id: reload the phone page")
        if not PAGE.match(page):
            raise PhoneError("bad page id")
        mode = body.get("mode") if body.get("mode") in MODES else "handheld"
        now = self.clock()
        with self.lock:
            p = self.phones.get(name)
            if p and p["page"] != page and self._online(p, now) and not p.get("released"):
                raise PhoneError("this phone's page is already open in another tab: close one")
            if not p or p["page"] != page:
                p = self.phones[name] = {"page": page, "cmd": None}
                if self.mounts.get(name) != mode:          # the page decides: /phone/tripod or /phone
                    self.mounts[name] = mode
                    write_json(self.mounts_path, self.mounts)
            p["seen"], p["status"], p["mode"] = now, body, mode
            if p["cmd"] and body.get("done_cmd") == p["cmd"]["id"]:
                p["cmd"] = None
            want = self._wanted(name, body, rig)
            if want and (not p["cmd"] or (p["cmd"]["action"], p["cmd"]["take_id"]) != want):
                self.cmd_id += 1
                p["cmd"] = {"id": self.cmd_id, "action": want[0], "take_id": want[1]}
                if want[0] == "rec":
                    p["cmd"]["part"] = self._new_part(want[1], name)
                    self.recorded.setdefault(want[1], set()).add(name)
            elif not want and p["cmd"] and p["cmd"]["action"] == "rec" and body.get("state") != "ready":
                p["cmd"] = None     # stale: the phone can't act on it any more
            want_snap = (now < self.snap_wanted and rig.get("state") == "idle"
                         and self.snaps.get(name, (None, 0))[1] < self.snap_wanted - SNAP_WINDOW_S)
            reload = bool(p.pop("reload", False)) or self._update_due(name, mode, body, rig, now)
            if reload:
                p["released"] = True        # its next page may take over at once
            return {"id": name, "cmd": p["cmd"], "rig": rig, "hub_ns": time.time_ns(), "snap": want_snap,
                    "identify": now < self.identify_until.get(name, 0), "reload": reload}

    def _update_due(self, name, mode, status, rig, now):
        """Whether to refresh a phone's page by itself, because it's an older version.

        Only a tripod page (it starts its camera again by itself) that has nothing to do, on a rig that
        has nothing to do. Not over and over, should the phone keep getting the older page.
        """
        code = self.page.code()
        if (mode != "tripod" or not code or status.get("code") == code or rig.get("state") != "idle" or rig.get("live")
                or status.get("state") != "ready" or on_air(status) or status.get("queue") or status.get("sending")
                or now - self.updated.get((name, code), -UPDATE_RETRY_S) < UPDATE_RETRY_S):
            return False
        self.updated[(name, code)] = now
        return True

    @staticmethod
    def me(name):
        """For a page that hasn't started its camera (hubd adds the name given on the hub page)."""
        if not DEVICE.match(name or ""):
            raise PhoneError("bad device id")
        return {"id": name}

    def bye(self, body):
        """The page is going away (reload, closed): its next page may take over at once."""
        name, page = body.get("device") or "", body.get("page", "")
        with self.lock:
            p = self.phones.get(name)
            if p and p["page"] == page:
                p["released"] = True
        return {"ok": True}

    def identify(self, name):
        """Flash the phone's screen with its name for a few seconds (which one is it?)."""
        with self.lock:
            if name not in self.phones:
                raise PhoneError("no such phone")
            self.identify_until[name] = self.clock() + IDENTIFY_S
        return {"ok": True, "seconds": IDENTIFY_S}

    def reload(self, name):
        """Reload the phone's page on its next poll.

        Only while it's ready with nothing to upload, so a take is never cut short. The tripod page
        starts its camera by itself.
        """
        now = self.clock()
        with self.lock:
            p = self.phones.get(name)
            if not p or not self._online(p, now):
                raise PhoneError("that phone isn't connected")
            st = p["status"] or {}
            if st.get("state") not in ("ready", "off") or st.get("queue"):
                raise PhoneError("not now: the phone is %s"
                                 % (st.get("state") if st.get("state") not in ("ready", "off") else "still uploading"))
            p["reload"] = True
        return {"ok": True}

    def names(self):
        """Phones seen in the last two minutes (the hub page lists them)."""
        now = self.clock()
        with self.lock:
            return sorted(n for n, p in self.phones.items() if now - p["seen"] < 120)

    # -- snapshot page
    def want_snaps(self):
        """Ask every phone for a fresh still on its next poll (for SNAP_WINDOW_S)."""
        with self.lock:
            self.snap_wanted = self.clock() + SNAP_WINDOW_S

    def put_snap(self, name, jpeg):
        """Keep the still a phone sent for the cameras view."""
        if not PART.match(name or "") or not jpeg.startswith(b"\xff\xd8"):
            raise PhoneError("bad phone or not a JPEG")
        with self.lock:
            self.snaps[name] = (jpeg, self.clock())
        return {"ok": True}

    def get_snap(self, name):
        """The phone's latest still and when it came, or None."""
        with self.lock:
            return self.snaps.get(name)

    def _new_part(self, take_id, name):
        """A folder for a new recording of this phone in this take.

        phone1, then phone1-2, phone1-3 … if it rejoins (page reload, Wi-Fi drop) mid-take. Counted
        from disk so a hubd restart can't reuse a folder.
        """
        td = os.path.join(self.dir, take_id)
        os.makedirs(td, exist_ok=True)
        n = sum(1 for d in os.listdir(td) if d == name or re.match(re.escape(name) + r"-part\d+$", d))
        part = name if n == 0 else "%s-part%d" % (name, n + 1)
        os.makedirs(os.path.join(td, part))
        return part

    @staticmethod
    def _wanted(name, st, rig):
        """(action, take_id) the phone should be told, or None if it's where it should be."""
        rig_take = rig.get("take_id") if rig.get("state") in ("starting", "recording") else None
        mine = st.get("take") if st.get("state") == "recording" else None
        if rig_take and st.get("state") in ("ready", "live") and st.get("gave_up") != rig_take:
            return ("rec", rig_take)
        if mine and mine != rig_take:
            return ("stop", mine)
        return None

    def ready(self):
        """Phones that are online and would record on the next REC."""
        now = self.clock()
        with self.lock:
            return sorted(n for n, p in self.phones.items()
                          if self._online(p, now) and (p["status"] or {}).get("state") in ("ready", "live"))

    def recording(self, take_id):
        """Phones that are online and recording this take now."""
        now = self.clock()
        with self.lock:
            return sorted(n for n, p in self.phones.items() if self._online(p, now)
                          and (p["status"] or {}).get("state") == "recording" and p["status"].get("take") == take_id)

    def phones_in(self, take_id):
        """The phones that recorded in this take."""
        with self.lock:
            return sorted(self.recorded.get(take_id, ()))

    def snapshot(self, free_gb):
        """Every phone seen in the last two minutes, for the hub page."""
        now, code = self.clock(), self.page.code()
        with self.lock:
            live = {n: p for n, p in self.phones.items() if now - p["seen"] < 120}
            n_on = sum(1 for p in live.values() if self._online(p, now)) or 1
            out = {}
            for n, p in sorted(live.items()):
                online = self._online(p, now)
                st = p["status"] or {}
                old = bool(online and code and st.get("code") != code)
                out[n] = {"label": n, "mode": p.get("mode"),
                          "online": online, "age_s": round(now - p["seen"], 1), "status": st,
                          "mount": self.mounts.get(n, "tripod"), "old_page": old,
                          "problems": self.problems(n, st, free_gb, n_on, old) if online else []}
            return out

    def problems(self, name, st, free_gb, n_phones, old_page=False):
        """Warnings only: a phone never blocks REC."""
        p = []
        name = self.given_name(name) or name
        if old_page:
            p.append("%s runs an older version of its page: reload it" % name)
        if st.get("state") not in ("ready", "recording", "live"):
            p.append("%s camera not started" % name)
        if st.get("charging") is False:
            p.append("%s not charging (battery %s%%)" % (name, st.get("battery")))
        if st.get("visible") not in (None, "visible"):
            p.append("%s page is not in front: it may stop recording" % name)
        if st.get("storage_kept") is False:
            p.append("%s: Chrome may clear recordings kept on it (free up space on the phone)" % name)
        rtt = st.get("rtt_ms")
        if rtt is not None and rtt > 60:
            p.append("%s Wi-Fi slow (clock round trip %d ms)" % (name, rtt))
        if st.get("err"):
            p.append("%s: %s" % (name, st["err"]))
        if free_gb is not None:
            hours = free_gb * 1e9 / (n_phones * BYTES_PER_HOUR)
            if hours < self.min_hours:
                p.append("hub has room for %.1f h of %d phone%s" % (hours, n_phones, "s" if n_phones > 1 else ""))
        sf = st.get("storage_free_gb")
        if sf is not None and sf * 1e9 / BYTES_PER_HOUR < self.min_hours:
            p.append("%s phone storage low (%.1f GB)" % (name, sf))
        return p

    # -- storage
    def take_dir(self, take_id, phone):
        """The folder for a phone's part of a take; refuses bad ids."""
        if not TAKE.match(take_id or "") or not PART.match(phone or ""):
            raise PhoneError("bad take or phone name")
        return os.path.join(self.dir, take_id, phone)

    def put_chunk(self, take_id, phone, seq, ext, read, length):
        """Store one chunk file. read(n) reads the request body. Idempotent."""
        if ext not in ("h264", "json") or not 0 <= seq < 1_000_000:
            raise PhoneError("bad chunk")
        if length > MAX_CHUNK:
            raise PhoneError("chunk too large")
        d = self.take_dir(take_id, phone)
        if (self.manifest(take_id, phone) or {}).get("complete"):
            return {"ok": True, "already_complete": True}
        cdir = os.path.join(d, "chunks")
        os.makedirs(cdir, exist_ok=True)
        p = os.path.join(cdir, "%06d.%s" % (seq, ext))
        left, buf = length, []
        with open(p + ".part", "wb") as f:
            while left > 0:
                b = read(min(1 << 20, left))
                if not b:
                    raise PhoneError("short upload")
                f.write(b)
                if ext == "json":
                    buf.append(b)
                left -= len(b)
        if ext == "json":
            try:
                json.loads(b"".join(buf))
            except ValueError:
                os.remove(p + ".part")
                raise PhoneError("chunk metadata is not JSON") from None
        os.replace(p + ".part", p)      # the page sends .json after .h264: it marks the chunk complete
        if ext == "h264":
            with self.lock:
                self.uploaded[take_id] = self.uploaded.get(take_id, 0) + length
        return {"ok": True, "bytes": length}

    def have(self, take_id, phone):
        """Which chunks have arrived, and whether the recording is complete."""
        d = self.take_dir(take_id, phone)
        cdir = os.path.join(d, "chunks")
        man = self.manifest(take_id, phone)
        have = sorted(int(f[:-5]) for f in os.listdir(cdir) if f.endswith(".json")) if os.path.isdir(cdir) else []
        return {"have": have, "complete": bool(man and man.get("complete"))}

    def sending(self, take_id, part):
        """How far a recording still partly on the phone has come.

        How far a recording still partly on the phone has come: {"sent": percent, "stuck": the phone
        is gone, "held": it is on air and sends later, "lost": the phone looked, and doesn't have it
        any more, "hub_bytes": on the hub, "phone_bytes": still on the phone, None when it can't be told}.
        """
        man, here = self.manifest(take_id, part) or {}, len(self.have(take_id, part)["have"])
        chunks = (man.get("chunks") or 0) + len(man.get("missing_chunks") or [])   # there at the phone's STOP + not yet
        now = self.clock()
        with self.lock:
            p = self.phones.get(re.sub(r"-part\d{1,2}$", "", part))
            online = bool(p) and self._online(p, now)
            st = (p["status"] or {}) if online else {}
            held = on_air(st)
            lost = (st.get("state") == "ready" and st.get("leftovers_checked") is True
                    and not st.get("sending") and not held)
        on_hub, recorded = staged_bytes(self.take_dir(take_id, part)), man.get("phone_bytes")
        if not isinstance(recorded, (int, float)):      # an older page didn't say: the pieces are much alike
            recorded = on_hub * chunks / here if here and chunks else None
        return {"sent": min(99, 100 * here // chunks) if chunks else 0, "stuck": not online, "held": held, "lost": lost,
                "hub_bytes": on_hub, "phone_bytes": None if recorded is None else max(0, int(recorded) - on_hub)}

    def finish(self, take_id, phone, meta):
        """phone is the part folder (phone1, phone1-2 …).

        The answer is the staged manifest: complete at once when every piece is on the hub (user,
        2026-11-21: the phone should say it's done as soon as it isn't needed); ingest joins the
        pieces later.
        """
        d = self.take_dir(take_id, phone)
        old = self.manifest(take_id, phone)
        if old and old.get("complete"):
            return old
        os.makedirs(d, exist_ok=True)
        device = re.sub(r"-part\d{1,2}$", "", phone)
        model = (meta.get("info") or {}).get("model")
        meta = dict(meta, phone=phone, take_id=take_id, mount=self.mounts.get(device, "tripod"),
                    capture_delay_ms=capture_delay_ms(self.delay, model))
        write_json(os.path.join(d, "finish.json"), meta)
        return stage(d, meta)

    def manifest(self, take_id, phone):
        """The staged manifest.json for a phone's part of a take, or None."""
        try:
            with open(os.path.join(self.take_dir(take_id, phone), "manifest.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def manifests(self, take_id):
        """{phone: manifest or None (still uploading)} for every phone with files in the take."""
        d = os.path.join(self.dir, take_id) if TAKE.match(take_id or "") else None
        if not d or not os.path.isdir(d):
            return {}
        return {n: self.manifest(take_id, n) for n in sorted(os.listdir(d)) if PART.match(n)}

    def log(self, phone, body):
        """Add what a phone reports to its log file."""
        if not PART.match(phone or ""):
            raise PhoneError("bad phone id")
        ldir = os.path.join(self.dir, "logs")
        os.makedirs(ldir, exist_ok=True)
        body = dict(body, hub_ns=time.time_ns())
        with open(os.path.join(ldir, phone + ".jsonl"), "a") as f:
            f.write(json.dumps(body)[:20000] + "\n")
