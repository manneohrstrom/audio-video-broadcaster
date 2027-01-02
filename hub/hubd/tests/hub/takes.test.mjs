// When a take can be edited (static/hub/js/takes.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

// The browser finds these through the page's import map (static/hub/index.html).
const VENDORED = { preact: "preact.module.js", "preact/hooks": "hooks.module.js", htm: "htm.module.js" };
const shared = new URL("../../static/shared/", import.meta.url);
registerHooks({ resolve: (name, context, next) => next(VENDORED[name] ? new URL("vendor/" + VENDORED[name], shared).href
  : name.startsWith("shared/") ? new URL("js/" + name.slice("shared/".length), shared).href : name, context) });
const { readyForEdits, whereItIs } = await import("../../static/hub/js/takes.js");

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

test("where a take's video is: every recording counted once", () => {
  const at = (cameras, hub, drive, unknown = false) => ({ cameras, hub, drive, unknown });
  const cameras = { cam1: { bytes: 400 }, cam2: { bytes: 400 }, "phone-a": { phone: true, uploading: true, sent: 25, hub_bytes: 200, phone_bytes: 600 } };
  assert.deepEqual(whereItIs({ recorded: { cameras } }), at(1400, 200, 0));                          // just stopped
  assert.deepEqual(whereItIs({ recorded: { cameras }, cam1: { done: ["pulled", "written"], src_bytes: 400, mov_bytes: 399 },
                               cam2: { done: [], step: "pulled", progress: 0.25, src_bytes: 400 } }), at(900, 300, 399));
  const sent = { cam1: { bytes: 400 }, "phone-a": { phone: true, uploading: false, bytes: 800 } };
  assert.deepEqual(whereItIs({ recorded: { cameras: sent }, cam1: { done: ["pulled"], src_bytes: 400 },
                               "phone-a": { done: [], src_bytes: null } }), at(0, 1200, 0));           // not joined yet, but here
  assert.deepEqual(whereItIs({ cam1: { ...WRITTEN, mov_bytes: 399 }, "phone-a": { ...WRITTEN, mov_bytes: 799 } }), at(0, 0, 1198));
});

test("a phone that hasn't told its size, and one that lost its recording", () => {
  const phone = more => ({ recorded: { cameras: { "phone-a": { phone: true, uploading: true, hub_bytes: 50, phone_bytes: null, ...more } } } });
  assert.deepEqual(whereItIs(phone()), { cameras: 0, hub: 50, drive: 0, unknown: true });
  assert.deepEqual(whereItIs(phone({ lost: true, phone_bytes: 70 })), { cameras: 0, hub: 50, drive: 0, unknown: false });
});
