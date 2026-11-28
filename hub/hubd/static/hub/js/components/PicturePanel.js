// The Pis' picture on the cameras view (docs/colour-plan.md, user 2026-11-28: "I can look at
// the preview and compare it with the phone ... and I'll just basically eyeball"). Three
// sliders, warmth, tint and brightness (picture.js), that set all four Pis at once; the phones
// beside them in the grid keep their automatic picture, so they are what to match. A slider
// is sent when it is let go, and every camera then takes a new picture. "Back" returns to
// the picture the view opened with. Idle (or LIVE) only: a take's picture stays fixed.
// "match to a phone" (MatchDialog.js) sets the three sliders from points picked on a Pi's
// picture and a phone's; checking and tweaking by eye stays here.
import { useEffect, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { setPicture } from "../api.js";
import { SLIDERS, pictureText, settingsFrom, sharedPicture, slidersFrom } from "../picture.js";
import { MatchDialog } from "./MatchDialog.js";

export function PicturePanel({ status, rigIdle, say, refreshStatus, onChanged }) {
  const { settings, mixed } = sharedPicture(status.camera_settings, Object.keys(status.nodes || {}));
  const [draft, setDraft] = useState(null);               // slider positions while being moved or sent
  const [sending, setSending] = useState(false);
  const [opened, setOpened] = useState(null);             // the picture when the view opened, for "back"
  const [matchOpen, setMatchOpen] = useState(false);
  useEffect(() => { if (!opened && settings) setOpened(settings); }, [Boolean(settings)]);

  const shown = draft || slidersFrom(settings) || slidersFrom({ gain: 2, awb_gains: [1.5, 1.5] });   // camnode's defaults
  const shownSettings = settingsFrom(shown);
  const changed = opened && pictureText(opened) !== pictureText(shownSettings);

  async function send(picture) {
    setSending(true);
    try {
      await setPicture(picture);
      await refreshStatus();
      onChanged();
    } catch (error) {
      say(error.message, true);
    } finally {
      setDraft(null);
      setSending(false);
    }
  }

  const move = (key, value) => setDraft({ ...shown, [key]: value });
  return html`
    <section class="picture-bar" aria-label="Pi camera picture">
      <header>
        <b>Pi picture</b>
        <span class="note">all four Pi cameras, every take and LIVE · the phones stay automatic: match the Pis to them</span>
      </header>
      <div class="picture-sliders">
        ${SLIDERS.map(slider => html`
          <label class="picture-slider" key=${slider.key}>
            <span class="picture-name">${slider.label}</span>
            <span class="picture-end">${slider.low}</span>
            <input type="range" min=${slider.min} max=${slider.max} step=${slider.step} value=${shown[slider.key]}
                   disabled=${!rigIdle || sending} aria-label=${slider.label}
                   onInput=${event => move(slider.key, +event.currentTarget.value)}
                   onChange=${event => send(settingsFrom({ ...shown, [slider.key]: +event.currentTarget.value }))} />
            <span class="picture-end">${slider.high}</span>
          </label>`)}
      </div>
      <footer>
        <span class="note">${sending ? "setting the cameras…" : pictureText(shownSettings)}
          ${mixed && !draft ? html` · <span class="warn">the Pis differ: moving a slider sets them all the same</span>` : ""}
          ${!rigIdle ? html` · <span class="warn">fixed during a take</span>` : ""}</span>
        <span class="picture-keys">
        <button class="key small" disabled=${!rigIdle || sending} onClick=${() => setMatchOpen(true)}
                title="Pick the same spots on a Pi's picture and a phone's: the sliders are set to match"><${Icon} name="sliders" size=${14} />match to a phone</button>
        <button class="key small" disabled=${!rigIdle || sending || !changed} onClick=${() => send(opened)}
                title=${opened ? "Back to " + pictureText(opened) : ""}><${Icon} name="undo" size=${14} />back</button>
        </span>
      </footer>
      ${matchOpen && html`<${MatchDialog} status=${status} say=${say} refreshStatus=${refreshStatus} onChanged=${onChanged}
                                          onClose=${() => setMatchOpen(false)} />`}
    </section>`;
}
