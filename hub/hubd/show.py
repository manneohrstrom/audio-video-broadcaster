"""The show: what the screens in the room show, and the look (docs/runbook.md, "Show").

There are five feeds (user, 2026-12-31), each on auto-cut or fixed to one camera (feed.py), and
every screen (/screen) is on one of them. The look, black and how to change camera (cut or
dissolve) are the same for all.

The hub decides, so it doesn't depend on any page being open. The show view sends choices; every
screen follows its feed and fetches one camera's video at a time (relay.py). A change is
announced with the moment it happens, `next`: {"camera", "at"}, far enough ahead for a screen to
connect to that camera first. The auto-cut knows its next camera a whole shot ahead; a camera
picked by hand comes lead() later.

The screens of a feed take turns (user, 2026-12-29): each has its own `delay` after that moment.
A screen gets two streams for a second or so around a change, and in turn that is one stream more
on the network at a time, not one more for every screen. With more screens than fit in the
shortest shot, a few change together (feed.turn_delay). The feeds' auto-cuts also keep out of
each other's way.

The cameras are LIVE's, or the recordings of a take being played (playback.py): the show doesn't
know the difference. No video in here. Standard library only.
"""
import json
import os
import random
import threading
import time

from feed import LEAD_S, LOST_FOR_S, SETTINGS as FEED_SETTINGS, Feed

FEEDS = 5
FAILED_FOR_S = 6.0          # a camera that couldn't be fetched is passed over for this long
MESSAGE_FOR_S = 30.0
SCREEN_SEEN_S = 15.0        # a screen asks at least every WAIT_S
WAIT_S = 10.0
TICK_S = 0.25
LOOK_EVERY_S = 1.0          # how often to ask which cameras are on air
SHOT_S = (2, 120)
SOUND_MS = (-500, 1000)

SETTINGS = {"black": False, "dissolve": False, "look": {"filter": "normal", "strength": 1.0, "effects": {}}}


