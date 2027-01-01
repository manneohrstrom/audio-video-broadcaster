// The shaders of the screens' own effects (art-effects.js). Everything in here has the picture's
// first line at uv.y = 0, as a <video> is uploaded.

export const PAST = { width: 768, height: 432, count: 24 };       // about 0.8 s at 30 pictures a second, 32 MB
export const PAINT = { width: 960, height: 540 };
export const LINES = { width: 640, height: 84 };           // the raster's lines: one row of pixels each
const MOVES_OVER = 2;                  // pictures: movement is seen against the one this far back

export const VERTEX = `#version 300 es
in vec2 corner;
out vec2 uv;
void main() { uv = corner * 0.5 + 0.5; gl_Position = vec4(corner, 0.0, 1.0); }`;

const HEAD = `#version 300 es
precision highp float;
precision highp sampler2DArray;
in vec2 uv;
out vec4 colour;
uniform sampler2D picture;
uniform float seconds;
uniform vec2 size;                                 // of what is drawn, in pixels
const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
vec3 hueTurned(vec3 c, float angle) {              // around the grey axis
  const vec3 k = vec3(0.57735);
  return c * cos(angle) + cross(k, c) * sin(angle) + k * dot(k, c) * (1.0 - cos(angle));
}
`;
const PAST_HEAD = `
uniform sampler2DArray past;
uniform float newest, count, spacing;              // the layer of the last picture, how many there are, seconds between them
vec3 layer(vec2 at, float back) {
  return texture(past, vec3(at, mod(newest - min(back, count - 1.0) + ${PAST.count}.0, ${PAST.count}.0))).rgb;
}
`;

export const SHRINK = `${HEAD}
uniform vec2 apart;
void main() {
  colour = vec4(0.25 * (texture(picture, uv + apart).rgb + texture(picture, uv - apart).rgb
                        + texture(picture, uv + vec2(apart.x, -apart.y)).rgb + texture(picture, uv + vec2(-apart.x, apart.y)).rgb), 1.0);
}`;

export const PAINTING = `${HEAD}${PAST_HEAD}
uniform sampler2D before;
uniform float tunnel, paint, ticks;                // ticks: 1/30 s since the last time
float moved(vec2 at) { return abs(dot(layer(at, 0.0) - layer(at, ${MOVES_OVER}.0), LUMA)); }
void main() {
  vec2 from = uv;
  if (tunnel > 0.0) {                              // what was nearer the middle, turned a little
    vec2 wide = vec2(1.7778, 1.0);
    vec2 middle = vec2(0.5) + 0.06 * vec2(sin(seconds * 0.11), cos(seconds * 0.17));
    float turn = ticks * 0.022 * tunnel * sin(seconds * 0.07), zoom = pow(1.0 - 0.035 * tunnel, ticks);
    vec2 p = (uv - middle) * wide * zoom;
    from = middle + vec2(p.x * cos(turn) - p.y * sin(turn), p.x * sin(turn) + p.y * cos(turn)) / wide;
  }
  float inside = step(0.0, min(min(from.x, from.y), min(1.0 - from.x, 1.0 - from.y)));
  vec3 kept = texture(before, from).rgb * inside;
  if (tunnel > 0.0) kept = hueTurned(kept, ticks * 0.05 * (0.4 + tunnel));
  float stays = max(tunnel > 0.0 ? 0.90 + 0.065 * tunnel : 0.0, paint > 0.0 ? 0.90 + 0.085 * paint : 0.0);
  kept = max(kept * pow(stays, ticks) - 1.5 / 255.0 * ticks, 0.0);      // the last bit: 8 bits would never get to black

  vec2 d = vec2(0.003, 0.0053);                    // the movement, a little blurred: a camera's noise moves too
  float m = 0.4 * moved(uv) + 0.15 * (moved(uv + d) + moved(uv - d) + moved(uv + vec2(d.x, -d.y)) + moved(uv + vec2(-d.x, d.y)));
  m = smoothstep(0.035, 0.16, m);
  vec3 now = layer(uv, 0.0);                       // its colour: by place and time, more of the room's own in the tunnel
  float light = dot(now, LUMA), hue = seconds * 0.05 + uv.x * 0.45 + 0.35 * light;
  vec3 fresh = (0.55 + 0.45 * cos(6.2832 * (hue + vec3(0.0, 0.33, 0.67)))) * (0.45 + 0.75 * sqrt(light));
  if (paint <= 0.0) fresh = mix(now * 1.25, fresh, 0.65);
  colour = vec4(clamp(max(kept, fresh * m), 0.0, 1.0), 1.0);
}`;

