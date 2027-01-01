// The show view: what the screens in the room show (/screen, on other computers). Five feeds, each
// with its screens in its box; a button for each camera, for the feed chosen; and the playlist: edits
// that play instead of LIVE. Mostly used on a phone. The hub runs the show (hub/hubd/show.py), so
// nothing changes when this view is closed.
import { useEffect, useReducer, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { ShowStore } from "./show-store.js";
import { CameraButton } from "./CameraButton.js";
import { Feeds } from "./Feeds.js";
import { Playlist } from "./Playlist.js";
import { ShowDialog } from "./ShowDialogs.js";
import { feedName } from "./with-choice.js";

export function ShowView({ go, say, unsay, status, ingest, refreshStatus }) {
  const [store] = useState(() => new ShowStore());
  const [opened, open] = useState(null);                    // the dialog (ShowDialogs.js)
  const [, redraw] = useReducer(count => count + 1, 0);
  useEffect(() => {
    const unsubscribe = store.subscribe(redraw);
    const onKey = event => {
      if (event.key === "Escape") open(null);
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
      <div class="show-top"><${Feeds} store=${store} open=${open} /></div>
      <div class="show-cameras">
        ${!state.cameras.length && html`<p class="empty">${status && status.playback ? "The take is about to start…"
          : html`Nothing is on air. Press live on the <button class="link" onClick=${() => go("deck")}>deck</button>, or play the playlist, and the cameras appear here.`}</p>`}
        ${state.cameras.length > 0 && html`<h2>${feedName(state)} <small>press a camera to stay on it</small></h2>`}
        <div class="show-buttons">
          ${state.cameras.map((camera, index) => html`<${CameraButton} key=${camera.id} store=${store} camera=${camera} number=${index + 1} />`)}
        </div>
      </div>
      <div class="show-controls">
        ${status && status.playlist && html`<${Playlist} status=${status} ingest=${ingest} say=${say} go=${go} refreshStatus=${refreshStatus} />`}
      </div>
      ${opened && html`<${ShowDialog} store=${store} opened=${opened} close=${() => open(null)} />`}
    </section>`;
}
