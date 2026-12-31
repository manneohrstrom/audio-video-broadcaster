// The archive: every take hub-ingest knows, newest first. A take's card has two parts
// (user, 2026-11-16): the recording on top (cameras and their ingest steps, the hub mic),
// and under a divider its edits (songs in the code): a block each, with a table of
// the edit as it is now and everything that happened to it, newest first (SongHistory.js;
// user, 2026-12-31).
//
// The list follows the STUDIO drive (docs/design.md, "The drive is the record"): takes on another drive are
// only counted; while the drive is out, its takes stay listed, greyed.
import { useState } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { SendingBar } from "./Sending.js";
import { Chip } from "shared/chip.js";
import { Download, DriveChip, ListenKey } from "./Chip.js";
import { SongHistory } from "./SongHistory.js";
import { TakeMoment } from "./TakeMoment.js";
import { newSong, playOnScreens, renameSong, stopPlaying } from "../api.js";
import { clockAhead, fmtBytes, fmtDur, fmtEta, takeStart } from "../format.js";
import { STEPS, PREP_STEPS, camerasOf, allCamerasOf, isPhone, notIngested, labelOf, prepOf, prepUnfinished, readyForEdits } from "../takes.js";
import { EditableName, takeName } from "../names.js";

/** The take's heading: its name (click the pencil to change it), the id in brackets once named. */
/** The take's name, big, and under it its light (the tooltip says what the colour means) and the
 * plain facts: its id (when it has a name), when, how long, how much. */
function TakeTitle({ id, names, say, led, meaning, facts }) {
  const name = takeName(names, id);
  return html`<h3><${EditableName} kind="takes" id=${id} given=${name} fallback=${id} say=${say} showId=${false} /></h3>
    <small class="take-facts"><span class="take-light" role="img" aria-label=${meaning} title=${meaning}><i class=${"led " + led}></i></span>
      <span>${[name && id, ...facts].filter(Boolean).join(" · ")}</span></small>`;
}

/** A phone's files are already on the hub: its "pull" takes them in from where they were
 *  uploaded, and its "mark" clears that upload. Same steps, named for what they do. */
// A phone's pull is joining the pieces it uploaded into one recording (hub-ingest's phone_join.py).
const PHONE_NAMES = { pulled: "Join", marked: "Clear upload" };

/** A phone's first step, before ingest: sending the recording to the hub during and after the take. */
function UploadChip({ camera }) {
  if (camera.notYet && camera.uploading) return html`<${SendingBar} percent=${camera.sent || 0} stuck=${camera.stuck} lost=${camera.lost} held=${camera.held} />`;
  return html`<${Chip} state="done" name="Upload" />`;
}

function IngestChips({ camera, paused, phone }) {
  const done = camera.done || [];
  const next = STEPS.find(([step]) => !done.includes(step));
  return STEPS.map(([step, stepName]) => {
    const name = (phone && PHONE_NAMES[step]) || stepName;
    if (done.includes(step)) return html`<${Chip} state="done" name=${name} />`;
    if (camera.error && next && step === next[0]) return html`<${Chip} state="error" name=${name} />`;
    if (camera.step === step) {
      return html`<${Chip} state="running" name=${name} paused=${paused}
                          percent=${camera.progress != null ? Math.round(camera.progress * 100) : null} />`;
    }
    return html`<${Chip} name=${name} />`;
  });
}

const PREP_LATER = { motion: "after the preview copy" };

/** The steps after Mark on camera: thumbnails, preview copy and movement for the editor. */
function PrepChips({ prep, adopted, paused }) {
  return PREP_STEPS.filter(([step]) => prep[step]).map(([step, name]) => {
    const { state, error, progress, phase } = prep[step];
    if (state === "done") return html`<${Chip} state="done" name=${name} />`;
    if (state === "failed") return html`<${Chip} state="error" name=${name} title=${error || ""} />`;
    if (state === "running") {
      return html`<${Chip} state="running" name=${name} paused=${paused}
                          percent=${progress != null ? Math.round(progress * 100) : null}
                          extra=${phase === "checking" ? " · checking it" : ""} />`;
    }
    if (state === "later") return html`<span class="chip">○ ${name} · ${adopted ? "when it's edited" : PREP_LATER[step]}</span>`;
    return html`<${Chip} name=${name} />`;
  });
}

