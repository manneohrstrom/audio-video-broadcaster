# hub/hubd/: the control service

`hubd` is the rig's brain: it runs on the hub all the time, starts and stops the cameras, and serves the web pages and their API. Slow work isn't done here but in [`../ingest/`](../ingest/README.md), a service of its own, so that nothing can disturb a take. What happens on REC, and the API's main calls, are in [`../README.md`](../README.md).

Plain Python from Raspberry Pi OS, no framework. Ansible copies the modules by name: **a new one must be added to the list in `deploy/roles/hubd/tasks/main.yml`**, or hubd won't start.

## The service and the rig

| File | What it is |
|---|---|
| `hubd.py` | The service, port 80: the rig's state, REC / STOP / LIVE, and the HTTP API |
| `request_guard.py` | Refuses requests from other websites (Host and Origin checks) |
| `budget.py` | How long the rig can keep recording; stops a take that runs out of space |
| `scratch.py` | The hub mic: records every take, with the hub clock's times |
| `phones.py` | Phones as cameras: who's ready, uploads in pieces, checking that every piece arrived |
| `camera_tags.py` | What each camera shows (instruments, shot, note), now and per take |
| `names.py` | Names given to cameras, phones and takes |
| `sharpness.py` | Focus help: how sharp the middle of a still is (OpenCV) |
| `health_history.py` | Recent health readings for the monitor's charts |
| `lamp.py` | The recording light (a Tasmota or ESPHome bulb) |
| `notify.py` | Notifications to a phone through ntfy (copied to the other services too) |

## LIVE and the show

| File | What it is |
|---|---|
| `show.py` | The show: five feeds, and the screens: their names and which feed each is on |
| `feed.py` | One feed: the camera it's on, its auto-cut, its look, and its screens' turns |
| `playlist.py` | The edits that play on the screens instead of LIVE, and going on to the next |
| `playback.py`, `playback_feed.py`, `playback_sound.py` | One edit on the screens; one camera's file sent to MediaMTX; its sound |
| `relay.py` | LIVE's video through the hub's MediaMTX, and the small stills on the show's buttons |
| `live_record.py` | LIVE saved as a take |
| `screens_wifi.py` | Who is on the screens' own Wi-Fi: asks its access point (for the signal map) |
| `traffic.py` | What each camera sends and each screen gets (the monitor's signal map) |

## Edits

An edit is called a `song` in the code, in file names and in URLs.

| File | What it is |
|---|---|
| `audio.py` | The edits of each take and their uploaded audio; uploads can be resumed |
| `hub_mic.py` | The hub mic's recording as a new edit's first audio |
| `audio_position.py` | Where an edit's audio sits: placed by hand, by the automatic sync, or the best guess |
| `editor_projects.py` | What the editor loads and saves for each edit |
| `checkpoints.py`, `checkpoint_files.py` | Checkpoints: making and restoring them; their files (shared with `../ingest/`) |
| `footage.py` | When a camera has a picture: holes (it stopped) told apart from dropped frames |
| `ai_cut.py`, `ai_cut_prompts.py`, `ai_cut_place.py` | The smart cut ("AI cut" in the code): a run, its prompts and settings, and its cuts placed on bars and beats |
| `gemini.py`, `ai_prices.json` | The Gemini client, and what the models cost |

## Folders

- [`static/`](static/README.md): the web pages.
- `tests/`: the Python tests (`test_*.py`), with fake cameras, phones and mic (`working_mic.py`), and the pages' JavaScript tests in `editor/`, `hub/` and `show/`. How to run them: [`../README.md`](../README.md#tests).
