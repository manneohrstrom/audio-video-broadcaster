"""Editor projects: what the editor page needs to edit one song, and the edit it saves.

The editor (docs/editor.md) edits one synced song version at a time. For that
it needs, on the hub clock (nanoseconds, the clock the cameras stamp their frames with):

  - every camera of the take: its file, where the file's t=0 sits on the hub clock, when
    it recorded, and its rough sections (dropped frames);
  - the bounce: its file and where its t=0 sits on the hub clock (the sync);
  - the song's range: where the bounce and the cameras overlap;
  - the edit so far: a list of cuts, each "from here on, show this camera".

The edit format is the one in docs/editor.md, "The edit": cut times are nanoseconds from the start of the song's range.

Where edits live: one working copy per song (not per bounce version: user, 2026-11-16, a
new mix re-renders the same cut and look), saved on the hub's SD card while the user
edits (so the STUDIO drive doesn't have to be mounted read-write); a copy goes to the
drive with every rendered video. Its times are on the hub clock, so it fits any synced
bounce of the song (rebased when the song's range moves). When there is no working copy
yet, the editor starts with the first Pi camera for the whole song: nothing is cut
automatically until the user asks for a smart cut (user, 2026-11-28; ai_cut.py).

Each camera comes with what it shows in this take (camera_tags.py): the take's own tags,
else those copied at REC, else the camera's current ones.

The audio is part of the edit too (user, 2026-12-31): which of the song's uploaded files it
uses (song_version) and where that sits on the hub clock (bounce_start_ns, or None for where
the hub puts it: audio_position.py). An upload replaces the edit's audio (checkpoints.new_audio);
the files it replaced stay, for the checkpoints that use them.
"""
import array
import json
import os
import re
import subprocess
import time

import audio_position
import camera_tags
import checkpoint_files
import footage
import hub_mic
from names import base_camera as names_base

NS_PER_SECOND = 1_000_000_000
FRAME_RATE = 30
TAKE_ID_PATTERN = re.compile(r"^\d{8}-\d{6}$")
SONG_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
CAMERA_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
EDIT_FORMAT_VERSION = 1


class ProjectError(ValueError):
    """The request can't be served: unknown take, song not synced, bad edit, ..."""


def grid_origin_ns(first_frame_ns):
    """Hub time of a camera file's t=0: the 30 fps time-of-day slot at or before its first frame.

    Ingest stamps the file's timecode there; true for real-timing and conformed files.
    """
    whole_seconds, fraction_ns = divmod(first_frame_ns, NS_PER_SECOND)
    slot = fraction_ns * FRAME_RATE // NS_PER_SECOND
    return whole_seconds * NS_PER_SECOND + slot * NS_PER_SECOND // FRAME_RATE


def describe_cameras(take_document):
    """One entry per camera file in the take, in a stable order (Pi cameras, then phones)."""
    manifests = take_document.get("manifests") or {}
    ingested = take_document.get("cameras") or {}
    cameras = []
    for camera_id, manifest in manifests.items():
        first_frame_ns = manifest.get("first_frame_wallclock_ns")
        if not first_frame_ns or camera_id not in ingested or not CAMERA_ID_PATTERN.match(camera_id):
            continue
        duration_ns = int((manifest.get("duration_s") or 0) * NS_PER_SECOND)
        last_frame_ns = manifest.get("last_frame_wallclock_ns") or first_frame_ns + duration_ns
        rough_sections = [[section["start_wallclock_ns"], section["end_wallclock_ns"]]
                          for section in ingested[camera_id].get("rough") or []
                          if "start_wallclock_ns" in section]
        holes = footage.holes_ns(manifest.get("gaps"), first_frame_ns)
        is_phone = manifest.get("source") == "phone"
        cameras.append({
            "id": camera_id,
            "label": manifest.get("label") or camera_id,
            "kind": "phone" if is_phone else "pi",
            # Pis are fixed on the wall; phones as set on the hub page (takes before 2026-11-28
            # didn't record it: tripod, the hub's default).
            "mount": (manifest.get("mount") or "tripod") if is_phone else "fixed",
            "is_sync_server": manifest.get("sync_role") == "server",
            "file_zero_ns": grid_origin_ns(first_frame_ns),
            "first_frame_ns": first_frame_ns,
            "last_frame_ns": last_frame_ns,
            "frames": manifest.get("frames"),
            "holes_ns": holes,                                   # stopped for a while: no picture
            "rough_sections_ns": footage.without(rough_sections, holes),   # dropped frames: it stutters
            "timing": ingested[camera_id].get("timing"),
        })
    cameras.sort(key=lambda camera: (camera["kind"] != "pi", camera["id"]))
    return cameras


