import test from "node:test";
import assert from "node:assert/strict";
import { PIECE_S, median, pieceAt, placePiece } from "../../static/show/js/sound-plan.js";
import { HubClock } from "../../static/show/js/hub-clock.js";
import { rememberSoundMs, rememberedSoundMs } from "../../static/show/js/screen-feed.js";

const sound = { zero_at: 1000, length_s: 10 };

test("the pieces of a round, and round again", () => {
  assert.deepEqual(pieceAt(sound, 990), { start: 0, duration: 4, at: 1000 });
  assert.deepEqual(pieceAt(sound, 1005), { start: 4, duration: 4, at: 1004 });
  assert.deepEqual(pieceAt(sound, 1009.5), { start: 8, duration: 2, at: 1008 });          // the last one is shorter
  assert.deepEqual(pieceAt(sound, 1025), { start: 4, duration: 4, at: 1024 });
});

test("one after another they fill every round, without a hole", () => {
  let piece = pieceAt(sound, 1000), at = 1000;
  for (let i = 0; i < 30; i++) {
    assert.ok(Math.abs(piece.at - at) < 1e-6);
    at = piece.at + piece.duration;
    piece = pieceAt(sound, at + PIECE_S / 1000);
  }
});

test("a sound card that runs differently is followed without a jump", () => {
  let end = 0, wanted = 0;
  for (let i = 0; i < 1000; i++) {
    const placed = placePiece(wanted, 4, end);
    assert.equal(placed.jump, false);
    assert.equal(placed.from, end);
    end = placed.end;
    wanted += 4 * 1.0003;                                  // 300 ppm off
    assert.ok(Math.abs(end - wanted) < 0.003, String(end - wanted));
  }
  assert.deepEqual(placePiece(50, 4, null), { from: 50, rate: 1, end: 54, jump: true });
  assert.equal(placePiece(50, 4, 50.2).jump, true);
});

test("clocks: both ways, and a wild reading doesn't count", () => {
  const clock = new HubClock();
  assert.equal(clock.here(5), null);
  clock.heard(100, 10);
  assert.equal(clock.here(clock.time(12)), 12);
  assert.equal(median([1, 1.01, 9, 0.99, 1]), 1);
});

test("a computer remembers how much later its sound is", () => {
  const computer = { kept: null, getItem() { return this.kept; }, setItem(_, value) { this.kept = value; } };
  assert.equal(rememberedSoundMs(computer), 0);
  rememberSoundMs(-120, computer);
  assert.equal(rememberedSoundMs(computer), -120);
});
