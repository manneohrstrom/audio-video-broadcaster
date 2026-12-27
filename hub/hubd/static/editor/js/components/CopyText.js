// A block of text to look at and copy (prompts, answers, schemas), for trying the smart cut
// by hand elsewhere.
import { useState } from "preact/hooks";
import { copyText } from "shared/copy-text.js";
import { html } from "./html.js";

/** title: what it is; text: a string, or anything (shown as indented JSON). */
export function CopyText({ title, text, open = false }) {
  const [state, setState] = useState("");
  const shown = typeof text === "string" ? text : JSON.stringify(text, null, 2);
  const onCopy = event => {
    event.preventDefault();
    copyText(shown).then(() => setState("copied"), error => setState(error.message));
    setTimeout(() => setState(""), 2000);
  };
  return html`
    <details class="copy-text" open=${open}>
      <summary><span>${title}</span><small>${shown.length.toLocaleString()} characters</small>
        <button class="button quiet" onClick=${onCopy}>${state || "copy"}</button></summary>
      <pre class="ai-preview">${shown}</pre>
    </details>`;
}
