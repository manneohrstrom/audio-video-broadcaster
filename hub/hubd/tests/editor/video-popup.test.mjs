import test from "node:test";
import assert from "node:assert/strict";
import { windowFeatures } from "../../static/editor/js/video-popup.js";

test("the video's window opens where it was, or at the default size", () => {
  assert.equal(windowFeatures({ left: -1920, top: 40, width: 1600, height: 900 }), "popup,width=1600,height=900,left=-1920,top=40");
  for (const nothing of [null, {}, { left: 0, top: 0, width: 0, height: 0 }, { left: null, top: 0, width: 800, height: 600 }]) {
    assert.equal(windowFeatures(nothing), "popup,width=1280,height=720");
  }
});
