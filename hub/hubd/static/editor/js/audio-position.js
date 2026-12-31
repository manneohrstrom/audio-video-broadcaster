// Where the audio sits against the video, as part of the edit (user, 2026-12-31): moving it
// changes the song's range, the part of the take where the audio and the Pi cameras overlap,
// and everything in the edit that is counted from the range's start. The same rules as the
// hub's (hub/hubd/editor_projects.py: song_range_ns, rebase_cuts, rebase_trim). Pure, no DOM.
import { NS_PER_SECOND } from "./time-format.js";

const piCameras = cameras => {
  const pis = cameras.filter(camera => camera.kind === "pi");
  return pis.length ? pis : cameras;
};

/** From the first Pi camera's first frame to the last one's last: what Sync shows. */
export function takeSpanNs(cameras) {
  const pis = piCameras(cameras);
  return [Math.min(...pis.map(camera => camera.first_frame_ns)), Math.max(...pis.map(camera => camera.last_frame_ns))];
}

/** The song's range with the audio starting at `startNs`, or null when it would miss the video. */
export function songRangeNs(startNs, durationSeconds, cameras) {
  const [first, last] = takeSpanNs(cameras);
  const range = [Math.max(startNs, first), Math.min(startNs + durationSeconds * NS_PER_SECOND, last)];
  return range[1] - range[0] >= NS_PER_SECOND ? range : null;
}

/** [start, end] moved by `shift` into 0..length, or null when less than a second is left. */
function movedPart([start, end], shift, length) {
  const moved = [Math.max(0, start + shift), Math.min(length, end + shift)];
  return moved[1] - moved[0] >= 1 ? moved : null;
}

/**
 * The state (edit-state.js) with its audio starting at `startNs`: the cuts, the start and end,
 * the story and the thumbnail stay on the same moments of the video. Null when the audio
 * would miss the video.
 */
export function withAudioAt(state, startNs, durationSeconds, cameras) {
  const range = songRangeNs(startNs, durationSeconds, cameras);
  if (!range) return null;
  const shift = (state.rangeStartNs - range[0]) / NS_PER_SECOND;
  const length = (range[1] - range[0]) / NS_PER_SECOND;
  const moved = state.cuts.map(cut => ({ ...cut, atSeconds: cut.atSeconds + shift }));
  const atStart = moved.filter(cut => cut.atSeconds <= 0).pop() || moved[0];       // the one on screen there
  const wasTrimmed = state.inSeconds > 0.001 || state.outSeconds < state.songSeconds - 0.001;
  const kept = wasTrimmed ? movedPart([state.inSeconds, state.outSeconds], shift, length) : null;
  const thumbnailAt = state.thumbnail && state.thumbnail.atSeconds + shift;
  return {
    ...state,
    bounceStartNs: startNs, rangeStartNs: range[0], songSeconds: length,
    cuts: [{ ...atStart, atSeconds: 0 }, ...moved.filter(cut => cut !== atStart && cut.atSeconds > 0 && cut.atSeconds < length)],
    inSeconds: kept ? kept[0] : 0, outSeconds: kept ? kept[1] : length,
    storyRange: state.storyRange && movedPart(state.storyRange, shift, length),
    thumbnail: state.thumbnail && thumbnailAt >= 0 && thumbnailAt <= length ? { ...state.thumbnail, atSeconds: thumbnailAt } : null,
  };
}
