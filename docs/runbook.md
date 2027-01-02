# Runbook

Short how-tos for running the rig.

## Mounting a Pi camera (checklist)

For a new camera spot, or after moving one. Steps 1-4 show on the camera's card on the monitor view, 5-7 are on the cameras view.
1. **Power:** its own proper supply. The card must not show throttling (`throttled` `0x0`, or `0x50000` = happened once since boot).
2. **Wi-Fi:** −60 dBm or better at the spot (red on the card below −65), and a link rate of tens of Mbit/s. A weak spot (cam1 at −72 dBm once) gives multi-second pings and dropped live frames. Move the camera or the access point before anything else. Power save must show **off**.
3. **Clock:** "synced", offset well under 1 ms (chrony; takes a minute after boot).
4. **Temperature:** under 70 °C at rest. Throttling starts at 80 °C.
5. **Nothing in front of the lens:** check the picture on the cameras view (`/snap`). A mic or stand at the edge of the wide lens is easy to miss (cam2 and cam4 had one).
6. **Focus:** on `/snap`, "find sharpest" on the spot where the players will be, then "save focus". The Pis have one fixed focus each.
7. **Colour:** on the cameras view, with a phone or two connected and the session's lights on, move the **Pi picture** sliders until the Pi tiles look like the phone tiles: warmth first (amber against blue), brightness, and tint only if something looks green or pink. Or let **match to a phone** set them: choose a Pi and a phone that see the same part of the room, click the same spots on both pictures (about five pairs: matte surfaces like a wall, wood or fabric, not lamps or shiny or very dark spots; a red point is blown out or too dark), press **match**, then check by eye and tweak. The points are remembered for that Pi and phone. Each slider sets all four Pis when let go, and every camera takes a new picture; **back** returns to where you started. It stays for every take and LIVE until changed. For a long session of tuning, turn LIVE on first: the pictures then come from the streams, and the cameras don't start and stop for every still.
8. **Role:** the **role** button on its tile: what it shows (instruments or the whole band) and the shot (wide, medium, close). The smart cut reads it; the take keeps the roles it had at REC.
9. A short test take: no dropped frames on the card, and the take ingests.

## Show (LIVE on screens in the room)

