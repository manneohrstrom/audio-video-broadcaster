# Changes

What changed and why, newest first. The rig has no version numbers of its own, only this list. How things work now is in the other pages; a change here can have been overtaken by a later one.

**Adding to it:** a few lines per change, under its date: what's different, why, and anything not checked yet. Leave out test counts, deploy steps and next steps.

The detailed session log up to 2026-12-31, and the plans and test reports from building the rig, were folded into these pages. They're still in git: `git show 044751d:docs/progress.md`, and `git ls-tree 044751d docs/` for the rest.

## January 2027

### 2027-01-02
- **The signal map no longer says who is on the screens' Wi-Fi, and the code for it is gone.** The hub asked the Netgear about every 20 seconds while a hub page was open, and each time the Netgear sent some 80 broadcasts to find its devices. The studio's Wi-Fi couldn't pass them on fast enough, the start signal between the Pis came up to 15 seconds late, and a plain REC started 9 seconds apart after three tries. Without it, the signal takes about 0.1 s, and the Pis start within 8 ms.
- **STOP reaches a camera that missed it.** The hub asked each Pi once to end LIVE; one request got lost after a 17-minute session, and that Pi streamed on until STOP was pressed again. The hub now asks again every few seconds until it has stopped, says so, and logs why it failed.
- **Chrome no longer lowers a phone's frame rate by itself** in LIVE. In that session both Pixel 3a's went down to 20 fps again and again, one for a quarter of the time and the other for more than half. Chrome judges by how long a frame takes to encode, which on a 3a is just at its limit. Not yet tried on a 3a since.
- **The monitor and cameras views show a Pi's light red while it saves LIVE.** It was blue, as if it only streamed; the deck had it right. In the cameras view a recording phone was green.
- **The feeds in the show view wrap onto more rows** when they don't fit side by side, two to a row on a phone, instead of scrolling sideways (user). The text "nothing is on air" is gone.
- **A take in the archive shows where its video is:** camera → the hub's SD card → the STUDIO drive, each with how much is there, and only the drive once all of it is (user; "on drive + from cameras" wasn't clear). Phones still sending count too: the phone tells how much it recorded, and the Pis' sizes are kept from STOP. Before, a phone was missing from the number until its recording was joined. Not yet seen with a real take.
- **A failed copy from a camera is shown and logged at once, and tried again** while the other cameras are still being copied. Before, it stood at 0 % without a word until they had all finished: the piano desk camera waited nine minutes that way. Why its first connection failed isn't known; the log will say next time. Not yet seen with a real failure.
- **With LIVE, a phone's recording is a copy of what it sends,** so it encodes once (user: less quality is fine). In a 7-minute session a Pixel 3 and a 3a had given up recording, and the other two phones dropped frames, because they had to encode twice. The recording is now up to 8 Mbit/s instead of 16, and has a gap while the stream's connection is down. If no copy arrives for 15 s, the phone encodes for the recording as before. LIVE also starts near full quality instead of building up to it, and has a keyframe every second while it's recorded. Each phone logs how LIVE goes every 30 s. Checked in Chrome on a Mac, where every recorded frame had the time of the right picture, and for 17 minutes on four phones, none of which gave up; the sync against the Pis isn't checked yet.
- **The deck says when a phone still has an older version of its page,** and a tripod phone refreshes by itself when nothing is going on. The hub writes a fingerprint of the page into it as it sends it, and each phone reports it back.

