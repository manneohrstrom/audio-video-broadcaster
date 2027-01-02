import test from "node:test";
import assert from "node:assert/strict";
import { oldPages } from "../../static/hub/js/old-pages.js";

const phone = (status, rest = {}) => ({ online: true, old_page: true, mode: "tripod", status, ...rest });

test("phones with an old page, and which can be refreshed now", () => {
  const found = oldPages({
    "phone-a": phone({ state: "ready" }),
    "phone-b": phone({ state: "ready" }, { old_page: false }),
    "phone-c": phone({ state: "ready" }, { online: false }),
    "phone-d": phone({ state: "recording" }),
    "phone-e": phone({ state: "ready", sending: { left: 3, total: 9 } }),
    "phone-f": phone({ state: "ready" }, { mode: "handheld" }),
  });
  assert.deepEqual(found.map(({ id, free }) => [id, free]), [["phone-a", true], ["phone-d", false], ["phone-e", false], ["phone-f", true]]);
  assert.equal(found[3].tripod, false);
  assert.deepEqual(oldPages(undefined), []);
});
