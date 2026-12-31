# hub/tools/: scripts run by hand

Run on the Mac, not deployed to the hub. They need Python 3 with NumPy, Pillow and ffmpeg, depending on the script.

| Script | What it does |
|---|---|
| `add_overlay.py` | Adds a film overlay (grain, dust, scratches, light leak) for the editor's Film effects. None ship with the repository, because their licences don't allow it. |
| `make_brand_frame.py` | Makes the border and logo images in `../hubd/static/editor/brand/`, and the logo for the black screens. Run it after changing the logo, and commit the result. |
| `beat_clicks.py` | Writes a song with a click on every beat the hub found, to judge the beat finder by ear |
| `sync_check.py` | Measures how far each camera is from a reference camera at every clap, from raw take folders |
