// The one way to show progress, on the hub page and in the editor (user, 2026-12-31): a step as
// a chip, still to come, running (spinner, and % with a bar when it's known), done or failed.
// Phones sending their recordings have their own bar (hub/js/components/Sending.js).
import { html } from "shared/html.js";

/** state: "running", "done", "error", or none for a step still to come. extra: text after it. */
export function Chip({ state, name, percent, paused, extra, title }) {
  if (state === "done") return html`<span class="chip done" title=${title}>✓ ${name}</span>`;
  if (state === "error") return html`<span class="chip error" title=${title}>✗ ${name}</span>`;
  if (state === "running") {
    return html`<span class="chip running" title=${title}>${paused ? "⏸" : html`<span class="spinner"></span>`} ${name}
      ${percent != null && html` ${percent}% <span class="meter"><i style=${{ width: percent + "%" }}></i></span>`}<span class="chip-extra">${extra || ""}</span>${paused ? " · paused" : ""}</span>`;
  }
  return html`<span class="chip" title=${title}>○ ${name}${extra || ""}</span>`;
}

/** A finished video's upload to YouTube. upload: hubd's youtube_upload(); error: why it couldn't start. */
export function YouTubeChip({ upload, channel, error }) {
  const where = (upload && upload.channel) || channel;
  const name = where ? `YouTube · ${where}` : "YouTube";
  if (error) return html`<${Chip} state="error" name=${name} title=${error} />`;
  if (!upload) return html`<${Chip} name=${name} />`;
  const progress = upload.progress || 0;
  switch (upload.status) {
    case "done": return html`<${Chip} state="done" name=${name} />`;
    case "error": return html`<${Chip} state="error" name=${name} title=${upload.error || ""} />`;
    case "uploading": return html`<${Chip} state="running" name=${name} percent=${Math.round(progress * 100)} extra=${progress >= 1 && upload.note ? ` · ${upload.note}` : ""} />`;
    case "paused": return html`<${Chip} state="running" name=${name} paused=${true} />`;
    case "retrying": case "waiting":
      return html`<${Chip} state="running" name=${name} extra=${` · ${upload.note || "trying again soon"}`} />`;
    default: return html`<${Chip} name=${name} extra=" · waiting to upload" />`;
  }
}
