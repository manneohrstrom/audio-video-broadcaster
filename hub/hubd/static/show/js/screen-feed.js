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

const SOUND_KEY = "show-sound-ms";

/** How much later this computer's sound is played than the picture (its TV or speaker has a delay of its
 *  own), as set in the show view. The hub forgets it in the same way. @returns {number} */
export function rememberedSoundMs(computer = localStorage) {
  const ms = Number(read(computer, SOUND_KEY));
  return Number.isInteger(ms) ? ms : 0;
}

export function rememberSoundMs(ms, computer = localStorage) {
  try { computer.setItem(SOUND_KEY, String(ms)); } catch { /* until the page is reloaded, then */ }
}

function read(storage, key = KEY) { try { return storage.getItem(key); } catch { return null; } }
