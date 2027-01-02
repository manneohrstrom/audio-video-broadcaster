// The editor's pictograms: one stroke weight, round ends, drawn on a 24-unit grid, coloured
// by the text they sit in (currentColor). A few have a face or a wink on purpose: the
// editor's design language is a 1970s desk instrument with a sense of humour.
//
// Usage: html`<${Icon} name="scissors" />` (decorative: hidden from screen readers; the
// button or label next to it carries the words).
import { html } from "./html.js";   // htm bound to Preact (no build step)

const PATHS = {
  // Steps
  scissors: () => html`<circle cx="6" cy="17" r="3" /><circle cx="18" cy="17" r="3" />
    <path d="M8.2 15 16 4M15.8 15 8 4" /><circle cx="12" cy="9.6" r="0.6" fill="currentColor" />`,
  title: () => html`<path d="M5 7V5h14v2M12 5v14M9 19h6" />`,
  eye: () => html`<path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z" />
    <circle cx="12" cy="12" r="3" /><circle cx="13" cy="11" r="0.8" fill="currentColor" stroke="none" />`,
  // Transport
  play: () => html`<path d="M8 5.5v13l10.5-6.5z" fill="currentColor" />`,
  pause: () => html`<path d="M8 5.5v13M16 5.5v13" stroke-width="3.2" />`,
  frameBack: () => html`<path d="M17 6 9 12l8 6M6 6v12" />`,
  frameForward: () => html`<path d="m7 6 8 6-8 6M18 6v12" />`,
  // History: a little loop that goes back (undo) or on (redo)
  undo: () => html`<path d="M9 14 4.5 9.5 9 5" /><path d="M4.5 9.5H14a5.5 5.5 0 0 1 0 11h-3" />`,
  redo: () => html`<path d="m15 14 4.5-4.5L15 5" /><path d="M19.5 9.5H10a5.5 5.5 0 0 0 0 11h3" />`,
  // Checkpoints: a little flag to come back to
  flag: () => html`<path d="M6 21V4" /><path d="M6 5c4-2 7 2 12 0v8c-5 2-8-2-12 0" />`,
  // Sync: a tuning fork, ringing
  tuningFork: () => html`<path d="M9 3v7a3 3 0 0 0 6 0V3M12 13v8" /><path d="M18.5 5.5c1 1 1 3 0 4M20.5 4c2 2 2 5 0 7" />`,
  // Videos: a film clapperboard, its top bar striped and a little open
  clapper: () => html`<path d="M4 10.5h16V19a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z" />
    <path d="M4 10.5 3.2 7.1l15.7-3.6.8 3.4z" /><path d="m8 6 2.3 3M12.9 4.9l2.3 3" />`,
  // Nudging the bounce: a note stepping left or right
  nudgeEarlier: () => html`<path d="M15 6v9.5" /><circle cx="12.5" cy="16" r="2.5" /><path d="M15 6l3 1.5" /><path d="M8 12H3m2-2-2 2 2 2" />`,
  nudgeLater: () => html`<path d="M9 6v9.5" /><circle cx="6.5" cy="16" r="2.5" /><path d="M9 6l3 1.5" /><path d="M16 12h5m-2-2 2 2-2 2" />`,
  // The hub page: its three views and its keys
  deck: () => html`<rect x="3" y="5" width="18" height="14" rx="3" /><circle cx="8.5" cy="12" r="2.5" /><path d="M14 10h4M14 14h4" />`,
  scope: () => html`<rect x="3" y="4" width="18" height="16" rx="3" /><path d="M6 13h2.5l1.5-4 2.5 7 2-5 1 2H18" />`,
  cassette: () => html`<rect x="3" y="5" width="18" height="14" rx="2.5" /><circle cx="8.5" cy="11" r="2" /><circle cx="15.5" cy="11" r="2" />
    <path d="M10.5 11h3M7 19l1.5-3h7l1.5 3" />`,
  recDot: () => html`<circle cx="12" cy="12" r="6" fill="currentColor" stroke="none" />`,
  stopSquare: () => html`<rect x="6.5" y="6.5" width="11" height="11" rx="1.5" fill="currentColor" stroke="none" />`,
  antenna: () => html`<circle cx="12" cy="12" r="1.8" fill="currentColor" /><path d="M8.5 15.5a5 5 0 0 1 0-7M15.5 8.5a5 5 0 0 1 0 7" />
    <path d="M5.7 18.3a9 9 0 0 1 0-12.6M18.3 5.7a9 9 0 0 1 0 12.6" />`,
  // The hub page's emblem: an old movie camera, two spoked reels on top, the lens to the
  // right. Drawn finer than the other icons (1.5): it sits in a small recessed plate.
  filmCamera: () => html`<g stroke-width="1.5"><circle cx="7.5" cy="6.5" r="3" /><circle cx="14.5" cy="6.5" r="3" />
    <path d="M7.5 6.5V4.6M7.5 6.5l-1.65.95M7.5 6.5l1.65.95M14.5 6.5V4.6M14.5 6.5l-1.65.95M14.5 6.5l1.65.95" stroke-width="1.1" />
    <rect x="3" y="11" width="14" height="8.5" rx="1" /><path d="M17 14 21.5 12v6L17 16" /></g>`,
  camera: () => html`<path d="M4 8h3l1.5-2h7L17 8h3v11H4z" /><circle cx="12" cy="13" r="3.5" /><circle cx="17.5" cy="10.5" r="0.6" fill="currentColor" />`,
  phone: () => html`<rect x="7" y="2.5" width="10" height="19" rx="2.5" /><path d="M10.5 18.5h3" /><circle cx="12" cy="6" r="0.7" fill="currentColor" />`,
  ingest: () => html`<path d="M12 3v11m-4-4 4 4 4-4" /><path d="M4 15v3.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V15" />`,
  download: () => html`<path d="M12 4v11m-4.5-4.5L12 15l4.5-4.5" /><path d="M5 19.5h14" />`,
  projector: () => html`<rect x="3" y="8" width="18" height="9" rx="2" /><circle cx="15.5" cy="12.5" r="2.5" /><path d="M6 11.5h4M6 20l1-3m11 3-1-3M12 5V3m4 2.5L17.5 4M8 5.5 6.5 4" />`,
  upload: () => html`<path d="M12 15V4m-4.5 4.5L12 4l4.5 4.5" /><path d="M5 19.5h14" />`,
  warning: () => html`<path d="M12 4 2.8 20h18.4z" /><path d="M12 10v4.5M12 17.2v.1" />`,
  trash: () => html`<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13" /><path d="M10 11v5.5M14 11v5.5" />`,
  // Where a recording is: a camera (above), the hub's SD card, the STUDIO drive
  sdCard: () => html`<path d="M6.5 3h7.8L18 6.8V19.5A1.5 1.5 0 0 1 16.5 21h-9A1.5 1.5 0 0 1 6 19.5v-16z" /><path d="M9.3 6v3M12 6v3M14.7 7v2" />`,
  drive: () => html`<path d="M3.5 13.5 6.3 5.5h11.4l2.8 8" /><rect x="3.5" y="13.5" width="17" height="6" rx="1.5" /><circle cx="16.8" cy="16.5" r="0.9" fill="currentColor" stroke="none" /><path d="M7 16.5h5" />`,
  arrowRight: () => html`<path d="M4 12h15M13.5 6.5 19 12l-5.5 5.5" />`,
  eject: () => html`<path d="M5 14 12 6l7 8z" /><path d="M5 18.5h14" />`,
  note: () => html`<path d="M9 17V5l10-2v12" /><circle cx="6.5" cy="17" r="2.5" /><circle cx="16.5" cy="15" r="2.5" />`,
  pencil: () => html`<path d="M4 20l1-4L16 5l3 3L8 19z" /><path d="M14 7l3 3" />`,
  mic: () => html`<rect x="9" y="3" width="6" height="11" rx="3" /><path d="M6 11a6 6 0 0 0 12 0M12 17v4M9 21h6" />`,
  speaker: () => html`<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z" /><path d="M15.5 9a4.5 4.5 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11" />`,
  speakerOff: () => html`<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z" /><path d="M15.5 9a4.5 4.5 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11" /><path d="M3.5 3.5l17 17" />`,
  // The auto-cut: round and round by itself
  autoCut: () => html`<path d="M19.5 10.5A8 8 0 0 0 5.2 8M4.5 13.5A8 8 0 0 0 18.8 16" /><path d="M5 3.8V8.2h4.4M19 20.2v-4.4h-4.4" />`,
  cog: () => html`<circle cx="12" cy="12" r="3" /><circle cx="12" cy="12" r="6.3" /><path d="M12 5.7V3M12 21v-2.7M5.7 12H3M21 12h-2.7M7.5 7.5 5.6 5.6M18.4 18.4l-1.9-1.9M7.5 16.5l-1.9 1.9M18.4 5.6l-1.9 1.9" />`,
  plus: () => html`<path d="M12 5v14M5 12h14" />`,
  // Small things
  grip: () => html`<path d="M5 9h14M5 15h14" />`,
  check: () => html`<path d="m5 12.5 4.5 4.5L19 7.5" />`,
  popOut: () => html`<path d="M10 5H5.5A1.5 1.5 0 0 0 4 6.5v12A1.5 1.5 0 0 0 5.5 20h12a1.5 1.5 0 0 0 1.5-1.5V14" /><path d="M14 4h6v6M20 4l-8.5 8.5" />`,
  popIn: () => html`<path d="M10 5H5.5A1.5 1.5 0 0 0 4 6.5v12A1.5 1.5 0 0 0 5.5 20h12a1.5 1.5 0 0 0 1.5-1.5V14" /><path d="M12 6.5V12h5.5M12 12l8-8" />`,
  close: () => html`<path d="M6 6l12 12M18 6 6 18" />`,
  reset: () => html`<path d="M4 12a8 8 0 1 0 2.4-5.7" /><path d="M4 4v4.5h4.5" />`,
  // The smart cut's settings: slider knobs
  sliders: () => html`<path d="M4 7h9M17 7h3M4 17h3M11 17h9" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" />`,
  magnifier: () => html`<circle cx="10.5" cy="10.5" r="6" /><path d="m15 15 5 5" /><path d="M8 10.5h5" />`,
  watch: () => html`<rect x="3" y="5" width="18" height="12" rx="2.5" /><path d="M10 9v4.5l4-2.25z" fill="currentColor" /><path d="M8 20h8" />`,
};

export function Icon({ name, size = 18 }) {
  return html`<svg class="icon" width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
                   stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
                   focusable="false">${PATHS[name]()}</svg>`;
}
