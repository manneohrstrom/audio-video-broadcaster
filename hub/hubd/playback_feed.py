"""Plays one camera's file of a take into the hub's MediaMTX, which starts and ends it (playback.py).

    playback_feed.py <file> <zero_at> <length>

zero_at: the clock time (Unix seconds) at which the take's second 0 is shown for the first time.
length: after how many seconds it begins again, the same for every camera. The picture can only
start at a keyframe, so this finds the next one that can be reached in time, waits for its moment
and becomes ffmpeg, which sends the file on at its own speed without decoding it. So a camera that
is joined half way is where the others are.

ffmpeg gets the loop as a list of the same file again and again, each time cut to that length, so
the stream goes on without a break.

Standard library only.
"""
import os
import signal
import subprocess
import sys
import tempfile
import time

SEARCHING_S = 0.4           # finding a keyframe on the drive
FFMPEG_STARTS_S = 0.35      # from starting it to its first packet, on the hub (2026-12-31)
SEARCH_S = 6.0              # keyframes are at most 2 s apart
LOOPS_FOR_S = 24 * 3600     # the list is this long; a screen that is still there then connects again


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


def where_to_start(path, since_zero_s, length_s):
    """(the keyframe, when it is shown): the next one that can be reached, in seconds of the take and since zero."""
    round_starts = max(0.0, since_zero_s // length_s * length_s)
    for starts in (round_starts, round_starts + length_s):  # near the end: the beginning of the next round
        from_s = since_zero_s - starts
        at = next_keyframe(keyframes(path, from_s), from_s)
        if at is not None and at < length_s:
            return at, starts + at
    return None


def loop_list(path, keyframe_s, length_s):
    """The list for ffmpeg: the rest of this round, then whole rounds, all cut to the same length."""
    entry = "file 'file:%s'\ninpoint %.4f\noutpoint %.4f\nduration %.4f\n"
    name, from_s = path.replace("'", "'\\''"), keyframe_s + 0.002
    rounds = max(1, int(LOOPS_FOR_S / length_s))
    return ("ffconcat version 1.0\n" + entry % (name, from_s, length_s, length_s - from_s)
            + entry % (name, 0, length_s, length_s) * rounds)


def ffmpeg_command(url):
    """ffmpeg, playing the list on its standard input at the file's own speed."""
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-re", "-protocol_whitelist", "file,pipe",
            "-f", "concat", "-safe", "0", "-i", "pipe:0",
            "-map", "0:v:0", "-c", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", url]


def main(path, zero_at, length_s):
    """Find the keyframe, wait for its moment, become ffmpeg."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)            # how MediaMTX ends it
    found = where_to_start(path, time.time() + FFMPEG_STARTS_S + SEARCHING_S - zero_at, length_s)
    if not found:
        sys.exit("no picture there: %s" % path)
    keyframe_s, shown_s = found
    with tempfile.TemporaryFile() as rounds:
        rounds.write(loop_list(path, keyframe_s, length_s).encode())
        rounds.seek(0)
        os.dup2(rounds.fileno(), 0)
    time.sleep(max(0.0, zero_at + shown_s - FFMPEG_STARTS_S - time.time()))
    command = ffmpeg_command("rtsp://127.0.0.1:%s/%s" % (os.environ["RTSP_PORT"], os.environ["MTX_PATH"]))
    os.execvp(command[0], command)


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]), float(sys.argv[3]))
