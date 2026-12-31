"""The hub mic's recording as an edit's first audio (user, 2026-12-31).

A new edit starts with it as version 1, so it can be edited, and even rendered, before there
is a mix.

The mic runs on its own clock (hundreds of ppm off: 0.3 s over an 8-minute take), so the
recording can't be used as it is: the sound would drift away from the picture. This makes a
copy at the hub clock's speed. Where it starts is known from the times its blocks were read
(scratch.times.tsv), so it needs no sync by ear.
"""
import json
import os
import subprocess

from audio_position import MIC_LATENCY_S, NS_PER_SECOND

SOURCE = "hub mic"                       # version["source"] and the anchor in its sync.json
FILE_NAME = "hub mic.wav"
BLOCK_SAMPLES = 4800
MIN_BLOCKS = 20
RATE = 48000


def mic_clock(times_path, rate, block=BLOCK_SAMPLES):
    """How the mic's clock runs against the hub's: (t0_ns, a, b).

    Hub seconds after t0_ns = a + b * mic seconds; the same straight line as
    hub/ingest/audiosync.py's mic_clock. None when the recording is too short to tell.
    """
    with open(times_path) as f:
        lines = [[int(value) for value in line.split()[:2]] for line in f if line.strip()]
    lines = lines[:-1]                                  # the last block is usually short
    if len(lines) < MIN_BLOCKS:
        return None
    t0_ns = lines[0][1]
    mic = [(sample + block) / rate for sample, _ in lines]
    hub = [(read_ns - t0_ns) / NS_PER_SECOND for _, read_ns in lines]
    mic_mean, hub_mean = sum(mic) / len(mic), sum(hub) / len(hub)
    b = (sum((x - mic_mean) * (y - hub_mean) for x, y in zip(mic, hub))
         / sum((x - mic_mean) ** 2 for x in mic))
    return t0_ns, hub_mean - b * mic_mean, b


def make(scratch_dir, target, ffmpeg="ffmpeg"):
    """Write the recording at the hub clock's speed to `target` (a WAV).

    Returns its sync.json, or None when the take has no (finished, long enough) hub mic recording.
    """
    recording = os.path.join(scratch_dir, "scratch.wav")
    try:
        with open(os.path.join(scratch_dir, "scratch.json")) as f:
            rate = int(json.load(f).get("rate") or RATE)
        clock = mic_clock(os.path.join(scratch_dir, "scratch.times.tsv"), rate)
    except (OSError, ValueError):
        return None
    if clock is None or not os.path.exists(recording):
        return None
    t0_ns, a, b = clock
    subprocess.run(["nice", "-n", "10", ffmpeg, "-nostdin", "-v", "error", "-y", "-i", recording,
                    "-af", "asetrate=%d,aresample=%d" % (round(rate / b), RATE),
                    "-c:a", "pcm_s16le", "-f", "wav", target],
                   check=True, capture_output=True, timeout=600)
    return {"bounce_start_ns": t0_ns + int(round((a - MIC_LATENCY_S) * NS_PER_SECOND)), "drift_ppm": 0,
            "anchor": SOURCE, "confidence": "high", "mic_ppm": round((b - 1) * 1e6, 1)}
