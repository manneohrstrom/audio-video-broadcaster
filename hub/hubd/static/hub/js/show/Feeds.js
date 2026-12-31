// The show's feeds: what each is on and how many screens show it. Press one to work on it: the
// camera buttons and the cutting below are that feed's.
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";

export function Feeds({ store }) {
  const { feeds, screens, cameras } = store.hub;
  const nameOf = id => (cameras.find(camera => camera.id === id) || { name: id }).name;
  return html`
    <div class="show-feeds" role="group" aria-label="Feeds">${feeds.map(feed => {
      const watching = screens.filter(screen => screen.feed === feed.number).length;
      const camera = feed.auto ? feed.program : feed.camera || feed.program;
      return html`
        <button key=${feed.number} class=${watching ? "" : "unwatched"} aria-pressed=${String(store.feed === feed.number)} onClick=${() => store.chooseFeed(feed.number)}>
          <b>feed ${feed.number}${feed.sound && html`<span class="has-sound" title="Has sound"><${Icon} name="speaker" size=${15} /></span>`}</b>
          <span>${feed.auto ? "auto-cut" : "fixed"}${camera ? ` · ${nameOf(camera)}` : ""}</span>
          <small>${watching === 0 ? "no screen" : watching === 1 ? "1 screen" : `${watching} screens`}</small>
        </button>`;
    })}</div>`;
}
