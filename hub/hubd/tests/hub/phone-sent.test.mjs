import test from "node:test";
import assert from "node:assert/strict";
import "../../static/phone-sent.js";

const { SentRecording, match, startAt } = globalThis.PhoneSent;
const FRAME = 1000 / 30.011, CAMERA_CLOCK = 338_898_465, ENCODING = 41;
let seed = 7;
const noise = () => (seed = seed * 16807 % 2147483647) / 2147483647;

/** Frames as a phone gives them: lost ones, jitter, a stream clock in whole ms from a number near its end. */
function play(recording, { from = 0, count = 300, run = 1, rtp0 = 4294967296 - 90 * 1500, lost = () => false, unsent = () => false, keyEvery = 60, size = () => 1080, encoding = ENCODING } = {}) {
  const events = [];
  for (let i = from; i < from + count; i++) {
    if (lost(i)) continue;
    const ms = CAMERA_CLOCK + i * FRAME, arr = 5000 + i * FRAME + 3 * noise();
    events.push({ at: arr, go: () => recording.arrived(Math.round(ms * 1000), arr) });
    if (unsent(i)) continue;
    const at = arr + ENCODING + 6 * noise() - 3, rtp = (rtp0 + 90 * Math.floor((i - from) * FRAME)) % 4294967296;
    events.push({ at, go: () => recording.sent({ run, rtp, at, key: (i - from) % keyEvery === 0, width: 1920, height: size(i), data: i }, encoding) });
  }
  events.sort((a, b) => a.at - b.at).forEach(event => event.go());
}

function recorder() {
  const kept = [], log = [];
  return { kept, log, recording: new SentRecording({ keep: (data, ts, arr, key) => kept.push({ data, ts, arr, key }), log: event => log.push(event) }) };
}
const rightTimes = kept => kept.forEach(({ data, ts }) => assert.equal(ts, Math.round((CAMERA_CLOCK + data * FRAME) * 1000), `frame ${data}`));

test("every sent frame gets the camera's own time, over lost frames and a wrapping clock", () => {
  const { kept, log, recording } = recorder();
  play(recording, { lost: i => i % 47 === 5 || (i > 120 && i < 126), unsent: i => i % 31 === 7 });
  assert.ok(kept.length > 270);
  assert.ok(kept[0].key && kept[0].data === 0 && kept.every(one => one.arr !== null));
  rightTimes(kept);
  assert.equal(log[0].ev, "sent_match");
  assert.ok(log[0].next_ms > 20, "no doubt between two ways");
});

test("Chrome never says how long encoding takes: a phone's usual is near enough", () => {
  const { kept, recording } = recorder();
  play(recording, { encoding: null });
  assert.equal(kept.length, 300);
  rightTimes(kept);
});

test("a new connection in the take has another clock, and starts at its key frame", () => {
  const { kept, recording } = recorder();
  play(recording, { count: 200 });
  play(recording, { from: 290, count: 200, run: 2, rtp0: 12345 });
  assert.equal(kept.length, 400);
  assert.ok(kept[200].key && kept[200].data === 290);
  rightTimes(kept);
});

test("the two clocks may drift apart", () => {
  const { kept, recording } = recorder(), sent = recording.sent.bind(recording);
  recording.sent = (frame, encoding) => sent({ ...frame, rtp: (frame.rtp + Math.round(frame.data * FRAME * 90 * 50e-6)) % 4294967296 }, encoding);      // 50 ppm: 30 ms in 10 minutes
  play(recording, { count: 18000 });
  assert.equal(kept.length, 18000);
  rightTimes(kept);
});

test("starts at a key frame, and keeps one size", () => {
  const { kept, log, recording } = recorder();
  recording.sent({ run: 1, rtp: 1, at: 1, key: false, width: 1920, height: 1080, data: -1 }, ENCODING);
  recording.connect(null);
  play(recording, { size: i => i >= 120 && i < 180 ? 540 : 1080 });
  assert.deepEqual([kept.length, kept[120].data, kept[120].key], [240, 180, true]);
  assert.equal(log.filter(event => event.ev === "sent_size").length, 1);
});

test("a take that stops before they were matched is kept all the same", () => {
  const { kept, recording } = recorder();
  play(recording, { count: 20 });
  assert.equal(kept.length, 0);
  recording.settle(ENCODING);
  assert.equal(kept.length, 20);
  rightTimes(kept);
});

test("a take in the middle of LIVE: frames are sent before the camera's first is read", () => {
  const { kept, recording } = recorder(), arrived = recording.arrived.bind(recording);
  let skip = 18;
  recording.arrived = (ts, arr) => { if (skip-- <= 0) arrived(ts, arr); };
  play(recording, { count: 120 });
  assert.equal(kept.length, 120);
  kept.forEach(({ data, ts }) => assert.ok(Math.abs(ts / 1000 - CAMERA_CLOCK - data * FRAME) < 2, `frame ${data}`));
});

test("LIVE that starts with the take: not from before Chrome's pause while it connects", () => {
  const { kept, recording } = recorder();
  play(recording, { count: 200, unsent: i => i > 0 && i < 79, keyEvery: 79 });
  assert.deepEqual([kept[0].data, kept[0].key, kept.length], [79, true, 121]);
  rightTimes(kept);
});

test("nothing to match with", () => assert.equal(match([{ ms: 0, at: 10 }], [], 35), null));

test("the start of the stream: only H.264 is told", () => {
  const sdp = "a=rtpmap:96 VP8/90000\r\na=fmtp:96 x=1\r\na=rtpmap:102 H264/90000\r\na=fmtp:102 packetization-mode=1;profile-level-id=42e01f\r\n";
  assert.equal(startAt(sdp, 6000), sdp.replace("42e01f", "42e01f;x-google-start-bitrate=6000"));
});
