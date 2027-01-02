// The deck: what you touch to make a take. Three big keys (REC, STOP, LIVE), a row of LEDs,
// one per camera and phone (tap it to see that device on the monitor), and how much fits.
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { hms, hoursMinutes, isRecording, shownMode } from "../format.js";
import { reloadPhone } from "../api.js";
import { oldPages } from "../old-pages.js";
import { SendingBar, sendingOf } from "./Sending.js";
import { Name, cameraName, givenCameraName, nameWithId } from "../names.js";

const LIMIT_NAMES = { hub: "hub SD card" };

/** How long the rig can record, and what limits it (the smallest SD card). */
function budgetText(budget, state) {
  if (!budget || budget.total_s == null) return "";
  const by = LIMIT_NAMES[budget.limited_by] || budget.limited_by + " SD card";
  const who = `${budget.cameras} camera${budget.cameras === 1 ? "" : "s"}` +
    (budget.phones ? ` + ${budget.phones} phone${budget.phones === 1 ? "" : "s"}` : "");
  if (state === "recording") return `${hoursMinutes(budget.remaining_s)} left · stops itself at ${hoursMinutes(budget.total_s)} (${by})`;
  return `≈ ${hoursMinutes(budget.total_s)} of recording space · ${who} · limit: ${by}`;
}

/** How an on-air take ends when space runs out: never with LIVE. */
function onAirBudgetText(budget) {
  if (!budget || budget.total_s == null) return "";
  return `${hoursMinutes(budget.remaining_s)} of recording space left · LIVE goes on when it runs out`;
}

/** How much of this kind of take fits on the STUDIO drive. */
function driveText(budget, state) {
  const drive = budget && budget.drive;
  if (!drive) return budget && budget.total_s != null ? "STUDIO drive: not plugged in (or not read yet)" : "";
  const waiting = drive.waiting_gb ? `, ${drive.waiting_gb} GB waiting for ingest` : "";
  if (state === "recording") return `STUDIO drive: room for ${hoursMinutes(drive.remaining_s)} more of this take (${drive.free_gb} GB free${waiting})`;
  return `STUDIO drive: ≈ ${hoursMinutes(drive.total_s)} of takes fit (${drive.free_gb} GB free${waiting})`;
}

/** The hub's USB mic, which records a scratch track of every take for the automatic sync. */
function micText(scratch) {
  const sc = scratch || {};
  return {
    recording: html`Hub mic: <span class="bad">● recording</span> ${hms(sc.seconds || 0)}`,
    ready: "Hub mic: ready, listening along",
    "no mic": html`Hub mic: <span class="bad">none plugged in: REC needs it</span>`,
    error: html`Hub mic: <span class="bad">${sc.error || "error"}</span>`,
  }[sc.state] || "";
}

/** One LED per device: red recording, blue live, green fine, amber needs a look, dark offline. */
function deviceLeds(status) {
  const nodes = Object.entries(status.nodes || {}).map(([id, node]) => {
    const mode = node.online ? shownMode((node.status || {}).mode) : "offline";
    const onAirTake = ((node.status || {}).take || {}).on_air;
    const colour = !node.online ? "off" : isRecording(node) ? "red" : mode === "live" ? "blue"
      : (node.problems || []).length || node.slow ? "amber" : "green";
    return { id, label: cameraName(status.names, id), colour, says: !node.online ? "offline" : onAirTake ? "live and recording" : mode };
  });
  const phones = Object.entries(status.phones || {}).map(([id, phone]) => {
    const state = (phone.status || {}).state;
    const colour = !phone.online ? "off" : state === "recording" ? "red" : state === "live" ? "blue" : (phone.problems || []).length ? "amber" : "green";
    return { id, label: cameraName(status.names, id, phone.label), colour, says: phone.online ? state || "ready" : "gone",
             sending: phone.online ? sendingOf(phone.status) : null };
  });
  return [...nodes, ...phones];
}

/** Phones handing over their recordings: what everyone needs to know is to leave them on. */
function PhonesSending({ devices }) {
  const sending = devices.filter(device => device.sending && !device.sending.held);
  if (!sending.length) return null;
  const percent = Math.floor(sending.reduce((sum, device) => sum + device.sending.percent, 0) / sending.length);
  return html`<div class="sending-all"><p>${sending.length === 1 ? "1 phone is" : `${sending.length} phones are`} sending recordings to the hub: leave ${sending.length === 1 ? "it" : "them"} on, with the camera page open</p>
    <${SendingBar} percent=${percent} /></div>`;
}

