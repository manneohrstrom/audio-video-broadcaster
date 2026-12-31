import test from "node:test";
import assert from "node:assert/strict";
import { EditorStore } from "../../static/editor/js/editor-store.js";
import { stateOf } from "../../static/editor/js/edit-state.js";

const SECOND = 1_000_000_000;
const project = (edit = {}, more = {}) => ({
  take_id: "20261207-190653", song: { id: "track-1", name: "Track 1" }, version: 1, range_ns: [0, 100 * SECOND],
  cameras: ["cam1", "cam2"].map(id => ({ id, label: id, first_frame_ns: 0, last_frame_ns: 100 * SECOND, file_zero_ns: 0, rough_sections_ns: [] })),
  bounce: { start_ns: 0, automatic_start_ns: 0, duration_s: 100, sync: {} },
  edit: { cuts: [{ at_ns: 0, camera: "cam1", by: "user" }, { at_ns: 50 * SECOND, camera: "cam2", by: "user" }], saved_at: 1, ...edit }, ...more });

/** A store whose saves are kept in `sent`. */
function open(edit, more) {
  const sent = [];
  globalThis.fetch = async (url, options) => {
    sent.push(JSON.parse(options.body));
    return { ok: true, json: async () => ({ saved_at: 1 + sent.length, song_version: 1 }) };
  };
  const store = new EditorStore(project(edit, more));
  store.looks = { filters: [], effects: [{ id: "grain", default_strength: 0.5 }] };
  store.setTimelineWidth(1000);
  return { store, sent };
}
const stop = store => { clearTimeout(store.saveTimer); clearTimeout(store.toastTimer); };

const CHANGES = {
  "audio position": s => { s.openSync(); s.moveBounceBy(10); s.closeSync(true); },
  "camera": s => s.chooseCameraForStretch(s.cameras[1], 10, 20),
  "camera move": s => s.setShotMove(0, { kind: "in", amount: 0.5 }),
  "removed cut": s => { s.selectedCutIndex = 1; s.removeSelectedCut(); },
  "smart cut": s => s.applyAiRun({ id: "20261231-100000", range_ns: [0, 100 * SECOND], cuts: [{ at_ns: 0, camera: "cam2" }] }),
  "filter": s => s.tapFilter("noir"),
  "filter strength": s => s.setStrength("filter", 0.4),
  "effect": s => s.tapEffect("grain"),
  "adjustment": s => s.setAdjustment("contrast", 0.3),
  "thumbnail": s => s.setThumbnail({ atSeconds: 12 }),
  "YouTube channel": s => s.setYouTubeChannel("yonks"),
  "border colour": s => s.setBrandingColour("#ff0000"),
  "border and logo": s => s.setBranding(true),
  "title": s => s.setTitle({ text: "Another" }),
  "video start": s => s.setInPoint(5),
  "video end": s => s.setOutPoint(25),
  "story start": s => s.setStoryIn(7),
  "story end": s => s.setStoryOut(17),
  "story framing": s => s.setFraming("cam1", 0.2),
  "story cut": s => { s.setStoryOut(80); s.setStoryDissolve(1, false); },
  "dissolve": s => s.setDissolve(0.6),
};

test("undo and redo cover every change to the edit", () => {
  for (const [label, change] of Object.entries(CHANGES)) {
    const { store } = open();
    const before = stateOf(store);
    change(store);
    const after = stateOf(store);
    assert.notDeepEqual(after, before, label);
    assert.equal(store.history.undoLabel, label);
    while (store.history.canUndo) store.undo();
    assert.deepEqual(stateOf(store), before, `undo ${label}`);
    while (store.history.canRedo) store.redo();
    assert.deepEqual(stateOf(store), after, `redo ${label}`);
    stop(store);
  }
});

test("every part of the edit has a change above, so none is left out of undo", () => {
  const touched = new Set();
  for (const change of Object.values(CHANGES)) {
    const { store } = open();
    const before = stateOf(store);
    change(store);
    for (const [key, value] of Object.entries(stateOf(store))) if (JSON.stringify(value) !== JSON.stringify(before[key])) touched.add(key);
    stop(store);
  }
  assert.deepEqual([...touched].sort(), Object.keys(stateOf(open().store)).sort());
});

test("a change that changes nothing is no step to undo", () => {
  const { store } = open();
  store.setInPoint(0);
  store.setBranding(false);
  assert.equal(store.history.canUndo, false);
  assert.equal(store.saveState, "saved");
});

test("saves go one after the other, each telling which state it came from", async () => {
  const { store, sent } = open();
  store.setInPoint(5);
  store.saveNow();
  store.setOutPoint(25);
  await store.saveNow();
  assert.deepEqual(sent.map(edit => [edit.based_on, edit.trim_ns]), [[1, [5 * SECOND, 100 * SECOND]], [2, [5 * SECOND, 25 * SECOND]]]);
  assert.equal(store.saveState, "saved");
  stop(store);
});

test("an older state can be looked at, not changed or saved, and left again", async () => {
  const { store, sent } = open();
  store.setTitle({ text: "Today" });
  await store.saveNow();
  const today = stateOf(store);
  const older = project({ trim_ns: [10 * SECOND, 30 * SECOND], look: { filter: "noir" } }, { checkpoint: { id: "20261231-100000" } });
  assert.equal(store.view(older), true);
  assert.deepEqual([store.inSeconds, store.look.filter], [10, "noir"]);
  store.setInPoint(12);
  store.chooseCameraForStretch(store.cameras[1], 1, 5);
  await store.saveNow();
  assert.equal(store.inSeconds, 10);
  assert.equal(sent.length, 1);
  assert.equal(store.stopViewing(), true);
  assert.deepEqual(stateOf(store), today);
  assert.equal(store.view({ ...older, version: 2 }), false);        // another bounce: a page of its own
  stop(store);
});

test("restoring can be undone", async () => {
  const { store, sent } = open();
  const today = stateOf(store);
  store.view(project({ trim_ns: [10 * SECOND, 30 * SECOND] }, { checkpoint: { id: "20261231-100000" } }));
  store.restored(77);
  assert.equal(store.inSeconds, 10);
  store.undo();
  assert.deepEqual(stateOf(store), today);
  await store.saveNow();
  assert.equal(sent[0].based_on, 77);
  stop(store);
});
