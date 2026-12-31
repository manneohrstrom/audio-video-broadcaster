// A screen for the audience (/screen): follows one of the show's feeds, which the hub decides. Any
// number of computers can have it open. It fetches one camera at a time from the hub, and the next one
// just before its turn at a change; the look is applied here.
import { CameraStream } from "./camera-stream.js";
import { ProgramPainter } from "./program-painter.js";
import { followShow } from "./follow-show.js";
import { camerasNeeded, programAt } from "./program.js";
import { loadLooks, lookToPaint } from "./looks.js";
import { keepAwake } from "./keep-awake.js";
import { deviceName, drawsWithoutVideos } from "./device.js";
import { reportEvery } from "./report.js";
import { rememberFeed, rememberedFeed, rememberSoundMs, rememberedSoundMs } from "./screen-feed.js";
import { TakeSound } from "./take-sound.js";

const LOOKS_RETRY_MS = 3000;
const VIDEOS_OUT = drawsWithoutVideos(navigator.userAgent);      // with a look: the <video>s out of the page (device.js)
const UNSEEN = "0.01";                 // or in it, under the canvas: not 0, which a browser may stop drawing

let state = null, looks = null;
const cameras = new Map();             // camera id -> { stream: CameraStream, video, coming }
const holder = document.getElementById("videos");
const painter = new ProgramPainter(/** @type {HTMLCanvasElement} */ (document.getElementById("picture")),
                                   id => cameras.has(id) ? cameras.get(id).video : undefined, { light: VIDEOS_OUT });
const screenId = Math.random().toString(36).slice(2, 10);
let feed = rememberedFeed(), soundMs = rememberedSoundMs();
const { clock } = followShow(news => {
  state = news;
  if (news.feed !== feed) rememberFeed(feed = news.feed);
  if (news.sound_ms !== soundMs) rememberSoundMs(soundMs = news.sound_ms);
  sound.follow(news.black ? null : news.sound, soundMs / 1000);
}, { screen: screenId, device: deviceName(navigator.userAgent), feed: () => feed, soundMs: () => soundMs });
const sound = new TakeSound(clock, silent => document.body.classList.toggle("silent", silent));

function addVideo(stream) {
  const video = Object.assign(document.createElement("video"), { muted: true, autoplay: true, playsInline: true, srcObject: stream });
  // Browsers pause a <video> that is taken out of the page, which showVideos does.
  video.addEventListener("pause", () => { if (video.srcObject) video.play().catch(() => {}); });
  holder.append(video);
  video.play().catch(() => {});
  return video;
}

function removeVideo(video) {
  if (!video) return;
  video.srcObject = null;
  video.remove();
}

function connect(id) {
  const camera = { stream: null, video: null, coming: null };
  camera.stream = new CameraStream(id, () => {
    // After a reconnection the old <video> keeps its last picture until the new one has one.
    removeVideo(camera.coming);
    const video = camera.coming = addVideo(camera.stream.stream);
    video.addEventListener("loadeddata", () => {
      if (camera.coming !== video) return;
      removeVideo(camera.video);
      camera.video = video;
      camera.coming = null;
      camera.stream.dropEarlier();
    }, { once: true });
  });
  cameras.set(id, camera);
}

function disconnect(id) {
  const { video, coming, stream } = cameras.get(id);
  stream.close();
  removeVideo(video);
  removeVideo(coming);
  cameras.delete(id);
}

/** The <video>s as the painter has decided: what the audience sees while it is plain. With a
 *  look they only feed the canvas. */
function showVideos() {
  const { showing, leaving, progress, blackness, plain } = painter;
  document.body.classList.toggle("plain", plain);
  const inPage = plain || !VIDEOS_OUT;
  if (inPage !== holder.isConnected) {
    if (inPage) document.body.prepend(holder);
    else holder.remove();
  }
  holder.style.opacity = plain ? String(1 - blackness) : UNSEEN;
  for (const [id, { video }] of cameras) {
    if (!video) continue;
    video.classList.toggle("on", blackness < 1 && (id === showing || id === leaving));
    video.classList.toggle("front", id === showing);
    video.style.opacity = id === showing && leaving ? String(progress) : "";
  }
}

function paint(now) {
  requestAnimationFrame(paint);
  if (!state) return;
  const hubTime = clock.time(performance.now() / 1000);
  const current = cameras.get(painter.showing)?.video ? painter.showing : null;
  const program = programAt(state, hubTime, current);
  painter.paint({ program, dissolve: state.dissolve, black: state.black || !program, look: lookToPaint(looks, state.look) }, now);
  // After LIVE nothing is on, and the last camera mustn't be asked for again and again.
  const needed = camerasNeeded(state, hubTime, current, program ? [painter.showing, painter.leaving] : []);
  for (const id of needed) if (!cameras.has(id)) connect(id);
  for (const id of [...cameras.keys()]) if (!needed.has(id)) disconnect(id);
  showVideos();
  document.body.classList.toggle("dark", painter.blackness === 1);          // the logo, once the picture is gone
}
requestAnimationFrame(paint);
setInterval(() => { for (const { stream } of cameras.values()) stream.check().catch(() => {}); }, 1000);

const getLooks = () => loadLooks().then(loaded => { looks = loaded; }, () => setTimeout(getLooks, LOOKS_RETRY_MS));
getLooks();
keepAwake();
reportEvery(2000, screenId, () => ({ camera: painter.blackness < 1 ? painter.showing : null, painted: painter.plain ? null : painter.painted, height: painter.plain ? null : painter.canvas.height,
                                     streams: [...cameras].map(([id, { stream }]) => ({ id, stats: stream.stats })) }));

document.addEventListener("click", () => {
  sound.allow();
  if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
});
document.addEventListener("fullscreenchange", () => document.body.classList.toggle("filled", !!document.fullscreenElement));
