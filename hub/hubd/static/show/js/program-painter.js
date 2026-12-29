// Draws what the audience sees on a canvas: the camera that's on, a cut or dissolve to the
// next one, the look (the editor's own filters and effects) and the fade to black.
//
// It keeps showing the last camera until the next one has a picture.
//
// Without a look there is nothing to draw: the page then shows the <video>s themselves (plain).
// With one, the canvas is as light for the browser as it can be (CANVAS), and the <video>s are
// taken out of the page (screen.js). A Fire TV stick flickered black before (user, 2026-12-28).
import { LookRenderer } from "/editor/js/look/look-renderer.js";
import { changesPicture } from "./program.js";

const PICTURE = { width: 1920, height: 1080 };
export const DISSOLVE_MS = 600;
const BLACK_FADE_MS = 700;
const CANVAS = { alpha: false, antialias: false, preserveDrawingBuffer: false };
const STALE_FRAME_MS = 100;           // no word of a new frame for this long: paint anyway

export class ProgramPainter {
  /**
   * @param {HTMLCanvasElement} canvas
   * @param {(id: string) => HTMLVideoElement | undefined} videoOf the camera's <video>
   */
  constructor(canvas, videoOf) {
    this.canvas = canvas;
    this.videoOf = videoOf;
    this.showing = null;              // the camera that is painted
    this.leaving = null;              // the one a dissolve comes from
    this.progress = 1;                // how far that dissolve is, 0 to 1
    this.painted = 0;                 // pictures drawn on the canvas so far
    this.plain = true;                // the page shows the <video>s, not the canvas
    this.changedAt = -Infinity;
    this.blackness = 1;               // starts black
    this.paintedAt = -Infinity;
    this.lastCall = null;
    this.freshFrame = true;
    this.watched = null;
    this.mix = document.createElement("canvas");
    Object.assign(this.mix, PICTURE);
    this.mixer = this.mix.getContext("2d", { alpha: false });
    canvas.getContext("webgl2", CANVAS);               // the renderer gets this same context
    try { this.renderer = new LookRenderer(canvas); } catch { this.renderer = null; }
    // The graphics card can be reset under a page. The screen is then plain, instead of nothing.
    canvas.addEventListener("webglcontextlost", event => { event.preventDefault(); this.renderer = null; });
    canvas.addEventListener("webglcontextrestored", () => { this.renderer = new LookRenderer(canvas); });
  }

  /** Call on every animation frame. show: { program, dissolve, black, look } */
  paint(show, now) {
    this.fade(show.black || !this.showing, now);
    if (show.program !== this.showing && ready(this.videoOf(show.program))) {
      this.leaving = show.dissolve && this.blackness < 1 ? this.showing : null;
      this.showing = show.program;
      this.changedAt = now;
      this.freshFrame = true;
    }
    const video = this.videoOf(this.showing);
    if (!ready(video)) return;          // the last picture stays
    this.watch(video);
    this.progress = this.leaving ? Math.min(1, (now - this.changedAt) / DISSOLVE_MS) : 1;
    if (this.progress >= 1) this.leaving = null;
    if (!this.renderer || !changesPicture(show.look)) {
      this.plain = true;
      this.freshFrame = true;           // the canvas is out of date: paint at once when a look is chosen
      return;
    }
    if (!this.freshFrame && !this.leaving && now - this.paintedAt < STALE_FRAME_MS) return;
    this.freshFrame = false;
    this.paintedAt = now;
    const { filter, strength, effects, adjustments } = show.look;
    const chosen = [filter, strength, adjustments, effects.colorpop || 0, this.renderer];
    if (!this.chosen || chosen.some((one, i) => one !== this.chosen[i])) {       // comparing colour tables is slow: not for every frame
      this.renderer.setLook({}, adjustments, filter, strength, effects.colorpop || 0);
      this.chosen = chosen;
    }
    this.renderer.render(this.picture(video, this.progress), effects, now / 1000);
    this.painted++;
    this.plain = false;
  }

  /** The picture before the look: the <video> itself, or a canvas while two are mixed. */
  picture(video, progress) {
    const from = this.leaving && this.videoOf(this.leaving);
    if (!ready(from) && fills(video)) return video;
    this.mixer.globalAlpha = 1;
    this.mixer.fillRect(0, 0, PICTURE.width, PICTURE.height);
    if (ready(from)) {
      drawWhole(this.mixer, from);
      this.mixer.globalAlpha = progress;
    }
    drawWhole(this.mixer, video);
    return this.mix;
  }

  fade(toBlack, now) {
    const step = this.lastCall === null ? 0 : (now - this.lastCall) / BLACK_FADE_MS;
    this.lastCall = now;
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

export function ready(video) { return !!video && video.readyState >= 2 && video.videoWidth > 0; }

function fills(video) { return Math.abs(video.videoWidth / video.videoHeight - PICTURE.width / PICTURE.height) < 0.01; }

/** The whole picture, centred, black around it when it isn't 16:9 (a phone held upright). */
function drawWhole(context, video) {
  const scale = Math.min(PICTURE.width / video.videoWidth, PICTURE.height / video.videoHeight);
  const width = video.videoWidth * scale, height = video.videoHeight * scale;
  context.drawImage(video, (PICTURE.width - width) / 2, (PICTURE.height - height) / 2, width, height);
}
