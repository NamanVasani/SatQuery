// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { plainAnswer } from "./plain-text.ts";

test("leaf moisture answer hides index names, thresholds and raw means", () => {
  const raw =
    "Vegetation covers 10.0% of clear pixels. Of that vegetation, 4.8% has low leaf moisture (NDMI below 0), " +
    "which points to dry or moisture-stressed plants. The NDMI mean over vegetation is 0.141.";
  const out = plainAnswer(raw);
  assert.equal(out, "Vegetation covers 10.0% of the clear area. Of that vegetation, 4.8% has low leaf moisture, which points to dry or moisture-stressed plants.");
});

test("lower-case index names in brackets are removed too", () => {
  assert.equal(plainAnswer("Share of vegetated area (ndvi above 0.3) is 20%."), "Share of vegetated area is 20%.");
});
