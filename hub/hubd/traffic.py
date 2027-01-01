"""The video moving through the hub right now, for the monitor's signal map.

What each camera sends, what each screen gets, and how full the hub's network connection is.

Counters only: the live server's (its API), the network port's, each Pi's own (everything it
sends over Wi-Fi: stills and takes too, not only live video), the pieces of the phones' recordings
as they come in, the files that hubd itself sends and gets, what every screen reports about
itself, and which of them are on the screens' own Wi-Fi (screens_wifi.py). The hub can't see how
busy the Wi-Fi is. A screen that shows fewer pictures than the camera sends, or loses some on the
way, is the sign of that.

Standard library only.
"""
import collections
import threading
import time

SAMPLE_S = 2.0
PORT = "/sys/class/net/eth0"
REPORT_SEEN_S = 7.0         # a screen reports every 2 s; silent for longer: cut off
REPORT_KEPT_S = 20.0        # and this long after its last report it's gone from the map
SCREENS_AT_MOST = 60
PIECES_OVER_S = 8.0         # a phone's recording comes in pieces, with pauses: the rate over this long
MEGABIT = 1e6 / 8
PACKAGING = 1.08            # the port's counters include what is wrapped around the video
REST_FROM_MBPS, REST_UNTIL_MBPS = 2.0, 1.0      # traffic nobody accounts for is shown from, and until
WAYS = {"audio": "in", "archive": "out", "sound": "out"}         # the files hubd counts itself
REST_SAMPLES = 4            # it has to last this many: the counters it's worked out from aren't read at one moment


