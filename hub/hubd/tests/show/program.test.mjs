import test from "node:test";
import assert from "node:assert/strict";
import { camerasNeeded, changesPicture, programAt } from "../../static/show/js/program.js";
import { HubClock } from "../../static/show/js/hub-clock.js";

const state = { program: "cam1", next: { camera: "cam2", at: 100 } };

test("the change happens at its moment, whether or not the hub has said so again", () => {
  assert.equal(programAt(state, 99.9), "cam1");
  assert.equal(programAt(state, 100), "cam2");
  assert.equal(programAt({ program: "cam1", next: null }, 500), "cam1");
});

test("one camera most of the time, the next one shortly before its turn", () => {
  assert.deepEqual([...camerasNeeded(state, 90, ["cam1", null])], ["cam1"]);
  assert.deepEqual([...camerasNeeded(state, 97, ["cam1", null])], ["cam1", "cam2"]);
});

test("the old camera stays until the new one is painted", () => {
  assert.deepEqual([...camerasNeeded(state, 101, ["cam1", null])], ["cam2", "cam1"]);
  assert.deepEqual([...camerasNeeded({ program: "cam2", next: null }, 102, ["cam2", null])], ["cam2"]);
});

test("nothing on: no cameras", () => assert.equal(camerasNeeded({ program: null, next: null }, 5, []).size, 0));

test("the hub's clock: a slow answer doesn't move it", () => {
  const clock = new HubClock();
  assert.equal(clock.time(1), null);
  clock.heard(1000, 10);        // arrived at once
  clock.heard(1005, 15.8);      // took 0.8 s
  assert.equal(clock.time(20), 1010);
});

test("no look: the video is shown as it is", () => {
  assert.equal(changesPicture({ filter: {}, strength: 1, effects: {} }), false);
  assert.equal(changesPicture({ filter: { contrast: 1.2 }, strength: 0, effects: { grain: 0 } }), false);
  assert.equal(changesPicture({ filter: { contrast: 1.2 }, strength: 0.5, effects: {} }), true);
  assert.equal(changesPicture({ filter: {}, strength: 1, effects: { grain: 0.3 } }), true);
});
