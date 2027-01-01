import test from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

// The browser finds these through the page's import map (static/hub/index.html).
const VENDORED = { preact: "preact.module.js", "preact/hooks": "hooks.module.js", htm: "htm.module.js" };
const shared = new URL("../../static/shared/", import.meta.url);
registerHooks({ resolve: (name, context, next) => next(VENDORED[name] ? new URL("vendor/" + VENDORED[name], shared).href
  : name.startsWith("shared/") ? new URL("js/" + name.slice("shared/".length), shared).href : name, context) });
const { describeItem, firstRows, historyRows, playlistItem } = await import("../../static/hub/js/song-history.js");

const checkpoint = (id, at, kind = "manual", name = null) => ({ id, at, kind, name });
const song = {
  id: "track-1", name: "Track 1",
  versions: [{ version: 1, at: 100 }, { version: 2, at: 500 }],
  videos: [{ number: 1, format: "video", made_at: 300, checkpoint: "a", youtube: { status: "done", finished_at: 350 } },
           { number: 1, format: "story", made_at: 600, checkpoint: "b", youtube: null },
           { number: 2, format: "video", made_at: 700, checkpoint: null, youtube: { status: "uploading" } }],
  jobs: [{ kind: "edit", status: "rendering", queued_at: 800, checkpoint: "c" }, { kind: "edit", status: "error", queued_at: 200, finished: 250, checkpoint: "d" }],
  checkpoints: [checkpoint("a", 290, "video"), checkpoint("b", 590, "story", "Reel 1"), checkpoint("c", 799, "video"),
                checkpoint("d", 199, "video"), checkpoint("e", 400), checkpoint("f", 450, "before_restore"), checkpoint("g", 460, "video")],
};
const short = row => `${row.kind}@${row.at}`;

test("everything that happened to an edit is one list, newest first", () => {
  assert.deepEqual(historyRows(song).map(short), [
    "render@800", "video@700", "video@600", "bounce@500", "checkpoint@460", "checkpoint@450", "checkpoint@400",
    "video@300", "render@250", "bounce@100"]);
});

test("a video's own checkpoint is opened from its row; the others have a row of their own", () => {
  const rows = historyRows(song);
  assert.equal(rows.find(row => row.kind === "video" && row.at === 300).checkpoint.id, "a");
  assert.deepEqual(rows.filter(row => row.kind === "checkpoint").map(row => row.checkpoint.id), ["g", "f", "e"]);
});

test("the edit kept before an upload replaced its audio is below that upload", () => {
  const versions = [{ version: 1, at: 100, complete: true }, { version: 2, at: 500, complete: true }];
  const rows = historyRows({ id: "x", name: "X", versions, checkpoints: [
    checkpoint("swap", 500.4, "before_new_audio"), checkpoint("mine", 499), checkpoint("later", 900, "before_new_audio")] });
  assert.deepEqual(rows.map(row => row.key), ["checkpoint/later", "bounce/2", "checkpoint/swap", "checkpoint/mine", "bounce/1"]);
});

test("a render and the video that comes of it are the same row", () => {
  const key = "video-20261231-101500";
  const [render] = historyRows({ id: "x", name: "X", jobs: [{ kind: "edit", status: "writing", queued_at: 1, key }] });
  const [video] = historyRows({ id: "x", name: "X", videos: [{ number: 1, format: "video", made_at: 2, key }] });
  assert.equal(render.key, video.key);
});

test("what is being made always shows, also past the first rows", () => {
  const rows = historyRows({ ...song, jobs: [...song.jobs, { kind: "story", status: "queued", queued_at: 1 }] });
  assert.deepEqual(firstRows(rows, 2).map(short), ["render@800", "video@700", "render@1"]);
  assert.equal(new Set(rows.map(row => row.key)).size, rows.length);
  assert.deepEqual(historyRows({ id: "x", name: "X", versions: [] }), []);
});

test("the projector key's rows, and what the playlist calls them", () => {
  const points = { start_s: 14, end_s: 214, story_s: [20, 50] };
  const edit = { ...song, checkpoints: song.checkpoints.map(one => ({ ...one, ...points })) };
  // the story was made from a checkpoint that was there already
  edit.videos = edit.videos.map(video => (video.format === "story" ? { ...video, name: "Reel", checkpoint: "e" } : video));
  const items = historyRows(edit).map(row => playlistItem("T", "track-1", row));
  assert.deepEqual(items.filter(Boolean), ["T/track-1/c", "T/track-1/e/story", "T/track-1/b/story", "T/track-1/g", "T/track-1/f",
    "T/track-1/e", "T/track-1/a", "T/track-1/d"]);
  assert.equal(playlistItem("T", "track-1", { kind: "latest" }), "T/track-1/latest");
  const ingest = { takes: { T: { audio: { songs: [edit] } } } };
  assert.deepEqual(describeItem("T/track-1/a", ingest), { take: "T", edit: "Track 1", version: "Video 1", part: "0:14 to 3:34" });
  assert.deepEqual(describeItem("T/track-1/e/story", ingest), { take: "T", edit: "Track 1", version: "Story 1 · Reel", part: "0:20 to 0:50" });
  assert.equal(describeItem("T/track-1/latest", ingest).version, "latest changes");
  for (const known of [ingest, null]) assert.equal(describeItem("T/track-1/gone", known).version, "");
});
