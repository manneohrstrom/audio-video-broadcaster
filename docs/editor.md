# The editor

How the editor works and the decisions behind it. How to use it is in the [runbook](runbook.md#bounces-and-videos). The smart cut has [a page of its own](smart-cut.md).

**Who it's for:** someone who isn't technical. Simple and quick, in the spirit of the Instagram editor or early iMovie.

**The model: choose, never arrange.** The take is fixed. The one decision is which camera shows from when to when. Nothing is moved, duplicated or reordered, and no camera has settings of its own.

**Words:** the pages say *edit* and *audio*; the code, files and URLs say `song` and `bounce`.

## Where it runs

- **In the browser:** all editing and playback, decoded with WebCodecs. The Pi 5 has no video encoder, but it doesn't need one for this.
- **On the hub:** storage, the render, and small 540p copies for smooth playback. The full files are too much for the network when several cameras play at once.
- Preact with `htm`, copied into the repo, no build step. It shares its design system with the hub page (`hub/hubd/static/shared/`).
- WebCodecs needs a secure page, hence the one-off Chrome setting ([runbook](runbook.md#editor-full-video)). Without it, the video window shows thumbnails.

## The edit

One JSON file per edit. The smart cut and the timeline change it, the render reads it. Times are nanoseconds on the hub's clock, the same clock as every camera's frames, so nothing depends on frame rates, and a new mix fits an old cut.

| Field | What it holds |
|---|---|
| `cuts` | `{at_ns, camera, move?}`; each holds until the next one |
| `dissolve_s` | How long every camera change takes (0.3 s to start) |
| `look` | One filter, any number of effects, adjustments; each with a strength |
| `trim_ns` | The video's start and end; the edit keeps the whole song |
| `title`, `branding`, `branding_colour`, `thumbnail`, `youtube_channel` | The Video step |
| `story` | The story's own start and end, and its slice per camera |
| `song_version`, `bounce_start_ns`, `aligned_by_hand` | Which audio it has, and where it sits |

In the editor, `static/editor/js/edit-state.js` is the one place that lists what belongs to the edit. Saving, undo and checkpoints all use it, so a new setting is added there once.

It saves by itself on the hub's SD card and is copied to the take's folder on the drive about 2 minutes after the last change.

## Cut

- **Press, drag, release** on a camera's strip: that camera shows for exactly that stretch, and what was there before comes back after it. A shot can be slid or its edges dragged, over other shots if need be.
- **No snapping** to beats, and no transitions to choose from: every change is the same short dissolve.
- A new edit opens with the first Pi camera for the whole song. **Nothing is cut automatically;** the smart cut runs when you press it.
- Stretches a camera didn't record are striped, and a cut to one is refused. Dropped frames are only marked.

### Camera moves

A shot can have a slow push in, pull out, or drift to the left or right. The cameras are fixed on the wall, so it's made in the render.

- **Always centred.** In a close-up the player is in the middle of the picture, so a push goes to the player. A drift only gives a wide shot some life.
- **How much:** 12 % zoom at most, 6 % to start. The Pis record 1080p, so more than that looks soft. A shot under 4 s gets less of its move, not a faster one.
- **Timing:** in a straight line over everything of the shot you see, dissolves included, so it's already moving as it comes in.
- Made with ffmpeg's `perspective`, which places the picture between pixels. The lighter filters step visibly on a move this slow ([measurements](measurements.md#camera-moves)).
- The preview (`camera-move.js`) and the render (`camera_move.py`) are tested against the same numbers.

## Look

One look for the whole edit, never per camera: a **filter** (Studio or Instagram-style), any **effects** (grain, vignette, light leak, halation, an old TV's tube and frame, and so on), film overlays, and **adjust** sliders such as brightness, contrast and warmth.

- **The preview must match the render.** The same formulas are written twice, for the browser (`look/grade.js`, `look-renderer.js`) and the hub (`grade.py`, `look_render.py`), from one definition (`looks.json`). Tests compare them. Where the preview can't match, as with denoise, it says so.
- The cameras' files carry no colour tags and are Rec. 709; the render says so explicitly. When it didn't, saturated colours came out wrong.
- Film overlays aren't in the repo, because of their licences. `hub/tools/add_overlay.py` adds one.

### Colour tables from macOS

A filter can also be a colour table made from one of macOS's own Core Image filters. `swift mac/make_look_table.swift CIPhotoEffectProcess process "Process"` writes `~/.config/studio-multicam/look-tables/process.cube`; the deploy copies every table there to the hub, and each shows up among the Studio filters. They stay out of git, as they're made from Apple's filters. Only colour filters work this way, not blurs or vignettes.

## Video

Start and end, the title sequence, border and logo, thumbnail, YouTube channel, and **Generate video**. The thumbnail and channels are in [youtube.md](youtube.md).

### Title sequence

Timed from the video's start, with the music underneath:

| When | What |
|---|---|
| 0 to 3 s | "Brockley Live" fades in from black and out again |
| 3.2 to 6.95 s | The title: capitals, widely spaced, in its own colour |
| 6.95 to 8.45 s | The video fades in |
| from 7.95 s | A strip along the bottom: its own title, and who's playing |
| 2 s after the strip | The border and logo fade in |

Without the sequence, the border is there from the start and the logo comes at 5 s.

The numbers are in `title-layout.js` (preview) and `title_render.py` (render), and have to be changed in both; a test compares them. The render draws the cards once with Pillow, because ffmpeg can't space letters.

### Border and logo

A 20 px border and the logo, in any one colour, on top of everything else. They're off until switched on. The images are made by `hub/tools/make_brand_frame.py`.

## Story

A vertical 1080×1920 version for Instagram: a 9:16 slice of the same picture, look included, without titles, border or logo.

- The slice's place is set **per camera**, since the cameras don't move.
- At a cut the two slices dissolve. A cut can be set to *glide* instead: the slice then travels to the next camera's place.
- It has its own start and end, and the sound fades at both.
- It's never uploaded: download it on the phone and post it from there.

## Audio and sync

- **An edit has one audio track.** Which file it is, and where it sits, are part of the edit like a cut: undone, kept in checkpoints and restored with them. There are no audio versions to choose from.
- **A new edit starts with the hub microphone's recording**, so it can be cut before there's a mix. This is why REC insists on a microphone. The recording is put on the hub's clock first, so the cut still fits when the mix comes.
- **Automatic sync** runs when a mix is uploaded (`hub/ingest/audiosync.py`). It compares when notes and drum hits begin in the mix and in the room recording, over the whole song and in 20 s windows, and fits one straight line through the answers. Comparing the raw sound doesn't work: a room microphone and close microphones are too different. It says how sure it is, and never guesses silently.
- **By hand:** the pencil on the Audio track. It moves the sound under the pictures and never moves the cuts. Audio that couldn't be placed can still be edited; the pages say "may need manual audio alignment".
- **Update with latest audio** puts a newer upload into an older edit and changes nothing else. An orange triangle says that an edit isn't using its newest audio.

## Checkpoints

Like named versions in Google Docs: one straight line of states of the whole edit, with no branches.

- Made by hand, by every **Generate video** and **Generate story video**, and before anything replaces the edit (a restore, a smart cut, new audio, a save from another window).
- Restoring brings back everything exactly, audio included, and first keeps what you had.
- **A video is made from its checkpoint**, not from the edit as it is by then. So several can wait in the queue while you go on.
- Undo covers every change to the edit, not only the cut.
- Finished videos are found and watched on the hub page, not in the editor.

## Render

`hub/ingest/edit_render.py`, on the hub.

- **One decoder per shot, one after another,** into a single encoder. Opening every shot at once would run the hub out of memory.
- For each frame of an exact 30 fps timeline, it takes the camera's frame nearest in real time.
- **1080p30 H.264, CRF 16, sound at 384 kbps.** The file on the drive is the master, so it's kept at high quality, around 9 GB for 11 minutes. That's on purpose.
- A video is numbered, never replaced, and its edit is saved beside it.
- It pauses for takes and LIVE.
- It starts only with room for the video on the hub and the drive (about 1 GB a minute, and 1 GB to spare).
- REC or LIVE while the finished video is copied to the drive stops only the copy, which is done again afterwards.
- **It's slow, and the look decides how slow.** Two full songs took 8 and 12 seconds per second of video. The light leak is the slowest effect.

## Beats and movement

- **Beats** (`beats.py`) are found in each mix. The smart cut places its cuts on them, and the *beat pulse* effect follows the bars. Tempo is measured in 20 s stretches, because the music's tempo moves on purpose.
- **Movement** per camera (`motion.py`) is still measured at ingest, though nothing reads it now. It's kept because the smart cut may use it one day (user decision).
