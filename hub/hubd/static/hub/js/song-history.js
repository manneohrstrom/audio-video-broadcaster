// What happened to one edit (a song in the code), as one list in time order (user,
// 2026-12-31: "clearly see this is where version 3 of the bounce was uploaded, …"):
// bounces, videos, stories, uploads to YouTube and checkpoints, newest first. Pure, no DOM.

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

/** The first `count` rows, and always everything still being made. */
export function firstRows(rows, count) {
  return rows.filter((row, i) => i < count || (row.kind === "render" && ACTIVE.includes(row.job.status)));
}
