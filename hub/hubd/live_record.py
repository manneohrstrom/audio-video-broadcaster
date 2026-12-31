"""LIVE recorded too (user, 2026-12-27): what goes out live is also a take, to edit later.

LIVE comes first and the recording is a bonus, so nothing here ever stops, restarts or
refuses LIVE: a camera that can't record, or stops half way (its card is full), is left out
with a message; when the hub's card runs out the recording ends and LIVE goes on.

With the "save live sessions" switch on (the default; Switch), LIVE starts a take as soon as it is up,
STOP ends both; when only the recording has to end (no room), LIVE goes on. With it off, everything
is as before: LIVE isn't recorded, and REC ends LIVE.

An on-air take is an ordinary take with "on_air": the cameras record their live stream
(camnode's /live/record/start), the phones their own full-quality capture beside the
stream, the hub mic listens along. The cameras start up to a second apart (each at a
keyframe) without the software sync; their clocks place every frame, as for the phones.
"""
import json
import os
import time

RETRY_S = 2
SETTLE_S = 10            # after the start, before a camera without a recording counts as stopped


class Switch:
    """The deck's "save live sessions to disk", kept in a file.

    On unless switched off, and switched off only for one live session (user, 2026-12-27: "checked
    by default always").
    """

    def __init__(self, path):
        self.path = path
        try:
            with open(path) as f:
                self.on = json.load(f).get("on") is not False
        except (OSError, ValueError, AttributeError):
            self.on = True

    def set(self, on):
        """Turn it on or off, and remember it."""
        with open(self.path + ".tmp", "w") as f:
            json.dump({"on": bool(on)}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(self.path + ".tmp", self.path)
        self.on = bool(on)
        return {"record_too": self.on}

    def back_on(self):
        """LIVE has ended: the next one is saved again. Never fails, LIVE has to go off."""
        if not self.on:
            self.on = True
            try:
                self.set(True)
            except OSError:
                pass            # on until hubd restarts


def recording_now(status, take_id):
    """This camera's status says it is recording LIVE as take_id."""
    take = (status or {}).get("take") or {}
    return bool(take.get("on_air")) and take.get("take_id") == take_id


def why_stopped(status, take_id):
    """Why a camera that answers isn't recording the on-air take any more."""
    last = (status or {}).get("last_take") or {}
    if last.get("take_id") == take_id and last.get("ended_early"):
        return last["ended_early"]
    return "LIVE stopped there" if (status or {}).get("mode") not in ("live", "live-starting") else "unknown reason"


def start(hub, take_id_of=lambda t: time.strftime("%Y%m%d-%H%M%S", time.localtime(t))):
    """Start a take of what is on air now (hub.op_lock held).

    Raises ValueError when there is nothing to record or no room; LIVE isn't touched either way.
    """
    hub.poll_once()
    with hub.lock:
        if hub.state != "idle":
            raise ValueError("rig is %s" % hub.state)
        # Who was put on air, not who said "live" in the last poll: with nine cameras starting
        # at once three Pis answered late and were left out unnoticed (2026-12-27).
        names = [n for n in hub.cfg["nodes"] if n in (hub.nodes_live or ()) and hub.status[n] is not None]
        missing = [n for n in hub.cfg["nodes"] if n not in names]
        settings = {n: dict(hub.cam_settings.get(n) or {}) for n in names}
    phones = hub.phones.ready() if hub.phones_live else []
    if not names and not phones:
        raise ValueError("no camera is live")
    room = hub.compute_budget(names)["per"].get("hub")
    if room is not None and room < hub.cfg["budget"]["min_rec_s"]:
        raise ValueError("only %d s of recording space on the hub" % room)
    take_id = take_id_of(hub.clock())

    def record(n):
        return hub.nodes.post(n, "/live/record/start", {"take_id": take_id, "settings": settings[n]}, timeout=20)
    started, errors = hub._parallel(names, record)
    if errors:                              # e.g. its stream only just up: once more
        hub.sleep(RETRY_S)
        again, errors = hub._parallel(sorted(errors), record)
        started.update(again)
    if not started and not phones:
        raise ValueError("; ".join(errors[n] for n in sorted(errors)))
    hub.scratch.start(take_id)
    with hub.lock:
        hub.take = {"take_id": take_id, "on_air": True, "nodes": sorted(started), "server": None,
                    "started_at": hub.clock(), "recording_at": hub.clock(), "missing": missing,
                    "not_recorded": errors, "stopped_early": {}, "restarts": [], "sync_warnings": [],
                    "node_free_gb": {n: (hub.status[n] or {}).get("free_gb") for n in started},
                    "camera_tags": hub.tags.current()}
        hub.state = "recording"
        hub.message = message(hub.take)
        return dict(hub.take)


def message(take):
    """What the page says about an on-air take that isn't complete, or None."""
    parts = ["%s isn't being recorded (%s)." % (n, why) for n, why in sorted((take.get("not_recorded") or {}).items())]
    parts += ["%s stopped recording (%s)." % (n, why) for n, why in sorted((take.get("stopped_early") or {}).items())]
    return " ".join(parts + ["LIVE goes on."]) if parts else None


def check(hub):
    """Every poll during an on-air take: notice cameras whose recording ended by itself.

    Returns True when nothing records any more, so the take should end.
    """
    with hub.lock:
        take = hub.take
        if hub.state != "recording" or not (take or {}).get("on_air") or hub.clock() - take["recording_at"] < SETTLE_S:
            return False
        early = take.setdefault("stopped_early", {})
        for n in take["nodes"]:
            status = hub.status[n] if not hub.misses[n] else None      # a fresh answer only
            if status is not None and n not in early and not recording_now(status, take["take_id"]):
                early[n] = why_stopped(status, take["take_id"])
                hub.message = message(take)
        cameras_left = [n for n in take["nodes"] if n not in early]
    return not cameras_left and not hub.phones.recording(take["take_id"])


def out_of_room(budget, elapsed_s):
    """Is there too little room left on the hub's card to go on recording LIVE?

    The hub's card is what every camera of the take needs; a camera's own full card only ends that
    camera's recording (camnode does it).
    """
    room = (budget.get("per") or {}).get("hub")
    return room is not None and room <= elapsed_s
