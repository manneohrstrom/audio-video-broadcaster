// Which screen this is. The hub remembers a screen's name, its feed and its sound's delay by an id
// (hub/hubd/show.py; user, 2027-01-01), so the browser keeps it. Two windows of one browser are two
// screens: a window that opens asks the others which ids they have, and takes the first one that's
// free, its own when it was only reloaded.

const KEY = "show-screen", ALL_KEY = "show-screens", AT_MOST = 10;
const ANSWERS_WITHIN_MS = 250;

/** The id for a window. own: what it had before it was reloaded; all: this browser's, the first one first;
 *  taken: what the other windows have. @returns {string} "": a new one is needed */
export function freeId(own, all, taken) {
  return [own, ...all].find(id => id && !taken.has(id)) || "";
}

/** @returns {Promise<string>} */
export async function screenId() {
  const others = typeof BroadcastChannel === "function" ? new BroadcastChannel(KEY) : null;
  const taken = new Set(), token = Math.random();
  let mine = "";
  if (others) {
    others.onmessage = ({ data }) => {
      if (data.has) taken.add(data.has);
      if (data.asks && mine) others.postMessage({ has: mine, token });
      // Two that opened at the same moment took the same one: one of them looks again.
      else if (data.has && data.has === mine && data.token > token) location.reload();
    };
    others.postMessage({ asks: true });
    await new Promise(resolve => setTimeout(resolve, ANSWERS_WITHIN_MS));
  }
  const all = (read(localStorage, ALL_KEY) || "").split(" ").filter(Boolean);
  mine = freeId(read(sessionStorage, KEY), all, taken) || Math.random().toString(36).slice(2, 10);
  write(sessionStorage, KEY, mine);
  if (!all.includes(mine)) write(localStorage, ALL_KEY, [...all, mine].slice(-AT_MOST).join(" "));
  if (others) others.postMessage({ has: mine, token });
  return mine;
}

/** The feed in the address (/screen?feed=3), for a screen the hub has never seen. 0: none */
export function feedInAddress(search = location.search) {
  const feed = Number(new URLSearchParams(search).get("feed"));
  return Number.isInteger(feed) && feed > 0 ? feed : 0;
}

// Storage can be refused (a private window): the screen is then a new one each time.
function read(storage, key) { try { return storage.getItem(key); } catch { return null; } }
function write(storage, key, value) { try { storage.setItem(key, value); } catch { /* a new one next time */ } }