/** Dropped-frame stretches to avoid in an edit, from ingest. */
function RoughNote({ camera }) {
  const rough = camera && camera.rough;
  if (!rough || !rough.length) return null;
  const seconds = rough.reduce((sum, r) => sum + (r.end_s - r.start_s), 0);
  const tip = rough.map(r => `${fmtDur(r.start_s)}–${fmtDur(r.end_s)} (${r.missing} missing)`).join("\n");
  return html` <span class="warn" title=${tip}>· ${rough.length} rough section${rough.length > 1 ? "s" : ""}, ${seconds < 60 ? seconds.toFixed(1) + " s" : fmtDur(seconds)}</span>`;
}

/** One edit (a song in the code): its name (click the pencil to change it), its audio, the
 *  way into the editor, and everything that happened to it. Edits have nothing to do with
 *  each other, so each is a block of its own (user, 2026-12-31). */
function Song({ take, takeLabel, song, say, refresh, openDialog, activity, driveOk, canEdit, canAddAudio }) {
  return html`
    <section class="song" aria-label=${song.name}>
      <div class="song-head">
        <span class="song-name"><${Icon} name="note" size=${16} />
          <${EditableName} kind="songs" id=${song.id} given=${song.name} fallback=${song.name} showId=${false} say=${say} onSaved=${refresh}
                           save=${name => (name ? renameSong(take, song.id, name).then(saved => saved.name) : song.name)} /></span>
      </div>
      ${!song.versions.length && html`<p class="note">No audio track yet: add one to start editing.</p>`}
      <${SongHistory} take=${take} takeLabel=${takeLabel} song=${song} say=${say} refresh=${refresh} openDialog=${openDialog}
                      activity=${activity} driveOk=${driveOk} canEdit=${canEdit}>
        <span class="song-keys">
          <button class="key small quiet" disabled=${!driveOk && canEdit} title="Delete this edit: its audio, cuts and videos" aria-label=${`Delete ${song.name}`}
                  onClick=${() => openDialog({ kind: "delete-song", take, song })}><${Icon} name="trash" size=${14} /></button>
          ${canAddAudio && html`<button class="key small" title="Upload a new mix: it replaces this edit's audio, and your cuts stay"
                  onClick=${() => openDialog({ kind: "audio", take, song: song.id, name: song.name })}><${Icon} name="upload" size=${14} />update audio track</button>`}
        </span>
      <//>
    </section>`;
}

function Songs({ id, take, say, refresh, openDialog, activity, names, driveOk, canEdit }) {
  const songs = (take.audio || {}).songs || [];
  const [adding, setAdding] = useState(false);
  const ready = readyForEdits(take);
  if (!take.recorded && !songs.length) return null;
  const takeLabel = takeName(names, id) || id.slice(0, 4) + "-" + id.slice(4, 6) + "-" + id.slice(6, 8);
  const add = async () => {
    setAdding(true);
    try {
      await newSong(id);
      await refresh();
    } catch (error) {
      say(`Couldn't add an edit: ${error.message}`, true);
    }
    setAdding(false);
  };
  return html`
    <div class="songs">
      <div class="songs-head"><span>edits</span>
        ${take.recorded && html`<button class="key small" disabled=${adding || !ready} onClick=${add}
                                        title=${ready ? "A new video from this take, with its own cuts and its own audio"
                                          : "Once all the cameras' recordings are on the drive"}>+ new edit</button>`}
      </div>
      ${songs.length
        ? songs.map(song => html`<${Song} key=${song.id} take=${id} takeLabel=${takeLabel} song=${song} say=${say} refresh=${refresh}
            openDialog=${openDialog} activity=${activity} driveOk=${driveOk && !take.drive_absent} canEdit=${canEdit && !take.drive_absent}
            canAddAudio=${!!take.recorded} />`)
        : html`<p class="note">${ready ? "No edits yet. Add one for each video you want to make from this take."
          : "You can add edits once all the cameras' recordings are on the drive."}</p>`}
    </div>`;
}

