"""What every render shares: a take's cameras on the hub clock, the encoder's command, and a check of the result.

The renders themselves are edit_render.py (the finished video) and story_render.py (its story).

Time mapping: an ingested camera file's time t is hub time grid_origin + t, where the
grid origin is the 30 fps time-of-day slot at or before the camera's first frame (the
file's timecode). True both for conformed files and for real-timing copies.
"""
import json
import subprocess

FPS = 30
W, H = 1920, 1080
NS = 1_000_000_000


class Aborted(Exception):
    """The render was asked to stop (an Eject): it goes back in the queue."""


def grid_origin_ns(wc_ns):
    """Hub time of a camera file's t=0: the 30 fps grid slot at or before the first frame.

    The same as ingest.grid_origin, without the timecode string.
    """
    sec, frac = divmod(wc_ns, NS)
    return sec * NS + (frac * FPS // NS) * NS // FPS


def cameras(take_doc):
    """{camera: {"origin_ns", "start_ns", "end_ns"}} for every camera in take.json, Pis and phones.

    origin_ns: hub time of the file's t=0; start_ns and end_ns: its first and last frame.
    """
    out = {}
    for camera_id, manifest in sorted((take_doc.get("manifests") or {}).items()):
        first = manifest.get("first_frame_wallclock_ns")
        if not first:
            continue
        last = manifest.get("last_frame_wallclock_ns") or first + int((manifest.get("duration_s") or 0) * NS)
        out[camera_id] = {"origin_ns": grid_origin_ns(first), "start_ns": first, "end_ns": last}
    return out


def encoder_cmd(bounce, audio_start_s, frames, out, preset="veryfast", crf="16"):
    """The encoder: raw 1080p frames on stdin and the bounce from audio_start_s, to an .mp4 of `frames` frames.

    No -shortest: in ffmpeg 7 it buffers ~150 MB to line the streams up, and with it the 1 GB hub ran
    out of memory (2026-11-16). -t and -frames:v bound them instead.
    """
    return (["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "%dx%d" % (W, H),
             "-r", str(FPS), "-i", "-", "-ss", "%.6f" % audio_start_s, "-t", "%.6f" % (frames / FPS), "-i", bounce,
             "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-threads", "4", "-preset", preset, "-crf", crf,
             "-pix_fmt", "yuv420p", "-r", str(FPS), "-frames:v", str(frames), "-c:a", "aac", "-b:a", "320k",
             "-ar", "48000", "-movflags", "+faststart", "-y", out])


def probe_output(out):
    """{"frames", "rate", "size", "duration_s"} of a finished render, its frames counted."""
    r = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_packets,avg_frame_rate,width,height:format=duration", "-of", "json", out],
                       capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    s = d["streams"][0]
    return {"frames": int(s["nb_read_packets"]), "rate": s["avg_frame_rate"], "size": (s["width"], s["height"]),
            "duration_s": float(d["format"]["duration"])}
