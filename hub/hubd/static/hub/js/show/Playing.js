// The take that plays on the screens instead of LIVE (hub/hubd/playback.py): where it is, how it is
// sent, and the key to stop it.
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { playOnScreens, stopPlaying } from "../api.js";
import { fmtDur } from "../format.js";
import { takeName } from "../names.js";

const QUALITIES = [["full", "full quality", "The recordings on the drive: about 16 Mbit/s for each screen"],
                   ["light", "light", "The 540p copies: about 2 Mbit/s for each screen, for when the Wi-Fi can't carry more"]];

export function Playing({ playback, names, say, refreshStatus }) {
  const { take, quality, position_s: at, length_s: length } = playback;
  const ask = async (doing, problem) => {
    try { await doing(); } catch (error) { say(`${problem}: ${error.message}`, true); }
    refreshStatus();
  };
  return html`
    <section class="panel show-playing" aria-label="Playing">
      <h2>playing ${takeName(names, take) || take}</h2>
      <p class="note"><progress max=${length} value=${at}></progress> ${fmtDur(at)} of ${fmtDur(length)} · loops until you stop it</p>
      <div class="show-playing-keys">
        <div class="segmented" role="group" aria-label="How it is sent">${QUALITIES.map(([id, label, tip]) => html`
          <button key=${id} title=${tip} aria-pressed=${String(quality === id)} onClick=${() => quality !== id && ask(() => playOnScreens(take, id), "Can't change it")}>${label}</button>`)}</div>
        <button class="key small" onClick=${() => ask(stopPlaying, "Can't stop it")}><${Icon} name="stopSquare" size=${14} />stop playing</button>
      </div>
    </section>`;
}
