// The screens' own effects: the ones that remember what came before, after the video art of the
// 1970s (user, 2027-01-01). They are drawn on the camera's picture first; the editor's filters and
// effects come on top (look-renderer.js), so a tunnel can be inside an old TV.
//
//   filmcuts  at a cut: a whip pan, a film burn, a split screen ... (film-cuts.js)
//   key       the dark of one camera is filled with another one (`behind`, which the hub chooses)
//   lag       red is now, green a little late, blue later still: what moves splits into colours
//   slit      every line of the picture is from another moment, in waves of now and up to 0.7 s ago
//   tunnel    what moves comes back in the next picture, a little larger, turned and recoloured,
//             as a camera does that films its own screen
//   paint     what moves leaves colour behind, over a darkened room
//   solarise  the brightnesses folded over each other, the colours drifting slowly
//   melt      at a cut, the picture breaks up as in a video decoder that missed the start of the shot
//   raster    the picture as glowing lines, lifted where it is bright
//   streak    long blue streaks from the lamps, as a wide-screen cinema lens gives
//   liquid    oil and water in front of a lamp, over the picture
//   riso      two inks on paper, in dots that don't quite meet
//
// Each is drawn on what the one before it gave, in this order; only those that are on cost anything.
//
// They aren't in the editor: the finished videos are drawn by another program (hub/ingest), and
// the same would have to be built there too.
//
// Two memories, both small, so that a TV can do it: the last pictures (for lag and slit, and to see
// what moves), and the paint (for tunnel and paint). What stands still is always drawn from the
// picture itself, in full size.

import { CORRECTED, DRAW_OUT, FLARE, FLOW, FLOWING, KEPT, KEY, LAMPS, LINES, LIQUID, MELT, MEMORY, PAINT, PAINTING, PAST, PUSHED, RASTER, RISO,
         SCAN, SHRINK, STREAK, UNWAVED_DOWN, VERTEX, WAVED, WAVES_ACROSS, WAVES_DOWN } from "./art-shaders.js";
import { FILM_CUT, filmCutAt, filmCutSeconds } from "./film-cuts.js";
import { upright } from "./fit-picture.js";

export const ART_EFFECTS = [
  { id: "lag", name: "Colour lag", default_strength: 0.5, needs_movement: true, note: "Red, green and blue out of step: what moves splits into coloured ghosts, what stands still stays clean." },
  { id: "tunnel", name: "Feedback tunnel", default_strength: 0.6, needs_movement: true, note: "Movement comes back larger, turned and recoloured, like a camera filming its own screen." },
  { id: "paint", name: "Movement paint", default_strength: 0.6, needs_movement: true, note: "What moves leaves colour behind, over a darkened room. Nobody moves: nearly dark." },
  { id: "slit", name: "Slit scan", default_strength: 0.6, needs_movement: true, note: "Every line of the picture is from another moment: movement bends like liquid." },
  { id: "filmcuts", name: "70s cuts", default_strength: 0.5, at_cuts: true, note: "Every change of camera in another way: whip pan, crash zoom, film burn, split screen, wipes, focus pull, slipped film, stripes. In place of a dissolve. Stronger: slower." },
  { id: "melt", name: "Melt", default_strength: 0.5, needs_movement: true, at_cuts: true, note: "At every other cut the last shot breaks up like a damaged video, and the new one comes through in blocks and ripples. In place of a dissolve. Stronger: longer." },
  { id: "solarise", name: "Solarise", default_strength: 0.6, note: "Folded brightness and false colours that drift slowly." },
  { id: "streak", name: "Streak flare", default_strength: 0.5, note: "Lamps stretch into long blue streaks, as with a wide-screen cinema lens." },
  { id: "riso", name: "Two-ink print", default_strength: 0.5, note: "A poster in two inks on cream paper, in dots that don't quite meet. Stronger: larger dots." },
  { id: "liquid", name: "Liquid light", default_strength: 0.5, note: "Slow blobs of coloured oil and water over the room, like the projections at a concert around 1970." },
  { id: "raster", name: "Raster lines", default_strength: 0.6, note: "The picture drawn as glowing lines that rise where it is bright. Stronger: higher, over a darker room." },
  { id: "key", name: "Colour key", default_strength: 0.3, note: "The dark parts of the camera are filled with another camera, the one before it. Stronger: more of it. These screens fetch two cameras all the time." },
].map(effect => ({ ...effect, screens_only: true }));

