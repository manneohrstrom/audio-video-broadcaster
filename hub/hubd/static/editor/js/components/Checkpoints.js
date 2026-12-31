// Checkpoints in the editor (user, 2026-12-31; hub/hubd/checkpoints.py): older states of this
// song's edit, like named versions in Google Docs. The header's "Checkpoints" opens the list:
// save one with or without a name, rename one, or click one to look at it. An older state is
// only shown until "Restore": that makes it the newest version, and what was there before
// becomes a checkpoint of its own. The hub page's table opens them here too (?checkpoint=).
import { useEffect, useRef, useState } from "preact/hooks";
import { html } from "./html.js";
import { Icon } from "shared/icons.js";
import { checkpointName, checkpointReason, whenText } from "shared/checkpoint-label.js";
import { loadCheckpoint, loadCheckpoints, makeCheckpoint, nameCheckpoint, restoreCheckpoint } from "../api.js";
import { formatSeconds, NS_PER_SECOND } from "../time-format.js";

const REFRESH_MS = 3000;
const LONGEST_NAME = 80;                                  // as checkpoints.py

/** Open the song anew at a checkpoint (null: today's state): it may have other audio. */
export function openSong(checkpointId = null) {
  const query = new URLSearchParams(location.search);
  if (checkpointId) query.set("checkpoint", checkpointId); else query.delete("checkpoint");
  location.search = query.toString();
}

/** The picture the video starts with, from the strip thumbnails. */
function StartPicture({ picture, store, thumbnailsByCamera }) {
  const canvas = useRef(null);
  useEffect(() => {
    const camera = store.camerasById.get(picture.camera);
    const thumbnails = thumbnailsByCamera.get(picture.camera);
    if (!camera || !thumbnails) return undefined;
    const draw = () => canvas.current && thumbnails.draw(canvas.current.getContext("2d"),
      (picture.at_ns - camera.file_zero_ns) / NS_PER_SECOND, 0, 0, canvas.current.width, canvas.current.height);
    if (draw()) return undefined;
    let tries = 0;                                        // the sheet is still on its way
    const timer = setInterval(() => { if (draw() || ++tries > 40) clearInterval(timer); }, 250);
    return () => clearInterval(timer);
  }, [picture.camera, picture.at_ns]);
  return html`<canvas ref=${canvas} class="checkpoint-picture" width="128" height="72" aria-hidden="true"></canvas>`;
}

/** The name, or a field to change it: Enter or leaving it saves, Esc cancels, empty: its time again. */
function CheckpointTitle({ checkpoint, onName }) {
  const [draft, setDraft] = useState(null);               // the text while editing, else null
  const field = useRef(null);
  useEffect(() => { if (draft !== null && field.current !== document.activeElement) { field.current.focus(); field.current.select(); } }, [draft]);
  const finish = save => {
    if (draft === null) return;
    setDraft(null);
    if (save && draft.trim() !== (checkpoint.name || "")) onName(draft.trim());
  };
  if (draft !== null) {
    return html`<input ref=${field} class="checkpoint-name-field" value=${draft} maxLength=${LONGEST_NAME} placeholder=${whenText(checkpoint.at)}
                       aria-label="Name of this checkpoint" onInput=${event => setDraft(event.target.value)} onBlur=${() => finish(true)}
                       onKeyDown=${event => {
                         event.stopPropagation();
                         if (event.key === "Enter") finish(true);
                         if (event.key === "Escape") finish(false);
                       }} />`;
  }
  return html`<strong>${checkpointName(checkpoint)}</strong>
    <button class="checkpoint-pencil" onClick=${event => { event.stopPropagation(); setDraft(checkpoint.name || ""); }}
            aria-label=${`Name ${checkpointName(checkpoint)}`} title="Name it"><${Icon} name="pencil" size=${13} /></button>`;
}

