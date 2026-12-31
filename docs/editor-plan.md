# Editor plan: from takes to finished videos

> **Closed at 1.0 (2026-11-22).** This is a record of the work as planned, kept for reference. Nothing in it is still to do: see [release-1.0.md](release-1.0.md).

Status: **accepted by the user (2026-11-16), with the recommended answers to all four decisions below. Sections 4 and 5 (the UI) revised from the user's requirements the same day; a clickable mock-up first, then building M-E3 against the S1 take (user OK to start now).** Spikes E1–E3 run alongside Phase 4 Track B; the main work (M-E2 on) follows Track A. Sources: the user's direction of 2026-11-15 (our own editor; `docs/design.md`, "Editing"), the conversation of 2026-11-16 (web editor on the hub, bounce upload, automatic cut, changes by hand, render for YouTube), Phase 3 results (`docs/phase3-results.md`) and the ingest-time question (`docs/phone-plan.md`).

## Goal

Get from a take on `STUDIO` to a finished, synced video with no outside editing software:

1. Upload the Logic bounce, one or more per take (one per song is normal). It's synced to the take automatically (Phase 4 Track A).
2. The hub makes an **automatic cut** for each song: which camera is on, from when to when.
3. In the browser, the user **changes the cut** if they want: chooses which camera is on at each moment (step 1), then picks a look for the whole video (step 2).
4. The hub **renders** the result: a YouTube master with the bounce as its soundtrack.

The automatic cut uses simple rules.

## Where it runs

- **Hub (Pi 5):** stores and serves the media, runs the automatic cut, does the render. Like ingest, the render runs only when no take or live session is active, and pauses (SIGSTOP) on REC or LIVE.
- **Browser (on the Mac, or any computer on the LAN):** the editor UI. Playback and scrubbing are decoded in the browser, so the Pi 5's lack of a hardware encoder doesn't matter while editing.
- Served by the hub, no build step. The editor uses Preact with `htm` (user decision 2026-11-16), copied into the repo and pinned. It has its own design system (CSS tokens plus our own components: buttons, sliders, filter tiles, strips, tabs) and type checking with JSDoc and `tsc --checkJs` on the Mac. The hub's other pages stay plain JS.

## 1. Ingest: copy at real timing instead of re-encoding (changes a settled decision; needs the user's OK)

**Today.** Ingest re-encodes every camera onto an exact 30.000 fps grid (libx264, about real time per camera-hour on the Pi 5). That gave editing software a clean constant-rate file. A big session (4 Pis, 5 phones, 2 hours) is about 18 hours of ingest.

**Proposed.** Ingest rewraps with `-c copy`, and every frame keeps its real capture time (from `--save-pts` and `first_frame_wallclock_ns`; for phones, the page's hub-clock frame times). A dropped frame becomes one long frame. Timecode, verify against the manifest (gaps included), `take.json` and rough sections stay as they are. Ingest drops from hours to minutes per camera-hour, mostly the pull.

**Why sync still holds.** Sync comes from timestamps, not from the file's frame rate. The render (section 6) builds the exact 30.000 fps output timeline locked to the bounce and, for each output frame, takes the source frame nearest in real time. That's the same logic as today's conform. It runs once on the final cut instead of on every camera-hour, and footage gets one encode instead of two. The rule "never stamp frames as exactly 30.000 fps without fixing the timing" is still met.

**Already-conformed takes** stay as they are. A constant 30 fps file is just a special case of "every frame has a time", so the editor reads both.

**Resolves** the ingest-time question in `docs/phone-plan.md`. On acceptance, the "Ingest" item in `CLAUDE.md` and `docs/design.md` gets updated.

## 2. The edit as data

One JSON file per song, the edit. It's what the automatic cut writes, what the timeline UI changes, what the render reads, and later what the agent proposes. Times are take time in nanoseconds on the hub clock, the same clock as `first_frame_wallclock_ns`, so nothing depends on frame rates.

```json
{
  "version": 1,
  "take": "20261115-231111",
  "song": "Track 2",
  "bounce": "audio/track-2/v3/synced.wav",
  "range_ns": [start, end],
  "cuts": [
    {"at_ns": 0, "camera": "cam1"},
    {"at_ns": 5400000000, "camera": "cam3"}
  ],
  "look": {"colour": "warm-film", "colour_strength": 0.6, "overlay": "grain", "overlay_strength": 0.25},
  "outputs": ["youtube"],
  "made_by": "auto-v1",
  "notes": []
}
```

- A cut holds until the next one. The first cut is at the song's start.
- `made_by` records whether a cut came from the rules, the user, or later the agent, so the agent can learn what the user changed.
- **Where it lives:** the working copy is on the hub's SD card and is saved as you edit (so the drive doesn't need to be mounted read-write while you work). It's written to the take's `edits/` folder on `STUDIO` on save and on every render, via `.part` and rename. The hub never deletes from the drive; older versions are kept as `edit.v<N>.json`.

