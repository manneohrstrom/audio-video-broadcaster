// Editor entry point: /editor/?take=<take id>&song=<song id>[&checkpoint=<id>]
// checkpoint=<id> opens an older state of the edit to look at, and restore (Checkpoints.js).
import { h, render } from "preact";
import { App } from "./components/App.js";

const query = new URLSearchParams(location.search);
const takeId = query.get("take");
const songId = query.get("song");

const root = document.getElementById("app");
if (!takeId || !songId) {
  root.textContent = "Open an edit from the hub page: each one has an \"open\" button.";
} else {
  render(h(App, { takeId, songId, checkpoint: query.get("checkpoint") }), root);
}
