// "Generate video" in the editor's header, in the Video step only (user, 2026-12-31): saves the edit and asks the hub to render it as this
// song's next video (video 1, 2, 3, …, each with the edit's audio;
// hub-ingest's edit_render.py: full-quality originals, YouTube settings). The hub makes a
// checkpoint of the edit and renders that, so the button can be pressed again at once for the
// next clip while the first ones wait in the queue (user, 2026-12-31). With a YouTube channel
// chosen for the song (kept with its edit) the finished video goes there as a private video.
// In the Story step it is "Generate story video" (kind "story"): the Instagram story, 9:16, from the
// story's start to its end (hub/ingest/story_render.py), never uploaded.
// Finished videos are watched and found on the hub page, not here (user, 2026-12-31).
import { useEffect, useState } from "preact/hooks";
import { html } from "./html.js";
import { requestRender, renderStatus, youtubeStatus } from "../api.js";
import { Icon } from "shared/icons.js";
import { Chip, YouTubeChip } from "shared/chip.js";

const POLL_MS = 3000;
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

/** Where the render to show stands: the same chips as on the hub page, or null. */
function RenderProgress({ job }) {
  const more = job.waiting ? ` · ${job.waiting} more waiting` : "";
  const left = job.eta_s && job.status !== "paused" ? ` · ${minutes(job.eta_s)} left` : "";
  const note = [(left + more).replace(/^ · /, ""), job.status_note].filter(Boolean).join(" · ");
  switch (job.status) {
    case "queued": return html`<${Chip} name="Queued" extra=${more} title=${note} />`;
    case "rendering": case "paused":
      return html`<${Chip} state="running" name="Render" percent=${Math.round((job.progress || 0) * 100)} paused=${job.status === "paused"}
                           extra=${left + more} title=${note} />`;
    case "checking": return html`<${Chip} state="running" name="Check" extra=${more} title=${note} />`;
    case "writing": return html`<${Chip} state="running" name="Write to drive" extra=${more} title=${note} />`;
    case "error": return html`<${Chip} state="error" name="Render" title=${job.error || ""} />`;
    case "done": {
      const uploaded = job.upload && job.upload.status === "done";
      const thumbnailError = job.thumbnail_error || (uploaded && job.upload.thumbnail === "error" && (job.upload.thumbnail_error || "it wasn't set on YouTube"));
      if (job.upload_error || (job.upload && !uploaded)) return html`<${YouTubeChip} upload=${job.upload} error=${job.upload_error} />`;
      return thumbnailError ? html`<${Chip} state="error" name="Thumbnail" title=${thumbnailError} />` : null;
    }
    default: return null;
  }
}

function minutes(seconds) {
  return seconds >= 90 ? `${Math.round(seconds / 60)} min` : `${Math.max(1, Math.round(seconds))} s`;
}

export function MakeVideo({ store, kind = "edit" }) {
  const isStory = kind === "story";
  const what = isStory ? "story" : "video";
  const { take_id: takeId, song } = store.project;
  const [job, setJob] = useState({});
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState(null);
  const [youtube, setYouTube] = useState({ channels: [], default_channel: null });
  const channel = songChannel(store, youtube);

  useEffect(() => { youtubeStatus().then(s => s && s.channels && setYouTube(s)).catch(() => {}); }, []);

  const refresh = () => renderStatus(takeId, song.id, kind).then(status => setJob(status || {})).catch(() => {});
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [takeId, song.id, kind]);

  async function make() {
    setProblem(null);
    setAsking(true);
    try {
      if (!isStory && store.youtubeChannel === undefined) store.youtubeChannel = channel;    // the song keeps it from now on
      await store.saveOrThrow();                   // render exactly what's on screen
      const answer = await requestRender(takeId, song.id, isStory ? null : channel, kind);
      store.showToast(answer.already ? `This ${what} is in the queue already: nothing has changed since`
        : `Your ${what} is in the queue. You can go on with the next one`);
      await refresh();
    } catch (error) {
      setProblem(error.message);
    }
    setAsking(false);
  }

  return html`
    <div class="make-video">
      ${problem ? html`<span class="render-state problem" title=${problem}>${problem}</span>` : html`<${RenderProgress} job=${job} />`}
      ${youtube.channels.length > 0 && !isStory && html`
        <label class="youtube-choice" title="The YouTube channel this edit's videos go to, as private videos">
          YouTube
          <select aria-label="YouTube channel" value=${channel || ""}
                  onChange=${event => store.setYouTubeChannel(event.target.value || null)}>
            <option value="">none</option>
            ${youtube.channels.map(c => html`<option value=${c.id}>${c.name}</option>`)}
          </select>
        </label>`}
      <button class="button signal" disabled=${asking} onClick=${make}
              title=${isStory
                ? `Render a new Instagram story (9:16) from the full-quality cameras: it shows on the hub page to download`
                : `Render a new video version from the full-quality cameras, ready for YouTube`}>
        <${Icon} name=${isStory ? "phone" : "clapper"} size=${16} />${isStory ? "Generate story video" : "Generate video"}
      </button>
    </div>`;
}
