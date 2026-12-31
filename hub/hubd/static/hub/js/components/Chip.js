// The archive's small parts: a download key, and an audio file's copy to the drive.
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { Chip } from "shared/chip.js";

/** An audio file's copy to the STUDIO drive. It goes at once and takes seconds, so it's only
 * mentioned while it runs, or when it can't be made (user, 2026-12-31). */
export function DriveChip({ take, onDrive, activity }) {
  if (onDrive || !activity) return null;
  if (activity.kind === "audio" && activity.take === take) return html`<${Chip} state="running" name="Write to drive" />`;
  return activity.audioError ? html`<${Chip} state="error" name="Not on the drive yet" title=${activity.audioError} />` : null;
}

/** A download key: the file itself (same origin, so the browser keeps the given name). */
export function Download({ href, name, what, disabled, tip }) {
  if (disabled) return html`<span class="key small off download" title=${tip}><${Icon} name="download" size=${14} /></span>`;
  return html`<a class="key small download" href=${href} download=${name} title=${"Download " + what}
                 aria-label=${"Download " + what}><${Icon} name="download" size=${14} /></a>`;
}
