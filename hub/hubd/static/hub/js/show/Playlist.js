// The takes that play on the screens instead of LIVE, one after another, round and round
// (hub/hubd/playlist.py). They are added in the archive with the projector key; here they are put in
// order, taken out, started and stopped, and each gets its sound.
import { useRef, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { changePlaylist } from "../api.js";
import { fmtDur, takeStart } from "../format.js";
import { takeName } from "../names.js";
import { moved } from "./moved.js";

const QUALITIES = [["full", "full quality", "The recordings on the drive: about 16 Mbit/s for each screen"],
                   ["light", "light", "The 540p copies: about 2 Mbit/s for each screen, for when the Wi-Fi can't carry more"]];

export function Playlist({ status, say, go, refreshStatus }) {
  const { playlist, playback, names } = status;
  const [order, setOrder] = useState(null);                  // while a take is being moved, and until the hub has it
  const list = useRef(null), dragged = useRef(null);
  const known = playlist.items.map(item => item.take);
  const takes = order ? [...order.filter(take => known.includes(take)), ...known.filter(take => !order.includes(take))] : known;
  const nameOf = take => takeName(names, take) || takeStart(take);
  const change = async (wanted, problem) => {
    try { await changePlaylist(wanted); } catch (error) { say(`${problem}: ${error.message}`, true); }
    await refreshStatus();
    setOrder(null);
  };
  const putInOrder = wanted => { setOrder(wanted); change({ order: wanted }, "Can't change the order"); };

  const onDown = (event, take) => {
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragged.current = take;
    setOrder(takes);
  };
  const onMove = event => {
    if (!dragged.current) return;
    const rows = [...list.current.children].map(row => row.getBoundingClientRect());
    const place = rows.filter(row => row.top + row.height / 2 < event.clientY).length;
    const from = takes.indexOf(dragged.current);
    const to = place > from ? place - 1 : place;
    if (to !== from) setOrder(moved(takes, from, to));
  };
  const onUp = () => {
    if (!dragged.current) return;
    dragged.current = null;
    if (takes.join() === known.join()) setOrder(null); else putInOrder(takes);
  };
  const onKey = (event, place) => {
    const to = place + ({ ArrowUp: -1, ArrowDown: 1 }[event.key] || 0);
    if (to === place) return;
    event.preventDefault();
    if (to >= 0 && to < takes.length) putInOrder(moved(takes, place, to));
  };

  const message = playlist.message;
  return html`
    <section class="panel show-playlist" aria-label="Playlist">
      <h2>playlist</h2>
      ${!takes.length && html`<p class="note">Nothing in it yet. Add takes with their projector key in the <button class="link" onClick=${() => go("archive")}>archive</button>.</p>`}
      <ol ref=${list}>${takes.map((take, place) => {
        const item = playlist.items.find(one => one.take === take), on = playback && playback.take === take;
        return html`
          <li key=${take} class=${[on && "on", dragged.current === take && "dragged"].filter(Boolean).join(" ")}>
            <button class="grip" aria-label=${`Move ${nameOf(take)}: arrow up or down`} title="Drag to move it"
                    onPointerDown=${event => onDown(event, take)} onPointerMove=${onMove} onPointerUp=${onUp} onPointerCancel=${onUp}
                    onKeyDown=${event => onKey(event, place)}><${Icon} name="grip" size=${18} /></button>
            <button class="name" title=${on ? "On now" : "Play this one now"} disabled=${!!on} onClick=${() => change({ play: take }, "Can't play it")}>${nameOf(take)}
              <small>${on ? `${fmtDur(playback.position_s)} of ${fmtDur(playback.length_s)}` : takeName(names, take) ? takeStart(take) : ""}</small></button>
            ${item.sounds.length > 0 && html`
              <select aria-label=${`The sound of ${nameOf(take)}`} title="Its sound, on the feeds that have sound" value=${item.sound || item.sounds[0].id}
                      onChange=${event => change({ take, sound: event.target.value }, "Can't change the sound")}>
                ${item.sounds.map(({ id, name }) => html`<option value=${id}>${name}</option>`)}</select>`}
            <button class="remove" aria-label=${`Take ${nameOf(take)} out of the playlist`} title="Take it out of the playlist" onClick=${() => change({ remove: take }, "Can't take it out")}><${Icon} name="close" size=${16} /></button>
            ${on && html`<progress max=${playback.length_s} value=${playback.position_s}></progress>`}
          </li>`;
      })}</ol>
      ${message && html`<p class="note warn">${nameOf(message.take)} was passed over: ${message.why}</p>`}
      ${(takes.length > 0 || playback) && html`
        <div class="show-playlist-keys">
          <div class="segmented" role="group" aria-label="How it is sent">${QUALITIES.map(([id, label, tip]) => html`
            <button key=${id} title=${tip} aria-pressed=${String(playlist.quality === id)} onClick=${() => playlist.quality !== id && change({ quality: id }, "Can't change it")}>${label}</button>`)}</div>
          ${playback ? html`<button class="key small" onClick=${() => change({ stop: true }, "Can't stop it")}><${Icon} name="stopSquare" size=${14} />stop playing</button>`
            : html`<button class="key small signal" onClick=${() => change({ play: true }, "Can't play it")}><${Icon} name="play" size=${14} />play</button>`}
        </div>`}
    </section>`;
}
