// "Delete take" and "delete edit" from the archive (user, 2026-11-21: with YouTube the drive rarely leaves the
// hub, so takes are cleared from here). It says what goes, then asks hubd; hub-ingest deletes
// the take's folder on the STUDIO drive and everything the hub keeps for it when the rig is quiet.
import { html } from "shared/html.js";
import { useState } from "preact/hooks";
import { Icon } from "shared/icons.js";
import { Dialog } from "./Dialog.js";
import { deleteSong, deleteTake } from "../api.js";
import { fmtBytes, takeStart } from "../format.js";
import { nameWithId, takeName } from "../names.js";
import { camerasOf } from "../takes.js";

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** What's in the take, in a few words: "3 cameras (4.2 GB) · 2 edits · 2 videos". */
function contents(take) {
  const cameras = camerasOf(take);
  const bytes = cameras.reduce((sum, [, v]) => sum + (v.mov_bytes || ((v.done || []).includes("written") ? 0 : v.src_bytes || 0)), 0);
  const songs = (take.audio || {}).songs || [];
  const videos = songs.reduce((sum, song) => sum + (song.videos || []).length, 0);
  return [
    cameras.length ? plural(cameras.length, "camera") + (bytes ? ` (${fmtBytes(bytes)})` : "") : "",
    songs.length ? plural(songs.length, "edit") : "",
    videos ? plural(videos, "video") : "",
  ].filter(Boolean).join(" · ");
}

/** Asks first, then deletes; a refusal is shown here, with the reason. */
function DeleteDialog({ title, action, remove, onClose, onDeleted, children }) {
  const [asking, setAsking] = useState(false);
  const [refusal, setRefusal] = useState("");
  const confirm = async () => {
    setAsking(true);
    try {
      await remove();
      onDeleted();
    } catch (error) {
      setRefusal(error.message);
      setAsking(false);
    }
  };
  return html`
    <${Dialog} title=${title} onClose=${onClose}>
      ${children}
      ${refusal && html`<p class="note bad">Can't delete it now: ${refusal}</p>`}
      <div class="dialog-keys">
        <button class="key" onClick=${onClose}>keep it</button>
        <button class="key danger" disabled=${asking} onClick=${confirm}><${Icon} name="trash" size=${16} />${action}</button>
      </div>
    <//>`;
}

const isOnYouTube = song => (song.videos || []).some(v => v.youtube && v.youtube.status === "done");
const STAYS_ON_YOUTUBE = html`<p class="note">Videos already on YouTube stay on the channel.</p>`;

export function DeleteTakeDialog({ id, take, names, onClose, onDeleted }) {
  return html`
    <${DeleteDialog} title="Delete this take?" action="delete take" remove=${() => deleteTake(id)} onClose=${onClose} onDeleted=${onDeleted}>
      <p><b>${nameWithId(takeName(names, id), id, id)}</b> · ${takeStart(id)}</p>
      <p class="note">${contents(take) || "no files"}</p>
      <p>This deletes the take's folder on the STUDIO drive: every camera, the audio tracks, the edits and the
        finished videos, everything the hub keeps for it, and any recording still left on the cameras.
        It can't be undone.</p>
      ${((take.audio || {}).songs || []).some(isOnYouTube) && STAYS_ON_YOUTUBE}
    <//>`;
}

/** One edit of a take (a song in the code; user, 2026-12-31). */
export function DeleteSongDialog({ take, song, onClose, onDeleted }) {
  const videos = (song.videos || []).length;
  return html`
    <${DeleteDialog} title="Delete this edit?" action="delete edit" remove=${() => deleteSong(take, song.id)} onClose=${onClose} onDeleted=${onDeleted}>
      <p><b>${song.name}</b></p>
      ${videos > 0 && html`<p class="note">${plural(videos, "video")}</p>`}
      <p>This deletes its audio tracks, its cuts and look, its checkpoints and its finished videos and stories, on the hub and
        on the STUDIO drive. It can't be undone. The take's cameras and its other edits stay.</p>
      ${isOnYouTube(song) && STAYS_ON_YOUTUBE}
    <//>`;
}
