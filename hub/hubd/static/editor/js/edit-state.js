// The part of the editor's store that is the edit: what is saved, undone, and kept in
// checkpoints. Always the whole of it (user, 2026-12-31: undo covers every change), so a new
// setting has to be added here, once, and then all three have it.
//
// The values are replaced, never changed in place, so a state can be kept by reference.
import { cutsFromFile, cutsToFile, NS_PER_SECOND } from "./time-format.js";

const seconds = ns => ns / NS_PER_SECOND;
const nanoseconds = s => Math.round(s * NS_PER_SECOND);

/** The state in a project (hub/hubd/editor_projects.py): its edit file, and where its audio sits. */
export function stateFromProject(project) {
  const { edit, bounce, range_ns: [rangeStartNs, rangeEndNs] } = project;
  const songSeconds = seconds(rangeEndNs - rangeStartNs), songName = project.song.name;
  const trim = edit.trim_ns;
  const story = edit.story || {};
  return {
    // The audio's t=0 on the hub clock, and the song's range that follows from it
    // (audio-position.js). hasOwnPosition: the edit says so; if not, the hub puts it there.
    bounceStartNs: bounce.start_ns, rangeStartNs, songSeconds,
    hasOwnPosition: edit.bounce_start_ns != null,
    alignedByHand: edit.aligned_by_hand === true,
    cuts: cutsFromFile(edit.cuts),
    dissolveSeconds: edit.dissolve_s ?? 0.3,
    // One filter with a strength and any number of effects with a strength each, for the
    // whole song (docs/editor.md, "Look"). Definitions: looks.json.
    look: { filter: "normal", filter_strength: 1, effects: {}, adjust: {}, ...(edit.look || {}) },
    // The border and logo on top of everything (brand/brand-border.png and brand-logo.png; the logo fades in): in the preview and the video.
    branding: edit.branding === true,
    brandingColour: edit.branding_colour || "#ffffff",
    // The title sequence (docs/editor.md, "Title sequence"; title/title-layout.js): the title,
    // its colour, the strip's title and the names under it, how long they stay (duration_s).
    // It runs from the video's start; start_s is kept in the file but no longer used.
    title: { on: false, text: songName, strip_title: "", lines: [], colour: "#f3ead8", start_s: 0, duration_s: 6, ...(edit.title || {}) },
    // The video's start and end (user, 2026-11-21): the edit keeps the whole song, the video is
    // rendered from inSeconds to outSeconds. In the file: trim_ns, from the range's start, or null.
    inSeconds: trim ? seconds(trim[0]) : 0,
    outSeconds: trim ? Math.min(songSeconds, seconds(trim[1])) : songSeconds,
    // The Instagram story (story.js): its own start and end (null until set: 30 s from the
    // video's start) and where the 9:16 slice sits in each camera's picture (camera id ->
    // 0 left edge .. 1 right edge; missing: the middle).
    storyRange: story.range_ns ? [seconds(story.range_ns[0]), Math.min(songSeconds, seconds(story.range_ns[1]))] : null,
    storyFraming: { ...(story.framing || {}) },
    // The YouTube thumbnail (user, 2026-12-01; hub/ingest/video_thumbnail.py): the frame at
    // atSeconds with the title on it, darkened by darken; null for none (YouTube picks one).
    thumbnail: edit.thumbnail ? { atSeconds: seconds(edit.thumbnail.at_ns), darken: edit.thumbnail.darken ?? 0.3 } : null,
    // The song's YouTube channel (user, 2026-12-01): a channel id, null for no upload, or
    // undefined for a song from before channels (MakeVideo.js decides).
    youtubeChannel: "youtube_channel" in edit ? edit.youtube_channel : undefined,
    // The smart cut run whose cut was last put in (docs/smart-cut.md).
    aiRunId: edit.ai_run || null,
  };
}

const KEYS = ["bounceStartNs", "rangeStartNs", "songSeconds", "hasOwnPosition", "alignedByHand", "cuts", "dissolveSeconds", "look", "branding", "brandingColour", "title", "inSeconds", "outSeconds",
              "storyRange", "storyFraming", "thumbnail", "youtubeChannel", "aiRunId"];

/** The state the store is in. */
export function stateOf(store) {
  return Object.fromEntries(KEYS.map(key => [key, store[key]]));
}

/** Are the two states the same edit? */
export function sameState(a, b) {
  return KEYS.every(key => a[key] === b[key] || JSON.stringify(a[key]) === JSON.stringify(b[key]));
}

/** A state as the edit file the hub saves. */
export function stateToFile(state) {
  const isTrimmed = state.inSeconds > 0.001 || state.outSeconds < state.songSeconds - 0.001;
  return {
    bounce_start_ns: state.hasOwnPosition ? Math.round(state.bounceStartNs) : null, aligned_by_hand: state.alignedByHand,
    cuts: cutsToFile(state.cuts), dissolve_s: state.dissolveSeconds, look: state.look,
    branding: state.branding, branding_colour: state.brandingColour, title: state.title,
    trim_ns: isTrimmed ? [nanoseconds(state.inSeconds), nanoseconds(state.outSeconds)] : null,
    story: { framing: state.storyFraming, range_ns: state.storyRange ? state.storyRange.map(nanoseconds) : null },
    ai_run: state.aiRunId,
    thumbnail: state.thumbnail ? { at_ns: nanoseconds(state.thumbnail.atSeconds), darken: state.thumbnail.darken } : null,
    ...(state.youtubeChannel !== undefined ? { youtube_channel: state.youtubeChannel } : {}),
  };
}
