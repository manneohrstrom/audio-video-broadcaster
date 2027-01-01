// When the Look step's tiles are redrawn: not while something is changing (a slider is dragged, the
// playhead moved), all of them soon after, and then now and then. The page draws as many per frame as
// it has time for, so it never stops for them.

export const QUIET_MS = 200;           // nothing has changed for this long
const SETTLED_FOR_MS = 1500;           // "soon": the new picture may take a moment to decode
const REFRESH_MS = 500;                // at most this often then
const IDLE_REFRESH_MS = 3000;          // otherwise (an overlay's frame arriving late, say)

export class TileTurns {
  constructor() {
    this.seen = null;
    this.changedAt = this.startedAt = -Infinity;
    this.waiting = [];
  }

  /** The tiles still to draw, for the caller to take from the front. Call it every frame.
   *  @param {string} state what the tiles show, in any form that differs when they would
   *  @param {number} now ms @param {() => Iterable<string>} tiles */
  due(state, now, tiles) {
    if (state !== this.seen) {
      this.seen = state;
      this.changedAt = now;
      this.startedAt = -Infinity;
      this.waiting = [];
    }
    const quiet = now - this.changedAt;
    if (quiet < QUIET_MS) return [];
    if (!this.waiting.length && now - this.startedAt >= (quiet < SETTLED_FOR_MS ? REFRESH_MS : IDLE_REFRESH_MS)) {
      this.startedAt = now;
      this.waiting = [...tiles()];
    }
    return this.waiting;
  }
}
