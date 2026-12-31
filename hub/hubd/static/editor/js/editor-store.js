// The editor's state and the actions that change it, in one place.
//
// Components subscribe to be re-rendered when something they show changes (`notify`).
// The timeline and the video window are canvases redrawn every animation frame; they read
// the store directly, so fast-changing values (playhead, hover) don't re-render components.
//
// Time in the store is "song seconds": seconds from the start of the song's range, the part
// of the take where the bounce and the cameras overlap (hub/hubd/editor_projects.py).
//
// Sync (docs/editor-plan.md section 4b), opened by its button only: meanwhile the range is the
// whole take, one camera shows at a time, and the audio can be moved against the video. Save
// makes the new place one more change to the edit, undone like any other (user, 2026-12-31).
import * as EditModel from "./edit-model.js";
import { takeSpanNs, withAudioAt } from "./audio-position.js";
import { sameState, stateFromProject, stateOf, stateToFile } from "./edit-state.js";
import { cutsFromFile, NS_PER_SECOND } from "./time-format.js";
import { saveEdit } from "./api.js";
import { DEFAULT_STORY_SECONDS, cutsInStory } from "./story.js";

const SAVE_DELAY_MS = 800;
export const FRAME_SECONDS = 1 / 30;
export const MAX_PIXELS_PER_SECOND = 320;
/** The shortest video the start and end may leave (seconds). */
export const MIN_VIDEO_SECONDS = 1;

export class EditorStore {
  constructor(project) {
    this.project = project;
    this.cameras = project.cameras.map((camera, index) => ({ ...camera, index, number: index + 1 }));
    this.camerasById = new Map(this.cameras.map(camera => [camera.id, camera]));

    this.syncMode = false;
    this.beforeSync = null;                  // while Sync is open: { state, step, view }, to go back to
    this.syncStartNs = null;                 // where the audio was when it opened
    this.automaticStartNs = project.bounce.automatic_start_ns;     // where the hub puts the audio by itself
    this.aligning = project.bounce.aligning === true;              // it's finding that out now

    // The edit itself (audio, cuts, start and end, look, title, story, …): edit-state.js has it all.
    Object.assign(this, stateFromProject(project));
    this.history = new EditModel.History();
    // An older state being looked at (checkpoints): { checkpoint, previous }, previous being
    // today's state when it was open here before, or null. Nothing can be changed meanwhile.
    this.viewing = project.checkpoint ? { checkpoint: project.checkpoint, previous: null } : null;

    this.step = "cut";                       // "cut" | "look" | "video" (title, border, thumbnail) | "story"
    this.looks = null;                       // looks.json, loaded by the page
    this.comparing = false;                  // held down on the video: show without the look

    // The smart cut runs loaded so far, for the Music lane and the reasons (docs/ai-cut-plan.md).
    this.aiRuns = new Map();
    this.musicFor = undefined;               // the run the Music lane was last worked out for
    this.musicCache = null;

    this.playheadSeconds = 0;
    this.isPlaying = false;
    this.hover = null;            // { seconds, x, lane } while the mouse is over the timeline
    this.gesture = null;          // the drag in progress, see timeline-pointer.js
    this.selectedCutIndex = -1;

    this.pixelsPerSecond = 1;     // set to "whole song" once the timeline knows its width
    this.viewStartSeconds = 0;
    this.fitWholeSong = true;
    this.timelineWidth = 0;

    this.saveState = "saved";     // "saved" | "unsaved" | "saving" | "error"
    this.saveProblem = null;
    this.saveTimer = null;
    this.saves = Promise.resolve();          // one save at a time, in order
    this.savedAt = project.edit.saved_at ?? null;   // the state on the hub this page's edit came from
    this.toast = null;
    this.listeners = new Set();
  }

  // -- subscriptions
  subscribe(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  notify() {
    for (const listener of this.listeners) listener();
  }

  showToast(text) {
    this.toast = text;
    this.notify();
    clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => { this.toast = null; this.notify(); }, 3000);
  }

  // -- time on the hub clock, and the cameras
  /** Bounce seconds at song time 0 (positive: the bounce started before the song's range). */
  get bounceOffsetSeconds() {
    return (this.rangeStartNs - this.bounceStartNs) / NS_PER_SECOND;
  }

