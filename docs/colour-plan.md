# Colour plan: one look for every camera

Plan, 2026-11-28 (user: "proceed with the plan"); built step by step. The findings behind it are in `docs/progress.md` (2026-11-28, evening: the studio test).

## As built (2026-11-28, late): no card, the Pis set by eye

Step 0's measurement (below) showed the card can't do what the plan asked of it, and the user
proposed the simpler way (2026-11-28: "what's wrong with just a completely manual approach ...
skip the card altogether ... I can look at the preview and I can compare it with the phone ...
and I'll just basically eyeball"). So, replacing baseline 1-3 and 8 and steps 1-2:

- **The Pis' picture is one setting for all four, set by eye** on the hub's cameras view, where
  the Pi tiles and the phone tiles sit side by side. "Pi picture": three sliders, warmth
  (red against blue), tint (both against green) and brightness (gain), in stops
  (`static/hub/js/picture.js`); a slider is sent when it's let go (`POST /api/picture`), every
  camera takes a new picture, "back" returns to the picture the view opened with. Kept for
  every take and LIVE (a running LIVE stream takes it at once). Not during a take.
- **Match to a phone** (user, 2026-11-28, hubd 0.70.0): in the panel, pick a Pi and a phone that
  see the same part of the room and click the same spots on both pictures (about five pairs,
  matte surfaces). **Match** sets all three sliders, always (user: no checkbox, "all of this
  feature is doing is to set up the sliders"): the median difference of the pairs in linear
  light (R/G, B/G, luminance), corrected in up to four rounds of set, new Pi still, measure, the
  colour steps divided by a measured sensitivity (the camera's colour matrix mixes the
  channels). The phone's picture the points were picked on is the target. Each point is drawn as the square it measures, with a magnifier under the
  cursor (the Pis' wide pictures show a surface small). The points are kept
  in the browser per pair. Then check by eye and tweak (`static/hub/js/picture-match.js`,
  `components/MatchDialog.js`).
- **The card calibration is gone:** `calibrate.py` (the watcher, the warm target, reconcile),
  `calib.py`'s card reader (its sharpness for focus help is now `sharpness.py`), the card
  itself (`hub/calib/`), `/api/calib/measure`, the calibration chimes and status, the phone
  page's card test, and step 0's `card_check.py`. Takes no longer carry calibration records.
- **Phones as built in step 3** (baseline 4-7): automatic white balance, continuous
  autofocus, the page decides the mode, tripod exposure locked at REC (hubd 0.67.0).
- Saturation and contrast: sliders only if, once the colour matches, the Pis still look more
  saturated or contrasty than the phones (both camnode and `mediamtx.yml`: LIVE looks like a take).
- Left as is: the light changing (other bulbs, daylight) means tuning again by eye; the phones
  follow it by themselves.
- **Status:** steps 0, 3 and 5 done, 1 and 2 replaced by the sliders (hubd 0.68.0). Still to do:
  the user tunes the sliders against the phones; a take to check the phones' new rules
  (tripod exposure locked at REC, continuous autofocus); step 4, handheld drift, only if the
  user wants it.

**Why the card couldn't do it** (step 0, take 20261128-185654: the card shown ~15 s to each of
four phones, with Pis seeing it too; read every 2 s from the recorded video; median same-moment
ratios, 1.000 = the same): two Pixel 3a phones B/G 1.49 and R/G 0.75 apart (each phone's auto
white balance adapts to its own view, so there is no single phone reading of the card); cam1
against cam4, nearly the same settings, B/G 0.62 (the card only 20-35 px in the Pis' wide
pictures, where noise and compression dominate the grey). And the card readings of Pis and
phones overlapped while the Pis' whole pictures were much warmer (B/G 0.28-0.38 against
0.57-0.72): the difference is how each renders the room, which a grey patch doesn't show.

The rest of this file is the plan as it was written.

## Why

In take 20261127-192905 the five phones look alike and the four Pis look different: warmer
(amber walls), more saturated reds, more contrast. Two looks in one video. The user likes the
phones' look ("I really loved the way that the phones captured the studio") and wants every
camera to match it, and the colour to stay put as a camera's view changes.

## What we know (measured, 2026-11-27 and 2026-11-28)

The grey patch of the calibration card, read by the hub from each camera's picture (sRGB
levels; R/B higher = warmer):

| Camera | How | R/B of the grey |
|---|---|---|
| Phones on auto (Pixel 9a, 3a, 3) | automatic white balance | ~1.6-1.75, all three alike |
| Pixel 9a locked at 2850 K (Chrome's lowest) | manual white balance | 3.0 |
| Pixel 9a at any other preset (2950-7000 K) | manual white balance | 32-90 (the blue nearly gone) |
| Pis (cam2, cam4) | their calibration from 2026-11-27 | ~2.6-3.6 |

- **The phones' look is their automatic white balance, and it can't be locked.** Chrome's
  manual white balance stops at 2850 K, and the studio's bulbs are ~2200 K: locked at 2850 K a
  phone comes out about as warm as the Pis. Locking the phones would give them the Pis' look.
- **The Pis can reach any colour:** their colour gains are continuous, well past 2200 K.
- **The light differs across the room** (warm bulbs, a cool LED tube, the card near a lamp or
  not), so card readings only compare when the cameras read **the same card at the same
  moment**. Every such pair measured (cam4 with the 9a, cam2 with the 3a) has the Pi warmer.
  Readings from different places or days don't line up, so a fixed target number (as now,
  `calibrate.py`'s warm target, anchored on a Pixel 9a reading of 2026-11-18) can't work.
- **A tripod phone on auto holds its colour:** phone and card fixed, framing changed (card a
  third of the picture, then filling it): the Pixel 3a and 3 moved a few percent. A moving
  handheld phone is not measured yet.
- **Today, phones on `auto` never look for the card**, and the phone page's own card
  calibration fails in the studio light (it loses the card half way, most likely because its
  exposure step starts at ISO 400 at 1/50 s, too dark).
- **The Pis calibrate whenever a hub page is open and the card is in view**, so showing the
  card to a phone also recalibrated cam1 and cam4 (put back by hand).
- **Saturation and contrast:** the Pis run with the camera's defaults (no saturation or
  contrast setting in camnode or `mediamtx.yml`). Not measured against the phones yet; the
  card's colour patches can measure it.

