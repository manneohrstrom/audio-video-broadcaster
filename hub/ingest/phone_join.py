"""A phone's recording joined into the Pi camera layout: ingest's first step for a phone.

The phone page uploads ~2 s pieces while it records (H.264 Annex B plus each frame's
timestamps), to hubd's staging folder <phones_dir>/<take>/<part>/chunks/. When every piece is
there, hubd writes finish.json (what the phone sent at the end: clock samples, model, its
capture delay) and a staged manifest.json (complete, "joined": false). Nothing more happens
until ingest: its "pull" for a phone is join(), in place in the staging folder, then a hard
link into ingest's work folder, the way a Pi camera's pull is an rsync. (Until 2026-11-28 hubd
joined in the background at finish, so ingest could start before the joins were done and
leave the phones for its next run.)

join() writes video.h264 (the pieces in order), video.pts (each frame's time, ms from the
first) and the full manifest: the first frame's hub wall-clock time, which lines the phone up
with the Pis, and its gaps. Then it deletes the pieces. Standard library only.
"""
import json
import os
import shutil

NOMINAL_MS = 1000 / 30.0
DEFAULT_CAPTURE_DELAY_MS = 40.0


class JoinError(RuntimeError):
    """The pieces can't be joined; the text says why."""

    pass


def median(values):
    """The middle value (the upper one of two), or None without any."""
    s = sorted(values)
    return s[len(s) // 2] if s else None


def write_json(path, obj):
    """Write the file in one step, on the card before it replaces the old one."""
    with open(path + ".part", "w") as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".part", path)


