// Which of the show's feeds this screen is on. The hub decides (the show view puts a screen on a
// feed), but it forgets a screen that is closed, so the screen remembers its feed itself: this
// window's own when the page is reloaded, else the one in its address (/screen?feed=3), else the
// last one on this computer.

const KEY = "show-feed";

/** @returns {number | null} */
export function rememberedFeed({ search = location.search, windows = sessionStorage, computer = localStorage } = {}) {
  const found = [read(windows), new URLSearchParams(search).get("feed"), read(computer)].map(Number).find(feed => Number.isInteger(feed) && feed > 0);
  return found || null;
}

export function rememberFeed(feed, { windows = sessionStorage, computer = localStorage } = {}) {
  for (const storage of [windows, computer]) try { storage.setItem(KEY, String(feed)); } catch { /* a private window: the address still works */ }
}

function read(storage) { try { return storage.getItem(KEY); } catch { return null; } }