class Show:
    """The five feeds, the screens on them, and what they share."""

    def __init__(self, path, list_cameras, received=lambda camera: None, clock=time.time, rng=None,
                 lead=lambda: LEAD_S, sound=lambda: None):
        """Where it gets everything from.

        list_cameras(): [{"id", "name", "on_air", "starting"}]. received(camera): bytes so far, or
        None. lead(): how long before a change a screen has to connect to the next camera.
        sound(): what a screen needs to play the sound of a take (playback.sound_now), or None.
        """
        self.path, self.list_cameras, self.received, self.lead = path, list_cameras, received, lead
        self.sound, self.told_sound = sound, None
        self.clock, self.rng = clock, rng or random.Random()
        self.changed = threading.Condition(threading.RLock())
        self.version = int(clock() * 1000)              # a restarted hubd never repeats one
        self.settings, feeds = read_settings(path)
        self.cameras = []                               # on air now or earlier in this LIVE, in the order they came
        self.on_air_since = {}
        self.failed_at = {}
        self.lost_since = None
        self.message, self.message_at = "", 0.0
        self.screens = {}         # id -> {"feed", "device", "sound_ms", "seen"}, the one opened first in front
        self.feeds = [Feed(self, number, feeds[number - 1]) for number in range(1, FEEDS + 1)]
        self.looked_at = float("-inf")

    # -- what the pages see

    def shared_state(self):
        """What the show view and every screen need to know."""
        return dict(self.settings, version=self.version, now=self.clock(), lead=self.lead())

    def state(self):
        """Everything the show view needs to know."""
        with self.changed:
            return dict(self.shared_state(), feeds=[feed.state() for feed in self.feeds],
                        cameras=[dict(camera, picture=self.usable(camera["id"])) for camera in self.cameras],
                        live=self.is_live(), message=self.message,
                        screens=[{"id": screen, **{key: seen[key] for key in ("feed", "device", "sound_ms")}}
                                 for screen, seen in self.screens.items()])

    def screen_state(self, screen):
        """What one screen needs to know: its feed, and when its turn is."""
        with self.changed:
            seen = self.screens[screen]
            feed = self.feed(seen["feed"])
            return dict(self.shared_state(), feed=feed.number, program=feed.program, since=feed.since, next=feed.next,
                        delay=feed.delay(screen), sound=self.sound() if feed.settings["sound"] else None,
                        sound_ms=seen["sound_ms"])

    def wait(self, version, screen=None, timeout=WAIT_S, feed=None, device=None, sound_ms=0):
        """The state for this page, as soon as it differs from the version the page has.

        feed, sound_ms: what a screen had before, for a screen the hub doesn't know (it was just
        opened, or hubd has restarted).
        """
        with self.changed:
            self.saw(screen, feed, device, sound_ms)
            self.changed.wait_for(lambda: self.version != version, timeout)
            self.saw(screen, feed, device, sound_ms)
            return self.screen_state(screen) if screen else self.state()

    def saw(self, screen, feed=None, device=None, sound_ms=0):
        """A screen has just asked: remember that it is there."""
        if not screen:
            return
        known = self.screens.get(screen)
        if known:
            known["seen"] = self.clock()
        else:
            self.screens[screen] = {"feed": feed if feed in range(1, FEEDS + 1) else 1, "device": device or "screen",
                                    "sound_ms": sound_ms if is_number(sound_ms, *SOUND_MS) else 0, "seen": self.clock()}
            self.announce()

    def announce(self):
        """Tell everyone waiting that something changed (called with the lock held)."""
        self.version += 1
        self.changed.notify_all()

    def feed(self, number):
        """The feed with this number; ValueError when there is none."""
        if isinstance(number, bool) or number not in range(1, FEEDS + 1):
            raise ValueError("no such feed")
        return self.feeds[number - 1]

    # -- choices

    def change(self, wanted):
        """From the show view. Three kinds:

        {"screen": id, "feed": number}: put a screen on a feed, and/or "sound_ms": how much later
        (below 0: earlier) its sound is, for a TV or speaker with a delay of its own. {"feed": number, ...}: a feed's
        "camera" (go there and stay) and/or any of feed.SETTINGS; no "feed" means the first one.
        Any of SETTINGS: for all feeds.
        """
        with self.changed:
            now = self.clock()
            feed = self.feed(wanted.get("feed", 1))
            if "screen" in wanted:
                if wanted["screen"] not in self.screens:
                    raise ValueError("that screen isn't open any more")
                screen = self.screens[wanted["screen"]]
                if not is_number(wanted.get("sound_ms", 0), *SOUND_MS):
                    raise ValueError("bad sound_ms")
                screen["sound_ms"] = wanted.get("sound_ms", screen["sound_ms"])
                if "feed" in wanted:
                    screen["feed"] = feed.number
                self.announce()
                return self.state()
            checked = check_settings({key: value for key, value in wanted.items() if key != "feed"})
            if "camera" in checked and checked["camera"] not in [camera["id"] for camera in self.cameras]:
                raise ValueError("no such camera on air")
            shared = {key: value for key, value in checked.items() if key in SETTINGS}
            own = {key: value for key, value in checked.items() if key not in SETTINGS}
            self.settings.update(shared)
            if "camera" in own:
                self.message = ""
            if own:
                feed.change(own, now)
            if "black" in shared:
                for one in self.feeds:
                    if one.settings["auto"]:
                        one.plan(now)
            if checked:
                self.save()
            self.announce()
            return self.state()

    def save(self):
        """Keep the settings for the next show."""
        write_settings(self.path, dict(self.settings, feeds=[feed.settings for feed in self.feeds]))

    def failed(self, camera):
        """The hub couldn't get this camera's video for a screen."""
        with self.changed:
            self.failed_at[camera] = self.clock()

    def fetched(self, camera):
        """A screen got this camera's video."""
        with self.changed:
            self.failed_at.pop(camera, None)

    # -- the clockwork

    def run(self, stop, log=lambda text: None):
        """Tick until stop is set."""
        while not stop.wait(TICK_S):
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 - the show goes on
                log("show: %r" % error)

    def tick(self):
        """Look at the cameras now and then, and make the changes that are due."""
        now = self.clock()
        if now - self.looked_at >= LOOK_EVERY_S:
            self.looked_at = now
            listed = self.list_cameras()
            # asked without the lock: it can take a while
            received = {program: self.received(program) for program in {feed.program for feed in self.feeds} if program}
            with self.changed:
                self.look_around(listed, received, now)
        with self.changed:
            if not self.is_live():
                self.end(now)
                return
            self.lost_since = None
            for feed in self.feeds:
                feed.tick(now)

    def look_around(self, listed, received, now):
        """Bring the list of cameras and what works up to date (called with the lock held)."""
        before = self.news()
        known = {camera["id"]: camera for camera in self.cameras}
        for gone in set(known) - {camera["id"] for camera in listed}:      # a phone of the take that was playing
            known[gone].update(on_air=False, starting=False)
            self.on_air_since.pop(gone, None)
        for camera in listed:
            seen = {"id": camera["id"], "name": camera["name"] or camera["id"], "on_air": camera["on_air"],
                    "starting": camera["starting"]}
            if camera["id"] in known:
                known[camera["id"]].update(seen)
            elif camera["on_air"]:
                self.cameras.append(seen)
            if not camera["on_air"]:
                self.on_air_since.pop(camera["id"], None)
            else:
                self.on_air_since.setdefault(camera["id"], now)
        for feed in self.feeds:
            if feed.program in received:
                feed.watch_flow(received[feed.program], now)
        self.screens = {screen: seen for screen, seen in self.screens.items() if now - seen["seen"] < SCREEN_SEEN_S}
        if self.message and now - self.message_at > MESSAGE_FOR_S:
            self.message = ""
        sound = self.sound()
        if self.news() != before or sound != self.told_sound:
            self.told_sound = sound
            self.announce()

    def news(self):
        """What the pages want to hear about when it changes, besides the feeds."""
        state = self.state()
        return [dict(camera) for camera in state["cameras"]], state["screens"], state["message"]

    def end(self, now):
        """LIVE has ended: black, and ready for the next one (called with the lock held)."""
        if self.lost_since is None:
            self.lost_since = now
        if self.cameras and now - self.lost_since >= LOST_FOR_S:
            self.cameras, self.message = [], ""
            self.on_air_since = {}
            self.settings["black"] = False
            for feed in self.feeds:
                feed.start_over()
            self.save()
            self.announce()

    def start_over(self):
        """Other pictures come (a take starts to play): nothing is on until the cameras are listed again."""
        with self.changed:
            self.cameras, self.on_air_since, self.failed_at, self.message = [], {}, {}, ""
            self.looked_at = self.clock()
            for feed in self.feeds:
                feed.start_over()
            self.announce()

    def say_lost(self, feed, other, now):
        """Say which camera went away, if anyone watches that feed (or nobody watches any)."""
        if feed.screens() or feed.number == 1 and not self.screens:
            names = {camera["id"]: camera["name"] for camera in self.cameras}
            self.message, self.message_at = (
                "%s lost its picture, so %s is on in feed %d." % (names[feed.program], names[other], feed.number), now)

    def is_live(self):
        """Is any camera on air or on its way?"""
        return any(camera["on_air"] or camera["starting"] for camera in self.cameras)

    def usable(self, camera):
        """Is the camera on air, and has it not just failed?"""
        return any(c["id"] == camera and c["on_air"] for c in self.cameras) and not self.has_failed(camera, self.clock())

    def has_failed(self, camera, now):
        """Did this camera's picture fail so recently that it shouldn't be tried yet?"""
        return now - self.failed_at.get(camera, float("-inf")) < FAILED_FOR_S


