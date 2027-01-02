import test from "node:test";
import assert from "node:assert/strict";
import { FILM_CUTS, filmCutAt, filmCutSeconds } from "../../static/show/js/film-cuts.js";
import { replacesDissolve } from "../../static/show/js/art-effects.js";
import { momentOf } from "../../static/show/js/program.js";

test("the moment of the change chooses the cut: the same on all screens, and all kinds get their turn", () => {
  const counts = FILM_CUTS.map(() => 0);
  let last = -1;
  for (let i = 0; i < 900; i++) {
    const moment = 1798800000.123 + i * 7.31, cut = filmCutAt(moment, last);
    assert.deepEqual(filmCutAt(moment, last), cut);
    assert.ok(cut.kind !== last && cut.luck >= 0 && cut.luck < 1);
    counts[last = cut.kind]++;
  }
  assert.ok(Math.min(...counts) > 50, String(counts));
});

test("a stronger one is slower, and none is longer than a short shot", () => {
  FILM_CUTS.forEach((_, kind) => assert.ok(filmCutSeconds(kind, 0.1) < filmCutSeconds(kind, 1) && filmCutSeconds(kind, 1) < 4));
});

test("the moment is that of the change, before and after the hub has made it", () => {
  const next = { camera: "b", at: 20 };
  assert.equal(momentOf({ program: "a", since: 10, next }, "a"), 10);
  assert.equal(momentOf({ program: "a", since: 10, next }, "b"), 20);
  assert.equal(momentOf({ program: "b", since: 20, next: { camera: "c", at: 30 } }, "b"), 20);
});

test("no dissolve when a cut has its own way", () => {
  assert.equal(replacesDissolve({ filmcuts: 0.5 }), true);
  assert.equal(replacesDissolve({ melt: 0.5 }), true);
  assert.equal(replacesDissolve({ lag: 0.5, filmcuts: 0 }), false);
});
