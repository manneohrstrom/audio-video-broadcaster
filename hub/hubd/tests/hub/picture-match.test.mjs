// Match to a phone (picture-match.js): patches, the difference, and the loop converging on a
// simulated Pi whose colour gains act through a mixing colour matrix (R/G moves ~2^2.2 per
// doubling, as measured on cam1). Run: node --test hub/hubd/tests/hub/
import { test } from "node:test";
import assert from "node:assert/strict";
import { ROUNDS, START_SENSITIVITY, closeEnough, difference, measuredSensitivity, nextSettings, samplePatch, toLinear }
  from "../../static/hub/js/picture-match.js";

/** A width × height RGBA picture of one colour (sRGB levels). */
function flat(width, height, [r, g, b]) {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let i = 0; i < width * height; i++) data.set([r, g, b, 255], i * 4);
  return data;
}
const patch = linear => ({ linear, clipped: false, dark: false });

test("a patch is read in linear light, and says when it's blown out or dark", () => {
  const p = samplePatch(flat(200, 100, [128, 64, 32]), 200, 100, 0.5, 0.5);
  assert.deepEqual(p.levels, [128, 64, 32]);
  assert.ok(Math.abs(p.linear[0] - toLinear(128)) < 1e-12);
  assert.equal(samplePatch(flat(200, 100, [255, 255, 255]), 200, 100, 0.5, 0.5).clipped, true);
  assert.equal(samplePatch(flat(200, 100, [5, 5, 5]), 200, 100, 0.1, 0.9).dark, true);
});

test("the difference is the median over the pairs, so one bad point doesn't count", () => {
  const pi = [patch([0.2, 0.2, 0.2]), patch([0.1, 0.1, 0.1]), patch([0.3, 0.3, 0.3])];
  const phone = [patch([0.2, 0.2, 0.4]), patch([0.1, 0.1, 0.2]), patch([0.9, 0.3, 0.3])];   // the last: glare
  const diff = difference(pi, phone);
  assert.ok(Math.abs(diff.blue - Math.log(2)) < 1e-9);
  assert.ok(Math.abs(diff.red) < 1e-9);
  assert.equal(difference([], []), null);
});

test("matching converges on a camera whose colour matrix mixes the channels", () => {
  // The simulated Pi: raw colour of a surface × gains, then a matrix that makes R/G move
  // about 2^2.2 per doubling of the red gain, then the overall gain.
  const surfaces = [[0.3, 0.25, 0.1], [0.12, 0.1, 0.06], [0.5, 0.45, 0.3], [0.2, 0.2, 0.15], [0.08, 0.06, 0.03]];
  const k = 0.6;                                               // how much of R and B leaks into G
  const render = ({ gain, awb_gains: [red, blue] }, [r, g, b]) => {
    const R = r * red, B = b * blue;
    const G = g * (1 + k) - k * 0.5 * (R + B) * 0.3;          // more red or blue: a little less green
    return [R * gain * 0.1, Math.max(1e-4, G) * gain * 0.1, B * gain * 0.1];
  };
  const phoneLook = { gain: 7, awb_gains: [1.9, 2.2] };      // what the phone "is"
  const target = surfaces.map(s => patch(render(phoneLook, s)));
  let settings = { gain: 10, awb_gains: [1.27, 3.19] }, sensitivity = { red: START_SENSITIVITY, blue: START_SENSITIVITY };
  let before = null, settingsBefore = null, diff = null;
  for (let round = 1; round <= ROUNDS; round++) {
    diff = difference(surfaces.map(s => patch(render(settings, s))), target);
    if (before) sensitivity = measuredSensitivity(before, diff, settingsBefore, settings, sensitivity);
    if (closeEnough(diff)) break;
    [before, settingsBefore] = [diff, settings];
    settings = nextSettings(settings, diff, sensitivity);
  }
  assert.ok(closeEnough(diff), JSON.stringify(diff));
});

test("settings stay inside what hubd takes", () => {
  const out = nextSettings({ gain: 30, awb_gains: [9, 0.4] }, { red: 3, blue: -3, level: 2 }, { red: 1, blue: 1 });
  assert.deepEqual(out, { gain: 32, awb_gains: [10, 0.3] });
});
