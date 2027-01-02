// Where a take's video is: camera → the hub's SD card → the STUDIO drive, with how much is at each
// (user, 2027-01-02, replacing "on drive + from cameras"). Once all of it is on the drive, only that.
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { fmtBytes } from "../format.js";
import { whereItIs } from "../takes.js";

const PLACES = [["cameras", "camera", "on the cameras and phones"], ["hub", "sdCard", "on the hub's SD card"], ["drive", "drive", "on the STUDIO drive"]];

export function StorageTrail({ take }) {
  const at = whereItIs(take);
  const moving = at.cameras > 0 || at.hub > 0 || at.unknown;
  if (!moving && !at.drive) return null;
  const shown = PLACES.filter(([place]) => moving || place === "drive");
  const note = at.unknown ? " (the size of one recording isn't known yet)" : "";
  const words = shown.map(([place, , where]) => `${at[place] ? fmtBytes(at[place]) : "nothing"} ${where}`).join(", ") + note;
  return html`<span class="storage-trail" role="img" aria-label=${words} title=${words}>${shown.map(([place, icon], i) => html`
    ${i > 0 && html`<span class="trail-arrow"><${Icon} name="arrowRight" size=${13} /></span>`}
    <span class=${"trail-place" + (at[place] ? "" : " nothing")}><${Icon} name=${icon} size=${17} />${at[place] ? fmtBytes(at[place]) : "0"}</span>`)}${at.unknown ? html`<span>+ ?</span>` : ""}</span>`;
}
