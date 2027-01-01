import test from "node:test";
import assert from "node:assert/strict";
import { cameraBehind, camerasNeeded, changesPicture, programAt } from "../../static/show/js/program.js";
import { deviceName, drawsWithoutVideos } from "../../static/show/js/device.js";
import { measure } from "../../static/show/js/report.js";
import { HubClock } from "../../static/show/js/hub-clock.js";

const state = { program: "cam1", next: { camera: "cam2", at: 100 } };

test("the change happens at its moment, whether or not the hub has said so again", () => {
  assert.equal(programAt(state, 99.9), "cam1");
  assert.equal(programAt(state, 100), "cam2");
  assert.equal(programAt({ program: "cam1", next: null }, 500), "cam1");
});

test("one camera most of the time, the next one shortly before its turn", () => {
  assert.deepEqual([...camerasNeeded(state, 90, "cam1", ["cam1", null])], ["cam1"]);
  assert.deepEqual([...camerasNeeded(state, 98.9, "cam1", ["cam1", null])], ["cam1", "cam2"]);
});

test("the old camera stays until the new one is painted", () => {
  assert.deepEqual([...camerasNeeded(state, 101, "cam1", ["cam1", null])], ["cam2", "cam1"]);
  assert.deepEqual([...camerasNeeded({ program: "cam2", next: null }, 102, "cam2", ["cam2", null])], ["cam2"]);
});

test("nothing on: no cameras", () => assert.equal(camerasNeeded({ program: null, next: null }, 5, null, []).size, 0));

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

test("a screen whose turn comes later keeps its camera until then, also when the hub has moved on", () => {
  const before = { ...state, since: 50, delay: 2.4 }, after = { program: "cam2", since: 100, next: null, delay: 2.4 };
  assert.equal(programAt(before, 102.3, "cam1"), "cam1");
  assert.equal(programAt(after, 102.3, "cam1"), "cam1");
  assert.equal(programAt(before, 102.4, "cam1"), "cam2");
  assert.equal(programAt(after, 102.4, "cam1"), "cam2");
  assert.deepEqual([...camerasNeeded(after, 101, "cam1", ["cam1", null])], ["cam1"]);           // one stream while it waits
  assert.deepEqual([...camerasNeeded(after, 101.3, "cam1", ["cam1", null])], ["cam1", "cam2"]);
  assert.equal(programAt(after, 100.5, null), "cam2");                                          // just opened: at once
  assert.equal(programAt({ program: null, since: 100, next: null, delay: 2.4 }, 101, "cam1"), null);   // LIVE ended
});

test("what a screen reports: rates of the connection it shows, traffic of all", () => {
  const connection = {}, stats = (at, bytes, received, decoded, dropped, packets, lost) => ({ connection, at, bytes, received, decoded, dropped, packets, lost });
  const before = { at: 0, camera: "cam1", painted: 100, streams: [{ id: "cam1", stats: stats(0, 0, 0, 0, 0, 0, 0) }] };
  const now = { at: 2000, camera: "cam1", painted: 136, streams: [{ id: "cam1", stats: stats(2000, 1250000, 60, 58, 2, 950, 50) }, { id: "cam2", stats: stats(2000, 9e9, 1, 1, 0, 1, 0) }] };
  assert.deepEqual(measure(before, now), { camera: "cam1", mbps: 5, sent_fps: 30, shown_fps: 18, lost_percent: 5, height: null });
  assert.equal(measure({ ...before, painted: null }, { ...now, painted: null }).shown_fps, 28);     // no look: the video itself
  assert.equal(measure(null, now).mbps, 0);
});

test("devices by name", () => {
  assert.equal(deviceName("Mozilla/5.0 (Linux; Android 9; AFTSSS) AppleWebKit/537.36 Silk/138.22.4 like Chrome/138 Safari/537.36"), "Fire TV");
  assert.equal(deviceName("Mozilla/5.0 (SMART-TV; LINUX; Tizen 8.0) AppleWebKit/537.36"), "Samsung TV");
  assert.equal(deviceName("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"), "Mac");
  assert.equal(deviceName(""), "screen");
});

test("how a device draws a look: as it was found to work", () => {
  const chrome = "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36";
  assert.equal(drawsWithoutVideos("Mozilla/5.0 (Linux; Android 9; AFTSSS) Silk/138.1 like Chrome/138.0 Safari/537.36"), true);
  assert.equal(drawsWithoutVideos(`Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) ${chrome}`), true);
  assert.equal(drawsWithoutVideos("Mozilla/5.0 (SMART-TV; Linux; Tizen 9.0) AppleWebKit/537.36 SamsungBrowser/8.0 Chrome/120.0.6099.5 TV Safari/537.36"), false);
  assert.equal(drawsWithoutVideos("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15"), false);    // not tried
  assert.equal(drawsWithoutVideos(`Mozilla/5.0 (Linux; Android 10; K) ${chrome}`), false);
});

test("the colour key's second camera: the hub's, or the one just left when the screen is ahead", () => {
  const look = { effects: { key: 0.3 } }, before = { look, program: "cam2", behind: "cam1", next: { camera: "cam3", at: 100 } };
  assert.equal(cameraBehind(before, "cam2", null), "cam1");
  assert.equal(cameraBehind(before, "cam3", "cam1"), "cam2");                 // it has changed, the hub hasn't said so yet
  const after = { look, program: "cam3", behind: "cam2", next: null };
  assert.equal(cameraBehind(after, "cam3", "cam2"), "cam2");
  assert.equal(cameraBehind(after, "cam2", "cam1"), "cam1");                  // it waits for its turn
  assert.equal(cameraBehind({ ...after, behind: null }, "cam3", "cam2"), null);      // one camera left
  assert.equal(cameraBehind({ ...after, look: { effects: {} } }, "cam3", "cam2"), null);
  assert.equal(cameraBehind(after, null, null), null);
});
