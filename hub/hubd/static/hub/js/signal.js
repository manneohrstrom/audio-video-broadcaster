// What the monitor's signal map says, from the hub's numbers (hub/hubd/traffic.py): every camera
// and screen in words, how full the network is, and one verdict. No pictures in here, so it can
// be tested.

// The most the Wi-Fi has carried well so far. Not limits: raise them when more has worked.
const PI_WIFI_CARRIED_MBPS = 30;               // four Pis for 10 minutes without a loss (docs/measurements.md); 2.4 GHz
const ROOM_WIFI_CARRIED_MBPS = 96;             // six phones, 16 each, for 7.5 minutes: all on the hub 2 s after STOP (take 20261207-190653)
const LOSING_PERCENT = 1, SMOOTH = 0.8;        // a screen shows at least this share of the pictures it is sent
const PACKAGING = 1.08;                        // the port's counters include what is wrapped around the video
const OTHER_FROM_MBPS = 2, QUIET_BELOW_MBPS = 1;
const SENDS_FROM_MBPS = 0.3;                   // less is only a Pi answering the hub

export const isPhone = id => id.startsWith("phone-");
const speed = mbps => `${mbps.toFixed(1)} Mbit/s`;

/** All that a camera sends: its live video, a phone's recording, and from a Pi also stills and takes. */
export const sentBy = ({ mbps = 0, sent_mbps: sent, recording_mbps: recording }) => Math.max(mbps, sent || 0) + (recording || 0);

/** One line for a camera: { tone, text, mbps }. tone: good, idle, warn or off.
 *  doing: { online, recording, copying }: a take is running on it; the hub copies one from it. */
export function describeCamera(id, { online, recording = false, copying = false }, seen) {
  if (!online) return { tone: "off", text: "offline", mbps: 0 };
  const { on_air: onAir = false, mbps = 0, lost_percent: lost = 0 } = seen || {};
  const sends = sentBy(seen || {}), says = (tone, words) => ({ tone, text: [speed(sends), words].filter(Boolean).join(" · "), mbps: sends });
  if (lost >= LOSING_PERCENT) return says("warn", `loses ${Math.round(lost)} %`);
  if (mbps > 0) return says("good");
  if (onAir && isPhone(id)) return { tone: "warn", text: "on air, but nothing arrives", mbps: 0 };
  if (sends >= SENDS_FROM_MBPS) {
    if (onAir) return says("idle", "not on a screen");
    return isPhone(id) || copying ? says("good", "its recording") : says("idle", "stills");
  }
  const quiet = onAir ? "on air, not on a screen" : !recording ? "idle" : isPhone(id) ? "recording" : "recording on its card";
  return { tone: "idle", text: quiet, mbps: 0 };
}

/** The camera whose take hub-ingest is copying right now, or null (its step: "cam4 pulled"). */
export function copyingFrom(ingest) {
  if (!/^ingesting/.test(ingest?.status || "")) return null;
  return /^(\S+) pulled$/.exec(ingest.step || "")?.[1] || null;
}

/** One line for a screen, with what holds it back: its network or the device itself. */
export function describeScreen({ mbps, silent, hidden, lost_percent: lost, sent_fps: sent, shown_fps: shown }) {
  if (silent) return { tone: "bad", text: "cut off", mbps: 0 };
  if (!mbps) return { tone: "idle", text: "waiting", mbps: 0 };
  if (lost >= LOSING_PERCENT) return { tone: "warn", text: `${speed(mbps)} · loses ${Math.round(lost)} % on the way`, mbps };
  if (hidden) return { tone: "idle", text: `${speed(mbps)} · window hidden`, mbps };       // browsers stop drawing then
  if (sent >= 10 && shown < SMOOTH * sent) return { tone: "warn", text: `${speed(mbps)} · too slow: ${Math.round(shown)} of ${Math.round(sent)} fps`, mbps };
  return { tone: "good", text: speed(mbps) + (shown == null ? "" : ` · ${Math.round(shown)} fps`), mbps };
}

/** The Wi-Fi a device is on, in a word or two: { name, own } with own for the screens' own Wi-Fi, or null when
 *  there's nothing to say. A screen that isn't on it is worth a word; a phone that films may be on either. */
