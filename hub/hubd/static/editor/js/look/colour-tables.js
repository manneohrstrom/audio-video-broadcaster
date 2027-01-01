// The colour tables that were calculated last, kept for every renderer on the page. One takes up to
// 30 ms, and the Look step shows some forty at once: calculated anew at every refresh they froze the
// page for 0.6 s (2027-01-01).
import { buildLut } from "./grade.js";

const KEPT = 128;                      // at most 18 MB

export class ColourTables {
  /** @param {number} kept how many */
  constructor(kept = KEPT) {
    this.kept = kept;
    this.tables = new Map();           // what it's made of -> Uint8Array, the one used longest ago first
  }

  /** What tells one table from another. */
  static key(settings, strength, size, adjust, pop) { return JSON.stringify([settings, strength, size, adjust, pop]); }

  get(key, settings, strength, size, adjust, pop) {
    const table = this.tables.get(key) || buildLut(settings, strength, size, adjust, pop);
    this.tables.delete(key);
    this.tables.set(key, table);
    if (this.tables.size > this.kept) this.tables.delete(this.tables.keys().next().value);
    return table;
  }
}

export const colourTables = new ColourTables();
