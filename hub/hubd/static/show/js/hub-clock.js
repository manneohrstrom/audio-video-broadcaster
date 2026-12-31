// The hub's clock on this computer, so that every screen changes camera at the same moment.
// An answer is always a little old when it arrives; of the last ones, the quickest is the
// closest to the truth. All in seconds.

const REMEMBERED = 30;

export class HubClock {
  constructor() { this.differences = []; }

  /** @param {number} hubTime as sent @param {number} here this computer's own clock when it arrived */
  heard(hubTime, here) {
    this.differences.push(hubTime - here);
    if (this.differences.length > REMEMBERED) this.differences.shift();
  }

  /** The hub's time now, or null before its first answer. */
  time(here) { return this.differences.length ? here + Math.max(...this.differences) : null; }

  /** This computer's own clock at that time of the hub's; the other way round. */
  here(hubTime) { return this.differences.length ? hubTime - Math.max(...this.differences) : null; }
}