export function networkOf(device, traffic, isScreen) {
  if (!traffic.screens_wifi || device?.on_screens_wifi == null) return null;
  if (device.on_screens_wifi) return { name: traffic.screens_wifi, own: true };
  return isScreen ? { name: "main network", own: false } : null;
}

/** What goes over the screens' own Wi-Fi (hub/hubd/screens_wifi.py): { mbps, devices }. */
function onScreensWifi(traffic) {
  const there = [...traffic.screens.filter(screen => screen.on_screens_wifi).map(screen => screen.silent ? 0 : screen.mbps || 0),
                 ...Object.values(traffic.cameras).filter(camera => camera.on_screens_wifi).map(sentBy)];
  return { mbps: there.reduce((sum, mbps) => sum + mbps, 0), devices: there.length };
}

/** How full each part of the network is: [{ label, mbps, of, share, note, tone, says }]. The Wi-Fi's
 *  real limits aren't known, so those two are measured against the most they have carried well. The screens'
 *  own Wi-Fi has no such number yet (of: null). */
export function gauges(traffic) {
  const cameras = Object.entries(traffic.cameras), sum = wanted => cameras.reduce((total, [id, camera]) => total + (wanted(id) ? sentBy(camera) : 0), 0);
  const wifi = (label, mbps, carried) => {
    const share = mbps / carried;
    const says = share > 1.05 ? `${label}: more than it has carried before` : share >= 0.85 ? `${label}: close to the most it has carried` : "";
    return { label, mbps, of: carried, share, note: "carried before", tone: says ? "warn" : "", says };
  };
  const cable = Math.max(traffic.in_mbps || 0, traffic.out_mbps || 0), share = traffic.link_mbps ? cable / traffic.link_mbps : 0;
  const cableTone = share >= 0.9 ? "bad" : share >= 0.6 ? "warn" : "";
  const room = sum(isPhone) + traffic.video_out_mbps, own = onScreensWifi(traffic);
  return [
    wifi("Pis' Wi-Fi", sum(id => !isPhone(id)), PI_WIFI_CARRIED_MBPS),
    ...(traffic.screens_wifi ? [
      { label: `${traffic.screens_wifi} Wi-Fi`, mbps: own.mbps, of: null, share: 0, note: `${own.devices} device${own.devices === 1 ? "" : "s"}`, tone: "", says: "" },
      wifi("other devices", Math.max(0, room - own.mbps), ROOM_WIFI_CARRIED_MBPS),
    ] : [wifi("phones' and screens' Wi-Fi", room, ROOM_WIFI_CARRIED_MBPS)]),
    { label: "hub cable", mbps: cable, of: traffic.link_mbps, share, note: "", tone: cableTone,
      says: cableTone && `hub cable is ${cableTone === "bad" ? "full" : "filling up"}` },
  ];
}

/** Everything in one line: { tone, text }. A screen in trouble comes first: it's the only sign of full Wi-Fi.
 *  Copying a take uses all the Wi-Fi it can get, and that's fine: nothing is live then. */
export function verdict(traffic, copying = null) {
  const troubled = traffic.screens.filter(screen => ["warn", "bad"].includes(describeScreen(screen).tone)).length;
  if (troubled) return { tone: "warn", text: troubled === 1 ? "1 screen has trouble" : `${troubled} screens have trouble` };
  if (copying) return { tone: "good", text: "copying a recording" };
  const full = gauges(traffic).filter(gauge => gauge.tone).sort((a, b) => b.share - a.share)[0];
  if (full) return { tone: full.tone, text: full.says };
  return Math.max(traffic.in_mbps || 0, traffic.out_mbps || 0) >= QUIET_BELOW_MBPS ? { tone: "good", text: "plenty of room" } : { tone: "idle", text: "quiet" };
}

/** Traffic that isn't on the map's lines: files uploaded to the hub, YouTube, playback, the pages. In Mbit/s, 0 when there's hardly any. */
export function otherTraffic(traffic) {
  const other = (total, shown) => { const rest = (total || 0) - shown * PACKAGING; return rest >= OTHER_FROM_MBPS ? rest : 0; };
  const fromCameras = Object.values(traffic.cameras).reduce((sum, camera) => sum + sentBy(camera), 0);
  return { in: other(traffic.in_mbps, fromCameras), out: other(traffic.out_mbps, traffic.video_out_mbps) };
}