  hubNsAt(songSeconds) {
    return this.rangeStartNs + songSeconds * NS_PER_SECOND;
  }

  /** Seconds into the camera's file at a song time. */
  cameraFileSeconds(camera, songSeconds) {
    return (this.hubNsAt(songSeconds) - camera.file_zero_ns) / NS_PER_SECOND;
  }

  /** Song seconds at which the camera starts and stops recording (may be outside the song). */
  recordedSpan(camera) {
    return [(camera.first_frame_ns - this.rangeStartNs) / NS_PER_SECOND,
            (camera.last_frame_ns - this.rangeStartNs) / NS_PER_SECOND];
  }

  isRecording(camera, songSeconds) {
    const [start, end] = this.recordedSpan(camera);
    return songSeconds >= start && songSeconds <= end;
  }

  /** Holes (the camera stopped for a while: no picture) in song seconds: [[start, end], ...]. */
  holes(camera) {
    return (camera.holes_ns || []).map(([start, end]) => [
      (start - this.rangeStartNs) / NS_PER_SECOND, (end - this.rangeStartNs) / NS_PER_SECOND]);
  }

  /** Recording, and not in a hole. (In a hole the preview and the video hold the last picture.) */
  hasPicture(camera, songSeconds) {
    return this.isRecording(camera, songSeconds)
      && !this.holes(camera).some(([start, end]) => start < songSeconds && songSeconds < end);
  }

  /** Rough sections (dropped frames) in song seconds: [[start, end], ...]. */
  roughSections(camera) {
    return camera.rough_sections_ns.map(([start, end]) => [
      (start - this.rangeStartNs) / NS_PER_SECOND, (end - this.rangeStartNs) / NS_PER_SECOND]);
  }

  hasRoughSectionIn(camera, start, end) {
    return this.roughSections(camera).some(([roughStart, roughEnd]) => roughStart < end && start < roughEnd);
  }

  cameraAt(songSeconds) {
    return this.camerasById.get(EditModel.cameraAt(this.cuts, songSeconds));
  }

  shots() {
    return EditModel.shots(this.cuts, this.songSeconds).map(shot => ({ ...shot, camera: this.camerasById.get(shot.cameraId) }));
  }

  // -- changing the edit: every change goes through here (undo, saving, redrawing)
  /**
   * Make a change to the edit. `label` names it for undo ("undo title"); `key` is what is
   * being dragged or typed in, so that one drag, or a word, is one step to undo.
   */
  change(label, apply, { key = null } = {}) {
    if (this.refuseChange()) return;
    const before = stateOf(this);
    apply();
    if (!sameState(before, stateOf(this))) {
      this.history.record(before, label, key);
      this.scheduleSave();
    }
    this.notify();
  }

  /** True (and says why) when the edit can't be changed: sync mode, or an older state on screen. */
  refuseChange() {
    if (this.syncMode) return true;
    if (!this.viewing) return false;
    this.showToast("This is an older version: restore it first to change it");
    return true;
  }

  changeCuts(label, cuts, { warnAbout, key } = {}) {
    this.change(label, () => { this.cuts = cuts; }, { key });
    if (warnAbout && !this.viewing) this.warnAboutShot(warnAbout.camera, warnAbout.start, warnAbout.end);
  }

  warnAboutShot(camera, start, end) {
    const [recordStart, recordEnd] = this.recordedSpan(camera);
    if (start < recordStart - 0.05 || end > recordEnd + 0.05) {
      this.showToast(`${camera.label} didn't record all of this: the picture is black where it didn't`);
    } else if (this.holes(camera).some(([holeStart, holeEnd]) => holeStart < end - 0.05 && start + 0.05 < holeEnd)) {
      this.showToast(`${camera.label} stopped during part of this: the picture stands still there`);
    } else if (this.hasRoughSectionIn(camera, start, end)) {
      this.showToast(`${camera.label} dropped frames in this stretch: it may stutter (striped)`);
    }
  }

  chooseCameraForStretch(camera, start, end) {
    this.changeCuts("camera", EditModel.chooseCameraForStretch(this.cuts, camera.id, start, end, this.songSeconds),
                    { warnAbout: { camera, start, end } });
  }

