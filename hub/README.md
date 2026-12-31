# hub/: the studio hub

Everything that runs on `studio-hub`, a Raspberry Pi 5 (1 GB) on wired Ethernet. The hub is the brain of the rig: the cameras only capture, and any computer's browser is the screen. For parts, assembly and the workflow, see the [main README](../README.md).

It runs three independent services, so slow work can never disturb a take:

| Service | Code | Job |
|---|---|---|
| **`hubd`** | `hubd/` | The web pages and control API: REC / STOP / LIVE, phones, the show on the screens, the Pis' picture, health, names, camera roles, audio uploads, editor projects, checkpoints and the smart cut, the hub mic, the recording light |
| **`hub-ingest`** | `ingest/ingest.py` and its modules | Pulls takes (and joins phones' pieces), verifies them and writes them to the drive; syncs bounces; finds beats and movement; makes thumbnails and editing proxies; renders videos; deletes takes when asked |
| **`hub-upload`** | `ingest/youtube_upload.py` | Uploads finished videos marked "YouTube", one at a time, as private videos |

The hub is also the **clock** for the whole rig (chrony, `chrony/studio-hub.conf`). Every camera and phone stamps its frames against the hub's time, which is what lets takes from different cameras line up.

## What's here

### `hubd/`: control and web pages

| Path | What it is |
|---|---|
| `hubd.py` | Control service, port 80 (IPv4 and IPv6) |
| `request_guard.py` | Refuses requests from other websites (Host and Origin checks) |
| `phones.py` | Phone cameras: who's ready, chunk uploads during a take, checking every piece arrived |
| `sharpness.py` | Focus help: how sharp the middle of a still is (OpenCV) |
| `budget.py` | Record-time estimate; stops a take that runs out of space |
| `show.py`, `relay.py`, `traffic.py` | The show: which camera the screens are on, the auto-cut and the look; LIVE's video through the hub's MediaMTX; what each camera sends and each screen gets (the signal map) |
| `live_record.py` | LIVE saved as a take |
| `audio.py` | Audio uploads: edits (songs in the code) and their audio files per take, resumable |
| `scratch.py` | The hub mic: records every take, stamped with the hub's clock |
| `hub_mic.py` | The hub mic's recording as a new edit's first audio |
| `editor_projects.py` | What the editor loads and saves for each edit |
| `audio_position.py` | Where an edit's audio sits: placed by hand, by the automatic sync, or the best guess |
| `checkpoints.py`, `checkpoint_files.py` | Checkpoints: making, restoring, "Update with latest audio"; the files (shared with `ingest/`) |
| `footage.py` | When a camera has a picture: holes (it stopped) told apart from dropped frames |
| `ai_cut.py`, `ai_cut_prompts.py`, `ai_cut_place.py`, `gemini.py` | The smart cut: Gemini listens to the bounce and cuts the song; the prompts and schemas; its cuts placed on bars and beats; the AI Studio client |
| `camera_tags.py` | What each camera shows (instruments, shot, note), now and per take |
| `names.py` | Names given to cameras, phones and takes |
| `health_history.py` | Recent health readings for the monitor's charts |
| `lamp.py` | The recording light (Tasmota or ESPHome bulb) |
| `notify.py` | Notifications to a phone through ntfy |
| `static/hub/` | The hub page (Preact + htm): deck, show, monitor, cameras and archive views (each take's card has a moment from its own video behind it, `moments.js`) |
| `static/show/` | The screens in the room (`/screen`) |
| `static/editor/` | The editor (Preact + htm): Cut, Look, Video and Story steps, and Sync |
| `static/shared/` | What the two share: design tokens, icons, vendored libraries and fonts |
| `static/phone.html` | The phone page (plain JS): `/phone` for handheld, `/phone/tripod` for phones in brackets |
| `tests/` | Unit tests with fake cameras, phones and mic; `tests/editor/` and `tests/hub/` test the editor's and the hub page's JavaScript |

### `ingest/`: the slow work

| Path | What it is |
|---|---|
| `ingest.py` | The worker: ingest, drive handling and the job queue |
| `phone_join.py` | A phone's first ingest step: its uploaded pieces joined into one recording, with the timing that lines it up with the Pis |
| `audiosync.py` | Places a bounce on the take by matching it to the hub mic's recording |
| `beats.py`, `motion.py` | Beats and bars of each bounce (the smart cut places its cuts on them); movement per camera (still made with ingest; nothing reads it since the rule-based cut was removed) |
| `thumbnails.py`, `proxies.py` | Timeline thumbnails and 540p editing copies, kept on the hub's SD card |
| `edit_render.py` | Renders the editor's edit |
| `camera_move.py` | Camera moves: a shot's slow push in, pull out or drift, in the render |
| `story_render.py` | Its Instagram story: the same render, a 9:16 slice per camera, 1080x1920 |
| `look_render.py`, `grade.py`, `title_render.py` | The look and the title in the render, matching the editor's preview |
| `render.py` | The older quick mix: a new camera every 10 s |
| `video_thumbnail.py` | A video's YouTube thumbnail |
| `drive_records.py` | The drive as the record of every take |
| `forecast.py` | The archive's "all done by" |
| `notices.py` | What the notifications say |
| `youtube_upload.py` | The `hub-upload` service |
| `tests/` | Unit tests (some run real ffmpeg) |

### The rest

| Path | What it is |
|---|---|
| `brand/` | The source logo for the video border |
| `tools/clap_check.py`, `tools/sync_check.py` | Sync checks from claps |
| `tools/beat_clicks.py` | Hear what the beat finder found |
| `tools/add_overlay.py` | Add a film overlay (grain, dust, light leak) for the editor; none ship with the repo |
| `tools/make_brand_frame.py` | Rebuild the border and logo images |
| `systemd/` | The three services |
| `mediamtx/mediamtx.yml` | MediaMTX on the hub: passes LIVE's video on to the screens, no re-encoding |
| `chrony/studio-hub.conf` | Time server config. Its `allow` line must match your network. |
| `spike/` | Experiments kept for reference, not deployed |

## hubd: what happens when you press REC

1. **Checks:** offline cameras are left out with a warning, and at least one must be online. Each online camera must be clock-synced, under 70 °C, not throttled, with Wi-Fi power saving off and an hour of free space, there must be a hub mic, and there must be at least 2 minutes of recording space overall. If a check fails, REC is refused and the page says which camera and why. Phones never block REC.
2. Live mode is stopped if it was on, and no new stills are taken.
3. The hub mic starts recording. If it doesn't, the take is stopped and the page says why.
4. All cameras except one are armed as sync **clients**, each with the hub's settings for that camera (the shared gain and colour gains, its focus). After 2 s the last one is armed as the sync **server** (cam1 by default). Ready phones start too.
5. hubd waits until every camera reports recording. If sync doesn't happen within 20 s, the take is aborted. If a camera started more than a frame out, hubd restarts the take by itself, up to twice, then records with a warning.
6. **STOP** stops all cameras in parallel, then the mic, and shows a summary: start spread, frame counts, dropped frames and sync warnings.

If hubd restarts mid-take, it picks the running take back up. The cameras carry on regardless. If the hub's or a camera's space runs out, hubd stops the take itself.

### API (main calls)

The routes are all in `hubd/hubd.py`. None need a login. A request is answered only if its `Host` is a local name or IP address and its `Origin`, if it has one, is the hub's own (`hubd/request_guard.py`); tools like curl send no `Origin`.

| Call | What it does |
|---|---|
| `GET /api/status` | Rig state, every camera's and phone's status, record-time estimate, camera settings, hub mic, recording light |
| `GET /api/history` | Recent health readings |
| `GET /api/takes`, `GET /api/ingest` | Take log; ingest, drive, audio, render and upload status |
| `POST /api/rec`, `POST /api/stop` | Start and stop a synced take |
| `POST /api/live`, `POST /api/live/record-too` | Live mode on or off (`{"on": true}`); whether the next live session is saved too |
| `/api/show`, `/api/show/screen`, `/api/live/watch/<camera>` | The show: its state and buttons, a screen reporting in, a camera's picture for a screen |
| `GET /api/snap/camN.jpg` | A still from a camera, with its settings |
| `POST /api/camera/camN/settings` | Change a camera's focus, gain or colour gains |
| `POST /api/picture` | The Pis' picture: the same gain and colour gains (`{"gain", "awb_gains": [red, blue]}`) for every Pi; idle or LIVE only |
| `POST /api/snap/phones`, `GET /api/snap/phone/<id>.jpg` | Ask the phones for a still; fetch one |
| `POST /api/phone/<id>/identify`, `POST /api/phone/<id>/reload` | Flash a phone's screen; reload its page between takes |
| `POST /api/names` | Name a camera or take |
| `POST /api/camera-tags`, `/api/camera-tags/instrument`, `/api/camera-tags/take` | A camera's role now; a new instrument to pick from; a camera's role in one take |
| `POST /api/ingest/start`, `POST /api/drive/eject` | "ingest now"; eject the drive |
| `POST /api/takes/<take>/delete` | Delete a take from the drive, the hub and the cameras |
| `/api/audio/<take>/...` | Edits and their audio: add, rename, delete, upload (see `hubd/audio.py`) |
| `POST /api/sync` | Run the automatic sync again (no button on the pages) |
| `/api/editor/...` | The editor: load and save, checkpoints and restoring them, the latest audio, waveform, Generate video and Generate story video |
| `/api/ai-cut/...` | The smart cut: settings, models, a song's prompt preview, runs |
| `POST /api/render` | The older quick mix (no button on the hub page) |
| `GET /api/youtube` | Whether the hub is signed in to YouTube |
| `GET /api/lamp`, `POST /api/lamp/preview` | Recording light status; show a look for a few seconds |
| `/api/phone/...` | The phone pages' own calls |
| `/media/...`, `/media-audio/...`, `/media-scratch/<take>`, `/media-proxy/...` | Footage and videos from the drive; audio tracks, the hub mic's recording and editing proxies from the hub (all seekable) |

## hub-ingest: when the rig is idle

It starts after 30 minutes with no take or live session, or when you press **ingest now**, and only with the `STUDIO` drive plugged in. Without the drive, Pi takes wait on the cameras. For each take and each camera, it does the steps below. Each step is saved, so it resumes after a pause, a crash or a pulled drive.

1. **Pull** the take with `rsync` over SSH, from all cameras in parallel. The hub's key can only *read* the takes folder on the cameras. A phone's take is already on the hub, in the pieces it uploaded: its first step (**Join** in the archive, `phone_join.py`) joins them into one recording and works out its timing against the hub clock.
2. **Check** the video against the camera's sha256 (a phone's: its frame count against its manifest).
3. **Convert** (the "conformed" step): copy the H.264 into a `.mov` without re-encoding, with **every frame at its real capture time** and a time-of-day timecode. This is the subtle part:
   - The sensor really runs at about 30.011 fps, and Wi-Fi hiccups occasionally drop frames.
   - Stamping every frame as exactly 1/30 s would drift about 1.3 s per hour against the studio audio, and each dropped frame would shift everything after it.
   - So each frame keeps its real time; a dropped frame becomes one long frame. The render puts frames onto an exact 30 fps grid, locked to the bounce.
   - The older way, re-encoding onto an exact 30 fps grid at ingest, is still there as `video_timing: conform`.
4. **Verify** the result: every frame's time against the manifest (gaps included), the timecode, and a full decode.
5. **Write** to `STUDIO/takes/<YYYY-MM-DD>_<take>/<cam>.mov`. Files are written under a temporary `.part` name, flushed to disk, checked, then renamed. A pulled drive leaves only `.part` files, never a half-written `.mov`.
6. **Mark verified** on the camera, which then deletes its copy. Each camera is marked as soon as its own `.mov` is safely on the drive, so from then on the drive holds the only copy. `take.json` (manifests, rough sections) is written once every camera is on the drive.

The other jobs. Everything goes one at a time, by priority: audio, then videos, then ingest and preview copies. A render suspends itself while audio is handled, and ingest makes way for both.

| Job | When it runs |
|---|---|
| Automatic sync, beats | At once on a quiet rig, also in the middle of a render. Neither needs the drive. |
| Copy audio and mic recordings to the drive | At once on a quiet rig, with the drive in |
| Delete take, delete edit | As soon as the rig is quiet, with the drive in if any of it is there |
| Thumbnails | After ingest, or at once when the editor opens a take without them |
| Editing proxies, movement | With ingest, for every ingested take, newest first |
| Render (**Generate video**, **Generate story video**) | Queued, then run in the order asked as soon as the rig is quiet, without the 30-minute wait. Each is made from its checkpoint: the edit as it was when the button was pressed. It needs the take on the drive. The finished file is checked and written to `takes/<take>/edits/<song>/`, never replacing an older video. |
| YouTube upload | `hub-upload`, after the video is on the drive, whenever no take or LIVE is running |

**It pauses the moment you press REC or LIVE.** rsync is stopped and later resumes from partial files, and ffmpeg is suspended. Ingest never competes with a take for Wi-Fi or CPU.

### The `STUDIO` drive

- Only a drive labelled `STUDIO` is ever written to.
- It's checked (`fsck.exfat`) each time it's plugged in and before every write, and refused if it isn't clean.
- It's mounted at `/mnt/studio` read-write only while writing or deleting, read-only while it's being read, and otherwise unmounted. **eject drive** unmounts it and powers it down.
- **The drive is the record:** a take deleted from it on a computer disappears from the hub, and a drive moved to a new hub brings its takes along.
- **The hub deletes from the drive only when asked,** with the archive's **delete take** or the bin under an edit (that edit's audio, checkpoints and videos), after a confirmation. Videos already on YouTube stay there.

