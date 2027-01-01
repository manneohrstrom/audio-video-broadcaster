// The Look step stays quick: colour tables are kept, and the tiles take turns.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ColourTables } from "../../static/editor/js/look/colour-tables.js";
import { QUIET_MS, TileTurns } from "../../static/editor/js/look/tile-turns.js";
import { buildLut, LUT_SIZE } from "../../static/editor/js/look/grade.js";

const ask = (tables, settings, size = 5) => tables.get(ColourTables.key(settings, 1, size, {}, 0), settings, 1, size, {}, 0);

test("a colour table is calculated once, and the one used longest ago goes first", () => {
  const tables = new ColourTables(2), first = ask(tables, { contrast: 1.2 });
  ask(tables, { contrast: 1.4 });
  assert.equal(ask(tables, { contrast: 1.2 }), first);
  ask(tables, {});                                                   // pushes 1.4 out
  assert.equal(ask(tables, { contrast: 1.2 }), first);
  assert.equal(tables.tables.size, 2);
  assert.notEqual(ask(tables, { contrast: 1.2 }, 9).length, first.length);
});

test("the tiles' small tables give the colours of the full ones", () => {
  const { filters } = JSON.parse(readFileSync(new URL("../../static/editor/looks.json", import.meta.url), "utf8"));
  const small = 17, every = (LUT_SIZE - 1) / (small - 1);
  for (const { id, grade } of filters) {
    const full = buildLut(grade, 1), tile = buildLut(grade, 1, small);
    let sum = 0, count = 0;
    for (let b = 0; b < small - 1; b++) for (let g = 0; g < small - 1; g++) for (let r = 0; r < small - 1; r++) {       // half way between the small one's points
      for (let c = 0; c < 3; c++) {
        let between = 0;
        for (let corner = 0; corner < 8; corner++) between += tile[(((b + (corner >> 2)) * small + g + (corner >> 1 & 1)) * small + r + (corner & 1)) * 4 + c] / 8;
        sum += Math.abs(between - full[(((b * every + 1) * LUT_SIZE + g * every + 1) * LUT_SIZE + r * every + 1) * 4 + c]);
        count++;
      }
    }
    assert.ok(sum / count < 1.5, `${id}: ${(sum / count).toFixed(2)} of 255 off`);
  }
});

test("the tiles wait while something changes, then are drawn soon, and now and then after that", () => {
  const turns = new TileTurns(), tiles = () => ["a", "b"];
  for (let now = 0; now < 1000; now += 50) assert.equal(turns.due(`slider ${now}`, now, tiles).length, 0);
  const state = "slider 950", due = turns.due(state, 950 + QUIET_MS, tiles);
  assert.deepEqual(due, ["a", "b"]);
  due.shift();
  assert.deepEqual(turns.due(state, 1170, tiles), ["b"]);            // where it was
  due.shift();
  assert.equal(turns.due(state, 1200, tiles).length, 0);
  assert.equal(turns.due(state, 1700, tiles).length, 2);
  turns.waiting.length = 0;
  assert.equal(turns.due(state, 3000, tiles).length, 0);
  assert.equal(turns.due(state, 4800, tiles).length, 2);
  assert.equal(turns.due("moved", 4810, tiles).length, 0);           // what was waiting is out of date
});
