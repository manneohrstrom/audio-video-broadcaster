// How large a screen draws a picture with a look. Full size for as long as the device keeps up;
// a slow one (a Samsung TV drew 15 of 30 pictures a second, 2026-12-29) gets a smaller picture,
// which the browser scales up. When smaller doesn't help, the drawing wasn't the problem, and
// it goes back to the size before.
export const SIZES = [{ width: 1920, height: 1080 }, { width: 1280, height: 720 }, { width: 960, height: 540 }];
const WINDOW_MS = 2500;               // measured over this long
const FRAMES_AT_LEAST = 30;           // of the video in it: with fewer, the network is the problem
const TOO_FEW = 0.7;                  // of the video's pictures drawn
const HELPED = 1.15;                  // a smaller size must draw this much more to be kept
const PAUSE_MS = 500;                 // no call for so long: the page was hidden or busy, measure again

export class DrawingSize {
  constructor() {
    this.step = 0;
    this.settled = false;             // smaller didn't help: leave it
    this.before = null;               // the share that was drawn at the size before
    this.slow = 0;                    // slow windows in a row
    this.start = null;
    this.lastCall = -Infinity;
    this.work = "";
  }

  get size() { return SIZES[this.step]; }

  /** What is drawn: with other effects on, smaller may help after all, or full size be possible again. */
  drawsWith(effects) {
    const work = Object.keys(effects).filter(id => effects[id] > 0).sort().join();
    if (work === this.work) return;
    Object.assign(this, new DrawingSize(), { work });
  }

  /** Start measuring afresh: another camera, a dissolve, no look. */
  restart() { this.start = null; }

  /** Call often while a look is drawn. painted: pictures drawn so far; frames: the video's so far. */
  measure(now, painted, frames) {
    if (!this.start || now - this.lastCall > PAUSE_MS || frames < this.start.frames) this.start = { now, painted, frames };
    this.lastCall = now;
    if (this.settled || now - this.start.now < WINDOW_MS) return;
    const came = frames - this.start.frames, share = came ? (painted - this.start.painted) / came : 1;
    this.start = null;
    if (came < FRAMES_AT_LEAST) return;
    if (this.before !== null && share < this.before * HELPED) {
      this.step--;
      this.settled = true;
      return;
    }
    this.before = null;
    this.slow = share < TOO_FEW ? this.slow + 1 : 0;
    if (this.slow < 2 || this.step === SIZES.length - 1) return;       // one slow moment is no reason
    this.slow = 0;
    this.before = share;
    this.step++;
  }
}
