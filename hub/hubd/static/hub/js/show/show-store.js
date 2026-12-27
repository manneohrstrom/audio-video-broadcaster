// The show view's copy of the show, and its choices on their way to the hub. A choice shows
// at once; the hub's answer then confirms it.
import { followShow } from "/show/js/follow-show.js";
import { loadLooks } from "/show/js/looks.js";

const STILLS_EVERY_MS = 4000;

export class ShowStore {
  constructor() {
    this.state = null;
    this.hubLost = false;
    this.problem = "";
    this.looks = null;                 // the filters and effects
    this.stills = {};                  // camera id -> object URL of its last small picture
    this.unsent = null;                // choices waiting while the last ones are being sent
    this.sending = null;
    this.listeners = new Set();
  }

  start() {
    this.running = true;
    this.show = followShow(state => { this.hubLost = false; this.take(state); }, { onLost: () => { this.hubLost = true; this.notify(); } });
    this.refreshStills();
    this.countdown = setInterval(() => { if (this.state && this.state.next) this.notify(); }, 500);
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
    if (this.state && state.version < this.state.version && state.now < this.state.now) return;      // overtaken by a newer answer
    const { camera, ...settings } = { ...this.sending, ...this.unsent };
    this.state = { ...state, ...settings };
    this.notify();
  }

  change(choice) {
    this.problem = "";
    this.unsent = { ...this.unsent, ...choice };
    const { camera, ...settings } = choice;
    this.state = { ...this.state, ...settings, ...(camera ? { auto: false } : {}) };
    this.notify();
    if (!this.sending) this.send();
  }

  /** One request at a time: a slider being dragged sends its latest value, not every one. */
  async send() {
    this.sending = this.unsent;
    this.unsent = null;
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
    if (this.unsent) this.send();
  }

  pick(camera) { this.change({ camera }); }
  toggle(setting) { this.change({ [setting]: !this.state[setting] }); }
  setLook(changes) { this.change({ look: { ...this.state.look, ...changes } }); }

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

  /** 1-9: cameras, A: auto-cut, B: black. True when it was one of ours. */
  key({ key, metaKey, ctrlKey, altKey, repeat }) {
    if (metaKey || ctrlKey || altKey || repeat || !this.state) return false;
    if (/^[1-9]$/.test(key)) {
      const camera = this.state.cameras[Number(key) - 1];
      if (camera) this.pick(camera.id);
    } else if (key.toLowerCase() === "a") this.toggle("auto");
    else if (key.toLowerCase() === "b") this.toggle("black");
    else return false;
    return true;
  }

  /** A small picture for every button, one camera after the other, while the page is in view. */
  async refreshStills() {
    const started = performance.now();
    if (this.state && !document.hidden) {
      for (const { id } of this.state.cameras.filter(camera => camera.on_air)) {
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
    if (this.running) this.nextStills = setTimeout(() => this.refreshStills(), Math.max(500, STILLS_EVERY_MS - (performance.now() - started)));
  }
}
