// The show view: what the screens in the room show (/screen, on other computers). A button for
// each camera, how they change, and the look. Mostly used on a phone. The hub runs the show
// (hub/hubd/show.py), so nothing changes when this view is closed.
import { useEffect, useReducer, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { ShowStore } from "./show-store.js";
import { CameraButton } from "./CameraButton.js";
import { LookControls } from "./LookControls.js";

export function ShowView({ go, say, unsay }) {
  const [store] = useState(() => new ShowStore());
  const [, redraw] = useReducer(count => count + 1, 0);
  useEffect(() => {
    const unsubscribe = store.subscribe(redraw);
    const onKey = event => {
      if (/^(text|search)$/.test(event.target.type) || document.querySelector(".dialog")) return;
      if (store.key(event)) event.preventDefault();
    };
    store.start();
    document.addEventListener("keydown", onKey);
    return () => { unsubscribe(); store.stop(); document.removeEventListener("keydown", onKey); };
  }, [store]);

  // As toasts: a strip here pushed the camera buttons down in the middle of a show
  const { state, problem } = store;
  const news = state && state.message;                      // "Drums lost its picture, so Piano is on."
  useEffect(() => { if (news) say(news); }, [news]);
  useEffect(() => {
    if (!problem) return undefined;
    say(problem, true, "show");
    return () => unsay("show");                             // the next press worked
  }, [problem]);

  if (!state) return html`<p class="empty">Finding the show…</p>`;
  return html`
    <section class="show-view" aria-label="Show">
      <div class="show-cameras">
        ${!state.cameras.length && html`<p class="empty">Nothing is on air. Press live on the <button class="link" onClick=${() => go("deck")}>deck</button>, and the cameras appear here.</p>`}
        <div class="show-buttons">
          ${state.cameras.map((camera, index) => html`<${CameraButton} key=${camera.id} store=${store} camera=${camera} number=${index + 1} />`)}
        </div>
      </div>
      <div class="show-controls">
        <div class="show-keys">
          <button class=${"key auto" + (state.auto ? " lit" : "")} aria-pressed=${String(state.auto)} onClick=${() => store.toggle("auto")}>auto-cut<kbd>A</kbd></button>
          <button class=${"key black" + (state.black ? " lit" : "")} aria-pressed=${String(state.black)} onClick=${() => store.toggle("black")}>black<kbd>B</kbd></button>
        </div>
        <${Cutting} store=${store} />
        <${LookControls} store=${store} />
        <p class="note">${state.screens === 0 ? "No screen is open. On the computer with the screen, press screen on the deck."
          : state.screens === 1 ? "1 screen is open." : `${state.screens} screens are open. They change one after another, to spare the network.`}</p>
      </div>
    </section>`;
}

function Cutting({ store }) {
  const { state } = store;
  const seconds = (name, label) => html`
    <label class="show-slider"><span>${label}</span>
      <input type="range" min="2" max="60" value=${state[name]} onInput=${event => {
        const value = Number(event.target.value);
        store.change(name === "shortest" ? { shortest: value, longest: Math.max(value, state.longest) }
                                         : { longest: value, shortest: Math.min(value, state.shortest) });
      }} /><output>${state[name]} s</output></label>`;
  return html`
    <section class="panel" aria-label="Cutting">
      <div class="segmented" role="group" aria-label="How to change camera">
        ${[[false, "cut"], [true, "dissolve"]].map(([value, label]) => html`
          <button aria-pressed=${String(state.dissolve === value)} onClick=${() => store.change({ dissolve: value })}>${label}</button>`)}
      </div>
      ${seconds("shortest", "shortest shot")}
      ${seconds("longest", "longest shot")}
    </section>`;
}
