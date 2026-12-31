"""The show: which camera the screens show, when it changes, and the look (docs/runbook.md, "Show").

The hub decides, so it doesn't depend on any page being open. The control page (/show/) sends
choices; every screen (/screen) follows state() and fetches one camera's video at a time
(relay.py). A change is announced with the moment it happens, `next`: {"camera", "at"}, far
enough ahead for a screen to connect to that camera first. The auto-cut knows its next camera a
whole shot ahead; a camera picked by hand comes LEAD_S later.

The screens take turns (user, 2026-12-29): each has its own `delay` after that moment. A screen
gets two streams for a second or so around a change, and in turn that is one stream more on the
network at a time, not one more for every screen. With more screens than fit in the shortest
shot, a few change together (turn_delay).

No video in here. Standard library only.
"""
import json
import os
import random
import threading
import time

LEAD_S = 1.2                # a camera's first picture took 0.4-1.0 s through the hub (2026-12-27)
LOST_FOR_S = 3.0            # the camera that's on sends nothing for this long: show another
RESTART_FOR_S = 10.0        # a Pi whose stream restarts gets this long to come back (about 3 s when LIVE starts)
FAILED_FOR_S = 6.0          # a camera that couldn't be fetched is passed over for this long
MESSAGE_FOR_S = 30.0
SCREEN_SEEN_S = 15.0        # a screen asks at least every WAIT_S
WAIT_S = 10.0
TICK_S = 0.25
LOOK_EVERY_S = 1.0          # how often to ask which cameras are on air
SHOT_S = (2, 120)
TURN_S = 1.2                # one screen's turn: connecting to the next camera and letting go of the last
DISSOLVE_TURN_S = 1.6       # it holds on to both for longer
TURNS_WITHIN_S = 6.0        # the last screen follows within this, however long the shots

SETTINGS = {"auto": True, "black": False, "dissolve": False, "shortest": 8, "longest": 20, "left_out": [],
            "look": {"filter": "normal", "strength": 1.0, "effects": {}}}


