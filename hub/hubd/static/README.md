# hub/hubd/static/: the web pages

Everything a browser gets from the hub. There's no build step: the files are served as they are here, and libraries and fonts are copied into the repository and pinned (`docs/versions.md`).

| Path | Served at | What it is |
|---|---|---|
| `hub/` | `/` | The hub page: the deck, show, monitor, cameras and archive views |
| `editor/` | `/editor/` | The editor: the Cut, Look, Video and Story steps |
| `show/` | `/screen` | The screens in the room |
| `phone.html` | `/phone`, `/phone/tripod` | The phone camera page, handheld and in a bracket (plain JavaScript) |
| `phone-sent.js` | | Its recording in LIVE: a copy of what the phone sends |
| `shared/` | `/shared/` | What the pages have in common |

The hub page and the editor are made with Preact and `htm` (templates in plain JavaScript). Each file starts with a comment that says what it's for.

## Inside the pages

- **`hub/js/`**: the logic, in plain functions that can be tested; `components/` draws it; `show/` is the show view. `styles/` has the layout, the show view and the themes.
- **`editor/js/`**: `editor-store.js` holds the editor's state, `edit-state.js` the part of it that is the edit, and `edit-model.js` the cut. `components/` is the page, `timeline/` the canvas with the tracks, `media/` decodes and plays the cameras and the audio, `look/` shows the filters and effects (WebGL), and `title/` the title sequence. `looks.json` is the list of filters and effects, read by the render as well.
- **`editor/brand/`**: the border and logo, made by `hub/tools/make_brand_frame.py`.
- **`show/js/`**: `screen.js` is the page; it follows its feed of the show (`follow-show.js`, `screen-id.js`), fetches one camera at a time (`camera-stream.js`) and draws it with the look (`program-painter.js`): the editor's filters and effects, and the screens' own (`art-effects.js`, with the shaders in `art-shaders.js`).
- **`shared/`**: `styles/tokens.css` has the colours, type and spacing; `js/` the `html` helper, icons and small parts; `vendor/` Preact, htm, the fonts and the licences.
- `qrcode.js`, `uPlot.*`: libraries for the phones' QR codes and the monitor's charts. `phone-icon-*.png`, `phone-tripod.webmanifest`: the phone page on a phone's home screen.

## The preview and the render must match

The editor's preview and the hub's render do the same thing in two languages. Change both sides:

| Preview | Render |
|---|---|
| `editor/js/look/grade.js` | `hub/ingest/grade.py` |
| `editor/js/look/look-renderer.js` | `hub/ingest/look_render.py` |
| `editor/js/title/title-layout.js` | `hub/ingest/title_render.py` |
| `editor/js/story.js` | `hub/ingest/story_render.py` |
| `editor/js/camera-move.js` | `hub/ingest/camera_move.py` |