class Traffic:
    """Reads the counters every few seconds and keeps the speeds between two readings."""

    def __init__(self, live_server, cameras, wifi_sent=lambda camera: None, port=PORT, clock=time.monotonic,
                 playing=lambda: False, screens_wifi=None,
                 uploading=lambda: False):
        """Where the counters come from.

        live_server(what): MediaMTX's API answer (relay.Relay.api with GET).

        cameras(): hubd's live_cameras(). playing(): is a take playing on the screens?

        wifi_sent(camera): a Pi's {"bytes", "time_ns"} from its status, or None.

        screens_wifi: who is on the screens' Wi-Fi (ScreensWifi), or None without one.

        uploading(): is a video on its way to YouTube? That's another service's work.
        """
        self.uploading = uploading
        self.rest = {way: collections.deque([0.0], maxlen=REST_SAMPLES) for way in ("in", "out")}     # nobody's, lately
        self.rest_shown = {"in": False, "out": False}
        self.counted = {"in": 0, "out": 0}              # every byte of what count() was told
        self.playing, self.screens_wifi = playing, screens_wifi
        self.addresses = {}                             # a phone's or a screen's id -> its IP address
        self.wifi_sent, self.wifi = wifi_sent, {}       # camera -> (its last reading, the rate up to it)
        self.pieces = collections.deque()               # (when, whose, bytes) of the last PIECES_OVER_S
        self.live_server, self.list_cameras, self.port, self.clock = live_server, cameras, port, clock
        self.lock = threading.Lock()
        self.before, self.sampled_at = {}, None         # the counters of the last sample
        self.now = {"in_mbps": None, "out_mbps": None, "link_mbps": None, "video_in_mbps": 0.0, "video_out_mbps": 0.0,
                    "cameras": {}, "other": {"in": [], "out": []}}
        self.reports = {}                               # screen id -> (its report, when)

    def run(self, stop, log=lambda text: None):
        """Sample until stop is set."""
        failed = False
        while not stop.wait(SAMPLE_S):
            try:
                self.sample()
                failed = False
            except Exception as error:  # noqa: BLE001 - a gauge must not end
                if not failed:                          # say it once, not every 2 s
                    log("traffic: %r" % error)
                failed = True

    def sample(self):
        """Read every counter once; the rates are the differences since the last time."""
        now = self.clock()
        counters = {("port", "rx"): read_number(self.port + "/statistics/rx_bytes"),
                    ("port", "tx"): read_number(self.port + "/statistics/tx_bytes")}
        with self.lock:
            counters.update({("counted", way): size for way, size in self.counted.items()})
        paths, sessions = [], []
        listed = self.list_cameras()
        if self.playing() or any(camera["on_air"] or camera["starting"] for camera in listed):
            paths = [path for path in items(self.live_server("paths/list?itemsPerPage=100")) if path.get("ready")]
            sessions = items(self.live_server("webrtcsessions/list?itemsPerPage=500"))
        for path in paths:
            counters["camera", path["name"]] = path.get("bytesReceived")
        for session in sessions:
            if session.get("state") == "read":
                counters["screen", session["id"]] = session.get("bytesSent")
            elif session.get("state") == "publish":
                counters["got", session.get("path")] = session.get("rtpPacketsReceived")
                counters["lost", session.get("path")] = session.get("rtpPacketsLost")
        seconds = now - self.sampled_at if self.sampled_at is not None else None

        def grown(kind, name):
            """How much a counter grew; None for one that is new or started again."""
            value, earlier = counters.get((kind, name)), self.before.get((kind, name))
            return value - earlier if None not in (value, earlier) and value >= earlier else None

        def rate(kind, name):
            growth = grown(kind, name)
            return round(growth / MEGABIT / seconds, 1) if growth is not None and seconds else None

        cameras = {}
        for camera in listed:
            name = camera["id"]
            lost, got = grown("lost", name), grown("got", name)
            cameras[name] = {"on_air": camera["on_air"], "mbps": rate("camera", name) or 0.0,
                             "sent_mbps": self.wifi_rate(name),
                             "recording_mbps": self.pieces_rate(name),
                             "lost_percent": round(100 * lost / (lost + got), 1) if lost is not None and got else 0.0}
        out = [rate(kind, name) or 0.0 for kind, name in counters if kind == "screen"]
        received, sent = rate("port", "rx"), rate("port", "tx")
        live = sum(max(camera["mbps"], camera["sent_mbps"] or 0.0) for camera in cameras.values())
        other = self.other({"in": (received or 0.0) - PACKAGING * (live + (rate("counted", "in") or 0.0)),
                            "out": (sent or 0.0) - PACKAGING * (sum(out) + (rate("counted", "out") or 0.0))})
        with self.lock:
            self.now = {"in_mbps": received, "out_mbps": sent, "other": other,
                        "link_mbps": read_number(self.port + "/speed"), "cameras": cameras,
                        "video_in_mbps": round(sum(camera["mbps"] for camera in cameras.values()), 1),
                        "video_out_mbps": round(sum(out), 1)}
        self.before, self.sampled_at = counters, now

    def other(self, left):
        """What isn't a camera's or a screen's: {"in", "out"}, each a list of {"what", "mbps"}.

        left: {"in", "out"}, the Mbit/s since the last sample that nobody accounts for.

        what: "audio" (a file sent to the hub) or "archive" (takes watched on the pages), both with the "address"
        at the other end, "youtube", or "rest": nobody knows.
        """
        with self.lock:
            files = {whose for _, whose, _ in self.pieces if isinstance(whose, tuple)}
        known = {"in": [], "out": []}
        for what, address in sorted(files, key=str):
            if what != "sound":                         # that's with its screen (snapshot)
                known[WAYS[what]].append({"what": what, "address": address, "mbps": self.pieces_rate((what, address))})
        for way, lately in self.rest.items():
            lately.append(max(0.0, left[way]))
            average = sum(lately) / len(lately)
            self.rest_shown[way] = average >= REST_UNTIL_MBPS if self.rest_shown[way] else min(lately) >= REST_FROM_MBPS
            if self.rest_shown[way]:
                what = "youtube" if way == "out" and self.uploading() else "rest"
                known[way].append({"what": what, "mbps": round(average, 1)})
        return {way: [one for one in found if one["mbps"] >= 0.1] for way, found in known.items()}

    def count(self, whose, size):
        """This many bytes went by. whose: a phone's id, for its recording, or a file's (what, who).

        ("audio" or "archive", an IP address) or ("sound", a screen's id): the playlist's sound.
        """
        with self.lock:
            self.pieces.append((self.clock(), whose, size))
            self.counted[WAYS[whose[0]] if isinstance(whose, tuple) else "in"] += size

    def counting(self, whose, read):
        """read(n), something on its way in, with what it gives counted."""
        def counted(size):
            piece = read(size)
            self.count(whose, len(piece))
            return piece
        return counted

    def pieces_rate(self, whose):
        """Mbit/s of what was counted for a phone (during a take or afterwards) or a kind of file."""
        with self.lock:
            while self.pieces and self.clock() - self.pieces[0][0] > PIECES_OVER_S:
                self.pieces.popleft()
            return round(sum(size for _, name, size in self.pieces if name == whose) / MEGABIT / PIECES_OVER_S, 1)

    def wifi_rate(self, camera):
        """Mbit/s of everything a Pi sends, between its last two readings; None when it doesn't say."""
        reading = self.wifi_sent(camera)
        if not reading:
            self.wifi.pop(camera, None)
            return None
        last, rate = self.wifi.get(camera, (None, None))
        if last and reading["time_ns"] > last["time_ns"]:
            grown = reading["bytes"] - last["bytes"]    # less than nothing: it restarted
            rate = round(grown / MEGABIT / ((reading["time_ns"] - last["time_ns"]) / 1e9), 1) if grown >= 0 else None
        self.wifi[camera] = (reading, rate)
        return rate

    def seen_at(self, device, address):
        """A phone (by its id) asked for something from this IP address."""
        with self.lock:
            self.addresses[device] = address

    def report(self, body, address=None):
        """What a screen says about itself (static/show/js/report.js), and the IP address it came from."""
        screen = body.get("screen")
        if not isinstance(screen, str) or not 0 < len(screen) <= 40:
            raise ValueError("bad screen")
        kept = {"device": text(body.get("device")) or "screen", "camera": text(body.get("camera")),
                "hidden": body.get("hidden") is True}
        for key in ("mbps", "sent_fps", "shown_fps", "lost_percent", "height"):
            value = body.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not 0 <= value < 1e5):
                raise ValueError("bad %s" % key)
            kept[key] = value
        with self.lock:
            self.reports[screen] = (kept, self.clock())
            self.addresses[screen] = address
            for old in sorted(self.reports, key=lambda one: self.reports[one][1])[:-SCREENS_AT_MOST]:
                del self.reports[old]
                self.addresses.pop(old, None)

    def snapshot(self, names=None):
        """For /api/status. names: what the screens are called, by id (show.py)."""
        with self.lock:
            now = self.clock()
            self.reports = {screen: kept for screen, kept in self.reports.items() if now - kept[1] < REPORT_KEPT_S}
            seen, reports, addresses = self.now, dict(self.reports), dict(self.addresses)
        wifi = self.screens_wifi

        def at_wifi(address):
            """Is it on the screens' Wi-Fi? None: not known, or there is none."""
            return wifi.has(address) if wifi else None

        def on_wifi(device):
            return at_wifi(addresses.get(device))
        on_the_map = [addresses.get(device) for device in [*reports, *seen["cameras"]]]
        other = {}
        for way, found in seen["other"].items():        # the same thing on the same network is one
            sums = collections.OrderedDict()
            for one in found:
                on_the_map.append(one.get("address"))
                key = one["what"], at_wifi(one.get("address"))
                sums[key] = sums.get(key, 0.0) + one["mbps"]
            other[way] = [{"what": what, "on_screens_wifi": where, "mbps": round(mbps, 1)}
                          for (what, where), mbps in sums.items()]
        return dict(seen, screens_wifi=wifi.name() if wifi else None, other=other,
                    others_on_screens_wifi=wifi.others(on_the_map) if wifi else 0,
                    cameras={camera: dict(numbers, on_screens_wifi=on_wifi(camera))
                             for camera, numbers in seen["cameras"].items()},
                    screens=[dict(report, id=screen, name=(names or {}).get(screen) or report["device"],
                                  silent=now - at > REPORT_SEEN_S, on_screens_wifi=on_wifi(screen),
                                  sound_mbps=self.pieces_rate(("sound", screen)))
                             for screen, (report, at) in reports.items()])

    def totals(self):
        """For the charts of the last 30 minutes (health_history.py)."""
        with self.lock:
            return {"net_in_mbps": self.now["in_mbps"], "net_out_mbps": self.now["out_mbps"]}


def items(answer):
    """The list in one of MediaMTX's API answers."""
    return (answer or {}).get("items") or []


def text(value):
    """A short text from a screen's report, or None if it isn't text."""
    return value[:40] if isinstance(value, str) else None


def read_number(path):
    """The number in a /sys file, or None."""
    try:
        with open(path) as f:
            return max(0, int(f.read()))                # the speed is -1 without a cable
    except (OSError, ValueError):
        return None