  cutToCameraAtPlayhead(camera) {
    if (this.syncMode) {
      this.showCamera(camera);
      return;
    }
    const at = this.playheadSeconds;
    if (!this.hasPicture(camera, at)) {
      this.showToast(`${camera.label} wasn't recording here`);
      return;
    }
    this.changeCuts("camera", EditModel.cutToCameraAt(this.cuts, camera.id, at));
  }

  /** Set shot `index`'s camera move (camera-move.js; null: none). */
  setShotMove(index, move) {
    if (index < 0 || index >= this.cuts.length) return;
    this.changeCuts("camera move", EditModel.setShotMove(this.cuts, index, move), { key: move ? `move:${index}:${move.kind}` : null });
  }

  removeSelectedCut() {
    const index = this.selectedCutIndex;
    if (index <= 0 || this.refuseChange()) return;
    this.selectedCutIndex = -1;
    this.changeCuts("removed cut", EditModel.removeCut(this.cuts, index));
  }

  /** Put an AI cut run's cuts in as the song's cut (undo brings back the cut before).
   *  The run's times are against the song range it was made with: moved onto today's. */
  applyAiRun(run) {
    const offsetNs = run.range_ns[0] - this.rangeStartNs;
    const cuts = EditModel.normalize(cutsFromFile(run.cuts, offsetNs).filter(cut => cut.atSeconds < this.songSeconds));
    if (!cuts.length) {
      this.showToast("That run has no cuts inside this song");
      return;
    }
    this.aiRuns.set(run.id, run);
    this.selectedCutIndex = -1;
    this.change("smart cut", () => { this.cuts = cuts; this.aiRunId = run.id; });
  }

  /** The smart cut run this cut came from, once the page has loaded it (AiCutBar.js), or null. */
  get aiRun() {
    return this.aiRuns.get(this.aiRunId) || null;
  }

  keepAiRun(run) {
    this.aiRuns.set(run.id, run);
    this.notify();
  }

  /** The Music lane from the AI run's listening: sections and moments in song seconds, or null. */
  get music() {
    if (this.musicFor !== this.aiRun) {             // worked out once per run (drawn every frame)
      this.musicFor = this.aiRun;
      this.musicCache = this.musicOf(this.aiRun);
    }
    return this.musicCache;
  }

  musicOf(run) {
    const answer = run && run.listening && run.listening.answer;
    if (!answer) return null;
    const scale = 1 + (run.drift_ppm || 0) * 1e-6;
    const songSecondsOf = bounceSeconds => (run.bounce_start_ns + bounceSeconds * NS_PER_SECOND * scale - this.rangeStartNs) / NS_PER_SECOND;
    return {
      sections: (answer.sections || []).map(section => ({
        start: songSecondsOf(section.start), end: songSecondsOf(section.end),
        label: [section.kind, section.leader].filter(part => part && part !== "none").join(" · ").replace(/_/g, " "),
        notes: [section.character, section.notes].filter(Boolean).join(". ") })),
      moments: (answer.moments || []).map(moment => ({
        at: songSecondsOf(moment.time), label: [moment.instrument, moment.what].filter(Boolean).join(": ") })),
    };
  }

  /** A camera's tags for this take changed (the AI cut's Cameras settings). */
  setCameraTags(cameraId, tags) {
    const camera = this.camerasById.get(cameraId);
    if (camera) {
      camera.tags = tags;
      camera.tags_from = "take";
    }
    this.notify();
  }

  undo() { if (!this.syncMode) this.stepHistory(this.history.undo(stateOf(this)), "Undone"); }

  redo() { if (!this.syncMode) this.stepHistory(this.history.redo(stateOf(this)), "Redone"); }

  /** Put a whole state on the page. With another range (the audio elsewhere), the playhead stays
   *  on the same moment of the video, and the timeline fits the new length. */
  takeState(state) {
    const playheadNs = this.hubNsAt(this.playheadSeconds);
    Object.assign(this, state);
    this.musicFor = undefined;               // worked out for the range
    this.playheadSeconds = Math.max(0, Math.min(this.songSeconds, (playheadNs - this.rangeStartNs) / NS_PER_SECOND));
    this.setTimelineWidth(this.timelineWidth);
  }

  stepHistory(found, what) {
    if (!found) return;
    this.takeState(found.state);
    this.selectedCutIndex = -1;
    this.scheduleSave();
    this.showToast(`${what}: ${found.label}`);          // it may be in a step that isn't open
  }

