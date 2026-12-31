"""Bounce uploads: songs and versions per take (docs/design.md, "Time").

On the pages a song is called an edit (user, 2026-12-31); here, in files and in URLs it is
still a song.

A take can have several songs; each song several versions (mixes). Every version
is kept; the newest is the default unless the user picks another.

Uploads land on the hub's SD card first, under <audio_dir>/<take>/, in the same
layout they get on the drive (STUDIO/takes/<take folder>/audio/):

    songs.json                      songs, their versions, the chosen one and the names of their videos
    <song>/v<N>/<file as sent>      the upload (.part until finished)
    <song>/v<N>/version.json        name, size, sha256, duration, format
    scratch/...                     the hub mic recording (scratch.py)

hub-ingest copies every finished file to the drive (never .part files) like video:
*.part, fsync, checksum, rename; it never deletes from the drive. Staging on the hub
means uploading works without the drive plugged in, and the hub stays the only
thing that mounts it.

Upload protocol (resumable; the page sends 8 MB pieces):
    POST /api/audio/<take>/songs           {"name"}            -> new song
    POST /api/audio/<take>/<song>/versions {"filename","bytes"} -> {"version": N}
    PUT  /api/audio/<take>/<song>/v<N>?offset=X   (body: bytes at X; X must equal what
                                                   the hub already has)
    POST /api/audio/<take>/<song>/v<N>/finish      -> checks size, sha256, ffprobe
    GET  /api/audio/<take>                         -> songs, versions, bytes received
    POST /api/audio/<take>/<song>/choose  {"version"}
Pieces are refused (409) while a take or live session runs; the page waits and goes on.
"""
import hashlib
import json
import os
import re
import subprocess
import threading
import time

import hub_mic

TAKE = re.compile(r"^\d{8}-\d{6}$")
SONG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
VIDEO_KEY = re.compile(r"^(video|story)(-\d{8}-\d{6}|[1-9]\d{0,5})$")      # see video_key
VIDEO_NAME_MAX = 80                                # characters; the page's field too (names.js)
AUDIO_EXT = (".wav", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg")
MAX_BYTES = 8 << 30          # 8 GB: hours of 24-bit multichannel
MAX_PIECE = 16 << 20


class AudioError(ValueError):
    """A request about songs or bounces that can't be done, said so the page can show it."""

    pass


class Busy(Exception):
    """A take or live session is running, so the upload has to wait."""

    pass


def slug(name):
    """The name as an id for files and URLs: lower case, a-z, 0-9 and hyphens, at most 40 long."""
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:40] or "track"


def safe_filename(name):
    """The uploaded file's name made safe for the drive; refuses anything that isn't audio."""
    base = os.path.basename(name or "")
    stem, ext = os.path.splitext(base)
    if ext.lower() not in AUDIO_EXT:
        raise AudioError("not an audio file (%s): use %s" % (ext or "no extension", ", ".join(AUDIO_EXT)))
    stem = re.sub(r"[^A-Za-z0-9 ._()-]+", "_", stem).strip(" .") or "bounce"
    return stem[:80] + ext.lower()


def video_key(kind, asked, number=None):
    """What a video's name is kept under, the same from the moment it's asked for until it's finished.

    asked: when Generate was pressed, "20261231-150605"; for older videos, which don't know, it's
    the number they got at the end. None for an older render, which has neither yet.
    """
    if asked:
        return "%s-%s" % (kind, asked)
    return "%s%d" % (kind, number) if number else None


def write_json(path, obj):
    """Write the file in one step, on the card before it replaces the old one."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def probe(path, ffprobe="ffprobe"):
    """Duration, sample rate, channels and codec, or AudioError if it isn't audio."""
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                            "stream=codec_name,sample_rate,channels:format=duration", "-of", "json", path],
                           capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout or "{}")
        s = (d.get("streams") or [{}])[0]
        dur = float((d.get("format") or {}).get("duration") or 0)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise AudioError("can't read the file: %s" % e) from None
    if r.returncode or not s.get("codec_name") or dur <= 0:
        raise AudioError("not a readable audio file")
    return {"duration_s": round(dur, 3), "sample_rate": int(s.get("sample_rate") or 0),
            "channels": int(s.get("channels") or 0), "codec": s["codec_name"]}


