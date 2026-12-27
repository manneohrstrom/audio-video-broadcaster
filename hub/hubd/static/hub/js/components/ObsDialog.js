// OBS setup (user, 2026-12-27): every camera's address in one place, to copy into OBS, and
// the same as a scene file OBS imports. The addresses come from the hub (hub/hubd/live_out.py)
// and never change: a phone's follows its id, so one that's switched off can be set up too.
import { useEffect, useState } from "preact/hooks";
import { html } from "shared/html.js";
import { copyText } from "shared/copy-text.js";
import { Icon } from "shared/icons.js";
import { loadObsCameras } from "../api.js";
import { Name } from "../names.js";
import { Dialog } from "./Dialog.js";

const REFRESH_MS = 3000;

function CameraAddress({ camera }) {
  const [copied, setCopied] = useState("");
  const onCopy = () => {
    copyText(camera.url).then(() => setCopied("copied"), error => setCopied(error.message));
    setTimeout(() => setCopied(""), 2000);
  };
  const state = camera.on_air ? "on air" : camera.online ? "ready" : camera.kind === "phone" ? "not connected" : "offline";
  return html`
    <li>
      <i class=${"led " + (camera.on_air ? "blue" : camera.online ? "green" : "off")} aria-hidden="true"></i>
      <span class="obs-camera"><b><${Name} given=${camera.name} fallback=${camera.id} id=${camera.id} /></b><small>${state}</small></span>
      <code>${camera.url}</code>
      <button class="key small" onClick=${onCopy} aria-label=${"Copy the address of " + (camera.name || camera.id)}>${copied || "copy"}</button>
    </li>`;
}

export function ObsDialog({ onClose }) {
  const [cameras, setCameras] = useState(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    const load = () => loadObsCameras().then(answer => { setCameras(answer.cameras); setProblem(""); }, error => setProblem(error.message));
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, []);
  return html`
    <${Dialog} title="Cameras in OBS" wide=${true} onClose=${onClose}>
      <p><b>All at once:</b> download the scene file, then in OBS: Scene Collection → Import, add the file, tick it, Import.
        Then pick “Studio cameras” in the Scene Collection menu. You get one scene per camera; your other collections stay as they are.</p>
      <div><a class="key" href="/api/obs/scenes.json" download="studio-cameras-obs.json"><${Icon} name="download" size=${18} />OBS scene file</a></div>
      <p><b>One at a time:</b> add a Media Source, untick “Local File” and “Close file when inactive”, set the input format
        to <code>mpegts</code> and paste the address as the input.</p>
      ${problem && html`<p class="note bad">${problem}</p>`}
      <ul class="obs-cameras">${(cameras || []).map(camera => html`<${CameraAddress} key=${camera.id} camera=${camera} />`)}</ul>
      <p class="note">There's a picture only while LIVE is on. Phones are listed once they're connected or have a name.</p>
    <//>`;
}
