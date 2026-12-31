// The screens that are open now, which feed each of them shows, and how much later its sound is:
// a TV or speaker can have a delay of its own, which is set by ear.
import { html } from "shared/html.js";
import { nameScreens } from "../signal.js";

export function Screens({ store }) {
  const { screens, feeds } = store.hub;
  const names = nameScreens(screens);
  const hasSound = screen => (feeds.find(feed => feed.number === screen.feed) || {}).sound;
  return html`
    <section class="panel show-screens" aria-label="Screens">
      <h2>screens</h2>
      ${!screens.length && html`<p class="note">No screen is open. On the computer with the screen, press screen on the deck.</p>`}
      ${screens.map((screen, index) => html`
        <div class="show-screen" key=${screen.id}><span>${names[index]}</span>
          <div class="segmented" role="group" aria-label=${`The feed of ${names[index]}`}>${feeds.map(({ number }) => html`
            <button aria-pressed=${String(screen.feed === number)} aria-label=${`Feed ${number}`} onClick=${() => store.putScreen(screen.id, number)}>${number}</button>`)}</div>
          ${hasSound(screen) && html`
            <label class="show-slider"><span>sound delay</span>
              <input type="range" min="-300" max="600" step="10" value=${screen.sound_ms} title="Until the sound fits the picture on this screen. Double-click: none"
                     onInput=${event => store.setSoundDelay(screen.id, Number(event.target.value))} onDblClick=${() => store.setSoundDelay(screen.id, 0)} />
              <output>${screen.sound_ms} ms</output></label>`}
        </div>`)}
    </section>`;
}
