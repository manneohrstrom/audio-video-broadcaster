"""Hub mic scratch recording (docs/design.md, "Time").

During every take the hub records its USB mic, so the DAW bounce can later be placed
in the take by matching audio against audio. The recording must be stamped against
the hub's clock, the clock the cameras' frames are stamped against, and the mic's own
sample clock drifts against it (spike A2 measures how much). So every 100 ms block is
stamped with CLOCK_REALTIME as it arrives; the matcher fits sample index -> hub time
from those stamps (the lower edge of the cloud: a block is never read before it was
captured), whatever the drift turns out to be.

Files, in <audio_dir>/<take>/scratch/ (copied to the drive by hub-ingest):
    scratch.wav         16-bit PCM as recorded
    scratch.times.tsv   "<first sample index of block>\t<hub time ns when read>" per block
    scratch.json        device, rate, channels, samples, start/stop times, problems
    arecord.log         arecord's own messages (overruns)
Both data files are *.part while recording. A recording left as .part (hubd killed
mid-take) is finished on the next start.

No mic plugged in, or arecord failing, never affects REC: it is logged and shown.
"""
import contextlib
import json
import os
import re
import struct
import subprocess
import threading
import time

SILENT_S = 5             # no sound data from the mic for this long: it has failed

DEFAULT_SCRATCH = {"enabled": True, "device": None, "rate": 48000, "channels": 1, "block_ms": 100,
                   # Mixer controls set (amixer sset) before every recording, e.g. {"Mic": 6,
                   # "Auto Gain Control": "off"}: a fixed level, so claps never clip and the level
                   # doesn't wander during a take. Names are the mic's own (amixer -c N scontrols).
                   "mixer": {}}


def card_of(dev):
    """ALSA card (name or number) of a device string like plughw:CARD=Device,DEV=0 or hw:2,0."""
    m = re.search(r"CARD=([^,]+)", dev or "") or re.match(r"^(?:plug)?hw:(\w+)", dev or "")
    return m.group(1) if m else None


def find_usb_mic(proc="/proc/asound"):
    """ALSA device of the first USB audio card with a capture device, or None."""
    try:
        with open(os.path.join(proc, "cards")) as f:
            cards = f.read()
    except OSError:
        return None
    for m in re.finditer(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s+USB-Audio", cards, re.M):
        n, ident = m.groups()
        if any(e.endswith("c") for e in os.listdir(os.path.join(proc, "card" + n)) if e.startswith("pcm")):
            return "plughw:CARD=%s,DEV=0" % ident
    return None


def wav_header(data_bytes, rate, channels, bits=16):
    """The 44 bytes that start a WAV file of this size and format."""
    block = channels * bits // 8
    return (b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVE" +
            b"fmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * block, block, bits) +
            b"data" + struct.pack("<I", data_bytes))


def finish_wav(part, final, rate, channels):
    """Write the real header into a .part WAV and rename it."""
    size = os.path.getsize(part) - 44
    size -= size % (2 * channels)
    with open(part, "r+b") as f:
        f.truncate(44 + size)
        f.seek(0)
        f.write(wav_header(min(size, 0xFFFFFFFF - 36), rate, channels))
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, final)
    return size // (2 * channels)


