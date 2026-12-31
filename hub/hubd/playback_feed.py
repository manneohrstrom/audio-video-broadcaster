"""Plays one camera's file of a take into the hub's MediaMTX, which starts and ends it (playback.py).

    playback_feed.py <file> <zero_at>

zero_at: the clock time (Unix seconds) at which the take's second 0 is shown. The picture can only
start at a keyframe, so this finds the next one that can be reached in time, waits for its moment
and becomes ffmpeg, which sends the file on at its own speed without decoding it. So a camera that
is joined half way is where the others are.

Standard library only.
"""
import os
import signal
import subprocess
import sys
import time

FFMPEG_STARTS_S = 0.35      # from starting it to its first packet, on the hub (2026-12-31)
SEARCH_S = 6.0              # keyframes are at most 2 s apart


def keyframes(path, from_s, ffprobe="ffprobe"):
    """The times of the keyframes shortly before and after from_s, in seconds of the take."""
    asked = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-read_intervals",
                            "%.3f%%+%g" % (max(0.0, from_s), SEARCH_S), "-show_entries", "packet=pts_time,flags",
                            "-of", "csv=p=0", path], capture_output=True, text=True, timeout=20)
    found = []
    for line in asked.stdout.splitlines():
        at, _, flags = line.partition(",")
        if flags.startswith("K") and at != "N/A":
            found.append(float(at))
    return sorted(found)


def next_keyframe(times, from_s):
    """The first keyframe at or after from_s, or None."""
    return next((at for at in times if at >= from_s), None)


def ffmpeg_command(path, keyframe_s, url):
    """ffmpeg from this keyframe on, at the file's own speed."""
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-re",
            "-seek_timestamp", "1", "-ss", "%.4f" % (keyframe_s + 0.002), "-i", path,
            "-map", "0:v:0", "-c", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", url]


def main(path, zero_at):
    """Find the keyframe, wait for its moment, become ffmpeg."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)            # how MediaMTX ends it
    times = keyframes(path, time.time() - zero_at)
    at = next_keyframe(times, time.time() + FFMPEG_STARTS_S - zero_at)
    if at is None:
        sys.exit("no keyframe there: %s" % path)
    time.sleep(max(0.0, zero_at + at - FFMPEG_STARTS_S - time.time()))
    url = "rtsp://127.0.0.1:%s/%s" % (os.environ["RTSP_PORT"], os.environ["MTX_PATH"])
    command = ffmpeg_command(path, at, url)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]))