const PAST_EVERY_S = 0.029;            // a dissolve draws more often than the video has pictures
const NOT_NOW = -Infinity, FROM_NOW = Infinity;
const GAP_S = 0.5;                     // nothing drawn for so long: what is remembered is too old

/** For a TV that stands upright (user, 2027-01-01): the middle of the camera's picture is cut out upright, all
 *  effects are drawn for that shape (program-painter.js), and the page turns it a quarter (screen.css). */
export const PORTRAIT = { id: "portrait", name: "Portrait format", default_strength: 1, on_or_off: true, screens_only: true,
                          note: "For a TV that stands upright, its right-hand side up. Shows the middle third of the picture." };

/** Is any of them on? @param {Record<string, number>} effects */
export function hasArt(effects) { return ART_EFFECTS.some(({ id }) => effects[id] > 0); }

/** Does a cut have its own way to the new shot, so that there is no dissolve? @param {Record<string, number>} effects */
export function replacesDissolve(effects) { return ART_EFFECTS.some(({ id, at_cuts: atCuts }) => atCuts && effects[id] > 0); }

/** How much of another picture is used each way, so that it fills this one: the rest is cut off.
 *  @param {number} its width / height @param {number} ours */
export function fitOf(its, ours) { return [Math.min(1, ours / its), Math.min(1, its / ours)]; }

/** How long ago each of the last pictures is, for the shader: seconds between two, as they came.
 *  @param {number[]} times of the pictures kept, oldest first */
export function spacingOf(times) {
  return times.length < 2 ? 1 / 30 : Math.max(0.01, (times[times.length - 1] - times[0]) / (times.length - 1));
}

/** How long a melt takes. @param {number} strength 0 to 1 */
export function meltSeconds(strength) { return 2 + 6 * strength; }

