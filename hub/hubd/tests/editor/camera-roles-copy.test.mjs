// Tests for copying the cameras' roles from one take to another (camera-roles-copy.js).
// Run: node --test hub/hubd/tests/editor/
import { test } from "node:test";
import assert from "node:assert/strict";
import { copyOfRoles, copyName, pasteRoles } from "../../static/editor/js/camera-roles-copy.js";

const role = (shows, shot = null, note = "") => ({ shows, shot, note });

test("cameras in the copy get its roles; the others keep theirs", () => {
  const copied = copyOfRoles("20261207-190653", "MEDUSA 1", { cam1: role(["whole band"], "wide"), "phone-k7q2": role(["drums"], "close-up") });
  const current = { cam1: role([]), cam2: role(["bass"]), "phone-k7q2": role([]) };
  const result = pasteRoles(copied, ["cam1", "cam2", "phone-k7q2"], current);
  assert.deepEqual(result.tags, { cam1: role(["whole band"], "wide"), cam2: role(["bass"]), "phone-k7q2": role(["drums"], "close-up") });
  assert.deepEqual(result.pasted, ["cam1", "phone-k7q2"]);
  assert.deepEqual(result.notInCopy, ["cam2"]);
});

test("a camera only in the copy is left out, and the copy isn't shared with the result", () => {
  const original = { cam1: role(["piano"]), cam9: role(["sax"]) };
  const copied = copyOfRoles("20261207-190653", null, original);
  original.cam1.shows.push("vocals");                       // changing the take after copying
  const result = pasteRoles(copied, ["cam1"], { cam1: role([]) });
  assert.deepEqual(result.tags, { cam1: role(["piano"]) });
  result.tags.cam1.shows.push("guitar");                    // editing the pasted roles
  assert.deepEqual(copied.tags.cam1, role(["piano"]));
  assert.equal(copyName(copied), "take 20261207-190653");
});
