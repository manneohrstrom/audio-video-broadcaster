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

test("each window runs what it draws, and the other's too while that one is covered", () => {
  const ran = [];
  const popup = fakeWindow();
  let videoIn = globalThis;
  everyFrame(() => ran.push("timeline"));
  everyFrame(() => ran.push("video"), () => videoIn);
  const after = (ms, source) => { ran.length = 0; now += ms; source.frame(); return ran.join(" "); };
  assert.equal(after(16, main), "timeline video");                // one window: everything
  const stop = alsoDriveFrom(popup);
  videoIn = popup;
  after(8, popup);
  assert.equal(after(8, main), "timeline");
  assert.equal(after(8, popup), "video");
  after(200, main);                                               // the video's window is covered
  assert.equal(after(16, main), "timeline video");
  after(200, popup);                                              // the editor is covered
  assert.equal(after(16, popup), "timeline video");
  stop();                                                         // closed: back in the editor
  videoIn = null;
  assert.equal(after(16, popup), "");
  assert.equal(after(16, main), "timeline video");
});