### 2027-01-01
- **70s cuts,** an effect for the screens: eight ways from one shot to the next (`film-cuts.js`; a ripple was dropped by the user), chosen by the moment of the change, so that screens side by side do the same. The last shot stands still in them, so a screen needs no second camera. Not yet tried on a TV.
- **Portrait format,** an effect for a feed whose TV stands upright: the camera's picture is cut upright first, the effects are drawn for that shape, and the page turns the result a quarter. Turning works on the Samsung TV; drawing for the upright shape is not yet tried there.
- **Three more art effects for the screens:** melt, streak flare and two-ink print. Melt does what a video decoder does that missed the start of a shot (the difference to the new shot in rounded 8 x 8 cosines, added to the last picture as it is pushed along), at every other cut and in place of a dissolve. Chorus was tried and dropped (user). Melt is not yet checked for speed on a TV.
- **Kaleidoscope is gone** (user: never used).
- **Art effects for the screens,** after the video art of the 1970s: colour lag, feedback tunnel, movement paint, slit scan, solarise, liquid light, raster lines and colour key. They go under the editor's filters and effects, so a tunnel can be inside the old TV. Not in the editor or the finished videos, which are drawn by another program. With the colour key a screen fetches a second camera all the time; the hub names it. Smooth on a Mac. A Samsung TV draws 25 of 30 pictures a second at 540 lines, which looks fine; not tried on a stick.
- **A slow screen tries a smaller picture again when the effects change.** It also tries every size before it decides. It used to give up for good when the first step hadn't helped enough: the Samsung TV was stuck at full size with 11 to 13 pictures a second.
- **Light leak, TV tube and halation render faster** (`docs/measurements.md`), and look the same. The tube's blur now has exactly the weights of the editor's preview. No finished video has been rendered with them since.
- **The editor's Look step no longer freezes.** Its tiles had every filter's colours calculated anew at each refresh, 0.6 s each time, and nearly without a break while a slider was dragged. They are remembered now, and the tiles are redrawn a few per frame once the slider rests.
- **The screens have a Wi-Fi of their own,** and the signal map shows who is on it. The hub asks the access point (a NETGEAR R6800), because its devices look like all the others from outside. Tried with one phone as a screen; how much that Wi-Fi can carry isn't measured.
- **The signal map is grouped by network:** Pi cameras, phones and screens, each group with its total. Phones say whether they're live, recording or sending a recording. What was a line of text, "not on the map", is now drawn as well, with a name where the hub knows it. A screen's video and audio are two lines, and devices on the screens' Wi-Fi that don't use the hub are mentioned. The hub's two charts are in its box. The bars are gone: they measured against the most the Wi-Fi had carried, which read like a limit. Not yet seen with phones in a real take.
- **The playlist holds edits, not takes.** The projector key is in the edit's table, on every row with an edit: the latest changes, a video, a story or a checkpoint. So what plays has the edit's in and out points and its own audio, and the list no longer asks which edit's sound to use. Its cuts and look aren't used: the show has its own. A take without an edit can't be played.
- **Up to 2 s of silent picture comes before the in point** in full quality, because a recording can only be joined at a keyframe. The sound starts exactly at the in point.
- **The playlist is greyed and disabled during LIVE,** and while a take is recorded.
- **The show view is built around the feeds.** Each is a box with a name you can change, switches for the auto-cut and the sound, a cog for its cameras and settings, and its own screens listed in it, to add, move and take off. Before, the screens and the settings were in panels of their own. Cut or dissolve is now set per feed. Behind each box is a small picture of what the feed shows, with its look.
- **The hub remembers screens:** name, feed and sound delay, also while they're closed. The show view lists only the ones that are open. One it has never seen is on no feed and shows the logo.
- **The black button is gone.** To blank a screen, take it off its feed. Not yet tried on a TV or a TV stick.
- **Each feed has its own look.** It was one for all; every feed starts with that one, and a link puts one feed's look on all. Screens draw the look themselves, so it costs the hub and the network nothing.
- **An old black and white TV:** two filters, Tube TV (cool) and Kinescope (hard and a little warm), and two effects that go with any filter: TV tube (scan lines, softness, an echo, a rolling bar, noise) and TV frame (4:3 with rounded glass). In the show, the editor and the finished video. The two effects add about 3 s of rendering per second of video on the hub, half of what the light leak does. Not yet tried on a TV stick.
- Played from the hub on a muted test screen: a 19 s checkpoint looped and then went on to another edit by itself. Not yet heard on real speakers.

## December 2026

