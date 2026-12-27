// Copy text to the clipboard. The hub's pages aren't secure pages (no HTTPS), so the
// clipboard API may be missing: then the older "select and copy" way.

/** @param {string} text  @returns {Promise<void>} rejects when the browser refuses */
export function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  const field = document.createElement("textarea");
  field.value = text;
  field.style.position = "fixed";
  field.style.opacity = "0";
  document.body.append(field);
  field.select();
  const done = document.execCommand("copy");
  field.remove();
  return done ? Promise.resolve() : Promise.reject(new Error("the browser refused to copy"));
}
