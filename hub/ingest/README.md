# hub/ingest/: the slow work

Two services on the hub that work while the rig is idle and make way at once for REC and LIVE: `hub-ingest` (one queue, one thing at a time: audio, then videos, then ingest and preview copies) and `hub-upload` (YouTube). They talk to hubd through files. What they do step by step, and what's on the `STUDIO` drive, is in [`../README.md`](../README.md).

Ansible copies the modules by name: **a new one must be added to `deploy/roles/hub_ingest/tasks/main.yml`**.

## Bringing takes in

| File | What it is |
|---|---|
| `ingest.py` | The `hub-ingest` service: the queue, the drive, and every step from the cameras to the drive |
| `phone_join.py` | A phone's uploaded pieces joined into one recording, lined up with the Pis |
| `drive_records.py` | The drive as the record of every take |
| `last_words.py` | Reads what a helper program says while it runs, so that it can't get stuck |
| `thumbnails.py`, `proxies.py` | Timeline thumbnails and 540p copies for the editor, kept on the hub's SD card |
| `forecast.py` | The archive's "all done by" |
| `notices.py` | What the notifications say |

## Listening and looking

| File | What it is |
|---|---|
| `audiosync.py` | Places a bounce on the take by matching it to the hub mic's recording |
| `beats.py` | Beats and bars of each bounce; the smart cut places its cuts on them |
| `motion.py` | Movement per camera. Made with every ingest, but nothing reads it yet: kept for the smart cut (user decision). |

## Making videos

| File | What it is |
|---|---|
| `edit_render.py` | Renders an edit as the finished video |
| `story_render.py` | Its Instagram story: the same render, a 9:16 slice per camera, 1080x1920 |
| `render.py` | What both share: cameras on the hub clock, the encoder's command, the check of the result |
| `look_render.py`, `grade.py` | The filters and effects |
| `title_render.py` | The title sequence |
| `camera_move.py` | A shot's slow push in, pull out or drift |
| `video_thumbnail.py` | A video's YouTube thumbnail |
| `youtube_upload.py` | The `hub-upload` service: finished videos to YouTube, as private videos |

The look, title, story and camera moves have a twin in the editor's preview; see [`../hubd/static/README.md`](../hubd/static/README.md#the-preview-and-the-render-must-match).

`tests/` has the tests; some run real ffmpeg on small made-up videos. How to run them: [`../README.md`](../README.md#tests).