/** The hub mic's recording of the take: how long, where it is, a player and a download (it
 * stays on the hub's SD card, so it plays and downloads without the drive: what was played,
 * before the bounce). The player only appears on "listen" (user, 2026-12-08: to hear what each
 * take sounds like), so the archive doesn't fetch every take's recording. */
function HubMic({ id, take, activity, names }) {
  const [listening, setListening] = useState(false);
  const scratch = (take.audio || {}).scratch;
  if (!scratch) return null;
  const takeLabel = takeName(names, id) || id.slice(0, 4) + "-" + id.slice(4, 6) + "-" + id.slice(6, 8);
  const src = `/media-scratch/${id}`;
  return html`<p class="note hub-mic"><span class="hub-mic-length"><${Icon} name="mic" size=${14} /> hub mic recorded ${fmtDur(scratch.seconds)}</span>
    ${scratch.seconds > 0 && html`<span class="hub-mic-keys"><${ListenKey} listening=${listening} onToggle=${() => setListening(!listening)} what="the hub mic's recording" />
      <${Download} href=${src} name=${`${takeLabel} - hub mic.wav`} what="the hub mic's recording" /></span>`}
    <${DriveChip} take=${id} onDrive=${scratch.on_drive} activity=${activity} />
    ${scratch.problems.length > 0 && html`<span class="bad">⚠ ${scratch.problems[0]}</span>`}</p>
    ${listening && html`<audio class="audio-player" src=${src} controls autoplay preload="metadata"></audio>`}`;
}

function Problems({ recorded }) {
  return recorded && recorded.problems && recorded.problems.length
    ? html`<p class="note bad">⚠ ${recorded.problems.join(" · ")}</p>` : null;
}

/** The round key beside a take's name: plays the take on the screens in the room, as if it were
 *  LIVE, and stops it again (it's lit while the take plays). Without the drive: its light copies. */
function OnScreensKey({ id, driveOk, light, rigFree, playing, say, go, refreshStatus }) {
  const possible = playing || (rigFree && (driveOk || light));
  const press = async () => {
    try {
      if (playing) await stopPlaying();
      else {
        await playOnScreens(id, driveOk ? "full" : "light");
        go("show");
      }
    } catch (error) {
      say(`Can't ${playing ? "stop it" : "play it on the screens"}: ${error.message}`, true);
    }
    refreshStatus();
  };
  const what = playing ? "Playing on the screens: press to stop" : !rigFree ? "Not while recording or live"
    : possible ? "Play this take on the screens in the room" : "STUDIO drive not in the hub";
  return html`<button class=${"round-key on-screens" + (playing ? " lit" : "")} disabled=${!possible} onClick=${press}
    title=${what} aria-label=${what} aria-pressed=${String(playing)}><${Icon} name="projector" size=${20} /></button>`;
}

