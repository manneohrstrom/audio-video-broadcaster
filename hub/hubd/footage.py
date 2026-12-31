"""When a camera has a picture (docs/smart-cut.md, "Cameras with gaps").

Standard library only.

A camera can have two kinds of gaps in its frames, and they are treated differently:

  - dropped frames: a few at a time (at most 0.3 s in the takes of 2026-12-07). The picture
    stutters a little: a "rough section", tolerated and only marked;
  - a hole: the camera stopped and there is nothing to show (270-452 s in the same takes, when
    phones ran out of storage and sent one last frame at STOP). A shot must not be in one.

Times are hub clock nanoseconds. A camera is an entry of editor_projects.describe_cameras.
"""
NS_PER_SECOND = 1_000_000_000
FRAME_NS = NS_PER_SECOND // 30
HOLE_S = 1.0                 # nothing seen between 0.3 s and 270 s, so the exact value doesn't matter


def holes_ns(gaps, first_frame_ns):
    """[[start, end], ...] of the holes among a manifest's gaps ([{"at_s", "gap_ms", ...}])."""
    return [[first_frame_ns + int(gap["at_s"] * NS_PER_SECOND),
             first_frame_ns + int((gap["at_s"] + gap["gap_ms"] / 1000.0) * NS_PER_SECOND)]
            for gap in sorted(gaps or [], key=lambda gap: gap["at_s"]) if gap["gap_ms"] >= HOLE_S * 1000]


def without(sections, holes):
    """The sections less the holes: what is left of a rough section that has a hole in it.

    Both are [[start, end], ...], the holes in order. Pieces of a few frames are dropped.
    """
    left = []
    for start, end in sections:
        for hole_start, hole_end in holes:
            if hole_end <= start or hole_start >= end:
                continue
            if hole_start - start > 3 * FRAME_NS:
                left.append([start, hole_start])
            start = hole_end
        if end - start > 3 * FRAME_NS:
            left.append([start, end])
    return left


def spans_ns(camera):
    """[[start, end], ...]: where the camera has a picture.

    A last frame or two on the far side of a hole is no use to a shot, so anything shorter than
    HOLE_S is left out.
    """
    spans, start = [], camera["first_frame_ns"]
    for hole_start, hole_end in camera.get("holes_ns") or []:
        spans.append([start, hole_start])
        start = hole_end
    spans.append([start, camera["last_frame_ns"]])
    return [[a, b] for a, b in spans if b - a >= HOLE_S * NS_PER_SECOND]


def clipped(sections, start, end):
    """The parts of the sections inside start..end."""
    return [[max(a, start), min(b, end)] for a, b in sections if a < end and start < b]


def covers(camera, start, end):
    """The camera has a picture for all of start..end, within a frame."""
    return any(a <= start + FRAME_NS and end - FRAME_NS <= b for a, b in spans_ns(camera))
