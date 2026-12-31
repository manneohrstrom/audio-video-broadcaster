import test from "node:test";
import assert from "node:assert/strict";
import { firstRows, historyRows } from "../../static/hub/js/song-history.js";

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
