// Tells the hub every few seconds what this screen gets and what it shows, for the monitor's
// signal map (hub/hubd/traffic.py). Nothing here affects the picture.

/** What kind of device this is, as well as the browser says. */
export function deviceName(userAgent) {
  const known = [[/AFT\w+|Silk/, "Fire TV"], [/SMART-TV|Tizen/i, "Samsung TV"], [/Web0S|webOS/i, "LG TV"], [/BRAVIA|Android TV|GoogleTV/i, "TV"],
                 [/iPhone/, "iPhone"], [/iPad/, "iPad"], [/Android/, "Android"], [/Macintosh/, "Mac"], [/Windows/, "Windows PC"], [/Linux|CrOS/, "Linux PC"]];
  return known.find(([pattern]) => pattern.test(userAgent))?.[1] || "screen";
}

/** The rates between two readings of the same connections. height: of the picture it draws, null without a look.
 *  @param {any} before @param {any} now readings: { at, camera, painted, height, streams: [{ id, stats }] } */
export function measure(before, now) {
  const report = { camera: now.camera, mbps: 0, sent_fps: null, shown_fps: null, lost_percent: null, height: now.height ?? null };
  if (!before) return report;
  for (const { id, stats } of now.streams) {
    const earlier = before.streams.find(one => one.id === id)?.stats;
    if (!stats || !earlier || earlier.connection !== stats.connection || stats.at <= earlier.at) continue;
    const seconds = (stats.at - earlier.at) / 1000, grown = key => Math.max(0, stats[key] - earlier[key]);
    report.mbps += grown("bytes") * 8 / 1e6 / seconds;
    if (id !== now.camera) continue;
    const packets = grown("packets") + grown("lost");
    report.lost_percent = packets ? 100 * grown("lost") / packets : 0;
    report.sent_fps = grown("received") / seconds;
    report.shown_fps = Math.max(0, grown("decoded") - grown("dropped")) / seconds;
    if (now.painted !== null && before.painted !== null && before.camera === now.camera) {
      report.shown_fps = Math.min(report.shown_fps, (now.painted - before.painted) / ((now.at - before.at) / 1000));
    }
  }
  for (const key of ["mbps", "sent_fps", "shown_fps", "lost_percent"]) if (report[key] !== null) report[key] = Math.round(report[key] * 10) / 10;
  return report;
}

/** @param {number} ms @param {string} screen this screen's id @param {() => object} read */
export function reportEvery(ms, screen, read) {
  const device = deviceName(navigator.userAgent);
  let before = null;
  setInterval(() => {
    const now = { at: performance.now(), ...read() };
    const report = measure(before, now);
    before = now;
    fetch("/api/show/screen", { method: "POST", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ screen, device, hidden: document.hidden, ...report }), signal: AbortSignal.timeout(4000) }).catch(() => {});
  }, ms);
}
