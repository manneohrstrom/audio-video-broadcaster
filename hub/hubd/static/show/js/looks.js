// The editor's filters and effects, the ones that work live, and the screens' own (art-effects.js).
import { withLookTables } from "/editor/js/look/look-tables.js";
import { ART_EFFECTS, PORTRAIT } from "./art-effects.js";

const NO_FILTER = {}, NONE = [];

/** The editor's looks, without the effects that can't be shown live. */
export async function loadLooks() {
  const looks = await withLookTables(await (await fetch("/editor/looks.json")).json());
  // Beat pulse needs the song's bars, and some effects only exist in the final render.
  return { ...looks, effects: looks.effects.filter(effect => !effect.render_only && effect.id !== "pulse").concat(ART_EFFECTS, PORTRAIT) };
}

/** The hub's choice ({ filter: id, strength, effects }) as the painter wants it. */
export function lookToPaint(looks, { filter, strength, effects }) {
  const chosen = looks && looks.filters.find(one => one.id === filter);
  return { filter: chosen ? chosen.grade : NO_FILTER, strength, effects: looks ? effects : {}, adjustments: looks ? looks.adjustments : NONE };
}