class Scratch:
    """The hub mic: records each take's sound, with the times its blocks were read."""

    def __init__(self, cfg, root, log, clock_ns=time.time_ns, popen=subprocess.Popen, find_device=find_usb_mic,
                 run=subprocess.run):
        self.cfg = dict(DEFAULT_SCRATCH, **(cfg or {}))
        self.root, self.log, self.clock_ns, self.popen, self.find_device = root, log, clock_ns, popen, find_device
        self.run = run
        self.stopping = False
        self.lock = threading.Lock()
        self.proc = self.thread = None
        self.take_id = self.error = None
        self.samples = 0
        self.started_ns = None
        self.heard_at = 0.0                   # when the last sound came in (monotonic)
        self.recover()

    def device(self):
        """The mic's ALSA device: the configured one, else the one found; None without a mic."""
        return self.cfg["device"] or self.find_device()

    def set_mixer(self, dev):
        """Apply cfg["mixer"] to dev's card. Returns problems (never raises)."""
        card, problems = card_of(dev), []
        for name, val in (self.cfg.get("mixer") or {}).items():
            try:
                r = self.run(["amixer", "-q", "-c", str(card), "sset", name, str(val)],
                             capture_output=True, text=True, timeout=3)
                if r.returncode:
                    problems.append("mixer %s=%s: %s" % (name, val, (r.stderr or "").strip()[-120:]))
            except Exception as e:  # noqa: BLE001
                problems.append("mixer %s=%s: %s" % (name, val, e))
        return problems

    def dir(self, take_id):
        """The take's folder for the recording."""
        return os.path.join(self.root, take_id, "scratch")

    def status(self):
        """Whether there is a mic and whether it records, for the hub page."""
        with self.lock:
            rec = self.thread is not None
            dev = self.device() if self.cfg["enabled"] else None
            error = self.error
            if rec and not error and not self.stopping and time.monotonic() - self.heard_at > SILENT_S:
                error = "no sound from the mic for %d s" % (time.monotonic() - self.heard_at)
            st = ("off" if not self.cfg["enabled"] else "error" if error else "recording" if rec else
                  "ready" if dev else "no mic")
            return {"state": st, "device": dev, "take_id": self.take_id if rec else None,
                    "seconds": round(self.samples / self.cfg["rate"], 1) if rec else None, "error": error}

    def start(self, take_id):
        """Start recording for a take.

        Never raises: hubd refuses REC without a mic, and stops a start whose mic isn't recording;
        LIVE goes on without it.
        """
        try:
            with self.lock:
                if self.thread is not None or not self.cfg["enabled"]:
                    return
                dev = self.device()
                if not dev:
                    self.error = None
                    self.log("scratch: no USB mic, take %s has no scratch recording" % take_id)
                    return
                d = self.dir(take_id)
                os.makedirs(d, exist_ok=True)
                mixer_problems = self.set_mixer(dev)
                for p in mixer_problems:
                    self.log("scratch: " + p)
                r, c = self.cfg["rate"], self.cfg["channels"]
                cmd = ["arecord", "-q", "-D", dev, "-f", "S16_LE", "-r", str(r), "-c", str(c), "-t", "raw",
                       "--period-time=10000", "--buffer-time=500000"]
                # stderr to a file: a long take's overrun messages could fill a pipe and stall arecord
                self.errlog = open(os.path.join(d, "arecord.log"), "wb")
                self.proc = self.popen(cmd, stdout=subprocess.PIPE, stderr=self.errlog)
                self.take_id, self.error, self.samples, self.stopping = take_id, None, 0, False
                self.started_ns = self.clock_ns()
                self.heard_at = time.monotonic()
                self.meta = {"take_id": take_id, "device": dev, "rate": r, "channels": c, "format": "S16_LE",
                             "started_ns": self.started_ns, "command": cmd, "mixer": dict(self.cfg.get("mixer") or {}),
                             "problems": list(mixer_problems)}
                self.thread = threading.Thread(target=self._run, args=(d,), daemon=True)
                self.thread.start()
            self.log("scratch: recording take %s from %s" % (take_id, dev))
        except Exception as e:  # noqa: BLE001
            with self.lock:
                if getattr(self, "errlog", None):
                    self.errlog.close()
                self.error, self.proc, self.thread = "start failed: %s" % e, None, None
            self.log("scratch: %s" % self.error)

    def _run(self, d):
        """The recording's thread: the mic's sound into the files until arecord ends."""
        try:
            self._record(d)
        except OSError as e:                  # a full or failing card
            with self.lock:
                self.error = "the hub mic's recording can't be written: %s" % e
                self.meta["problems"].append(self.error)
            self.log("scratch: %s" % self.error)
            with contextlib.suppress(OSError):
                self.proc.terminate()
        code = self.proc.wait()
        self._note_problems(d, code)

    def _record(self, d):
        r, c = self.cfg["rate"], self.cfg["channels"]
        block = r * self.cfg["block_ms"] // 1000 * 2 * c
        wav, tsv = os.path.join(d, "scratch.wav.part"), os.path.join(d, "scratch.times.tsv.part")
        with open(wav, "wb") as fw, open(tsv, "w") as ft:
            fw.write(wav_header(0, r, c))
            n = 0
            while True:
                b = self.proc.stdout.read(block)
                t = self.clock_ns()
                if not b:
                    break
                self.heard_at = time.monotonic()
                ft.write("%d\t%d\n" % (n, t))
                fw.write(b)
                n += len(b) // (2 * c)
                self.samples = n
                if n % (r * 10) < r * self.cfg["block_ms"] // 1000:      # about every 10 s
                    fw.flush()
                    ft.flush()

    def _note_problems(self, d, code):
        """What went wrong, from arecord's exit code and its messages, into the recording's notes."""
        self.errlog.close()
        try:
            with open(os.path.join(d, "arecord.log"), "rb") as f:
                err = f.read()[-4000:].decode(errors="replace").strip()
        except OSError:
            err = ""
        with self.lock:
            # arecord exits with 1 when it's stopped with SIGTERM: only a stop we didn't ask for is a problem
            if code not in (0, -15, 143) and self.take_id and not self.stopping and not self.error:
                self.error = "arecord stopped (code %s): %s" % (code, err[-200:])
                self.meta["problems"].append(self.error)
                self.log("scratch: %s" % self.error)
            if "overrun" in err.lower():
                self.meta["problems"].append("overruns: %s" % err[-200:])

    def stop(self):
        """Stop and finish the files. Never raises."""
        with self.lock:
            proc, thread, take = self.proc, self.thread, self.take_id
        if thread is None:
            return None
        silent_s = time.monotonic() - self.heard_at
        self.stopping = True
        try:
            proc.terminate()
        except OSError:
            pass
        thread.join(10)
        try:
            proc.kill()
        except OSError:
            pass
        with self.lock:
            meta = self.meta
            meta["stopped_ns"] = self.clock_ns()
            if silent_s > SILENT_S and not self.error:
                meta["problems"].append("no sound from the mic for the last %d s" % silent_s)
            self.proc = self.thread = None
            self.take_id = None
        try:
            meta["samples"] = self._finish(self.dir(take), meta)
            self.log("scratch: take %s, %.1f s recorded" % (take, meta["samples"] / meta["rate"]))
        except Exception as e:  # noqa: BLE001
            self.error = "finishing the scratch files failed: %s" % e
            self.log("scratch: %s" % self.error)
        return meta

    def _finish(self, d, meta):
        n = finish_wav(os.path.join(d, "scratch.wav.part"), os.path.join(d, "scratch.wav"),
                       meta["rate"], meta["channels"])
        os.replace(os.path.join(d, "scratch.times.tsv.part"), os.path.join(d, "scratch.times.tsv"))
        meta["samples"] = n
        tmp = os.path.join(d, "scratch.json.tmp")
        with open(tmp, "w") as f:
            json.dump(meta, f, indent=1)
        os.replace(tmp, os.path.join(d, "scratch.json"))
        return n

    def recover(self):
        """Finish recordings left as .part by a hubd that died mid-take."""
        if not os.path.isdir(self.root):
            return
        for take in os.listdir(self.root):
            d = self.dir(take)
            if not os.path.exists(os.path.join(d, "scratch.wav.part")):
                continue
            meta = {"take_id": take, "rate": self.cfg["rate"], "channels": self.cfg["channels"],
                    "format": "S16_LE", "problems": ["hubd stopped during the take; recording ends early"]}
            try:
                if not os.path.exists(os.path.join(d, "scratch.times.tsv.part")):
                    open(os.path.join(d, "scratch.times.tsv.part"), "w").close()
                self._finish(d, meta)
                self.log("scratch: finished leftover recording of take %s" % take)
            except OSError as e:
                self.log("scratch: leftover recording of take %s: %s" % (take, e))