## 3. Automatic cut, version 1 (rules)

Per synced song segment (from Track A), using the rules already in `docs/design.md` as the starting point:

- Tempo and beats come from the bounce (onset detection, in Python on the hub). Cuts go on beats, preferably on bar lines.
- Hold each shot 4–10 s. Come back to a wide camera regularly (which one is wide is set per take on the hub page).
- Prefer cameras with movement (frame-difference energy per camera, computed at low resolution when the cut is made).
- **Never cut to a camera inside a rough section** (from `take.json`), or outside the time that camera recorded.
- Deterministic: the same inputs give the same cut, so a re-run doesn't surprise the user.

It runs right after a bounce is synced, so the cut is ready the first time the user opens the song.

**Built 2026-11-17 (hub-ingest 0.16.0, hubd 0.24.0; deployed later that day).** As built, with the user's ear checks on their own studio tracks (mostly jazz improvisation: the tempo shifts quickly on purpose):
- Beats (`hub/ingest/beats.py`, `beats.json` next to each bounce version): tempo per 20 s chunk, re-measured every 2 s (user: "20 s chunks"); beats that float with the band from beat to beat; bar lines; per beat a confidence (pulse × how busy the music is) and a hit strength. Six of eight ear-checked passages had the right tempo; the two wrong ones are not in the onsets (one 4:3, the band pulses at 120 where the user feels 90; one at half the felt 155). Accepted for v1: cuts prefer beats with a real hit, so they land on the music either way.
- Movement (`hub/ingest/motion.py`): from the proxies' keyframes (every 0.5 s), 64×36 grey, the camera's noise floor removed.
- Rules (`hub/hubd/auto_cut.py`): shots 4–10 s, longer in calm music and shorter in busy; cut on the best beat in reach (the one of a bar, a strong hit, trusted beats); start on the wide camera and back about every 30 s; else the camera moving most among those not just shown. The editor starts from it once `beats.json` exists (`made_by: "rules-v1"`), ahead of the quick mix's cut. Pi cameras only.
- The wide camera is the sync server.

## 4. Editor UI: step 1, the cut

*Revised with the user, 2026-11-16 (requirements below are theirs; replaces the first draft of this section). Needs the user's OK before building.*

**Who and where.** The main editor is not technical. The interface has to be simple and quick, in the spirit of the Instagram video editor or early iMovie (visual filmstrip timelines). It runs on a Mac mini with two monitors, so there's plenty of room.

**The model: choose, never arrange.** The take is fixed. The only editing decision is *which camera is showing from this moment on*. Nothing is moved, trimmed, duplicated or reordered, and there's no non-linear editing. A cut holds until the next one (the edit format in section 2 already works this way). *(2026-11-21, user, after the first real edit: the video's **start and end** can be set (`trim_ns` in the edit, [start, end] in ns from the start of the range, null for the whole song): the clap or count-in stays in the edit, the render and YouTube get only the part between. Set in the Title step (called Video since 2026-12-31), with the keys I and O, or by dragging the brackets on the ruler. And a dragged shot or edge runs over the shots in its way, as far as it's dragged; two shots of the same camera that meet become one.)*

