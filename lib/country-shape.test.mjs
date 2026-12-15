// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { WORLD_VIEW, borderRings, boxOutsideCountry, findCountry, maskRings, nearCountry, pointInCountry } from "./country-shape.ts";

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

test("finds the country under a typed lat, lon (each module keeps its own country)", () => {
  const shapes = Object.fromEntries(countries.features.map((f) => [f.properties.ADM0_A3, f.geometry]));
  assert.equal(findCountry(68.4, 25.4, shapes), "PAK", "Hyderabad, Sindh");
  assert.equal(findCountry(72.57, 23.02, shapes), "IND", "Ahmedabad");
  assert.equal(findCountry(139.7, 35.7, shapes), "JPN", "Tokyo");
  assert.equal(findCountry(-30, 0, shapes), "", "middle of the Atlantic");
});

test("the start view before choosing a country fits the whole Earth", () => {
  const [west, south, east, north] = WORLD_VIEW;
  assert.ok(east - west >= 300 && north - south >= 120);
});

test("typed coordinates get the same country check as a map click (Karachi with India chosen)", () => {
  const karachi = [66.99, 24.81, 67.03, 24.87];
  assert.match(boxOutsideCountry(karachi, shape("IND"), "India"), /outside India/);
  assert.equal(boxOutsideCountry(karachi, shape("PAK"), "Pakistan"), "");
  assert.equal(boxOutsideCountry([72.5, 22.9, 72.6, 23.1], shape("IND"), "India"), "", "Ahmedabad is fine");
  assert.equal(boxOutsideCountry(karachi, null), "", "no country chosen yet");
});

test("coastal cities cut off by the simplified outline still count as inside (Kochi, Goa, Mumbai Fort)", () => {
  for (const [lon, lat, name] of [[76.27, 9.93, "Kochi"], [73.83, 15.49, "Goa"], [72.835, 18.93, "Mumbai Fort"], [83.3, 17.69, "Visakhapatnam"]]) {
    assert.ok(nearCountry(lon, lat, shape("IND")), name);
    const d = 0.045;
    assert.equal(boxOutsideCountry([lon - d, lat - d, lon + d, lat + d], shape("IND"), "India"), "", name);
  }
  assert.ok(!nearCountry(85, 10, shape("IND")), "open Bay of Bengal is still refused");
  assert.ok(!nearCountry(74.32, 31.52, shape("IND")), "Lahore is still Pakistan, not India");
});

test("main parts: far overseas parts left out, parts across 180° kept together", async () => {
  const { countryMainParts } = await import("./country-shape.ts");
  const sq = (w, s, e, n) => [[[w, s], [e, s], [e, n], [w, n], [w, s]]];
  // Mainland plus a small island 60° away (like the Caribbean Netherlands): the island is left out.
  const nl = countryMainParts({ type: "MultiPolygon", coordinates: [sq(3, 50, 7, 54), sq(-69, 12, -68, 13)] });
  assert.deepEqual(nl.box, [3, 50, 7, 54]);
  assert.equal(nl.leftOut, 1);
  // A big country with its east end at -170 (like Russia's Chukotka): moved to 190, not split.
  const ru = countryMainParts({ type: "MultiPolygon", coordinates: [sq(20, 41, 180, 82), sq(-180, 64, -169, 70)] });
  assert.equal(ru.box[0], 20);
  assert.equal(ru.box[2], 191);
  assert.equal(ru.leftOut, 0);
});
