import test from "node:test";
import assert from "node:assert/strict";
import { NO_HUB_AFTER, readingTimeMs, stateNotices, withNotice, withoutNotice, withoutFrom } from "../../static/hub/js/notices.js";

test("the same words again take the old notice's place, at the end", () => {
  let list = withNotice([], { id: 1, text: "a" });
  list = withNotice(list, { id: 2, text: "b" });
  list = withNotice(list, { id: 3, text: "a" });
  assert.deepEqual(list.map(notice => notice.id), [2, 3]);
  assert.deepEqual(withoutNotice(list, 2).map(notice => notice.id), [3]);
});

test("a new rig action clears the last one's refusal and nothing else", () => {
  const list = [{ id: 1, text: "no cameras online", from: "rig" }, { id: 2, text: "Didn't save." }];
  assert.deepEqual(withoutFrom(list, "rig").map(notice => notice.id), [2]);
});

test("longer confirmations stay longer, within limits", () => {
  assert.ok(readingTimeMs("The edit is deleted.") >= 3500);
  assert.ok(readingTimeMs("x".repeat(60)) > readingTimeMs("x"));
  assert.equal(readingTimeMs("x".repeat(1000)), 10000);
});

test("a single missed answer says nothing", () => {
  assert.deepEqual(stateNotices(null, NO_HUB_AFTER - 1), []);
  assert.equal(stateNotices(null, NO_HUB_AFTER)[0].id, "no-hub");
});

test("the hub's warning is there while the hub gives it, and is another one in another take", () => {
  const say = (take_id, message) => stateNotices({ message, take: take_id ? { take_id } : null }, 0);
  assert.deepEqual(say("t1", null), []);
  assert.equal(say("t1", "Sync warning").length, 1);
  assert.equal(say("t1", "Sync warning")[0].id, say("t1", "Sync warning")[0].id);
  assert.notEqual(say("t1", "Sync warning")[0].id, say("t2", "Sync warning")[0].id);
});
