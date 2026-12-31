// "Play the video" and "Play the story": from its start to its end, or stop; pressed again it
// starts over (user, 2026-12-31). The main play button, by contrast, plays on past the end.
import { html } from "./html.js";
import { Icon } from "shared/icons.js";

/** step: the step it belongs to, which has the start and end it plays (store.markIn, store.markOut). */
export function PlayButton({ store, transport, step, label }) {
  const playOrStop = () => {
    if (store.isPlaying) { transport.pause(); return; }
    transport.seek(store.markIn);
    transport.play(() => (store.step === step ? store.markOut : Infinity));      // asked every frame
  };
  return html`<button class="button small play-part" onClick=${playOrStop}>
    <${Icon} name=${store.isPlaying ? "stopSquare" : "play"} size=${14} />${store.isPlaying ? "Stop" : label}</button>`;
}
