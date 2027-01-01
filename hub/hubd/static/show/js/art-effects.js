// The screens' own effects: the ones that remember what came before, after the video art of the
// 1970s (user, 2027-01-01). They are drawn on the camera's picture first; the editor's filters and
// effects come on top (look-renderer.js), so a tunnel can be inside an old TV.
//
//   key       the dark of one camera is filled with another one (`behind`, which the hub chooses)
//   lag       red is now, green a little late, blue later still: what moves splits into colours
//   slit      every line of the picture is from another moment, in waves of now and up to 0.7 s ago
//   tunnel    what moves comes back in the next picture, a little larger, turned and recoloured,
//             as a camera does that films its own screen
//   paint     what moves leaves colour behind, over a darkened room
//   solarise  the brightnesses folded over each other, the colours drifting slowly
//   raster    the picture as glowing lines, lifted where it is bright
//   kaleido   a slice of it, mirrored around the middle, slowly turning
//   liquid    oil and water in front of a lamp, over the picture
//
// Each is drawn on what the one before it gave, in this order; only those that are on cost anything.
//
// They aren't in the editor: the finished videos are drawn by another program (hub/ingest), and
// the same would have to be built there too.
//
// Two memories, both small, so that a TV can do it: the last pictures (for lag and slit, and to see
// what moves), and the paint (for tunnel and paint). What stands still is always drawn from the
// picture itself, in full size.

import { KALEIDOSCOPE, KEY, LINES, LIQUID, MEMORY, PAINT, PAINTING, PAST, RASTER, SCAN, SHRINK, VERTEX } from "./art-shaders.js";

export const ART_EFFECTS = [
  { id: "lag", name: "Colour lag", default_strength: 0.5, needs_movement: true, note: "Red, green and blue out of step: what moves splits into coloured ghosts, what stands still stays clean." },
  { id: "tunnel", name: "Feedback tunnel", default_strength: 0.6, needs_movement: true, note: "Movement comes back larger, turned and recoloured, like a camera filming its own screen." },
  { id: "paint", name: "Movement paint", default_strength: 0.6, needs_movement: true, note: "What moves leaves colour behind, over a darkened room. Nobody moves: nearly dark." },
  { id: "slit", name: "Slit scan", default_strength: 0.6, needs_movement: true, note: "Every line of the picture is from another moment: movement bends like liquid." },
  { id: "solarise", name: "Solarise", default_strength: 0.6, note: "Folded brightness and false colours that drift slowly." },
  { id: "liquid", name: "Liquid light", default_strength: 0.5, note: "Slow blobs of coloured oil and water over the room, like the projections at a concert around 1970." },
  { id: "raster", name: "Raster lines", default_strength: 0.6, note: "The picture drawn as glowing lines that rise where it is bright. Stronger: higher, over a darker room." },
  { id: "kaleido", name: "Kaleidoscope", default_strength: 0.5, note: "A slice of the room mirrored around the middle, slowly turning. Stronger: more slices." },
  { id: "key", name: "Colour key", default_strength: 0.3, note: "The dark parts of the camera are filled with another camera, the one before it. Stronger: more of it. These screens fetch two cameras all the time." },
].map(effect => ({ ...effect, screens_only: true }));

const PAST_EVERY_S = 0.029;            // a dissolve draws more often than the video has pictures
const GAP_S = 0.5;                     // nothing drawn for so long: what is remembered is too old

/** Is any of them on? @param {Record<string, number>} effects */
export function hasArt(effects) { return ART_EFFECTS.some(({ id }) => effects[id] > 0); }

/** How much of another picture is used each way, so that it fills this one: the rest is cut off.
 *  @param {number} its width / height @param {number} ours */
export function fitOf(its, ours) { return [Math.min(1, ours / its), Math.min(1, its / ours)]; }

/** How long ago each of the last pictures is, for the shader: seconds between two, as they came.
 *  @param {number[]} times of the pictures kept, oldest first */
export function spacingOf(times) {
  return times.length < 2 ? 1 / 30 : Math.max(0.01, (times[times.length - 1] - times[0]) / (times.length - 1));
}

