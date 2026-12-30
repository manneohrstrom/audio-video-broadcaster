// One requestAnimationFrame loop for the whole editor. Canvases and live labels register
// a callback; it runs once per frame, in registration order.
//
// While the video has a window of its own (video-popup.js), that window drives the loop too:
// a browser gives a window that is covered no frames, and the other must keep going then.
const callbacks = new Set();
const windows = new Set([globalThis]);
const waiting = new Set();               // windows that have been asked for their next frame
const SAME_FRAME_MS = 10;                // two windows, one screen refresh: run once
let ranAt = -Infinity;

function run() {
  const now = performance.now();         // not the frame's own time: every window counts from its own start
  if (windows.size > 1 && now - ranAt < SAME_FRAME_MS) return;
  ranAt = now;
  for (const callback of callbacks) callback(now);
}

function askFor(source) {
  if (waiting.has(source) || !windows.has(source) || !callbacks.size) return;
  waiting.add(source);
  source.requestAnimationFrame(() => {
    waiting.delete(source);
    if (!windows.has(source)) return;
    askFor(source);
    run();
  });
}

/** Run `callback(now)` every frame until the returned function is called. */
export function everyFrame(callback) {
  callbacks.add(callback);
  windows.forEach(askFor);
  return () => callbacks.delete(callback);
}

/** Let another window's frames drive the loop as well, until the returned function is called. */
export function alsoDriveFrom(other) {
  windows.add(other);
  askFor(other);
  return () => { windows.delete(other); waiting.delete(other); };
}
