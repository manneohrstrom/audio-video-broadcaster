// Copy and paste of the cameras' roles (what each camera shows) from one take to another, in
// the smart cut settings' Cameras tab (user, 2026-12-09: e.g. Medusa 1's roles into Medusa 2).
// The copy is kept in this browser's localStorage, so it survives opening another take: the
// hub page is plain http, where the browser doesn't let a page use the system clipboard.
// Cameras are matched by id (cam1…, phone-k7q2): a camera that isn't in the copy keeps its roles.

/** @typedef {import("shared/camera-role.js").CameraTags} CameraTags */
/** @typedef {{ takeId: string, takeName: string | null, tags: Record<string, CameraTags> }} CopiedRoles */

const STORAGE_KEY = "editor.copiedCameraRoles";

/** A copy of every camera's roles in a take. */
export function copyOfRoles(takeId, takeName, tags) {
  return { takeId, takeName: takeName || null, tags: structuredClone(tags) };
}

/**
 * What pasting `copied` onto these cameras changes: { tags, pasted, notInCopy }. `tags` is the
 * whole new map (cameras not in the copy keep what they had); `pasted` and `notInCopy` are
 * camera ids, in the order of `cameraIds`.
 * @param {CopiedRoles} copied @param {string[]} cameraIds @param {Record<string, CameraTags>} current
 */
export function pasteRoles(copied, cameraIds, current) {
  const tags = { ...current }, pasted = [], notInCopy = [];
  for (const id of cameraIds) {
    const role = copied.tags[id];
    if (!role) { notInCopy.push(id); continue; }
    tags[id] = structuredClone(role);
    pasted.push(id);
  }
  return { tags, pasted, notInCopy };
}

/** What the copy is called on screen: the take's name, or its id. */
export function copyName(copied) {
  return copied.takeName || `take ${copied.takeId}`;
}

/** Keep the copy in this browser. */
export function saveCopiedRoles(copied) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(copied)); } catch { /* private window: no copy */ }
}

/** The copy kept in this browser, or null. @returns {CopiedRoles | null} */
export function loadCopiedRoles() {
  try {
    const copied = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    return copied && typeof copied.takeId === "string" && copied.tags && typeof copied.tags === "object" ? copied : null;
  } catch {
    return null;
  }
}
