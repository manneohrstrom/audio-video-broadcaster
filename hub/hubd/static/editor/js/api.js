// Talking to the hub (hubd). One function per call; errors become exceptions with the
// hub's own message, so the page can show what went wrong.

async function request(method, url, body) {
  const response = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `${response.status} ${response.statusText}`);
  return payload;
}

/** Everything the editor needs for one song: its edit and the audio that edit uses
 *  (hub/hubd/editor_projects.py). */
export function loadProject(takeId, songId) {
  return request("GET", `/api/editor/${takeId}/${songId}`);
}

/** Ask the hub to render the finished video of this edit (runs when the rig is idle).
 *  youtubeChannel: upload it to that channel (an id from youtubeStatus), or null for none.
 *  kind "story": its Instagram story instead (9:16, never uploaded). */
export function requestRender(takeId, songId, youtubeChannel = null, kind = "edit") {
  return request("POST", `/api/editor/${takeId}/${songId}/render`, { youtube_channel: youtubeChannel, kind });
}

/** The YouTube channels the hub can upload to (mac/youtube_login.py --channel, then the deploy):
 *  { signed_in, channels: [{ id, name }], default_channel }. */
export function youtubeStatus() {
  return request("GET", "/api/youtube");
}

/** The render's progress: { status, progress, eta_s, file, error, youtube_channel (its name),
 *  upload: { status, progress, url, studio_url, note, error, channel } }. */
export function renderStatus(takeId, songId, kind = "edit") {
  return request("GET", `/api/editor/${takeId}/${songId}/render${kind === "story" ? "?kind=story" : ""}`);
}

/** The song's checkpoints, newest first: { checkpoints: [{ id, at, kind, name, bounce_version,
 *  start_s, end_s, cuts, picture, videos, rendering }] } (hub/hubd/checkpoints.py). */
export function loadCheckpoints(takeId, songId) {
  return request("GET", `/api/editor/${takeId}/${songId}/checkpoints`);
}

/** The song opened at a checkpoint, to look at. The hub's edit doesn't change. */
export function loadCheckpoint(takeId, songId, checkpointId) {
  return request("GET", `/api/editor/${takeId}/${songId}?checkpoint=${encodeURIComponent(checkpointId)}`);
}

/** Keep the edit, as the hub has it now, as a checkpoint. kind "before_smart_cut": only if no
 *  checkpoint holds this state already. */
export function makeCheckpoint(takeId, songId, name = "", kind = "manual") {
  return request("POST", `/api/editor/${takeId}/${songId}/checkpoints`, { name, kind });
}

/** Name a checkpoint; "" goes back to showing its time. */
export function nameCheckpoint(takeId, songId, checkpointId, name) {
  return request("POST", `/api/editor/${takeId}/${songId}/checkpoints/${checkpointId}`, { name });
}

/** Make a checkpoint the song's edit again; what was there becomes a checkpoint first.
 *  Its audio comes back with it. { version (its audio), saved_at, kept (that checkpoint, or null) } */
export function restoreCheckpoint(takeId, songId, checkpointId) {
  return request("POST", `/api/editor/${takeId}/${songId}/checkpoints/${checkpointId}/restore`, {});
}

/** Give the edit the newest audio uploaded to it; the edit as it was becomes a checkpoint. */
export function updateWithLatestAudio(takeId, songId) {
  return request("POST", `/api/editor/${takeId}/${songId}/latest-audio`, {});
}

/** Save the working copy of the edit on the hub. */
export function saveEdit(takeId, songId, edit) {
  return request("PUT", `/api/editor/${takeId}/${songId}`, edit);
}

// -- the AI cut (hub/hubd/ai_cut.py, docs/ai-cut-plan.md)

/** Its settings, defaults, the prompts' fixed parts, the placeholders and whether there is a key. */
export function loadAiSettings() {
  return request("GET", "/api/ai-cut/settings");
}

/** Save its settings (shared by every song). Returns them cleaned. */
export function saveAiSettings(settings) {
  return request("POST", "/api/ai-cut/settings", settings);
}

/** The Gemini models the key can use, each with its price if known: { models }. */
export function loadAiModels() {
  return request("GET", "/api/ai-cut/models");
}

/** The prompts as they would be sent for this song, and the estimated cost. */
export function previewAiCut(takeId, songId) {
  return request("GET", `/api/ai-cut/${takeId}/${songId}/preview`);
}

/** Start a smart cut of this song (in the background on the hub). Returns the run's summary.
 *  listenAgain: listen even when an earlier run's listening could be reused. */
export function startAiCut(takeId, songId, listenAgain = false, extra = "") {
  return request("POST", `/api/ai-cut/${takeId}/${songId}/run`, { listen_again: listenAgain, extra });
}

/** The song's runs, newest first: { runs }. */
export function loadAiRuns(takeId, songId) {
  return request("GET", `/api/ai-cut/${takeId}/${songId}/runs`);
}

/** One run in full: settings, prompts, answers, tokens, cost, cuts. */
export function loadAiRun(takeId, songId, runId) {
  return request("GET", `/api/ai-cut/${takeId}/${songId}/runs/${runId}`);
}

/** A new instrument to pick from in every camera's role (camera_tags.py). Returns the vocabulary. */
export function addInstrument(name) {
  return request("POST", "/api/camera-tags/instrument", { name });
}

/** One take's tags for a camera (what it shows in this take; camera_tags.py). */
export function saveTakeCameraTags(takeId, cameraId, tags) {
  return request("POST", "/api/camera-tags/take", { take: takeId, id: cameraId, tags });
}

/** Links for looking into a smart cut by hand: the bounce exactly as sent to Gemini (this
 *  song's now, or a run's), and a run's whole record as a JSON file. */
export const aiSongAudioUrl = (takeId, songId) => `/api/ai-cut/${takeId}/${songId}/audio`;
export const aiRunAudioUrl = (takeId, songId, runId) => `/api/ai-cut/${takeId}/${songId}/runs/${runId}/audio`;
export const aiRunFileUrl = (takeId, songId, runId) => `/api/ai-cut/${takeId}/${songId}/runs/${runId}?download=1`;
