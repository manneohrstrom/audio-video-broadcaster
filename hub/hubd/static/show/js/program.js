// What a screen should show, and which cameras it needs for that. No pictures in here, so it
// can be tested.

const CONNECT_AHEAD_S = 4;           // a first picture takes about a second; this leaves room for a second try

/** The camera that's on at this moment of the hub's clock: a change that is due counts, even
 *  if the hub hasn't said so again. */
export function programAt(state, hubTime) {
  return state.next && hubTime >= state.next.at ? state.next.camera : state.program;
}

/** Does the look change anything? If not, the screen shows the video as it is.
 *  @param {{ filter: object, strength: number, effects: Record<string, number> }} look as looks.js gives it */
export function changesPicture({ filter, strength, effects }) {
  return (strength > 0 && Object.keys(filter).length > 0) || Object.values(effects).some(amount => amount > 0);
}

/** The cameras to be connected to: the one that's on, what is still painted, and the next one
 *  shortly before its turn. Usually that is one.
 *  @param {any} state @param {number} hubTime @param {(string | null)[]} painted */
export function camerasNeeded(state, hubTime, painted) {
  const needed = new Set([programAt(state, hubTime), ...painted]);
  if (state.next && hubTime >= state.next.at - CONNECT_AHEAD_S) needed.add(state.next.camera);
  needed.delete(null);
  return needed;
}