export const MEMORY = `${HEAD}${PAST_HEAD}
uniform sampler2D painting;
uniform float lag, slit, tunnel, paint, solarise;
vec3 nowSharp, nowSmall;
// The picture some seconds ago. Only what has changed since is taken from the small old pictures.
vec3 ago(float howLong) {
  if (howLong <= 0.0 || count < 2.0) return nowSharp;
  float back = howLong / spacing, whole = floor(back);
  vec3 then = mix(layer(uv, whole), layer(uv, whole + 1.0), back - whole), off = abs(then - nowSmall);
  return mix(nowSharp, then, smoothstep(0.012, 0.05, max(off.r, max(off.g, off.b))));
}
void main() {
  nowSharp = texture(picture, uv).rgb;
  nowSmall = layer(uv, 0.0);
  // Waves of earlier and later, wandering down the picture: steeper than one slope over its whole height.
  float late = slit > 0.0 ? slit * 0.36 * (1.0 - cos(6.2832 * (uv.y * 1.6 - seconds * 0.06))) : 0.0;
  vec3 c;
  if (lag > 0.0) {                                 // the distances breathe, so it's never the same twice
    float step1 = (0.03 + 0.17 * lag) * (1.0 + 0.35 * sin(seconds * 0.43)), step2 = (0.03 + 0.17 * lag) * (1.0 + 0.35 * sin(seconds * 0.31 + 2.0));
    c = vec3(ago(late).r, ago(late + step1).g, ago(late + step1 + step2).b);
  } else c = ago(late);
  if (solarise > 0.0) {
    vec3 folded = 0.5 - 0.5 * cos(6.2832 * (c * vec3(1.0, 1.12, 1.25) + 0.16 * sin(seconds * vec3(0.13, 0.17, 0.11) + vec3(0.0, 2.0, 4.0))));
    c = mix(c, folded, solarise);
  }
  if (paint > 0.0) c = mix(c, vec3(dot(c, LUMA)) * vec3(0.20, 0.22, 0.30), 0.55 + 0.45 * paint);
  if (tunnel > 0.0 || paint > 0.0) {
    vec3 on = texture(painting, uv).rgb * (paint > 0.0 ? 1.0 : 0.5 + 0.5 * tunnel);
    c = 1.0 - (1.0 - c) * (1.0 - on);
  }
  colour = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;

// The dark of one camera is open to another one behind it.
export const KEY = `${HEAD}
uniform sampler2D other;
uniform float key, amount;                         // amount: fades the other camera in and out
uniform vec2 fit;                                  // how much of it is used each way, so that it fills the picture
void main() {
  vec3 front = texture(picture, uv).rgb;
  vec2 d = 2.5 / size;                             // a little blurred: a camera's noise would make the edges crawl
  vec3 around = 0.25 * (texture(picture, uv + d).rgb + texture(picture, uv - d).rgb
                        + texture(picture, uv + vec2(d.x, -d.y)).rgb + texture(picture, uv + vec2(-d.x, d.y)).rgb);
  float light = dot(mix(front, around, 0.7), LUMA), limit = 0.06 + 0.44 * key;
  float open = (1.0 - smoothstep(limit * 0.7, limit * 1.15, light)) * amount;
  colour = vec4(mix(front, texture(other, (uv - 0.5) * fit + 0.5).rgb, open), 1.0);
}`;

// The raster, in two steps: first each line's colours, and in alpha how bright it is ...
export const SCAN = `${HEAD}
void main() {
  vec3 sum = vec3(0.0);
  for (int x = -1; x <= 1; x++) for (int y = -1; y <= 1; y++)
    sum += texture(picture, uv + vec2(float(x) * ${(0.9 / LINES.width).toFixed(6)}, float(y) * ${(0.33 / LINES.height).toFixed(6)})).rgb;
  sum /= 9.0;
  colour = vec4(sum, dot(sum, LUMA));
}`;

// ... then the lines, each lifted where it is bright.
export const RASTER = `${HEAD}
uniform sampler2D lines;
uniform float raster;
void main() {
  const float count = ${LINES.height}.0;
  float rise = 0.02 + 0.12 * raster, pixel = 1.0 / size.x, width = 0.55 * size.y / 1080.0 + 0.35;
  float first = floor(uv.y * count - 0.5);
  vec3 sum = texture(picture, uv).rgb * 0.30 * (1.0 - raster);
  for (int i = 0; i < 14; i++) {                   // the lines from here down that can reach this high
    float y = (first + float(i) + 0.5) / count;
    if (y > 1.0 || y - uv.y > rise + 1.0 / count) break;
    if (y < 0.0) continue;
    vec4 here = texture(lines, vec2(uv.x, y));
    float slope = (texture(lines, vec2(uv.x + 2.0 * pixel, y)).a - here.a) * rise * size.y * 0.5;
    float off = abs(uv.y - (y - rise * here.a)) * size.y / sqrt(1.0 + slope * slope);
    float glows = 1.0 - smoothstep(width, width + 1.0, off) + 0.22 * exp(-off * 0.35 * 1080.0 / size.y);
    float most = max(here.r, max(here.g, here.b));
    sum += here.rgb / max(most, 0.04) * (0.16 + 0.78 * sqrt(here.a)) * glows;
  }
  colour = vec4(clamp(sum, 0.0, 1.0), 1.0);
}`;

// A slice of the picture, mirrored around the middle. It turns, and where it is taken from wanders.
export const KALEIDOSCOPE = `${HEAD}
uniform float kaleido;
void main() {
  vec2 wide = vec2(size.x / size.y, 1.0), p = (uv - 0.5) * wide + 1e-5;
  float slice = 3.14159 / (3.0 + floor(kaleido * 6.0 + 0.5));
  float angle = mod(atan(p.y, p.x) + seconds * 0.03, 2.0 * slice);
  angle = min(angle, 2.0 * slice - angle) + seconds * 0.021;
  vec2 middle = vec2(0.5 + 0.20 * sin(seconds * 0.053), 0.48 + 0.12 * sin(seconds * 0.071 + 1.0));
  vec2 at = middle + length(p) * 0.85 * vec2(cos(angle), sin(angle)) / wide;
  colour = vec4(texture(picture, 1.0 - abs(mod(at, 2.0) - 1.0)).rgb, 1.0);      // past an edge: back again
}`;

// Oil and water on an overhead projector: blobs with dark rims, and the picture bent by them.
export const LIQUID = `${HEAD}
uniform float liquid;
void main() {
  vec2 wide = vec2(size.x / size.y, 1.0), start = (uv - 0.5) * wide * 2.0, p = start;
  float t = seconds * 0.09;
  for (int i = 0; i < 4; i++) {
    float k = float(i);
    p += 0.62 * sin(p.yx * vec2(1.55, 1.25) * (1.0 + 0.32 * k) + t * vec2(1.0, -0.8) * (1.0 + 0.2 * k) + vec2(1.3, 2.1) * k);
  }
  float oil = sin(p.x * 1.6 + t) * cos(p.y * 1.5 - t * 0.7), rim = smoothstep(0.0, 0.16, abs(oil));
  float other = 0.5 + 0.5 * sin(p.x * 0.9 - p.y * 1.1 + t * 1.3);
  vec3 warm = mix(vec3(1.0, 0.16, 0.08), vec3(1.0, 0.66, 0.06), other), cold = mix(vec3(0.05, 0.28, 0.95), vec3(0.62, 0.08, 0.85), other);
  vec3 ink = mix(cold, warm, step(0.0, oil)) * (0.25 + 0.75 * rim) * (0.72 + 0.4 * abs(oil));
  vec3 c = texture(picture, clamp(uv + (p - start) * 0.014 * liquid * rim, 0.0, 1.0)).rgb;
  float light = dot(c, LUMA);
  vec3 lit = mix(vec3(light), c, 0.35) * ink * 2.3 + ink * 0.16;       // the light falls on the room, and a little on the air
  colour = vec4(clamp(mix(c, lit, 0.15 + 0.85 * liquid), 0.0, 1.0), 1.0);
}`;
