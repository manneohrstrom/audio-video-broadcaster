# Finished videos to YouTube

The hub uploads finished videos to a YouTube channel by itself, always as **private**. You check each one in YouTube Studio and publish it yourself. Each video goes to one channel, chosen per edit; every description ends with the same studio footer.

Setting it up is [at the bottom](#setting-it-up-once-about-15-minutes).

## How it works

- **Editor:** in the Video step, next to **Generate video**, a **YouTube** channel menu: *none* or one of the channels the hub is signed in to (only shown when it's signed in to at least one). The choice is kept with the song's edit (`youtube_channel`), so a YONKS song stays on YONKS. After the render, the same place shows "YouTube (YONKS): uploading 43 %", "paused while recording", "trying again…". Once it's up, the video's row in the archive has a **YouTube** button that opens it in YouTube Studio; the archive's YouTube step names the channel too.
- **Channels:** a YouTube login belongs to the one channel picked when signing in, so the hub keeps one login per channel, `/var/lib/hubd/youtube/channels/<id>.json` (e.g. `brockley-live`, `yonks`), with the name the editor shows. Every login found there is a channel the editor offers; adding a third needs no code, only steps 5–6 below. Each upload's record says which channel it's for. A channel whose login is missing or refused waits (and says which channel to sign in again) while the other channels' videos carry on.
- **Thumbnail:** in the editor's Video step, **YouTube thumbnail → At the playhead** picks a frame of the video; the thumbnail is that frame, darkened (the **Darken** slider, 30 % to start, up to 80 %), with the title card on it as the title sequence draws it (Outfit Bold, capitals, letters 33 % apart, in the title's colour, centred), twice the size (166 px in the 1080p picture, smaller for a long title until it fits); the song's name when the title is empty. Paused on that frame in the Video step, the preview shows it. hub-ingest takes the frame from the finished video itself (look, camera move, border and logo included; `hub/ingest/video_thumbnail.py`), makes a 1280×720 JPEG, saves it on the drive next to the video (`<song>-video<N>-thumbnail.jpg`, linked in the archive) and, with YouTube, gives it to hub-upload, which sets it once the video is up (`thumbnails.set`, about 50 quota units; the same upload-only login). A thumbnail that can't be made never costs the video; one YouTube refuses (a channel not yet allowed custom thumbnails: YouTube Studio → Settings → Channel → Feature eligibility) leaves the video uploaded and says so ("On YouTube (no thumbnail)"). Without a frame picked, YouTube chooses one.
- **Video details:** the name is the editor's title line (Video step, when it's on) or the song's name; the description is the lines below the title and "Recorded at Brockley Live Studios <date of the take>." Category Music, not made for kids, **private**.
- **hub-ingest:** after it has written the video to the drive and checked it, it moves its own copy on the hub's SD card into `/var/lib/hubd/youtube/uploads/` with a record (`<take>_<song>_video<N>.json`). The drive's copy is the master.
- **hub-upload** (a service of its own, `hub/ingest/youtube_upload.py`): one upload at a time, oldest first, so a long upload never holds up the next render. Google's resumable upload in 8 MB pieces: a dropped connection, a restart or a take in between carries on from the last byte YouTube has. It pauses while a take or live session runs. When YouTube has the whole video, it deletes its SD copy. Problems:
  - network or YouTube trouble: tries again after 30 s, 1, 2, 5, then 10 min;
  - the daily limit: tries again in an hour;
  - the login stopped working: says "sign in again with mac/youtube_login.py --channel <id>";
  - YouTube refuses the video: shown in the editor and left alone (the file stays).
- **Python standard library only**, no new packages. Memory capped at 120 MB; runs at a lower priority than renders.
- **The login:** an OAuth refresh token for the `youtube.upload` scope only: the hub can upload videos, nothing else (it can't delete, edit or read your other videos). It's made once per channel on the Mac, kept in `~/.config/studio-multicam/youtube/<id>.json` (never in git) and copied by the deploy to `/var/lib/hubd/youtube/channels/<id>.json` (readable only by the hub's user).

## Limits

- **Private only:** YouTube locks videos uploaded through an API project it hasn't audited to private. That's what we want.
- **Quota:** the default allowance of 10,000 units a day is about 6 uploads (1,600 units each). More than that waits for the next day by itself. The allowance belongs to the Google Cloud project, so channels signed in with the same client share it; a channel that needs its own can be signed in with a client from a second project.
- **Upload speed:** the internet upload speed decides it: at 20 Mbit/s a 1.5 GB video takes about 10 minutes.
- **SD card:** the videos waiting to upload are on the hub's SD card (about 1–2 GB each) until YouTube has them.

## Setting it up (once, about 15 minutes)

1. **A Google Cloud project:** go to console.cloud.google.com, signed in with the Google account that owns the channel (or manages it). Create a project, e.g. "Studio Multicam".
2. **Turn on the API:** APIs & Services → Library → *YouTube Data API v3* → Enable.
3. **The consent screen** (Google Auth Platform / OAuth consent screen): type *External*; app name e.g. "Studio Multicam hub"; your email as the support and developer contact. Under **Audience**, press **Publish app** so it's *In production*: in *Testing*, Google signs the hub out every 7 days. You don't need Google's verification for your own use.
4. **A client:** Credentials → Create credentials → OAuth client ID → *Desktop app*. Download the JSON file.
5. **Sign in, once per channel:** on the Mac, `python3 mac/youtube_login.py --channel yonks --name "YONKS" ~/Downloads/client_secret_….json` (`--channel`: the id, lower case and dashes; `--name`: what the editor shows; every channel can use the same client file). In the browser choose the account, then **that channel**, and allow it. Google shows "Google hasn't verified this app": choose *Advanced* → *Go to Studio Multicam hub*. (It's your own app.)
6. **Copy it to the hub:** `cd deploy && .venv/bin/ansible-playbook site.yml --limit hub` (copies every channel's login). The editor's YouTube menu then lists the channel.

To sign the hub out of a channel: remove the app at myaccount.google.com → Security → Third-party access (for the account that owns it), and delete `~/.config/studio-multicam/youtube/<id>.json` and the hub's `/var/lib/hubd/youtube/channels/<id>.json`.
