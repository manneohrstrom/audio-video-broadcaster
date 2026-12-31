// The screens that are open now, and which feed each of them shows.
import { html } from "shared/html.js";
import { nameScreens } from "../signal.js";

export function Screens({ store }) {
  const { screens, feeds } = store.hub;
  const names = nameScreens(screens);
  return html`
    <section class="panel show-screens" aria-label="Screens">
      <h2>screens</h2>
      ${!screens.length && html`<p class="note">No screen is open. On the computer with the screen, press screen on the deck.</p>`}
      ${screens.map((screen, index) => html`
        <div class="show-screen" key=${screen.id}><span>${names[index]}</span>
          <div class="segmented" role="group" aria-label=${`The feed of ${names[index]}`}>${feeds.map(({ number }) => html`
            <button aria-pressed=${String(screen.feed === number)} aria-label=${`Feed ${number}`} onClick=${() => store.putScreen(screen.id, number)}>${number}</button>`)}</div>
        </div>`)}
    </section>`;
}
