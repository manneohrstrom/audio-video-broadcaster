// When a Pi's light is red (static/hub/js, isRecording).
import { test } from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

// The browser finds these through the page's import map (static/hub/index.html).
const VENDORED = { preact: "preact.module.js", "preact/hooks": "hooks.module.js", htm: "htm.module.js" };
const shared = new URL("../../static/shared/", import.meta.url);
registerHooks({ resolve: (name, context, next) => next(VENDORED[name] ? new URL("vendor/" + VENDORED[name], shared).href
  : name.startsWith("shared/") ? new URL("js/" + name.slice("shared/".length), shared).href : name, context) });
const { isRecording } = await import("../../static/hub/js/format.js");

test("a Pi records in a take, and in LIVE that is saved", () => {
  const pi = (mode, take, online = true) => ({ online, status: { mode, take } });
  assert.equal(isRecording(pi("recording", { on_air: false })), true);
  assert.equal(isRecording(pi("live", { on_air: true })), true);
  assert.equal(isRecording(pi("live", null)), false);
  assert.equal(isRecording(pi("idle", null)), false);
  assert.equal(isRecording(pi("live", { on_air: true }, false)), false);      // offline: its last status is old
  assert.equal(isRecording({ online: true, status: null }), false);
});
