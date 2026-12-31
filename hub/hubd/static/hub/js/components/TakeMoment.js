// The background of a take's card: a moment from its video, faint enough to read on, that
// dissolves into another one now and then (moments.js; user, 2026-12-31).
import { useEffect, useRef, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { drawMoment } from "../moments.js";

const STAYS_MS = [40000, 70000];          // each card at its own pace, so they don't all change together
const LOOK_AGAIN_MS = 5000;               // when it couldn't change: the rig is busy, the page is hidden

/** cameras: the ids with a preview copy. quiet: no take or LIVE is running (nothing is fetched then). */
export function TakeMoment({ id, cameras, quiet }) {
  const box = useRef(null);
  const canvases = [useRef(null), useRef(null)];
  const [front, setFront] = useState(null);                  // the canvas that shows; null: none yet
  const now = useRef({});
  now.current = { cameras, quiet };
  const hasCameras = cameras.length > 0;

  useEffect(() => {
    if (!hasCameras) return undefined;
    let visible = false, gone = false, shown = null, camera = null, timer = null;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const wanted = () => !gone && visible && now.current.quiet && document.visibilityState === "visible";
    const later = ms => { clearTimeout(timer); timer = setTimeout(change, ms); };
    async function change() {
      if (!visible) { timer = null; return; }                // starts again when it's scrolled to
      const next = shown === 0 ? 1 : 0;
      const drawn = wanted() ? await drawMoment(id, now.current.cameras, canvases[next].current, camera, wanted) : null;
      if (gone) return;
      if (drawn) {
        camera = drawn;
        shown = next;
        setFront(next);
        if (still) return;                                   // one picture, and it stays
      }
      later(drawn ? STAYS_MS[0] + Math.random() * (STAYS_MS[1] - STAYS_MS[0]) : LOOK_AGAIN_MS);
    }
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible && timer === null) later(0);
    });
    observer.observe(box.current);
    return () => { gone = true; clearTimeout(timer); observer.disconnect(); };
  }, [id, hasCameras]);

  return html`<div class="take-moment" ref=${box} aria-hidden="true">
    ${canvases.map((canvas, index) => html`<canvas ref=${canvas} class=${front === index ? "shown" : ""}></canvas>`)}
  </div>`;
}
