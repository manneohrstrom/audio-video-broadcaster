"""LIVE for OBS (user, 2026-12-27): where to pick up every camera, the OBS scene file, and
the phones' way in. Standard library only.

A Pi camera streams from its own MediaMTX, straight to OBS. A phone's page can only send, so
it streams over WebRTC to a MediaMTX on the hub, which hands the same H.264 on to OBS over
SRT without re-encoding. That MediaMTX lets only this machine publish; the page
sends its offer to hubd (same address as the page, so request_guard.py covers it) and hubd
passes it on (publish).

Two ways into OBS (user, 2026-12-27): the player page MediaMTX serves, in a Browser source
(WebRTC: much less delay, for a screen in the room), or SRT in a Media source (steadier on
poor Wi-Fi; OBS itself adds about half a second).

The OBS file is a scene collection, one scene per camera, in the format OBS 33 saves. OBS
imports it next to the collections it has; nothing in those changes.
"""
import re
import urllib.error
import urllib.request
import uuid

PHONE = re.compile(r"^phone-[a-z0-9]{4,8}$")
SRT_PORT = 8890
PAGE_PORT = 8889
SRT_LATENCY_US = 100000        # SRT's time to ask again for a lost packet (ffmpeg takes µs)
CANVAS = (1920, 1080)
OBS_VERSION = 33 << 24         # the format's version: OBS 33
COLLECTION = "Studio cameras"
LOW_DELAY_COLLECTION = "Studio cameras (low delay)"
IDS = uuid.UUID("6f0a4a56-3f0e-4c0b-9a55-0c9b1c1f8d27")   # same camera, same id in every download


class LiveError(RuntimeError):
    pass


def srt_url(host, path):
    return "srt://%s:%d?streamid=read:%s&latency=%d" % (host, SRT_PORT, path, SRT_LATENCY_US)


def page_url(host, path):
    """MediaMTX's own player page, showing nothing but the picture; it reconnects by itself."""
    return "http://%s:%d/%s/?controls=false&muted=true&autoplay=true" % (host, PAGE_PORT, path)


def cameras(nodes, phones, names, hub_host):
    """Every camera OBS can show: the Pis, then the phones that are connected or have a name
    (a phone keeps its id, so its address can be set up in OBS before it's switched on).
    nodes and phones: {id: {"online", "on_air"}}; names: {id: name given on the hub page}."""
    listed = [{"id": n, "kind": "pi", **_addresses(n + ".local", "cam"), **state} for n, state in nodes.items()]
    known = set(phones) | {n for n in names if PHONE.match(n)}
    off = {"online": False, "on_air": False}
    listed += [{"id": n, "kind": "phone", **_addresses(hub_host, n), **phones.get(n, off)} for n in sorted(known)]
    return [dict(camera, name=names.get(camera["id"])) for camera in listed]


def _addresses(host, path):
    return {"url": srt_url(host, path), "page_url": page_url(host, path)}


def scene_names(listed):
    """{camera id: scene name}: the name given on the hub page, with the id when two share one."""
    shown = {c["id"]: c["name"] or c["id"] for c in listed}
    folded = [name.casefold() for name in shown.values()]
    return {i: name if folded.count(name.casefold()) == 1 else "%s (%s)" % (name, i) for i, name in shown.items()}


def _source(kind, name, settings, key):
    return {"prev_ver": OBS_VERSION, "name": name, "uuid": str(uuid.uuid5(IDS, key)), "id": kind,
            "versioned_id": kind, "settings": settings, "enabled": True, "muted": False, "volume": 1.0,
            "mixers": 0, "hotkeys": {}, "private_settings": {}}


def _media_source(name, camera):
    return _source("ffmpeg_source", name, {
        "is_local_file": False, "input": camera["url"], "input_format": "mpegts", "buffering_mb": 0,
        "hw_decode": False, "reconnect_delay_sec": 2,
        # Every camera stays connected, so switching scenes is instant (docs/runbook.md).
        "restart_on_activate": False, "close_when_inactive": False}, "video/" + camera["id"])


def _browser_source(name, camera):
    return _source("browser_source", name, {
        "url": camera["page_url"], "width": CANVAS[0], "height": CANVAS[1],
        "shutdown": False, "restart_when_active": False}, "page/" + camera["id"])      # stays connected too


def scene_collection(listed, low_delay=False):
    """An OBS scene collection: a source and a scene for each camera, filling the picture."""
    names, sources, order = scene_names(listed), [], []
    for camera in listed:
        name = names[camera["id"]]
        media = (_browser_source if low_delay else _media_source)(name + " video", camera)
        item = {"name": media["name"], "source_uuid": media["uuid"], "id": 1, "visible": True, "locked": False,
                "rot": 0.0, "align": 5, "pos": {"x": 0.0, "y": 0.0}, "scale": {"x": 1.0, "y": 1.0},
                "bounds_type": 2, "bounds_align": 0, "bounds": {"x": float(CANVAS[0]), "y": float(CANVAS[1])},
                "crop_left": 0, "crop_top": 0, "crop_right": 0, "crop_bottom": 0, "scale_filter": "disable",
                "blend_method": "default", "blend_type": "normal", "private_settings": {}}
        sources += [media, _source("scene", name, {"id_counter": 1, "custom_size": False, "items": [item]},
                                   "scene/" + camera["id"])]
        order.append({"name": name})
    first = order[0]["name"] if order else ""
    return {"name": LOW_DELAY_COLLECTION if low_delay else COLLECTION, "sources": sources, "groups": [], "scene_order": order, "current_scene": first,
            "current_program_scene": first, "current_transition": "Fade", "transition_duration": 300,
            "transitions": [], "resolution": {"x": CANVAS[0], "y": CANVAS[1]}, "version": 2}


def publish(whip_base, phone, offer, timeout=15):
    """Hand a phone's WebRTC offer (SDP) to the hub's MediaMTX; returns its answer."""
    if not PHONE.match(phone or ""):
        raise ValueError("bad phone id")
    request = urllib.request.Request("%s/%s/whip" % (whip_base, phone), data=offer, method="POST",
                                     headers={"Content-Type": "application/sdp"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise LiveError("the hub's live server refused the phone (%d)" % error.code) from None
    except OSError as error:
        raise LiveError("the hub's live server isn't answering (%s)" % error) from None
