// The show's feeds, a box for each: its name, whether it cuts by itself, whether it has sound, its
// settings behind the cog, and the screens that show it (user, 2027-01-01). Press a box and the camera
// buttons below are that feed's. A screen is moved by pressing it, or by dragging it with a mouse.
import { useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { EditableName } from "../names.js";
import { feedName, screenName } from "./with-choice.js";

export function Feeds({ store, open }) {
  const { feeds, screens } = store.hub;
  const waiting = screens.filter(screen => !screen.feed);
  return html`
    <div class="show-feeds" role="group" aria-label="Feeds">${feeds.map(feed => html`<${FeedBox} key=${feed.number} store=${store} feed=${feed} open=${open} />`)}</div>
    <${DropPlace} className=${"show-waiting" + (screens.length && !waiting.length ? " empty-strip" : "")} store=${store} feed=${0}>
      ${screens.length ? html`<span>${waiting.length ? "on no feed" : "Every screen is on a feed. Drop one here to take it off."}</span>${waiting.map(screen => html`<${ScreenChip} key=${screen.id} store=${store} screen=${screen} open=${open} />`)}`
        : html`<span>No screen yet. On the computer with the screen, press screen on the deck, and it appears here.</span>`}
    </${DropPlace}>`;
}

function FeedBox({ store, feed, open }) {
  const { cameras, screens } = store.hub;
  const { number, auto, sound } = feed, name = feedName(feed);
  const camera = auto ? feed.program : feed.camera || feed.program;
  const cameraName = (cameras.find(one => one.id === camera) || { name: camera }).name;
  const own = screens.filter(screen => screen.feed === number), others = screens.length > own.length;
  return html`
    <${DropPlace} className=${"show-feed" + (store.feed === number ? " chosen" : "")} store=${store} feed=${number} onClick=${() => store.chooseFeed(number)}>
      <header><${EditableName} kind="show" id=${`feed ${number}`} given=${feed.name} fallback=${`feed ${number}`} showId=${false}
                               save=${async wanted => { store.change({ name: wanted }, number); return wanted; }} /></header>
      <button class="choose" aria-pressed=${String(store.feed === number)} title=${`The camera buttons for ${name}`}>${auto ? "auto-cut" : "fixed"}${camera ? ` · ${cameraName}` : ""}</button>
      <div class="show-feed-keys" onClick=${event => event.stopPropagation()}>
        <button class="round-key" aria-pressed=${String(auto)} aria-label=${`Auto-cut of ${name}`} title=${auto ? "Changes camera by itself. Press to stay on this one (A)" : "Stays on one camera. Press for the auto-cut (A)"}
                onClick=${() => store.toggle("auto", number)}><${Icon} name="autoCut" size=${18} /></button>
        <button class="round-key" aria-pressed=${String(sound)} aria-label=${`Sound of ${name}`} title=${sound ? "Plays the playlist's sound. Press to mute" : "Muted. Press for the playlist's sound (LIVE has none)"}
                onClick=${() => store.toggle("sound", number)}><${Icon} name=${sound ? "speaker" : "speakerOff"} size=${18} /></button>
        <button class="round-key cog" aria-label=${`Settings of ${name}`} title="Cut or dissolve, shot lengths and the look" onClick=${() => { store.chooseFeed(number); open({ kind: "feed" }); }}><${Icon} name="cog" size=${18} /></button>
      </div>
      <div class="show-feed-screens" onClick=${event => event.stopPropagation()}>
        ${own.map(screen => html`<${ScreenChip} key=${screen.id} store=${store} screen=${screen} open=${open} />`)}
        ${others && html`<button class="add" aria-label=${`Add a screen to ${name}`} onClick=${() => open({ kind: "add", feed: number })}><${Icon} name="plus" size=${14} />screen</button>`}
        ${!own.length && !others && html`<small>no screen</small>`}
      </div>
    </${DropPlace}>`;
}

/** One screen: press it for its name, feed and sound delay; the cross takes it off its feed, or forgets one that
 *  is on none and isn't open. */
function ScreenChip({ store, screen, open }) {
  const name = screenName(screen);
  const cross = screen.feed ? ["Take it off this feed", { feed: 0 }] : screen.open ? null : ["Forget this screen", { forget: true }];
  return html`
    <span class=${"show-screen" + (screen.open ? "" : " away")} draggable="true" onDragStart=${event => event.dataTransfer.setData("text/plain", screen.id)}>
      <button onClick=${() => open({ kind: "screen", id: screen.id })} title=${screen.open ? "Rename or move it" : "Not open now. It comes back on this feed"}><i></i><span>${name}</span></button>
      ${cross && html`<button class="cross" aria-label=${`${cross[0]}: ${name}`} title=${cross[0]} onClick=${() => store.changeScreen(screen.id, cross[1])}><${Icon} name="close" size=${12} /></button>`}
    </span>`;
}

/** A place a screen can be dropped on. */
function DropPlace({ className, store, feed, onClick, children }) {
  const [over, setOver] = useState(false);
  return html`
    <div class=${className + (over ? " over" : "")} onClick=${onClick}
         onDragOver=${event => { event.preventDefault(); setOver(true); }}
         onDragLeave=${event => { if (!event.currentTarget.contains(event.relatedTarget)) setOver(false); }}
         onDrop=${event => {
           event.preventDefault();
           setOver(false);
           const screen = store.hub.screens.find(one => one.id === event.dataTransfer.getData("text/plain"));
           if (screen && screen.feed !== feed) store.changeScreen(screen.id, { feed });
         }}>${children}</div>`;
}