def fit_clock(samples):
    """Map the page clock (performance.now(), ms) to hub wall clock (ns).

    samples: [{"perf_ms": ping midpoint, "hub_ns": hub time, "rtt_ms": round trip}].
    Uses the lowest-RTT half. Fits offset, and rate (drift) when the samples span
    more than a minute. Returns (fn, info).
    """
    good = sorted((s for s in samples or [] if s.get("rtt_ms") is not None and s.get("hub_ns")),
                  key=lambda s: s["rtt_ms"])
    if not good:
        raise JoinError("no clock samples")
    good = good[:max(1, (len(good) + 1) // 2)]
    xs = [float(s["perf_ms"]) for s in good]
    ref = int(good[0]["hub_ns"])             # work relative to one sample: hub ns don't fit a float exactly
    ys = [(int(s["hub_ns"]) - ref) / 1e6 - float(s["perf_ms"]) for s in good]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx > 60000 ** 2 else 0.0

    def fn(perf_ms):
        return ref + int(round((perf_ms + my + slope * (perf_ms - mx)) * 1e6))
    resid = [y - (my + slope * (x - mx)) for x, y in zip(xs, ys)]
    return fn, {"samples": len(samples), "used": n, "drift_ppm": round(slope * 1e6, 2),
                "best_rtt_ms": round(good[0]["rtt_ms"], 2), "max_rtt_used_ms": round(good[-1]["rtt_ms"], 2),
                "resid_ms_max": round(max(abs(r) for r in resid), 3)}


def find_gaps(pts_ms, nominal=NOMINAL_MS):
    """Same rule as camnode (and hubd's quick summary): a frame interval over 1.5 frames is a gap."""
    gaps = []
    for i in range(1, len(pts_ms)):
        d = pts_ms[i] - pts_ms[i - 1]
        if d > 1.5 * nominal:
            gaps.append({"after_frame": i - 1, "at_s": round(pts_ms[i - 1] / 1000, 3),
                         "gap_ms": round(d, 3), "missing": int(round(d / nominal)) - 1})
    return gaps


def is_joined(manifest):
    """A staged manifest still waiting for join().

    Older staging (hubd joined at finish) has no "joined" and is joined already.
    """
    return manifest.get("joined", True)


def join(d, progress=None):
    """Join d/chunks into d/video.h264, d/video.pts and the full d/manifest.json; returns the manifest.

    progress(fraction) is called as the video is copied. Safe to run again after being cut off: the
    pieces are deleted only once the manifest is written.
    """
    try:
        with open(os.path.join(d, "manifest.json")) as f:
            staged = json.load(f)
        if is_joined(staged):
            return staged
        with open(os.path.join(d, "finish.json")) as f:
            meta = json.load(f)
    except (OSError, ValueError) as e:
        raise JoinError("phone staging incomplete: %s" % e) from None
    cdir = os.path.join(d, "chunks")
    seqs = sorted(int(n[:-5]) for n in os.listdir(cdir) if n.endswith(".json")) if os.path.isdir(cdir) else []
    if len(seqs) != staged.get("chunks"):
        raise JoinError("%d of %s pieces on the hub" % (len(seqs), staged.get("chunks")))

    frames = []
    total = sum(os.path.getsize(os.path.join(cdir, "%06d.h264" % s)) for s in seqs) or 1
    copied = 0
    tmp = os.path.join(d, "video.h264.part")
    with open(tmp, "wb") as out:
        for s in seqs:
            with open(os.path.join(cdir, "%06d.json" % s)) as f:
                frames += json.load(f)["frames"]
            with open(os.path.join(cdir, "%06d.h264" % s), "rb") as f:
                shutil.copyfileobj(f, out, 1 << 20)
            copied += os.path.getsize(os.path.join(cdir, "%06d.h264" % s))
            if progress:
                progress(copied / total)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, os.path.join(d, "video.h264"))

    man = dict(staged, joined=True)
    if not frames:
        man.update(frames=0, first_frame_wallclock_ns=None, duration_s=0, gaps=[], dropped_frames=0)
        write_json(os.path.join(d, "manifest.json"), man)
        shutil.rmtree(cdir, ignore_errors=True)
        return man

    ts0 = frames[0]["ts_us"]
    pts = [(f["ts_us"] - ts0) / 1000.0 for f in frames]
    with open(os.path.join(d, "video.pts.part"), "w") as f:
        f.write("# timecode format v2\n")
        for t in pts:
            f.write("%.3f\n" % t)
    os.replace(os.path.join(d, "video.pts.part"), os.path.join(d, "video.pts"))

    # VideoFrame.timestamp is on the camera's own clock with a constant offset to
    # performance.now() (spike). Its earliest arrival is the capture time plus the
    # page's delivery delay; the fixed capture->page delay is corrected per model
    # (hubd stamps it in finish.json from its phone_capture_delay_ms table).
    lat = [f["arr_ms"] - f["ts_us"] / 1000.0 for f in frames if f.get("arr_ms") is not None]
    if not lat:
        raise JoinError("frames have no arrival times")
    clock_fn, clock_info = fit_clock(meta.get("clock"))
    delay = float(meta.get("capture_delay_ms", DEFAULT_CAPTURE_DELAY_MS))
    raw_ns = clock_fn(ts0 / 1000.0 + min(lat))
    gaps = find_gaps(pts)
    dur = pts[-1] / 1000.0
    man.update({
        "first_frame_wallclock_ns": raw_ns - int(delay * 1e6),
        "first_frame_wallclock_raw_ns": raw_ns,
        "capture_delay_ms": delay,
        "last_frame_wallclock_ns": raw_ns - int(delay * 1e6) + int(pts[-1] * 1e6),
        "delivery_delay_ms": {"median": round(median(lat) - min(lat), 2), "max": round(max(lat) - min(lat), 2)},
        "clock_fit": clock_info,
        "frames": len(frames),
        "duration_s": round(dur, 3),
        "fps_measured": round((len(pts) - 1) / dur, 4) if dur > 0 else None,
        "keyframes": sum(1 for f in frames if f.get("key")),
        "gaps": gaps,
        "dropped_frames": sum(g["missing"] for g in gaps),
        "pts_source": "webcodecs",
        "exit_code": 0,
        "files": {n: os.path.getsize(os.path.join(d, n)) for n in ("video.h264", "video.pts")},
    })
    write_json(os.path.join(d, "manifest.json"), man)
    shutil.rmtree(cdir, ignore_errors=True)
    return man
