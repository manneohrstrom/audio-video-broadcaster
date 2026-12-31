// What a screen should show, and which cameras it needs for that. No pictures in here, so it
// can be tested.

const CONNECT_AHEAD_S = 1.2;         // unless the hub says otherwise (`state.lead`). When a first picture takes longer, the last camera stays that long

/** The camera this screen should show at this moment of the hub's clock. The screens take turns
 *  at a change: this one follows `state.delay` seconds later, and until then keeps what it has.
 *  A change that is due counts, even if the hub hasn't said so again.
 *  @param {any} state @param {number} hubTime
 *  @param {string | null} current what this screen shows now, if it has a picture */
export function programAt(state, hubTime, current = null) {
  const { program, next, since = 0, delay = 0 } = state;
  if (next && hubTime >= next.at + delay) return next.camera;
  return program && current && hubTime < since + delay ? current : program;
}

/** Does the look change anything? If not, the screen shows the video as it is.
 *  @param {{ filter: object, strength: number, effects: Record<string, number> }} look as looks.js gives it */
export function changesPicture({ filter, strength, effects }) {
  return (strength > 0 && Object.keys(filter).length > 0) || Object.values(effects).some(amount => amount > 0);
}

/** The cameras to be connected to: the one to show, what is still painted, and the one to come
 *  shortly before this screen's turn. Usually that is one.
 *  @param {any} state @param {number} hubTime @param {string | null} current
 *  @param {(string | null)[]} painted */
export function camerasNeeded(state, hubTime, current, painted) {
  const { program, next, since = 0, delay = 0, lead = CONNECT_AHEAD_S } = state;
  const needed = new Set([programAt(state, hubTime, current), ...painted]);
  if (next && hubTime >= next.at + delay - lead) needed.add(next.camera);
  else if (program && hubTime >= since + delay - lead) needed.add(program);
  needed.delete(null);
  return needed;
}
