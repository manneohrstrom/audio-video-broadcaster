// The ways from one shot to the next of the 1970s' films and television (user, 2027-01-01), for the
// screens: "70s cuts". Every change of camera gets another one. The last shot stands still in them, as
// it was at the cut: a screen has only one camera at a time, and that saves it a second one.
import { HEAD } from "./art-shaders.js";

/** In the shader's order; seconds at half strength. */
export const FILM_CUTS = [
  { name: "whip pan", lasts: 0.55 },           // the camera swings away, and lands on the new shot
  { name: "crash zoom", lasts: 0.7 },          // into the old one, and back out of the new
  { name: "film burn", lasts: 1.2 },           // light gets to the film: orange, then white
  { name: "panels", lasts: 2.2 },              // the new shot in a split screen, whose parts then become one
  { name: "soft wipe", lasts: 1.1 },           // slanted, round like a clock, or an opening iris
  { name: "focus pull", lasts: 1.4 },
  { name: "slipped film", lasts: 1.2 },        // the projector loses a frame, and its line is seen
  { name: "stripes", lasts: 1.7 },             // a frozen, printed picture, wiped away in brown, orange and cream
];

/** Any number from 0 to 1 that belongs to this one. */
function luckOf(whole) {
  let n = Math.imul(whole ^ (whole >>> 15), 0x2c1b3c6d);
  n = Math.imul(n ^ (n >>> 12), 0x297a2d39);
  return ((n ^ (n >>> 15)) >>> 0) / 2 ** 32;
}

/** How to cut at this moment. It decides, so that screens side by side do the same.
 *  @param {number} moment of the change, on the hub's clock @param {number} [last] the kind before: not the same again
 *  @returns {{ kind: number, luck: number }} luck: 0 to 1, for which way it goes */
export function filmCutAt(moment, last = -1) {
  const whole = Math.round(moment * 1000) % 2 ** 31, kind = Math.floor(luckOf(whole) * FILM_CUTS.length);
  return { kind: kind === last ? (kind + 1) % FILM_CUTS.length : kind, luck: luckOf(whole + 1) };
}

/** @param {number} kind @param {number} strength 0 to 1 */
export function filmCutSeconds(kind, strength) { return FILM_CUTS[kind].lasts * (0.5 + strength); }