/** A take that's still only on the cameras: what was done in the session, at a glance. */
function WaitingTake({ id, take, queued, names, ...rest }) {
  const cameras = camerasOf(take);
  const recorded = take.recorded;
  const rows = recorded ? Object.entries(recorded.cameras)
    : cameras.map(([c, v]) => [c, { frames: v.frames_cam, dropped: v.dropped }]);
  const length = recorded ? recorded.length_s : Math.max(0, ...cameras.map(([, v]) => v.duration_s || 0));
  const dropped = rows.reduce((sum, [, v]) => sum + (v.dropped || 0), 0);
  return html`
    <article class="take waiting">
      <header><${TakeTitle} id=${id} names=${names} say=${rest.say}
                 led="amber" meaning=${queued ? "Amber: waiting for its turn to be copied to the drive" : "Amber: still on the cameras, not copied to the drive yet"}
                 facts=${[takeStart(id), length ? fmtDur(length) : "", rows.length + (rows.length === 1 ? " camera" : " cameras")]} />
        <span class="take-state warn">${queued ? "queued for ingest" : "on the cameras · not ingested yet"}</span></header>
      <p class="note">${rows.map(([c, v], i) => html`${i ? " · " : ""}${labelOf(take, c, names)}${v.uploading ? v.lost ? ": not on the hub" : ": still on the phone" : v.frames != null ? ": " + v.frames + " frames" : ""}${v.dropped ? html` <span class="bad">(${v.dropped} dropped)</span>` : ""}<${RoughNote} camera=${take[c]} />`)}
        ${!dropped && html` · <span class="good">no dropped frames</span>`}</p>
      ${rows.some(([, v]) => v.uploading) && html`<div class="sending-list">${rows.filter(([, v]) => v.uploading).map(([c, v]) =>
        html`<span>${labelOf(take, c, names)} <${SendingBar} percent=${v.sent || 0} stuck=${v.stuck} lost=${v.lost} held=${v.held} /></span>`)}</div>`}
      <${Problems} recorded=${recorded} />
      <${HubMic} id=${id} take=${take} activity=${rest.activity} names=${names} />
      <${Songs} id=${id} take=${take} names=${names} canEdit=${false} ...${rest} />
    </article>`;
}

/** The foot of a take ingest isn't working on (ingested, failed or stopped half way):
 * "delete take", or how its delete is going. */
