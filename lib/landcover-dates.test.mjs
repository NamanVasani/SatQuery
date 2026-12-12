import { test } from "node:test";
import assert from "node:assert/strict";
import { landcoverModelDates } from "./landcover-dates.ts";

test("model label uses the same picture dates as the header (Rajkot 2026-12-10 vs 2026-11-30)", () => {
  const analysis = {
    scene: { datetime: "2026-11-30T05:40:00Z" },
    provenance: { sources: [{ datetime: "2026-12-10T05:40:00Z" }, { datetime: "2026-12-10T05:41:00Z" }] },
  };
  assert.equal(landcoverModelDates(analysis), "2026-12-10");
});

test("falls back to the scene date, then to a plain phrase", () => {
  assert.equal(landcoverModelDates({ scene: { datetime: "2026-11-30T05:40:00Z" } }), "2026-11-30");
  assert.equal(landcoverModelDates({}), "latest date");
});
