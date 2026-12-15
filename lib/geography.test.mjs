import assert from "node:assert/strict";
import test from "node:test";
import { mainlandBBox } from "./geography.ts";

const square = (w, s, size) => [[[w, s], [w + size, s], [w + size, s + size], [w, s + size], [w, s]]];

test("mainland box leaves out far overseas parts but keeps nearby islands", () => {
  // France-like: mainland, Corsica nearby, French Guiana and Réunion far away.
  const france = { type: "MultiPolygon", coordinates: [square(-4.8, 42.3, 9), square(8.5, 41.4, 1), square(-54.6, 2.1, 3), square(55.2, -21.4, 0.6)] };
  const box = mainlandBBox(france).map((v) => Math.round(v * 10) / 10);
  assert.deepEqual(box, [-4.8, 41.4, 9.5, 51.3]);
});

test("a single polygon keeps its own box", () => {
  assert.deepEqual(mainlandBBox({ type: "Polygon", coordinates: square(10, 20, 2) }), [10, 20, 12, 22]);
});
