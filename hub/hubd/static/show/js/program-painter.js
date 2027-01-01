// Draws what the audience sees on a canvas: the camera that's on, a cut or dissolve to the
// next one, the look (the editor's own filters and effects) and the fade to black.
//
// It keeps showing the last camera until the next one has a picture.
//
// Without a look there is nothing to draw: the page then shows the <video>s themselves (plain).
// With one it draws on the canvas: a light one with the <video>s out of the page, or one over them,
// whichever the device can do (device.js).
import { LookRenderer } from "/editor/js/look/look-renderer.js";
import { ArtEffects, hasArt } from "./art-effects.js";
import { DrawingSize } from "./drawing-size.js";
import { changesPicture } from "./program.js";

export const DISSOLVE_MS = 600;
const BLACK_FADE_MS = 700;
const CANVAS = { preserveDrawingBuffer: true };
const LIGHT_CANVAS = { alpha: false, antialias: false, preserveDrawingBuffer: false };
const STALE_FRAME_MS = 100;           // no word of a new frame for this long: paint anyway

export class ProgramPainter {
  /**
   * @param {HTMLCanvasElement} canvas
   * @param {(id: string) => HTMLVideoElement | undefined} videoOf the camera's <video>
   * @param {{ light?: boolean }} [options] light: the lighter, opaque canvas (device.js)
   */
  constructor(canvas, videoOf, { light = false } = {}) {
    this.canvas = canvas;
    this.videoOf = videoOf;
    this.showing = null;              // the camera that is painted
    this.leaving = null;              // the one a dissolve comes from
    this.progress = 1;                // how far that dissolve is, 0 to 1
    this.behind = null;               // the camera in its dark parts (the colour key)
    this.behindAmount = 0;            // how far that one is faded in, 0 to 1
    this.painted = 0;                 // pictures drawn on the canvas so far
    this.drawing = new DrawingSize();
    this.plain = true;                // the page shows the <video>s, not the canvas
    this.changedAt = -Infinity;
    this.blackness = 1;               // starts black
    this.paintedAt = -Infinity;
    this.lastCall = null;
    this.freshFrame = true;
    this.watched = null;
    this.mix = document.createElement("canvas");
    this.mixer = this.mix.getContext("2d", { alpha: false });
    canvas.getContext("webgl2", light ? LIGHT_CANVAS : CANVAS);               // the renderer gets this same context
    this.art = null;                  // made when one of the screens' own effects is first on
    try { this.renderer = new LookRenderer(canvas); } catch { this.renderer = null; }
    // The graphics card can be reset under a page. The screen is then plain, instead of nothing.
    canvas.addEventListener("webglcontextlost", event => { event.preventDefault(); this.renderer = this.art = null; });
    canvas.addEventListener("webglcontextrestored", () => { this.renderer = new LookRenderer(canvas); });
  }

  /** Call on every animation frame. show: { program, dissolve, black, look, behindOf }
   *  behindOf: the camera to have behind this one (program.js, cameraBehind) */
  paint(show, now) {
    const passed = this.lastCall === null ? 0 : now - this.lastCall;
    this.lastCall = now;
    this.fade(show.black || !this.showing, passed);
    let cut = false;
    if (show.program !== this.showing && ready(this.videoOf(show.program))) {
      this.leaving = show.dissolve && this.blackness < 1 ? this.showing : null;
      this.showing = show.program;
      this.changedAt = now;
      this.freshFrame = true;
      cut = !this.leaving;
      if (cut && this.art) this.art.cut();
    }
    this.putBehind(this.art !== false && show.behindOf ? show.behindOf(this.showing) : null, cut, passed);
    const video = this.videoOf(this.showing);
    if (!ready(video)) return;          // the last picture stays
    this.watch(video);
    this.progress = this.leaving ? Math.min(1, (now - this.changedAt) / DISSOLVE_MS) : 1;
    if (this.progress >= 1) this.leaving = null;
    if (!this.renderer || !changesPicture(show.look)) {
      this.plain = true;
      this.drawing.restart();
      this.freshFrame = true;           // the canvas is out of date: paint at once when a look is chosen
      return;
    }
    this.drawing.drawsWith(show.look.effects);
    if (this.leaving || this.watched !== this.measured) this.drawing.restart();
    else this.drawing.measure(now, this.painted, video.getVideoPlaybackQuality?.().totalVideoFrames || 0);
    this.measured = this.watched;
    if (!this.freshFrame && !this.leaving && now - this.paintedAt < STALE_FRAME_MS) return;
    this.freshFrame = false;
    this.paintedAt = now;
    const { filter, strength, effects, adjustments } = show.look;
    const chosen = [filter, strength, adjustments, effects.colorpop || 0, this.renderer];
    if (!this.chosen || chosen.some((one, i) => one !== this.chosen[i])) {       // comparing colour tables is slow: not for every frame
      this.renderer.setLook({}, adjustments, filter, strength, effects.colorpop || 0);
      this.chosen = chosen;
    }
    this.resize(this.drawing.size);
    this.renderer.render(this.withArt(this.picture(video, this.progress), effects, now / 1000), effects, now / 1000);
    this.painted++;
    this.plain = false;
  }

