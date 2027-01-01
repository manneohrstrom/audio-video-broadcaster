// The show view's copy of the show, and its choices on their way to the hub. A choice shows
// at once; the hub's answer then confirms it.
//
// The settings (behind a feed's cog) are for one feed at a time, `feed`; `state` has that feed's
// settings and camera beside the cameras and screens.
import { followShow } from "/show/js/follow-show.js";
import { loadLooks } from "/show/js/looks.js";
import { withChoice } from "./with-choice.js";

const STILLS_EVERY_MS = 5000;
const STILL_MISSING_MS = 1000;        // a picture is missing: try again sooner

export class ShowStore {
  constructor() {
    this.hub = null;                   // the hub's state, with the choices it hasn't had yet on top
    this.feed = 1;
    this.settingsOpen = false;         // the cog: it shows every camera
    this.hubLost = false;
    this.problem = "";
    this.looks = null;                 // the filters and effects
    this.stills = {};                  // camera id -> object URL of its last small picture
    this.unsent = [];                  // choices waiting while one is being sent: { feed or screen, … }
    this.sending = null;
    this.listeners = new Set();
  }

  /** The chosen feed, with the cameras and screens. */
  get state() { return this.hub && { ...this.hub, ...this.hub.feeds[this.feed - 1] }; }

  chooseFeed(feed) {
    this.feed = feed;
    this.notify();
  }

  /** The cog's dialog opens or closes. */
  setSettingsOpen(open) {
    this.settingsOpen = open;
    if (open && !this.fetching) this.refreshStills();
  }

  start() {
    this.running = true;
    this.show = followShow(state => { this.hubLost = false; this.take(state); }, { onLost: () => { this.hubLost = true; this.notify(); } });
    this.refreshStills();
    this.countdown = setInterval(() => { if (this.hub && this.hub.feeds.some(feed => feed.next)) this.notify(); }, 500);
    loadLooks().then(looks => { this.looks = looks; this.notify(); })
      .catch(() => { this.problem = "The filters didn't load. Reload the page to try again."; this.notify(); });
  }

  /** Another view is open: ask the hub and the cameras for nothing. */
  stop() {
    this.running = false;
    this.show.stop();
    clearInterval(this.countdown);
    clearTimeout(this.nextStills);
    for (const url of Object.values(this.stills)) URL.revokeObjectURL(url);
    this.stills = {};
  }

  subscribe(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  notify() { for (const listener of this.listeners) listener(); }

  /** The hub's news, with the choices it hasn't had yet on top. */
  take(state) {
    if (this.hub && state.version < this.hub.version && state.now < this.hub.now) return;      // overtaken by a newer answer
    this.hub = [this.sending, ...this.unsent].filter(Boolean).reduce(withChoice, state);
    this.notify();
  }

  /** A choice for a feed, usually the one whose settings are open. */
  change(choice, feed = this.feed) { this.queue({ ...choice, feed }); }

  /** A choice for a screen: its feed (0: none), name or sound_ms. */
  changeScreen(screen, choice) { this.queue({ screen, ...choice }); }

  queue(choice) {
    this.problem = "";
    this.hub = withChoice(this.hub, choice);
    const last = this.unsent.at(-1);
    if (last && last.feed === choice.feed && last.screen === choice.screen) Object.assign(last, choice);
    else this.unsent.push({ ...choice });
    this.notify();
    if (!this.sending) this.send();
  }

  /** One request at a time: a slider being dragged sends its latest value, not every one. */
  async send() {
    this.sending = this.unsent.shift();
    let state = null;
    try {
      const response = await fetch("/api/show", { method: "POST", body: JSON.stringify(this.sending), signal: AbortSignal.timeout(8000) });
      const answer = await response.json();
      if (!response.ok) throw new Error(answer.error);
      state = answer;
    } catch {
      this.problem = "That didn't reach the hub. Press it again.";
    }
    this.sending = null;
    if (state) this.take(state); else this.notify();
    if (this.unsent.length) this.send();
  }

  pick(camera) { this.change({ camera }); }
  toggle(setting, feed = this.feed) { this.change({ [setting]: !this.hub.feeds[feed - 1][setting] }, feed); }
  setLook(changes) { this.change({ look: { ...this.state.look, ...changes } }); }

  /** Does any other feed have another look than this one? */
  get looksDiffer() { return this.hub.feeds.some(feed => JSON.stringify(feed.look) !== JSON.stringify(this.state.look)); }

  /** This feed's look on all of them. */
  lookOnAllFeeds() {
    const { look } = this.state;
    for (const { number } of this.hub.feeds) if (number !== this.feed) this.queue({ feed: number, look });
  }

  toggleTakesPart(id) {
    const leftOut = this.state.left_out;
    this.change({ left_out: leftOut.includes(id) ? leftOut.filter(other => other !== id) : [...leftOut, id] });
  }

  toggleEffect(effect) {
    const { [effect.id]: strength, ...others } = this.state.look.effects;
    this.setLook({ effects: strength == null ? { ...others, [effect.id]: effect.default_strength } : others });
  }

  /** Seconds until the next camera; null when none is planned. */
  secondsToNext() {
    const next = this.state && this.state.next;
    return next ? Math.max(0, next.at - this.show.clock.time(performance.now() / 1000)) : null;
  }

  /** While a feed's settings are open: 1-9: its camera, A: its auto-cut. True when it was one of ours. */
  key({ key, metaKey, ctrlKey, altKey, repeat }) {
    if (metaKey || ctrlKey || altKey || repeat || !this.state || !this.settingsOpen) return false;
    if (/^[1-9]$/.test(key)) {
      const camera = this.state.cameras[Number(key) - 1];
      if (camera) this.pick(camera.id);
    } else if (key.toLowerCase() === "a") this.toggle("auto");
    else return false;
    return true;
  }

  /** The cameras whose small picture is wanted: what the feeds show now and next, or all of them. */
  get camerasToPicture() {
    const shown = new Set(this.hub.feeds.flatMap(feed => [feed.program, feed.next && feed.next.camera, feed.behind]));
    return this.hub.cameras.filter(camera => camera.on_air && (this.settingsOpen || shown.has(camera.id))).map(camera => camera.id);
  }

  /** The small pictures, one camera after the other, while the page is in view. */
  async refreshStills() {
    clearTimeout(this.nextStills);
    this.fetching = true;
    const started = performance.now();
    if (this.hub && !document.hidden) {
      for (const id of this.camerasToPicture) {
        try {
          const response = await fetch(`/api/show/still/${id}.jpg`, { signal: AbortSignal.timeout(12000) });
          if (!this.running) return;
          if (!response.ok) continue;
          const url = URL.createObjectURL(await response.blob());
          if (this.stills[id]) URL.revokeObjectURL(this.stills[id]);
          this.stills = { ...this.stills, [id]: url };
          this.notify();
        } catch { /* the last one stays */ }
      }
    }
    this.fetching = false;
    const every = !this.hub || this.camerasToPicture.some(id => !this.stills[id]) ? STILL_MISSING_MS : STILLS_EVERY_MS;
    if (this.running) this.nextStills = setTimeout(() => this.refreshStills(), Math.max(500, every - (performance.now() - started)));
  }
}