# -- settings

def check_settings(wanted):
    """The settings in `wanted`, checked; ValueError for anything else."""
    checked = {}
    for key, value in wanted.items():
        if key in ("auto", "black", "dissolve", "sound"):
            good = isinstance(value, bool)
        elif key == "camera":
            good = isinstance(value, str) and len(value) <= 40
        elif key in ("shortest", "longest"):
            good = is_number(value, *SHOT_S)
        elif key == "left_out":
            good = isinstance(value, list) and len(value) <= 50 and all(isinstance(c, str) and len(c) <= 40
                                                                        for c in value)
        elif key == "look":
            good = is_look(value)
        else:
            good = False
        if not good:
            raise ValueError("bad %s" % str(key)[:40])
        checked[key] = value
    return checked


def is_number(value, low, high):
    """Is it a number from low to high (True and False aren't)?"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def is_look(value):
    """Is it a look the screens can draw: a filter, its strength, and effects with theirs?"""
    return (isinstance(value, dict) and set(value) == {"filter", "strength", "effects"}
            and isinstance(value["filter"], str) and len(value["filter"]) <= 80 and is_number(value["strength"], 0, 1)
            and isinstance(value["effects"], dict) and len(value["effects"]) <= 50
            and all(len(name) <= 40 and is_number(strength, 0, 1) for name, strength in value["effects"].items()))


def read_settings(path):
    """(the shared settings, [each feed's]), checked; the defaults for what can't be read.

    Before there were feeds, one list held everything: its cutting is the first feed's now.
    """
    shared, feeds = dict(SETTINGS), [{} for _ in range(FEEDS)]
    try:
        with open(path) as f:
            saved = json.load(f)
        listed = saved.pop("feeds", None) or [{key: saved.pop(key) for key in list(saved) if key in FEED_SETTINGS}]
        shared.update(check_settings(saved))
        for number, settings in enumerate(listed[:FEEDS]):
            feeds[number] = check_settings({key: value for key, value in settings.items() if value is not None})
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return shared, feeds


def write_settings(path, settings):
    """Save the settings in one step."""
    with open(path + ".tmp", "w") as f:
        json.dump(settings, f)
    os.replace(path + ".tmp", path)