def song_range_ns(bounce_start_ns, bounce_duration_s, cameras):
    """Where the bounce and the Pi cameras overlap: the part of the song there is video for."""
    pi_cameras = [camera for camera in cameras if camera["kind"] == "pi"] or cameras
    if not pi_cameras:
        raise ProjectError("this take has no camera files")
    start = max(bounce_start_ns, min(camera["first_frame_ns"] for camera in pi_cameras))
    end = min(bounce_start_ns + int(bounce_duration_s * NS_PER_SECOND),
              max(camera["last_frame_ns"] for camera in pi_cameras))
    if end - start < NS_PER_SECOND:
        raise ProjectError("the bounce and the video overlap by less than a second")
    return [start, end]


def take_span_ns(cameras):
    """From the first Pi camera's first frame to the last one's last frame (Sync mode's range)."""
    pi_cameras = [camera for camera in cameras if camera["kind"] == "pi"] or cameras
    if not pi_cameras:
        raise ProjectError("this take has no camera files")
    return [min(camera["first_frame_ns"] for camera in pi_cameras),
            max(camera["last_frame_ns"] for camera in pi_cameras)]


TITLE_MAX_LINES = 8           # as hub/ingest/title_render.py
TITLE_MAX_CHARACTERS = 80


def validate_title(title, song_s):
    """The edit's title sequence, checked, or None.

    The edit's title sequence (the title, its colour, the strip's one-line title and the names under
    it, how long they stay: duration_s), or None. start_s is from the older title (no longer used;
    kept). Rendered by hub/ingest/title_render.py.
    """
    if title is None:
        return None
    if not isinstance(title, dict):
        raise ProjectError("title must be an object")

    def text(value, what):
        if not isinstance(value, str) or len(value) > TITLE_MAX_CHARACTERS or any(ord(c) < 32 for c in value):
            raise ProjectError("%s must be one line of at most %d characters" % (what, TITLE_MAX_CHARACTERS))
        return value

    on = title.get("on", False)
    if not isinstance(on, bool):
        raise ProjectError("title.on must be true or false")
    lines = title.get("lines", [])
    if not isinstance(lines, list) or len(lines) > TITLE_MAX_LINES:
        raise ProjectError("title.lines must be a list of at most %d lines" % TITLE_MAX_LINES)
    colour = title.get("colour", "#ffffff")
    if not isinstance(colour, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
        raise ProjectError("title.colour must be a colour like #ffffff")
    start_s, duration_s = title.get("start_s", 0), title.get("duration_s", 6)
    for value, what, low, high in ((start_s, "title.start_s", 0, max(0.0, song_s)),
                                   (duration_s, "title.duration_s", 1, 60)):
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not low <= value <= high:
            raise ProjectError("%s must be %g-%g seconds" % (what, low, high))
    return {"on": on, "text": text(title.get("text", ""), "title.text"),
            "strip_title": text(title.get("strip_title", ""), "title.strip_title"),
            "lines": [text(line, "a line under the title") for line in lines],
            "colour": colour.lower(), "start_s": round(float(start_s), 3), "duration_s": round(float(duration_s), 3)}


def read_json(path):
    """The file's JSON, or None if it's missing or unreadable."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def validate_cuts(cuts, camera_ids, range_length_ns):
    """The cuts as saved: sorted, the first at 0, known cameras, no repeats of the same camera."""
    if not isinstance(cuts, list) or not cuts:
        raise ProjectError("an edit needs at least one cut")
    clean = []
    for cut in sorted(cuts, key=lambda c: c.get("at_ns", -1) if isinstance(c, dict) else -1):
        if not isinstance(cut, dict) or not isinstance(cut.get("at_ns"), int):
            raise ProjectError("each cut needs an integer at_ns")
        if cut.get("camera") not in camera_ids:
            raise ProjectError("unknown camera %r" % cut.get("camera"))
        if not 0 <= cut["at_ns"] < range_length_ns:
            raise ProjectError("cut at %d ns is outside the song" % cut["at_ns"])
        if clean and clean[-1]["camera"] == cut["camera"]:
            continue                                   # same camera again: the earlier cut holds
        clean.append({"at_ns": cut["at_ns"], "camera": cut["camera"],
                      "by": cut.get("by") if cut.get("by") in ("auto", "user", "ai") else "user"})
        for key, longest in (("reason", 400), ("note", 300)):      # the AI cut's why, and the hub's change
            if isinstance(cut.get(key), str) and cut[key].strip():
                clean[-1][key] = cut[key].strip()[:longest]
        if cut.get("story_glide") is True:             # the story glides here instead of dissolving (story_render.py)
            clean[-1]["story_glide"] = True
        move = clean_move(cut.get("move"))
        if move:
            clean[-1]["move"] = move
    clean[0]["at_ns"] = 0
    return clean


# A shot's camera move (a slow zoom or drift made in the render; hub/ingest/camera_move.py,
# which hubd doesn't import: the two stay in step through the tests).
MOVE_KINDS = ("in", "out", "left", "right")
DEFAULT_MOVE_AMOUNT = 0.5


def clean_move(move):
    """A cut's move as saved ({"kind", "amount" 0.05..1}), or None for none (or one that isn't valid)."""
    if not isinstance(move, dict) or move.get("kind") not in MOVE_KINDS:
        return None
    amount = move.get("amount", DEFAULT_MOVE_AMOUNT)
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        amount = DEFAULT_MOVE_AMOUNT
    return {"kind": move["kind"], "amount": round(min(1.0, max(0.05, float(amount))), 3)}


def rebase_cuts(cuts, old_range_ns, new_range_ns):
    """Move cuts made against an older song range onto the current one.

    Move cuts made against an older song range onto the current one (the bounce was synced again, so
    the range moved a little). Cut times stay the same on the hub clock; cuts that now fall before
    the start collapse into the first cut, ones after the end go. None if the ranges don't overlap
    at all (then the old edit belongs to something else).
    """
    old_start, old_end = old_range_ns
    new_start, new_end = new_range_ns
    if old_end <= new_start or new_end <= old_start:
        return None
    shift = old_start - new_start
    moved, before_start = [], None
    for cut in sorted(cuts, key=lambda c: c["at_ns"]):
        at_ns = cut["at_ns"] + shift
        if at_ns <= 0:
            before_start = dict(cut, at_ns=0)              # the latest one before the start wins
        elif at_ns < new_end - new_start:
            moved.append(dict(cut, at_ns=at_ns))
    return ([before_start] if before_start else []) + moved


MIN_VIDEO_NS = 1_000_000_000          # the shortest video a start and end may leave


def validate_trim(trim_ns, range_length_ns):
    """The video's start and end in ns from the start of the range, or None for the whole song.

    (user, 2026-11-21: the clap stays in the edit, not in the video)
    """
    if trim_ns is None:
        return None
    if (not isinstance(trim_ns, list) or len(trim_ns) != 2
            or not all(isinstance(value, int) and not isinstance(value, bool) for value in trim_ns)):
        raise ProjectError("trim_ns must be [start, end] in integer nanoseconds")
    start, end = trim_ns
    if not 0 <= start < end <= range_length_ns:
        raise ProjectError("the video's start and end must be inside the song, start first")
    if end - start < MIN_VIDEO_NS:
        raise ProjectError("the video must be at least 1 s long")
    return [start, end]


def rebase_trim(trim_ns, old_range_ns, new_range_ns):
    """The start and end moved onto a new song range (as rebase_cuts), clamped into it.

    None when there's nothing left of it or there was none.
    """
    if not isinstance(trim_ns, list) or len(trim_ns) != 2:
        return None
    shift = old_range_ns[0] - new_range_ns[0]
    length = new_range_ns[1] - new_range_ns[0]
    start = max(0, int(trim_ns[0]) + shift)
    end = min(length, int(trim_ns[1]) + shift)
    if end - start < MIN_VIDEO_NS:
        return None
    return None if start == 0 and end == length else [start, end]


THUMBNAIL_MAX_DARKEN = 0.8          # as hub/ingest/video_thumbnail.py


def validate_thumbnail(thumbnail, range_length_ns):
    """The YouTube thumbnail's settings, checked, or None.

    The YouTube thumbnail (user, 2026-12-01; hub/ingest/video_thumbnail.py), or None: at_ns, the
    frame (ns from the start of the range, as trim_ns), and darken, how much the frame is darkened
    under the title (0..THUMBNAIL_MAX_DARKEN).
    """
    if thumbnail is None:
        return None
    if not isinstance(thumbnail, dict):
        raise ProjectError("thumbnail must be an object")
    at_ns, darken = thumbnail.get("at_ns"), thumbnail.get("darken", 0.3)
    if not (isinstance(at_ns, int) and not isinstance(at_ns, bool) and 0 <= at_ns <= range_length_ns):
        raise ProjectError("the thumbnail's frame must be inside the song")
    if not (isinstance(darken, (int, float)) and not isinstance(darken, bool) and 0 <= darken <= THUMBNAIL_MAX_DARKEN):
        raise ProjectError("the thumbnail's darken must be 0-%g" % THUMBNAIL_MAX_DARKEN)
    return {"at_ns": at_ns, "darken": round(float(darken), 3)}


def rebase_thumbnail(thumbnail, old_range_ns, new_range_ns):
    """The thumbnail's frame moved onto a new song range (as rebase_trim); None when it's no longer inside it."""
    if not isinstance(thumbnail, dict) or not isinstance(thumbnail.get("at_ns"), int):
        return None
    at_ns = thumbnail["at_ns"] + old_range_ns[0] - new_range_ns[0]
    return dict(thumbnail, at_ns=at_ns) if 0 <= at_ns <= new_range_ns[1] - new_range_ns[0] else None


def validate_story(story, camera_ids, range_length_ns):
    """The Instagram story's settings, checked, or None.

    The Instagram story (hub/ingest/story_render.py), or None: range_ns, its start and end as
    trim_ns (or None: 30 s from the video's start), and framing, where the 9:16 slice sits in each
    camera's picture (0 left edge .. 1 right edge; cameras not in it are centred).
    """
    if story is None:
        return None
    if not isinstance(story, dict):
        raise ProjectError("story must be an object")
    framing = story.get("framing")
    framing = {} if framing is None else framing
    if not isinstance(framing, dict):
        raise ProjectError("story.framing must be {camera: 0-1}")
    clean = {}
    for camera, position in framing.items():
        if camera not in camera_ids:
            continue                                   # a camera that isn't in this take any more
        if not isinstance(position, (int, float)) or isinstance(position, bool) or not 0 <= position <= 1:
            raise ProjectError("story.framing values must be 0-1")
        clean[camera] = round(float(position), 4)
    try:
        range_ns = validate_trim(story.get("range_ns"), range_length_ns)
    except ProjectError as error:
        raise ProjectError("story: %s" % str(error).replace("the video", "the story")) from None
    return {"range_ns": range_ns, "framing": clean}


def rebase_story(story, old_range_ns, new_range_ns):
    """The story's start and end moved onto a new song range (as rebase_trim)."""
    if not isinstance(story, dict):
        return None
    range_ns = story.get("range_ns")
    return dict(story, range_ns=rebase_trim(range_ns, old_range_ns, new_range_ns) if range_ns else None)


def first_camera_cut(cameras):
    """A new song's starting cut: the first Pi camera (cam1 normally) for the whole song."""
    first = next((camera for camera in cameras if camera["kind"] == "pi"), cameras[0])
    return [{"at_ns": 0, "camera": first["id"], "by": "user"}]


class EditorProjects:
    """Builds editor projects and saves edits.

    audio: hubd's Audio (songs, versions, the hub-side audio folder).
    read_take_document(take_id): the take's take.json from the STUDIO drive (dict).
    edits_dir: where working copies are saved on the hub.
    thumbs_dir: strip thumbnails made by hub-ingest (hub/ingest/thumbnails.py).
    proxies_dir: editing proxies made by hub-ingest (hub/ingest/proxies.py).
    request_thumbnails(take_id): ask hub-ingest to make missing thumbnails now.
    waveforms_dir: cached waveforms of bounces.
    read_drive_edit(take_id, song_id): the working cut kept in the take's folder on the drive
        (edits/<song>/working-edit.json, copied there by hub-ingest), or None.
    sync_job(take_id, song_id, version): hub-ingest's automatic sync job for it, or None.
    tags: camera_tags.CameraTags, what each camera shows.
    """

    def __init__(self, audio, read_take_document, edits_dir, thumbs_dir=None,
                 request_thumbnails=None, waveforms_dir=None, proxies_dir=None, clock=time.time, ffmpeg="ffmpeg",
                 read_drive_edit=None, sync_job=None, names=None, tags=None):
        self.audio = audio
        self.names = names                  # names.Names: the user's names for cameras and the take
        self.read_take_document = read_take_document
        self.tags = tags                    # camera_tags.CameraTags: what each camera shows
        self.edits_dir = edits_dir
        self.thumbs_dir = thumbs_dir or os.path.join(edits_dir, "..", "thumbs")
        self.request_thumbnails = request_thumbnails or (lambda take_id: None)
        self.waveforms_dir = waveforms_dir or os.path.join(edits_dir, "..", "waveforms")
        self.proxies_dir = proxies_dir or os.path.join(edits_dir, "..", "proxies")
        self.clock = clock
        self.ffmpeg = ffmpeg
        self.read_drive_edit = read_drive_edit or (lambda take_id, song_id: None)
        self.sync_job = sync_job or (lambda take_id, song_id, version: None)

    # -- paths
    def _check_ids(self, take_id, song_id, version):
        if not TAKE_ID_PATTERN.match(take_id or "") or not SONG_ID_PATTERN.match(song_id or ""):
            raise ProjectError("bad take or song")
        if not isinstance(version, int) or version < 1:
            raise ProjectError("bad version")

    def working_copy_path(self, take_id, song_id, version=1):
        """The song's edit (one per song; `version` is only checked, kept for the callers)."""
        self._check_ids(take_id, song_id, version)
        return os.path.join(self.edits_dir, take_id, song_id + ".json")

    def _older_per_version_copy(self, take_id, song_id):
        """The song's edit from when edits were saved per bounce version, or None.

        Edits saved before 2026-11-17 are in edits/<take>/<song>/v<N>.json: the newest of those is
        the song's edit until it's saved again.
        """
        folder = os.path.join(self.edits_dir, take_id, song_id)
        try:
            names = [n for n in os.listdir(folder) if re.match(r"^v\d+\.json$", n)]
        except OSError:
            return None
        if not names:
            return None
        return os.path.join(folder, max(names, key=lambda n: os.path.getmtime(os.path.join(folder, n))))

    # -- the project
    def _version_dir(self, take_id, song_id, version):
        return os.path.join(self.audio.take_dir(take_id), song_id, "v%d" % version)

    def _uploaded_version(self, take_id, song_id, version):
        """(song, version info) of an uploaded bounce version, synced or not."""
        songs = self.audio.list(take_id)["songs"]
        song = next((s for s in songs if s["id"] == song_id), None)
        if song is None:
            raise ProjectError("no edit %r in take %s" % (song_id, take_id))
        version_info = next((v for v in song["versions"] if v["version"] == version), None)
        if version_info is None or not version_info.get("complete"):
            raise ProjectError("version %d isn't uploaded" % version)
        return song, version_info

    def audio_version(self, take_id, song_id, edit, song=None, before=None):
        """Which uploaded file is this edit's audio.

        An edit from before that was part of it (it has no bounce_start_ns), and a song without one,
        use the newest (before: older than this one).
        """
        song = song or next((s for s in self.audio.list(take_id)["songs"] if s["id"] == song_id), None)
        uploaded = [v["version"] for v in (song or {}).get("versions") or []
                    if v.get("complete") and (before is None or v["version"] < before)]
        if not uploaded:
            raise ProjectError("this edit has no audio track yet")
        if isinstance(edit, dict) and "bounce_start_ns" in edit and edit.get("song_version") in uploaded:
            return edit["song_version"]
        return max(uploaded)

    def audio_position(self, take_id, song_id, version, edit, cameras=None):
        """Where this audio file sits: the edit's own position, else the hub's.

        The hub's answer is audio_position.without_the_edit; this is that, plus
        "automatic_start_ns".
        """
        song, version_info = self._uploaded_version(take_id, song_id, version)
        edit = edit or {}

        def the_cameras():
            nonlocal cameras
            if cameras is None:                 # take.json is on the drive: read only when it's needed
                cameras = describe_cameras(self.read_take_document(take_id))
            return cameras

        def fits(start_ns):
            try:
                return bool(song_range_ns(int(start_ns), version_info["duration_s"], the_cameras()))
            except ProjectError:
                return False
        earlier = sorted((v["version"] for v in song["versions"] if v.get("complete") and v["version"] < version),
                         reverse=True)
        found = audio_position.without_the_edit(
            self._version_dir(take_id, song_id, version), [self._version_dir(take_id, song_id, v) for v in earlier],
            edit.get("bounce_start_was_ns"), self.audio.take_dir(take_id), lambda: take_span_ns(the_cameras())[0], fits)
        found["automatic_start_ns"] = found["start_ns"]
        if edit.get("bounce_start_ns") is not None:
            found["start_ns"] = int(edit["bounce_start_ns"])
        return found

    def bounce_files(self, take_id, song_id, version):
        """(the bounce's path, its beats.json read, or None) for an uploaded song version (ai_cut.py)."""
        self._check_ids(take_id, song_id, version)
        _, version_info = self._uploaded_version(take_id, song_id, version)
        folder = self._version_dir(take_id, song_id, version)
        return os.path.join(folder, version_info["filename"]), read_json(os.path.join(folder, "beats.json"))

    @staticmethod
    def _edit_of(checkpoint):
        """The edit in a checkpoint, with the audio it had."""
        return dict(checkpoint["edit"], song_version=checkpoint["bounce_version"],
                    bounce_start_ns=checkpoint.get("bounce_start_ns"))

    def part(self, take_id, song_id, checkpoint=None, story=False):
        """What plays on the screens for this edit (playback.py): its audio, and its in and out points.

        {"audio": the file, "audio_start_ns", "audio_end_ns", "in_ns", "out_ns"} on the hub's clock.
        in_ns, out_ns: None where the edit begins or ends with the song. checkpoint: the edit as it
        was then. story: the story's in and out points instead of the video's.
        """
        self._check_ids(take_id, song_id, 1)
        edit = (self._edit_of(checkpoint) if checkpoint else self._newest_working_copy(take_id, song_id)) or {}
        version = self.audio_version(take_id, song_id, edit)
        _, version_info = self._uploaded_version(take_id, song_id, version)
        audio_start_ns = edit.get("bounce_start_ns")
        if audio_start_ns is None:
            audio_start_ns = self.audio_position(take_id, song_id, version, edit)["start_ns"]
        song_start, song_end = edit.get("range_ns") or [0, 0]
        start, end = checkpoint_files.shown_ns(edit, story)
        return {"audio": self.bounce_files(take_id, song_id, version)[0], "audio_start_ns": audio_start_ns,
                "audio_end_ns": audio_start_ns + int(version_info["duration_s"] * NS_PER_SECOND),
                "in_ns": song_start + start if start else None,
                "out_ns": song_start + end if end < song_end - song_start else None}

    def project(self, take_id, song_id, checkpoint=None):
        """Everything the editor page needs for one song, with the audio its edit uses.

        checkpoint: an older state of the edit (checkpoint_files.py) to show instead of today's.
        """
        self._check_ids(take_id, song_id, 1)
        if checkpoint is not None:
            saved = self._edit_of(checkpoint)
        else:
            saved = self._newest_working_copy(take_id, song_id)
        version = self.audio_version(take_id, song_id, saved)
        song, version_info = self._uploaded_version(take_id, song_id, version)
        take_document = self.read_take_document(take_id)
        cameras = describe_cameras(take_document)
        self._attach_tags(take_id, cameras, take_document)
        position = self.audio_position(take_id, song_id, version, saved, cameras)
        range_ns = song_range_ns(position["start_ns"], version_info["duration_s"], cameras)
        edit, source = self._fitted(saved, cameras, range_ns), "saved" if checkpoint is None else "checkpoint"
        if edit is None and checkpoint is not None:
            raise ProjectError("this checkpoint doesn't fit the take any more")
        if edit is None:                         # the first camera for the whole song
            edit, source = self._new_edit(take_id, song_id, version, range_ns, first_camera_cut(cameras),
                                          "first-camera"), "new"
        return self._project_document(take_id, song, version, version_info, cameras, range_ns, position, edit, source)

    def _attach_tags(self, take_id, cameras, take_document):
        """Give each camera its tags for this take (camera_tags.CameraTags.for_take).

        camera["tags"], and camera["tags_from"]: "take", "recorded", "current" or None.
        """
        recorded = (take_document.get("recording") or {}).get("camera_tags")
        by_camera = self.tags.for_take(take_id, recorded) if self.tags else {}
        for camera in cameras:
            tags, source = by_camera.get(names_base(camera["id"]), (camera_tags.empty_tags(), None))
            camera["tags"], camera["tags_from"] = tags, source

    def _project_document(self, take_id, song, version, version_info, cameras, range_ns, position, edit, source):
        song_id = song["id"]
        job = self.sync_job(take_id, song_id, version) or {}
        missing_thumbnails = False
        for camera in cameras:
            camera["label"] = (self.names and self.names.camera(camera["id"])) or camera["label"]
            camera["file_url"] = "/media/%s/%s.mov" % (take_id, camera["id"])
            camera["thumbnails_url"] = "/media-thumbs/%s/%s/" % (take_id, camera["id"])
            camera["thumbnails_ready"] = os.path.exists(
                os.path.join(self.thumbs_dir, take_id, camera["id"], "index.json"))
            # The editor's video window uses the small editing proxy when there is one.
            has_proxy = os.path.exists(os.path.join(self.proxies_dir, take_id, camera["id"] + ".mp4"))
            camera["proxy_url"] = "/media-proxy/%s/%s.mp4" % (take_id, camera["id"]) if has_proxy else None
            missing_thumbnails = missing_thumbnails or not camera["thumbnails_ready"] or not has_proxy
        if missing_thumbnails:
            self.request_thumbnails(take_id)
        # The bounce's bars (bounce seconds), for the Beat pulse effect's preview.
        beats = read_json(os.path.join(self._version_dir(take_id, song_id, version), "beats.json"))
        downbeats_s = (beats.get("downbeats_s") if isinstance(beats, dict) else None) or []
        return {
            "take_id": take_id,
            "take_name": self.names.take(take_id) if self.names else None,
            "song": {"id": song_id, "name": song["name"]},
            "version": version,
            # A newer upload than the one this edit uses, after going back to an older video.
            "newer_audio": next((v["original_name"] if v.get("original_name") else v["filename"]
                                 for v in song["versions"]
                                 if v.get("complete") and v["version"] > version
                                 and v["version"] == self.audio_version(take_id, song_id, None, song)), None),
            "range_ns": range_ns,
            "cameras": cameras,
            "bounce": {
                "url": "/media-audio/%s/%s/v%d" % (take_id, song_id, version),
                "waveform_url": "/api/editor/%s/%s/v%d/waveform" % (take_id, song_id, version),
                "start_ns": position["start_ns"],
                # where it is without the edit's own position
                "automatic_start_ns": position["automatic_start_ns"],
                "aligning": job.get("status") in ("queued", "syncing"),      # the automatic sync is on its way
                "duration_s": version_info["duration_s"],
                "file_name": version_info["filename"],
                "hub_mic": version_info.get("source") == hub_mic.SOURCE,
                "sync": {key: position[key] for key in ("source", "anchor", "confidence", "drift_ppm", "reason")},
                "downbeats_s": downbeats_s,
            },
            "edit": edit,
            "edit_source": source,
            "tag_vocabulary": self.tags.vocabulary() if self.tags else None,
        }

    @staticmethod
    def _fitted(saved, cameras, range_ns):
        """A saved edit moved onto the song's range as it is today, or None if it can't be read.

        With audio from another part of the take its cuts don't apply, but the rest does.
        """
        camera_ids = {camera["id"] for camera in cameras}
        length_ns = range_ns[1] - range_ns[0]
        try:
            cuts = saved["cuts"] and (rebase_cuts(saved["cuts"], saved["range_ns"], range_ns)
                                      or first_camera_cut(cameras))
            if cuts:
                trim_ns = rebase_trim(saved.get("trim_ns"), saved["range_ns"], range_ns)
                story = rebase_story(saved.get("story"), saved["range_ns"], range_ns)
                thumbnail = rebase_thumbnail(saved.get("thumbnail"), saved["range_ns"], range_ns)
                saved.update(cuts=validate_cuts(cuts, camera_ids, length_ns), range_ns=range_ns, trim_ns=trim_ns,
                             story=story, thumbnail=thumbnail)
                return saved
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _newest_working_copy(self, take_id, song_id):
        """The newer (by saved_at) of the hub's working copy and the drive's, or None.

        A drive copy that wins is saved on the hub too: the render reads the hub's copy.
        """
        path = self.working_copy_path(take_id, song_id)
        if not os.path.exists(path):
            path = self._older_per_version_copy(take_id, song_id) or path
        try:
            with open(path) as f:
                on_hub = json.load(f)
        except (OSError, ValueError):
            on_hub = None
        on_drive = self.read_drive_edit(take_id, song_id)
        if not isinstance(on_drive, dict) or (
                isinstance(on_hub, dict) and (on_hub.get("saved_at") or 0) >= (on_drive.get("saved_at") or 0)):
            return on_hub
        self._write_working_copy(take_id, song_id, on_drive)
        return on_drive

    def _write_working_copy(self, take_id, song_id, edit):
        path = self.working_copy_path(take_id, song_id)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = path + ".tmp"
        with open(temporary, "w") as f:
            json.dump(edit, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)

    def _new_edit(self, take_id, song_id, version, range_ns, cuts, made_by):
        return {"version": EDIT_FORMAT_VERSION, "take": take_id, "song": song_id, "song_version": version,
                "bounce_start_ns": None, "aligned_by_hand": False, "range_ns": range_ns, "cuts": cuts, "look": None,
                "dissolve_s": 0.3,
                "outputs": ["youtube"], "made_by": made_by, "notes": []}

    # -- the bounce's waveform
    WAVEFORM_RATE = 100           # peaks per second
    DECODE_RATE = 4000            # enough to see the shape of the music

    def waveform(self, take_id, song_id, version):
        """The bounce's loudest sample per 10 ms: {"rate": 100, "peaks": [0..255, ...]}.

        Made once with ffmpeg and cached (a 1-hour bounce takes a few seconds).
        """
        self._check_ids(take_id, song_id, version)
        cache = os.path.join(self.waveforms_dir, take_id, "%s-v%d.json" % (song_id, version))
        try:
            with open(cache) as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
        _, version_info = self._uploaded_version(take_id, song_id, version)
        source = os.path.join(self._version_dir(take_id, song_id, version), version_info["filename"])
        raw = subprocess.run([self.ffmpeg, "-nostdin", "-v", "error", "-i", source, "-ac", "1",
                              "-ar", str(self.DECODE_RATE), "-f", "s16le", "-"], capture_output=True, check=True).stdout
        samples = array.array("h")
        samples.frombytes(raw[:len(raw) // 2 * 2])
        per_peak = self.DECODE_RATE // self.WAVEFORM_RATE
        peaks = []
        for start in range(0, len(samples), per_peak):
            chunk = samples[start:start + per_peak]
            loudest = max(max(chunk), -min(chunk)) if chunk else 0
            peaks.append(min(255, loudest * 255 // 32767))
        result = {"rate": self.WAVEFORM_RATE, "peaks": peaks}
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache + ".tmp", "w") as f:
            json.dump(result, f, separators=(",", ":"))
        os.replace(cache + ".tmp", cache)
        return result

    def current_audio(self, take_id, song):
        """{"version", "aligned_by_hand"} of the audio the song's edit uses, for the archive, or None without any.

        Only the hub's copy of the edit is read: this is asked every few seconds.
        """
        edit = read_json(self.working_copy_path(take_id, song["id"])) or {}
        try:
            return {"version": self.audio_version(take_id, song["id"], edit, song),
                    "aligned_by_hand": bool(edit.get("aligned_by_hand"))}
        except ProjectError:
            return None

    # -- saving
    def save_edit(self, take_id, song_id, version, edit):
        """Save the working copy (atomically).

        Returns what was saved. version: the audio the page has open. If the edit's audio was
        replaced meanwhile, the page's changes go with the new one.
        """
        self._check_ids(take_id, song_id, version)
        start_ns, by_hand = edit.get("bounce_start_ns"), edit.get("aligned_by_hand", False)
        if start_ns is not None and (not isinstance(start_ns, int) or isinstance(start_ns, bool)):
            raise ProjectError("bounce_start_ns must be an integer (nanoseconds on the hub clock) or null")
        if not isinstance(by_hand, bool):
            raise ProjectError("aligned_by_hand must be true or false")
        cameras = describe_cameras(self.read_take_document(take_id))
        current = self._newest_working_copy(take_id, song_id) or {}
        audio_now = self.audio_version(take_id, song_id, current)
        was_ns = current.get("bounce_start_was_ns")
        _, version_info = self._uploaded_version(take_id, song_id, version)
        position = self.audio_position(take_id, song_id, version,
                                       {"bounce_start_ns": start_ns, "bounce_start_was_ns": was_ns}, cameras)
        # refuses: no overlap with the video
        range_ns = song_range_ns(position["start_ns"], version_info["duration_s"], cameras)
        camera_ids = {camera["id"] for camera in cameras}
        cuts = validate_cuts(edit.get("cuts"), camera_ids, range_ns[1] - range_ns[0])
        dissolve_s = edit.get("dissolve_s", 0.3)
        if not isinstance(dissolve_s, (int, float)) or not 0 <= dissolve_s <= 2:
            raise ProjectError("dissolve_s must be 0-2 seconds")
        branding = edit.get("branding", False)     # the border and logo on top (brand-border.png, brand-logo.png)
        if not isinstance(branding, bool):
            raise ProjectError("branding must be true or false")
        branding_colour = edit.get("branding_colour", "#ffffff")
        if not isinstance(branding_colour, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", branding_colour):
            raise ProjectError("branding_colour must be a colour like #ffffff")
        title = validate_title(edit.get("title"), (range_ns[1] - range_ns[0]) / 1e9)
        trim_ns = validate_trim(edit.get("trim_ns"), range_ns[1] - range_ns[0])
        story = validate_story(edit.get("story"), camera_ids, range_ns[1] - range_ns[0])
        thumbnail = validate_thumbnail(edit.get("thumbnail"), range_ns[1] - range_ns[0])
        ai_run = edit.get("ai_run")                # the AI cut run the cuts came from (ai_cut.py), or None
        if ai_run is not None and not (isinstance(ai_run, str) and re.fullmatch(r"\d{8}-\d{6}(-\d+)?", ai_run)):
            raise ProjectError("ai_run must be a run id")
        # The song's YouTube channel (user, 2026-12-01: one channel per song, kept with it): a
        # channel login's id, or None for no upload. Left out by pages from before channels.
        has_channel = "youtube_channel" in edit
        youtube_channel = edit.get("youtube_channel")
        if youtube_channel is not None and not (isinstance(youtube_channel, str)
                                                and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", youtube_channel)):
            raise ProjectError("youtube_channel must be a channel id or null")
        saved = self._new_edit(take_id, song_id, version, range_ns, cuts, "user")
        saved.update(bounce_start_ns=start_ns, aligned_by_hand=by_hand)
        if was_ns is not None:
            saved["bounce_start_was_ns"] = was_ns
        saved.update(look=edit.get("look"), dissolve_s=dissolve_s, branding=branding,
                     branding_colour=branding_colour.lower(), trim_ns=trim_ns, saved_at=self.clock())
        if title is not None:
            saved["title"] = title
        if story is not None:
            saved["story"] = story
        if thumbnail is not None:
            saved["thumbnail"] = thumbnail
        if ai_run:
            saved["ai_run"] = ai_run
        if has_channel:
            saved["youtube_channel"] = youtube_channel
        if audio_now != version:
            saved.update(song_version=audio_now, bounce_start_ns=current.get("bounce_start_ns"),
                         aligned_by_hand=bool(current.get("aligned_by_hand")))
        self._write_working_copy(take_id, song_id, saved)
        return saved
