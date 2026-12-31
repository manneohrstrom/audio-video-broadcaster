// The editor page, step 1 (the cut): header, then the video and transport on the left and the
// timeline on the right with a splitter between (user, 2026-11-28: with nine cameras the
// lanes left too little room for the video above them), footer.
// Steps 2-4 (look, title, story) show their panel beside the video and a slim timeline.
// Loads the project from the hub, then hands one EditorStore to everything below.
// While Sync is open (its button only) the header is the SyncBar and there are no steps.
import { useEffect, useMemo, useState } from "preact/hooks";
import { html } from "./html.js";
import { loadCheckpoint, loadProject, updateWithLatestAudio } from "../api.js";
import { EditorStore } from "../editor-store.js";
import { Transport } from "../transport.js";
import { VideoPlayer } from "../media/video-player.js";
import { CameraThumbnails } from "../media/thumbnails.js";
import { attachKeyboard } from "../keyboard.js";
import { VideoPopup } from "../video-popup.js";
import { VideoWindow } from "./VideoWindow.js";
import { TransportBar, ZoomSlider } from "./TransportBar.js";
import { Splitter, savedVideoHeight, savedVideoWidth } from "./Splitter.js";
import { Timeline } from "./Timeline.js";
import { AiCutBar } from "./AiCutBar.js";
import { MoveBar } from "./MoveBar.js";
import { LookPanel } from "./LookPanel.js";
import { TitlePanel } from "./TitlePanel.js";
import { StoryPanel } from "./StoryPanel.js";
import { MakeVideo } from "./MakeVideo.js";
import { Checkpoints, ViewingBar } from "./Checkpoints.js";
import { SyncBar, positionText } from "./SyncBar.js";
import { PreviewNotice } from "./PreviewNotice.js";
import { withLookTables } from "../look/look-tables.js";
import { Icon } from "shared/icons.js";
import { Chip } from "shared/chip.js";
import { formatSeconds } from "../time-format.js";

const ALIGNED_CHECK_MS = 3000;

export function App({ takeId, songId, checkpoint = null }) {
  const [project, setProject] = useState(null);
  const [problem, setProblem] = useState(null);

  useEffect(() => {
    (checkpoint ? loadCheckpoint(takeId, songId, checkpoint) : loadProject(takeId, songId))
      .then(setProject, error => setProblem(error.message));
  }, [takeId, songId]);

  if (problem) return html`<p class="message problem">Can't open this edit: ${problem}</p>`;
  if (!project) return html`<p class="message">Opening the pod bay doors…</p>`;
  return html`<${Editor} project=${project} />`;
}

/** Gone back to an older video? Then this gives it the newest upload, and opens the edit again with it. */
async function updateAudio(store, transport) {
  transport.pause();
  try {
    await store.saveOrThrow();
    await updateWithLatestAudio(store.project.take_id, store.project.song.id);
    location.reload();
  } catch (error) {
    store.showToast(`The audio wasn't updated: ${error.message}`);
  }
}

