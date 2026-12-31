// The audio's position as part of the edit: hub/hubd/static/editor/js/audio-position.js and the store.
import test from "node:test";
import assert from "node:assert/strict";
import { songRangeNs, withAudioAt } from "../../static/editor/js/audio-position.js";
import { EditorStore } from "../../static/editor/js/editor-store.js";

const S = 1e9, T = 1000 * S;                          // small numbers: exact in JS
const camera = (id, kind, first, last) => ({ id, kind, label: id, first_frame_ns: T + first * S, last_frame_ns: T + last * S,
  file_zero_ns: T + first * S, rough_sections_ns: [], holes_ns: [] });
const cameras = [camera("cam1", "pi", 0, 100), camera("cam2", "pi", 0, 100), camera("phone", "phone", -20, 130)];

function project(more = {}) {
  return {
    take_id: "t", song: { id: "s", name: "Song" }, version: 1, cameras, range_ns: [T, T + 60 * S],
    bounce: { start_ns: T - 5 * S, automatic_start_ns: T - 5 * S, duration_s: 65, sync: { source: "automatic" }, aligning: false },
    edit: { cuts: [{ at_ns: 0, camera: "cam1" }, { at_ns: 10 * S, camera: "cam2" }, { at_ns: 30 * S, camera: "cam1" }],
            trim_ns: [5 * S, 50 * S], bounce_start_ns: null, aligned_by_hand: false }, ...more };
}

function open(more) {
  const store = new EditorStore(project(more));
  store.scheduleSave = () => { store.saves_asked = (store.saves_asked || 0) + 1; };
  store.setTimelineWidth(1000);
  return store;
}
const videoSeconds = (store, songSeconds) => (store.hubNsAt(songSeconds) - T) / S;
const cutsOnTheVideo = store => store.cuts.map(cut => [videoSeconds(store, cut.atSeconds), cut.cameraId]);

test("the range is where the audio and the Pi cameras overlap", () => {
  assert.deepEqual(songRangeNs(T - 5 * S, 65, cameras), [T, T + 60 * S]);
  assert.deepEqual(songRangeNs(T + 20 * S, 200, cameras), [T + 20 * S, T + 100 * S]);
  assert.equal(songRangeNs(T + 200 * S, 65, cameras), null);
});

test("saving Sync moves the audio, keeps the cuts on the same pictures, and is undone like a cut", () => {
  const store = open();
  store.playheadSeconds = 12;
  store.setStep("video");
  store.openSync();
  assert.equal(store.songSeconds, 100);
  assert.deepEqual(store.cuts.map(cut => cut.cameraId), ["cam2"]);      // the camera that was on
  assert.equal(store.playheadSeconds, 12);
  store.undo();                                                          // nothing to undo in here
  store.moveBounceBy(25);                                                // now starts 20 s into the video
  store.closeSync(true);
  assert.equal(store.step, "video");
  assert.equal(store.songSeconds, 65);
  assert.deepEqual(cutsOnTheVideo(store), [[20, "cam2"], [30, "cam1"]]);
  assert.deepEqual([store.inSeconds, store.outSeconds], [0, 30]);        // 20..50 s of the video
  assert.equal(videoSeconds(store, store.playheadSeconds), 20);
  assert.equal(store.saves_asked, 1);
  assert.equal(store.history.undoLabel, "audio position");
  store.undo();
  assert.deepEqual(cutsOnTheVideo(store), [[0, "cam1"], [10, "cam2"], [30, "cam1"]]);
  assert.deepEqual([store.bounceStartNs, store.songSeconds, store.hasOwnPosition], [T - 5 * S, 60, false]);
  store.redo();
  assert.deepEqual([store.bounceStartNs, store.songSeconds, store.alignedByHand], [T + 20 * S, 65, true]);
});

test("Cancel changes nothing; audio that would miss the video isn't saved", () => {
  const store = open();
  const before = JSON.stringify([store.cuts, store.bounceStartNs, store.songSeconds]);
  store.openSync();
  store.moveBounceBy(500);
  store.closeSync(true);
  assert.equal(store.syncMode, true);
  store.closeSync(false);
  assert.equal(JSON.stringify([store.cuts, store.bounceStartNs, store.songSeconds]), before);
  assert.equal(store.history.canUndo, false);
});

test("Save without moving it says it's right where it is", () => {
  const store = open();
  store.openSync();
  store.closeSync(true);
  assert.deepEqual([store.bounceStartNs, store.alignedByHand, store.hasOwnPosition], [T - 5 * S, true, true]);
});

test("the hub's alignment arrives: everything follows, unless the edit has its own place", () => {
  const bounce = { automatic_start_ns: T + 10 * S, sync: { source: "automatic" } };
  const store = open();
  store.changeCuts("camera", store.cuts.slice(0, 2));
  store.audioAligned(bounce);
  assert.equal(store.bounceStartNs, T + 10 * S);
  assert.deepEqual(cutsOnTheVideo(store), [[10, "cam2"]]);
  store.undo();
  assert.equal(store.bounceStartNs, T + 10 * S);                         // the older states moved too
  const own = open({ edit: { ...project().edit, bounce_start_ns: T - 5 * S } });
  own.audioAligned(bounce);
  assert.equal(own.bounceStartNs, T - 5 * S);
});

test("a checkpoint shows with its own audio position, and today's comes back", () => {
  const store = open();
  const older = project({ range_ns: [T + 10 * S, T + 75 * S], checkpoint: { id: "x" } });
  older.bounce = { ...older.bounce, start_ns: T + 10 * S };
  assert.equal(store.view(older), true);
  assert.deepEqual([store.bounceStartNs, store.songSeconds], [T + 10 * S, 65]);
  store.openSync();
  assert.equal(store.syncMode, false);                                   // an older state is only looked at
  store.stopViewing();
  assert.deepEqual([store.bounceStartNs, store.songSeconds], [T - 5 * S, 60]);
  assert.equal(store.view({ ...older, version: 2 }), false);             // other audio: opened anew
});

test("the story and the thumbnail stay on their pictures", () => {
  const { cuts, ...rest } = open();
  const state = { ...rest, cuts, storyRange: [10, 40], thumbnail: { atSeconds: 8, darken: 0.3 } };
  const moved = withAudioAt(state, T + 5 * S, 65, cameras);
  assert.deepEqual([moved.storyRange, moved.thumbnail.atSeconds], [[5, 35], 3]);
  assert.equal(withAudioAt(state, T + 9 * S, 65, cameras).thumbnail, null);
});