class Audio:
    """The songs (edits) of each take and their bounces: uploads in pieces, versions, the chosen one."""

    def __init__(self, root, takes, busy, clock=time.time, ffprobe="ffprobe", free_bytes=None, ffmpeg="ffmpeg",
                 log=None):
        """takes(): take ids that exist; busy(): True while a take or live session runs."""
        self.root, self.takes, self.busy, self.clock, self.ffprobe = root, takes, busy, clock, ffprobe
        self.free_bytes = free_bytes or (lambda: os.statvfs(root).f_bavail * os.statvfs(root).f_frsize)
        self.ffmpeg, self.log = ffmpeg, log or (lambda message: None)
        self.lock = threading.Lock()
        os.makedirs(root, exist_ok=True)

    # -- paths and the song list
    def take_dir(self, take):
        """The take's audio folder; refuses a take the hub doesn't know."""
        if not TAKE.match(take or ""):
            raise AudioError("bad take id")
        if take not in self.takes():
            raise AudioError("no take %s" % take)
        return os.path.join(self.root, take)

    def _songs_path(self, take):
        return os.path.join(self.take_dir(take), "songs.json")

    def _load(self, take):
        try:
            with open(self._songs_path(take)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"take_id": take, "songs": []}

    def _save(self, take, doc):
        os.makedirs(self.take_dir(take), exist_ok=True)
        write_json(self._songs_path(take), doc)

    def _song(self, doc, song):
        for s in doc["songs"]:
            if s["id"] == song:
                return s
        raise AudioError("no song %s" % song)

    def _vdir(self, take, song, v):
        if not SONG.match(song or "") or not isinstance(v, int) or v < 1:
            raise AudioError("bad song or version")
        return os.path.join(self.take_dir(take), song, "v%d" % v)

    # -- API
    def list(self, take):
        """Songs with their versions, each with what the hub has received so far."""
        doc = self._load(take)
        for s in doc["songs"]:
            for v in s["versions"]:
                d = self._vdir(take, s["id"], v["version"])
                if not v.get("complete"):
                    try:
                        v["received"] = os.path.getsize(os.path.join(d, v["filename"] + ".part"))
                    except OSError:
                        v["received"] = 0
            done = [v["version"] for v in s["versions"] if v.get("complete")]
            s["current"] = s.get("chosen") if s.get("chosen") in done else (max(done) if done else None)
        return doc

    def new_song(self, take, name=None):
        """Add a song (an edit on the pages) to the take; without a name it's the next free "Edit N"."""
        with self.lock:
            doc = self._load(take)
            taken = {s["name"].lower() for s in doc["songs"]}
            name = (name or "").strip()[:60]
            if not name:                           # the next free "Edit N"
                n = len(doc["songs"]) + 1
                while "edit %d" % n in taken:
                    n += 1
                name = "Edit %d" % n
            if name.lower() in taken:
                raise AudioError("there is already an edit called %r" % name)
            # "scratch" is the hub mic's folder; a deleted song's id is never used again (delete_song)
            base, n, ids = slug(name), 1, {s["id"] for s in doc["songs"]} | set(doc.get("deleted") or []) | {"scratch"}
            sid = base
            while sid in ids:
                n += 1
                sid = "%s-%d" % (base, n)
            s = {"id": sid, "name": name, "created": self.clock(), "versions": [], "chosen": None}
            doc["songs"].append(s)
            self._save(take, doc)
        try:
            self._start_with_hub_mic(take, sid)
        except (AudioError, OSError, subprocess.SubprocessError) as e:      # then it starts without sound
            self.log("no hub mic audio for %s/%s: %s" % (take, sid, e))
        return self._song(self._load(take), sid)

    def _start_with_hub_mic(self, take, song):
        """The hub mic's recording of the take as the new song's version 1, already in sync (hub_mic.py)."""
        scratch = os.path.join(self.take_dir(take), "scratch")
        try:
            size = os.path.getsize(os.path.join(scratch, "scratch.wav"))
        except OSError:
            return
        if size > self.free_bytes() - (15 << 30):
            raise AudioError("not enough space on the hub")
        started, folder = self.clock(), self._vdir(take, song, 1)
        path = os.path.join(folder, hub_mic.FILE_NAME)
        os.makedirs(folder, exist_ok=True)
        sync = hub_mic.make(scratch, path + ".part", self.ffmpeg)
        if sync is None:
            return
        info, h = probe(path + ".part", self.ffprobe), hashlib.sha256()
        with open(path + ".part", "rb") as f:
            for b in iter(lambda: f.read(1 << 22), b""):
                h.update(b)
        os.replace(path + ".part", path)
        v = dict(info, version=1, filename=hub_mic.FILE_NAME, original_name=hub_mic.FILE_NAME, source=hub_mic.SOURCE,
                 bytes=os.path.getsize(path), started=started, finished=self.clock(), sha256=h.hexdigest(),
                 complete=True)
        write_json(os.path.join(folder, "sync.json"), sync)
        write_json(os.path.join(folder, "version.json"), dict(v, take_id=take, song=song))
        with self.lock:
            doc = self._load(take)
            self._song(doc, song)["versions"].append(v)
            self._save(take, doc)

    def rename_song(self, take, song, name):
        """Only what people read: the id, and so its folder and files, stays (user, 2026-12-31)."""
        if not isinstance(name, str) or not name.strip():
            raise AudioError("an edit needs a name")
        name = " ".join(name.split())[:60]
        with self.lock:
            doc = self._load(take)
            found = self._song(doc, song)
            if any(s is not found and s["name"].lower() == name.lower() for s in doc["songs"]):
                raise AudioError("there is already an edit called %r" % name)
            found["name"] = name
            self._save(take, doc)
            return found

    def name_video(self, take, song, key, name):
        """The user's own name for a video or story, also while it's being made (user, 2026-12-31).

        Like a take's: without one it goes by its time, and an empty name goes back to that. Only
        what people read; its file keeps its number. key: see video_key. Kept in songs.json, which
        hub-ingest copies to the drive.
        """
        if not isinstance(key, str) or not VIDEO_KEY.match(key):
            raise AudioError("bad video")
        if not isinstance(name, str):
            raise AudioError("a video's name must be text")
        name = " ".join(name.split())
        if len(name) > VIDEO_NAME_MAX:
            raise AudioError("a name can be at most %d characters" % VIDEO_NAME_MAX)
        with self.lock:
            doc = self._load(take)
            given = self._song(doc, song).setdefault("video_names", {})
            if name:
                given[key] = name
            else:
                given.pop(key, None)
            self._save(take, doc)
        return {"name": name}

    def delete_song(self, take, song):
        """Take a song (an edit on the pages) off the list, for good (user, 2026-12-31).

        hub-ingest reads "deleted" and removes its files from the hub and the drive
        (ingest.clean_deleted_songs); the id stays there, so that no later song finds this one's
        files, videos or uploads.
        """
        with self.lock:
            doc = self._load(take)
            found = self._song(doc, song)
            if song == "scratch":
                raise AudioError("this edit shares its folder with the hub mic's recording")
            doc["songs"].remove(found)
            doc.setdefault("deleted", []).append(song)
            self._save(take, doc)
        return {"take": take, "deleted": song}

    def new_version(self, take, song, filename, size):
        """Start the upload of a bounce: a new version of the song, not complete yet."""
        if not isinstance(size, int) or not 0 < size <= MAX_BYTES:
            raise AudioError("file size missing or over %d GB" % (MAX_BYTES >> 30))
        fn = safe_filename(filename)
        if size > self.free_bytes() - (15 << 30):
            raise AudioError("not enough space on the hub for %.1f GB" % (size / 1e9))
        with self.lock:
            doc = self._load(take)
            s = self._song(doc, song)
            # The same file again, unfinished: resume it instead of starting a new version.
            for v in s["versions"]:
                if not v.get("complete") and v["filename"] == fn and v["bytes"] == size:
                    return v
            n = max([v["version"] for v in s["versions"]] or [0]) + 1
            v = {"version": n, "filename": fn, "original_name": os.path.basename(filename or "")[:200],
                 "bytes": size, "started": self.clock(), "complete": False}
            os.makedirs(self._vdir(take, song, n), exist_ok=True)
            s["versions"].append(v)
            self._save(take, doc)
            return v

    def _version(self, doc, song, version):
        for v in self._song(doc, song)["versions"]:
            if v["version"] == version:
                return v
        raise AudioError("no version %d" % version)

    def put(self, take, song, version, offset, read, length):
        """Store one piece of an upload at its offset; says how much has arrived."""
        if self.busy():
            raise Busy("a take or live session is running: upload waits")
        if not 0 < length <= MAX_PIECE:
            raise AudioError("piece size")
        doc = self._load(take)
        v = self._version(doc, song, version)
        if v.get("complete"):
            return {"received": v["bytes"], "complete": True}
        part = os.path.join(self._vdir(take, song, version), v["filename"] + ".part")
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if offset != have:
            raise AudioError("offset %d, but the hub has %d bytes: resume from there" % (offset, have))
        if have + length > v["bytes"]:
            raise AudioError("more bytes than announced")
        with open(part, "ab") as f:
            left = length
            while left:
                b = read(min(1 << 20, left))
                if not b:
                    f.truncate(have)               # never keep half a piece
                    raise AudioError("short upload")
                f.write(b)
                left -= len(b)
        return {"received": have + length}

    def finish(self, take, song, version):
        """Check the uploaded file and make the version complete."""
        d = self._vdir(take, song, version)
        with self.lock:
            doc = self._load(take)
            v = self._version(doc, song, version)
            if v.get("complete"):
                return v
            part = os.path.join(d, v["filename"] + ".part")
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if have != v["bytes"]:
                raise AudioError("only %d of %d bytes received" % (have, v["bytes"]))
        info = probe(part, self.ffprobe)          # outside the lock: can take a while
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for b in iter(lambda: f.read(1 << 22), b""):
                h.update(b)
        with self.lock:
            doc = self._load(take)
            v = self._version(doc, song, version)
            v.update(info, sha256=h.hexdigest(), complete=True, finished=self.clock())
            write_json(os.path.join(d, "version.json"), dict(v, take_id=take, song=song))
            os.replace(part, os.path.join(d, v["filename"]))
            self._save(take, doc)
            return v

    def choose(self, take, song, version):
        """Make this version (or None) the song's chosen one."""
        with self.lock:
            doc = self._load(take)
            s = self._song(doc, song)
            if version is not None and not self._version(doc, song, version).get("complete"):
                raise AudioError("version %d isn't finished uploading" % version)
            s["chosen"] = version
            self._save(take, doc)
            return s

    def version_info(self, take, song, version):
        """The version's record, plus whether it has been synced."""
        v = dict(self._version(self._load(take), song, version))
        v["synced"] = os.path.exists(os.path.join(self._vdir(take, song, version), "sync.json"))
        return v

    def sync_state(self, take, song, version, job=None):
        """{"state": "synced"|"syncing"|"needs sync"|None, ...} for the page."""
        d = self._vdir(take, song, version)
        if job and job.get("status") in ("queued", "syncing"):
            return {"state": "syncing", "note": job.get("note")}
        for name, state in (("sync.json", "synced"), ("sync_failed.json", "needs sync")):
            try:
                with open(os.path.join(d, name)) as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue
            return {"state": state, "anchor": doc.get("anchor"), "confidence": doc.get("confidence"),
                    "reason": doc.get("reason"), "notes": doc.get("notes") or []}
        if job and job.get("status") == "error":
            return {"state": "needs sync", "reason": "the sync failed: %s" % (job.get("error") or "")[-120:]}
        return {"state": None}

    def summary(self, take, on_drive=(), renders=None, syncs=None, videos=None):
        """Short form for the take list.

        on_drive: relative paths hub-ingest has copied; renders: hub-ingest's render to show for each
        song, keyed "<song>:edit" (its video) and "<song>:story"; syncs: its sync jobs, keyed
        "<song>/v<N>"; videos: {song: [video versions and stories]}.
        """
        renders, syncs, videos = renders or {}, syncs or {}, videos or {}
        out = {}
        if os.path.exists(os.path.join(self.root, take, "songs.json")):
            try:
                doc = self.list(take)
            except AudioError:
                doc = {"songs": []}
            out["songs"] = [{"id": s["id"], "name": s["name"], "current": s["current"], "versions": [
                {"version": v["version"], "filename": v["filename"], "original_name": v.get("original_name")
                 or v["filename"], "complete": bool(v.get("complete")),
                 "bytes": v["bytes"], "received": v.get("received", v["bytes"]), "duration_s": v.get("duration_s"),
                 "at": v.get("finished") or v.get("started"), "hub_mic": v.get("source") == hub_mic.SOURCE,
                 "on_drive": "%s/v%d/%s" % (s["id"], v["version"], v["filename"]) in on_drive,
                 "synced": os.path.exists(os.path.join(self.root, take, s["id"], "v%d" % v["version"], "sync.json")),
                 "sync": self.sync_state(take, s["id"], v["version"], syncs.get("%s/v%d" % (s["id"], v["version"])))}
                for v in s["versions"]],
                # The editor's videos of this song: the render in progress and every version made.
                "render": {k: (renders.get("%s:edit" % s["id"]) or {}).get(k)
                           for k in ("status", "progress", "eta_s", "error", "file", "status_note", "version")}
                if renders.get("%s:edit" % s["id"]) else None,
                "story_render": {k: (renders.get("%s:story" % s["id"]) or {}).get(k)
                                 for k in ("status", "progress", "eta_s", "error", "file", "status_note", "version")}
                if renders.get("%s:story" % s["id"]) else None,
                "videos": videos.get(s["id"]) or [],
                "video_names": s.get("video_names") or {}} for s in doc["songs"]]
        try:
            with open(os.path.join(self.root, take, "scratch", "scratch.json")) as f:
                m = json.load(f)
            out["scratch"] = {"seconds": round((m.get("samples") or 0) / (m.get("rate") or 48000), 1),
                              "problems": m.get("problems") or [], "on_drive": "scratch/scratch.wav" in on_drive}
        except (OSError, ValueError):
            pass
        return out
