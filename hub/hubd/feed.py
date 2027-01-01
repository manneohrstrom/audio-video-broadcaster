"""One feed of the show: which camera it is on, and when it changes (show.py has the five of them).

Each has its own look, which its screens draw (user, 2027-01-01). A feed is either on auto-cut, with
its own cameras and shot lengths, or fixed to one camera (settings "camera"). A fixed camera that
goes away is replaced, and comes back on by itself once it has been off air and is sending again.

Every method is called with the show's lock held. Standard library only.
"""
LEAD_S = 1.2                # a camera's first picture took 0.4-1.0 s through the hub (2026-12-27)
LOST_FOR_S = 3.0            # the camera that's on sends nothing for this long: show another
RESTART_FOR_S = 10.0        # a Pi whose stream restarts gets this long to come back (about 3 s when LIVE starts)
RETURN_AFTER_S = 3.0        # a fixed camera has been back on air for this long: show it again
TURN_S = 1.2                # one screen's turn: connecting to the next camera and letting go of the last
DISSOLVE_TURN_S = 1.6       # it holds on to both for longer
TURNS_WITHIN_S = 6.0        # the last screen follows within this, however long the shots
MOMENTS_TRIED = 12          # looking for a moment when no other feed changes

SETTINGS = {"name": "", "auto": True, "camera": None, "shortest": 8, "longest": 20, "left_out": [], "dissolve": False,
            "sound": False,      # of an edit that plays; LIVE has none
            "look": {"filter": "normal", "strength": 1.0, "effects": {}}}


