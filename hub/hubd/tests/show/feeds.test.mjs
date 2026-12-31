import test from "node:test";
import assert from "node:assert/strict";
import { withChoice } from "../../static/hub/js/show/with-choice.js";
import { moved } from "../../static/hub/js/show/moved.js";
import { rememberedFeed, rememberFeed } from "../../static/show/js/screen-feed.js";
import { camerasNeeded } from "../../static/show/js/program.js";

const state = { black: false, feeds: [{ number: 1, auto: true }, { number: 2, auto: true }], screens: [{ id: "a", feed: 1 }, { id: "b", feed: 1 }] };

test("a choice shows at once: for one feed, for all, or for a screen", () => {
  assert.deepEqual(withChoice(state, { feed: 2, camera: "cam3" }).feeds, [{ number: 1, auto: true }, { number: 2, auto: false, camera: "cam3" }]);
  assert.equal(withChoice(state, { black: true }).black, true);
  assert.deepEqual(withChoice(state, { screen: "b", feed: 2 }).screens, [{ id: "a", feed: 1 }, { id: "b", feed: 2 }]);
  assert.equal(state.feeds[1].auto, true);
});

const storage = (feed = null) => ({ feed, getItem() { return this.feed; }, setItem(_, value) { this.feed = value; } });

test("a screen remembers its feed: this window's, its address's, this computer's", () => {
  assert.equal(rememberedFeed({ search: "", windows: storage(), computer: storage() }), null);
  assert.equal(rememberedFeed({ search: "", windows: storage(), computer: storage("4") }), 4);
  assert.equal(rememberedFeed({ search: "?feed=3", windows: storage(), computer: storage("4") }), 3);
  assert.equal(rememberedFeed({ search: "?feed=3", windows: storage("2"), computer: storage("4") }), 2);
  const windows = storage(), computer = storage();
  rememberFeed(5, { windows, computer });
  assert.equal(rememberedFeed({ search: "?feed=x", windows, computer }), 5);
});

test("a take's next camera is fetched earlier than a live one", () => {
  const coming = { program: "cam1", next: { camera: "cam2", at: 100 } };
  assert.equal(camerasNeeded(coming, 97, "cam1", ["cam1"]).size, 1);
  assert.equal(camerasNeeded({ ...coming, lead: 3.5 }, 97, "cam1", ["cam1"]).size, 2);
});

test("a screen's sound delay changes without its feed", () => {
  assert.deepEqual(withChoice(state, { screen: "b", sound_ms: 80 }).screens, [{ id: "a", feed: 1 }, { id: "b", feed: 1, sound_ms: 80 }]);
});

test("a take is moved in the playlist", () => {
  assert.deepEqual(moved(["a", "b", "c", "d"], 0, 2), ["b", "c", "a", "d"]);
  assert.deepEqual(moved(["a", "b", "c", "d"], 3, 0), ["d", "a", "b", "c"]);
});