- **Screens:** on each computer with a screen or projector, press **screen** on the deck (or open `studio-hub.local/screen`) and click to fill the screen. A new screen shows the Brockley Live logo until you put it on one of the five feeds, in the show view. The screens of one feed show the same camera, and at a change they follow one after another, about a second apart, to spare the network. While there is nothing to show (before and after LIVE) they show the logo in dark grey, and keep their computer awake. Keep the window in view: a browser pauses a page that is covered by another window.
- **TVs and sticks:** the page also works in the browser of a TV stick (Silk on a Fire TV Stick). Use the hub's IP address if `studio-hub.local` isn't found. A small stick may stutter with heavy effects (glow, halation, clarity).
- **Feeds:** the show view has five, a box for each, on a small picture of what it shows now, with its look (renewed about every 5 s). The pencil renames it. The round arrows turn its **auto-cut** on and off, the speaker its sound (a line across it: muted), and the **cog** opens its cameras and settings: cut or dissolve, the shot lengths and the look. Press a camera there to fix the feed to it (it's remembered for the next show).
- **Which screen shows which feed:** each box lists its screens that are open now. Add one with **+ screen**, drag it to another box with a mouse, or press it to move or rename it; the cross takes it off. Screens on no feed wait in the strip below. The hub remembers each screen's name, feed and sound delay, so one that is closed disappears from the page within about 15 s, and is back on its feed when it's opened again. A screen is a browser on a computer, and a second window there is a second screen. It counts as a new one if its browser data is cleared, in a private window, or when it's opened by the hub's IP address instead of its name. `studio-hub.local/screen?feed=3` starts a screen the hub has never seen on feed 3.
- **Playing edits on the screens:** in an edit's table in the archive, press the round projector key on a row to put that state of the edit in the **playlist** (lit while it's in it; press it again to take it out). It plays from its in point to its out point, with its audio; its cuts and look aren't used, the feeds have their own. "Latest changes" follows the edit: each time it starts, it plays as the edit is then. The show view has the list: drag the edits into order, take them out with the cross, and press **play**, or an edit's name to start with that one. During LIVE and REC the list is greyed. They play one after another, round and round, with a few seconds of logo in between; one alone loops without a break. **Stop playing**, REC, LIVE and ejecting the drive stop it, and it's started again by hand. Steer it like LIVE. *Full quality* sends the recordings, about 16 Mbit/s for each screen, and needs the drive; *light* sends the 540p copies, about 2 Mbit/s. A change of camera takes 2 to 4 s, because a recording can only be joined every 2 s. So with shots shorter than about 5 s every screen fetches two cameras all the time, which is about 30 Mbit/s each in full quality: use longer shots or *light* when the Wi-Fi can't carry that.
- **Sound:** LIVE has none, an edit in the playlist does, on the feeds whose speaker is on. It is the edit's own audio. In full quality up to 2 s of picture come before it, because a recording can only be joined every 2 s. Every screen of a feed with sound plays it, so give feeds to different rooms, and only one screen in a room sound: two would echo. A browser plays nothing before the first click, so click each screen once ("Click once for sound"). If the sound isn't on the picture, press that screen in its feed's box and move its **sound delay**: TVs and Bluetooth speakers have a delay of their own.
- **Cutting,** usually from a phone: press LIVE on the deck, then open the **show** view and press a feed's cog: a button for each camera, with a small picture renewed about every 5 s. A small "in feed 3" on a button: another feed with a screen is showing that camera.
- **Auto-cut** (on by default) changes camera between the shortest and longest shot, using the cameras ticked "in the auto-cut". Pressing a camera turns it off for that feed, and its screens change about 1.2 s later. On a keyboard, while a feed's settings are open: 1-9 for its cameras, **A** auto-cut.
- **Many screens:** every screen gets its own copy from the hub, 5-9 Mbit/s; the cameras don't notice. The **signal map** on the monitor shows what each camera and phone sends and what each screen gets, in Mbit/s ([how to read it](#the-signal-map)). The hub can't see how busy the Wi-Fi is, so look at the screens: "loses 5 % on the way" is that screen's Wi-Fi (move it closer, use a cable, or open fewer screens near it), "too slow: 18 of 30 fps" is the device itself (a lighter look). Keep screens off 2.4 GHz: the cameras are there. With a Wi-Fi of their own ([below](#a-wi-fi-for-the-screens)), the map says which of them are on it.
- **The look:** the editor's filters and effects, each with a strength, behind the feed's cog; **use this look on all feeds** copies it to the others. For an old black and white TV, take the filter *Tube TV* or *Kinescope* and add the effects *TV tube* and *TV frame*. (Not Beat pulse and Denoise: they need the song or the final render.)
- **Portrait format**, among the effects for the screens only, is for a TV that stands upright: turn the TV anticlockwise, so that its right-hand side is up. All the feed's screens show the middle third of the picture, turned, and every effect is drawn for the upright shape (the TV frame is centred around it). Choose cameras whose subject is in the middle; a phone held upright fills the screen.
- **Art, for the screens only** (`show/js/art-effects.js`), under the other effects and to be mixed with them.
  - *Solarise:* folded brightness and false colours that drift slowly.
  - *Streak flare:* lamps stretch into long blue streaks, as with a wide-screen cinema lens. Not a brightly lit wall.
  - *Two-ink print:* a poster in two inks on cream paper, in dots that don't quite meet. Stronger: larger dots.
  - *Liquid light:* slow blobs of coloured oil and water over the room.
  - *Raster lines:* the picture as glowing lines that rise where it is bright. Stronger: higher, over a darker room.
  - *Colour key:* the dark parts of the camera are filled with another one, the one that was on before it. Stronger: more of it. It needs two cameras, and the feed's screens then fetch two all the time, so about twice the network.
  - *70s cuts:* every change of camera, by the auto-cut or by hand, goes another way: whip pan, crash zoom, film burn, split-screen panels, soft wipes (slanted, clock, iris), focus pull, slipped film, stripes. In place of a dissolve. Stronger: slower. Screens on one feed do the same one. With Melt on too, the two take turns.
  - *Melt* works at every other cut: the last shot breaks up like a damaged video, and the new one comes through it in ripples and blocks, its colours late. In place of a dissolve. About 5 s; stronger: longer. A feed that stays on one camera never shows it.
  - These need movement, and a still room looks nearly as it is: *Colour lag* (red is now, green late, blue later: what moves splits into coloured ghosts), *Feedback tunnel* (movement comes back larger, turned and recoloured, like a camera filming its own screen), *Movement paint* (what moves leaves colour behind, over a darkened room) and *Slit scan* (every line is from another moment, in waves; best on a close camera).