hubd and hub-ingest talk through files in `/var/lib/hubd/ingest/`: ingest writes `state.json`, and hubd drops command files into `commands/`. Uploads and mic recordings wait in `/var/lib/hubd/audio/` until they're on the drive.

## Branding

"Brockley Live" is the original band's name. To use your own:

| Where | What to change |
|---|---|
| `hubd/static/hub/index.html`, `hubd/static/hub/js/components/App.js` | The hub page's title and name |
| `hubd/static/editor/index.html`, `hubd/static/editor/js/components/TitlePanel.js` | The editor's title and labels |
| `BRAND_TEXT` in `hubd/static/editor/js/title/title-layout.js` **and** `ingest/title_render.py` | The title sequence. Change both, or the preview and the render differ. |
| `SLICE_WIDTH` in `hubd/static/editor/js/story.js` **and** `ingest/story_render.py` | The story's slice. Change both, or the preview and the render differ. |
| `brand/brockley-live-logo.png` | Replace the logo, then run `python3 hub/tools/make_brand_frame.py` from the repo root |

Some tests check the original name and logo.

## Tests

From the repo root. They need Python 3 with NumPy and Pillow, ffmpeg, and Node.js.

```sh
(cd hub/hubd   && python3 -m unittest discover -s tests)
(cd hub/ingest && python3 -m unittest discover -s tests)
(cd hub/hubd   && node --test tests/editor/*.test.mjs tests/hub/*.test.mjs)
```
