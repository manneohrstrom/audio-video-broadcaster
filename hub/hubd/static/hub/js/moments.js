// Moments: a picture from somewhere in a take, for the background of its card (user,
// 2026-12-31: "so each take shows a moment from that video"). They come from the preview
// copies on the hub's SD card, so the STUDIO drive stays asleep.

const TRIES = 3;                          // a dark or missing moment: another one
const DARKEST = 16;                       // mean brightness (0-255) below which nothing would show
const LOAD_TIMEOUT_MS = 15000;

/** A random camera (not the one before, when there is another) and how far into its recording:
 * not the first or last tenth, where people are still walking to or from the cameras. */
export function pickMoment(cameras, before = null, random = Math.random) {
  const others = cameras.filter(camera => camera !== before);
  const from = others.length ? others : cameras;
  return from.length ? { camera: from[Math.floor(random() * from.length)], share: 0.1 + 0.8 * random() } : null;
}

/** Resolves on the event; rejects on an error or when it takes too long. */
function once(video, event) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("too slow")), LOAD_TIMEOUT_MS);
    video.addEventListener(event, () => { clearTimeout(timer); resolve(); }, { once: true });
    video.addEventListener("error", () => { clearTimeout(timer); reject(new Error("no picture")); }, { once: true });
  });
}

/** Mean brightness of what's on a canvas. */
function brightnessOf(canvas) {
  const small = document.createElement("canvas");
  small.width = 16; small.height = 9;
  const context = small.getContext("2d");
  context.drawImage(canvas, 0, 0, 16, 9);
  const { data } = context.getImageData(0, 0, 16, 9);
  let sum = 0;
  for (let i = 0; i < data.length; i += 4) sum += (data[i] + data[i + 1] + data[i + 2]) / 3;
  return sum / (data.length / 4);
}

/** Draws one frame of a preview copy. The video is let go at once: a page of them would keep
 * a decoder, and a connection to the hub, for every take. */
async function drawFrame(url, share, canvas) {
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.preload = "metadata";
  try {
    const ready = once(video, "loadedmetadata");
    video.src = url;
    await ready;
    const there = once(video, "seeked");
    video.currentTime = share * video.duration;
    await there;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
  } finally {
    video.removeAttribute("src");
    video.load();
  }
}

let queue = Promise.resolve();            // one at a time for the whole page: the hub has other work

/** Puts a new moment of the take on the canvas. Resolves with its camera, or null: nothing to
 * show, or wanted() said no when its turn came. */
export function drawMoment(take, cameras, canvas, before, wanted) {
  const turn = queue.then(async () => {
    for (let attempt = 0; attempt < TRIES && wanted(); attempt++) {
      const moment = pickMoment(cameras, before);
      if (!moment) return null;
      try {
        await drawFrame(`/media-proxy/${take}/${moment.camera}.mp4`, moment.share, canvas);
        if (brightnessOf(canvas) >= DARKEST) return moment.camera;
      } catch { /* that one can't be read: try another */ }
    }
    return null;
  });
  queue = turn.catch(() => {});
  return turn;
}