- **The hub runs the show:** the show view can be closed. A camera that stops sending is replaced after 5-10 s. STOP ends LIVE and the screens go black, with the logo.
- **Phones as cameras:** LIVE starts every ready phone too, tripod and handheld. Use 5 GHz Wi-Fi. The monitor shows what each sends and whether Wi-Fi or the phone holds it back; a broken connection is made again by itself. A tripod phone locks its exposure for LIVE as for a take.
- **Save live sessions to disk:** on by default, under the big keys on the deck. Untick it before going live to skip one session; it's on again after that. LIVE is then also a take: the Pis keep what they send (at 7.5 Mbit/s instead of 5), the phones keep what they send too (up to 8 Mbit/s; without LIVE they record at 16), and the hub mic listens along. STOP ends LIVE and the take, and the take then comes in like any other. The LIVE key says whether it's saving. LIVE comes first: a camera or phone that runs out of space stops recording and stays on air (the page says which), and when the hub's card is full the take ends and LIVE goes on. A phone sends nothing but its stream while on air (uploading beside it ruined the picture), so its recording stays on the phone until LIVE is off: up to 3.6 GB an hour; when the phone can't store any more it stops recording and stays live. (Chrome doesn't tell the page how much room is really left: it always says about 10.7 GB, so check the phone's own storage before a long session.) After LIVE, the upload arrow with a bar (deck, monitor, archive and the phone's own screen) shows each phone sending: leave them on, with the camera page open, until it's gone.
  - "phone gone": open its camera page again and it sends the rest, also after a crash or a restart.
  - "the rest is no longer on the phone": it's lost. A nearly full phone can do that: Chrome cleared three takes from a Pixel 9a at 98 % full. The page now asks Chrome to protect them, and the hub page warns when Chrome refuses, but keep some space free on the phones.
- No picture on any screen, or from any phone: on the hub, `systemctl status mediamtx` and `journalctl -u mediamtx -n 30`.
- Each extra viewer of a Pi camera (the monitor's preview link) costs that camera a full stream on its Wi-Fi. More screens don't: the hub fetches each camera once.

## STUDIO drive

- **Eject before unplugging:** "eject drive" in the archive, then wait for "Drive ejected: safe to unplug". The hub only mounts the drive while it reads or writes, but Eject also flushes and powers the port down.
- **On the Mac:** eject it in Finder before unplugging.
- **"drive needs repair (fsck)" on the hub page** (after it was pulled out mid-write, or not ejected on the Mac): plug it into the Mac, Disk Utility → select the STUDIO volume → **First Aid**, then eject and plug it back into the hub. Ingest redoes whatever it was writing; a leftover `*.part` file is an unfinished copy and can be ignored.
- **The drive is the record** ([design](design.md#the-drive-is-the-record)): to delete a take, press **delete take** in the archive, or delete its folder on the drive on the Mac. Within about 10 minutes of the drive being back in the hub, the take is gone from the page and the hub's caches. The hub page lists what's on the plugged-in drive; "N takes on another drive" counts takes ingested to a different drive; with the drive on the Mac, its takes are greyed out. The editor's working cut is saved to `edits/<song>/working-edit.json` about 2 minutes after the last change.
- **Delete an edit** with the bin under its table: its audio, cut, checkpoints and videos go from the hub and the drive (refused while something is being made for it); the take and its other edits stay.
- The hub deletes from the drive only on **delete take** and **delete edit**. Free space is shown on the hub page (last reading while plugged in) with how many hours of takes still fit.

## Bounces and videos

- **Add your mix (a bounce):** **update audio track** under the edit in the archive, choose the file (WAV, AIFF, FLAC, MP3 or M4A). It replaces the edit's audio; the edit as it was, with the audio it had, stays as a checkpoint. The upload waits during takes and LIVE and carries on by itself. Closed the page mid-upload? Pick the same file for the same edit again and it continues. **listen** in the table plays any audio track.
- **Sync** runs by itself once the upload is in. "may need manual audio alignment" means it found no match or isn't sure of the one it found: open the edit and check it with the **pencil** on the Audio track, on a clap or a drum hit. Save makes the new place part of the edit, so undo takes it back. The edit can be worked on meanwhile.
- The hub copies audio (and the hub mic recording) to the drive at once, as soon as no take or LIVE is running: `takes/<take>/audio/<song>/v<N>/`.
- **What goes first:** one thing at a time: audio (syncs, beats, copies: seconds), then making videos, then ingest and preview copies. A video being made stops for audio and goes on; ingest makes way for both.
- **Generate video** is in the editor's **Video** step, with the title, the border, the thumbnail and the YouTube channel. **Play the video** at the top of that step plays it from start to end first. The hub renders as soon as the rig is quiet, with the take's drive plugged in; a take or LIVE pauses it. The video lands in `takes/<take>/edits/<song>/`; watch or download it from the archive. Making it again gives a new video next to the old one. You can ask for several in a row: each is made from the edit as it was when you pressed the button, and they wait in the queue while you go on.
- **Dissolve** (the Cut step, under the Audio track): how long every camera change takes, for the whole edit.
- **Checkpoints** (the editor's header): older versions of the edit. Save one with a name or without (then it shows its time); every Generate video and Generate story video saves one too. Click one to look at it, **Restore** to go on from it: what you had before is kept as a checkpoint. In the archive, **open** on a row opens the edit as it was then.
- **The hub mic must be plugged in:** REC refuses without it, and a start whose mic isn't recording is stopped (the page says why). LIVE works without it. If it fails in the middle of a take, the deck says so and the cameras go on.
- **Edits:** each video you make from a take is an edit, a block of its own in the archive. **+ new edit** adds one, once all the cameras' recordings are on the drive; it starts with the hub mic's recording as its audio, so you can edit at once. **update audio track** in its block replaces its audio with your mix (the pages say "audio", the docs and code "bounce"); your cuts stay, and a checkpoint keeps the edit with the audio it had. **An older video with a new mix:** upload the mix once, **open** the old video's row, **Restore**, **Update with latest audio** (in the Cut step), then **Generate video** (in the Video step). An orange triangle on that button and on the Audio track means the edit isn't using its newest audio. Its table has the edit as it is now on top (*Latest changes*), then everything that happened to it, newest first. The pencil next to its name renames it (its files keep their names).
- **A video's or story's name:** the time you pressed Generate (`20261231-150605`), like a take's. The pencil next to it in the table gives it your own, also while it waits or is being made; an empty name goes back to the time. Downloads use your name; the file on the drive keeps its number, and YouTube doesn't get it.
- **Smart cut** (the Cut step, needs the AI Studio key on the hub): Gemini listens to the mix and cuts the song using each camera's role (the **role** button on the cameras view: what it shows, wide or close). The settings hold the editor (how it listens and cuts, in no particular style); the button asks for your note for this cut, which sets its style ("relaxed, long shots, hardly any moves"). One listening serves any number of notes. Each run's cost is shown; any earlier run's cut can be used again, and undo takes a run back (the cut before it is also kept as a checkpoint). Camera moves (**Move**, next to it: still, in, out, ←, →) are per shot, and the smart cut sets some itself.
- **Instagram story:** the editor's **Story** step. Drag on the video to place the 9:16 slice for the camera that's showing (or use the sliders), under **Cuts** each cut dissolves between the two slices unless you switch it to glide (the slice moves to the next camera's place), set the story's start and end with <kbd>I</kbd> and <kbd>O</kbd>, then **Generate story video**. It shows in the archive's table as "Story N": open the hub page on the phone, download it, post it from the phone's files. A 1080x1920 slice of a 1080p camera is scaled up about 1.8 times, so it's softer than the YouTube video.

## Phone as a camera (offline takes)

Any Android phone with an up-to-date Chrome works (tested: Pixel 3, 3a and 9a). iPhones don't: every iOS browser lacks the capture feature the page uses.

**Once per phone**
1. Update Chrome.
2. In Chrome, open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, enter `http://studio-hub.local`, set it to **Enabled**, tap **Relaunch**. (Chrome only gives web pages the camera over HTTPS or on listed addresses.)
3. If the hub page won't load: Android Settings → Apps → Chrome → Permissions → allow **Nearby devices / local network**.
4. Join the 5 GHz Wi-Fi (not the cameras' 2.4 GHz network).

Each phone makes itself an id once (`phone-k7q2`, kept by Chrome) and shows up on the hub page by that id. Its files are `<id>.mov`; the name people see is given with the pencil on the hub page (or typed on the handheld page) and is kept. Clearing Chrome's site data for the hub gives the phone a new id.

**Tripod phones (in a bracket, on the power, studio only)**

Once per phone, on top of the steps above:
1. Android Settings → Developer options → **Stay awake** (screen never sleeps while charging). Developer options: Settings → About phone → tap Build number 7 times.
2. Pixel: Settings → Battery → **Adaptive charging / charging optimisation** on (keeps it from sitting at 100 % for hours).
3. Scan the **Tripod** QR code on the hub page (📱 Use a phone as a camera), or open `http://studio-hub.local/phone/tripod`. Tap the screen and allow the camera (**Allow while using the app**, not only this time).
4. Chrome menu ⋮ → **Add to Home screen** / **Install app**. Opened from that icon, the page is full screen and landscape by itself: no touch at all.

Then on the hub page, Monitor: give it a name with the pencil ("Left wide"). If you can't tell the phones apart, **identify** flashes that phone's screen white with its name for a few seconds.

Each session: open the home-screen icon. It starts its camera by itself. The screen stays dark: the name and a saying when idle (the AIM key shows the picture with guides and a level), a cassette and counter while recording, a green DONE when the hub has the take. Turning the phone sideways (or back) reopens the camera the right way round by itself, between takes. Focus follows the people (continuous autofocus); exposure locks for each take at REC. If a phone misbehaves, **reload page** on its Monitor card reloads it between takes; it comes back and starts its camera by itself (tap once more for full screen unless it was opened from the home-screen icon). To get the full page on the phone, hold the screen for 3 s (between takes).

**An older page on a phone.** A page stays open for days, so after an update of the hub a phone may still run the old one. A tripod phone refreshes by itself within seconds, once the rig is idle and it has sent everything (in a browser tab it then needs a tap for full screen). Until then the deck names it, with **refresh** to try again; a handheld phone is reloaded by hand. The monitor says it too. It never stops REC or LIVE.

**Handheld phones, each session**
1. Plug the phone in and mount it in landscape.
2. Open `http://studio-hub.local/phone` (or the **Handheld** QR code under **📱 Use a phone as a camera** on the hub page).
3. Optionally type a name ("Paul's Pixel"); it's the same name as on the hub page. Tap **Start camera**.
4. Focus, exposure and white balance are automatic (continuous autofocus), also during a take. A phone on a tripod for good belongs on the tripod page (`/phone/tripod`), which locks its exposure at REC.
5. Leave the page in front with the screen on. Press REC/STOP on the hub page as usual; ready phones record with the cameras. A phone that opens late, reloads or loses Wi-Fi joins in by itself.

**On the hub page** each phone has a card: recording, frames and drops, upload queue, picture, battery. Warnings (not charging, page not in front, slow Wi-Fi, low space) never stop REC.

**Afterwards** the phone finishes uploading by itself (keep the page open until its card says up to date). Ingest joins its pieces (the phone's **Join** step) and turns it into `<id>.mov` (e.g. `phone-k7q2.mov`) next to `cam1.mov` on `STUDIO`, on the same timecode. If the phone rejoined mid-take, the extra piece is `<id>-part2.mov`.

**Troubleshooting**
- "Camera blocked": the Chrome flag (step 2) is missing or lists the wrong address.
- "already open in another tab": the phone page is open twice on that phone; close one.
- Tripod page says "tap to start the camera" after a reload: the camera permission was only allowed once; tap, and choose **Allow while using the app**.
- Hub space: each phone uses ~7 GB per hour on the hub's SD until ingest has run. The phone card warns when space is short.
- A phone that stopped part of the way through a take is fine to use: the editor shows where it has no picture, and the smart cut keeps off it there by itself (no note needed on its role).
- Dropped frames are kept and marked: the take list shows "rough sections" per camera, to avoid in the edit.

## Editor (full video)

The editor opens with **open** on "Latest changes", the first row of an edit in the archive; the rows below open older versions. Its timeline works in any browser; the **full-quality video** uses WebCodecs, which browsers only allow on secure pages (HTTPS or localhost). The hub is plain `http://studio-hub.local`, so on each computer that edits, once:

1. In Chrome, open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`.
2. Add `http://studio-hub.local`, set it to **Enabled**, relaunch Chrome.

Without it the video window shows enlarged strip thumbnails and says so.

## Updating the software

From the Mac, with the rig idle: [deploy/README.md](../deploy/README.md) has the commands. The playbook refuses while a take or LIVE is running; don't force it.

- Restarting `hub-ingest` in the middle of a step counts as one failure of that step (after three, it gives up on that camera's recording), and an interrupted video starts over. So wait for a quiet moment.
- After an update, ingest waits its 30 quiet minutes again. Press **ingest now** to carry on.
- Updates copy files but rarely delete old ones, so a removed page can linger in `/opt/hubd/static`.
- `/tmp` on the hub is memory, about 500 MB. Clean up after tests there.

## Recording light (smart bulb)

hubd drives a LocalBytes RGB bulb from the rig state (`hub/hubd/lamp.py`): off when nothing is happening, amber arming, red recording (at 85 %, breathing slowly), blue live, pulsing purple ingest running, off again when ingest is done, flashing red error (camera offline, REC failed, new dropped frames, drive full or needing repair). The bulb is only ever told what to show; if it's off or unreachable, hubd logs it once and carries on.

Setting it up (once):
1. Join the bulb to the studio Wi-Fi (its own setup AP: Tasmota `tasmota-XXXX`, ESPHome a captive portal), then open `http://<bulb-ip>/` to see which firmware it runs.
2. Give it a DHCP reservation on the router.
3. In `deploy/group_vars/hub.yml` set `hubd_lamp`: `type: tasmota` (or `esphome` plus `light_id`, the light's id as shown on its web page) and `address: <ip>`. Deploy the hub.
4. Check each look: `curl -X POST studio-hub.local/api/lamp/preview -d '{"look":"recording","seconds":5}'` (looks: ready, arming, recording, live, ingest, ingest_done, error, off). `curl studio-hub.local/api/lamp` shows the current look, why, and whether the bulb answers.
5. Keep the lamp out of shot or dim: coloured light spills onto the scene, and white balance is fixed per take. Brightness per look can be changed under `hubd_lamp.looks` (e.g. `ready: {dim: 5}`).

Dry run without a bulb: `type: log` writes what it would send to the hubd journal.

## The signal map

On top of the monitor: what comes into the hub on the left, what goes out on the right, in Mbit/s. In the middle the hub, with the total through its network cable, now and over the last 30 minutes. It's a little more than the groups together: every network packet has some wrapping.

- **Pi cameras** are on the main router's 2.4 GHz, the only band they have. **Phones** are there while their page is open, and say whether they're live, recording or still sending a recording.
- Phones and **screens** are grouped by network when the screens have a Wi-Fi of their own ([below](#a-wi-fi-for-the-screens)). Every group's heading has its total. While a playlist plays with sound, a screen has two lines: its video and its audio (about 1.5 Mbit/s).
- **Other** is the rest: takes played in the archive or the editor, an audio file sent to the hub, a video on its way to YouTube. "Something else" is traffic that the hub sees on its cable but can't name, for example a file copied over SSH.
- "2 more devices" under the screens' Wi-Fi: devices on it that the hub has nothing to do with. What they do on the internet doesn't pass the hub, so there's no amount.
- There are no limits on it, except that it says when the hub's cable fills up: how much the Wi-Fi can carry isn't known. The most it has carried without trouble is in [measurements](measurements.md).

## A Wi-Fi for the screens

The screens can have a Wi-Fi of their own, so that they don't share the air with the phones and the cameras. Here it's a NETGEAR R6800 in **access point mode**, between the house's main router and the cable to the studio. It must be in that mode: as a router it would put the screens on a network where they can't find the hub.

On the signal map, the screens and phones on it are a group with the Wi-Fi's name, apart from those on the "main network" (phones and laptops like to drift back: have them forget the other Wi-Fi). A device gets its group within about 20 s of joining. For this the hub asks the access point who is on it (`hub/hubd/screens_wifi.py`), only while somebody has the hub page open; the first answer takes some 10 s.

Setting it up (once):
1. In the access point's settings: access point mode, 5 GHz on a fixed channel the main router doesn't use. 2.4 GHz can stay on when it's in another building than the cameras; near them, turn it off. Put the screens on the 5 GHz name either way.
2. Give it a DHCP reservation on the router. The hub sends the password to that address.
3. In `deploy/group_vars/hub.yml` set `hubd_screens_wifi`: `type: netgear` and `address: <ip>`. Optional: `user` (default `admin`) and `name`, what the map calls it (default: the Wi-Fi's own name without "-5G").
4. Put its admin password in a file called `screens_wifi_password` in the repo folder on the Mac (it's in `.gitignore`; the repo is public). It crosses the home network unencrypted, as the R6800 drops these requests over HTTPS, so use one you have nowhere else.
5. Deploy the hub.

With `type: null`, or without the password file, the map just doesn't say who is on which Wi-Fi. Another make needs a small class of its own in `screens_wifi.py`, next to `Netgear`. A wrong password is tried again after 10 minutes, and said in hubd's log.

## Phone notifications (ntfy)

The hub sends a notification to your phone through [ntfy](https://ntfy.sh) (`hub/hubd/notify.py`, texts in `hub/ingest/notices.py`):

- **Session ready:** one message when a round of ingest has done all it can: the takes now ready to edit (cameras, length, rough sections), cameras whose ingest failed, and phones still holding part of a take. A failure is said once, not every round.
- **Video or story ready** (or failed), and whether it goes on to YouTube.
- **On YouTube** (tap: opens it in YouTube Studio), **YouTube upload failed**, and **YouTube needs a new sign-in** (once). Retries and quota waits stay quiet.
- **Smart cut done** (cuts, cost) or **failed**.
- **STUDIO drive nearly full:** below 30 GB free (`notify_drive_free_gb` in `/etc/hubd/ingest.json`), once until it's above 35 GB again.

Tapping any other message opens the hub page (on the studio Wi-Fi).

Setting it up (once):
1. Install the ntfy app on the phone (Android or iOS).
2. Make up a long random topic name: there's no account, so anyone who knows the name can read the messages. For example `python3 -c "import secrets; print('studio-' + secrets.token_urlsafe(16))"`.
3. Put that name in a file called `ntfy_topic` in the repo folder on the Mac (it's in `.gitignore`; the repo is public). For a different ntfy server, put the whole URL there instead (`https://ntfy.example.org/<topic>`).
4. Subscribe to the topic in the app (on ntfy.sh, the default server). Others in the band can subscribe to the same topic.
5. Deploy the hub.

Without the file there are no notifications and nothing else changes. A notification that can't be sent (no internet) is written to the service's log and dropped; it never holds up ingest, renders or uploads.
