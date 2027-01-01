// A choice in the show view, before the hub has confirmed it. Pure, no DOM.

/** The hub's state as it will be after this choice, for a feed or a screen. A camera comes a moment later:
 *  the hub says when. */
export function withChoice(state, { feed, screen, ...choice }) {
  if (screen && choice.forget) return { ...state, screens: state.screens.filter(one => one.id !== screen) };
  if (screen) return { ...state, screens: state.screens.map(one => (one.id === screen ? { ...one, ...(feed == null ? {} : { feed }), ...choice } : one)) };
  return { ...state, feeds: state.feeds.map(one => (one.number === feed ? { ...one, ...choice, ...(choice.camera ? { auto: false } : {}) } : one)) };
}

/** What people call a feed, and a screen. */
export function feedName({ name, number }) { return name || `feed ${number}`; }
export function screenName({ name, label }) { return name || label; }
