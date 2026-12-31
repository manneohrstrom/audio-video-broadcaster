// What the toasts say (user, 2026-12-31: the strip under the menu bar moved the page around).
// Plain data, so it can be tested; components/Toasts.js draws it.
//
// A notice: { id, text, stays, from }. Confirmations go by themselves; problems and warnings
// (stays) wait for the close mark, or for the moment they no longer apply.

const LEAST_MS = 3500, MS_PER_LETTER = 50, MOST_MS = 10000;

/** How long a confirmation is up: long enough to read it. */
export const readingTimeMs = text => Math.min(MOST_MS, LEAST_MS + MS_PER_LETTER * text.length);

/** The list with one more notice at the end; the same words again take the old one's place. */
export const withNotice = (notices, notice) =>
  [...notices.filter(other => other.text !== notice.text), notice];

export const withoutNotice = (notices, id) => notices.filter(notice => notice.id !== id);

/** What came from one place no longer applies: "no cameras online" (from "rig") is over once REC is pressed again. */
export const withoutFrom = (notices, from) => notices.filter(notice => notice.from !== from);

export const NO_HUB_AFTER = 3;            // missed answers in a row, one a second: a single one is only Wi-Fi

/** The notices the hub's state makes by itself. Each is there while it's true; its id says
 * which one it is, so closing it lasts until there is something else to say. */
export function stateNotices(status, missedAnswers) {
  const notices = [];
  if (missedAnswers >= NO_HUB_AFTER) {
    notices.push({ id: "no-hub", stays: true, text: "Can't reach the hub. Unplugged? Rebooting? Sulking? Trying again every second." });
  }
  if (status && status.message) {
    const take = (status.take || {}).take_id || "";
    notices.push({ id: `hub/${take}/${status.message}`, stays: true, warning: true, text: status.message });
  }
  return notices;
}
