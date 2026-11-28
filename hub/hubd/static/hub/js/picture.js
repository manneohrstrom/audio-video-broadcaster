// The Pis' picture (docs/colour-plan.md, user 2026-11-28): one gain and one pair of colour
// gains for all four, set by eye on the cameras view against the phones. The sliders work in
// stops (powers of two), so a step looks the same size wherever the slider is:
//
//   warmth      log2(red / blue): more red and less blue is warmer (amber), the other way cooler
//   tint        log2(red × blue) / 2: both up is magenta, both down green (green has no gain of
//               its own on the Pi: it is the reference the other two are measured against)
//   brightness  log2(gain)
//
// So red = 2^(tint + warmth / 2) and blue = 2^(tint − warmth / 2).

/** Each slider: its range in stops, and the words at its ends. Ranges keep the gains inside
 * what hubd takes (colour gains 0.3 to 10, gain 1 to 32). */
export const SLIDERS = [
  { key: "warmth", label: "warmth", min: -3, max: 0.5, step: 0.02, low: "cooler", high: "warmer" },
  { key: "tint", label: "tint", min: 0, max: 2.2, step: 0.02, low: "green", high: "magenta" },
  { key: "brightness", label: "brightness", min: 0, max: 5, step: 0.02, low: "darker", high: "brighter" },
];

const GAIN_RANGE = [1, 32];
const COLOUR_RANGE = [0.3, 10];

const clamp = (value, [low, high]) => Math.min(high, Math.max(low, value));
const round3 = value => Math.round(value * 1000) / 1000;

/** Camera settings { gain, awb_gains: [red, blue] } → slider positions, or null if unset. */
export function slidersFrom(settings) {
  if (!settings || !settings.gain || !settings.awb_gains) return null;
  const [red, blue] = settings.awb_gains;
  return { warmth: Math.log2(red / blue), tint: Math.log2(red * blue) / 2, brightness: Math.log2(settings.gain) };
}

/** Slider positions → the camera settings hubd takes. */
export function settingsFrom({ warmth, tint, brightness }) {
  return {
    gain: round3(clamp(2 ** brightness, GAIN_RANGE)),
    awb_gains: [round3(clamp(2 ** (tint + warmth / 2), COLOUR_RANGE)), round3(clamp(2 ** (tint - warmth / 2), COLOUR_RANGE))],
  };
}

/** The picture the Pis share: the first Pi's settings, and whether the others differ from it. */
export function sharedPicture(cameraSettings, cameras) {
  const set = cameras.map(cam => (cameraSettings || {})[cam]).filter(s => s && s.gain && s.awb_gains);
  if (!set.length) return { settings: null, mixed: false };
  const key = s => `${s.gain}/${s.awb_gains.join("/")}`;
  return { settings: { gain: set[0].gain, awb_gains: set[0].awb_gains }, mixed: set.some(s => key(s) !== key(set[0])) };
}

/** One camera's picture for the monitor: "gain 10.1 · red 1.27 · blue 3.19". */
export function pictureText(settings) {
  if (!settings || !settings.gain || !settings.awb_gains) return "camera defaults";
  return `gain ${settings.gain.toFixed(1)} · red ${settings.awb_gains[0].toFixed(2)} · blue ${settings.awb_gains[1].toFixed(2)}`;
}
