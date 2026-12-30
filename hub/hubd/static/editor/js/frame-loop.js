// One requestAnimationFrame loop for the whole editor. Canvases and live labels register
// a callback; it runs once per frame, in registration order.
//
// While the video has a window of its own (video-popup.js) there are two windows with frames of
// their own, and each callback runs in those of the window it draws in. A browser gives a window
// that is covered no frames; the other one then runs its callbacks too, so nothing stops.
const callbacks = new Map();             // callback -> () => the window it draws in
const windows = new Set([globalThis]);
const waiting = new Set();               // windows that have been asked for their next frame
const frameAt = new Map();               // window -> when it had its last frame
const COVERED_MS = 150;                  // no frame for so long: covered

function run(source) {
  const now = performance.now();         // not the frame's own time: every window counts from its own start
  frameAt.set(source, now);
  const alive = other => windows.has(other) && now - (frameAt.get(other) ?? -Infinity) < COVERED_MS;
  for (const [callback, windowOf] of callbacks) {
    const own = windowOf();
    if (own === source || !alive(own)) callback(now);
  }
}

function askFor(source) {
  if (waiting.has(source) || !windows.has(source) || !callbacks.size) return;
  waiting.add(source);
  source.requestAnimationFrame(() => {
    waiting.delete(source);
    if (!windows.has(source)) return;
    askFor(source);
    run(source);
  });
}

/** Run `callback(now)` every frame until the returned function is called.
 *  windowOf: the window it draws in, when that can change; the editor's by default. */
export function everyFrame(callback, windowOf = () => globalThis) {
  callbacks.set(callback, windowOf);
  windows.forEach(askFor);
  return () => callbacks.delete(callback);
}

/** Let another window's frames drive the loop as well, until the returned function is called. */
export function alsoDriveFrom(other) {
  windows.add(other);
  askFor(other);
  return () => { for (const kept of [windows, waiting, frameAt]) kept.delete(other); };
}
