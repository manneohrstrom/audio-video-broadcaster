// One camera: its name on a small picture that is renewed every few seconds. Press it and the
// screens change to it a moment later.
import { html } from "shared/html.js";

export function CameraButton({ store, camera, number }) {
  const { program, next, left_out: leftOut, auto } = store.state;
  const on = program === camera.id;
  const coming = next && next.camera === camera.id;
  const still = store.stills[camera.id];
  const classes = ["show-camera", on && "on", coming && (auto ? "next" : "coming"), !camera.picture && "dark"].filter(Boolean).join(" ");
  return html`
    <div class=${classes}>
      <button aria-pressed=${String(on)} onClick=${() => store.pick(camera.id)}>
        ${still && html`<img src=${still} alt="" />`}
        ${number <= 9 && html`<kbd>${number}</kbd>`}
        ${coming && html`<span class="when">${auto ? `in ${Math.ceil(store.secondsToNext())} s` : "coming…"}</span>`}
        <b>${camera.name}${!camera.picture && html`<small>${camera.starting ? "starting" : camera.on_air ? "no picture" : "off"}</small>`}</b>
      </button>
      <label title="Use this camera in the auto-cut"><input type="checkbox" checked=${!leftOut.includes(camera.id)} onChange=${() => store.toggleTakesPart(camera.id)} />in the auto-cut</label>
    </div>`;
}
