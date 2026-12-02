// Colour tables as filters (user, 2026-12-01: macOS's "Photo Effect Process", as ScreenFlow
// shows it). Each table is a .cube file made on the Mac by mac/make_look_table.swift and
// copied to the hub by the deploy (never in git: they're made from Apple's filters). hubd
// lists them at /api/look-tables; each becomes a filter at the end of the Studio ones
// (user, 2026-12-02: no group of its own), id "table:<id>", whose grade is { table: id }
// (grade.js samples it; the render's grade.py reads the same file).
import { parseCube, registerTable } from "./grade.js";

export const TABLE_FILTER_PREFIX = "table:";

/**
 * looks.json with a filter for every colour table the hub has. A table that doesn't load
 * is left out (the other filters still work).
 * @param {{ filters: object[] }} looks
 */
export async function withLookTables(looks) {
  let tables = [];
  try {
    const response = await fetch("/api/look-tables");
    if (response.ok) tables = (await response.json()).tables || [];
  } catch { /* no tables: the filters from looks.json only */ }
  const loaded = await Promise.all(tables.map(async table => {
    try {
      const response = await fetch(table.url);
      if (!response.ok) return null;
      registerTable(table.id, parseCube(await response.text()));
      return { id: TABLE_FILTER_PREFIX + table.id, name: table.name, group: "studio", grade: { table: table.id } };
    } catch {
      return null;
    }
  }));
  return { ...looks, filters: [...looks.filters, ...loaded.filter(Boolean)] };
}
