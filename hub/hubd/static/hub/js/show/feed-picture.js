// A feed's small picture with the feed's look on it, as its screens draw it. One renderer draws for all
// the boxes: a browser allows only so many.
import { LookRenderer } from "/editor/js/look/look-renderer.js";
import { lookToPaint } from "/show/js/looks.js";

export const SIZE = { width: 320, height: 180 };

export class FeedPictures {
  constructor() {
    this.canvas = Object.assign(document.createElement("canvas"), SIZE);
    try { this.renderer = new LookRenderer(this.canvas); } catch { this.renderer = null; }      // then without the look
  }

  /** Draw the picture at this address on a canvas. isOld(): a newer one has come meanwhile. */
  async draw(target, address, looks, look, isOld) {
    const picture = new Image();
    picture.src = address;
    await picture.decode();
    if (isOld()) return;
    let drawn = picture;
    if (this.renderer && looks) {
      const { filter, strength, adjustments, effects: { trails, ...effects } } = lookToPaint(looks, look);      // trails need the picture before
      this.renderer.setLook({}, adjustments, filter, strength, effects.colorpop || 0);
      this.renderer.render(picture, effects, performance.now() / 1000);
      drawn = this.canvas;
    }
    target.getContext("2d").drawImage(drawn, 0, 0, SIZE.width, SIZE.height);
  }

  close() { this.renderer?.gl.getExtension("WEBGL_lose_context")?.loseContext(); }
}
