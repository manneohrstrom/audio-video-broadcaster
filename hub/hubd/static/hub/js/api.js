// Talking to hubd. One function per call; errors become exceptions carrying the hub's message.

async function request(method, url, body) {
  const response = await fetch(url, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error((payload.reasons || [payload.error]).filter(Boolean).join("\n") || `${response.status} ${response.statusText}`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

/** The rig: nodes, phones, hub health, state, budget. */
export const loadStatus = () => request("GET", "/api/status");

/** The Pis' picture, the same for all of them: { gain, awb_gains: [red, blue] } (either or both). */
export const setPicture = picture => request("POST", "/api/picture", picture);
/** hub-ingest: takes, their steps, songs and videos, the drive. */
export const loadIngest = () => request("GET", "/api/ingest");
/** The last 30 minutes of health values, one point per 10 s. */
export const loadHistory = () => request("GET", "/api/history");

/** REC, STOP, LIVE on/off, ingest now, eject: a rig action. Resolves with hubd's answer. */
export const rigAction = (path, body = {}) => request("POST", path, body);

/** Every camera's address for OBS: { cameras: [{ id, name, kind, url, page_url, online, on_air }] }. */
export const loadObsCameras = () => request("GET", "/api/obs");

/** Name a camera or take ("" goes back to the default). Resolves with every name. */
export const saveName = (kind, id, name) => request("POST", "/api/names", { kind, id, name });
/** A camera's current role: what it shows, its shot size, a note (camera_tags.py). */
export const saveCameraTags = (id, tags) => request("POST", "/api/camera-tags", { id, tags });
/** A new instrument to pick from in every camera's role. Returns the vocabulary. */
export const addInstrument = name => request("POST", "/api/camera-tags/instrument", { name });
/** Flash a phone's screen in its colour for a few seconds: which one is it? */
export const identifyPhone = phoneId => request("POST", `/api/phone/${encodeURIComponent(phoneId)}/identify`, {});
/** Reload a phone's page (only between takes): the tripod page starts its camera by itself. */
export const reloadPhone = phoneId => request("POST", `/api/phone/${encodeURIComponent(phoneId)}/reload`, {});
/** Delete a take: its folder on the drive and what the hub keeps for it (refused while anything runs for it). */
export const deleteTake = take => request("POST", `/api/takes/${encodeURIComponent(take)}/delete`, {});
export const requestSync = (take, song, version) => request("POST", "/api/sync", { take, song, version });

// Bounce uploads (hub/hubd/audio.py)
export const loadSongs = take => request("GET", `/api/audio/${take}`);
export const newSong = (take, name) => request("POST", `/api/audio/${take}/songs`, { name });
export const newVersion = (take, song, filename, bytes) => request("POST", `/api/audio/${take}/${song}/versions`, { filename, bytes });
export const finishUpload = (take, song, version) => request("POST", `/api/audio/${take}/${song}/v${version}/finish`, {});
export const chooseVersion = (take, song, version) => request("POST", `/api/audio/${take}/${song}/choose`, { version });

/** One piece of an upload. Returns the raw response: the uploader handles 409 (rig busy) itself. */
export const putPiece = (take, song, version, offset, blob) =>
  fetch(`/api/audio/${take}/${song}/v${version}?offset=${offset}`, { method: "PUT", body: blob });
