// One edit's table in time order, newest first (user, 2026-12-31, replacing a group per kind
// of file; one table per edit): when each bounce came in, each video and story was made or went to
// YouTube, and the checkpoints of the edit. Each row has what can be done with it; "open"
// shows the edit as it was then, in the editor, where it can be restored; the projector key puts it
// in the playlist for the screens, with its in and out points and its audio.
import { useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { checkpointName, checkpointReason, whenText } from "shared/checkpoint-label.js";
import { Chip, YouTubeChip } from "shared/chip.js";
import { Download, DriveChip, ListenKey } from "./Chip.js";
import { fmtBytes, fmtDur, fmtEta } from "../format.js";
import { changePlaylist, nameVideo } from "../api.js";
import { EditableName } from "../names.js";
import { firstRows, historyRows, partOf, playlistItem, videoLabel } from "../song-history.js";

const FIRST_ROWS = 6;
const RENDER_STEPS = [["rendering", "Render"], ["checking", "Check"], ["writing", "Write to drive"]];

const isStory = video => video.format === "story";
/** "Sunday jam - Blue in Green - video 3.mp4", or the video's own name; the take's date when it has no name. */
const videoFileName = (takeLabel, song, video) => `${takeLabel} - ${song.name} - ${video.name || videoLabel(video).toLowerCase()}.mp4`;

const editorLink = (take, song, checkpoint = null) =>
  `/editor/?take=${encodeURIComponent(take)}&song=${encodeURIComponent(song)}${checkpoint ? `&checkpoint=${checkpoint.id}` : ""}`;

/** A video render's progress (the editor's "Generate video"): Render → Check → Write (→ YouTube). */
function RenderChips({ render }) {
  const error = render.error || "";
  const failed = render.status !== "error" ? null
    : /^render check failed/.test(error) ? "checking" : /copy|drive full|did not verify/.test(error) ? "writing" : "rendering";
  const order = RENDER_STEPS.map(([key]) => key);
  const at = render.status === "done" ? order.length : order.indexOf(failed || (render.status === "paused" ? "rendering" : render.status));
  return html`${RENDER_STEPS.map(([key, name], i) => {
    if (i < at) return html`<${Chip} state="done" name=${name} />`;
    if (key === failed) return html`<${Chip} state="error" name=${name} title=${error} />`;
    if (i === at && render.status !== "queued") {
      const paused = render.status === "paused";
      return html`<${Chip} state="running" name=${name} paused=${paused}
        percent=${key === "rendering" && render.progress != null ? Math.round(render.progress * 100) : null}
        extra=${key === "rendering" && render.eta_s && !paused ? ` · ${fmtEta(render.eta_s)} left` : ""} />`;
    }
    return html`<${Chip} name=${name} />`;
  })}${render.youtube && render.status !== "error" && html`<${YouTubeChip} channel=${render.youtube_channel} />`}`;
}

/** How the hub got on with aligning the edit's audio. Said only when it may be off, and not once
 *  the user has put it in place (Sync in the editor): user, 2026-12-31. */
function SyncState({ bounce, alignedByHand }) {
  const sync = bounce.sync || {};
  if (sync.state === "syncing") return html`<${Chip} state="running" name="Sync" extra=${sync.note ? ` · ${sync.note}` : ""} />`;
  if (alignedByHand || sync.anchor === "by hand" || (sync.state === "synced" && (sync.confidence || "high") === "high")) return null;
  const why = sync.state === "synced" ? `the hub aligned it but isn't sure (${[`confidence ${sync.confidence}`, ...(sync.notes || [])].join("; ")})`
    : `the hub couldn't align it${sync.reason ? ` (${sync.reason})` : ""}`;
  return html`<span class="sync warn" title=${`Check it with Sync in the editor: ${why}`}>may need manual audio alignment</span>`;
}

/** The edit as it was: opens in the editor, to look at and perhaps restore. */
function OpenCheckpoint({ take, song, checkpoint }) {
  if (!checkpoint) return null;
  return html`<a class="key small signal" href=${editorLink(take, song.id, checkpoint)}
                 target="_blank" rel="noopener" title="Open the edit as it was then. Nothing changes until you press Restore there">open</a>`;
}

/** Puts the edit in this row in the playlist for the screens in the room (the show view has the list), and
 *  takes it out again. Lit while it's in it (user, 2027-01-01, replacing one key for the whole take). */
function PlaylistKey({ item, playlist, say, refreshStatus }) {
  const listed = playlist.includes(item);
  const press = async () => {
    try {
      await changePlaylist(listed ? { remove: item } : { add: item });
    } catch (error) {
      say(`Can't change the playlist: ${error.message}`, true);
    }
    refreshStatus();
  };
  const what = listed ? "In the playlist for the screens: press to take it out" : "Add to the playlist for the screens";
  return html`<button class=${"round-key in-playlist" + (listed ? " lit" : "")} onClick=${press}
    title=${what} aria-label=${what} aria-pressed=${String(listed)}><${Icon} name="projector" size=${17} /></button>`;
}

const words = (...parts) => parts.filter(Boolean).join(" · ");

/** An uploaded audio track. The edit uses one at a time, normally the newest; the ones it
 *  replaced are quieter, and still there for the checkpoints and videos made with them. */
function BounceRow({ take, song, bounce, activity, say, listeningTo, setListeningTo }) {
  if (!bounce.complete) return { icon: "note", what: "Audio", details: html`<${Chip} state="running" name="Uploading" percent=${Math.floor(100 * bounce.received / bounce.bytes)} />` };
  const used = song.audio && song.audio.version === bounce.version;
  const findingBeats = activity && activity.kind === "beats" && activity.take === take && activity.song === song.id
    && activity.version === "v" + bounce.version;
  const file = bounce.original_name || bounce.filename;
  const src = `/media-audio/${take}/${song.id}/v${bounce.version}`, listening = listeningTo === bounce.version;
  return {
    icon: bounce.hub_mic ? "mic" : "note", what: "Audio", quiet: !used,
    details: html`<span class="file-name">${bounce.hub_mic ? "the hub mic's recording" : file}</span>
      ${used && html` <${SyncState} bounce=${bounce} alignedByHand=${song.audio.aligned_by_hand} />`}
      ${findingBeats && html`<${Chip} state="running" name="Find the beats" />`}
      <${DriveChip} take=${take} onDrive=${bounce.on_drive} activity=${activity} />`,
    keys: html`<${ListenKey} listening=${listening} onToggle=${() => setListeningTo(listening ? null : bounce.version)} what=${`the audio (${file})`} />
      <${Download} href=${src} name=${file} what=${`the audio (${file})`} />`,
    below: listening && html`<audio class="audio-player" src=${src} controls autoplay preload="metadata"
                                    onError=${() => say(`This browser can't play ${file}: download it instead`, true)}></audio>`,
  };
}

/** A video's name, finished or being made: like a take's, its time until the user gives it one
 *  (user, 2026-12-31). The same key in both rows, so that a name being typed survives the change. */
function VideoName({ take, song, video, say, refresh }) {
  if (!video.key) return null;
  return html`<b><${EditableName} kind="videos" id=${video.asked} given=${video.name || ""} fallback=${video.asked} showId=${false}
    say=${say} onSaved=${refresh} save=${name => nameVideo(take, song.id, video.key, name).then(saved => saved.name)} /></b>`;
}

/** What it was made from, when that has a name; and its time, once it goes by another name. */
const madeFrom = (video, checkpoint, story) =>
  words(video.name && video.asked, checkpoint && checkpoint.name && `from “${checkpoint.name}”`, checkpoint && partOf(checkpoint, story));

function VideoRow({ take, takeLabel, song, video, checkpoint, driveOk, openDialog, say, refresh }) {
  const upload = video.youtube;
  const uploading = upload && upload.status !== "done";
  const uploaded = upload && upload.status === "done";
  return {
    icon: isStory(video) ? "phone" : "clapper", what: videoLabel(video),
    details: html`<${VideoName} key="name" take=${take} song=${song} video=${video} say=${say} refresh=${refresh} />
      <small>${words(madeFrom(video, checkpoint, isStory(video)), video.length_s && `${fmtDur(video.length_s)} long`, video.bytes && fmtBytes(video.bytes))}</small>
      ${uploaded && upload.thumbnail === "error" && html` <small class="warn">the thumbnail wasn't set: ${upload.thumbnail_error || ""}</small>`}
      ${(uploading || video.upload_error) && html` <${YouTubeChip} upload=${upload} error=${video.upload_error} />`}`,
    keys: html`
      <button class="key small" disabled=${!driveOk} title=${driveOk ? "" : "The STUDIO drive isn't in the hub"}
              onClick=${() => openDialog({ kind: "player", take, file: video.file })}>▶ watch</button>
      <${Download} href=${`/media/${take}/${video.file}`} name=${videoFileName(takeLabel, song, video)}
                   what=${videoLabel(video).toLowerCase()} disabled=${!driveOk} tip="The STUDIO drive isn't in the hub" />
      ${video.thumbnail && html`<a class="key small" href=${`/media/${take}/${video.thumbnail}`} target="_blank" rel="noopener"
                                   title="The YouTube thumbnail made with this video (1280×720)">thumbnail</a>`}
      ${uploaded && html`<a class="key small" href=${upload.studio_url || upload.url} target="_blank" rel="noopener"
                             title=${`On ${upload.channel || "YouTube"}: open it in YouTube Studio to check it and publish`}>YouTube</a>`}
      <${OpenCheckpoint} take=${take} song=${song} checkpoint=${checkpoint} />`,
  };
}

function RenderRow({ take, song, job, checkpoint, say, refresh }) {
  const story = job.kind === "story";
  return {
    icon: story ? "phone" : "clapper", what: story ? "New story" : "New video",
    details: html`<${VideoName} key="name" take=${take} song=${song} video=${job} say=${say} refresh=${refresh} />
      <small>${madeFrom(job, checkpoint, story)}</small> ${job.status === "queued"
        ? html`<${Chip} name="Queued" title=${job.status_note || ""} />`
        : html`<span class="chips"><${RenderChips} render=${job} /></span>`}
      ${job.status === "error" && html`<small class="bad">${job.error}</small>`}`,
    keys: html`<${OpenCheckpoint} take=${take} song=${song} checkpoint=${checkpoint} />`,
  };
}

function CheckpointRow({ take, song, checkpoint }) {
  return {
    icon: "flag", what: "Checkpoint", quiet: checkpoint.kind.startsWith("before_") && !checkpoint.name,
    details: html`<b>${checkpointName(checkpoint)}</b> <small>${words(checkpointReason(checkpoint), partOf(checkpoint, checkpoint.kind === "story"))}</small>`,
    keys: html`<${OpenCheckpoint} take=${take} song=${song} checkpoint=${checkpoint} />`,
  };
}

/** Always on top (user, 2026-12-31): the edit as it is now, with no time of its own. */
function LatestRow({ take, song, canEdit }) {
  const waitsFor = !song.versions.some(version => version.complete) ? "It needs an audio track first"
    : !canEdit ? "It opens once the cameras' recordings are on the drive" : null;
  return {
    icon: "scissors", what: "Latest changes", notYet: Boolean(waitsFor),
    details: html`<small>${waitsFor || "Click to open the current working copy of the edit"}</small>`,
    keys: waitsFor ? html`<span class="key small off" title=${waitsFor}>open</span>`
      : html`<a class="key small signal" href=${editorLink(take, song.id)} target="_blank" rel="noopener"
                title="Open the editor: choose the cameras, set the look, make the video">open</a>`,
  };
}

const ROWS = { latest: LatestRow, bounce: BounceRow, video: VideoRow, render: RenderRow, checkpoint: CheckpointRow };

/** The table, and under it "show all" and the edit's own keys (children). */
export function SongHistory({ take, song, children, playlist, refreshStatus, ...rest }) {
  const [all, setAll] = useState(false);
  const [listeningTo, setListeningTo] = useState(null);      // the audio being played: one at a time
  const rows = historyRows(song);
  const shown = all ? rows : firstRows(rows, FIRST_ROWS);
  if (!rows.length) return html`<div class="song-foot">${children}</div>`;
  return html`
    <table class="song-history">
      <thead><tr><th>When</th><th>What</th><th>Details</th><th><span class="sr-only">Actions</span></th></tr></thead>
      <tbody>${[{ kind: "latest", key: "latest" }, ...shown].map(row => {
        const item = playlistItem(take, song.id, row);
        const { icon, what, details, keys, quiet, below, notYet } = ROWS[row.kind]({ take, song, listeningTo, setListeningTo, ...rest, ...row });
        return html`
          <tr key=${row.key} class=${quiet ? "quiet" : ""}>
            <td class="when">${row.at ? whenText(row.at) : "–"}</td>
            <td class="what"><span><${Icon} name=${icon} size=${15} />${what}</span></td>
            <td class="details">${details}</td>
            <td class="keys"><div>${keys}${item && !notYet && html`<${PlaylistKey} item=${item} playlist=${playlist} say=${rest.say} refreshStatus=${refreshStatus} />`}</div></td>
          </tr>
          ${below && html`<tr key=${`${row.key}/below`} class="below-row"><td colSpan="4">${below}</td></tr>`}`;
      })}</tbody>
    </table>
    <div class="song-foot">
      ${rows.length > shown.length && html`<button class="key small quiet more-rows" onClick=${() => setAll(true)}>show all ${rows.length}</button>`}
      ${all && rows.length > FIRST_ROWS && html`<button class="key small quiet more-rows" onClick=${() => setAll(false)}>show fewer</button>`}
      ${children}
    </div>`;
}
