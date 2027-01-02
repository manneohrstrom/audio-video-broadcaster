// A feed's small picture with the feed's look on it, as its screens draw it. One renderer draws for all
// the boxes: a browser allows only so many.
import { LookRenderer } from "/editor/js/look/look-renderer.js";
import { ART_EFFECTS, ArtEffects, hasArt } from "/show/js/art-effects.js";
import { placeOf, upright } from "/show/js/fit-picture.js";
import { lookToPaint } from "/show/js/looks.js";

export const SIZE = { width: 320, height: 180 };
const ON_A_STILL = ART_EFFECTS.filter(effect => !effect.needs_movement && !effect.at_cuts).map(effect => effect.id);

async function load(address) {
  const picture = new Image();
  picture.src = address;
  await picture.decode();
  return picture;
}

/** Portrait format: the upright middle of a picture. */
function middleOf(picture, size) {
  const canvas = Object.assign(document.createElement("canvas"), size);
  canvas.getContext("2d").drawImage(picture, ...placeOf({ width: picture.naturalWidth, height: picture.naturalHeight }, size, true));
  return canvas;
}

export class FeedPictures {
  constructor() {
    this.canvas = Object.assign(document.createElement("canvas"), SIZE);
    try { this.renderer = new LookRenderer(this.canvas); } catch { this.renderer = null; }      // then without the look
  }

  /** Draw the picture at this address on a canvas. behind: the address of the camera in its dark parts
   *  (the colour key), if there is one. isOld(): a newer one has come meanwhile. */
  async draw(target, address, looks, look, isOld, behind = null) {
    const [picture, other] = await Promise.all([load(address), behind && load(behind).catch(() => null)]);
    if (isOld()) return;
    let drawn = picture, size = SIZE;
    if (this.renderer && looks) {
      const { filter, strength, adjustments, effects: { trails, ...effects } } = lookToPaint(looks, look);      // trails need the picture before
      this.renderer.setLook({}, adjustments, filter, strength, effects.colorpop || 0);
      const seconds = Date.now() / 1000;
      if (effects.portrait > 0) size = upright(SIZE);
      if (this.canvas.width !== size.width) Object.assign(this.canvas, size);
      const shown = effects.portrait > 0 ? middleOf(picture, size) : picture;
      this.renderer.render(this.withArt(shown, effects, seconds, other, size), effects, seconds);
      drawn = this.canvas;
    }
    const context = target.getContext("2d");
    context.fillRect(0, 0, SIZE.width, SIZE.height);
    context.drawImage(drawn, ...placeOf(size, SIZE, false));
  }

  /** With those of the screens' own effects that show on a still. */
  withArt(picture, effects, seconds, other, size) {
    const shown = Object.fromEntries(ON_A_STILL.filter(id => effects[id]).map(id => [id, effects[id]]));
    if (!hasArt(shown)) return picture;
    try {
      this.art ||= new ArtEffects(this.renderer.gl);
      return this.art.draw(picture, shown, seconds, size, other && { picture: other, shape: other.naturalWidth / other.naturalHeight, amount: 1 });
    } catch { return picture; }
  }

  close() { this.renderer?.gl.getExtension("WEBGL_lose_context")?.loseContext(); }
}