**Layout (one screen):**
- **Video window:** the program output (the chosen camera) at the playhead. With the look from step 2 applied, so it looks like the result.
- **Program strip** across the top: the cut as made so far, as coloured blocks per camera, with filmstrip thumbnails.
- **One strip per camera** below it, always all of them, laid out horizontally over the song's whole length: filmstrip thumbnails, so you see at a glance what every camera is doing over time. Rough sections and times a camera didn't record are greyed out.
- **Audio waveform** of the bounce under the strips, to see where the parts of the song are.
- **Hover:** with the mouse over any strip, that camera's frame at that exact time shows larger (a tooltip-sized preview), and a hover line runs across every strip so you can compare all cameras at that moment.

**Interactions:**
- **Scrub:** click or drag anywhere on the timeline to move the playhead; very fast and responsive. Space plays and pauses with the bounce as audio.
- **Choose a camera:** click a camera's strip at a time to show that camera from there on (until the next cut). Keys 1–6 do the same at the playhead.
- Drag a cut's edge in the program strip to move it; delete a cut (the previous camera continues). Undo and redo.
- **No snapping** to beats or bars (user: it would be annoying; can be added later if missed). Cut points land where you click.
- Zoom in and out of the timeline (whole song down to a few seconds).
- The automatic cut (section 3) fills the program strip the first time a song is opened, as a starting point; the user overrides it freely.
- Saved automatically as you go.

**No transitions to choose from.** Every camera change is a short, subtle dissolve (user, 2026-11-16; length to settle in the mock-up, starting at about 0.3 s). The render needs two decoders running during each dissolve: check memory on the hub (E3 measured ~88 MB per decoder at 2 threads, 180–290 MB free).

**Screens:** must work on one screen, including a laptop (the editor may work on one). **Stretch goal:** "Pop out video" opens the video in its own window for the second monitor, with the strips on the first (user, 2026-11-16). *Built 2026-12-30 (hubd 0.93.0, user).*

**Under the hood:**
- The camera strips need small thumbnails along the whole take. The hub makes them once per take (for example one 160-pixel frame per second per camera, packed into sprite sheets) as a step after ingest, and keeps them on its SD card. Hover previews and strips use them; playback and the video window use WebCodecs on the real files (spike E2), for exact frames in sync with the bounce.
- Media is served from `STUDIO`, mounted read-only for playback and unmounted 5 minutes after the last playback (the existing playback rule).

**Mock-up feedback (user, 2026-11-16), changes the above:**
- **Choosing a camera is press, drag, release** on a camera's strip: where you press is the start, you drag left or right, and where you release is the end. That camera is shown for exactly that stretch; before and after it, the cut stays as it was (the camera that was on before comes back at the end). This replaces "click = this camera from here until the next cut". The user found the click model hard to judge; the mock-up gets drag-select next, before more usability judgement.
- **Slide a section of the cut** (user, 2026-11-16): on a camera's strip, press inside a stretch that's in the cut and drag to nudge it left or right, keeping its length; the shots either side give way (down to 0.2 s). Its edges resize it (the same as dragging the cut handles on the program strip). Built in mock-up v3.
- **A splitter between the video (top) and the timeline (bottom)**, dragged up and down, in both steps; the video window is sizeable in both.
- **Zoom is a horizontal slider**, not − / + buttons.
- The rest of the layout: "really great".

## 4b. Sync by hand (user, 2026-11-17)

*Changed 2026-12-31 (user: "The sync should belong to the current snapshot, just like an edit decision or a visual style"; hubd 0.97.0), and this replaces what's below where they differ:*