  // -- older states (checkpoints: hub/hubd/checkpoints.py)
  /**
   * Look at a checkpoint: `project` is the song opened at it (api.js loadCheckpoint). False if
   * it can't be shown on this page (it has other audio): open it anew.
   */
  view(project) {
    if (project.version !== this.project.version) return false;
    this.viewing = { checkpoint: project.checkpoint, previous: this.viewing ? this.viewing.previous : stateOf(this) };
    this.takeState(stateFromProject(project));
    this.selectedCutIndex = -1;
    this.notify();
    return true;
  }

  /** Back to today's state. False if this page never had it (opened at a checkpoint). */
  stopViewing() {
    if (!this.viewing || !this.viewing.previous) return false;
    this.takeState(this.viewing.previous);
    this.viewing = null;
    this.notify();
    return true;
  }

  /** The hub has made the checkpoint on screen the song's edit again. Undo goes back from it, too. */
  restored(savedAt) {
    this.history.record(this.viewing.previous, "restored checkpoint");
    this.viewing = null;
    this.savedAt = savedAt;
    this.saveState = "saved";
    this.notify();
  }

  // -- the look
  setStep(step) {
    this.step = step;
    this.hover = null;
    this.gesture = null;
    this.notify();
  }

  /** The chosen film overlay: { id, mode, strength, preview_url } or null. */
  activeOverlay() {
    const key = Object.keys(this.look.effects).find(k => k.startsWith("overlay:"));
    const overlay = key && (this.overlays || []).find(o => `overlay:${o.id}` === key);
    return overlay ? { ...overlay, strength: this.look.effects[key] } : null;
  }

  filterSettings(id = this.look.filter) {
    return this.looks?.filters.find(filter => filter.id === id)?.grade || {};
  }

  /** Tap a filter: choose it (at full strength). Its strength slider shows under the row. */
  tapFilter(id) {
    if (this.look.filter === id) return;
    this.change("filter", () => { this.look = { ...this.look, filter: id, filter_strength: 1 }; });
  }

  /** Tap an effect: on (at its default strength) or, if it's on, off (user, 2026-11-16).
   *  Film overlays ("overlay:<id>") are one at a time: choosing one replaces the other. */
  tapEffect(id) {
    if (this.look.effects[id] != null) {
      this.removeEffect(id);
      return;
    }
    const isOverlay = id.startsWith("overlay:");
    const effect = isOverlay ? (this.overlays || []).find(o => `overlay:${o.id}` === id) : this.looks.effects.find(e => e.id === id);
    const effects = Object.fromEntries(Object.entries(this.look.effects).filter(([key]) => !(isOverlay && key.startsWith("overlay:"))));
    this.change("effect", () => { this.look = { ...this.look, effects: { ...effects, [id]: effect.default_strength } }; });
  }

  setStrength(target, strength) {
    this.change(target === "filter" ? "filter strength" : "effect strength", () => {
      this.look = target === "filter" ? { ...this.look, filter_strength: strength }
        : { ...this.look, effects: { ...this.look.effects, [target]: strength } };
    }, { key: `strength:${target}` });
  }

  /** An Adjust slider: -1..1, 0 = untouched (definitions in looks.json "adjustments"). */
  setAdjustment(id, value) {
    const adjust = { ...this.look.adjust, [id]: value };
    if (!value) delete adjust[id];
    this.change("adjustment", () => { this.look = { ...this.look, adjust }; }, { key: `adjust:${id}` });
  }

  resetAdjustments() {
    this.change("adjustments", () => { this.look = { ...this.look, adjust: {} }; });
  }

  removeEffect(id) {
    const effects = { ...this.look.effects };
    delete effects[id];
    this.change("effect", () => { this.look = { ...this.look, effects }; });
  }

  /** @param {{ atSeconds?: number, darken?: number } | null} changes the thumbnail's frame and darkening, or null for none */
  setThumbnail(changes) {
    this.change("thumbnail", () => {
      this.thumbnail = changes === null ? null : { atSeconds: 0, darken: 0.3, ...(this.thumbnail || {}), ...changes };
    }, { key: changes && changes.atSeconds === undefined ? "thumbnail:darken" : null });
  }

