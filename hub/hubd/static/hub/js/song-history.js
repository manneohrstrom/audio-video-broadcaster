// What happened to one edit (a song in the code), as one list in time order (user,
// 2026-12-31: "clearly see this is where version 3 of the bounce was uploaded, …"):
// bounces, videos, stories, uploads to YouTube and checkpoints, newest first. Pure, no DOM.

import { checkpointName } from "shared/checkpoint-label.js";
import { fmtDur } from "./format.js";

const ACTIVE = ["queued", "rendering", "paused", "checking", "writing"];
const SWAP_S = 10;       // an upload becomes the edit's audio within this many seconds of finishing

/**
 * The rows of its table, from /api/ingest's song: { kind, key, at (Unix seconds), and what
 * it's about }. kinds: "bounce" { bounce }, "video" { video, checkpoint } (stories
 * too: video.format), "render" { job, checkpoint } (waiting, being made or failed),
 * "checkpoint" { checkpoint }. A video's YouTube upload is part of its row (user, 2026-12-31).
 */
export function historyRows(song) {
  const rows = [];
  const add = (kind, id, at, more) => rows.push({ kind, key: `${kind}/${id}`, at: at || 0, ...more });
  // A render and the video that comes of it are the same row, so a name being typed survives.
  const sameRow = made => (made.key ? { key: `made/${made.key}` } : {});
  const checkpoints = new Map((song.checkpoints || []).map(checkpoint => [checkpoint.id, checkpoint]));
  const shown = new Set();             // checkpoints a video or render row already opens

  for (const bounce of song.versions || []) add("bounce", bounce.version, bounce.at, { bounce });

  for (const video of song.videos || []) {
    const checkpoint = checkpoints.get(video.checkpoint) || null;
    const name = `${video.format || "video"}${video.number}`;
    if (checkpoint) shown.add(checkpoint.id);
    add("video", name, video.made_at || (checkpoint && checkpoint.at), { video, checkpoint, ...sameRow(video) });
  }

  for (const job of song.jobs || []) {
    const checkpoint = checkpoints.get(job.checkpoint) || null;
    if (checkpoint) shown.add(checkpoint.id);
    add("render", `${job.kind}${job.checkpoint || ""}`, ACTIVE.includes(job.status) ? job.queued_at : job.finished || job.queued_at,
        { job, checkpoint, ...sameRow(job) });
  }

  for (const checkpoint of checkpoints.values()) {
    const onlyForItsVideo = checkpoint.kind === "video" || checkpoint.kind === "story";       // whose row has its name
    if (onlyForItsVideo && shown.has(checkpoint.id)) continue;
    const upload = uploadItMadeWayFor(checkpoint, song.versions || []);
    add("checkpoint", checkpoint.id, upload ? upload.at : checkpoint.at, { checkpoint, before: Boolean(upload) });
  }
  // At the same moment: what came of it above what it came from.
  const order = ["video", "render", "checkpoint", "bounce"];
  const rank = row => (row.before ? order.length : order.indexOf(row.kind));
  return rows.sort((a, b) => b.at - a.at || rank(a) - rank(b));
}

/**
 * The upload that replaced the audio in this checkpoint, or undefined. The hub keeps the old
 * edit just after the upload finishes, but it's the edit from before it, so the table shows it
 * below the upload (user, 2026-12-31). "Update with latest audio" makes the same kind of
 * checkpoint with no upload at that moment: that one stays at its own time.
 */
function uploadItMadeWayFor(checkpoint, bounces) {
  if (checkpoint.kind !== "before_new_audio") return undefined;
  return bounces.find(bounce => bounce.complete && bounce.at <= checkpoint.at && checkpoint.at - bounce.at < SWAP_S);
}

/** "Video 3" or "Story 2": videos and stories are numbered on their own. */
export const videoLabel = video => `${video.format === "story" ? "Story" : "Video"} ${video.number}`;

const isStory = ({ kind, video, job, checkpoint }) =>
  (kind === "video" ? video.format : kind === "render" ? job.kind : checkpoint.kind) === "story";

/** "0:14 to 0:34": where the video made from this checkpoint starts and ends, or its story. */
export function partOf(checkpoint, story = false) {
  const [start, end] = story ? checkpoint.story_s : [checkpoint.start_s, checkpoint.end_s];
  return `${fmtDur(start)} to ${fmtDur(end)}`;
}

/** What the playlist for the screens calls the edit in this row (hub/hubd/playlist.py); null when the row has none. */
export function playlistItem(take, song, row) {
  if (row.kind === "latest") return `${take}/${song}/latest`;
  return row.checkpoint ? `${take}/${song}/${row.checkpoint.id}${isStory(row) ? "/story" : ""}` : null;
}

/** An item of the playlist in words: { take (its id), edit, version, part }, with what /api/ingest knows of it. */
export function describeItem(item, ingest) {
  const [take, id, version] = item.split("/");
  const song = ((((ingest && ingest.takes) || {})[take] || {}).audio || { songs: [] }).songs.find(one => one.id === id);
  const found = { take, edit: song ? song.name : id, version: "", part: "" };
  if (version === "latest") return { ...found, version: "latest changes" };
  const row = song && historyRows(song).find(one => playlistItem(take, id, one) === item);
  if (!row) return found;
  const name = row.kind === "video" ? [videoLabel(row.video), row.video.name].filter(Boolean).join(" · ")
    : row.kind === "render" ? row.job.name || (isStory(row) ? "new story" : "new video") : checkpointName(row.checkpoint);
  return { ...found, version: name, part: partOf(row.checkpoint, isStory(row)) };
}

/** The first `count` rows, and always everything still being made. */
export function firstRows(rows, count) {
  return rows.filter((row, i) => i < count || (row.kind === "render" && ACTIVE.includes(row.job.status)));
}
