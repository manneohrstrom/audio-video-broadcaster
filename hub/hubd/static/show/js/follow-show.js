// The show as the hub has it (hub/hubd/show.py): asks, and gets an answer as soon as there is
// news. The hub page's show view and the screens (/screen) use it.
import { HubClock } from "./hub-clock.js";

const RETRY_MS = 1000;

/**
 * @param {(state: any) => void} onState
 * @param {{ screen?: string, device?: string, feed?: () => number | null, soundMs?: () => number, onLost?: () => void }} options screen: this screen's id;
 *   device: what it is, for the show view; feed: the one it was on, and soundMs: how much later its sound is, for a hub that doesn't know it
 * @returns {{ clock: HubClock, stop: () => void }} clock: the hub's, for `next.at`
 */
export function followShow(onState, { screen = "", device = "", feed = () => null, soundMs = () => 0, onLost = () => {} } = {}) {
  const clock = new HubClock();
  const stopping = new AbortController();
  let version = "";
  const ask = async () => {
    try {
      const asked = new URLSearchParams({ after: version, screen, device, feed: String(feed() || ""), sound_ms: String(soundMs()) });
      const response = await fetch(`/api/show?${asked}`, { signal: AbortSignal.any([stopping.signal, AbortSignal.timeout(20000)]) });
      if (!response.ok) throw new Error(String(response.status));
      const state = await response.json();
      if (stopping.signal.aborted) return;
      clock.heard(state.now, performance.now() / 1000);
      version = state.version;
      onState(state);
      setTimeout(ask, 0);
    } catch {
      if (stopping.signal.aborted) return;
      onLost();
      setTimeout(ask, RETRY_MS);
    }
  };
  ask();
  return { clock, stop: () => stopping.abort() };
}
