# How it works, and why

The design as it is built. The [main README](../README.md) shows how to use the rig, [measurements.md](measurements.md) has the numbers behind the choices here, and [changes.md](changes.md) says when things changed. Where this page and the code disagree, the code wins.

## The shape of it

- **Cameras only capture.** Each Raspberry Pi Zero 2 W with a Camera Module 3 Wide records to its own SD card, or streams. Phones do the same from a web page.
- **The hub does everything else:** a Raspberry Pi 5 on wired Ethernet with the clock, the control pages, ingest, sync, the editor, renders and uploads.
- **Any browser is the screen.** No app and no cloud, except two optional services: YouTube uploads and the smart cut (Gemini).

The hub runs three services, so slow work can't disturb a take: `hubd` (pages and control), `hub-ingest` (ingest, sync, renders) and `hub-upload` (YouTube). They're described in [hub/README.md](../hub/README.md), the camera agent in [node/README.md](../node/README.md).

## What the hardware allows

| Part | Limit | What follows |
|---|---|---|
| Zero 2 W's H.264 encoder | 1920×1080 at 30 fps | 1080p30 is the ceiling, for takes and LIVE |
| Zero 2 W's CPU and memory | 4× Cortex-A53 at 1 GHz, 512 MB | Capture and store only. Even the default denoise drops frames, so it's off (`--denoise cdn_off`) |
| Zero 2 W's Wi-Fi | 2.4 GHz only, shared by all cameras | The real bottleneck: it limits LIVE's bitrate and how fast takes come in |
| Camera Module 3 Wide | 1080p is scaled from the 2304×1296 mode (56 fps at most) | The full field of view, with room over 30 fps for the sync |
| Wide lens | Sharp from about 1 m to infinity | One fixed focus per camera, no autofocus |
| Pi 5 (1 GB) | No hardware video encoder, little memory | Ingest copies instead of re-encoding; renders are slow and one job runs at a time |

## A take

One REC / STOP for everything. The cameras use the software sync built into `rpicam-vid`: all but one start as clients and wait, then the last starts as the server, and they agree on a moment to begin.

- **Checks first.** REC refuses, with the reason, if an online camera isn't clock-synced, is hot, throttled or short of space, or if the hub has no working microphone. Cameras that are offline are left out with a warning. Phones never block REC.
- **Red only when in sync.** A client can report "Sync achieved" while starting late. The hub compares every camera's start; more than a frame out, it starts again by itself, up to twice, then records with a warning. Each start uses its own network port, so a late packet from the previous one can't confuse it.
- **Raw H.264** at about 16 Mbps, with every frame's time in a separate file. A raw stream survives a power cut; an MP4 may not.
- **The camera's manifest** has the wall-clock time of its first frame, the frame count, the gaps (dropped frames) and a checksum.
- **`rpicam-vid` sometimes crashes as it exits**, after everything is written. Takes are stopped with SIGINT, which makes that rare, and the frame times are rebuilt from the metadata if they're lost.
- **Settings are fixed for the whole take**, on every Pi. See [colour.md](colour.md).

## Time

Everything lines up through one clock: the hub's. Four rules follow, and they matter more than anything else in the code.

1. **Every Pi takes its time from the hub** (chrony), and a phone's page measures its offset to the hub.
2. **Cameras are aligned by the wall-clock time of their first frame**, never by frame number. Even with camera sync, one camera can start a frame early.
3. **Every frame keeps its real time.** The sensor runs at about 30.011 fps. Stamped as exactly 30, video would drift 1.3 s an hour against the audio.
4. **A dropped frame never shifts the frames after it.** It becomes one long frame, and is listed in the manifest's `gaps`.

The render puts frames onto an exact 30 fps grid, locked to the mix. That happens once, on the finished cut.

**Audio.** The hub records its USB microphone during every take and matches your mix (the *bounce*) to that recording. The microphone's own clock is far off, so each 100 ms is stamped with the hub's time. If the hub isn't sure of the match it says so, and you place the audio by hand in the editor. [editor.md](editor.md#audio-and-sync) has the details.