- An edit has **one audio track**, with no versions to choose from. Which file it is (`song_version`) and where it sits (`bounce_start_ns`; null: where the hub puts it) are in the edit file and in every checkpoint, so restoring one brings its audio back exactly where it was. "Update audio track" replaces it after keeping a checkpoint; files that were replaced stay for the checkpoints and videos that use them.
- **Sync opens only when asked**, with the pencil on the timeline's Audio track (user; it was a button in the header), in place (no page of its own, no `?mode=sync`). Save is one change to the edit (`audio position`): undone, redone and saved like a cut.
- Audio the hub couldn't align opens like any other: where the audio before it was, else the failed sync's best guess, else the take's start (`hub/hubd/audio_position.py`, `static/editor/js/audio-position.js`). The archive says "may need manual audio alignment" until it's been saved in Sync.
- **Update with latest audio** (user; hubd 0.98.0): for an older video with a new bounce. Restore is always exact, old audio included; then this button in the Cut step's header, there only when the edit isn't using the newest upload, swaps in that file and nothing else. An orange triangle on it, and on the Audio track in every step, says the edit has older audio. It goes where the user last put that file by hand, else where the hub aligned it.
- `sync.json` is only the automatic sync's answer now. Older ones made by hand still count.

*Built 2026-11-17 (hubd 0.23.0): the editor's Sync mode.*

For a bounce the automatic sync (Phase 4 Track A) can't place ("needs sync") or is unsure of ("may need manual audio alignment"), or one that's simply wrong: move the bounce against the video by hand.

- **Where:** in the editor, a "Sync" mode on the song, reachable from the take card's "needs sync" and "may need manual audio alignment" lines as well as for a synced bounce.
- **How:** drag the bounce waveform left or right against the camera strips, and nudge it in steps of 1 frame (33 ms) and 10 ms (keys and buttons). Playback and scrub use the current offset, so you can check on a visible hit (a drum stroke, a clap, a strum) on any camera.
- **Starting point:** the automatic result if there is one; otherwise the bounce placed at the start of the take, or the best match the sync found, even when it wasn't confident enough.
- **Saving** writes `sync.json` with `anchor: "by hand"` (the automatic result kept next to it, as `sync-by-hand.json` was for S1), so "Make video" appears and the cut works as usual. Drift: kept from the automatic match if it had one, otherwise 0 (one offset; a few ms over a song).
- **The cut stays put:** cut times are on the hub clock, so moving the bounce moves the music under the pictures, not the cuts against the pictures. The song's range is rebased if the bounce now starts or ends elsewhere (as for a new bounce version, section 6b).
- **"Sync again"** still runs the automatic sync and replaces a by-hand result only if you choose it.

## 5. Editor UI: step 2, the look

*Revised with the user, 2026-11-16: replaces "colour per camera". The look is global, for the whole video, not per camera.*

A second step (a tab, after the cut is done): **what's the vibe of this video?** It works like Instagram, with Instagram's words: **Filters** (tap through, see the result at once; tap the chosen one again for its strength) and **Effects**. A first set is proposed in the mock-up for the user to trim. **No tabs between Filters and Effects** (user, 2026-11-16, mock-up feedback): one horizontally scrolling row of filters, and below it one horizontally scrolling row of effects, both visible at once.

- **Two separate choices:**
  - **Colour look:** a preset grade (a LUT), e.g. warm film, faded, cool night, punchy, black-and-white.
  - **Overlay:** a texture or effect on top, e.g. analogue film grain, light leaks, vignette, VHS, soft glow.
