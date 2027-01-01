// The edits that play on the screens instead of LIVE, one after another, round and round
// (hub/hubd/playlist.py). They are added in the archive with the projector key; here they are put in
// order, taken out, started and stopped. Greyed during LIVE, which comes first (user, 2027-01-01).
import { useRef, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { changePlaylist } from "../api.js";
import { fmtDur, takeStart } from "../format.js";
import { takeName } from "../names.js";
import { describeItem } from "../song-history.js";
import { moved } from "./moved.js";

const QUALITIES = [["full", "full quality", "The recordings on the drive: about 16 Mbit/s for each screen"],
                   ["light", "light", "The 540p copies: about 2 Mbit/s for each screen, for when the Wi-Fi can't carry more"]];

export function Playlist({ status, ingest, say, go, refreshStatus }) {
  const { playlist, playback, names } = status;
  const [order, setOrder] = useState(null);                  // while one is being moved, and until the hub has it
  const list = useRef(null), dragged = useRef(null);
  const known = playlist.items, busy = status.live ? "LIVE is on" : status.state !== "idle" ? "A take is being recorded" : "";
  const items = order ? [...order.filter(item => known.includes(item)), ...known.filter(item => !order.includes(item))] : known;
  const change = async (wanted, problem) => {
    try { await changePlaylist(wanted); } catch (error) { say(`${problem}: ${error.message}`, true); }
    await refreshStatus();
    setOrder(null);
  };
  const putInOrder = wanted => { setOrder(wanted); change({ order: wanted }, "Can't change the order"); };

  const onDown = (event, item) => {
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragged.current = item;
    setOrder(items);
  };
  const onMove = event => {
    if (!dragged.current) return;
    const rows = [...list.current.children].map(row => row.getBoundingClientRect());
    const place = rows.filter(row => row.top + row.height / 2 < event.clientY).length;
    const from = items.indexOf(dragged.current);
    const to = place > from ? place - 1 : place;
    if (to !== from) setOrder(moved(items, from, to));
  };
  const onUp = () => {
    if (!dragged.current) return;
    dragged.current = null;
    if (items.join() === known.join()) setOrder(null); else putInOrder(items);
  };
  const onKey = (event, place) => {
    const to = place + ({ ArrowUp: -1, ArrowDown: 1 }[event.key] || 0);
    if (to === place) return;
    event.preventDefault();
    if (to >= 0 && to < items.length) putInOrder(moved(items, place, to));
  };

  const row = (item, place) => {
    const on = playback && playback.item === item, { take, edit, version, part } = describeItem(item, ingest);
    return html`
      <li key=${item} class=${[on && "on", dragged.current === item && "dragged"].filter(Boolean).join(" ")}>
        <button class="grip" aria-label=${`Move ${edit}: arrow up or down`} title="Drag to move it"
                onPointerDown=${event => onDown(event, item)} onPointerMove=${onMove} onPointerUp=${onUp} onPointerCancel=${onUp}
                onKeyDown=${event => onKey(event, place)}><${Icon} name="grip" size=${18} /></button>
        <button class="name" title=${on ? "On now" : "Play this one now"} disabled=${!!on} onClick=${() => change({ play: item }, "Can't play it")}>${edit}
          <small>${takeName(names, take) || takeStart(take)}</small>
          <small>${on ? `${fmtDur(playback.position_s)} of ${fmtDur(playback.length_s)}` : [version, part].filter(Boolean).join(" · ")}</small></button>
        <button class="remove" aria-label=${`Take ${edit} out of the playlist`} title="Take it out of the playlist" onClick=${() => change({ remove: item }, "Can't take it out")}><${Icon} name="close" size=${16} /></button>
        ${on && html`<progress max=${playback.length_s} value=${playback.position_s}></progress>`}
      </li>`;
  };

  const message = playlist.message;
  return html`
    <section class="panel show-playlist" aria-label="Playlist">
      <h2>playlist</h2>
      ${busy && html`<p class="note">${busy}, so the playlist has to wait.</p>`}
      <fieldset disabled=${!!busy}>
        ${!items.length && html`<p class="note">Nothing in it yet. Add edits with their projector key in the <button class="link" onClick=${() => go("archive")}>archive</button>.</p>`}
        <ol ref=${list}>${items.map(row)}</ol>
        ${message && html`<p class="note warn">${describeItem(message.item, ingest).edit} was passed over: ${message.why}</p>`}
        ${(items.length > 0 || playback) && html`
          <div class="show-playlist-keys">
            <div class="segmented" role="group" aria-label="How it is sent">${QUALITIES.map(([id, label, tip]) => html`
              <button key=${id} title=${tip} aria-pressed=${String(playlist.quality === id)} onClick=${() => playlist.quality !== id && change({ quality: id }, "Can't change it")}>${label}</button>`)}</div>
            ${playback ? html`<button class="key small" onClick=${() => change({ stop: true }, "Can't stop it")}><${Icon} name="stopSquare" size=${14} />stop playing</button>`
              : html`<button class="key small signal" onClick=${() => change({ play: true }, "Can't play it")}><${Icon} name="play" size=${14} />play</button>`}
          </div>`}
      </fieldset>
    </section>`;
}
