// The video in a window of its own, for a second monitor (user, 2026-12-30). The player's own
// elements move there and back, so it is the same picture with the look, the titles and the
// Story step's frame, and pressing or dragging on it works as before. The main window then
// gives its room to the timeline or the step's panel (.video-out in editor.css).
import { attachKeyboard } from "./keyboard.js";
import { alsoDriveFrom } from "./frame-loop.js";

const PLACE_KEY = "editor-video-window";
const DEFAULT_SIZE = { width: 1280, height: 720 };
const STYLES_WAIT_MS = 3000;

/** window.open's features for a remembered place ({ left, top, width, height }), or the default size. */
export function windowFeatures(place) {
  const usable = place && place.width >= 200 && place.height >= 120 && Object.values(place).every(Number.isFinite);
  const { width, height, left, top } = usable ? place : DEFAULT_SIZE;
  return `popup,width=${width},height=${height}` + (left === undefined ? "" : `,left=${left},top=${top}`);
}

function savedPlace() {
  try { return JSON.parse(localStorage.getItem(PLACE_KEY)); } catch (error) { return null; }
}

export class VideoPopup {
  constructor(store, transport) {
    this.store = store;
    this.transport = transport;
    this.picture = null;               // the player's element, .video-window (VideoWindow.js gives it)
    this.window = null;
    this.release = [];                 // what to undo when the window goes
    this.bringBack = this.bringBack.bind(this);
  }

  toggle() {
    if (this.window) this.bringBack(); else this.open();
  }

  open() {
    const popup = window.open("", "", windowFeatures(savedPlace()));
    if (!popup) {
      this.store.showToast("The browser blocked the video's window: allow pop-ups for this page, then try again");
      return;
    }
    this.window = popup;
    this.home = this.picture.parentNode;
    const page = popup.document;
    page.title = `Video · ${this.store.project.song.name}`;
    page.body.className = "video-popup";
    const styles = [...document.querySelectorAll('link[rel="stylesheet"]')].map(({ href }) => new Promise(done => {
      const link = Object.assign(page.createElement("link"), { rel: "stylesheet", href });
      link.onload = link.onerror = done;
      page.head.append(link);
    }));
    const stage = Object.assign(page.createElement("div"), { className: "video-stage" });
    const fullScreen = Object.assign(page.createElement("button"), { className: "button full-screen", textContent: "Full screen" });
    fullScreen.onclick = () => {
      fullScreen.blur();
      if (page.fullscreenElement) page.exitFullscreen(); else page.documentElement.requestFullscreen().catch(() => {});
    };
    page.addEventListener("fullscreenchange", () => { fullScreen.textContent = page.fullscreenElement ? "Leave full screen" : "Full screen"; });
    page.body.append(stage, fullScreen);
    stage.append(this.picture);
    popup.addEventListener("pagehide", this.bringBack);        // closed (or reloaded) by hand
    window.addEventListener("pagehide", this.bringBack);       // the editor goes: its video window too
    this.release = [attachKeyboard(this.store, this.transport, page), alsoDriveFrom(popup)];
    this.changed(true);
    // The title cards are drawn with the fonts of the page they are on: again once it has them.
    Promise.race([Promise.all(styles), new Promise(done => setTimeout(done, STYLES_WAIT_MS))])
      .then(() => { if (this.window === popup) this.changed(true); });
  }

  bringBack() {
    const popup = this.window;
    if (!popup) return;
    this.window = null;
    popup.removeEventListener("pagehide", this.bringBack);
    window.removeEventListener("pagehide", this.bringBack);
    for (const undo of this.release) undo();
    this.release = [];
    try {
      const place = { left: popup.screenX, top: popup.screenY, width: popup.innerWidth, height: popup.innerHeight };
      if (!popup.document.fullscreenElement) localStorage.setItem(PLACE_KEY, JSON.stringify(place));
    } catch (error) { /* private mode */ }
    this.home.append(this.picture);
    popup.close();
    this.changed(false);
  }

  changed(out) {
    this.store.videoOut = out;
    this.store.videoMoves = (this.store.videoMoves || 0) + 1;   // VideoWindow.js draws the title cards again
    this.store.notify();
  }
}
