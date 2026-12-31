"""LIVE's video through the hub: the phones' on its way in, every camera's on its way out.

Out to the show's screens (docs/runbook.md, "Show"). Standard library only.

A phone's page can only send, so in LIVE it streams over WebRTC to the hub's MediaMTX, which
lets only this machine connect anyone: the page sends its offer to hubd, and hubd passes it on.

The hub's MediaMTX (hub/mediamtx/mediamtx.yml) fetches a Pi's stream when the first screen asks
for it, once however many screens there are, and stops a few seconds after the last one leaves.
Nothing is decoded or encoded.

MediaMTX can't look up .local names, so hubd gives it each Pi's address through its API, which
only this machine can use.
"""
import collections
import json
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PHONE = re.compile(r"^phone-[a-z0-9]{4,8}$")
API_TIMEOUT_S = 2
PUBLISH_TIMEOUT_S = 15
WATCH_TIMEOUT_S = 3         # MediaMTX answers within 0.1 s when the camera sends (2026-12-27)
STILL_WIDTH = 480


class LiveError(RuntimeError):
    """LIVE's video can't be passed on; the text says why."""

    pass


class Relay:
    """Passes offers and streams on through the hub's MediaMTX."""

    def __init__(self, cfg, resolve=None):
        self.cfg = cfg
        self.resolve = resolve or address_of
        self.lock = threading.Lock()

    def watch(self, camera, offer):
        """Connect a screen: its WebRTC offer in, MediaMTX's answer out."""
        if camera in self.cfg["nodes"]:
            self.point_at(camera)
        elif not PHONE.match(camera or ""):
            raise ValueError("unknown camera")
        return self.exchange(camera + "/whep", offer, WATCH_TIMEOUT_S, camera)

    def publish(self, phone, offer):
        """Connect a phone that goes live: its WebRTC offer in, MediaMTX's answer out."""
        if not PHONE.match(phone or ""):
            raise ValueError("bad phone id")
        return self.exchange(phone + "/whip", offer, PUBLISH_TIMEOUT_S, "the hub's live server")

    def exchange(self, path, offer, timeout, who):
        """Send a WebRTC offer to MediaMTX and return its answer."""
        request = urllib.request.Request("%s/%s" % (self.cfg["webrtc_base"], path), data=offer, method="POST",
                                         headers={"Content-Type": "application/sdp"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            raise LiveError("%s refused (%d)" % (who, error.code)) from None
        except OSError as error:
            raise LiveError("%s isn't answering (%s)" % (who, error)) from None

    def point_at(self, camera):
        """Make sure MediaMTX has a path for this Pi, with the address it has now.

        The path is only written when it's missing or wrong: writing it interrupts whoever is
        watching.
        """
        try:
            source = self.resolve(self.cfg["pi_stream_url"] % camera)
        except OSError:
            source = None                              # one failed look-up: the address it had is probably right
        with self.lock:
            path = self.api("GET", "config/paths/get/" + camera)
            if path and source in (None, path.get("source")):
                return
            if source is None:
                raise LiveError("%s isn't on the network" % camera)
            self.api("POST", "config/paths/%s/%s" % ("replace" if path else "add", camera),
                     {"source": source, "rtspTransport": "tcp", "sourceOnDemand": True})

    def start_on_demand(self, path, command):
        """Make sure MediaMTX has this path, and runs the command while someone watches it (playback.py)."""
        with self.lock:
            if not self.api("GET", "config/paths/get/" + path):
                self.api("POST", "config/paths/add/" + path,
                         {"source": "publisher", "runOnDemand": command, "runOnDemandStartTimeout": "10s",
                          "runOnDemandCloseAfter": "4s"})

    def remove_paths(self, beginning):
        """Take away every path whose name begins with this, and end what plays on it."""
        with self.lock:
            try:
                listed = self.api("GET", "config/paths/list?itemsPerPage=1000") or {}
                for path in listed.get("items") or []:
                    if path["name"].startswith(beginning):
                        self.api("DELETE", "config/paths/delete/" + path["name"])
            except LiveError:
                pass                                   # it isn't running: then nothing plays either

    def received(self, camera):
        """Bytes MediaMTX has had from this camera so far; None while nobody watches it."""
        return self.received_on(camera)

    def received_on(self, path):
        """Bytes MediaMTX has had on this path so far; None while nobody watches it."""
        try:
            path = self.api("GET", "paths/get/" + path)
        except LiveError:
            return None
        return path["bytesReceived"] if path and path.get("ready") else None

    def api(self, method, what, body=None):
        """MediaMTX's answer as a dict; None when it has no such path."""
        request = urllib.request.Request("%s/v3/%s" % (self.cfg["mediamtx_api"], what), method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=API_TIMEOUT_S) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise LiveError("the hub's live server refused (%d)" % error.code) from None
        except (OSError, ValueError) as error:
            raise LiveError("the hub's live server isn't answering (%s)" % error) from None


def address_of(url):
    """The same URL with the host's IPv4 address instead of its name."""
    parts = urllib.parse.urlsplit(url)
    address = socket.getaddrinfo(parts.hostname, parts.port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    return parts._replace(netloc="%s:%d" % (address, parts.port)).geturl()


class Stills:
    """A small picture of each camera on air, for the show's buttons.

    At most one every few seconds per camera, whatever the number of pages asking.
    """

    def __init__(self, cfg, phones, max_age_s=4.0, grab=None, clock=time.monotonic, playing=lambda camera: None):
        """playing(camera): what to make a picture of while a take plays (playback.Playback.still), or None."""
        self.cfg, self.phones, self.max_age_s, self.clock = cfg, phones, max_age_s, clock
        self.grab, self.playing = grab or grab_frame, playing
        self.locks = collections.defaultdict(threading.Lock)
        self.kept = {}                                 # camera -> (jpeg, when)

    def get(self, camera):
        """A JPEG, or None when there isn't one (yet)."""
        source = self.playing(camera)
        if source is None and camera not in self.cfg["nodes"]:
            self.phones.want_snaps()                   # the phone sends a new one with its next poll
            snap = self.phones.get_snap(camera)
            return snap and snap[0]
        with self.locks[camera]:
            jpeg, taken = self.kept.get(camera, (None, None))
            if taken is None or self.clock() - taken >= self.max_age_s:
                jpeg = self.grab(source or ["-rtsp_transport", "tcp", "-i", self.cfg["pi_stream_url"] % camera]) or jpeg
                self.kept[camera] = (jpeg, self.clock())
            return jpeg


def grab_frame(source):
    """One small JPEG, or None. source: ffmpeg's options for its input."""
    try:
        done = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *source, "-frames:v", "1",
                               "-vf", "scale=%d:-2" % STILL_WIDTH, "-q:v", "5", "-f", "image2", "-c:v", "mjpeg", "-"],
                              capture_output=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None
