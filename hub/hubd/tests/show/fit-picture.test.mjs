import test from "node:test";
import assert from "node:assert/strict";
import { placeOf, upright } from "../../static/show/js/fit-picture.js";

const TV = { width: 1920, height: 1080 }, PHONE = { width: 1080, height: 1920 };

test("portrait format: the middle of a camera, and all of a phone held upright", () => {
  const ours = upright(TV), [x, y, width, height] = placeOf(TV, ours, true);
  assert.deepEqual(ours, { width: 1080, height: 1920 });
  assert.ok(y === 0 && height === 1920 && Math.abs(width / height - 16 / 9) < 1e-9);
  assert.ok(Math.abs(x + width / 2 - 540) < 1e-9);
  assert.deepEqual(placeOf(PHONE, ours, true), [0, 0, 1080, 1920]);
});

test("landscape: a phone held upright is whole, black around it", () => {
  assert.deepEqual(placeOf(TV, TV, false), [0, 0, 1920, 1080]);
  assert.deepEqual(placeOf(PHONE, TV, false), [656.25, 0, 607.5, 1080]);
});
