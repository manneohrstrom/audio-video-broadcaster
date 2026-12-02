// "Make video" in the editor's header: saves the edit, asks the hub to render the next
// video version of this song (video 1, 2, 3, … each with the bounce version chosen in the
// header; hub-ingest's edit_render.py, full-quality originals, YouTube settings), and
// shows its progress until it can be watched. With a YouTube channel chosen for the song
// (one of the channels the hub is signed in to; kept with the song's edit), the finished
// video then goes to that channel as a private video (hub-upload), and its progress and a
// link to it in YouTube Studio show here too.
// In the Story step it is "Make story" (kind "story"): the Instagram story, 9:16, from the
// story's start to its end (hub/ingest/story_render.py), its own job, never uploaded.
import { useEffect, useState } from "preact/hooks";
import { html } from "./html.js";
import { requestRender, renderStatus, youtubeStatus } from "../api.js";
import { Icon } from "shared/icons.js";

const POLL_MS = 3000;
const RUNNING = ["queued", "rendering", "paused", "checking", "writing"];
// Before channels, this browser's YouTube checkbox (on unless turned off): still used for a
// song that has no channel saved yet, then the song keeps the channel once it's rendered.
const OLD_YOUTUBE_CHOICE_KEY = "editor.uploadToYouTube";

function oldYouTubeChoice() {
  try { return localStorage.getItem(OLD_YOUTUBE_CHOICE_KEY) !== "off"; } catch { return true; }
}

/** The song's channel, if the hub is still signed in to it, else null (no upload). */
function songChannel(store, youtube) {
  const channel = store.youtubeChannel === undefined
    ? (oldYouTubeChoice() ? youtube.default_channel : null)
    : store.youtubeChannel;
  return youtube.channels.some(c => c.id === channel) ? channel : null;
}

/** What the upload is doing, in a few words, or null. */
function uploadLabel(upload) {
  if (!upload) return null;
  const where = `YouTube (${upload.channel})`;
  switch (upload.status) {
    case "queued": return `${where}: waiting to upload`;
    case "uploading": return upload.progress >= 1 && upload.note ? `${where}: ${upload.note}`
                                                                 : `${where}: uploading ${Math.round((upload.progress || 0) * 100)}%`;
    case "paused": return `${where}: paused while recording`;
    case "retrying": case "waiting": return `${where}: ${upload.note || "trying again soon"}`;
    case "error": return `${where}: failed: ${upload.error || ""}`;
    case "done": return upload.thumbnail === "error" ? `${where}: uploaded, but ${upload.thumbnail_error || "the thumbnail failed"}` : null;
    default: return null;
  }
}

function minutes(seconds) {
  return seconds >= 90 ? `${Math.round(seconds / 60)} min` : `${Math.max(1, Math.round(seconds))} s`;
}

export function MakeVideo({ store, kind = "edit" }) {
  const isStory = kind === "story";
  const what = isStory ? "story" : "video";
  const { take_id: takeId, song, version } = store.project;
  const [job, setJob] = useState({});
  const [problem, setProblem] = useState(null);
  const [youtube, setYouTube] = useState({ channels: [], default_channel: null });
  const channel = songChannel(store, youtube);

  useEffect(() => { youtubeStatus().then(s => s && s.channels && setYouTube(s)).catch(() => {}); }, []);

  useEffect(() => {
    let stopped = false;
    const poll = () => renderStatus(takeId, song.id, version, kind).then(status => { if (!stopped) setJob(status || {}); }).catch(() => {});
    poll();
    const timer = setInterval(poll, POLL_MS);
    return () => { stopped = true; clearInterval(timer); };
  }, [takeId, song.id, version, kind]);

  async function make() {
    setProblem(null);
    try {
      if (!isStory && store.youtubeChannel === undefined) store.youtubeChannel = channel;    // the song keeps it from now on
      await store.saveNow();                       // render exactly what's on screen
      await requestRender(takeId, song.id, version, isStory ? null : channel, kind);
      setJob({ status: "queued" });
    } catch (error) {
      setProblem(error.message);
    }
  }

  const running = RUNNING.includes(job.status);
  let label = null;
  if (job.status === "queued") label = `waiting to start${job.status_note ? `: ${job.status_note}` : ""}`;
  else if (job.status === "rendering") label = `rendering ${Math.round((job.progress || 0) * 100)}%${job.eta_s ? ` · ${minutes(job.eta_s)} left` : ""}`;
  else if (job.status === "paused") label = "paused while recording";
  else if (job.status === "checking" || job.status === "writing") label = "checking and saving to the drive…";
  else if (job.status === "error") label = `failed: ${job.error || ""}`;
  else if (job.status === "done") label = uploadLabel(job.upload) || (job.upload_error ? `YouTube: ${job.upload_error}` : null)
    || (job.thumbnail_error ? `Thumbnail: ${job.thumbnail_error}` : null);
  const uploadProblem = job.status === "done" && ((job.upload && (job.upload.status === "error" || job.upload.thumbnail === "error"))
                                                  || job.upload_error || job.thumbnail_error);

  return html`
    <div class="make-video">
      ${label && html`<span class=${"render-state" + (job.status === "error" || uploadProblem ? " problem" : "")} title=${label}>${label}</span>`}
      ${problem && html`<span class="render-state problem" title=${problem}>${problem}</span>`}
      ${job.status === "done" && job.file && html`
        <a class="button" href=${`/media/${takeId}/${job.file}`} target="_blank" rel="noopener"
           title=${`Bounce v${job.version}`}><${Icon} name="watch" size=${16} />Watch ${what} ${job.video_number || ""}</a>`}
      ${job.status === "done" && job.upload && job.upload.status === "done" && html`
        <a class="button" href=${job.upload.studio_url || job.upload.url} target="_blank" rel="noopener"
           title=${`Private on ${job.upload.channel}: open it in YouTube Studio to check it and publish`}>On YouTube</a>`}
      ${youtube.channels.length > 0 && !isStory && html`
        <label class="youtube-choice" title="The YouTube channel this song's videos go to, as private videos">
          YouTube
          <select aria-label="YouTube channel" value=${channel || ""} disabled=${running}
                  onChange=${event => store.setYouTubeChannel(event.target.value || null)}>
            <option value="">none</option>
            ${youtube.channels.map(c => html`<option value=${c.id}>${c.name}</option>`)}
          </select>
        </label>`}
      <button class="button signal" disabled=${running} onClick=${make}
              title=${isStory
                ? `Render a new Instagram story (9:16) with bounce v${version}, from the full-quality cameras: it shows on the hub page to download`
                : `Render a new video version with bounce v${version}, from the full-quality cameras, ready for YouTube`}>
        <${Icon} name=${isStory ? "phone" : "reel"} size=${16} />Make ${what}
      </button>
    </div>`;
}
