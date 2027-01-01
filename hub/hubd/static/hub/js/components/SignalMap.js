// The signal map, on top of the monitor: which camera sends how much to the hub, what the hub
// sends on to each screen, and how full the network is (user, 2026-12-29). The words and the
// limits are in ../signal.js; the numbers come with the status, new every 2 s.
import { html } from "shared/html.js";
import { Icon } from "shared/icons.js";
import { cameraName } from "../names.js";
import { copyingFrom, describeCamera, describeScreen, gauges, isPhone, networkOf, otherTraffic, verdict } from "../signal.js";
import { Trends } from "./Trend.js";

const ROW = 48, TALL_ROW = 62;     // a device's height, in px: the lines are drawn to the middle of it
const NARROW = "(max-width: 720px)";   // as in hub.css: the Wi-Fi's name has a line of its own there
const HUB_SPREAD = 11, HUB_HEIGHT = 84;

const lineWidth = mbps => 1.5 + Math.min(6.5, mbps * 0.45);

/** The lines between a column of devices and the hub. side: "in" (devices left) or "out" (right). */
function Lines({ devices, height, row, side }) {
  const top = (height - devices.length * row) / 2, middle = (devices.length - 1) / 2;
  const spread = Math.min(HUB_SPREAD, (HUB_HEIGHT - 20) / Math.max(1, devices.length));
  return html`
    <svg class="signal-lines" viewBox=${`0 0 100 ${height}`} height=${height} preserveAspectRatio="none" aria-hidden="true">
      ${devices.filter(device => device.tone !== "off").map(device => {
        const i = devices.indexOf(device), at = top + (i + 0.5) * row, hub = height / 2 + (i - middle) * spread;
        const [from, to] = side === "in" ? [at, hub] : [hub, at];
        const path = `M0 ${from} C50 ${from} 50 ${to} 100 ${to}`;
        return html`<g key=${device.id} class=${"signal-line " + device.tone} style=${{ strokeWidth: lineWidth(device.mbps) + "px" }}>
          <path d=${path} />${device.mbps > 0 && html`<path class="moving" d=${path} />`}</g>`;
      })}
    </svg>`;
}

function Devices({ devices, row, side, empty }) {
  return html`
    <ul class=${"signal-devices " + side}>
      ${devices.map(device => html`
        <li key=${device.id} class=${device.tone} style=${{ height: row + "px" }}>
          <${Icon} name=${device.icon} size=${18} />
          <span class="signal-name">${device.name}${device.network && html` <span class=${device.network.own ? "signal-network own" : "signal-network"}>${device.network.name}</span>`}</span><small>${device.text}</small></li>`)}
      ${!devices.length && html`<li class="off" style=${{ height: row + "px" }}><small>${empty}</small></li>`}
    </ul>`;
}

function Gauge({ label, mbps, of, share, note, tone, calm }) {
  return html`
    <div class="signal-gauge">
      <span>${label}</span>
      <span class="signal-amount">${mbps == null ? "–" : mbps.toFixed(0)}${of ? ` of ${of}` : ""} Mbit/s${note && ` (${note})`}</span>
      ${of && html`<i class="signal-bar"><i class=${calm ? "" : tone} style=${{ width: `${Math.min(100, (share || 0) * 100)}%` }}></i></i>`}
    </div>`;
}

export function SignalMap({ status, history, ingest }) {
  const { traffic, nodes = {}, phones = {}, names } = status;
  if (!traffic) return null;
  const copying = copyingFrom(ingest);
  const cameras = [
    ...Object.entries(nodes).map(([id, node]) => ({ id, name: cameraName(names, id), icon: "camera", online: node.online,
                                                    recording: (node.status || {}).mode === "recording", copying: id === copying })),
    ...Object.entries(phones).filter(([, phone]) => phone.online).map(([id, phone]) => ({ id, name: cameraName(names, id, phone.label), icon: "phone", online: true,
                                                                                         recording: (phone.status || {}).state === "recording" })),
  ].map(camera => ({ ...camera, network: networkOf(traffic.cameras[camera.id], traffic, false), ...describeCamera(camera.id, camera, traffic.cameras[camera.id]) }));
  const screens = traffic.screens.map(screen => ({ id: screen.id, name: screen.name, icon: "projector", network: networkOf(screen, traffic, true), ...describeScreen(screen) }));
  const row = traffic.screens_wifi && window.matchMedia(NARROW).matches ? TALL_ROW : ROW;
  const height = Math.max(2, cameras.length, screens.length) * row;
  const says = verdict(traffic, copying), other = otherTraffic(traffic);
  const others = [other.in && `${other.in.toFixed(0)} Mbit/s in`, other.out && `${other.out.toFixed(0)} Mbit/s out`].filter(Boolean);
  const online = cameras.filter(camera => camera.online), pis = online.filter(camera => !isPhone(camera.id)).length;
  const counted = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  return html`
    <article class="panel signal" aria-label="Signal map">
      <header><h2>signal map</h2>
        <span class="signal-count">${[counted(pis, "Pi"), counted(online.length - pis, "phone"), counted(screens.length, "screen")].join(" · ")}</span>
        <span class=${"signal-verdict " + says.tone} role="status">${says.text}</span></header>
      <div class="signal-map" style=${{ height: height + "px" }}>
        <${Devices} side="in" devices=${cameras} row=${row} empty="no camera" />
        <${Lines} side="in" devices=${cameras} height=${height} row=${row} />
        <div class="signal-hub" style=${{ height: HUB_HEIGHT + "px" }}><b>hub</b>
          <span>in <strong>${(traffic.in_mbps || 0).toFixed(0)}</strong></span><span>out <strong>${(traffic.out_mbps || 0).toFixed(0)}</strong></span></div>
        <${Lines} side="out" devices=${screens} height=${height} row=${row} />
        <${Devices} side="out" devices=${screens} row=${row} empty="no screen is open" />
      </div>
      <div class="signal-gauges">${gauges(traffic).map(gauge => html`<${Gauge} key=${gauge.label} calm=${!!copying} ...${gauge} />`)}</div>
      ${others.length > 0 && html`<p class="note">Not on the map: ${others.join(", ")} (files sent to the hub, YouTube, playback).</p>`}
      <${Trends} scope="network" history=${history} />
    </article>`;
}
