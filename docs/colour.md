# The picture: colour, exposure and focus

The aim is one look for every camera, and the same look in a take and in LIVE. How to set it is in the [runbook](runbook.md#mounting-a-pi-camera-checklist), step 7.

## The rules

**The phones' own colour is the look.** The band liked how the phones showed the studio, and the Pis are set to match them.

| | Pis | Tripod phones | Handheld phones |
|---|---|---|---|
| **Colour** | One setting for all four, set by eye against the phones | The phone's own, automatic | The phone's own, automatic |
| **Exposure** | Shutter 30 ms, and one gain for all four | Locked at REC: 30 ms, and the ISO that matches automatic brightness | Automatic |
| **Focus** | Fixed once per camera | Continuous | Continuous |

- **The Pis' picture** is three sliders on the cameras view: warmth, tint and brightness. They set all four at once, between takes, and stay for every take and LIVE. **match to a phone** sets them from matching spots picked on both pictures, then you check by eye.
- **One setting for all the Pis**, so the same light looks the same in each, and a dark corner stays darker.
- **Shutter 30 ms:** 1.5 times the light of 1/50 s, and still a multiple of the 10 ms flicker of UK mains lighting. It's set in one place, `cam_shutter_us` in `deploy/group_vars/nodes.yml`. There's no switch for it on the pages.
- **The page decides a phone's mode:** `/phone/tripod` or `/phone`.
- **When the light changes**, the Pis need setting again by eye. The phones follow by themselves.
- A Pi that was never set records with camnode's defaults (gain 2.0, white balance 1.5/1.5).

## Why the phones aren't locked

Their automatic white balance *is* the look, and it can't be set by hand. Chrome's manual white balance stops at 2850 K and the studio's bulbs are about 2200 K, so a locked phone comes out as warm as the Pis did. On automatic, three different Pixels agreed with each other, and a tripod phone held its colour when the framing changed.

Handheld phones keep automatic exposure because one carried from a dark corner to a lamp would otherwise clip or go black.

## Why there's no calibration card

Until 2026-11-28 the cameras calibrated themselves from a printed card. It was removed because it couldn't do this job:

- Two identical phones read the same card very differently, since each adapts to its own view. There was no single value to aim for.
- In the Pis' wide pictures the card was only 20 to 35 pixels across, mostly noise.
- The Pis and phones could read the card alike while their whole pictures looked different. What differs is how each renders the room, which a grey patch doesn't show.

The readings are in [measurements.md](measurements.md#colour).
