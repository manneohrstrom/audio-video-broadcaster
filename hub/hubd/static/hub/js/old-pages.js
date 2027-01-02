// Phones that still have an older version of the phone page open (the hub compares, phones.py).

/** Those that are connected with an old page: { id, tripod, free }. free: nothing would be cut short by
 *  reloading it. Only a tripod page starts its camera again by itself.
 *  @param {Record<string, any>} phones of /api/status */
export function oldPages(phones) {
  return Object.entries(phones || {}).filter(([, phone]) => phone.online && phone.old_page).map(([id, phone]) => {
    const status = phone.status || {};
    return { id, tripod: phone.mode === "tripod", free: ["ready", "off"].includes(status.state) && !status.queue && !status.sending?.left };
  });
}