/** Phones with an older version of their page (user, 2027-01-02): the hub's own page may be newer than theirs. */
function OldPages({ status, say, refreshStatus }) {
  const old = oldPages(status.phones);
  if (!old.length) return null;
  const nameOf = ({ id }) => cameraName(status.names, id, status.phones[id].label);
  const byHand = old.filter(phone => !phone.tripod), tripods = old.filter(phone => phone.tripod), free = tripods.filter(phone => phone.free);
  async function refresh() {
    const answers = await Promise.allSettled(free.map(phone => reloadPhone(phone.id)));
    const failed = answers.find(answer => answer.status === "rejected");
    say(failed ? failed.reason.message : `Refreshing ${free.map(nameOf).join(", ")}…`, !!failed);
    refreshStatus();
  }
  return html`<div class="old-pages" role="status">
    <p>${old.map(nameOf).join(", ")} ${old.length === 1 ? "has an older version of its page" : "have an older version of their page"}.
      ${byHand.length > 0 && html` <small>Reload ${byHand.map(nameOf).join(", ")} on the phone itself, then start the camera.</small>`}</p>
    ${tripods.length > 0 && html`<button class="key small" disabled=${!free.length} onClick=${refresh}
        title=${free.length ? "Reload the page on the phone; its camera starts again by itself" : "Only between takes, once the phone has sent everything"}>refresh</button>`}</div>`;
}

export function Deck({ status, busy, act, openDialog, go, say, refreshStatus }) {
  if (!status) return html`<p class="empty">Warming up the valves…</p>`;
  const state = status.state;
  const live = status.live;
  const recording = state === "recording";
  const devices = deviceLeds(status);
  const onAirTake = recording && status.take && status.take.on_air;
  const recordToo = !!status.record_too;
  const onAir = live && (state === "idle" || onAirTake);
  const budgetWarn = status.budget && status.budget.warn;
  const drive = status.budget && status.budget.drive;
  const driveShort = drive && status.budget.total_s != null && drive.total_s < status.budget.total_s;

  return html`
    <section class="deck" aria-label="Deck">
      <div class="big-keys">
        <button id="rec" class=${"big-key rec" + (recording && !onAirTake ? " lit" : "")} disabled=${busy || state !== "idle" || live}
                onClick=${() => act("/api/rec", {}, { doing: "STARTING" })}>
          <i class="key-led" aria-hidden="true"></i>
          <span class="key-glyph"><${Icon} name="recDot" size=${30} /></span>
          <span class="key-name">rec</span><small class="key-caption">${recording && !onAirTake ? "rolling" : "roll it"}</small>
        </button>
        <button id="stop" class="big-key stop" disabled=${busy || !(recording || onAir)}
                onClick=${() => act("/api/stop", {}, { doing: "STOPPING" })}>
          <i class="key-led" aria-hidden="true"></i>
          <span class="key-glyph"><${Icon} name="stopSquare" size=${30} /></span>
          <span class="key-name">stop</span><small class="key-caption">that's a wrap</small>
        </button>
        <button id="live" class=${"big-key live" + (live ? " lit" : "")} disabled=${busy || state !== "idle" || live}
                onClick=${() => act("/api/live", { on: true }, { doing: "STARTING" })}>
          <i class="key-led" aria-hidden="true"></i>
          <span class="key-glyph"><${Icon} name="antenna" size=${30} /></span>
          <span class="key-name">live</span><small class="key-caption">${!live ? "go on air" : onAirTake ? "on air · saving" : recordToo ? "on air · not saving" : "on air"}</small>
        </button>
      </div>

      <label class="record-too" title="LIVE comes first: if space runs out, only the saving stops.">
        <input type="checkbox" role="switch" checked=${recordToo} disabled=${busy || live || state !== "idle"}
               onChange=${event => act("/api/live/record-too", { on: event.target.checked })} />
        <span>save live sessions to disk</span>
        <small>${recordToo ? "They show up in the archive, ready to edit" : live ? "This one isn't saved" : "The next one isn't saved"}</small>
      </label>

      <div class="device-leds" aria-label="Cameras">
        ${devices.map(device => html`
          <button class="device-led" onClick=${() => go("monitor")} title=${`${nameWithId(givenCameraName(status.names, device.id), device.label, device.id)}: ${device.says}. Tap for details.`}>
            <i class=${"led " + device.colour} aria-hidden="true"></i><span><${Name} given=${givenCameraName(status.names, device.id)} fallback=${device.label} id=${device.id} /></span>
            ${device.sending && html`<${SendingBar} percent=${device.sending.percent} held=${device.sending.held} />`}
          </button>`)}
      </div>
      <${PhonesSending} devices=${devices} />
      <${OldPages} status=${status} say=${say} refreshStatus=${refreshStatus} />

      <div class="readouts">
        <p class=${budgetWarn ? "warn" : ""} title=${status.budget && status.budget.per ? Object.entries(status.budget.per).map(([k, v]) => `${k}: ${hoursMinutes(v)}`).join("\n") : ""}>
          ${onAirTake ? onAirBudgetText(status.budget) : budgetText(status.budget, state)}</p>
        <p class=${driveShort ? "warn" : ""} title="Information only: if the drive fills up, ingest waits for a drive with space; nothing is lost.">
          ${driveText(status.budget, state)}</p>
        <p>${micText(status.scratch)}</p>
      </div>

      <div class="small-keys">
        <a class="key" href="/screen" target="_blank"><${Icon} name="projector" size=${18} />screen</a>
        <button class="key" onClick=${() => openDialog({ kind: "qr" })}><${Icon} name="phone" size=${18} />use a phone as a camera</button>
      </div>
    </section>`;
}