class Show:
    """Which camera the screens show, the cutting and the look."""

    def __init__(self, path, list_cameras, received=lambda camera: None, clock=time.time, rng=None):
        """list_cameras(): [{"id", "name", "on_air", "starting"}]. received(camera): bytes so far, or None."""
        self.path, self.list_cameras, self.received = path, list_cameras, received
        self.clock, self.rng = clock, rng or random.Random()
        self.changed = threading.Condition(threading.RLock())
        self.version = int(clock() * 1000)              # a restarted hubd never repeats one
        self.settings = dict(SETTINGS, **read_settings(path))
        self.cameras = []                               # on air now or earlier in this LIVE, in the order they came
        self.program = None
        self.next = None
        self.since = 0.0                                # when `program` came on: the moment that was announced
        self.last_shown = {}
        self.failed_at = {}
        self.lost_since = None
        self.flow = (None, None, 0.0)                   # the camera that's on, its bytes, when they last grew
        self.message, self.message_at = "", 0.0
        self.screens = {}
        self.screen_count = 0
        self.looked_at = float("-inf")

    # -- what the pages see

    def state(self):
        """Everything the show view and the screens need to know."""
        with self.changed:
            return dict(self.settings, version=self.version, now=self.clock(), program=self.program, since=self.since,
                        next=self.next,
                        cameras=[dict(camera, picture=self.usable(camera["id"])) for camera in self.cameras],
                        live=self.is_live(), message=self.message, screens=self.screen_count)

    def wait(self, version, screen=None, timeout=WAIT_S):
        """state(), as soon as it differs from the version the page has."""
        with self.changed:
            self.saw(screen)
            self.changed.wait_for(lambda: self.version != version, timeout)
            self.saw(screen)
            return dict(self.state(), delay=self.delay(screen)) if screen else self.state()

    def delay(self, screen):
        """How long after a change this screen follows. The one opened first goes first."""
        order = list(self.screens)
        within = min(TURNS_WITHIN_S, self.settings["shortest"]) if self.settings["auto"] else TURNS_WITHIN_S
        return turn_delay(order.index(screen), len(order), within,
                          DISSOLVE_TURN_S if self.settings["dissolve"] else TURN_S)

    def saw(self, screen):
        """A screen has just asked: remember that it is there."""
        if screen:
            self.screens[screen] = self.clock()

    def announce(self):
        """Tell everyone waiting that something changed (called with the lock held)."""
        self.version += 1
        self.changed.notify_all()

    # -- choices

    def change(self, wanted):
        """From the control page: {"camera": id} and/or any of SETTINGS."""
        checked = check_settings({key: value for key, value in wanted.items() if key != "camera"})
        with self.changed:
            now = self.clock()
            if "camera" in wanted:
                if wanted["camera"] not in [camera["id"] for camera in self.cameras]:
                    raise ValueError("no such camera on air")
                checked["auto"] = False                 # by hand from here on
            self.settings.update(checked)
            if "camera" in wanted:
                self.message = ""
                self.next = None if wanted["camera"] == self.program else {"camera": wanted["camera"],
                                                                           "at": now + LEAD_S}
            elif "auto" in checked or (self.settings["auto"] and {"black", "shortest", "longest"} & set(checked)):
                self.plan(now)
            elif self.settings["auto"] and self.next and self.next["camera"] in self.settings["left_out"]:
                self.plan(now, at=self.next["at"])
            if checked:
                write_settings(self.path, self.settings)
            self.announce()
            return self.state()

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
            program = self.program
            # asked without the lock: it can take a while
            bytes_so_far = self.received(program) if program else None
            with self.changed:
                self.look_around(listed, program, bytes_so_far, now)
        with self.changed:
            if self.next and now >= self.next["at"]:
                self.show(self.next["camera"], now, self.next["at"])
            self.replace_lost(now)

    def look_around(self, listed, program, bytes_so_far, now):
        """Bring the list of cameras and what works up to date (called with the lock held)."""
        before = (self.state()["cameras"], self.screen_count, self.message)
        known = {camera["id"]: camera for camera in self.cameras}
        for camera in listed:
            seen = {"id": camera["id"], "name": camera["name"] or camera["id"], "on_air": camera["on_air"],
                    "starting": camera["starting"]}
            if camera["id"] in known:
                known[camera["id"]].update(seen)
            elif camera["on_air"]:
                self.cameras.append(seen)
        if program != self.flow[0] or bytes_so_far not in (None, self.flow[1]):
            self.flow = (program, bytes_so_far, now)
            if bytes_so_far is not None:
                self.failed_at.pop(program, None)       # it sends (again)
        elif bytes_so_far is not None and now - self.flow[2] >= LOST_FOR_S:
            self.failed_at[program] = now               # connected, but nothing comes
        self.screens = {screen: seen for screen, seen in self.screens.items() if now - seen < SCREEN_SEEN_S}
        self.screen_count = len(self.screens)
        if self.message and now - self.message_at > MESSAGE_FOR_S:
            self.message = ""
        if (self.state()["cameras"], self.screen_count, self.message) != before:
            self.announce()

    def show(self, camera, now, at=None):
        """Put this camera on the screens (called with the lock held)."""
        self.program, self.since, self.lost_since = camera, at or now, None
        self.last_shown[camera] = now
        self.plan(now)
        self.announce()

    def plan(self, now, at=None):
        """The auto-cut's next change, if there is one. Waits while the screens are black."""
        self.next = None
        if not (self.settings["auto"] and self.program) or self.settings["black"]:
            return
        camera = next_camera(self.taking_part(), self.program, self.last_shown, self.rng)
        if camera:
            shot = self.rng.uniform(*sorted((self.settings["shortest"], self.settings["longest"])))
            self.next = {"camera": camera, "at": max(at or now + shot, now + LEAD_S)}

    def replace_lost(self, now):
        """Change to another camera when the one showing is gone; start over when LIVE has ended."""
        if not self.is_live():                          # LIVE ended: black, and ready for the next one
            if self.cameras and self.gone_for(LOST_FOR_S, now):
                self.cameras, self.program, self.next, self.message = [], None, None, ""
                self.settings["black"] = False
                write_settings(self.path, self.settings)
                self.announce()
            return
        usable = [camera["id"] for camera in self.cameras if self.usable(camera["id"])]
        if self.program is None:
            if usable:
                self.show(next((camera for camera in usable if camera not in self.settings["left_out"]), usable[0]),
                          now)
        elif self.usable(self.program):
            self.lost_since = None
            if self.next and not self.usable(self.next["camera"]) and self.settings["auto"]:
                self.plan(now, at=self.next["at"])      # the next one went away: another, at the same moment
                self.announce()
            elif not self.next and self.settings["auto"] and not self.settings["black"]:
                self.plan(now)                          # a second camera came
                if self.next:
                    self.announce()
        elif not self.next or not self.usable(self.next["camera"]) or self.next["at"] > now + LEAD_S:
            starting = any(camera["starting"] for camera in self.cameras if camera["id"] == self.program)
            wait = RESTART_FOR_S if starting else LOST_FOR_S
            if program_failed(self.failed_at, self.program, now) and self.flow[0] == self.program:
                self.lost_since = min(self.lost_since or now, self.flow[2])      # it was lost before anyone noticed
            other = next_camera(self.taking_part() or usable, self.program, self.last_shown, self.rng)
            if other and self.gone_for(wait, now):
                names = {camera["id"]: camera["name"] for camera in self.cameras}
                self.message, self.message_at = (
                    "%s lost its picture, so %s is on." % (names[self.program], names[other]), now)
                self.next = {"camera": other, "at": now + LEAD_S}
                self.announce()

    def gone_for(self, seconds, now):
        """Has the camera showing been gone for this long? Starts counting at the first call."""
        if self.lost_since is None:
            self.lost_since = now
        return now - self.lost_since >= seconds

    def is_live(self):
        """Is any camera on air or on its way?"""
        return any(camera["on_air"] or camera["starting"] for camera in self.cameras)

    def usable(self, camera):
        """Is the camera on air, and has it not just failed?"""
        return any(c["id"] == camera and c["on_air"] for c in self.cameras) \
            and not program_failed(self.failed_at, camera, self.clock())

    def taking_part(self):
        """The cameras the auto-cut may pick: usable and not left out by the user."""
        return [camera["id"] for camera in self.cameras
                if camera["id"] not in self.settings["left_out"] and self.usable(camera["id"])]