  /** @param {string|null} channel a channel id from /api/youtube, or null for no upload */
  setYouTubeChannel(channel) {
    this.change("YouTube channel", () => { this.youtubeChannel = channel; });
  }

  setBrandingColour(colour) {
    this.change("border colour", () => { this.brandingColour = colour; }, { key: "branding-colour" });
  }

  setBranding(on) {
    this.change("border and logo", () => { this.branding = on; });
  }

  /** Change some of the title's settings ({ text, lines, colour, duration_s, on }). */
  setTitle(changes) {
    this.change("title", () => { this.title = { ...this.title, ...changes }; },
                { key: "on" in changes ? null : `title:${Object.keys(changes).join()}` });
  }

  // -- the video's start and end
  get isTrimmed() {
    return this.inSeconds > 0.001 || this.outSeconds < this.songSeconds - 0.001;
  }

  /** How long the rendered video is. */
  get videoSeconds() {
    return this.outSeconds - this.inSeconds;
  }

  /** The video starts here (on a frame; at least MIN_VIDEO_SECONDS before the end). */
  setInPoint(seconds) {
    const onFrame = Math.round(seconds / FRAME_SECONDS) * FRAME_SECONDS;
    this.change("video start", () => { this.inSeconds = Math.max(0, Math.min(onFrame, this.outSeconds - MIN_VIDEO_SECONDS)); }, { key: "in" });
  }

  /** The video ends here (on a frame; at least MIN_VIDEO_SECONDS after the start). */
  setOutPoint(seconds) {
    const onFrame = Math.round(seconds / FRAME_SECONDS) * FRAME_SECONDS;
    this.change("video end", () => { this.outSeconds = Math.min(this.songSeconds, Math.max(onFrame, this.inSeconds + MIN_VIDEO_SECONDS)); }, { key: "out" });
  }

  /** The whole song again. */
  clearTrim() {
    this.change("start and end", () => { this.inSeconds = 0; this.outSeconds = this.songSeconds; });
  }

  // -- the story's start and end, and its framing
  /** Where the story starts and ends: its own, else 30 s from the video's start. */
  get storyInSeconds() {
    return this.storyRange ? this.storyRange[0] : this.inSeconds;
  }

  get storyOutSeconds() {
    return this.storyRange ? this.storyRange[1] : Math.min(this.outSeconds, this.inSeconds + DEFAULT_STORY_SECONDS);
  }

  get storySeconds() {
    return this.storyOutSeconds - this.storyInSeconds;
  }

  /** The story starts here (on a frame; at least MIN_VIDEO_SECONDS before its end). */
  setStoryIn(seconds) {
    const onFrame = Math.round(seconds / FRAME_SECONDS) * FRAME_SECONDS;
    const out = this.storyOutSeconds;
    this.change("story start", () => { this.storyRange = [Math.max(0, Math.min(onFrame, out - MIN_VIDEO_SECONDS)), out]; }, { key: "story-in" });
  }

  /** The story ends here (on a frame; at least MIN_VIDEO_SECONDS after its start). */
  setStoryOut(seconds) {
    const onFrame = Math.round(seconds / FRAME_SECONDS) * FRAME_SECONDS;
    const start = this.storyInSeconds;
    this.change("story end", () => { this.storyRange = [start, Math.min(this.songSeconds, Math.max(onFrame, start + MIN_VIDEO_SECONDS))]; }, { key: "story-out" });
  }

  /** Where the slice sits in this camera's picture, 0 (left edge) .. 1 (right edge). */
  setFraming(cameraId, position) {
    const place = Math.round(Math.min(1, Math.max(0, position)) * 10000) / 10000;
    this.change("story framing", () => { this.storyFraming = { ...this.storyFraming, [cameraId]: place }; }, { key: `framing:${cameraId}` });
  }

  /** In the story, dissolve at this cut (true) or glide the slice across (false). Undoable, like the cut. */
  setStoryDissolve(cutIndex, on) {
    this.setStoryDissolveAt([cutIndex], on);
  }

  /** The same for every cut inside the story. */
  setStoryDissolveEverywhere(on) {
    this.setStoryDissolveAt(cutsInStory(this.cuts, this.storyInSeconds, this.storyOutSeconds).map(({ index }) => index), on);
  }