  /** The picture with the screens' own effects, when one is on. A device that can't do them shows it without. */
  withArt(picture, effects, seconds) {
    if (!hasArt(effects) || this.art === false) return picture;
    try {
      this.art ||= new ArtEffects(this.renderer.gl);
      return this.art.draw(picture, effects, seconds, this.drawing.size, this.pictureBehind());
    } catch (error) {
      console.warn("no art effects:", error);
      this.art = false;
      return picture;
    }
  }

  /** Change the camera behind: at once with a cut, otherwise the old one fades out and the new one in. */
  putBehind(wanted, cut, passed) {
    if (cut || (wanted !== this.behind && this.behindAmount === 0)) {
      this.behind = wanted;
      this.behindAmount = cut && ready(this.videoOf(wanted)) ? 1 : 0;
    }
    const step = passed / (DISSOLVE_MS / 2), there = wanted === this.behind && ready(this.videoOf(wanted));
    this.behindAmount = Math.min(1, Math.max(0, this.behindAmount + (there ? step : -step)));
  }

  pictureBehind() {
    const video = this.videoOf(this.behind);
    return ready(video) ? { picture: video, shape: video.videoWidth / video.videoHeight, amount: this.behindAmount } : null;
  }

  /** Resizing clears a canvas, so only just before it is drawn again. */
  resize({ width, height }) {
    for (const canvas of [this.canvas, this.mix]) if (canvas.width !== width || canvas.height !== height) Object.assign(canvas, { width, height });
  }

  /** The picture before the look: the <video> itself, or a canvas while two are mixed. */
  picture(video, progress) {
    const from = this.leaving && this.videoOf(this.leaving);
    if (!ready(from) && fills(video, this.mix)) return video;
    this.mixer.globalAlpha = 1;
    this.mixer.fillRect(0, 0, this.mix.width, this.mix.height);
    if (ready(from)) {
      drawWhole(this.mixer, from);
      this.mixer.globalAlpha = progress;
    }
    drawWhole(this.mixer, video);
    return this.mix;
  }

  fade(toBlack, passed) {
    const step = passed / BLACK_FADE_MS;
    this.blackness = Math.min(1, Math.max(0, this.blackness + (toBlack ? step : -step)));
    const opacity = String(Math.round((1 - this.blackness) * 1000) / 1000);
    if (this.canvas.style.opacity !== opacity) this.canvas.style.opacity = opacity;
  }

  /** Paint once per frame of the video, not once per frame of the screen. */
  watch(video) {
    if (this.watched === video || !video.requestVideoFrameCallback) return;
    this.watched = video;
    const onFrame = () => {
      if (this.watched !== video) return;
      this.freshFrame = true;
      video.requestVideoFrameCallback(onFrame);
    };
    video.requestVideoFrameCallback(onFrame);
  }
}

/** Has the video a picture to draw? */
export function ready(video) { return !!video && video.readyState >= 2 && video.videoWidth > 0; }

function fills(video, { width, height }) { return Math.abs(video.videoWidth / video.videoHeight - width / height) < 0.01; }

/** The whole picture, centred, black around it when it isn't 16:9 (a phone held upright). */
function drawWhole(context, video) {
  const { width: across, height: down } = context.canvas;
  const scale = Math.min(across / video.videoWidth, down / video.videoHeight);
  const width = video.videoWidth * scale, height = video.videoHeight * scale;
  context.drawImage(video, (across - width) / 2, (down - height) / 2, width, height);
}
