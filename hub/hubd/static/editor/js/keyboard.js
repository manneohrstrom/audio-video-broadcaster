// Keyboard shortcuts (shown in the footer):
//   space: play / pause            1-9: that camera from the playhead on
//   left / right: one frame        shift + left / right: one second
//   delete / backspace: remove the selected cut
//   cmd/ctrl + Z: undo, + shift: redo       + / -: zoom in / out
//   I / O: the video starts / ends at the playhead (in the Story step: the story)
// Sync mode (sync by hand):
//   , / . : the bounce 10 ms earlier / later    shift + , / . : one frame earlier / later
//   1-9: show that camera
import { FRAME_SECONDS } from "./editor-store.js";

const NUDGE_SECONDS = 0.01;

/** page: the document whose keys count; the video's own window (video-popup.js) has the same ones. */
export function attachKeyboard(store, transport, page = document) {
  function onKey(event) {
    // Typing in a text field (the title's boxes): its keys are text, not shortcuts.
    const target = event.target;
    const typing = (target.tagName === "INPUT" && !["range", "checkbox", "color", "button"].includes(target.type))
      || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable;
    // … except undo in a box that is part of the edit: the browser's own knows only that box.
    const isUndo = event.code === "KeyZ" && (event.metaKey || event.ctrlKey);
    if (typing && !(isUndo && target.closest("[data-edit]"))) return;
    if (store.syncMode && (event.code === "Comma" || event.code === "Period") && !event.metaKey && !event.ctrlKey) {
      event.preventDefault();
      const direction = event.code === "Comma" ? -1 : 1;
      store.moveBounceBy(direction * (event.shiftKey ? FRAME_SECONDS : NUDGE_SECONDS));
    } else if (event.code === "Space") {
      event.preventDefault();
      transport.toggle();
    } else if (/^Digit[1-9]$/.test(event.code) && !event.metaKey && !event.ctrlKey) {
      const camera = store.cameras[Number(event.code.slice(5)) - 1];
      if (camera) store.cutToCameraAtPlayhead(camera);
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const direction = event.key === "ArrowLeft" ? -1 : 1;
      if (event.shiftKey) transport.seek(store.playheadSeconds + direction); else transport.stepFrames(direction);
    } else if ((event.key === "Backspace" || event.key === "Delete") && store.selectedCutIndex > 0) {
      event.preventDefault();
      store.removeSelectedCut();
    } else if (isUndo) {
      event.preventDefault();
      if (event.shiftKey) store.redo(); else store.undo();
    } else if ((event.code === "KeyI" || event.code === "KeyO") && !store.syncMode
               && !event.metaKey && !event.ctrlKey && !event.altKey) {
      if (event.code === "KeyI") store.setMarkIn(store.playheadSeconds); else store.setMarkOut(store.playheadSeconds);
    } else if (event.key === "+" || event.key === "=") {
      store.zoomTo(store.pixelsPerSecond * 1.5);
    } else if (event.key === "-") {
      store.zoomTo(store.pixelsPerSecond / 1.5);
    }
  }
  page.addEventListener("keydown", onKey);
  return () => page.removeEventListener("keydown", onKey);
}