def program_failed(failed_at, camera, now):
    """Did this camera's picture fail so recently that it shouldn't be tried yet?"""
    return now - failed_at.get(camera, float("-inf")) < FAILED_FOR_S


def turn_delay(place, screens, within, turn):
    """Seconds after a change for the screen at this place (0, 1, ...).

    One by one, or evenly in groups when that many turns don't fit in `within`.
    """
    turns = max(1, min(screens, int(within / turn + 1e-6)))
    return round(place * turns // screens * turn, 3)


def next_camera(candidates, showing, last_shown, rng):
    """The camera to cut to, or None when there is no other.

    One of the candidates, not the one showing, and rather one that hasn't been on for a while: with
    two or more others, the one just left doesn't come straight back. None: no other.
    """
    others = sorted((camera for camera in candidates if camera != showing),
                    key=lambda camera: last_shown.get(camera, 0))
    return rng.choice(others[:-(-len(others) * 3 // 5)]) if others else None


# -- settings

def check_settings(wanted):
    """The settings in `wanted`, checked; ValueError for anything else."""
    checked = {}
    for key, value in wanted.items():
        if key in ("auto", "black", "dissolve"):
            good = isinstance(value, bool)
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
    """The saved settings, checked; {} when they can't be read."""
    try:
        with open(path) as f:
            return check_settings(json.load(f))
    except (OSError, ValueError, AttributeError):
        return {}


def write_settings(path, settings):
    """Save the settings in one step."""
    with open(path + ".tmp", "w") as f:
        json.dump(settings, f)
    os.replace(path + ".tmp", path)