  setStoryDissolveAt(indexes, on) {
    const cuts = this.cuts.map((cut, index) => {
      if (!indexes.includes(index)) return cut;
      const { storyGlide, ...rest } = cut;            // dissolve is the default: only a glide is marked
      return on ? rest : { ...rest, storyGlide: true };
    });
    this.changeCuts("story cut", cuts);
  }

  // -- the start and end the timeline shows and the keys I and O set: the story's in the
  //    Story step, the video's everywhere else
  get markIn() {
    return this.step === "story" ? this.storyInSeconds : this.inSeconds;
  }

  get markOut() {
    return this.step === "story" ? this.storyOutSeconds : this.outSeconds;
  }

  setMarkIn(seconds) {
    if (this.step === "story") this.setStoryIn(seconds); else this.setInPoint(seconds);
  }

  setMarkOut(seconds) {
    if (this.step === "story") this.setStoryOut(seconds); else this.setOutPoint(seconds);
  }

  setDissolve(seconds) {
    this.change("dissolve", () => { this.dissolveSeconds = seconds; }, { key: "dissolve" });
  }

  // -- Sync: move the audio against the video
  /** Open it: the whole take with the camera that's on now, and the audio to move. */
  openSync() {
    if (this.refuseChange()) return;
    if (this.saveState === "unsaved") this.saveNow();        // nothing is saved while it's open
    const camera = this.cameraAt(this.playheadSeconds) || this.cameras[0];
    this.beforeSync = { state: stateOf(this), step: this.step,
                        view: { pixelsPerSecond: this.pixelsPerSecond, viewStartSeconds: this.viewStartSeconds, fitWholeSong: this.fitWholeSong } };
    const [start, end] = takeSpanNs(this.cameras);
    this.syncMode = true;
    this.step = "cut";
    this.selectedCutIndex = -1;
    this.syncStartNs = this.bounceStartNs;
    this.fitWholeSong = true;
    this.takeState({ rangeStartNs: start, songSeconds: (end - start) / NS_PER_SECOND });
    this.showCamera(camera);
  }

  /** Leave it. save: the audio's place becomes part of the edit; if it would miss the video, Sync stays open. */
  closeSync(save) {
    const { state, step, view } = this.beforeSync;
    const moved = save && withAudioAt(state, this.bounceStartNs, this.project.bounce.duration_s, this.cameras);
    if (save && !moved) {
      this.showToast("The audio and the video don't overlap there");
      return;
    }
    this.syncMode = false;
    this.beforeSync = null;
    this.step = step;
    this.takeState(state);
    Object.assign(this, view);
    this.clampView();
    if (save) this.change("audio position", () => this.takeState({ ...moved, hasOwnPosition: true, alignedByHand: true }));
    this.notify();
  }

  /** The hub has aligned the audio (it does so right after an upload): `bounce` is the project's
   *  now. An edit that has its own place for the audio keeps it. */
  audioAligned(bounce) {
    this.aligning = false;
    this.automaticStartNs = bounce.automatic_start_ns;
    this.project.bounce.sync = bounce.sync;
    const aligned = state => (state.hasOwnPosition ? state
      : withAudioAt(state, bounce.automatic_start_ns, this.project.bounce.duration_s, this.cameras) || state);
    this.history.updateStates(aligned);
    if (this.viewing) {
      if (this.viewing.previous) this.viewing.previous = aligned(this.viewing.previous);
    } else if (this.syncMode) {
      const untouched = !this.bounceMovedSeconds;
      this.beforeSync.state = aligned(this.beforeSync.state);
      if (untouched) this.bounceStartNs = this.syncStartNs = this.beforeSync.state.bounceStartNs;
    } else {
      this.takeState(aligned(stateOf(this)));
    }
    this.notify();
  }

  /** Show this camera in the video window (Sync mode shows one camera, no cut). */
  showCamera(camera) {
    this.cuts = [{ atSeconds: 0, cameraId: camera.id, by: "user" }];
    this.notify();
  }

  /** Where the bounce starts on the hub clock, in nanoseconds (a JS number: ~256 ns steps). */
  setBounceStartNs(startNs) {
    this.bounceStartNs = startNs;
    this.notify();
  }

  /** Move the bounce later (positive) or earlier (negative) by `seconds`. */
  moveBounceBy(seconds) {
    this.setBounceStartNs(this.bounceStartNs + seconds * NS_PER_SECOND);
  }

