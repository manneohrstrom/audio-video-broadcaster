// The header while Sync is open (docs/editor.md, "Audio and sync"): where the audio sits, how
// far it has moved, nudge buttons, and Save / Cancel. Save makes the new place part of the
// edit, like a cut: undo takes it back, and checkpoints keep it (user, 2026-12-31).
//
// Moving the audio changes the music under the pictures: the cuts stay on the same frames.
import { html } from "./html.js";
import { FRAME_SECONDS } from "../editor-store.js";
import { NS_PER_SECOND } from "../time-format.js";
import { Icon } from "shared/icons.js";

const NUDGES = [
  { seconds: -FRAME_SECONDS, label: "1 frame", key: "⇧,", icon: "nudgeEarlier" },
  { seconds: -0.01, label: "10 ms", key: ",", icon: "nudgeEarlier" },
  { seconds: 0.01, label: "10 ms", key: ".", icon: "nudgeLater" },
  { seconds: FRAME_SECONDS, label: "1 frame", key: "⇧.", icon: "nudgeLater" },
];

/** Where the edit's audio sits now, in words. */
export function positionText(store) {
  const { source, confidence } = store.project.bounce.sync;
  if (store.alignedByHand) return "where you put it";
  if (source === "automatic") return `where the hub aligned it${confidence ? ` (confidence ${confidence})` : ""}`;
  if (source === "by hand") return "where you put it";
  if (source === "as before") return "where the audio before it was: the hub couldn't align it";
  if (source === "best guess") return "at the hub's best guess: it wasn't sure";
  return "at the start of the take: the hub couldn't align it";
}

/** "+0.120", "-1.033" (seconds; the LCD face has a plain hyphen, not a minus sign) */
function signedSeconds(seconds) {
  const rounded = Math.round(seconds * 1000) / 1000;
  return `${rounded < 0 ? "-" : "+"}${Math.abs(rounded).toFixed(3)}`;
}

/** Where the music starts against the video, e.g. "music starts 5.012 s before the video". */
function placementText(store) {
  const seconds = (store.bounceStartNs - store.rangeStartNs) / NS_PER_SECOND;
  const amount = `${Math.abs(seconds).toFixed(3)} s`;
  return seconds < 0 ? `music starts ${amount} before the video` : `music starts ${amount} into the video`;
}

export function SyncBar({ store, transport }) {
  const moved = store.bounceMovedSeconds;
  const automaticNs = store.automaticStartNs;
  const close = save => { transport.pause(); store.closeSync(save); };

  return html`
    <header class="editor-header sync-header">
      <div class="song-title">
        <strong>${store.project.song.name}</strong>
        <span class="details">Sync · ${store.project.bounce.file_name}</span>
      </div>
      <div class="sync-nudges" role="group" aria-label="Move the audio">
        ${NUDGES.slice(0, 2).map(nudge => html`
          <button class="button small" onClick=${() => store.moveBounceBy(nudge.seconds)}
                  title=${`Audio earlier (${nudge.key})`}><${Icon} name=${nudge.icon} size=${16} />${nudge.label}</button>`)}
        <div class="sync-readout" aria-live="polite">
          ${moved
            ? html`<strong class="lcd-text moved">${signedSeconds(moved)}<span class="unit">s</span></strong>`
            : html`<strong>not moved</strong>`}
          <small>${placementText(store)}</small>
        </div>
        ${NUDGES.slice(2).map(nudge => html`
          <button class="button small" onClick=${() => store.moveBounceBy(nudge.seconds)}
                  title=${`Audio later (${nudge.key})`}>${nudge.label}<${Icon} name=${nudge.icon} size=${16} /></button>`)}
      </div>
      <div class="header-actions">
        ${automaticNs !== store.bounceStartNs && store.project.bounce.sync.source === "automatic" && html`
          <button class="button" onClick=${() => store.setBounceStartNs(automaticNs)}
                  title="Put the audio where the hub aligned it">Automatic</button>`}
        <button class="button" disabled=${!moved} onClick=${() => store.setBounceStartNs(store.syncStartNs)}
                title="Undo the moves: back to where Sync opened"><${Icon} name="reset" size=${16} />Reset</button>
        <button class="button" onClick=${() => close(false)}
                title="Leave without changing anything">Cancel</button>
        <button class="button signal" onClick=${() => close(true)}
                title="Keep the audio here"><${Icon} name="check" size=${16} />Save</button>
      </div>
    </header>`;
}
