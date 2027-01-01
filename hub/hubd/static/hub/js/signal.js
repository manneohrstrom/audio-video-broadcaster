// What the monitor's signal map says, from the hub's numbers (hub/hubd/traffic.py): every camera
// and screen in words, grouped by the network it's on, and one verdict. Plain numbers, not shares:
// how much the Wi-Fi can carry isn't known. No pictures in here, so it can be tested.

const LOSING_PERCENT = 1, SMOOTH = 0.8;        // a screen shows at least this share of the pictures it is sent
const QUIET_BELOW_MBPS = 1;
const SENDS_FROM_MBPS = 0.3;                   // less is only a Pi answering the hub

export const isPhone = id => id.startsWith("phone-");
export const speed = mbps => `${mbps < 0.05 ? 0 : mbps.toFixed(1)} Mbit/s`;

/** All that a camera sends: its live video, a phone's recording, and from a Pi also stills and takes. */
export const sentBy = ({ mbps = 0, sent_mbps: sent, recording_mbps: recording }) => Math.max(mbps, sent || 0) + (recording || 0);

/** One line for a camera: { tone, text, mbps }. tone: good, idle, warn or off.
 *  doing: { online, recording, copying, percent }: a take is running on it; the hub copies one from it; how
 *  much of its recording a phone has sent. */
export function describeCamera(id, { online, recording = false, copying = false, percent = null }, seen) {
  if (!online) return { tone: "off", text: "offline", mbps: 0 };
  const { on_air: onAir = false, mbps = 0, lost_percent: lost = 0 } = seen || {};
  const sends = sentBy(seen || {}), says = (tone, words) => ({ tone, text: [speed(sends), words].filter(Boolean).join(" · "), mbps: sends });
  if (lost >= LOSING_PERCENT) return says("warn", `loses ${Math.round(lost)} %`);
  if (mbps > 0) return says("good", "live");
  if (onAir && isPhone(id)) return { tone: "warn", text: "on air, but nothing arrives", mbps: 0 };
  if (sends >= SENDS_FROM_MBPS) {
    if (onAir) return says("idle", "not on a screen");
    if (isPhone(id)) return says("good", recording ? "recording" : percent == null ? "its recording" : `its recording, ${percent} %`);
    return copying ? says("good", "its recording") : says("idle", "stills");
  }
  const quiet = onAir ? "on air, not on a screen" : !recording ? "idle" : isPhone(id) ? "recording" : "recording on its card";
  return { tone: "idle", text: quiet, mbps: 0 };
}

/** The camera whose take hub-ingest is copying right now, or null (its step: "cam4 pulled"). */
export function copyingFrom(ingest) {
  if (!/^ingesting/.test(ingest?.status || "")) return null;
  return /^(\S+) pulled$/.exec(ingest.step || "")?.[1] || null;
}

/** A screen on the map: its video's line and, while a playlist plays with sound on it, the sound's.
 *  { tone, text, mbps, streams: [{ tone, text, mbps }] }, mbps for both together. */
export function screenStreams(screen) {
  const video = describeScreen(screen), sound = screen.silent ? 0 : screen.sound_mbps || 0;
  if (sound < 0.1) return { ...video, streams: [video] };
  return { tone: video.tone, mbps: video.mbps + sound,
           streams: [{ ...video, text: `video ${video.text}` }, { tone: "other", text: `audio ${speed(sound)}`, mbps: sound }] };
}

/** One line for a screen's video, with what holds it back: its network or the device itself. */
export function describeScreen({ mbps, silent, hidden, lost_percent: lost, sent_fps: sent, shown_fps: shown }) {
  if (silent) return { tone: "bad", text: "cut off", mbps: 0 };
  if (!mbps) return { tone: "idle", text: "waiting", mbps: 0 };
  if (lost >= LOSING_PERCENT) return { tone: "warn", text: `${speed(mbps)} · loses ${Math.round(lost)} % on the way`, mbps };
  if (hidden) return { tone: "idle", text: `${speed(mbps)} · window hidden`, mbps };       // browsers stop drawing then
  if (sent >= 10 && shown < SMOOTH * sent) return { tone: "warn", text: `${speed(mbps)} · too slow: ${Math.round(shown)} of ${Math.round(sent)} fps`, mbps };
  return { tone: "good", text: speed(mbps) + (shown == null ? "" : ` · ${Math.round(shown)} fps`), mbps };
}

/** Which network, after the kind of device: " · Gallery". Nothing when it isn't known. */
function networkOf(seen, traffic) {
  if (!traffic.screens_wifi || seen?.on_screens_wifi == null) return "";
  return ` · ${seen.on_screens_wifi ? traffic.screens_wifi : "main network"}`;
}

const OTHER = {
  audio: { name: "audio file", icon: "note", says: "coming in" },
  archive: { name: "archive, editor", icon: "play", says: "playing" },
  youtube: { name: "YouTube", icon: "upload", says: "uploading" },
  rest: { name: "something else", icon: "download", says: "the hub can't tell" },
};

/** The devices on one side of the map as groups: [{ name, mbps, devices }], with mbps the group's total. way: "in" (cameras) or "out" (screens), for the group of the other traffic.
 *  devices: { id, kind, seen, mbps, ... }, kind the group's name without its network. */
export function groupsOf(devices, traffic, way) {
  const groups = [];
  const add = (name, device) => {
    const group = groups.find(one => one.name === name) || groups[groups.push({ name, devices: [] }) - 1];
    group.devices.push(device);
  };
  for (const device of devices) add(device.kind + networkOf(device.seen, traffic), device);
  for (const { what, mbps, on_screens_wifi: on } of traffic.other?.[way] || []) {
    const { name, icon, says } = OTHER[what] || OTHER.rest;
    add("other" + networkOf({ on_screens_wifi: on }, traffic), { id: `other-${what}-${on}`, name, icon, tone: "other", text: `${speed(mbps)} · ${says}`, mbps });
  }
  const more = way === "out" && traffic.screens_wifi ? traffic.others_on_screens_wifi || 0 : 0;      // they send the hub nothing
  if (more) add(`other · ${traffic.screens_wifi}`, { id: "other-devices", name: more === 1 ? "1 more device" : `${more} more devices`,
                                                     icon: "antenna", tone: "off", text: "not using the hub", mbps: 0 });
  return groups.map(group => ({ ...group, mbps: group.devices.reduce((sum, device) => sum + device.mbps, 0) }));
}

/** Everything in one line: { tone, text }. A screen in trouble comes first: it's the only sign of full Wi-Fi.
 *  Copying a take uses all the network it can get, and that's fine: nothing is live then. */
export function verdict(traffic, copying = null) {
  const troubled = traffic.screens.filter(screen => ["warn", "bad"].includes(describeScreen(screen).tone)).length;
  if (troubled) return { tone: "warn", text: troubled === 1 ? "1 screen has trouble" : `${troubled} screens have trouble` };
  if (copying) return { tone: "good", text: "copying a recording" };
  const busiest = Math.max(traffic.in_mbps || 0, traffic.out_mbps || 0), share = traffic.link_mbps ? busiest / traffic.link_mbps : 0;
  if (share >= 0.6) return share >= 0.9 ? { tone: "bad", text: "the hub's cable is full" } : { tone: "warn", text: "the hub's cable is filling up" };
  return busiest >= QUIET_BELOW_MBPS ? { tone: "good", text: "no trouble" } : { tone: "idle", text: "quiet" };
}
