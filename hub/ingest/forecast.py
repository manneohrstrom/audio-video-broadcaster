"""When everything queued on the hub should be done if the rig is left alone.

The archive's "all done by" (user, 2026-12-08: one time at the top of the page, nothing more on
the cards).

Pure arithmetic on what hub-ingest knows; ingest.py gathers the inputs. Everything hub-ingest
does runs one thing at a time, in the order its tick takes them (syncs and beats, YouTube
videos, the takes' cameras, the other renders, then each take's thumbnails, preview copies and
movement readings), so its work adds up. hub-upload runs beside it: a video's upload starts
when its render is done and the uploads before it have gone, so the end is whichever of the
two finishes last.

Rates are seconds of work per second of video. The camera steps' rates are learned in
ingest.py; the cache rates are learned here from the items done (smoothed like the camera
steps'); render rates are the median of the renders done. Starting values measured on the rig
(2026-12-08): thumbnails ~0.07, preview copy ~0.28, movement ~0.03 (a 37 s take, 8 cameras);
edit renders 8.4 and 12 (two 11-minute YouTube videos), a story 11.4; uploads ~2.4 MB/s.
"""
import statistics

DEFAULT_CACHE_RATES = {"thumbnails": 0.07, "proxy": 0.28, "motion": 0.03}
DEFAULT_RENDER_RATES = {"edit": 10.0, "story": 11.0}
ITEM_OVERHEAD_S = 2.0          # starting ffmpeg, reading the file's start: per camera, per cache
SYNC_S = 15.0                  # a bounce's sync: 3-11 s on the rig
BEATS_S = 60.0                 # a bounce's beat analysis
UPLOAD_BYTES_PER_S = 2.4e6     # two uploads to YouTube on 2026-11-27 and 2026-12-07
VIDEO_BYTES_PER_S = 8e6        # a finished video's size per second until one has been made


def learn(rates, kind, seconds, video_s):
    """Update a cache rate from one item done in `seconds` on `video_s` of video."""
    if video_s < 20:                       # too short to tell: the overhead would dominate
        return
    k = max(0.0, seconds - ITEM_OVERHEAD_S) / video_s
    old = rates.get(kind, DEFAULT_CACHE_RATES[kind])
    rates[kind] = round(0.6 * old + 0.4 * k, 4)


def cache_seconds(rates, kind, video_s):
    """How long making one camera's thumbnails, preview copy or movement readings should take."""
    return rates.get(kind, DEFAULT_CACHE_RATES[kind]) * (video_s or 0) + ITEM_OVERHEAD_S


def render_rates(jobs):
    """Seconds of work per second of video for each kind of render, from the renders done."""
    seen = {}
    for job in jobs:
        if job.get("status") == "done" and job.get("render_s") and (job.get("length_s") or 0) > 0:
            seen.setdefault(job.get("kind"), []).append(job["render_s"] / job["length_s"])
    return {kind: statistics.median(seen[kind][-5:]) if kind in seen else rate
            for kind, rate in DEFAULT_RENDER_RATES.items()}


def video_bytes_per_s(videos):
    """A finished video's bytes per second of video, from the videos made (not the stories)."""
    seen = [v["bytes"] / v["length_s"] for v in videos
            if v.get("format") != "story" and v.get("bytes") and (v.get("length_s") or 0) > 0]
    return statistics.median(seen[-5:]) if seen else VIDEO_BYTES_PER_S


def seconds_left(wait_s=0.0, syncs=0, beats=0, takes=(), renders=(), caches_s=0.0, uploads_bytes=0.0,
                 upload_bytes_per_s=UPLOAD_BYTES_PER_S):
    """Seconds until everything is done.

    wait_s: before hub-ingest starts (its idle wait); syncs, beats: how many are queued.
    takes: [(take_id, seconds of camera work left)] in ingest's order.
    renders: [{"take", "seconds", "ready" (its take is on the drive), "youtube", "upload_bytes"}],
      in the queue's order; the running one with what's left of it.
    caches_s: the thumbnails, preview copies and movement readings still to make.
    uploads_bytes: what hub-upload still has to send of the videos already handed to it.
    """
    t = wait_s + syncs * SYNC_S + beats * BEATS_S
    uploads_at = []                        # (when a YouTube video's render is done, its bytes)
    for job in renders:                    # YouTube videos whose take is in go before ingest
        if job["youtube"] and job["ready"]:
            t += job["seconds"]
            uploads_at.append((t, job["upload_bytes"]))
    for take_id, seconds in takes:         # each take, then the YouTube videos it was holding up
        t += seconds
        for job in renders:
            if job["youtube"] and not job["ready"] and job["take"] == take_id:
                t += job["seconds"]
                uploads_at.append((t, job["upload_bytes"]))
    waiting_for = {take_id for take_id, _ in takes}
    for job in renders:                    # the rest: stories, videos for no channel
        if job["youtube"] and (job["ready"] or job["take"] in waiting_for):
            continue
        t += job["seconds"]
    t += caches_s

    up = uploads_bytes / upload_bytes_per_s
    for done_at, size in uploads_at:
        up = max(up, done_at) + size / upload_bytes_per_s
    return max(t, up)
