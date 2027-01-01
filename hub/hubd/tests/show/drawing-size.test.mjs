import test from "node:test";
import assert from "node:assert/strict";
import { DrawingSize } from "../../static/show/js/drawing-size.js";

/** Runs it for some seconds. draws: pictures a second the device manages at a given height. */
function run(drawing, seconds, draws, came = 30) {
  run.now ??= 0; run.painted ??= 0; run.frames ??= 0;
  for (let i = 0; i < seconds * 60; i++) {
    run.now += 1000 / 60;
    run.painted += Math.min(came, draws(drawing.size.height)) / 60;
    run.frames += came / 60;
    drawing.measure(run.now, run.painted, run.frames);
  }
  return drawing.size.height;
}

test("a device that keeps up draws at full size", () => assert.equal(run(new DrawingSize(), 30, () => 25), 1080));

test("a slow one gets a smaller picture, as small as needed", () => {
  assert.equal(run(new DrawingSize(), 30, height => 15 * (1080 / height) ** 2), 720);
  assert.equal(run(new DrawingSize(), 30, height => 6 * (1080 / height) ** 2), 540);
});

test("the first step hardly helps, the second does: the small picture (a Samsung TV)", () => {
  const drawing = new DrawingSize(), draws = height => ({ 1080: 13, 720: 14, 540: 20 })[height];
  assert.equal(run(drawing, 30, draws), 540);
  assert.equal(run(drawing, 60, draws), 540);
  assert.equal(run(new DrawingSize(), 30, height => ({ 1080: 8, 720: 19, 540: 20 })[height]), 720);      // no smaller than needed
});

test("smaller doesn't help: back to full size, for good", () => {
  const drawing = new DrawingSize();
  assert.equal(run(drawing, 30, () => 15), 1080);
  assert.equal(drawing.settled, true);
});

test("a bad connection isn't the drawing's fault", () => assert.equal(run(new DrawingSize(), 30, () => 4, 8), 1080));

test("one slow moment changes nothing", () => {
  const drawing = new DrawingSize();
  run(drawing, 3, () => 10);
  assert.equal(run(drawing, 20, () => 30), 1080);
});

test("other effects: it tries again, and a strength that changes isn't another effect", () => {
  const drawing = new DrawingSize();
  drawing.drawsWith({ grain: 0.5 });
  assert.equal(run(drawing, 30, () => 15), 1080);
  drawing.drawsWith({ grain: 0.9, tunnel: 0 });
  assert.equal(drawing.settled, true);
  drawing.drawsWith({ grain: 0.9, tunnel: 0.5 });
  assert.equal(run(drawing, 30, height => 15 * (1080 / height) ** 2), 720);
  drawing.drawsWith({});
  assert.equal(drawing.size.height, 1080);
});
