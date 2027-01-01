"""Checkpoints on disk (user, 2026-12-31): one JSON file each, the whole edit as it was at a moment.

Used by hubd (checkpoints.py, which makes them) and hub-ingest (which renders from them, copies them
to the STUDIO drive and makes them for videos from before there were any).

    <state_dir>/checkpoints/<take>/<song>/<id>.json      on the hub
    takes/<...>/edits/<song>/checkpoints/<id>.json       on the drive

    {"id": "20261231-101500", "at": Unix time, "kind": see KINDS, "name": the user's or null,
     "bounce_version": 3 (the audio file), "bounce_start_ns": where that sat, "edit": {...}}

The edit in a checkpoint never changes; only its name can.
"""
import hashlib
import json
import os
import re
import time

ID = re.compile(r"^\d{8}-\d{6}(-\d{1,3})?$")
KINDS = ("manual", "video", "story", "before_restore", "before_smart_cut", "before_other_window", "before_new_audio")
FOLDER = "checkpoints"
STORY_NS = 30_000_000_000       # a story nobody has given a start and end (as hub/ingest/story_render.py)
# What isn't part of what the edit looks like: when and by whom it was saved, and what a
# finished video's copy of its edit says about the video.
NOT_THE_EDIT = ("version", "saved_at", "made_by", "notes", "based_on", "bounce_start_ns",
                "bounce_start_was_ns", "before_audio_saved_at", "aligned_by_hand", "checkpoint", "asked",
                "rendered_at")


def folder_of(root, take_id, song_id):
    """The folder with this song's checkpoints."""
    return os.path.join(root, take_id, song_id)


def read(path):
    """The checkpoint in this file, or None."""
    try:
        with open(path) as f:
            document = json.load(f)
    except (OSError, ValueError):
        return None
    ok = isinstance(document, dict) and isinstance(document.get("edit"), dict) and ID.match(str(document.get("id")))
    return document if ok else None


def write(folder, document):
    """Written whole or not at all."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, document["id"] + ".json")
    with open(path + ".tmp", "w") as f:
        json.dump(document, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)
    return path


def names_in(folder):
    """The ids of the checkpoints in a folder, oldest first."""
    try:
        return sorted(name[:-len(".json")] for name in os.listdir(folder)
                      if name.endswith(".json") and ID.match(name[:-len(".json")]))
    except OSError:
        return []


def free_id(folder, at):
    """An id from the time; a second one in the same second gets -2, -3, …"""
    base = time.strftime("%Y%m%d-%H%M%S", time.localtime(at))
    found, n = base, 1
    while os.path.exists(os.path.join(folder, found + ".json")):
        n += 1
        found = "%s-%d" % (base, n)
    return found


def document(checkpoint_id, at, kind, edit, bounce_version, bounce_start_ns=None, name=None):
    """A checkpoint as it is written to its file."""
    return {"id": checkpoint_id, "at": at, "kind": kind, "name": name, "bounce_version": bounce_version,
            "bounce_start_ns": bounce_start_ns, "edit": edit}


def shown_ns(edit, story=False):
    """[start, end] of the edit's video, or of its story, in ns from the start of the song's range."""
    start, end = edit.get("range_ns") or [0, 0]
    start, end = edit.get("trim_ns") or [0, end - start]
    if not story:
        return [start, end]
    return (edit.get("story") or {}).get("range_ns") or [start, min(end, start + STORY_NS)]


def fingerprint(edit, bounce_start_ns):
    """The same for two edits that make the same video, whenever they were saved.

    bounce_start_ns: where the audio really is then (the edit's own may be None: where the hub puts
    it).
    """
    kept = {key: value for key, value in edit.items() if key not in NOT_THE_EDIT and value is not None}
    kept["audio_at_ms"] = None if bounce_start_ns is None else round(bounce_start_ns / 1e6)
    story = kept.get("story")
    if isinstance(story, dict) and not story.get("framing") and not story.get("range_ns"):
        del kept["story"]                        # the page saves an empty one; the hub's first edit has none
    return hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()[:16]
