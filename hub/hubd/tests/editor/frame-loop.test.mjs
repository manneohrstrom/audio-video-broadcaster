import test from "node:test";
import assert from "node:assert/strict";

/** A window whose frames come when the test says so. */
function fakeWindow() {
  const asked = [];
  return { requestAnimationFrame: callback => asked.push(callback), frame() { for (const callback of asked.splice(0)) callback(0); } };
}
const main = fakeWindow();
globalThis.requestAnimationFrame = main.requestAnimationFrame;
let now = 0;
performance.now = () => now;
const { everyFrame, alsoDriveFrom } = await import("../../static/editor/js/frame-loop.js");

test("the video's own window keeps the loop going, without running it twice a frame", () => {
  let runs = 0;
  everyFrame(() => { runs++; });
  now = 16; main.frame();
  assert.equal(runs, 1);
  const popup = fakeWindow(), stop = alsoDriveFrom(popup);
  now = 32; main.frame(); now = 34; popup.frame();                // the same refresh
  assert.equal(runs, 2);
  now = 48; popup.frame(); now = 64; popup.frame();               // the editor is covered: no frames there
  assert.equal(runs, 4);
  stop();
  now = 80; popup.frame();
  assert.equal(runs, 4);
  now = 96; main.frame();
  assert.equal(runs, 5);
});
