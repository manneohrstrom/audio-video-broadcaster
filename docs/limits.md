# Limits, and what's left out

What to know before relying on the rig. There's no backlog here and no roadmap: work happens when someone asks for it.

## Known issues

- **No login.** Requests from other websites are refused, but anything else on the network can send commands and delete takes. Use a network you trust.
- **After ingest the drive holds the only copy** of the footage. Back it up.
- **Dim light:** a phone on automatic exposure can drop below 30 fps (a Pixel 3 went to 25). Add light.
- **Short stalls** on the Pi cameras now and then, cause unknown. They're recorded and don't affect sync.
- **A Pi that loses power** during a take, or soon after, can leave a recording that ingest refuses. The other cameras still come in.
- **A nearly full phone** can lose a recording it hasn't sent yet: Chrome clears its storage.
- **A slow screen** (a TV or a stick) may stutter with heavy effects.

## Not checked

Built, but with no recorded test on the real rig:

- a real upload to YouTube from start to finish (the sign-in is checked);
- a phone losing Wi-Fi in the middle of a take and joining in again;
- moving the drive to a freshly installed hub;
- LIVE with a gain above 16, and LIVE much longer than 20 minutes;
- a really full card or phone;
- five feeds in LIVE with all four Pis on screens and the session being saved (30 Mbps over the Pis' Wi-Fi, the most it has carried), and the playlist, with sound, on real TVs;
- the popped-out editor video on two monitors;
- a render since the audio became part of the edit (2026-12-31);
- a fresh install on blank cards, more than four Pi cameras, and 60 Hz mains.

The pages' JavaScript has type notes, but no type check is set up. Run once on 2026-12-31 (`tsc --checkJs`, TypeScript 5): no bugs, about 70 remarks where the notes are incomplete.

## Decided against

Considered and dropped, mostly on 2026-11-22. Listed so they aren't proposed again. (Some things dropped then were asked for later and built: a cut made by AI, vertical stories, setting the Pis' picture by hand, and notifications.)

| Area | Left out |
|---|---|
| Picture | Matching colour per camera; a look per camera; autofocus on the Pis; locking the phones' white balance; the calibration card |
| Editing | Snapping to beats when cutting by hand; a choice of transitions; an automatic cut nobody asked for; a list of styles or an energy score for the smart cut |
| Sync | Sync from claps alone; LTC timecode; the phones' own sound |
| Files | A network share; the Mac fetching takes by itself; pulling only the cameras that fit on the hub; salvaging takes cut short by a power loss |
| Control | A physical REC button; tally lights; voice control |
| LIVE | OBS and its streams; streaming to YouTube |
| Platform | HTTPS on the hub; iPhones |

## Proposed, never decided

**The SD card as transit only** (2026-11-28). Thumbnails, preview copies and waveforms would move from the hub's SD card into the take's folder on the drive, and nothing about a finished take would stay on the hub. The price: with the drive out there would be no thumbnails, and the editor wouldn't open. Not built; today they stay on the SD card.
