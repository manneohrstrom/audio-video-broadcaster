"""Which devices are on the Wi-Fi made for the screens (docs/runbook.md), for the signal map.

An access point of its own can make that Wi-Fi. It passes everything through, so to the hub its
devices look like all the others, and only the access point knows who is on it. ScreensWifi keeps its
list; how to ask depends on the make, and is a class of its own (Netgear, the only one so far). To add
another: a class with the same three methods, and its name in ACCESS_POINTS.

The access point knows its devices by hardware address, the hub its visitors by IP address: the hub's
own table of its neighbours has both.

It is only asked while somebody has the hub page open. When it can't be asked, nobody is said to be on it
or not, and the map is as it was without it.

Standard library only.
"""
import re
import threading
import time
import urllib.request
from xml.sax.saxutils import escape, unescape

DEFAULT_SCREENS_WIFI = {
    "type": None,           # "netgear" | None: there is none
    "address": None,        # its IP address; give it a DHCP reservation
    "user": "admin",
    "name": None,           # what the map calls it; None: the Wi-Fi's own name
}
ASK_EVERY_S = 15.0
REFUSED_WAIT_S = 600.0      # after a wrong password: some lock out who tries too often
LIST_GOOD_FOR_S = 60.0      # the last list counts for this long
NEIGHBOURS = "/proc/net/arp"


class Refused(Exception):
    """It doesn't take the password."""


class ScreensWifi:
    """Keeps the list of the devices on the access point's Wi-Fi."""

    def __init__(self, cfg, password_path, wanted=lambda: True, log=lambda text: None, access_point=None,
                 neighbours=NEIGHBOURS, clock=time.monotonic):
        """cfg: see DEFAULT_SCREENS_WIFI. wanted(): is there anybody to tell?

        access_point: what answers; made from cfg when it isn't given (tests pass a fake).
        """
        self.cfg = dict(DEFAULT_SCREENS_WIFI, **(cfg or {}))
        if access_point is None and self.cfg["type"] and self.cfg["address"]:
            if self.cfg["type"] in ACCESS_POINTS:
                access_point = ACCESS_POINTS[self.cfg["type"]](self.cfg["address"], self.cfg["user"])
            else:
                log("the screens' Wi-Fi: no such type of access point: %s" % self.cfg["type"])
        self.access_point, self.password_path, self.wanted, self.log = access_point, password_path, wanted, log
        self.neighbours, self.clock = neighbours, clock
        self.lock = threading.Lock()
        self.signed_in = False
        self.wifi_name = None
        self.devices, self.listed_at = frozenset(), None    # hardware addresses, and when they were read
        self.said = None                                    # the last failure in the log: each is said once

    def run(self, stop):
        """Ask again and again until stop is set."""
        if not self.access_point:
            return
        pause = 0.0
        while not stop.wait(pause):
            pause = self.look() if self.wanted() else 2.0

    def look(self):
        """Read the list once. Answers how long to wait before the next time; never raises."""
        try:
            if not self.signed_in:
                password = self.password()
                if not password:
                    raise Refused("there is no password for it")
                self.access_point.sign_in(password)
                self.wifi_name = self.cfg["name"] or self.access_point.wifi_name()
                self.signed_in = True
            devices = frozenset(address.lower() for address in self.access_point.on_wifi())
        except Exception as error:  # noqa: BLE001 - it's only for the map
            self.signed_in = False                          # the session may be over: a new one next time
            if str(error) != self.said:
                self.said = str(error)
                self.log("the screens' Wi-Fi (%s) doesn't say who is on it: %s" % (self.cfg["address"], error))
            return REFUSED_WAIT_S if isinstance(error, Refused) else ASK_EVERY_S
        with self.lock:
            self.devices, self.listed_at = devices, self.clock()
        self.said = None
        return ASK_EVERY_S

    def password(self):
        """The access point's password from its file, or None."""
        try:
            with open(self.password_path, encoding="utf-8") as f:
                return f.read().strip() or None
        except OSError:
            return None

    def name(self):
        """What the Wi-Fi is called, or None while it isn't known who is on it."""
        with self.lock:
            known = self.listed_at is not None and self.clock() - self.listed_at < LIST_GOOD_FOR_S
            return (self.wifi_name or "screens") if known else None

    def has(self, ip):
        """Is the device with this IP address on it? None: not known."""
        if not ip or self.name() is None:
            return None
        hardware = self.hardware_address(ip)
        with self.lock:
            return None if hardware is None else hardware in self.devices

    def others(self, ips):
        """How many devices are on it besides those with these IP addresses."""
        if self.name() is None:
            return 0
        known = {self.hardware_address(ip) for ip in ips if ip}
        with self.lock:
            return len(self.devices - known)

    def hardware_address(self, ip):
        """A neighbour's hardware address, or None."""
        ip = ip[7:] if ip.startswith("::ffff:") else ip     # IPv4, as the hub's server sees it
        try:
            with open(self.neighbours) as f:
                rows = [line.split() for line in f.readlines()[1:]]
        except OSError:
            return None
        return next((row[3].lower() for row in rows
                     if len(row) >= 4 and row[0] == ip and row[3] != "00:00:00:00:00:00"), None)


