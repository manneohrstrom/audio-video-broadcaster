"""The sound of what plays on the screens: the audio of the edit, at the place it has there (user, 2027-01-01).

Which feeds have sound is the show's business (feed.py).

The audio is usually an MP3 that starts somewhere in the take. The hub unpacks it once into exactly
what is played: second 0 of the file is second 0 of the round, and it is as long as one round. A
screen then only has to fetch the piece it needs next, at a place it can work out, and play it by
the hub's clock (static/show/js/take-sound.js).

The files are RATE samples a second, stereo, 16 bits, without a header: about 1.5 Mbit/s for a screen
and 100 MB for nine minutes on the hub's SD card, for what is in the playlist only.
Standard library only.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading

RATE = 48000
FADE_S = 0.02                       # at both ends, so that the loop doesn't click
NS_PER_SECOND = 1_000_000_000
FILE_NAME = re.compile(r"^(\d{8}-\d{6})-[0-9a-f]{12}\.pcm$")


class Sound:
    """Makes the files, and knows which one each item of the playlist uses."""

    def __init__(self, folder, log=lambda text: None, ffmpeg="ffmpeg"):
        self.folder, self.log, self.ffmpeg = folder, log, ffmpeg
        self.making = threading.Lock()
        self.ready = {}                                     # item -> file name

    def url(self, item):
        """Where the screens get this item's sound; None while there is none."""
        name = self.ready.get(item)
        return "/media-playback/" + name if name else None

    def path(self, name):
        """The file with this name; None when it isn't one of ours or is gone."""
        path = os.path.join(self.folder, name)
        return path if FILE_NAME.match(name) and os.path.isfile(path) else None

    def make(self, prepared):
        """Make the sound for what playback.prepare gave. When it can't be made, it plays in silence."""
        item, take = prepared["item"], prepared["take"]
        with self.making:
            try:
                self.ready[item] = self.unpack(prepared)
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                self.log("the sound of %s: %s" % (item, error))
                self.ready[item] = None
            self.remove(lambda file: file.startswith(take) and file not in self.ready.values())

    def unpack(self, prepared):
        """The name of the file, made if it isn't there yet."""
        part, length_s, silent_s = prepared["part"], prepared["length_s"], prepared["silent_s"]
        audio = part["audio"]
        name = "%s-%s.pcm" % (prepared["take"], hashlib.sha256(json.dumps(
            [audio, os.path.getsize(audio), part["audio_start_ns"], prepared["begin_ns"], round(silent_s, 4),
             round(length_s, 4)]).encode()).hexdigest()[:12])
        if self.path(name):
            return name
        os.makedirs(self.folder, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder) as working:
            made = os.path.join(working, "sound")
            start_s = (part["audio_start_ns"] - prepared["begin_ns"]) / NS_PER_SECOND
            subprocess.run(["nice", "-n", "5", self.ffmpeg, "-nostdin", "-v", "error", "-y", "-i", audio,
                            "-map", "0:a:0", "-af", placed(start_s, length_s, silent_s),
                            "-ac", "2", "-f", "s16le", made], check=True, capture_output=True, timeout=300)
            os.replace(made, os.path.join(self.folder, name))
        return name

    def keep(self, items):
        """Forget the sound of everything else."""
        with self.making:
            dropped = [name for item, name in self.ready.items() if item not in items]
            self.ready = {item: name for item, name in self.ready.items() if item in items}
            takes = {item[:15] for item in items}
            self.remove(lambda file: file[:15] not in takes or file in dropped and file not in self.ready.values())

    def remove(self, unwanted):
        """Delete our files for which unwanted(name) is true."""
        for name in os.listdir(self.folder) if os.path.isdir(self.folder) else []:
            if FILE_NAME.match(name) and unwanted(name):
                os.remove(os.path.join(self.folder, name))


def placed(start_s, length_s, silent_s=0.0):
    """ffmpeg's filter: the audio starting at this second of the round (below 0: before it), and exactly as long.

    silent_s: nothing is heard before this second.
    """
    samples = round(abs(start_s) * RATE)
    move = "adelay=delays=%dS:all=1" if start_s >= 0 else "atrim=start_sample=%d,asetpts=PTS-STARTPTS"
    return "aresample=%d,%s,apad,atrim=end_sample=%d,afade=t=in:st=%.4f:d=%g,afade=t=out:st=%.4f:d=%g" % (
        RATE, move % samples, round(length_s * RATE), silent_s, FADE_S, length_s - FADE_S, FADE_S)