**Phones** have a fixed delay of about 40 ms between capture and the page. It's corrected with one value per model.

## LIVE and the show

- **The Pis stream** RTSP over TCP at about 5 Mbps from MediaMTX; phones send WebRTC, up to 8 Mbps. A MediaMTX on the hub passes it on untouched.
- **Five feeds** (user, 2026-12-31). Each cuts by itself, with its own cameras and shot lengths, or is fixed to one camera. Every screen is on one feed, or on none the first time it's opened. Each has its own name, look, and cut or dissolve (user, 2027-01-01).
- **The hub knows each screen** by an id its browser keeps, one per window (`static/show/js/screen-id.js`), and remembers its name, feed and sound delay while it's away. The pages list only the open ones (user, 2027-01-01).
- **The hub decides** which camera each feed is on, when it changes and the look (`hub/hubd/show.py`, `feed.py`). You steer it from the show view, usually on a phone, or leave it to the auto-cut. No page has to stay open.
- **Screens** (`/screen`, any browser, any number) fetch one camera at a time (two with the colour key, which shows one through the dark of another) and apply the look themselves. The hub fetches each Pi's stream once, however many screens show it.
- **Screens take turns at a change**, about a second apart, so that only one at a time needs two streams. The auto-cuts of different feeds avoid each other's changes for the same reason. A straight cut needs the second stream too: a new camera takes up to a second to give a picture.
- **A playlist of edits can play instead of LIVE** (user, 2026-12-31 and 2027-01-01; `hub/hubd/playlist.py`, `playback.py`), round and round. An item is an edit as it is now or as a checkpoint kept it, and plays from its in point to its out point; the cuts and the look are the show's. The recordings are H.264 a browser can show, so the hub sends them on without re-encoding, through the same MediaMTX. Every camera follows one clock, and `take.json` says when each file began (a phone starts seconds before the Pis), so all show the same moment. A picture can only begin at a keyframe: the Pis have theirs together, every 2 s, the phones one a second. So a round begins at the in point or up to 2 s before it, wherever the cameras together get their pictures soonest, and stays silent until the in point. The next item is made ready before this one ends. REC and LIVE stop it.
- **Its sound** (user, 2026-12-31; `playback_sound.py`) is the edit's audio, at the place it has in that edit, on the feeds that have sound. It isn't in the video streams, so a cut never touches it: the hub unpacks it into one file as long as a round, and the screen plays it piece by piece by the hub's clock (`static/show/js/take-sound.js`). For that every camera's stream has to start exactly on time, which `playback_feed.py` sees to. What the hub can't know is the delay of a TV or speaker: that is set by ear, for each screen.
- **LIVE looks the same as a take.** Every picture setting goes to both.
- **LIVE can be saved as a take** (on by default). Each Pi records its own stream, each phone keeps a copy of the video it sends (up to 8 Mbps; a take without LIVE is 16). A phone encodes only once that way: two at a time was too much for a Pixel 3 and a 3a. The copy is taken just before sending, so what the Wi-Fi loses on the way isn't lost in it, but while the connection is down there is a gap. A sent frame doesn't say when it was captured, so the page finds its camera frame (`hub/hubd/static/phone-sent.js`) and the sync is as in any take. **LIVE has priority:** nothing that goes wrong with the recording, a full card included, may stop or degrade it. A phone sends its recording only after LIVE, because uploading beside the stream ruined the picture. There's no camera sync here; the clocks line the cameras up.

## Phones as cameras

