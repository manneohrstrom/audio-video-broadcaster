// A recording of what a phone sends in LIVE (phone.html; user, 2027-01-02). The phone encodes its picture
// once: Chrome hands over every encoded frame just before it is sent (WebRTC's Encoded Transform), and a
// copy goes into the recording. Before, the phone encoded a second, better video beside the stream, and a
// Pixel 3 and a 3a couldn't keep that up.
//
// A sent frame only has the stream's own time: the capture time in whole milliseconds, plus a number nobody
// tells. The cameras are synced by when the camera's frames arrive in the page, so those are read as well (not
// encoded), and the two are matched: of all ways to lay one over the other, a whole number of frames apart,
// the right one is where a frame comes out as long after it arrived as Chrome says that encoding takes.
//
// No camera and no network in here, so it can be tested (tests/hub/phone-sent.test.mjs).
"use strict";
(() => {
const MATCH_AFTER = 45;                // sent frames to match with: 1.5 s
const NEAR_MS = 12;                    // the same frame: under half the time between two
const CAMERA_KEEPS = 300;              // the camera's last frames, 10 s
const CONNECTING_MS = 500;             // a pause this long at the very start: Chrome was still connecting
const ENCODING_MS = 35;                // a phone's usual, when Chrome hasn't said

/** In the transform's own thread: a copy of each frame while one is wanted. Whatever goes wrong with the copy, the frame is sent. */
const WORKER = `
let wanted = false;
onmessage = ({data}) => { wanted = data.wanted; };
onrtctransform = ({transformer}) => {
  const {run} = transformer.options;
  const copying = new TransformStream({transform(frame, out) {
    let copy = null;
    try {
      if (wanted) {
        const {rtpTimestamp, width, height} = frame.getMetadata();
        copy = {run, rtp: rtpTimestamp, width, height, key: frame.type === "key", at: performance.timeOrigin + performance.now(), data: frame.data.slice(0)};
      }
    } catch (e) { copy = null; postMessage({run, error: String(e)}); }
    out.enqueue(frame);
    if (copy) postMessage(copy, [copy.data]);
  }});
  transformer.readable.pipeThrough(copying).pipeTo(transformer.writable).catch(() => {});      // ends with the connection
};`;

const median = list => list.slice().sort((a, b) => a - b)[list.length >> 1];

/** The camera's frame nearest to this time, or null. camera: [{ms, arr}], oldest first. */
function nearest(camera, ms) {
  let low = 0, high = camera.length;
  while (low < high) { const middle = (low + high) >> 1; if (camera[middle].ms < ms) low = middle + 1; else high = middle; }
  const [before, after] = [camera[low - 1], camera[low]];
  return !before ? after || null : !after || ms - before.ms < after.ms - ms ? before : after;
}

/** How far the stream's clock is ahead of the camera's, in ms.
 *  @param {{ms: number, at: number}[]} sent the stream's time of each frame, and when it was encoded (page time)
 *  @param {{ms: number, arr: number}[]} camera the camera's time of each frame, and when it arrived (page time)
 *  @param {number} encodingMs how long encoding takes, as Chrome says
 *  @returns {{ahead: number, late: number, next: number} | null} late: after arriving, frames were encoded; next: the second best way's distance */
function match(sent, camera, encodingMs) {
  // A take that starts during LIVE has frames sent before the camera's first was read: those have no partner.
  const tries = [], known = camera.length ? sent.filter(frame => frame.at > camera[0].arr) : [];
  const first = known[known.length >> 1];
  if (!first) return null;
  for (const start of camera) {
    if (start.arr > first.at || start.arr < first.at - 500) continue;
    const ahead = first.ms - start.ms, late = [], off = [];
    for (const frame of known) {
      const one = nearest(camera, frame.ms - ahead);
      if (one && Math.abs(frame.ms - ahead - one.ms) < NEAR_MS) { late.push(frame.at - one.arr); off.push(frame.ms - ahead - one.ms); }
    }
    if (late.length >= known.length * 0.6) tries.push({ahead: ahead + median(off), late: median(late)});
  }
  tries.sort((a, b) => Math.abs(a.late - encodingMs) - Math.abs(b.late - encodingMs));
  return tries.length ? {...tries[0], next: tries[1] ? Math.abs(tries[1].late - encodingMs) : Infinity} : null;
}

/** LIVE that starts with the take sends a picture or two, and the rest once it's connected, seconds later: start there. */
function withoutFalseStart(frames) {
  const start = frames.findLastIndex((frame, i) => i > 0 && frame.ms - frames[i - 1].ms > CONNECTING_MS);
  return start > 0 && frames.slice(start).some(frame => frame.key) ? frames.slice(start) : frames;
}

/** Turns what is sent into a recording: keep(data, ts_us, arr_ms or null, key) for each frame, in order, from a key
 *  frame on. ts_us is on the camera's clock. log(event) says what was decided. */
class SentRecording {
  constructor({keep, log = () => {}}) {
    Object.assign(this, {keep, log, camera: [], kept: 0, size: null, lastTs: -Infinity});
    this.connect(null);
  }

  /** Another connection: its clock starts anywhere, and nothing can be decoded before its first key frame. */
  connect(run) { Object.assign(this, {run, waiting: [], ahead: null, lastRtp: null, ms: 0, needsKey: true}); }

  /** A frame the camera gave: its own time in µs, and when it arrived. */
  arrived(tsUs, arr) {
    this.camera.push({ms: tsUs / 1000, arr});
    if (this.camera.length > CAMERA_KEEPS) this.camera.shift();
  }

  /** A frame as it was sent. at: page time. */
  sent({run, rtp, at, key, width, height, data}, encodingMs = null) {
    if (run !== this.run) this.connect(run);
    this.ms = this.lastRtp === null ? 0 : this.ms + ((rtp - this.lastRtp) | 0) / 90;      // 32 bits that start anywhere and wrap round
    this.lastRtp = rtp;
    const frame = {ms: this.ms, at, key, size: `${width}x${height}`, data};
    if (this.ahead !== null) { this.place(frame); return; }
    this.waiting.push(frame);
    if (this.waiting.length >= (encodingMs === null ? 3 : 1) * MATCH_AFTER) this.settle(encodingMs);
  }

  /** Match what has waited, and keep it. */
  settle(encodingMs = null) {
    if (this.ahead !== null || !this.waiting.length) return;
    const found = match(this.waiting, this.camera, encodingMs ?? ENCODING_MS);
    if (!found) {
      if (this.waiting.length > 10 * MATCH_AFTER) { this.log({ev: "sent_no_match", camera: this.camera.length}); this.waiting = []; this.needsKey = true; }
      return;
    }
    this.ahead = found.ahead;
    this.log({ev: "sent_match", late_ms: +found.late.toFixed(1), encoding_ms: encodingMs && +encodingMs.toFixed(1), next_ms: +Math.min(found.next, 999).toFixed(1)});
    const waiting = this.kept ? this.waiting : withoutFalseStart(this.waiting);
    this.waiting = [];
    for (const frame of waiting) this.place(frame);
  }

  place({ms, key, size, data}) {
    if (this.needsKey && !key) return;
    this.size ||= size;
    if (size !== this.size) {          // one file has one size: wait for the old one
      if (!this.needsKey) this.log({ev: "sent_size", size, was: this.size});
      this.needsKey = true;
      return;
    }
    this.needsKey = false;
    const one = nearest(this.camera, ms - this.ahead), off = one ? ms - this.ahead - one.ms : Infinity, same = Math.abs(off) < NEAR_MS;
    if (same) this.ahead += 0.02 * off;                      // the two clocks drift a little
    const ts = Math.max(same ? one.ms * 1000 : (ms - this.ahead) * 1000, this.lastTs + 1000);
    this.lastTs = ts;
    this.kept++;
    this.keep(data, Math.round(ts), same ? one.arr : null, key);
  }
}

/** Ask for a stream that starts near full quality: Chrome otherwise begins at 0.3 Mbit/s and takes seconds to get
 *  there, which would be the start of every recording. It still goes down when the Wi-Fi can't carry it.
 *  @param {string} sdp the hub's answer @param {number} kbps */
function startAt(sdp, kbps) {
  const numbers = new Set([...sdp.matchAll(/^a=rtpmap:(\d+) H264\/90000/gim)].map(found => found[1]));
  return sdp.replace(/^a=fmtp:(\d+) [^\r\n]*/gim, (line, number) => numbers.has(number) ? `${line};x-google-start-bitrate=${kbps}` : line);
}

Object.assign(globalThis, {PhoneSent: {WORKER, SentRecording, match, startAt}});
})();
