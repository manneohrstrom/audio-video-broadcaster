// The signal map, on top of the monitor: which camera sends how much to the hub, and what the hub
// sends on to each screen, grouped by the network they're on (user, 2026-12-29 and 2027-01-01). The
// words are in ../signal.js; the numbers come with the status, new every 2 s.
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { cameraName } from "../names.js";
import { copyingFrom, describeCamera, groupsOf, screenStreams, speed, verdict } from "../signal.js";
import { sendingOf } from "./Sending.js";
import { Trends } from "./Trend.js";

// Heights in px: the lines are drawn to the middle of a device's row. On a phone the words take more lines.
// stream: for a second one to the same screen.
const WIDE = { row: 48, stream: 16, heading: 30, hub: 152 }, NARROW = { row: 60, stream: 16, heading: 46, hub: 184 };
const IS_NARROW = "(max-width: 720px)";        // as in hub.css
const HUB_SPREAD = 11;

const lineWidth = mbps => 1.5 + Math.min(6.5, mbps * 0.45);
const streamsOf = device => device.streams || [device];
const rowOf = (device, size) => size.row + (streamsOf(device).length - 1) * size.stream;
const heightOf = (groups, size) => groups.reduce((sum, { devices }) => sum + size.heading + devices.reduce((rows, device) => rows + rowOf(device, size), 0), 0);

/** The lines between a column of devices and the hub. side: "in" (devices left) or "out" (right). */
function Lines({ groups, height, size, side }) {
  const places = [];               // every stream, with where it leaves its device's row
  let y = (height - heightOf(groups, size)) / 2;
  for (const { devices } of groups) {
    y += size.heading;
    for (const device of devices) {
      const streams = streamsOf(device), row = rowOf(device, size);
      streams.forEach((stream, i) => places.push({ id: `${device.id}-${i}`, stream, at: y + row / 2 + (i - (streams.length - 1) / 2) * 20 }));
      y += row;
    }
  }
  const middle = (places.length - 1) / 2, spread = Math.min(HUB_SPREAD, (size.hub - 24) / Math.max(1, places.length));
  return html`
    <svg class="signal-lines" viewBox=${`0 0 100 ${height}`} height=${height} preserveAspectRatio="none" aria-hidden="true">
      ${places.map(({ id, stream, at }, i) => {
        if (stream.tone === "off") return null;
        const hub = height / 2 + (i - middle) * spread, [from, to] = side === "in" ? [at, hub] : [hub, at];
        const path = `M0 ${from} C50 ${from} 50 ${to} 100 ${to}`;
        return html`<g key=${id} class=${"signal-line " + stream.tone} style=${{ strokeWidth: lineWidth(stream.mbps) + "px" }}>
          <path d=${path} />${stream.mbps > 0 && html`<path class="moving" d=${path} />`}</g>`;
      })}
    </svg>`;
}

function Groups({ groups, size, empty }) {
  if (!groups.length) return html`<p class="signal-empty">${empty}</p>`;
  return html`
    <div class="signal-groups">
      ${groups.map(({ name, mbps, devices }) => html`
        <section key=${name}>
          <h3 style=${{ height: size.heading + "px" }}><span>${name}</span><b>${speed(mbps)}</b></h3>
          <ul class="signal-devices">
            ${devices.map(device => html`
              <li key=${device.id} class=${device.tone} style=${{ height: rowOf(device, size) + "px" }}>
                <${Icon} name=${device.icon} size=${18} />
                <span class="signal-name">${device.name}</span>${streamsOf(device).map((stream, i) => html`<small key=${i}>${stream.text}</small>`)}</li>`)}
          </ul>
        </section>`)}
    </div>`;
}

export function SignalMap({ status, history, ingest }) {
  const { traffic, nodes = {}, phones = {}, names } = status;
  if (!traffic) return null;
  const copying = copyingFrom(ingest);
  const described = camera => ({ ...camera, seen: traffic.cameras[camera.id], ...describeCamera(camera.id, camera, traffic.cameras[camera.id]) });
  const pis = Object.entries(nodes).map(([id, node]) => described({
    id, kind: "Pi cameras · 2.4 GHz", name: cameraName(names, id), icon: "camera", online: node.online,
    recording: (node.status || {}).mode === "recording", copying: id === copying }));
  const filming = Object.entries(phones).map(([id, phone]) => described({      // also one that has just gone
    id, kind: "phones", name: cameraName(names, id, phone.label), icon: "phone", online: phone.online,
    recording: (phone.status || {}).state === "recording", percent: sendingOf(phone.status)?.percent }));
  const screens = traffic.screens.map(screen => ({ id: screen.id, kind: "screens", seen: screen, name: screen.name, icon: "projector", ...screenStreams(screen) }));
  const from = groupsOf([...pis, ...filming], traffic, "in"), to = groupsOf(screens, traffic, "out");
  const size = window.matchMedia(IS_NARROW).matches ? NARROW : WIDE;
  const height = Math.max(size.hub, heightOf(from, size), heightOf(to, size));
  const says = verdict(traffic, copying);
  const counted = (list, one) => { const n = list.filter(device => device.online !== false).length; return `${n} ${one}${n === 1 ? "" : "s"}`; };
  return html`
    <article class="panel signal" aria-label="Signal map">
      <header><h2>signal map</h2>
        <span class="signal-count">${[counted(pis, "Pi"), counted(filming, "phone"), counted(screens, "screen")].join(" · ")}</span>
        <span class=${"signal-verdict " + says.tone} role="status">${says.text}</span></header>
      <div class="signal-map" style=${{ height: height + "px" }}>
        <${Groups} groups=${from} size=${size} empty="no camera" />
        <${Lines} side="in" groups=${from} height=${height} size=${size} />
        <div class="signal-hub" style=${{ height: size.hub + "px" }}><b>hub</b>
          <${Trends} scope="network" history=${history} now=${{ net_in_mbps: traffic.in_mbps, net_out_mbps: traffic.out_mbps }} /></div>
        <${Lines} side="out" groups=${to} height=${height} size=${size} />
        <${Groups} groups=${to} size=${size} empty="no screen is open" />
      </div>
    </article>`;
}
