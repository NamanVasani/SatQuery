// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { borderRings, maskRings, pointInCountry } from "./country-shape.ts";

const countries = JSON.parse(readFileSync(new URL("../public/data/countries.geojson", import.meta.url), "utf8"));
const shape = (code) => countries.features.find((f) => f.properties.ADM0_A3 === code).geometry;

test("clicks inside and outside India and Pakistan", () => {
  assert.ok(pointInCountry(75.5, 30.9, shape("IND")), "Ludhiana, Punjab is in India");
  assert.ok(!pointInCountry(68.4, 25.4, shape("IND")), "Hyderabad, Sindh is not in India");
  assert.ok(pointInCountry(68.4, 25.4, shape("PAK")), "Hyderabad, Sindh is in Pakistan");
  assert.ok(!pointInCountry(85, 10, shape("IND")), "Bay of Bengal is not land of India");
});

test("holes (lakes, enclaves) are outside", () => {
  const square = {
    type: "Polygon",
    coordinates: [
      [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
      [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]],
    ],
  };
  assert.ok(pointInCountry(2, 2, square));
  assert.ok(!pointInCountry(5, 5, square));
  assert.ok(!pointInCountry(11, 5, square));
});

test("mask is the world with one hole per island part", () => {
  const g = { type: "MultiPolygon", coordinates: [[[[0, 0], [1, 0], [1, 1], [0, 0]]], [[[5, 5], [6, 5], [6, 6], [5, 5]]]] };
  const rings = maskRings(g);
  assert.equal(rings.length, 3);
  assert.deepEqual(rings[1][1], [0, 1]); // [lat, lng] for Leaflet
  assert.equal(borderRings(g).length, 2);
});
