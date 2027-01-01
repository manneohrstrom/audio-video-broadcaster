// What the show view opens over itself: a feed's settings (the cog), a screen, and the screens that
// can be added to a feed.
import { html } from "shared/html.js";
import { Dialog } from "../components/Dialog.js";
import { EditableName } from "../names.js";
import { LookControls } from "./LookControls.js";
import { feedName, screenName } from "./with-choice.js";

/** opened: { kind: "feed" } (the one the view works on), { kind: "screen", id } or { kind: "add", feed } */
export function ShowDialog({ store, opened, close }) {
  if (opened.kind === "feed") return html`<${FeedSettings} store=${store} close=${close} />`;
  if (opened.kind === "add") return html`<${AddScreen} store=${store} feed=${store.hub.feeds[opened.feed - 1]} close=${close} />`;
  const screen = store.hub.screens.find(one => one.id === opened.id);
  return screen ? html`<${ScreenSettings} store=${store} screen=${screen} close=${close} />` : null;
}

function FeedSettings({ store, close }) {
  const { state } = store;
  const seconds = (name, label) => html`
    <label class="show-slider"><span>${label}</span>
      <input type="range" min="2" max="60" value=${state[name]} onInput=${event => {
        const value = Number(event.target.value);
        store.change(name === "shortest" ? { shortest: value, longest: Math.max(value, state.longest) }
                                         : { longest: value, shortest: Math.min(value, state.shortest) });
      }} /><output>${state[name]} s</output></label>`;
  return html`
    <${Dialog} title=${feedName(state)} onClose=${close}>
      <section class="panel show-settings" aria-label="Cutting">
        <div class="segmented" role="group" aria-label="How to change camera">
          ${[[false, "cut"], [true, "dissolve"]].map(([value, label]) => html`
            <button aria-pressed=${String(state.dissolve === value)} onClick=${() => store.change({ dissolve: value })}>${label}</button>`)}
        </div>
        ${seconds("shortest", "shortest shot")}
        ${seconds("longest", "longest shot")}
        ${!state.auto && html`<p class="note">The shot lengths count when its auto-cut is on.</p>`}
      </section>
      <${LookControls} store=${store} />
    </${Dialog}>`;
}

function ScreenSettings({ store, screen, close }) {
  const change = choice => store.changeScreen(screen.id, choice);
  const { feeds } = store.hub, feed = feeds.find(one => one.number === screen.feed);
  return html`
    <${Dialog} title="Screen" onClose=${close}>
      <section class="panel show-settings" aria-label=${screenName(screen)}>
        <h2><${EditableName} kind="show" id=${screen.label} given=${screen.name} fallback=${screen.label} showId=${false}
                             save=${async name => { change({ name }); return name; }} /></h2>
        <p class="note">${screen.device}${screen.open ? "" : ", not open now. It's remembered, and comes back on its feed."}</p>
        <div class="show-choices" role="group" aria-label="Its feed">${[{ number: 0, name: "no feed" }, ...feeds].map(one => html`
          <button key=${one.number} aria-pressed=${String(screen.feed === one.number)} onClick=${() => change({ feed: one.number })}>${feedName(one)}</button>`)}</div>
        ${feed && feed.sound && html`
          <label class="show-slider"><span>sound delay</span>
            <input type="range" min="-300" max="600" step="10" value=${screen.sound_ms} title="Until the sound fits the picture on this screen. Double-click: none"
                   onInput=${event => change({ sound_ms: Number(event.target.value) })} onDblClick=${() => change({ sound_ms: 0 })} />
            <output>${screen.sound_ms} ms</output></label>`}
        ${!screen.open && html`<button class="key small" onClick=${() => { change({ forget: true }); close(); }}>forget this screen</button>`}
      </section>
    </${Dialog}>`;
}

function AddScreen({ store, feed, close }) {
  const { screens, feeds } = store.hub;
  const others = screens.filter(screen => screen.feed !== feed.number)
    .sort((a, b) => Number(b.open) - Number(a.open) || Number(!!a.feed) - Number(!!b.feed));
  return html`
    <${Dialog} title=${`Add a screen to ${feedName(feed)}`} onClose=${close}>
      <div class="show-add">${others.map(screen => html`
        <button key=${screen.id} class="key" onClick=${() => { store.changeScreen(screen.id, { feed: feed.number }); close(); }}>${screenName(screen)}
          <small>${[screen.feed ? `moves from ${feedName(feeds[screen.feed - 1])}` : "on no feed", !screen.open && "not open now"].filter(Boolean).join(" · ")}</small></button>`)}</div>
    </${Dialog}>`;
}
