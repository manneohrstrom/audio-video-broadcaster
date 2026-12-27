// OBS setup (user, 2026-12-27): every camera's address in one place, to copy into OBS, and
// the same as a scene file OBS imports. The addresses come from the hub (hub/hubd/live_out.py)
// and never change: a phone's follows its id, so one that's switched off can be set up too.
// Two ways in, each with its own addresses and file: low delay (WebRTC in a Browser source)
// or steady (SRT in a Media source).
import { useEffect, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { copyText } from "shared/copy-text.js";
import { Icon } from "shared/icons.js";
import { loadObsCameras } from "../api.js";
import { Name } from "../names.js";
import { Dialog } from "./Dialog.js";

const REFRESH_MS = 3000;
const WAYS = [
  { id: "low", label: "low delay", address: "page_url", file: "/api/obs/scenes.json?delay=low", collection: "Studio cameras (low delay)",
    about: "The least delay: for a screen in the room. Needs good Wi-Fi, and gives OBS more to do.",
    byHand: html`add a <b>Browser</b> source, set it to 1920 × 1080 and paste the address as the URL.` },
  { id: "steady", label: "steady", address: "url", file: "/api/obs/scenes.json", collection: "Studio cameras",
    about: "Copes better with poor Wi-Fi: for a stream or a recording. About a second behind, so delay the sound to match.",
    byHand: html`add a <b>Media Source</b>, untick “Local File” and “Close file when inactive”, set the input format to${" "}
      <code>mpegts</code> and paste the address as the input.` },
];

function CameraAddress({ camera, address }) {
  const [copied, setCopied] = useState("");
  const onCopy = () => {
    copyText(address).then(() => setCopied("copied"), error => setCopied(error.message));
    setTimeout(() => setCopied(""), 2000);
  };
  const state = camera.on_air ? "on air" : camera.online ? "ready" : camera.kind === "phone" ? "not connected" : "offline";
  return html`
    <li>
      <i class=${"led " + (camera.on_air ? "blue" : camera.online ? "green" : "off")} aria-hidden="true"></i>
      <span class="obs-camera"><b><${Name} given=${camera.name} fallback=${camera.id} id=${camera.id} /></b><small>${state}</small></span>
      <code>${address}</code>
      <button class="key small" onClick=${onCopy} aria-label=${"Copy the address of " + (camera.name || camera.id)}>${copied || "copy"}</button>
    </li>`;
}

export function ObsDialog({ onClose }) {
  const [cameras, setCameras] = useState(null);
  const [problem, setProblem] = useState("");
  const [way, setWay] = useState(WAYS[0]);
  useEffect(() => {
    const load = () => loadObsCameras().then(answer => { setCameras(answer.cameras); setProblem(""); }, error => setProblem(error.message));
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, []);
  return html`
    <${Dialog} title="Cameras in OBS" wide=${true} onClose=${onClose}>
      <div class="obs-ways" role="group" aria-label="Kind of connection">
        ${WAYS.map(item => html`<button class=${"key" + (item === way ? " signal" : "")} aria-pressed=${item === way} onClick=${() => setWay(item)}>${item.label}</button>`)}
      </div>
      <p>${way.about}</p>
      <p><b>All at once:</b> download the scene file, then in OBS: Scene Collection → Import, add the file, tick it, Import.
        Then pick “${way.collection}” in the Scene Collection menu. You get one scene per camera; your other collections stay as they are.</p>
      <div><a class="key" href=${way.file} download><${Icon} name="download" size=${18} />OBS scene file, ${way.label}</a></div>
      <p><b>One at a time:</b> ${way.byHand}</p>
      ${problem && html`<p class="note bad">${problem}</p>`}
      <ul class="obs-cameras">${(cameras || []).map(camera => html`<${CameraAddress} key=${camera.id} camera=${camera} address=${camera[way.address]} />`)}</ul>
      <p class="note">There's a picture only while LIVE is on. Phones are listed once they're connected or have a name.</p>
    <//>`;
}
