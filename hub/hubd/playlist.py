"""The playlist: the edits that play on the screens, one after another, round and round (user, 2026-12-31).

An item is an edit as it is now, or as one of its checkpoints kept it (user, 2027-01-01), so it has
in and out points and its own audio. Items are added and removed in the archive, and put in order in
the show view. One alone loops without a break; between two there are a few seconds with the logo
(playback.LEAD_IN_S). REC and LIVE stop it, and it's started again by hand. The list itself is kept.

An item is known by its name: "<take>/<song>/latest", "<take>/<song>/<checkpoint>", or that with
"/story" for the story's in and out points instead of the video's.

Standard library only.
"""
import json
import os
import re
import threading

from playback import LEAD_S, PlaybackError

ITEM = re.compile(r"^(\d{8}-\d{6})/([a-z0-9][a-z0-9-]{0,40})/(latest|(\d{8}-\d{6}(?:-\d{1,3})?)(/story)?)$")
AT_MOST = 100
READY_BEFORE_S = 25.0           # get the next one ready this long before the end: its sound takes a few seconds
TICK_S = 0.25


def parts_of(item):
    """(take, song, checkpoint or None for the edit as it is now, whether it's the story) of an item's name."""
    match = ITEM.match(item) if isinstance(item, str) else None
    if not match:
        raise ValueError("bad item")
    return match.group(1), match.group(2), match.group(4), bool(match.group(5))


class Playlist:
    """The list, and what plays next."""

    def __init__(self, path, playback, sound, part_of, allowed=lambda: True, log=lambda text: None, spawn=None):
        """playback: playback.Playback. sound: playback_sound.Sound. part_of(item): what playback.prepare needs,
        ValueError when the item is gone. allowed(): is the rig free?"""
        self.path, self.playback, self.sound, self.part_of = path, playback, sound, part_of
        self.allowed, self.log = allowed, log
        self.spawn = spawn or (lambda work: threading.Thread(target=work, daemon=True).start())
        self.lock = threading.RLock()
        self.starting = threading.Lock()
        self.items, self.quality = read(path)
        self.sound.keep(self.items)
        self.message = None                                 # {"item", "why"}: one that was passed over
        self.rounds = 0                                     # of the one that plays, when last looked
        self.next = None                                    # {"item", "prepared", "until"}: getting ready, or ready

    def status(self):
        """For the pages."""
        with self.lock:
            return {"items": list(self.items), "quality": self.quality, "message": self.message}

    def playing(self):
        """The item that plays, or None."""
        return (self.playback.status() or {}).get("item")

    # -- from the pages

    def change(self, wanted):
        """One change: {"add": item}, {"remove": item}, {"order": [items]}, {"quality"},
        {"play": item, or true for the first}, {"stop": true}. ValueError for anything else."""
        if "add" in wanted:
            self.add(wanted["add"])
        elif "remove" in wanted:
            self.remove(wanted["remove"])
        elif "order" in wanted:
            self.reorder(wanted["order"])
        elif "quality" in wanted:
            self.choose_quality(wanted["quality"])
        elif "play" in wanted:
            self.play(wanted["play"])
        elif wanted.get("stop") is True:
            self.playback.stop()
        else:
            raise ValueError("nothing to do")
        return self.status()

    def add(self, item):
        """Put an item at the end; nothing happens when it's there already."""
        parts_of(item)
        with self.lock:
            if item in self.items:
                return
            if len(self.items) >= AT_MOST:
                raise ValueError("the playlist is full")
            self.items.append(item)
            self.save()

    def remove(self, item):
        """Take it out. When it's the one that plays, the next one starts, or it stops when it was the last."""
        with self.lock:
            if item not in self.items:
                return
            follower = self.after(item)
            self.items.remove(item)
            self.save()
        if self.playing() == item:
            if follower == item:
                self.playback.stop()
            else:
                self.play(follower)
        self.sound.keep(self.items)

    def forget(self, take, song=None):
        """A take, or one edit of it, is being deleted."""
        with self.lock:
            gone = [item for item in self.items if item.startswith("/".join(filter(None, (take, song))) + "/")]
        for item in gone:
            self.remove(item)

    def reorder(self, items):
        """The same items in this order. One added meanwhile stays, at the end."""
        with self.lock:
            if not isinstance(items, list) or len(set(map(str, items))) != len(items):
                raise ValueError("bad order")
            place = {item: number for number, item in enumerate(map(str, items))}
            self.items.sort(key=lambda item: place.get(item, len(place)))
            self.save()

    def choose_quality(self, quality):
        """Full or light, for all; what plays goes on from where it is."""
        if quality not in LEAD_S:
            raise ValueError("bad quality")
        playing = self.playback.now_playing
        if playing:
            self.playback.play(self.playback.prepare(playing["part"], quality))
        with self.lock:
            self.quality, self.next = quality, None
            self.save()

    def play(self, item):
        """Start with this item, or with the first (True)."""
        with self.starting:
            if item is True:
                item = self.items[0] if self.items else None
            if item not in self.items:
                raise ValueError("it isn't in the playlist")
            self.message = None
            self.start(self.playback.prepare(self.part_of(item), self.quality))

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
            self.spawn(lambda: self.sound.make(prepared))

    # -- the clockwork

    def run(self, stop):
        """Tick until stop is set."""
        while not stop.wait(TICK_S):
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 - the show goes on
                self.log("playlist: %r" % error)

    def tick(self):
        """Go on to the next item when this one has ended."""
        with self.lock:
            status, rounds = self.playback.status(), self.playback.rounds()
            if not status or rounds is None or set(self.items) <= {status["item"]}:
                self.next, self.rounds = None, rounds or 0  # one alone goes round by itself
                return
            follower, ended = self.after(status["item"]), rounds > self.rounds
            if self.next and (self.next["item"] != follower or rounds > self.next["until"]):
                self.next = None                            # the order has changed, or none could be played: try again
            if not self.next and (ended or status["length_s"] - status["position_s"] <= READY_BEFORE_S):
                self.next = {"item": follower, "prepared": None, "until": float("inf")}
                self.spawn(lambda coming=self.next: self.get_ready(coming))
            prepared = self.next and self.next["prepared"]
        if ended and prepared and self.playing() == status["item"]:
            self.start(prepared, sound_made=True)

    def get_ready(self, coming):
        """Prepare the next item and its sound. One that can't be played is passed over."""
        item, tried = coming["item"], []
        while self.next is coming and item not in tried and item != self.playing():
            try:
                prepared = self.playback.prepare(self.part_of(item), self.quality)
                self.sound.make(prepared)
                self.message = None if not tried else self.message
                coming["prepared"] = prepared
                return
            except ValueError as error:             # a PlaybackError, or the edit or its audio is gone
                self.log("playlist: %s: %s" % (item, error))
                self.message = {"item": item, "why": str(error)}
                tried.append(item)
            item = self.after(item)
        with self.lock:                                     # none: the one that plays goes round once more
            self.rounds = coming["until"] = self.playback.rounds() or 0

    def after(self, item):
        """The item that follows this one; the first after the last."""
        items = list(self.items)
        return items[(items.index(item) + 1) % len(items)] if item in items else items[0]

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
        return ([item for item in saved["items"] if isinstance(item, str) and ITEM.match(item)],
                saved["quality"] if saved["quality"] in LEAD_S else "full")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [], "full"
