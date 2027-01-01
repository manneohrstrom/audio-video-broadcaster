import test from "node:test";
import assert from "node:assert/strict";
import { feedName, screenName, withChoice } from "../../static/hub/js/show/with-choice.js";
import { moved } from "../../static/hub/js/show/moved.js";
import { feedInAddress, freeId } from "../../static/show/js/screen-id.js";
import { camerasNeeded } from "../../static/show/js/program.js";

const state = { feeds: [{ number: 1, auto: true }, { number: 2, auto: true }], screens: [{ id: "a", feed: 1 }, { id: "b", feed: 1 }] };

test("a choice shows at once: for one feed or for a screen", () => {
  assert.deepEqual(withChoice(state, { feed: 2, camera: "cam3" }).feeds, [{ number: 1, auto: true }, { number: 2, auto: false, camera: "cam3" }]);
  assert.deepEqual(withChoice(state, { screen: "b", feed: 2 }).screens, [{ id: "a", feed: 1 }, { id: "b", feed: 2 }]);
  assert.equal(state.feeds[1].auto, true);
});

test("a window keeps its screen's id, and another window of the same browser gets another", () => {
  assert.equal(freeId("b", ["a", "b"], new Set()), "b");            // reloaded
  assert.equal(freeId(null, ["a", "b"], new Set()), "a");           // opened again after it was closed
  assert.equal(freeId(null, ["a", "b"], new Set(["a"])), "b");      // the second window
  assert.equal(freeId("a", ["a"], new Set(["a"])), "");             // a copied tab: a new screen
});

test("the address can say which feed a new screen starts on", () => {
  assert.deepEqual(["", "?feed=3", "?feed=x"].map(feedInAddress), [0, 3, 0]);
});

test("a screen can be taken off its feed", () => {
  assert.deepEqual(withChoice(state, { screen: "b", feed: 0 }).screens, [{ id: "a", feed: 1 }, { id: "b", feed: 0 }]);
});

test("a take's next camera is fetched earlier than a live one", () => {
  const coming = { program: "cam1", next: { camera: "cam2", at: 100 } };
  assert.equal(camerasNeeded(coming, 97, "cam1", ["cam1"]).size, 1);
  assert.equal(camerasNeeded({ ...coming, lead: 3.5 }, 97, "cam1", ["cam1"]).size, 2);
});

test("a screen's sound delay changes without its feed", () => {
  assert.deepEqual(withChoice(state, { screen: "b", sound_ms: 80 }).screens, [{ id: "a", feed: 1 }, { id: "b", feed: 1, sound_ms: 80 }]);
});

test("an edit is moved in the playlist", () => {
  assert.deepEqual(moved(["a", "b", "c", "d"], 0, 2), ["b", "c", "a", "d"]);
  assert.deepEqual(moved(["a", "b", "c", "d"], 3, 0), ["d", "a", "b", "c"]);
});

test("names: the user's, or the hub's", () => {
  const named = withChoice(withChoice(state, { feed: 2, name: "Garden" }), { screen: "a", name: "Kitchen" });
  assert.deepEqual(named.feeds.map(feedName), ["feed 1", "Garden"]);
  assert.equal(screenName(named.screens[0]), "Kitchen");
  assert.equal(screenName({ name: "", label: "Mac 2" }), "Mac 2");
  assert.deepEqual(withChoice(state, { screen: "a", forget: true }).screens.map(screen => screen.id), ["b"]);
});