class Netgear:
    """A NETGEAR router as an access point, asked as Netgear's own app does. Tried with an R6800 only."""

    PORT = 5000             # the R6800's HTTPS port drops these requests (firmware 1.2.0.92)
    TIMEOUT_S = 15.0        # the list takes it 4-6 s
    ENVELOPE = (
        '<?xml version="1.0" encoding="utf-8" standalone="no"?>\n'
        '<SOAP-ENV:Envelope xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/">'
        '<SOAP-ENV:Header><SessionID>A7D88AE69687E58D9A00</SessionID></SOAP-ENV:Header>'    # the same in all its apps
        '<SOAP-ENV:Body><M1:{action} xmlns:M1="urn:NETGEAR-ROUTER:service:{service}:1">{body}</M1:{action}>'
        '</SOAP-ENV:Body></SOAP-ENV:Envelope>')
    # One device in its list: "6;0.0.0.0;<name>;AA:BB:CC:DD:EE:FF;wireless;172;73;Allow", "@" between devices.
    ON_WIFI = re.compile(r";((?:[0-9A-F]{2}:){5}[0-9A-F]{2});wireless;", re.I)

    def __init__(self, address, user="admin", post=None):
        """post(url, body, headers): sends one request, answers (text, cookie); tests pass a fake."""
        self.address, self.user, self.post = address, user, post or self._post
        self.cookie = None

    def sign_in(self, password):
        """Start a session; Refused when it doesn't take the password."""
        self.cookie = None
        code, _, cookie = self.ask("DeviceConfig", "SOAPLogin", "<Username>%s</Username><Password>%s</Password>"
                                   % (escape(self.user), escape(password)))
        if code != 0 or not cookie:
            raise Refused("it refused the password")
        self.cookie = cookie.split(";")[0]

    def wifi_name(self):
        """The Wi-Fi's name from its 5 GHz settings, without the ending that tells the bands apart."""
        found = re.search(r"<NewSSID>([^<]+)<", self.read("WLANConfiguration", "Get5GInfo"))
        return re.sub(r"[-_ ]?5G(Hz)?$", "", unescape(found.group(1)).strip(), flags=re.I)[:32] if found else None

    def on_wifi(self):
        """The hardware addresses of the devices on its Wi-Fi; those on its cables are left out."""
        return self.ON_WIFI.findall(self.read("DeviceInfo", "GetAttachDevice"))

    def read(self, service, action):
        """One answer, in the session."""
        code, text, _ = self.ask(service, action)
        if code != 0:
            raise OSError("%s: answer %s" % (action, code))
        return text

    def ask(self, service, action, body=""):
        """Send one request: (the answer's code, 0 is good; its text; its cookie)."""
        headers = {"SOAPAction": "urn:NETGEAR-ROUTER:service:%s:1#%s" % (service, action),
                   "Content-Type": "text/xml; charset=utf-8"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        text, cookie = self.post("http://%s:%d/soap/server_sa/" % (self.address, self.PORT),
                                 self.ENVELOPE.format(service=service, action=action, body=body).encode(), headers)
        code = re.search(r"<ResponseCode>\s*(-?\d+)", text)
        return int(code.group(1)) if code else None, text, cookie

    def _post(self, url, body, headers):
        with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=self.TIMEOUT_S) as answer:
            return answer.read(200000).decode(errors="replace"), answer.headers.get("Set-Cookie")


ACCESS_POINTS = {"netgear": Netgear}