- A web page, no app: `/phone/tripod` for phones in brackets (a dark screen, nothing to press), `/phone` for handheld ones. Chrome gives a page the camera over plain HTTP only after a one-off setting ([runbook](runbook.md#phone-as-a-camera-offline-takes)).
- A phone is known by an id its Chrome keeps (`phone-k7q2`), and can be given a name.
- During a take it uploads in pieces of about 2 s to the hub's SD card, and keeps each on the phone until the hub has it. After a Wi-Fi drop or a reload it sends the rest.
- Dropped frames are tolerated and marked, not repaired.
- iPhones don't work: their browsers lack a capture feature the page needs.

## Ingest

After 30 quiet minutes, or on **ingest now**, the hub collects each take. For each camera: pull, check the checksum, copy into a `.mov` with real frame times and a time-of-day timecode, verify every frame's time, write to the drive, mark as verified. A phone's pieces are joined first.

- **Copied, not re-encoded** (`-c copy`). The older way, re-encoding onto an exact 30 fps grid, is still there as `video_timing: conform`.
- **It stops the moment you press REC or LIVE**, and picks up where it was.
- **A copy from a camera that fails is shown at once,** and tried again while the other cameras are still being copied, else in the next round.
- **A camera deletes its copy as soon as the hub has verified its own on the drive.** Until then it keeps it.
- **Rough sections:** any 2 seconds missing 3 frames or more are marked, so an edit can avoid them.
- A step that fails three times in a row is given up on and shown, and the recording stays on the camera.

Afterwards the hub makes what the editor needs: timeline thumbnails, small 540p copies and movement readings. These stay on its SD card.

## The drive is the record

The USB drive is exFAT, labelled `STUDIO`. Everything lasting about a take is in its folder: the cameras' `.mov` files, `take.json`, `audio/` and `edits/`.

- **Delete the folder and the take is gone** from the hub too, within about ten minutes. Plug the drive into another hub and its takes appear there.
- **The hub's SD card has only copies and work in progress:** phone uploads, videos waiting for YouTube, thumbnails and preview copies. It also keeps the hub's own settings.
- **Mounted only when needed:** read-write while writing, read-only while something is played (and for 5 minutes after), otherwise not at all. So it can usually be pulled safely; **eject drive** makes sure.
- **Files are written as `.part`** and renamed once checked. exFAT has no journal, so the drive is also checked when plugged in and before every write.
- **The hub deletes from it only when asked:** *delete take* and *delete edit*, each after a confirmation.
- Only a drive with that label is ever written to.

**Recording time** is limited by the cameras' cards and the hub's SD card, not by the drive. The page shows how long the next take can be, and the hub stops a take before space runs out.

## One thing at a time

The hub has 1 GB of memory, and a render alone needs most of what `hub-ingest` is allowed (700 MB). So its work is one queue, in this order:

1. **Audio** (syncs, beats, copies to the drive): seconds, and someone is waiting. A render suspends itself for it.
2. **Videos and stories**, in the order they were asked for.
3. **Ingest and preview copies**, which make way for both.

Recording and LIVE come before all of it. A render that needs more memory slows down on swap instead of taking the hub with it. Uploads run beside the queue, in their own service.

## Network, power and heat

- **Wi-Fi:** aim for −60 dBm or better at each camera, on a quiet 2.4 GHz channel. Power saving must be off on the Pis; with it on, sync messages arrive late and frames are lost. The router has to pass multicast.
- **Phones and screens belong on 5 GHz**, out of the cameras' way. The screens have an access point of their own (see the [runbook](runbook.md#a-wi-fi-for-the-screens)).
- **Power:** a proper supply for every Pi. Two supplies that were too weak crashed the hub during renders.
- **Heat:** the Pis throttle at 80 °C. The cameras stay in the 40s and 50s; the hub needs its fan for renders.
- **Everything is installed by Ansible** with pinned versions, so an update can't change how the cameras behave. See [versions.md](versions.md).

## Roads not taken

| Option | Why not |
|---|---|
| MediaMTX for takes as well as LIVE | Starts snap to the next keyframe, and nothing keeps the cameras in step |
| A timed start on synced clocks, no camera sync | Each camera runs on its own clock, so the frames slide against each other. Only LIVE saved as a take works without the sync, lined up by frame times |
| Our own camera program (Picamera2) | More code to own; `rpicam-vid` turned out to be good enough |
| Setting the sensor to exactly 30 fps | It moves in steps: 30.011 or 29.987, nothing between |
| Re-encoding at ingest | About an hour of work per camera-hour, for what the render does anyway |
| HTTPS on the hub | A one-off Chrome setting per device does the job |
