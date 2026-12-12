// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { boxTooBig, isAreaReady } from "./area-guard.ts";

const indiaSample = [77.2, 22.9, 79.2, 24.9];

test("a country on its own is not an area: the pop-up asks for one", () => {
  assert.equal(isAreaReady({ hasSelectedLocation: true, selectedKind: "country", bbox: indiaSample, optionBbox: indiaSample }), false);
  assert.equal(isAreaReady({ hasSelectedLocation: false, selectedKind: null, bbox: indiaSample }), false);
});

test("a map click after choosing only a country counts as a picked area", () => {
  // Bug: the click set the box, but selectedKind stayed "country", so "Select from the map" came back.
  const clicked = [72.5, 22.98, 72.6, 23.07];
  assert.equal(isAreaReady({ hasSelectedLocation: true, selectedKind: "country", bbox: clicked, optionBbox: indiaSample }), true);
  assert.equal(isAreaReady({ hasSelectedLocation: true, selectedKind: null, bbox: clicked, optionBbox: indiaSample }), true);
});

test("a state or city is an area", () => {
  assert.equal(isAreaReady({ hasSelectedLocation: true, selectedKind: "state", bbox: indiaSample, optionBbox: indiaSample }), true);
  assert.equal(isAreaReady({ hasSelectedLocation: true, selectedKind: "city", bbox: indiaSample, optionBbox: indiaSample }), true);
});

const square = (lon, lat, km) => {
  const dLat = km / 2 / 110.574;
  const dLon = km / 2 / (111.32 * Math.cos((lat * Math.PI) / 180));
  return [lon - dLon, lat - dLat, lon + dLon, lat + dLat];
};

test("every listed box size fits its module limit at any inhabited latitude", () => {
  // Farm (0.05°): up to 2 km; Flood (0.5°): up to 30 km; City report (0.6°): up to 50 km; others (2°): up to 50 km.
  for (const lat of [0, 23, 41.9, 52, 60, 69]) {
    for (const km of [0.15, 0.3, 0.6, 1, 1.5, 2]) assert.equal(boxTooBig(square(10, lat, km), 0.05), false, `farm ${km} km at ${lat}°`);
    for (const km of [2, 5, 10, 20, 30]) assert.equal(boxTooBig(square(10, lat, km), 0.5), false, `flood ${km} km at ${lat}°`);
    for (const km of [2, 5, 10, 20, 50]) {
      assert.equal(boxTooBig(square(10, lat, km), 0.6), false, `city report ${km} km at ${lat}°`);
      assert.equal(boxTooBig(square(10, lat, km), 2), false, `${km} km at ${lat}°`);
    }
  }
});

test("a box really bigger than the limit is still refused", () => {
  assert.equal(boxTooBig(square(78, 23, 8), 0.05), true);
  assert.equal(boxTooBig(square(78, 23, 80), 0.5), true);
});
