// The shaders of the screens' own effects (art-effects.js). Everything in here has the picture's
// first line at uv.y = 0, as a <video> is uploaded. The sizes are for a landscape picture: for an upright
// one, PAST, PAINT, FLOW and WAVED stand upright too (art-effects.js).

export const PAST = { width: 768, height: 432, count: 24 };       // about 0.8 s at 30 pictures a second, 32 MB
export const PAINT = { width: 960, height: 540 };
export const LINES = { width: 640, height: 84 };           // the raster's lines: one row of pixels each
export const FLARE = { width: 480, height: 270 };          // the lamps' streaks: as soft as that
export const FLOW = { width: 60, height: 34 };             // where the picture moves, in blocks as a video codec has them
export const WAVED = { width: FLOW.width * 8, height: FLOW.height * 8 };          // melt: 8 x 8 waves for each block
const FLOW_MOST = 24;                  // pixels of the small pictures: the most a block can have moved
const MOVES_OVER = 2;                  // pictures: movement is seen against the one this far back

export const VERTEX = `#version 300 es
in vec2 corner;
out vec2 uv;
void main() { uv = corner * 0.5 + 0.5; gl_Position = vec4(corner, 0.0, 1.0); }`;

export const HEAD = `#version 300 es
precision highp float;
precision highp sampler2DArray;
in vec2 uv;
out vec4 colour;
uniform sampler2D picture;
uniform float seconds;
uniform vec2 size;                                 // of the whole picture, in pixels
uniform vec2 pastSize, blocks;                     // PAST and FLOW, as they are now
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
    vec2 wide = vec2(size.x / size.y, 1.0);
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

  vec2 d = 2.3 / pastSize;                    // the movement, a little blurred: a camera's noise moves too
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

// Streaks, in three steps: the small bright things (a lamp, not a lit wall) ...
export const LAMPS = `${HEAD}
float bright(vec2 at) { return smoothstep(0.72, 0.98, dot(texture(picture, at).rgb, LUMA)); }
void main() {
  vec2 d = vec2(0.5) / vec2(${FLARE.width}.0, ${FLARE.height}.0);
  vec3 c = 0.25 * (texture(picture, uv + d).rgb + texture(picture, uv - d).rgb
                   + texture(picture, uv + vec2(d.x, -d.y)).rgb + texture(picture, uv + vec2(-d.x, d.y)).rgb);
  float around = 0.0;                              // light further up and down, or to the sides: then it's a wall
  for (int i = 0; i < 8; i++) {
    float a = float(i) * 0.7854;
    around += bright(uv + vec2(cos(a), sin(a)) * 0.075 * min(size.x, size.y) / size) / 8.0;
  }
  float lamp = 1.0 - smoothstep(0.12, 0.5, around);
  colour = vec4(c * smoothstep(0.78, 0.98, dot(c, LUMA)) * lamp, 1.0);
}`;

// ... drawn out sideways, twice: near, then far ...
export const DRAW_OUT = `${HEAD}
uniform sampler2D lines;
uniform float reach;                               // between two places it looks at, in uv
void main() {
  vec3 sum = vec3(0.0);
  float whole = 0.0;
  for (int i = -12; i <= 12; i++) {
    float weight = exp(-abs(float(i)) * 0.20);
    sum += texture(lines, uv + vec2(float(i) * reach, 0.0)).rgb * weight;
    whole += weight;
  }
  colour = vec4(sum / whole * 2.0, 1.0);
}`;

// ... and laid over the picture, blue as a coated lens makes them.
export const STREAK = `${HEAD}
uniform sampler2D lines;
uniform float streak;
void main() {
  vec3 c = texture(picture, uv).rgb, light = texture(lines, uv).rgb;
  float much = dot(light, LUMA);
  vec3 flare = mix(vec3(0.16, 0.42, 1.0), vec3(0.75, 0.88, 1.0), smoothstep(0.3, 1.0, much)) * much * (0.9 + 1.6 * streak);
  colour = vec4(1.0 - (1.0 - c) * (1.0 - flare / (1.0 + 0.45 * flare)), 1.0);      // it never blots out what is behind
}`;

// Two inks on cream paper, each with its own dots and not quite in the same place.
export const RISO = `${HEAD}
uniform float riso;
float dots(vec2 pixel, float angle, float cell, float ink) {
  vec2 at = mat2(cos(angle), sin(angle), -sin(angle), cos(angle)) * pixel * 6.2832 / cell;
  float screen = 0.5 + 0.25 * (cos(at.x) + cos(at.y)), soft = 1.1 / cell;
  return smoothstep(screen - soft, screen + soft, ink * 1.06 - 0.02);
}
vec3 lifted(vec2 at) { return pow(texture(picture, at).rgb, vec3(0.52)); }      // ink on paper needs a lighter picture
void main() {
  vec2 pixel = uv * size;
  float cell = max((5.0 + 8.0 * riso) * min(size.x, size.y) / 1080.0, 4.0);
  vec2 off = (vec2(2.6, -1.6) + 1.2 * vec2(sin(seconds * 0.21), cos(seconds * 0.17))) / 1080.0 * min(size.x, size.y) / size;
  vec3 first = lifted(uv), second = lifted(uv + off);
  float blue = dots(pixel, 0.262, cell, smoothstep(0.02, 0.95, 1.0 - dot(first, vec3(0.62, 0.33, 0.05))));
  float coral = dots(pixel, 1.309, cell, smoothstep(0.05, 0.95, 1.0 - dot(second, vec3(0.0, 0.55, 0.45))));
  float speck = fract(sin(dot(floor(pixel), vec2(12.9898, 78.233))) * 43758.5453);      // ink doesn't cover evenly
  vec3 paper = vec3(0.965, 0.945, 0.885);
  vec3 c = paper * mix(vec3(1.0), vec3(1.0, 0.36, 0.33), coral * (0.93 + 0.07 * speck)) * mix(vec3(1.0), vec3(0.04, 0.36, 0.72), blue * (0.91 + 0.09 * speck));
  colour = vec4(mix(texture(picture, uv).rgb, c, min(1.0, 0.55 + riso)), 1.0);
}`;

// Melt: what a video decoder shows that has missed the start of a shot. It has the last shot's picture, and
// is only told what changes: which way each block moves, and a correction to it in cosines (DCT), 8 x 8 to
// a block as in JPEG, rounded roughly at first and finer as time goes. What comes out is what the next
// picture is made from, so every mistake is carried along until a correction reaches it.
//
// Which way each block has moved since the last picture, by least squares over the block ...
export const FLOWING = `${HEAD}${PAST_HEAD}
float grey(vec2 at, float back) { return dot(layer(at, back), LUMA); }
void main() {
  vec2 pixel = 1.0 / pastSize, block = 1.0 / blocks;
  float xx = 0.0004, yy = 0.0004, xy = 0.0, xt = 0.0, yt = 0.0;
  for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) {
    vec2 at = uv + (vec2(float(i), float(j)) / 5.0 - 0.5) * block * 1.5, dx = vec2(2.0 * pixel.x, 0.0), dy = vec2(0.0, 2.0 * pixel.y);
    float x = (grey(at + dx, 1.0) - grey(at - dx, 1.0)) * 0.25, y = (grey(at + dy, 1.0) - grey(at - dy, 1.0)) * 0.25, t = grey(at, 0.0) - grey(at, 1.0);
    xx += x * x; yy += y * y; xy += x * y; xt += x * t; yt += y * t;
  }
  vec2 moved = vec2(xy * yt - yy * xt, xy * xt - xx * yt) / (xx * yy - xy * xy);
  moved *= smoothstep(0.25, 0.8, length(moved));       // a camera's noise isn't movement
  colour = vec4((clamp(moved / ${FLOW_MOST}.0, -1.0, 1.0) * 127.0 + 128.0) / 255.0, 0.0, 1.0);
}`;

// ... how far each block has come: 0 at the cut, 1 when it is the new shot. They don't all take as long ...
const COMING = `
uniform float done;                                // 0 to 1: of the whole melt
vec2 cellOf(vec2 at) { return floor(at * blocks); }
float chance(vec2 cell) { return fract(sin(dot(cell, vec2(127.1, 311.7))) * 43758.5453); }
float coming(vec2 cell) {                          // neighbours go roughly together, and single blocks before the rest
  float near = 0.5 + 0.5 * sin(cell.x * 0.31 + 1.7 * sin(cell.y * 0.23)) * cos(cell.y * 0.37 - cell.x * 0.11);
  return clamp(done / (0.5 + 0.3 * near + 0.2 * chance(cell)), 0.0, 1.0);
}
`;
const WAVES = `
const float HALF_WAVE = 0.39269908;                // pi / 8
float size8(float wave) { return wave < 0.5 ? 0.35355339 : 0.5; }
vec3 packed(vec3 c, float most) { return (clamp(sign(c) * sqrt(abs(c) / most), -1.0, 1.0) * 127.0 + 128.0) / 255.0; }      // finer near nothing
vec3 unpacked(vec3 c, float most) { c = (c * 255.0 - 128.0) / 127.0; return sign(c) * c * c * most; }
`;

// ... the last picture, pushed along by that ...
export const PUSHED = `${HEAD}${COMING}
uniform sampler2D before, flow;
uniform float melt, ticks;
void main() {
  vec2 cell = cellOf(uv), moved = (texelFetch(flow, ivec2(cell), 0).rg * 255.0 - 128.0) / 127.0 * ${FLOW_MOST}.0;
  colour = texture(before, uv - moved / pastSize * (1.0 + 1.5 * melt) * ticks);
}`;

// ... what it lacks of the new one, as brightness and two colours, in waves across each block ...
export const WAVES_ACROSS = `${HEAD}${WAVES}
uniform sampler2D before;
void main() {
  float wave = mod(floor(gl_FragCoord.x), 8.0), first = floor(gl_FragCoord.x) - wave;
  vec3 sum = vec3(0.0);
  for (int n = 0; n < 8; n++) {
    vec2 at = vec2((first + float(n) + 0.5) / (blocks.x * 8.0), uv.y);
    vec3 lacks = texture(picture, at).rgb - texture(before, at).rgb;
    float y = dot(lacks, LUMA);
    sum += vec3(y, (lacks.b - y) * 0.54, (lacks.r - y) * 0.64) * cos((float(n) + 0.5) * wave * HALF_WAVE);
  }
  colour = vec4(packed(sum * size8(wave), 2.83), 1.0);
}`;

// ... and down it, and rounded: first only the strongest waves are left, colour later than brightness. A
// block's average isn't a wave: rounded, it gives flat squares, so that one glides ...
export const WAVES_DOWN = `${HEAD}${COMING}${WAVES}
uniform sampler2D before;
uniform float ticks;
void main() {
  ivec2 here = ivec2(gl_FragCoord.xy), in8 = here % 8, block = here / 8;
  vec3 sum = vec3(0.0);
  for (int n = 0; n < 8; n++) sum += unpacked(texelFetch(before, ivec2(here.x, block.y * 8 + n), 0).rgb, 2.83) * cos((float(n) + 0.5) * float(in8.y) * HALF_WAVE);
  sum *= size8(float(in8.y));
  float come = coming(vec2(block));
  if (in8.x + in8.y == 0) {
    vec3 glide = vec3(0.02, 0.012, 0.012) + vec3(0.25, 0.2, 0.2) * come * come * come;
    colour = vec4(packed(sum * (1.0 - pow(1.0 - glide, vec3(ticks))), 8.0), 1.0);
    return;
  }
  vec3 rough = vec3(1.0, 1.4, 1.4) * 1.5 * pow(0.04, come);
  colour = vec4(packed(sign(sum) * floor(abs(sum) / rough + 0.45) * rough, 8.0), 1.0);
}`;

// ... back from waves to a picture, down ...
export const UNWAVED_DOWN = `${HEAD}${WAVES}
uniform sampler2D before;
void main() {
  float down = uv.y * blocks.y, block = floor(down);
  vec3 sum = vec3(0.0);
  for (int wave = 0; wave < 8; wave++)
    sum += unpacked(texelFetch(before, ivec2(int(gl_FragCoord.x), int(block) * 8 + wave), 0).rgb, 8.0) * size8(float(wave)) * cos((down - block) * 8.0 * float(wave) * HALF_WAVE);
  colour = vec4(packed(sum, 2.83), 1.0);
}`;

// ... and across, and added to what was pushed along ...
export const CORRECTED = `${HEAD}${WAVES}
uniform sampler2D before, flow;                    // flow: the waves
void main() {
  float across = uv.x * blocks.x, block = floor(across);
  vec3 sum = vec3(0.0);
  for (int wave = 0; wave < 8; wave++)
    sum += unpacked(texelFetch(flow, ivec2(int(block) * 8 + wave, int(gl_FragCoord.y)), 0).rgb, 2.83) * size8(float(wave)) * cos((across - block) * 8.0 * float(wave) * HALF_WAVE);
  float b = sum.x + sum.y / 0.54, r = sum.x + sum.z / 0.64, g = (sum.x - LUMA.r * r - LUMA.b * b) / LUMA.g;
  colour = vec4(clamp(texture(before, uv).rgb + vec3(r, g, b), 0.0, 1.0), 1.0);
}`;

// ... until a block is nearly right, and the sharp new picture takes over.
export const MELT = `${HEAD}${COMING}
uniform sampler2D before;
void main() { colour = vec4(mix(texture(before, uv).rgb, texture(picture, uv).rgb, smoothstep(0.8, 1.0, coming(cellOf(uv)))), 1.0); }`;

// With no melt going on, the picture is only kept for the next one.
export const KEPT = `${HEAD}
void main() { colour = texture(picture, uv); }`;
