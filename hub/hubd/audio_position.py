"""Where an edit's audio sits on the hub clock (docs/editor.md, "Audio and sync").

The position belongs to the edit (user, 2026-12-31), like a cut or the look: moved in the
editor's Sync, undone like anything else, and kept in every checkpoint. The edit's
bounce_start_ns says where the audio's t=0 is; None means where the hub puts it by itself:

- where the automatic sync (hub/ingest/audiosync.py) found it: sync.json;
- else where the audio it replaced was, since a new mix nearly always starts at the same place;
- else the failed sync's best guess, else the take's start.

Files in the audio's folder on the hub (<audio_dir>/<take>/<song>/v<N>/):
    sync.json          where the automatic sync put it. Until 2026-12-31 a sync by hand was
                       written here too (anchor "by hand"); those still count.
    sync_failed.json   why the automatic sync wasn't sure (may hold its best guess)
"""
import json
import os

NS_PER_SECOND = 1_000_000_000
BY_HAND = "by hand"
MIC_LATENCY_S = 0.074       # as audiosync.DEFAULTS: the hub mic hears ~74 ms after the cameras see


def read_json(path):
    """The file's JSON, or None when it's missing or damaged."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def mic_start_ns(take_audio_dir):
    """Hub time of the hub mic recording's first block (scratch.times.tsv, first line), or None."""
    try:
        with open(os.path.join(take_audio_dir, "scratch", "scratch.times.tsv")) as f:
            return int(f.readline().split()[1])
    except (OSError, ValueError, IndexError):
        return None


def best_guess_ns(failed, take_audio_dir):
    """Where the failed automatic sync's whole-bounce match put the bounce, or None.

    Its offset is in seconds from the mic's first block, before the mic's latency.
    """
    try:
        offset_s = float(failed["details"]["whole"]["offset_s"])
    except (TypeError, KeyError, ValueError):
        return None
    start_ns = mic_start_ns(take_audio_dir)
    if start_ns is None:
        return None
    return start_ns + int(round((offset_s - MIC_LATENCY_S) * NS_PER_SECOND))


def without_the_edit(version_dir, earlier_version_dirs, was_ns, take_audio_dir, take_start_ns, fits):
    """Where the hub puts an audio file that nobody has moved in the edit.

    Where the hub puts an audio file that nobody has moved in the edit:
    {"start_ns", "source": "automatic"|"by hand"|"as before"|"best guess"|"take start",
     "anchor", "confidence", "drift_ppm", "reason"}.

    earlier_version_dirs: the song's earlier audio, newest first; was_ns: where the audio this one
    replaced was in the edit, or None; take_start_ns(): the take's start; fits(start_ns): whether it
    then overlaps the video.
    """
    found = read_json(os.path.join(version_dir, "sync.json"))
    if found and "bounce_start_ns" in found:
        by_hand = found.get("anchor") == BY_HAND
        return {"start_ns": int(found["bounce_start_ns"]), "source": BY_HAND if by_hand else "automatic",
                "anchor": found.get("anchor"), "confidence": found.get("confidence"),
                "drift_ppm": found.get("drift_ppm"), "reason": None}
    failed = read_json(os.path.join(version_dir, "sync_failed.json"))
    earlier = [read_json(os.path.join(folder, "sync.json")) or {} for folder in earlier_version_dirs]
    before = [was_ns] + [sync.get("bounce_start_ns") for sync in earlier]
    choices = [("as before", start_ns) for start_ns in before] + [("best guess", best_guess_ns(failed, take_audio_dir))]
    source, start_ns = next(((source, start_ns) for source, start_ns in choices
                             if start_ns is not None and fits(start_ns)),
                            ("take start", None))
    return {"start_ns": int(take_start_ns() if start_ns is None else start_ns), "source": source, "anchor": None,
            "confidence": None, "drift_ppm": None, "reason": (failed or {}).get("reason")}
