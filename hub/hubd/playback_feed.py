"""Plays one camera's file of a take into the hub's MediaMTX, which starts and ends it (playback.py).

    playback_feed.py <file> <shown_at> <from> <length>

from: the second of the file its loop begins at, a keyframe. shown_at: the clock time (Unix seconds)
at which that is shown for the first time. length: after how many seconds it begins again, the same
for every camera. The picture can only start at a keyframe, so this finds the next one that can be
reached in time and becomes ffmpeg, which sends the file on at its own speed without decoding it. So
a camera that is joined half way is where the others are.

ffmpeg gets the loop as a list of the same file again and again, each time cut to that length, so
the stream goes on without a break.

The sound depends on every camera starting exactly on time (within 5 ms, measured on the hub
2026-12-31), and ffmpeg takes a varying time to open a file. So it gets a second input that it never
uses and has to wait for: it opens the file, waits there, and starts the moment that input comes.

Standard library only.
"""
import os
import signal
import struct
import subprocess
import sys
import tempfile
import time

GETS_READY_S = 1.2          # finding the keyframe and opening the file on the drive
STARTS_S = 0.06             # from the signal to the picture at a screen, on the hub (2026-12-31)
SEARCH_S = 6.0              # keyframes are at most 2 s apart
BEFORE_S = 2.2              # so the last one before a moment is always among them
AROUND_S = 0.002            # much less than a frame
EARLY_S = 0.1               # a loop may begin this much early: cameras that started together, to the frame
LOOPS_FOR_S = 24 * 3600     # the list is this long; a screen that is still there then connects again
# 0.2 s of silence as a WAV: whatever its version, ffmpeg can't go on without the header
SIGNAL = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 3236, b"WAVE", b"fmt ", 16, 1, 1, 8000, 16000, 2, 16,
                     b"data", 3200) + bytes(3200)


def keyframes(path, from_s, ffprobe="ffprobe"):
    """The times of the keyframes shortly before and after from_s, in seconds of the file."""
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


def keyframes_around(path, at_s):
    """The keyframes a loop that should begin at this second of the file can begin at; none when it can't be read."""
    try:
        return keyframes(path, at_s - BEFORE_S)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def where_to_start(path, since_s, from_s, length_s):
    """(the keyframe, when it is shown): the next one that can be reached.

    since_s: how long ago the loop first began. The keyframe is in seconds of the file, when it is
    shown in seconds since the loop first began.
    """
    round_began = max(0.0, since_s // length_s * length_s)
    for began in (round_began, round_began + length_s):     # near the end: the beginning of the next round
        wanted = from_s + max(0.0, since_s - began)
        at = next_keyframe(keyframes(path, wanted), wanted - 0.001)
        if at is not None and at < from_s + length_s:
            return at, began + at - from_s
    return None


def loop_list(path, keyframe_s, from_s, length_s):
    """The list for ffmpeg: the rest of this round, then whole rounds, all as long as each other."""
    entry = "file 'file:%s'\ninpoint %.4f\noutpoint %.4f\nduration %.4f\n"
    name, until_s = path.replace("'", "'\\''"), from_s + length_s
    # Just after the keyframe, since a time rounded down would mean the one before it
    after, before = AROUND_S, until_s - AROUND_S
    rounds = max(1, int(LOOPS_FOR_S / length_s))
    return ("ffconcat version 1.0\n" + entry % (name, keyframe_s + after, before, until_s - keyframe_s)
            + entry % (name, from_s + after, before, length_s) * rounds)


def ffmpeg_command(url, signal_from):
    """ffmpeg, playing the list on its standard input at the file's own speed once the signal comes."""
    return ["ffmpeg", "-hide_banner", "-loglevel", "error",
            "-readrate", "1", "-readrate_initial_burst", "0.001", "-protocol_whitelist", "file,pipe",
            "-f", "concat", "-safe", "0", "-i", "pipe:0",
            "-f", "wav", "-i", signal_from,
            "-map", "0:v:0", "-c", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", url]


def signal_at(moment):
    """The reading end of a pipe that stays silent until this moment (Unix seconds)."""
    reading, writing = os.pipe()
    if os.fork() == 0:
        os.close(reading)
        time.sleep(max(0.0, moment - time.time()))
        try:
            os.write(writing, SIGNAL)
        except BrokenPipeError:
            pass                                            # ended before it began
        os._exit(0)
    os.close(writing)
    os.set_inheritable(reading, True)
    return reading


def main(path, shown_at, from_s, length_s):
    """Find the keyframe and become ffmpeg, which waits for its moment."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)            # how MediaMTX ends it
    found = where_to_start(path, time.time() + GETS_READY_S - shown_at, from_s, length_s)
    if not found:
        sys.exit("no picture there: %s" % path)
    keyframe_s, since_s = found
    with tempfile.TemporaryFile() as rounds:
        rounds.write(loop_list(path, keyframe_s, from_s, length_s).encode())
        rounds.seek(0)
        os.dup2(rounds.fileno(), 0)
    ready = signal_at(shown_at + since_s - STARTS_S)
    command = ffmpeg_command("rtsp://127.0.0.1:%s/%s" % (os.environ["RTSP_PORT"], os.environ["MTX_PATH"]),
                             "pipe:%d" % ready)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main(sys.argv[1], *map(float, sys.argv[2:5]))
