// "Match to a phone" (user, 2026-11-28): pick the same spots in a Pi's picture and a phone's,
// and the Pi picture's sliders are set so the Pi looks like the phone there (picture-match.js).
// Warmth, tint and brightness, all three, every time; the sliders then stay for checking by eye
// and tweaking. The points are kept in this browser for each Pi and phone pair: the cameras
// don't move, so the next match can reuse them.
import { useEffect, useRef, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { setPicture } from "../api.js";
import { cameraName } from "../names.js";
import { cameraStill, freshPhoneStill } from "../stills.js";
import {
  DIGITAL_GAIN_FROM, ROUNDS, START_SENSITIVITY, closeEnough, difference, differenceText,
  measuredSensitivity, nextSettings, patchHalf, samplePatch,
} from "../picture-match.js";

const MIN_PAIRS = 3;
const NEAR = 0.012;                // a click this close to a point (0..1 of the width) removes it

/** The picture's pixels: { data, width, height }, read through a canvas. */
async function pixelsOf(url) {
  const image = new Image();
  image.src = url;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.drawImage(image, 0, 0);
  return { data: context.getImageData(0, 0, canvas.width, canvas.height).data, width: canvas.width, height: canvas.height };
}

const patchesOf = (pixels, points) => points.map(([x, y]) => samplePatch(pixels.data, pixels.width, pixels.height, x, y));

const storageKey = (pi, phone) => `picture-match:${pi}:${phone}`;
function savedPoints(pi, phone) {
  try { return JSON.parse(localStorage.getItem(storageKey(pi, phone))) || { pi: [], phone: [] }; } catch { return { pi: [], phone: [] }; }
}
function savePoints(pi, phone, points) {
  try { localStorage.setItem(storageKey(pi, phone), JSON.stringify(points)); } catch { /* not kept: fine */ }
}

const LOUPE = 180;                 // the magnifier's size on screen (px)
const ZOOM = 4;                    // how much it enlarges the picture's own pixels

/** One picture with its points, each drawn as the square that is measured, and a magnifier
 * under the cursor. A click adds a point or removes the one under it. */
function PointPicture({ label, still, size, points, patches, onClick, waiting }) {
  const imageRef = useRef(null);
  const loupeRef = useRef(null);
  const [loupe, setLoupe] = useState(null);              // { left, top } in the frame (px), or null
  const where = event => {
    const box = event.currentTarget.getBoundingClientRect();
    return { box, x: (event.clientX - box.left) / box.width, y: (event.clientY - box.top) / box.height };
  };
  function move(event) {
    const image = imageRef.current, canvas = loupeRef.current;
    if (!image || !canvas || !image.naturalWidth) return;
    const { box, x, y } = where(event);
    const source = LOUPE / ZOOM, half = patchHalf(image.naturalWidth);
    const context = canvas.getContext("2d");
    context.imageSmoothingEnabled = false;
    context.fillStyle = "#000";
    context.fillRect(0, 0, LOUPE, LOUPE);
    context.drawImage(image, x * image.naturalWidth - source / 2, y * image.naturalHeight - source / 2, source, source, 0, 0, LOUPE, LOUPE);
    const side = (2 * half + 1) * ZOOM;                  // the square a point here would measure
    context.strokeStyle = "#fff";
    context.lineWidth = 1;
    context.strokeRect(LOUPE / 2 - side / 2, LOUPE / 2 - side / 2, side, side);
    const right = event.clientX - box.left + 24 + LOUPE < box.width;
    const below = event.clientY - box.top + 24 + LOUPE < box.height;
    setLoupe({ left: event.clientX - box.left + (right ? 24 : -24 - LOUPE), top: event.clientY - box.top + (below ? 24 : -24 - LOUPE) });
  }
  const square = size ? `${((2 * patchHalf(size) + 1) / size) * 100}%` : "1%";
  return html`
    <figure class="match-picture">
      <figcaption>${label}</figcaption>
      <div class="match-frame" onClick=${still ? event => { const { x, y } = where(event); onClick(x, y); } : null}
           onMouseMove=${still ? move : null} onMouseLeave=${() => setLoupe(null)}>
        ${still ? html`<img ref=${imageRef} src=${still.url} alt="" draggable="false" />` : html`<span class="still-none">${waiting ? "taking a picture…" : "no picture"}</span>`}
        ${points.map(([x, y], i) => {
          const patch = patches && patches[i];
          const problem = patch && (patch.clipped ? "blown out: pick a less bright spot" : patch.dark ? "too dark: pick a brighter spot" : "");
          return html`<span class=${"match-point" + (problem ? " bad" : "")} style=${{ left: `${x * 100}%`, top: `${y * 100}%`, width: square }}
                            title=${problem || "click to remove"}><b>${i + 1}</b></span>`;
        })}
        <canvas ref=${loupeRef} class="match-loupe" width=${LOUPE} height=${LOUPE} hidden=${!loupe}
                style=${loupe ? { left: `${loupe.left}px`, top: `${loupe.top}px` } : {}}></canvas>
      </div>
    </figure>`;
}

export function MatchDialog({ status, say, refreshStatus, onChanged, onClose }) {
  const pis = Object.keys(status.nodes || {}).filter(id => status.nodes[id].online);
  const phones = Object.entries(status.phones || {}).filter(([, phone]) => phone.online).map(([id]) => id);
  const [pi, setPi] = useState(pis[0] || null);
  const [phone, setPhone] = useState(phones[0] || null);
  const [points, setPoints] = useState(() => (pis[0] && phones[0] ? savedPoints(pis[0], phones[0]) : { pi: [], phone: [] }));
  const [stills, setStills] = useState({ pi: null, phone: null });
  const [pixels, setPixels] = useState({ pi: null, phone: null });
  const [loading, setLoading] = useState(false);
  const [matching, setMatching] = useState(null);         // "round 2 of 4…" while it runs
  const [result, setResult] = useState(null);             // what the last match did

  async function load(which, still) {
    setStills(current => { if (current[which]) URL.revokeObjectURL(current[which].url); return { ...current, [which]: still }; });
    setPixels(current => ({ ...current, [which]: null }));
    if (still) {
      const read = await pixelsOf(still.url);
      setPixels(current => ({ ...current, [which]: read }));
      return read;
    }
    return null;
  }

  async function takePictures() {
    if (!pi || !phone) return;
    setLoading(true);
    try {
      await Promise.all([cameraStill(pi).then(still => load("pi", still)), freshPhoneStill(phone).then(still => load("phone", still))]);
    } catch (error) {
      say(error.message, true);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { takePictures(); }, [pi, phone]);
  useEffect(() => { if (pi && phone) setPoints(savedPoints(pi, phone)); setResult(null); }, [pi, phone]);
  useEffect(() => {
    const onKey = event => { if (event.key === "Escape" && !matching) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [matching]);

  function changePoints(next) {
    setPoints(next);
    savePoints(pi, phone, next);
    setResult(null);
  }

  /** A click on one picture: remove the pair under it, or add this side of the next pair. */
  function clickOn(side, x, y) {
    if (matching) return;
    const other = side === "pi" ? "phone" : "pi";
    const near = points[side].findIndex(([px, py]) => Math.hypot(px - x, (py - y) * 9 / 16) < NEAR);
    if (near >= 0) {
      changePoints({ [side]: points[side].filter((_, i) => i !== near), [other]: points[other].filter((_, i) => i !== near) });
      return;
    }
    if (points[side].length > points[other].length) {
      say(`Now click the same spot in the ${other === "pi" ? "Pi camera's" : "phone's"} picture.`);
      return;
    }
    changePoints({ ...points, [side]: [...points[side], [x, y]] });
  }

  const pairs = Math.min(points.pi.length, points.phone.length);
  const piPatches = pixels.pi ? patchesOf(pixels.pi, points.pi) : null;
  const phonePatches = pixels.phone ? patchesOf(pixels.phone, points.phone) : null;
  const rigIdle = status.state === "idle";
  const canMatch = rigIdle && !matching && !loading && pairs >= MIN_PAIRS && pixels.pi && pixels.phone;

  /** Set, take a new Pi still, measure the same points, up to ROUNDS times. The phone's picture
   * stays the one the points were picked on: it is the target. */
  async function match() {
    const target = patchesOf(pixels.phone, points.phone.slice(0, pairs));
    const pick = points.pi.slice(0, pairs);
    const start = (status.camera_settings || {})[pi] || {};
    let settings = { gain: start.gain || 2, awb_gains: start.awb_gains || [1.5, 1.5] };
    let sensitivity = { red: START_SENSITIVITY, blue: START_SENSITIVITY };
    let piPixels = pixels.pi, before = null, settingsBefore = null, diff = null, rounds = 0;
    try {
      for (rounds = 1; rounds <= ROUNDS; rounds++) {
        setMatching(`round ${rounds} of ${ROUNDS}…`);
        diff = difference(patchesOf(piPixels, pick), target);
        if (before) sensitivity = measuredSensitivity(before, diff, settingsBefore, settings, sensitivity);
        if (closeEnough(diff)) break;
        if (rounds === ROUNDS) break;                       // the last measurement is the result
        before = diff;
        settingsBefore = settings;
        settings = nextSettings(settings, diff, sensitivity);
        await setPicture(settings);                         // every Pi, as the sliders do
        piPixels = await load("pi", await cameraStill(pi));
      }
      await refreshStatus();
      onChanged();
      setResult({ rounds: Math.min(rounds, ROUNDS), diff, settings, close: closeEnough(diff) });
    } catch (error) {
      say(error.message, true);
    } finally {
      setMatching(null);
    }
  }

  const piName = pi ? cameraName(status.names, pi) : "Pi camera";
  const phoneName = phone ? cameraName(status.names, phone, (status.phones[phone] || {}).label) : "phone";
  const badPoints = [...(piPatches || []), ...(phonePatches || [])].some(patch => patch.clipped || patch.dark);
  return html`
    <div class="dialog-backdrop" onClick=${event => { if (event.target === event.currentTarget && !matching) onClose(); }}>
      <section class="dialog wide match-dialog" role="dialog" aria-modal="true" aria-label="Match to a phone">
        <header><h2>Match the Pis to a phone</h2>
          <button class="round-key" disabled=${!!matching} onClick=${onClose} aria-label="Close"><${Icon} name="close" size=${16} /></button></header>
        ${!phones.length ? html`<p class="warn">No phone is connected: open the phone page on one first.</p>` : html`
          <div class="match-pickers">
            <label>Pi camera <select value=${pi} disabled=${!!matching} onChange=${event => setPi(event.currentTarget.value)}>
              ${pis.map(id => html`<option value=${id}>${cameraName(status.names, id)}</option>`)}</select></label>
            <label>phone <select value=${phone} disabled=${!!matching} onChange=${event => setPhone(event.currentTarget.value)}>
              ${phones.map(id => html`<option value=${id}>${cameraName(status.names, id, status.phones[id].label)}</option>`)}</select></label>
            <button class="key small" disabled=${loading || !!matching} onClick=${takePictures}><${Icon} name="camera" size=${14} />new pictures</button>
          </div>
          <p class="note">Click a spot in one picture, then the same spot in the other: matte surfaces seen by both (a wall, wood, fabric), not lamps, shiny or very dark spots. ${MIN_PAIRS} pairs or more, about five is best. The magnifier shows the square a point measures. Click a point to remove it.</p>
          <div class="match-pictures">
            <${PointPicture} label=${piName} still=${stills.pi} size=${pixels.pi && pixels.pi.width} points=${points.pi} patches=${piPatches} waiting=${loading}
                             onClick=${(x, y) => clickOn("pi", x, y)} />
            <${PointPicture} label=${phoneName} still=${stills.phone} size=${pixels.phone && pixels.phone.width} points=${points.phone} patches=${phonePatches} waiting=${loading}
                             onClick=${(x, y) => clickOn("phone", x, y)} />
          </div>
          ${badPoints && html`<p class="note warn">A red point is blown out or too dark: move it for a better match.</p>`}
          ${result && html`<p class="note">${result.close ? "Matched" : "Closest after"} ${result.rounds} ${result.rounds === 1 ? "round" : "rounds"}: ${differenceText(result.diff)} left · gain ${result.settings.gain.toFixed(1)}
            ${result.settings.gain > DIGITAL_GAIN_FROM ? html` · <span class="warn">above ${DIGITAL_GAIN_FROM}: digital gain, more noise</span>` : ""}
            · now check by eye, and tweak the sliders.</p>`}
          <div class="dialog-keys">
            <span class="note">${matching || `${pairs} ${pairs === 1 ? "pair" : "pairs"}`}${!rigIdle ? html` · <span class="warn">not during a take</span>` : ""}</span>
            <button class="key small" disabled=${!!matching || !(points.pi.length || points.phone.length)} onClick=${() => changePoints({ pi: [], phone: [] })}>
              <${Icon} name="trash" size=${14} />clear points</button>
            <button class="key signal" disabled=${!canMatch} onClick=${match}><${Icon} name="sliders" size=${16} />match</button>
          </div>`}
      </section>
    </div>`;
}