/** Since the last picture, in pictures of a 30 fps video. */
function ticksOf(since) { return Math.min(4, (Number.isFinite(since) && since > 0 ? since : 1 / 30) * 30); }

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
    this.sizes = { PAST, PAINT, FLOW, WAVED };      // as the picture stands now
    this.past = this.paints = this.other = this.lines = this.flares = this.flow = this.melts = this.waves = null;      // made when first needed
    this.lastShot = null;              // its last picture, while a film cut goes on (made when first needed)
    this.filmCut = null;               // { kind, luck, began }
    this.cutWaits = null;              // the moment of a cut that isn't drawn yet
    this.drawnAt = -Infinity;          // this.picture is from then
    this.meltFull = false;             // has it the last picture
    this.meltAt = NOT_NOW;             // when this melt began, or FROM_NOW
    this.meltRests = false;            // the next cut has none
    this.newest = 0;
    this.seconds = -Infinity;
    this.cut();
  }

  /** Another camera: what was there before isn't this picture's past. The paint stays, and fades over the cut.
   *  @param {number} [moment] of the change, on the hub's clock */
  cut(moment = 0) {
    this.times = [];
    this.cutWaits = moment;
    if (!this.meltFull) return;
    if (!this.meltRests) this.meltAt = FROM_NOW;             // a cut without one leaves a melt that is going on to end by itself
    this.meltRests = !this.meltRests;
  }

  /** Take the paint away. */
  wash() {
    const gl = this.gl;
    if (!this.paints) return;
    gl.clearColor(0, 0, 0, 1);
    for (const paint of this.paints) { this.into(paint, this.sizes.PAINT); gl.clear(gl.COLOR_BUFFER_BIT); }
  }

  /** The picture with these effects on it, as something LookRenderer.render takes.
   *  @param {TexImageSource} source @param {Record<string, number>} effects @param {number} seconds
   *  @param {{ width: number, height: number }} size
   *  @param {{ picture: TexImageSource, shape: number, amount: number } | null} [behind] for the colour key:
   *    another camera, its width / height, and how far it is faded in
   *  @returns {TexImageSource | { texture: WebGLTexture }} */
  draw(source, effects, seconds, size, behind = null) {
    const keyed = effects.key > 0 && behind && behind.amount > 0;
    const on = id => effects[id] > 0, since = seconds - this.seconds;
    const moves = ART_EFFECTS.some(effect => effect.needs_movement && on(effect.id));
    if (!on("melt")) this.meltFull = false;
    if (!on("filmcuts")) this.filmCut = null;
    const steps = [on("filmcuts") && (() => this.changeShot(effects, seconds)), keyed && (() => this.key(behind, effects)), moves && (() => this.remember(seconds)),
                   ["lag", "slit", "tunnel", "paint", "solarise"].some(on) && (() => this.memory(effects, since)),
                   on("melt") && (() => this.melt(effects, since)),
                   on("raster") && (() => this.raster(effects)),
                   on("streak") && (() => this.streak(effects)), on("liquid") && (() => this.step(LIQUID, effects)),
                   on("riso") && (() => this.step(RISO, effects))].filter(Boolean);
    if (!steps.length) return source;
    const gl = this.gl;
    this.keepingState(() => {
      gl.bindVertexArray(this.shape);
      if (on("filmcuts") && this.cutWaits !== null) this.startFilmCut(effects, seconds);
      this.cutWaits = null;
      this.upload(gl.TEXTURE4, this.picture, source);
      this.drawnAt = seconds;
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

  /** Keep the last shot's picture, before the new one takes its place. Not when a melt does this cut. */
  startFilmCut(effects, seconds) {
    const since = seconds - this.drawnAt, melts = effects.melt > 0 && this.meltAt !== NOT_NOW;
    this.filmCut = melts || since > GAP_S || since < 0 ? null : { ...filmCutAt(this.cutWaits, this.lastKind), began: seconds };
    if (!this.filmCut) return;
    this.lastKind = this.filmCut.kind;
    [this.picture, this.lastShot] = [this.lastShot || this.texture(), this.picture];
  }

  changeShot(effects, seconds) {
    const gl = this.gl;
    if (!this.filmCut) { this.use(FILM_CUT, effects); return; }        // linked before it is needed: that takes a TV a moment
    const { kind, luck, began } = this.filmCut, done = (seconds - began) / filmCutSeconds(kind, effects.filmcuts);
    if (!(done < 1)) { this.filmCut = null; return; }
    this.step(FILM_CUT, effects, program => {
      this.bind(gl.TEXTURE6, this.lastShot);
      gl.uniform1i(program.at("kind"), kind);
      gl.uniform1f(program.at("luck"), luck);
      gl.uniform1f(program.at("done"), done);
    });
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
    this.small(SCAN, effects, this.lines, LINES);
    this.step(RASTER, effects, () => this.bind(gl.TEXTURE6, this.lines));
  }

  streak(effects) {
    const gl = this.gl;
    this.flares ||= [this.texture(FLARE), this.texture(FLARE)];
    const [one, two] = this.flares;
    this.small(LAMPS, effects, one, FLARE);
    for (const [from, to, reach] of [[one, two, 0.0021], [two, one, 0.006 + 0.014 * effects.streak]]) {
      this.small(DRAW_OUT, effects, to, FLARE, program => { this.bind(gl.TEXTURE6, from); gl.uniform1f(program.at("reach"), reach); });
    }
    this.step(STREAK, effects, () => this.bind(gl.TEXTURE6, one));
  }

  melt(effects, since) {
    const gl = this.gl;
    this.flow ||= this.texture(this.sizes.FLOW);
    this.melts ||= [this.texture(this.sizes.PAINT), this.texture(this.sizes.PAINT)];
    this.waves ||= [this.texture(this.sizes.WAVED), this.texture(this.sizes.WAVED), this.texture({ width: this.sizes.WAVED.width, height: this.sizes.PAINT.height })];
    if (this.meltAt === FROM_NOW) this.meltAt = this.seconds;
    const done = this.meltFull ? (this.seconds - this.meltAt) / meltSeconds(effects.melt) : 1, [shown, pushed] = this.melts;
    this.meltFull = true;
    if (!(done < 1)) { this.meltAt = NOT_NOW; this.small(KEPT, effects, shown, this.sizes.PAINT); return; }
    const [across, waves, down] = this.waves, from = (texture, flow = null) => program => {
      this.bind(gl.TEXTURE6, texture);
      if (flow) this.bind(gl.TEXTURE7, flow);
      gl.uniform1f(program.at("ticks"), ticksOf(since));
      gl.uniform1f(program.at("done"), done);
    };
    this.small(FLOWING, effects, this.flow, this.sizes.FLOW);
    this.small(PUSHED, effects, pushed, this.sizes.PAINT, from(shown, this.flow));
    this.small(WAVES_ACROSS, effects, across, this.sizes.WAVED, from(pushed));
    this.small(WAVES_DOWN, effects, waves, this.sizes.WAVED, from(across));
    this.small(UNWAVED_DOWN, effects, down, { width: this.sizes.WAVED.width, height: this.sizes.PAINT.height }, from(waves));
    this.small(CORRECTED, effects, shown, this.sizes.PAINT, from(pushed, down));
    this.step(MELT, effects, from(shown));
  }

  /** A step that isn't the whole picture: drawn on a smaller texture of its own. */
  small(shader, effects, target, size, more = () => {}) {
    more(this.use(shader, effects));
    this.into(target, size);
    this.gl.drawArrays(this.gl.TRIANGLE_STRIP, 0, 4);
  }

  /** Lag, slit, tunnel, paint and solarise, in one. */
  memory(effects, since) {
    const gl = this.gl;
    if (effects.tunnel > 0 || effects.paint > 0) {
      if (!this.paints) { this.paints = [this.texture(this.sizes.PAINT), this.texture(this.sizes.PAINT)]; this.wash(); }
      const [before, after] = this.paints, program = this.use(PAINTING, effects);
      this.bind(gl.TEXTURE6, before);
      gl.uniform1f(program.at("ticks"), ticksOf(since));
      this.into(after, this.sizes.PAINT);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      this.paints = [after, before];
    }
    this.step(MEMORY, effects, () => this.bind(gl.TEXTURE6, this.paints && this.paints[0]));
  }

  /** Put the picture with the last ones, in its small size. */
  remember(seconds) {
    const gl = this.gl, since = seconds - this.seconds;
    if (!this.past) {
      this.past = this.texture(null, gl.TEXTURE_2D_ARRAY);
      gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, gl.RGBA8, this.sizes.PAST.width, this.sizes.PAST.height, this.sizes.PAST.count);
    }
    if (since > GAP_S || since < 0) {
      this.meltFull = false;
      this.cut();
      this.wash();
    }
    this.seconds = seconds;
    if (this.times.length && seconds - this.times[this.times.length - 1] < PAST_EVERY_S) return;
    this.newest = (this.newest + 1) % this.sizes.PAST.count;
    this.times.push(seconds);
    if (this.times.length > this.sizes.PAST.count) this.times.shift();
    this.bind(gl.TEXTURE5, null, gl.TEXTURE_2D_ARRAY);          // it is drawn on, so nothing may read it
    gl.uniform2f(this.use(SHRINK, {}, false).at("apart"), 0.25 / this.sizes.PAST.width, 0.25 / this.sizes.PAST.height);
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame);
    gl.framebufferTextureLayer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, this.past, 0, this.newest);
    gl.viewport(0, 0, this.sizes.PAST.width, this.sizes.PAST.height);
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
    gl.uniform2f(program.at("pastSize"), this.sizes.PAST.width, this.sizes.PAST.height);
    gl.uniform2f(program.at("blocks"), this.sizes.FLOW.width, this.sizes.FLOW.height);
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
    if ((width < height) !== (this.size.width < this.size.height)) this.stand(width < height);
    this.size = { width, height };
    this.results = [this.texture(this.size), this.texture(this.size)];
  }

  /** The picture is upright now, or no longer: everything that is remembered has the other shape. */
  stand(tall) {
    const remembered = [this.past, this.flow, ...(this.paints || []), ...(this.melts || []), ...(this.waves || [])];
    for (const old of remembered) if (old) this.gl.deleteTexture(old);
    this.past = this.paints = this.flow = this.melts = this.waves = null;
    this.meltFull = false;
    this.times = [];
    const turned = size => tall ? { ...size, ...upright(size) } : size;
    this.sizes = { PAST: turned(PAST), PAINT: turned(PAINT), FLOW: turned(FLOW), WAVED: turned(WAVED) };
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
    for (const [name, unit] of [["picture", 4], ["past", 5], ["before", 6], ["painting", 6], ["other", 6], ["lines", 6], ["flow", 7]]) gl.uniform1i(at(name), unit);
    return { program, at };
  }
}
