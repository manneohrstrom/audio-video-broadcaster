import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ART_EFFECTS, fitOf, hasArt, spacingOf } from "../../static/show/js/art-effects.js";

test("the screens' own effects: their own names, and strengths a slider has", () => {
  const editors = JSON.parse(readFileSync(new URL("../../static/editor/looks.json", import.meta.url), "utf8")).effects.map(one => one.id);
  for (const { id, name, default_strength: strength, screens_only: only, note } of ART_EFFECTS) {
    assert.ok(name && note && only && strength > 0 && strength <= 1, id);
    assert.ok(!editors.includes(id), `${id} is the editor's too`);
  }
});

test("nothing is drawn twice without one of them", () => {
  assert.equal(hasArt({ trails: 0.5, tube: 1 }), false);
  assert.equal(hasArt({ lag: 0 }), false);
  assert.equal(hasArt({ tube: 1, tunnel: 0.1 }), true);
});

test("how far apart the last pictures are", () => {
  assert.equal(spacingOf([]), 1 / 30);
  assert.equal(spacingOf([5]), 1 / 30);
  assert.ok(Math.abs(spacingOf([1, 1.04, 1.1, 1.15]) - 0.05) < 1e-9);       // a slow TV
  assert.equal(spacingOf([1, 1]), 0.01);                                     // never nothing: it is divided by
});

test("the camera behind fills the picture, whatever its shape", () => {
  assert.deepEqual(fitOf(16 / 9, 16 / 9), [1, 1]);
  const [across, down] = fitOf(9 / 16, 16 / 9);                              // a phone held upright: its full width, a part of its height
  assert.equal(across, 1);
  assert.ok(Math.abs(down - 81 / 256) < 1e-9);
  assert.deepEqual(fitOf(32 / 9, 16 / 9), [0.5, 1]);
});