## The baseline

1. **One reference: a phone on auto.** The rig's colour is what a phone on automatic white
   balance makes of the card. The Pis are calibrated to match it; nothing is calibrated to a
   fixed number.
2. **The Pis calibrate against a phone that sees the same card at the same moment.** No spot
   in the studio is seen by every camera (user, 2026-11-28: "there could be two Pi cameras and
   one or more phones seeing the card at the same time"), so calibration is one or more card
   showings, each seen by at least one phone on auto and one or more Pis, until every Pi has
   been covered. The phones on auto agree with each other, so any of them can be the reference.
   At each showing, the Pis that read the card get colour gains that make their grey match the
   phone's reading of it (R/G and B/G, in linear light). The brightness target stays mid-grey.
3. **The Pis share one setting** (decided 2026-11-28, with 7, 8 and 10 as recommended): the same
   gain and colour gains for all four, from the median of the showings, so the same light looks
   the same in every Pi and a dark corner stays darker. Today each Pi gets its own setting from
   wherever the card was for it (yesterday gain 7.1 to 11.0), and `reconcile()` only makes an
   outlier follow the others' colour.
4. **Phones keep their automatic white balance**, in both modes: it is the look. The phone
   card calibration and the `locked` picture mode go (`hubd_phone_picture`, `phoneCalibrate`,
   the colour half of `lockAtRec`).
5. **Phones: continuous autofocus in both modes** (user, 2026-11-28). Tripod: only the people
   move; handheld: the camera moves, so it refocuses more. No focus sweep, no locked distance.
6. **The URL decides the mode** (user, 2026-11-28): `/phone/tripod` is a tripod phone (dark
   screen, nothing to press), `/phone` a handheld one. Today `/phone` keeps whatever the hub
   had stored for that phone (default tripod). The mode still feeds the smart cut's camera
   table ("handheld (it shakes)").
7. **Phone exposure** (decided): tripod phones lock their exposure when REC
   starts, at the Pis' 30 ms and the ISO that matches auto's brightness (the exposure half of
   `lockAtRec`, its shutter fixed from 1/50 s to the rig's `cam_shutter_us`), so brightness and
   motion blur don't wander during a take; handheld phones stay on automatic exposure, because
   a phone carried from a dark corner to a lamp would otherwise clip or go black. Yesterday's
   phones ran anywhere from 20 to 60 ms.
8. **Calibration only when asked** (decided): a "Calibrate" action on the
   hub page, then show the card; the Pis no longer recalibrate on their own whenever they see
   it. This changes a settled decision ("show the camera the calibration card while idle; it
   locks on its own").
9. **Saturation and contrast:** matched to the phones only if step 2 measures a real gap, by
   setting the Pis' saturation and contrast in both camnode and `mediamtx.yml` (LIVE looks
   like a take).

## Steps

Each step ends with a measurement on **recorded video** (the `.mov` files after ingest), not
on stills, because the video is what the viewer sees.

0. **A tool to read the card out of a take** (`hub/tools/`, run on the hub): a frame every
   few seconds from each camera's `.mov`, read with `calib.measure`, a table per camera (grey
   R/G, B/G, level, and the colour patches' saturation), and the moments when two or more
   cameras read the card together. Then a short take (two or three minutes) with the card
   shown in a few places, each seen by a phone and one or two Pis. This is
   the baseline in the real output, and it settles whether the Pis' stills and their video
   agree.
1. **The Pis match the phones** (baseline 1-3, 8): calibration started from the hub page, one or
   more card showings each seen by a phone on auto and some Pis, shared settings from them. Check:
   a take with the card shown to each pair of cameras; each Pi's grey within a few percent of the
   phone's that saw it at the same moment (R/G, B/G).
2. **Saturation and contrast** (baseline 9): from step 1's take, the patches on each camera.
   If the Pis are clearly more saturated or contrasty, set both, take again, check.
3. **Phones** (baseline 4-7): continuous autofocus in both modes, mode from the URL, the
   exposure as decided, `locked` mode and phone card calibration removed. Check: a take with a
   tripod phone and a handheld one.
4. **Handheld drift:** the Pixel 9a carried around during a take (wall, lamp, whole room, the
   card in view now and then). If its colour wanders too much, the fallback is decision 10.
5. **Docs:** `CLAUDE.md`'s settled decisions (video rule: phones' picture and focus; Pi
   calibration), `docs/design.md`, `docs/runbook.md` (how to calibrate).

## Decisions (user, 2026-11-28: "sounds great", the recommendations taken)

- **3.** The Pis share one setting.
- **7.** Phone exposure locked at REC on tripod phones, automatic on handheld ones.
- **8.** Calibration on demand from the hub page.
- **10.** If a gap is left after steps 1-4 (handheld drift, saturation that settings can't
  match): a per-camera colour correction in the render, from each camera's card readings.
  That is the colour matching between cameras dropped at 1.0, so only if the measurements show
  it's needed.

## Not in this plan

- A per-camera look in the editor (the user's "C" of 2026-11-21).
- Locking the phones' white balance (shown not to reach the look).