### 2026-12-31
- **Five feeds in the show:** each on auto-cut or fixed to one camera, and every screen on one of them. They were all the same before. The first feed took over the old settings. Not yet tried in a real LIVE.
- **A playlist of takes can play on the screens** as if it were LIVE, filled with the projector key in the archive and put in order in the show view. It goes round until it's stopped; one take alone loops without a break. Full quality from the drive, or light from the preview copies.
- **Sound for the playlist,** on the feeds you choose: the mix of an edit or the hub mic. Checked beside the running hub with one real take: the mix is within 7 ms of what the hub mic heard, and the pictures of a Pi and a phone within two frames of their moment. Not yet heard on a TV or real speakers, and not tried with sound on several screens.
- **Fixed: phones were up to 4 s behind the Pis** when a take played on the screens. Every file was started at its own beginning, but the phones begin recording first. The first version of that evening had this.
- **Docs reshaped** by topic: how things are now, measurements, limits, and this list. Phases, plans and "1.0" are gone.
- **The code tidied:** every public function and class has a docstring, lines are at most 120 long, and each major folder has a README. What the code does hasn't changed, apart from the next point.
- **Leftovers removed:** the test programs from building the rig (`hub/spike/`, `node/spike/`), the clap check (it assumed files of exactly 30 fps, which ingest no longer makes), and the quick mix, which had had no button since November. Not yet run on the hub.
- **Fixed, found while reading the code:**
  - A failure in the hub's polling no longer ends it (before, camera status and the stop on low space froze until a restart).
  - STOP always frees the rig and the cameras. What a full card has no room for is kept and written later, and the page says so.
  - A damaged list of takes is put aside, not overwritten. The list, names, camera roles and camera settings survive a power cut.
  - Tested with made-up failures only, not yet on the rig.
- **More fixes, found the same way:**
  - The page says so when the hub mic fails in the middle of a take. The cameras go on.
  - A helper program with a lot to say can't hang the queue any more.
  - REC or LIVE while a finished video is copied to the drive only costs the copy, not the render.
  - A render that has no room on the hub or the drive fails at once and says so. A failed one leaves no video behind on the hub.
  - A YouTube upload whose file is gone fails alone; the others go on.
  - Deleting a take or an edit also deletes its render files and the smart cut's audio and runs from the hub.
  - Tested with made-up failures only, not yet on the rig.
- **Videos and stories have a name,** as takes do: the time Generate was pressed until you give them your own, from the queue on. Your names are kept in the edit's `songs.json`, so they go to the drive too. On the hub, but no new video has been made with it yet.
- **Edits.** A take's songs are called edits, each independent, in a block of its own with one table in time order. They can be deleted one by one.
- **Checkpoints:** states of the whole edit to go back to, also made by every video. Undo covers every change, and several videos can wait in the queue. Before this, a change made while a render waited ended up in the video.
- **History order:** the checkpoint kept when an upload replaces the audio is listed below that upload, not above it: it's the edit from before.
- **Editing before the mix:** a new edit starts with the hub microphone's recording. REC therefore refuses without a microphone that records.
- **The audio belongs to the edit,** its position included. Sync is a pencil on the Audio track. *Update with latest audio* brings a new mix to an older edit.
- **One queue on the hub:** audio, then videos, then ingest.
- **The editor's steps** are Cut, Look, Video and Story, each with only its own buttons.
- **Hub page:** messages are toasts that don't move the page, take titles are big, and each take's card has a moment from its video behind it.

### 2026-12-30
- The editor's video can be popped out into a window of its own, for a second monitor.

### 2026-12-29
- **Screens take turns** at a camera change, instead of all at once, to spare the network.
- **Signal map** on the monitor: what each camera sends, what each screen gets, and how full the network is.
- Screens draw a look the way their device copes with, and in a smaller size when they're slow (found on a Samsung TV).

### 2026-12-28
- A Fire TV stick flickered black as a screen: without a look, screens now show the plain video.
- Black screens show the logo in dark grey.

### 2026-12-27
- **The show:** the hub chooses the camera for any number of screens in the room, by buttons or auto-cut, with a look. It replaced OBS, which was removed along with its streams.
- **Phones stream LIVE** from the same page, replacing DroidCam.
- **LIVE can be saved as a take,** and is by default. LIVE always comes first.
- Phones ask Chrome to protect their recordings, after one phone lost three.
- Two new themes, Addis '72 and Mirrorball '78, for Paper and Phosphor.

### 2026-12-25
- **Smart cut:** a general editor in the settings and a note per cut for the style. Shots can be as short as 1 s, and moves have a strength.
- It's told when each camera has a picture. A phone that stopped halfway isn't used after that.
- Prices, estimate and waiting time corrected against the real runs and the bill.