  /** How far the audio has moved since Sync opened, in seconds. */
  get bounceMovedSeconds() {
    return !this.syncMode ? 0 : (this.bounceStartNs - this.syncStartNs) / NS_PER_SECOND;
  }

  // -- saving: the working copy on the hub, shortly after each change
  scheduleSave() {
    if (this.syncMode || this.viewing) return;           // neither is the song's edit
    this.saveState = "unsaved";
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => this.saveNow(), SAVE_DELAY_MS);
  }

  /** Save the edit as it is now. Resolves when the hub has it, or has refused it (saveState). */
  saveNow() {
    clearTimeout(this.saveTimer);
    if (this.syncMode || this.viewing) return this.saves;
    const edit = stateToFile(stateOf(this));
    this.saveState = "saving";
    this.notify();
    this.saves = this.saves.then(() => this.send(edit));
    return this.saves;
  }

  async send(edit) {
    const { take_id: takeId, song, version } = this.project;
    try {
      // song_version: the audio this page has. based_on: if another window has saved since, the hub keeps that state as a checkpoint
      const saved = await saveEdit(takeId, song.id, { ...edit, song_version: version, based_on: this.savedAt });
      this.savedAt = saved.saved_at ?? this.savedAt;
      if (saved.song_version !== version) {              // replaced on the hub page meanwhile
        this.onAudioReplaced?.();
        throw new Error("the audio track was replaced: opening the edit again");
      }
      this.saveState = this.saveState === "saving" ? "saved" : this.saveState;
      this.saveProblem = null;
    } catch (error) {
      this.saveState = "error";
      this.saveProblem = error.message;
    }
    this.notify();
  }

  /** Save, and throw if that didn't work: before anything made from the hub's copy. */
  async saveOrThrow() {
    await this.saveNow();
    if (this.saveState === "error") throw new Error(`the edit wasn't saved: ${this.saveProblem}`);
  }

  // -- the view: zoom and scroll
  setTimelineWidth(width) {
    this.timelineWidth = width;
    if (this.fitWholeSong) this.pixelsPerSecond = width / this.songSeconds;
    this.clampView();
  }

  get minimumPixelsPerSecond() {
    return this.timelineWidth / this.songSeconds;
  }

  clampView() {
    this.pixelsPerSecond = Math.max(this.minimumPixelsPerSecond || this.pixelsPerSecond, Math.min(MAX_PIXELS_PER_SECOND, this.pixelsPerSecond));
    const visibleSeconds = this.timelineWidth / this.pixelsPerSecond;
    this.viewStartSeconds = Math.max(0, Math.min(this.songSeconds - visibleSeconds, this.viewStartSeconds));
  }

  /** Zoom to `pixelsPerSecond`, keeping the point at `anchorSeconds` where it is on screen. */
  zoomTo(pixelsPerSecond, anchorSeconds = this.playheadSeconds) {
    const anchorX = (anchorSeconds - this.viewStartSeconds) * this.pixelsPerSecond;
    this.pixelsPerSecond = pixelsPerSecond;
    this.clampView();
    this.viewStartSeconds = anchorSeconds - anchorX / this.pixelsPerSecond;
    this.clampView();
    this.fitWholeSong = this.pixelsPerSecond <= this.minimumPixelsPerSecond * 1.0001;
    this.notify();
  }

  /** The zoom slider's position, 0 (whole song) .. 1 (closest), on a log scale. */
  get zoomPosition() {
    const minimum = this.minimumPixelsPerSecond;
    if (!minimum) return 0;
    return Math.log(this.pixelsPerSecond / minimum) / Math.log(MAX_PIXELS_PER_SECOND / minimum);
  }

  setZoomPosition(position) {
    const minimum = this.minimumPixelsPerSecond;
    this.zoomTo(minimum * Math.exp(position * Math.log(MAX_PIXELS_PER_SECOND / minimum)));
  }

  scrollBy(seconds) {
    this.viewStartSeconds += seconds;
    this.clampView();
  }

  xOf(songSeconds) {
    return (songSeconds - this.viewStartSeconds) * this.pixelsPerSecond;
  }

  secondsAtX(x) {
    return Math.max(0, Math.min(this.songSeconds, this.viewStartSeconds + x / this.pixelsPerSecond));
  }
}
