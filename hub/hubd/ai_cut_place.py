"""Placing the AI cut's decisions on the song (docs/smart-cut.md).

Standard library, footage.py, and the moves from editor_projects.

The model gives each cut as bounce seconds, a camera and a reason. The hub turns that into
the edit format's cuts ({"at_ns" from the song range's start, "camera", "by": "ai",
"reason", and "note" when the hub changed something), checking each one:

  - the time goes on the hub clock with the sync and its drift, like the beats (beats.json);
  - it moves to the nearest bar start within BAR_REACH_S, else the nearest beat within
    BEAT_REACH_S; one the model says lands on a hit goes only to the beat;
  - a camera that has no picture for all of the shot (it stopped, or hadn't started) keeps the
    part it has if that's worth a shot, up to a bar or beat; another camera takes the rest, or
    the whole shot: one showing the same players, else a wide one (stand_in()). Dropped frames
    in the shot are tolerated (rough sections, as everywhere) but said in the note;
  - the model's camera move for the shot ("in", "out", "left", "right"; "none" or anything
    else: no move) goes on the cut, as strong as the model says (hub/ingest/camera_move.py), also
    when the hub put another camera in for the whole shot;
  - a cut before the video starts (the bounce often starts earlier) opens the video: of those,
    the last one; cuts after the song's end, or less than MIN_SHOT_S after the one before,
    are left out, and the first shot starts at the song's start.
"""
import bisect

import footage
from ai_cut_prompts import STRENGTHS
from editor_projects import DEFAULT_MOVE_AMOUNT, MOVE_KINDS

NS_PER_SECOND = 1_000_000_000
BAR_REACH_S = 1.2
BEAT_REACH_S = 0.5
MIN_SHOT_S = 1.0             # room for a cut every half bar (2.0 until 2026-12-25: a cut per bar at most)
MIN_STAND_IN_S = 2.0         # what is left for another camera when one stops during its shot
WORTH_KEEPING_S = 3.0        # a camera that stops during its shot keeps the start of it if it's this long
DISSOLVE_ROOM_S = 0.25       # its picture lasts a little past the cut away from it: the dissolve still shows it


def bounce_to_song(bounce_start_ns, drift_ppm, range_start_ns):
    """A function: bounce seconds -> ns from the song range's start (hub time = start + t * (1 + drift))."""
    scale = 1.0 + (drift_ppm or 0.0) * 1e-6
    return lambda seconds: bounce_start_ns + int(round(seconds * NS_PER_SECOND * scale)) - range_start_ns


def nearest(sorted_times, at, reach):
    """The time in sorted_times nearest to at, if within reach; else None."""
    i = bisect.bisect_left(sorted_times, at)
    best = min((sorted_times[j] for j in (i - 1, i) if 0 <= j < len(sorted_times)), key=lambda t: abs(t - at),
               default=None)
    return best if best is not None and abs(best - at) <= reach else None


def drops_frames(camera, a, b, range_start_ns):
    """Does the camera have a rough section (dropped frames) in the shot a..b (song ns)?"""
    return any(r0 - range_start_ns < b and a < r1 - range_start_ns for r0, r1 in camera["rough_sections_ns"])


def is_wide(camera):
    """Is it a wide shot, by its tags: shot "wide", or showing the whole band?"""
    tags = camera.get("tags") or {}
    return tags.get("shot") == "wide" or "whole band" in (tags.get("shows") or [])


def stand_in(shot_camera, start, end, cameras, used, neighbours):
    """The camera to show instead of one with no picture from start to end (hub ns), or None if none has it.

    First one showing the same players, then a wide one, both preferably among those the model used
    (a direction like "don't use the bookshelf camera" is known only to the model), then any other.
    One that isn't on just before or after comes first: it's a new shot.
    """
    players = set((shot_camera.get("tags") or {}).get("shows") or []) - {"whole band"}

    def rank(camera):
        shows = set((camera.get("tags") or {}).get("shows") or [])
        fits = ([players and players <= shows and camera["id"] in used, is_wide(camera) and camera["id"] in used,
                 is_wide(camera), camera["id"] in used, True]).index(True)
        return (fits > 2 or camera["id"] in neighbours, fits)
    able = [camera for camera in cameras if footage.covers(camera, start, end)]
    return min(able, key=rank, default=None)