class Feed:
    """One feed's settings and clockwork.

    show: the Show, for the cameras and the screens.
    """

    def __init__(self, show, number, settings):
        self.show, self.number, self.settings = show, number, dict(SETTINGS, **settings)
        self.program = None
        self.next = None                                # {"camera", "at"}
        self.since = 0.0                                # when `program` came on: the moment that was announced
        self.last_shown = {}
        self.lost_since = None
        self.replaced_at = 0.0                          # when another camera came on instead of the fixed one
        self.flow = (None, None, 0.0)                   # the camera that's on, its bytes, when they last grew

    def state(self):
        """What the show view needs to know of it."""
        return dict(self.settings, number=self.number, program=self.program, since=self.since, next=self.next,
                    behind=self.behind())

    def behind(self):
        """The camera seen in the dark parts of the one that's on, with the colour key: the one before it.

        None without that effect: a screen fetches only what it shows, and this is a second stream.
        """
        if not (self.program and self.settings["look"]["effects"].get("key")):
            return None
        others = [camera for camera in self.taking_part() if camera != self.program]
        return max(others, key=lambda camera: self.last_shown.get(camera, 0), default=None)      # the first, if none has been on

    def label(self):
        """What people call it."""
        return self.settings["name"] or "feed %d" % self.number

    # -- its screens take turns

    def screens(self):
        """The ids of the screens that are open on this feed, the one known longest in front."""
        return [screen for screen, seen in self.show.screens.items()
                if seen["feed"] == self.number and self.show.is_open(screen)]

    def delay(self, screen):
        """How long after a change this screen follows."""
        order = self.screens()
        if screen not in order:
            return 0
        within = min(TURNS_WITHIN_S, self.settings["shortest"]) if self.settings["auto"] else TURNS_WITHIN_S
        turn = max(DISSOLVE_TURN_S if self.settings["dissolve"] else TURN_S, self.show.lead())
        return turn_delay(order.index(screen), len(order), within, turn)

    def changing(self, at):
        """(from, to): when its screens fetch two cameras for a change at this moment."""
        order = self.screens()
        return at - self.show.lead(), at + (self.delay(order[-1]) if order else 0) + DISSOLVE_TURN_S

    # -- choices

    def change(self, wanted, now):
        """New settings, checked; "camera": the one to go to and stay on."""
        self.settings.update(wanted)
        if "camera" in wanted:
            self.settings["auto"] = False               # by hand from here on
            self.next = None if wanted["camera"] == self.program else {"camera": wanted["camera"],
                                                                       "at": now + self.show.lead()}
        elif "auto" in wanted:
            self.settings["camera"] = None if wanted["auto"] else self.program
            self.plan(now)
        elif self.settings["auto"] and {"shortest", "longest"} & set(wanted):
            self.plan(now)
        elif self.settings["auto"] and self.next and self.next["camera"] in self.settings["left_out"]:
            self.plan(now, at=self.next["at"])

    # -- the clockwork

    def tick(self, now):
        """Make the changes that are due."""
        if self.next and now >= self.next["at"]:
            self.put_on(self.next["camera"], now, self.next["at"])
        self.replace_lost(now)

    def watch_flow(self, bytes_so_far, now):
        """Does the camera that's on still send? bytes_so_far: None while nobody fetches it."""
        if self.program != self.flow[0] or bytes_so_far not in (None, self.flow[1]):
            self.flow = (self.program, bytes_so_far, now)
            if bytes_so_far is not None:
                self.show.failed_at.pop(self.program, None)       # it sends (again)
        elif bytes_so_far is not None and now - self.flow[2] >= LOST_FOR_S:
            self.show.failed_at[self.program] = now               # connected, but nothing comes

    def put_on(self, camera, now, at=None):
        """Put this camera on."""
        if camera != self.settings["camera"]:
            self.replaced_at = now
        self.program, self.since, self.lost_since = camera, at or now, None
        self.last_shown[camera] = now
        self.plan(now)
        self.show.announce()

    def plan(self, now, at=None):
        """The auto-cut's next change, if there is one."""
        self.next = None
        if not (self.settings["auto"] and self.program):
            return
        camera = next_camera(self.taking_part(), self.program, self.last_shown, self.show.rng)
        if camera:
            self.next = {"camera": camera, "at": max(at or self.free_moment(now), now + self.show.lead())}

    def free_moment(self, now):
        """When the next shot starts: within the shot lengths, and if possible when no other feed changes.

        A screen gets two streams around a change, so feeds that change together need more of the
        network than feeds that change one after another.
        """
        others = [feed.changing(feed.next["at"]) for feed in self.show.feeds
                  if feed is not self and feed.next and feed.screens()] if self.screens() else []
        for _ in range(MOMENTS_TRIED):
            at = now + self.show.rng.uniform(*sorted((self.settings["shortest"], self.settings["longest"])))
            start, end = self.changing(at)
            if not any(start < until and since < end for since, until in others):
                break
        return at

    def replace_lost(self, now):
        """Change to another camera when the one showing is gone."""
        show = self.show
        usable = [camera["id"] for camera in show.cameras if show.usable(camera["id"])]
        fixed = self.settings["camera"]
        if self.program is None:
            if usable:
                first = next((camera for camera in usable if camera not in self.settings["left_out"]), usable[0])
                self.put_on(fixed if fixed in usable else first, now)
        elif show.usable(self.program):
            self.lost_since = None
            if self.next and not show.usable(self.next["camera"]) and self.settings["auto"]:
                self.plan(now, at=self.next["at"])      # the next one went away: another, at the same moment
                show.announce()
            elif not self.next and self.settings["auto"]:
                self.plan(now)                          # a second camera came
                if self.next:
                    show.announce()
            elif not self.next and fixed in usable and fixed != self.program and self.is_back(fixed, now):
                self.next = {"camera": fixed, "at": now + show.lead()}
                show.announce()
        elif not self.next or not show.usable(self.next["camera"]) or self.next["at"] > now + show.lead():
            starting = any(camera["starting"] for camera in show.cameras if camera["id"] == self.program)
            wait = RESTART_FOR_S if starting else LOST_FOR_S
            if show.has_failed(self.program, now) and self.flow[0] == self.program:
                self.lost_since = min(self.lost_since or now, self.flow[2])      # it was lost before anyone noticed
            other = next_camera(self.taking_part() or usable, self.program, self.last_shown, show.rng)
            if other and self.gone_for(wait, now):
                show.say_lost(self, other, now)
                self.next = {"camera": other, "at": now + show.lead()}
                show.announce()

    def is_back(self, camera, now):
        """Has this camera come back on air since another one replaced it?

        One that never went off air, but couldn't be fetched, isn't tried again and again.
        """
        since = self.show.on_air_since.get(camera, 0.0)
        return since >= self.replaced_at and now - since >= RETURN_AFTER_S

    def gone_for(self, seconds, now):
        """Has the camera showing been gone for this long? Starts counting at the first call."""
        if self.lost_since is None:
            self.lost_since = now
        return now - self.lost_since >= seconds

    def start_over(self):
        """LIVE has ended: nothing on, ready for the next one."""
        self.program, self.next, self.lost_since = None, None, None

    def taking_part(self):
        """The cameras its auto-cut may pick: usable and not left out by the user."""
        return [camera["id"] for camera in self.show.cameras
                if camera["id"] not in self.settings["left_out"] and self.show.usable(camera["id"])]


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
