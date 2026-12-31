import test from "node:test";
import assert from "node:assert/strict";
import { pickMoment } from "../../static/hub/js/moments.js";

test("a moment is never from the camera before, when there is another", () => {
  for (let i = 0; i < 50; i++) assert.equal(pickMoment(["cam1", "cam2"], "cam1").camera, "cam2");
  assert.equal(pickMoment(["cam1"], "cam1").camera, "cam1");
  assert.equal(pickMoment([], null), null);
});

test("a moment is inside the take, not at its ends", () => {
  assert.equal(pickMoment(["cam1"], null, () => 0).share, 0.1);
  assert.ok(pickMoment(["cam1"], null, () => 0.999999).share <= 0.9);
});
