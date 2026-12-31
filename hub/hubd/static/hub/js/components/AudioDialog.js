// "Update audio track": a new bounce for one edit (a song in the code). It becomes the
// edit's next version; every version is kept. Resumable upload in 8 MB pieces
// (hub/hubd/audio.py): pieces wait (409) while a take or LIVE runs and go on by themselves; if
// the page closes mid-upload, the same file for the same edit carries on.
import { useEffect, useRef, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Chip } from "shared/chip.js";
import { Dialog } from "./Dialog.js";
import { loadSongs, newVersion, finishUpload, putPiece } from "../api.js";
import { fmtBytes, fmtEta } from "../format.js";

const PIECE_BYTES = 8 << 20;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

export function AudioDialog({ take, song, name, onClose, onChange }) {
  const [file, setFile] = useState(null);
  const [progress, setProgress] = useState(0);
  const [left, setLeft] = useState("");                // "about 2 min left"
  const [waiting, setWaiting] = useState(false);       // a take or LIVE is running
  const [note, setNote] = useState("");
  const [uploading, setUploading] = useState(false);
  const open = useRef(true);                           // closed by hand meanwhile? The upload goes on without it
  useEffect(() => () => { open.current = false; }, []);

  async function upload() {
    if (!file) { setNote("Pick a file first."); return; }
    setUploading(true);
    try {
      const version = (await newVersion(take, song, file.name, file.size)).version;
      const own = (await loadSongs(take)).songs.find(s => s.id === song);
      let offset = own.versions.find(v => v.version === version).received || 0;      // part of it is there already
      const startedAt = Date.now(), startOffset = offset;
      while (offset < file.size) {
        setProgress(offset / file.size);
        let response;
        try { response = await putPiece(take, song, version, offset, file.slice(offset, offset + PIECE_BYTES)); }
        catch (error) { setNote("Network hiccup, trying again…"); await sleep(3000); continue; }
        const answer = await response.json().catch(() => ({}));
        if (response.status === 409) { setWaiting(true); setNote("A take or LIVE is running. The upload goes on afterwards."); await sleep(5000); continue; }
        if (!response.ok) {
          const has = /has (\d+) bytes/.exec(answer.error || "");
          if (has) { offset = +has[1]; continue; }              // the hub has a different amount: go on from there
          setNote(`Upload problem: ${answer.error || response.status}. Trying again…`); await sleep(3000); continue;
        }
        offset = answer.received;
        const rate = (offset - startOffset) / Math.max(1, (Date.now() - startedAt) / 1000);
        setWaiting(false);
        setNote(`${fmtBytes(offset)} of ${fmtBytes(file.size)}`);
        setLeft(rate > 0 ? ` · ${fmtEta((file.size - offset) / rate)} left` : "");
      }
      setProgress(1);
      setNote("");
      await finishUpload(take, song, version);
      onChange();
      if (open.current) onClose();                 // its row in the archive shows the rest (user, 2026-12-31)
      return;
    } catch (error) {
      setNote("Upload failed: " + error.message);
    }
    setUploading(false);
    onChange();
  }

  return html`
    <${Dialog} title=${`Update audio track · ${name}`} onClose=${onClose}>
      <label class="field">Audio file (WAV, AIFF, FLAC, MP3, M4A)
        <input type="file" accept=".wav,.aif,.aiff,.flac,.mp3,.m4a,.ogg,audio/*" onChange=${event => setFile(event.target.files[0] || null)} /></label>
      ${uploading && html`<p>${progress < 1
        ? html`<${Chip} state="running" name="Uploading" percent=${Math.floor(progress * 100)} paused=${waiting} extra=${waiting ? "" : left} />`
        : html`<${Chip} state="running" name="Check" />`}</p>`}
      ${note && html`<p class="note">${note}</p>`}
      <div class="dialog-keys"><button class="key signal" disabled=${uploading} onClick=${upload}>upload</button></div>
      <p class="note">It replaces the audio of this edit only. Your cuts stay, and a checkpoint keeps the edit as it was.</p>
    <//>`;
}