def kept_part(camera, a, b, range_start_ns, bars, beats):
    """The part of a shot worth keeping on a camera that hasn't a picture for all of it.

    The part of the shot a..b (song ns) its camera can show, when it hasn't a picture for all of it:
    (start, end) with the new cuts on a bar or beat, or None if it isn't worth a shot.
    """
    room, shortest = int(DISSOLVE_ROOM_S * NS_PER_SECOND), int(MIN_STAND_IN_S * NS_PER_SECOND)

    def on_the_music(earliest, latest, toward_end):
        """The bar, else the beat, nearest the camera's edge within reach of it; else the edge itself."""
        for times, reach in ((bars, 2 * BAR_REACH_S), (beats, 2 * BEAT_REACH_S)):
            inside = [t for t in times if earliest <= t <= latest
                      and ((latest - t) if toward_end else (t - earliest)) <= reach * NS_PER_SECOND]
            if inside:
                return inside[-1] if toward_end else inside[0]
        return latest if toward_end else earliest

    best = None
    for p, q in footage.clipped(footage.spans_ns(camera), a + range_start_ns, b + range_start_ns):
        start, end = p - range_start_ns, q - range_start_ns
        # A new cut leaves room for the dissolve, and at least a shortest shot for the other camera.
        if start > a + footage.FRAME_NS:
            start = on_the_music(max(start + room, a + shortest), b, False)
        else:
            start = a
        if end < b - footage.FRAME_NS:
            end = on_the_music(a, min(end - room, b - shortest), True)
        else:
            end = b
        if end - start >= WORTH_KEEPING_S * NS_PER_SECOND and (best is None or end - start > best[1] - best[0]):
            best = (start, end)
    return best


def fill_holes(cut, a, b, by_id, cameras, range_start_ns, bars, beats, used, neighbours):
    """Split a shot so that no part of it is on a camera without a picture.

    The shot a..b (song ns) as one or more cuts, none of them on a camera without a picture (unless
    no camera has one): [{"at_ns", "camera", "reason", "notes", "move"}].
    """
    camera = by_id[cut["camera"]]
    if footage.covers(camera, a + range_start_ns, b + range_start_ns):
        if drops_frames(camera, a, b, range_start_ns):
            cut["notes"].append("%s drops frames in this shot" % camera["id"])
        return [cut]

    def replaced(start, end, note, around):
        other = stand_in(camera, start + range_start_ns, end + range_start_ns, cameras, used, around)
        if other is None:
            return None
        return dict(cut, at_ns=start, camera=other["id"], notes=[note % (camera["id"], other["id"])], move=None)

    kept = kept_part(camera, a, b, range_start_ns, bars, beats)
    if kept:
        start, end = kept
        before = replaced(a, start, "%s has no picture yet: %s until it does",
                          neighbours[:1] + [camera["id"]]) if start > a else None
        after = replaced(end, b, "%s has no picture from here: %s instead",
                         [camera["id"]] + neighbours[1:]) if end < b else None
        if (before or start == a) and (after or end == b):
            shot = dict(cut, at_ns=start)
            if before:
                before["notes"] = cut["notes"] + before["notes"]
                shot["notes"] = []
            return [piece for piece in (before, shot, after) if piece]
    whole = replaced(a, b, "%s has no picture here: %s instead", neighbours)
    if whole is None:
        cut["notes"].append("no camera has a picture for all of this shot")
        return [cut]
    return [dict(whole, notes=cut["notes"] + whole["notes"], move=cut["move"])]