function Editor({ project }) {
  const store = useMemo(() => new EditorStore(project), [project]);
  const transport = useMemo(() => new Transport(store), [store]);
  const player = useMemo(() => new VideoPlayer(store), [store]);
  const popup = useMemo(() => new VideoPopup(store, transport), [store, transport]);
  useEffect(() => () => player.close(), [player]);
  useEffect(() => popup.bringBack, [popup]);
  window.editorDebug = { store, player, transport, popup };       // for the browser console and automated checks
  const [, rerender] = useState(0);
  const [videoHeight, setVideoHeight] = useState(savedVideoHeight());     // sync mode: video above the timeline
  const [videoWidth, setVideoWidth] = useState(savedVideoWidth());        // the cut: video beside the timeline
  const [waveform, setWaveform] = useState(null);
  const thumbnailsByCamera = useMemo(() => new Map(store.cameras.map(camera =>
    [camera.id, new CameraThumbnails(camera.thumbnails_url, () => {})])), [store]);

  useEffect(() => store.subscribe(() => rerender(n => n + 1)), [store]);
  useEffect(() => attachKeyboard(store, transport), [store, transport]);
  useEffect(() => {
    fetch("/editor/looks.json").then(r => r.json()).then(withLookTables)        // plus the colour tables from the Mac
      .then(looks => { store.looks = looks; store.notify(); }).catch(() => {});
    fetch("/api/overlays").then(r => r.json()).then(d => { store.overlays = d.overlays || []; store.notify(); }).catch(() => {});
    fetch(project.bounce.waveform_url).then(r => (r.ok ? r.json() : null)).then(setWaveform).catch(() => {});
    transport.player.load().catch(error => store.showToast(`The audio didn't load: ${error.message}`));
  }, [project]);
  useEffect(() => {
    store.onAudioReplaced = () => location.reload();
    if (!store.aligning) return undefined;            // else: the hub is aligning audio uploaded just now
    const timer = setInterval(() => loadProject(project.take_id, project.song.id).then(latest => {
      if (latest.version !== project.version || latest.bounce.aligning) return;
      clearInterval(timer);
      store.audioAligned(latest.bounce);
    }).catch(() => {}), ALIGNED_CHECK_MS);
    return () => clearInterval(timer);
  }, [store]);
  useEffect(() => {                                   // don't lose an edit when the tab closes
    const flush = event => {
      if (store.saveState === "unsaved") store.saveNow();
      if (store.syncMode && store.bounceMovedSeconds) {      // ask before losing a placement
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", flush);
    return () => window.removeEventListener("beforeunload", flush);
  }, [store]);

  const timeline = store.step === "cut" || store.syncMode
    ? html`<${Timeline} key=${store.syncMode ? "sync" : store.music ? "cut-music" : "cut"} store=${store} transport=${transport} thumbnailsByCamera=${thumbnailsByCamera} waveform=${waveform} />`
    : html`<${Timeline} key="look" compact store=${store} transport=${transport} thumbnailsByCamera=${thumbnailsByCamera} waveform=${waveform} />`;
  // The cut: the video column, a splitter and the timeline side by side in .main-area. The other
  // steps and sync mode: .main-area lays nothing out (display: contents) and the timeline goes below.
  // The video stays in the same place in the tree for every step, so changing step doesn't rebuild it.
  const cutLayout = store.step === "cut" && !store.syncMode;
  const saveLabel = { saved: "Saved", unsaved: "Not saved yet", saving: "Saving…", error: "Not saved" }[store.saveState];
  return html`
    <div class=${"editor" + (cutLayout ? " cut-step" : store.syncMode ? "" : " look-step") + (store.videoOut ? " video-out" : "")}
         style=${{ ...(videoHeight ? { "--video-area-height": `${videoHeight}px` } : {}),
                   ...(videoWidth ? { "--video-column-width": `${videoWidth}px` } : {}) }}>
      ${store.syncMode ? html`<${SyncBar} store=${store} transport=${transport} />` : html`
      <header class="editor-header">
        <div class="song-title">
          <strong>${project.song.name}</strong>
          <span class="details">${project.take_name ? `${project.take_name} (${project.take_id})` : `take ${project.take_id}`} · ${formatSeconds(store.songSeconds)}${store.isTrimmed ? ` · video ${formatSeconds(store.videoSeconds)}` : ""}</span>
          ${store.aligning && html`<${Chip} state="running" name="Aligning the audio" />`}
        </div>
        <nav class="steps" aria-label="Steps">
          <button aria-current=${store.step === "cut" ? "step" : null} onClick=${() => store.setStep("cut")}><${Icon} name="scissors" />Cut</button>
          <button aria-current=${store.step === "look" ? "step" : null} onClick=${() => store.setStep("look")}><${Icon} name="eye" />Look</button>
          <button aria-current=${store.step === "video" ? "step" : null} onClick=${() => store.setStep("video")}
                  title="The video: its title, border and thumbnail, and making it"><${Icon} name="clapper" />Video</button>
          <button aria-current=${store.step === "story" ? "step" : null} onClick=${() => store.setStep("story")}
                  title="An Instagram story: a 9:16 slice of the video"><${Icon} name="phone" />Story</button>
        </nav>
        <div class="header-actions">
          ${store.viewing ? html`<${ViewingBar} store=${store} />
          <${Checkpoints} key="checkpoints" store=${store} transport=${transport} thumbnailsByCamera=${thumbnailsByCamera} />` : html`
          <span class=${"save-state " + store.saveState} title=${store.saveProblem || ""}>${saveLabel}</span>
          <button class="round-key" disabled=${!store.history.canUndo} onClick=${() => store.undo()} aria-label="Undo" title=${`Undo${store.history.canUndo ? ": " + store.history.undoLabel : ""} (⌘Z)`}><${Icon} name="undo" /></button>
          <button class="round-key" disabled=${!store.history.canRedo} onClick=${() => store.redo()} aria-label="Redo" title=${`Redo${store.history.canRedo ? ": " + store.history.redoLabel : ""} (⇧⌘Z)`}><${Icon} name="redo" /></button>
          <${Checkpoints} key="checkpoints" store=${store} transport=${transport} thumbnailsByCamera=${thumbnailsByCamera} />
          <div class="step-keys">
            ${store.step === "cut" && project.newer_audio && html`<button class="button older-audio" onClick=${() => updateAudio(store, transport)}
                    title=${`This edit has older audio. Use ${project.newer_audio} instead: your cuts, look and titles stay, and the edit as it is now stays as a checkpoint`}><${Icon} name="warning" size=${17} />Update with latest audio</button>`}
            ${store.step === "cut" && html`<button class="button" onClick=${() => { transport.pause(); store.openSync(); }}
                    title=${`Move the audio against the video. It sits ${positionText(store)}`}><${Icon} name="tuningFork" size=${16} />Sync audio</button>`}
            ${store.step === "video" && html`<${MakeVideo} key="video" store=${store} />`}
            ${store.step === "story" && html`<${MakeVideo} key="story" store=${store} kind="story" />`}
          </div>`}
        </div>
        <${PreviewNotice} store=${store} project=${project} />
      </header>`}
      <div class="main-area">
        <div class="video-area">
          <div class="video-column">
            <${VideoWindow} store=${store} thumbnailsByCamera=${thumbnailsByCamera} player=${player} popup=${popup} />
            <${TransportBar} store=${store} transport=${transport} popup=${popup} showZoom=${!cutLayout} />
          </div>
          ${store.step === "look" && !store.syncMode && html`<${LookPanel} store=${store} />`}
          ${store.step === "video" && !store.syncMode && html`<${TitlePanel} store=${store} transport=${transport} />`}
          ${store.step === "story" && !store.syncMode && html`<${StoryPanel} store=${store} transport=${transport} />`}
        </div>
        ${cutLayout && html`<${Splitter} orientation="vertical" onResize=${setVideoWidth} />`}
        ${cutLayout && html`<div class="beside-splitter">
          <div class="timeline-tools"><${AiCutBar} store=${store} /><${MoveBar} store=${store} /><${ZoomSlider} store=${store} /></div>
          ${timeline}
        </div>`}
      </div>
      ${store.syncMode && html`<${Splitter} onResize=${setVideoHeight} />`}
      ${!cutLayout && html`<div class="below-splitter">${timeline}</div>`}
      ${store.syncMode ? html`
      <footer class="editor-footer">
        <span class="shortcuts">
          Pick a camera that shows a hit (a drum stroke, a clap) and find it with <kbd>←</kbd><kbd>→</kbd>;
          then move the audio until the sound lands on it: drag the waveform ·
          <kbd>,</kbd><kbd>.</kbd> 10 ms · <kbd>⇧</kbd><kbd>,</kbd><kbd>.</kbd> 1 frame ·
          <kbd>1</kbd>–<kbd>${store.cameras.length}</kbd> camera · <kbd>space</kbd> play
        </span>
        <${ModelPlate} />
      </footer>` : html`
      <footer class="editor-footer">
        <label for="dissolve">Dissolve
          <input id="dissolve" type="range" min="0" max="0.8" step="0.05" value=${store.dissolveSeconds}
                 onInput=${event => store.setDissolve(Number(event.target.value))} />
          <output>${store.dissolveSeconds.toFixed(2)} s</output>
        </label>
        <span class="shortcuts">
          drag on a camera to use it there · drag a shot to slide it · <kbd>space</kbd> play ·
          <kbd>1</kbd>–<kbd>${store.cameras.length}</kbd> camera from the playhead · <kbd>←</kbd><kbd>→</kbd> frame ·
          <kbd>⌫</kbd> remove cut · <kbd>I</kbd><kbd>O</kbd> ${store.step === "story" ? "story" : "video"} start / end · <kbd>⌘Z</kbd> undo
        </span>
        <${ModelPlate} />
      </footer>`}
      ${store.toast && html`<div class="toast" role="status">${store.toast}</div>`}
    </div>`;
}

/** The little plate on the instrument's corner, as on the back of a 1970s radio. */
function ModelPlate() {
  return html`<span class="model-plate" title="Studio Multicam editor · made at home, not on Jupiter">
    <span class="grille" aria-hidden="true"></span>SM-1 <small>multicam</small></span>`;
}
