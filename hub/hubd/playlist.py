"""The playlist: the takes that play on the screens, one after another, round and round (user, 2026-12-31).

Takes are added and removed in the archive, and put in order in the show view. One take alone loops
without a break; between two there are a few seconds with the logo (playback.LEAD_IN_S). REC and LIVE
stop it, and it's started again by hand. The list itself is kept.

Standard library only.
"""
import json
import os
import re
import threading

from playback import LEAD_S, PlaybackError

TAKE = re.compile(r"^\d{8}-\d{6}$")
AT_MOST = 100
READY_BEFORE_S = 25.0           # get the next take ready this long before the end: its sound takes a few seconds
TICK_S = 0.25


class Playlist:
    """The list, and what plays next."""

    def __init__(self, path, playback, sound, allowed=lambda: True, log=lambda text: None, spawn=None):
        """playback: playback.Playback. sound: playback_sound.Sound. allowed(): is the rig free?"""
        self.path, self.playback, self.sound, self.allowed, self.log = path, playback, sound, allowed, log
        self.spawn = spawn or (lambda work: threading.Thread(target=work, daemon=True).start())
        self.lock = threading.RLock()
        self.starting = threading.Lock()
        self.items, self.quality = read(path)               # [{"take", "sound"}]
        self.sound.keep(self.takes())
        self.message = None                                 # {"take", "why"}: one that was passed over
        self.rounds = 0                                     # of the take that plays, when last looked
        self.next = None                                    # {"take", "prepared", "until"}: getting ready, or ready

    def status(self):
        """For the pages."""
        with self.lock:
            return {"items": [dict(item, sounds=self.sound.choices(item["take"])) for item in self.items],
                    "quality": self.quality, "message": self.message}

    def takes(self):
        """The takes in the list, in order."""
        with self.lock:
            return [item["take"] for item in self.items]

    def playing(self):
        """The take that plays, or None."""
        return (self.playback.status() or {}).get("take")

    # -- from the pages

    def change(self, wanted):
        """One change: {"add": take}, {"remove": take}, {"order": [takes]}, {"take", "sound"}, {"quality"},
        {"play": take, or true for the first}, {"stop": true}. ValueError for anything else."""
        if "add" in wanted:
            self.add(wanted["add"])
        elif "remove" in wanted:
            self.remove(wanted["remove"])
        elif "order" in wanted:
            self.reorder(wanted["order"])
        elif "sound" in wanted:
            self.choose_sound(wanted.get("take"), wanted["sound"])
        elif "quality" in wanted:
            self.choose_quality(wanted["quality"])
        elif "play" in wanted:
            self.play(wanted["play"])
        elif wanted.get("stop") is True:
            self.playback.stop()
        else:
            raise ValueError("nothing to do")
        return self.status()

    def add(self, take):
        """Put a take at the end; nothing happens when it's there already."""
        if not isinstance(take, str) or not TAKE.match(take):
            raise ValueError("bad take")
        with self.lock:
            if take in self.takes():
                return
            if len(self.items) >= AT_MOST:
                raise ValueError("the playlist is full")
            self.items.append({"take": take, "sound": None})
            self.save()

    def remove(self, take):
        """Take it out. When it's the one that plays, the next one starts, or it stops when it was the last."""
        with self.lock:
            takes = self.takes()
            if take not in takes:
                return
            follower = self.after(take)
            self.items.pop(takes.index(take))
            self.save()
        if self.playing() == take:
            if follower == take:
                self.playback.stop()
            else:
                self.play(follower)
        self.sound.keep(self.takes())

    def reorder(self, takes):
        """The same takes in this order. One added meanwhile stays, at the end."""
        with self.lock:
            if not isinstance(takes, list) or len(set(map(str, takes))) != len(takes):
                raise ValueError("bad order")
            place = {take: number for number, take in enumerate(map(str, takes))}
            self.items.sort(key=lambda item: place.get(item["take"], len(place)))
            self.save()

    def choose_sound(self, take, sound):
        """Which mix a take plays, one of its choices; heard at once when it's playing."""
        with self.lock:
            item = next((item for item in self.items if item["take"] == take), None)
            if item is None or sound not in [choice["id"] for choice in self.sound.choices(take)]:
                raise ValueError("no such sound")
            item["sound"] = sound
            self.next = None
            self.save()
        prepared = self.playback.now_playing
        if prepared and prepared["take"] == take:
            self.sound.make(prepared, sound)

    def choose_quality(self, quality):
        """Full or light, for all; what plays goes on from where it is."""
        if quality not in LEAD_S:
            raise ValueError("bad quality")
        playing = self.playing()
        if playing:
            self.playback.play(self.playback.prepare(playing, quality))
        with self.lock:
            self.quality, self.next = quality, None
            self.save()

    def play(self, take):
        """Start with this take, or with the first (True)."""
        with self.starting:
            takes = self.takes()
            if take is True:
                take = takes[0] if takes else None
            if take not in takes:
                raise ValueError("it isn't in the playlist")
            self.message = None
            self.start(self.playback.prepare(take, self.quality))

    def start(self, prepared, sound_made=False):
        """Play what is prepared; its sound follows as soon as it's made."""
        busy = "not while a take or live session is running"
        if not self.allowed():
            raise PlaybackError(busy)
        with self.lock:
            self.playback.play(prepared)
            self.rounds, self.next = 0, None
        if not self.allowed():                              # REC or LIVE was pressed meanwhile
            self.playback.stop()
            raise PlaybackError(busy)
        if not sound_made:
            self.spawn(lambda: self.sound.make(prepared, self.sound_of(prepared["take"])))

    def sound_of(self, take):
        """The user's choice for this take, or None."""
        with self.lock:
            return next((item["sound"] for item in self.items if item["take"] == take), None)

    # -- the clockwork

    def run(self, stop):
        """Tick until stop is set."""
        while not stop.wait(TICK_S):
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 - the show goes on
                self.log("playlist: %r" % error)

    def tick(self):
        """Go on to the next take when this one has ended."""
        with self.lock:
            status, rounds = self.playback.status(), self.playback.rounds()
            if not status or rounds is None or set(self.takes()) <= {status["take"]}:
                self.next, self.rounds = None, rounds or 0  # one alone goes round by itself
                return
            follower, ended = self.after(status["take"]), rounds > self.rounds
            if self.next and (self.next["take"] != follower or rounds > self.next["until"]):
                self.next = None                            # the order has changed, or none could be played: try again
            if not self.next and (ended or status["length_s"] - status["position_s"] <= READY_BEFORE_S):
                self.next = {"take": follower, "prepared": None, "until": float("inf")}
                self.spawn(lambda coming=self.next: self.get_ready(coming))
            prepared = self.next and self.next["prepared"]
        if ended and prepared and self.playing() == status["take"]:
            self.start(prepared, sound_made=True)

    def get_ready(self, coming):
        """Prepare the next take and its sound. One that can't be played is passed over."""
        take, tried = coming["take"], []
        while self.next is coming and take not in tried and take != self.playing():
            try:
                prepared = self.playback.prepare(take, self.quality)
                self.sound.make(prepared, self.sound_of(take))
                self.message = None if not tried else self.message
                coming["prepared"] = prepared
                return
            except PlaybackError as error:
                self.log("playlist: %s: %s" % (take, error))
                self.message = {"take": take, "why": str(error)}
                tried.append(take)
            take = self.after(take)
        with self.lock:                                     # none: the one that plays goes round once more
            self.rounds = coming["until"] = self.playback.rounds() or 0

    def after(self, take):
        """The take that follows this one; the first after the last."""
        takes = self.takes()
        if take not in takes:
            return takes[0]
        return takes[(takes.index(take) + 1) % len(takes)]

    # -- kept

    def save(self):
        """Keep the list for after a restart (called with the lock held)."""
        with open(self.path + ".tmp", "w") as f:
            json.dump({"items": self.items, "quality": self.quality}, f)
        os.replace(self.path + ".tmp", self.path)


def read(path):
    """(the items, the quality) as saved; an empty list when it can't be read."""
    try:
        with open(path) as f:
            saved = json.load(f)
        items = [{"take": item["take"], "sound": item.get("sound")} for item in saved["items"]
                 if TAKE.match(item["take"])]
        return items, saved["quality"] if saved["quality"] in LEAD_S else "full"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [], "full"
