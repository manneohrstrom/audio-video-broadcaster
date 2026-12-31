// The hub page: one instrument with five views.
//
//   deck     the big keys: REC, STOP, LIVE; the rig's state; one LED per camera
//   show     what the screens in the room show: a button per camera, the auto-cut, the look
//   monitor  every device's health, with the last 30 minutes as small charts
//   cameras  see through every camera (a grid of stills, every 5 s); "adjust" opens a
//            camera's focus panel: the loupe and its fixed focus (/snap, #focus: old addresses)
//   archive  takes on the STUDIO drive: ingest, playback, songs, videos
//
// The rig's state comes from hubd every second (/api/status), the takes every 3 s
// (/api/ingest), the health history every 10 s. The view is kept in the URL (#monitor).
// On a wide screen (user, 2026-11-17) deck and archive sit side by side as one "studio"
// view; the others stay on their own.
import { useEffect, useState, useCallback } from "preact/hooks";
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { loadStatus, loadIngest, loadHistory, rigAction } from "../api.js";
import { hms } from "../format.js";
import { Deck } from "./Deck.js";
import { Monitor } from "./Monitor.js";
import { Archive } from "./Archive.js";
import { Cameras } from "./Cameras.js";
import { ShowView } from "../show/ShowView.js";
import { QrDialog } from "./QrDialog.js";
import { AudioDialog } from "./AudioDialog.js";
import { DeleteSongDialog, DeleteTakeDialog } from "./DeleteDialogs.js";
import { Player } from "./Player.js";
import { Toasts } from "./Toasts.js";
import { notIngested } from "../takes.js";
import { NO_HUB_AFTER, stateNotices, withNotice, withoutNotice, withoutFrom } from "../notices.js";
import { pickQuote } from "../quotes.js";
import { applyTheme, saveChoice, savedChoice, themeFor } from "../themes.js";
import { ThemePicker } from "./ThemePicker.js";

const VIEWS = [
  { id: "deck", label: "deck", icon: "deck" },
  { id: "show", label: "show", icon: "projector" },
  { id: "monitor", label: "monitor", icon: "scope" },
  { id: "cameras", label: "cameras", icon: "camera" },
  { id: "archive", label: "archive", icon: "cassette" },
];

function viewFromHash() {
  let id = location.hash.slice(1) || (location.pathname === "/snap" ? "cameras" : "");     // /snap: the old address
  if (id === "focus") id = "cameras";                                                         // the view's old name
  return VIEWS.some(view => view.id === id) ? id : "deck";
}

const SIDE_BY_SIDE = "(min-width: 1280px)";
const PAIRED = ["deck", "archive"];

/** True while the window is wide enough for deck and archive side by side. */
function useWideScreen() {
  const [wide, setWide] = useState(() => window.matchMedia(SIDE_BY_SIDE).matches);
  useEffect(() => {
    const query = window.matchMedia(SIDE_BY_SIDE);
    const onChange = () => setWide(query.matches);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);
  return wide;
}

/** Poll `load` every `ms` while mounted; returns the latest result (or null) and a refresh. */
function usePolling(load, ms, onError) {
  const [value, setValue] = useState(null);
  const refresh = useCallback(() => load().then(setValue, error => onError && onError(error)), [load]);
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, ms);
    return () => clearInterval(timer);
  }, [refresh, ms]);
  return [value, refresh];
}

/** What the segment display says: IDLE, LIVE, REC 00:12:03, LIVE+REC 00:12:03 (LIVE that is
 * being recorded; plain LIVE isn't), STARTING, … */
function rigLabel(status) {
  if (!status) return "HELLO";
  if (status.state === "recording" && status.take) return (status.take.on_air ? "LIVE+REC " : "REC ") + hms(Date.now() / 1000 - status.take.recording_at);
  if (status.state === "idle" && status.live) return "LIVE";
  return String(status.state || "?").toUpperCase();
}

let lastNoticeId = 0;