def place_cuts(decisions, cameras, range_ns, to_song, beats):
    """(cuts, left_out): the edit's cuts from the model's decisions, and the decisions the hub left out, each with why.

    decisions: [{"time_s", "camera", "why"}]; beats: beats.json or None.
    """
    length = range_ns[1] - range_ns[0]
    by_id = {camera["id"]: camera for camera in cameras}
    bars = sorted(to_song(t) for t in (beats or {}).get("downbeats_s") or [])
    beat_times = sorted(to_song(t) for t in (beats or {}).get("beats_s") or [])
    left_out, timed = [], []
    for decision in sorted(decisions, key=lambda d: d.get("time_s", 0)):
        reason = str(decision.get("why") or "")[:400]
        if decision.get("camera") not in by_id:
            left_out.append(dict(decision, left_out="no such camera"))
            continue
        asked = to_song(float(decision.get("time_s") or 0))
        notes = []
        # "hit": an accent off the start of the bar, so not pulled onto the bar.
        at = None if decision.get("land") == "hit" else nearest(bars, asked, BAR_REACH_S * NS_PER_SECOND)
        if at is None:
            at = nearest(beat_times, asked, BEAT_REACH_S * NS_PER_SECOND)
        if at is not None and abs(at - asked) >= NS_PER_SECOND // 20:
            notes.append("moved %+.1f s onto the %s" % ((at - asked) / NS_PER_SECOND,
                                                        "bar" if at in bars else "beat"))
        at = asked if at is None else at
        if at >= length:
            left_out.append(dict(decision, left_out="after the song's end"))
            continue
        if at < 0:                                   # before the video: the last of these opens it
            notes = ["before the video starts (%.1f s): opens it" % (at / NS_PER_SECOND)]
            if timed and timed[-1]["at_ns"] == 0:
                earlier = timed.pop()
                left_out.append({"time_s": None, "camera": earlier["camera"], "why": earlier["reason"],
                                 "left_out": "before the video starts, and not the last such cut"})
            at = 0
        timed.append({"at_ns": at, "camera": decision["camera"], "reason": reason, "notes": notes,
                      "move": decision.get("move") if decision.get("move") in MOVE_KINDS else None,
                      "amount": STRENGTHS.get(decision.get("strength"), DEFAULT_MOVE_AMOUNT)})
    spaced = []
    for cut in timed:
        if spaced and cut["at_ns"] - spaced[-1]["at_ns"] < MIN_SHOT_S * NS_PER_SECOND:
            left_out.append({"time_s": cut["at_ns"] / NS_PER_SECOND, "camera": cut["camera"], "why": cut["reason"],
                             "left_out": "less than %g s after the cut before" % MIN_SHOT_S})
            continue
        spaced.append(cut)
    if not spaced:
        return [], left_out
    if spaced[0]["at_ns"] > 0:
        spaced[0]["notes"].append("starts at the song's start (asked for %.1f s in)"
                                  % (spaced[0]["at_ns"] / NS_PER_SECOND))
    spaced[0]["at_ns"] = 0
    used = {cut["camera"] for cut in spaced}
    filled = []
    for i, cut in enumerate(spaced):
        a, b = cut["at_ns"], spaced[i + 1]["at_ns"] if i + 1 < len(spaced) else length
        neighbours = [filled[-1]["camera"] if filled else None, spaced[i + 1]["camera"]
                      if i + 1 < len(spaced) else None]
        filled += fill_holes(cut, a, b, by_id, cameras, range_ns[0], bars, beat_times, used, neighbours)
    cuts = []
    for cut in filled:
        placed = {"at_ns": cut["at_ns"], "camera": cut["camera"], "by": "ai", "reason": cut["reason"]}
        if cut["move"]:
            placed["move"] = {"kind": cut["move"], "amount": cut["amount"]}
        if cut["notes"]:
            placed["note"] = "; ".join(cut["notes"])[:300]
        if cuts and cuts[-1]["camera"] == placed["camera"]:
            left_out.append({"time_s": cut["at_ns"] / NS_PER_SECOND, "camera": placed["camera"],
                             "why": placed["reason"],
                             "left_out": "the same camera as the shot before"})
            continue
        cuts.append(placed)
    return cuts, left_out
