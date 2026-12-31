// A choice in the show view, before the hub has confirmed it. Pure, no DOM.

/** The hub's state as it will be after this choice. A camera comes a moment later: the hub says when. */
export function withChoice(state, { feed, screen, ...choice }) {
  if (screen) return { ...state, screens: state.screens.map(one => (one.id === screen ? { ...one, ...(feed ? { feed } : {}), ...choice } : one)) };
  if (!feed) return { ...state, ...choice };
  return { ...state, feeds: state.feeds.map(one => (one.number === feed ? { ...one, ...choice, ...(choice.camera ? { auto: false } : {}) } : one)) };
}
