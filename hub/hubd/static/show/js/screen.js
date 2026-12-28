// A screen for the audience (/screen): follows the show the hub decides. Any number of
// computers can have it open. It fetches one camera at a time from the hub, and the next one
// just before a cut; the look is applied here.
import { CameraStream } from "./camera-stream.js";
import { ProgramPainter } from "./program-painter.js";
import { followShow } from "./follow-show.js";
import { camerasNeeded, programAt } from "./program.js";
import { loadLooks, lookToPaint } from "./looks.js";
import { keepAwake } from "./keep-awake.js";

const LOOKS_RETRY_MS = 3000;

let state = null, looks = null;
const cameras = new Map();             // camera id -> { stream: CameraStream, video }
const holder = document.getElementById("videos");
const painter = new ProgramPainter(/** @type {HTMLCanvasElement} */ (document.getElementById("picture")),
                                   id => cameras.has(id) ? cameras.get(id).video : undefined);
const { clock } = followShow(news => { state = news; }, { screen: Math.random().toString(36).slice(2, 10) });

function connect(id) {
  const video = Object.assign(document.createElement("video"), { muted: true, autoplay: true, playsInline: true });
  holder.append(video);
  const camera = { video, stream: null };
  camera.stream = new CameraStream(id, () => {
    video.srcObject = camera.stream.stream;
    video.play().catch(() => {});
  });
  cameras.set(id, camera);
}

function disconnect(id) {
  const { video, stream } = cameras.get(id);
  stream.close();
  video.srcObject = null;
  video.remove();
  cameras.delete(id);
}

function paint(now) {
  requestAnimationFrame(paint);
  if (!state) return;
  const hubTime = clock.time(performance.now() / 1000);
  const program = programAt(state, hubTime);
  painter.paint({ program, dissolve: state.dissolve, black: state.black || !program, look: lookToPaint(looks, state.look) }, now);
  // After LIVE nothing is on, and the last camera mustn't be asked for again and again.
  const needed = camerasNeeded(state, hubTime, program ? [painter.showing, painter.leaving] : []);
  for (const id of needed) if (!cameras.has(id)) connect(id);
  for (const id of [...cameras.keys()]) if (!needed.has(id)) disconnect(id);
  for (const [id, { video }] of cameras) video.classList.toggle("on", id === painter.showing && painter.blackness < 1);
  document.body.classList.toggle("without-look", painter.withoutLook);
  document.body.classList.toggle("dark", painter.blackness === 1);          // the logo, once the picture is gone
}
requestAnimationFrame(paint);
setInterval(() => { for (const { stream } of cameras.values()) stream.check().catch(() => {}); }, 1000);

const getLooks = () => loadLooks().then(loaded => { looks = loaded; }, () => setTimeout(getLooks, LOOKS_RETRY_MS));
getLooks();
keepAwake();

document.addEventListener("click", () => {
  if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
});
document.addEventListener("fullscreenchange", () => document.body.classList.toggle("filled", !!document.fullscreenElement));