export function App() {
  const [view, setView] = useState(viewFromHash());
  const [notices, setNotices] = useState([]);             // the toasts this page made itself (notices.js)
  const [closed, setClosed] = useState([]);               // ids of the hub's own that were closed here
  const [busy, setBusy] = useState(false);
  const [doing, setDoing] = useState(null);               // "STARTING" or "STOPPING": a key was pressed, the hub is at it
  const [dialog, setDialog] = useState(null);             // { kind: "qr" | "audio" | "player" | "delete-take", ... }
  const [missedAnswers, setMissedAnswers] = useState(0);  // in a row
  const [quote] = useState(pickQuote);                    // a new one on every reload
  const [themeChoice, setThemeChoice] = useState(savedChoice);   // the grille on the plate (themes.js): "daily" or a theme
  const [theme, setTheme] = useState(() => themeFor(savedChoice()));   // the monitor is keyed by it: charts read colours once
  const wide = useWideScreen();

  const fetchStatus = useCallback(() => loadStatus().then(status => { setMissedAnswers(0); return status; }), []);
  const [status, refreshStatus] = usePolling(fetchStatus, 1000, () => setMissedAnswers(missed => missed + 1));
  const [ingest, refreshIngest] = usePolling(loadIngest, 3000);
  const [history] = usePolling(loadHistory, 10000);

  useEffect(() => {
    const onHash = () => setView(viewFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    const onKey = event => { if (event.key === "Escape") setDialog(null); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const pickTheme = choice => { saveChoice(choice); setThemeChoice(choice); setTheme(themeFor(choice)); };
  useEffect(() => applyTheme(theme), [theme]);
  useEffect(() => {                                       // a page left open past midnight gets the new day's theme
    const timer = setInterval(() => setTheme(current => {
      const next = themeFor(themeChoice);
      return next.id === current.id ? current : next;
    }), 60000);
    return () => clearInterval(timer);
  }, [themeChoice]);
  const go = id => { location.hash = id === "deck" ? "" : id; setView(id); };
  /** A toast. A confirmation goes by itself; an error stays until it's closed. */
  const say = (text, error = false, from = null) => setNotices(list => withNotice(list, { id: ++lastNoticeId, text, stays: error, from }));
  const unsay = from => setNotices(list => withoutFrom(list, from));

  /** A rig action with the keys locked meanwhile; hubd's reasons become the message.
   * doing: what the display says until the hub does ("STARTING"); done: said once it worked. */
  async function act(path, body, { doing = null, done = null } = {}) {
    setBusy(true);
    setDoing(doing);
    unsay("rig");
    try {
      const answer = await rigAction(path, body);
      const errors = Object.entries(answer.errors || {});
      if (errors.length) say(errors.map(([name, error]) => `${name}: ${error}`).join("\n"), true, "rig");
      else if (done) say(done);
    } catch (error) {
      say(error.message, true, "rig");
    }
    setBusy(false);
    refreshIngest();
    await refreshStatus();                                  // the display goes straight to what's true now
    setDoing(null);
  }

  const fromState = stateNotices(status, missedAnswers);
  const stateIds = fromState.map(notice => notice.id).join("\n");
  useEffect(() => setClosed(ids => ids.filter(id => fromState.some(notice => notice.id === id))), [stateIds]);
  const shown = [...fromState.filter(notice => !closed.includes(notice.id)), ...notices];
  const closeNotice = useCallback(id => { setNotices(list => withoutNotice(list, id)); setClosed(ids => [...ids, id]); }, []);
  const unreachable = missedAnswers >= NO_HUB_AFTER;
  const recording = status && status.state === "recording";
  const sideBySide = wide && PAIRED.includes(view);
  const isCurrent = id => (sideBySide ? PAIRED.includes(id) : view === id);
  const context = { status, ingest, history, busy, act, say, unsay, refreshIngest, refreshStatus, openDialog: setDialog, go };
  return html`
    <div class=${"hub" + (recording ? " is-recording" : "") + (sideBySide ? " side-by-side" : "")}>
      <header class="topbar">
        <div class="brand">
          <span class="brand-icon"><${Icon} name="filmCamera" size=${22} /></span>
          <span class="brand-name">Brockley Live</span>
          <small class="version">${status ? "hubd " + status.hub_version : ""}</small>
        </div>
        <${SegmentDisplay} text=${unreachable ? "NO HUB" : doing || rigLabel(status)} state=${unreachable ? "error" : doing ? doing.toLowerCase() : status && status.state}
                           plain=${theme.display === "plain"} />
        <nav class="views" aria-label="Views">
          ${VIEWS.map(item => html`
            <button class="view-key" aria-current=${isCurrent(item.id) ? "page" : null} onClick=${() => go(item.id)}>
              <${Icon} name=${item.icon} size=${20} /><span>${item.label}</span>
              <i class=${"view-led " + viewLed(item.id, status, ingest)} aria-hidden="true"></i>
            </button>`)}
        </nav>
      </header>
      <main class="view">
        ${sideBySide && html`<div class="studio"><${Deck} ...${context} /><${Archive} ...${context} /></div>`}
        ${!sideBySide && view === "deck" && html`<${Deck} ...${context} />`}
        ${view === "show" && html`<${ShowView} ...${context} />`}
        ${view === "monitor" && html`<${Monitor} key=${theme.id} ...${context} />`}
        ${view === "cameras" && html`<${Cameras} ...${context} />`}
        ${!sideBySide && view === "archive" && html`<${Archive} ...${context} />`}
      </main>
      <footer class="plate-row">
        <span class="model-plate"><${ThemePicker} theme=${theme} choice=${themeChoice} onPick=${pickTheme} />SM-1
          <small class="plate-quote">${quote.text}${quote.by && html` <span class="plate-by">— ${quote.by}</span>`}</small></span>
      </footer>
      ${dialog && dialog.kind === "qr" && html`<${QrDialog} onClose=${() => setDialog(null)} />`}
      ${dialog && dialog.kind === "audio" && html`<${AudioDialog} take=${dialog.take} song=${dialog.song} name=${dialog.name} onClose=${() => { setDialog(null); refreshIngest(); }} onChange=${refreshIngest} />`}
      ${dialog && dialog.kind === "delete-take" && ingest && (ingest.takes || {})[dialog.take] && html`
        <${DeleteTakeDialog} id=${dialog.take} take=${ingest.takes[dialog.take]} names=${status && status.names} onClose=${() => setDialog(null)}
                             onDeleted=${() => { setDialog(null); say("Deleting the take."); refreshIngest(); }} />`}
      ${dialog && dialog.kind === "delete-song" && html`
        <${DeleteSongDialog} take=${dialog.take} song=${dialog.song} onClose=${() => setDialog(null)}
                               onDeleted=${() => { setDialog(null); say("The edit is deleted."); refreshIngest(); }} />`}
      ${dialog && dialog.kind === "player" && html`<${Player} ...${dialog} names=${status && status.names} onSwitch=${next => setDialog({ ...dialog, ...next })} onClose=${() => setDialog(null)} />`}
      <${Toasts} notices=${shown} onClose=${closeNotice} />
    </div>`;
}

/** Each view key has an LED: red while recording (deck), green in LIVE (show), amber when a device needs a look
 *  (monitor) or takes wait for ingest (archive), green while the hub works on the archive
 *  in the background (its take cards show what), off otherwise. */
function viewLed(id, status, ingest) {
  if (!status) return "";
  if (id === "deck") return status.state === "recording" ? "red" : "";
  if (id === "show") return status.live || status.playback ? "green" : "";
  if (id === "monitor") {
    const devices = [...Object.values(status.nodes || {}), ...Object.values(status.phones || {})];
    return devices.some(device => device.online && ((device.problems || []).length || device.slow)) ? "amber" : "";
  }
  if (/^ingesting/.test((ingest && ingest.status) || "") || backgroundWork(ingest)) return "green";
  const takes = Object.values((ingest && ingest.takes) || {});
  return takes.some(take => take.recorded && notIngested(take)) ? "amber" : "";
}

/** Work that runs outside hub-ingest's "ingesting" rounds: beats, syncs, renders, YouTube. */
function backgroundWork(ingest) {
  if (!ingest) return false;
  if (ingest.activity && ingest.activity.kind) return true;
  if (Object.values(ingest.syncs || {}).some(job => job.status === "syncing")) return true;
  if (Object.values(ingest.renders || {}).some(job => ["rendering", "checking", "writing"].includes(job.status))) return true;
  return Object.values(ingest.takes || {}).some(take => ((take.audio || {}).songs || []).some(song => {
    const upload = song.render && song.render.upload;
    return upload && upload.status === "uploading";
  }));
}

const SEGMENT_CELLS = 15;                 // full-width characters the display holds: "LIVE+REC 00:12:03"
const NARROW = new Set([":", "."]);       // narrow glyphs in DSEG: they take no cell

/** The 14-segment display: unlit segments faintly behind the lit ones.
 * Colons are narrow in the segment font, so the unlit layer copies the lit text's colons
 * (otherwise its full-width cells stick out past the box: "REC 00:12:03", user 2026-11-17),
 * and an invisible sizer holds the widest possible text so the box never changes size. */
function SegmentDisplay({ text, state, plain }) {
  if (plain) {                                                 // a theme with an ordinary font: the text alone
    return html`
      <div class=${"segments plain " + (state || "")} role="status" aria-label=${"Rig: " + text}>
        <span class="segments-lit" aria-hidden="true">${text}</span>
      </div>`;
  }
  const lit = fitCells(text.replace(/ /g, "!"));               // "!" is DSEG's full-width blank
  const unlit = [...lit].map(c => (NARROW.has(c) ? c : "~")).join("");
  return html`
    <div class=${"segments " + (state || "")} role="status" aria-label=${"Rig: " + text}>
      <span class="segments-sizer" aria-hidden="true">${"~".repeat(SEGMENT_CELLS)}::</span>
      <span class="segments-unlit" aria-hidden="true">${unlit}</span>
      <span class="segments-lit" aria-hidden="true">${lit}</span>
    </div>`;
}

/** The text cut or padded (blanks on the left) to exactly SEGMENT_CELLS full-width cells. */
function fitCells(text) {
  let cells = 0, out = "";
  for (const c of text) {
    const wide = !NARROW.has(c);
    if (wide && cells === SEGMENT_CELLS) break;
    out += c;
    if (wide) cells += 1;
  }
  return "!".repeat(SEGMENT_CELLS - cells) + out;
}
