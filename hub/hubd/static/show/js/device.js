// What kind of device shows the show, and how it has to draw a look.

/** What kind of device this is, as well as the browser says. */
export function deviceName(userAgent) {
  const known = [[/AFT\w+|Silk/, "Fire TV"], [/SMART-TV|Tizen/i, "Samsung TV"], [/Web0S|webOS/i, "LG TV"], [/BRAVIA|Android TV|GoogleTV/i, "TV"],
                 [/iPhone/, "iPhone"], [/iPad/, "iPad"], [/Android/, "Android"], [/Macintosh/, "Mac"], [/Windows/, "Windows PC"], [/Linux|CrOS/, "Linux PC"]];
  return known.find(([pattern]) => pattern.test(userAgent))?.[1] || "screen";
}

/** With a look, some devices draw on an opaque canvas with the <video>s out of the page, others on
 *  a canvas over the <video>s. No way is right for all (measured on the devices, 2026-12-29):
 *  - a Fire TV stick flickers black with the <video>s in the page;
 *  - Chrome on a Mac draws only 30 times a second with them there and misses pictures: 18-20 of 30, not 24-28;
 *  - a Samsung TV doesn't start a video that is out of the page or wholly hidden: every camera change freezes.
 *  Whatever hasn't been tried gets the second: a picture less smooth is better than one that freezes. */
export function drawsWithoutVideos(userAgent) {
  const device = deviceName(userAgent);
  return device === "Fire TV" || (["Mac", "Windows PC", "Linux PC"].includes(device) && /Chrome\//.test(userAgent));
}
