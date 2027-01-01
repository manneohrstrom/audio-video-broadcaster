// The sound of a take that plays on the screens (hub/hubd/playback_sound.py), for the screens of the
// feeds that have it. It fetches a few seconds at a time and plays them by the hub's clock, as the
// pictures are (sound-plan.js). It doesn't depend on which camera is on, so a cut never touches it.
import { JOIN_S, PIECE_S, median, pieceAt, placePiece } from "./sound-plan.js";

const RATE = 48000, BYTES = 4;        // stereo, 16 bits
const AHEAD_S = 7;                    // this much is fetched and lined up
const SOON_S = 0.12;                  // the soonest a piece can start
const PICTURE_S = 0.03;               // a picture is on the screen this long after its moment (measured 2026-12-31)
const FADE_S = 0.15;
const TICK_MS = 250;
const READINGS = 40;                  // of the sound card's clock
const KEPT = 4;                       // pieces, for a change of the delay

export class TakeSound {
  /** @param {import("./hub-clock.js").HubClock} clock
   *  @param {(silent: boolean) => void} onSilent whether there is sound to play that the browser doesn't allow yet
   *  @param {string} screen this screen's id: the hub's signal map shows what each one gets */
  constructor(clock, onSilent, screen) {
    this.screen = screen;
    this.clock = clock;
    this.onSilent = onSilent;
    this.sound = null;
    this.delay = 0;
    /** @type {AudioContext | null} */
    this.context = null;
    this.readings = [];               // the sound card's clock minus this computer's
    this.pieces = new Map();          // what has been fetched: url and start -> AudioBuffer
    this.run = null;                  // what is lined up: { gain, end, next }
    this.busy = false;
    setInterval(() => this.tick(), TICK_MS);
  }

  /** What to play, or null for nothing. @param {{ url: string, zero_at: number, length_s: number } | null} sound @param {number} delay in seconds */
  follow(sound, delay) {
    const same = this.sound && sound && this.sound.url === sound.url && this.sound.zero_at === sound.zero_at && this.delay === delay;
    if (same || (!sound && !this.sound)) return;
    this.sound = sound;
    this.delay = delay;
    this.hush();
    if (sound && !this.context) this.open();
    this.tick();
  }

  open() {
    this.context = new AudioContext({ sampleRate: RATE, latencyHint: "playback" });
    this.context.addEventListener("statechange", () => { this.readings = []; this.hush(); this.tick(); });
  }

  /** The user has clicked: from now on the browser allows it, also for later. */
  allow() {
    if (!this.context) this.open();
    if (this.context.state !== "running") this.context.resume().catch(() => {});
  }

  /** Fade out what is lined up. */
  hush() {
    if (!this.run) return;
    const { gain, sources } = this.run, now = this.context.currentTime;
    gain.gain.setValueAtTime(1, now);
    gain.gain.linearRampToValueAtTime(0, now + FADE_S);
    for (const source of sources) source.stop(now + FADE_S);
    this.run = null;
  }

  tick() {
    const running = this.context?.state === "running";
    this.onSilent(!!this.sound && !running);
    if (!running) return;
    this.readClock();
    if (this.sound && !this.busy) this.lineUp();
  }

  readClock() {
    // What is heard now, and when "now" is: with the way to the speakers in it, as far as the computer knows it
    const { contextTime, performanceTime } = this.context.getOutputTimestamp?.() || {};
    const reading = performanceTime > 0 ? contextTime - performanceTime / 1000
      : this.context.currentTime - (this.context.outputLatency || 0) - performance.now() / 1000;
    this.readings.push(reading);
    if (this.readings.length > READINGS) this.readings.shift();
  }

  /** When something of that time of the hub's clock is to be heard, on the sound card's clock. */
  heardAt(hubTime) { return this.clock.here(hubTime) + median(this.readings) + PICTURE_S + this.delay; }

  /** Fetch the next piece and line it up, until there is enough. */
  async lineUp() {
    const { sound } = this;
    if (this.clock.here(0) === null || this.readings.length < 3) return;
    this.busy = true;
    try {
      while (this.sound === sound && this.context.state === "running") {
        const soon = this.context.currentTime + SOON_S;
        if (this.run && this.run.end < soon) this.hush();                          // the network was too slow
        if (this.run && this.run.end > soon + AHEAD_S) break;
        const zero = this.heardAt(sound.zero_at);
        if (!this.run && zero > soon + PIECE_S) break;                             // not begun yet
        const delay = this.delay;
        const piece = this.run ? this.run.next : pieceAt(sound, sound.zero_at + Math.max(0, soon - zero));
        const buffer = await this.fetchPiece(sound, piece);
        if (this.sound !== sound || this.delay !== delay || this.context.state !== "running") continue;
        this.play(piece, buffer);
        this.lastOf(sound, piece);
      }
    } catch { /* the next tick tries again */ } finally { this.busy = false; }
  }

  lastOf(sound, piece) { if (this.run) this.run.next = pieceAt(sound, piece.at + piece.duration + PIECE_S / 1000); }

  play(piece, buffer) {
    const { context } = this;
    const wanted = this.heardAt(piece.at);
    const { from, rate, end, jump } = placePiece(wanted, piece.duration, this.run ? this.run.end : null);
    if (jump) this.hush();
    // Joined half way through a piece: the rest of it
    const begin = Math.max(from, context.currentTime + SOON_S / 2), skipped = (begin - from) * rate;
    if (skipped >= piece.duration - JOIN_S) { this.run = null; return; }
    if (!this.run) {
      const gain = new GainNode(context);
      gain.connect(context.destination);
      this.run = { gain, sources: new Set(), end: 0, next: null };
    }
    const { run } = this;
    const source = new AudioBufferSourceNode(context, { buffer, playbackRate: rate }), join = new GainNode(context, { gain: 0 });
    source.connect(join).connect(run.gain);
    join.gain.setValueAtTime(0, begin);
    join.gain.linearRampToValueAtTime(1, begin + JOIN_S);
    join.gain.setValueAtTime(1, end);
    join.gain.linearRampToValueAtTime(0, end + JOIN_S);
    source.start(begin, skipped);
    source.stop(end + JOIN_S);
    run.sources.add(source);
    source.onended = () => { run.sources.delete(source); join.disconnect(); };
    run.end = end;
  }

  /** @returns {Promise<AudioBuffer>} */
  async fetchPiece({ url, length_s: length }, { start, duration }) {
    const key = `${url} ${start}`, known = this.pieces.get(key);
    if (known) return known;
    const samples = Math.round(length * RATE), first = Math.round(start * RATE);
    const until = Math.min(samples, first + Math.ceil((duration + JOIN_S * 2) * RATE));      // a little of the next, to fade into it
    const response = await fetch(`${url}?screen=${this.screen}`, { headers: { Range: `bytes=${first * BYTES}-${until * BYTES - 1}` }, signal: AbortSignal.timeout(8000) });
    if (response.status !== 206) throw new Error(String(response.status));
    const both = new Int16Array(await response.arrayBuffer());
    const buffer = new AudioBuffer({ length: both.length / 2, numberOfChannels: 2, sampleRate: RATE });
    for (const side of [0, 1]) {
      const samplesOf = buffer.getChannelData(side);
      for (let i = 0; i < samplesOf.length; i++) samplesOf[i] = both[2 * i + side] / 32768;
    }
    this.pieces.set(key, buffer);
    if (this.pieces.size > KEPT) this.pieces.delete(this.pieces.keys().next().value);
    return buffer;
  }
}
