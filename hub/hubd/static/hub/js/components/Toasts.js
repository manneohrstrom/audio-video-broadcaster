// Toasts: messages floating over the bottom of the page, so that nothing moves (notices.js).
import { useEffect } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { readingTimeMs } from "../notices.js";

export function Toasts({ notices, onClose }) {
  return html`<div class="toasts" role="status">
    ${notices.map(notice => html`<${Toast} key=${notice.id} notice=${notice} onClose=${onClose} />`)}
  </div>`;
}

function Toast({ notice, onClose }) {
  const { id, text, stays, warning } = notice;
  useEffect(() => {
    if (stays) return undefined;
    const timer = setTimeout(() => onClose(id), readingTimeMs(text));
    return () => clearTimeout(timer);
  }, [id]);
  return html`<div class=${"toast" + (warning ? " warning" : stays ? " problem" : "")}>
    <p>${text}</p>
    <button class="toast-close" aria-label="Close this message" title="Close" onClick=${() => onClose(id)}><${Icon} name="close" size=${16} /></button>
  </div>`;
}
