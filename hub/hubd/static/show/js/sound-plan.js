// Which piece of a take's sound is heard when. No sound in here, so it can be tested.
//
// The hub plays a take round and round from `zero_at` on its clock, each round `length_s` long, and
// the sound file is exactly one round. All times in seconds.

export const PIECE_S = 4;
export const JOIN_S = 0.01;           // two pieces fade into each other for this long
const TOO_FAR_S = 0.04;               // further off than this: jump to the right place instead of drifting there
const MOST_STRETCH = 0.004;           // nobody hears a pitch that is 0.4 % off

/** The piece that is on at this time of the hub's clock.
 *  @param {{ zero_at: number, length_s: number }} sound
 *  @returns {{ start: number, duration: number, at: number }} start: in the file; at: when it begins, on the hub's clock */
export function pieceAt({ zero_at: zeroAt, length_s: length }, hubTime) {
  const since = Math.max(0, hubTime - zeroAt);
  const round = Math.floor(since / length);
  const start = Math.floor((since - round * length) / PIECE_S) * PIECE_S;
  return { start, duration: Math.min(PIECE_S, length - start), at: zeroAt + round * length + start };
}

/** When and how fast to play a piece that should be heard from `wanted` on.
 *
 *  A sound card's clock and the hub's run a little differently. So a piece begins where the one before
 *  it ended (previousEnd), and is stretched so that it ends where it should.
 *  @param {number} wanted @param {number} duration @param {number | null} previousEnd
 *  @returns {{ from: number, rate: number, end: number, jump: boolean }} */
export function placePiece(wanted, duration, previousEnd) {
  if (previousEnd === null || Math.abs(wanted - previousEnd) > TOO_FAR_S) return { from: wanted, rate: 1, end: wanted + duration, jump: true };
  const stretch = Math.min(MOST_STRETCH, Math.max(-MOST_STRETCH, (wanted - previousEnd) / duration));
  const rate = 1 / (1 + stretch);
  return { from: previousEnd, rate, end: previousEnd + duration / rate, jump: false };
}

/** The middle one: a reading that is far off doesn't count. */
export function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)];
}
