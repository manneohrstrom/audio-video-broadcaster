// How large a screen draws a picture with a look. Full size for as long as the device keeps up;
// a slow one (a Samsung TV drew 15 of 30 pictures a second, 2026-12-29) gets a smaller picture,
// which the browser scales up. One that is still slow goes on to the smallest before anything is
// decided: that TV drew 13 pictures a second at 1080 lines, 15 at 720 and 25 at 540 (2027-01-01).
// When none helps, the drawing wasn't the problem, and it goes back to full size.
export const SIZES = [{ width: 1920, height: 1080 }, { width: 1280, height: 720 }, { width: 960, height: 540 }];
const WINDOW_MS = 2500;               // measured over this long
const FRAMES_AT_LEAST = 30;           // of the video in it: with fewer, the network is the problem
const TOO_FEW = 0.7;                  // of the video's pictures drawn
const HELPED = 1.15;                  // a smaller size must draw this much more to be worth it
const PAUSE_MS = 500;                 // no call for so long: the page was hidden or busy, measure again

export class DrawingSize {
  constructor() {
    this.step = 0;
    this.settled = false;             // all sizes were tried: leave it
    this.shares = [];                 // of the video's pictures, drawn at each size that was too slow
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
    this.slow = share < TOO_FEW ? this.slow + 1 : 0;
    if (!this.slow || (this.slow < 2 && this.step === 0)) return;       // one slow moment is no reason
    this.slow = 0;
    this.shares[this.step] = share;
    if (this.step < SIZES.length - 1) {
      this.step++;
      return;
    }
    const best = Math.max(...this.shares);
    this.step = this.shares.findIndex(one => one * HELPED >= best);     // the largest that is about as quick
    this.settled = true;
  }
}