export const FILM_CUT = `${HEAD}
uniform sampler2D before;                          // the last shot, as it was at the cut
uniform int kind;
uniform float done, luck;
#define UNIT (min(size.x, size.y) / size)          // the short side, in uv
float chance(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
float ease(float t) { t = clamp(t, 0.0, 1.0); return t * t * (3.0 - 2.0 * t); }
vec2 mirrored(vec2 at) { return 1.0 - abs(1.0 - mod(at, 2.0)); }
vec3 last(vec2 at) { return texture(before, mirrored(at)).rgb; }
vec3 next(vec2 at) { return texture(picture, mirrored(at)).rgb; }
vec3 shot(vec2 at, bool second) { return second ? next(at) : last(at); }
float clouds(vec2 p) {
  float sum = 0.0, much = 0.5;
  for (int i = 0; i < 4; i++) {
    vec2 cell = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    sum += much * mix(mix(chance(cell), chance(cell + vec2(1.0, 0.0)), f.x), mix(chance(cell + vec2(0.0, 1.0)), chance(cell + 1.0), f.x), f.y);
    p = p * 2.03 + 17.0;
    much *= 0.5;
  }
  return sum;
}

// Whip pan and crash zoom: faster and faster to the cut, then slower; smeared as far as it moves in a picture.
vec3 swung(bool zooms) {
  bool second = done >= 0.5;
  float near = second ? 2.0 * (1.0 - done) : 2.0 * done, way = (luck < 0.5 ? -1.0 : 1.0) * (second ? -1.0 : 1.0);
  vec2 middle = 0.5 + 0.12 * vec2(luck - 0.5, 0.0);
  vec3 sum = vec3(0.0);
  for (int i = 0; i < 18; i++) {
    float along = (float(i) + chance(gl_FragCoord.xy)) / 18.0 - 0.5;
    vec2 at = zooms ? middle + (uv - middle) / ((1.0 + 3.0 * near * near * near) * (1.0 + 0.55 * along * near * near))
                    : uv + vec2(way * 1.5 * near * near * near + 0.5 * along * near * near, 0.006 * near * sin(done * 40.0));
    sum += shot(at, second);
  }
  return sum / 18.0;
}

vec3 burnt() {
  float near = 1.0 - abs(2.0 * done - 1.0), swell = near * near * (1.4 - 0.4 * near), side = luck < 0.5 ? uv.x : 1.0 - uv.x;
  float flames = clouds((uv - 0.5) / UNIT * 2.2 + vec2(luck * 50.0, done * 2.5));
  float heat = swell * 2.1 - side * 0.9 * sqrt(swell) * (1.0 - swell) + (flames - 0.5) * 3.2 * sqrt(swell);
  vec3 light = vec3(1.0, 0.30, 0.04) * smoothstep(0.1, 0.9, heat) + vec3(0.0, 0.45, 0.10) * smoothstep(0.6, 1.5, heat)
               + vec3(0.0, 0.17, 0.50) * smoothstep(1.3, 2.3, heat);
  return 1.0 - (1.0 - mix(last(uv), next(uv), smoothstep(0.45, 0.55, done))) * (1.0 - light);
}

// Six parts that open one after another, each with the whole new shot in it; then they grow into one.
vec3 panels() {
  bool tall = size.x < size.y;
  vec2 at = tall ? uv.yx : uv, unit = tall ? UNIT.yx : UNIT;
  float one = 0.28 + 0.12 * luck, two = 0.64 + 0.10 * fract(luck * 7.0);
  float column = at.x < one ? 0.0 : at.x < two ? 1.0 : 2.0, across = column == 1.0 ? 0.62 : 0.40 + 0.1 * fract(luck * 13.0 + column * 0.4);
  float row = at.y < across ? 0.0 : 1.0;
  vec2 low = vec2(column == 0.0 ? 0.0 : column == 1.0 ? one : two, row == 0.0 ? 0.0 : across);
  vec2 high = vec2(column == 0.0 ? one : column == 1.0 ? two : 1.0, row == 0.0 ? across : 1.0);
  float turn = fract(luck * 5.0 + column * 0.382 + row * 0.55), which = chance(vec2(column + 3.0, row + floor(luck * 50.0)));
  float opens = ease((done - 0.40 * turn) / 0.16), grows = ease((done - 0.66) / 0.32);
  vec2 along = (at - low) / (high - low), edge = min(at - low, high - at) / unit;
  float place = which < 0.25 ? along.x : which < 0.5 ? 1.0 - along.x : which < 0.75 ? along.y : 1.0 - along.y;
  vec2 whole = 0.5 + (at - 0.5 * (low + high)) / max(high.x - low.x, high.y - low.y);
  vec2 from = mix(whole, at, grows);
  vec3 c = place < opens ? next(tall ? from.yx : from) : last(uv);
  float gap = 0.007 * ease(done / 0.1) * (1.0 - grows);
  return c * smoothstep(gap - 0.0015, gap, min(edge.x, edge.y) + 0.0001);
}

vec3 wiped() {
  vec2 p = (uv - 0.5) / UNIT, corner = 0.5 / UNIT;
  float pick = fract(luck * 3.0), place;
  if (luck < 0.34) {                               // slanted
    vec2 way = vec2(pick < 0.5 ? 1.0 : -1.0, 0.45);
    place = 0.5 + 0.5 * dot(p, way) / dot(corner, abs(way));
  } else if (luck < 0.67) place = fract(atan(pick < 0.5 ? p.x : -p.x, -p.y) / 6.28319);       // like a clock's hand
  else place = length(p) / length(corner);         // an iris
  float front = ease(done) * 1.07;
  return mix(last(uv), next(uv), 1.0 - smoothstep(front - 0.07, front, place));
}

// Out of focus as a lens does it: lamps become discs.
vec3 pulled() {
  float soft = smoothstep(0.0, 0.5, done) * (1.0 - smoothstep(0.5, 1.0, done)), over = smoothstep(0.38, 0.62, done), all = 0.0;
  vec2 centred = 0.5 + (uv - 0.5) * (1.0 - 0.06 * soft);
  vec3 sum = vec3(0.0);
  float turned = 6.28319 * chance(gl_FragCoord.xy);
  for (int i = 0; i < 32; i++) {
    float angle = float(i) * 2.39996 + turned;
    vec2 at = centred + vec2(cos(angle), sin(angle)) * sqrt((float(i) + 0.5) / 32.0) * 0.06 * soft * UNIT;
    vec3 c = over <= 0.0 ? last(at) : over >= 1.0 ? next(at) : mix(last(at), next(at), over);
    float weight = 1.0 + 12.0 * soft * pow(dot(c, LUMA), 4.0);
    sum += c * weight;
    all += weight;
  }
  return sum / all;
}

// The strip of film: the last shot, the line between two pictures, the new one.
vec3 strip(vec2 at) {
  const float line = 0.07;
  if (at.y < 1.0) return last(at);
  at.y -= 1.0 + line;
  return at.y < 0.0 || at.y > 1.0 ? vec3(0.012, 0.008, 0.006) : next(at);
}
vec3 slipped() {
  float swings = exp(-3.4 * done) * (1.0 - done), at = 1.0 - swings * cos(9.0 * done), fast = 0.07 * exp(-5.0 * done) * smoothstep(0.0, 0.04, done);
  vec3 sum = vec3(0.0);
  for (int i = 0; i < 8; i++) {
    float along = (float(i) + chance(gl_FragCoord.xy)) / 8.0 - 0.5;
    sum += strip(uv + vec2(0.008 * swings * sin(done * 70.0), at * 1.07 + fast * along));
  }
  return sum / 8.0;
}

vec3 striped() {
  vec3 c = last(uv), inks[5] = vec3[5](vec3(0.27, 0.13, 0.08), vec3(0.72, 0.22, 0.09), vec3(0.91, 0.45, 0.10), vec3(0.95, 0.70, 0.22), vec3(0.96, 0.89, 0.74));
  float light = sqrt(dot(c, LUMA)) * 3.4;
  vec3 print = mix(inks[0] * 0.5, inks[1], smoothstep(0.75, 0.85, light));
  print = mix(print, inks[3], smoothstep(1.55, 1.65, light));
  print = mix(print, inks[4], smoothstep(2.3, 2.4, light));
  c = mix(c, print, ease(done / 0.14));
  vec2 p = (uv - 0.5) / UNIT, corner = 0.5 / UNIT, way = vec2(luck < 0.5 ? 1.0 : -1.0, 0.4);
  float place = 0.5 + 0.5 * dot(p, way) / dot(corner, abs(way));
  float in5 = (ease((done - 0.28) / 0.72) * 1.45 - place) / 0.44 * 5.0;
  for (int i = 0; i < 6; i++) c = mix(c, i < 5 ? inks[i] : next(uv), smoothstep(0.0, 0.03, in5 - float(i)));
  return c;
}

void main() {
  vec3 c = kind == 0 ? swung(false) : kind == 1 ? swung(true) : kind == 2 ? burnt() : kind == 3 ? panels() : kind == 4 ? wiped()
           : kind == 5 ? pulled() : kind == 6 ? slipped() : striped();
  colour = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;