### 2026-12-09
- **Notifications** to a phone through ntfy.
- Camera roles can be copied from one take to another.

### 2026-12-08
- The archive says when everything will be done, and plays the hub microphone's recording.
- Tripod phones say when they can be switched off.
- Some phones' thumbnails were one second off: fixed.

### 2026-12-07
- **Phones failed in a long session.** Chrome ran out of storage for the pieces after a few GB, and the phones missed every later take. Pieces are plain bytes now, lost ones no longer hold a take back, and the tripod page reloads itself between takes. The cause was confirmed on a phone; the fix hasn't been tested past the point where the old way failed.
- An uploaded mix is synced at once, not after hours of ingest.

### 2026-12-02
- macOS's "Process" look as a filter, through colour tables.

### 2026-12-01
- **YouTube:** several channels, one per video (Brockley Live and YONKS), and a thumbnail made from a frame with the title on it.

## November 2026

### 2026-11-29
- The title strip has a title of its own above the names.
- The tripod page's cassette is gone: a phone in the shot shouldn't draw attention.
- Every YouTube description names the studio.

### 2026-11-28
- **Smart cut:** Gemini listens to the mix and cuts the song. It replaced the automatic cut by rules, and nothing is cut without asking any more.
- **Camera moves:** a slow push in, pull out or drift per shot.
- **The Pis' picture is set by eye** against the phones, by sliders or by matching points. The calibration card was removed. Phones keep automatic white balance and continuous focus; tripod phones lock their exposure at REC.
- **Renders ran out of memory** with heavy looks. The hub's memory limits had never been in force; they are now, with swap as a safety net. The beat pulse failed on songs over about 4 minutes: fixed.
- Joining a phone's pieces is the first step of its ingest.
- Preview copies are made right after ingest. The Cut step has the video and the timeline side by side.

### 2026-11-24
- **Vertical stories** for Instagram.
- The video's dissolves were cut off halfway in every render until now: fixed.

### 2026-11-22
- **Declared finished, with no backlog.** Ideas that weren't built were dropped ([limits.md](limits.md#decided-against)).
- Requests from other websites are refused.
- The repository became public, with READMEs, licences and notices.

### 2026-11-21
- **Shutter 30 ms** for every Pi (was 1/50 s), in takes and LIVE.
- **Tripod phones:** a page of their own, dark and with nothing to press. Phones are known by an id.
- **Delete take** on the archive, also for takes that failed: the first time the hub may delete from the drive. Downloads for videos and audio.
- **The title sequence** replaced the plain title. The video's start and end can be set.

### 2026-11-20
- Themes for the hub page, with a new one every day.
- Calibration aimed at a warm picture instead of a neutral one.

### 2026-11-19
- Names for cameras, phones and takes.

### 2026-11-18
- **YouTube uploads,** always private.
- A stronger power supply for the hub, after several crashes from undervoltage.

### 2026-11-17
- **The drive is the record of every take:** deleting its folder deletes the take.
- **Cameras delete a take as soon as it's verified** on the drive.
- **Sync by hand,** an automatic cut by rules, a title, border and logo, and ten cinematic effects.
- Colours in finished videos were wrong (Rec. 601 instead of 709): fixed.
- The hub page was rebuilt on the editor's stack.

### 2026-11-16
- **Our own editor:** the timeline, the look, and renders on the hub.
- **Ingest copies at real frame times** instead of re-encoding onto a 30 fps grid.
- **Automatic sync** of the mix to the hub microphone's recording.
- **REC restarts by itself** when a camera starts out of sync.
- The recording light, calibration by card, focus help, bounce uploads, and the recording-time limit.
- The hub moved to a 128 GB card.

### 2026-11-15
- **Phones as cameras,** through a web page.
- Decided to build our own editor.
- Ingest onto the real drive, and playback on the hub page. The green light on each camera shows recording.
- REC leaves out cameras that are offline.

### 2026-11-14
- **The first day:** the cameras' sync, Wi-Fi and heat were tested, and the rig built: the camera agent, the hub's page, LIVE, ingest and the installation by Ansible.
- Denoise and Wi-Fi power saving switched off, because both lost frames.
- **Sync comes before copying without re-encoding,** if it ever has to be one or the other.

### 2026-11-07
- The first design.
