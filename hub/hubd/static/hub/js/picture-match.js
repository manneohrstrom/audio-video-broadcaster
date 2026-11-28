// Match the Pis' picture to a phone from points picked on both (user, 2026-11-28: "in my mobile
// camera this point matches this point in the bookshelf cam ... based on those ... an auto
// adjustment"). It only positions the Pi picture's sliders (warmth, tint, brightness); the
// user checks by eye and tweaks them after.
//
// Each pair is the same matte surface seen by a Pi and by a phone. Around each point the page
// averages a small patch of each picture, in linear light (sRGB levels to the power 2.2). The
// difference between the two is three numbers, each the median over the pairs (so one bad
// point doesn't spoil it), as natural logs:
//
//   red    ln of (phone R/G) / (Pi R/G)
//   blue   ln of (phone B/G) / (Pi B/G)
//   level  ln of (phone luminance) / (Pi luminance)
//
// The Pi's gain multiplies its picture, so the level is corrected by gain × e^level. Its colour
// gains are not that simple: the camera's colour matrix runs after them and mixes the channels,
// so doubling the red gain moved R/G by about 2^2.2 on cam1 (2026-11-16). So each colour step is
// divided by a sensitivity, starting at 2.2 and then measured from the previous step (secant).
// The page repeats: set, new Pi still, measure the same points, until close.

const GAMMA = 2.2;
const CLIP_LEVEL = 250;        // a patch with any channel this high is blown out: no colour to read
const DARK_LEVEL = 15;         // darker than this: mostly noise
export const START_SENSITIVITY = 2.2;
const SENSITIVITY_RANGE = [0.8, 4];
const GAIN_RANGE = [1, 32];
const COLOUR_RANGE = [0.3, 10];
export const DIGITAL_GAIN_FROM = 16;   // the IMX708's analogue gain stops here: above it, more noise
export const CLOSE = Math.log(1.03);   // within 3 % on every number: done
export const ROUNDS = 4;

const clamp = (value, [low, high]) => Math.min(high, Math.max(low, value));
const round3 = value => Math.round(value * 1000) / 1000;

/** An sRGB level (0-255) in linear light. */
export function toLinear(level) {
  return (Math.max(level, 0.5) / 255) ** GAMMA;
}

/** Half the side of the square averaged around a point: 0.3 % of the picture's width (small,
 * because the Pis' wide lens shows a surface much smaller than a phone does). */
export function patchHalf(width) {
  return Math.max(2, Math.round(width * 0.003));
}

/**
 * The patch around (x, y), in 0..1 of the picture, from RGBA pixels (canvas ImageData):
 * { linear: [r, g, b], levels: [r, g, b] (sRGB mean), clipped, dark }.
 */
export function samplePatch(pixels, width, height, x, y) {
  const half = patchHalf(width);
  const cx = Math.round(x * (width - 1)), cy = Math.round(y * (height - 1));
  const sum = [0, 0, 0], linear = [0, 0, 0];
  let count = 0, clipped = 0;
  for (let row = Math.max(0, cy - half); row <= Math.min(height - 1, cy + half); row++) {
    for (let column = Math.max(0, cx - half); column <= Math.min(width - 1, cx + half); column++) {
      const at = (row * width + column) * 4;
      let blown = false;
      for (let c = 0; c < 3; c++) {
        const level = pixels[at + c];
        sum[c] += level;
        linear[c] += toLinear(level);
        if (level >= CLIP_LEVEL) blown = true;
      }
      if (blown) clipped++;
      count++;
    }
  }
  const levels = sum.map(s => s / count);
  return {
    linear: linear.map(s => s / count), levels,
    clipped: clipped / count > 0.1, dark: (levels[0] + levels[1] + levels[2]) / 3 < DARK_LEVEL,
  };
}

const luminance = ([r, g, b]) => 0.2126 * r + 0.7152 * g + 0.0722 * b;

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/** How far the Pi is from the phone over the pairs: { red, blue, level } (natural logs), or null. */
export function difference(piPatches, phonePatches) {
  const pairs = piPatches.map((pi, i) => [pi, phonePatches[i]]).filter(([pi, phone]) => pi && phone);
  if (!pairs.length) return null;
  const logRatio = ([pi, phone], f) => Math.log(f(phone.linear) / f(pi.linear));
  return {
    red: median(pairs.map(pair => logRatio(pair, ([r, g]) => r / g))),
    blue: median(pairs.map(pair => logRatio(pair, ([, g, b]) => b / g))),
    level: median(pairs.map(pair => logRatio(pair, luminance))),
  };
}

/** True when every number is within 3 %. */
export function closeEnough(diff) {
  return Math.abs(diff.red) < CLOSE && Math.abs(diff.blue) < CLOSE && Math.abs(diff.level) < CLOSE;
}

/** The next camera settings: gain for the level, each colour gain for its colour (÷ sensitivity). */
export function nextSettings(settings, diff, sensitivity) {
  const [red, blue] = settings.awb_gains;
  return {
    gain: round3(clamp(settings.gain * Math.exp(diff.level), GAIN_RANGE)),
    awb_gains: [round3(clamp(red * Math.exp(diff.red / sensitivity.red), COLOUR_RANGE)),
                round3(clamp(blue * Math.exp(diff.blue / sensitivity.blue), COLOUR_RANGE))],
  };
}

/** The sensitivity measured from one step: how much the difference moved per log of the gain moved. */
export function measuredSensitivity(before, after, settingsBefore, settingsAfter, sensitivity) {
  const one = (key, index) => {
    const moved = Math.log(settingsAfter.awb_gains[index] / settingsBefore.awb_gains[index]);
    if (Math.abs(moved) < 0.01) return sensitivity[key];
    return clamp((before[key] - after[key]) / moved, SENSITIVITY_RANGE);
  };
  return { red: one("red", 0), blue: one("blue", 1) };
}

/** The difference as people read it: "red +4 %, blue −12 %, brightness +20 %". */
export function differenceText(diff) {
  const percent = value => `${value >= 0 ? "+" : "−"}${Math.abs(Math.round((Math.exp(value) - 1) * 100))} %`;
  return `red ${percent(diff.red)} · blue ${percent(diff.blue)} · brightness ${percent(diff.level)}`;
}
