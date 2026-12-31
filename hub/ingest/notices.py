"""What hub-ingest's notifications say (notify.py sends them; user, 2026-12-09).

Pure functions over ingest's state, so they're easy to test:
  - session_summary: one message when a round of ingest has settled (everything it could do
    is done): the takes now ready to edit, cameras that need attention, phones still
    holding part of a take. One message a night rather than one per take.
  - render_finished / render_failed: a video or story.
  - drive_low: the STUDIO drive is filling up.
Each returns (title, message, priority, tags) for Notifier.send.
"""
import notify


def is_camera(entry):
    """A camera's record in a take (the take also keeps flags such as "complete")."""
    return isinstance(entry, dict) and "done" in entry


def _plural(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


def camera_problems(takes):
    """{"take/camera": error} for every camera-take whose ingest failed (and isn't done)."""
    out = {}
    for take_id, cameras in (takes or {}).items():
        if (cameras or {}).get("complete"):
            continue
        for camera, cs in (cameras or {}).items():
            if is_camera(cs) and cs.get("error") and "marked" not in (cs.get("done") or []):
                out["%s/%s" % (take_id, camera)] = str(cs["error"])
    return out


def take_line(take_id, cameras, names):
    """"Sunday jam (20261208-204906): 4 Pis + 2 phones, 12:34, rough sections on Drums"."""
    members = {c: cs for c, cs in (cameras or {}).items() if is_camera(cs)}
    pis = sum(1 for c in members if c.startswith("cam"))
    phones = len(members) - pis
    parts = [" + ".join(p for p in (_plural(pis, "Pi") if pis else "", _plural(phones, "phone") if phones else "")
                        if p)]
    longest = max([cs.get("duration_s") or 0 for cs in members.values()] or [0])
    if longest:
        parts.append(notify.duration_text(longest))
    rough = [notify.camera_label(c, names, cs.get("label")) for c, cs in sorted(members.items()) if cs.get("rough")]
    if rough:
        parts.append("rough sections on " + ", ".join(rough))
    return "%s: %s" % (notify.take_label(take_id, names), ", ".join(p for p in parts if p))


def session_summary(ready, takes, new_problems, phones_waiting, names):
    """The settled round's message, or None when there's nothing new to say.

    ready: take ids completed since the last summary. new_problems: {"take/camera": error} not
    reported before. phones_waiting: [(take_id, phone id, label)] not reported before.
    """
    if not ready and not new_problems and not phones_waiting:
        return None
    lines = []
    if ready:
        lines.append("Ready to edit:")
        lines += ["• " + take_line(t, takes.get(t), names) for t in ready]
    if new_problems:
        lines.append("Needs attention (see the archive):")
        for key, error in sorted(new_problems.items()):
            take_id, camera = key.split("/", 1)
            lines.append("• %s, %s: %s" % (notify.take_label(take_id, names), notify.camera_label(camera, names),
                                           error[-200:]))
    if phones_waiting:
        lines.append("A phone still has part of a take (open its page on the studio Wi-Fi to send the rest):")
        lines += ["• %s, %s" % (notify.camera_label(phone, names, label), notify.take_label(take_id, names))
                  for take_id, phone, label in phones_waiting]
    if ready:
        title = "Session ready: %s" % _plural(len(ready), "take")
        if new_problems or phones_waiting:
            title += ", something needs you"
    else:
        title = "Ingest needs attention"
    trouble = bool(new_problems or phones_waiting)
    return title, "\n".join(lines), notify.HIGH if trouble else notify.NORMAL, ["warning"] if trouble else ["clapper"]


KIND_NAMES = {"edit": "Video", "story": "Story"}


def render_finished(job, names, channel_name=None):
    """The message for a finished render: (title, message, priority, tags)."""
    kind = KIND_NAMES.get(job.get("kind"), "Video")
    details = []
    if job.get("video_number"):
        details.append("%s %d" % ("story" if job.get("kind") == "story" else "video", job["video_number"]))
    if job.get("length_s"):
        details.append(notify.duration_text(job["length_s"]))
    if job.get("bytes"):
        details.append(notify.size_text(job["bytes"]))
    lines = [notify.take_label(job["take"], names), " · ".join(details)]
    if job.get("upload"):
        lines.append("Uploading to YouTube%s next." % (" (%s)" % channel_name if channel_name else ""))
    elif job.get("upload_error"):
        lines.append(job["upload_error"])
    title = "%s ready: %s" % (kind, job.get("song_name") or job.get("song"))
    return title, "\n".join(line for line in lines if line), notify.NORMAL, ["film_frames"]


def render_failed(job, names):
    """The message for a failed render."""
    kind = KIND_NAMES.get(job.get("kind"), "Video")
    title = "%s failed: %s" % (kind, job.get("song_name") or job.get("song"))
    message = "%s\n%s" % (notify.take_label(job["take"], names), str(job.get("error") or "")[-400:])
    return title, message, notify.HIGH, ["warning"]


def drive_low(free_gb, label="STUDIO"):
    """The message for a nearly full drive."""
    return ("%s drive nearly full" % label,
            "%.0f GB free. Delete takes you no longer need in the archive, or swap the drive." % free_gb,
            notify.HIGH, ["floppy_disk"])
