// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { estimateSeconds, formatEstimate, landcoverHeadline, landcoverMeaning, landcoverTrustNote } from "./run-progress.ts";

const box = (km, lat = 20) => { const d = km / 2 / 111.32, e = km / 2 / (111.32 * Math.cos(lat * Math.PI / 180)); return [77 - e, lat - d, 77 + e, lat + d]; };

test("bigger boxes get a longer, honest range", () => {
  const small = estimateSeconds("landcover", box(10)), big = estimateSeconds("landcover", box(50));
  assert.ok(small[0] < small[1] && big[1] > small[1], JSON.stringify({ small, big }));
  assert.ok(big[1] >= 75, "a 50 km box measured about 75 s, the range must cover it");
});

test("estimate text switches to minutes for long waits", () => {
  assert.equal(formatEstimate([15, 40]), "about 15–40 seconds");
  assert.equal(formatEstimate([60, 150]), "about 1–3 minutes");
});

const classes = (o, b, t, w) => [
  { label: "other_land", fraction: o }, { label: "artificial_surface", fraction: b },
  { label: "woody_vegetation", fraction: t }, { label: "water", fraction: w },
];

test("headline names the biggest land type first in plain words", () => {
  assert.equal(landcoverHeadline(classes(0.1, 0.33, 0.56, 0.01)), "Mostly trees and shrubs (56%), then built-up land (33%).");
  assert.equal(landcoverHeadline(classes(0.4, 0.35, 0.2, 0.05)), "Largest share: open land (40%), then built-up land (35%).");
});

test("meaning explains the mix for a normal person", () => {
  assert.match(landcoverMeaning(classes(0.05, 0.8, 0.1, 0.05)), /dense built-up/);
  assert.match(landcoverMeaning(classes(0.7, 0.1, 0.1, 0.1)), /open land/);
  assert.match(landcoverMeaning(classes(0.3, 0.3, 0.3, 0.1)), /mixed/);
});

test("a city with many trees is called a green city, not a forest", () => {
  assert.match(landcoverMeaning(classes(0.1, 0.33, 0.56, 0.01)), /green town or city/);
});

test("low agreement with the official map adds an honest which-to-trust note", () => {
  assert.equal(landcoverTrustNote(0.8), "");
  assert.equal(landcoverTrustNote(null), "");
  assert.match(landcoverTrustNote(0.45), /only 45%/);
});
