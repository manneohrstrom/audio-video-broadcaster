// The show's feeds, a box for each, on a small picture of what it shows (user, 2027-01-01): its name, whether it cuts by itself, whether it has sound, its
// cameras and settings behind the cog, and the screens that are open on it. A screen is moved by pressing it, or by dragging it with a mouse.
import { useEffect, useRef, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { EditableName } from "../names.js";
import { FeedPictures, SIZE } from "./feed-picture.js";
import { feedName, screenName } from "./with-choice.js";

export function Feeds({ store, open }) {
  const { feeds, screens } = store.hub;
  const pictures = useRef(null);
  if (!pictures.current) pictures.current = new FeedPictures();
  useEffect(() => () => pictures.current.close(), []);
  const waiting = screens.filter(screen => !screen.feed);
  return html`
    <div class="show-feeds" role="group" aria-label="Feeds">${feeds.map(feed => html`<${FeedBox} key=${feed.number} store=${store} feed=${feed} open=${open} pictures=${pictures.current} />`)}</div>
    <${DropPlace} className=${"show-waiting" + (screens.length && !waiting.length ? " empty-strip" : "")} store=${store} feed=${0}>
      ${screens.length ? html`<span>${waiting.length ? "on no feed" : "Every screen is on a feed. Drop one here to take it off."}</span>${waiting.map(screen => html`<${ScreenChip} key=${screen.id} store=${store} screen=${screen} open=${open} />`)}`
        : html`<span>No screen is open. On the computer with the screen, press screen on the deck, and it appears here.</span>`}
    </${DropPlace}>`;
}

function FeedBox({ store, feed, open, pictures }) {
  const { cameras, screens } = store.hub;
  const { number, auto, sound } = feed, name = feedName(feed);
  const camera = auto ? feed.program : feed.camera || feed.program;
  const cameraName = (cameras.find(one => one.id === camera) || { name: camera }).name;
  const still = feed.program && store.stills[feed.program];
  const own = screens.filter(screen => screen.feed === number), others = screens.length > own.length;
  return html`
    <${DropPlace} className=${"show-feed" + (still ? " pictured" : "")} store=${store} feed=${number}>
      ${still && html`<${Picture} store=${store} still=${still} look=${feed.look} pictures=${pictures} />`}
      <header><${EditableName} kind="show" id=${`feed ${number}`} given=${feed.name} fallback=${`feed ${number}`} showId=${false}
                               save=${async wanted => { store.change({ name: wanted }, number); return wanted; }} /></header>
      <p>${auto ? "auto-cut" : "fixed"}${camera ? ` · ${cameraName}` : ""}</p>
      <div class="show-feed-keys">
        <button class="round-key" aria-pressed=${String(auto)} aria-label=${`Auto-cut of ${name}`} title=${auto ? "Changes camera by itself. Press to stay on this one" : "Stays on one camera. Press for the auto-cut"}
                onClick=${() => store.toggle("auto", number)}><${Icon} name="autoCut" size=${18} /></button>
        <button class="round-key" aria-pressed=${String(sound)} aria-label=${`Sound of ${name}`} title=${sound ? "Plays the playlist's sound. Press to mute" : "Muted. Press for the playlist's sound (LIVE has none)"}
                onClick=${() => store.toggle("sound", number)}><${Icon} name=${sound ? "speaker" : "speakerOff"} size=${18} /></button>
        <button class="round-key cog" aria-label=${`Settings of ${name}`} title="Its cameras, cut or dissolve, shot lengths and the look" onClick=${() => { store.chooseFeed(number); open({ kind: "feed" }); }}><${Icon} name="cog" size=${18} /></button>
      </div>
      <div class="show-feed-screens">
        ${own.map(screen => html`<${ScreenChip} key=${screen.id} store=${store} screen=${screen} open=${open} />`)}
        ${others && html`<button class="add" aria-label=${`Add a screen to ${name}`} onClick=${() => open({ kind: "add", feed: number })}><${Icon} name="plus" size=${14} />screen</button>`}
        ${!own.length && !others && html`<small>no screen</small>`}
      </div>
    </${DropPlace}>`;
}

/** What the feed shows, renewed every few seconds, with its look. */
function Picture({ store, still, look, pictures }) {
  const canvas = useRef(null);
  useEffect(() => {
    let old = false;
    pictures.draw(canvas.current, still, store.looks, look, () => old).catch(() => {});      // the last one stays
    return () => { old = true; };
  }, [still, JSON.stringify(look), store.looks]);
  return html`<canvas class="picture" ...${SIZE} ref=${canvas} aria-hidden="true"></canvas>`;
}

/** One screen: press it for its name, feed and sound delay. The cross takes it off its feed; one
 *  that is on none has no cross (user, 2027-01-01). */
function ScreenChip({ store, screen, open }) {
  const name = screenName(screen);
  return html`
    <span class="show-screen" draggable="true" onDragStart=${event => event.dataTransfer.setData("text/plain", screen.id)}>
      <button onClick=${() => open({ kind: "screen", id: screen.id })} title="Rename or move it">${name}</button>
      ${screen.feed > 0 && html`<button class="cross" aria-label=${`Take ${name} off this feed`} title="Take it off this feed" onClick=${() => store.changeScreen(screen.id, { feed: 0 })}><${Icon} name="close" size=${12} /></button>`}
    </span>`;
}

/** A place a screen can be dropped on. */
function DropPlace({ className, store, feed, children }) {
  const [over, setOver] = useState(false);
  return html`
    <div class=${className + (over ? " over" : "")}
         onDragOver=${event => { event.preventDefault(); setOver(true); }}
         onDragLeave=${event => { if (!event.currentTarget.contains(event.relatedTarget)) setOver(false); }}
         onDrop=${event => {
           event.preventDefault();
           setOver(false);
           const screen = store.hub.screens.find(one => one.id === event.dataTransfer.getData("text/plain"));
           if (screen && screen.feed !== feed) store.changeScreen(screen.id, { feed });
         }}>${children}</div>`;
}
