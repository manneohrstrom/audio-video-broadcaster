// The Pis' picture sliders (picture.js): stops in, the camera's gains out, and back.
// Run: node --test hub/hubd/tests/hub/
import { test } from "node:test";
import assert from "node:assert/strict";
import { SLIDERS, settingsFrom, sharedPicture, slidersFrom } from "../../static/hub/js/picture.js";

test("sliders and camera settings convert both ways", () => {
  const settings = { gain: 10.125, awb_gains: [1.265, 3.187] };       // cam2 on 2026-11-28
  assert.deepEqual(settingsFrom(slidersFrom(settings)), settings);
});

test("warmer is more red and less blue, magenta is more of both, brighter is more gain", () => {
  const base = slidersFrom({ gain: 4, awb_gains: [1.5, 3] });
  const warmer = settingsFrom({ ...base, warmth: base.warmth + 0.5 });
  assert.ok(warmer.awb_gains[0] > 1.5 && warmer.awb_gains[1] < 3);
  const magenta = settingsFrom({ ...base, tint: base.tint + 0.5 });
  assert.ok(magenta.awb_gains[0] > 1.5 && magenta.awb_gains[1] > 3);
  assert.equal(settingsFrom({ ...base, brightness: base.brightness + 1 }).gain, 8);
});

test("every slider position gives gains hubd takes", () => {
  for (const at of ["min", "max"]) {
    const position = Object.fromEntries(SLIDERS.map(slider => [slider.key, slider[at]]));
    const { gain, awb_gains } = settingsFrom(position);
    assert.ok(gain >= 1 && gain <= 32);
    for (const g of awb_gains) assert.ok(g >= 0.3 && g <= 10, `${at}: ${g}`);
  }
});

test("the shared picture is the first Pi's, and says when the others differ", () => {
  const same = { gain: 8, awb_gains: [1.4, 2.9], lens_position: 0.1 };
  assert.deepEqual(sharedPicture({ cam1: same, cam2: { ...same, lens_position: 2 } }, ["cam1", "cam2"]),
                   { settings: { gain: 8, awb_gains: [1.4, 2.9] }, mixed: false });
  assert.equal(sharedPicture({ cam1: same, cam2: { ...same, gain: 9 } }, ["cam1", "cam2"]).mixed, true);
  assert.deepEqual(sharedPicture({}, ["cam1"]), { settings: null, mixed: false });
});
