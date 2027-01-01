# Measurements

What was measured on the rig, and what it settled. Each result is from its date and wasn't repeated after later changes. Code comments that cite a "spike" (E1, B-S3 and so on) mean the tests here.

## Recording on the Zero 2 W

**The default denoise drops frames** (2026-11-14, 60 s on all four cameras, 1800 frames expected):

| Denoise | Dropped frames per camera |
|---|---|
| `cdn_fast` (default) | 97 to 129 |
| `cdn_off` | **0**, also over 62 minutes |
| `off` | 0, but noisier, so 10–11 Mbps instead of 7–9 |
| `cdn_hq` | about 800 |

The image processor runs at a low clock under normal load. The bitrate and the SD card made no difference.

**How to stop `rpicam-vid`** (spike S2, 600 runs, 2026-11-14): SIGINT gave 200 clean exits out of 200. It can still crash as it exits, after everything is written.

**First-frame time** (spike S1, 2026-11-14): `--metadata` gives the wall-clock time of every frame. Four synced cameras agreed within 18 µs.

**A still** (spike B-S3, 2026-11-16): 0.6 s with fixed settings. The camera is busy meanwhile, so never during a take.

**Opening a camera very often** can freeze its driver: cam2 hung after about 590 stills in a day and needed a reboot (2026-11-16).

## Camera sync

- **62 minutes, four cameras** (2026-11-14): no dropped frames and no drift between 25 and 61.5 minutes, read from a stopwatch to about 17 ms. One camera had started exactly one frame early.
- **Three takes of 5, 5 and 30 minutes** (2026-11-14): starts within 17 to 32 µs. The stopwatch read the same on all four cameras at all 8 moments checked, also after dropped frames.
- **Late starts** (2026-11-14 and 11-16): a client reported "Sync achieved" while up to 21 s late, usually around Wi-Fi trouble. Hence the check and restart after REC.
- **Occasional stalls:** 60 of 216,116 frames in the 30-minute take, in stalls of 67 to 733 ms. The cause was never found.

## Frame rate

The sensor's frame length moves in steps, so the real rate is **30.011 fps** (+1.28 s an hour against exactly 30) or 29.987 (−1.61). Against claps in the DAW's recording, 389 and 465 s apart, video at its real times was 12 and 29 ms off. Stamped as exactly 30 fps it would have been about 130 ms off (2026-11-14).

## Network

| What | Carried without trouble |
|---|---|
| Four Pis to the hub, 2.4 GHz | 30 Mbps for 10 minutes, nothing lost (2026-11-14) |
| One Pi's take being copied | About 20 Mbps (2026-12-29); all four at once 18 in total (2026-11-14) |
| Six phones sending their recordings, 5 GHz | 96 Mbps for 7.5 minutes (2026-12-07) |

- With Wi-Fi power saving on, the sync clients lost 30 frames in 13 minutes under load. With it off, 5.
- At −72 dBm a camera's ping was 2 to 5 seconds. At −36 dBm it was milliseconds (2026-11-15).
- Copying is limited by the air, not by SSH encryption: the Zeros' CPUs were idle.
- Chrony keeps the cameras within 13 to 144 µs of a wired hub (0.1 to 2.5 ms when the hub was on Wi-Fi).

## Ingest

**Copying at real frame times** (spike E1, 2026-11-16): every frame within 0.007 ms of the manifest, gaps included, on Pis and a phone. Safari and Chrome play the files correctly.
- The first frame's offset is in an edit list. It's only exact with `-movie_timescale 90000`; the default rounds to a millisecond.
- `mkvmerge` always starts at 0, so the offset has to go on with ffmpeg's `-itsoffset`.

**How long it takes** (2026-12-08): about 1.15 s per camera per second of video, half of it Wi-Fi. A 9-minute take from 10 cameras was on the drive after about 1 h 40 min, and ready for the editor 35 minutes later.

**A stick pulled out mid-write** (2026-11-15) left only a `.part` file, and the filesystem damaged. The next write refused it until it was repaired.

## Phones

- **Capture delay** (Pixel 3, 2026-11-15): about 40 ms ± 15 behind the Pis, with no drift over 11 minutes. Frame times map to the hub's clock within 5 ms.
- **Dropped frames:** 3.8 % in the first 11-minute take. Automatic exposure in dim light can bring a phone under 30 fps.
- **White balance by hand:** Chrome offers 7 presets on a Pixel 9a, 2850 to 7000 K. None suits 2200 K bulbs.
- **Chrome loses its storage after a few GB of `Blob`s:** about 3 GB on a Pixel 3 or 3a, about 6.6 GB on a 9a, after which every save and upload failed (2026-12-07). Pieces are plain bytes now, and the tripod page reloads itself between takes.
- **Uploading beside a LIVE stream** cut the stream from 8 to 0.4 Mbps (2026-12-27).
- **Chrome cleared three recordings** from a phone that was 98 % full (2026-12-27).

