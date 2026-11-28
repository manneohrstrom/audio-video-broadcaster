// Stills for the cameras view and the picture match: a Pi's (taken with the hub's settings for
// it, or from its live stream in LIVE) and a phone's (the last one it sent; POST /api/snap/phones
// asks every phone for a new one on its next poll, about a second later).

/** A still from a Pi camera, at a lens position (or its saved one): { url, info }. */
export async function cameraStill(camera, lens) {
  const response = await fetch(`/api/snap/${camera}.jpg${lens == null ? "" : "?lens=" + lens.toFixed(3)}`);
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || response.status);
  return { url: URL.createObjectURL(await response.blob()), info: JSON.parse(response.headers.get("X-Snap-Info") || "{}") };
}

/** The last still a phone sent: { url, info }, or null if it hasn't sent one. */
export async function phoneStill(phoneId) {
  const response = await fetch(`/api/snap/phone/${encodeURIComponent(phoneId)}.jpg`);
  if (!response.ok) return null;
  return { url: URL.createObjectURL(await response.blob()), info: JSON.parse(response.headers.get("X-Snap-Info") || "{}") };
}

/** Ask the phones for a new still, then fetch this one's. */
export async function freshPhoneStill(phoneId, waitMs = 1800) {
  await fetch("/api/snap/phones", { method: "POST" });
  await new Promise(resolve => setTimeout(resolve, waitMs));
  return phoneStill(phoneId);
}