- **Strength slider for each** (0–100 %, e.g. 25 % grain), blending the effect with the image.
- **One look per song** (user, 2026-11-16): one video per bounce, one bounce per song, so one look per bounce, not per session. Effects can be stacked (e.g. grain and vignette), each with its own strength.
- **Camera matching stays automatic and invisible:** each device's correction from its calibration card readings (Phase 4 Track B, B4: the phones' tint and colour rendering against the Pis') is applied before the look. The user never sees per-camera controls.
- **The preview must match the render:** the look and overlays run in WebGL in the browser and the same maths in the hub's render (ffmpeg `lut3d` for colour; overlays generated the same way on both sides, e.g. grain from a fixed seed). Per camera, the match correction and the look combine into one LUT, so colour costs what spike E3 measured (0.53× real time). Overlays add render cost; to measure.
- **The cinematic set** (user, 2026-11-17: "do all 10"): **Halation** (red-orange halo around bright lights), **Letterbox** (16:9 to 2.39:1), **Projector** (gate weave in whole pixels and brightness flicker), **Clarity** (local contrast), **Light trails**, **Colour pop** (keeps the warm colours, the rest goes grey; in the colour table), **Beat pulse** (a zoom punch on each bar of the bounce, from `beats.json`) and **Denoise** (`hqdn3d` before the look, render only: the preview can't do temporal denoise and says so), plus a **Split tone** adjustment and four film grades (Bleach bypass, Teal & orange, Tungsten 800T, Print film). Light trails show in the preview only while playing (they need the previous frame).
- **Colour tables from macOS** (user, 2026-12-01: "Photo Effect Process", the macOS look ScreenFlow offers): a filter can be a colour table (a `.cube` 3D LUT) instead of grade settings. `swift mac/make_look_table.swift CIPhotoEffectProcess process "Process"` runs macOS's own Core Image filter over a 33³ grid of colours (sRGB in and out) and writes `~/.config/studio-multicam/look-tables/process.cube`; the deploy copies every table there to the hub's `/var/lib/hubd/look-tables/`. They stay out of git, as they're made from Apple's filters. hubd lists them (`/api/look-tables`, named by the table's TITLE) and serves them (`/look-tables/<id>.cube`); the editor shows each with the Studio filters (user, 2026-12-02: no group of its own; id `table:<id>`, grade `{table: id}`, `look/look-tables.js`), with the usual strength; the preview (`grade.js`) and the render (`grade.py`) look colours up in the same table, trilinear. Only colour filters can be tables (one colour in, one colour out: Core Image's photo effects, sepia, monochrome…, not blur or vignette). Checked against macOS: Process applied by Core Image and by the table to real frames (cam2 and a phone, take 20261127-192905) differ by 0.1 of 255 on average, at most 7. Other macOS colour filters can be added the same way, with no code: run the script with their name.
- **Not in v1:** per-camera colour controls, keyframed or changing looks, masks, split screen, picture-in-picture.

## 5b. Editor UI: step 3, the title (the "Video" step since 2026-12-31)

*2026-12-31 (user): the steps are **Cut, Look, Video, Story**, and each has only its own buttons: Generate video (was Make video) and the YouTube channel in Video, Generate story video (was Make story) in Story, Update with latest audio and the dissolve in Cut. "Play the video" and "Play the story" play from start to end, or stop.*

*Added by the user, 2026-11-18 (titles were "not in v1" before).*

**Rebuilt as a title sequence (user, 2026-11-21).** With the title on, every video opens the same way, timed from the video's start (the music plays underneath; the border and the standard title are to be decided later):

1. **From black, "Brockley Live" fades in** (0-0.75 s), stays to 2.25 s and fades out to black (gone at 3 s): "Elastic" (`Barlow-Elastic.otf`, a Barlow Regular supplied by the user, SIL OFL), shaped so its contextual alternates (stretched letters) apply, word by word as the browser does, 83 px in the 1920×1080 picture, no extra letter spacing, as written (capital B and L; user, 2026-11-21), always cream (`#f3ead8`), centred (user, 2026-11-21: was Outfit Bold, spaced).
2. **After 0.2 s of black the title fades in** (3.2-3.95 s), stays to 6.2 s and fades out (gone at 6.95 s): Outfit Bold (Google Fonts, SIL OFL; user's pick), 83 px, letters 33 % of the size apart, capitals, in the title's colour (any colour; cream by default). A title too wide for 1632 px gets smaller until it fits. Stages one and two were cut to 75 % of their first lengths (user, 2026-11-21).
3. **The video fades in from black** (6.95-8.45 s), and at 7.95 s **a strip along the bottom** (black at 50 %) dissolves in (0.7 s), left-aligned 144 px from the left edge (user, 2026-11-21), cream, 38 px, no extra spacing, as typed: the strip's own one-line title in Outfit Bold, 16 px of extra space, then the lines below it (who's playing) in Outfit Regular (user, 2026-11-29). Either can be left empty. After "Names stay for" (3-20 s on the slider, 6 s by default) it dissolves out.

- **Border & logo** (the brand frame; its switch and colour are in the Title step since 2026-11-21, called Video since 2026-12-31): with the sequence, the border and the logo both fade in 2 s after the strip is gone (or after the video is in, with no names) (user, 2026-11-21); with the sequence off, the border is on from the start and the logo fades in 5 s into the video.
- **Preview = render:** the same font file and numbers in the preview (`static/editor/js/title/title-layout.js`: a black layer and three canvases over the video) and the render (`hub/ingest/title_render.py`: Pillow draws the three cards once as PNGs, letter by letter at advances measured at 100× the size, since ffmpeg's drawtext can't space letters; the encoder's filter graph fades the video from black and fades the cards in and out, after the look and its effects and under the border and logo). A test checks timing and layout against each other; a side-by-side of the preview and a render matches within ~2 px.
- *Before (2026-11-18 to 2026-11-21): a title line and lines below it in Figtree, left-aligned, over the picture at a chosen time.*

## 6. Render

- **Output timeline:** exact 30.000 fps, starting at the song's start, with the synced bounce as the only audio. The bounce is already aligned and drift-corrected to the take's clock by Track A.
- **Picking frames:** for each output frame at time *t*, take the active camera's frame with the nearest real time. A missing frame repeats the previous one; the automatic cut avoids rough sections, so this is rare in practice. This is today's conform logic (ffmpeg `fps=30` on the time-of-day grid, `docs/progress.md` 2026-11-15) applied per segment.
- **Pipeline:** one ffmpeg process per output. Each cut segment is trimmed from its camera by timestamp, put through that camera's LUT, joined (concat filter, hard cuts), and encoded once. Only the active camera is decoded at any moment.
- **YouTube master:** 1920×1080, 30 fps, H.264 (libx264, preset and CRF tuned in spike E3, starting at the ingest's veryfast CRF 16), audio AAC 320 kbps from the bounce WAV, `.mp4` with faststart. Written to `edits/<song>.mp4` on `STUDIO` via `.part` and rename.
- **Cost:** about real time per output on the Pi 5, more with colour filters (spike E3 measures it). A 4-minute song is about 5 minutes; a 1-hour session is about an hour per output. Fine overnight, like ingest.
- **Progress** on the hub page, as with ingest: progress bar, ETA, pauses for REC and LIVE.
- **Check after rendering:** duration matches the song; frame count is exactly 30 × duration; one spot-check per segment that the rendered frame matches the expected source frame. Same spirit as ingest's verify.

## 6a. Checkpoints and the render queue (user 2026-12-31; built, hubd 0.94.0)

- **Like named versions in Google Docs:** one straight timeline of the song's edit, no branches. Any state can be named, looked at, and restored; restoring makes it the newest version and first keeps what was there as a checkpoint.
- **When:** by hand (a name, or its time), at every "Generate video" and "Generate story video" (a story works just like a video), and before a restore, a smart cut, new audio or another window's save replaces the edit, unless a checkpoint holds that state already.
- **What:** the whole edit (`static/editor/js/edit-state.js`), as a copy that never changes: `/var/lib/hubd/checkpoints/<take>/<song>/<id>.json`, also in the take's folder on the drive. The audio is part of it, both which file and where it sits (since 0.97.0; section 4b).
- **Renders are made from their checkpoint**, so several can wait in the queue while the edit goes on changing. Videos from before get theirs from the edit beside them on the drive.
- **Undo covers every change to the edit**, not only the cut.
- **Watching finished videos and YouTube links are on the hub page only**, in one table per edit in time order (`static/hub/js/song-history.js`), under a first row that opens the edit as it is now: audio (with a player), videos (with their YouTube upload), stories, checkpoints.
- **Edits** (user 2026-12-31, hubd 0.95.0): on the pages a take's songs are called edits (called outputs for a few hours; still `song` in code, files and URLs). Each is a block of its own on the hub page: they have nothing to do with each other. "+ new edit" makes one; "update audio track" inside it uploads its next bounce.
- **Editing before the mix:** a new edit starts with the hub mic's recording as bounce v1 (`hub/hubd/hub_mic.py`: a copy at the hub clock's speed, since the mic's clock is up to 2000 ppm off; checked against a real mix: 10 ms apart, the same at 0:30 and 7:20). The hub mic is a hard requirement: REC refuses without one that records (LIVE doesn't need it). An edit of an older take without its recording needs an audio track before it can be edited. Cuts are on the hub clock, so the edit fits the mix when it comes.

## 6b. Video versions (user 2026-11-16; built)

*The take card and the choice of bounce versions described here were replaced on 2026-12-31: sections 4b and 6a.*

- Rendered videos are numbered per song: **video v1, v2, v3, …** (not "final" / "quick"), each noting the bounce version inside it ("video v3 · bounce v2"), on the take card and in the editor.
- **The edit (cut, dissolve, look) belongs to the song, not to a bounce version.** Today the working copy is stored per bounce version (`edits/<take>/<song>/v<N>.json`); move it to one per song. Its times are on the hub clock, so a newly uploaded and synced bounce (e.g. a new mix) fits it as is (the range is rebased if the new bounce starts or ends elsewhere).
- Re-rendering with a new bounce is one step: upload bounce v3, it syncs, "Make video" makes the next video version with the same cut and look and the new audio. The editor shows which bounce it uses (newest synced by default, can be chosen).
- Every video version is kept (the hub never replaces a file on the drive).
- **Take card layout** (user, 2026-11-16: the hub mic line sits with the bounces and makes no sense there): top section = the recording (cameras and their ingest steps, the hub mic's scratch recording); a divider; bottom section = the music: one group per song (Track 1, Track 2, …) with its bounce versions (upload a new one there), sync state, "✎ Edit" and its video versions ("video v3 · bounce v2", "▶ Watch").
- **No "Make video" / "Make again" on the hub page** (user, 2026-11-16: confusing; you always look at it in the editor first). The quick mix's automatic cut becomes only the editor's starting point; the take card shows "✎ Edit" and the song's video versions with "▶ Watch". Videos are made from the editor only.

## 6c. Border and logo (user, 2026-11-17; built)

Every video on the channel has a white border and the Brockley Live logo in the bottom right. The editor's Video step (at first its footer) has a **Border & logo** switch (off by default, saved with the edit as `branding`). It is the topmost layer: on top of the look, its effects, the film overlays, the grain and the dissolves, and nothing changes it.

- Colour (user, same day): a colour picker next to the switch, white by default, saved as `branding_colour` ("#rrggbb"). The image is white with transparency, so the editor uses it as a CSS mask over the colour and the render multiplies it by the colour (lutrgb) before the overlay: both give exactly that colour.
- Sizes (user, option A of three mock-ups): border 24 px on every side, covering the picture's edges; logo 345 px wide (18 % of the width, its empty margin trimmed); 32 px in from the border's inner edge, right and below; no shadow.
- One image does both: `hub/hubd/static/editor/brand/brand-frame.png` (1920x1080, transparent except border and logo), made by `hub/tools/make_brand_frame.py` from `hub/brand/brockley-live-logo.png`. The editor lays it over the video window; the render overlays it last in the encoder's ffmpeg graph (`edit_render.brand_overlay`). Change the numbers in the script and rerun it to restyle.

## Spikes (before building)

| | Spike | Done when |
|---|---|---|
| **E1** | **Copy at real timing.** Rewrap one existing Pi take and one phone take with `-c copy`, keeping real frame times (mkvmerge timestamps, as ingest already does, then into `.mov` with timecode). Check frame count and per-frame times against the manifest, gaps included, and the timestamp precision the container keeps. Uses existing takes (no new session). | Every frame's time within 1 ms of the manifest; file plays in Chrome and Safari; ffmpeg reads the times back. |
| **E2** | **Browser playback.** A throwaway page that decodes 4 cameras (then 5, with a phone) with WebCodecs, in sync with a WAV, with seeking, on the user's Mac. | Smooth playback and frame-accurate seeking with all cameras, or a known limit (then: lower-resolution thumbnails, or proxies). |
| **E3** | **Render cost.** Render a 4-minute multicam cut with LUTs from existing takes on the hub, at a few presets. | Seconds per output second known; hub temperature logged; a preset chosen. |
| **E4** | **Auto-cut rules** on an existing take with a bounce (after Track A's A1 session, or with Phase 3's clap-test data). | A cut the user finds watchable as a starting point. |

## Milestones

| | Milestone |
|---|---|
| E1–E3 | Spikes; no user time needed apart from looking at E2 on the Mac. |
| **M-E1** | Ingest switched to `-c copy` with real timing (if the user OKs section 1). Tests; `CLAUDE.md` and `docs/design.md` updated. |
| **M-E2** | Edit format; automatic cut v1; render (YouTube master); render progress on the hub page. A finished video with no UI work yet. |
| **M-E3** | Step 1, the cut (section 4): thumbnails after ingest, video window, camera strips, waveform, hover, scrub, choose a camera, save. Can be built now against the S1 take (synced by hand), ahead of Track A. |
| **M-E3b** | Sync by hand (section 4b): drag and nudge the bounce against the video, save as `anchor: "by hand"`, links from the take card. Tests. After M-E3. |
| **M-E4** | Step 2, the look (section 5): colour presets and overlays with strength, preview in WebGL, the same in the render, automatic camera match from the card readings. |
| **M-EX** | Exit checks; `docs/editor-results.md`. |

**Depends on Phase 4 Track A** (synced bounces and song segments) for everything from M-E2 on. M-E1 and the spikes don't, and can run alongside Track B.

## Exit criteria

1. A real session's song goes from bounce upload to a rendered YouTube file with no step outside the hub page.
2. The render stays in sync with the bounce within one frame from the start to the end of the song (checked with claps, as in Track A's acceptance test).
3. The rendered look matches the browser preview (side-by-side stills, no visible difference).
4. Ingest of a real session with `-c copy` keeps every frame's time and passes verify (if section 1 is accepted).
5. REC or LIVE during a render pauses it at once without affecting the take, and the render then resumes.

## Decisions for the user

1. **Ingest switch to `-c copy` with real timing: answered (2026-11-16).** Yes, once spike E1 passes. Until then the conform stays as built. `CLAUDE.md` updated.
2. **Order: answered (2026-11-16).** Spikes E1–E3 alongside Track B; the editor's main work (M-E2 on) after Track A, which it depends on. Phase 4's B, A, C order stays.
3. **Colour in v1: answered (2026-11-16).** The basic controls in section 5 (plus an optional `.cube` look).
4. **Vertical story version: dropped at 1.0; asked for again and built 2026-11-24 (user).** The Story step: a 9:16 slice of the finished video (look and effects included, no title sequence or border), placed per camera by dragging on the video; at each cut it stays while the two slices dissolve (the default) or, chosen per cut, glides across with the dissolve; its own start and end; "Make story" renders 1080x1920 on the hub (`hub/ingest/story_render.py`), listed in the archive as "9:16 story".
