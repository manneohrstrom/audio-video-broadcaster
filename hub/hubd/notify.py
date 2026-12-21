"""Phone notifications through ntfy (user, 2026-12-09): a short message when something the
user waits for is done or needs them: a night's takes ready to edit, a camera's ingest given
up, a video rendered, a YouTube upload finished or refused, a smart cut done or failed, the
STUDIO drive nearly full, a phone still holding part of a take. Standard library only.

ntfy (https://ntfy.sh) is a free push service: the ntfy app on the phone subscribes to a
topic, and anyone who POSTs to that topic sends it a notification. There is no account, so
the topic name is the secret. It lives in `ntfy_topic` in the repo folder on the Mac (never in
git, like ai_studio_key) and Ansible copies it to the hub. The file holds the topic name, or
a whole URL ("https://ntfy.example.org/topic") for a different ntfy server.

One file, used by three services: hubd (the smart cut, the page's test button), hub-ingest
(takes, renders, the drive) and hub-upload (YouTube). Ansible copies it next to each.

Sending never gets in the way: no topic file means no notifications, and a failed send is
written to the service's log and otherwise forgotten. Messages are sent in the background,
so a slow network can't hold up ingest or an upload.
"""
import json
import os
import re
import sys
import threading
import urllib.request

DEFAULT_TOPIC_PATH = "/var/lib/hubd/notify/ntfy_topic"
DEFAULT_SERVER = "https://ntfy.sh"
HUB_PAGE = "http://studio-hub.local/"      # where a tap on most notifications goes (home Wi-Fi)
TIMEOUT_S = 15
TITLE_MAX = 120
MESSAGE_MAX = 3000                          # ntfy takes 4 KB; leave room for the rest

# ntfy priorities: 3 is a normal notification, 4 makes the phone buzz louder.
NORMAL, HIGH = 3, 4


class NotConfigured(Exception):
    """No ntfy topic on the hub."""


def read_target(topic_path):
    """(server, topic) from the topic file, or None when there is no usable topic."""
    try:
        with open(topic_path) as f:
            text = f.read().strip()
    except OSError:
        return None
    if not text:
        return None
    if "://" in text:
        server, _, topic = text.rstrip("/").rpartition("/")
        return (server, topic) if server and topic else None
    return DEFAULT_SERVER, text


def message_document(topic, title, message, priority=NORMAL, tags=None, click=None):
    """The JSON ntfy takes on its root URL: UTF-8 throughout (headers would need encoding)."""
    document = {"topic": topic, "title": str(title)[:TITLE_MAX], "message": str(message)[:MESSAGE_MAX],
                "priority": priority}
    if tags:
        document["tags"] = list(tags)
    if click:
        document["click"] = click
    return document


class Notifier:
    def __init__(self, topic_path=DEFAULT_TOPIC_PATH, post=None, background=True, log=None):
        """post(url, body_bytes): sends one request (tests pass a fake). background: send on a
        thread of its own (the services) or right away (tests, the page's test button)."""
        self.topic_path = topic_path
        self.post = post or _post
        self.background = background
        self.log = log or (lambda text: sys.stderr.write(text + "\n"))

    def configured(self):
        return read_target(self.topic_path) is not None

    def send(self, title, message, priority=NORMAL, tags=None, click=HUB_PAGE):
        """Send one notification if a topic is set; never raises."""
        target = read_target(self.topic_path)
        if target is None:
            return False
        if self.background:
            threading.Thread(target=self._send_logged, args=(target, title, message, priority, tags, click),
                             daemon=True).start()
        else:
            self._send_logged(target, title, message, priority, tags, click)
        return True

    def send_now(self, title, message, priority=NORMAL, tags=None, click=HUB_PAGE):
        """Send at once and raise what went wrong (the page's test button shows it)."""
        target = read_target(self.topic_path)
        if target is None:
            raise NotConfigured("no ntfy topic on the hub: put ntfy_topic in the repo folder on the Mac and deploy")
        self._send(target, title, message, priority, tags, click)

    def _send_logged(self, target, title, message, priority, tags, click):
        try:
            self._send(target, title, message, priority, tags, click)
        except Exception as error:  # noqa: BLE001 - a lost notification must not stop the service
            self.log("notification %r not sent: %s" % (title, error))

    def _send(self, target, title, message, priority, tags, click):
        server, topic = target
        body = json.dumps(message_document(topic, title, message, priority, tags, click)).encode("utf-8")
        self.post(server + "/", body)


def _post(url, body):
    request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        response.read()


def from_config(cfg, **options):
    """The notifier for a service's config ("ntfy_topic_path", default the deployed file)."""
    return Notifier(cfg.get("ntfy_topic_path") or DEFAULT_TOPIC_PATH, **options)


def duration_text(seconds):
    """11:02 for 662 s; 1:02:05 past an hour."""
    seconds = int(round(seconds or 0))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return "%d:%02d:%02d" % (hours, minutes, secs) if hours else "%d:%02d" % (minutes, secs)


def size_text(size_bytes):
    """9.1 GB or 640 MB."""
    if not size_bytes:
        return ""
    gb = size_bytes / 1e9
    return "%.1f GB" % gb if gb >= 1 else "%d MB" % round(size_bytes / 1e6)


def read_names(hubd_state_dir):
    """The names the user gave takes and cameras on the hub page ({"takes": …, "cameras": …})."""
    try:
        with open(os.path.join(hubd_state_dir, "names.json")) as f:
            names = json.load(f)
    except (OSError, ValueError):
        names = {}
    return {kind: dict((names.get(kind) or {}) if isinstance(names, dict) else {}) for kind in ("takes", "cameras")}


def take_label(take_id, names):
    """"Sunday jam (20261208-204906)", or the id until the take is named."""
    name = (names.get("takes") or {}).get(take_id)
    return "%s (%s)" % (name, take_id) if name else take_id


def camera_label(camera_id, names, label=None):
    """The camera's name on the hub page, else a phone's own label, else its id."""
    base = re.sub(r"-part\d{1,2}$", "", camera_id)      # a phone's rejoin is still that phone
    return (names.get("cameras") or {}).get(base) or label or camera_id
