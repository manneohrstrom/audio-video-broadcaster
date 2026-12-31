// A checkpoint in words, the same in the editor's list and the hub page's table
// (hub/hubd/checkpoints.py). Pure functions, no DOM.

/** "31 Dec, 10:15" from a Unix time in seconds. */
export function whenText(unixSeconds) {
  return new Date(unixSeconds * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** Its name: the user's, else when it was made. */
export function checkpointName(checkpoint) {
  return checkpoint.name || whenText(checkpoint.at);
}

const WHY = {
  manual: "saved by you",
  video: "Generate video",
  story: "Generate story video",
  before_restore: "kept before restoring an older one",
  before_smart_cut: "kept before a smart cut",
  before_new_audio: "kept before the audio was replaced",
  before_other_window: "kept before another window saved over it",
};

/** Why it's there, in a few words: the videos made from it, when there are any. */
export function checkpointReason(checkpoint) {
  const made = (checkpoint.videos || []).map(video => `${video.format === "story" ? "Story" : "Video"} ${video.number}`);
  return made.length ? made.join(", ") : WHY[checkpoint.kind] || "";
}