function TakeFoot({ id, take, openDialog }) {
  if (take.deleting) return html`<div class="take-foot">being deleted from the drive, the hub and the cameras (waits while recording)</div>`;
  return html`<div class="take-foot">
    ${take.delete_error && html`<span class="bad">couldn't delete it: ${take.delete_error}</span>`}
    <button class="key small quiet" disabled=${take.drive_absent} title=${take.drive_absent ? "Its drive isn't plugged in" : "Delete the take from the drive and the hub"}
            onClick=${() => openDialog({ kind: "delete-take", take: id })}><${Icon} name="trash" size=${14} />delete take</button></div>`;
}

function TakeCard({ id, take, paused, driveOk, names, quiet, ...rest }) {
  const activity = rest.activity;
  const label = camera => labelOf(take, camera, names);
  const cameras = allCamerasOf(take);
  const recorded = take.recorded;
  const preps = Object.fromEntries(cameras.map(([c, v]) => [c, prepOf(v, id, c, activity)]));
  const prepSteps = Object.values(preps).flatMap(prep => Object.values(prep));
  const prepRunning = prepSteps.some(step => step.state === "running");
  const ingested = cameras.length > 0 && cameras.every(([, v]) => (v.done || []).includes("marked"));
  const allDone = ingested && !Object.values(preps).some(prepUnfinished);
  const active = cameras.some(([, v]) => v.step) || prepRunning;
  const failed = cameras.some(([, v]) => v.error) || prepSteps.some(step => step.state === "failed");
  const length = Math.max(recorded ? recorded.length_s : 0, ...cameras.map(([, v]) => v.duration_s || 0));
  const etas = cameras.map(([, v]) => v.eta_s).concat(prepRunning ? [activity.eta_s] : []).filter(x => x != null);
  // Size: what's on the drive once written, otherwise what will be pulled from the cameras.
  const onDrive = cameras.reduce((sum, [, v]) => sum + (v.mov_bytes || 0), 0);
  const toPull = cameras.reduce((sum, [, v]) => sum + ((v.done || []).includes("written") ? 0 : v.src_bytes || 0), 0);
  const size = [onDrive ? fmtBytes(onDrive) + " on drive" : "", toPull ? fmtBytes(toPull) + " from cameras" : ""].filter(Boolean).join(" + ");
  const tone = take.drive_absent || take.deleting ? "absent" : allDone ? "done" : failed ? "error" : active ? "active" : "";
  const led = { done: "green", error: "red", active: "blue", absent: "off" }[tone] || "amber";
  const meaning = {
    done: "Green: all done. Every camera's video is on the drive and checked, and the take is ready to edit",
    error: "Red: something failed and needs attention. The message below says what",
    active: "Blue: being worked on right now",
    absent: take.deleting ? "Off: this take is being deleted" : "Off: the drive with this take isn't plugged in",
  }[tone] || (ingested ? "Amber: on the drive, and waiting to be made ready for the editor" : "Amber: waiting for its turn to be copied to the drive");
  const state = take.deleting ? html`<span class="take-state"><${Chip} state="running" name="Deleting" /></span>`
    : take.drive_absent ? html`<span class="take-state">drive not plugged in</span>`
    : allDone ? null : failed ? html`<span class="take-state bad">needs attention</span>`
    : active ? html`<span class="take-state">${etas.length ? fmtEta(Math.max(...etas)) + " left" : "working"}</span>`
    : ingested ? html`<span class="take-state">getting it ready for the editor</span>` : html`<span class="take-state">queued</span>`;
  const withPreview = cameras.filter(([c]) => (preps[c].proxy || {}).state === "done").map(([c]) => c);
  const playable = cameras.filter(([, v]) => (v.done || []).includes("written")).map(([c]) => c);
  return html`
    <article class=${"take " + tone}>
      <${TakeMoment} id=${id} cameras=${withPreview} quiet=${quiet} />
      <header><${TakeTitle} id=${id} names=${names} say=${rest.say} led=${led} meaning=${meaning}
                 facts=${[takeStart(id), length ? fmtDur(length) + " of video" : "", size]} />${state}
        ${playable.length > 0 && html`<${OnScreensKey} id=${id} driveOk=${driveOk && !take.drive_absent} light=${withPreview.length > 0} rigFree=${rest.rigFree}
            playing=${rest.playingTake === id} say=${rest.say} go=${rest.go} refreshStatus=${rest.refreshStatus} />`}</header>
      ${allDone
        ? html`<p class="note">${cameras.map(([c, v], i) => html`${i ? " · " : ""}${label(c)}: ${v.frames_out != null ? v.frames_out + " frames" : "done"}${v.repeated > 0 ? ` (${v.repeated} repeated)` : v.repeated < 0 ? ` (${-v.repeated} skipped to fit 30 fps)` : ""}${v.dropped ? `, ${v.dropped} dropped on camera` : ""}<${RoughNote} camera=${v} />`)}</p>`
        : cameras.map(([c, v]) => html`
          <div class="camera-row"><span class="camera-name" title=${label(c) !== c ? `${label(c)} (${c})` : c}>${label(c)}</span>
            <div class="chips">${(v.done || []).includes("marked") ? html`<${Chip} state="done" name="Ingested" />`
              : html`${isPhone(take, c) && html`<${UploadChip} camera=${v} />`}<${IngestChips} camera=${v} paused=${paused} phone=${isPhone(take, c)} />`}${v.notYet && !v.uploading && html`<span class="chip">· next ingest round</span>`}<${PrepChips} prep=${preps[c]} adopted=${take.adopted} paused=${paused} />${v.rough && v.rough.length ? html`<span class="chip"><${RoughNote} camera=${v} /></span>` : null}</div></div>
          ${v.error && html`<p class="note bad">${v.error}</p>`}
          ${PREP_STEPS.filter(([step]) => (preps[c][step] || {}).state === "failed").map(([step, name]) =>
            html`<p class="note bad">${name}: ${preps[c][step].error || "failed"} (tried again after the next update)</p>`)}`)}
      <${Problems} recorded=${recorded} />
      ${playable.length > 0 && html`<div class="plays">${playable.map(c => html`
        <button class="key small" disabled=${!driveOk || take.drive_absent} title=${driveOk ? "" : "STUDIO drive not in the hub"}
                onClick=${() => rest.openDialog({ kind: "player", take: id, camera: c, cameras: playable,
                                                  labels: Object.fromEntries(playable.map(p => [p, label(p)])) })}>▶ ${label(c)}</button>`)}</div>`}
      <${HubMic} id=${id} take=${take} activity=${rest.activity} names=${names} />
      <${Songs} id=${id} take=${take} names=${names} driveOk=${driveOk} canEdit=${playable.length > 0 || !!take.complete} ...${rest} />
      ${(take.complete || !cameras.some(([, v]) => v.step)) && html`<${TakeFoot} id=${id} take=${take} openDialog=${rest.openDialog} />`}
    </article>`;
}

export function Archive({ ingest, status: rig, act, say, refreshIngest, refreshStatus, openDialog, go }) {
  if (!ingest) return html`<p class="empty">Rewinding the tapes…</p>`;
  const status = ingest.status || "–";
  const paused = /^paused/.test(status);
  const running = status === "ingesting";
  const takes = Object.entries(ingest.takes || {});
  const doneCount = takes.filter(([, t]) => t.complete || (camerasOf(t).length && camerasOf(t).every(([, v]) => (v.done || []).includes("marked")))).length;
  const waitingCount = takes.filter(([, t]) => notIngested(t)).length;
  const ejected = ingest.drive === "ejected" && /^no .* drive/.test(status);
  const driveOk = !/^no .* drive|needs repair/.test(status) && ingest.drive !== "ejected";
  const driveView = ingest.drive_view || {};
  const shared = { say, refresh: refreshIngest, openDialog, names: rig && rig.names, quiet: !!rig && rig.state === "idle" && !rig.live && !rig.playback,
                   rigFree: !!rig && rig.state === "idle" && !rig.live, playingTake: rig && rig.playback && rig.playback.take, go, refreshStatus, activity: { ...ingest.activity, audioError: ingest.audio_error } };
  return html`
    <section class="archive" aria-label="Archive">
      <div class="archive-bar">
        <div class="archive-status">
          ${ejected ? html`<b class="good">Drive ejected: safe to unplug</b>` : html`<b>${status}</b>`}
          ${takes.length > 0 && html` · ${doneCount} of ${takes.length} takes ingested`}
          ${waitingCount > 0 && html`, <b class="warn">${waitingCount} only on the cameras</b>`}
          ${ingest.all_done_s != null && driveOk && html` · <b>${paused || status === "rig busy"
            ? `${fmtEta(ingest.all_done_s)} of work left once recording stops`
            : `all done by ${clockAhead(ingest.updated + ingest.all_done_s)}`}</b>`}
          ${ingest.drive_free_gb != null && ` · drive ${ingest.drive_free_gb} GB free`}
          ${driveView.present === false && !ejected && html` · <b>drive not plugged in</b>: its takes are greyed`}
          ${driveView.other_drive_takes ? ` · ${driveView.other_drive_takes} ${driveView.other_drive_takes === 1 ? "take" : "takes"} on another drive` : ""}
        </div>
        <div class="archive-keys">
          <button class="key" onClick=${() => act("/api/ingest/start", {})}><${Icon} name="ingest" size=${18} />ingest now</button>
          <button class="key" onClick=${() => act("/api/drive/eject", {}, { done: "Ejecting the drive. The archive says when it's safe to unplug." })}><${Icon} name="eject" size=${18} />eject drive</button>
        </div>
      </div>
      ${takes.length === 0 && html`<p class="empty">Nothing here yet. Go make some noise.</p>`}
      ${takes.slice().reverse().map(([id, take]) => notIngested(take)
        ? html`<${WaitingTake} key=${id} id=${id} take=${take} queued=${camerasOf(take).length > 0 && (running || paused)} driveOk=${driveOk} ...${shared} />`
        : html`<${TakeCard} key=${id} id=${id} take=${take} paused=${paused} driveOk=${driveOk} ...${shared} />`)}
    </section>`;
}