## Audio sync

- **The hub microphone's clock** runs 700 to 1900 ppm off, depending on the day: 0.17 to 0.46 s over 4 minutes. The time stamps remove it to about 1 ms (spike A2).
- **Music alone against claps** (spike A1, 2026-11-16): 13 ms apart on a sparse take. The first full-band session (12 minutes, 2026-11-27) synced by itself with high confidence, and its claps agreed.
- **Claps alone** (spike A3, 2026-11-16) place a whole recording, but not a 3-minute piece of one. On video a clap looks much like ordinary playing.
- **Video against sound:** 74 ms is taken off for the delay between sound and picture (`mic_latency_s`).
- **Beats** (2026-11-17): the tempo was right by ear in six of eight passages of jazz.

## Playing and rendering

**In the browser** (spike E2, 2026-11-16, a Mac with Chrome): five cameras at once, every frame shown, and any frame found in about 0.1 s.

**On the hub:**
- One ffmpeg with every shot open needed 541 MB for only 4 cuts. One decoder after another stays flat (spike E3).
- **What a render needs:** encoder 390 MB, two decoders 138 MB each during a dissolve, `hub-ingest` itself 95. With grain, vignette and denoise it peaked at 678 MB plus 79 MB of swap (2026-11-28).
- Two songs of 11 minutes took 8.4 and 12 s per second of video (2026-12-08).
- ffmpeg traps: `-shortest` buffers about 150 MB, a looped film overlay read as an input fills the memory, and an expression with more than 94 terms fails.

**Preview against render** (2026-11-17): the title sits within 1 to 2 px. Most effects are above 38 dB; the beat pulse is the loosest at 31.

### Camera moves

A push from 1.00 to 1.12 over 8 s on real footage, on the hub (2026-11-28). Jitter is the picture's unwanted movement from frame to frame:

| ffmpeg filter | Jitter (px) | Speed, 1 thread |
|---|---|---|
| no move | 0.03 | 48 fps, 89 MB |
| `zoompan` | 0.31 | 52 fps, 94 MB |
| `scale` and `crop` | 0.40–0.77 | |
| `perspective`, cubic (used) | 0.15 | 15 fps, 128 MB |

## Colour

The grey patch of the old calibration card, red over blue; higher is warmer (2026-11-27 and 11-28):

| Camera | Red / blue |
|---|---|
| Three Pixels on automatic | 1.6 to 1.75 |
| Pixel 9a at 2850 K, its lowest by hand | 3.0 |
| Pixel 9a at any other preset | 32 to 90 |
| Two Pis, as calibrated then | 2.6 to 3.6 |

- Shown to one phone after another, the card read 1.49 times apart (blue over green) on two identical Pixel 3a phones.
- **In LIVE**, gain and white balance change at once, without a gap in the stream (spike B-S1).
- **In the evening** the studio gives the cameras about 30 lux. More light would improve the picture more than any setting.

## LIVE and screens

- **20 minutes, saved as a take** (4 Pis, 4 phones, 2026-12-27): about 36,000 frames per camera, 0 to 51 dropped, Pis at 55 °C at most. All cameras saw the claps within about a frame of each other.
- **A camera's first picture** through the hub takes 0.4 to 1.0 s, so a change by hand comes 1.2 s after the press.
- **MediaMTX** uses about 1 % of the hub's CPU, because nothing is re-encoded.
- **A take's recordings as live streams** (2026-12-31, from the drive, watched on one Mac on 5 GHz Wi-Fi at −65 dBm): one and two at 16 Mbps were perfect, three lost some packets, five broke up. Two screens in full quality lost up to 24 % for a moment around a cut, when a third stream was on its way. Five 540p copies at 2 Mbps each were perfect. The hub used about 26 MB for each camera and little CPU.
- **Screens differ in how they like the look drawn** (2026-12-28 and 12-29). A Fire TV stick flickers black unless the video plays outside the page; a Samsung TV freezes if it does. `show/js/device.js` chooses.
- **Smaller pictures on a Samsung TV** (2027-01-01): 11 to 13 of 30 pictures a second with a look at 1080 lines, 14 to 16 at 720, 25 at 540.
- **What effects cost in a render** (2027-01-01, the hub, ms for each picture; x264 alone takes 86): to RGB and back 13 (with any effect); light leak 29 (was 197), TV tube 59 (was 107), halation 39 (was 47), glow 32, film overlay 17, projector 15, VHS 13, trails 12, clarity 9, vignette 6, the others 1 to 3. The masks cost next to nothing.

## Power and heat

- **Undervoltage** took the hub down several times in November, mostly during renders. The log's last line was "Undervoltage detected!". The present supply holds 5.04 V under full load.
- **The hub** peaks around 65 to 68 °C while encoding, with its fan on the lowest steps.
- **Memory limits** on services only work with `cgroup_enable=memory` in the hub's boot options; Raspberry Pi OS turns them off by default. The deploy sets it.