export function Checkpoints({ store, transport, thumbnailsByCamera }) {
  const { take_id: takeId, song, version } = store.project;
  const [open, setOpen] = useState(false);
  const [list, setList] = useState(null);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState(null);
  const box = useRef(null);

  const refresh = () => loadCheckpoints(takeId, song.id).then(found => setList(found.checkpoints), error => setProblem(error.message));
  useEffect(() => {
    if (!open) return undefined;
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    const outside = event => { if (!box.current.contains(event.target)) setOpen(false); };
    const escape = event => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      clearInterval(timer);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  /** Run something that talks to the hub, and show what went wrong. */
  const attempt = work => async (...args) => {
    setProblem(null);
    try { await work(...args); } catch (error) { setProblem(error.message); }
  };

  const save = attempt(async event => {
    event.preventDefault();
    await store.saveOrThrow();
    const { checkpoint } = await makeCheckpoint(takeId, song.id, name);
    setName("");
    store.showToast(`Checkpoint saved: ${checkpointName(checkpoint)}`);
    await refresh();
  });

  const look = attempt(async checkpoint => {
    await store.saveNow();                                // today's state is safe on the hub first
    if (checkpoint.bounce_version === version) {
      const project = await loadCheckpoint(takeId, song.id, checkpoint.id);
      if (store.view(project)) {
        transport.seek(store.inSeconds);
        setOpen(false);
        return;
      }
    }
    openSong(checkpoint.id);
  });

  const rename = attempt(async (checkpoint, given) => {
    await nameCheckpoint(takeId, song.id, checkpoint.id, given);
    await refresh();
  });

  const viewed = store.viewing && store.viewing.checkpoint.id;
  return html`
    <div class="checkpoints" ref=${box}>
      <button class="button" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}
              title="Older versions of this edit: save one, or go back to one"><${Icon} name="flag" size=${16} />Checkpoints</button>
      ${open && html`
        <div class="ai-popover checkpoint-list" role="dialog" aria-label="Checkpoints">
          ${!store.viewing && html`
            <form onSubmit=${save}>
              <input value=${name} maxLength=${LONGEST_NAME} placeholder="Name (or leave it empty: the time)" aria-label="Name for a new checkpoint"
                     onInput=${event => setName(event.target.value)} />
              <button class="button primary" type="submit">Save checkpoint</button>
            </form>`}
          ${problem && html`<p class="problem">${problem}</p>`}
          ${list && !list.length && html`<p>None yet. Making a video or a story saves one too.</p>`}
          <ol>
            ${(list || []).map(checkpoint => html`
              <li key=${checkpoint.id} class=${checkpoint.id === viewed ? "current" : ""} onClick=${() => look(checkpoint)}>
                <${StartPicture} picture=${checkpoint.picture} store=${store} thumbnailsByCamera=${thumbnailsByCamera} />
                <div class="checkpoint-words">
                  <span class="checkpoint-title"><${CheckpointTitle} checkpoint=${checkpoint} onName=${given => rename(checkpoint, given)} /></span>
                  <small>${[checkpoint.name && whenText(checkpoint.at), checkpointReason(checkpoint), checkpoint.rendering && "in the queue"].filter(Boolean).join(" · ")}</small>
                  <small>${formatSeconds(checkpoint.start_s)} to ${formatSeconds(checkpoint.end_s)} (${Math.round(checkpoint.end_s - checkpoint.start_s)} s)</small>
                </div>
                <button class="button quiet" onClick=${event => { event.stopPropagation(); look(checkpoint); }}
                        aria-label=${`Look at ${checkpointName(checkpoint)}`}>look</button>
              </li>`)}
          </ol>
        </div>`}
    </div>`;
}

/** In the header while an older state is on screen: what it is, restore it, or back to today. */
export function ViewingBar({ store }) {
  const { take_id: takeId, song } = store.project;
  const { checkpoint } = store.viewing;
  const [busy, setBusy] = useState(false);

  async function restore() {
    setBusy(true);
    try {
      const answer = await restoreCheckpoint(takeId, song.id, checkpoint.id);
      if (store.viewing.previous) {
        store.restored(answer.saved_at);
        store.showToast(answer.kept ? "Restored. What you had before is a checkpoint too" : "Restored");
      } else {
        openSong();
      }
    } catch (error) {
      store.showToast(`Not restored: ${error.message}`);
      setBusy(false);
    }
  }
  return html`
    <div class="viewing-bar" role="status">
      <span class="viewing-words">Older version: <strong>${checkpointName(checkpoint)}</strong></span>
      <button class="button signal" disabled=${busy} onClick=${restore}
              title="Makes this the newest version. What you have now is kept as a checkpoint">Restore</button>
      <button class="button" disabled=${busy} onClick=${() => { if (!store.stopViewing()) openSong(); }}>Back to the current version</button>
    </div>`;
}
