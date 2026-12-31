// When a take can be edited (static/hub/js/takes.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

// The browser finds these through the page's import map (static/hub/index.html).
const VENDORED = { preact: "preact.module.js", "preact/hooks": "hooks.module.js", htm: "htm.module.js" };
const shared = new URL("../../static/shared/", import.meta.url);
registerHooks({ resolve: (name, context, next) => next(VENDORED[name] ? new URL("vendor/" + VENDORED[name], shared).href
  : name.startsWith("shared/") ? new URL("js/" + name.slice("shared/".length), shared).href : name, context) });
const { readyForEdits } = await import("../../static/hub/js/takes.js");

const WRITTEN = { done: ["pulled", "written"] };
const recorded = { cameras: { cam1: {}, "phone-a": { phone: true, uploading: true } } };

test("a new edit waits until every recording that can still come is on the drive", () => {
  assert.equal(readyForEdits({ recorded: { cameras: { cam1: {} } } }), false);                    // only on the cameras
  assert.equal(readyForEdits({ cam1: WRITTEN, cam2: { done: ["pulled"], step: "checked" } }), false);
  assert.equal(readyForEdits({ cam1: WRITTEN, cam2: { done: [], error: "offline" } }), false);    // tried again later
  assert.equal(readyForEdits({ cam1: WRITTEN, recorded }), false);                                // a phone is still sending
  assert.equal(readyForEdits({ cam1: WRITTEN, cam2: WRITTEN, complete: true }), true);
});

test("a recording that won't come doesn't hold the take up, unless there is nothing else", () => {
  const phone = state => ({ cameras: { cam1: {}, "phone-a": { phone: true, ...state } } });
  assert.equal(readyForEdits({ cam1: WRITTEN, cam2: { done: ["pulled"], gave_up: true } }), true);
  assert.equal(readyForEdits({ cam1: WRITTEN, recorded: phone({ uploading: true, stuck: true }) }), true);
  assert.equal(readyForEdits({ cam1: WRITTEN, recorded: phone({ lost: true }) }), true);
  assert.equal(readyForEdits({ cam1: { done: [], gave_up: true } }), false);
});
