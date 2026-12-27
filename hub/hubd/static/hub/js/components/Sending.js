// A phone sending its recording to the hub: the same icon and bar wherever it shows (deck,
// monitor, archive; user, 2026-12-27: as text it was too easy to miss).
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";

/**
 * What a connected phone still has to send, or null: { percent, held }. held: it is on air and
 * waits, because a phone on air sends nothing but its stream (phone.html).
 * @param {{ state?: string, on_air?: boolean, queue?: number, uploaded?: number, sending?: { left: number, total: number } | null }} status
 */
export function sendingOf(status) {
  const { state, on_air: held = false, queue = 0, uploaded = 0, sending } = status || {};
  if (sending && sending.left) return { percent: percentOf(sending.total - sending.left, sending.total), held };
  if (state === "finishing" || state === "uploading") return { percent: percentOf(uploaded, uploaded + queue), held };
  return null;
}

function percentOf(done, total) { return total ? Math.floor(100 * done / total) : 0; }

/** Icon, bar and percentage. lost: the phone no longer has the rest. stuck: the phone has gone, with part of the recording still on it. */
export function SendingBar({ percent, held = false, stuck = false, lost = false, label = "" }) {
  const says = lost ? "the rest is no longer on the phone" : stuck ? "phone gone: open its camera page to send the rest" : held ? "waits until LIVE is off" : label;
  return html`<span class=${"sending" + (lost || stuck ? " stuck" : held ? " held" : "")} role="progressbar" aria-label="Sending to the hub"
                    aria-valuemin="0" aria-valuemax="100" aria-valuenow=${percent}>
    <${Icon} name="upload" size=${16} /><span class="meter"><i style=${{ width: percent + "%" }}></i></span><b>${percent}%</b>${says && html`<small>${says}</small>`}</span>`;
}