export class ArtEffects {
  /** @param {WebGL2RenderingContext} gl the look renderer's: a TV may not have two */
  constructor(gl) {
    this.gl = gl;
    this.corners = gl.createBuffer();
    this.shape = gl.createVertexArray();
    this.programs = new Map();         // shader -> linked, when it's first needed: a TV takes its time over each
    this.keepingState(() => {
      gl.bindVertexArray(this.shape);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.corners);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      this.picture = this.texture();
      this.frame = gl.createFramebuffer();
    });
    this.results = [];                 // two: one is drawn from, the other on
    this.size = { width: 0, height: 0 };
    this.past = this.paints = this.other = this.lines = null;      // made when first needed
    this.newest = 0;
    this.seconds = -Infinity;
    this.cut();
  }

  /** Another camera: what was there before isn't this picture's past. The paint stays, and fades over the cut. */
  cut() { this.times = []; }

  /** Take the paint away. */
  wash() {
    const gl = this.gl;
    if (!this.paints) return;
    gl.clearColor(0, 0, 0, 1);
    for (const paint of this.paints) { this.into(paint, PAINT); gl.clear(gl.COLOR_BUFFER_BIT); }
  }

  /** The picture with these effects on it, as something LookRenderer.render takes.
   *  @param {TexImageSource} source @param {Record<string, number>} effects @param {number} seconds
   *  @param {{ width: number, height: number }} size
   *  @param {{ picture: TexImageSource, shape: number, amount: number } | null} [behind] for the colour key:
   *    another camera, its width / height, and how far it is faded in
   *  @returns {TexImageSource | { texture: WebGLTexture }} */
  draw(source, effects, seconds, size, behind = null) {
    const keyed = effects.key > 0 && behind && behind.amount > 0;
    const moves = effects.lag > 0 || effects.slit > 0 || effects.tunnel > 0 || effects.paint > 0;
    const steps = [keyed && (() => this.key(behind, effects)), (moves || effects.solarise > 0) && (() => this.memory(effects, seconds, moves)),
                   effects.raster > 0 && (() => this.raster(effects)), effects.kaleido > 0 && (() => this.step(KALEIDOSCOPE, effects)),
                   effects.liquid > 0 && (() => this.step(LIQUID, effects))].filter(Boolean);
    if (!steps.length) return source;
    const gl = this.gl;
    this.keepingState(() => {
      gl.bindVertexArray(this.shape);
      this.upload(gl.TEXTURE4, this.picture, source);
      this.resize(size);
      this.shownSeconds = seconds % 10000;
      this.current = this.picture;
      for (const step of steps) step();
    });
    return { texture: this.current };
  }

  /** One effect over the whole picture, on what the last one gave. */
  step(shader, effects, more = () => {}) {
    const gl = this.gl, target = this.results.find(one => one !== this.current);
    more(this.use(shader, effects));
    this.into(target, this.size);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    this.current = target;
  }

  key({ picture, shape, amount }, effects) {
    const gl = this.gl;
    this.other ||= this.texture();
    this.upload(gl.TEXTURE6, this.other, picture);
    this.step(KEY, effects, program => {
      gl.uniform1f(program.at("amount"), amount);
      gl.uniform2f(program.at("fit"), ...fitOf(shape, this.size.width / this.size.height));
    });
  }

  raster(effects) {
    const gl = this.gl;
    this.lines ||= this.texture(LINES);
    this.use(SCAN, effects);
    this.into(this.lines, LINES);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    this.step(RASTER, effects, () => this.bind(gl.TEXTURE6, this.lines));
  }

  /** The effects that remember, and solarise, which is drawn with them. */
  memory(effects, seconds, moves) {
    const gl = this.gl, since = seconds - this.seconds;
    if (moves) {
      if (!this.past) {
        this.past = this.texture(null, gl.TEXTURE_2D_ARRAY);
        gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, gl.RGBA8, PAST.width, PAST.height, PAST.count);
      }
      if (since > GAP_S || since < 0) { this.cut(); this.wash(); }
      this.seconds = seconds;
      this.remember(seconds);
    }
    if (effects.tunnel > 0 || effects.paint > 0) {
      if (!this.paints) { this.paints = [this.texture(PAINT), this.texture(PAINT)]; this.wash(); }
      const [before, after] = this.paints, program = this.use(PAINTING, effects);
      this.bind(gl.TEXTURE6, before);
      gl.uniform1f(program.at("ticks"), Math.min(4, (Number.isFinite(since) && since > 0 ? since : 1 / 30) * 30));
      this.into(after, PAINT);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      this.paints = [after, before];
    }
    this.step(MEMORY, effects, () => this.bind(gl.TEXTURE6, this.paints && this.paints[0]));
  }

  /** Put the picture with the last ones, in its small size. */
  remember(seconds) {
    const gl = this.gl;
    if (this.times.length && seconds - this.times[this.times.length - 1] < PAST_EVERY_S) return;
    this.newest = (this.newest + 1) % PAST.count;
    this.times.push(seconds);
    if (this.times.length > PAST.count) this.times.shift();
    this.bind(gl.TEXTURE5, null, gl.TEXTURE_2D_ARRAY);          // it is drawn on, so nothing may read it
    gl.uniform2f(this.use(SHRINK, {}, false).at("apart"), 0.25 / PAST.width, 0.25 / PAST.height);
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame);
    gl.framebufferTextureLayer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, this.past, 0, this.newest);
    gl.viewport(0, 0, PAST.width, PAST.height);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /** Make a shader the one that draws, from the picture as it is now. */
  use(shader, effects, withPast = true) {
    const gl = this.gl;
    if (!this.programs.has(shader)) this.programs.set(shader, this.link(shader));
    const program = this.programs.get(shader);
    gl.useProgram(program.program);
    this.bind(gl.TEXTURE4, this.current);
    if (withPast) this.bind(gl.TEXTURE5, this.past, gl.TEXTURE_2D_ARRAY);
    for (const { id } of ART_EFFECTS) gl.uniform1f(program.at(id), effects[id] || 0);
    gl.uniform1f(program.at("seconds"), this.shownSeconds);
    gl.uniform2f(program.at("size"), this.size.width, this.size.height);
    gl.uniform1f(program.at("newest"), this.newest);
    gl.uniform1f(program.at("count"), this.times.length);
    gl.uniform1f(program.at("spacing"), spacingOf(this.times));
    return program;
  }

  bind(unit, texture, kind = this.gl.TEXTURE_2D) {
    this.gl.activeTexture(unit);
    this.gl.bindTexture(kind, texture);
  }

  upload(unit, texture, source) {
    const gl = this.gl;
    this.bind(unit, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
  }

  resize({ width, height }) {
    if (this.size.width === width && this.size.height === height) return;
    for (const old of this.results) this.gl.deleteTexture(old);
    this.size = { width, height };
    this.results = [this.texture(this.size), this.texture(this.size)];
  }

  into(texture, { width, height }) {
    const gl = this.gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
    gl.viewport(0, 0, width, height);
  }

  /** The look renderer sets its program and its corners once, and expects to find them again. */
  keepingState(work) {
    const gl = this.gl, program = gl.getParameter(gl.CURRENT_PROGRAM), buffer = gl.getParameter(gl.ARRAY_BUFFER_BINDING);
    try { work(); } finally {
      gl.bindVertexArray(null);
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.useProgram(program);
      gl.activeTexture(gl.TEXTURE0);
    }
  }

  /** A new texture, with room for a picture of this size if one is given. */
  texture(size = null, kind = this.gl.TEXTURE_2D) {
    const gl = this.gl, texture = gl.createTexture();
    this.bind(gl.TEXTURE7, texture, kind);
    if (size) gl.texStorage2D(kind, 1, gl.RGBA8, size.width, size.height);
    for (const filter of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(kind, filter, gl.LINEAR);
    for (const wrap of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(kind, wrap, gl.CLAMP_TO_EDGE);
    return texture;
  }

  link(fragment) {
    const gl = this.gl, program = gl.createProgram(), places = new Map();
    for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, fragment]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program, shader);
    }
    gl.bindAttribLocation(program, 0, "corner");
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    const at = name => { if (!places.has(name)) places.set(name, gl.getUniformLocation(program, name)); return places.get(name); };
    gl.useProgram(program);
    for (const [name, unit] of [["picture", 4], ["past", 5], ["before", 6], ["painting", 6], ["other", 6], ["lines", 6]]) gl.uniform1i(at(name), unit);
    return { program, at };
  }
}
