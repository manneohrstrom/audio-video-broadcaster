"""The sound of a take that plays on the screens (user, 2026-12-31).

It is the mix of one of the take's edits, at the place it has in that edit, or the hub mic's
recording. Which feeds have sound is the show's business (feed.py).

A mix is usually an MP3 that starts somewhere in the take. The hub unpacks it once into exactly
what is played: second 0 of the file is second 0 of the take, and it is as long as one round. A
screen then only has to fetch the piece it needs next, at a place it can work out, and play it by
the hub's clock (static/show/js/take-sound.js).

The files are RATE samples a second, stereo, 16 bits, without a header: about 1.5 Mbit/s for a screen
and 100 MB for a take of nine minutes on the hub's SD card, for the takes in the playlist only.
Standard library only.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading

import hub_mic

RATE = 48000
FADE_S = 0.02                       # at both ends, so that the loop doesn't click
MIC = "mic"
NS_PER_SECOND = 1_000_000_000
FILE_NAME = re.compile(r"^(\d{8}-\d{6})-[0-9a-f]{12}\.pcm$")


class Sound:
    """Makes the files, and knows which one each take uses."""

    def __init__(self, folder, songs_of, mix_of, scratch_dir, log=lambda text: None, ffmpeg="ffmpeg"):
        """songs_of(take): its edits as audio.Audio lists them. mix_of(take, song): (file, where it starts on the
        hub's clock in ns); ValueError without one. scratch_dir(take): the hub mic's recording."""
        self.folder, self.songs_of, self.mix_of, self.scratch_dir = folder, songs_of, mix_of, scratch_dir
        self.log, self.ffmpeg = log, ffmpeg
        self.making = threading.Lock()
        self.ready = {}                                     # take -> file name

    def choices(self, take):
        """[{"id", "name"}]: what this take can sound like, the one it uses unless told otherwise first."""
        try:
            songs, recording = self.songs_of(take), os.path.join(self.scratch_dir(take), "scratch.wav")
        except ValueError:                                  # a take that came with the drive: no audio on this hub
            return []
        edits = [{"id": song["id"], "name": song.get("name") or song["id"],
                  "mixed": any(version.get("complete") and version.get("source") != hub_mic.SOURCE
                               for version in song["versions"])} for song in songs]
        listed = [{"id": edit["id"], "name": edit["name"]} for edit in reversed(edits) if edit["mixed"]]
        if os.path.exists(recording):
            listed.append({"id": MIC, "name": "hub mic"})
        return listed

    def url(self, take):
        """Where the screens get this take's sound; None while there is none."""
        name = self.ready.get(take)
        return "/media-playback/" + name if name else None

    def path(self, name):
        """The file with this name; None when it isn't one of ours or is gone."""
        path = os.path.join(self.folder, name)
        return path if FILE_NAME.match(name) and os.path.isfile(path) else None

    def make(self, prepared, wanted=None):
        """Make the sound for what playback.prepare gave; wanted: one of the choices.

        A take without sound, or whose sound can't be made, plays in silence.
        """
        take = prepared["take"]
        with self.making:
            listed = [choice["id"] for choice in self.choices(take)]
            chosen = wanted if wanted in listed else listed[0] if listed else None
            try:
                name = self.unpack(prepared, chosen) if chosen else None
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                self.log("the sound of %s: %s" % (take, error))
                name = None
            self.ready[take] = name
            self.remove(lambda file: file.startswith(take) and file != name)

    def unpack(self, prepared, chosen):
        """The name of the file for this choice, made if it isn't there yet."""
        take, length_s = prepared["take"], prepared["length_s"]
        os.makedirs(self.folder, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder) as working:
            if chosen == MIC:
                source, start_ns = os.path.join(working, "mic.wav"), None
                key = [MIC]
            else:
                source, start_ns = self.mix_of(take, chosen)
                key = [source, os.path.getsize(source), start_ns]
            name = "%s-%s.pcm" % (take, hashlib.sha256(json.dumps(
                key + [prepared["begin_ns"], round(length_s, 4)]).encode()).hexdigest()[:12])
            if self.path(name):
                return name
            if chosen == MIC:                               # at the hub clock's speed (hub_mic.py)
                made = hub_mic.make(self.scratch_dir(take), source, self.ffmpeg)
                if made is None:
                    raise ValueError("no hub mic recording")
                start_ns = made["bounce_start_ns"]
            part = os.path.join(working, "sound")
            subprocess.run(["nice", "-n", "5", self.ffmpeg, "-nostdin", "-v", "error", "-y", "-i", source,
                            "-map", "0:a:0", "-af", placed((start_ns - prepared["begin_ns"]) / NS_PER_SECOND, length_s),
                            "-ac", "2", "-f", "s16le", part], check=True, capture_output=True, timeout=300)
            os.replace(part, os.path.join(self.folder, name))
        return name

    def keep(self, takes):
        """Forget the sound of every other take."""
        with self.making:
            self.ready = {take: name for take, name in self.ready.items() if take in takes}
            self.remove(lambda file: file[:15] not in takes)

    def remove(self, unwanted):
        """Delete our files for which unwanted(name) is true."""
        for name in os.listdir(self.folder) if os.path.isdir(self.folder) else []:
            if FILE_NAME.match(name) and unwanted(name):
                os.remove(os.path.join(self.folder, name))


def placed(start_s, length_s):
    """ffmpeg's filter: the sound starting at this second of the take (below 0: before it), and exactly as long."""
    samples = round(abs(start_s) * RATE)
    move = "adelay=delays=%dS:all=1" if start_s >= 0 else "atrim=start_sample=%d,asetpts=PTS-STARTPTS"
    return "aresample=%d,%s,apad,atrim=end_sample=%d,afade=t=in:d=%g,afade=t=out:st=%.4f:d=%g" % (
        RATE, move % samples, round(length_s * RATE), FADE_S, length_s - FADE_S, FADE_S)
